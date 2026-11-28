"""
大厅、房间与多租户会话调度管理模块 (Room & Lobby Manager).

【计算机网络与系统架构核心知识点】:
1. 发布-订阅与广播域隔离 (Publish-Subscribe & Channel Isolation):
   - 每个 Room 是一个独立的事件发布/订阅通道与广播域。
   - 房间内消息广播 (broadcast) 严格限定在同一房间的成员列表内，避免不同房间数据串扰 (Cross-Talk Prevention)。
   - 大厅广播 (broadcast_to_lobby) 面向所有在线会话分发全局通知。
2. 动态角色控制与 RBAC 模型 (Role-Based Access Control):
   - 用户可作为选手 (player) 或观战者 (spectator) 加入。
   - 在成员集合级别物理分离 players 与 spectators，支持原子角色平滑切换。
3. 房间所有权转移与自清理生命周期 (Ownership Handover & Automatic Cleanup):
   - 房主主动或意外离开房间时，所有权自动安全移交给下一个在场选手；
   - 当房间内所有成员退空时，自动从服务端注册表中注销销毁该 Room 对象，杜绝僵尸房间产生内存泄漏。
4. 会话两阶段失效与垃圾回收 (Two-Phase Session Expiration & GC):
   - 会话支持根据 session_id (Token) 或 username 快速 O(1) 字典寻址。
   - 掉线后进入宽限期保护，避免其他用户恶意抢注昵称；
   - 宽限期超时后，由后台巡检协程安全清理会话资源并级联退出关联房间。
5. 单播点对点消息路由 (Unicast Routing):
   - 私聊 (Whisper) 根据目的端用户名直接定位会话对象并入队发送，复用背压机制。
"""

import time
import logging
import re
from typing import Dict, List, Optional, Tuple, Any
from protocol.messages import Message, MessageType, make_error, make_success
from protocol.exceptions import InvalidStateError
from .client_session import ClientSession
from .game_engine import QuizGameEngine

logger = logging.getLogger("server.room")


