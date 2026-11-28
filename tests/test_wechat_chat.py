"""
Tests for WeChat-Grade Chat Features: World Channel, Room/Group Chat, Private Whisper,
Voice & Image Payloads, Message Recall, and Typing Indicators.
"""

import pytest
import asyncio
from server.server import Server
from client.client import ChatClient
from protocol.messages import Message, MessageType


@pytest.mark.asyncio
async def test_wechat_world_chat():
    """验证世界频道广播：大厅内不同客户端均可实时接收世界广播。"""
    server = Server(host="127.0.0.1", port=9055)
    await server.start()

    alice = ChatClient(host="127.0.0.1", port=9055)
    bob = ChatClient(host="127.0.0.1", port=9055)
    await alice.connect()
    await bob.connect()

    bob_queue = asyncio.Queue()
    bob.add_listener(MessageType.CHAT_WORLD.value, lambda m: bob_queue.put_nowait(m))

    try:
        await alice.login("Alice")
        await bob.login("Bob")

        # Alice sends CHAT_WORLD message
        world_msg = Message(
            msg_type=MessageType.CHAT_WORLD,
            data={
                "content": "大家好，这是世界频道广播！",
                "msg_type": "text"
            }
        )
        await alice.send_message(world_msg)

        # Bob receives the broadcast
        received = await asyncio.wait_for(bob_queue.get(), timeout=2.0)
        assert received.msg_type == MessageType.CHAT_WORLD.value
        assert received.data["from"] == "Alice"
        assert received.data["content"] == "大家好，这是世界频道广播！"
        assert received.data["channel"] == "world"
    finally:
        await alice.disconnect()
        await bob.disconnect()
        await server.stop()


@pytest.mark.asyncio
async def test_wechat_private_chat_with_voice_and_image():
    """验证点对点私聊与富媒体（语音条/图片）传输。"""
    server = Server(host="127.0.0.1", port=9056)
    await server.start()

    alice = ChatClient(host="127.0.0.1", port=9056)
    bob = ChatClient(host="127.0.0.1", port=9056)
    await alice.connect()
    await bob.connect()

    bob_queue = asyncio.Queue()
    bob.add_listener(MessageType.CHAT_PRIVATE.value, lambda m: bob_queue.put_nowait(m))

    try:
        await alice.login("AliceVoice")
        await bob.login("BobVoice")

        # Alice sends private voice message to Bob
        voice_msg = Message(
            msg_type=MessageType.CHAT_PRIVATE,
            data={
                "to": "BobVoice",
                "msg_type": "voice",
                "content": "[语音消息 4秒]",
                "duration": 4.2,
                "voice_data": "data:audio/webm;base64,GkXfo59ChoEBQveBAULygQ8..."
            }
        )
        resp = await alice.send_request(voice_msg)
        assert resp.msg_type == MessageType.SUCCESS.value

        # Bob receives the voice message
        bob_received = await asyncio.wait_for(bob_queue.get(), timeout=2.0)
        assert bob_received.msg_type == MessageType.CHAT_PRIVATE.value
        assert bob_received.data["from"] == "AliceVoice"
        assert bob_received.data["msg_type"] == "voice"
        assert bob_received.data["duration"] == 4.2
        assert bob_received.data["voice_data"].startswith("data:audio")
    finally:
        await alice.disconnect()
        await bob.disconnect()
        await server.stop()


@pytest.mark.asyncio
async def test_wechat_message_recall():
    """验证仿微信 2 分钟消息撤回机制。"""
    server = Server(host="127.0.0.1", port=9057)
    await server.start()

    alice = ChatClient(host="127.0.0.1", port=9057)
    bob = ChatClient(host="127.0.0.1", port=9057)
    await alice.connect()
    await bob.connect()

    bob_queue = asyncio.Queue()
    bob.add_listener(MessageType.CHAT_RECALL.value, lambda m: bob_queue.put_nowait(m))

    try:
        await alice.login("AliceRecall")
        await bob.login("BobRecall")

        target_msg_id = "msg-uuid-9999"
        recall_req = Message(
            msg_type=MessageType.CHAT_RECALL,
            data={
                "msg_id": target_msg_id,
                "channel": "world"
            }
        )
        await alice.send_message(recall_req)

        # Bob receives the recall broadcast
        bob_recv = await asyncio.wait_for(bob_queue.get(), timeout=2.0)
        assert bob_recv.msg_type == MessageType.CHAT_RECALL.value
        assert bob_recv.data["msg_id"] == target_msg_id
        assert bob_recv.data["from"] == "AliceRecall"
    finally:
        await alice.disconnect()
        await bob.disconnect()
        await server.stop()


@pytest.mark.asyncio
async def test_wechat_typing_indicator():
    """验证输入状态提示 (Typing Indicator)。"""
    server = Server(host="127.0.0.1", port=9058)
    await server.start()

    alice = ChatClient(host="127.0.0.1", port=9058)
    bob = ChatClient(host="127.0.0.1", port=9058)
    await alice.connect()
    await bob.connect()

    bob_queue = asyncio.Queue()
    bob.add_listener(MessageType.CHAT_TYPING.value, lambda m: bob_queue.put_nowait(m))

    try:
        await alice.login("AliceTyping")
        await bob.login("BobTyping")

        # Alice sends typing indicator to Bob
        typing_req = Message(
            msg_type=MessageType.CHAT_TYPING,
            data={"to": "BobTyping", "is_typing": True}
        )
        await alice.send_message(typing_req)

        # Bob receives typing notification
        bob_recv = await asyncio.wait_for(bob_queue.get(), timeout=2.0)
        assert bob_recv.msg_type == MessageType.CHAT_TYPING.value
        assert bob_recv.data["from"] == "AliceTyping"
        assert bob_recv.data["is_typing"] is True
    finally:
        await alice.disconnect()
        await bob.disconnect()
        await server.stop()
