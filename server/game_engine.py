"""
多人互动知识抢答游戏引擎 (Quiz Game Engine).

【计算机科学核心知识点】:
1. 有限状态机 (Finite State Machine, FSM):
   游戏生命周期通过受控状态严密流转：
   IDLE(空闲/准备) -> QUESTION_ACTIVE(出题中/开放抢答) -> BUZZ_LOCKED(有人抢答/锁定)
   -> ROUND_FINISHED(本轮结算) -> GAME_OVER(比赛结束).
   状态转移严格单向受控，有效防止非答题阶段非法作答或重复抢答。
2. 并发互斥与临界区保护 (Concurrency Control & Mutex Lock):
   在网络抢答场景中，毫秒甚至微秒级会有多个客户端同时发送抢答请求（竞态条件 Race Condition）。
   通过 asyncio.Lock 协程互斥锁将抢答仲裁纳入严格的原子临界区，保证“先到先得”，
   绝对避免多名选手同时抢到同一题的“双赢家”异常。
3. 基于角色的访问控制 (Role-Based Access Control, RBAC):
   严格区分普通参赛选手 (player) 与观战者 (spectator)。观战者仅具备事件订阅接收权限，
   在引擎入口处拦截其抢答操作。
4. 事件溯源与对局回放 (Event Sourcing & Replay History):
   将每轮的题目、选手抢答耗时、提交答案、对错与得分记录为不可变事件列表，
   既用于前端对局复盘回放，也为断线重连提供状态同步凭据。
"""

import asyncio
import json
import logging
import os
import time
from enum import Enum
from typing import Dict, List, Any, Optional, Tuple

logger = logging.getLogger("server.game")


class GameState(str, Enum):
    """
    游戏有限状态机 (FSM) 状态枚举。
    """
    IDLE = "IDLE"                      # 空闲/等待房主开始比赛
    QUESTION_ACTIVE = "QUESTION_ACTIVE"  # 题目激活中，开放所有人抢答 (Buzz-in)
    BUZZ_LOCKED = "BUZZ_LOCKED"          # 已有选手抢到题目，抢答权锁定，等待该选手作答
    ROUND_FINISHED = "ROUND_FINISHED"    # 当前回合已作答或超时，完成结算
    GAME_OVER = "GAME_OVER"              # 题库全部回答完毕，比赛终止


# 预置题库：包含计算机网络、操作系统与分布式系统核心考点
DEFAULT_QUESTIONS = [
    {
        "id": 1,
        "question": "TCP 是面向连接的、可靠的、基于什么的传输层协议？",
        "options": ["A. 消息报文", "B. 字节流", "C. 数据报", "D. 字符流"],
        "answer": "B"
    },
    {
        "id": 2,
        "question": "TCP 建立连接需要进行几次握手？",
        "options": ["A. 两次", "B. 三次", "C. 四次", "D. 一次"],
        "answer": "B"
    },
    {
        "id": 3,
        "question": "为了解决 TCP 粘包和半包问题，常用哪种应用层边界成帧方案？",
        "options": ["A. 固定长度", "B. 特殊分隔符", "C. 长度前缀 (TLV/Length-Prefix)", "D. 以上皆可"],
        "answer": "D"
    },
    {
        "id": 4,
        "question": "TCP 在发送端或接收端处理能力不匹配时，使用什么机制进行流量控制？",
        "options": ["A. 滑动窗口", "B. 拥塞窗口", "C. 慢启动", "D. 校验和"],
        "answer": "A"
    },
    {
        "id": 5,
        "question": "MIT 6.5840 中用于防止网络重发导致重复执行的机制是？",
        "options": ["A. 锁机制", "B. request_id 幂等去重", "C. 增加超时时间", "D. 广播通知"],
        "answer": "B"
    },
    {
        "id": 6,
        "question": "当慢客户端读取迟缓导致服务端队列爆满时，应当采取什么措施保护整体系统？",
        "options": ["A. 无限扩充内存", "B. 阻塞等待该客户端", "C. 背压 (Backpressure) 与丢弃/断开", "D. 挂起服务端"],
        "answer": "C"
    }
]