class Room:
    """
    独立游戏/聊天房间实体 (Isolated Game/Chat Room).
    维护本房间内的成员列表 (选手/观战者) 及专属的游戏抢答引擎实例。
    """
    def __init__(self, room_id: str, name: str, owner_username: str):
        """
        初始化房间对象。
        
        参数:
            room_id: 房间唯一标识符 (例如 "room_1")
            name: 房间显示名称
            owner_username: 创建者/房主昵称
        """
        self.room_id = room_id
        self.name = name
        self.owner_username = owner_username
        self.created_at = time.time()

        # 成员字典: username -> ClientSession (按角色严格分离)
        self.players: Dict[str, ClientSession] = {}       # 具备抢答与作答权限的选手
        self.spectators: Dict[str, ClientSession] = {}    # 仅具备观看与聊天权限的观战者

        # 语音频道参与者字典: username -> ClientSession (对标 Discord 房间实时语音通话)
        self.voice_participants: Dict[str, ClientSession] = {}

        # 房间级独立游戏引擎实例 (Game Engine per Room)
        self.game_engine = QuizGameEngine(room_id=self.room_id)

    def add_member(self, session: ClientSession, role: str = "player") -> None:
        """
        向房间添加成员或变更成员角色 (Add / Switch Member Role)。
        
        参数:
            session: 用户会话对象
            role: "player" 或 "spectator"
        """
        username = session.username
        # 若之前在其他角色列表中，先行移除 (保证角色互斥)
        self.players.pop(username, None)
        self.spectators.pop(username, None)

        session.role = role
        session.current_room_id = self.room_id

        if role == "spectator":
            self.spectators[username] = session
        else:
            self.players[username] = session

    def remove_member(self, username: str) -> Optional[ClientSession]:
        """
        从房间中移除指定成员，并连带退出房间语音通话频道。
        
        参数:
            username: 待离开的用户名
            
        返回:
            被移除的 ClientSession 实例，若不存在返回 None
        """
        self.leave_voice(username)
        session = self.players.pop(username, None) or self.spectators.pop(username, None)
        if session:
            session.current_room_id = None
        return session

    def join_voice(self, session: ClientSession) -> List[str]:
        """
        加入房间语音频道，返回当前频道内其他已在场成员的用户名列表 (用于建立 WebRTC P2P Mesh)。
        """
        peers = [u for u in self.voice_participants.keys() if u != session.username]
        self.voice_participants[session.username] = session
        return peers

    def leave_voice(self, username: str) -> Optional[ClientSession]:
        """从房间语音频道移除成员。"""
        return self.voice_participants.pop(username, None)

    @property
    def voice_count(self) -> int:
        """返回当前房间语音频道在线人数。"""
        return len(self.voice_participants)

    def broadcast_to_voice(self, msg: Message, exclude_username: Optional[str] = None) -> int:
        """向当前房间语音频道的所有在线参与者扇出广播语音信令或状态。"""
        delivered = 0
        for session in list(self.voice_participants.values()):
            if exclude_username and session.username == exclude_username:
                continue
            if session.send_message(msg):
                delivered += 1
        return delivered

    def get_all_members(self) -> List[ClientSession]:
        """
        获取当前房间内的所有成员会话列表 (包括选手和观战者)。
        """
        return list(self.players.values()) + list(self.spectators.values())

    @property
    def members(self) -> List[ClientSession]:
        """向后兼容属性：返回当前房间所有成员列表。"""
        return self.get_all_members()

    def broadcast(self, msg: Message, exclude_username: Optional[str] = None) -> int:
        """
        向当前房间内的所有成员扇出广播消息 (Fan-out Broadcast)。
        
        【并发非阻塞设计】:
        通过各个 ClientSession 的异步有界队列分发，不阻塞主事件循环或其他房间。
        
        参数:
            msg: 待广播的消息信封对象
            exclude_username: 可选的排除用户 (如发送者自身无需重复接收回显)
            
        返回:
            成功投递入队的成员数量
        """
        delivered = 0
        for session in self.get_all_members():
            if exclude_username and session.username == exclude_username:
                continue
            if session.send_message(msg):
                delivered += 1
        return delivered

    def to_dict(self) -> Dict[str, Any]:
        """
        将房间当前状态导出为 JSON 可序列化元数据字典。
        """
        all_member_names = list(self.players.keys()) + list(self.spectators.keys())
        return {
            "room_id": self.room_id,
            "name": self.name,
            "owner": self.owner_username,
            "host": self.owner_username,
            "player_count": len(self.players),
            "spectator_count": len(self.spectators),
            "member_count": len(all_member_names),
            "voice_count": len(self.voice_participants),
            "players": list(self.players.keys()),
            "spectators": list(self.spectators.keys()),
            "members": all_member_names,
            "voice_participants": list(self.voice_participants.keys()),
            "game_state": self.game_engine.state.value,
            "created_at": self.created_at
        }


