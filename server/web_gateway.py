"""
Web 网关与协议转换中间件 (Web Gateway & Protocol Adapter).

【计算机网络与系统架构核心知识点】:
1. 协议转换网关与反向代理模式 (Protocol Gateway / Reverse Proxy Pattern):
   - 浏览器端 JavaScript 安全沙箱受限，无法直接调用底层 POSIX 原始 TCP Socket；
   - 本网关作为应用层协议网桥，一端通过 RFC 6455 WebSocket 协议与浏览器前端保持双向长连接；
   - 另一端通过原生 TCP Socket 与后端 P4 高性能游戏服务器 (8888 端口) 通信，在两端之间实现全双工字节流分帧桥接。
2. 应用层透明分帧适配 (Transparent Framing Adaptation):
   - 上行 (ws_to_tcp): 接收浏览器 WebSocket JSON 文本，编码为 UTF-8 并封装 4 字节大端序长度前缀帧，写入 TCP 套接字并 `await writer.drain()`；
   - 下行 (tcp_to_ws): 通过 StreamFramer 从 TCP 字节流中解包出完整载荷，剥离前缀还原为 JSON 文本后通过 WebSocket 推送至浏览器。
3. 协同协程短路取消机制 (Early Termination via FIRST_COMPLETED):
   - 将上行协程与下行协程放入 `asyncio.wait(..., return_when=asyncio.FIRST_COMPLETED)` 协同调度；
   - 无论是浏览器刷新/关闭网页 (WebSocketDisconnect)，还是后端 TCP 服务端崩溃/断连，只要任意一方结束，网关立即级联取消另一方协程并关闭所有句柄，彻底杜绝僵尸悬挂连接与套接字泄露。
4. 自动化仿真与压力测试引擎 (Automated Bot Simulation):
   - 暴露 REST API 动态批量孵化不同行为模式的 AI 智能体 (抢答型、闲聊型、观战型)，支持对局现场演示与高并发负载测试。
"""

import asyncio
import json
import logging
import os
import sys
import time
import uuid
from typing import Dict, List, Optional, Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Query, UploadFile, File, Form, Header, Depends
from fastapi.responses import HTMLResponse, FileResponse, PlainTextResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# 确保项目根目录位于 sys.path，保证跨模块导入正常
p4_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if p4_root not in sys.path:
    sys.path.insert(0, p4_root)

from protocol.framing import StreamFramer, encode_frame
from protocol.messages import Message, MessageType
from client.bot import BotClient, BotMode
from server.account_manager import (
    AccountManager,
    verify_cloudflare_turnstile,
    DEFAULT_TURNSTILE_SITEKEY,
    TURNSTILE_ENABLED,
)
from server.email_verifier import email_verifier

logger = logging.getLogger("web_gateway")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] [web_gateway] %(message)s")

account_manager = AccountManager()
app = FastAPI(title="P4 Game Arena Web Gateway", version="2.0.0")

# 启用跨域资源共享 (CORS)，允许前端开发服务器跨源访问
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


from fastapi import Request
from starlette.exceptions import HTTPException as StarletteHTTPException

STATIC_EXTS = (".css", ".js", ".woff2", ".woff", ".ttf", ".svg", ".png", ".jpg", ".jpeg", ".ico", ".webp", ".gif")

