"""
应用层通信协议报文定义与序列化规范 (Protocol Messages & Serialization)
=============================================================================
【计算机网络核心知识点 - 应用层信封模式 (Envelope Pattern)】
1. 统一报文信封 (Message Envelope)：
   任何发往网络的消息均封装在统一的 JSON 信封中，包含元数据头部与可变业务数据：
   - type: 消息类型枚举 (决定服务端的路由处理分支)
   - request_id: 客户端生成的全局唯一请求 ID (UUIDv4)，用于服务端强幂等去重 (Idempotency)
   - session_id: 用户登录后分发的全局持久会话 Token，用于 TCP 断网重连与状态自动恢复
   - seq: 单连接上的单调自增序号，用于辅助排查丢包与乱序
   - timestamp: 发送端 Unix 时间戳，用于端到端延迟测量
   - data: 具体的业务字典载荷
2. 编码转换流水线 (Serialization Pipeline)：
   Message 对象 <---> Python 字典 (dict) <---> JSON 字符串 <---> UTF-8 字节流 <---> 4 字节前缀 TCP 帧
"""

import json
import time
import uuid
from enum import Enum
from typing import Dict, Any, Optional
from .exceptions import MalformedPacketError
from .framing import encode_frame


class MessageType(str, Enum):
    """
    应用层通信动作与状态枚举 (Message Types)
    """
    # ==========================================
    # 1. 会话与连接生命周期 (Session Lifecycle)
    # ==========================================
    LOGIN = "LOGIN"                    # 客户端登录大厅请求
    LOGIN_RESP = "LOGIN_RESP"          # 登录响应 (返回会话 Token 与用户状态)
    REGISTER = "REGISTER"              # 用户账号注册请求
    REGISTER_RESP = "REGISTER_RESP"    # 用户账号注册响应
    RECONNECT = "RECONNECT"            # 断线重连请求 (携带历史 Token)
    RECONNECT_RESP = "RECONNECT_RESP"  # 断线重连响应 (恢复房间归属与补发未读消息)
    LOGOUT = "LOGOUT"                  # 主动登出
    LOGOUT_RESP = "LOGOUT_RESP"        # 登出响应
    PING = "PING"                      # 应用层心跳探测包
    PONG = "PONG"                      # 心跳应答包
    ERROR = "ERROR"                    # 通用错误响应 (携带错误码与提示)
    SUCCESS = "SUCCESS"                # 通用成功应答

    # ==========================================
    # 2. 大厅与房间路由管理 (Lobby & Rooms)
    # ==========================================
    LOBBY_LIST = "LOBBY_LIST"          # 查询所有房间及全服在线用户列表
    LOBBY_LIST_RESP = "LOBBY_LIST_RESP"# 大厅状态响应
    CREATE_ROOM = "CREATE_ROOM"        # 创建新房间请求 (房主身份)
    CREATE_ROOM_RESP = "CREATE_ROOM_RESP"
    JOIN_ROOM = "JOIN_ROOM"            # 加入房间 (可选角色: 玩家 player / 观战者 spectator)
    JOIN_ROOM_RESP = "JOIN_ROOM_RESP"
    LEAVE_ROOM = "LEAVE_ROOM"          # 退出房间返回大厅
    LEAVE_ROOM_RESP = "LEAVE_ROOM_RESP"
    ROOM_STATE = "ROOM_STATE"          # 房间完整状态同步 (成员、积分、当前游戏态)
    USER_JOINED = "USER_JOINED"        # 广播: 有新成员加入当前房间
    USER_LEFT = "USER_LEFT"            # 广播: 有成员离开当前房间
    USER_OFFLINE = "USER_OFFLINE"      # 广播: 房间成员掉线 (进入保留状态)
    USER_ONLINE = "USER_ONLINE"        # 广播: 房间成员重连上线

    # ==========================================
    # 3. 聊天与通信路由 (Chat & Messaging - WeChat Grade)
    # ==========================================
    CHAT_WORLD = "CHAT_WORLD"          # 全服/世界大厅广播发言
    CHAT_ROOM = "CHAT_ROOM"            # 房间/群聊公共广播发言
    CHAT_PRIVATE = "CHAT_PRIVATE"      # 点对点私信 (Whisper，精准单播路由)
    CHAT_RECALL = "CHAT_RECALL"        # 消息撤回 (仿微信 2 分钟内撤回)
    CHAT_TYPING = "CHAT_TYPING"        # 正在输入状态通知
    SYSTEM_NOTICE = "SYSTEM_NOTICE"    # 系统级通告或房间公告

    # ==========================================
    # 4. 互动抢答游戏引擎 (Buzz Quiz Game Engine)
    # ==========================================
    GAME_START = "GAME_START"          # 房主发起抢答比赛
    GAME_START_RESP = "GAME_START_RESP"
    QUIZ_QUESTION = "QUIZ_QUESTION"    # 广播试题题目及选项
    BUZZ_CLAIM = "BUZZ_CLAIM"          # 选手抢答申请 (服务端竞争互斥裁决)
    BUZZ_RESULT = "BUZZ_RESULT"        # 抢答裁决结果广播 (通知谁获得了独占作答权)
    BUZZ_ANSWER = "BUZZ_ANSWER"        # 独占作答者提交答案选项 (A/B/C/D)
    ANSWER_RESULT = "ANSWER_RESULT"    # 答案判决与得分公布广播
    GAME_OVER = "GAME_OVER"            # 比赛结束与终局排行榜
    GAME_REPLAY_REQ = "GAME_REPLAY_REQ"# 提高项: 查看历史回合答题回放
    GAME_REPLAY_RESP = "GAME_REPLAY_RESP"

    # ==========================================
    # 5. 管理控制台与内容安全审核 (Admin & Censorship)
    # ==========================================
    ADMIN_ACTION = "ADMIN_ACTION"              # 管理员操作指令 (房间管理、踢人、禁言、全局广播、词库配置等)
    ADMIN_ACTION_RESP = "ADMIN_ACTION_RESP"    # 管理员操作指令响应
    
    # ==========================================
    # 6. 动态扩展与插件指令 (Plugin Extensions)
    # ==========================================
    CUSTOM_ACTION = "CUSTOM_ACTION"    # 供答辩现场动态新增指令的统一挂载点

    # ==========================================
    # 7. Discord 实时语音通信与信令 (Discord WebRTC Voice & Signaling)
    # ==========================================
    VOICE_JOIN = "VOICE_JOIN"                  # 加入房间语音频道请求
    VOICE_JOIN_RESP = "VOICE_JOIN_RESP"        # 加入语音响应 (返回 peers)
    VOICE_LEAVE = "VOICE_LEAVE"                # 离开房间语音频道请求
    VOICE_LEAVE_RESP = "VOICE_LEAVE_RESP"      # 离开语音响应
    VOICE_SIGNAL = "VOICE_SIGNAL"              # WebRTC P2P Mesh 信令路由 (Offer / Answer / ICE Candidate)
    VOICE_STATE = "VOICE_STATE"                # 语音状态同步 (开麦/静音/闭麦/说话状态 VAD)
    VOICE_USER_JOINED = "VOICE_USER_JOINED"    # 广播: 有成员加入语音
    VOICE_USER_LEFT = "VOICE_USER_LEFT"        # 广播: 有成员离开语音

    # ==========================================
    # 8. 个人主页与好友社交系统 (Profile & Friends Social Network)
    # ==========================================
    PROFILE_GET = "PROFILE_GET"                # 查询玩家个人主页资料
    PROFILE_GET_RESP = "PROFILE_GET_RESP"
    PROFILE_UPDATE = "PROFILE_UPDATE"          # 修改本人的个人主页与隐私设置
    PROFILE_UPDATE_RESP = "PROFILE_UPDATE_RESP"
    FRIEND_LIST = "FRIEND_LIST"                # 获取好友列表、待处理申请与黑名单
    FRIEND_LIST_RESP = "FRIEND_LIST_RESP"
    FRIEND_REQUEST = "FRIEND_REQUEST"          # 发起好友申请
    FRIEND_REQUEST_RESP = "FRIEND_REQUEST_RESP"
    FRIEND_REQUEST_NOTIFY = "FRIEND_REQUEST_NOTIFY" # 实时推送好友申请给接收方
    FRIEND_RESPOND = "FRIEND_RESPOND"          # 处理好友申请 (agree 同意 / reject 拒绝)
    FRIEND_RESPOND_RESP = "FRIEND_RESPOND_RESP"
    FRIEND_DELETE = "FRIEND_DELETE"            # 删除好友关系
    FRIEND_DELETE_RESP = "FRIEND_DELETE_RESP"
    FRIEND_BLOCK = "FRIEND_BLOCK"              # 拉黑用户 (自动解除好友且阻断互动)
    FRIEND_BLOCK_RESP = "FRIEND_BLOCK_RESP"
    FRIEND_UNBLOCK = "FRIEND_UNBLOCK"          # 移出黑名单
    FRIEND_UNBLOCK_RESP = "FRIEND_UNBLOCK_RESP"
    FRIEND_REMARK = "FRIEND_REMARK"            # 设置好友备注名
    FRIEND_REMARK_RESP = "FRIEND_REMARK_RESP"
    ROOM_INVITE = "ROOM_INVITE"                # 邀请好友加入对决房间
    ROOM_INVITE_RESP = "ROOM_INVITE_RESP"
    ROOM_INVITE_NOTIFY = "ROOM_INVITE_NOTIFY"  # 实时进房邀请弹窗通知
    USER_STATUS_CHANGE = "USER_STATUS_CHANGE"  # 好友在线状态实时广播 (online/in_game/in_voice/offline)
    CHAT_HISTORY_REQ = "CHAT_HISTORY_REQ"      # 获取点对点私聊持久化历史
    CHAT_HISTORY_RESP = "CHAT_HISTORY_RESP"


