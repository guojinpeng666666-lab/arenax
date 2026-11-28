"""
用户密码鉴权与 Cloudflare Turnstile 人机安全核验单元测试套件
(Unit Tests for Password Hashing, Authentication & Cloudflare Turnstile)
"""

import asyncio
import os
import json
import pytest
from server.account_manager import (
    AccountManager,
    hash_password,
    verify_password,
    verify_cloudflare_turnstile,
)
from server.server import Server
from server.client_session import ClientSession
from protocol.messages import Message, MessageType
from protocol.framing import StreamFramer


class MockStreamWriter:
    """测试用 Mock StreamWriter"""
    def __init__(self):
        self.buffer = bytearray()
        self.closed = False

    def write(self, data: bytes) -> None:
        self.buffer.extend(data)

    async def drain(self) -> None:
        pass

    def get_extra_info(self, name: str, default=None):
        if name == "peername":
            return ("127.0.0.1", 54321)
        return default

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        pass


def test_password_hashing():
    """测试 PBKDF2-HMAC-SHA256 密码加盐哈希与比对"""
    pwd = "MySuperSecretPassword_2026"
    hash1, salt1 = hash_password(pwd)
    hash2, salt2 = hash_password(pwd)

    # 随机盐必须保证每次生成的哈希与盐值不同
    assert salt1 != salt2
    assert hash1 != hash2
    assert len(salt1) == 32  # 16 字节十六进制
    assert len(hash1) == 64  # SHA256 32 字节十六进制

    # 密码核验
    assert verify_password(pwd, hash1, salt1) is True
    assert verify_password(pwd, hash2, salt2) is True
    assert verify_password("WrongPassword!", hash1, salt1) is False
    assert verify_password("", hash1, salt1) is False


def test_account_manager_lifecycle(tmp_path):
    """测试 AccountManager 注册、登录核验与持久化"""
    db_file = str(tmp_path / "test_users.json")
    mgr = AccountManager(data_file=db_file)

    # 1. 验证默认管理员账号
    assert mgr.user_exists("admin") is True
    ok, msg, admin_info = mgr.authenticate("admin", "admin888")
    assert ok is True
    assert admin_info["role"] == "admin"

    # 2. 注册新账号
    ok, msg, user_info = mgr.register("Alice_01", "AlicePwd#88", avatar="🦄", role="player")
    assert ok is True
    assert user_info["username"] == "Alice_01"
    assert user_info["avatar"] == "🦄"

    # 3. 重复注册校验
    ok, msg, _ = mgr.register("alice_01", "SomeOtherPwd")
    assert ok is False
    assert "已被占用" in msg

    # 4. 密码校验
    ok, msg, _ = mgr.authenticate("Alice_01", "WrongPwd")
    assert ok is False
    assert "密码错误" in msg

    ok, msg, auth_info = mgr.authenticate("Alice_01", "AlicePwd#88")
    assert ok is True
    assert auth_info["username"] == "Alice_01"

    # 5. 持久化重载测试
    mgr2 = AccountManager(data_file=db_file)
    assert mgr2.user_exists("Alice_01") is True
    ok, _, _ = mgr2.authenticate("Alice_01", "AlicePwd#88")
    assert ok is True


def test_account_manager_validation(tmp_path):
    """测试用户名与密码的合规性校验"""
    db_file = str(tmp_path / "test_users_val.json")
    mgr = AccountManager(data_file=db_file)

    # 用户名为空
    ok, msg = mgr.validate_username("")
    assert ok is False

    # 用户名过短
    ok, msg = mgr.validate_username("a")
    assert ok is False

    # 用户名过长
    ok, msg = mgr.validate_username("a" * 25)
    assert ok is False

    # 密码过短
    ok, msg = mgr.validate_password("123")
    assert ok is False


def test_cloudflare_turnstile_test_keys():
    """测试 Cloudflare Turnstile 官方测试密钥与 Mock 判定"""
    # 官方测试 Sitekey 与 Secret Key 规则下测试 Token 自动通过
    ok, msg = verify_cloudflare_turnstile("1x00000000000000000000AA")
    assert ok is True

    ok, msg = verify_cloudflare_turnstile("mock_turnstile_pass")
    assert ok is True

    # 空 Token 应当被拒绝
    ok, msg = verify_cloudflare_turnstile("")
    assert ok is False


