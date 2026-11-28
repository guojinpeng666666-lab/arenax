"""
请求去重与强幂等性管理器 (Request Deduplicator & Idempotency Manager)
=============================================================================
【分布式系统核心知识点 - MIT 6.5840 (原 6.824) 风格的幂等去重】
1. 为什么需要幂等性 (Idempotency)？
   在不可靠的网络环境中，客户端超时、弱网重传或恶意重放可能导致相同的 RPC/请求被重复发送。
   若服务端不加防护，会导致严重的业务竞态与脏状态（如：重复加入房间、重复抢答、重复扣分/加分）。
2. 解决方案：
   - 客户端为每一个写操作请求分配全局唯一 request_id (UUIDv4)。
   - 服务端构建基于 OrderedDict 的 LRU (最近最少使用) + TTL (过期淘汰) 滑动窗口去重缓存。
   - 当收到重复 request_id 时，直接命中缓存并返回既有响应，完全跳过业务层执行，
     实现严格的“精确执行一次 (Exactly-Once Execution)”应用层语义。
"""

import time
from typing import Dict, Any, Optional
from collections import OrderedDict
from protocol.messages import Message


class Deduplicator:
    """
    基于 LRU 淘汰与 TTL 超时机制的请求幂等去重管理器。
    
    内部数据结构:
        _cache: OrderedDict[request_id, (timestamp, Optional[Message])]
        利用 Python OrderedDict 保持插入与访问顺序，提供 O(1) 复杂度的读取、更新与淘汰。
    """
    def __init__(self, max_entries: int = 10000, ttl_seconds: float = 300.0):
        """
        初始化去重管理器。
        
        参数:
            max_entries (int): 缓存窗口最大容量 (默认 10000 条，超出触发 LRU 淘汰)
            ttl_seconds (float): 请求记录的存活有效期 (默认 300 秒 / 5 分钟)
        """
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        # 键为 request_id，值为 (时间戳, 历史响应报文对象)
        self._cache: OrderedDict[str, tuple[float, Optional[Message]]] = OrderedDict()

    def is_duplicate(self, request_id: str) -> bool:
        """
        快速判定某个 request_id 是否为重复请求。
        
        参数:
            request_id (str): 待检查的请求唯一标识
            
        返回:
            bool: 若已在有效 TTL 窗口内处理过该请求，返回 True；否则返回 False。
        """
        if not request_id:
            return False
        if request_id in self._cache:
            ts, _ = self._cache[request_id]
            # 检查是否仍在有效期内
            if time.time() - ts <= self.ttl_seconds:
                return True
            else:
                # 已过期则物理清除
                del self._cache[request_id]
        return False

    def get_cached_response(self, request_id: str) -> Optional[Message]:
        """
        获取历史已处理请求的缓存响应报文。
        若命中有效缓存，自动提升该键为 LRU 最近使用 (move_to_end)。
        
        参数:
            request_id (str): 请求唯一标识
            
        返回:
            Optional[Message]: 既有响应报文对象，若未命中或已过期则返回 None。
        """
        if not request_id or request_id not in self._cache:
            return None
        ts, resp = self._cache[request_id]
        # 过期失效检查
        if time.time() - ts > self.ttl_seconds:
            del self._cache[request_id]
            return None
        # LRU 访问刷新：将该元素移到有序字典末尾 (表示最近访问过)
        self._cache.move_to_end(request_id)
        return resp

    def record(self, request_id: str, response: Optional[Message] = None) -> None:
        """
        记录已执行成功的 request_id 及其响应报文，防止后续重试造成二次执行。
        
        参数:
            request_id (str): 请求唯一标识
            response (Message, optional): 返回给客户端的响应报文 (可为 None)
        """
        if not request_id:
            return
        
        now = time.time()
        # 若已存在，更新时间戳并移至末尾
        if request_id in self._cache:
            self._cache.move_to_end(request_id)
            self._cache[request_id] = (now, response)
            return

        # 若达到容量上限，触发 LRU 淘汰：逐出最久未使用的头部条目 (popitem(last=False))
        if len(self._cache) >= self.max_entries:
            self._cache.popitem(last=False)

        self._cache[request_id] = (now, response)

    def cleanup_expired(self) -> int:
        """
        主动周期性扫描并清理超过 TTL 的过期请求记录，释放系统内存。
        
        返回:
            int: 本次清理掉的过期键数量
        """
        now = time.time()
        expired_keys = [
            k for k, (ts, _) in self._cache.items()
            if now - ts > self.ttl_seconds
        ]
        for k in expired_keys:
            del self._cache[k]
        return len(expired_keys)

    def size(self) -> int:
        """获取当前去重窗口中的有效请求数。"""
        return len(self._cache)

    def clear(self) -> None:
        """清空去重缓存。"""
        self._cache.clear()
