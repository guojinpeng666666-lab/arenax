"""
High concurrency stress test with 10+ bot clients, room isolation validation,
and latency metric collection.
"""

import pytest
import asyncio
import numpy as np
from server.server import Server
from client.bot import BotClient, BotMode
from client.client import ChatClient
from protocol.messages import Message, MessageType


@pytest.mark.asyncio
async def test_10_bots_concurrency_and_room_isolation():
    server = Server(host="127.0.0.1", port=9045)
    await server.start()

    # Host creates room_1
    host = ChatClient(host="127.0.0.1", port=9045)
    await host.connect()
    await host.login("ArenaHost")
    room1 = await host.create_room("MainArena")
    room1_id = room1["room_id"]

    # Isolated client in room_2
    iso_client = ChatClient(host="127.0.0.1", port=9045)
    await iso_client.connect()
    await iso_client.login("IsolatedUser")
    room2 = await iso_client.create_room("QuietRoom")
    room2_id = room2["room_id"]

    iso_received_from_room1 = []

    def on_iso_msg(msg: Message):
        if msg.msg_type == MessageType.CHAT_ROOM.value:
            if msg.data.get("room_id") == room1_id:
                iso_received_from_room1.append(msg)

    iso_client.on_message_callback = on_iso_msg

    # Spawn 10 concurrent bot clients into room_1
    bot_count = 10
    bots = [
        BotClient(username=f"Bot_{i:02d}", host="127.0.0.1", port=9045, mode=BotMode.CHATTER)
        for i in range(bot_count)
    ]

    try:
        # Start all bots concurrently
        await asyncio.gather(*(b.start(target_room_id=room1_id) for b in bots))
        await asyncio.sleep(0.5)

        # Verify all bots are online and registered
        lobby = await host.get_lobby_list()
        assert lobby["online_user_count"] == bot_count + 2  # 10 bots + host + iso_client

        # Let bots chat and exchange messages for 3 seconds
        await asyncio.sleep(3.0)

        # Collect metrics
        total_sent = sum(b.messages_sent for b in bots)
        total_received = sum(b.messages_received for b in bots)
        all_latencies = []
        for b in bots:
            all_latencies.extend(b.latencies)

        # Stop bots
        await asyncio.gather(*(b.stop() for b in bots))

        # Assertions
        assert total_sent > 0
        assert total_received >= total_sent  # Each sent message is broadcast to ~10 bots

        # Room Isolation Assertion: IsolatedUser in Room 2 should receive ZERO messages from Room 1!
        assert len(iso_received_from_room1) == 0

        # Latency calculations
        if all_latencies:
            p50 = np.percentile(all_latencies, 50) * 1000
            p95 = np.percentile(all_latencies, 95) * 1000
            p99 = np.percentile(all_latencies, 99) * 1000
            print(f"\n[STRESS TEST RESULTS] Bots: {bot_count} | Sent: {total_sent} | Received: {total_received}")
            print(f"Latency: P50={p50:.2f}ms | P95={p95:.2f}ms | P99={p99:.2f}ms")
            assert p95 < 100.0  # P95 should comfortably be under 100ms on localhost

    finally:
        await host.disconnect()
        await iso_client.disconnect()
        await server.stop()
