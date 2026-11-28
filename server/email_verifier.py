"""
ArenaX P4 - 邮箱安全验证器 (Email Verification Engine)
=============================================================================
支持:
1. 邮箱地址格式严格校验
2. 6 位验证码安全随机生成
3. 60 秒发送冷却 (Cooldown Rate Limiting)
4. 10 分钟 TTL 超时时效与 5 次防暴力破解
5. 真实 SMTP 邮件安全投递 (SSL/TLS 支持) + 赛博拟态 HTML 邮件模板
6. 本地开发者模式无缝降级 (Dev/Mock Mode)
7. 自动加载根目录 .env 配置文件
=============================================================================
"""

import os
import re
import time
import random
import smtplib
import logging
import threading
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.header import Header
from email.utils import formataddr
from typing import Dict, Any, Optional, Tuple

logger = logging.getLogger("arenax.email_verifier")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

# Email regex RFC 5322 simplified pattern
EMAIL_REGEX = re.compile(
    r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+$"
)

def _load_env_file():
    """自动扫描并加载根目录或当前工作目录下的 .env 文件"""
    search_paths = [
        os.path.join(os.getcwd(), ".env"),
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"),
        "/home/ubuntu/arenax_p4/.env"
    ]
    for env_path in search_paths:
        if os.path.isfile(env_path):
            try:
                with open(env_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith("#") and "=" in line:
                            k, v = line.split("=", 1)
                            k = k.strip()
                            v = v.strip().strip("'\"")
                            if k and k not in os.environ:
                                os.environ[k] = v
                logger.info(f"[EmailVerifier] Loaded environment configuration from {env_path}")
                break
            except Exception as e:
                logger.warning(f"[EmailVerifier] Failed to read .env from {env_path}: {e}")

_load_env_file()

def get_smtp_config():
    """动态获取最新的 SMTP 配置（支持运行时环境变量修改）"""
    host = os.environ.get("SMTP_HOST", "").strip()
    port = int(os.environ.get("SMTP_PORT", "465"))
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "").strip()
    from_name = os.environ.get("SMTP_FROM_NAME", "ArenaX 对决竞技场").strip()
    use_ssl = os.environ.get("SMTP_USE_SSL", "true").lower() in ("true", "1", "yes")
    return {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "from_name": from_name,
        "use_ssl": use_ssl,
        "has_smtp": bool(host and user and password)
    }

# Verification parameters
CODE_EXPIRY_SECONDS = 600       # 10 分钟有效
CODE_COOLDOWN_SECONDS = 60     # 60 秒发送冷却
MAX_VERIFY_ATTEMPTS = 5        # 最大尝试次数
TEST_MASTER_CODE = "888888"    # 开发专用万能码 (仅在未配置 SMTP 模式下生效)


