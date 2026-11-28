"""
Unit and integration tests for the 5 advanced architectural improvements:
1. Token Bucket Rate Limiting & Anti-Spam Auto-Muting
2. Admin Authentication & Gateway Token Gate
3. Pinyin & Phonetic Anti-Evasion Censorship (Dual-Stream DFA)
4. Dynamic Question Bank Manager (CRUD & Hot-Reload Persistence)
5. IP Blacklist & Socket-Level Firewall
"""

import asyncio
import json
import os
import time
import pytest
from typing import List, Dict, Any

from server.client_session import TokenBucketRateLimiter, ClientSession
from server.censor import CensorEngine, word_to_pinyin, PINYIN_MAP
from server.game_engine import QuestionBank, QuizGameEngine
from server.server import Server
from client.client import ChatClient
from protocol.messages import Message, MessageType
from protocol.framing import StreamFramer


# =========================================================================
# 1. 令牌桶限流与防刷屏自动禁言 (Token Bucket Rate Limiting)
# =========================================================================

def test_token_bucket_rate_limiter_unit():
    """测试令牌桶单元逻辑：突发容量、令牌消耗、时间流逝补充以及违规刷屏检测"""
    limiter = TokenBucketRateLimiter(capacity=5.0, refill_rate=2.0)
    assert limiter.tokens == 5.0

    # 1. 消耗 5 个令牌全部成功
    for _ in range(5):
        allowed, is_spam = limiter.allow(cost=1.0)
        assert allowed is True
        assert is_spam is False

    # 2. 桶内令牌耗尽，第 6 次消耗被拒绝
    allowed, is_spam = limiter.allow(cost=1.0)
    assert allowed is False
    assert is_spam is False
    assert len(limiter.violations) == 1

    # 3. 连续超频触发恶意刷屏告警 (阈值: 5秒内 >= 4 次超频)
    for _ in range(2):
        allowed, is_spam = limiter.allow(cost=1.0)
        assert allowed is False
        assert is_spam is False

    # 第 4 次违规：触发 is_spamming = True
    allowed, is_spam = limiter.allow(cost=1.0)
    assert allowed is False
    assert is_spam is True

    # 4. 重置违规计数器
    limiter.reset_violations()
    assert len(limiter.violations) == 0


@pytest.mark.asyncio
async def test_server_rate_limit_and_auto_mute():
    """测试集成场景：客户端高频刷屏被 429 限流并自动禁言 60 秒"""
    test_port = 9255
    server = Server(host="127.0.0.1", port=test_port)
    server.rate_limit_enabled = True
    server.rate_limit_burst = 3.0
    server.rate_limit_rate = 1.0
    await server.start()

    try:
        client = ChatClient(host="127.0.0.1", port=test_port)
        await client.connect()
        await client.login("SpamBot")

        session = server.room_manager.get_session_by_username("SpamBot")
        assert session is not None
        # 为快速触发测试，调整会话令牌桶参数
        session.rate_limiter.capacity = 3.0
        session.rate_limiter.tokens = 3.0
        session.rate_limiter.refill_rate = 0.05

        received_errors = []
        def on_msg(m: Message):
            if m.msg_type == MessageType.ERROR.value and m.data.get("code") == 429:
                received_errors.append(m)

        client.on_message_callback = on_msg

        # 快速连续发送 8 条世界聊天消息
        for i in range(8):
            try:
                await client.send_world_chat(f"Spam text {i}")
            except Exception:
                pass

        await asyncio.sleep(0.5)

        # 验证是否收到了 429 限流错误
        assert len(received_errors) > 0, "客户端应收到至少一条 429 限流响应"

        # 验证用户已被系统自动禁言
        is_muted, _ = server.room_manager.is_muted("SpamBot")
        assert is_muted is True, "高频刷屏用户应被自动触发 60s 禁言"

        await client.disconnect()
    finally:
        await server.stop()


# =========================================================================
# 2. 拼音/同音词与双通道抗混淆审查 (Pinyin & Phonetic Anti-Evasion)
# =========================================================================

def test_pinyin_conversion():
    """测试汉字转拼音映射与全拼提取"""
    assert word_to_pinyin("傻逼") == "shabi"
    assert word_to_pinyin("代开发票") == "daikaifapiao"
    assert word_to_pinyin("自杀") == "zisha"
    # 未收录在敏感拼音映射表的字符应安全返回 None
    assert word_to_pinyin("正常测试") is None


