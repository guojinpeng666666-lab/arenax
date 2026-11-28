"""
交互式命令行终端客户端 (Interactive CLI Client).

【计算机网络与人机交互核心特性】:
1. 异步事件渲染与命令行输入解耦 (Decoupled Async Event Rendering & Console Input):
   - 后台网络接收循环独立监听并彩色打印服务端的广播事件 (聊天、进出房间、答题题目、抢答胜出通知)；
   - 前端命令行循环通过异步线程执行器 `loop.run_in_executor` 监听标准输入 stdin，互不阻塞卡死。
2. 丰富的指令语法支持:
   - 会话指令: /login <昵称>, /reconnect <session_id>, /logout, /exit
   - 房间指令: /lobby, /create <名称>, /join <房间ID> [player|spectator], /leave
   - 聊天指令: /msg <用户> <内容> (私聊), 直接输入文本 (房间公屏)
   - 游戏指令: /start (房主开局), /buzz (抢答), /ans <A|B|C|D> (答题), /replay (回放)
"""

import asyncio
import sys
import os
import time
from typing import Optional

from client.client import ChatClient
from protocol.messages import Message, MessageType
from protocol.exceptions import ProtocolError


# Enable Windows ANSI color support and UTF-8 output if available
if sys.platform == "win32":
    os.system("")
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ANSI Color Codes
RESET = "\033[0m"
BOLD = "\033[1m"
GREEN = "\033[32m"
CYAN = "\033[36m"
YELLOW = "\033[33m"
RED = "\033[31m"
MAGENTA = "\033[35m"
BLUE = "\033[34m"
DIM = "\033[2m"


def print_banner():
    print(f"""{CYAN}{BOLD}
===============================================================
  🎮 Multiplayer Game Lobby & Chatroom (网络编程 P4 客户端) 🎮
===============================================================
  输入 {YELLOW}/help{CYAN} 查看所有指令列表。
  支持大厅、多房间、私聊、抢答竞答、观战、断线重连与历史回放。
==============================================================={RESET}""")


