# 现场答辩指南：2 分钟内动态新增消息类型 (Live Extension Guide)

根据课程评分细则要求：
> **现场验收 (5分)**：能够现场演示正常流程、断线重连、重复请求、慢客户端，**并现场增加或修改一种消息类型**。

本系统采用**分发器设计模式（Handler Dispatcher Pattern）**，将网络成帧、连接生命周期与业务消息逻辑彻底解耦。新增或修改任何消息类型，**无需触碰底层 TCP 字节流与成帧逻辑**，只需在注册表中挂载一个异步处理函数即可。

---

## 示例任务：现场新增一个 `/dice`（投掷骰子）消息

当用户在房间内输入 `/dice` 时，服务端生成一个 1~6 的随机点数，广播给房间内所有成员，并返回确认响应。

---

### 第一步：服务端注册处理器 (仅需 10 行代码)

打开 `server/server.py`（或在启动脚本中直接调用 `server.register_handler`）：

```python
import random

async def _handle_dice(self, session: ClientSession, msg: Message) -> None:
    if not session.current_room_id:
        session.send_message(make_error(msg.request_id, 400, "您当前不在任何房间中"))
        return

    # 生成随机点数 1~6
    points = random.randint(1, 6)
    
    # 向当前房间广播骰子结果
    broadcast_msg = Message(
        msg_type=MessageType.CHAT_ROOM,
        data={
            "room_id": session.current_room_id,
            "from": "🎲 骰子系统",
            "role": "system",
            "content": f"玩家 {session.username} 投掷出了 {points} 点！",
            "timestamp": time.time()
        }
    )
    self.room_manager.broadcast_to_room(session.current_room_id, broadcast_msg)
    
    # 回复客户端成功
    resp = make_success(msg.request_id, "Dice rolled", extra={"points": points})
    session.send_message(resp)
```

在 `Server._register_default_handlers()` 中追加一行注册：

```python
self.handlers["ROLL_DICE"] = self._handle_dice
```

---

### 第二步：客户端 CLI 支持指令 (仅需 5 行代码)

打开 `client/cli.py`，在指令分支判断中增加 `/dice`：

```python
elif cmd == "/dice":
    dice_msg = Message(msg_type="ROLL_DICE")
    await self.client.send_message(dice_msg)
```

并在 `client/client.py`（可选）中添加快捷调用方法：

```python
async def roll_dice(self):
    msg = Message(msg_type="ROLL_DICE")
    return await self.send_request(msg)
```

---

### 第三步：现场效果验证

1. 启动服务器与客户端：
   ```bash
   python scripts/run_server.py
   python scripts/run_cli.py
   ```
2. 登录并进入房间：
   ```text
   /login Alice
   /create MyRoom
   /dice
   ```
3. 终端立即呈现广播：
   ```text
   [系统] 🎲 骰子系统: 玩家 Alice 投掷出了 6 点！
   ```

---

## 架构优势答辩要点说明

- **开放封闭原则（OCP）**：底层的 4 字节前缀成帧器（`StreamFramer`）和 `asyncio` 读取流保持封闭稳定，业务消息处理函数以插件化形式开放扩展。
- **天然幂等去重保护**：所有新消息类型自动继承消息头部的 `request_id` 去重保护，无需在新消息逻辑中重新编写去重代码。
- **天然背压隔离保护**：广播向每个客户端发送时，由底层的独立有界队列（Bounded Queue）保驾护航，新增业务绝不会导致慢客户端卡死服务器。
