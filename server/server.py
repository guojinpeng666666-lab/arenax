"""
异步 TCP 游戏大厅与多人抢答服务器核心实现 (Asyncio TCP Game Server Core).

【计算机网络与分布式系统核心技术点】:
1. I/O 多路复用与异步事件驱动模型 (I/O Multiplexing & Event-Driven Architecture):
   - 基于 Python asyncio (底层结合 Linux epoll / Windows IOCP)，使用单一主线程事件循环高效处理上万并发连接。
   - 每个 TCP 连接分配独立的协程工作流，无传统多线程模型的线程上下文切换开销与互斥锁竞态。
2. 流式应用层分帧与防 DoS 攻击 (TCP Byte-Stream Framing & DoS Mitigation):
   - 使用 StreamFramer 严格维护 4 字节大端序长度前缀协议，在单连接事件循环中消除粘包/半包。
   - 设定 1MB 报文硬上限，遇到恶意畸形包或超限包直接回复错误帧并熔断连接。
3. MIT 6.5840 (6.824) 分布式 RPC 幂等去重与响应缓存 (Idempotency Filter & Cached Response):
   - 网络波动导致重发请求时，根据 request_id 进行 O(1) 幂等校验。
   - 若请求已执行过，直接读取历史应答帧并重传，防止扣分、加分、重复创建房间等副作用重复发生。
4. 应用层心跳探测与幽灵连接消除 (Application-Level Heartbeat & Half-Open Connection Detection):
   - TCP Keep-Alive 默认周期过长 (通常 2 小时)，无法及时感知拔网线、客户端崩溃等半开连接 (Half-Open Connection)。
   - 服务端每 5 秒执行一次后台巡检 `_monitor_loop`，对超过 15 秒无任何交互的会话执行主动脱挂 (detach_connection)，
     释放底层套接字并向房间广播掉线状态。
5. 优雅断线重连与会话宽限期 (Reconnection with Grace Period):
   - 掉线后保留 Session 及其在房间内的席位与积分 60 秒。
   - 客户端在宽限期内通过 /reconnect <session_id> 可恢复会话，并补发掉线期间缓冲的消息。
6. 可插拔消息调度器 (Plugin-Style Message Dispatcher):
   - 采用命令模式与表驱动路由字典 `handlers: Dict[str, HandlerFunc]`，支持随时动态注入新自定义命令。
"""

import asyncio
import json
import logging
import os
import time
from typing import Dict, Callable, Any, Optional, Awaitable, Set, List, Tuple

from protocol.framing import StreamFramer, encode_frame
from protocol.messages import Message, MessageType, make_error, make_success, make_pong
from protocol.exceptions import (
    ProtocolError,
    MalformedPacketError,
    OversizedPacketError,
    InvalidStateError,
    RateLimitExceededError,
)
from .deduplicator import Deduplicator
from .client_session import ClientSession
from .room_manager import RoomManager, Room
from .game_engine import GameState, get_question_bank
from .censor import get_censor_engine, CensorEngine
from .account_manager import (
    AccountManager,
    verify_cloudflare_turnstile,
    DEFAULT_TURNSTILE_SITEKEY,
    TURNSTILE_ENABLED,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s"
)
logger = logging.getLogger("server.core")

# 异步消息处理函数签名定义
HandlerFunc = Callable[['Server', ClientSession, Message], Awaitable[None]]


