"""
Launcher script for P4 Modern Web Gateway and Arena Portal.
Usage:
    python scripts/run_web.py [--port 8004] [--tcp-port 8888]
"""

import argparse
import os
import sys

# Ensure Windows console uses UTF-8
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# Ensure p4 root is on sys.path
p4_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if p4_root not in sys.path:
    sys.path.insert(0, p4_root)

import uvicorn


def main():
    parser = argparse.ArgumentParser(description="P4 Web Gateway & Arena Portal")
    parser.add_argument("--host", default="0.0.0.0", help="Web Gateway host (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8040, help="Web Gateway port (default: 8040)")
    parser.add_argument("--tcp-host", default="127.0.0.1", help="Backend TCP host (default: 127.0.0.1)")
    parser.add_argument("--tcp-port", type=int, default=8888, help="Backend TCP port (default: 8888)")
    args = parser.parse_args()

    os.environ["P4_TCP_HOST"] = args.tcp_host
    os.environ["P4_TCP_PORT"] = str(args.tcp_port)

    print("=" * 76)
    print(f"  🎮 P4 Multiplayer Game Arena Web Portal")
    print(f"  👉 Web Dashboard : http://127.0.0.1:{args.port}")
    print(f"  🔗 Backend TCP   : {args.tcp_host}:{args.tcp_port}")
    print("=" * 76)

    uvicorn.run(
        "server.web_gateway:app",
        host=args.host,
        port=args.port,
        log_level="info",
        reload=False
    )


if __name__ == "__main__":
    main()
