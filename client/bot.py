"""
自动化测试机器人与拟人化智能体引擎 (Automated Test Bot & Human-Like AI Engine).

【计算机网络、认知心理学与系统可靠性核心知识点】:
1. 拟人化认知反应时间模型 (Human-Like Cognitive Reaction Time Model):
   - 摒弃生硬超人的 50ms 机械秒抢，引入基于人类眼动审题与心理学反应的模型：
     1) 审题阅读阶段 (Reading & Comprehension): 基于题干字数建模（平均 30~70ms/字符），字数越长阅读耗时越长。
     2) 认知决策与运动时延 (Cognitive Decision & Motor Response): 结合希克定律（Hick's Law）与正态高斯分布
        （random.gauss），模拟大脑思考与手指按键延迟（通常 1.0s ~ 3.5s 抢答）。
     3) 选项审视与作答思考 (Option Scanning & Answering): 获得抢答权后模拟 1.8s ~ 4.0s 的慎重思考，杜绝 0.1s 秒选。
2. 多样化个性画像体系 (Personality Archetypes):
   - SPEEDSTER (手速型/激进选手): 读题快，敢抢敢拼，反应 1.0s~1.8s，准确率 ~82%。
   - SCHOLAR (学霸型/深思熟虑): 完整审题，把握大才抢，反应 1.8s~3.0s，准确率 95%。
   - BALANCED (稳健型/中庸选手): 反应 1.5s~2.5s，作答稳健，准确率 86%。
   - CASUAL (休闲型/随缘选手): 读题慢（2.5s~4.5s），经常观望，给人类玩家留出充分抢答空间！
   - 根据用户名哈希或显式参数自动分配，呈现高低起伏的真实人机对战生态。
3. 知识推理与真实正误率 (Knowledge Reasoning & Plausible Mistakes):
   - 基于网络协议与分布式系统知识库推理答案，按个性准确率选对或选择干扰项，拒绝无脑乱猜。
4. 拟人化情境互动弹幕 (Situational Human-like Chat Reactions):
   - 抢答被截胡时会发出叹息或赞叹（“手速好快！”、“慢了半秒”）；
   - 答对时欢呼加分，答错时懊恼失误，极具沉浸感。
5. 慢客户端背压与故障注入 (Backpressure & Fault Injection):
   - 保留 SLOW_READER 套接字冻结与 FAULT_INJECTOR 极端粘包/半包/畸形 JSON 注入测试。
"""

import asyncio
import hashlib
import random
import time
import logging
from enum import Enum
from typing import List, Dict, Any, Optional

from .client import ChatClient
from protocol.messages import Message, MessageType
from protocol.framing import encode_frame, StreamFramer

logger = logging.getLogger("bot")


class BotMode(str, Enum):
    """
    仿真机器人行为模式枚举。
    """
    CHATTER = "chatter"          # 闲聊模式：定时在房间内发送拟人化广播消息
    BUZZER = "buzzer"            # 竞速抢答模式：拟人化审题、心理学延迟抢答与作答
    SLOW_READER = "slow_reader"  # 慢读取模式：故意阻塞套接字读取，测试服务端背压防御能力
    FAULT_INJECTOR = "fault"     # 故障注入模式：向服务端故意发送单字节半包、多包粘包和损坏的畸形 JSON


class PersonalityProfile:
    """
    拟人化选手性格画像配置。
    定义审题速度、反应时间高斯参数、作答思考时延、抢答意愿与知识准确率。
    """
    def __init__(
        self,
        name: str,
        tag: str,
        char_read_sec: float,   # 每个汉字平均阅读扫描耗时 (秒)
        buzz_mu: float,         # 抢答决策动作时延均值 (秒)
        buzz_sigma: float,      # 抢答决策动作时延标准差 (秒)
        min_buzz_delay: float,  # 最快允许抢答总延迟 (秒，防止超人秒抢)
        answer_mu: float,       # 作答思考时间均值 (秒)
        answer_sigma: float,    # 作答思考时间标准差 (秒)
        buzz_confidence: float, # 抢答决策意愿概率 (0.0~1.0)
        accuracy: float,        # 答题正确率 (0.0~1.0)
        chat_react_prob: float  # 触发情境弹幕互动概率 (0.0~1.0)
    ):
        self.name = name
        self.tag = tag
        self.char_read_sec = char_read_sec
        self.buzz_mu = buzz_mu
        self.buzz_sigma = buzz_sigma
        self.min_buzz_delay = min_buzz_delay
        self.answer_mu = answer_mu
        self.answer_sigma = answer_sigma
        self.buzz_confidence = buzz_confidence
        self.accuracy = accuracy
        self.chat_react_prob = chat_react_prob


