# 网络编程课程实验项目四：状态机与交互时序图 (State & Sequence Diagrams)

本文档使用 Mermaid 状态图与时序图直观呈现项目四的关键状态转移逻辑与网络交互流程。

---

## 1. 客户端会话生命周期状态机 (Client Session Lifecycle)

涵盖连接建立、身份鉴权、房间切换、异常断线保持与基于 Token 的会话恢复。

```mermaid
stateDiagram-v2
    [*] --> TCP_Connected: 客户端建立 TCP 连接
    
    TCP_Connected --> Logged_In: 发送 LOGIN (验证昵称非重名)
    TCP_Connected --> Closed: 昵称冲突 / 非法包 / 超时
    
    Logged_In --> In_Room: 发送 CREATE_ROOM / JOIN_ROOM (player 或 spectator)
    In_Room --> Logged_In: 发送 LEAVE_ROOM 离开房间返回大厅
    
    In_Room --> Grace_Period_Offline: 遭遇异常网络断线 (TCP EOF / Timeout)
    Logged_In --> Grace_Period_Offline: 遭遇异常网络断线
    
    state Grace_Period_Offline {
        [*] --> Preserved: 服务端启动 60s 宽限期计时器
        Preserved --> Buffering: 房间其他成员发来的消息存入 offline_buffer
    }
    
    Grace_Period_Offline --> In_Room: 60s 内携带 session_id 发送 RECONNECT (回放离线消息)
    Grace_Period_Offline --> Closed: 超过 60s 未重连 (资源回收 & 房间解散)
    
    Logged_In --> Closed: 发送 LOGOUT 或主动断开
    In_Room --> Closed: 发送 LOGOUT 或主动断开
    Closed --> [*]
```

---

## 2. 在线抢答互动游戏状态机 (Quiz Game State Machine)

展示从题目广播、原子抢答仲裁、独占答题倒计时到答案判定的状态迁移闭环。

```mermaid
stateDiagram-v2
    [*] --> IDLE: 房间创建完成
    
    IDLE --> QUESTION_ACTIVE: 房主输入 /start 启动比赛 (系统广播试题与选项)
    
    QUESTION_ACTIVE --> BUZZ_LOCKED: 选手发送 /buzz (服务端原子 Lock 裁决第一抢答者)
    QUESTION_ACTIVE --> ROUND_FINISHED: 15s 抢答超时无抢答 (系统揭晓答案)
    
    state BUZZ_LOCKED {
        [*] --> Exclusive_Window: 锁定抢答者，给予 10s 独占答题倒计时
        Exclusive_Window --> Checking_Answer: 抢答者发送 /ans <选项>
    }
    
    BUZZ_LOCKED --> ROUND_FINISHED: 10s 答题超时未作答 (判定错误扣分)
    
    Checking_Answer --> ROUND_FINISHED: 判定正确 (+10分) 或 错误 (-5分)，广播排行榜
    
    ROUND_FINISHED --> QUESTION_ACTIVE: 3 秒倒计时后自动进入下一轮试题
    ROUND_FINISHED --> GAME_OVER: 全部题库试题执行完毕
    
    GAME_OVER --> IDLE: 广播总荣誉榜，提供 /replay 回合历史回放
```

---

## 3. 并发抢答原子仲裁与答题时序图 (Atomic Buzz Sequence)

说明多个客户端并发抢答时服务端基于 `asyncio.Lock` 裁决唯一抢答者，并防御重复网络提交的时序流程：

```mermaid
sequenceDiagram
    autonumber
    actor Alice as 选手 Alice (Player)
    actor Bob as 选手 Bob (Player)
    actor Charlie as 观战者 Charlie (Spectator)
    participant S as 服务端 (Server & Engine)

    Note over S: 试题播发完毕，状态变为 QUESTION_ACTIVE
    S->>Alice: 广播 QUIZ_QUESTION (第 1 题: TCP 基于什么?)
    S->>Bob: 广播 QUIZ_QUESTION (第 1 题: TCP 基于什么?)
    S->>Charlie: 广播 QUIZ_QUESTION (第 1 题: TCP 基于什么?)

    par 并发抢答与观战者请求
        Charlie->>S: BUZZ_CLAIM (观战者试图抢答)
        Alice->>S: BUZZ_CLAIM (request_id="req-A1")
        Bob->>S: BUZZ_CLAIM (request_id="req-B1")
    end

    Note over S: 服务端原子校验身份与互斥锁
    S-->>Charlie: ERROR (403: "观战者不能参与抢答！")
    Note over S: Alice 领先 10ms 到达，获得独占锁
    S-->>Bob: ERROR (400: "慢了一步！已被 Alice 率先抢答")
    
    Note over S: 状态切换为 BUZZ_LOCKED
    S->>Alice: 广播 BUZZ_RESULT (Alice 抢答成功，限时 10s 作答)
    S->>Bob: 广播 BUZZ_RESULT (Alice 抢答成功)
    S->>Charlie: 广播 BUZZ_RESULT (Alice 抢答成功)

    Alice->>S: BUZZ_ANSWER (answer="B", request_id="req-ans-1")
    Note over S: 服务端核对标准答案 (B)
    Note over S: Alice +10 分，记录 Replay Log
    
    S->>Alice: 广播 ANSWER_RESULT (回答正确！Scoreboard: Alice 10)
    S->>Bob: 广播 ANSWER_RESULT (回答正确！Scoreboard: Alice 10)
    S->>Charlie: 广播 ANSWER_RESULT (回答正确！Scoreboard: Alice 10)
```
