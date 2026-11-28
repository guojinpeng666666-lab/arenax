#!/usr/bin/env python3
"""
ArenaX P4 - SMTP 发信连通性与邮件模板测试脚本
使用方法:
  python3 scripts/test_smtp.py <接收邮箱地址>
"""

import os
import sys

# 加载 .env
env_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
if os.path.exists(env_file):
    with open(env_file, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ[k.strip()] = v.strip().strip("'\"")

from server.email_verifier import email_verifier, get_smtp_config

def main():
    target_email = sys.argv[1] if len(sys.argv) > 1 else "guojinpeng666666@gmail.com"
    cfg = get_smtp_config()
    print("=" * 60)
    print("ArenaX P4 SMTP 连通性测试")
    print("=" * 60)
    print(f"SMTP Host: {cfg['host']}")
    print(f"SMTP Port: {cfg['port']}")
    print(f"SMTP User: {cfg['user']}")
    print(f"SMTP SSL : {cfg['use_ssl']}")
    print(f"Has Config: {cfg['has_smtp']}")
    print(f"Target Email: {target_email}")
    print("-" * 60)

    if not cfg["has_smtp"]:
        print("❌ 未检测到完整的 SMTP 配置 (需要 SMTP_HOST, SMTP_USER, SMTP_PASSWORD)！")
        print("请在 /home/ubuntu/arenax_p4/.env 中配置后重试。")
        sys.exit(1)

    print("🚀 正在发起 SMTP 连接并投递测试验证码邮件...")
    ok, msg, code = email_verifier.send_verification_code(
        email=target_email,
        purpose="register"
    )

    if ok:
        print(f"✅ 邮件投递成功！")
        print(f"反馈信息: {msg}")
    else:
        print(f"❌ 邮件投递失败: {msg}")

if __name__ == "__main__":
    main()