class InteractiveCLI:
    def __init__(self, host: str = "127.0.0.1", port: int = 8888):
        self.client = ChatClient(host=host, port=port)
        self.running = True

    def setup_listeners(self):
        """Setup incoming broadcast and push message event listeners."""
        self.client.add_listener(MessageType.CHAT_ROOM.value, self._on_chat_room)
        self.client.add_listener(MessageType.CHAT_PRIVATE.value, self._on_chat_private)
        self.client.add_listener(MessageType.USER_JOINED.value, self._on_user_joined)
        self.client.add_listener(MessageType.USER_LEFT.value, self._on_user_left)
        self.client.add_listener(MessageType.USER_OFFLINE.value, self._on_user_offline)
        self.client.add_listener(MessageType.USER_ONLINE.value, self._on_user_online)
        self.client.add_listener(MessageType.QUIZ_QUESTION.value, self._on_quiz_question)
        self.client.add_listener(MessageType.BUZZ_RESULT.value, self._on_buzz_result)
        self.client.add_listener(MessageType.ANSWER_RESULT.value, self._on_answer_result)
        self.client.add_listener(MessageType.GAME_OVER.value, self._on_game_over)
        self.client.add_listener(MessageType.ERROR.value, self._on_error)

    def _on_chat_room(self, msg: Message):
        sender = msg.data.get("from", "unknown")
        role = msg.data.get("role", "player")
        content = msg.data.get("content", "")
        role_tag = f"{MAGENTA}[观战]{RESET}" if role == "spectator" else f"{GREEN}[选手]{RESET}"
        print(f"\n{role_tag} {BOLD}{sender}{RESET}: {content}\n> ", end="", flush=True)

    def _on_chat_private(self, msg: Message):
        sender = msg.data.get("from", "unknown")
        content = msg.data.get("content", "")
        print(f"\n{MAGENTA}[私信 from {sender}]{RESET} {content}\n> ", end="", flush=True)

    def _on_user_joined(self, msg: Message):
        u = msg.data.get("username", "")
        role = msg.data.get("role", "player")
        print(f"\n{YELLOW}==> 用户 {u} 加入了房间 (角色: {role}){RESET}\n> ", end="", flush=True)

    def _on_user_left(self, msg: Message):
        u = msg.data.get("username", "")
        print(f"\n{YELLOW}<== 用户 {u} 离开了房间{RESET}\n> ", end="", flush=True)

    def _on_user_offline(self, msg: Message):
        u = msg.data.get("username", "")
        print(f"\n{RED}[!] 用户 {u} 意外断开连接 (进入宽限期保留状态){RESET}\n> ", end="", flush=True)

    def _on_user_online(self, msg: Message):
        u = msg.data.get("username", "")
        print(f"\n{GREEN}[✓] 用户 {u} 重新连接恢复了会话！{RESET}\n> ", end="", flush=True)

    def _on_quiz_question(self, msg: Message):
        data = msg.data
        round_no = data.get("round", 1)
        total = data.get("total_rounds", 5)
        q = data.get("question", "")
        opts = data.get("options", [])
        limit = data.get("time_limit", 15)

        print(f"""\n{CYAN}{BOLD}
┌─────────────────────────────────────────────────────────────┐
│ ❓【第 {round_no}/{total} 题】(限时 {limit} 秒抢答，输入 /buzz 抢答)
├─────────────────────────────────────────────────────────────┤
│ 题目: {q}
│ 选项:
│   {"   ".join(opts)}
└─────────────────────────────────────────────────────────────┘{RESET}\n> """, end="", flush=True)

    def _on_buzz_result(self, msg: Message):
        winner = msg.data.get("buzzed_by", "")
        time_limit = msg.data.get("answer_time_limit", 10)
        print(f"\n{YELLOW}{BOLD}🔔 【抢答成功】选手 {winner} 获得答题权！请在 {time_limit} 秒内输入 /ans <选项>{RESET}\n> ", end="", flush=True)

    def _on_answer_result(self, msg: Message):
        d = msg.data
        u = d.get("buzzed_by", "")
        is_corr = d.get("is_correct", False)
        ans = d.get("submitted", "")
        corr = d.get("correct_answer", "")
        delta = d.get("delta", 0)
        cur = d.get("current_score", 0)

        if is_corr:
            print(f"\n{GREEN}{BOLD}🎉 【回答正确】{u} 选择了 {ans}！得分: +{delta} (总分: {cur}){RESET}", flush=True)
        else:
            print(f"\n{RED}{BOLD}❌ 【回答错误】{u} 选择了 {ans}！扣分: {delta} (正确答案: {corr}, 当前分: {cur}){RESET}", flush=True)

        scores = d.get("scoreboard", [])
        score_line = " | ".join(f"{item['rank']}. {item['username']}: {item['score']}分" for item in scores)
        print(f"{DIM}📊 实时积分榜: {score_line}{RESET}\n> ", end="", flush=True)

    def _on_game_over(self, msg: Message):
        ranks = msg.data.get("final_scoreboard", [])
        print(f"\n{MAGENTA}{BOLD}🏆 比赛结束！最终荣誉榜:{RESET}", flush=True)
        for r in ranks:
            print(f"   第 {r['rank']} 名: {r['username']} ({r['score']} 分)")
        print("> ", end="", flush=True)

    def _on_error(self, msg: Message):
        code = msg.data.get("code", 400)
        err = msg.data.get("message", "Unknown error")
        print(f"\n{RED}[ERROR {code}] {err}{RESET}\n> ", end="", flush=True)

    def print_help(self):
        print(f"""{CYAN}
=== 常用指令速查 ===
  {YELLOW}/login <nickname>{CYAN}       : 登录大厅 (如 /login Alice)
  {YELLOW}/rooms{CYAN}                  : 查看所有房间与在线用户
  {YELLOW}/create <room_name>{CYAN}    : 创建新房间
  {YELLOW}/join <room_id> [role]{CYAN}  : 加入房间 (role 可选 player 或 spectator，默认 player)
  {YELLOW}/leave{CYAN}                  : 退出当前房间返回大厅
  {YELLOW}/msg <content>{CYAN}          : 在当前房间发言 (或直接输入非'/'开头文字)
  {YELLOW}/w <user> <content>{CYAN}     : 私聊某用户 (Whisper)
  {YELLOW}/start{CYAN}                  : 房主发起抢答答题比赛
  {YELLOW}/buzz{CYAN}                   : 题目出现后输入此指令抢答
  {YELLOW}/ans <A|B|C|D>{CYAN}         : 抢答成功后输入此指令作答
  {YELLOW}/replay{CYAN}                 : 查看当前房间的历史答题回放与评分
  {YELLOW}/token{CYAN}                  : 查看本客户端会话 Token (用于测试断线重连)
  {YELLOW}/reconnect [token]{CYAN}      : 断线后凭借 Token 恢复原会话和房间
  {YELLOW}/status{CYAN}                 : 查看当前自身状态
  {YELLOW}/help{CYAN}                   : 显示本帮助菜单
  {YELLOW}/quit{CYAN}                   : 退出客户端
{RESET}""")

    async def run(self):
        print_banner()
        self.setup_listeners()

        try:
            await self.client.connect()
            print(f"{GREEN}[✓] 已成功连接到服务器 {self.client.host}:{self.client.port}{RESET}")
        except Exception as e:
            print(f"{RED}[✗] 无法连接到服务器: {e}{RESET}")
            return

        loop = asyncio.get_running_loop()

        while self.running:
            try:
                # Prompt prefix
                user_tag = self.client.username or "未登录"
                room_tag = f"[{self.client.current_room_id}]" if self.client.current_room_id else "[大厅]"
                prompt = f"{CYAN}{user_tag}@{room_tag}> {RESET}"

                # Non-blocking read from terminal
                line = await loop.run_in_executor(None, input, prompt)
                line = line.strip()
                if not line:
                    continue

                if line.startswith("/"):
                    parts = line.split(" ", 2)
                    cmd = parts[0].lower()

                    if cmd in ("/quit", "/exit"):
                        print("正在退出...")
                        await self.client.logout()
                        self.running = False
                        break

                    elif cmd == "/help":
                        self.print_help()

                    elif cmd == "/login":
                        if len(parts) < 2:
                            print(f"{RED}用法: /login <nickname>{RESET}")
                            continue
                        nickname = parts[1].strip()
                        try:
                            res = await self.client.login(nickname)
                            print(f"{GREEN}[✓] 登录成功！Session ID: {res['session_id']}{RESET}")
                        except Exception as e:
                            print(f"{RED}[✗] 登录失败: {e}{RESET}")

                    elif cmd == "/rooms":
                        res = await self.client.get_lobby_list()
                        rooms = res.get("rooms", [])
                        online = res.get("online_users", [])
                        print(f"\n{CYAN}当前在线用户 ({len(online)}): {', '.join(online)}{RESET}")
                        print(f"{CYAN}当前房间列表 ({len(rooms)}):{RESET}")
                        if not rooms:
                            print("  (暂无房间，可通过 /create <名称> 创建)")
                        for r in rooms:
                            print(f"  - [{r['room_id']}] {r['name']} (房主: {r['owner']}, 选手: {r['player_count']}, 观战: {r['spectator_count']}, 状态: {r['game_state']})")
                        print()

                    elif cmd == "/create":
                        if len(parts) < 2:
                            print(f"{RED}用法: /create <房间名称>{RESET}")
                            continue
                        rname = parts[1].strip()
                        try:
                            room = await self.client.create_room(rname)
                            print(f"{GREEN}[✓] 成功创建并进入房间: {room['name']} ({room['room_id']}){RESET}")
                        except Exception as e:
                            print(f"{RED}[✗] 创建房间失败: {e}{RESET}")

                    elif cmd == "/join":
                        if len(parts) < 2:
                            print(f"{RED}用法: /join <room_id> [player|spectator]{RESET}")
                            continue
                        rid = parts[1].strip()
                        role = parts[2].strip().lower() if len(parts) > 2 else "player"
                        try:
                            room = await self.client.join_room(rid, role=role)
                            print(f"{GREEN}[✓] 成功加入房间 {rid} (角色: {role}){RESET}")
                        except Exception as e:
                            print(f"{RED}[✗] 加入房间失败: {e}{RESET}")

                    elif cmd == "/leave":
                        try:
                            await self.client.leave_room()
                            print(f"{GREEN}[✓] 已退出房间返回大厅。{RESET}")
                        except Exception as e:
                            print(f"{RED}[✗] 退出房间失败: {e}{RESET}")

                    elif cmd == "/msg":
                        if len(parts) < 2:
                            continue
                        content = parts[1] if len(parts) == 2 else parts[1] + " " + parts[2]
                        try:
                            await self.client.send_room_chat(content)
                        except Exception as e:
                            print(f"{RED}[✗] 发送失败: {e}{RESET}")

                    elif cmd in ("/w", "/whisper"):
                        if len(parts) < 3:
                            print(f"{RED}用法: /w <目标用户名> <消息内容>{RESET}")
                            continue
                        target = parts[1].strip()
                        content = parts[2].strip()
                        try:
                            resp = await self.client.send_private_chat(target, content)
                            if resp.msg_type == MessageType.SUCCESS.value:
                                print(f"{MAGENTA}[私信已送达 {target}]: {content}{RESET}")
                            else:
                                print(f"{RED}[✗] 私信失败: {resp.data.get('message')}{RESET}")
                        except Exception as e:
                            print(f"{RED}[✗] 私信失败: {e}{RESET}")

                    elif cmd == "/start":
                        try:
                            resp = await self.client.start_game()
                            if resp.msg_type == MessageType.SUCCESS.value:
                                print(f"{GREEN}[✓] 比赛已启动！{RESET}")
                        except Exception as e:
                            print(f"{RED}[✗] 启动比赛失败: {e}{RESET}")

                    elif cmd == "/buzz":
                        try:
                            await self.client.claim_buzz()
                        except Exception as e:
                            print(f"{RED}[✗] 抢答请求失败: {e}{RESET}")

                    elif cmd in ("/ans", "/answer"):
                        if len(parts) < 2:
                            print(f"{RED}用法: /ans <A|B|C|D>{RESET}")
                            continue
                        ans = parts[1].strip().upper()
                        try:
                            await self.client.submit_answer(ans)
                        except Exception as e:
                            print(f"{RED}[✗] 作答失败: {e}{RESET}")

                    elif cmd == "/replay":
                        try:
                            rounds = await self.client.get_game_replay()
                            print(f"\n{CYAN}=== 答题历史回放 (共 {len(rounds)} 轮) ==={RESET}")
                            if not rounds:
                                print("  (暂无答题记录)")
                            for r in rounds:
                                outcome = f"{GREEN}正确(+{r['points_awarded']}){RESET}" if r['is_correct'] else f"{RED}错误({r['points_awarded']}){RESET}"
                                print(f"  第 {r['round']} 题: {r['question']}")
                                print(f"    抢答选手: {r['buzzed_by']} | 作答: {r['submitted_answer']} | 结果: {outcome} | 正确答案: {r['correct_answer']}")
                            print()
                        except Exception as e:
                            print(f"{RED}[✗] 获取回放失败: {e}{RESET}")

                    elif cmd == "/token":
                        print(f"{CYAN}当前 Session Token: {YELLOW}{self.client.session_id}{RESET}")

                    elif cmd == "/reconnect":
                        raw_token = parts[1] if len(parts) > 1 else self.client.session_id
                        token = raw_token.strip("<>\"' ") if raw_token else ""
                        if not token:
                            print(f"{RED}用法: /reconnect <session_token> (例如 /reconnect sess-12345){RESET}")
                            continue
                        try:
                            room_data = res.get("current_room")
                            room_name = room_data.get("name", "大厅") if isinstance(room_data, dict) else "大厅"
                            print(f"{GREEN}[✓] 重连成功！已恢复用户: {res.get('username')}, 所在房间: {room_name}{RESET}")
                        except Exception as e:
                            err_str = str(e) if str(e) else "响应超时或连接已断开"
                            print(f"{RED}[✗] 重连失败: {type(e).__name__} ({err_str}){RESET}")

                    elif cmd == "/status":
                        print(f"""{CYAN}
=== 客户端状态 ===
  用户: {self.client.username or '未登录'}
  Session: {self.client.session_id or '无'}
  房间: {self.client.current_room_id or '大厅'}
  角色: {self.client.role}
  连接: {'已连接' if self.client.is_connected else '未连接'}
{RESET}""")

                    else:
                        print(f"{RED}未知指令: {cmd}，输入 /help 查看指令{RESET}")

                else:
                    # If input is a single option letter (A/B/C/D), submit as answer first
                    if line.upper() in ("A", "B", "C", "D") and self.client.current_room_id:
                        try:
                            await self.client.submit_answer(line.upper())
                            continue
                        except Exception:
                            pass

                    # Plain text input -> send as room message if in a room
                    if self.client.current_room_id:
                        await self.client.send_room_chat(line)
                    else:
                        print(f"{YELLOW}提示: 您当前在大厅，请先 /create 或 /join 进入房间后再聊天，或使用 /help 查看指令。{RESET}")

            except (EOFError, KeyboardInterrupt):
                print("\n收到退出信号，正在关闭...")
                await self.client.logout()
                break
            except Exception as e:
                print(f"{RED}发生异常: {e}{RESET}")

        await self.client.disconnect()


if __name__ == "__main__":
    cli = InteractiveCLI()
    asyncio.run(cli.run())
