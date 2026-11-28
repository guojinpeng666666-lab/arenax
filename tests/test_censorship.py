"""
Unit tests for Censorship Engine and Room/Channel Admin Management.
Verifies DFA Trie matching, obfuscation evasion detection, masking/blocking policies,
audit logging, room disbanding, user kicking, muting, and broadcast announcements.
"""

import asyncio
import os
import time
import pytest

from server.censor import CensorEngine, get_censor_engine
from server.room_manager import RoomManager
from server.client_session import ClientSession
from server.server import Server
from protocol.messages import Message, MessageType
from protocol.exceptions import InvalidStateError


@pytest.fixture
def censor_engine(tmp_path):
    dict_file = tmp_path / "test_sensitive_words.json"
    data = """{
      "categories": {
        "politics": "涉政违规",
        "violence": "暴恐违禁",
        "pornography": "色情低俗",
        "advertisement": "违规广告",
        "abuse": "辱骂攻击"
      },
      "words": [
        {"word": "色情", "category": "pornography"},
        {"word": "黄色网站", "category": "pornography"},
        {"word": "代开发票", "category": "advertisement"},
        {"word": "加微信", "category": "advertisement"},
        {"word": "办假证", "category": "advertisement"},
        {"word": "傻逼", "category": "abuse"},
        {"word": "去死吧", "category": "abuse"},
        {"word": "自杀方法", "category": "violence"},
        {"word": "枪支弹药", "category": "violence"},
        {"word": "台独", "category": "politics"}
      ]
    }"""
    dict_file.write_text(data, encoding="utf-8")
    return CensorEngine(dict_path=str(dict_file))


def test_dfa_basic_matching(censor_engine):
    """测试基本词条的 DFA 匹配与掩码替换"""
    text = "欢迎访问黄色网站了解最新资讯"
    filtered, matches = censor_engine.filter_text(text)
    assert "黄色网站" in [m["word"] for m in matches]
    assert filtered == "欢迎访问****了解最新资讯"


def test_dfa_anti_obfuscation(censor_engine):
    """测试防混淆变形识别 (插入空格、标点、全半角)"""
    # 1. 插入特殊符号与空格
    text1 = "加.微.信 了解详情，这里有色*情 资源"
    filtered1, matches1 = censor_engine.filter_text(text1)
    matched_words1 = [m["word"] for m in matches1]
    assert "加微信" in matched_words1
    assert "色情" in matched_words1
    assert "*****" in filtered1
    assert "***" in filtered1

    # 2. 插入下划线
    text2 = "快速办理：办_假_证，代  开   发   票"
    filtered2, matches2 = censor_engine.filter_text(text2)
    matched_words2 = [m["word"] for m in matches2]
    assert "办假证" in matched_words2
    assert "代开发票" in matched_words2

    # 3. 全角字符转换
    text3 = "你真是个ＳＢ"  # 全角ＳＢ需测试如果词库含有
    censor_engine.add_word("sb", "abuse")
    filtered3, matches3 = censor_engine.filter_text("你真是个ＳＢ")
    assert "**" in filtered3


def test_censor_modes(censor_engine):
    """测试 mask, block, audit 三种策略模式"""
    # 模式 1: mask (默认)
    censor_engine.mode = "mask"
    out1, hit1, is_viol1 = censor_engine.process_text("这里有色情内容", username="Alice")
    assert is_viol1 is True
    assert hit1 == ["色情"]
    assert out1 == "这里有**内容"

    # 模式 2: block
    censor_engine.mode = "block"
    out2, hit2, is_viol2 = censor_engine.process_text("去死吧骗子", username="Bob")
    assert is_viol2 is True
    assert hit2 == ["去死吧"]
    assert out2 == "去死吧骗子"  # block 模式保留原始文本，由调用方拦截抛错

    # 模式 3: audit
    censor_engine.mode = "audit"
    out3, hit3, is_viol3 = censor_engine.process_text("枪支弹药现货", username="Charlie")
    assert is_viol3 is True
    assert hit3 == ["枪支弹药"]
    assert out3 == "枪支弹药现货"

    # 验证审计日志
    logs = censor_engine.get_audit_logs(limit=10)
    assert len(logs) == 3
    assert logs[0]["user"] == "Charlie"
    assert logs[1]["user"] == "Bob"
    assert logs[2]["user"] == "Alice"


def test_dynamic_lexicon_management(censor_engine):
    """测试在线增删词条与分类统计"""
    initial_count = censor_engine.word_count
    # 添加新词
    added = censor_engine.add_word("网络博彩", "gambling")
    assert added is True
    assert censor_engine.word_count == initial_count + 1
    assert "网络博彩" in censor_engine.check_sensitive("请不要参与网络博彩！")

    # 重复添加应返回 False
    assert censor_engine.add_word("网络博彩", "gambling") is False

    # 删除词条
    removed = censor_engine.remove_word("网络博彩")
    assert removed is True
    assert censor_engine.word_count == initial_count
    assert len(censor_engine.check_sensitive("请不要参与网络博彩！")) == 0


def test_room_manager_mute_and_unmute():
    """测试用户禁言、解禁与到期自动解禁机制"""
    rm = RoomManager()
    user = "BadActor"

    # 初始未禁言
    is_muted, remain = rm.is_muted(user)
    assert is_muted is False

    # 禁言 2 秒
    rm.mute_user(user, duration_sec=2)
    is_muted, remain = rm.is_muted(user)
    assert is_muted is True
    assert remain > 0

    muted_list = rm.get_muted_users()
    assert len(muted_list) == 1
    assert muted_list[0]["username"] == user

    # 主动解禁
    assert rm.unmute_user(user) is True
    is_muted, _ = rm.is_muted(user)
    assert is_muted is False

    # 永久禁言 (duration <= 0)
    rm.mute_user(user, duration_sec=0)
    is_muted, remain = rm.is_muted(user)
    assert is_muted is True
    assert remain > 1000000


