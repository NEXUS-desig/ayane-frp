# 绫音FRP — FRP 内网穿透面板

基于开源 frp 的一体化内网穿透服务：Web 面板管理隧道、节点和会员，节点可捐赠共享，附独立使用文档。

## 功能一览

- **隧道管理**：TCP / UDP / HTTP / HTTPS，创建时用卡片选择器选类型和节点，自动生成 frpc.toml 与一键安装命令；HTTP/HTTPS 域名隧道支持指定备用节点，主节点离线时由 Cloudflare DNS 自动回源切换
- **节点体系**：节点注册、心跳（CPU/内存/带宽/客户端数）、在线状态、管理员审核；普通用户看不到节点 IP/端口
- **节点捐赠**：仅管理员后台操作，用户端不显示；后台可生成一键安装脚本、审核、编辑、删除；安装脚本自动配置 frps vhost 80/443 回源端口与防火墙
- **积分与会员**：每日签到 1–2000 积分、兑换码、会员等级、会员积分加成
- **积分兑换服务器**：20000 积分兑换 2H2G/NAT/独立公网 IPv4/6 服务器，有效期 1 个月，后台审批
- **实名认证**：姓名 + 身份证校验位校验，仅保存脱敏信息，管理员审核；可选强制实名后建隧道
- **账号体系**：注册 / 登录 / 图片验证码 / 邮箱验证码 / Token / 头像 / 背景 / QQ·微信·手机号绑定
- **安全防护**：CSP、CSRF 同源校验、登录锁定、接口限流、WAF 反爬、上传校验、数据库备份恢复
- **管理后台**：用户、隧道、节点、捐赠节点、服务器订单、兑换码、积分、容灾备份
- **文档**：`/docs` 在线文档 + 根目录《绫音FRP-使用与运维文档.md》

## 快速开始

```bat
:: Windows
start.bat            :: 只启动面板
start.bat frps       :: 同时启动 frps
```

```bash
# Linux / macOS / WSL
./start.sh                # 前台
./start.sh --background   # 后台（日志 panel.log）
./start.sh --stop | --status
sudo ./start.sh --install-service [panel|frps|all]   # systemd 开机自启
```

- 面板：<http://localhost:3592>（生产环境使用 waitress WSGI，缺失时回退 Flask）
- FRP 服务：`frps` 监听 `7000`，原生仪表盘 `7500`
- 脚本会自动检测/安装 Python 与依赖（apt/dnf/yum/pacman/apk/zypper）

## 账号与安全（上线必读）

| 账号 | 说明 |
|---|---|
| `admin` | 初始管理员。**上线后请立即在「个人中心 → 修改密码」改掉默认密码** |
| 其他账号 | 通过 `/register` 注册，默认无管理员权限 |

- 密码使用 **bcrypt** 存储（历史 MD5 密码会在登录成功后自动升级）
- 会话密钥 `SECRET_KEY` 已随机生成；请勿泄露 `.env`
- 忘记密码（命令行重置，交互式输入，不回显）：
  ```bash
  cd webpanel
  python reset_admin_password.py admin
  ```
- 建议：面板端口只对可信网络开放，或用 Nginx/Caddy 反代并启用 HTTPS；frps 的 `auth.token` 必须与面板配置一致
- HTTPS 加密与防护的完整步骤（Let's Encrypt DNS-01 + Nginx 模板 + 端口收缩 + 验证）见 **[docs/HTTPS-加密与防护.md](docs/HTTPS-加密与防护.md)**

## 目录结构

```
绫音FRP/
├── start.bat / start.sh        # 启动入口（含环境自检与开机自启）
├── frps.exe|frps + frps.toml   # FRP 服务端
├── cloudfrp节点捐赠/            # 节点客户端工具包（管理员生成脚本时使用）
├── 客户端/ 服务端/              # 配套工具
└── webpanel/                   # 后端（Flask + waitress, :3592）
    ├── server.py               # 入口：页面路由 + 应用工厂
    ├── reset_admin_password.py # 管理员密码重置（运维）
    ├── requirements.txt
    ├── frp_panel.db            # SQLite（.env 可切 MySQL）
    ├── templates/              # home / auth / app(SPA) / docs / error
    └── app/
        ├── database.py         # SQLite/MySQL 抽象 + 幂等迁移（role 列）
        ├── api/                # 蓝图：user / tunnel / node / frps / points / admin
        ├── services/           # 业务服务（含跨平台 frps_service）
        └── static/             # 设计系统 theme.css + 落地页资源 + 字体图标
```

