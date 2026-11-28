"""
Protocol package for Multiplayer Game Chatroom & Lobby.
"""

from .framing import encode_frame, StreamFramer, HEADER_SIZE, MAX_PAYLOAD_SIZE
from .messages import Message, MessageType, make_error, make_success, make_ping, make_pong
from .exceptions import (
    ProtocolError,
    MalformedPacketError,
    OversizedPacketError,
    InvalidStateError,
    SessionExpiredError,
    RateLimitExceededError,
)

__all__ = [
    "encode_frame",
    "StreamFramer",
    "HEADER_SIZE",
    "MAX_PAYLOAD_SIZE",
    "Message",
    "MessageType",
    "make_error",
    "make_success",
    "make_ping",
    "make_pong",
    "ProtocolError",
    "MalformedPacketError",
    "OversizedPacketError",
    "InvalidStateError",
    "SessionExpiredError",
    "RateLimitExceededError",
]
