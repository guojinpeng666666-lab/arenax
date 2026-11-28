"""
macOS 拟态美学桌面端图形用户界面 (macOS Aesthetic Desktop GUI Client).

【图形界面与网络异步并发核心架构】:
1. 双线程模型与线程安全调用桥 (Dual-Thread Model & Thread-Safe UI Bridge):
   - Tkinter 拥有独立的同步主事件循环 (`root.mainloop()`)，必须在主线程运行以响应 Windows/macOS 原生窗口渲染与输入事件。
   - 核心网络异步客户端 `ChatClient` 在独立的后台守护线程中运行专属的 `asyncio` 事件循环。
   - 跨线程通信机制 (Thread-Safe Dispatch): 当后台网络事件触发时，严格通过 `root.after(0, callback)` 将状态更新投递到 Tkinter 主线程队列执行，杜绝跨线程直接修改 UI 控件引发死锁或内存冲突。
2. 苹果人机交互界面指南 (Apple HIG Design System):
   - 包含红黄绿交通灯装饰、磨砂深色画布、系统级圆角卡片、药丸标签 (Pill Badges) 与状态徽章。
   - 全功能集成抢答竞技场、实时动态排行榜、观战者模式以及历史对局回放面板。
"""


import asyncio
import os
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk, scrolledtext
from typing import Optional, Dict, Any, List

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    from .client import ChatClient
except (ImportError, ValueError):
    try:
        from p4.client.client import ChatClient
    except (ImportError, ModuleNotFoundError):
        from client import ChatClient  # type: ignore
from protocol.messages import Message, MessageType

# ================= Apple macOS Design Palette =================
APPLE_BG = "#1e1e20"           # Deep dark canvas
APPLE_SIDEBAR = "#252528"      # Translucent sidebar
APPLE_CARD = "#2c2c2e"         # Elevated surface card
APPLE_CARD_ALT = "#333336"     # Hover surface
APPLE_BORDER = "#3a3a3c"       # Subtle divider
APPLE_TEXT_PRIMARY = "#ffffff" # Pure white text
APPLE_TEXT_MUTED = "#8e8e93"   # Secondary label gray
APPLE_BLUE = "#0a84ff"         # macOS System Blue
APPLE_GREEN = "#30d158"        # macOS System Green
APPLE_YELLOW = "#ffd60a"       # macOS System Yellow
APPLE_ORANGE = "#ff9f0a"       # macOS System Orange
APPLE_RED = "#ff453a"          # macOS System Red
APPLE_PURPLE = "#bf5af2"       # macOS System Purple

FONT_FAMILY = "Segoe UI" if sys.platform == "win32" else "SF Pro Text"
FONT_TITLE = (FONT_FAMILY, 11, "bold")
FONT_HEADING = (FONT_FAMILY, 10, "bold")
FONT_BODY = (FONT_FAMILY, 9)
FONT_BOLD = (FONT_FAMILY, 9, "bold")
FONT_SMALL = (FONT_FAMILY, 8)
FONT_CHAT = ("Consolas", 10)


class AppleButton(tk.Button):
    """Sleek macOS pill-style button with hover animations."""
    def __init__(self, master, text="", bg=APPLE_CARD, fg=APPLE_TEXT_PRIMARY, hover_bg=APPLE_CARD_ALT, font=FONT_BOLD, radius=6, **kwargs):
        self.normal_bg = bg
        self.hover_bg = hover_bg
        super().__init__(
            master,
            text=text,
            bg=bg,
            fg=fg,
            activebackground=hover_bg,
            activeforeground=fg,
            bd=0,
            relief=tk.FLAT,
            padx=12,
            pady=5,
            font=font,
            cursor="hand2",
            **kwargs
        )
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)

    def _on_enter(self, e):
        if self["state"] != tk.DISABLED:
            self.configure(bg=self.hover_bg)

    def _on_leave(self, e):
        if self["state"] != tk.DISABLED:
            self.configure(bg=self.normal_bg)


class ChatroomGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Multiplayer Game & Chatroom")
        
        # 智能自适应屏幕高度，保证100%缩放下一屏完整呈现，无须滑动
        try:
            screen_w = self.root.winfo_screenwidth()
            screen_h = self.root.winfo_screenheight()
            target_w = min(1120, max(880, int(screen_w * 0.88)))
            target_h = min(700, max(520, int(screen_h * 0.82)))
            self.root.geometry(f"{target_w}x{target_h}")
            self.root.minsize(min(880, target_w), min(520, target_h))
        except Exception:
            self.root.geometry("1060x660")
            self.root.minsize(880, 520)

        self.root.configure(bg=APPLE_BG)

        # Network thread & client state
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.thread: Optional[threading.Thread] = None
        self.client: Optional[ChatClient] = None
        self.is_connected = False
        self.saved_token: str = ""
        self.current_role: str = "player"

        self._setup_styles()
        self._build_header_bar()
        self._build_main_layout()
        self._start_network_thread()

    def _setup_styles(self):
        style = ttk.Style()
        style.theme_use("clam")

        # Treeview macOS Dark styling
        style.configure(
            "Treeview",
            background=APPLE_CARD,
            foreground=APPLE_TEXT_PRIMARY,
            fieldbackground=APPLE_CARD,
            borderwidth=0,
            font=FONT_BODY,
            rowheight=26
        )
        style.configure(
            "Treeview.Heading",
            background=APPLE_SIDEBAR,
            foreground=APPLE_TEXT_MUTED,
            borderwidth=0,
            font=FONT_SMALL,
            relief=tk.FLAT
        )
        style.map(
            "Treeview",
            background=[("selected", APPLE_BLUE)],
            foreground=[("selected", "#ffffff")]
        )

    def _build_header_bar(self):
        """macOS unified toolbar with traffic lights and status pill."""
        header = tk.Frame(self.root, bg=APPLE_SIDEBAR, height=48, padx=14, pady=8)
        header.pack(side=tk.TOP, fill=tk.X)

        # 1. macOS Traffic Lights (🔴 🟡 🟢)
        traffic_frame = tk.Frame(header, bg=APPLE_SIDEBAR)
        traffic_frame.pack(side=tk.LEFT, padx=(0, 16))

        for color in [APPLE_RED, APPLE_YELLOW, APPLE_GREEN]:
            canvas = tk.Canvas(traffic_frame, width=12, height=12, bg=APPLE_SIDEBAR, highlightthickness=0)
            canvas.create_oval(1, 1, 11, 11, fill=color, outline=color)
            canvas.pack(side=tk.LEFT, padx=3)

        # Title Label
        title_lbl = tk.Label(header, text="多人游戏大厅与聊天室", bg=APPLE_SIDEBAR, fg=APPLE_TEXT_PRIMARY, font=FONT_TITLE)
        title_lbl.pack(side=tk.LEFT, padx=(0, 20))

        # Connection inputs in sleek pill container
        conn_pill = tk.Frame(header, bg=APPLE_CARD, padx=8, pady=3)
        conn_pill.pack(side=tk.LEFT, padx=4)

        tk.Label(conn_pill, text="Host", bg=APPLE_CARD, fg=APPLE_TEXT_MUTED, font=FONT_SMALL).pack(side=tk.LEFT, padx=2)
        self.host_entry = tk.Entry(conn_pill, width=11, bg=APPLE_BG, fg=APPLE_TEXT_PRIMARY, insertbackground=APPLE_TEXT_PRIMARY, bd=0, font=FONT_BODY)
        self.host_entry.insert(0, "127.0.0.1")
        self.host_entry.pack(side=tk.LEFT, padx=4)

        tk.Label(conn_pill, text="Port", bg=APPLE_CARD, fg=APPLE_TEXT_MUTED, font=FONT_SMALL).pack(side=tk.LEFT, padx=2)
        self.port_entry = tk.Entry(conn_pill, width=5, bg=APPLE_BG, fg=APPLE_TEXT_PRIMARY, insertbackground=APPLE_TEXT_PRIMARY, bd=0, font=FONT_BODY)
        self.port_entry.insert(0, "8888")
        self.port_entry.pack(side=tk.LEFT, padx=4)

        tk.Label(conn_pill, text="昵称", bg=APPLE_CARD, fg=APPLE_TEXT_MUTED, font=FONT_SMALL).pack(side=tk.LEFT, padx=2)
        self.user_entry = tk.Entry(conn_pill, width=12, bg=APPLE_BG, fg=APPLE_TEXT_PRIMARY, insertbackground=APPLE_TEXT_PRIMARY, bd=0, font=FONT_BODY)
        self.user_entry.insert(0, f"Player_{int(time.time()) % 1000:03d}")
        self.user_entry.pack(side=tk.LEFT, padx=4)

        # Login / Reconnect buttons
        self.btn_login = AppleButton(header, text="登录大厅", bg=APPLE_BLUE, fg="#ffffff", hover_bg="#0062cc", command=self.on_login_click)
        self.btn_login.pack(side=tk.LEFT, padx=6)

        self.btn_recon = AppleButton(header, text="Token重连", bg=APPLE_CARD, fg=APPLE_YELLOW, hover_bg=APPLE_CARD_ALT, command=self.on_reconnect_click)
        self.btn_recon.pack(side=tk.LEFT, padx=4)

        self.btn_web = AppleButton(header, text="🌐 打开现代 Web 客户端", bg="#6366f1", fg="#ffffff", hover_bg="#4f46e5", command=self.on_open_web_click)
        self.btn_web.pack(side=tk.LEFT, padx=6)

        # Status badge (Right)
        self.lbl_status = tk.Label(header, text="● 未连接", bg=APPLE_SIDEBAR, fg=APPLE_TEXT_MUTED, font=FONT_BOLD)
        self.lbl_status.pack(side=tk.RIGHT, padx=6)

    def _build_main_layout(self):
        """Three-column macOS layout: Sidebar | Chat & Log | Buzz Arena."""
        container = tk.Frame(self.root, bg=APPLE_BG)
        container.pack(fill=tk.BOTH, expand=True, padx=12, pady=10)

        # ---------------- 1. Left Sidebar: Rooms & Online ----------------
        sidebar = tk.Frame(container, bg=APPLE_SIDEBAR, width=280, padx=12, pady=10)
        sidebar.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 8))
        sidebar.pack_propagate(False)

        tk.Label(sidebar, text="大厅与房间", bg=APPLE_SIDEBAR, fg=APPLE_TEXT_MUTED, font=FONT_SMALL).pack(anchor=tk.W)

        # Action Buttons
        room_act_frame = tk.Frame(sidebar, bg=APPLE_SIDEBAR)
        room_act_frame.pack(fill=tk.X, pady=(6, 8))
        AppleButton(room_act_frame, text="+ 新建房间", bg=APPLE_CARD, hover_bg=APPLE_CARD_ALT, command=self.on_create_room_click).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 4))
        AppleButton(room_act_frame, text="↻ 刷新", bg=APPLE_CARD, hover_bg=APPLE_CARD_ALT, command=self.on_refresh_lobby_click).pack(side=tk.LEFT, padx=2)

        # Rooms Tree
        cols = ("id", "name", "count", "state")
        self.room_tree = ttk.Treeview(sidebar, columns=cols, show="headings", height=8)
        self.room_tree.heading("id", text="ID")
        self.room_tree.heading("name", text="房间名称")
        self.room_tree.heading("count", text="人数")
        self.room_tree.heading("state", text="状态")
        self.room_tree.column("id", width=50, anchor=tk.CENTER)
        self.room_tree.column("name", width=95)
        self.room_tree.column("count", width=45, anchor=tk.CENTER)
        self.room_tree.column("state", width=65, anchor=tk.CENTER)
        self.room_tree.pack(fill=tk.X, pady=(0, 8))

        # Join Role Pills
        join_frame = tk.Frame(sidebar, bg=APPLE_SIDEBAR)
        join_frame.pack(fill=tk.X, pady=(0, 10))
        AppleButton(join_frame, text="选手加入", bg=APPLE_GREEN, fg="#1c1c1e", hover_bg="#25a345", command=lambda: self.on_join_room_click("player")).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 3))
        AppleButton(join_frame, text="观战加入", bg=APPLE_PURPLE, fg="#ffffff", hover_bg="#9d3fd1", command=lambda: self.on_join_room_click("spectator")).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=3)
        AppleButton(join_frame, text="离开", bg=APPLE_CARD, fg=APPLE_RED, hover_bg=APPLE_CARD_ALT, command=self.on_leave_room_click).pack(side=tk.LEFT, padx=(3, 0))

        # Online users card
        tk.Label(sidebar, text="全服在线用户", bg=APPLE_SIDEBAR, fg=APPLE_TEXT_MUTED, font=FONT_SMALL).pack(anchor=tk.W, pady=(4, 2))
        self.user_listbox = tk.Listbox(sidebar, height=8, bg=APPLE_CARD, fg=APPLE_TEXT_PRIMARY, bd=0, highlightthickness=0, selectbackground=APPLE_BLUE, font=FONT_BODY)
        self.user_listbox.pack(fill=tk.BOTH, expand=True)

        # ---------------- 2. Middle Panel: Modern Chat Canvas ----------------
        mid_panel = tk.Frame(container, bg=APPLE_CARD, padx=14, pady=10)
        mid_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))

        # Room header bar
        room_header = tk.Frame(mid_panel, bg=APPLE_CARD)
        room_header.pack(fill=tk.X, pady=(0, 8))
        self.lbl_room_name = tk.Label(room_header, text="大厅频道 (未加入房间)", bg=APPLE_CARD, fg=APPLE_TEXT_PRIMARY, font=FONT_TITLE)
        self.lbl_room_name.pack(side=tk.LEFT)

        self.lbl_role_badge = tk.Label(room_header, text="大厅", bg=APPLE_BORDER, fg=APPLE_TEXT_MUTED, font=FONT_SMALL, padx=8, pady=2)
        self.lbl_role_badge.pack(side=tk.RIGHT)

        # Chat display area
        self.chat_display = scrolledtext.ScrolledText(
            mid_panel,
            bg=APPLE_BG,
            fg=APPLE_TEXT_PRIMARY,
            insertbackground=APPLE_TEXT_PRIMARY,
            bd=0,
            highlightthickness=0,
            font=FONT_CHAT,
            wrap=tk.WORD,
            padx=10,
            pady=8
        )
        self.chat_display.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
        self._setup_chat_tags()

        # Input Bar (Pill design)
        input_bar = tk.Frame(mid_panel, bg=APPLE_CARD)
        input_bar.pack(fill=tk.X)

        input_wrapper = tk.Frame(input_bar, bg=APPLE_BG, padx=8, pady=5)
        input_wrapper.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))

        self.chat_input = tk.Entry(input_wrapper, bg=APPLE_BG, fg=APPLE_TEXT_PRIMARY, insertbackground=APPLE_TEXT_PRIMARY, bd=0, font=FONT_BODY)
        self.chat_input.pack(fill=tk.X)
        self.chat_input.bind("<Return>", lambda e: self.on_send_chat())

        AppleButton(input_bar, text="发送", bg=APPLE_BLUE, fg="#ffffff", hover_bg="#0062cc", command=self.on_send_chat).pack(side=tk.LEFT)

        # Whisper sub-bar
        whisper_bar = tk.Frame(mid_panel, bg=APPLE_CARD, pady=4)
        whisper_bar.pack(fill=tk.X)
        tk.Label(whisper_bar, text="🔒 私信给", bg=APPLE_CARD, fg=APPLE_TEXT_MUTED, font=FONT_SMALL).pack(side=tk.LEFT, padx=(0, 4))
        self.whisper_target = tk.Entry(whisper_bar, width=10, bg=APPLE_BG, fg=APPLE_TEXT_PRIMARY, insertbackground=APPLE_TEXT_PRIMARY, bd=0, font=FONT_SMALL)
        self.whisper_target.pack(side=tk.LEFT, padx=(0, 6))
        self.whisper_input = tk.Entry(whisper_bar, bg=APPLE_BG, fg=APPLE_TEXT_PRIMARY, insertbackground=APPLE_TEXT_PRIMARY, bd=0, font=FONT_SMALL)
        self.whisper_input.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        self.whisper_input.bind("<Return>", lambda e: self.on_send_whisper())
        AppleButton(whisper_bar, text="私发", bg=APPLE_CARD_ALT, fg=APPLE_TEXT_PRIMARY, hover_bg=APPLE_BORDER, font=FONT_SMALL, command=self.on_send_whisper).pack(side=tk.LEFT)

        # ---------------- 3. Right Panel: Buzz Quiz Arena ----------------
        right_panel = tk.Frame(container, bg=APPLE_SIDEBAR, width=330, padx=14, pady=10)
        right_panel.pack(side=tk.LEFT, fill=tk.BOTH)
        right_panel.pack_propagate(False)

        tk.Label(right_panel, text="抢答竞技场", bg=APPLE_SIDEBAR, fg=APPLE_TEXT_MUTED, font=FONT_SMALL).pack(anchor=tk.W)

        # Host start game button
        self.btn_start_game = AppleButton(right_panel, text="🚀 发起抢答竞赛 (房主)", bg=APPLE_GREEN, fg="#1c1c1e", hover_bg="#25a345", font=FONT_BOLD, command=self.on_start_game_click)
        self.btn_start_game.pack(fill=tk.X, pady=(6, 8))

        # Question Surface Card
        q_card = tk.Frame(right_panel, bg=APPLE_CARD, padx=12, pady=10)
        q_card.pack(fill=tk.X, pady=(0, 8))

        self.lbl_round = tk.Label(q_card, text="等待房主启动比赛...", bg=APPLE_CARD, fg=APPLE_YELLOW, font=FONT_SMALL)
        self.lbl_round.pack(anchor=tk.W)

        self.lbl_question = tk.Label(q_card, text="试题将在启动后广播到本卡片。", bg=APPLE_CARD, fg=APPLE_TEXT_PRIMARY, font=FONT_HEADING, wraplength=280, justify=tk.LEFT)
        self.lbl_question.pack(anchor=tk.W, pady=(4, 6))

        # Massive macOS Action BUZZ Button
        self.btn_buzz = tk.Button(
            right_panel,
            text="🔔 立即抢答 (BUZZ)",
            bg=APPLE_ORANGE,
            fg="#1c1c1e",
            activebackground="#e08900",
            activeforeground="#1c1c1e",
            bd=0,
            relief=tk.FLAT,
            font=(FONT_FAMILY, 14, "bold"),
            cursor="hand2",
            height=2,
            command=self.on_buzz_click
        )
        self.btn_buzz.pack(fill=tk.X, pady=(0, 8))

        # Answer Option Segmented Pills
        tk.Label(right_panel, text="作答选项 (获得抢答权后点击):", bg=APPLE_SIDEBAR, fg=APPLE_TEXT_MUTED, font=FONT_SMALL).pack(anchor=tk.W, pady=(0, 4))
        ans_pill_frame = tk.Frame(right_panel, bg=APPLE_SIDEBAR)
        ans_pill_frame.pack(fill=tk.X, pady=(0, 8))

        self.ans_btns = {}
        for opt in ["A", "B", "C", "D"]:
            btn = AppleButton(ans_pill_frame, text=opt, bg=APPLE_CARD, fg=APPLE_TEXT_PRIMARY, hover_bg=APPLE_BLUE, font=(FONT_FAMILY, 11, "bold"), command=lambda o=opt: self.on_answer_click(o))
            btn.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)
            self.ans_btns[opt] = btn

        # Scoreboard Table
        tk.Label(right_panel, text="🏆 实时积分榜", bg=APPLE_SIDEBAR, fg=APPLE_TEXT_MUTED, font=FONT_SMALL).pack(anchor=tk.W, pady=(4, 2))
        score_cols = ("rank", "user", "score")
        self.score_tree = ttk.Treeview(right_panel, columns=score_cols, show="headings", height=5)
        self.score_tree.heading("rank", text="排名")
        self.score_tree.heading("user", text="玩家")
        self.score_tree.heading("score", text="积分")
        self.score_tree.column("rank", width=45, anchor=tk.CENTER)
        self.score_tree.column("user", width=115)
        self.score_tree.column("score", width=60, anchor=tk.CENTER)
        self.score_tree.pack(fill=tk.BOTH, expand=True, pady=(0, 8))

        # Replay Inspector Button
        AppleButton(right_panel, text="📜 查看历史答题回放", bg=APPLE_CARD, hover_bg=APPLE_CARD_ALT, command=self.on_replay_click).pack(fill=tk.X)

    def _setup_chat_tags(self):
        self.chat_display.tag_config("system", foreground=APPLE_YELLOW, font=FONT_BOLD)
        self.chat_display.tag_config("player", foreground=APPLE_GREEN, font=FONT_BOLD)
        self.chat_display.tag_config("spectator", foreground=APPLE_PURPLE, font=FONT_BOLD)
        self.chat_display.tag_config("whisper", foreground="#ff79c6", font=FONT_BOLD)
        self.chat_display.tag_config("error", foreground=APPLE_RED, font=FONT_BOLD)
        self.chat_display.tag_config("buzz", foreground=APPLE_ORANGE, font=FONT_BOLD)
        self.chat_display.tag_config("success", foreground=APPLE_GREEN)

    def _append_log(self, text: str, tag: str = "default"):
        self.chat_display.insert(tk.END, text + "\n", tag)
        self.chat_display.see(tk.END)

    def _start_network_thread(self):
        def run_loop():
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            self.loop.run_forever()

        self.thread = threading.Thread(target=run_loop, daemon=True)
        self.thread.start()

    def _run_async(self, coro):
        if self.loop and self.loop.is_running():
            return asyncio.run_coroutine_threadsafe(coro, self.loop)

    # ------------------ Action Handlers ------------------

    def on_login_click(self):
        host = self.host_entry.get().strip()
        port = int(self.port_entry.get().strip())
        user = self.user_entry.get().strip()
        if not user:
            messagebox.showwarning("提示", "请输入昵称！")
            return

        async def _do_login():
            try:
                self.client = ChatClient(host=host, port=port)
                self._setup_client_listeners()
                await self.client.connect()
                res = await self.client.login(user)
                self.saved_token = res.get("session_id", "")
                self.root.after(0, self._on_login_success, user)
            except Exception as e:
                self.root.after(0, lambda: messagebox.showerror("登录失败", str(e)))

        self._run_async(_do_login())

    def on_reconnect_click(self):
        if not self.saved_token:
            token = self.user_entry.get().strip()
            if not token.startswith("sess-"):
                messagebox.showwarning("提示", "请输入有效的 Session Token 进行重连！")
                return
            self.saved_token = token

        host = self.host_entry.get().strip()
        port = int(self.port_entry.get().strip())

        async def _do_reconnect():
            try:
                self.client = ChatClient(host=host, port=port)
                self._setup_client_listeners()
                await self.client.connect()
                res = await self.client.reconnect(self.saved_token)
                self.root.after(0, self._on_reconnect_success, res)
            except Exception as e:
                self.root.after(0, lambda: messagebox.showerror("重连失败", str(e)))

        self._run_async(_do_reconnect())

    def _setup_client_listeners(self):
        self.client.add_listener(MessageType.CHAT_ROOM.value, lambda m: self.root.after(0, self._handle_incoming_chat, m))
        self.client.add_listener(MessageType.CHAT_PRIVATE.value, lambda m: self.root.after(0, self._handle_incoming_whisper, m))
        self.client.add_listener(MessageType.USER_JOINED.value, lambda m: self.root.after(0, self._handle_user_joined, m))
        self.client.add_listener(MessageType.USER_LEFT.value, lambda m: self.root.after(0, self._handle_user_left, m))
        self.client.add_listener(MessageType.QUIZ_QUESTION.value, lambda m: self.root.after(0, self._handle_quiz_question, m))
        self.client.add_listener(MessageType.BUZZ_RESULT.value, lambda m: self.root.after(0, self._handle_buzz_result, m))
        self.client.add_listener(MessageType.ANSWER_RESULT.value, lambda m: self.root.after(0, self._handle_answer_result, m))
        self.client.add_listener(MessageType.GAME_OVER.value, lambda m: self.root.after(0, self._handle_game_over, m))
        self.client.add_listener(MessageType.ERROR.value, lambda m: self.root.after(0, self._handle_error, m))

    def _on_login_success(self, username: str):
        self.is_connected = True
        self.lbl_status.config(text=f"● 在线 ({username})", fg=APPLE_GREEN)
        self._append_log(f" 欢迎 {username}！已登录大厅，Token: {self.saved_token}", "success")
        self.on_refresh_lobby_click()

    def _on_reconnect_success(self, res: dict):
        self.is_connected = True
        u = res.get("username", "")
        self.lbl_status.config(text=f"● 已恢复 ({u})", fg=APPLE_GREEN)
        room = res.get("current_room")
        if room:
            self.lbl_room_name.config(text=f"{room['name']} ({room['room_id']})")
            self.lbl_role_badge.config(text=res.get("role", "player"), bg=APPLE_BLUE, fg="#ffffff")
        self._append_log(f" 成功恢复会话！房间: {room.get('name') if room else '大厅'}", "success")
        self.on_refresh_lobby_click()

    def on_refresh_lobby_click(self):
        if not self.client or not self.client.is_logged_in:
            return

        async def _fetch():
            try:
                data = await self.client.get_lobby_list()
                self.root.after(0, self._update_lobby_ui, data)
            except Exception as e:
                self.root.after(0, lambda: self._append_log(f"刷新大厅失败: {e}", "error"))

        self._run_async(_fetch())

    def _update_lobby_ui(self, data: dict):
        for item in self.room_tree.get_children():
            self.room_tree.delete(item)
        for r in data.get("rooms", []):
            self.room_tree.insert("", tk.END, values=(
                r["room_id"],
                r["name"],
                f"{r['player_count']}人 (观战{r['spectator_count']})",
                r["game_state"]
            ))

        self.user_listbox.delete(0, tk.END)
        for u in data.get("online_users", []):
            self.user_listbox.insert(tk.END, f"  ● {u}")

    def on_create_room_click(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("新建房间")
        dialog.geometry("320x150")
        dialog.configure(bg=APPLE_SIDEBAR)

        tk.Label(dialog, text="房间名称:", bg=APPLE_SIDEBAR, fg=APPLE_TEXT_PRIMARY, font=FONT_HEADING).pack(pady=(16, 6))
        entry_wrap = tk.Frame(dialog, bg=APPLE_CARD, padx=6, pady=4)
        entry_wrap.pack(fill=tk.X, padx=24)
        entry = tk.Entry(entry_wrap, bg=APPLE_CARD, fg=APPLE_TEXT_PRIMARY, insertbackground=APPLE_TEXT_PRIMARY, bd=0, font=FONT_BODY)
        entry.insert(0, f"{self.client.username or 'My'} 的竞技场")
        entry.pack(fill=tk.X)

        def do_create():
            rname = entry.get().strip()
            dialog.destroy()
            if not rname:
                return

            async def _c():
                try:
                    room = await self.client.create_room(rname)
                    self.root.after(0, self._on_room_entered, room, "player")
                except Exception as e:
                    self.root.after(0, lambda: messagebox.showerror("错误", str(e)))

            self._run_async(_c())

        AppleButton(dialog, text="创建", bg=APPLE_BLUE, fg="#ffffff", hover_bg="#0062cc", command=do_create).pack(pady=14)

    def on_join_room_click(self, role: str):
        selected = self.room_tree.selection()
        if not selected:
            messagebox.showwarning("提示", "请先在房间列表中选中一个房间！")
            return
        item = self.room_tree.item(selected[0])
        room_id = item["values"][0]

        async def _join():
            try:
                room = await self.client.join_room(room_id, role=role)
                self.root.after(0, self._on_room_entered, room, role)
            except Exception as e:
                self.root.after(0, lambda: messagebox.showerror("加入失败", str(e)))

        self._run_async(_join())

    def on_leave_room_click(self):
        async def _leave():
            try:
                await self.client.leave_room()
                self.root.after(0, self._on_room_left)
            except Exception as e:
                self.root.after(0, lambda: messagebox.showerror("错误", str(e)))

        self._run_async(_leave())

    def _on_room_entered(self, room: dict, role: str):
        self.current_role = role
        role_zh = "观战者" if role == "spectator" else "选手"
        badge_bg = APPLE_PURPLE if role == "spectator" else APPLE_BLUE
        self.lbl_room_name.config(text=f"{room['name']} ({room['room_id']})")
        self.lbl_role_badge.config(text=role_zh, bg=badge_bg, fg="#ffffff")
        self._append_log(f"==> 进入房间 [{room['name']}] (身份: {role_zh})", "system")
        self.on_refresh_lobby_click()

    def _on_room_left(self):
        self.lbl_room_name.config(text="大厅频道 (未加入房间)")
        self.lbl_role_badge.config(text="大厅", bg=APPLE_BORDER, fg=APPLE_TEXT_MUTED)
        self._append_log("<== 已离开房间返回大厅", "system")
        self.on_refresh_lobby_click()

    def on_send_chat(self):
        text = self.chat_input.get().strip()
        if not text or not self.client:
            return
        self.chat_input.delete(0, tk.END)

        async def _send():
            try:
                await self.client.send_room_chat(text)
            except Exception as e:
                self.root.after(0, lambda: self._append_log(f"发送失败: {e}", "error"))

        self._run_async(_send())

    def on_send_whisper(self):
        target = self.whisper_target.get().strip()
        text = self.whisper_input.get().strip()
        if not target or not text or not self.client:
            return
        self.whisper_input.delete(0, tk.END)

        async def _w():
            try:
                resp = await self.client.send_private_chat(target, text)
                if resp.msg_type == MessageType.SUCCESS.value:
                    self.root.after(0, lambda: self._append_log(f"🔒 [私信至 {target}]: {text}", "whisper"))
                else:
                    self.root.after(0, lambda: self._append_log(f"私信失败: {resp.data.get('message')}", "error"))
            except Exception as e:
                self.root.after(0, lambda: self._append_log(f"私信错误: {e}", "error"))

        self._run_async(_w())

    def on_start_game_click(self):
        async def _start():
            try:
                await self.client.start_game()
            except Exception as e:
                self.root.after(0, lambda: messagebox.showerror("启动失败", str(e)))

        self._run_async(_start())

    def on_buzz_click(self):
        async def _buzz():
            try:
                await self.client.claim_buzz()
            except Exception as e:
                self.root.after(0, lambda: self._append_log(f"抢答请求错误: {e}", "error"))

        self._run_async(_buzz())

    def on_answer_click(self, option: str):
        async def _ans():
            try:
                await self.client.submit_answer(option)
            except Exception as e:
                self.root.after(0, lambda: self._append_log(f"作答提交失败: {e}", "error"))

        self._run_async(_ans())

    def on_replay_click(self):
        async def _replay():
            try:
                rounds = await self.client.get_game_replay()
                self.root.after(0, self._show_replay_dialog, rounds)
            except Exception as e:
                self.root.after(0, lambda: messagebox.showerror("获取回放失败", str(e)))

        self._run_async(_replay())

    def _show_replay_dialog(self, rounds: list):
        dlg = tk.Toplevel(self.root)
        dlg.title("历史答题回放 (Round Replay)")
        dlg.geometry("680x440")
        dlg.configure(bg=APPLE_SIDEBAR)

        header_lbl = tk.Label(dlg, text=" 回合历史对局记录", bg=APPLE_SIDEBAR, fg=APPLE_TEXT_PRIMARY, font=FONT_TITLE)
        header_lbl.pack(anchor=tk.W, padx=14, pady=(12, 6))

        txt = scrolledtext.ScrolledText(dlg, bg=APPLE_CARD, fg=APPLE_TEXT_PRIMARY, bd=0, highlightthickness=0, font=FONT_CHAT)
        txt.pack(fill=tk.BOTH, expand=True, padx=14, pady=(0, 14))

        if not rounds:
            txt.insert(tk.END, "暂无本房间答题记录。\n")
        for r in rounds:
            res_str = f"正确 (+{r['points_awarded']})" if r['is_correct'] else f"错误 ({r['points_awarded']})"
            txt.insert(tk.END, f"【第 {r['round']} 轮】{r['question']}\n")
            txt.insert(tk.END, f"  抢答选手: {r['buzzed_by']} | 作答: {r['submitted_answer']} | 正确选项: {r['correct_answer']} | 判定: {res_str}\n\n")

    # ------------------ Inbound Listeners ------------------

    def _handle_incoming_chat(self, msg: Message):
        sender = msg.data.get("from", "anon")
        role = msg.data.get("role", "player")
        content = msg.data.get("content", "")
        tag = "spectator" if role == "spectator" else "player"
        role_label = "[观战]" if role == "spectator" else "[选手]"
        self._append_log(f"{role_label} {sender}: {content}", tag)

    def _handle_incoming_whisper(self, msg: Message):
        sender = msg.data.get("from", "anon")
        content = msg.data.get("content", "")
        self._append_log(f"🔒 [私信来自 {sender}]: {content}", "whisper")

    def _handle_user_joined(self, msg: Message):
        u = msg.data.get("username", "")
        r = msg.data.get("role", "player")
        self._append_log(f"==> 用户 {u} 加入了房间 ({r})", "system")
        self.on_refresh_lobby_click()

    def _handle_user_left(self, msg: Message):
        u = msg.data.get("username", "")
        self._append_log(f"<== 用户 {u} 离开了房间", "system")
        self.on_refresh_lobby_click()

    def _handle_quiz_question(self, msg: Message):
        data = msg.data
        r = data.get("round", 1)
        tot = data.get("total_rounds", 5)
        q = data.get("question", "")
        opts = data.get("options", [])
        limit = data.get("time_limit", 15)

        self.lbl_round.config(text=f"第 {r} / {tot} 题 (限时 {limit}s 抢答)")
        opts_text = "\n".join(opts)
        self.lbl_question.config(text=f"{q}\n\n{opts_text}")

        # Reset buzz button to active orange
        self.btn_buzz.config(bg=APPLE_ORANGE, state=tk.NORMAL)
        self._append_log(f"\n❓ 【第 {r} 题】{q}", "buzz")

    def _handle_buzz_result(self, msg: Message):
        winner = msg.data.get("buzzed_by", "")
        limit = msg.data.get("answer_time_limit", 10)
        self._append_log(f"🔔 选手 [{winner}] 抢答成功！独占答题倒计时 {limit} 秒！", "buzz")
        self.btn_buzz.config(bg=APPLE_BORDER, state=tk.DISABLED)

    def _handle_answer_result(self, msg: Message):
        d = msg.data
        u = d.get("buzzed_by", "")
        ans = d.get("submitted", "")
        corr = d.get("correct_answer", "")
        is_c = d.get("is_correct", False)
        pts = d.get("delta", 0)

        if is_c:
            self._append_log(f"🎉 选手 {u} 作答 [{ans}] 正确！得分 +{pts}", "success")
        else:
            self._append_log(f"❌ 选手 {u} 作答 [{ans}] 错误！扣分 {pts} (正确答案: {corr})", "error")

        # Update scoreboard tree
        for item in self.score_tree.get_children():
            self.score_tree.delete(item)
        for s in d.get("scoreboard", []):
            rank_icon = "🥇" if s["rank"] == 1 else ("🥈" if s["rank"] == 2 else ("🥉" if s["rank"] == 3 else f"#{s['rank']}"))
            self.score_tree.insert("", tk.END, values=(rank_icon, s["username"], f"{s['score']} 分"))

    def _handle_game_over(self, msg: Message):
        self._append_log("\n🏆 抢答比赛结束！总榜结算完成！", "buzz")
        ranks = msg.data.get("final_scoreboard", [])
        for r in ranks:
            self._append_log(f"   第 {r['rank']} 名: {r['username']} ({r['score']} 分)", "system")

    def on_open_web_click(self):
        import webbrowser
        webbrowser.open("http://127.0.0.1:8040")

    def _handle_error(self, msg: Message):
        code = msg.data.get("code", 400)
        err = msg.data.get("message", "Error")
        self._append_log(f"[错误 {code}] {err}", "error")


def main():
    # Enable Windows High-DPI awareness for crisp rendering
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    root = tk.Tk()
    app = ChatroomGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