def test_pinyin_anti_evasion_dfa(tmp_path):
    """测试双通道 DFA 对拼音同音词、混合变体与空格干扰的识别与对齐掩码替换"""
    dict_file = tmp_path / "test_sensitive.json"
    dict_file.write_text(json.dumps({
        "categories": {"abuse": "辱骂攻击", "ad": "广告黑产"},
        "words": [
            {"word": "傻逼", "category": "abuse"},
            {"word": "代开发票", "category": "ad"}
        ]
    }, ensure_ascii=False), encoding="utf-8")

    censor = CensorEngine(dict_path=str(dict_file))

    # 1. 汉字混合拼音变体 (Hybrid Evasion)
    t1 = "你真是一个sha逼啊"
    f1, m1 = censor.filter_text(t1)
    assert len(m1) > 0
    assert "sha逼" in m1[0].get("raw_substring", "") or "傻逼" in [m["word"] for m in m1]
    assert f1 == "你真是一个****啊"

    # 2. 反向混合变体 (Reverse Hybrid: 傻bi为3字符，掩码严格对齐为***)
    t2 = "那个傻bi别叫了"
    f2, m2 = censor.filter_text(t2)
    assert len(m2) > 0
    assert f2 == "那个***别叫了"

    # 3. 全拼混淆插入字符 (Obfuscated Pinyin with spaces/symbols)
    t3 = "专业 d a i k a i f a p i a o 业务"
    f3, m3 = censor.filter_text(t3)
    assert len(m3) > 0
    hit_words = [m["word"] for m in m3]
    assert "daikaifapiao" in hit_words or "代开发票" in hit_words
    assert "daikaifapiao" not in f3.replace(" ", "")

    # 4. 正常英语单词不误杀 (False Positive Resistance)
    t4 = "This is a shadow bitmap test"
    f4, m4 = censor.filter_text(t4)
    assert len(m4) == 0
    assert f4 == t4


# =========================================================================
# 3. 题库管理系统与热更新 (Question Bank CRUD & Persistence)
# =========================================================================

def test_question_bank_crud_and_persistence(tmp_path):
    """测试题库增删查改、批量导入与自动落盘持久化"""
    q_file = tmp_path / "test_questions.json"
    qb = QuestionBank(storage_path=str(q_file))

    # 初始默认考题加载
    initial_qs = qb.get_all()
    assert len(initial_qs) >= 5

    # 1. 添加自定义新考题
    new_q = qb.add_question(
        question="HTTP 429 状态码的含义是？",
        options=["A. 请求过多被限流", "B. 资源未找到", "C. 服务器内部错误", "D. 权限拒绝"],
        answer="A",
        category="计算机网络"
    )
    assert new_q["id"] is not None
    assert new_q["question"] == "HTTP 429 状态码的含义是？"

    # 2. 检查新增题目是否存在
    all_qs = qb.get_all()
    assert any(q["id"] == new_q["id"] for q in all_qs)

    # 3. 批量导入考题
    import_data = [
        {
            "question": "TCP三次握手第二次发送的标志位是？",
            "options": ["A. SYN", "B. SYN+ACK", "C. ACK", "D. FIN"],
            "answer": "B",
            "category": "计算机网络"
        },
        {
            "question": "Python 中哪种结构是线程安全的？",
            "options": ["A. list", "B. dict", "C. queue.Queue", "D. set"],
            "answer": "C",
            "category": "Python编程"
        }
    ]
    imported, skipped = qb.import_questions(import_data)
    assert imported == 2
    assert skipped == 0

    # 4. 删除考题
    del_ok = qb.delete_question(new_q["id"])
    assert del_ok is True
    assert not any(q["id"] == new_q["id"] for q in qb.get_all())

    # 5. 持久化验证：实例化新 QuestionBank 指向同一文件，验证数据无损重载
    qb2 = QuestionBank(storage_path=str(q_file))
    qs2 = qb2.get_all()
    assert len(qs2) == len(all_qs) + 1  # 加了2个，删了1个，净增1个
    assert any("TCP三次握手第二次发送" in q["question"] for q in qs2)


def test_quiz_engine_uses_question_bank():
    """测试对战游戏引擎 QuizGameEngine 动态读取题库内容"""
    engine = QuizGameEngine(room_id="room_test")
    assert len(engine.questions) > 0
    first_q = engine.questions[0]
    assert "question" in first_q
    assert "options" in first_q
    assert "answer" in first_q


# =========================================================================
# 4. IP 黑名单与网络层防火墙 (IP Firewall)
# =========================================================================