# 预置四大典型拟人化性格画像
PERSONALITIES = {
    "speedster": PersonalityProfile(
        name="手速激进型",
        tag="⚡手速狂魔",
        char_read_sec=0.035,   # 快速扫读关键词
        buzz_mu=0.50,          # 极快做决定
        buzz_sigma=0.20,
        min_buzz_delay=1.05,   # 最快约 1.05 秒
        answer_mu=1.8,         # 思考作答较快
        answer_sigma=0.4,
        buzz_confidence=0.92,  # 几乎逢题必争
        accuracy=0.82,         # 抢得快偶尔有粗心
        chat_react_prob=0.35
    ),
    "scholar": PersonalityProfile(
        name="深思学霸型",
        tag="🧠知识学者",
        char_read_sec=0.065,   # 仔细通读题干
        buzz_mu=0.90,          # 沉稳判断
        buzz_sigma=0.30,
        min_buzz_delay=1.90,   # 读完题约 1.9~3.0 秒
        answer_mu=2.8,         # 仔细排除干扰项
        answer_sigma=0.6,
        buzz_confidence=0.76,  # 把握大才抢答
        accuracy=0.96,         # 正确率极高
        chat_react_prob=0.25
    ),
    "balanced": PersonalityProfile(
        name="中坚稳健型",
        tag="⚖️稳健选手",
        char_read_sec=0.050,   # 标准阅读速度
        buzz_mu=0.70,
        buzz_sigma=0.25,
        min_buzz_delay=1.45,   # 抢答耗时约 1.5~2.6 秒
        answer_mu=2.2,
        answer_sigma=0.5,
        buzz_confidence=0.82,  # 适度抢答
        accuracy=0.87,         # 良好准确率
        chat_react_prob=0.28
    ),
    "casual": PersonalityProfile(
        name="随缘新手型",
        tag="🍀休闲萌新",
        char_read_sec=0.080,   # 阅读偏慢
        buzz_mu=1.20,          # 犹豫迟疑
        buzz_sigma=0.45,
        min_buzz_delay=2.50,   # 抢答耗时约 2.5~4.2 秒
        answer_mu=3.5,         # 思考慢
        answer_sigma=0.8,
        buzz_confidence=0.52,  # 经常不抢，把答题机会大方留给人类玩家！
        accuracy=0.68,         # 偶尔猜错
        chat_react_prob=0.30
    )
}

# 内置核心题库知识点先验库（模拟人类选手的常识储备）
KNOWLEDGE_BASE = {
    "面向连接": "B",
    "字节流": "B",
    "握手": "B",
    "三次": "B",
    "粘包": "D",
    "成帧": "D",
    "滑动窗口": "A",
    "流量控制": "A",
    "6.5840": "B",
    "幂等": "B",
    "慢客户端": "C",
    "背压": "C",
}

# 拟人化情境互动弹幕语料库
SITUATIONAL_QUOTES = {
    "snatched": [
        "手速好快！",
        "慢了0.2秒，厉害了！",
        "这题我也知道，被抢先了！",
        "拼网速甘拜下风~",
        "下次我一定更快！",
        "好敏锐的反应！"
    ],
    "buzz_won": [
        "这题看我的！",
        "稳稳抢到！",
        "哈哈这题我太熟了！",
        "让我来作答！"
    ],
    "answer_correct": [
        "稳稳拿下10分！",
        "计算机网络基础知识立功了~",
        "哈哈，这题完全没难度！",
        "加分很舒服！"
    ],
    "answer_wrong": [
        "哎呀看走眼了，扣5分心疼...",
        "手滑选错了干扰项！",
        "这道题陷阱好深！",
        "呜呜粗心了，下次注意。"
    ],
    "chatter": [
        "大家打得不错，加油！",
        "TCP 字节流协议真的很有意思。",
        "网络编程的抢答延迟控制得真好。",
        "谁现在在积分榜第一呀？",
        "准备好下一题的挑战了吗？",
        "这个游戏界面好炫酷！",
        "期待下一道高难度考题！"
    ]
}


