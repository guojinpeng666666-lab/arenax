"""
客户端应用层会话与连接生命周期管理模块 (Client Session & Connection Model).

【计算机网络与分布式系统核心知识点】:
1. 传输层连接与应用层会话解耦 (Transport Connection vs Application Session Decoupling):
   - 传输层 TCP 连接 (StreamReader / StreamWriter) 是瞬态的 (Transient)，极易受 WiFi 漫游、网络抖动等原因异常断开。
   - 应用层会话 (ClientSession) 是持久的 (Persistent)，通过服务端内存与全局 session_id 标识。
   - 断网宽限期 (Grace Period): TCP 断开后不立即销毁会话，而是进入休眠等待期 (默认 60s)。重连时重新绑定
     新 TCP Socket (attach_connection)，无缝恢复房间状态与积分，避免“断网即退赛”。
2. 慢客户端隔离与背压流量控制 (Slow Consumer Problem & Backpressure):
   - 采用有界发送队列 `asyncio.Queue(maxsize=100)`。
   - 当慢速网络客户端或恶意客户端不读取 socket 时，内核发送缓冲区与应用层队列将填满。
   - 通过 `send_message(drop_if_full=True)` 实行主动丢包/记录背压，防范无界队列内存无限膨胀导致 OOM (Out Of Memory)。
3. 离线环形缓冲与消息重放 (Offline Circular Buffer & Replay):
   - 采用定长双端队列 `collections.deque(maxlen=50)` 作为离线缓冲。
   - 断线期间产生的房间广播消息自动存入离线缓冲区；重连上线时立即批量重放，防止网络抖动错失答题进度与聊天。
4. 单一写者协程流水线 (Dedicated Single-Writer Coroutine):
   - 采用独立的工作协程 `_writer_loop` 串行化消费发送队列并调用 `await writer.drain()`。
   - 避免多协程并发写入同一个 StreamWriter 引发的数据交织与竞态破坏，同时借由 drain() 监听内核拥塞窗口。
"""

import asyncio
import logging
import time
import uuid
from typing import Optional, List, Deque, Tuple
from collections import deque

from protocol.messages import Message, MessageType
from protocol.framing import encode_frame

logger = logging.getLogger("server.session")


class TokenBucketRateLimiter:
    """
    令牌桶应用层限流与防刷屏控制器 (Token Bucket Rate Limiter).
    
    【计算机网络与安全机制】:
    1. 允许一定突发量 (Burst Capacity): 默认容量 5.0，支持用户短时间内连续发 2-3 条短句。
    2. 平滑补充速率 (Refill Rate): 每秒匀速补充 2.0 个令牌 (即单客户端平均速率限制为 2 条/秒)。
    3. 滑动窗口刷屏监测: 记录 5 秒内的限流违规事件。若 5 秒内超频违规达到 4 次，
       标记为恶意刷屏 (Spamming)，服务端将立即自动施加禁言制裁。
    """
    def __init__(self, capacity: float = 5.0, refill_rate: float = 2.0):
        self.capacity = float(capacity)
        self.refill_rate = float(refill_rate)
        self.tokens = float(capacity)
        self.last_refill = time.time()
        self.violations: Deque[float] = deque()

    def allow(self, cost: float = 1.0) -> Tuple[bool, bool]:
        """
        尝试消耗令牌并检测是否触发恶意刷屏。
        
        返回:
            (is_allowed, is_spamming)
            - is_allowed: True 表示消耗成功放行；False 表示当前无多余令牌需限流。
            - is_spamming: True 表示短时间内持续违规超频，构成恶意刷屏。
        """
        now = time.time()
        elapsed = now - self.last_refill
        self.last_refill = now
        self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_rate)

        if self.tokens >= cost:
            self.tokens -= cost
            return True, False

        # 消耗失败，记录一次限流违规事件
        self.violations.append(now)
        # 清理 5 秒前的过期违规时间戳
        while self.violations and (now - self.violations[0]) > 5.0:
            self.violations.popleft()

        is_spamming = len(self.violations) >= 4
        return False, is_spamming

    def reset_violations(self) -> None:
        """重置刷屏违规计数"""
        self.violations.clear()


