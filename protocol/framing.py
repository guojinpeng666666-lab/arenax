"""
TCP 流式协议成帧编码器与解码器 (TCP Stream Framing Encoder & Decoder)
=============================================================================
【计算机网络核心知识点 - 应用层成帧 (Application-Layer Framing)】
1. TCP 协议是面向无边界的字节流传输 (Byte Stream)，底层受 MTU/MSS、Nagle 算法与
   操作系统 TCP 发送/接收缓冲区影响，天然存在：
   - 粘包 (Sticky Packets)：多个逻辑数据包被合并在同一个底层 TCP 段或单次 recv 中返回。
   - 半包/拆包 (Half/Fragmented Packets)：一个逻辑数据包被拆分到多次网络传输或多次 recv 中。
2. 长度前缀成帧法 (Length-Prefixed Framing)：
   - 帧结构：[4 字节网络字节序(大端序)无符号整数表示载荷长度] + [UTF-8 JSON 变长载荷]
   - 格式字符串 '!I'：'!' 表示网络标准字节序 (Big-Endian)，'I' 表示 4 字节无符号整数 (0 ~ 4GB)。
3. 防御性安全边界 (Defensive Programming)：
   - 限制单帧最大载荷为 1MB (MAX_PAYLOAD_SIZE)，防止恶意客户端构造超大长度字段导致服务端内存耗尽 (DoS)。
   - 严格拦截空包 (0 字节载荷) 与异常畸形帧。
"""

import struct
from typing import Optional, List
from .exceptions import MalformedPacketError, OversizedPacketError

# 帧头固定长度为 4 字节：网络字节序大端 32 位无符号整型 ('!I')
HEADER_SIZE = 4
# 单个载荷允许的最大大小：1 MB (防止恶意客户端超大长度 DoS 攻击内存耗尽)
MAX_PAYLOAD_SIZE = 1024 * 1024


def encode_frame(payload: bytes) -> bytes:
    """
    将原始载荷字节编码为标准 TCP 数据帧：[4 字节大端网络序长度前缀] + [载荷字节]。
    
    参数:
        payload (bytes): 待发送的应用层消息字节串 (通常为 UTF-8 编码的 JSON)
        
    返回:
        bytes: 封包后的完整网络数据帧
        
    异常:
        OversizedPacketError: 当载荷长度超出 1MB 上限时抛出
        MalformedPacketError: 当载荷为空 (0 字节) 时抛出
    """
    payload_len = len(payload)
    # 安全检查 1: 拦截超长恶意包，保护服务端内存
    if payload_len > MAX_PAYLOAD_SIZE:
        raise OversizedPacketError(payload_len, MAX_PAYLOAD_SIZE)
    # 安全检查 2: 拦截空载荷，避免无意义的空通信
    if payload_len == 0:
        raise MalformedPacketError("Payload cannot be empty (0 bytes)")
    
    # 格式化打包为大端序 4 字节头部 (Big-Endian: 高位字节存在低地址)
    header = struct.pack("!I", payload_len)
    return header + payload


class StreamFramer:
    """
    流式字节缓冲区状态机 (Stateful Stream Framer)
    =========================================================================
    维护客户端或服务端的未决接收缓冲区，精确处理 TCP 粘包与半包重组。
    
    工作原理与状态流转:
    1. feed_data(chunk): 将底层 socket 每次 read() 上来的分散字节流追加到本地 buffer 中。
    2. pop_frame():
       - 检查 buffer 长度是否满 4 字节：若不满，说明帧头尚未收全（半包），返回 None 等待后续网络数据；
       - 窥视 (Peek) 前 4 字节解析出期待的载荷长度 payload_len；
       - 安全校验长度是否合法 (是否为 0，是否 > 1MB)；
       - 检查 buffer 剩余字节是否达到 4 + payload_len：
         - 若不足，说明载荷尚未完全到达（半包），保留缓冲区并返回 None；
         - 若足够，切片截取完整帧，并从缓冲区中擦除已消费字节 (消费推进)，返回载荷。
    """
    def __init__(self, max_payload_size: int = MAX_PAYLOAD_SIZE):
        """
        初始化成帧状态机。
        
        参数:
            max_payload_size (int): 允许的最大载荷大小 (默认 1MB)
        """
        self.max_payload_size = max_payload_size
        self._buffer = bytearray()

    def feed_data(self, chunk: bytes) -> None:
        """
        向缓冲区馈送从底层 TCP Socket 接收到的原始字节分片。
        
        参数:
            chunk (bytes): 底层 reader.read() 读出的原始字节块
        """
        if chunk:
            self._buffer.extend(chunk)

    def pop_frame(self) -> Optional[bytes]:
        """
        尝试从当前缓冲区中弹出一个完整的应用层数据帧载荷。
        
        返回:
            bytes: 若成功重组成一个完整帧，返回对应的 payload；
            None: 若当前数据不足一个完整帧 (半包或帧头不完整)，返回 None 提示继续等待网络 I/O。
            
        异常:
            OversizedPacketError: 帧头长度超过设定阈值 (防御内存耗尽)
            MalformedPacketError: 帧头长度字段为 0 或异常畸形
        """
        # 第一阶段：判断是否至少拥有 4 字节帧头
        if len(self._buffer) < HEADER_SIZE:
            return None
        
        # 第二阶段：窥视 (Peek) 头部 4 字节，获取载荷预期字节数 (不移动缓冲区游标)
        payload_len = struct.unpack_from("!I", self._buffer, 0)[0]

        # 校验 1: 长度不能为 0
        if payload_len == 0:
            self.reset()
            raise MalformedPacketError("Frame length header specifies 0 bytes")

        # 校验 2: 长度不能超过上限 (防 DoS)
        if payload_len > self.max_payload_size:
            self.reset()
            raise OversizedPacketError(payload_len, self.max_payload_size)

        total_frame_size = HEADER_SIZE + payload_len

        # 第三阶段：半包判定 (检查当前缓冲区总字节数是否达到整帧长度)
        if len(self._buffer) < total_frame_size:
            return None  # 半包：载荷尚未接收完毕，等待下一次 feed_data

        # 第四阶段：切片提取完整载荷 (跳过 4 字节长度头)
        payload = bytes(self._buffer[HEADER_SIZE:total_frame_size])
        
        # 第五阶段：从缓冲区物理擦除已消费的这帧数据 (释放内存并推进游标)
        del self._buffer[:total_frame_size]

        return payload

    def pop_all_frames(self) -> List[bytes]:
        """
        一次性弹出当前缓冲区中所有已经接收完整的帧 (处理粘包核心方法)。
        当单次 feed_data 包含多个连续包时，循环解析直到缓冲区不足一帧为止。
        
        返回:
            List[bytes]: 已解析完整的载荷列表
        """
        frames = []
        while True:
            frame = self.pop_frame()
            if frame is None:
                break
            frames.append(frame)
        return frames

    def get_buffer_size(self) -> int:
        """获取当前缓冲区中尚未解析的残余字节数。"""
        return len(self._buffer)

    def reset(self) -> None:
        """重置并清空所有未决缓冲区数据 (用于连接异常重置或遭遇恶意畸形包时)。"""
        self._buffer.clear()
