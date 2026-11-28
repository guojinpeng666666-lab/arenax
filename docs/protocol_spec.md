# 网络编程课程实验项目四：应用层协议规范说明书 (Protocol Specification)

本文档规范了**多人在线游戏聊天室与大厅（Project-4）**的传输层成帧机制（Framing）、消息信封格式（Envelope）、交互消息类型及状态码。

---

## 1. 传输层成帧规范 (Transport & Framing)

为了解决 TCP 面向字节流特性导致的**粘包（Packet Sticking）**与**半包（Packet Fragmentation）**问题，本协议采用**固定长度前缀法（Length-Prefix Framing）**。

### 1.1 报文二进制布局

```
+-----------------------------------+-----------------------------------+
|  Length (4 Bytes, Big-Endian)     |    Payload (UTF-8 Encoded JSON)   |
|  0x00 0x00 0x00 0x2A              |    {"type": "PING", ...}          |
+-----------------------------------+-----------------------------------+
|<------------ 4 Bytes ------------>|<------------- N Bytes ----------->|
```

- **首部（Header）**：4 字节无符号整数（Unsigned 32-bit Integer），采用网络字节序（Big-Endian, `!I`）。
- **载荷长度限制**：$1 \le N \le 1,048,576$ 字节（最大 1 MB）。
- **畸形与超限防御**：
  - 若长度为 0：触发 `MalformedPacketError`，断开连接。
  - 若长度大于 1MB：触发 `OversizedPacketError`，断开连接，防止恶意内存拒绝服务攻击（DoS）。

---

## 2. 消息信封结构 (Message Envelope)

所有消息的载荷统一采用 UTF-8 编码的 JSON 对象，具有如下标准字段：

```json
{
  "type": "MESSAGE_TYPE",
  "request_id": "req-uuid-123456",
  "session_id": "sess-uuid-789012",
  "seq": 101,
  "timestamp": 1789283400.123,
  "data": {}
}
```

| 字段名 | 类型 | 必填 | 说明 |
| :--- | :--- | :--- | :--- |
| `type` | String | 是 | 消息指令类型枚举，大写字符串（如 `LOGIN`, `CHAT_ROOM` 等） |
| `request_id` | String | 是 | 客户端生成的全局唯一请求 ID，用于服务端 **MIT 6.5840 风格幂等去重** |
| `session_id` | String | 否 | 客户端会话令牌（Token），登录后由服务端颁发，重连时使用 |
| `seq` | Integer | 是 | 单会话内单调递增的消息序列号，用于乱序/重放检查 |
| `timestamp` | Float | 是 | 发送端的 UNIX 浮点时间戳（单位：秒），用于端到端延迟测量 |
| `data` | Object | 是 | 消息的具体业务参数字典 |

---

## 3. 消息指令一览表 (Message Types Catalog)

### 3.1 会话管理与连接生命周期

| 类型名 | 方向 | 参数 / data 字段 | 说明 |
| :--- | :--- | :--- | :--- |
| `LOGIN` | C $\to$ S | `{"username": "Alice"}` | 请求登录大厅 |
| `LOGIN_RESP` | S $\to$ C | `{"code": 200, "session_id": "...", "lobby": {...}}` | 登录成功响应，返回持久化令牌 |
| `RECONNECT` | C $\to$ S | `{"session_id": "..."}` | 凭借已有令牌重连恢复会话 |
| `RECONNECT_RESP`| S $\to$ C | `{"code": 200, "current_room": {...}, "role": "player"}` | 会话恢复成功响应，自动同步房间与离线消息 |
| `LOGOUT` | C $\to$ S | `{}` | 用户主动登出 |
| `PING` | 双向 | `{"time": 1789283400.0}` | 心跳探针 |
| `PONG` | 双向 | `{"time": 1789283400.0}` | 心跳确认 |
| `ERROR` | S $\to$ C | `{"code": 400, "message": "..."}` | 通用错误提示 |
| `SUCCESS` | S $\to$ C | `{"code": 200, "message": "OK"}` | 通用成功响应 |

### 3.2 大厅与房间管理

