"""
Project 4 多人互动游戏大厅与竞技场一键主启动器 (Master Launcher).

【功能与特性】:
1. 并发编排启动两个核心子服务:
   - 核心高性能 Asyncio TCP 游戏服务器 (127.0.0.1:8888)
   - 现代化赛博拟态 Web 网关与竞技场前端 (http://127.0.0.1:8040)
2. 自动唤醒系统默认浏览器打开 Web 竞技场，实现开箱即玩与课程答辩无缝演示。
3. 捕获 Ctrl+C 中断信号，对所有衍生子进程执行优雅级联关闭 (Graceful Cascade Teardown)。
"""

import os
import signal
import subprocess
import sys
import time
import webbrowser


# Enable Windows ANSI color and UTF-8 output
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
    os.system("")

p4_root = os.path.dirname(os.path.abspath(__file__))
py_exe = sys.executable

# ANSI colors
CYAN = "\033[36m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
BOLD = "\033[1m"
RESET = "\033[0m"


def main():
    print(f"{CYAN}{BOLD}=" * 76)
    print("  🎮 启动多人在线游戏大厅与竞答竞技场 (Project-4 ArenaX)")
    print("  👉 核心 TCP 游戏服务   : 127.0.0.1:8888")
    print("  👉 现代 Web 竞技场控制台 : http://127.0.0.1:8040")
    print("  按 Ctrl+C 可一键停止全部后台服务。")
    print("=" * 76 + f"{RESET}")

    env = os.environ.copy()
    env["PYTHONPATH"] = p4_root

    procs = []

    try:
        # 1. Start Core TCP Game Server (Port 8888)
        print(f"{GREEN}  [1/2] 启动核心 TCP 游戏服务 -> 127.0.0.1:8888 ...{RESET}")
        tcp_proc = subprocess.Popen(
            [py_exe, os.path.join(p4_root, "scripts", "run_server.py"), "--host", "127.0.0.1", "--port", "8888"],
            env=env,
            cwd=p4_root
        )
        procs.append(tcp_proc)
        time.sleep(1.0)

        # 2. Start Modern Web Gateway & Static Server (Port 8040)
        print(f"{GREEN}  [2/2] 启动现代 Web 网关服务 -> http://127.0.0.1:8040 ...{RESET}")
        web_proc = subprocess.Popen(
            [py_exe, os.path.join(p4_root, "scripts", "run_web.py"), "--host", "127.0.0.1", "--port", "8040", "--tcp-port", "8888"],
            env=env,
            cwd=p4_root
        )
        procs.append(web_proc)
        time.sleep(1.2)

        print(f"\n{YELLOW}{BOLD}[+] 全套服务启动成功！正在自动为您打开 Web 竞答竞技场...{RESET}")
        print(f"{CYAN}    访问地址: http://127.0.0.1:8040{RESET}\n")

        try:
            webbrowser.open("http://127.0.0.1:8040")
        except Exception:
            pass

        while True:
            time.sleep(1.0)

    except KeyboardInterrupt:
        print(f"\n{YELLOW}正在安全关闭所有服务...{RESET}")
        for p in procs:
            try:
                p.terminate()
                p.wait(timeout=2.0)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        print(f"{GREEN}所有服务已安全退出。{RESET}")


if __name__ == "__main__":
    main()
