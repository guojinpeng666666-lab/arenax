"""
Batch bot swarm launcher script.
Spawns N bots concurrently to simulate active room members or buzz competitors.
Usage:
    python scripts/run_bots.py [--count COUNT] [--mode MODE] [--room ROOM]
"""

import asyncio
import argparse
import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from client.bot import BotClient, BotMode


async def main_async():
    parser = argparse.ArgumentParser(description="Bot swarm launcher")
    parser.add_argument("--host", default="127.0.0.1", help="Server host")
    parser.add_argument("--port", type=int, default=8888, help="Server port")
    parser.add_argument("--count", type=int, default=10, help="Number of bots to launch (default: 10)")
    parser.add_argument("--mode", default="chatter", choices=["chatter", "buzzer"], help="Bot behavior mode")
    parser.add_argument("--room", default=None, help="Target room_id (default: auto-detect or create)")
    parser.add_argument("--personality", default=None, choices=["speedster", "scholar", "balanced", "casual"], help="Bot personality profile")
    args = parser.parse_args()

    mode_enum = BotMode.BUZZER if args.mode == "buzzer" else BotMode.CHATTER

    print(f"[*] Spawning {args.count} bots in mode '{args.mode}' (personality={args.personality or 'auto-balanced'}) targeting {args.host}:{args.port}...")
    bots = [
        BotClient(
            username=f"Bot_{i+1:02d}",
            host=args.host,
            port=args.port,
            mode=mode_enum,
            personality=args.personality
        )
        for i in range(args.count)
    ]

    await asyncio.gather(*(b.start(target_room_id=args.room) for b in bots))
    print(f"[✓] {args.count} bots are now active! Press Ctrl+C to stop all bots.")

    try:
        while True:
            await asyncio.sleep(5.0)
            total_sent = sum(b.messages_sent for b in bots)
            total_rcvd = sum(b.messages_received for b in bots)
            print(f"[STATS] Total bot messages sent: {total_sent} | received: {total_rcvd}")
    except (asyncio.CancelledError, KeyboardInterrupt):
        print("\nStopping bot swarm...")
    finally:
        await asyncio.gather(*(b.stop() for b in bots))
        print("All bots stopped cleanly.")


def main():
    try:
        asyncio.run(main_async())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
