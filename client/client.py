"""
异步 TCP 聊天与多人抢答客户端核心引擎 (Asyncio TCP Game Client Core).

【计算机网络与异步编程核心技术点】:
1. 全双工通信与请求-应答 Future 关联模式 (Full-Duplex RPC with Request Correlation):
   - TCP 是全双工字节流通道，客户端既要主动发起带响应的请求 (如 login, create_room)，又要随时被动接收服务端的异步推送广播 (如 CHAT_ROOM, QUIZ_QUESTION)。
   - 通过 `_pending_requests: Dict[str, asyncio.Future[Message]]` 字典实现“请求-应答关联模式”：发送请求时在字典中注册 Future，后台接收协程收到对应 request_id 的应答时调用 `fut.set_result(msg)` 唤醒等待协程。
2. 观察者事件发布-订阅模式 (Observer / Pub-Sub Event Dispatching):
   - 提供 `add_listener(msg_type, callback)` 机制，将不同业务事件解耦。
   - 界面层 (CLI 或 GUI) 可自由监听 QUIZ_QUESTION、BUZZ_RESULT 等事件并驱动 UI 局部重绘。
3. 应用层自动保活心跳循环 (Client-Side Heartbeat Loop):
   - 启动独立协程 `_heartbeat_loop`，每 5 秒自动构造 PING 帧上报服务端，防止 NAT 路由器超时断连或被服务端判定为闲置僵尸连接。
4. 无缝断线重连恢复 (Seamless Session Resumption):
   - 客户端断开连接时保留 `session_id` 令牌。
   - 重连时无需重复输入昵称，直接携带原有令牌发起 RECONNECT 握手，服务端自动恢复原有的房间席位、观战/选手角色及历史得分。
"""

import asyncio
import logging
import time
from typing import Optional, Dict, Any, Callable, Awaitable, List

from protocol.framing import StreamFramer
from protocol.messages import Message, MessageType, make_ping
from protocol.exceptions import ProtocolError, MalformedPacketError

logger = logging.getLogger("client.core")