class BotClient:
    """
    自动化测试客户端与拟人化 AI 选手实体。
    支持拟人化认知反应时间模型、高斯时延、性格画像与情境互动。
    """
    def __init__(
        self,
        username: str,
        host: str = "127.0.0.1",
        port: int = 8888,
        mode: BotMode = BotMode.CHATTER,
        role: str = "player",
        personality: Optional[str] = None,
        human_like: bool = True
    ):
        """
        初始化机器人测试实例。
        
        参数:
            username: 机器人昵称
            host: 目标服务器地址
            port: 目标服务器端口
            mode: 运行模式 (BotMode)
            role: "player"(选手) 或 "spectator"(观战者)
            personality: 指定性格画像 ("speedster", "scholar", "balanced", "casual")，若未指定则自动哈希分配
            human_like: 是否启用人类认知反应模型 (默认 True，设为 False 则以纯机器毫秒级压测)
        """
        self.username = username
        self.host = host
        self.port = port
        self.mode = mode
        self.role = role
        self.human_like = human_like

        # 分配性格画像：根据用户名 Hash 均匀映射到四种性格，创造丰富的人机对决生态
        if personality and personality.lower() in PERSONALITIES:
            self.personality = PERSONALITIES[personality.lower()]
        else:
            p_keys = list(PERSONALITIES.keys())
            h = int(hashlib.md5(username.encode()).hexdigest(), 16)
            self.personality = PERSONALITIES[p_keys[h % len(p_keys)]]

        self.client = ChatClient(host=host, port=port)
        self.latencies: List[float] = []  # 记录端到端消息往返延迟 (秒)
        self.messages_sent = 0
        self.messages_received = 0
        self.buzzes_attempted = 0         # 尝试抢答次数
        self.buzzes_won = 0               # 率先抢到答题权次数
        self.answers_submitted = 0        # 提交作答次数
        self.running = False
        self._action_task: Optional[asyncio.Task] = None

        # 题目与抢答异步任务调度
        self._active_question: Optional[Dict[str, Any]] = None
        self._buzz_task: Optional[asyncio.Task] = None

    async def start(self, target_room_id: Optional[str] = None) -> None:
        """
        启动机器人：连接服务器、完成登录握手、加入房间并拉起对应行为循环。
        """
        self.running = True

        if self.mode == BotMode.SLOW_READER:
            await self._run_slow_reader(target_room_id)
            return

        if self.mode == BotMode.FAULT_INJECTOR:
            await self._run_fault_injector()
            return

        # 正常业务机器人生命周期
        await self.client.connect()
        self.client.on_message_callback = self._on_message
        await self.client.login(self.username)

        # 加入或新建房间
        if target_room_id:
            try:
                await self.client.join_room(target_room_id, role=self.role)
            except Exception:
                pass
        else:
            lobby = await self.client.get_lobby_list()
            rooms = lobby.get("rooms", [])
            if rooms:
                await self.client.join_room(rooms[0]["room_id"], role=self.role)
            else:
                room = await self.client.create_room(f"Room_{self.username}")
                target_room_id = room["room_id"]

        self._action_task = asyncio.create_task(self._action_loop(), name=f"bot-{self.username}")

    async def stop(self) -> None:
        """
        停止机器人并优雅登出网络连接。
        """
        self.running = False
        if self._action_task and not self._action_task.done():
            self._action_task.cancel()
        if self._buzz_task and not self._buzz_task.done():
            self._buzz_task.cancel()
        await self.client.logout()

    def _on_message(self, msg: Message) -> None:
        """
        下行消息统一接收处理钩子。
        统计收包数量，计算端到端通信延迟，并触发拟人化反应与情绪互动。
        """
        self.messages_received += 1
        mtype = msg.msg_type

        # 度量端到端单向分发延迟 (Latency Tracking)
        sent_ts = msg.data.get("timestamp") or msg.timestamp
        if sent_ts:
            latency = time.time() - sent_ts
            if 0 <= latency < 10.0:
                self.latencies.append(latency)

        if self.mode == BotMode.BUZZER:
            # 1. 新题目出题广播：开启拟人化审题与抢答调度
            if mtype == MessageType.QUIZ_QUESTION.value:
                self._active_question = msg.data
                if self._buzz_task and not self._buzz_task.done():
                    self._buzz_task.cancel()
                self._buzz_task = asyncio.create_task(self._simulate_buzz(msg.data))

            # 2. 抢答结果广播：仲裁出本题抢答者
            elif mtype == MessageType.BUZZ_RESULT.value:
                winner = msg.data.get("buzzed_by")
                # 无论谁抢到，当前题目的抢答阶段已关闭，取消自己正在等待的抢答任务
                if self._buzz_task and not self._buzz_task.done():
                    self._buzz_task.cancel()

                if winner == self.username:
                    self.buzzes_won += 1
                    # 自己胜出：模拟看选项思考过程并提交答案
                    asyncio.create_task(self._simulate_answer())
                    if self.human_like:
                        asyncio.create_task(self._maybe_send_situational_chat("buzz_won"))
                else:
                    # 被其他人抢走：有概率触发遗憾感叹弹幕
                    if self.human_like:
                        asyncio.create_task(self._maybe_send_situational_chat("snatched"))

            # 3. 作答结算广播：正误揭晓
            elif mtype == MessageType.ANSWER_RESULT.value:
                buzzed_by = msg.data.get("buzzed_by")
                is_correct = msg.data.get("is_correct", False)
                if buzzed_by == self.username and self.human_like:
                    cat = "answer_correct" if is_correct else "answer_wrong"
                    asyncio.create_task(self._maybe_send_situational_chat(cat))

    def _calc_buzz_delay(self, question_text: str) -> float:
        """
        计算拟人化抢答总延迟时间 (秒)。
        
        【认知心理学计算模型】:
        1. 审题阅读时间: len(question) * char_read_sec
        2. 动作时延与决策思考: random.gauss(buzz_mu, buzz_sigma)
        3. 截断保护: 绝不小于 min_buzz_delay，且在题目有效抢答时限内
        """
        if not self.human_like:
            return random.uniform(0.05, 0.20)  # 纯机器极限压测模式

        q_len = len(question_text or "")
        reading_time = q_len * self.personality.char_read_sec
        # 截断高斯采样，避免极端负值或过大值
        motor_delay = max(0.2, random.gauss(self.personality.buzz_mu, self.personality.buzz_sigma))
        total_delay = max(self.personality.min_buzz_delay, reading_time + motor_delay)
        # 上限保护：不超过 8 秒（题目超时一般为 15 秒）
        return min(total_delay, 8.0)

    def _calc_answer_delay(self) -> float:
        """
        计算获得抢答权后审视选项并作答的思考时延 (秒)。
        """
        if not self.human_like:
            return random.uniform(0.1, 0.3)

        thought_time = random.gauss(self.personality.answer_mu, self.personality.answer_sigma)
        # 人类审题作答一般在 1.5 秒至 5.0 秒之间 (作答上限为 10 秒)
        return max(1.4, min(thought_time, 6.0))

    def _deduce_answer(self) -> str:
        """
        基于常识知识库与性格准确率推理拟人化答案。
        """
        q_data = self._active_question or {}
        q_text = q_data.get("question", "")
        options = q_data.get("options", ["A", "B", "C", "D"])
        
        # 提取合法选项字母
        valid_letters = []
        for opt in options:
            if isinstance(opt, str) and len(opt) > 0 and opt[0].upper() in ("A", "B", "C", "D"):
                valid_letters.append(opt[0].upper())
        if not valid_letters:
            valid_letters = ["A", "B", "C", "D"]

        # 尝试从知识库匹配正确答案
        correct_opt = None
        for kw, ans in KNOWLEDGE_BASE.items():
            if kw in q_text:
                correct_opt = ans
                break

        if not correct_opt or correct_opt not in valid_letters:
            correct_opt = random.choice(valid_letters)

        # 拟人化正误决策：按个性准确率决定是选正确答案还是误选干扰项
        if random.random() < self.personality.accuracy:
            return correct_opt
        else:
            # 选一个人类容易犯错的干扰项
            distractors = [l for l in valid_letters if l != correct_opt]
            return random.choice(distractors) if distractors else correct_opt

    async def _simulate_buzz(self, question_data: Dict[str, Any]) -> None:
        """
        模拟人类选手审题、判断与抢答动作。
        """
        q_text = question_data.get("question", "")
        
        # 抢答意愿检测：人类选手并非每道题都抢，没把握时会放弃或迟疑
        if self.human_like and random.random() > self.personality.buzz_confidence:
            # 放弃或极大推迟抢答（给人类玩家留出宝贵抢答空间）
            logger.debug(f"Bot {self.username} ({self.personality.name}) decided to pass on this question.")
            return

        delay = self._calc_buzz_delay(q_text)
        logger.debug(f"Bot {self.username} [{self.personality.tag}] planned buzz delay: {delay:.2f}s")
        
        try:
            await asyncio.sleep(delay)
            if self.running and self.client.current_room_id:
                self.buzzes_attempted += 1
                await self.client.claim_buzz()
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    async def _simulate_answer(self) -> None:
        """
        获得抢答权后，模拟人类审视 A/B/C/D 选项并审慎作答。
        """
        thought_delay = self._calc_answer_delay()
        logger.debug(f"Bot {self.username} thinking about answer for {thought_delay:.2f}s...")
        
        try:
            await asyncio.sleep(thought_delay)
            if self.running and self.client.current_room_id:
                choice = self._deduce_answer()
                self.answers_submitted += 1
                await self.client.submit_answer(choice)
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    async def _maybe_send_situational_chat(self, category: str) -> None:
        """
        模拟人类选手在特定情境下自发发送聊天弹幕或吐槽。
        带有自然的打字思考延迟，避免机械秒发。
        """
        if not self.human_like or not self.client.current_room_id:
            return

        # 根据性格的互动概率进行判定
        if random.random() > self.personality.chat_react_prob:
            return

        quotes = SITUATIONAL_QUOTES.get(category, [])
        if not quotes:
            return

        text = random.choice(quotes)
        # 模拟打字延迟 0.6s ~ 1.8s
        typing_delay = random.uniform(0.6, 1.8)
        try:
            await asyncio.sleep(typing_delay)
            if self.running and self.client.current_room_id:
                await self.client.send_room_chat(text)
        except (asyncio.CancelledError, Exception):
            pass

    async def _action_loop(self) -> None:
        """
        闲聊模式机器人的周期性发言协程。
        优化发言频率与文本内容，符合真人交谈节奏。
        """
        # 第一条消息快速发出（0.3s~0.8s），确保高并发压测与自动化测试正常收发
        first_wait = random.uniform(0.3, 0.8) if not self.human_like else random.uniform(0.5, 1.2)
        await asyncio.sleep(first_wait)

        while self.running:
            try:
                if self.mode == BotMode.CHATTER and self.client.current_room_id:
                    if self.human_like:
                        msg_text = random.choice(SITUATIONAL_QUOTES["chatter"])
                    else:
                        msg_text = f"[{self.username}] Test chatter #{self.messages_sent + 1}"
                    
                    await self.client.send_room_chat(msg_text)
                    self.messages_sent += 1

                # 间隔时间：压测模式 0.8s~2.0s；拟人化模式 3.0s~7.0s
                interval = random.uniform(0.8, 2.0) if not self.human_like else random.uniform(2.5, 6.0)
                await asyncio.sleep(interval)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning(f"Bot {self.username} loop error: {e}")
                await asyncio.sleep(1.0)

    async def _run_slow_reader(self, target_room_id: Optional[str]) -> None:
        """
        慢读取测试机器人：正常建立连接并加入房间后，故意彻底拒绝从套接字读取数据。
        """
        reader, writer = await asyncio.open_connection(self.host, self.port)
        login_msg = Message(msg_type=MessageType.LOGIN, data={"username": self.username})
        writer.write(login_msg.to_frame())
        await writer.drain()

        framer = StreamFramer()
        while True:
            chunk = await reader.read(4096)
            framer.feed_data(chunk)
            frame = framer.pop_frame()
            if frame:
                login_resp = Message.from_frame_payload(frame)
                session_id = login_resp.data["session_id"]
                break

        rid = target_room_id or "room_1"
        join_msg = Message(msg_type=MessageType.JOIN_ROOM, session_id=session_id, data={"room_id": rid})
        writer.write(join_msg.to_frame())
        await writer.drain()

        logger.info(f"Slow reader bot '{self.username}' joined {rid}. NOW FREEZING READ BUFFER!")
        while self.running:
            await asyncio.sleep(1.0)

        writer.close()
        await writer.wait_closed()

    async def _run_fault_injector(self) -> None:
        """
        故障注入机器人：故意向服务端发送单字节切片、粘连报文及畸变 JSON，测试健壮性与防崩溃能力。
        """
        reader, writer = await asyncio.open_connection(self.host, self.port)

        login_bytes = Message(msg_type=MessageType.LOGIN, data={"username": self.username}).to_frame()
        for b in login_bytes:
            writer.write(bytes([b]))
            await writer.drain()
            await asyncio.sleep(0.01)

        pings = b"".join(Message(msg_type=MessageType.PING).to_frame() for _ in range(3))
        writer.write(pings)
        await writer.drain()

        bad_json = encode_frame(b"{this_is_not_json}")
        writer.write(bad_json)
        await writer.drain()

        await asyncio.sleep(1.0)
        writer.close()
        await writer.wait_closed()


