"""
Tests for MIT 6.5840 style request_id deduplication and idempotency.
"""

import pytest
import asyncio
from server.deduplicator import Deduplicator
from server.server import Server
from client.client import ChatClient
from protocol.messages import Message, MessageType


def test_deduplicator_unit():
    dedup = Deduplicator(max_entries=5, ttl_seconds=2.0)
    req_id = "req-test-123"

    assert not dedup.is_duplicate(req_id)
    assert dedup.get_cached_response(req_id) is None

    resp = Message(msg_type=MessageType.SUCCESS, request_id=req_id, data={"test": "val"})
    dedup.record(req_id, resp)

    assert dedup.is_duplicate(req_id)
    cached = dedup.get_cached_response(req_id)
    assert cached is not None
    assert cached.data["test"] == "val"


@pytest.mark.asyncio
async def test_server_idempotency_end_to_end():
    """End-to-end test: client sends identical request_id twice."""
    server = Server(host="127.0.0.1", port=9041)
    await server.start()

    client = ChatClient(host="127.0.0.1", port=9041)
    await client.connect()

    try:
        # Send Login with fixed request_id
        fixed_req_id = "login-idempotent-001"
        msg = Message(msg_type=MessageType.LOGIN, request_id=fixed_req_id, data={"username": "Alice"})
        resp1 = await client.send_request(msg)
        assert resp1.msg_type == MessageType.LOGIN_RESP.value
        assert resp1.data["username"] == "Alice"

        # Send EXACT SAME message again
        resp2 = await client.send_request(msg)
        assert resp2.msg_type == MessageType.LOGIN_RESP.value
        assert resp2.data["username"] == "Alice"
        assert resp2.data["session_id"] == resp1.data["session_id"]

        # Verify only ONE session was created in room_manager
        assert len(server.room_manager.sessions_by_username) == 1
    finally:
        await client.disconnect()
        await server.stop()
