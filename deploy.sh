#!/usr/bin/env bash
# ==============================================================================
# One-Click Cloud Server Deployment Script for ArenaX P4
# Supported OS: Ubuntu 20.04+, Debian 11+, CentOS 8+, TencentOS, Alibaba Cloud Linux
# ==============================================================================

set -e

GREEN="\033[32m"
CYAN="\033[36m"
YELLOW="\033[33m"
RED="\033[31m"
BOLD="\033[1m"
RESET="\033[0m"

echo -e "${CYAN}${BOLD}======================================================================${RESET}"
echo -e "${GREEN}${BOLD}  🚀 ArenaX P4 多人竞技与微信全景聊天室 - 云服务器一键部署向导  ${RESET}"
echo -e "${CYAN}${BOLD}======================================================================${RESET}"

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

# 1. 检查是否安装 Docker
if command -v docker &> /dev/null; then
    echo -e "${GREEN}[1/3] 检测到 Docker 环境，使用 Docker Compose 进行生产级部署...${RESET}"
    if docker compose version &> /dev/null; then
        COMPOSE_CMD="docker compose"
    elif command -v docker-compose &> /dev/null; then
        COMPOSE_CMD="docker-compose"
    else
        echo -e "${YELLOW}未找到 docker-compose，尝试通过 python 环境或安装插件...${RESET}"
        COMPOSE_CMD=""
    fi

    if [ -n "$COMPOSE_CMD" ]; then
        echo -e "${CYAN}正在构建并启动 Docker 容器...${RESET}"
        $COMPOSE_CMD down || true
        $COMPOSE_CMD build
        $COMPOSE_CMD up -d
        echo -e "${GREEN}✓ Docker 容器启动成功！${RESET}"
        $COMPOSE_CMD ps
        echo -e "\n${YELLOW}${BOLD}👉 服务已在后台守护运行：${RESET}"
        echo -e "${CYAN}   Web 访问端口 : 8040 (http://<云服务器公网IP>:8040)${RESET}"
        echo -e "${CYAN}   TCP 核心端口 : 8888${RESET}"
        echo -e "${YELLOW}提示: 请务必在云服务器控制台的安全组规则中放行 8040 和 8888 端口！${RESET}"
        exit 0
    fi
fi

# 2. 宿主机 Python 3 直接部署 (若未安装 Docker)
echo -e "${YELLOW}[2/3] 未检测到 Docker，回退为宿主机 Python3 Systemd/后台服务部署...${RESET}"

if ! command -v python3 &> /dev/null; then
    echo -e "${RED}错误: 未检测到 python3，请先安装 Python 3.10+ (例如: apt-get install python3 python3-pip python3-venv)${RESET}"
    exit 1
fi

echo -e "${CYAN}正在配置 Python 独立虚拟环境 (.venv)...${RESET}"
if [ ! -d ".venv" ]; then
    python3 -m venv .venv
fi

source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# 3. 创建 Systemd 服务守护进程 (持久化自启)
if [ -d "/etc/systemd/system" ] && [ "$(id -u)" -eq 0 ]; then
    echo -e "${CYAN}[3/3] 正在注册 systemd 系统守护服务 /etc/systemd/system/arenax-p4.service ...${RESET}"
    cat <<EOF > /etc/systemd/system/arenax-p4.service
[Unit]
Description=ArenaX P4 Game Arena & WeChat Communication Portal
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/.venv/bin/python $APP_DIR/start_all.py
Restart=always
RestartSec=3
Environment=PYTHONPATH=$APP_DIR
Environment=P4_TCP_HOST=0.0.0.0
Environment=P4_TCP_PORT=8888

[Install]
WantedBy=multi-user.target
EOF

    systemctl daemon-reload
    systemctl enable arenax-p4
    systemctl restart arenax-p4
    echo -e "${GREEN}✓ Systemd 守护服务注册成功并已自启！状态：${RESET}"
    systemctl status arenax-p4 --no-pager
else
    echo -e "${CYAN}以 nohup 后台方式启动服务...${RESET}"
    pkill -f "start_all.py" || true
    nohup $APP_DIR/.venv/bin/python $APP_DIR/start_all.py > arenax.log 2>&1 &
    echo -e "${GREEN}✓ 服务已在后台拉起，日志输出至 arenax.log${RESET}"
fi

echo -e "\n${GREEN}${BOLD}======================================================================${RESET}"
echo -e "${GREEN}${BOLD}  🎉 部署完成！${RESET}"
echo -e "${CYAN}  👉 Web 控制台 : http://<云服务器公网IP>:8040${RESET}"
echo -e "${CYAN}  👉 TCP 核心服务: <云服务器公网IP>:8888${RESET}"
echo -e "${YELLOW}  请检查安全组规则已放行 8040(TCP) 与 8888(TCP) 端口。${RESET}"
echo -e "${GREEN}${BOLD}======================================================================${RESET}"
