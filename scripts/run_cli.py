"""
Interactive CLI client launcher script.
Usage:
    python scripts/run_cli.py [--host HOST] [--port PORT]
"""

import asyncio
import argparse
import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from client.cli import InteractiveCLI


def main():
    parser = argparse.ArgumentParser(description="Multiplayer Game & Chat CLI Client")
    parser.add_argument("--host", default="127.0.0.1", help="Server host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8888, help="Server port (default: 8888)")
    args = parser.parse_args()

    cli = InteractiveCLI(host=args.host, port=args.port)
    try:
        asyncio.run(cli.run())
    except KeyboardInterrupt:
        print("\nClient terminated.")


if __name__ == "__main__":
    main()