def test_room_manager_disband_and_kick():
    """测试管理员解散房间和踢出用户"""
    rm = RoomManager()
    owner = rm.create_session("HostPlayer")
    member = rm.create_session("GuestPlayer")
    spec = rm.create_session("SpectatorUser")

    room = rm.create_room("TestRoom", owner)
    rm.join_room(room.room_id, member, role="player")
    rm.join_room(room.room_id, spec, role="spectator")

    assert len(room.players) == 2
    assert len(room.spectators) == 1

    # 1. 管理员踢出访客
    kicked = rm.kick_user(room.room_id, "GuestPlayer", reason="违规作弊")
    assert kicked is True
    assert "GuestPlayer" not in room.players
    assert member.current_room_id is None

    # 2. 管理员解散房间
    disbanded = rm.disband_room(room.room_id, reason="赛事已结束")
    assert disbanded is not None
    assert room.room_id not in rm.rooms
    assert owner.current_room_id is None
    assert spec.current_room_id is None


def test_room_manager_broadcast_announcement():
    """测试系统级广播分发"""
    rm = RoomManager()
    s1 = rm.create_session("U1")
    s2 = rm.create_session("U2")

    # 模拟标记在线
    s1.is_online = True
    s2.is_online = True

    count = rm.broadcast_announcement("全服停机维护通知", channel="all")
    assert count == 2


@pytest.mark.asyncio
async def test_server_chat_censorship_and_mute():
    """测试 Server 消息通道在收到敏感词或被禁言时的阻断与掩码逻辑"""
    server = Server()
    # 注册敏感词
    server.censor_engine.add_word("违规炸弹", "violence")
    server.censor_engine.mode = "block"

    session = server.room_manager.create_session("TestUser")

    # 1. Block 模式下发送敏感词应报错拦截
    world_msg_bad = Message(
        msg_type=MessageType.CHAT_WORLD,
        data={"content": "这里有违规炸弹！"}
    )
    with pytest.raises(InvalidStateError) as exc_info:
        await server._handle_chat_world(server, session, world_msg_bad)
    assert "违禁敏感词汇" in str(exc_info.value)

    # 2. Mask 模式下应替换为掩码并正常广播
    server.censor_engine.mode = "mask"
    world_msg_mask = Message(
        msg_type=MessageType.CHAT_WORLD,
        data={"content": "我看见了违规炸弹哦"}
    )
    # 不抛出异常，掩码处理
    await server._handle_chat_world(server, session, world_msg_mask)

    # 3. 禁言拦截
    server.room_manager.mute_user("TestUser", duration_sec=60)
    world_msg_clean = Message(
        msg_type=MessageType.CHAT_WORLD,
        data={"content": "这是一条正常的问候"}
    )
    with pytest.raises(InvalidStateError) as exc_info:
        await server._handle_chat_world(server, session, world_msg_clean)
    assert "您当前已被管理员禁言" in str(exc_info.value)


@pytest.mark.asyncio
async def test_server_admin_action_handler():
    """测试 Server._handle_admin_action 指令"""
    server = Server()
    admin_session = server.room_manager.create_session("AdminUser")

    # 1. 测试禁言指令
    target_user = server.room_manager.create_session("BadBoy")
    mute_req = Message(
        msg_type=MessageType.ADMIN_ACTION,
        data={
            "action": "mute_user",
            "payload": {"username": "BadBoy", "duration": 120}
        }
    )
    await server._handle_admin_action(server, admin_session, mute_req)
    is_muted, _ = server.room_manager.is_muted("BadBoy")
    assert is_muted is True

    # 2. 测试切换敏感词模式
    mode_req = Message(
        msg_type=MessageType.ADMIN_ACTION,
        data={
            "action": "set_censor_mode",
            "payload": {"mode": "audit"}
        }
    )
    await server._handle_admin_action(server, admin_session, mode_req)
    assert server.censor_engine.mode == "audit"

    # 3. 测试动态测试沙箱
    test_req = Message(
        msg_type=MessageType.ADMIN_ACTION,
        data={
            "action": "test_censor",
            "payload": {"text": "办假证加微信"}
        }
    )
    await server._handle_admin_action(server, admin_session, test_req)
    # 没有报错即成功

    # 4. 测试批量导入指令
    import_req = Message(
        msg_type=MessageType.ADMIN_ACTION,
        data={
            "action": "import_censor_words",
            "payload": {
                "words_input": "黑客攻击软件,contraband\n地下买卖假币,gambling",
                "category": "general"
            }
        }
    )
    await server._handle_admin_action(server, admin_session, import_req)
    assert "黑客攻击软件" in server.censor_engine.check_sensitive("请不要使用黑客攻击软件")


def test_batch_import_and_export(censor_engine):
    """测试纯文本多行与列表字典两种批量导入格式及导出能力"""
    # 纯文本多行导入
    txt = """
    # 注释行跳过
    洗黑钱平台,gambling
    自制炸弹指南,violence
    办毕业证加V,advertisement
    """
    imported, skipped = censor_engine.import_words(txt)
    assert imported == 3
    assert skipped == 0
    assert "洗黑钱平台" in censor_engine.check_sensitive("有人在群里宣传洗黑钱平台")

    # 重复导入检测
    imp2, skip2 = censor_engine.import_words("洗黑钱平台\n全新违禁词")
    assert imp2 == 1
    assert skip2 == 1

    # 导出测试
    exported_json = censor_engine.export_words("json")
    assert "洗黑钱平台" in exported_json
    exported_txt = censor_engine.export_words("txt")
    assert "自制炸弹指南" in exported_txt.splitlines()