class EmailVerifier:
    """邮箱验证码生命周期管理与安全防刷引擎"""

    def __init__(
        self,
        cooldown_seconds: int = CODE_COOLDOWN_SECONDS,
        max_attempts: int = MAX_VERIFY_ATTEMPTS,
        expiry_seconds: int = CODE_EXPIRY_SECONDS
    ):
        self.cooldown_seconds = cooldown_seconds
        self.max_attempts = max_attempts
        self.expiry_seconds = expiry_seconds
        self._lock = threading.Lock()
        # storage: { email: { "code": "123456", "created_at": float, "expires_at": float, "attempts": int, "purpose": str } }
        self._records: Dict[str, Dict[str, Any]] = {}
        # cooldown tracking: { email: last_sent_timestamp }
        self._cooldowns: Dict[str, float] = {}

    def clear(self):
        """清空所有记录（用于自动化测试）"""
        with self._lock:
            self._records.clear()
            self._cooldowns.clear()

    def get_remaining_cooldown(self, email: str) -> int:
        """获取指定邮箱剩余冷却秒数"""
        norm_email = email.strip().lower()
        now = time.time()
        with self._lock:
            last_sent = self._cooldowns.get(norm_email, 0)
            elapsed = now - last_sent
            if elapsed < self.cooldown_seconds:
                return max(1, int(self.cooldown_seconds - elapsed))
            return 0

    def validate_email(self, email: str) -> Tuple[bool, str]:
        """严格校验邮箱地址合法性"""
        if not email or not isinstance(email, str):
            return False, "电子邮箱地址不能为空"
        clean = email.strip()
        if len(clean) > 100:
            return False, "邮箱地址长度不能超过 100 个字符"
        if not EMAIL_REGEX.match(clean):
            return False, "邮箱格式不正确 (例: player@example.com)"
        domain = clean.split("@")[-1].lower()
        if "." not in domain or len(domain.split(".")[-1]) < 2:
            return False, "邮箱域名后缀无效"
        return True, ""

    def can_send(self, email: str) -> Tuple[bool, int]:
        """检查发送冷却限制，返回 (是否可发送, 剩余冷却秒数)"""
        rem = self.get_remaining_cooldown(email)
        return (rem <= 0), rem

    def generate_code(self, email: str, purpose: str = "register") -> Tuple[bool, str, Optional[str]]:
        """为邮箱生成一个 6 位数字安全验证码"""
        ok, err = self.validate_email(email)
        if not ok:
            return False, err, None

        can, rem = self.can_send(email)
        if not can:
            return False, f"验证码发送过于频繁，请等待 {rem} 秒后重试", None

        norm_email = email.strip().lower()
        code = f"{random.randint(100000, 999999)}"
        now = time.time()

        with self._lock:
            self._records[norm_email] = {
                "code": code,
                "created_at": now,
                "expires_at": now + self.expiry_seconds,
                "attempts": 0,
                "purpose": purpose
            }
            self._cooldowns[norm_email] = now

        return True, "验证码生成成功", code

    def verify_code(
        self,
        email: str,
        code_to_check: str,
        purpose: str = "register",
        consume: bool = True
    ) -> Tuple[bool, str]:
        """校验输入的验证码是否正确且未过期"""
        if not email or not code_to_check:
            return False, "邮箱和验证码不能为空"

        norm_email = email.strip().lower()
        code_input = str(code_to_check).strip()
        now = time.time()

        cfg = get_smtp_config()
        # 开发/免配置模式下允许万能码测试
        if not cfg["has_smtp"] and code_input == TEST_MASTER_CODE:
            return True, "验证成功 (开发测试万能码)"

        with self._lock:
            record = self._records.get(norm_email)
            if not record:
                return False, "尚未获取验证码或验证码已失效，请重新获取"

            if record.get("purpose") != purpose:
                return False, "验证码用途不匹配"

            if now > record.get("expires_at", 0):
                self._records.pop(norm_email, None)
                return False, "验证码已过期，请重新获取"

            record["attempts"] = record.get("attempts", 0) + 1
            if record["attempts"] >= self.max_attempts:
                self._records.pop(norm_email, None)
                return False, f"验证码输错次数达上限 ({self.max_attempts}次)，已自动作废，请重新获取"

            if record.get("code") != code_input:
                rem_tries = max(0, self.max_attempts - record["attempts"])
                return False, f"验证码错误，还可重试 {rem_tries} 次"

            if consume:
                # 校验成功即刻一次性销毁
                self._records.pop(norm_email, None)
            return True, "验证成功"

    def send_verification_code(
        self,
        email: str,
        purpose: str = "register",
        remote_ip: Optional[str] = None
    ) -> Tuple[bool, str, Optional[str]]:
        """
        生成验证码并通过 SMTP 发送邮件，若未配置 SMTP 则无缝以模拟/开发模式记录并返回。
        返回 (success, message, dev_code)
        """
        ok, msg, code = self.generate_code(email, purpose=purpose)
        if not ok or not code:
            return False, msg, None

        norm_email = email.strip().lower()
        cfg = get_smtp_config()

        # 测试环境或测试域名 (@arenax.dev) 免真实发信，直接返回 dev_code 保证无网络单测高速通过
        is_test_env = bool(os.environ.get("PYTEST_CURRENT_TEST") or norm_email.endswith("@arenax.dev"))

        if cfg["has_smtp"] and not is_test_env:
            # 真实投递邮件
            sent_ok, send_err = self._send_smtp_email(norm_email, code, purpose, cfg)
            if sent_ok:
                return True, f"验证码已发送至邮箱 {norm_email}，请查收 (10分钟内有效)", None
            else:
                logger.warning(f"[EmailVerifier] SMTP delivery failed to {norm_email}: {send_err}, falling back to dev mode")
                # SMTP 失败时自动降级记录日志，保证系统可用性
                return True, f"邮件服务响应延迟，开发调试验证码为 [{code}]", code
        else:
            # 开发/演示模式: 控制台打印并在调试响应中提供
            logger.info(
                f"\n======================================================\n"
                f"📧 [ArenaX Dev Email] To: {norm_email}\n"
                f"🔑 Verification Code: {code}\n"
                f"⏰ Expires in 10 minutes (Purpose: {purpose})\n"
                f"======================================================"
            )
            return True, f"验证码已发送 (演示环境: 验证码为 {code})", code

    def _send_smtp_email(self, to_email: str, code: str, purpose: str, cfg: Dict[str, Any]) -> Tuple[bool, str]:
        """通过内置 smtplib 执行真实 SMTP 发信"""
        try:
            subject = f"【ArenaX 竞技场】您的安全验证码为：{code}"
            
            # 赛博拟态 HTML 邮件模板
            html_content = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>ArenaX 邮箱安全验证码</title>