## 配置（webpanel/.env）

```env
USE_MYSQL=false          # true 时使用以下 MySQL 配置
DB_HOST=localhost
DB_PORT=3306
DB_USER=root
DB_PASSWORD=
DB_NAME=frp_panel
SECRET_KEY=...           # 已随机生成，勿提交到版本库

# 邮件（高风险操作的邮箱验证）
SMTP_HOST=smtp.qq.com    # QQ 邮箱；163 邮箱为 smtp.163.com
SMTP_PORT=465            # 465=SSL
SMTP_USER=xxxx@qq.com    # 发件邮箱地址（需在邮箱设置里开启 SMTP 服务）
SMTP_PASS=<授权码>        # 邮箱设置生成的 SMTP/IMAP 授权码，不是登录密码
SMTP_FROM=               # 可留空，默认同 SMTP_USER
SMTP_SSL=1
```

- **高风险操作邮箱验证**：注销账户、停止所有隧道、重新生成 Token 需要账号邮箱的 6 位验证码（10 分钟有效、仅一次、60 秒内不重发、最多试 5 次）。SMTP 未配置时这三个操作会被拒绝并提示配置方法。
- **捐赠节点 Token**：`DEFAULT_AUTH_TOKEN` 默认留空，首次生成捐赠节点安装脚本时自动生成 48 位强随机 Token 并写回 `webpanel/.env`，之后所有捐赠节点脚本共享该 Token（离线自动回源要求主备节点 Token 一致）。已有节点重跑安装脚本默认沿用旧 Token，如需切换为共享 Token 请加 `--regenerate-token`。也可在 `.env` 显式固定 `DEFAULT_AUTH_TOKEN`。
- **域名回源与自动回源（新增）**：
  - `VHOST_HTTP_PORT` / `VHOST_HTTPS_PORT`（默认 `80/443`，`0` 关闭）：捐赠节点 frps 的域名回源端口，安装脚本会写入 `frps.toml` 并放行防火墙；已有节点需重新执行安装脚本。
  - `PUBLIC_PANEL_URL`：面板公网地址（如 `http://ayane.mcawa.top:3592`），后台生成捐赠节点安装脚本时默认使用该地址，不再依赖管理员当前打开的局域网地址。
  - `CLOUDFLARE_API_TOKEN` / `CLOUDFLARE_ZONE_ID`：配置后可在 HTTP/HTTPS 自定义域名隧道的创建/编辑中选「备用节点」；主节点离线（心跳超过 `NODE_OFFLINE_SECONDS`，默认 35 秒）自动把域名 A 记录切到备用节点，主节点恢复后切回。检查间隔 `FAILOVER_CHECK_INTERVAL`（默认 30 秒）。状态接口：`GET /api/admin/failover/status`。
- 用户在「个人中心 → 修改邮箱」绑定邮箱后方可收到验证码。

## 备份与迁移

- 全部数据在 `webpanel/frp_panel.db`（SQLite）。备份 = 停机后复制该文件：
  ```bash
  cp webpanel/frp_panel.db backup/frp_panel-$(date +%F).db
  ```
- 换机迁移：复制 `webpanel/` 与 `.env`，启动脚本会自动补齐依赖

## 常见问题

| 现象 | 处理 |
|---|---|
| 面板打不开 | `./start.sh --status`；检查 3592 端口占用；看 `panel.log` |
| 隧道一直离线 | frpc 未运行 / Token 不匹配 / 节点不可达——详见 `/docs` 第八章排错表 |
| frps 起不来 | `frps.toml` 的 bindPort 被占用；`frps -c frps.toml` 前台看日志 |
| 忘记管理员密码 | `python reset_admin_password.py admin` |
| 更换域名/端口 | 修改 `.env` 后重启；若用 systemd 执行 `systemctl restart cloudfrp-panel` |

## 历史说明

2026-11 完成重构与二次改版：唯一后端为 `webpanel/server.py`（早期脚本指向的 `app.py` 不存在）；死代码（Node/FastAPI 后端、旧模板、测试脚本）已归档在 `_trash/`，确认无用后可整目录删除。

## 开源协议

本项目以 [Apache License 2.0](LICENSE) 开源，Copyright (c) 2026 NEXUS-desig。