class QuestionBank:
    """
    全局题库管理中心 (Global Question Bank Manager).
    负责题目的持久化存储、动态增删改查、批量导入导出以及对战房间题库同步。
    """
    def __init__(self, storage_path: Optional[str] = None):
        if storage_path is None:
            storage_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "questions.json")
        self.storage_path = storage_path
        self.questions: List[Dict[str, Any]] = []
        self.load()

    def load(self) -> None:
        """从 JSON 加载题目，不存在则使用 DEFAULT_QUESTIONS 初始化"""
        if os.path.exists(self.storage_path):
            try:
                with open(self.storage_path, "r", encoding="utf-8") as f:
                    self.questions = json.load(f)
                logger.info(f"Loaded {len(self.questions)} questions from {self.storage_path}")
                return
            except Exception as e:
                logger.error(f"Failed to load questions from {self.storage_path}: {e}")
        self.questions = [dict(q) for q in DEFAULT_QUESTIONS]
        self.save()

    def save(self) -> None:
        """将题库保存至 JSON 文件"""
        try:
            with open(self.storage_path, "w", encoding="utf-8") as f:
                json.dump(self.questions, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Failed to save questions to {self.storage_path}: {e}")

    def get_all(self) -> List[Dict[str, Any]]:
        return list(self.questions)

    def add_question(self, question: str, options: List[str], answer: str, category: str = "计算机网络") -> Dict[str, Any]:
        next_id = max([q.get("id", 0) for q in self.questions], default=0) + 1
        new_q = {
            "id": next_id,
            "question": question.strip(),
            "options": options,
            "answer": answer.strip().upper(),
            "category": category.strip()
        }
        self.questions.append(new_q)
        self.save()
        return new_q

    def delete_question(self, qid: int) -> bool:
        before_len = len(self.questions)
        self.questions = [q for q in self.questions if q.get("id") != qid]
        if len(self.questions) < before_len:
            self.save()
            return True
        return False

    def import_questions(self, raw_data: Any) -> Tuple[int, int]:
        """批量导入题目 (支持 List[Dict] 或 JSON 格式文本)"""
        items: List[Dict[str, Any]] = []
        if isinstance(raw_data, str):
            try:
                parsed = json.loads(raw_data)
                if isinstance(parsed, list):
                    items = parsed
                elif isinstance(parsed, dict) and "questions" in parsed:
                    items = parsed["questions"]
            except Exception:
                pass
        elif isinstance(raw_data, list):
            items = raw_data

        imported = 0
        skipped = 0
        for item in items:
            q_text = item.get("question", "").strip()
            opts = item.get("options", [])
            ans = item.get("answer", "").strip().upper()
            if q_text and len(opts) >= 2 and ans:
                if any(q["question"] == q_text for q in self.questions):
                    skipped += 1
                    continue
                self.add_question(q_text, opts, ans, category=item.get("category", "综合知识"))
                imported += 1
            else:
                skipped += 1
        return imported, skipped


_question_bank_instance: Optional[QuestionBank] = None


def get_question_bank() -> QuestionBank:
    """获取全局单例题库管理器"""
    global _question_bank_instance
    if _question_bank_instance is None:
        _question_bank_instance = QuestionBank()
    return _question_bank_instance


class QuizGameEngine:
    """
    房间级原子抢答游戏引擎 (Room-scoped Atomic Buzz Quiz Game Engine)。
    负责单房间内游戏流程推进、竞态仲裁、积分计算及回放记录生成。
    """
    def __init__(self, room_id: str, questions: Optional[List[Dict[str, Any]]] = None):
        """
        初始化游戏引擎实例。
        
        参数:
            room_id: 绑定的房间唯一标识符
            questions: 可选的自定义题库，若未提供则使用题库管理中心的最新题目
        """
        self.room_id = room_id
        self.questions = questions or list(get_question_bank().get_all())
        self.state = GameState.IDLE
        self.current_round_idx = -1
        self.current_question: Optional[Dict[str, Any]] = None
        
        # 抢答仲裁状态字段
        self.buzzed_by: Optional[str] = None          # 抢到本题抢答权的玩家昵称
        self.buzz_time: Optional[float] = None         # 抢到题目的绝对时间戳 (秒)
        self.question_start_time: Optional[float] = None  # 题目向客户端广播公布的时间戳 (秒)
        self.buzz_timeout_sec: float = 15.0            # 抢答超时上限 (15 秒内无人抢则自动跳过)
        self.answer_timeout_sec: float = 10.0          # 抢到题目后的限新作答时长 (10 秒)
        
        # 并发控制锁：用于在多协程并发场景下保证抢答仲裁的原子性 (Critical Section Protection)
        self._lock = asyncio.Lock()

        # 积分榜字典：用户名 (username) -> 当前积分 (int)
        self.scores: Dict[str, int] = {}

        # 对局历史回放日志：每轮结算后的不可变事件列表 (Event Sourcing)
        self.replay_history: List[Dict[str, Any]] = []

    def start_game(self) -> Dict[str, Any]:
        """
        启动新一局比赛，重置所有对局状态和历史记录。
        
        返回:
            包含启动状态与总题数的元数据字典
        """
        self.state = GameState.IDLE
        self.current_round_idx = -1
        self.scores.clear()
        self.replay_history.clear()
        return {"status": "started", "total_questions": len(self.questions)}

    def next_round(self) -> Optional[Dict[str, Any]]:
        """
        推进至下一轮题目。
        若题库已耗尽，则自动切换状态至 GAME_OVER 并返回 None。
        
        返回:
            若有下一题，返回包含轮次、题目文本、选项及限时的字典；若比赛结束返回 None
        """
        self.current_round_idx += 1
        if self.current_round_idx >= len(self.questions):
            self.state = GameState.GAME_OVER
            self.current_question = None
            return None

        self.current_question = self.questions[self.current_round_idx]
        self.state = GameState.QUESTION_ACTIVE
        self.buzzed_by = None
        self.buzz_time = None
        self.question_start_time = time.time()

        return {
            "round": self.current_round_idx + 1,
            "total_rounds": len(self.questions),
            "question_id": self.current_question["id"],
            "question": self.current_question["question"],
            "options": self.current_question["options"],
            "time_limit": self.buzz_timeout_sec
        }

    async def claim_buzz(self, username: str, role: str) -> Tuple[bool, str]:
        """
        原子抢答仲裁 (Atomic Buzz Arbitration)。
        
        【并发核心 - 临界区保护】:
        多个玩家的抢答网络报文可能在同一个事件循环调度周期内到达服务端。
        通过 `async with self._lock:` 临界区将并发竞争串行化：
        1. 检查角色权限：观战者 (spectator) 无权抢答。
        2. 检查状态：只有处于 QUESTION_ACTIVE 时，第一个进入临界区的玩家才能成功。
        3. 立即将状态置为 BUZZ_LOCKED，后续等待锁的竞争者释放锁后发现状态已变，直接判定失败。
        
        参数:
            username: 尝试抢答的用户名
            role: 用户角色 ("player" 或 "spectator")
            
        返回:
            Tuple[bool, str]: (是否抢答成功, 抢到者用户名或失败原因提示)
        """
        # 基于角色的访问控制检查 (RBAC Check)
        if role == "spectator":
            return False, "观战者不能参与抢答！"

        async with self._lock:
            # 状态检查：必须在题目激活且尚未有人锁定的状态
            if self.state != GameState.QUESTION_ACTIVE:
                if self.state == GameState.BUZZ_LOCKED:
                    return False, f"慢了一步！已被 {self.buzzed_by} 率先抢答。"
                return False, f"当前不在抢答环节 (状态: {self.state.value})"

            # 成功决出唯一的抢答赢家 (First-Winner Policy)
            self.state = GameState.BUZZ_LOCKED
            self.buzzed_by = username
            self.buzz_time = time.time()
            elapsed = round(self.buzz_time - (self.question_start_time or self.buzz_time), 3)
            logger.info(f"[BUZZ] Room {self.room_id} won by {username} in {elapsed}s")
            return True, username

    async def submit_answer(self, username: str, answer: str) -> Tuple[bool, Dict[str, Any]]:
        """
        仲裁作答选手的答案并更新积分 (Submit & Arbitrate Answer)。
        
        【安全与一致性校验】:
        1. 必须处于 BUZZ_LOCKED 锁定状态。
        2. 只有当前持有抢答权的选手 (self.buzzed_by) 才有权提交答案，防范其他玩家越权作答。
        3. 答对加 10 分，答错扣 5 分。
        4. 生成不可变回放事件并追加至 replay_history。
        
        参数:
            username: 提交答案的用户名
            answer: 提交的答案选项 (如 'A', 'B', 'C', 'D')
            
        返回:
            Tuple[bool, Dict[str, Any]]: (作答仲裁是否合法执行, 结算数据字典或错误信息)
        """
        async with self._lock:
            if self.state != GameState.BUZZ_LOCKED:
                return False, {"error": "当前没有选手获得抢答权或题目已结束"}

            # 防越权校验：非抢答成功的选手禁止作答
            if self.buzzed_by != username:
                return False, {"error": f"只有抢答成功的选手 ({self.buzzed_by}) 才能作答！"}

            correct_ans = self.current_question["answer"].strip().upper()
            submitted = answer.strip().upper()
            is_correct = (submitted == correct_ans)

            # 初始化玩家积分记录
            if username not in self.scores:
                self.scores[username] = 0

            # 积分策略：答对 +10 分，答错惩罚 -5 分
            delta = 10 if is_correct else -5
            self.scores[username] += delta

            # 保存对局回放快照 (Event Sourcing Snapshot)
            record = {
                "round": self.current_round_idx + 1,
                "question": self.current_question["question"],
                "correct_answer": correct_ans,
                "buzzed_by": username,
                "submitted_answer": submitted,
                "is_correct": is_correct,
                "points_awarded": delta,
                "timestamp": time.time(),
                "scores_after": dict(self.scores)
            }
            self.replay_history.append(record)
            self.state = GameState.ROUND_FINISHED

            return True, {
                "is_correct": is_correct,
                "buzzed_by": username,
                "submitted": submitted,
                "correct_answer": correct_ans,
                "delta": delta,
                "current_score": self.scores[username],
                "scoreboard": self.get_scoreboard()
            }

    def skip_or_timeout_round(self) -> Dict[str, Any]:
        """
        处理抢答超时或作答超时事件 (Timeout Handling)。
        当一题在限时内无人抢答，或者抢到者未在限时内提交答案时由调度器调用。
        
        返回:
            包含正确答案与超时状态的回合结算字典
        """
        if not self.current_question:
            return {}
        correct_ans = self.current_question["answer"]
        self.state = GameState.ROUND_FINISHED
        record = {
            "round": self.current_round_idx + 1,
            "question": self.current_question["question"],
            "correct_answer": correct_ans,
            "buzzed_by": None,
            "submitted_answer": None,
            "is_correct": False,
            "points_awarded": 0,
            "timestamp": time.time(),
            "scores_after": dict(self.scores)
        }
        self.replay_history.append(record)
        return {"round": self.current_round_idx + 1, "correct_answer": correct_ans, "status": "timeout"}

    def get_scoreboard(self) -> List[Dict[str, Any]]:
        """
        获取当前排名的积分榜列表。
        按积分降序排序，并赋予排名位次 (Rank)。
        
        返回:
            形如 [{"rank": 1, "username": "alice", "score": 20}, ...] 的列表
        """
        sorted_ranks = sorted(self.scores.items(), key=lambda x: x[1], reverse=True)
        return [{"rank": idx + 1, "username": u, "score": s} for idx, (u, s) in enumerate(sorted_ranks)]

    def get_replay_history(self) -> List[Dict[str, Any]]:
        """
        获取当前房间完整的各回合回放日志。
        
        返回:
            包含各轮次详细答题历史记录的列表快照
        """
        return list(self.replay_history)