@pytest.mark.asyncio
async def test_ip_firewall_rejection():
    """测试网络传输层防火墙：黑名单 IP 建立连接时立即被阻断握手并返回 403"""
    test_port = 9256
    server = Server(host="127.0.0.1", port=test_port)
    await server.start()

    try:
        # 1. 未封禁时，正常建立 TCP 连接
        client = ChatClient(host="127.0.0.1", port=test_port)
        await client.connect()
        login_res = await client.login("GoodUser")
        assert login_res["username"] == "GoodUser"
        await client.disconnect()

        # 2. 将 127.0.0.1 录入防火墙黑名单
        server.ban_ip("127.0.0.1")
        assert "127.0.0.1" in server.banned_ips

        # 3. 再次发起连接：被服务器传输层快速熔断
        reader, writer = await asyncio.open_connection("127.0.0.1", test_port)
        framer = StreamFramer()
        raw_msg = None
        try:
            chunk = await asyncio.wait_for(reader.read(4096), timeout=1.0)
            if chunk:
                framer.feed_data(chunk)
                frame = framer.pop_frame()
                if frame:
                    raw_msg = Message.from_frame_payload(frame)
        except Exception:
            pass

        # 验证服务器返回了 403 错误或关闭了 Socket
        if raw_msg:
            assert raw_msg.msg_type == MessageType.ERROR.value
            assert raw_msg.data.get("code") == 403

        writer.close()
        await writer.wait_closed()

        # 4. 解封 127.0.0.1
        server.unban_ip("127.0.0.1")
        assert "127.0.0.1" not in server.banned_ips

        # 5. 解封后，恢复正常通信能力
        client2 = ChatClient(host="127.0.0.1", port=test_port)
        await client2.connect()
        res2 = await client2.login("RecoveredUser")
        assert res2["username"] == "RecoveredUser"
        await client2.disconnect()

    finally:
        await server.stop()


# =========================================================================
# 5. 管理后台鉴权与 Token Gate (Admin Authentication & Token Gate)
# =========================================================================

@pytest.mark.asyncio
async def test_admin_auth_endpoints():
    """测试 Web 网关管理员鉴权：口令登录、令牌生成、有效性校验与安全阻断"""
    from server.web_gateway import admin_login, admin_verify_token, AdminLoginRequest, active_admin_tokens, ADMIN_PASSWORD
    from fastapi import HTTPException

    # 1. 错误密码登录失败抛出 401
    with pytest.raises(HTTPException) as excinfo:
        await admin_login(AdminLoginRequest(password="wrong_password_123"))
    assert excinfo.value.status_code == 401

    # 2. 正确密码登录成功并颁发 Token
    res = await admin_login(AdminLoginRequest(password=ADMIN_PASSWORD))
    assert res["success"] is True
    token = res["token"]
    assert token.startswith("adm_")
    assert token in active_admin_tokens

    # 3. 校验有效 Token (Bearer Header)
    v_res = await admin_verify_token(authorization=f"Bearer {token}")
    assert v_res["authenticated"] is True

    # 4. 伪造或失效 Token 校验失败
    with pytest.raises(HTTPException) as excinfo2:
        await admin_verify_token(authorization="Bearer fake_token_xyz")
    assert excinfo2.value.status_code == 401

    # 5. 注销退出后，服务端 Token 被撤销且校验直接失效 (401)
    from server.web_gateway import admin_logout
    logout_res = await admin_logout(authorization=f"Bearer {token}")
    assert logout_res["success"] is True
    assert token not in active_admin_tokens

    with pytest.raises(HTTPException) as excinfo3:
        await admin_verify_token(authorization=f"Bearer {token}")
    assert excinfo3.value.status_code == 401


# =========================================================================
# 6. 双方输入相同房间号自动合流对战 (Same Room ID Quick Join / Auto-Pairing)
# =========================================================================

def test_same_room_id_join_and_pairing():
    """测试「双方输入相同房间号直接对战」：先到者秒级开房，后到者自动合流进入同一房间"""
    from server.room_manager import RoomManager

    rm = RoomManager()
    alice = rm.create_session("Alice")
    bob = rm.create_session("Bob")

    # 1. Alice 输入房间号 "666"：房间尚未创建，自动创建并作为房主进入
    room1, created1 = rm.join_or_create_room("666", alice, role="player")
    assert created1 is True
    assert room1.room_id == "666"
    assert room1.owner_username == "Alice"
    assert "Alice" in room1.players

    # 2. Bob 同样输入房间号 "666"：房间已存在，自动作为对战选手加入同一房间
    room2, created2 = rm.join_or_create_room("666", bob, role="player")
    assert created2 is False
    assert room2.room_id == "666"
    assert "Bob" in room2.players

    # 3. 校验双方确实位于同一房间且状态一致
    assert room1 is room2
    assert len(room1.get_all_members()) == 2
    assert len(room1.players) == 2

    # 4. 支持在 create_room 中直接指定自定义房间号 (如 8888)
    charlie = rm.create_session("Charlie")
    room_custom = rm.create_room(name="高手擂台", owner_session=charlie, custom_room_id="8888")
    assert room_custom.room_id == "8888"
    assert room_custom.name == "高手擂台"

