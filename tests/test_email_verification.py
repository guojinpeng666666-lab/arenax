"""
ArenaX P4 - 邮箱安全验证码与注册绑定自动化测试套件
(Unit & Integration Tests for Email Verification Engine & Registration)
"""

import time
import pytest
from starlette.testclient import TestClient

from server.email_verifier import EmailVerifier, email_verifier
from server.account_manager import AccountManager
from server.web_gateway import app


def test_email_validation():
    """测试邮箱地址格式合法性校验"""
    ev = EmailVerifier()

    # 合法邮箱
    valid_emails = [
        "player@arenax.dev",
        "user.name+tag@gmail.com",
        "test1234@qq.com",
        "gamer_2026@163.com",
        "admin@sub.domain.edu.cn"
    ]
    for em in valid_emails:
        ok, err = ev.validate_email(em)
        assert ok is True, f"Expected {em} to be valid, got error: {err}"

    # 非法邮箱
    invalid_emails = [
        "",
        "notanemail",
        "player@",
        "@domain.com",
        "player@domain",
        "player @arenax.dev",
        "a" * 120 + "@test.com"
    ]
    for em in invalid_emails:
        ok, err = ev.validate_email(em)
        assert ok is False, f"Expected {em} to be invalid"


def test_code_generation_and_verification():
    """测试验证码生成、比对核验与单次使用消费机制"""
    ev = EmailVerifier()
    test_email = "tester_alpha@arenax.dev"

    # 1. 生成验证码
    ok, msg, code = ev.generate_code(test_email, purpose="register")
    assert ok is True
    assert code is not None
    assert len(code) == 6
    assert code.isdigit()

    # 2. 错误验证码拒绝
    ok, err = ev.verify_code(test_email, "000000", purpose="register", consume=True)
    assert ok is False
    assert "验证码错误" in err

    # 3. 正确验证码通过
    ok, err = ev.verify_code(test_email, code, purpose="register", consume=True)
    assert ok is True
    assert "成功" in err

    # 4. 单次使用消费: 再次使用应当失效
    ok, err = ev.verify_code(test_email, code, purpose="register", consume=True)
    assert ok is False
    assert "尚未获取验证码或验证码已失效" in err


def test_code_cooldown_and_rate_limiting():
    """测试 60 秒发送冷却限流逻辑"""
    ev = EmailVerifier(cooldown_seconds=10)
    test_email = "cooldown_test@arenax.dev"

    # 第一次生成成功
    ok, msg, code1 = ev.generate_code(test_email)
    assert ok is True

    # 立即发起第二次 -> 必须被冷却拦截
    ok, msg, code2 = ev.generate_code(test_email)
    assert ok is False
    assert "过于频繁" in msg
    assert ev.get_remaining_cooldown(test_email) > 0


def test_code_max_attempts_lockout():
    """测试 5 次输错后验证码强制熔断作废机制"""
    ev = EmailVerifier(max_attempts=3)
    test_email = "lockout_test@arenax.dev"

    ok, msg, code = ev.generate_code(test_email)
    assert ok is True

    # 连续输错 3 次
    for i in range(2):
        ok, err = ev.verify_code(test_email, "999999")
        assert ok is False
        assert f"还可重试 {2 - i} 次" in err

    # 第 3 次错误 -> 触发上限失效
    ok, err = ev.verify_code(test_email, "999999")
    assert ok is False
    assert "上限" in err

    # 即使输对原验证码也已作废
    ok, err = ev.verify_code(test_email, code)
    assert ok is False


def test_code_expiration():
    """测试验证码 TTL 超时过期"""
    # 设置 1 秒微超时
    ev = EmailVerifier(expiry_seconds=1)
    test_email = "expiry_test@arenax.dev"

    ok, _, code = ev.generate_code(test_email)
    assert ok is True

    # 等待过期
    time.sleep(1.2)
    ok, err = ev.verify_code(test_email, code)
    assert ok is False
    assert "过期" in err


