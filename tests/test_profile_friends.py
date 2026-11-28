import os
import pytest
from server.account_manager import AccountManager


@pytest.fixture
def tmp_accounts(tmp_path):
    users_file = str(tmp_path / "test_users.json")
    chat_file = str(tmp_path / "test_chat.json")
    mgr = AccountManager(data_file=users_file, chat_history_file=chat_file)
    mgr.register("Alice", "pass1234", avatar="👩")
    mgr.register("Bob", "pass1234", avatar="👨")
    mgr.register("Charlie", "pass1234", avatar="🤖")
    return mgr


def test_profile_and_customization(tmp_accounts):
    mgr = tmp_accounts

    # 1. 查询本人主页
    prof_self = mgr.get_profile("Alice", "Alice", online_status="online")
    assert prof_self is not None
    assert prof_self["is_self"] is True
    assert prof_self["username"] == "Alice"
    assert prof_self["theme"] == "neon"
    assert "privacy" in prof_self

    # 2. 修改主页个性化配置
    ok, msg, updated = mgr.update_profile("Alice", {
        "bio": "我是答题之王！",
        "tags": ["秒抢王", "学霸"],
        "theme": "aurora",
        "banner": "gradient-3",
        "privacy": {
            "profile_scope": "friends",
            "show_friends": False,
            "show_stats": False,
            "allow_stranger_chat": False
        }
    })
    assert ok is True
    assert updated["bio"] == "我是答题之王！"
    assert updated["theme"] == "aurora"
    assert updated["banner"] == "gradient-3"

    # 3. 非好友查看仅好友可见的主页
    prof_charlie = mgr.get_profile("Alice", "Charlie")
    assert prof_charlie["is_private"] is True
    assert "仅好友可见" in prof_charlie["bio"]
    assert prof_charlie["stats"] is None
    assert prof_charlie["friends_count"] is None


def test_friend_request_lifecycle(tmp_accounts):
    mgr = tmp_accounts

    # 1. 尝试向自己发送好友申请 -> 拦截
    ok, err = mgr.send_friend_request("Alice", "Alice")
    assert ok is False
    assert "不能向自己" in err

    # 2. Alice 向 Bob 发送好友申请
    ok, msg = mgr.send_friend_request("Alice", "Bob", message="交个朋友吧")
    assert ok is True

    # 3. 重复发送拦截
    ok, err = mgr.send_friend_request("Alice", "Bob")
    assert ok is False
    assert "已发送过" in err

    # 4. Bob 查看待处理申请
    bob_overview = mgr.get_friends_overview("Bob")
    assert len(bob_overview["pending_requests"]) == 1
    assert bob_overview["pending_requests"][0]["from_username"] == "Alice"
    assert bob_overview["pending_requests"][0]["message"] == "交个朋友吧"

    # 5. Bob 同意申请
    ok, msg = mgr.respond_friend_request("Bob", "Alice", action="agree")
    assert ok is True
    assert "已成为好友" in msg

    # 6. 双方互相成为好友
    a_over = mgr.get_friends_overview("Alice")
    b_over = mgr.get_friends_overview("Bob")
    assert any(f["username"] == "Bob" for f in a_over["friends"])
    assert any(f["username"] == "Alice" for f in b_over["friends"])

    # 7. 设置备注名
    ok, msg = mgr.set_friend_remark("Alice", "Bob", "大菠萝")
    assert ok is True
    a_over2 = mgr.get_friends_overview("Alice")
    b_friend = next(f for f in a_over2["friends"] if f["username"] == "Bob")
    assert b_friend["remark"] == "大菠萝"

    # 8. 删除好友 (双向解除)
    ok, msg = mgr.delete_friend("Alice", "Bob")
    assert ok is True
    assert len(mgr.get_friends_overview("Alice")["friends"]) == 0
    assert len(mgr.get_friends_overview("Bob")["friends"]) == 0