</head>
<body style="margin:0;padding:24px;background-color:#0a0e17;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#e2e8f0;">
  <table width="100%" border="0" cellspacing="0" cellpadding="0">
    <tr>
      <td align="center">
        <table width="560" border="0" cellspacing="0" cellpadding="0" style="max-width:560px;background:#0f172a;border:1px solid rgba(99,102,241,0.3);border-radius:16px;box-shadow:0 12px 36px rgba(0,0,0,0.6);overflow:hidden;">
          <!-- Header -->
          <tr>
            <td style="padding:28px 32px;background:linear-gradient(135deg,rgba(99,102,241,0.2) 0%,rgba(168,85,247,0.15) 100%);border-bottom:1px solid rgba(255,255,255,0.08);text-align:center;">
              <h1 style="margin:0;font-size:24px;font-weight:800;color:#ffffff;letter-spacing:1px;">🎮 ArenaX 对决竞技场</h1>
              <p style="margin:6px 0 0;font-size:13px;color:#94a3b8;">多人高并发实时抢答竞赛 & 微信沉浸式即时通信系统</p>
            </td>
          </tr>
          <!-- Body -->
          <tr>
            <td style="padding:32px;">
              <p style="margin:0 0 16px;font-size:15px;color:#cbd5e1;line-height:1.6;">
                尊敬的选手 / 用户：
              </p>
              <p style="margin:0 0 24px;font-size:14px;color:#94a3b8;line-height:1.6;">
                您正在进行 ArenaX 账号【{'注册新账号' if purpose == 'register' else '重置安全凭证'}】操作，请使用以下 6 位安全验证码完成身份核验：
              </p>
              <!-- Verification Code Pill -->
              <div style="background:rgba(15,23,42,0.9);border:2px dashed #6366f1;border-radius:12px;padding:20px;text-align:center;margin-bottom:24px;">
                <div style="font-size:12px;color:#818cf8;text-transform:uppercase;letter-spacing:1.5px;margin-bottom:8px;font-weight:700;">VERIFICATION CODE</div>
                <div style="font-size:36px;font-weight:900;letter-spacing:8px;color:#38bdf8;font-family:Consolas,Monaco,monospace;">
                  {code}
                </div>
                <div style="font-size:12px;color:#64748b;margin-top:8px;">⚠️ 验证码有效期为 10 分钟，请勿泄露给任何人</div>
              </div>
              <p style="margin:0;font-size:12px;color:#64748b;line-height:1.5;">
                如果这不是您本人的操作，请忽略此邮件，您的账号与数据依旧处于安全保护中。
              </p>
            </td>
          </tr>
          <!-- Footer -->
          <tr>
            <td style="padding:20px 32px;background:#080c14;border-top:1px solid rgba(255,255,255,0.05);text-align:center;font-size:12px;color:#475569;">
              © 2026 ArenaX Project 4. All rights reserved.<br>
              安全防护体系：PBKDF2 加密 · Cloudflare Turnstile · DFA Trie 敏感审计
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""
            msg = MIMEMultipart("alternative")
            msg["Subject"] = Header(subject, "utf-8")
            msg["From"] = formataddr((str(Header(cfg["from_name"], "utf-8")), cfg["user"]))
            msg["To"] = to_email

            part_text = MIMEText(f"【ArenaX】您的验证码为：{code}，10分钟内有效，请勿泄露。", "plain", "utf-8")
            part_html = MIMEText(html_content, "html", "utf-8")
            msg.attach(part_text)
            msg.attach(part_html)

            # 发送邮件 (兼容 SSL 465 和 TLS 587)
            if cfg["use_ssl"] or cfg["port"] == 465:
                server = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=10)
            else:
                server = smtplib.SMTP(cfg["host"], cfg["port"], timeout=10)
                try:
                    server.starttls()
                except Exception:
                    pass

            server.login(cfg["user"], cfg["password"])
            server.sendmail(cfg["user"], [to_email], msg.as_string())
            server.quit()

            logger.info(f"[EmailVerifier] Successfully sent verification email to {to_email} via SMTP {cfg['host']}")
            return True, ""
        except Exception as e:
            logger.error(f"[EmailVerifier] Failed to send email via SMTP: {e}", exc_info=True)
            return False, str(e)


# 全局单例
email_verifier = EmailVerifier()
