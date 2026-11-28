"""
Tests for session recovery, grace period, and offline message replay upon reconnection.
"""

import pytest
import asyncio
from server.server import Server
from client.client import ChatClient
from protocol.messages import Message, MessageType


@pytest.mark.asyncio
async def test_session_recovery_and_offline_replay():
    server = Server(host="127.0.0.1", port=9043, grace_period_sec=30.0)
    await server.start()

    alice = ChatClient(host="127.0.0.1", port=9043)
    bob = ChatClient(host="127.0.0.1", port=9043)

    await alice.connect()
    await alice.login("Alice")
    room = await alice.create_room("CozyRoom")
    room_id = room["room_id"]

    await bob.connect()
    await bob.login("Bob")
    bob_session_id = bob.session_id
    await bob.join_room(room_id)

    bob_received_messages = []

    def on_bob_msg(msg: Message):
        if msg.msg_type == MessageType.CHAT_ROOM.value:
            bob_received_messages.append(msg.data.get("content"))

    bob.on_message_callback = on_bob_msg

    try:
        # Step 1: Bob disconnects abruptly
        await bob.disconnect()
        await asyncio.sleep(0.2)

        # Verify server retained Bob's session in grace period
        bob_session = server.room_manager.get_session_by_token(bob_session_id)
        assert bob_session is not None
        assert not bob_session.is_online
        assert bob_session.disconnected_at is not None

        # Step 2: Alice sends 3 messages while Bob is offline
        for i in range(3):
            await alice.send_room_chat(f"Offline memo {i}")

        await asyncio.sleep(0.2)
        # Check that messages landed in Bob's offline buffer
        assert len(bob_session.offline_buffer) == 3

        # Step 3: Bob reconnects using his session token
        bob_reconnected = ChatClient(host="127.0.0.1", port=9043)
        bob_reconnected.on_message_callback = on_bob_msg

        reconnect_data = await bob_reconnected.reconnect(bob_session_id)
        assert reconnect_data["code"] == 200
        assert reconnect_data["username"] == "Bob"
        assert reconnect_data["current_room"]["room_id"] == room_id

        # Allow time for offline buffer replay over socket
        await asyncio.sleep(0.3)

        # Step 4: Verify Bob got the 3 offline messages
        assert "Offline memo 0" in bob_received_messages
        assert "Offline memo 1" in bob_received_messages
        assert "Offline memo 2" in bob_received_messages

    finally:
        await alice.disconnect()
        await bob.disconnect()
        if 'bob_reconnected' in locals():
            await bob_reconnected.disconnect()
        await server.stop()


@pytest.mark.asyncio
async def test_unauthenticated_ping_and_reconnect_fallback():
    """
    测试鉴权前网络层心跳探测 (PING->PONG) 以及失效 Token 重连失败后自动降级登录的健壮性。
    """
    from protocol.messages import make_ping
    server = Server(host="127.0.0.1", port=9044)
    await server.start()

    client = ChatClient(host="127.0.0.1", port=9044)
    await client.connect()

    try:
        # 1. 未登录前发送 PING，服务端应正常回复 PONG，而不是返回 401 错误
        ping_msg = make_ping(req_id="test-ping-unauth")
        pong_resp = await client.send_request(ping_msg)
        assert pong_resp.msg_type == MessageType.PONG.value
        assert pong_resp.request_id == "test-ping-unauth"

        # 2. 携带不存在/已过期的 Token 发起重连，服务端应返回 401 语义错误
        bad_reconnect = Message(
            msg_type=MessageType.RECONNECT,
            request_id="req-bad-token",
            data={"session_id": "sess-dead-beef-123"}
        )
        err_resp = await client.send_request(bad_reconnect)
        assert err_resp.msg_type == MessageType.ERROR.value
        assert err_resp.data.get("code") == 401
        assert "expired" in err_resp.data.get("message", "").lower() or "not found" in err_resp.data.get("message", "").lower()

        # 3. 客户端清理状态后发起正常 LOGIN 登录成功
        login_data = await client.login("Charlie")
        assert login_data["code"] == 200
        assert client.session_id is not None
        assert client.is_logged_in is True
    finally:
        await client.disconnect()
        await server.stop()