| 类型名 | 方向 | 参数 / data 字段 | 说明 |
| :--- | :--- | :--- | :--- |
| `LOBBY_LIST` | C $\to$ S | `{}` | 查询大厅在线用户与全部房间 |
| `LOBBY_LIST_RESP`| S $\to$ C | `{"online_user_count": 5, "rooms": [...]}` | 大厅状态汇总 |
| `CREATE_ROOM` | C $\to$ S | `{"name": "GameRoom"}` | 创建新房间并自动作为房主进入 |
| `CREATE_ROOM_RESP`| S $\to$ C| `{"code": 200, "room": {...}}` | 创建房间成功响应 |
| `JOIN_ROOM` | C $\to$ S | `{"room_id": "room_1", "role": "player" \| "spectator"}`| 加入房间（支持选手或观战者身份） |
| `JOIN_ROOM_RESP`| S $\to$ C | `{"code": 200, "role": "player", "room": {...}}`| 加入房间成功响应 |
| `LEAVE_ROOM` | C $\to$ S | `{"room_id": "room_1"}` | 退出房间返回大厅 |
| `USER_JOINED` | 房间广播| `{"username": "Bob", "role": "player"}` | 广播新成员进入房间 |
| `USER_LEFT` | 房间广播| `{"username": "Bob"}` | 广播成员离开房间 |
| `USER_OFFLINE` | 房间广播| `{"username": "Bob", "grace_period": 60.0}` | 广播成员意外断线进入会话保留 |
| `USER_ONLINE` | 房间广播| `{"username": "Bob"}` | 广播断线成员已重新上线 |

### 3.3 消息与聊天

| 类型名 | 方向 | 参数 / data 字段 | 说明 |
| :--- | :--- | :--- | :--- |
| `CHAT_ROOM` | 房间广播| `{"room_id": "room_1", "from": "Alice", "role": "player", "content": "Hi!"}` | 房间内多人发言广播 |
| `CHAT_PRIVATE` | C $\to$ S $\to$ C | `{"to": "Bob", "content": "Secret"}` | 点对点单播私信（Whisper） |

### 3.4 在线抢答游戏规则 (Interactive Buzz Quiz Game)

| 类型名 | 方向 | 参数 / data 字段 | 说明 |
| :--- | :--- | :--- | :--- |
| `GAME_START` | C(房主) $\to$ S| `{}` | 房主发起抢答比赛 |
| `QUIZ_QUESTION` | 房间广播| `{"round": 1, "question": "...", "options": ["A...", "B..."], "time_limit": 15}` | 服务端播发新试题 |
| `BUZZ_CLAIM` | C $\to$ S | `{}` | 选手发送抢答指令 `/buzz`（观战者被禁止） |
| `BUZZ_RESULT` | 房间广播| `{"buzzed_by": "Charlie", "status": "locked", "answer_time_limit": 10}` | 服务端原子裁决的第一抢答者广播 |
| `BUZZ_ANSWER` | C $\to$ S | `{"answer": "B"}` | 获得抢答权的选手提交答案 `/ans <选项>` |
| `ANSWER_RESULT` | 房间广播| `{"is_correct": true, "buzzed_by": "Charlie", "delta": 10, "scoreboard": [...]}` | 答案裁决结果、得分增减及实时排行榜 |
| `GAME_OVER` | 房间广播| `{"final_scoreboard": [...]}` | 比赛结束与荣誉总排名 |
| `GAME_REPLAY_REQ`| C $\to$ S | `{}` | 查询本房间完整历史答题回放 |
| `GAME_REPLAY_RESP`| S $\to$ C| `{"rounds": [{"round": 1, "buzzed_by": "...", "submitted": "...", "is_correct": true}]}` | 逐回合结构化回放数据 |

---

## 4. 状态码规范 (Status Codes)

| 状态码 | 含义 | 说明 |
| :--- | :--- | :--- |
| **200** | OK | 操作执行成功 |
| **400** | Bad Request | 请求参数错误、协议格式不符或业务规则不满足（如非抢答阶段或抢答慢一步） |
| **401** | Unauthorized | 未登录、未携带 Session Token 或会话已超时过期 |
| **403** | Forbidden | 权限不足（例如观战者尝试抢答、非房主尝试启动比赛） |
| **404** | Not Found | 请求的目标房间或私信接收用户不存在 |
| **409** | Conflict / Invalid State | 状态冲突（例如重复昵称、重复加入同一房间） |
| **413** | Payload Too Large | 载荷长度超过 1MB 上限，强制断开 |
| **500** | Internal Server Error | 服务端内部未捕获异常 |
