# 绫音FRP 使用与运维文档

> 更新日期：2026-12-02
> 适用版本：cloudfrp-update-20261202.zip 及之后

## 目录

1. [项目概览](#1-项目概览)
2. [目录结构](#2-目录结构)
3. [部署与更新](#3-部署与更新)
4. [环境变量](#4-环境变量)
5. [用户功能](#5-用户功能)
6. [节点捐赠](#6-节点捐赠)
7. [管理后台](#7-管理后台)
8. [安全防护](#8-安全防护)
9. [API 摘要](#9-api-摘要)
10. [故障排查](#10-故障排查)
11. [常见问题](#11-常见问题)

---

## 1. 项目概览

绫音FRP 是一个自托管的 FRP 内网穿透面板，包含：

- Web 面板：Python 3.8+ / Flask / Waitress
- 数据库：默认 SQLite，可选 MySQL
- 桌面启动器：Rust + egui
- 节点客户端：纯 Python 标准库（可选 psutil）

核心能力：

- TCP / UDP / HTTP / HTTPS 隧道
- 隧道配置生成、一键安装脚本（Linux / Windows）
- 捐赠节点注册、心跳、审核、流量统计
- 会员等级、积分、签到、兑换码、积分兑换服务器
- 实名认证、联系方式绑定
- 图片验证码、限流、WAF、数据备份恢复

默认端口：

| 服务 | 端口 |
|---|---|
| 面板 | 3592 |
| frps | 7000 |

---

## 2. 目录结构

```text
webpanel/
  server.py                  Flask 入口
  config.py                  配置读取
  requirements.txt           Python 依赖
  app/
    database.py              SQLite / MySQL 数据层与迁移
    security.py              响应头、限流、WAF、CSRF、登录锁定
    api/                     JSON API
    services/                业务逻辑
    static/                  前端 JS / CSS / 图片 / 客户端
  templates/                 页面模板
  tests/                     冒烟与回归测试
client-rust/                 Rust 桌面启动器
deploy.sh                    Linux 一键部署
start.sh / start.bat         手动启动脚本
```

---

## 3. 部署与更新

### 3.1 更新面板

```bash
cd "/sas-ubuntu4/网站/绫音FRP"
unzip -o cloudfrp-update-20261202.zip
sudo systemctl restart cloudfrp-panel
```

更新包不包含 `.env` 和 `frp_panel.db`，不会覆盖现有数据。

### 3.2 首次部署（Linux）

```bash
cd webpanel
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# 修改 SECRET_KEY、DEFAULT_AUTH_TOKEN、SMTP_*
python server.py
```

或直接：

```bash
sudo ./deploy.sh
```

### 3.3 systemd 单元示例

```ini
[Unit]
Description=绫音FRP Panel (Flask + waitress)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=/sas-ubuntu4/网站/绫音FRP/webpanel
EnvironmentFile=/sas-ubuntu4/网站/绫音FRP/webpanel/.env
ExecStart=/sas-ubuntu4/网站/绫音FRP/.venv/bin/python -m waitress \
  --listen=0.0.0.0:3592 --threads=8 \
  --trusted-proxy=127.0.0.1 --trusted-proxy-headers=x-forwarded-proto server:app
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

> 注意：`WorkingDirectory`、`EnvironmentFile`、`ExecStart` 三处路径必须与项目实际路径一致，否则会出现 `203/EXEC`。

### 3.4 验证

```bash
systemctl --no-pager status cloudfrp-panel | head -12
curl -s http://127.0.0.1:3592/api/health
```

---

## 4. 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `SECRET_KEY` | 随机 | 会话密钥，生产必须固定且随机 |
| `DEFAULT_AUTH_TOKEN` | 空 | FRP 认证 Token（留空时首次生成安装脚本自动生成 48 位强随机 Token 并写回 `.env`，之后所有捐赠节点共享；填写则固定使用该值） |
| `PUBLIC_PANEL_URL` | 空 | 面板公网地址（如 `http://ayane.mcawa.top:3592`）；捐赠节点安装脚本默认使用，留空回退当前访问地址 |
| `VHOST_HTTP_PORT` | `80` | 捐赠节点 frps 的 `vhostHTTPPort`（HTTP 域名回源）；`0` 关闭 |
| `VHOST_HTTPS_PORT` | `443` | 捐赠节点 frps 的 `vhostHTTPSPort`（HTTPS 域名回源）；`0` 关闭 |
| `CLOUDFLARE_API_TOKEN` | 空 | Cloudflare API Token（Zone DNS:Edit 权限），用于离线自动回源 |
| `CLOUDFLARE_ZONE_ID` | 空 | Cloudflare Zone ID；与 Token 同时配置后启用后台 DNS 回源 |
| `FAILOVER_CHECK_INTERVAL` | `30` | 自动回源检查间隔（秒） |
| `NODE_OFFLINE_SECONDS` | `35` | 节点心跳离线判定阈值（秒，心跳每 10 秒一次） |
| `PANEL_HOST` | `0.0.0.0` | 面板监听地址 |
| `PANEL_PORT` | `3592` | 面板端口 |
| `USE_MYSQL` | `false` | 是否使用 MySQL |
| `DB_HOST/DB_PORT/DB_USER/DB_PASSWORD/DB_NAME` | - | MySQL 配置 |
| `SMTP_HOST/PORT/USER/PASS/FROM` | - | 邮件服务 |
| `REQUIRE_REALNAME` | `false` | 是否强制实名后建隧道 |
| `CHECKIN_POINTS_MIN/MAX` | `1/2000` | 签到积分范围 |
| `SERVER_PLAN_POINTS` | `20000` | 积分兑换服务器价格 |
| `SERVER_PLAN_DURATION` | `1 个月` | 服务器有效期文案 |
| `SERVER_PLAN_NAME` | `2H2G NAT 服务器` | 服务器名称 |
| `SERVER_PLAN_SPEC` | 见下 | 服务器配置文案 |

默认服务器配置文案：

```text
2 核 CPU / 2G 内存 / 20G 硬盘 / 5Mbps / NAT 共享 IP / 不限端口 / 电信 / 独立公网IPv4/6
```

---

## 5. 用户功能

### 5.1 注册与登录

- 支持用户名 / 邮箱登录
- 注册需要邮箱验证码
- 登录需要图片验证码
- 连续失败 5 次锁定 15 分钟（按用户名 + IP）

### 5.2 图片验证码

7 个字符，按提示依次点击 3 个字符：

- 5 分钟有效
- 最多尝试 5 次
- 服务端一次性校验
- 登录、签到、发送验证码均需要

### 5.3 隧道

- 类型：TCP / UDP / HTTP / HTTPS
- 创建时「类型 / 节点」使用卡片选择器，弹窗选择后确定
- 远程端口留空时按节点允许范围随机分配
- 支持一键安装命令（Linux / Windows）
- HTTP/HTTPS + 自定义域名隧道：
  - 需要节点 frps 启用 vhost 端口（安装脚本默认写入并放行 `80/443`，可通过 `VHOST_HTTP_PORT` / `VHOST_HTTPS_PORT` 调整，`0` 关闭）；自定义域名的 DNS A 记录指向节点公网 IP
  - 可选「备用节点（离线自动回源）」：面板按 `FAILOVER_CHECK_INTERVAL` 检查主节点心跳，主节点离线（超过 `NODE_OFFLINE_SECONDS`）且备用节点在线时，自动通过 Cloudflare API 把域名 A 记录切到备用节点；主节点恢复后自动切回
  - 启用备用节点后，生成的 frpc 配置 `serverAddr` 使用自定义域名，DNS 切换同时迁移控制连接与 HTTP 入口；主备节点需使用同一 FRP Token（见 6.2）且都放行 vhost 端口
  - 管理员可查看状态：`GET /api/admin/failover/status`

### 5.4 积分

- 每日签到：1–2000 随机积分 + 会员加成
- 兑换码：管理员生成，用户输入即时到账
- 积分商城兑换会员

### 5.5 积分兑换服务器

入口：左侧栏「兑换服务器」

- 配置：`2H2G` / `20G` / `5Mbps` / NAT / 不限端口 / 电信 / 独立公网 IPv4/6
- 价格：20000 积分
- 有效期：1 个月
- 购买条件：
  - 已绑定邮箱
  - 已绑定 QQ / 微信 / 手机号至少一个
- 提交后立即扣积分，进入待审批
- 同一时间只能有一个待审批订单
- 已驳回订单不显示在用户订单列表
- 管理员驳回自动退回积分

### 5.6 实名认证

- 提交姓名 + 18 位身份证号
- 校验格式、校验位、出生日期
- 只保存姓名、后四位、SHA-256 哈希
- 管理员审核通过 / 驳回
- 可选强制实名后建隧道
- 可选自动核验（阿里云市场 AppCode 接口，如身份证二要素）：

```bash
# .env —— 购买接口后在买家控制台获取「请求地址」和 AppCode
REALNAME_API_URL=https://xxxx.market.alicloudapi.com/xxx
REALNAME_API_APPCODE=你的AppCode
REALNAME_API_METHOD=POST              # POST 表单 或 GET 查询串
REALNAME_API_NAME_FIELD=name          # 接口要求的姓名字段名
REALNAME_API_ID_FIELD=idcard          # 接口要求的身份证字段名
REALNAME_API_SUCCESS_FIELD=code       # 返回中表示「一致」的字段，可写 data.result
REALNAME_API_SUCCESS_VALUES=1,01,true,success,一致
REALNAME_API_FAIL_VALUES=2,02,false,不一致
```

  填写后提交即自动核验：一致 → 直接通过；不一致 → 驳回并显示原因；
  接口超时/报错/返回无法判断 → 保持待审核，不影响人工审核。留空则完全保持人工审核。

### 5.7 联系方式

个人中心可绑定：

- QQ（5–12 位数字）
- 微信（6–20 位，字母开头）
- 手机号（11 位大陆手机号）
- 邮箱（修改需要当前密码）

### 5.8 头像与背景

- 头像：PNG/JPG/WebP，≤3MB，裁剪 256×256
- 背景：≤8MB，压缩至 1920×1080 内
- 只保存在本地面板 `static/uploads/`

---

## 6. 节点捐赠

> 普通用户不可见，只能由管理员在后台操作。

### 6.1 管理后台

管理员后台 → 捐赠节点：

- 统计：总数 / 待审核 / 在线
- 一键安装脚本生成
- 搜索节点名 / 捐赠者
- 通过 / 驳回 / 编辑 / 删除
- 查看完整 IP、端口、联系方式（捐赠者）

### 6.2 节点安装

管理员生成脚本后，在节点服务器执行：

```bash
sudo bash cloudfrp-node-install.sh
```

脚本会：

- 创建 `/opt/cloudfrp`
- 写入 `/etc/cloudfrp/node.env`
- 安装 frps（优先面板内置，其次镜像；写入 `vhostHTTPPort` / `vhostHTTPSPort`）
- 放行防火墙：`${FRPS_PORT}/tcp` 以及 vhost HTTP/HTTPS 端口（默认 80/443）
- 注册 `cloudfrp-node.service`
- 每 10/30 秒发送心跳
- 面板公网地址默认取 `PUBLIC_PANEL_URL`，未配置时回退管理员当前访问地址

> FRP Token 默认由面板首次生成安装脚本时生成 48 位强随机 Token 并写回 `webpanel/.env`，之后所有捐赠节点安装脚本共享同一个 Token（`DEFAULT_AUTH_TOKEN` 留空时）；离线自动回源/备用节点要求主备节点 Token 一致。对已有节点重新执行安装脚本时会沿用 `/etc/cloudfrp/node.env` 中保存的原 Token（如与面板共享 Token 不一致会提示）；如需切换为共享 Token 请加 `--regenerate-token` 重新运行。若要固定 Token，可在面板 `.env` 显式配置 `DEFAULT_AUTH_TOKEN`。

### 6.3 节点状态

- 心跳间隔默认 10 秒
- 超过 `NODE_OFFLINE_SECONDS`（默认 35 秒，心跳间隔 10 秒）无心跳判离线
- 使用 epoch 时间戳，不受数据库时区影响
- 节点卡显示：今日上传/下载、客户端数、在线隧道、CPU/内存、心跳时间
- 节点页面每 10 秒静默刷新：按节点就地更新，不闪烁、不打断滚动与操作；
  页面切到后台时暂停，回到页面立即补刷；悬停中的卡片延后一轮更新
- 自动放行端口：面板在心跳响应中下发该节点所有隧道的远程端口；若节点承载 HTTP/HTTPS 自定义域名隧道（或作为其备用节点），还会下发 `VHOST_HTTP_PORT` / `VHOST_HTTPS_PORT`（默认 80/443）。节点客户端
  自动在防火墙放行 / 回收（Linux 支持 ufw、firewalld、iptables，Windows 用 netsh），
  隧道创建后端口即保持放行，启动时无需再等一轮心跳
  - 旧版节点客户端不会处理该字段，需要重新执行安装脚本更新；已有节点也需重跑安装脚本以写入 vhost 端口与防火墙规则

---

## 7. 管理后台

| 标签页 | 功能 |
|---|---|
| 流量监控 | 节点流量曲线、峰值/均值 |
| 用户管理 | 积分、会员、限速、定制额度、实名审核、重置密码、删除 |
| 隧道管理 | 查询用户隧道、删除 |
| 节点管理 | 审核、改名、编辑描述/端口范围、删除 |
| 捐赠节点 | 捐赠统计、安装脚本、审核、编辑、删除 |
| 服务器订单 | 积分兑换服务器审批、联系用户、驳回退分 |
| 广告位 | 控制台横幅：上传图片、填跳转链接、排序、启停，多张自动轮播 |
| 流量检测 | 可疑加密流量命中记录、自动处置统计、恢复被停用隧道 |
| 兑换码管理 | 生成 / 删除兑换码 |
| 积分调整 | 给用户加/扣积分 |
| 容灾备份 | 下载备份、上传恢复、本地快照 |

### 7.1 容灾备份

- 自动快照：每 6 小时一份，保留 12 份
- 手动下载当前数据库
- 上传 `.db` 恢复，恢复前自动生成 pre-restore 快照
- 校验 SQLite 完整性与必要表
- MySQL 模式请使用 `mysqldump`

---

## 8. 安全防护

### 8.1 登录

- 图片验证码
- 失败 5 次锁定 15 分钟（用户名 + IP）
- 登录接口 30 次 / 5 分钟 / IP
- 登录成功后重建会话，防会话固定

### 8.2 接口限流

| 接口 | 限制 |
|---|---|
| 全局 API | 1200 次/分钟/IP |
| 登录 | 30 次/5 分钟/IP |
| 注册 | 10 次/小时/IP |
| 发送验证码 | 5 次/5 分钟/IP |
| 签到 | 10 次/分钟/IP |
| 兑换码 | 10 次/5 分钟/IP，账号失败 10 次锁 30 分钟 |
| 会员兑换 | 10 次/分钟 |
| 服务器下单 | 5 次/小时 |
| 实名提交 | 5 次/小时 |
| 节点心跳 | 300 次/分钟/节点 |

频繁触发限流（10 分钟 30 次）→ 封 IP 1 小时。

### 8.3 WAF / 反爬

- 拦截常见扫描器 / 采集器 UA（sqlmap、Nikto、Nuclei、Acunetix、Ahrefs、GPTBot 等）
- 扫描路径直接 404 并封 IP（`/.env`、`/.git`、`/wp-admin` 等）
- 查询串攻击载荷检测（SQL 注入、XSS、路径穿越等）
- 首页蜜罐 `/__trap`，跟随即封 IP 24 小时
- HTML 页面 404 洪泛（20 次/5 分钟）→ 封 IP 1 小时
- 页面请求 120 次/分钟/IP
- `robots.txt` 全站禁止抓取，响应头 `noindex`
- 命令行 UA 访问 HTML 返回 403（API 与安装脚本不受影响）

### 8.4 其他

- 安全响应头：CSP、X-Frame-Options、nosniff、Referrer-Policy、Permissions-Policy
- HTTPS 下自动 HSTS + Secure 会话 Cookie
- CSRF：Origin/Referer 同源校验
- 上传文件经 Pillow 真实解码，限制像素数，固定文件名
- 500 统一返回通用错误，不泄露堆栈
- 备份恢复仅管理员，文件名校验 + 数据库完整性校验

### 8.5 流量检测（被动 DPI）

节点安装脚本会部署 `cloudfrp-dpi.service`（Linux，root）。它只观察隧道远程端口连接的前几个包：

- 解析 TLS ClientHello 的版本、SNI、ALPN 与握手合法性
- 对非 TLS 载荷计算香农熵（≥ 7.2 视为可疑加密流量）
- 命中规则：无 SNI、SNI 异常、伪 TLS、非 TLS 高熵
- **不解密、不保存通信内容**，只把端口/对端/判定/熵值写入 `dpi.jsonl`
- `node_client` 心跳时增量上报（每次最多 20 条），面板写入 `traffic_flags`

处置按同一隧道 7 天内的累计命中次数升级：

| 次数 | 动作 |
|---|---|
| 第 1 次 | 标记并邮件通知管理员，不影响用户 |
| 第 2 次 | 自动停用隧道（`tunnels.disabled=1`，客户端取配置返回 403） |
| 第 3 次及以上 | 临时封禁账号 24 小时 + 邮件警告；封禁期内登录与接口返回 403 |

管理员在「流量检测」页可查看命中记录、统计和「恢复隧道」。Windows 节点暂不支持该检测。
节点抓包需要 root 与 `AF_PACKET`；高流量节点可通过 systemd 限制 CPU，或仅在必要时启用。

---

## 9. API 摘要

### 用户

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/user-info` | 当前用户信息（含联系方式、实名、背景） |
| POST | `/api/update-phone` | 绑定手机号 |
| POST | `/api/update-wechat` | 绑定微信 |
| POST | `/api/update-email` | 修改邮箱（需当前密码） |
| GET | `/api/server-plan` | 服务器计划 + 我的订单 |
| GET | `/api/nodes` | 节点列表（普通用户隐藏 IP/端口） |
| POST | `/api/tunnels` | 创建隧道 |
| POST | `/api/redeem-code` | 兑换码 |

### 管理员

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/admin/donations` | 捐赠节点列表 + 统计 |
| GET | `/api/admin/server-orders` | 服务器订单列表 + 统计 |
| PUT | `/api/admin/server-orders/<id>` | 通过 / 驳回订单 |
| PUT | `/api/admin/users/<id>/realname` | 实名审核 |
| GET | `/api/admin/backup/list` | 备份列表 |
| GET | `/api/admin/backup/download` | 下载当前备份 |
| POST | `/api/admin/backup/restore` | 上传恢复 |

---

## 10. 故障排查

### 10.1 服务起不来

```bash
systemctl --no-pager status cloudfrp-panel -l
journalctl -xeu cloudfrp-panel -n 40 --no-pager
grep -E 'WorkingDirectory|EnvironmentFile|ExecStart' /etc/systemd/system/cloudfrp-panel.service
```

`Failed at step EXEC spawning ...`：解释器路径不存在，检查 `.venv` 是否被移动。

### 10.2 节点第一次心跳后离线

原因通常是节点客户端启动 frps 失败后退出。

```bash
journalctl -u cloudfrp-node -n 60 --no-pager
ls -l /usr/local/bin/frps
grep ExecStart /etc/systemd/system/cloudfrp-node.service
```

修复：

- 解释器路径改为 `/usr/bin/python3 -u ...`
- 缺失 frps 则重新执行管理员生成的一键安装脚本
- 新版客户端即使 frps 失败也会保持心跳并显示 `FRPS:DOWN`

### 10.3 判断心跳是否到达

```bash
sqlite3 webpanel/frp_panel.db \
"SELECT node_id,name,status,last_heartbeat,last_heartbeat_ts,strftime('%s','now') FROM nodes;"
```

`last_heartbeat_ts` 接近当前时间 → 心跳正常。

### 10.4 节点 IP 不显示

普通用户被设计为不可见，管理员后台可见；隧道配置中的 `serverAddr` 仍为真实地址，否则无法连接。

### 10.5 登录 / 接口 403

- 可能触发 WAF：检查 UA、路径、查询串
- 可能 IP 被封：重启面板可清空内存封禁
- 反代部署需保留原始 `Host` 头，否则同源校验会拦截 POST

---

## 11. IPv6 支持

隧道与节点接入均支持 IPv6，启用方式由管理员在「捐赠节点 → 一键安装」生成脚本时选择。

| 模式 | 行为 | 场景 |
|---|---|---|
| 自动（默认） | IPv6 优先：有 IPv6 绑 `::`（双栈），失败或没有则回退 `0.0.0.0` | 大多数情况，推荐 |
| 仅 IPv6 | `bindAddr = "::"`，不回退 | 纯 IPv6 / 双栈机器 |
| 仅 IPv4 | `bindAddr = "0.0.0.0"` | 不支持 IPv6 的机房 |

安装方式：

- Linux：`sudo bash cloudfrp-node-install.sh`
- Windows（管理员 PowerShell）：`powershell -ExecutionPolicy Bypass -File cloudfrp-node-install.ps1`

安装脚本不再创建面板账号或 SSH 账号，也不会输出任何密码：

- 只创建一个 `cfrp_xxx` 系统用户，无密码、shell 为 nologin，仅用于出站限速
- 安装完成只打印面板地址、节点名称与节点地址

开机自启：

- Linux：`cloudfrp-node.service`、`frps.service`、`cloudfrp-bandwidth.service`（systemd）
- Windows：`CloudFRP-Frps` 服务（`start= auto` + 故障自动重启）；`CloudFRP-Node` 计划任务（开机触发、SYSTEM 账户、失败每分钟重启）

限速实现：

- Linux：frps 以无密码、nologin 的 `cfrp_xxx` 系统用户运行，`tc` HTB + iptables 按 UID 限制出站带宽
- Windows：不做节点侧限速，由面板生成的 frpc 配置 `transport.bandwidthLimit` 生效

支持范围：

- frps 监听：`::` 同时服务 IPv4 / IPv6
- 节点地址：支持 IPv6 字面量（`2001:db8::1`）
- frpc：`serverAddr` 可填 IPv6
- 隧道本地地址：可填 `::1`、`2001:db8::5`
- 面板地址：`http://[2001:db8::1]:3592`

注意：

- **安全**：启用 IPv6 前确认内核已修复 [CVE-2026-139281](https://osv.dev/vulnerability/CVE-2026-139281)（IPv6 conntrack 防火墙绕过，CVSS 9.1）。
  修复版本：5.10.275 / 5.15.226 / 6.1.193 / 6.6.163 / 6.12.119 / 6.18.65 / 7.3.6；未修复时选「仅 IPv4」或禁用 IPv6
- 云安全组需放行 IPv6 的 7000 端口
- 动态 IPv6 前缀变化后建议重跑安装脚本或改用域名
- 限流/封禁对 IPv6 按 `/64` 聚合
- 面板自身 IPv6 访问：`.env` 设置 `PANEL_HOST=::`
- 脚本内 `IPV4_ONLY=1` 可强制仅 IPv4

## 12. 常见问题

**Q：更新会不会覆盖 `.env` 和数据库？**
A：不会。更新包不包含 `.env`、`frp_panel.db`、上传文件、备份。

**Q：如何修改服务器兑换价格？**
A：`.env` 设置 `SERVER_PLAN_POINTS=20000`，重启面板。

**Q：如何强制实名后才能建隧道？**
A：`.env` 设置 `REQUIRE_REALNAME=true`，重启面板。

**Q：如何调整签到积分范围？**
A：`.env` 设置 `CHECKIN_POINTS_MIN` / `CHECKIN_POINTS_MAX`。

**Q：封禁保存在哪里？**
A：内存中，重启面板清空；适合临时防护，持久封禁建议在防火墙/云安全组处理。

**Q：如何备份？**
A：管理员后台「容灾备份」下载；或直接复制 `webpanel/frp_panel.db`（先停服务或使用备份接口）。
