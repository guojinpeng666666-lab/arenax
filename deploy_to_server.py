"""
Project 4 云服务器自动化打包与一键远程上传部署工具 (Cloud Server Auto-Deployer)
=============================================================================
功能:
1. 自动对 p4 核心服务、协议、Web 静态资源及配置执行无垃圾清洗与压缩归档 (arenax_p4_release.tar.gz)；
2. 支持使用系统原生 scp/ssh 或 Python paramiko 一键直连上传至远程云服务器 (阿里云/腾讯云/华为云/AWS 等)；
3. 远程自动解压并触发 ./deploy.sh 或 docker-compose 容器编排，实现真正的无人值守一键上线！
=============================================================================
"""

import os
import sys
import tarfile
import argparse
import subprocess
import shutil

# Ensure UTF-8 output on Windows terminal
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

p4_root = os.path.dirname(os.path.abspath(__file__))
archive_name = "arenax_p4_release.tar.gz"
archive_path = os.path.join(p4_root, archive_name)

# 排除不需要打包的临时与开发缓存文件
EXCLUDE_PATTERNS = {
    ".pytest_cache",
    "__pycache__",
    ".git",
    ".vscode",
    ".idea",
    ".venv",
    "venv",
    "logs",
    "arenax_p4_release.tar.gz"
}


def should_exclude(tarinfo):
    """过滤无用目录和文件，缩减部署包体积。"""
    parts = tarinfo.name.replace("\\", "/").split("/")
    for part in parts:
        if part in EXCLUDE_PATTERNS or part.endswith(".pyc") or part.endswith(".pyo"):
            return None
    return tarinfo


def make_tarball():
    """将 p4 项目打包为极简轻量级发布包。"""
    print(f"\n📦 [1/3] 正在打包项目源码至 {archive_name} ...")
    if os.path.exists(archive_path):
        os.remove(archive_path)

    with tarfile.open(archive_path, "w:gz") as tar:
        for item in os.listdir(p4_root):
            if item in EXCLUDE_PATTERNS:
                continue
            full_path = os.path.join(p4_root, item)
            tar.add(full_path, arcname=item, filter=should_exclude)

    size_mb = os.path.getsize(archive_path) / (1024 * 1024)
    print(f"✓ 打包完成！发布包体积: {size_mb:.2f} MB")
    return archive_path


def run_deployment(host: str, user: str, port: int, remote_dir: str, ssh_key: str = None):
    """使用 OpenSSH 客户端执行传输与远程部署。"""
    print(f"\n🚀 [2/3] 正在上传部署包至远程云服务器: {user}@{host}:{port} ...")

    ssh_key_opt = f"-i {ssh_key}" if ssh_key else ""
    port_opt_scp = f"-P {port}"
    port_opt_ssh = f"-p {port}"

    # 1. 创建远程目录
    mkdir_cmd = f"ssh {port_opt_ssh} {ssh_key_opt} {user}@{host} \"mkdir -p {remote_dir}\""
    print(f"执行: {mkdir_cmd}")
    res = subprocess.call(mkdir_cmd, shell=True)
    if res != 0:
        print("提示: 远程连接测试失败，请检查服务器 IP、SSH 密钥或账号密码")

    # 2. 上传 tar.gz
    scp_cmd = f"scp {port_opt_scp} {ssh_key_opt} \"{archive_path}\" {user}@{host}:{remote_dir}/"
    print(f"执行上传: {scp_cmd}")
    scp_res = subprocess.call(scp_cmd, shell=True)
    if scp_res != 0:
        print(f"❌ 上传失败，退出码: {scp_res}")
        return False

    # 3. 远程解压并执行部署
    print(f"\n⚡ [3/3] 远程解压并触发自动化部署向导...")
    deploy_remote_cmd = (
        f"ssh {port_opt_ssh} {ssh_key_opt} {user}@{host} "
        f"\"cd {remote_dir} && tar -xzf {archive_name} && chmod +x deploy.sh && bash deploy.sh\""
    )
    print(f"执行远程脚本: {deploy_remote_cmd}")
    subprocess.call(deploy_remote_cmd, shell=True)

    print(f"\n🎉 恭喜！远程云部署指令已下发！")
    print(f"👉 访问地址: http://{host}:8040")
    print(f"👉 TCP 核心服务: {host}:8888")
    return True


def print_manual_guide(tarball_path: str):
    """打印清晰的零门槛手动上传指引。"""
    print("\n" + "=" * 76)
    print("  📋 云服务器快速手动上传指令指引 (随时在终端复制执行)")
    print("=" * 76)
    print("步骤 1: 将本地打包文件传输至云服务器:")
    print(f"  scp -P 22 \"{tarball_path}\" root@<你的云服务器公网IP>:/opt/arenax_p4/")
    print("\n步骤 2: SSH 登录服务器解压并启动:")
    print("  ssh root@<你的云服务器公网IP>")
    print("  cd /opt/arenax_p4 && tar -xzf arenax_p4_release.tar.gz")
    print("  bash deploy.sh")
    print("\n步骤 3: 在云厂商控制台 (阿里云/腾讯云/华为云/AWS) 的「安全组规则」中添加放行:")
    print("  - 8040 端口 (TCP, Web 控制台与 WebSocket)")
    print("  - 8888 端口 (TCP, 核心游戏与聊天网络服务)")
    print("=" * 76 + "\n")


def main():
    parser = argparse.ArgumentParser(description="ArenaX P4 云服务器部署工具")
    parser.add_argument("--host", type=str, help="云服务器公网 IP 或域名")
    parser.add_argument("--user", type=str, default="root", help="SSH 用户名 (默认 root)")
    parser.add_argument("--port", type=int, default=22, help="SSH 端口 (默认 22)")
    parser.add_argument("--key", type=str, help="SSH 私钥路径 (例如 ~/.ssh/id_rsa)")
    parser.add_argument("--target-dir", type=str, default="/opt/arenax_p4", help="服务器目标目录")
    parser.add_argument("--pack-only", action="store_true", help="仅打包，不执行上传")

    args = parser.parse_args()

    tarball = make_tarball()

    if args.pack_only or not args.host:
        print_manual_guide(tarball)
        if not args.host:
            print("💡 若需全自动一键上传，请传入 --host 参数，例如:")
            print("   python deploy_to_server.py --host 123.57.xx.xx --user root")
        return

    run_deployment(
        host=args.host,
        user=args.user,
        port=args.port,
        remote_dir=args.target_dir,
        ssh_key=args.key
    )


if __name__ == "__main__":
    main()