def test_blacklist_and_chat_privacy(tmp_accounts):
    mgr = tmp_accounts

    # 1. 建立好友
    mgr.send_friend_request("Alice", "Bob")
    mgr.respond_friend_request("Bob", "Alice", "agree")

    # 2. 可以正常私聊
    can_chat, _ = mgr.can_chat_with("Alice", "Bob")
    assert can_chat is True

    # 3. Bob 拉黑 Alice
    ok, msg = mgr.block_user("Bob", "Alice")
    assert ok is True
    assert "Bob" in mgr.get_user_raw("Bob")["username"]
    assert "Alice" in mgr.get_user_raw("Bob")["blacklist"]
    # 自动解除好友
    assert "Alice" not in mgr.get_user_raw("Bob")["friends"]
    assert "Bob" not in mgr.get_user_raw("Alice")["friends"]

    # 4. Alice 被拉黑后无法发私聊
    can_chat, err = mgr.can_chat_with("Alice", "Bob")
    assert can_chat is False
    assert "对方已开启隐私拦截" in err

    # 5. Alice 无法再向 Bob 发好友申请
    ok, err = mgr.send_friend_request("Alice", "Bob")
    assert ok is False
    assert "对方已开启隐私拦截" in err

    # 6. Bob 移出黑名单
    ok, msg = mgr.unblock_user("Bob", "Alice")
    assert ok is True
    assert "Alice" not in mgr.get_user_raw("Bob")["blacklist"]


def test_stranger_chat_privacy(tmp_accounts):
    mgr = tmp_accounts
    # Charlie 关闭陌生人私聊
    mgr.update_profile("Charlie", {
        "privacy": {
            "allow_stranger_chat": False
        }
    })

    # Alice 不是 Charlie 的好友，私聊被拦截
    can_chat, err = mgr.can_chat_with("Alice", "Charlie")
    assert can_chat is False
    assert "防打扰" in err

    # 成为好友后允许私聊
    mgr.send_friend_request("Alice", "Charlie")
    mgr.respond_friend_request("Charlie", "Alice", "agree")
    can_chat, _ = mgr.can_chat_with("Alice", "Charlie")
    assert can_chat is True


def test_nickname_change_cascade(tmp_accounts):
    mgr = tmp_accounts
    # Alice 与 Bob 成为好友
    mgr.send_friend_request("Alice", "Bob")
    mgr.respond_friend_request("Bob", "Alice", "agree")

    # 持久化私聊消息
    mgr.save_private_message("Alice", "Bob", "你好啊！")
    history = mgr.get_private_history("Alice", "Bob")
    assert len(history) == 1
    assert history[0]["content"] == "你好啊！"

    # Alice 改名为 Alice_New
    ok, msg = mgr.update_nickname("Alice", "Alice_New")
    assert ok is True
    assert mgr.user_exists("Alice_New") is True
    assert mgr.user_exists("Alice") is False

    # 查重名拦截
    ok, err = mgr.update_nickname("Bob", "Alice_New")
    assert ok is False
    assert "已被其他玩家占用" in err

    # Bob 的好友列表中 Alice 自动变为 Alice_New
    bob_friends = mgr.get_friends_overview("Bob")["friends"]
    assert any(f["username"] == "Alice_New" for f in bob_friends)
    assert not any(f["username"] == "Alice" for f in bob_friends)

    # 历史私聊无缝迁移
    history_after = mgr.get_private_history("Alice_New", "Bob")
    assert len(history_after) == 1
    assert history_after[0]["from"] == "Alice_New"


def test_battle_stats_recording(tmp_accounts):
    mgr = tmp_accounts
    mgr.record_battle_stats("Alice", is_win=True, score_delta=100)
    mgr.record_battle_stats("Alice", is_win=False, score_delta=30)
    prof = mgr.get_profile("Alice", "Alice")
    assert prof["stats"]["total_games"] == 2
    assert prof["stats"]["wins"] == 1
    assert prof["stats"]["win_rate"] == "50.0%"
    assert prof["stats"]["score"] == 130
