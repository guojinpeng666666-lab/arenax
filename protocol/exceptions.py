"""
网络通信协议异常定义模块 (Protocol Exceptions).

【计算机网络与系统架构原理】:
1. 语义化错误分层 (Semantic Error Classification):
   在分布式应用协议设计中，将底层网络/编解码/业务状态异常统一封装为具备明确状态码 (Status Code)
   与人类可读错误信息的异常体系，借鉴了 HTTP 状态码规范 (如 400 Bad Request, 401 Unauthorized,
   409 Conflict, 413 Payload Too Large)。
2. 防御性编程 (Defensive Programming):
   针对网络信道中潜在的恶意超大报文、伪造报文、乱序请求或状态机非法跃迁，通过专用异常快速熔断并
   向对端响应规范化的 ERROR 帧，避免服务端进程崩溃或内存耗尽 (OOM)。
"""


class ProtocolError(Exception):
    """
    所有应用层协议异常的基类。
    
    属性:
        code: 错误状态码 (兼容 HTTP 语义化状态码，如 400、401、409、413、500)
        message: 详细的错误描述文本
    """
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message


class MalformedPacketError(ProtocolError):
    """
    报文畸变/格式错误异常 (400 Bad Request)。
    
    【触发场景】:
    1. 接收到的载荷字节流无法解析为合法的 UTF-8 编码。
    2. 载荷非合法的 JSON 格式字符串。
    3. 报文信封缺少必需的字段 (如缺失 msg_type 消息类型)。
    """
    def __init__(self, message: str = "Malformed packet: invalid JSON or missing required fields"):
        super().__init__(message, code=400)


class OversizedPacketError(ProtocolError):
    """
    报文超限异常 (413 Payload Too Large)。
    
    【安全与防御性原理 - 防范内存溢出与拒绝服务攻击 (Anti-DoS)】:
    当 TCP 4 字节前缀声明的载荷长度超过服务端设定的硬限制 (默认 1MB = 1,048,576 字节) 时触发。
    若不作校验直接开辟 bytearray(length)，攻击者仅需发送一个声明为 0xFFFFFFFF (4GB) 的包头，
    即可瞬间耗尽服务端物理内存引发崩溃。捕获该异常后服务端立即关闭异常连接。
    """
    def __init__(self, size: int, max_size: int):
        super().__init__(f"Packet size ({size} bytes) exceeds maximum limit ({max_size} bytes)", code=413)
        self.size = size
        self.max_size = max_size


class InvalidStateError(ProtocolError):
    """
    业务状态非法异常 (409 Conflict)。
    
    【触发场景 - 有限状态机非法转移防范】:
    1. 用户尚未登录便尝试创建房间或发送聊天。
    2. 用户尚未加入任何房间便尝试在房间内发言或答题。
    3. 观战者 (spectator) 身份尝试调用抢答接口 (RBAC 权限违例)。
    4. 当前题目未处于 QUESTION_ACTIVE 状态时尝试抢答。
    """
    def __init__(self, message: str):
        super().__init__(message, code=409)


class SessionExpiredError(ProtocolError):
    """
    会话失效/过期异常 (401 Unauthorized)。
    
    【触发场景 - 优雅断线重连机制】:
    客户端尝试使用 session_id 恢复会话，但服务端内存中该会话已超过宽限期 (grace_period_sec)
    并被后台清理协程回收，或者传入了伪造非法的 session_id。
    """
    def __init__(self, message: str = "Session has expired or does not exist"):
        super().__init__(message, code=401)


class RateLimitExceededError(ProtocolError):
    """
    请求超频与限流拦截异常 (429 Too Many Requests)。
    
    【触发场景 - 令牌桶与防刷屏机制】:
    客户端发言、抢答或高频调用超出令牌桶容量或速率限制，防止恶意刷屏和拒绝服务攻击。
    """
    def __init__(self, message: str = "发言频率过快，已被限流保护 (429 Too Many Requests)"):
        super().__init__(message, code=429)