class Message:
    """
    通用应用层协议信封对象 (Application Protocol Message Envelope)
    =========================================================================
    封装了网络通信的所有元数据，具备完整的序列化与反序列化能力。
    """
    def __init__(
        self,
        msg_type: str,
        data: Optional[Dict[str, Any]] = None,
        request_id: Optional[str] = None,
        session_id: Optional[str] = None,
        seq: int = 0,
        timestamp: Optional[float] = None
    ):
        """
        构造协议报文。
        
        参数:
            msg_type (str | MessageType): 消息动作类型
            data (dict, optional): 业务数据负载，默认为空字典
            request_id (str, optional): 全局唯一请求 ID，若未提供则自动生成 UUID
            session_id (str, optional): 客户端会话 Token (用于重连关联)
            seq (int): 单连接报文自增序号 (默认 0)
            timestamp (float, optional): 发送端时间戳，默认取当前系统时间
        """
        self.msg_type = msg_type if isinstance(msg_type, str) else msg_type.value
        self.data = data if data is not None else {}
        self.request_id = request_id or f"req-{uuid.uuid4().hex[:12]}"
        self.session_id = session_id or ""
        self.seq = seq
        self.timestamp = timestamp if timestamp is not None else time.time()

    def to_dict(self) -> Dict[str, Any]:
        """将信封转换为标准 Python 字典格式。"""
        return {
            "type": self.msg_type,
            "request_id": self.request_id,
            "session_id": self.session_id,
            "seq": self.seq,
            "timestamp": self.timestamp,
            "data": self.data
        }

    def to_json(self) -> str:
        """序列化为 JSON 字符串 (保留中文字符不转义)。"""
        return json.dumps(self.to_dict(), ensure_ascii=False)

    def to_frame(self) -> bytes:
        """
        一键打包为可直接通过 TCP Socket 发送的物理网络帧：
        Message -> JSON -> UTF-8 Bytes -> [4-byte header + payload]
        """
        json_bytes = self.to_json().encode("utf-8")
        return encode_frame(json_bytes)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Message":
        """从字典还原出 Message 对象，并执行基础协议格式校验。"""
        if not isinstance(d, dict):
            raise MalformedPacketError("Message payload must be a JSON object")
        msg_type = d.get("type")
        if not msg_type or not isinstance(msg_type, str):
            raise MalformedPacketError("Missing or invalid 'type' field in message")
        
        return cls(
            msg_type=msg_type,
            data=d.get("data", {}),
            request_id=d.get("request_id"),
            session_id=d.get("session_id"),
            seq=d.get("seq", 0),
            timestamp=d.get("timestamp")
        )

    @classmethod
    def from_json(cls, json_str: str) -> "Message":
        """从 JSON 字符串反序列化为 Message 对象。"""
        try:
            d = json.loads(json_str)
        except (ValueError, TypeError) as e:
            raise MalformedPacketError(f"Invalid JSON string: {e}")
        return cls.from_dict(d)

    @classmethod
    def from_frame_payload(cls, payload: bytes) -> "Message":
        """从去除 4 字节头部的裸网络载荷字节串直接还原出 Message 对象。"""
        try:
            json_str = payload.decode("utf-8")
        except UnicodeDecodeError as e:
            raise MalformedPacketError(f"UTF-8 decode failed: {e}")
        return cls.from_json(json_str)

    @classmethod
    def from_bytes(cls, payload: bytes) -> "Message":
        """快捷别名：从去除 4 字节头部的二进制帧还原出 Message 对象。"""
        return cls.from_frame_payload(payload)

    def __repr__(self) -> str:
        return f"<Message type={self.msg_type} req={self.request_id} data={self.data}>"


# ==========================================
# 常用响应报文便捷工厂函数 (Factory Helpers)
# ==========================================

def make_error(req_id: str, code: int, message: str, session_id: str = "") -> Message:
    """构造标准错误响应报文。"""
    return Message(
        msg_type=MessageType.ERROR,
        request_id=req_id,
        session_id=session_id,
        data={"code": code, "message": message}
    )


def make_success(req_id: str, message: str = "OK", extra: Optional[Dict[str, Any]] = None, session_id: str = "") -> Message:
    """构造标准成功响应报文。"""
    data = {"code": 200, "message": message}
    if extra:
        data.update(extra)
    return Message(
        msg_type=MessageType.SUCCESS,
        request_id=req_id,
        session_id=session_id,
        data=data
    )


def make_ping(session_id: str = "", req_id: Optional[str] = None) -> Message:
    """构造心跳探测包 (PING)。"""
    return Message(msg_type=MessageType.PING, request_id=req_id, session_id=session_id, data={"time": time.time()})


def make_pong(req_id: str = "", session_id: str = "") -> Message:
    """构造心跳应答包 (PONG)。"""
    return Message(msg_type=MessageType.PONG, request_id=req_id, session_id=session_id, data={"time": time.time()})
