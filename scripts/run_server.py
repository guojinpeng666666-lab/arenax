"""
Server launcher script for Multiplayer Game Chatroom & Lobby.
Usage:
    python scripts/run_server.py [--host HOST] [--port PORT]
"""

import asyncio
import argparse
import sys
import os

# Ensure project root is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from server.server import Server


def main():
    parser = argparse.ArgumentParser(description="Multiplayer Game & Chat Server")
    parser.add_argument("--host", default="0.0.0.0", help="Binding host (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8888, help="Port number (default: 8888)")
    parser.add_argument("--heartbeat-timeout", type=float, default=15.0, help="Heartbeat timeout seconds (default: 15.0)")
    parser.add_argument("--grace-period", type=float, default=60.0, help="Session recovery grace period seconds (default: 60.0)")
    args = parser.parse_args()

    server = Server(
        host=args.host,
        port=args.port,
        heartbeat_timeout_sec=args.heartbeat_timeout,
        grace_period_sec=args.grace_period
    )

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    try:
        loop.run_until_complete(server.start())
        print(f"[SERVER STARTED] Listening on {args.host}:{args.port}. Press Ctrl+C to stop.")
        loop.run_forever()
    except KeyboardInterrupt:
        print("\nStopping server gracefully...")
        loop.run_until_complete(server.stop())
    finally:
        loop.close()
        print("Server shutdown completed.")


if __name__ == "__main__":
    main()
