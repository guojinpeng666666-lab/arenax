import pytest
import asyncio
from protocol.messages import Message, MessageType
from protocol.framing import StreamFramer
from server.server import Server
from server.client_session import ClientSession
from server.room_manager import RoomManager

class MockStreamWriter:
    def __init__(self):
        self.data = bytearray()
        self.closed = False

    def write(self, b: bytes):
        self.data.extend(b)

    async def drain(self):
        pass

    def close(self):
        self.closed = True

    async def wait_closed(self):
        pass

    def get_extra_info(self, name, default=None):
        if name == "peername":
            return ("127.0.0.1", 12345)
        return default

class MockStreamReader:
    def __init__(self):
        self.queue = asyncio.Queue()

    async def read(self, n=-1):
        if self.queue.empty():
            return b""
        return await self.queue.get()

    def feed(self, b: bytes):
        self.queue.put_nowait(b)

async def get_messages(writer, framer):
    await asyncio.sleep(0.02)
    framer.feed_data(bytes(writer.data))
    writer.data.clear()
    msgs = []
    while True:
        payload = framer.pop_frame()
        if payload is None:
            break
        msgs.append(Message.from_frame_payload(payload))
    return msgs

@pytest.mark.asyncio
async def test_voice_lifecycle_and_signaling():
    server = Server(host="127.0.0.1", port=0)
    room_mgr = server.room_manager

    # Session A
    reader_a = MockStreamReader()
    writer_a = MockStreamWriter()
    framer_a = StreamFramer()
    session_a = room_mgr.create_session("Alice")
    session_a.attach_connection(reader_a, writer_a)

    # Session B
    reader_b = MockStreamReader()
    writer_b = MockStreamWriter()
    framer_b = StreamFramer()
    session_b = room_mgr.create_session("Bob")
    session_b.attach_connection(reader_b, writer_b)

    # Create room & join
    room = room_mgr.create_room(name="开黑专属语音房", owner_session=session_a, custom_room_id="room_101")
    room_mgr.join_room("room_101", session_b, role="player")
    await asyncio.sleep(0.02)
    writer_a.data.clear()
    writer_b.data.clear()

    # 1. Alice joins voice
    join_msg_a = Message(
        msg_type=MessageType.VOICE_JOIN,
        request_id="req_1",
        session_id=session_a.session_id,
        data={"room_id": "room_101"}
    )
    await server._handle_voice_join(server, session_a, join_msg_a)

    # Verify Alice is in voice_participants
    assert "Alice" in room.voice_participants
    assert room.voice_count == 1

    # Check Alice received VOICE_JOIN_RESP with empty peers
    msgs_a = await get_messages(writer_a, framer_a)
    assert len(msgs_a) == 1
    assert msgs_a[0].msg_type == MessageType.VOICE_JOIN_RESP
    assert msgs_a[0].data["peers"] == []
    assert msgs_a[0].data["count"] == 1

    # 2. Bob joins voice
    join_msg_b = Message(
        msg_type=MessageType.VOICE_JOIN,
        request_id="req_2",
        session_id=session_b.session_id,
        data={"room_id": "room_101"}
    )
    await server._handle_voice_join(server, session_b, join_msg_b)

    assert "Bob" in room.voice_participants
    assert room.voice_count == 2

    # Check Bob received VOICE_JOIN_RESP with Alice in peers
    msgs_b = await get_messages(writer_b, framer_b)
    assert len(msgs_b) == 1
    assert msgs_b[0].msg_type == MessageType.VOICE_JOIN_RESP
    assert msgs_b[0].data["peers"] == ["Alice"]

    # Check Alice received VOICE_USER_JOINED notification for Bob
    msgs_a2 = await get_messages(writer_a, framer_a)
    assert len(msgs_a2) == 1
    assert msgs_a2[0].msg_type == MessageType.VOICE_USER_JOINED
    assert msgs_a2[0].data["username"] == "Bob"

    # 3. WebRTC Signal Unicast: Bob sends Offer to Alice
    signal_msg_b = Message(
        msg_type=MessageType.VOICE_SIGNAL,
        request_id="req_3",
        session_id=session_b.session_id,
        data={
            "room_id": "room_101",
            "target_user": "Alice",
            "signal": {"type": "offer", "sdp": "v=0...mock_sdp"}
        }
    )
    await server._handle_voice_signal(server, session_b, signal_msg_b)

    # Verify Alice received the signal from Bob
    msgs_a3 = await get_messages(writer_a, framer_a)
    assert len(msgs_a3) == 1
    assert msgs_a3[0].msg_type == MessageType.VOICE_SIGNAL
    assert msgs_a3[0].data["from"] == "Bob"
    assert msgs_a3[0].data["signal"]["type"] == "offer"

    # 4. Voice State Broadcast: Alice speaks
    state_msg_a = Message(
        msg_type=MessageType.VOICE_STATE,
        request_id="req_4",
        session_id=session_a.session_id,
        data={
            "room_id": "room_101",
            "is_speaking": True,
            "is_muted": False,
            "is_deafened": False
        }
    )
    await server._handle_voice_state(server, session_a, state_msg_a)

    # Verify Bob received Alice's speaking state
    msgs_b2 = await get_messages(writer_b, framer_b)
    assert len(msgs_b2) == 1
    assert msgs_b2[0].msg_type == MessageType.VOICE_STATE
    assert msgs_b2[0].data["username"] == "Alice"
    assert msgs_b2[0].data["is_speaking"] is True

    # 5. Bob leaves voice
    leave_msg_b = Message(
        msg_type=MessageType.VOICE_LEAVE,
        request_id="req_5",
        session_id=session_b.session_id,
        data={"room_id": "room_101"}
    )
    await server._handle_voice_leave(server, session_b, leave_msg_b)

    assert "Bob" not in room.voice_participants
    assert room.voice_count == 1

    # Verify Alice received VOICE_USER_LEFT for Bob
    msgs_a4 = await get_messages(writer_a, framer_a)
    assert len(msgs_a4) == 1
    assert msgs_a4[0].msg_type == MessageType.VOICE_USER_LEFT
    assert msgs_a4[0].data["username"] == "Bob"

    # Cleanup sessions
    await session_a.detach_connection()
    await session_b.detach_connection()
