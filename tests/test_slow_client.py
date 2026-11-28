"""
Tests for slow client backpressure, queue limits, and isolation of other clients.
"""

import pytest
import asyncio
from server.server import Server
from client.client import ChatClient
from protocol.messages import Message, MessageType
from protocol.framing import StreamFramer


@pytest.mark.asyncio
async def test_slow_client_backpressure_and_isolation():
    server = Server(host="127.0.0.1", port=9042)
    await server.start()

    # Fast client
    fast_client = ChatClient(host="127.0.0.1", port=9042)
    await fast_client.connect()
    await fast_client.login("FastAlice")
    room = await fast_client.create_room("TestRoom")
    room_id = room["room_id"]

    fast_received_count = 0

    def on_fast_msg(msg: Message):
        nonlocal fast_received_count
        if msg.msg_type == MessageType.CHAT_ROOM.value:
            fast_received_count += 1

    fast_client.on_message_callback = on_fast_msg

    # Slow client: connects, logs in, joins room, then stops reading socket
    slow_reader, slow_writer = await asyncio.open_connection("127.0.0.1", 9042)
    login_frame = Message(msg_type=MessageType.LOGIN, data={"username": "SlowBob"}).to_frame()
    slow_writer.write(login_frame)
    await slow_writer.drain()

    # Read login response
    framer = StreamFramer()
    session_id = None
    while not session_id:
        chunk = await slow_reader.read(4096)
        framer.feed_data(chunk)
        frame = framer.pop_frame()
        if frame:
            resp = Message.from_frame_payload(frame)
            session_id = resp.data["session_id"]

    # Tune slow client session queue size down for quick test trigger
    slow_session = server.room_manager.get_session_by_username("SlowBob")
    assert slow_session is not None
    slow_session.max_queue_size = 10
    # Recreate send_queue with smaller maxsize for testing
    slow_session.send_queue = asyncio.Queue(maxsize=10)

    # SlowBob joins the room
    join_frame = Message(msg_type=MessageType.JOIN_ROOM, session_id=session_id, data={"room_id": room_id}).to_frame()
    slow_writer.write(join_frame)
    await slow_writer.drain()

    await asyncio.sleep(0.1)

    try:
        # FastAlice broadcasts 30 messages in rapid succession
        num_messages = 30
        for i in range(num_messages):
            await fast_client.send_room_chat(f"Spam message {i}")
            await asyncio.sleep(0.01)

        # Allow worker tasks to process
        await asyncio.sleep(0.5)

        # 1. FastAlice must have received her broadcasts promptly!
        assert fast_received_count == num_messages

        # 2. SlowBob's bounded queue must have triggered backpressure and dropped packets
        assert slow_session.dropped_messages_count > 0

        # 3. Server is still fully alive and responsive
        lobby = await fast_client.get_lobby_list()
        assert lobby["online_user_count"] == 2

    finally:
        slow_writer.close()
        await slow_writer.wait_closed()
        await fast_client.disconnect()
        await server.stop()