NOT_FOUND_HTML_PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>404 - 页面迷航 | ArenaX</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      background: #090d16;
      color: #f1f5f9;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      padding: 24px;
      text-align: center;
      overflow: hidden;
      position: relative;
    }
    .orb {
      position: absolute;
      border-radius: 50%;
      filter: blur(90px);
      pointer-events: none;
      opacity: 0.25;
    }
    .orb-1 { width: 400px; height: 400px; background: #6366f1; top: 10%; left: 20%; }
    .orb-2 { width: 350px; height: 350px; background: #ec4899; bottom: 10%; right: 20%; }
    .card {
      position: relative;
      background: rgba(17, 24, 39, 0.7);
      backdrop-filter: blur(16px);
      border: 1px solid rgba(255, 255, 255, 0.1);
      border-radius: 20px;
      padding: 48px 36px;
      max-width: 500px;
      width: 100%;
      box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.5);
    }
    .badge {
      display: inline-block;
      font-size: 80px;
      font-weight: 900;
      background: linear-gradient(135deg, #6366f1, #a855f7, #ec4899);
      -webkit-background-clip: text;
      -webkit-text-fill-color: transparent;
      margin-bottom: 8px;
      line-height: 1;
    }
    h1 { font-size: 22px; font-weight: 700; margin-bottom: 12px; color: #fff; }
    p { font-size: 14px; color: #94a3b8; line-height: 1.6; margin-bottom: 28px; }
    .btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      background: linear-gradient(135deg, #6366f1, #4f46e5);
      color: #fff;
      text-decoration: none;
      padding: 12px 28px;
      border-radius: 12px;
      font-weight: 600;
      font-size: 15px;
      transition: all 0.2s ease;
      box-shadow: 0 4px 14px rgba(99, 102, 241, 0.4);
    }
    .btn:hover { transform: translateY(-2px); box-shadow: 0 6px 20px rgba(99, 102, 241, 0.6); }
  </style>
</head>
<body>
  <div class="orb orb-1"></div>
  <div class="orb orb-2"></div>
  <div class="card">
    <div class="badge">404</div>
    <h1>竞技信号中断 · 页面未找到</h1>
    <p>抱歉，您访问的节点路由不存在或已被迁移。<br>请确认 URL 地址是否正确，或返回竞技大厅。</p>
    <a href="/" class="btn">⚡ 返回竞技对决大厅</a>
  </div>
</body>
</html>"""


@app.middleware("http")
async def add_cache_headers(request: Request, call_next):
    """
    智能缓存响应头分流：
    - 带版本号与指纹的静态资源 (CSS, JS, 字体, 图片) 启用 30 天强缓存与 immutable，降低跨国 RTT 延迟；
    - HTML 页面与 API 接口严格维持 no-cache, no-store，保证业务更新实时触达。
    """
    response = await call_next(request)
    path = request.url.path
    if any(path.endswith(ext) for ext in STATIC_EXTS):
        response.headers["Cache-Control"] = "public, max-age=2592000, immutable"
        if "Pragma" in response.headers:
            del response.headers["Pragma"]
        if "Expires" in response.headers:
            del response.headers["Expires"]
    else:
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


@app.exception_handler(StarletteHTTPException)
async def custom_http_exception_handler(request: Request, exc: StarletteHTTPException):
    """自定义 404 与 HTTP 异常处理：屏蔽框架技术栈，向浏览器返回品牌暗黑 404 页"""
    if exc.status_code == 404:
        accept = request.headers.get("accept", "")
        if "text/html" in accept or not request.url.path.startswith("/api/"):
            return HTMLResponse(content=NOT_FOUND_HTML_PAGE, status_code=404)
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": exc.status_code, "message": str(exc.detail), "detail": str(exc.detail)}
    )


@app.middleware("http")
async def admin_auth_middleware(request, call_next):
    """
    管理控制台安全防护网关中间件 (Admin Authentication & Token Gate).
    拦截所有 /api/admin/* 请求，校验合法且未过期的管理员凭证。
    白名单开放: /api/admin/login 与 /api/admin/verify。
    """
    path = request.url.path
    if path.startswith("/api/admin/") and path not in ("/api/admin/login", "/api/admin/verify", "/api/admin/logout"):
        auth_hdr = request.headers.get("authorization", "")
        x_token = request.headers.get("x-admin-token", "")
        q_token = request.query_params.get("token", "")
        tok = None
        if auth_hdr.startswith("Bearer "):
            tok = auth_hdr[7:].strip()
        elif x_token:
            tok = x_token.strip()
        elif q_token:
            tok = q_token.strip()

        is_valid = bool(tok and tok in active_admin_tokens and active_admin_tokens[tok] > time.time())
        if not is_valid:
            return JSONResponse(
                status_code=401,
                content={"detail": "管理员安全会话未授权或已失效，请重新登录 (401 Unauthorized)"}
            )

    return await call_next(request)

# 全局网络参数配置与状态追踪
TCP_HOST = os.environ.get("P4_TCP_HOST", "127.0.0.1")
TCP_PORT = int(os.environ.get("P4_TCP_PORT", "8888"))
active_bots: List[BotClient] = []
bot_tasks: List[asyncio.Task] = []
gateway_start_time = time.time()


class SpawnBotsRequest(BaseModel):
    """
    动态生成机器人请求参数模型。
    """
    count: int = 3                # 生成数量 (1~10)
    mode: str = "buzzer"          # 行为模式: buzzer (抢答), chatter (闲聊), spectator (观战)
    room_id: Optional[str] = None  # 指定加入的房间 ID (未提供则自动匹配或新建)
    personality: Optional[str] = None  # 可选指定性格: speedster, scholar, balanced, casual


class UserLoginRequest(BaseModel):
    """用户登录请求模型"""
    username: str
    password: str
    cf_token: Optional[str] = None


class SendEmailCodeRequest(BaseModel):
    """发送邮箱验证码请求模型"""
    email: str
    purpose: Optional[str] = "register"
    cf_token: Optional[str] = None


class UserRegisterRequest(BaseModel):
    """用户注册请求模型"""
    username: str
    password: str
    avatar: Optional[str] = "🦊"
    role: Optional[str] = "player"
    email: Optional[str] = None
    email_code: Optional[str] = None
    cf_token: Optional[str] = None


@app.get("/api/auth/config")
async def get_auth_config():
    """获取前端鉴权与 Cloudflare Turnstile 客户端安全配置"""
    sitekey = os.environ.get("CF_TURNSTILE_SITEKEY", DEFAULT_TURNSTILE_SITEKEY)
    return {
        "turnstile_sitekey": sitekey,
        "turnstile_enabled": TURNSTILE_ENABLED,
        "email_verification_enabled": True
    }


@app.post("/api/auth/send-email-code")
async def auth_send_email_code(req: SendEmailCodeRequest, request: Request):
    """向指定邮箱发送验证码 (支持 60s 冷却防刷与 Turnstile 验证)"""
    email = (req.email or "").strip().lower()
    ok, err_msg = email_verifier.validate_email(email)
    if not ok:
        raise HTTPException(status_code=400, detail=err_msg)

    # 优先检查 60s 冷却限制，如果还在冷却期直接返回 429 Too Many Requests
    can_send, rem = email_verifier.can_send(email)
    if not can_send:
        raise HTTPException(status_code=429, detail=f"验证码发送过于频繁，请等待 {rem} 秒后重试")

    purpose = req.purpose or "register"
    if purpose == "register":
        existing_user = account_manager.find_user_by_email(email)
        if existing_user:
            raise HTTPException(
                status_code=400,
                detail=f"邮箱 [{email}] 已被用户 [{existing_user['username']}] 注册绑定，请直接登录或更换邮箱"
            )

    client_ip = request.client.host if request.client else None
    if req.cf_token:
        ok, reason = verify_cloudflare_turnstile(req.cf_token, remote_ip=client_ip)
        if not ok:
            raise HTTPException(status_code=403, detail=f"Cloudflare 人机安全审查未通过: {reason}")
    elif TURNSTILE_ENABLED and os.environ.get("CF_TURNSTILE_STRICT", "false").lower() == "true":
        raise HTTPException(status_code=403, detail="请先完成 Cloudflare 人机安全验证")

    sent_ok, send_msg, dev_code = email_verifier.send_verification_code(
        email=email,
        purpose=purpose,
        remote_ip=client_ip
    )
    if not sent_ok:
        raise HTTPException(status_code=429, detail=send_msg)

    resp_payload = {
        "success": True,
        "message": send_msg,
        "cooldown": 60
    }
    if dev_code:
        resp_payload["dev_code"] = dev_code
    return resp_payload


@app.post("/api/auth/login")
async def auth_login(req: UserLoginRequest, request: Request):
    """用户登录鉴权 (REST 接口)"""
    client_ip = request.client.host if request.client else None
    if req.cf_token:
        ok, reason = verify_cloudflare_turnstile(req.cf_token, remote_ip=client_ip)
        if not ok:
            raise HTTPException(status_code=403, detail=f"Cloudflare 人机安全审查未通过: {reason}")
    elif TURNSTILE_ENABLED and os.environ.get("CF_TURNSTILE_STRICT", "false").lower() == "true":
        raise HTTPException(status_code=403, detail="请完成 Cloudflare 人机安全验证")

    username = req.username.strip()
    if not username:
        raise HTTPException(status_code=400, detail="请输入用户名")

    if not account_manager.user_exists(username):
        raise HTTPException(status_code=404, detail=f"用户 [{username}] 尚未注册，请先注册新账号")

    ok, reason, user_info = account_manager.authenticate(username, req.password)
    if not ok:
        raise HTTPException(status_code=401, detail=reason)

    session_id = f"sess-{uuid.uuid4().hex[:12]}"
    return {
        "success": True,
        "message": "登录成功",
        "token": session_id,
        "session_id": session_id,
        "user": user_info
    }


@app.post("/api/auth/register")
async def auth_register(req: UserRegisterRequest, request: Request):
    """用户新账号注册 (REST 接口，集成邮箱验证码与身份校验)"""
    client_ip = request.client.host if request.client else None
    if req.cf_token:
        ok, reason = verify_cloudflare_turnstile(req.cf_token, remote_ip=client_ip)
        if not ok:
            raise HTTPException(status_code=403, detail=f"Cloudflare 人机安全审查未通过: {reason}")
    elif TURNSTILE_ENABLED and os.environ.get("CF_TURNSTILE_STRICT", "false").lower() == "true":
        raise HTTPException(status_code=403, detail="请完成 Cloudflare 人机安全验证")

    username = req.username.strip()
    clean_email = (req.email or "").strip().lower()

    # 邮箱验证逻辑
    if clean_email:
        ok, err_msg = email_verifier.validate_email(clean_email)
        if not ok:
            raise HTTPException(status_code=400, detail=err_msg)

        if not req.email_code:
            raise HTTPException(status_code=400, detail="请输入 6 位邮箱验证码")

        v_ok, v_err = email_verifier.verify_code(clean_email, req.email_code, purpose="register")
        if not v_ok:
            raise HTTPException(status_code=400, detail=v_err)

    ok, err_msg, user_info = account_manager.register(
        username=username,
        password=req.password,
        avatar=req.avatar or "🦊",
        role=req.role or "player",
        email=clean_email or None
    )
    if not ok:
        raise HTTPException(status_code=400, detail=err_msg)

    session_id = f"sess-{uuid.uuid4().hex[:12]}"
    return {
        "success": True,
        "message": "注册成功",
        "token": session_id,
        "session_id": session_id,
        "user": user_info
    }


# =========================================================================
# 个人主页、形象上传与好友系统 REST API (Profile & Social Endpoints)
# =========================================================================

UPLOAD_AVATAR_DIR = os.path.join(p4_root, "web", "uploads", "avatars")
os.makedirs(UPLOAD_AVATAR_DIR, exist_ok=True)


class UpdateProfileRequest(BaseModel):
    username: str
    bio: Optional[str] = None
    tags: Optional[List[str]] = None
    theme: Optional[str] = None
    banner: Optional[str] = None
    avatar: Optional[str] = None
    privacy: Optional[Dict[str, Any]] = None


class UpdateNicknameRequest(BaseModel):
    username: str
    new_nickname: str


class FriendRequestModel(BaseModel):
    from_username: Optional[str] = None
    from_user: Optional[str] = None
    to_username: Optional[str] = None
    target_username: Optional[str] = None
    message: Optional[str] = "请求添加您为好友"
    verify_msg: Optional[str] = None


class FriendRespondModel(BaseModel):
    username: str
    from_username: Optional[str] = None
    from_user: Optional[str] = None
    action: str  # agree / reject / accept


class FriendActionModel(BaseModel):
    username: str
    target_username: str


class FriendRemarkModel(BaseModel):
    username: str
    target_username: str
    remark: str


@app.post("/api/user/avatar/upload")
async def upload_user_avatar(
    file: Optional[UploadFile] = File(None),
    avatar: Optional[UploadFile] = File(None),
    username: Optional[str] = Form(None)
):
    upload_file = file or avatar
    if not upload_file:
        raise HTTPException(status_code=400, detail="请选择需要上传的头像图片")
    """
    用户自定义头像上传 (≤2MB，格式校验 jpg/png/webp 与文件魔数核验)。
    """
    content = await upload_file.read()
    if len(content) > 2 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="头像文件体积过大，最大限制为 2MB")

    if len(content) < 12:
        raise HTTPException(status_code=400, detail="头像文件损坏或格式不合法")

    # 格式与魔数核验
    is_jpeg = content[:3] == b"\xff\xd8\xff"
    is_png = content[:8] == b"\x89PNG\r\n\x1a\n"
    is_webp = (content[:4] == b"RIFF" and content[8:12] == b"WEBP")

    if not (is_jpeg or is_png or is_webp):
        raise HTTPException(status_code=400, detail="头像文件格式不受支持，仅支持 JPG、PNG 或 WebP 格式图片")

    ext = ".jpg" if is_jpeg else (".png" if is_png else ".webp")
    filename = f"{uuid.uuid4().hex}{ext}"
    dest_path = os.path.join(UPLOAD_AVATAR_DIR, filename)

    with open(dest_path, "wb") as f:
        f.write(content)

    avatar_url = f"/uploads/avatars/{filename}"

    if username and username.strip():
        account_manager.update_avatar(username.strip(), avatar_url)

    logger.info(f"Avatar uploaded successfully: {filename} for user={username}")
    return {
        "success": True,
        "message": "头像上传成功",
        "avatar_url": avatar_url
    }


@app.get("/api/user/profile")
async def get_user_profile(
    username: Optional[str] = Query(None),
    target: Optional[str] = Query(None),
    requester: Optional[str] = Query(None)
):
    """获取用户个人主页及资料 (REST 辅助接口)"""
    target_user = (username or target or "").strip()
    if not target_user:
        raise HTTPException(status_code=400, detail="缺少目标用户名参数")
    req_user = (requester or target_user).strip()
    profile = account_manager.get_profile(target_user, req_user)
    if not profile:
        raise HTTPException(status_code=404, detail="未找到该用户的个人主页")
    return {"success": True, "profile": profile, **profile}


@app.post("/api/user/profile")
async def update_user_profile(req: UpdateProfileRequest):
    """更新用户个人主页资料与隐私设置 (REST 辅助接口)"""
    data = req.dict(exclude_unset=True)
    username = data.pop("username")
    ok, err_msg, profile = account_manager.update_profile(username, data)
    if not ok:
        raise HTTPException(status_code=400, detail=err_msg)
    return {"success": True, "message": err_msg, "profile": profile}


@app.post("/api/user/nickname")
async def update_user_nickname(req: UpdateNicknameRequest):
    """修改用户昵称并排重 (REST 辅助接口)"""
    ok, err_msg = account_manager.update_nickname(req.username, req.new_nickname)
    if not ok:
        raise HTTPException(status_code=400, detail=err_msg)
    return {"success": True, "message": err_msg}


@app.get("/api/friends/list")
async def get_user_friends_list(username: str = Query(...)):
    """获取好友列表、待处理申请与黑名单"""
    overview = account_manager.get_friends_overview(username)
    return {"success": True, **overview}


@app.post("/api/friends/request")
async def api_send_friend_request(req: FriendRequestModel):
    """发送好友申请"""
    from_u = req.from_username or req.from_user or ""
    to_u = req.to_username or req.target_username or ""
    msg = req.message or req.verify_msg or "请求添加您为好友"
    if not from_u or not to_u:
        raise HTTPException(status_code=400, detail="发件人或收件人账号缺失")
    ok, err_msg = account_manager.send_friend_request(from_u, to_u, msg)
    if not ok:
        raise HTTPException(status_code=400, detail=err_msg)
    return {"success": True, "message": "好友申请已发送", "detail": err_msg}


@app.post("/api/friends/respond")
async def api_respond_friend_request(req: FriendRespondModel):
    """同意或拒绝好友申请"""
    from_u = req.from_username or req.from_user or ""
    if not from_u:
        raise HTTPException(status_code=400, detail="申请来源玩家账号缺失")
    ok, err_msg = account_manager.respond_friend_request(req.username, from_u, req.action)
    if not ok:
        raise HTTPException(status_code=400, detail=err_msg)
    return {"success": True, "message": err_msg}


@app.post("/api/friends/delete")
async def api_delete_friend(req: FriendActionModel):
    """解除好友关系"""
    ok, err_msg = account_manager.delete_friend(req.username, req.target_username)
    if not ok:
        raise HTTPException(status_code=400, detail=err_msg)
    return {"success": True, "message": err_msg}


@app.post("/api/friends/block")
async def api_block_user(req: FriendActionModel):
    """拉黑用户"""
    ok, err_msg = account_manager.block_user(req.username, req.target_username)
    if not ok:
        raise HTTPException(status_code=400, detail=err_msg)
    return {"success": True, "message": err_msg}


@app.post("/api/friends/unblock")
async def api_unblock_user(req: FriendActionModel):
    """移出黑名单"""
    ok, err_msg = account_manager.unblock_user(req.username, req.target_username)
    if not ok:
        raise HTTPException(status_code=400, detail=err_msg)
    return {"success": True, "message": err_msg}


@app.post("/api/friends/remark")
async def api_set_friend_remark(req: FriendRemarkModel):
    """设置好友备注名"""
    ok, err_msg = account_manager.set_friend_remark(req.username, req.target_username, req.remark)
    if not ok:
        raise HTTPException(status_code=400, detail=err_msg)
    return {"success": True, "message": err_msg}


@app.get("/api/chat/history")
async def get_chat_history(u1: str = Query(...), u2: str = Query(...), limit: int = Query(50)):
    """获取点对点私聊持久化历史"""
    history = account_manager.get_private_history(u1, u2, limit=limit)
    return {"success": True, "messages": history}


@app.get("/api/status")
async def get_status():
    """
    查询网关运行健康度、运行时长、目标 TCP 地址及活跃机器人状态 (Health & Status API)。
    """
    return {
        "status": "online",
        "uptime_seconds": round(time.time() - gateway_start_time, 1),
        "tcp_target": f"{TCP_HOST}:{TCP_PORT}",
        "active_bots_count": len(active_bots),
        "bots": [
            {
                "username": b.username,
                "mode": b.mode.value if hasattr(b.mode, "value") else str(b.mode),
                "role": b.role,
                "personality": getattr(b.personality, "tag", "拟人化AI"),
                "personality_name": getattr(b.personality, "name", "稳健选手"),
                "running": b.running
            }
            for b in active_bots
        ]
    }


@app.post("/api/bots/spawn")
async def spawn_bots(req: SpawnBotsRequest):
    """
    REST API: 动态批量拉起 AI 仿真机器人进入游戏大厅 (Spawn Simulated Bots)。
    支持拟人化性格画像与认知反应时间模型。
    """
    count = max(1, min(10, req.count))
    mode_map = {
        "buzzer": BotMode.BUZZER,
        "chatter": BotMode.CHATTER,
        "spectator": BotMode.CHATTER,
    }
    target_mode = mode_map.get(req.mode.lower(), BotMode.BUZZER)
    target_role = "spectator" if req.mode.lower() == "spectator" else "player"

    spawned = []
    base_idx = len(active_bots) + 1
    for i in range(count):
        bot_name = f"AI_Bot_{base_idx + i:02d}"
        bot = BotClient(
            username=bot_name,
            host=TCP_HOST,
            port=TCP_PORT,
            mode=target_mode,
            role=target_role,
            personality=req.personality,
            human_like=True
        )
        task = asyncio.create_task(bot.start(target_room_id=req.room_id))
        active_bots.append(bot)
        bot_tasks.append(task)
        spawned.append(f"{bot_name} ({bot.personality.tag})")

    logger.info(f"Spawned {count} bot(s): {spawned}")
    return {"message": f"成功注入 {count} 位拟人化 AI 选手", "spawned": spawned}


@app.post("/api/bots/stop")
async def stop_bots():
    """
    REST API: 停止并注销所有当前运行的 AI 仿真机器人。
    """
    count = len(active_bots)
    for bot in active_bots:
        bot.running = False
        try:
            await bot.client.disconnect()
        except Exception:
            pass

    for t in bot_tasks:
        if not t.done():
            t.cancel()

    active_bots.clear()
    bot_tasks.clear()
    logger.info(f"Stopped {count} bot(s).")
    return {"message": f"Stopped {count} bots"}


# =========================================================================
# 管理控制台与内容安全审查 REST API (Admin & Content Censorship Endpoints)
# =========================================================================

from server.censor import get_censor_engine


class DisbandRoomRequest(BaseModel):
    room_id: str
    reason: Optional[str] = "管理员解散了房间"


class KickUserRequest(BaseModel):
    room_id: str
    username: str
    reason: Optional[str] = "您已被管理员移出房间"


class MuteUserRequest(BaseModel):
    username: str
    duration: int = 300  # 秒，<=0 为永久


class UnmuteUserRequest(BaseModel):
    username: str


class BroadcastRequest(BaseModel):
    content: str
    channel: str = "all"  # all, world, rooms


class CensorModeRequest(BaseModel):
    mode: str  # mask, block, audit


class AddWordRequest(BaseModel):
    word: str
    category: str = "general"


class RemoveWordRequest(BaseModel):
    word: str


class TestCensorRequest(BaseModel):
    text: str


class BatchImportWordsRequest(BaseModel):
    words_input: Any  # List[str], List[Dict], or multiline str
    category: Optional[str] = "general"


class AdminLoginRequest(BaseModel):
    password: str


class BanIpRequest(BaseModel):
    ip: str


class AddQuestionRequest(BaseModel):
    question: str
    options: List[str]
    answer: str
    category: Optional[str] = "综合知识"


class ImportQuestionsRequest(BaseModel):
    questions_input: Any


class RateLimitConfigRequest(BaseModel):
    enabled: Optional[bool] = None
    burst: Optional[float] = None
    rate: Optional[float] = None


# 管理后台鉴权凭证配置
ADMIN_PASSWORD = os.environ.get("ARENA_ADMIN_PASSWORD", "").strip()
if not ADMIN_PASSWORD:
    ADMIN_PASSWORD = "change-me-before-deploy"
    logger.warning("环境变量 ARENA_ADMIN_PASSWORD 未设置，已使用占位口令，部署前请务必修改")
active_admin_tokens: Dict[str, float] = {}


async def send_tcp_admin_action(action: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """通过 TCP 协议通道向核心游戏服务器分发管理指令 (RPC over TCP)"""
    censor = get_censor_engine()

    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(TCP_HOST, TCP_PORT), timeout=2.0)
    except Exception as e:
        logger.warning(f"Backend TCP server not reachable directly: {e}. Executing locally if applicable.")
        # 若 TCP 服务端不可达，针对本地词库、题库与防火墙支持安全降级处理
        if action == "get_censor_stats":
            return {"success": True, "stats": censor.get_stats()}
        elif action == "test_censor":
            return {"success": True, "test_result": censor.test_text((payload or {}).get("text", ""))}
        elif action == "get_censor_words":
            return {"success": True, "words": censor.get_all_words((payload or {}).get("category")), "categories": censor.categories}
        elif action == "add_censor_word":
            ok = censor.add_word((payload or {}).get("word", ""), (payload or {}).get("category", "general"))
            return {"success": True, "added": ok}
        elif action == "remove_censor_word":
            ok = censor.remove_word((payload or {}).get("word", ""))
            return {"success": True, "removed": ok}
        elif action == "set_censor_mode":
            censor.mode = (payload or {}).get("mode", "mask")
            return {"success": True, "mode": censor.mode}
        elif action == "import_censor_words":
            imported, skipped = censor.import_words((payload or {}).get("words_input"), (payload or {}).get("category", "general"))
            return {"success": True, "imported_count": imported, "skipped_count": skipped, "total_words": censor.word_count, "message": f"成功批量导入 {imported} 条敏感词 (跳过重复 {skipped} 条)"}
        elif action == "export_censor_words":
            return {"success": True, "data": censor.export_words((payload or {}).get("format", "json"))}
        elif action == "get_censor_logs":
            return {"success": True, "logs": censor.get_audit_logs((payload or {}).get("limit", 50))}
        elif action == "get_questions":
            from server.game_engine import get_question_bank
            return {"success": True, "questions": get_question_bank().get_all()}
        elif action == "add_question":
            from server.game_engine import get_question_bank
            new_q = get_question_bank().add_question(
                (payload or {}).get("question", ""),
                (payload or {}).get("options", []),
                (payload or {}).get("answer", ""),
                (payload or {}).get("category", "综合知识")
            )
            return {"success": True, "question": new_q}
        elif action == "delete_question":
            from server.game_engine import get_question_bank
            ok = get_question_bank().delete_question(int((payload or {}).get("id", 0)))
            return {"success": True, "deleted": ok}
        elif action == "import_questions":
            from server.game_engine import get_question_bank
            imported, skipped = get_question_bank().import_questions((payload or {}).get("questions_input"))
            return {"success": True, "imported_count": imported, "skipped_count": skipped}
        elif action == "get_banned_ips":
            path = os.path.join(p4_root, "server", "banned_ips.json")
            ips = []
            if os.path.exists(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        ips = json.load(f)
                except Exception:
                    pass
            return {"success": True, "banned_ips": sorted(ips)}
        raise HTTPException(status_code=503, detail=f"TCP Game Server unavailable: {e}")

    framer = StreamFramer()
    try:
        # 1. 登录专属管理会话
        admin_user = f"Admin_Gate_{os.getpid()}_{int(time.time()*1000)%10000}"
        login_msg = Message(msg_type=MessageType.LOGIN, data={"username": admin_user})
        writer.write(login_msg.to_frame())
        await writer.drain()

        session_id = None
        t_end = time.time() + 3.0
        while time.time() < t_end:
            chunk = await asyncio.wait_for(reader.read(4096), timeout=1.5)
            if not chunk:
                break
            framer.feed_data(chunk)
            frame = framer.pop_frame()
            if frame:
                resp = Message.from_frame_payload(frame)
                if resp.msg_type == MessageType.LOGIN_RESP:
                    session_id = resp.session_id
                    break

        # 2. 发送 ADMIN_ACTION
        admin_msg = Message(
            msg_type=MessageType.ADMIN_ACTION,
            session_id=session_id,
            data={"action": action, "payload": payload or {}}
        )
        writer.write(admin_msg.to_frame())
        await writer.drain()

        # 3. 读取应答
        while time.time() < t_end:
            chunk = await asyncio.wait_for(reader.read(4096), timeout=1.5)
            if not chunk:
                break
            framer.feed_data(chunk)
            frame = framer.pop_frame()
            if frame:
                resp = Message.from_frame_payload(frame)
                if resp.msg_type in (MessageType.ADMIN_ACTION_RESP, MessageType.SUCCESS):
                    return resp.data
                elif resp.msg_type == MessageType.ERROR:
                    raise HTTPException(status_code=400, detail=resp.data.get("message", "Admin action error"))

        return {"success": False, "error": "Timeout waiting for admin response"}
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass


@app.get("/api/admin/rooms")
async def admin_get_rooms():
    """获取所有房间的详细状态与成员信息"""
    return await send_tcp_admin_action("get_rooms_detail")


@app.post("/api/admin/rooms/disband")
async def admin_disband_room(req: DisbandRoomRequest):
    """强制解散房间"""
    return await send_tcp_admin_action("disband_room", {"room_id": req.room_id, "reason": req.reason})


@app.post("/api/admin/rooms/kick")
async def admin_kick_user(req: KickUserRequest):
    """强制移出房间用户"""
    return await send_tcp_admin_action("kick_user", {"room_id": req.room_id, "username": req.username, "reason": req.reason})


@app.post("/api/admin/users/mute")
async def admin_mute_user(req: MuteUserRequest):
    """禁言指定用户"""
    return await send_tcp_admin_action("mute_user", {"username": req.username, "duration": req.duration})


@app.post("/api/admin/users/unmute")
async def admin_unmute_user(req: UnmuteUserRequest):
    """解除用户禁言"""
    return await send_tcp_admin_action("unmute_user", {"username": req.username})


@app.get("/api/admin/users/muted")
async def admin_get_muted_users():
    """获取禁言用户清单"""
    return await send_tcp_admin_action("get_muted_users")


@app.post("/api/admin/broadcast")
async def admin_broadcast(req: BroadcastRequest):
    """发布全服系统公告"""
    return await send_tcp_admin_action("broadcast", {"content": req.content, "channel": req.channel})


@app.get("/api/admin/censor/stats")
async def admin_censor_stats():
    """获取敏感词过滤引擎状态与分类统计"""
    return await send_tcp_admin_action("get_censor_stats")


@app.post("/api/admin/censor/mode")
async def admin_censor_set_mode(req: CensorModeRequest):
    """切换敏感词过滤策略 (mask 掩码 / block 拦截 / audit 仅审计)"""
    return await send_tcp_admin_action("set_censor_mode", {"mode": req.mode})


@app.get("/api/admin/censor/words")
async def admin_censor_get_words(category: Optional[str] = None):
    """获取敏感词列表"""
    return await send_tcp_admin_action("get_censor_words", {"category": category})


@app.post("/api/admin/censor/words")
async def admin_censor_add_word(req: AddWordRequest):
    """动态添加敏感词条"""
    return await send_tcp_admin_action("add_censor_word", {"word": req.word, "category": req.category})


@app.delete("/api/admin/censor/words")
async def admin_censor_remove_word(req: RemoveWordRequest):
    """动态删除敏感词条"""
    return await send_tcp_admin_action("remove_censor_word", {"word": req.word})


@app.post("/api/admin/censor/test")
async def admin_censor_test(req: TestCensorRequest):
    """敏感词实时诊断沙箱测试"""
    return await send_tcp_admin_action("test_censor", {"text": req.text})


@app.get("/api/admin/censor/logs")
async def admin_censor_get_logs(limit: int = 50):
    """获取违规拦截审计日志"""
    return await send_tcp_admin_action("get_censor_logs", {"limit": limit})


@app.post("/api/admin/censor/words/import")
async def admin_censor_import_words(req: BatchImportWordsRequest):
    """批量导入敏感词库 (支持列表、JSON 数组或多行字符串)"""
    return await send_tcp_admin_action("import_censor_words", {
        "words_input": req.words_input,
        "category": req.category or "general"
    })


@app.post("/api/admin/censor/words/upload")
async def admin_censor_upload_file(
    file: UploadFile = File(...),
    category: Optional[str] = Form("general")
):
    """上传 TXT 或 JSON 词库文件并自动批量入库"""
    try:
        content_bytes = await file.read()
        text_content = content_bytes.decode("utf-8", errors="replace")
        
        words_input = text_content
        stripped = text_content.strip()
        if file.filename.endswith(".json") or stripped.startswith("{") or stripped.startswith("["):
            try:
                parsed = json.loads(text_content)
                if isinstance(parsed, dict) and "words" in parsed:
                    words_input = parsed["words"]
                elif isinstance(parsed, list):
                    words_input = parsed
            except Exception:
                pass
        
        return await send_tcp_admin_action("import_censor_words", {
            "words_input": words_input,
            "category": category or "general"
        })
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"文件解析导入失败: {str(e)}")


@app.get("/api/admin/censor/words/export")
async def admin_censor_export(format: str = "json"):
    """导出敏感词库数据 (JSON 或 TXT 格式下载)"""
    censor = get_censor_engine()
    exported = censor.export_words(format)
    if format.lower() == "txt":
        return PlainTextResponse(exported, headers={"Content-Disposition": 'attachment; filename="sensitive_words.txt"'})
    return PlainTextResponse(exported, media_type="application/json", headers={"Content-Disposition": 'attachment; filename="sensitive_words.json"'})


# ================= 管理员鉴权与安全凭证 (Admin Authentication) =================

@app.post("/api/admin/login")
async def admin_login(req: AdminLoginRequest):
    """管理员口令登录鉴权"""
    if req.password == ADMIN_PASSWORD:
        token = f"adm_{uuid.uuid4().hex}"
        active_admin_tokens[token] = time.time() + 86400  # 24小时有效
        logger.info(f"Admin logged in successfully. Issued token: {token[:12]}...")
        return {"success": True, "token": token, "expires_in": 86400}
    raise HTTPException(status_code=401, detail="管理员密码错误，授权失败")


@app.get("/api/admin/verify")
async def admin_verify_token(
    token: Optional[str] = Query(None),
    x_admin_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None)
):
    """验证管理员安全令牌有效性"""
    tok = None
    if authorization and authorization.startswith("Bearer "):
        tok = authorization[7:].strip()
    elif x_admin_token:
        tok = x_admin_token.strip()
    elif token:
        tok = token.strip()

    if tok and tok in active_admin_tokens and active_admin_tokens[tok] > time.time():
        return {"success": True, "authenticated": True}
    raise HTTPException(status_code=401, detail="管理员安全会话未授权或已失效")


@app.post("/api/admin/logout")
async def admin_logout(
    token: Optional[str] = Query(None),
    x_admin_token: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None)
):
    """管理员退出登录：作废并注销当前会话令牌"""
    tok = None
    if authorization and authorization.startswith("Bearer "):
        tok = authorization[7:].strip()
    elif x_admin_token:
        tok = x_admin_token.strip()
    elif token:
        tok = token.strip()

    if tok:
        active_admin_tokens.pop(tok, None)
        logger.info(f"Admin logged out, revoked token: {tok[:12]}...")
    return {"success": True, "message": "管理员已安全退出"}


# ================= 网络层 IP 防火墙 (IP Firewall) =================

@app.get("/api/admin/firewall/ips")
async def admin_firewall_get_ips():
    """获取网络防火墙黑名单清单"""
    return await send_tcp_admin_action("get_banned_ips")


@app.post("/api/admin/firewall/ban")
async def admin_firewall_ban(req: BanIpRequest):
    """将恶意 IP 加入防火墙黑名单并阻断连接"""
    return await send_tcp_admin_action("ban_ip", {"ip": req.ip})


@app.post("/api/admin/firewall/unban")
async def admin_firewall_unban(req: BanIpRequest):
    """从防火墙黑名单移除指定 IP"""
    return await send_tcp_admin_action("unban_ip", {"ip": req.ip})


# ================= 题库管理系统 (Question Bank Manager) =================

@app.get("/api/admin/questions")
async def admin_get_questions():
    """获取抢答题库全量题目列表"""
    return await send_tcp_admin_action("get_questions")


@app.post("/api/admin/questions")
async def admin_add_question(req: AddQuestionRequest):
    """动态录入新考题并自动持久化"""
    return await send_tcp_admin_action("add_question", {
        "question": req.question,
        "options": req.options,
        "answer": req.answer,
        "category": req.category
    })


@app.delete("/api/admin/questions/{qid}")
async def admin_delete_question(qid: int):
    """删除指定考题"""
    return await send_tcp_admin_action("delete_question", {"id": qid})


@app.post("/api/admin/questions/import")
async def admin_import_questions(req: ImportQuestionsRequest):
    """批量导入考题"""
    return await send_tcp_admin_action("import_questions", {
        "questions_input": req.questions_input
    })


# ================= 令牌桶限流与防刷屏配置 (Rate Limiting) =================

@app.get("/api/admin/ratelimit")
async def admin_get_ratelimit():
    """获取令牌桶限流与防刷屏策略状态"""
    return await send_tcp_admin_action("get_rate_limit")


@app.post("/api/admin/ratelimit")
async def admin_set_ratelimit(req: RateLimitConfigRequest):
    """动态更新令牌桶突发容量与恢复速率"""
    payload = {}
    if req.enabled is not None:
        payload["enabled"] = req.enabled
    if req.burst is not None:
        payload["burst"] = req.burst
    if req.rate is not None:
        payload["rate"] = req.rate
    return await send_tcp_admin_action("set_rate_limit", payload)


@app.get("/admin")
async def serve_admin_page():
    """独立管理控制台直接路由入口 (Direct Route for Standalone Admin Portal)"""
    admin_html_path = os.path.join(p4_root, "web", "admin.html")
    if os.path.exists(admin_html_path):
        return FileResponse(admin_html_path)
    raise HTTPException(status_code=404, detail="admin.html not found")



@app.websocket("/ws")
async def websocket_bridge(websocket: WebSocket, client_id: Optional[str] = Query(None)):
    """
    浏览器 WebSocket 与后端原生 TCP 服务器全双工双向桥接 (Bidirectional Protocol Bridge)。
    
    【核心桥接逻辑】:
    1. 接受浏览器发起的 WebSocket 升级握手 (`await websocket.accept()`)。
    2. 代表该浏览器客户端向后端 TCP 游戏服务器 (8888 端口) 发起真正的 TCP 异步连接 (`open_connection`)。
    3. 并发启动两大流动管道协程：
       - tcp_to_ws: 监听 TCP 流，经 StreamFramer 解包分帧后转发至浏览器 WebSocket；
       - ws_to_tcp: 监听 WebSocket 文本帧，经 4 字节前缀编码为二进制帧后写入 TCP Socket。
    4. 采用短路联动销毁策略：任意一端连接异常断开，立即清理整条链路全部资源。
    """
    await websocket.accept()
    logger.info(f"New WebSocket client connected (id={client_id})")

    # 建立与后端核心 TCP 服务端的物理连接
    try:
        reader, writer = await asyncio.open_connection(TCP_HOST, TCP_PORT)
        sock = writer.get_extra_info("socket")
        if sock:
            try:
                import socket as sys_socket
                sock.setsockopt(sys_socket.IPPROTO_TCP, sys_socket.TCP_NODELAY, 1)
            except Exception:
                pass
    except Exception as e:
        logger.error(f"Failed to connect to backend TCP server {TCP_HOST}:{TCP_PORT}: {e}")
        await websocket.send_text(json.dumps({
            "type": "ERROR",
            "data": {"code": 503, "message": f"TCP Game Server unavailable: {str(e)}"}
        }))
        await websocket.close()
        return

    framer = StreamFramer(max_payload_size=1024 * 1024)

    async def tcp_to_ws():
        """从后端 TCP 服务端读取 4 字节前缀帧流，解包为 JSON 文本推送到前端 WebSocket。"""
        try:
            while True:
                chunk = await reader.read(4096)
                if not chunk:
                    logger.info("TCP Server closed connection.")
                    break

                framer.feed_data(chunk)
                while True:
                    try:
                        payload = framer.pop_frame()
                    except Exception as ex:
                        logger.warning(f"Error popping frame: {ex}")
                        break

                    if payload is None:
                        break

                    try:
                        text = payload.decode("utf-8")
                        await websocket.send_text(text)
                    except Exception as ex:
                        logger.warning(f"Error forwarding frame to WebSocket: {ex}")
        except asyncio.CancelledError:
            pass
        except Exception as ex:
            logger.error(f"tcp_to_ws loop ended with error: {ex}")
        finally:
            try:
                await websocket.close()
            except Exception:
                pass

    async def ws_to_tcp():
        """从浏览器 WebSocket 接收 JSON 数据，追加 4 字节大端序长度前缀后写入后端 TCP 套接字。"""
        try:
            while True:
                msg_text = await websocket.receive_text()
                # 编码为 UTF-8 字节并打上 4 字节前缀
                frame_bytes = encode_frame(msg_text.encode("utf-8"))
                writer.write(frame_bytes)
                await writer.drain()
        except WebSocketDisconnect:
            logger.info("WebSocket client disconnected.")
        except asyncio.CancelledError:
            pass
        except Exception as ex:
            logger.debug(f"ws_to_tcp loop ended: {ex}")
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    tcp_task = asyncio.create_task(tcp_to_ws(), name="tcp_to_ws")
    ws_task = asyncio.create_task(ws_to_tcp(), name="ws_to_tcp")

    # 协同等待：任意一个协程率先终止时即刻返回 (FIRST_COMPLETED)
    done, pending = await asyncio.wait([tcp_task, ws_task], return_when=asyncio.FIRST_COMPLETED)
    logger.info(f"Task completed early: {[t.get_name() for t in done]}")
    for task in done:
        if not task.cancelled() and task.exception():
            logger.error(f"Task {task.get_name()} failed with exception: {task.exception()}", exc_info=task.exception())
    # 级联取消另一个未退出的协程
    for task in pending:
        task.cancel()

    logger.info("WebSocket bridge session terminated.")


# 挂载 Web 现代化静态前端资源
web_static_dir = os.path.join(p4_root, "web")


@app.get("/arena")
async def get_arena_page():
    """独立多人抢答竞技场与战术中心大厅页面"""
    arena_html = os.path.join(web_static_dir, "arena.html")
    if os.path.isfile(arena_html):
        return FileResponse(arena_html)
    return FileResponse(os.path.join(web_static_dir, "index.html"))


@app.get("/login")
async def get_login_page():
    """独立身份认证与登录/注册中心页面"""
    login_html = os.path.join(web_static_dir, "login.html")
    if os.path.isfile(login_html):
        return FileResponse(login_html)
    return HTMLResponse(NOT_FOUND_HTML_PAGE, status_code=404)


@app.get("/admin")
async def get_admin_page():
    """独立管理控制台页面"""
    admin_html = os.path.join(web_static_dir, "admin.html")
    if os.path.isfile(admin_html):
        return FileResponse(admin_html)
    return HTMLResponse(NOT_FOUND_HTML_PAGE, status_code=404)


if os.path.isdir(web_static_dir):
    app.mount("/", StaticFiles(directory=web_static_dir, html=True), name="static")