class ClientSession:
    """
    客户端应用层会话实体。
    维护单一逻辑用户的生命周期、网络连接句柄、有界待发队列以及断网恢复缓冲。
    """
    def __init__(
        self,
        username: str,
        session_id: Optional[str] = None,
        max_queue_size: int = 100,
        max_offline_buffer: int = 50,
        grace_period_sec: float = 60.0,
        avatar: str = "🎮"
    ):
        """
        初始化客户端会话。
        
        参数:
            username: 用户登录昵称
            session_id: 会话唯一令牌 (未提供则自动生成随机 12 位十六进制 token)
            max_queue_size: 有界发送队列容量上限 (用于背压保护)
            max_offline_buffer: 离线消息缓冲最大容量 (用于断线恢复)
            grace_period_sec: 断网重连宽限时长 (秒)
            avatar: 用户专属头像
        """
        self.username = username
        self.avatar: str = avatar or "🎮"
        self.session_id = session_id or f"sess-{uuid.uuid4().hex[:12]}"
        self.current_room_id: Optional[str] = None  # 当前所在房间 ID (None 表示处于大厅)
        self.role: str = "player"  # 用户在当前房间的角色: "player"(选手) 或 "spectator"(观战者)
        self.score: int = 0        # 历史答题累计积分

        # 底层 TCP 网络连接套接字句柄 (瞬态)
        self.reader: Optional[asyncio.StreamReader] = None
        self.writer: Optional[asyncio.StreamWriter] = None
        self.client_ip: str = "0.0.0.0"
        self.client_port: int = 0

        # 在线与心跳状态追踪
        self.is_online: bool = False
        self.created_at: float = time.time()
        self.last_active_time: float = time.time()  # 最近一次收包/心跳时间戳，用于服务端超时扫描
        self.disconnected_at: Optional[float] = None  # 断线发生时间戳，用于宽限期倒计时
        self.grace_period_sec = grace_period_sec

        # 背压与流量控制队列 (Backpressure Management)
        self.max_queue_size = max_queue_size
        self.send_queue: asyncio.Queue[Message] = asyncio.Queue(maxsize=max_queue_size)
        self.writer_task: Optional[asyncio.Task] = None
        self.dropped_messages_count: int = 0  # 统计因背压触发丢弃的消息总数

        # 离线消息环形缓冲：在断网宽限期内暂存关键广播消息
        self.offline_buffer: Deque[Message] = deque(maxlen=max_offline_buffer)

        # 严格单调递增的出站消息序列号 (Monotonic Sequence Number)
        self._seq = 0

        # 应用层令牌桶限流与防刷屏控制器 (Token Bucket Rate Limiter)
        self.rate_limiter = TokenBucketRateLimiter(capacity=50.0, refill_rate=20.0)

    def check_rate_limit(self, cost: float = 1.0) -> Tuple[bool, bool]:
        """
        检查并消耗令牌。
        返回 (is_allowed, is_spamming)
        """
        return self.rate_limiter.allow(cost=cost)

    @property
    def is_grace_period_expired(self) -> bool:
        """
        检查断线用户是否已经超出重连宽限期。
        
        返回:
            True 表示已超时 (服务端应回收会话释放资源)，False 表示仍在有效宽限期内或当前在线。
        """
        if self.is_online or self.disconnected_at is None:
            return False
        return (time.time() - self.disconnected_at) > self.grace_period_sec

    def touch(self) -> None:
        """
        保活触碰：在收到客户端任意上行数据帧或 PING 心跳时更新活跃时间戳。
        """
        self.last_active_time = time.time()

    def attach_connection(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """
        将新建或重连的物理 TCP 连接绑定至本会话 (Attach Transport Connection)。
        
        【流程】:
        1. 绑定 reader/writer 句柄并更新对端 IP/Port。
        2. 切换在线标记为 True，清空断线时间戳。
        3. 启动专职后台写协程 `_writer_loop`。
        4. 自动向新连接重放离线期间积压在 `offline_buffer` 中的消息。
        """
        self.reader = reader
        self.writer = writer
        self.is_online = True
        self.disconnected_at = None
        self.last_active_time = time.time()

        peername = writer.get_extra_info("peername")
        if peername:
            self.client_ip, self.client_port = peername[0], peername[1]

        # 若写协程未在运行，则创建专用写协程工作循环
        if not (self.writer_task and not self.writer_task.done()):
            self.writer_task = asyncio.create_task(self._writer_loop(), name=f"writer-{self.username}")

        # 重放离线消息缓冲区中的积压报文 (Offline Replay)
        replay_count = len(self.offline_buffer)
        if replay_count > 0:
            logger.info(f"Replaying {replay_count} offline messages to reconnected user {self.username}")
            while self.offline_buffer:
                msg = self.offline_buffer.popleft()
                self.send_message(msg)

    async def detach_connection(self) -> None:
        """
        物理 TCP 连接断开时的分离处理 (Detach Transport Connection)。
        
        【原理】:
        标记在线状态为 False，记录断线时间戳开启宽限期倒计时。
        优雅取消并等待写协程退出，关闭底层 socket。保留会话实体以供后续重连。
        """
        self.is_online = False
        self.disconnected_at = time.time()
        logger.warning(f"Connection detached for user {self.username} (session {self.session_id}). Grace period started.")

        if self.writer_task and not self.writer_task.done():
            self.writer_task.cancel()
            try:
                await self.writer_task
            except asyncio.CancelledError:
                pass
            self.writer_task = None

        if self.writer:
            try:
                self.writer.close()
                await self.writer.wait_closed()
            except Exception:
                pass
            self.writer = None
        self.reader = None

    def send_message(self, msg: Message, drop_if_full: bool = True) -> bool:
        """
        将待发送消息压入待发队列或离线缓冲区 (Queue Message with Backpressure)。
        
        【流量控制与背压机制 (Backpressure Handling)】:
        1. 递增单调序列号 seq，附加 session_id。
        2. 若用户当前处于断线状态，自动转存至 offline_buffer 供重连恢复。
        3. 若用户在线，尝试 put_nowait 入队。
        4. 若队列已满 (客户端读取迟缓或拥塞):
           - drop_if_full=True: 丢弃新报文并记录告警，保护服务端的内存不被拖垮。
           - drop_if_full=False: 丢弃队列头部的最老非关键消息，腾出空间入队最新关键指令。
        
        返回:
            bool: 消息是否成功入队或进入离线缓冲
        """
        self._seq += 1
        msg.seq = self._seq
        msg.session_id = self.session_id

        if not self.is_online:
            # 存入离线环形缓冲区，等待用户重连唤醒
            self.offline_buffer.append(msg)
            return True

        try:
            self.send_queue.put_nowait(msg)
            return True
        except asyncio.QueueFull:
            self.dropped_messages_count += 1
            logger.warning(
                f"[BACKPRESSURE] Send queue full for user {self.username} "
                f"(size={self.send_queue.qsize()}/{self.max_queue_size}, dropped={self.dropped_messages_count}). "
                f"Dropping message type={msg.msg_type}"
            )
            if not drop_if_full:
                # 驱逐队列头部的老消息为重要消息让路 (Head-of-Line Eviction)
                try:
                    _ = self.send_queue.get_nowait()
                    self.send_queue.put_nowait(msg)
                    return True
                except Exception:
                    return False
            return False

    async def _writer_loop(self) -> None:
        """
        后台专职写协程循环 (Worker Loop for Network Output).
        
        【设计思想】:
        从 `send_queue` 异步获取消息，将其使用 `StreamFramer` 打包成 4 字节前缀帧，
        写入底层 StreamWriter 并等待 `await self.writer.drain()`。
        `drain()` 将在操作系统的 TCP 发送缓冲区未溢出前挂起/恢复协程，
        完美实现传输层拥塞控制与应用层任务调度的联动反馈。
        """
        try:
            while self.is_online and self.writer:
                msg = await self.send_queue.get()
                try:
                    frame = msg.to_frame()
                    self.writer.write(frame)
                    await self.writer.drain()
                except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
                    break
                except Exception as e:
                    logger.error(f"Error writing to {self.username}: {e}")
                    break
                finally:
                    self.send_queue.task_done()
        except asyncio.CancelledError:
            pass
        finally:
            if self.writer_task is asyncio.current_task():
                self.is_online = False

    async def close(self) -> None:
        """
        彻底终结并注销该会话，释放所有的队列、任务和底层网络资源 (Complete Teardown).
        """
        self.is_online = False
        if self.writer_task and not self.writer_task.done():
            self.writer_task.cancel()
        if self.writer:
            try:
                self.writer.close()
                await self.writer.wait_closed()
            except Exception:
                pass
        self.reader = None
        self.writer = None
        self.offline_buffer.clear()
        # 清空残留的待发消息队列
        while not self.send_queue.empty():
            try:
                self.send_queue.get_nowait()
                self.send_queue.task_done()
            except Exception:
                break