@pytest.mark.asyncio
async def test_server_auth_flow(tmp_path):
    """测试服务端的 REGISTER 与带密码 LOGIN 协议流程"""
    server = Server()
    # 使用测试专属的用户账号存储
    server.account_manager = AccountManager(data_file=str(tmp_path / "srv_users.json"))

    reader = asyncio.StreamReader()
    writer = MockStreamWriter()

    # 1. 显式注册新用户
    reg_msg = Message(
        msg_type=MessageType.REGISTER,
        request_id="req-reg-1",
        data={
            "username": "Bob_Gamer",
            "password": "Password999",
            "avatar": "🚀",
            "cf_token": "mock_turnstile_pass"
        }
    )
    session = await server._handle_login_direct(reader, writer, reg_msg)
    assert session is not None
    assert session.username == "Bob_Gamer"
    assert session.avatar == "🚀"

    # 等待写协程排空队列
    await asyncio.sleep(0.02)
    framer = StreamFramer()
    framer.feed_data(writer.buffer)
    frame = framer.pop_frame()
    assert frame is not None
    resp = Message.from_frame_payload(frame)
    assert resp.msg_type == MessageType.REGISTER_RESP
    assert resp.data["code"] == 200

    # 2. 登出该会话以释放连接
    await session.detach_connection()
    writer2 = MockStreamWriter()

    # 3. 错误密码登录已注册用户 -> 应当被 401 拦截
    login_fail_msg = Message(
        msg_type=MessageType.LOGIN,
        request_id="req-log-fail",
        data={
            "username": "Bob_Gamer",
            "password": "WrongPassword",
            "cf_token": "mock_turnstile_pass"
        }
    )
    fail_sess = await server._handle_login_direct(reader, writer2, login_fail_msg)
    assert fail_sess is None

    framer2 = StreamFramer()
    framer2.feed_data(writer2.buffer)
    frame2 = framer2.pop_frame()
    assert frame2 is not None
    resp_fail = Message.from_frame_payload(frame2)
    assert resp_fail.msg_type == MessageType.ERROR
    assert resp_fail.data["code"] == 401

    # 4. 正确密码登录已注册用户 -> 成功放行
    writer3 = MockStreamWriter()
    login_succ_msg = Message(
        msg_type=MessageType.LOGIN,
        request_id="req-log-succ",
        data={
            "username": "Bob_Gamer",
            "password": "Password999",
            "cf_token": "mock_turnstile_pass"
        }
    )
    succ_sess = await server._handle_login_direct(reader, writer3, login_succ_msg)
    assert succ_sess is not None
    assert succ_sess.username == "Bob_Gamer"

    # 5. 向后兼容性测试：未注册的访客/机器人无密码登录 -> 自动放行
    writer4 = MockStreamWriter()
    guest_msg = Message(
        msg_type=MessageType.LOGIN,
        request_id="req-guest",
        data={
            "username": "GuestBot_99"
        }
    )
    guest_sess = await server._handle_login_direct(reader, writer4, guest_msg)
    assert guest_sess is not None
    assert guest_sess.username == "GuestBot_99"


def test_standalone_login_routes():
    """测试独立登录页面路由与相关静态资源"""
    from starlette.testclient import TestClient
    from server.web_gateway import app
    client = TestClient(app)

    # 1. 访问 /login 独立路由 -> 成功返回独立登录 HTML
    resp = client.get("/login")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "ArenaX" in resp.text
    assert "统一身份认证与登录中心" in resp.text
    assert "btnSubmitAuth" in resp.text
    assert "btnFillTest1" in resp.text

    # 2. 访问 /login.html 静态资源
    resp_html = client.get("/login.html")
    assert resp_html.status_code == 200

    # 3. 访问 /login.css 与 /login.js 静态文件
    resp_css = client.get("/login.css")
    assert resp_css.status_code == 200
    resp_js = client.get("/login.js")
    assert resp_js.status_code == 200