class Server:
    """
    高性能异步 TCP 知识抢答与多人游戏聊天服务端。
    整合网络接入层、协议编解码层、业务会话层及游戏规则引擎。
    """
    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 8888,
        heartbeat_timeout_sec: float = 15.0,
        grace_period_sec: float = 60.0
    ):
        """
        初始化服务端配置。
        
        参数:
            host: 监听网络接口 (0.0.0.0 表示全网卡监听)
            port: 监听 TCP 端口 (默认 8888)
            heartbeat_timeout_sec: 客户端心跳超时阈值 (秒)
            grace_period_sec: 掉线重连宽限期时长 (秒)
        """
        self.host = host
        self.port = port
        self.heartbeat_timeout_sec = heartbeat_timeout_sec
        self.grace_period_sec = grace_period_sec

        # 核心子系统组件
        self.room_manager = RoomManager()
        self.account_manager = AccountManager()
        self.deduplicator = Deduplicator(max_entries=10000, ttl_seconds=300.0)
        self.censor_engine: CensorEngine = get_censor_engine()
        self._server: Optional[asyncio.Server] = None
        self._heartbeat_task: Optional[asyncio.Task] = None
        self._running = False

        # 应用层令牌桶限流与防刷屏配置 (Token Bucket Rate Limiting)
        self.rate_limit_enabled: bool = True
        self.rate_limit_burst: float = 10.0
        self.rate_limit_rate: float = 5.0

        # 网络传输层 IP 黑名单与防火墙 (Transport Level IP Firewall)
        self.banned_ips: Set[str] = set()
        self.banned_ips_file: str = os.path.join(os.path.dirname(os.path.abspath(__file__)), "banned_ips.json")
        self._load_banned_ips()

        # 动态消息路由表 (表驱动分发模式，支持现场演示与答辩动态扩展)
        self.handlers: Dict[str, HandlerFunc] = {}
        self._register_default_handlers()

    def _load_banned_ips(self) -> None:
        """从 JSON 文件加载持久化的 IP 黑名单"""
        if os.path.exists(self.banned_ips_file):
            try:
                with open(self.banned_ips_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.banned_ips = set(data) if isinstance(data, list) else set()
                logger.info(f"Loaded {len(self.banned_ips)} banned IPs from firewall storage")
            except Exception as e:
                logger.error(f"Failed to load banned IPs: {e}")

    def _save_banned_ips(self) -> None:
        """将 IP 黑名单落盘持久化至 JSON 文件"""
        try:
            with open(self.banned_ips_file, "w", encoding="utf-8") as f:
                json.dump(list(self.banned_ips), f, indent=2)
        except Exception as e:
            logger.error(f"Failed to save banned IPs: {e}")

    def ban_ip(self, ip: str) -> None:
        """将指定 IP 加入防火墙黑名单并落盘"""
        self.banned_ips.add(ip)
        self._save_banned_ips()
        logger.warning(f"[FIREWALL] Banned IP: {ip}")

    def unban_ip(self, ip: str) -> None:
        """从防火墙黑名单移除指定 IP 并落盘"""
        self.banned_ips.discard(ip)
        self._save_banned_ips()
        logger.info(f"[FIREWALL] Unbanned IP: {ip}")

    def register_handler(self, msg_type: str, func: HandlerFunc) -> None:
        """
        动态注册或覆盖特定消息类型的处理函数 (面向插件化与考试答辩现场扩展)。
        
        参数:
            msg_type: 消息枚举或自定义类型标识
            func: 异步处理函数，入参为 (server, session, msg)
        """
        self.handlers[msg_type] = func
        logger.info(f"Registered handler for message type: {msg_type}")

    def _register_default_handlers(self) -> None:
        """注册内置协议的所有默认业务处理器。"""
        self.handlers[MessageType.LOGIN.value] = self._handle_login
        self.handlers[MessageType.REGISTER.value] = self._handle_login
        self.handlers[MessageType.RECONNECT.value] = self._handle_reconnect
        self.handlers[MessageType.LOGOUT.value] = self._handle_logout
        self.handlers[MessageType.PING.value] = self._handle_ping
        self.handlers[MessageType.LOBBY_LIST.value] = self._handle_lobby_list
        self.handlers[MessageType.CREATE_ROOM.value] = self._handle_create_room
        self.handlers[MessageType.JOIN_ROOM.value] = self._handle_join_room
        self.handlers[MessageType.LEAVE_ROOM.value] = self._handle_leave_room
        self.handlers[MessageType.CHAT_WORLD.value] = self._handle_chat_world
        self.handlers[MessageType.CHAT_ROOM.value] = self._handle_chat_room
        self.handlers[MessageType.CHAT_PRIVATE.value] = self._handle_chat_private
        self.handlers[MessageType.CHAT_RECALL.value] = self._handle_chat_recall
        self.handlers[MessageType.CHAT_TYPING.value] = self._handle_chat_typing
        self.handlers[MessageType.GAME_START.value] = self._handle_game_start
        self.handlers[MessageType.BUZZ_CLAIM.value] = self._handle_buzz_claim
        self.handlers[MessageType.BUZZ_ANSWER.value] = self._handle_buzz_answer
        self.handlers[MessageType.GAME_REPLAY_REQ.value] = self._handle_game_replay
        self.handlers[MessageType.ADMIN_ACTION.value] = self._handle_admin_action
        self.handlers[MessageType.CUSTOM_ACTION.value] = self._handle_custom_action
        self.handlers[MessageType.VOICE_JOIN.value] = self._handle_voice_join
        self.handlers[MessageType.VOICE_LEAVE.value] = self._handle_voice_leave
        self.handlers[MessageType.VOICE_SIGNAL.value] = self._handle_voice_signal
        self.handlers[MessageType.VOICE_STATE.value] = self._handle_voice_state
        self.handlers[MessageType.PROFILE_GET.value] = self._handle_profile_get
        self.handlers[MessageType.PROFILE_UPDATE.value] = self._handle_profile_update
        self.handlers[MessageType.FRIEND_LIST.value] = self._handle_friend_list
        self.handlers[MessageType.FRIEND_REQUEST.value] = self._handle_friend_request
        self.handlers[MessageType.FRIEND_RESPOND.value] = self._handle_friend_respond
        self.handlers[MessageType.FRIEND_DELETE.value] = self._handle_friend_delete
        self.handlers[MessageType.FRIEND_BLOCK.value] = self._handle_friend_block
        self.handlers[MessageType.FRIEND_UNBLOCK.value] = self._handle_friend_unblock
        self.handlers[MessageType.FRIEND_REMARK.value] = self._handle_friend_remark
        self.handlers[MessageType.ROOM_INVITE.value] = self._handle_room_invite
        self.handlers[MessageType.CHAT_HISTORY_REQ.value] = self._handle_chat_history_req

    async def start(self) -> None:
        """
        启动 TCP 服务器并开启后台周期巡检协程。
        """
        self._running = True
        self._server = await asyncio.start_server(self._handle_connection, self.host, self.port)
        self._heartbeat_task = asyncio.create_task(self._monitor_loop(), name="server-monitor")
        addrs = ", ".join(str(sock.getsockname()) for sock in self._server.sockets)
        logger.info(f"Multiplayer Game & Chat Server listening on {addrs}")

    async def stop(self) -> None:
        """
        优雅停机 (Graceful Shutdown)。
        注销后台巡查协程、停止接受新连接并逐一释放存量活跃会话。
        """
        self._running = False
        if self._heartbeat_task and not self._heartbeat_task.done():
            self._heartbeat_task.cancel()
        if self._server:
            self._server.close()
            await self._server.wait_closed()
        # 关闭所有活跃的客户端会话
        for session in list(self.room_manager.sessions_by_token.values()):
            await session.close()
        logger.info("Server stopped.")

    async def _handle_connection(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """
        单条底层原始 TCP 连接的处理主协程 (Connection Lifecycle Worker)。
        
        【网络 I/O 状态机与错误恢复机制】:
        1. 初始化属于当前物理连接的 StreamFramer 分帧器。
        2. 异步循环调用 `reader.read(4096)`，收到 b'' 表示对端正常四次挥手关闭 (EOF)。
        3. 遇到超大包 (OversizedPacketError) 或格式损坏 (MalformedPacketError)，
           主动向客户端写入错误状态帧并立刻跳出循环关闭连接，防止慢速/恶意攻击。
        4. 对完整提取的每一帧解析为 Message 对象，递交给 `_dispatch_message` 路由分发。
        5. 连接异常断开或读到 EOF 时进入 finally 块：
           若连接已绑定 session，触发 `detach_connection()` 保留会话进入重连宽限期，
           并在其所在房间广播 USER_OFFLINE 状态。
        """
        peer = writer.get_extra_info("peername")
        client_ip = peer[0] if peer else "0.0.0.0"
        logger.info(f"Incoming TCP connection from {peer}")

        # 禁用 Nagle 算法以消除微小报文延迟
        sock = writer.get_extra_info("socket")
        if sock:
            try:
                import socket as sys_socket
                sock.setsockopt(sys_socket.IPPROTO_TCP, sys_socket.TCP_NODELAY, 1)
            except Exception:
                pass

        # 网络传输层防火墙 IP 黑名单快速熔断拦截 (Anti-DDoS / Firewall)
        if client_ip in self.banned_ips:
            logger.warning(f"[FIREWALL] Dropped TCP connection from banned IP: {client_ip}")
            err_frame = make_error("", 403, f"Your IP [{client_ip}] is banned by the server firewall").to_frame()
            try:
                writer.write(err_frame)
                await writer.drain()
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
            return

        framer = StreamFramer()
        current_session: Optional[ClientSession] = None

        try:
            while self._running:
                chunk = await reader.read(4096)
                if not chunk:
                    # 对端发送 FIN 报文断开连接 (TCP Connection EOF)
                    logger.info(f"Connection EOF from {peer}")
                    break

                try:
                    framer.feed_data(chunk)
                except OversizedPacketError as e:
                    logger.error(f"Oversized packet from {peer}: {e}")
                    err_frame = make_error("", 413, str(e)).to_frame()
                    writer.write(err_frame)
                    await writer.drain()
                    break
                except MalformedPacketError as e:
                    logger.error(f"Malformed framing from {peer}: {e}")
                    err_frame = make_error("", 400, str(e)).to_frame()
                    writer.write(err_frame)
                    await writer.drain()
                    break

                # 循环从分帧器缓冲区中弹出所有已就绪的应用层帧 (处理单次 read 包含多帧的粘包情况)
                while True:
                    try:
                        payload = framer.pop_frame()
                    except (OversizedPacketError, MalformedPacketError) as e:
                        logger.error(f"Protocol framing error from {peer}: {e}")
                        err_frame = make_error("", 400, str(e)).to_frame()
                        writer.write(err_frame)
                        await writer.drain()
                        payload = None
                        break

                    if payload is None:
                        # 当前缓冲区中已无完整帧 (半包等待后续字节到达)
                        break

                    try:
                        msg = Message.from_frame_payload(payload)
                    except MalformedPacketError as e:
                        logger.error(f"Invalid JSON message payload from {peer}: {e}")
                        err_frame = make_error("", 400, str(e)).to_frame()
                        writer.write(err_frame)
                        await writer.drain()
                        continue

                    # 若该连接尚未记录 session，但报文中携带有 session_id，尝试自动恢复关联
                    if not current_session and msg.session_id:
                        current_session = self.room_manager.get_session_by_token(msg.session_id)

                    # 触碰活跃时间戳，更新心跳保活
                    if current_session:
                        current_session.touch()

                    # 分发并处理该消息，若发生登录/重连可能返回新绑定的 session
                    new_session = await self._dispatch_message(reader, writer, current_session, msg)
                    if new_session is not None:
                        current_session = new_session

        except (ConnectionResetError, BrokenPipeError):
            logger.warning(f"Connection reset by peer {peer}")
        except Exception as e:
            logger.exception(f"Unexpected connection error from {peer}: {e}")
        finally:
            if current_session:
                # 进入优雅掉线宽限期：解除 TCP 句柄，保留会话数据
                await current_session.detach_connection()
                self._broadcast_user_status_to_friends(current_session.username, "offline")
                # 向所在房间广播用户暂时离线通知
                if current_session.current_room_id:
                    offline_msg = Message(
                        msg_type=MessageType.USER_OFFLINE,
                        data={
                            "username": current_session.username,
                            "room_id": current_session.current_room_id,
                            "grace_period": self.grace_period_sec
                        }
                    )
                    self.room_manager.broadcast_to_room(current_session.current_room_id, offline_msg, exclude_username=current_session.username)
            else:
                try:
                    writer.close()
                    await writer.wait_closed()
                except Exception:
                    pass
            logger.info(f"Connection closed for {peer}")

    async def _dispatch_message(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        session: Optional[ClientSession],
        msg: Message
    ) -> Optional[ClientSession]:
        """
        核心消息分发器 (Message Dispatcher with Idempotency & Auth Checks).
        
        【关键执行阶段】:
        1. 幂等性校验 (MIT 6.5840 Idempotency Check):
           若请求包含 request_id 且已被执行记录在 deduplicator 中，直接命中缓存并返还历史应答，杜绝重放副作用。
        2. 路由分派检查:
           从 handlers 注册表中检索对应处理函数，若未定义则返回 404 错误。
        3. 特殊握手阶段拦截:
           登录 (LOGIN) 与断线重连 (RECONNECT) 负责建立或换绑底层 socket 与 session，独立执行。
        4. 统一鉴权检查:
           除登录与重连外，其余所有请求必须要求已建立合法的 ClientSession，否则返回 401 Unauthorized。
        5. 异常安全兜底:
           捕获业务抛出的 InvalidStateError 返回对应语义状态码 (409)；捕获未预料异常返回 500，确保服务不崩溃。
        """
        req_id = msg.request_id

        # 1. 幂等性命中检查 (Idempotency Filter)
        if req_id and self.deduplicator.is_duplicate(req_id):
            cached_resp = self.deduplicator.get_cached_response(req_id)
            if cached_resp:
                logger.info(f"[IDEMPOTENCY] Returning cached response for duplicate request_id={req_id}")
                if session:
                    session.send_message(cached_resp)
                else:
                    writer.write(cached_resp.to_frame())
                    await writer.drain()
            return session

        # 2. 路由检索
        handler = self.handlers.get(msg.msg_type)
        if not handler:
            logger.warning(f"Unknown message type received: {msg.msg_type}")
            err_msg = make_error(req_id, 404, f"Unknown message type: {msg.msg_type}")
            if session:
                session.send_message(err_msg)
            else:
                writer.write(err_msg.to_frame())
                await writer.drain()
            return session

        # 3. 登录与重连特权处理 (初始化/绑定会话) 及网络层 PING 保活
        if msg.msg_type in (MessageType.LOGIN.value, MessageType.REGISTER.value):
            return await self._handle_login_direct(reader, writer, msg)
        elif msg.msg_type == MessageType.RECONNECT.value:
            return await self._handle_reconnect_direct(reader, writer, msg)
        elif msg.msg_type == MessageType.PING.value:
            pong = make_pong(req_id=req_id, session_id=session.session_id if session else "")
            if session:
                session.send_message(pong)
            else:
                writer.write(pong.to_frame())
                await writer.drain()
            return session

        # 4. 强制鉴权校验
        if not session:
            err_msg = make_error(req_id, 401, "Authentication required: please LOGIN first")
            writer.write(err_msg.to_frame())
            await writer.drain()
            return None

        # 4.5 应用层令牌桶限流与防恶意刷屏 (Token Bucket Rate Limiting & Anti-Spam)
        if self.rate_limit_enabled and msg.msg_type in {
            MessageType.CHAT_WORLD.value,
            MessageType.CHAT_ROOM.value,
            MessageType.CHAT_PRIVATE.value,
            MessageType.BUZZ_CLAIM.value,
            MessageType.BUZZ_ANSWER.value,
        }:
            allowed, is_spamming = session.check_rate_limit(cost=1.0)
            if not allowed:
                if is_spamming:
                    session.rate_limiter.reset_violations()
                    self.room_manager.mute_user(session.username, duration_sec=60)
                    warn_msg = f"用户 [{session.username}] 因短时间内高频恶意刷屏已被系统自动禁言 60 秒！"
                    self.room_manager.broadcast_announcement(warn_msg, channel="all", sender="安全守护系统")
                    err_msg = make_error(req_id, 429, "检测到高频恶意刷屏！您已被系统安全守护机制自动禁言 60 秒 (429 Too Many Requests)", session_id=session.session_id)
                    session.send_message(err_msg)
                    return session
                else:
                    err_msg = make_error(req_id, 429, "发言过于频繁，已被限流保护，请稍候片刻 (429 Too Many Requests)", session_id=session.session_id)
                    session.send_message(err_msg)
                    return session

        # 5. 执行具体业务逻辑
        try:
            await handler(self, session, msg)
        except ProtocolError as e:
            err_msg = make_error(req_id, e.code, e.message, session_id=session.session_id)
            session.send_message(err_msg)
        except Exception as e:
            logger.exception(f"Error handling message {msg.msg_type}: {e}")
            err_msg = make_error(req_id, 500, f"Internal server error: {str(e)}", session_id=session.session_id)
            session.send_message(err_msg)

        return session

    # ================= 业务处理器集合 (Handlers) =================

    async def _handle_login_direct(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        msg: Message
    ) -> Optional[ClientSession]:
        """
        处理用户登录与注册请求 (LOGIN / REGISTER Handler)。
        具备密码加盐哈希鉴权与 Cloudflare Turnstile 人机安全校验。
        创建新应用层会话、绑定网络连接，返回专属 session_id 与当前大厅快照。
        """
        req_id = msg.request_id
        username = msg.data.get("username", "").strip()
        password = msg.data.get("password", "")
        avatar = msg.data.get("avatar", "🦊")
        cf_token = msg.data.get("cf_token", "")
        is_register = (msg.msg_type == MessageType.REGISTER.value) or bool(msg.data.get("is_register", False))

        peer = writer.get_extra_info("peername")
        client_ip = peer[0] if peer else None

        # 1. Cloudflare Turnstile 人机安全审查
        # 前置独立门户 (REST /api/auth/login) 已完成严格人机审查，此处仅在携带有效 cf_token 时核验，绝不拦截已鉴权用户
        if cf_token and cf_token not in ("turnstile_disabled", "turnstile_offline_fallback"):
            ok, reason = verify_cloudflare_turnstile(cf_token, remote_ip=client_ip)
            if not ok:
                resp = make_error(req_id, 403, f"Cloudflare 人机安全审查未通过: {reason}")
                self.deduplicator.record(req_id, resp)
                writer.write(resp.to_frame())
                await writer.drain()
                return None

        # 2. 账号合规性与鉴权
        if not username:
            resp = make_error(req_id, 400, "Username cannot be empty")
            writer.write(resp.to_frame())
            await writer.drain()
            return None

        user_info = None
        if is_register:
            # 显式注册新用户
            if not password:
                resp = make_error(req_id, 400, "注册新账号必须提供密码 (长度至少 4 位)")
                self.deduplicator.record(req_id, resp)
                writer.write(resp.to_frame())
                await writer.drain()
                return None
            email = msg.data.get("email")
            email_code = msg.data.get("email_code")
            if email:
                from server.email_verifier import email_verifier
                v_ok, v_err = email_verifier.verify_code(email, email_code or "", purpose="register")
                if not v_ok:
                    resp = make_error(req_id, 400, v_err)
                    self.deduplicator.record(req_id, resp)
                    writer.write(resp.to_frame())
                    await writer.drain()
                    return None

            ok, err_msg, user_info = self.account_manager.register(
                username=username,
                password=password,
                avatar=avatar or "🦊",
                email=email
            )
            if not ok:
                resp = make_error(req_id, 400, err_msg)
                self.deduplicator.record(req_id, resp)
                writer.write(resp.to_frame())
                await writer.drain()
                return None
            logger.info(f"User account registered: {username}")
        else:
            # 用户登录
            user_raw = self.account_manager.get_user_raw(username)
            if user_raw and user_raw.get("password_hash"):
                # 针对已注册有密码保护的用户，必须提供密码并校验
                if not password:
                    resp = make_error(req_id, 401, f"用户 [{username}] 已设置密码，请输入密码登录")
                    self.deduplicator.record(req_id, resp)
                    writer.write(resp.to_frame())
                    await writer.drain()
                    return None
                ok, err_msg, user_info = self.account_manager.authenticate(username, password)
                if not ok:
                    resp = make_error(req_id, 401, err_msg)
                    self.deduplicator.record(req_id, resp)
                    writer.write(resp.to_frame())
                    await writer.drain()
                    return None
            elif user_raw:
                # 免密用户/访客账号：直接认证放行
                ok, err_msg, user_info = self.account_manager.authenticate(username, password or "")
            else:
                # 用户尚未建档：
                # 如果提供了密码，则贴心自动完成注册；
                # 如果未提供密码 (向后兼容已有测试用例与测试机器人)，作为访客自动建档
                if password:
                    ok, err_msg, user_info = self.account_manager.register(
                        username=username,
                        password=password,
                        avatar=avatar or "🦊"
                    )
                    if not ok:
                        resp = make_error(req_id, 400, err_msg)
                        self.deduplicator.record(req_id, resp)
                        writer.write(resp.to_frame())
                        await writer.drain()
                        return None
                    logger.info(f"Auto-registered user account on first login: {username}")
                else:
                    ok, err_msg, user_info = self.account_manager.register_guest(
                        username=username,
                        avatar=avatar or "🦊"
                    )
        final_avatar = avatar
        if user_info and user_info.get("avatar"):
            final_avatar = user_info["avatar"]

        try:
            existing_sess = self.room_manager.sessions_by_username.get(username)
            if existing_sess:
                # 用户使用密码成功鉴权：无论此前会话是在线还是在宽限期内，直接无缝复用/接管会话
                session = existing_sess
                session.attach_connection(reader, writer)
                session.avatar = final_avatar
                logger.info(f"User '{username}' successfully re-claimed session (online={existing_sess.is_online}, session={session.session_id})")
            else:
                session = self.room_manager.create_session(username, avatar=final_avatar)
                session.attach_connection(reader, writer)
            resp_type = MessageType.REGISTER_RESP if is_register else MessageType.LOGIN_RESP
            resp = Message(
                msg_type=resp_type,
                request_id=req_id,
                session_id=session.session_id,
                data={
                    "code": 200,
                    "username": username,
                    "session_id": session.session_id,
                    "avatar": final_avatar,
                    "role": user_info.get("role", "player") if user_info else "player",
                    "lobby": self.room_manager.get_lobby_summary()
                }
            )
            self.deduplicator.record(req_id, resp)
            session.send_message(resp)
            self._broadcast_user_status_to_friends(username, "online")
            logger.info(f"User '{username}' authenticated & logged in (session={session.session_id})")
            return session
        except InvalidStateError as e:
            resp = make_error(req_id, e.code, e.message)
            self.deduplicator.record(req_id, resp)
            writer.write(resp.to_frame())
            await writer.drain()
            return None

    async def _handle_login(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """占位符：LOGIN 已在 _handle_login_direct 特化处理。"""
        pass

    async def _handle_reconnect_direct(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        msg: Message
    ) -> Optional[ClientSession]:
        """
        处理断线重连握手 (RECONNECT Handler)。
        
        【重连机制核心步骤】:
        1. 验证客户端提交的 session_id 是否存在于未超期的会话表中。
        2. 将当前新物理 TCP 连接重新挂载至该会话 (attach_connection)。
        3. 向所在房间广播 USER_ONLINE 通知，告知其他玩家该用户恢复连接。
        4. 回复 RECONNECT_RESP，包含恢复的房间信息、角色与得分。
        """
        req_id = msg.request_id
        session_id = msg.data.get("session_id", "").strip()

        session = self.room_manager.get_session_by_token(session_id)
        if not session:
            # 智能降级自愈：若携带了有效用户名，优先挂载已有会话或自动原地创建会话
            username = msg.data.get("username", "").strip()
            if username:
                try:
                    logger.info(f"Reconnection session {session_id} not found, checking existing session for '{username}'")
                    existing = self.room_manager.sessions_by_username.get(username)
                    if existing:
                        session = existing
                        session.attach_connection(reader, writer)
                    else:
                        session = self.room_manager.create_session(username)
                        session.attach_connection(reader, writer)
                    resp = Message(
                        msg_type=MessageType.LOGIN_RESP,
                        request_id=req_id,
                        session_id=session.session_id,
                        data={
                            "code": 200,
                            "username": username,
                            "session_id": session.session_id,
                            "avatar": session.avatar,
                            "message": "Session restored, automatically re-authenticated",
                            "lobby": self.room_manager.get_lobby_summary()
                        }
                    )
                    self.deduplicator.record(req_id, resp)
                    session.send_message(resp)
                    return session
                except Exception as ex:
                    logger.warning(f"Auto-fallback login failed for {username}: {ex}")

            resp = make_error(req_id, 401, "Session not found or expired")
            self.deduplicator.record(req_id, resp)
            writer.write(resp.to_frame())
            await writer.drain()
            return None

        # 重新绑定 TCP Socket 到原有逻辑会话
        session.attach_connection(reader, writer)
        room_info = None
        if session.current_room_id and session.current_room_id in self.room_manager.rooms:
            room = self.room_manager.rooms[session.current_room_id]
            room_info = room.to_dict()
            # 广播通知房间成员用户已重连回线
            online_msg = Message(
                msg_type=MessageType.USER_ONLINE,
                data={"username": session.username, "room_id": session.current_room_id}
            )
            self.room_manager.broadcast_to_room(session.current_room_id, online_msg, exclude_username=session.username)
        else:
            session.current_room_id = None

        resp = Message(
            msg_type=MessageType.RECONNECT_RESP,
            request_id=req_id,
            session_id=session.session_id,
            data={
                "code": 200,
                "message": "Reconnection successful",
                "username": session.username,
                "current_room": room_info,
                "role": session.role,
                "score": session.score
            }
        )
        self.deduplicator.record(req_id, resp)
        session.send_message(resp)
        self._broadcast_user_status_to_friends(session.username)
        logger.info(f"User '{session.username}' reconnected successfully to session {session_id}")
        return session

    async def _handle_reconnect(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """占位符：RECONNECT 已在 _handle_reconnect_direct 特化处理。"""
        pass

    async def _handle_logout(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        主动注销登录并释放资源 (LOGOUT Handler)。
        离开关联房间，向客户端响应成功，关闭会话并清理内存映射。
        """
        self.room_manager.leave_room(session)
        resp = make_success(msg.request_id, "Logged out", session_id=session.session_id)
        session.send_message(resp)
        await session.close()
        self.room_manager.sessions_by_token.pop(session.session_id, None)
        self.room_manager.sessions_by_username.pop(session.username, None)
        logger.info(f"User '{session.username}' logged out.")

    async def _handle_ping(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        心跳探测响应 (PING -> PONG Handler)。
        客户端定时发送 PING 保活，服务端回复 PONG 刷新活跃状态。
        """
        pong = make_pong(req_id=msg.request_id, session_id=session.session_id)
        session.send_message(pong)

    async def _handle_lobby_list(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        查询大厅房间与用户列表 (LOBBY_LIST Handler)。
        """
        summary = self.room_manager.get_lobby_summary()
        resp = Message(
            msg_type=MessageType.LOBBY_LIST_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data=summary
        )
        session.send_message(resp)

    async def _handle_create_room(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        创建新房间 (CREATE_ROOM Handler)。
        将当前用户提升为房主并加入房间，支持自定义指定房间号 (如 666)。
        """
        raw_name = msg.data.get("name", "").strip()
        if not raw_name or raw_name == "未命名擂台":
            raise InvalidStateError("创建房间失败：房间名称不能为空，请输入有效的房间名称！")
        room_name = raw_name
        custom_room_id = msg.data.get("room_id", "").strip() or None
        room = self.room_manager.create_room(name=room_name, owner_session=session, custom_room_id=custom_room_id)
        resp = Message(
            msg_type=MessageType.CREATE_ROOM_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={"code": 200, "room": room.to_dict(), "is_owner": True}
        )
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)
        self._broadcast_user_status_to_friends(session.username)
        logger.info(f"Room '{room.name}' ({room.room_id}) created by {session.username}")

    async def _handle_join_room(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        加入房间 (JOIN_ROOM Handler)。
        支持指定角色为选手 (player) 或观战者 (spectator)。
        默认仅加入已存在的房间；若房间不存在则返回明确的友好错误提示。
        """
        room_id = msg.data.get("room_id", "").strip()
        if not room_id:
            raise InvalidStateError("请输入要加入的房间号！")
        role = msg.data.get("role", "player").strip().lower()
        if role not in ("player", "spectator"):
            role = "player"
        auto_create = msg.data.get("auto_create", False)

        if auto_create:
            room, created = self.room_manager.join_or_create_room(room_id, session, role=role)
        else:
            room = self.room_manager.join_room(room_id, session, role=role)
            created = False

        resp = Message(
            msg_type=MessageType.JOIN_ROOM_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={"code": 200, "role": role, "room": room.to_dict(), "created": created}
        )
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)
        self._broadcast_user_status_to_friends(session.username)

        if not created:
            # 向房间内其余成员广播新成员加入事件
            join_broadcast = Message(
                msg_type=MessageType.USER_JOINED,
                data={"username": session.username, "role": role, "room_id": room.room_id}
            )
            room.broadcast(join_broadcast, exclude_username=session.username)
            logger.info(f"User {session.username} joined room {room.room_id} as {role}")
        else:
            logger.info(f"User {session.username} auto-created and entered room {room.room_id}")

    async def _handle_leave_room(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        退出当前房间 (LEAVE_ROOM Handler)。
        向原房间成员广播 USER_LEFT，并执行空房间回收或房主移交。
        """
        old_room_id = session.current_room_id
        room = self.room_manager.leave_room(session)
        resp = Message(
            msg_type=MessageType.LEAVE_ROOM_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={"code": 200, "left_room_id": old_room_id}
        )
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)
        self._broadcast_user_status_to_friends(session.username)

        if room and old_room_id:
            leave_broadcast = Message(
                msg_type=MessageType.USER_LEFT,
                data={"username": session.username, "room_id": old_room_id}
            )
            room.broadcast(leave_broadcast)
            voice_left = Message(
                msg_type=MessageType.VOICE_USER_LEFT,
                data={
                    "username": session.username,
                    "room_id": old_room_id,
                    "voice_participants": list(room.voice_participants.keys())
                }
            )
            room.broadcast_to_voice(voice_left)
        logger.info(f"User {session.username} left room {old_room_id}")

    async def _handle_chat_world(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        发送全服/世界大厅频道公共聊天广播 (CHAT_WORLD Handler)。
        无需加入特定房间，所有在线用户均可接收。
        支持文本、语音条、图片及引用回复等富媒体格式。
        """
        content = msg.data.get("content", "").strip()
        msg_type = msg.data.get("msg_type", "text")  # "text", "voice", "image"
        if not content and not msg.data.get("voice_data") and not msg.data.get("image_data"):
            return

        # 1. 禁言校验
        is_muted, remain = self.room_manager.is_muted(session.username)
        if is_muted:
            raise InvalidStateError(f"您当前已被管理员禁言，剩余 {int(remain)} 秒无法在世界频道发言")

        # 2. 敏感词审查过滤 (DFA Trie Tree)
        if content:
            content, hit_words, is_violation = self.censor_engine.process_text(
                content, username=session.username, channel="world"
            )
            if is_violation and self.censor_engine.mode == "block":
                raise InvalidStateError(f"世界频道消息已被系统拦截：包含违禁敏感词汇 [{', '.join(hit_words)}]")

        chat_msg = Message(
            msg_type=MessageType.CHAT_WORLD,
            request_id=msg.request_id,
            data={
                "msg_id": msg.data.get("msg_id") or msg.request_id,
                "channel": "world",
                "from": session.username,
                "role": session.role,
                "content": content,
                "msg_type": msg_type,
                "duration": msg.data.get("duration", 0),
                "voice_data": msg.data.get("voice_data"),
                "image_data": msg.data.get("image_data"),
                "reply_to": msg.data.get("reply_to"),
                "timestamp": time.time()
            }
        )
        self.deduplicator.record(msg.request_id, chat_msg)
        self.room_manager.broadcast_to_lobby(chat_msg)

    async def _handle_chat_room(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        发送群聊/房间内公共聊天广播 (CHAT_ROOM Handler)。
        支持微信级富文本、语音条、图片与引用回复。
        若用户不在房间且发送大厅内容，智能无缝分流至世界频道广播。
        """
        room_id = session.current_room_id
        if not room_id or room_id not in self.room_manager.rooms:
            # 友好无缝降级：若用户未在房间中，自动转为世界频道广播
            await self._handle_chat_world(server, session, msg)
            return

        content = msg.data.get("content", "").strip()
        msg_type = msg.data.get("msg_type", "text")
        if not content and not msg.data.get("voice_data") and not msg.data.get("image_data"):
            return

        # 1. 禁言校验
        is_muted, remain = self.room_manager.is_muted(session.username)
        if is_muted:
            raise InvalidStateError(f"您当前已被管理员禁言，剩余 {int(remain)} 秒无法在房间内发言")

        # 2. 敏感词审查过滤 (DFA Trie Tree)
        if content:
            content, hit_words, is_violation = self.censor_engine.process_text(
                content, username=session.username, channel=f"room_{room_id}"
            )
            if is_violation and self.censor_engine.mode == "block":
                raise InvalidStateError(f"房间聊天消息已被系统拦截：包含违规敏感词汇 [{', '.join(hit_words)}]")

        room = self.room_manager.rooms[room_id]
        chat_msg = Message(
            msg_type=MessageType.CHAT_ROOM,
            request_id=msg.request_id,
            data={
                "msg_id": msg.data.get("msg_id") or msg.request_id,
                "room_id": room_id,
                "from": session.username,
                "role": session.role,
                "content": content,
                "msg_type": msg_type,
                "duration": msg.data.get("duration", 0),
                "voice_data": msg.data.get("voice_data"),
                "image_data": msg.data.get("image_data"),
                "reply_to": msg.data.get("reply_to"),
                "timestamp": time.time()
            }
        )
        self.deduplicator.record(msg.request_id, chat_msg)
        room.broadcast(chat_msg)

    async def _handle_chat_private(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        发送私聊单播消息 (CHAT_PRIVATE Handler)。
        支持微信级点对点私聊、语音条、图片与引用回复、持久化与黑名单隐私拦截。
        """
        to_user = msg.data.get("to", "").strip()
        content = msg.data.get("content", "").strip()
        msg_type = msg.data.get("msg_type", "text")
        if not to_user:
            raise InvalidStateError("私聊消息必须指定接收人！")
        if not content and not msg.data.get("voice_data") and not msg.data.get("image_data"):
            raise InvalidStateError("发送消息内容不能为空！")

        # 0. 目标账号与社交隐私拦截 (黑名单与陌生人防打扰开关)
        recipient = self.room_manager.get_session_by_username(to_user)
        is_registered = self.account_manager.user_exists(to_user)
        if not is_registered and not recipient:
            raise InvalidStateError(f"未找到目标玩家 [{to_user}]，请核对昵称")

        if is_registered and self.account_manager.user_exists(session.username):
            can_chat, privacy_err = self.account_manager.can_chat_with(session.username, to_user)
            if not can_chat:
                raise InvalidStateError(privacy_err)

        # 1. 禁言校验
        is_muted, remain = self.room_manager.is_muted(session.username)
        if is_muted:
            raise InvalidStateError(f"您当前已被管理员禁言，剩余 {int(remain)} 秒无法发送私聊")

        # 2. 敏感词审查过滤 (DFA Trie Tree)
        if content:
            content, hit_words, is_violation = self.censor_engine.process_text(
                content, username=session.username, channel=f"private@{to_user}"
            )
            if is_violation and self.censor_engine.mode == "block":
                raise InvalidStateError(f"私聊消息已被系统拦截：包含违规敏感词汇 [{', '.join(hit_words)}]")

        msg_id = msg.data.get("msg_id") or msg.request_id or f"msg-{uuid.uuid4().hex[:12]}"
        now = time.time()
        payload = {
            "msg_id": msg_id,
            "from": session.username,
            "to": to_user,
            "content": content,
            "msg_type": msg_type,
            "duration": msg.data.get("duration", 0),
            "voice_data": msg.data.get("voice_data"),
            "image_data": msg.data.get("image_data"),
            "reply_to": msg.data.get("reply_to"),
            "timestamp": now
        }

        # 3. 持久化存储私聊记录
        self.account_manager.save_private_message(
            from_user=session.username,
            to_user=to_user,
            content=content,
            msg_id=msg_id,
            timestamp=now
        )

        # 4. 若接收方当前在线，通过实时信道推送
        recipient = self.room_manager.get_session_by_username(to_user)
        if recipient and recipient.is_online:
            priv_envelope = Message(
                msg_type=MessageType.CHAT_PRIVATE,
                request_id=msg.request_id,
                data=payload
            )
            recipient.send_message(priv_envelope)

        resp = make_success(msg.request_id, f"私信已成功发送给 [{to_user}]", extra={"payload": payload}, session_id=session.session_id)
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)

    async def _handle_chat_recall(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        消息撤回处理 (CHAT_RECALL Handler - 仿微信 2 分钟撤回机制)。
        广播通知群聊、世界频道或私聊对象删除/更新对应 msg_id 消息条目。
        """
        msg_id = msg.data.get("msg_id")
        channel = msg.data.get("channel", "world")  # "world", "room", "private"
        to_user = msg.data.get("to")
        room_id = session.current_room_id

        recall_msg = Message(
            msg_type=MessageType.CHAT_RECALL,
            data={
                "msg_id": msg_id,
                "from": session.username,
                "channel": channel,
                "timestamp": time.time()
            }
        )

        if channel == "world":
            self.room_manager.broadcast_to_lobby(recall_msg)
        elif channel == "private" and to_user:
            recipient = self.room_manager.get_session_by_username(to_user)
            if recipient:
                recipient.send_message(recall_msg)
            session.send_message(recall_msg)
        elif room_id and room_id in self.room_manager.rooms:
            self.room_manager.rooms[room_id].broadcast(recall_msg)
        else:
            self.room_manager.broadcast_to_lobby(recall_msg)

        resp = make_success(msg.request_id, "Message recalled", session_id=session.session_id)
        session.send_message(resp)

    async def _handle_chat_typing(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        正在输入状态提示 (CHAT_TYPING Handler)。
        单播向目标私聊用户发送输入态提示。
        """
        to_user = msg.data.get("to")
        if to_user:
            recipient = self.room_manager.get_session_by_username(to_user)
            if recipient:
                typing_msg = Message(
                    msg_type=MessageType.CHAT_TYPING,
                    data={"from": session.username, "is_typing": msg.data.get("is_typing", True)}
                )
                recipient.send_message(typing_msg)

    async def _handle_game_start(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        房主发起开启抢答比赛 (GAME_START Handler)。
        校验权限（仅房主可开赛）、检验房间人数（至少 2 人）、重置房间引擎题库，并广播公布第一道抢答题。
        """
        room_id = session.current_room_id
        if not room_id or room_id not in self.room_manager.rooms:
            raise InvalidStateError("您当前未加入任何房间，无法发起抢答竞赛")

        room = self.room_manager.rooms[room_id]
        if room.owner_username != session.username:
            raise InvalidStateError(f"只有房主 ({room.owner_username}) 才能发起抢答竞赛！")

        # 统计在场有效参与者 (包括选手与在场成员)
        total_participants = max(len(room.players), len(room.get_all_members()))

        if total_participants < 2:
            raise InvalidStateError("房间内至少需要 2 名选手才能开启抢答竞赛！可通过右上角【+AI 对战机器人】添加练习伙伴一同竞技。")

        room.game_engine.start_game()
        next_q = room.game_engine.next_round()
        if not next_q:
            raise InvalidStateError("题库暂无可供比赛的考题")

        # 向房间内所有成员广播首道题目
        q_payload = {
            **next_q,
            "round_idx": room.game_engine.current_round_idx,
            "time_limit_sec": room.game_engine.buzz_timeout_sec
        }
        q_msg = Message(msg_type=MessageType.QUIZ_QUESTION, data=q_payload)
        room.broadcast(q_msg)
        asyncio.create_task(self._buzz_timeout_watcher(room, room.game_engine.current_round_idx))

        resp = make_success(msg.request_id, "Quiz game started", session_id=session.session_id)
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)

    async def _handle_buzz_claim(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        处理选手抢答请求 (BUZZ_CLAIM Handler)。
        
        【并发竞态仲裁】:
        调用底层原子锁仲裁方法 claim_buzz。
        若胜出，广播 BUZZ_RESULT 锁定全场抢答权，倒计时作答；
        若落后或违规，单独向该选手返回错误提示。
        """
        room_id = session.current_room_id
        if not room_id or room_id not in self.room_manager.rooms:
            raise InvalidStateError("您当前不在房间中，无法抢答")

        room = self.room_manager.rooms[room_id]
        success, winner_or_msg = await room.game_engine.claim_buzz(session.username, session.role)

        if success:
            # 广播抢答成功锁定事件 (兼容 buzzed_by 与 winner 字段)
            broadcast_msg = Message(
                msg_type=MessageType.BUZZ_RESULT,
                data={
                    "buzzed_by": session.username,
                    "winner": session.username,
                    "status": "locked",
                    "answer_time_limit": room.game_engine.answer_timeout_sec,
                    "message": f"选手 {session.username} 率先抢答！请在 10 秒内作答。"
                }
            )
            self.deduplicator.record(msg.request_id, broadcast_msg)
            room.broadcast(broadcast_msg)
            # 启动作答超时守护协程 (10秒内未提交作答自动判负并推进下一轮)
            asyncio.create_task(self._answer_timeout_watcher(room, room.game_engine.current_round_idx, session.username))
        else:
            resp = make_error(msg.request_id, 400, winner_or_msg, session_id=session.session_id)
            self.deduplicator.record(msg.request_id, resp)
            session.send_message(resp)

    async def _handle_buzz_answer(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        处理抢答选手的作答选项提交 (BUZZ_ANSWER Handler)。
        判定正误、增减积分，广播 ANSWER_RESULT 结算数据，并在 3 秒后自动推进下一题。
        """
        room_id = session.current_room_id
        if not room_id or room_id not in self.room_manager.rooms:
            raise InvalidStateError("您当前不在房间中，无法作答")

        answer = msg.data.get("answer", "").strip()
        room = self.room_manager.rooms[room_id]

        success, result_dict = await room.game_engine.submit_answer(session.username, answer)
        if success:
            broadcast_data = {
                **result_dict,
                "answerer": session.username,
                "buzzed_by": session.username,
                "user_answer": answer,
                "submitted_answer": answer,
                "score_delta": result_dict.get("delta", 10 if result_dict.get("is_correct") else -5),
                "scores": room.game_engine.get_scoreboard()
            }
            broadcast_msg = Message(
                msg_type=MessageType.ANSWER_RESULT,
                data=broadcast_data
            )
            self.deduplicator.record(msg.request_id, broadcast_msg)
            room.broadcast(broadcast_msg)

            # 启动非阻塞延迟调度协程，在 3 秒展示后自动过渡至下一题或宣告比赛结束
            asyncio.create_task(self._auto_advance_round(room))
        else:
            resp = make_error(msg.request_id, 400, result_dict.get("error", "作答失败"), session_id=session.session_id)
            self.deduplicator.record(msg.request_id, resp)
            session.send_message(resp)

    async def _buzz_timeout_watcher(self, room: Room, round_idx: int) -> None:
        """题目公布后无人抢答超时守护 (15 秒)。"""
        await asyncio.sleep(room.game_engine.buzz_timeout_sec)
        if room.room_id not in self.room_manager.rooms:
            return
        if room.game_engine.current_round_idx == round_idx and room.game_engine.state == GameState.QUESTION_ACTIVE:
            logger.info(f"Quiz round {round_idx + 1} in room {room.room_id} timed out with no buzz.")
            res = room.game_engine.skip_or_timeout_round()
            timeout_msg = Message(
                msg_type=MessageType.ANSWER_RESULT,
                data={
                    **res,
                    "answerer": None,
                    "buzzed_by": None,
                    "user_answer": "无人抢答",
                    "correct_answer": res.get("correct_answer", ""),
                    "is_correct": False,
                    "score_delta": 0,
                    "scores": room.game_engine.get_scoreboard()
                }
            )
            room.broadcast(timeout_msg)
            asyncio.create_task(self._auto_advance_round(room))

    async def _answer_timeout_watcher(self, room: Room, round_idx: int, claimant: str) -> None:
        """选手抢答锁定后作答超时守护 (10 秒)。"""
        await asyncio.sleep(room.game_engine.answer_timeout_sec + 0.5)
        if room.room_id not in self.room_manager.rooms:
            return
        if room.game_engine.current_round_idx == round_idx and room.game_engine.state == GameState.BUZZ_LOCKED and room.game_engine.buzzed_by == claimant:
            logger.info(f"Quiz claimant {claimant} in room {room.room_id} timed out answering.")
            success, result_dict = await room.game_engine.submit_answer(claimant, "TIMEOUT")
            if success:
                timeout_msg = Message(
                    msg_type=MessageType.ANSWER_RESULT,
                    data={
                        **result_dict,
                        "answerer": claimant,
                        "buzzed_by": claimant,
                        "user_answer": "作答超时",
                        "correct_answer": result_dict.get("correct_answer", ""),
                        "is_correct": False,
                        "score_delta": -5,
                        "scores": room.game_engine.get_scoreboard()
                    }
                )
                room.broadcast(timeout_msg)
                asyncio.create_task(self._auto_advance_round(room))

    async def _auto_advance_round(self, room: Room) -> None:
        """
        回合过渡计时器：等待 3 秒后推进题目或广播 GAME_OVER 终局排行榜。
        """
        await asyncio.sleep(3.0)
        if room.room_id not in self.room_manager.rooms:
            return

        next_q = room.game_engine.next_round()
        if next_q:
            q_payload = {
                **next_q,
                "round_idx": room.game_engine.current_round_idx,
                "time_limit_sec": room.game_engine.buzz_timeout_sec
            }
            q_msg = Message(msg_type=MessageType.QUIZ_QUESTION, data=q_payload)
            room.broadcast(q_msg)
            asyncio.create_task(self._buzz_timeout_watcher(room, room.game_engine.current_round_idx))
        else:
            # 全部题目解答完毕，广播终局结算事件
            scoreboard = room.game_engine.get_scoreboard()
            champion = scoreboard[0]["username"] if scoreboard else "全员参与"
            # 记录对战统计 (总场次自增、胜场统计与战力积分累加)
            for entry in scoreboard:
                u_name = entry.get("username")
                if u_name:
                    sc = entry.get("score", 0)
                    is_win = (u_name == champion and sc > 0)
                    self.account_manager.record_battle_stats(u_name, is_win=is_win, score_delta=sc)
                    self._broadcast_user_status_to_friends(u_name)

            over_msg = Message(
                msg_type=MessageType.GAME_OVER,
                data={
                    "message": "抢答竞赛圆满结束！",
                    "champion": champion,
                    "final_scores": scoreboard,
                    "final_scoreboard": scoreboard
                }
            )
            room.broadcast(over_msg)

    async def _handle_game_replay(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        获取对局历史回放记录 (GAME_REPLAY_REQ Handler)。
        支持前端查看每轮的详细答题事件、抢答人、耗时与积分演变。
        """
        room_id = session.current_room_id
        if not room_id or room_id not in self.room_manager.rooms:
            raise InvalidStateError("您当前未加入任何房间，无法获取对局复盘！")

        room = self.room_manager.rooms[room_id]
        history = room.game_engine.get_replay_history()
        resp = Message(
            msg_type=MessageType.GAME_REPLAY_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={"room_id": room_id, "rounds": history}
        )
        session.send_message(resp)

    async def _handle_custom_action(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        通用可扩展动作处理器 (用于课程考核答辩时演示协议灵活性与动态扩展能力)。
        """
        action = msg.data.get("action", "default")
        resp = make_success(
            msg.request_id,
            f"Custom action '{action}' executed successfully",
            extra={"echo": msg.data},
            session_id=session.session_id
        )
        session.send_message(resp)

    async def _handle_admin_action(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        管理控制台指令统一处理器 (ADMIN_ACTION Handler)。
        支持房间解散、成员强制踢出、全局禁言/解禁、全服广播公告、敏感词策略调整与词库增删。
        """
        action = msg.data.get("action", "")
        payload = msg.data.get("payload", {})

        result: Dict[str, Any] = {"action": action, "success": True}

        if action == "disband_room":
            room_id = payload.get("room_id")
            reason = payload.get("reason", "管理员强制解散了该房间")
            room = self.room_manager.disband_room(room_id, reason=reason)
            if not room:
                raise InvalidStateError(f"未找到房间 #{room_id}！")
            result["room_id"] = room_id
            result["message"] = f"房间 {room_id} 已成功强制解散"

        elif action == "kick_user":
            room_id = payload.get("room_id")
            username = payload.get("username")
            reason = payload.get("reason", "您已被管理员移出房间")
            ok = self.room_manager.kick_user(room_id, username, reason=reason)
            if not ok:
                raise InvalidStateError(f"将用户 '{username}' 移出房间 #{room_id} 失败！")
            result["username"] = username
            result["room_id"] = room_id
            result["message"] = f"用户 {username} 已被移出房间 {room_id}"

        elif action == "mute_user":
            username = payload.get("username")
            duration_sec = int(payload.get("duration", 300))
            if not username:
                raise InvalidStateError("禁言操作必须指定目标用户名！")
            expire_at = self.room_manager.mute_user(username, duration_sec)
            result["username"] = username
            result["duration"] = duration_sec
            result["expire_at"] = expire_at
            result["message"] = f"用户 '{username}' 已被禁言 {duration_sec} 秒"

        elif action == "unmute_user":
            username = payload.get("username")
            if not username:
                raise InvalidStateError("解禁操作必须指定目标用户名！")
            self.room_manager.unmute_user(username)
            result["username"] = username
            result["message"] = f"用户 '{username}' 已解除禁言"

        elif action == "get_muted_users":
            result["muted_users"] = self.room_manager.get_muted_users()

        elif action == "broadcast":
            content = payload.get("content", "").strip()
            channel = payload.get("channel", "all")
            if not content:
                raise InvalidStateError("全网广播内容不能为空！")
            count = self.room_manager.broadcast_announcement(content, channel=channel, sender=session.username or "系统管理员")
            result["delivered_count"] = count
            result["channel"] = channel
            result["message"] = f"公告已发送至 {channel} 频道，触达 {count} 人"

        elif action == "get_censor_stats":
            result["stats"] = self.censor_engine.get_stats()

        elif action == "set_censor_mode":
            mode = payload.get("mode")
            if mode not in ("mask", "block", "audit"):
                raise InvalidStateError(f"不支持的敏感词审核模式: {mode}，支持 mask/block/audit")
            self.censor_engine.mode = mode
            result["mode"] = mode
            result["message"] = f"敏感词审查策略已切换为: {mode}"

        elif action == "get_censor_words":
            category = payload.get("category")
            result["words"] = self.censor_engine.get_all_words(category=category)
            result["categories"] = self.censor_engine.categories

        elif action == "add_censor_word":
            word = payload.get("word", "").strip()
            category = payload.get("category", "general")
            if not word:
                raise InvalidStateError("敏感词内容不能为空！")
            ok = self.censor_engine.add_word(word, category)
            result["word"] = word
            result["category"] = category
            result["added"] = ok
            result["message"] = f"敏感词 '{word}' 添加成功" if ok else f"敏感词 '{word}' 已存在"

        elif action == "remove_censor_word":
            word = payload.get("word", "").strip()
            if not word:
                raise InvalidStateError("敏感词内容不能为空！")
            ok = self.censor_engine.remove_word(word)
            result["word"] = word
            result["removed"] = ok
            result["message"] = f"敏感词 '{word}' 移除成功" if ok else f"敏感词 '{word}' 不存在"

        elif action == "test_censor":
            text = payload.get("text", "")
            result["test_result"] = self.censor_engine.test_text(text)

        elif action == "import_censor_words":
            words_input = payload.get("words_input")
            default_cat = payload.get("category", "general")
            imported, skipped = self.censor_engine.import_words(words_input, default_category=default_cat)
            result["imported_count"] = imported
            result["skipped_count"] = skipped
            result["total_words"] = self.censor_engine.word_count
            result["message"] = f"成功批量导入 {imported} 条敏感词 (跳过重复 {skipped} 条)"

        elif action == "export_censor_words":
            format_type = payload.get("format", "json")
            result["data"] = self.censor_engine.export_words(format_type)

        elif action == "get_censor_logs":
            limit = int(payload.get("limit", 50))
            result["logs"] = self.censor_engine.get_audit_logs(limit=limit)

        elif action == "get_rooms_detail":
            result["rooms"] = self.room_manager.get_detailed_rooms()
            result["summary"] = self.room_manager.get_lobby_summary()

        elif action == "get_banned_ips":
            result["banned_ips"] = sorted(list(self.banned_ips))

        elif action == "ban_ip":
            ip = payload.get("ip", "").strip()
            if not ip:
                raise InvalidStateError("封禁 IP 地址不能为空！")
            self.banned_ips.add(ip)
            self._save_banned_ips()
            # 驱逐并断开来自该 IP 的存量活跃客户端
            for s in list(self.room_manager.sessions_by_token.values()):
                if s.client_ip == ip:
                    asyncio.create_task(s.close())
            result["ip"] = ip
            result["banned_ips"] = sorted(list(self.banned_ips))
            result["message"] = f"IP [{ip}] 已成功加入网络防火墙黑名单并阻断关联连接"

        elif action == "unban_ip":
            ip = payload.get("ip", "").strip()
            if not ip:
                raise InvalidStateError("解封 IP 地址不能为空！")
            self.banned_ips.discard(ip)
            self._save_banned_ips()
            result["ip"] = ip
            result["banned_ips"] = sorted(list(self.banned_ips))
            result["message"] = f"IP [{ip}] 已从网络防火墙黑名单解除"

        elif action == "get_questions":
            bank = get_question_bank()
            result["questions"] = bank.get_all()

        elif action == "add_question":
            q_text = payload.get("question", "").strip()
            options = payload.get("options", [])
            answer = payload.get("answer", "").strip().upper()
            category = payload.get("category", "综合知识")
            if not q_text or len(options) < 2 or not answer:
                raise InvalidStateError("添加题目格式错误：题目内容、至少2个选项以及正确答案均为必填项！")
            bank = get_question_bank()
            new_q = bank.add_question(q_text, options, answer, category=category)
            result["question"] = new_q
            result["message"] = f"新题目添加成功 (ID: {new_q['id']})"

        elif action == "delete_question":
            qid = int(payload.get("id", 0))
            bank = get_question_bank()
            ok = bank.delete_question(qid)
            result["deleted"] = ok
            result["id"] = qid
            result["message"] = f"题目 ID {qid} 已删除" if ok else f"未找到题目 ID {qid}"

        elif action == "import_questions":
            bank = get_question_bank()
            imported, skipped = bank.import_questions(payload.get("questions_input"))
            result["imported_count"] = imported
            result["skipped_count"] = skipped
            result["total_questions"] = len(bank.get_all())
            result["message"] = f"成功批量导入 {imported} 道题目 (跳过重复/格式异常 {skipped} 道)"

        elif action == "set_rate_limit":
            if "enabled" in payload:
                self.rate_limit_enabled = bool(payload["enabled"])
            if "burst" in payload:
                self.rate_limit_burst = float(payload["burst"])
            if "rate" in payload:
                self.rate_limit_rate = float(payload["rate"])
            result["rate_limit"] = {
                "enabled": self.rate_limit_enabled,
                "burst": self.rate_limit_burst,
                "rate": self.rate_limit_rate
            }
            result["message"] = f"限流配置已更新: enabled={self.rate_limit_enabled}, burst={self.rate_limit_burst}, rate={self.rate_limit_rate}/s"

        elif action == "get_rate_limit":
            result["rate_limit"] = {
                "enabled": self.rate_limit_enabled,
                "burst": self.rate_limit_burst,
                "rate": self.rate_limit_rate
            }

        else:
            raise InvalidStateError(f"未知的管理操作指令: {action}")

        resp = Message(
            msg_type=MessageType.ADMIN_ACTION_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data=result
        )
        session.send_message(resp)

    # ================= Discord 实时语音通信与信令 (Discord Voice & WebRTC) =================

    async def _handle_voice_join(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        处理用户加入房间语音频道请求 (VOICE_JOIN Handler)。
        对标 Discord 房间语音频道架构，登记进入该房间的语音 Mesh 网络。
        """
        room_id = msg.data.get("room_id") or session.current_room_id
        if not room_id or room_id not in self.room_manager.rooms:
            raise InvalidStateError("您尚未加入任何房间，无法开启语音通话！请先进入对战房间")

        room = self.room_manager.rooms[room_id]
        peers = room.join_voice(session)

        # 响应当前用户其语音初始化参数与对端选手列表
        resp = Message(
            msg_type=MessageType.VOICE_JOIN_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={
                "room_id": room_id,
                "room_name": room.name,
                "peers": peers,
                "voice_participants": list(room.voice_participants.keys()),
                "count": len(room.voice_participants)
            }
        )
        session.send_message(resp)

        # 向语音频道已有成员广播新成员入场，触发 WebRTC 协商握手
        joined_notice = Message(
            msg_type=MessageType.VOICE_USER_JOINED,
            data={
                "username": session.username,
                "room_id": room_id,
                "voice_participants": list(room.voice_participants.keys()),
                "count": len(room.voice_participants)
            }
        )
        room.broadcast_to_voice(joined_notice, exclude_username=session.username)
        self._broadcast_user_status_to_friends(session.username)
        logger.info(f"User {session.username} joined voice channel in room {room_id}. Existing peers: {peers}")

    async def _handle_voice_leave(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        处理用户离开房间语音频道请求 (VOICE_LEAVE Handler)。
        """
        room_id = msg.data.get("room_id") or session.current_room_id
        if room_id and room_id in self.room_manager.rooms:
            room = self.room_manager.rooms[room_id]
            room.leave_voice(session.username)
            left_notice = Message(
                msg_type=MessageType.VOICE_USER_LEFT,
                data={
                    "username": session.username,
                    "room_id": room_id,
                    "voice_participants": list(room.voice_participants.keys()),
                    "count": len(room.voice_participants)
                }
            )
            room.broadcast_to_voice(left_notice)

        resp = Message(
            msg_type=MessageType.VOICE_LEAVE_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={"status": "left", "room_id": room_id}
        )
        session.send_message(resp)
        self._broadcast_user_status_to_friends(session.username)
        logger.info(f"User {session.username} left voice channel in room {room_id}")

    async def _handle_voice_signal(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        WebRTC P2P 信令点对点中继 (VOICE_SIGNAL Handler)。
        转发 Offer, Answer 和 ICE Candidates，建立低延迟高保真 Opus 语音直连。
        """
        target_username = msg.data.get("target_user")
        signal = msg.data.get("signal")
        signal_type = msg.data.get("signal_type")
        sdp = msg.data.get("sdp")
        candidate = msg.data.get("candidate")
        room_id = msg.data.get("room_id") or session.current_room_id

        if isinstance(signal, dict):
            signal_type = signal_type or signal.get("type")
            sdp = sdp or signal.get("sdp")
            candidate = candidate or signal.get("candidate")
        else:
            signal = {
                "type": signal_type,
                "sdp": sdp,
                "candidate": candidate
            }

        if not target_username:
            return

        target_session = self.room_manager.get_session_by_username(target_username)
        if not target_session or not target_session.is_online:
            logger.debug(f"Target voice peer '{target_username}' not online for signaling")
            return

        # 点对点精准路由信令报文
        relay_msg = Message(
            msg_type=MessageType.VOICE_SIGNAL,
            data={
                "from": session.username,
                "from_user": session.username,
                "target_user": target_username,
                "signal": signal,
                "signal_type": signal_type,
                "sdp": sdp,
                "candidate": candidate,
                "room_id": room_id
            }
        )
        target_session.send_message(relay_msg)

    async def _handle_voice_state(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        用户语音状态同步 (VOICE_STATE Handler)。
        广播静音 (Mute)、闭麦 (Deafen) 以及 VAD 正在说话 (is_speaking) 状态。
        """
        room_id = msg.data.get("room_id") or session.current_room_id
        if not room_id or room_id not in self.room_manager.rooms:
            return

        room = self.room_manager.rooms[room_id]
        state_msg = Message(
            msg_type=MessageType.VOICE_STATE,
            data={
                "username": session.username,
                "room_id": room_id,
                "is_speaking": bool(msg.data.get("is_speaking", False)),
                "is_muted": bool(msg.data.get("is_muted", False)),
                "is_deafened": bool(msg.data.get("is_deafened", False))
            }
        )
        room.broadcast_to_voice(state_msg, exclude_username=session.username)

    # ================= 后台周期巡检协程 (Background Monitor) =================

    async def _monitor_loop(self) -> None:
        """
        后台系统巡检循环 (每 5 秒周期执行)。
        
        【三大巡检任务】:
        1. 心跳超时扫描 (Heartbeat Idle Check):
           检查所有在线会话的空闲时间 (now - last_active_time)。
           若超出 heartbeat_timeout_sec (15s)，判定连接已成为无响应僵尸连接或网络静默中断，
           主动断开其 TCP 连接，保留 session 进入 60s 重连宽限期，并广播 USER_OFFLINE。
        2. 宽限期超时清理 (Session Grace Period GC):
           调用 room_manager.cleanup_expired_sessions() 回收超时未重连的垃圾会话。
        3. 幂等去重表滑动窗口过期清理 (Deduplicator TTL Eviction):
           淘汰 deduplicator 中超过 300 秒的过期请求记录，控制内存容量。
        """
        while self._running:
            try:
                await asyncio.sleep(5.0)
                now = time.time()

                # 1. 扫描在线会话的心跳超时
                for session in list(self.room_manager.sessions_by_username.values()):
                    if session.is_online:
                        idle_time = now - session.last_active_time
                        if idle_time > self.heartbeat_timeout_sec:
                            logger.warning(
                                f"User {session.username} heartbeat timeout (idle {idle_time:.1f}s > {self.heartbeat_timeout_sec}s). "
                                f"Detaching connection."
                            )
                            await session.detach_connection()
                            if session.current_room_id:
                                offline_msg = Message(
                                    msg_type=MessageType.USER_OFFLINE,
                                    data={
                                        "username": session.username,
                                        "room_id": session.current_room_id,
                                        "grace_period": self.grace_period_sec
                                    }
                                )
                                self.room_manager.broadcast_to_room(session.current_room_id, offline_msg, exclude_username=session.username)

                # 2. 清理超时未重连的失效会话
                await self.room_manager.cleanup_expired_sessions()

                # 3. 清理过期的幂等缓存记录
                self.deduplicator.cleanup_expired()

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.exception(f"Error in server monitor loop: {e}")

    # ==========================================
    # 在线状态广播与好友社交路由 (Status Broadcast & Social Handlers)
    # ==========================================

    def _get_user_online_status(self, username: str) -> Tuple[str, Optional[Dict[str, Any]]]:
        """计算用户的精准实时状态 ("online", "offline", "in_game", "in_voice") 与所在房间快照"""
        sess = self.room_manager.sessions_by_username.get(username)
        if not sess or not sess.is_online:
            return "offline", None

        room_id = sess.current_room_id
        if not room_id or room_id not in self.room_manager.rooms:
            return "online", None

        room = self.room_manager.rooms[room_id]
        room_info = {"room_id": room.room_id, "room_name": room.name}

        if username in room.voice_participants:
            return "in_voice", room_info
        elif room.game_engine and room.game_engine.is_active:
            return "in_game", room_info
        else:
            return "online", room_info

    def _broadcast_user_status_to_friends(self, username: str, override_status: Optional[str] = None) -> None:
        """向所有在线好友实时广播当前用户的状态变更"""
        try:
            status, room_info = self._get_user_online_status(username)
            if override_status:
                status = override_status

            u_data = self.account_manager.get_user_raw(username)
            if not u_data:
                return

            friends = u_data.get("friends", {})
            for friend_name in friends.keys():
                f_sess = self.room_manager.sessions_by_username.get(friend_name)
                if f_sess and f_sess.is_online:
                    notify_msg = Message(
                        msg_type=MessageType.USER_STATUS_CHANGE,
                        data={
                            "username": username,
                            "status": status,
                            "current_room": room_info,
                            "timestamp": time.time()
                        }
                    )
                    f_sess.send_message(notify_msg)
        except Exception as e:
            logger.debug(f"Error broadcasting user status for {username}: {e}")

    async def _handle_profile_get(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        获取玩家个人主页资料 (PROFILE_GET Handler)。
        支持查看本人或任意玩家主页，依隐私设置脱敏，并附带实时在线状态与常驻房间入口。
        """
        target_username = msg.data.get("username", "").strip() or session.username
        status, room_info = self._get_user_online_status(target_username)
        profile = self.account_manager.get_profile(
            target_username=target_username,
            requester_username=session.username,
            online_status=status,
            current_room=room_info
        )
        if not profile:
            raise InvalidStateError(f"未找到玩家 [{target_username}] 的个人主页资料")

        resp = Message(
            msg_type=MessageType.PROFILE_GET_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={"profile": profile, **profile}
        )
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)

    async def _handle_profile_update(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        更新个人主页资料、形象头像、主题配色与隐私设置 (PROFILE_UPDATE Handler)。
        若包含昵称修改，执行查重名并级联同步会话、房间及好友索引。
        """
        # 1. 处理昵称修改
        new_nickname = msg.data.get("new_nickname")
        if new_nickname and new_nickname.strip() and new_nickname.strip() != session.username:
            new_clean = new_nickname.strip()
            ok, err = self.account_manager.update_nickname(session.username, new_clean)
            if not ok:
                raise InvalidStateError(err)

            old_username = session.username
            session.username = new_clean
            # 同步 room_manager 会话映射
            self.room_manager.sessions_by_username.pop(old_username, None)
            self.room_manager.sessions_by_username[new_clean] = session

            # 同步房间内成员映射
            if session.current_room_id and session.current_room_id in self.room_manager.rooms:
                room = self.room_manager.rooms[session.current_room_id]
                if old_username in room.players:
                    room.players[new_clean] = room.players.pop(old_username)
                if old_username in room.spectators:
                    room.spectators[new_clean] = room.spectators.pop(old_username)
                if room.owner_username == old_username:
                    room.owner_username = new_clean
                if old_username in room.voice_participants:
                    room.voice_participants[new_clean] = room.voice_participants.pop(old_username)

            self._broadcast_user_status_to_friends(new_clean)

        # 2. 处理头像同步更新
        new_avatar = msg.data.get("avatar")
        if new_avatar:
            session.avatar = new_avatar
            if session.current_room_id and session.current_room_id in self.room_manager.rooms:
                room = self.room_manager.rooms[session.current_room_id]
                if session.username in room.players:
                    room.players[session.username].avatar = new_avatar

        # 3. 更新资料与隐私字段
        ok, ret_msg, updated_profile = self.account_manager.update_profile(session.username, msg.data)
        if not ok:
            raise InvalidStateError(ret_msg)

        status, room_info = self._get_user_online_status(session.username)
        full_prof = self.account_manager.get_profile(session.username, session.username, online_status=status, current_room=room_info)

        resp = Message(
            msg_type=MessageType.PROFILE_UPDATE_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={"profile": full_prof, "message": "个人主页资料更新成功"}
        )
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)

    async def _handle_friend_list(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        获取当前用户的好友全景快照 (FRIEND_LIST Handler)。
        返回好友列表（包含实时在线状态与所在房间）、待处理好友申请与黑名单。
        """
        overview = self.account_manager.get_friends_overview(session.username, online_sessions=self.room_manager.sessions_by_username)
        for f in overview.get("friends", []):
            f_name = f["username"]
            st, r_info = self._get_user_online_status(f_name)
            f["online_status"] = st
            f["current_room"] = r_info

        resp = Message(
            msg_type=MessageType.FRIEND_LIST_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data=overview
        )
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)

    async def _handle_friend_request(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        发起好友申请 (FRIEND_REQUEST Handler)。
        校验防刷屏、上限与黑名单拦截，并在接收方在线时实时推送 FRIEND_REQUEST_NOTIFY 弹窗通知。
        """
        to_username = (msg.data.get("to_username") or msg.data.get("target_username") or "").strip()
        message = (msg.data.get("message") or msg.data.get("verify_msg") or "请求添加您为好友").strip()
        if not to_username:
            raise InvalidStateError("请输入需要添加的好友昵称或账号")

        ok, ret_msg = self.account_manager.send_friend_request(
            from_user=session.username,
            to_user=to_username,
            message=message
        )
        if not ok:
            raise InvalidStateError(ret_msg)

        # 实时推送通知给在线的被申请人
        target_sess = self.room_manager.sessions_by_username.get(to_username)
        if target_sess and target_sess.is_online:
            notify_envelope = Message(
                msg_type=MessageType.FRIEND_REQUEST_NOTIFY,
                data={
                    "from_username": session.username,
                    "from_user": session.username,
                    "avatar": session.avatar,
                    "from_avatar": session.avatar,
                    "message": message or "请求添加您为好友",
                    "verify_msg": message or "请求添加您为好友",
                    "timestamp": time.time(),
                    "created_at": time.time()
                }
            )
            target_sess.send_message(notify_envelope)

        resp = Message(
            msg_type=MessageType.FRIEND_REQUEST_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={"message": "好友申请已发送", "detail": ret_msg, "to_username": to_username, "target_username": to_username, "success": True}
        )
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)

    async def _handle_friend_respond(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        处理好友申请 (FRIEND_RESPOND Handler)。
        支持同意 (agree) 或拒绝 (reject)。同意后双向建立好友关系并实时同步在线状态。
        """
        from_username = (msg.data.get("from_username") or msg.data.get("from_user") or "").strip()
        action = (msg.data.get("action") or "agree").strip().lower()
        if not from_username:
            raise InvalidStateError("好友申请信息缺失，处理失败")

        ok, ret_msg = self.account_manager.respond_friend_request(
            username=session.username,
            from_username=from_username,
            action=action
        )
        if not ok:
            raise InvalidStateError(ret_msg)

        if action in ("agree", "accept"):
            # 实时通知发件人申请已通过
            from_sess = self.room_manager.sessions_by_username.get(from_username)
            if from_sess and from_sess.is_online:
                from_sess.send_message(Message(
                    msg_type=MessageType.FRIEND_RESPOND_RESP,
                    data={
                        "message": f"[{session.username}] 同意了您的好友申请，你们已成为好友！",
                        "action": "agree",
                        "from_username": session.username,
                        "from_user": session.username,
                        "success": True
                    }
                ))
            self._broadcast_user_status_to_friends(session.username)
            self._broadcast_user_status_to_friends(from_username)
        else:
            from_sess = self.room_manager.sessions_by_username.get(from_username)
            if from_sess and from_sess.is_online:
                from_sess.send_message(Message(
                    msg_type=MessageType.FRIEND_RESPOND_RESP,
                    data={
                        "message": f"[{session.username}] 拒绝了您的好友申请",
                        "action": "reject",
                        "from_username": session.username,
                        "from_user": session.username,
                        "success": True
                    }
                ))

        resp = Message(
            msg_type=MessageType.FRIEND_RESPOND_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={"message": ret_msg, "action": action, "from_username": from_username, "from_user": from_username, "success": True}
        )
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)

    async def _handle_friend_delete(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        解除好友关系 (FRIEND_DELETE Handler)。
        """
        target_username = msg.data.get("target_username", "").strip()
        if not target_username:
            raise InvalidStateError("请指定需要删除的好友昵称")

        ok, ret_msg = self.account_manager.delete_friend(session.username, target_username)
        if not ok:
            raise InvalidStateError(ret_msg)

        resp = Message(
            msg_type=MessageType.FRIEND_DELETE_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={"message": ret_msg, "target_username": target_username}
        )
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)

    async def _handle_friend_block(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        拉黑用户 (FRIEND_BLOCK Handler)。
        自动解除好友关系，屏蔽后续好友申请、私聊与进房邀请。
        """
        target_username = msg.data.get("target_username", "").strip()
        if not target_username:
            raise InvalidStateError("请指定需要拉黑的用户昵称")

        ok, ret_msg = self.account_manager.block_user(session.username, target_username)
        if not ok:
            raise InvalidStateError(ret_msg)

        resp = Message(
            msg_type=MessageType.FRIEND_BLOCK_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={"message": ret_msg, "target_username": target_username}
        )
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)

    async def _handle_friend_unblock(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        移出黑名单 (FRIEND_UNBLOCK Handler)。
        """
        target_username = msg.data.get("target_username", "").strip()
        if not target_username:
            raise InvalidStateError("请指定需要移出黑名单的用户昵称")

        ok, ret_msg = self.account_manager.unblock_user(session.username, target_username)
        if not ok:
            raise InvalidStateError(ret_msg)

        resp = Message(
            msg_type=MessageType.FRIEND_UNBLOCK_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={"message": ret_msg, "target_username": target_username}
        )
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)

    async def _handle_friend_remark(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        设置好友备注名 (FRIEND_REMARK Handler)。
        """
        target_username = (msg.data.get("target_username") or msg.data.get("friend_username") or "").strip()
        remark = msg.data.get("remark", "").strip()
        if not target_username:
            raise InvalidStateError("请指定需要设置备注的好友")

        ok, ret_msg = self.account_manager.set_friend_remark(session.username, target_username, remark)
        if not ok:
            raise InvalidStateError(ret_msg)

        resp = Message(
            msg_type=MessageType.FRIEND_REMARK_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={"message": ret_msg, "target_username": target_username, "remark": remark, "success": True}
        )
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)

    async def _handle_room_invite(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        邀请在线好友进入当前房间 (ROOM_INVITE Handler)。
        发送 ROOM_INVITE_NOTIFY 实时弹窗给受邀好友，受邀方点击接受直接进房。
        """
        target_username = (msg.data.get("target_username") or msg.data.get("friend_username") or "").strip()
        if not target_username:
            raise InvalidStateError("请指定需要邀请的好友")

        room_id = msg.data.get("room_id") or session.current_room_id
        if not room_id or room_id not in self.room_manager.rooms:
            raise InvalidStateError("您当前尚未进入任何房间，无法发起入房邀请！")

        room = self.room_manager.rooms[room_id]

        # 检查是否被对方拉黑
        can_chat, _ = self.account_manager.can_chat_with(session.username, target_username)
        if not can_chat:
            raise InvalidStateError("入房邀请发送失败：对方已开启隐私拦截或已拉黑")

        target_sess = self.room_manager.sessions_by_username.get(target_username)
        if not target_sess or not target_sess.is_online:
            raise InvalidStateError(f"好友 [{target_username}] 当前不在线或离线")

        if target_sess.current_room_id == room_id:
            raise InvalidStateError(f"好友 [{target_username}] 已经在当前房间中了！")

        # 推送实时进房邀请通知
        invite_envelope = Message(
            msg_type=MessageType.ROOM_INVITE_NOTIFY,
            data={
                "from_username": session.username,
                "from_avatar": session.avatar,
                "room_id": room_id,
                "room_name": room.name,
                "timestamp": time.time()
            }
        )
        target_sess.send_message(invite_envelope)

        resp = Message(
            msg_type=MessageType.ROOM_INVITE_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={"message": f"已成功向 [{target_username}] 发送入房邀请！", "target_username": target_username, "room_id": room_id, "success": True}
        )
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)

    async def _handle_chat_history_req(self, server: 'Server', session: ClientSession, msg: Message) -> None:
        """
        拉取点对点私聊持久化历史记录 (CHAT_HISTORY_REQ Handler)。
        退出重进、换设备登录历史私聊还在。
        """
        target_username = (msg.data.get("target_username") or msg.data.get("target_user") or "").strip()
        limit = int(msg.data.get("limit", 50))
        if not target_username:
            raise InvalidStateError("请指定查询私聊历史的目标用户")

        history = self.account_manager.get_private_history(session.username, target_username, limit=limit)
        resp = Message(
            msg_type=MessageType.CHAT_HISTORY_RESP,
            request_id=msg.request_id,
            session_id=session.session_id,
            data={
                "target_username": target_username,
                "target_user": target_username,
                "history": history,
                "messages": history,
                "success": True
            }
        )
        self.deduplicator.record(msg.request_id, resp)
        session.send_message(resp)

