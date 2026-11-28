"""
敏感词审查与内容安全过滤引擎 (Content Censorship & Moderation Engine).

【计算机网络与系统架构核心知识点】:
1. 确定性有限状态自动机与前缀树 (DFA / Trie Tree Algorithm):
   - 相比传统多模式匹配 (暴力或简单正则) O(N * M) 复杂度，DFA 算法只需一次线性扫描 O(N)，
     其中 N 为输入文本长度，与敏感词库规模 M 完全解耦，支持万级词库毫秒级极速检测。
2. 防混淆文本规整化 (Anti-Obfuscation Text Normalization):
   - 针对中文黑灰产常用的干扰变形手段 (插入特殊符号、全角半角转换、空格填充、大小写混用)，
     通过预处理映射表在归一化字符流与原始字符物理偏移量之间建立双向映射，
     实现 "检得出 (精确识别) 且 遮得全 (原样位置掩码替换)"。
3. 多策略合规拦截体系 (Multi-Level Moderation Policies):
   - 掩码替换 (MASK): 将违规字符平滑替换为星号 (***)，保障用户体验与交流顺畅；
   - 直接阻断 (BLOCK): 严正拦截严重违禁信息，抛出安全异常并通知发送方；
   - 仅审计记录 (AUDIT): 灰度静默放行，同时向管理员审计流中沉淀违规行为画像。
4. 动态在线热加载与持久化 (Dynamic Hot-Reloading & Persistence):
   - 运行时支持增删敏感词条并毫秒级重构 Trie 树，自动落盘同步至 JSON 词库。
"""

import json
import logging
import os
import re
import time
import uuid
from collections import deque
from typing import Dict, List, Optional, Tuple, Set, Any

logger = logging.getLogger("server.censor")

# 默认跳过的混淆插入字符 (空格、标点符号、特殊连接符)
OBFUSCATION_CHARS = set(" \t\r\n`~!@#$%^&*()-_=+[{]}\\|;:'\",<.>/?·！￥…（）—【】、；：‘’“”《》？，。~·_#*@")

# 常用敏感汉字拼音映射表 (涵盖涉政、涉赌、涉黄、暴恐与辱骂高频字，用于全拼/缩写/混合变体防绕过检测)
PINYIN_MAP: Dict[str, str] = {
    # 辱骂/低俗
    "傻": "sha", "逼": "bi", "操": "cao", "肏": "cao", "妈": "ma", "爸": "ba", "日": "ri",
    "干": "gan", "死": "si", "狗": "gou", "杂": "za", "种": "zhong", "贱": "jian", "婊": "biao",
    "子": "zi", "屌": "diao", "叼": "diao", "批": "pi", "屁": "pi", "滚": "gun", "蛋": "dan",
    "蠢": "chun", "呆": "dai", "弱": "ruo", "智": "zhi", "废": "fei", "物": "wu", "脑": "nao",
    "残": "can", "牲": "sheng", "口": "kou", "畜": "chu", "生": "sheng", "你": "ni", "他": "ta",
    "爷": "ye", "奶": "nai", "孙": "sun", "娘": "niang", "骚": "sao", "货": "huo", "烂": "lan",
    # 色情/低俗
    "黄": "huang", "色": "se", "情": "qing", "裸": "luo", "聊": "liao", "拍": "pai", "照": "zhao",
    "约": "yue", "炮": "pao", "嫖": "piao", "娼": "chang", "幼": "you", "女": "nv", "童": "tong",
    "做": "zuo", "爱": "ai", "交": "jiao", "配": "pei", "春": "chun", "药": "yao", "迷": "mi",
    "魂": "hun", "催": "cui", "偷": "tou", "窥": "kui", "自": "zi", "慰": "wei",
    "趣": "qu", "内": "nei", "衣": "yi", "诱": "you", "惑": "huo", "无": "wu", "码": "ma",
    # 赌博/诈骗/黑产
    "赌": "du", "博": "bo", "彩": "cai", "票": "piao", "六": "liu", "合": "he", "发": "fa",
    "代": "dai", "开": "kai", "增": "zeng", "值": "zhi", "税": "shui", "办": "ban",
    "假": "jia", "证": "zheng", "兼": "jian", "职": "zhi", "刷": "shua", "单": "dan", "高": "gao",
    "利": "li", "贷": "dai", "套": "tao", "现": "xian", "黑": "hei", "客": "ke", "攻": "gong",
    "击": "ji", "透": "tou", "视": "shi", "挂": "gua", "外": "wai", "私": "si", "服": "fu",
    "木": "mu", "马": "ma", "病": "bing", "毒": "du", "钓": "diao", "鱼": "yu",
    # 暴恐/违禁品
    "枪": "qiang", "支": "zhi", "弹": "dan", "雷": "lei", "管": "guan", "炸": "zha",
    "冰": "bing", "大": "da", "麻": "ma", "海": "hai", "洛": "luo",
    "因": "yin", "白": "bai", "粉": "fen", "吸": "xi", "贩": "fan", "军": "jun", "火": "huo",
    "弓": "gong", "弩": "nu", "管制": "guanzhi", "刀": "dao", "具": "ju", "杀": "sha", "手": "shou",
    # 涉政/反宣
    "共": "gong", "产": "chan", "党": "dang", "法": "fa", "轮": "lun", "功": "gong", "李": "li",
    "洪": "hong", "志": "zhi", "纪": "ji", "元": "yuan", "唐": "tang", "人": "ren", "反": "fan",
    "政": "zheng", "府": "fu", "颠": "dian", "覆": "fu", "暴": "bao", "乱": "luan", "游": "you",
    "行": "xing", "示": "shi", "威": "wei", "独": "du", "立": "li", "藏": "zang", "疆": "jiang",
    "台": "tai"
}


