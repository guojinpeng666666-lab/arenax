"""
Unit tests for TCP framing, sticky packet (粘包), half packet (半包), and malformed packet handling.
"""

import pytest
import struct
from protocol.framing import encode_frame, StreamFramer, MAX_PAYLOAD_SIZE
from protocol.exceptions import MalformedPacketError, OversizedPacketError
from protocol.messages import Message, MessageType


def test_single_frame_encode_decode():
    framer = StreamFramer()
    msg = Message(msg_type=MessageType.PING, data={"hello": "world"})
    frame_bytes = msg.to_frame()

    # Frame starts with 4-byte length
    assert len(frame_bytes) > 4
    length = struct.unpack("!I", frame_bytes[:4])[0]
    assert length == len(frame_bytes) - 4

    framer.feed_data(frame_bytes)
    payload = framer.pop_frame()
    assert payload is not None
    assert framer.pop_frame() is None

    decoded_msg = Message.from_frame_payload(payload)
    assert decoded_msg.msg_type == MessageType.PING
    assert decoded_msg.data == {"hello": "world"}


def test_sticky_packets():
    """Test multiple frames concatenated in a single TCP read buffer (粘包)."""
    framer = StreamFramer()
    messages = [
        Message(msg_type=MessageType.CHAT_ROOM, data={"idx": i, "text": f"Msg {i}"})
        for i in range(5)
    ]
    sticky_buffer = b"".join(m.to_frame() for m in messages)

    # Feed all 5 messages at once
    framer.feed_data(sticky_buffer)

    extracted_payloads = framer.pop_all_frames()
    assert len(extracted_payloads) == 5

    for i, payload in enumerate(extracted_payloads):
        decoded = Message.from_frame_payload(payload)
        assert decoded.data["idx"] == i
        assert decoded.data["text"] == f"Msg {i}"

    assert framer.get_buffer_size() == 0


def test_half_packets():
    """Test frame arriving split across multiple network chunks (半包)."""
    framer = StreamFramer()
    msg = Message(msg_type=MessageType.LOGIN, data={"username": "Alice_Long_Username_To_Test_Fragmentation"})
    frame_bytes = msg.to_frame()

    # Split into 3-byte chunks
    chunk_size = 3
    chunks = [frame_bytes[i:i + chunk_size] for i in range(0, len(frame_bytes), chunk_size)]

    for chunk in chunks[:-1]:
        framer.feed_data(chunk)
        # Should NOT pop full frame until the very last chunk is fed
        assert framer.pop_frame() is None

    # Feed final chunk
    framer.feed_data(chunks[-1])
    payload = framer.pop_frame()
    assert payload is not None
    assert framer.pop_frame() is None

    decoded = Message.from_frame_payload(payload)
    assert decoded.msg_type == MessageType.LOGIN
    assert decoded.data["username"] == "Alice_Long_Username_To_Test_Fragmentation"


def test_empty_payload_raises():
    with pytest.raises(MalformedPacketError):
        encode_frame(b"")


def test_oversized_packet_raises():
    oversized = b"x" * (MAX_PAYLOAD_SIZE + 1)
    with pytest.raises(OversizedPacketError):
        encode_frame(oversized)

    # Also test stream framer decoding an oversized length header
    framer = StreamFramer()
    fake_header = struct.pack("!I", MAX_PAYLOAD_SIZE + 100)
    framer.feed_data(fake_header)
    with pytest.raises(OversizedPacketError):
        framer.pop_frame()


def test_zero_length_header_raises():
    framer = StreamFramer()
    fake_header = struct.pack("!I", 0)
    framer.feed_data(fake_header)
    with pytest.raises(MalformedPacketError):
        framer.pop_frame()


def test_malformed_json_payload():
    framer = StreamFramer()
    corrupt_bytes = b"NOT_VALID_JSON{}"
    frame = encode_frame(corrupt_bytes)
    framer.feed_data(frame)
    payload = framer.pop_frame()
    assert payload == corrupt_bytes
    with pytest.raises(MalformedPacketError):
        Message.from_frame_payload(payload)