def test_account_manager_email_binding(tmp_path):
    """测试 AccountManager 注册时邮箱绑定与排重"""
    db_file = str(tmp_path / "email_users.json")
    mgr = AccountManager(data_file=db_file)

    # 1. 注册首位用户并绑定邮箱
    ok, msg, u1 = mgr.register(
        username="FoxPlayer",
        password="Password123",
        avatar="🦊",
        email="fox@arenax.dev"
    )
    assert ok is True
    assert u1["email"] == "fox@arenax.dev"

    # 2. 检索邮箱绑定
    found = mgr.find_user_by_email("FOX@ARENAX.DEV")
    assert found is not None
    assert found["username"] == "FoxPlayer"

    # 3. 另一用户使用相同邮箱注册 -> 必须拒绝
    ok, msg, _ = mgr.register(
        username="AnotherUser",
        password="Password456",
        avatar="🐯",
        email="fox@arenax.dev"
    )
    assert ok is False
    assert "已被绑定" in msg


def test_web_gateway_email_auth_flow():
    """测试 Web Gateway REST API 邮箱验证码发送与注册全流程"""
    from server.web_gateway import account_manager as gw_acc_mgr

    client = TestClient(app)
    email_verifier.clear()

    rand_tag = f"{int(time.time() * 100) % 1000000}"
    test_email = f"gw_{rand_tag}@arenax.dev"
    test_username = f"User_{rand_tag}"

    try:
        # 1. 获取客户端鉴权配置
        cfg_resp = client.get("/api/auth/config")
        assert cfg_resp.status_code == 200
        cfg = cfg_resp.json()
        assert cfg["email_verification_enabled"] is True

        # 2. 发送邮箱验证码
        send_resp = client.post("/api/auth/send-email-code", json={
            "email": test_email,
            "purpose": "register",
            "cf_token": "mock_turnstile_pass"
        })
        assert send_resp.status_code == 200
        send_data = send_resp.json()
        assert send_data["success"] is True
        dev_code = send_data.get("dev_code")
        assert dev_code is not None
        assert len(dev_code) == 6

        # 3. 重复发送受限 (429)
        dup_send = client.post("/api/auth/send-email-code", json={
            "email": test_email,
            "purpose": "register"
        })
        assert dup_send.status_code == 429

        # 4. 错误验证码注册 -> 400
        reg_fail = client.post("/api/auth/register", json={
            "username": f"Fail_{rand_tag}",
            "password": "Password888",
            "email": test_email,
            "email_code": "000000",
            "cf_token": "mock_turnstile_pass"
        })
        assert reg_fail.status_code == 400
        assert "错误" in reg_fail.json().get("message", "") or "错误" in reg_fail.json().get("detail", "")

        # 5. 正确验证码注册 -> 200 成功
        reg_ok = client.post("/api/auth/register", json={
            "username": test_username,
            "password": "Password888",
            "avatar": "🐼",
            "role": "player",
            "email": test_email,
            "email_code": dev_code,
            "cf_token": "mock_turnstile_pass"
        })
        assert reg_ok.status_code == 200
        reg_data = reg_ok.json()
        assert reg_data["success"] is True
        assert reg_data["user"]["username"] == test_username
        assert reg_data["user"]["email"] == test_email

        # 6. 已注册邮箱再次请求验证码 -> 400 (已绑定占用)
        email_verifier.clear()
        send_used = client.post("/api/auth/send-email-code", json={
            "email": test_email,
            "purpose": "register"
        })
        assert send_used.status_code == 400
        assert "已被用户" in send_used.json().get("message", "") or "已被用户" in send_used.json().get("detail", "")
    finally:
        # 清理测试用户避免污染持久化文件
        if test_username in gw_acc_mgr.users:
            del gw_acc_mgr.users[test_username]
            gw_acc_mgr._save_users()
        email_verifier.clear()