class RoomManager:
    """
    中央大厅、房间与全局多租户会话调度管理器 (Lobby & Session Hub)。
    统一维护所有活跃 Session 的映射表、房间生命周期及全局/私聊消息路由。
    """
    def __init__(self):
        # session_id (Token) -> ClientSession 映射 (用于断线重连 O(1) 检索)
        self.sessions_by_token: Dict[str, ClientSession] = {}
        # username -> ClientSession 映射 (用于用户重名校验与私聊寻址)
        self.sessions_by_username: Dict[str, ClientSession] = {}
        # room_id -> Room 映射
        self.rooms: Dict[str, Room] = {}
        self._next_room_id = 1
        # 禁言用户黑名单: username -> 解禁 Unix 时间戳 (过期自动解禁)
        self.muted_users: Dict[str, float] = {}

    def create_session(self, username: str, avatar: str = "🎮") -> ClientSession:
        """
        创建新用户会话 (Create New Session)。
        
        【并发安全与重名互斥规则】:
        1. 昵称不能为空。
        2. 若该昵称当前已在线，则拒绝创建并提示重名错误 (409 Conflict)。
        3. 若该昵称处于掉线宽限期内 (尚未超时)，保护原用户权益，提示其使用重连命令恢复。
        4. 校验通过后生成新 ClientSession 并登记入全局字典。
        """
        clean_name = username.strip()
        if not clean_name:
            raise InvalidStateError("用户昵称不能为空，请输入有效的昵称！")

        existing = self.sessions_by_username.get(clean_name)
        if existing:
            if existing.is_online:
                raise InvalidStateError(f"昵称「{clean_name}」当前已被其他在线用户占用，请更换另一个昵称！")
            elif not existing.is_grace_period_expired:
                raise InvalidStateError(
                    f"昵称「{clean_name}」正处于掉线保留保护期中（60秒内有效），"
                    f"原用户可使用重连令牌恢复，或请更换另一个昵称！"
                )

        session = ClientSession(username=clean_name, avatar=avatar)
        self.sessions_by_token[session.session_id] = session
        self.sessions_by_username[clean_name] = session
        return session

    def get_session_by_token(self, session_id: str) -> Optional[ClientSession]:
        """根据 session_id 令牌查找会话 (O(1) 复杂度)。"""
        return self.sessions_by_token.get(session_id)

    def get_session_by_username(self, username: str) -> Optional[ClientSession]:
        """根据用户名查找会话 (O(1) 复杂度)。"""
        return self.sessions_by_username.get(username)

    def create_room(self, name: str, owner_session: ClientSession, custom_room_id: Optional[str] = None) -> Room:
        """
        创建新房间并将创建者设为房主与首位选手。
        若房主此前已在其他房间中，将先行自动退出原房间。
        支持自定义房间号 (如 666, 8888)，若未指定则自动按序分配。
        """
        if custom_room_id:
            clean_id = re.sub(r"[^a-zA-Z0-9_\-]", "", str(custom_room_id).strip())
            if not clean_id:
                clean_id = f"room_{self._next_room_id}"
                self._next_room_id += 1
            elif clean_id in self.rooms:
                raise InvalidStateError(f"房间号 #{clean_id} 已存在，请更换其他房间号或直接加入该房间！")
            room_id = clean_id
        else:
            room_id = f"room_{self._next_room_id}"
            self._next_room_id += 1

        room = Room(room_id=room_id, name=name, owner_username=owner_session.username)
        self.rooms[room_id] = room

        # 离开原先所在房间 (保证单用户单房间不变量)
        self.leave_room(owner_session)
        room.add_member(owner_session, role="player")
        return room

    def join_room(self, room_id: str, session: ClientSession, role: str = "player") -> Room:
        """
        加入指定 ID 的房间 (Join Room)。
        支持指定角色为 'player' 或 'spectator'。
        """
        room = self.rooms.get(room_id)
        if not room:
            raise InvalidStateError(f"房间 #{room_id} 不存在，请核对房号或点击【创建房间】")

        self.leave_room(session)
        room.add_member(session, role=role)
        return room

    def join_or_create_room(self, room_id: str, session: ClientSession, role: str = "player", name: Optional[str] = None) -> Tuple[Room, bool]:
        """
        根据房间号加入或自动开房 (双方输入同一房间号即可进入同一房间对战)。
        返回: (Room 对象, 是否为新建房间的布尔值)
        """
        clean_id = re.sub(r"[^a-zA-Z0-9_\-]", "", str(room_id).strip())
        if not clean_id:
            raise InvalidStateError("房间号不能为空且需为英文字符或数字")

        if clean_id in self.rooms:
            # 房间已存在 -> 直接作为选手/观众加入
            return self.join_room(clean_id, session, role=role), False
        else:
            # 房间不存在 -> 自动创建该指定房号的房间并以房主身份进入
            room_name = name or f"对决擂台 #{clean_id}"
            room = self.create_room(name=room_name, owner_session=session, custom_room_id=clean_id)
            return room, True

    def leave_room(self, session: ClientSession) -> Optional[Room]:
        """
        退出当前所在房间 (Leave Room)。
        
        【生命周期与归属权交接逻辑】:
        1. 移除成员，清空其 current_room_id。
        2. 若房间人数降为 0，自动注销销毁该房间，释放内存。
        3. 若离开的是房主且房间内尚有其他选手，自动将房主转移给首位选手。
        """
        room_id = session.current_room_id
        if not room_id or room_id not in self.rooms:
            return None

        room = self.rooms[room_id]
        room.remove_member(session.username)

        # 房间已空：执行垃圾回收
        if len(room.get_all_members()) == 0:
            logger.info(f"Room {room_id} is empty; removing room.")
            del self.rooms[room_id]
            return room

        # 房主离开：平滑转移所有权给下一个在场选手
        if room.owner_username == session.username and room.players:
            new_owner = next(iter(room.players.keys()))
            room.owner_username = new_owner
            logger.info(f"Ownership of room {room_id} transferred to {new_owner}")

        return room

    def broadcast_to_room(
        self,
        room_id: str,
        msg: Message,
        exclude_username: Optional[str] = None
    ) -> int:
        """向指定房间分发广播消息。"""
        room = self.rooms.get(room_id)
        if room:
            return room.broadcast(msg, exclude_username=exclude_username)
        return 0

    def broadcast_to_lobby(
        self,
        msg: Message,
        exclude_username: Optional[str] = None
    ) -> int:
        """
        向全服务器所有在线用户广播大厅消息 (Global Broadcast)。
        """
        count = 0
        for session in self.sessions_by_username.values():
            if session.is_online and session.username != exclude_username:
                if session.send_message(msg):
                    count += 1
        return count

    def send_private_message(
        self,
        from_username: str,
        to_username: str,
        content: str,
        request_id: str,
        extra_payload: Optional[Dict[str, Any]] = None
    ) -> Tuple[bool, str]:
        """
        单播路由私聊消息 (Unicast Private Whisper)。
        
        【路由与安全性校验】:
        1. 检索目标用户在线会话，若不存在或离线则返回失败。
        2. 封装 CHAT_PRIVATE 报文压入目标用户的待发队列。
        3. 目标队列已满触发背压时返回友好的限流提示。
        """
        recipient = self.sessions_by_username.get(to_username)
        if not recipient:
            return False, f"User '{to_username}' not found or offline"

        data: Dict[str, Any] = {
            "from": from_username,
            "to": to_username,
            "content": content,
            "timestamp": time.time()
        }
        if extra_payload:
            data.update(extra_payload)

        msg = Message(
            msg_type=MessageType.CHAT_PRIVATE,
            request_id=request_id,
            data=data
        )
        delivered = recipient.send_message(msg)
        return delivered, "Message delivered" if delivered else "Recipient queue full (backpressure)"

    def get_lobby_summary(self) -> Dict[str, Any]:
        """
        获取大厅当前全景状态快照 (在线总人数、在线用户列表、各房间信息)。
        """
        online_users = [s.username for s in self.sessions_by_username.values() if s.is_online]
        room_list = [r.to_dict() for r in self.rooms.values()]
        return {
            "online_user_count": len(online_users),
            "online_users": online_users,
            "room_count": len(room_list),
            "rooms": room_list
        }

    async def cleanup_expired_sessions(self) -> List[str]:
        """
        后台定期垃圾回收：清理所有超出断网宽限期 (grace_period_sec) 的废弃会话。
        自动退出其所占用的房间，关闭并注销资源。
        """
        expired = []
        for token, session in list(self.sessions_by_token.items()):
            if session.is_grace_period_expired:
                expired.append(session.username)
                self.leave_room(session)
                await session.close()
                del self.sessions_by_token[token]
                self.sessions_by_username.pop(session.username, None)
                logger.info(f"Cleaned up expired session for user {session.username}")
        return expired

    # ==========================================
    # 管理控制台与频道治理核心扩展 (Admin Controls)
    # ==========================================

    def mute_user(self, username: str, duration_sec: int = 300) -> float:
        """
        禁言指定用户 (Mute User)。
        
        参数:
            username: 目标用户名
            duration_sec: 禁言时长 (秒)，若 <= 0 则视为永久禁言 (10年)
            
        返回:
            解禁的 Unix 时间戳
        """
        if duration_sec <= 0:
            expire_at = time.time() + 315360000.0  # 约 10 年视为永久
        else:
            expire_at = time.time() + duration_sec
        self.muted_users[username] = expire_at
        logger.info(f"User '{username}' muted until {expire_at} (duration: {duration_sec}s)")
        return expire_at

    def unmute_user(self, username: str) -> bool:
        """解除用户禁言 (Unmute User)。"""
        if username in self.muted_users:
            del self.muted_users[username]
            logger.info(f"User '{username}' unmuted by admin")
            return True
        return False

    def is_muted(self, username: str) -> Tuple[bool, float]:
        """
        检查用户是否处于禁言期 (Check Mute Status)。
        
        返回:
            (是否被禁言, 剩余禁言秒数)
        """
        expire_at = self.muted_users.get(username)
        if expire_at is None:
            return False, 0.0

        now = time.time()
        if now >= expire_at:
            # 禁言过期：惰性清理
            del self.muted_users[username]
            return False, 0.0

        return True, max(0.0, expire_at - now)

    def get_muted_users(self) -> List[Dict[str, Any]]:
        """获取所有当前处于禁言状态的用户清单。"""
        now = time.time()
        result = []
        for username, expire_at in list(self.muted_users.items()):
            remaining = expire_at - now
            if remaining <= 0:
                self.muted_users.pop(username, None)
            else:
                result.append({
                    "username": username,
                    "remaining_seconds": round(remaining, 1),
                    "expire_at": expire_at
                })
        return result

    def disband_room(self, room_id: str, reason: str = "房间已被管理员解散") -> Optional[Room]:
        """
        强制解散指定房间 (Force Disband Room)。
        将房间内所有成员平滑请退回大厅，下发解散通知，并注销房间实体。
        """
        room = self.rooms.get(room_id)
        if not room:
            return None

        members = room.get_all_members()
        notice_msg = Message(
            msg_type=MessageType.SYSTEM_NOTICE,
            data={
                "title": "⚠️ 房间解散通知",
                "content": f"您所在的房间 '{room.name}' ({room_id}) 已被管理员强制解散。原因: {reason}",
                "room_id": room_id,
                "timestamp": time.time()
            }
        )
        leave_resp = Message(
            msg_type=MessageType.LEAVE_ROOM_RESP,
            data={"success": True, "room_id": room_id, "forced": True, "reason": reason}
        )

        for session in members:
            session.current_room_id = None
            session.role = "player"
            session.send_message(notice_msg)
            session.send_message(leave_resp)

        room.players.clear()
        room.spectators.clear()
        del self.rooms[room_id]
        logger.info(f"Room '{room_id}' force-disbanded by admin. Members notified: {len(members)}")
        return room

    def kick_user(self, room_id: str, username: str, reason: str = "您已被管理员移出房间") -> bool:
        """
        将指定成员强制移出房间 (Kick User from Room)。
        """
        room = self.rooms.get(room_id)
        if not room:
            return False

        if username not in room.players and username not in room.spectators:
            return False

        session = room.remove_member(username)
        if session:
            session.current_room_id = None
            session.role = "player"
            kick_msg = Message(
                msg_type=MessageType.SYSTEM_NOTICE,
                data={
                    "title": "🚪 移出房间通知",
                    "content": f"您已被管理员移出房间 '{room.name}' ({room_id})。原因: {reason}",
                    "room_id": room_id,
                    "timestamp": time.time()
                }
            )
            leave_resp = Message(
                msg_type=MessageType.LEAVE_ROOM_RESP,
                data={"success": True, "room_id": room_id, "kicked": True, "reason": reason}
            )
            session.send_message(kick_msg)
            session.send_message(leave_resp)

        # 若房间空了，自动回收
        if len(room.get_all_members()) == 0:
            logger.info(f"Room {room_id} is empty after kick; removing room.")
            self.rooms.pop(room_id, None)
        else:
            # 房主被踢转移归属权
            if room.owner_username == username and room.players:
                room.owner_username = next(iter(room.players.keys()))
            # 广播成员离开
            room.broadcast(Message(
                msg_type=MessageType.USER_LEFT,
                data={"username": username, "room_id": room_id, "kicked": True, "reason": reason}
            ))

        return True

    def broadcast_announcement(
        self,
        content: str,
        channel: str = "all",
        sender: str = "系统管理员"
    ) -> int:
        """
        向指定频道发布系统级广播通告 (Broadcast System Notice)。
        
        参数:
            content: 公告文本内容
            channel: "all" (全服所有在线), "world" (仅大厅世界频道), "rooms" (所有房间)
            sender: 发送者标识
        """
        clean_content = content.strip()
        if not clean_content:
            return 0

        notice = Message(
            msg_type=MessageType.SYSTEM_NOTICE,
            data={
                "title": "📢 全服系统公告",
                "content": clean_content,
                "sender": sender,
                "channel": channel,
                "timestamp": time.time()
            }
        )

        delivered = 0
        if channel == "all" or channel == "world":
            for session in self.sessions_by_username.values():
                if session.is_online:
                    if session.send_message(notice):
                        delivered += 1
        elif channel == "rooms":
            for room in self.rooms.values():
                delivered += room.broadcast(notice)

        return delivered

    def get_detailed_rooms(self) -> List[Dict[str, Any]]:
        """获取所有房间的精细化监控指标数据。"""
        res = []
        for r in self.rooms.values():
            d = r.to_dict()
            d["round_number"] = r.game_engine.round_number
            d["scores"] = r.game_engine.scores
            res.append(d)
        return res

