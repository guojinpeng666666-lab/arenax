import pytest
import asyncio
from server.server import Server
from client.client import ChatClient
from protocol.messages import Message, MessageType

@pytest.mark.asyncio
async def test_friend_request_full_lifecycle(tmp_path):
    users_file = str(tmp_path / "test_users_flow.json")
    chat_file = str(tmp_path / "test_chat_flow.json")

    port = 9188
    server = Server(host="127.0.0.1", port=port)
    server.account_manager.data_file = users_file
    server.account_manager.chat_history_file = chat_file
    server.account_manager._load_users()
    server.account_manager._load_chat_history()

    # Pre-register test1 and testB2026
    ok1, _, _ = server.account_manager.register("test1", "123456", avatar="🐯")
    assert ok1
    ok2, _, _ = server.account_manager.register("testB2026", "123456", avatar="🦊")
    assert ok2

    await server.start()

    client_a = ChatClient(host="127.0.0.1", port=port)
    client_b = ChatClient(host="127.0.0.1", port=port)
    await client_a.connect()
    await client_b.connect()

    b_req_queue = asyncio.Queue()
    a_resp_queue = asyncio.Queue()

    client_b.add_listener(MessageType.FRIEND_REQUEST_NOTIFY, lambda m: b_req_queue.put_nowait(m))
    client_a.add_listener(MessageType.FRIEND_RESPOND_RESP, lambda m: a_resp_queue.put_nowait(m))

    try:
        # Step 1: Login both accounts
        login_a = await client_a.login("test1", "123456")
        assert "session_id" in login_a
        login_b = await client_b.login("testB2026", "123456")
        assert "session_id" in login_b

        # Step 2: A sends friend request to B
        req_resp = await client_a.send_request(Message(
            msg_type=MessageType.FRIEND_REQUEST,
            data={"target_username": "testB2026", "verify_msg": "交个朋友，一起开黑答题吧！"}
        ))
        assert req_resp.msg_type == MessageType.FRIEND_REQUEST_RESP
        assert req_resp.data["success"] is True
        assert req_resp.data["message"] == "好友申请已发送"

        # Step 3: Anti-duplicate check: A sends friend request to B again
        dup_resp = await client_a.send_request(Message(
            msg_type=MessageType.FRIEND_REQUEST,
            data={"target_username": "testB2026", "verify_msg": "再次申请"}
        ))
        assert dup_resp.msg_type == MessageType.ERROR
        assert "已发送过申请" in dup_resp.data["message"]

        # Step 4: B receives real-time notification
        notif_b = await asyncio.wait_for(b_req_queue.get(), timeout=3.0)
        assert notif_b.data["from_username"] == "test1"
        assert notif_b.data["from_user"] == "test1"
        assert notif_b.data["avatar"] == "🐯"
        assert "交个朋友" in notif_b.data["verify_msg"]

        # Step 5: B fetches pending requests list
        list_resp_b = await client_b.send_request(Message(msg_type=MessageType.FRIEND_LIST, data={}))
        assert list_resp_b.msg_type == MessageType.FRIEND_LIST_RESP
        pending_reqs = list_resp_b.data["pending_requests"]
        assert len(pending_reqs) == 1
        assert pending_reqs[0]["from_username"] == "test1"
        assert pending_reqs[0]["from_user"] == "test1"

        # Step 6: B accepts friend request
        accept_resp = await client_b.send_request(Message(
            msg_type=MessageType.FRIEND_RESPOND,
            data={"from_username": "test1", "action": "agree"}
        ))
        assert accept_resp.msg_type == MessageType.FRIEND_RESPOND_RESP
        assert accept_resp.data["success"] is True

        # Step 7: A receives real-time accept notification
        notif_a_accept = await asyncio.wait_for(a_resp_queue.get(), timeout=3.0)
        assert notif_a_accept.data["success"] is True
        assert "成为好友" in notif_a_accept.data["message"]

        # Step 8: Both friend lists contain each other and online_status is online
        list_a = await client_a.send_request(Message(msg_type=MessageType.FRIEND_LIST, data={}))
        friends_a = list_a.data["friends"]
        assert len(friends_a) == 1
        assert friends_a[0]["username"] == "testB2026"
        assert friends_a[0]["online_status"] == "online"

        list_b = await client_b.send_request(Message(msg_type=MessageType.FRIEND_LIST, data={}))
        friends_b = list_b.data["friends"]
        assert len(friends_b) == 1
        assert friends_b[0]["username"] == "test1"
        assert friends_b[0]["online_status"] == "online"

        # Step 9: Already friend check: A tries to add B again
        already_resp = await client_a.send_request(Message(
            msg_type=MessageType.FRIEND_REQUEST,
            data={"target_username": "testB2026"}
        ))
        assert already_resp.msg_type == MessageType.ERROR
        assert "对方已经是你的好友" in already_resp.data["message"]

    finally:
        await client_a.disconnect()
        await client_b.disconnect()
        await server.stop()