class ChatClient:
    """
    异步 TCP 游戏聊天室与抢答大厅客户端。
    封装套接字 I/O、分帧编解码、请求-应答等待机制、后台心跳保活及高层业务 API。
    """
    def __init__(self, host: str = "127.0.0.1", port: int = 8888, heartbeat_interval: float = 5.0):
        """
        初始化客户端实例。
        
        参数:
            host: 目标服务器主机 IP 或域名
            port: 目标服务器 TCP 端口 (默认 8888)
            heartbeat_interval: 心跳包发送间隔 (秒)
        """
        self.host = host
        self.port = port
        self.heartbeat_interval = heartbeat_interval

        # 会话与身份凭据
        self.username: str = ""
        self.session_id: str = ""
        self.current_room_id: Optional[str] = None
        self.role: str = "player"  # "player" 或 "spectator"

        # 网络套接字与分帧器
        self.reader: Optional[asyncio.StreamReader] = None
        self.writer: Optional[asyncio.StreamWriter] = None
        self.framer = StreamFramer()

        # 状态标记
        self.is_connected = False
        self.is_logged_in = False

        # 后台工作协程任务句柄
        self._rx_task: Optional[asyncio.Task] = None
        self._heartbeat_task: Optional[asyncio.Task] = None

        # 请求-应答异步关联字典: request_id -> Future[Message]
        self._pending_requests: Dict[str, asyncio.Future[Message]] = {}

        # 消息类型事件监听器: msg_type -> List[Callable[[Message], Any]]
        self._listeners: Dict[str, List[Callable[[Message], Any]]] = {}

        # 全局消息捕获钩子 (用于 GUI/CLI 终端控制台打印实时流水)
        self.on_message_callback: Optional[Callable[[Message], Any]] = None

    def add_listener(self, msg_type: str, callback: Callable[[Message], Any]) -> None:
        """
        注册特定消息类型的事件回调函数 (发布-订阅模式)。
        
        参数:
            msg_type: 关心的消息类型 (如 MessageType.QUIZ_QUESTION.value)
            callback: 同步或异步回调函数，接收 msg 作为参数
        """
        self._listeners.setdefault(msg_type, []).append(callback)

    async def connect(self) -> None:
        """
        建立物理 TCP 连接并拉起后台接收与心跳协程。
        """
        if self.is_connected:
            return
        self.reader, self.writer = await asyncio.open_connection(self.host, self.port)
        self.is_connected = True
        self.framer.reset()

        # 启动后台解包与心跳任务
        self._rx_task = asyncio.create_task(self._receive_loop(), name=f"rx-{self.username or 'anon'}")
        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop(), name=f"hb-{self.username or 'anon'}")
        logger.info(f"Connected to {self.host}:{self.port}")

    async def disconnect(self) -> None:
        """
        关闭物理 TCP 连接，但保留内存中的 session_id 以供后续断线重连。
        """
        self.is_connected = False
        if self._heartbeat_task and not self._heartbeat_task.done():
            self._heartbeat_task.cancel()
        if self._rx_task and not self._rx_task.done():
            self._rx_task.cancel()

        if self.writer:
            try:
                self.writer.close()
                await self.writer.wait_closed()
            except Exception:
                pass
        self.reader = None
        self.writer = None
        logger.info("Disconnected from server.")

    async def send_message(self, msg: Message) -> None:
        """
        将消息信封打包成 4 字节前缀帧并通过 TCP 发送 (单向发送)。
        
        参数:
            msg: 待发送的 Message 对象
        """
        if not self.is_connected or not self.writer:
            raise ConnectionError("Client is not connected to server")
        if self.session_id and not msg.session_id:
            msg.session_id = self.session_id

        frame = msg.to_frame()
        self.writer.write(frame)
        await self.writer.drain()

    async def send_request(self, msg: Message, timeout: float = 5.0) -> Message:
        """
        双向 RPC 请求调用：发送请求并挂起等待对应 request_id 的响应帧。
        
        【设计模式 - Future 关联机制】:
        1. 在主循环中创建一个未完成的 asyncio.Future。
        2. 以 msg.request_id 为键登记入 `_pending_requests`。
        3. 发送数据帧后，通过 `asyncio.wait_for` 挂起当前协程等待结果或超时。
        4. 后台 `_receive_loop` 收到带相同 request_id 的应答帧后完成该 Future。
        
        参数:
            msg: 请求报文
            timeout: 超时等待时间 (秒，默认 5 秒)
            
        返回:
            Message: 服务端返回的响应报文
        """
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self._pending_requests[msg.request_id] = fut

        try:
            await self.send_message(msg)
            resp = await asyncio.wait_for(fut, timeout=timeout)
            return resp
        finally:
            self._pending_requests.pop(msg.request_id, None)

    async def _receive_loop(self) -> None:
        """
        后台网络流接收与解包工作循环 (Background Receiver Loop)。
        
        【分发流程】:
        1. 循环调用 `reader.read(4096)` 接收原始 TCP 字节分片。
        2. 送入 StreamFramer 执行 4 字节大端序长度前缀重组与粘包剥离。
        3. 反序列化为 Message 实体对象。
        4. 若 request_id 匹配到等待中的 Future，立即唤醒解除阻塞。
        5. 按 msg_type 触发已注册的监听器。
        6. 触发全局 `on_message_callback` 事件钩子。
        """
        try:
            while self.is_connected and self.reader:
                chunk = await self.reader.read(4096)
                if not chunk:
                    logger.warning("Server closed TCP connection (EOF).")
                    break

                self.framer.feed_data(chunk)

                for payload in self.framer.pop_all_frames():
                    try:
                        msg = Message.from_frame_payload(payload)
                    except MalformedPacketError as e:
                        logger.error(f"Received corrupted message: {e}")
                        continue

                    # 1. 唤醒匹配 request_id 的等待协程
                    req_id = msg.request_id
                    if req_id in self._pending_requests and not self._pending_requests[req_id].done():
                        self._pending_requests[req_id].set_result(msg)

                    # 2. 触发特定类型的消息监听回调
                    for cb in self._listeners.get(msg.msg_type, []):
                        try:
                            if asyncio.iscoroutinefunction(cb):
                                asyncio.create_task(cb(msg))
                            else:
                                cb(msg)
                        except Exception as e:
                            logger.exception(f"Error in message listener: {e}")

                    # 3. 触发全局消息监听钩子
                    if self.on_message_callback:
                        try:
                            if asyncio.iscoroutinefunction(self.on_message_callback):
                                asyncio.create_task(self.on_message_callback(msg))
                            else:
                                self.on_message_callback(msg)
                        except Exception as e:
                            logger.exception(f"Error in on_message_callback: {e}")

        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.warning(f"Error in receive loop: {e}")
        finally:
            self.is_connected = False

    async def _heartbeat_loop(self) -> None:
        """
        后台周期性心跳发送协程 (Heartbeat Worker).
        每隔 heartbeat_interval 秒向服务端发送 PING 帧保活。
        """
        try:
            while self.is_connected:
                await asyncio.sleep(self.heartbeat_interval)
                if self.is_connected and self.is_logged_in:
                    ping = make_ping(session_id=self.session_id)
                    try:
                        await self.send_message(ping)
                    except Exception:
                        break
        except asyncio.CancelledError:
            pass

    # ================= 业务层高级 API (High-Level API Methods) =================

    async def login(self, username: str, password: Optional[str] = None) -> Dict[str, Any]:
        """
        向服务器发起登录握手 (LOGIN)。
        成功后记录分配的 session_id 并置登录状态为 True。
        """
        data = {"username": username}
        if password is not None:
            data["password"] = password
        msg = Message(msg_type=MessageType.LOGIN, data=data)
        resp = await self.send_request(msg)
        if resp.msg_type == MessageType.ERROR.value:
            raise ProtocolError(resp.data.get("message", "Login failed"), code=resp.data.get("code", 400))

        self.username = username
        self.session_id = resp.data["session_id"]
        self.is_logged_in = True
        return resp.data

    async def reconnect(self, session_id: Optional[str] = None) -> Dict[str, Any]:
        """
        使用现有会话令牌发起断线重连 (RECONNECT)。
        恢复用户名、所在房间、积分与角色。
        """
        token = (session_id or self.session_id).strip("<>\"' ")
        if not token:
            raise ValueError("No session_id provided for reconnection")

        # 若当前连接已处于该 session 正常在线状态，直接返回成功快照
        if self.is_connected and self.is_logged_in and self.session_id == token:
            return {
                "code": 200,
                "message": "Already connected to this session",
                "username": self.username,
                "current_room": {"room_id": self.current_room_id, "name": self.current_room_id} if self.current_room_id else None,
                "role": self.role,
                "score": 0
            }

        if not self.is_connected:
            await self.connect()

        msg = Message(msg_type=MessageType.RECONNECT, data={"session_id": token})
        resp = await self.send_request(msg)
        if resp.msg_type == MessageType.ERROR.value:
            raise ProtocolError(resp.data.get("message", "Reconnect failed"), code=resp.data.get("code", 401))

        self.session_id = token
        self.username = resp.data.get("username", self.username)
        self.is_logged_in = True
        room = resp.data.get("current_room")
        if room:
            self.current_room_id = room.get("room_id")
            self.role = resp.data.get("role", "player")
        return resp.data

    async def get_lobby_list(self) -> Dict[str, Any]:
        """拉取大厅在线用户与全部房间列表。"""
        msg = Message(msg_type=MessageType.LOBBY_LIST)
        resp = await self.send_request(msg)
        return resp.data

    async def create_room(self, name: str) -> Dict[str, Any]:
        """创建指定名称的新房间，成为房主。"""
        msg = Message(msg_type=MessageType.CREATE_ROOM, data={"name": name})
        resp = await self.send_request(msg)
        if resp.msg_type == MessageType.ERROR.value:
            raise ProtocolError(resp.data.get("message", "Create room failed"))
        self.current_room_id = resp.data["room"]["room_id"]
        self.role = "player"
        return resp.data["room"]

    async def join_room(self, room_id: str, role: str = "player") -> Dict[str, Any]:
        """加入指定房间，可选角色为选手 (player) 或观战者 (spectator)。"""
        msg = Message(msg_type=MessageType.JOIN_ROOM, data={"room_id": room_id, "role": role})
        resp = await self.send_request(msg)
        if resp.msg_type == MessageType.ERROR.value:
            raise ProtocolError(resp.data.get("message", "Join room failed"))
        self.current_room_id = room_id
        self.role = role
        return resp.data["room"]

    async def leave_room(self) -> None:
        """离开当前所在房间返回大厅。"""
        if not self.current_room_id:
            return
        msg = Message(msg_type=MessageType.LEAVE_ROOM, data={"room_id": self.current_room_id})
        await self.send_request(msg)
        self.current_room_id = None
        self.role = "player"

    async def send_world_chat(self, content: str) -> None:
        """发送全服世界公共聊天广播。"""
        msg = Message(msg_type=MessageType.CHAT_WORLD, data={"content": content})
        await self.send_message(msg)

    async def send_room_chat(self, content: str) -> None:
        """在当前房间内发送公共聊天广播。"""
        if not self.current_room_id:
            raise ProtocolError("Cannot chat: not in any room")
        msg = Message(msg_type=MessageType.CHAT_ROOM, data={"content": content})
        await self.send_message(msg)

    async def send_private_chat(self, to_username: str, content: str) -> Message:
        """向指定用户发送单播私聊悄悄话。"""
        msg = Message(msg_type=MessageType.CHAT_PRIVATE, data={"to": to_username, "content": content})
        resp = await self.send_request(msg)
        return resp

    async def start_game(self) -> Message:
        """房主指令：启动房间内的答题比赛。"""
        msg = Message(msg_type=MessageType.GAME_START)
        resp = await self.send_request(msg)
        return resp

    async def claim_buzz(self, req_id: Optional[str] = None) -> None:
        """针对当前激活的题目触发抢答。"""
        msg = Message(msg_type=MessageType.BUZZ_CLAIM, request_id=req_id)
        await self.send_message(msg)

    async def submit_answer(self, answer: str, req_id: Optional[str] = None) -> None:
        """抢答成功后提交答题选项 (A/B/C/D)。"""
        msg = Message(msg_type=MessageType.BUZZ_ANSWER, request_id=req_id, data={"answer": answer})
        await self.send_message(msg)

    async def get_game_replay(self) -> List[Dict[str, Any]]:
        """向服务端请求当前房间的完整对局历史回放日志。"""
        msg = Message(msg_type=MessageType.GAME_REPLAY_REQ)
        resp = await self.send_request(msg)
        return resp.data.get("rounds", [])

    async def logout(self) -> None:
        """优雅注销登录并断开连接。"""
        if self.is_logged_in:
            try:
                msg = Message(msg_type=MessageType.LOGOUT)
                await self.send_request(msg, timeout=2.0)
            except Exception:
                pass
        self.is_logged_in = False
        await self.disconnect()