def word_to_pinyin(text: str) -> Optional[str]:
    """将敏感中文词条转换为全拼 (小写字母)，无法完全转换时返回 None"""
    py_parts = []
    for ch in text:
        if ch in PINYIN_MAP:
            py_parts.append(PINYIN_MAP[ch])
        elif ch.isascii() and ch.isalnum():
            py_parts.append(ch.lower())
        else:
            return None
    return "".join(py_parts) if py_parts else None


class TrieNode:
    """前缀树节点 (DFA State Node)"""
    __slots__ = ("children", "is_end", "category", "word", "is_pinyin")

    def __init__(self):
        self.children: Dict[str, TrieNode] = {}
        self.is_end: bool = False
        self.category: str = "general"
        self.word: str = ""
        self.is_pinyin: bool = False


class CensorEngine:
    """
    中央内容安全审查与敏感词过滤引擎 (Central Censorship Engine).
    采用高效 DFA 算法，单例维护全局词库，支持抗混淆扫描与动态审计。
    """
    def __init__(self, dict_path: Optional[str] = None):
        if dict_path is None:
            dict_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sensitive_words.json")
        self.dict_path = dict_path

        self.root = TrieNode()
        self.categories: Dict[str, str] = {}
        self.word_count: int = 0
        self.node_count: int = 0
        
        # 审查模式: "mask" (替换掩码), "block" (直接拦截报错), "audit" (仅记录日志)
        self.mode: str = "mask"
        self.mask_char: str = "*"

        # 违规拦截审计流 (保留最近 1000 条审计记录)
        self.audit_logs: deque = deque(maxlen=1000)

        # 统计计数器
        self.stats = {
            "total_checked": 0,
            "violations_detected": 0,
            "masked_count": 0,
            "blocked_count": 0,
            "start_time": time.time()
        }

        self.load_dictionary()

    def _fullwidth_to_halfwidth(self, ustring: str) -> str:
        """全角字符转半角字符 (Full-width to Half-width Normalization)"""
        rstring = ""
        for uchar in ustring:
            inside_code = ord(uchar)
            if inside_code == 12288:
                inside_code = 32
            elif 65281 <= inside_code <= 65374:
                inside_code -= 65248
            rstring += chr(inside_code)
        return rstring

    def load_dictionary(self) -> None:
        """从 JSON 词库文件加载敏感词并构建 DFA Trie 树"""
        self.root = TrieNode()
        self.word_count = 0
        self.node_count = 1

        if not os.path.exists(self.dict_path):
            logger.warning(f"Sensitive words file not found at {self.dict_path}")
            return

        try:
            with open(self.dict_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            
            self.categories = data.get("categories", {})
            words_list = data.get("words", [])

            for item in words_list:
                word = item.get("word", "").strip()
                category = item.get("category", "general")
                if word:
                    self._insert_word_into_trie(word, category)

            logger.info(f"Loaded {self.word_count} sensitive words into DFA Trie (Nodes: {self.node_count})")
        except Exception as e:
            logger.error(f"Failed to load sensitive words dictionary: {e}")

    def word_to_pinyin(self, text: str) -> Optional[str]:
        """将敏感中文词条转换为全拼 (小写字母)，无法完全转换时返回 None"""
        return word_to_pinyin(text)

    def _insert_word_into_trie(self, word: str, category: str, is_pinyin: bool = False) -> None:
        """向 Trie 树中插入归一化后的敏感词条 (支持自动生成全拼别名防绕过)"""
        norm_word = self._fullwidth_to_halfwidth(word).lower()
        node = self.root
        for char in norm_word:
            if char not in node.children:
                node.children[char] = TrieNode()
                self.node_count += 1
            node = node.children[char]
        node.is_end = True
        node.category = category
        node.word = word
        node.is_pinyin = is_pinyin
        self.word_count += 1

        # 若为常规词条，自动派生拼音版 DFA 别名路径 (用于变体与全拼防绕过检测)
        if not is_pinyin:
            py = self.word_to_pinyin(word)
            if py and py != norm_word and len(py) >= 3:
                self._insert_word_into_trie(py, category, is_pinyin=True)

    def save_dictionary(self) -> None:
        """将当前词库持久化回写至 JSON 文件"""
        words = self.get_all_words()
        data = {
            "categories": self.categories,
            "words": words
        }
        try:
            with open(self.dict_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            logger.info(f"Saved {len(words)} sensitive words to {self.dict_path}")
        except Exception as e:
            logger.error(f"Failed to save sensitive words dictionary: {e}")

    def add_word(self, word: str, category: str = "general") -> bool:
        """动态新增敏感词并更新 Trie 树与文件"""
        clean_word = word.strip()
        if not clean_word:
            return False

        # 检查是否已存在
        matches = self.check_sensitive(clean_word)
        if clean_word in matches:
            return False

        self._insert_word_into_trie(clean_word, category)
        self.save_dictionary()
        return True

    def import_words(self, words_input: Any, default_category: str = "general") -> Tuple[int, int]:
        """
        批量导入敏感词库 (Batch Import Sensitive Words).
        支持列表 (List[str] / List[Dict]) 或多行纯文本 (TXT) 格式。
        自动去重、跳过注释行，并实时重构 DFA Trie 树且落盘持久化。
        
        返回:
            (成功导入数量, 跳过/重复数量)
        """
        raw_items: List[Tuple[str, str]] = []

        if isinstance(words_input, str):
            # 多行纯文本格式解析
            lines = words_input.splitlines()
            for line in lines:
                clean_line = line.strip()
                if not clean_line or clean_line.startswith("#") or clean_line.startswith("//"):
                    continue
                # 支持 "词条,分类" 或 "词条" 格式
                if "," in clean_line:
                    parts = clean_line.split(",", 1)
                    raw_items.append((parts[0].strip(), parts[1].strip() or default_category))
                else:
                    raw_items.append((clean_line, default_category))
        elif isinstance(words_input, list):
            for item in words_input:
                if isinstance(item, dict):
                    w = item.get("word", "").strip()
                    c = item.get("category", default_category).strip() or default_category
                    if w:
                        raw_items.append((w, c))
                elif isinstance(item, str):
                    clean = item.strip()
                    if clean:
                        raw_items.append((clean, default_category))

        # 收集现有词汇防止重复
        existing_words = {w["word"].lower() for w in self.get_all_words()}

        imported_count = 0
        skipped_count = 0

        for word, cat in raw_items:
            norm_word = self._fullwidth_to_halfwidth(word).lower()
            if not norm_word or norm_word in existing_words:
                skipped_count += 1
                continue

            self._insert_word_into_trie(word, cat)
            existing_words.add(norm_word)
            imported_count += 1

        if imported_count > 0:
            self.save_dictionary()
            logger.info(f"Batch imported {imported_count} words (skipped {skipped_count}). Total words: {self.word_count}")

        return imported_count, skipped_count

    def export_words(self, format_type: str = "json") -> str:
        """导出当前词库数据为 JSON 或 TXT 纯文本格式"""
        words = self.get_all_words()
        if format_type.lower() == "txt":
            return "\n".join([w["word"] for w in words])
        return json.dumps({"categories": self.categories, "words": words}, ensure_ascii=False, indent=2)

    def remove_word(self, word: str) -> bool:
        """从词库中移除指定敏感词并重构 Trie 树"""
        words = self.get_all_words()
        filtered = [w for w in words if w["word"] != word]
        if len(filtered) == len(words):
            return False

        data = {
            "categories": self.categories,
            "words": filtered
        }
        try:
            with open(self.dict_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            self.load_dictionary()
            return True
        except Exception as e:
            logger.error(f"Failed to remove sensitive word: {e}")
            return False

    def get_all_words(self, category: Optional[str] = None) -> List[Dict[str, str]]:
        """遍历 Trie 树收集所有敏感词条 (自动滤除内部派生的拼音别名)"""
        result = []

        def dfs(node: TrieNode):
            if node.is_end and not getattr(node, "is_pinyin", False):
                if not category or node.category == category:
                    result.append({"word": node.word, "category": node.category})
            for child in node.children.values():
                dfs(child)

        dfs(self.root)
        return result

    def scan_matches(self, text: str) -> List[Dict[str, Any]]:
        """
        核心扫描算法：执行防混淆与多音素拼音敏感词匹配 (Dual-Stream Anti-Evasion DFA)。
        
        【算法步骤】:
        1. 通道一 (原始归一化流): 过滤空格与混淆标点符号，进行 DFA 扫描 (匹配汉字及已登记的全拼词条)；
        2. 通道二 (拼音音素音译流): 将文本中的敏感汉字根据 PINYIN_MAP 动态音译为拼音序列，
           映射回原始文本字符坐标区间，高效识别形如 "sha逼"、"傻bi"、"c-a-o-n-i-m-a" 等混合变形；
        3. 双通道区间合并与去重排序。
        """
        if not text:
            return []

        # 通道 1: 原始字符规整化流
        normalized_chars: List[str] = []
        orig_indices: List[int] = []

        for orig_idx, char in enumerate(text):
            norm_char = self._fullwidth_to_halfwidth(char).lower()
            if norm_char not in OBFUSCATION_CHARS:
                normalized_chars.append(norm_char)
                orig_indices.append(orig_idx)

        matches: List[Dict[str, Any]] = self._scan_token_stream(text, normalized_chars, orig_indices)

        # 通道 2: 拼音音素转译流
        py_chars: List[str] = []
        py_indices: List[int] = []
        has_transliteration = False

        for orig_idx, char in enumerate(text):
            norm_char = self._fullwidth_to_halfwidth(char).lower()
            if norm_char in OBFUSCATION_CHARS:
                continue
            if norm_char in PINYIN_MAP:
                has_transliteration = True
                for p_char in PINYIN_MAP[norm_char]:
                    py_chars.append(p_char)
                    py_indices.append(orig_idx)
            else:
                py_chars.append(norm_char)
                py_indices.append(orig_idx)

        if has_transliteration or any(c.isascii() and c.isalpha() for c in normalized_chars):
            py_matches = self._scan_token_stream(text, py_chars, py_indices)
            for pm in py_matches:
                # 若拼音通道命中的区间未被通道 1 覆盖，则作为变体违规纳入
                if not any(pm["start"] < m["end"] and pm["end"] > m["start"] for m in matches):
                    matches.append(pm)

        matches.sort(key=lambda m: m["start"])
        return matches

    def _scan_token_stream(self, text: str, tokens: List[str], indices: List[int]) -> List[Dict[str, Any]]:
        """在给定的规整化字符流上执行 DFA 最长前缀树匹配"""
        matches: List[Dict[str, Any]] = []
        n_tokens = len(tokens)
        i = 0
        while i < n_tokens:
            curr_node = self.root
            match_node = None
            match_end = -1

            for j in range(i, n_tokens):
                char = tokens[j]
                if char not in curr_node.children:
                    break
                curr_node = curr_node.children[char]
                if curr_node.is_end:
                    match_node = curr_node
                    match_end = j

            if match_node and match_end != -1:
                orig_start = indices[i]
                orig_end = indices[match_end] + 1
                matches.append({
                    "word": match_node.word,
                    "category": match_node.category,
                    "start": orig_start,
                    "end": orig_end,
                    "raw_substring": text[orig_start:orig_end]
                })
                i = match_end + 1
            else:
                i += 1
        return matches

    def check_sensitive(self, text: str) -> List[str]:
        """快速检查文本中是否含有敏感词，返回命中的敏感词列表"""
        matches = self.scan_matches(text)
        return [m["word"] for m in matches]

    def filter_text(self, text: str) -> Tuple[str, List[Dict[str, Any]]]:
        """
        对输入文本进行掩码过滤替换 (Masking Filter)。
        将匹配到的违规区间 (包括内部混淆字符) 全部替换为掩码星号。
        """
        matches = self.scan_matches(text)
        if not matches:
            return text, []

        char_list = list(text)
        for m in matches:
            for idx in range(m["start"], m["end"]):
                char_list[idx] = self.mask_char

        return "".join(char_list), matches

    def process_text(
        self,
        text: str,
        username: str = "anonymous",
        channel: str = "world"
    ) -> Tuple[str, List[str], bool]:
        """
        统一业务入口：执行敏感词过滤并记录审计日志。
        
        参数:
            text: 待检测文本
            username: 发言用户昵称
            channel: 发言所在频道 (world, room, private)
            
        返回:
            (处理后的文本, 命中的敏感词列表, 是否检测到违规)
        """
        self.stats["total_checked"] += 1
        filtered_text, matches = self.filter_text(text)
        
        if not matches:
            return text, [], False

        self.stats["violations_detected"] += 1
        hit_words = [m["word"] for m in matches]
        hit_categories = list(set(m["category"] for m in matches))

        action_taken = self.mode
        if self.mode == "mask":
            self.stats["masked_count"] += 1
            final_text = filtered_text
        elif self.mode == "block":
            self.stats["blocked_count"] += 1
            final_text = text
        else:  # audit
            final_text = text

        # 录入违规审计日志
        audit_entry = {
            "id": str(uuid.uuid4())[:8],
            "timestamp": time.time(),
            "time_str": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
            "user": username,
            "channel": channel,
            "hit_words": hit_words,
            "categories": hit_categories,
            "category_names": [self.categories.get(c, c) for c in hit_categories],
            "original_text": text,
            "filtered_text": filtered_text,
            "action": action_taken
        }
        self.audit_logs.appendleft(audit_entry)
        logger.warning(
            f"[CENSOR VIOLATION] User={username} Channel={channel} Words={hit_words} Action={action_taken}"
        )

        return final_text, hit_words, True

    def get_stats(self) -> Dict[str, Any]:
        """获取审查引擎运行时统计数据与各分类词条分布"""
        all_words = self.get_all_words()
        category_counts: Dict[str, int] = {}
        for w in all_words:
            cat = w["category"]
            category_counts[cat] = category_counts.get(cat, 0) + 1

        category_stats = [
            {
                "id": cat_id,
                "name": self.categories.get(cat_id, cat_id),
                "count": category_counts.get(cat_id, 0)
            }
            for cat_id in self.categories
        ]

        return {
            "mode": self.mode,
            "total_words": self.word_count,
            "trie_nodes": self.node_count,
            "total_checked": self.stats["total_checked"],
            "violations_detected": self.stats["violations_detected"],
            "masked_count": self.stats["masked_count"],
            "blocked_count": self.stats["blocked_count"],
            "uptime_seconds": round(time.time() - self.stats["start_time"], 1),
            "category_stats": category_stats
        }

    def get_audit_logs(self, limit: int = 50) -> List[Dict[str, Any]]:
        """获取最近的违规审计流记录"""
        logs = list(self.audit_logs)
        return logs[:limit]

    def test_text(self, text: str) -> Dict[str, Any]:
        """测试沙箱接口：实时诊断文本并返回命中词汇与高亮区间"""
        t0 = time.perf_counter()
        filtered_text, matches = self.filter_text(text)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 3)

        hit_words = [m["word"] for m in matches]
        hit_categories = list(set(m["category"] for m in matches))

        return {
            "input_text": text,
            "filtered_text": filtered_text,
            "matches": matches,
            "hit_words": hit_words,
            "hit_categories": [self.categories.get(c, c) for c in hit_categories],
            "is_violation": len(matches) > 0,
            "elapsed_ms": elapsed_ms,
            "current_mode": self.mode
        }


# 全局单例
_censor_instance: Optional[CensorEngine] = None


def get_censor_engine() -> CensorEngine:
    """获取内容审查引擎全局单例"""
    global _censor_instance
    if _censor_instance is None:
        _censor_instance = CensorEngine()
    return _censor_instance
