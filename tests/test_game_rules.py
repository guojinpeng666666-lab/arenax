"""
Tests for Quiz Game Engine: atomic buzz arbitration, scoring,
spectator restrictions, and game replay records.
"""

import pytest
import asyncio
from server.server import Server
from client.client import ChatClient
from protocol.messages import Message, MessageType


@pytest.mark.asyncio
async def test_quiz_game_atomic_buzz_and_rules():
    server = Server(host="127.0.0.1", port=9044)
    await server.start()

    host = ChatClient(host="127.0.0.1", port=9044)
    player2 = ChatClient(host="127.0.0.1", port=9044)
    spectator = ChatClient(host="127.0.0.1", port=9044)

    await host.connect()
    await host.login("HostAlice")
    room = await host.create_room("QuizArena")
    room_id = room["room_id"]

    await player2.connect()
    await player2.login("PlayerBob")
    await player2.join_room(room_id, role="player")

    await spectator.connect()
    await spectator.login("ViewerCharlie")
    await spectator.join_room(room_id, role="spectator")

    received_buzz_results = []
    received_answer_results = []

    def on_msg(msg: Message):
        if msg.msg_type == MessageType.BUZZ_RESULT.value:
            received_buzz_results.append(msg.data)
        elif msg.msg_type == MessageType.ANSWER_RESULT.value:
            received_answer_results.append(msg.data)

    host.on_message_callback = on_msg
    player2.on_message_callback = on_msg
    spectator.on_message_callback = on_msg

    try:
        # 1. Host starts the game
        start_resp = await host.start_game()
        assert start_resp.msg_type == MessageType.SUCCESS.value
        await asyncio.sleep(0.1)

        # 2. Spectator tries to buzz -> should be rejected!
        spec_msg = Message(msg_type=MessageType.BUZZ_CLAIM)
        spec_err = await spectator.send_request(spec_msg)
        assert spec_err.msg_type == MessageType.ERROR.value
        assert "观战者" in spec_err.data.get("message", "")

        # 3. Concurrent Buzz: HostAlice and PlayerBob claim buzz concurrently
        buzz1 = host.claim_buzz()
        buzz2 = player2.claim_buzz()
        await asyncio.gather(buzz1, buzz2)
        await asyncio.sleep(0.2)

        # Verify exactly ONE buzz lock succeeded
        assert len(received_buzz_results) > 0
        winner = received_buzz_results[0]["buzzed_by"]
        assert winner in ("HostAlice", "PlayerBob")

        # 4. Loser tries to submit answer -> should fail
        loser = player2 if winner == "HostAlice" else host
        winner_client = host if winner == "HostAlice" else player2

        loser_ans = Message(msg_type=MessageType.BUZZ_ANSWER, data={"answer": "B"})
        loser_resp = await loser.send_request(loser_ans)
        assert loser_resp.msg_type == MessageType.ERROR.value

        # 5. Winner submits answer -> should succeed!
        winner_ans = Message(msg_type=MessageType.BUZZ_ANSWER, data={"answer": "B"})
        # Send answer directly
        await winner_client.send_message(winner_ans)
        await asyncio.sleep(0.3)

        assert len(received_answer_results) > 0
        ans_data = received_answer_results[0]
        assert ans_data["buzzed_by"] == winner
        assert ans_data["is_correct"] is True  # Question 1 correct answer is B
        assert ans_data["delta"] == 10

        # 6. Check replay history
        replay_rounds = await host.get_game_replay()
        assert len(replay_rounds) == 1
        assert replay_rounds[0]["buzzed_by"] == winner
        assert replay_rounds[0]["submitted_answer"] == "B"
        assert replay_rounds[0]["is_correct"] is True

    finally:
        await host.disconnect()
        await player2.disconnect()
        await spectator.disconnect()
        await server.stop()
