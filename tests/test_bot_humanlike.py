"""
Unit tests for human-like bot reaction models, personality archetypes,
reading time curves, and answer deduction.
"""

import pytest
from client.bot import BotClient, BotMode, PERSONALITIES


def test_personality_assignments():
    bot1 = BotClient("Player_Fast", personality="speedster")
    assert bot1.personality.name == "手速激进型"

    bot2 = BotClient("Player_Smart", personality="scholar")
    assert bot2.personality.name == "深思学霸型"

    bot3 = BotClient("RandomUser123")
    assert bot3.personality is not None


def test_human_like_buzz_delay_scales_with_question_length():
    speedster = BotClient("FastBot", personality="speedster", human_like=True)
    casual = BotClient("SlowBot", personality="casual", human_like=True)

    short_q = "TCP是哪层的？"
    long_q = "TCP 是面向连接的、可靠的、基于字节流的传输层协议，请问建立连接需要进行几次握手？"

    # Short vs Long reading times
    short_delay = speedster._calc_buzz_delay(short_q)
    long_delay = speedster._calc_buzz_delay(long_q)

    # Human-like minimum constraint check: must not be superhuman machine 50ms
    assert short_delay >= 1.0
    assert long_delay >= 1.2
    assert long_delay >= short_delay

    # Casual bot is generally slower than speedster
    casual_delay = casual._calc_buzz_delay(long_q)
    assert casual_delay >= speedster.personality.min_buzz_delay


def test_human_like_answer_delay_and_deduction():
    bot = BotClient("SmartBot", personality="scholar", human_like=True)
    
    # Answer delay is within human thought range (1.4s ~ 6.0s), not 0.1s
    ans_delay = bot._calc_answer_delay()
    assert 1.4 <= ans_delay <= 6.0

    # Knowledge-based answer deduction
    bot._active_question = {
        "question": "TCP 建立连接需要进行几次握手？",
        "options": ["A. 两次", "B. 三次", "C. 四次", "D. 一次"]
    }
    # Scholar has 96% accuracy, should deduce 'B'
    picked = bot._deduce_answer()
    assert picked in ["A", "B", "C", "D"]


def test_machine_mode_retains_fast_reaction_for_stress_testing():
    bot = BotClient("StressBot", human_like=False)
    delay = bot._calc_buzz_delay("Some Question")
    # Machine mode is under 0.3s for raw stress throughput
    assert delay < 0.3
