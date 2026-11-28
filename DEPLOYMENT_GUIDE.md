# ArenaX P4 云服务器部署与上线完整指引文档 (WeChat Grade & Game Arena)

本文档指导如何将 **ArenaX P4 微信级全景聊天室与多人抢答竞技场系统** 一键部署至任何主流公有云服务器（阿里云、腾讯云、华为云、AWS、轻量应用服务器或自建 Linux VPS）。

---

## 一、 系统架构与端口说明

系统包含两大协作组件：
1. **Web 接入网关与静态前端 (8040 端口)**:
   - 提供全功能微信沉浸聊天 UI、语音录制、实时语音转文字、表情包、图片分享、对局控制台。
   - 暴露 RFC 6455 全双工 WebSocket 接口 (`/ws`)。
2. **异步高性能 TCP 核心引擎 (8888 端口)**:
   - 负责世界频道广播 (`CHAT_WORLD`)、房间群聊 (`CHAT_ROOM`)、定向私信 (`CHAT_PRIVATE`)、防重放去重、毫秒级抢答锁与断线重连。

| 端口 | 协议 | 用途 | 云防火墙/安全组策略 |
| :--- | :--- | :--- | :--- |
| **8040** | TCP / HTTP / WS | 网页控制台与 WebSocket 双向长连接 | **必须放行 (入方向允许 0.0.0.0/0)** |
| **8888** | TCP | 原生客户端 Socket 通信与核心游戏服务 | **建议放行 (若需外部 TCP直连)** |

---

## 二、 方案 A：一键全自动上传部署（最推荐）

如果你拥有远程云服务器的 SSH 登录凭据（IP、用户名、密码或私钥）：

### 1. 本地执行自动上传与启动
在本地项目的 `p4` 目录下，运行提供的自动化部署工具 `deploy_to_server.py`：

```bash
# 方式 1: 使用密码或默认密钥
python deploy_to_server.py --host <你的云服务器公网IP> --user root

# 方式 2: 使用自定义 SSH 私钥
python deploy_to_server.py --host 123.57.xx.xx --user root --key ~/.ssh/my_cloud_key.pem
```

该脚本将自动执行：
1. 过滤垃圾与临时缓存，生成 0.13 MB 的极小发布包 `arenax_p4_release.tar.gz`；
2. 通过 SCP 上传至服务器 `/opt/arenax_p4`；
3. SSH 远程解压并触发 `deploy.sh` 启动后台服务！

---

## 三、 方案 B：手工上传与部署（标准流程）

### 步骤 1：本地打包
在本地 `p4` 目录下执行：
```bash
python deploy_to_server.py --pack-only
```
将在当前目录生成 `arenax_p4_release.tar.gz`。

### 步骤 2：上传到云服务器
可以使用 `scp` 或任意 SFTP 图形化工具（FinalShell / Xshell / WinSCP）：
```bash
scp -P 22 arenax_p4_release.tar.gz root@<你的云服务器公网IP>:/opt/
```

### 步骤 3：登录服务器并启动
```bash
# 登录云服务器
ssh root@<你的云服务器公网IP>

# 创建目录并解压
mkdir -p /opt/arenax_p4
mv /opt/arenax_p4_release.tar.gz /opt/arenax_p4/
cd /opt/arenax_p4
tar -xzf arenax_p4_release.tar.gz

# 运行一键部署向导
bash deploy.sh
```

`deploy.sh` 会自动检测：
- 若安装了 Docker：自动使用 `docker compose up -d` 部署，容器自启；
- 若无 Docker：自动配置 Python3 虚拟环境并注册 `systemd` 系统守护服务开机自启！

---

## 四、 方案 C：Docker Compose 独立容器部署

如果你的服务器已安装 Docker：
```bash
cd /opt/arenax_p4

# 一键启动
docker compose up -d

# 查看运行状态
docker compose ps

# 查看实时日志
docker compose logs -f
```

---

## 五、 云服务商安全组配置（关键步骤！）

无论使用哪种部署方案，都**必须在云服务商控制台放行端口**，否则外网无法访问：

1. 登录云厂商控制台（阿里云 ECS / 腾讯云 CVM / 华为云 / AWS）；
2. 进入 **实例 -> 实例详情 -> 安全组 (Security Groups) -> 配置规则 -> 入方向**；
3. 添加两条入方向允许规则：
   - **协议类型**: TCP
   - **端口范围**: `8040`
   - **授权对象**: `0.0.0.0/0` (所有 IP 允许访问)
   - **备注**: ArenaX Web 控制台
   ---
   - **协议类型**: TCP
   - **端口范围**: `8888`
   - **授权对象**: `0.0.0.0/0`
   - **备注**: ArenaX TCP 服务端

4. 保存后，打开浏览器访问：
   👉 **`http://<云服务器公网IP>:8040`** 即可立即畅聊！

---

## 六、 域名绑定与 Nginx HTTPS / WSS 配置（可选）

如果拥有域名且希望通过 `https://chat.yourdomain.com` 访问：

1. 将域名 A 记录解析到云服务器公网 IP；
2. 将项目中的 `nginx.conf` 复制或包含至 `/etc/nginx/nginx.conf`；
3. 使用免费 SSL 工具 Certbot 签发证书：
   ```bash
   apt-get install -y certbot python3-certbot-nginx
   certbot --nginx -d chat.yourdomain.com
   ```
4. 证书配置完毕后，WebSocket 将自动升级为安全的 `wss://` 连接，可在任何移动设备（微信内置浏览器、Safari、Chrome）上流畅运行语音录制与语音识别！

---

## 七、 常用维护与监控命令

```bash
# 查看 Systemd 服务状态
systemctl status arenax-p4

# 重启服务
systemctl restart arenax-p4

# 停止服务
systemctl stop arenax-p4

# 查看服务实时运行日志
journalctl -u arenax-p4 -f

# 检查端口监听情况
netstat -tulpn | grep -E "8040|8888"
```
