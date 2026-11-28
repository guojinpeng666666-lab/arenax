import pytest
import asyncio
from server.server import Server
from client.client import ChatClient
from protocol.messages import Message, MessageType

@pytest.mark.asyncio
async def test_full_social_flow_e2e(tmp_path):
    users_file = str(tmp_path / "test_users_e2e.json")
    chat_file = str(tmp_path / "test_chat_e2e.json")

    port = 9089
    server = Server(host="127.0.0.1", port=port)
    server.account_manager.data_file = users_file
    server.account_manager.chat_history_file = chat_file
    server.account_manager._load_users()
    server.account_manager._load_chat_history()

    await server.start()

    alice = ChatClient(host="127.0.0.1", port=port)
    bob = ChatClient(host="127.0.0.1", port=port)
    await alice.connect()
    await bob.connect()

    bob_req_queue = asyncio.Queue()
    bob_inv_queue = asyncio.Queue()
    bob_whisper_queue = asyncio.Queue()

    bob.add_listener(MessageType.FRIEND_REQUEST_NOTIFY, lambda m: bob_req_queue.put_nowait(m))
    bob.add_listener(MessageType.ROOM_INVITE_NOTIFY, lambda m: bob_inv_queue.put_nowait(m))
    bob.add_listener(MessageType.CHAT_PRIVATE, lambda m: bob_whisper_queue.put_nowait(m))

    try:
        # 1. Register & Login Alice & Bob
        resp_a = await alice.login("AliceE2E")
        assert "session_id" in resp_a

        resp_b = await bob.login("BobE2E")
        assert "session_id" in resp_b

        # 2. Alice requests Bob's profile via RPC
        p_resp = await alice.send_request(Message(msg_type=MessageType.PROFILE_GET, data={"username": "BobE2E"}))
        assert p_resp.msg_type == MessageType.PROFILE_GET_RESP
        assert p_resp.data["username"] == "BobE2E"
        assert p_resp.data["is_friend"] is False

        # 3. Alice sends friend request to Bob
        req_resp = await alice.send_request(Message(
            msg_type=MessageType.FRIEND_REQUEST,
            data={"target_username": "BobE2E", "verify_msg": "一起组队答题！"}
        ))
        assert req_resp.msg_type == MessageType.FRIEND_REQUEST_RESP
        assert req_resp.data["success"] is True

        # Bob receives FRIEND_REQUEST_NOTIFY
        notif_b = await asyncio.wait_for(bob_req_queue.get(), timeout=3.0)
        assert notif_b.data["from_username"] == "AliceE2E"

        # 4. Bob accepts friend request
        resp_acc = await bob.send_request(Message(
            msg_type=MessageType.FRIEND_RESPOND,
            data={"from_username": "AliceE2E", "action": "accept"}
        ))
        assert resp_acc.msg_type == MessageType.FRIEND_RESPOND_RESP
        assert resp_acc.data["success"] is True

        # 5. Alice verifies friend list contains Bob
        fl_resp = await alice.send_request(Message(msg_type=MessageType.FRIEND_LIST, data={}))
        assert fl_resp.msg_type == MessageType.FRIEND_LIST_RESP
        assert any(f["username"] == "BobE2E" for f in fl_resp.data["friends"])

        # 6. Alice sets friend remark for Bob
        rem_resp = await alice.send_request(Message(
            msg_type=MessageType.FRIEND_REMARK,
            data={"friend_username": "BobE2E", "remark": "战神鲍勃"}
        ))
        assert rem_resp.msg_type == MessageType.FRIEND_REMARK_RESP
        assert rem_resp.data["success"] is True

        # 7. Alice creates room and invites Bob
        room_data = await alice.create_room("巅峰擂台")
        room_id = room_data["room_id"]

        inv_resp = await alice.send_request(Message(
            msg_type=MessageType.ROOM_INVITE,
            data={"friend_username": "BobE2E", "room_id": room_id}
        ))
        assert inv_resp.msg_type == MessageType.ROOM_INVITE_RESP
        assert inv_resp.data["success"] is True

        # Bob receives ROOM_INVITE_NOTIFY
        inv_notif = await asyncio.wait_for(bob_inv_queue.get(), timeout=3.0)
        assert inv_notif.data["from_username"] == "AliceE2E"
        assert inv_notif.data["room_id"] == room_id

        # 8. Alice sends private message to Bob and Bob retrieves history
        await alice.send_message(Message(
            msg_type=MessageType.CHAT_PRIVATE,
            data={"to": "BobE2E", "content": "收到进房邀请了吗？", "msg_type": "text"}
        ))

        whisper_b = await asyncio.wait_for(bob_whisper_queue.get(), timeout=3.0)
        assert whisper_b.data["content"] == "收到进房邀请了吗？"

        # Bob requests CHAT_HISTORY_REQ
        hist_resp = await bob.send_request(Message(
            msg_type=MessageType.CHAT_HISTORY_REQ,
            data={"target_user": "AliceE2E"}
        ))
        assert hist_resp.msg_type == MessageType.CHAT_HISTORY_RESP
        assert len(hist_resp.data["history"]) >= 1
        assert hist_resp.data["history"][-1]["content"] == "收到进房邀请了吗？"

    finally:
        await alice.disconnect()
        await bob.disconnect()
        await server.stop()
