# 绫音FRP / CloudFRP 回源与故障转移说明

本文说明如何让**海外捐赠节点作为入口**，把 HTTP/HTTPS 域名流量回源到用户自己的源站（国内机器/本地服务），以及主节点离线时如何借助 Cloudflare DNS 自动切换到备用节点。

> 适用版本：面板代码位于 `webpanel/`，捐赠节点安装脚本由面板实时生成。修改 `.env` 后需重启面板进程使新的配置生效（`DEFAULT_AUTH_TOKEN` 首次自动生成除外，它在每次生成安装脚本时按需读取/写回 `.env`）。

---

## 1. HTTP/HTTPS 域名隧道回源到国内源站

### 1.1 原理与流量路径

捐赠节点（例如海外 VPS）上运行 `frps`，同时承担两种角色：

1. **FRP 控制/数据端口**（默认 `7000/tcp`）：接受 frpc 连接；
2. **vhost 回源端口**（默认 `80/tcp` 与 `443/tcp`）：直接面向公网访客，按域名把 HTTP/HTTPS 请求交给对应的 frpc 隧道，再由 frpc 转发到用户本机的源站服务。

完整链路：

```
访客浏览器
   │  DNS A 记录：demo.example.com -> 海外节点公网 IP
   ▼
海外节点 :80 / :443（frps vhostHTTPPort / vhostHTTPSPort）
   │  HTTP 按 Host 头、HTTPS 按 SNI 匹配 customDomains
   ▼
frps ──(FRP 隧道，7000 端口)──▶ 用户机器上的 frpc
   │
   ▼
用户本机源站服务（如 127.0.0.1:8080，国内服务器或本地电脑）
```

- 用户只需要在面板里创建 **HTTP 或 HTTPS** 类型隧道，填写 `custom_domain`（自定义域名），并选择这台捐赠节点作为主节点。
- 面板生成的 frpc 配置会写入 `customDomains = ["你的域名"]`（TOML）或 `custom_domains = 你的域名`（INI）。
- 用户在自己机器的 **DNS 服务商** 处添加一条 A 记录，把自定义域名指向节点公网 IP；如果启用了第 2 节的自动故障转移，则由面板后台托管该 A 记录。
- 源站服务运行在**用户自己的机器**上（`local_ip` / `local_port` 填用户源站地址，如 `127.0.0.1:8080`）。
- HTTPS 隧道由 frps 按 SNI 路由到对应隧道，源站侧需提供 HTTPS 服务及对应域名证书；证书不放在 frps 上。

### 1.2 节点侧：frps vhost 端口配置

面板 `.env`（参考 `webpanel/.env.example`）：

```ini
# 捐赠节点 frps 的 HTTP/HTTPS 域名回源端口（0 表示关闭该协议）
VHOST_HTTP_PORT=80
VHOST_HTTPS_PORT=443
```

默认值：`VHOST_HTTP_PORT=80`、`VHOST_HTTPS_PORT=443`；设为 `0` 即关闭对应回源端口（已关闭的协议无法提供域名回源）。

后台生成捐赠节点安装脚本时，会把上述端口写入脚本模板占位符（`@@VHOST_HTTP_PORT@@`、`@@VHOST_HTTPS_PORT@@`）。Linux 安装脚本（`webpanel/app/script_templates/node_install.sh`）在节点上执行以下动作：

1. 在 `/etc/cloudfrp/frps.toml` 中写入（仅当端口 > 0）：

   ```toml
   vhostHTTPPort = 80
   vhostHTTPSPort = 443
   ```

   同时写入 `bindAddr`、`bindPort`、`auth.token`、只监听 `127.0.0.1` 的 `webServer` 管理端口等。
2. 在 `/etc/cloudfrp/node.env` 中写入环境变量：

   ```ini
   CLOUDFRP_VHOST_HTTP_PORT="80"
   CLOUDFRP_VHOST_HTTPS_PORT="443"
   ```

   （节点客户端 `node_client.py` 在托管模式写 `frps.toml` 时也读取 `CLOUDFRP_VHOST_HTTP_PORT` / `CLOUDFRP_VHOST_HTTPS_PORT`，0 表示不写对应项。）
3. 通过已有防火墙自动放行 **FRP 端口 + vhost 端口**：
   - `ufw`（处于 active 时）：对 `7000 80 443` 逐个 `ufw allow <端口>/tcp`；
   - `firewalld`（运行中时）：`firewall-cmd --permanent --add-port=<端口>/tcp` 后 `--reload`；
   - 若系统未安装/未启用上述防火墙，脚本不报错，需要时请自行在云厂商安全组放行 `7000/tcp`、`80/tcp`、`443/tcp`。
4. Windows 安装脚本（`node_install.ps1`）行为类似：把 `vhostHTTPPort` / `vhostHTTPSPort` 写入 `frps.toml`，并用 `New-NetFirewallRule` 放行对应 TCP 端口。

**重要：已有节点必须重跑安装脚本**，才会把新生成的 vhost 配置、共享随机 Token、端口环境变量写入节点并更新防火墙规则。重跑命令示例：

```bash
# 在面板「捐赠节点 / 节点管理」重新下载脚本后上传到节点
sudo bash cloudfrp-node-install.sh --regenerate-token
```

- 仅重跑、不加 `--regenerate-token` 时，脚本会**保留节点上已有的旧 Token**，并提示与面板共享 Token 不一致；
- 需要切换到面板统一分配的强随机 Token（故障转移的前提）时，请加 `--regenerate-token`；
- 重跑是幂等的：会先停止旧服务再覆盖配置，不会重复创建限速用户。

### 1.3 面板侧：按隧道动态放行 vhost 端口

除了安装脚本在部署时静态放行 80/443，节点客户端每个心跳周期还会接收面板下发的 `firewall = {"tcp": [...], "udp": [...]}` 清单并同步本机防火墙（Linux 上为 ufw/firewalld/iptables，Windows 为 netsh）。

面板 `webpanel/app/api/node_api.py` 中的 `_firewall_spec(node_id)` 会汇总：

- 该节点上所有隧道占用的 `remote_port`（tcp/udp）；
- 当该节点上存在 **HTTP/HTTPS + `custom_domain`** 的隧道，或该节点被某条 HTTP/HTTPS 自定义域名隧道设为 **`backup_node_id`（备用回源节点）** 时，自动追加 `VHOST_HTTP_PORT`、`VHOST_HTTPS_PORT`（1–65535 的有效端口）。

这样即使节点安装时端口配置有调整，只要隧道存在，节点心跳响应也会让客户端补齐放行规则。

### 1.4 用户侧：创建域名回源隧道

1. 在面板创建隧道：
   - 类型：`http` 或 `https`；
   - 主节点：选择已审核通过的海外捐赠节点；
   - 自定义域名 `custom_domain`：如 `demo.example.com`（支持单层通配符写法 `*.example.com`，按校验规则为准）；
   - 本地地址/端口 `local_ip` / `local_port`：填用户源站（例如 `127.0.0.1:8080`）；
   - 需要自动容灾时再填写备用节点（见第 2 节）。
2. 在 DNS 服务商处把 `demo.example.com` 的 **A 记录**指向该节点公网 IP（启用 Cloudflare 自动故障转移时由面板维护该记录）。
3. 启动 frpc 客户端（面板提供 TOML/INI 配置与一键安装脚本），确认面板隧道状态为 `running`。
4. 访客访问 `http://demo.example.com`（或 `https://demo.example.com`），流量路径见 1.1。

> 注意：面板不会自动修改未开启故障转移的 DNS 记录；普通模式下 A 记录由用户自己管理。若域名接入了 Cloudflare 代理（橙云），请确认代理模式与源站协议、证书匹配。

### 1.5 端口占用与冲突

frps 需要在本机直接绑定 80/443，**节点上不能有其他程序占用这两个端口**：

- 常见冲突：nginx / apache / caddy / 宝塔面板 / 其他 Web 服务正在监听 80 或 443；
- 冲突表现：安装脚本会打印 "端口 80/443 已被其他进程占用，frps 可能无法绑定 vhost 回源端口"；`systemctl status frps` 或 `journalctl -u frps` 中可见 bind 失败；
- 处理方式：
  1. 停用或改端口释放 80/443（例如把 nginx 改到 8080，但要注意域名访问仍需经过 80/443，最终应让 frps 独占 80/443）；或
  2. 不想用默认端口时，在面板 `.env` 调整 `VHOST_HTTP_PORT` / `VHOST_HTTPS_PORT`（例如 `8080`/`8443`），并让访客访问 `http://域名:8080`；调整后重新生成并重跑节点安装脚本。

---

## 2. 自动离线回退备用节点（Cloudflare DNS Failover）

### 2.1 适用条件与前提

自动故障转移仅支持：

- 隧道类型为 **HTTP 或 HTTPS**；
- 已填写 `custom_domain`；
- 主节点与备用节点都**已通过管理员审核**且不相同；
- 备用节点在线，且与主节点使用**同一个 FRP Token**、同样启用了 vhost 端口（80/443）；
- 域名托管在 Cloudflare，且面板配置了有权限的 API Token。

TCP/UDP 隧道按端口直连节点 IP，无法通过域名 A 记录切换，因此**不支持**此模式。

### 2.2 面板环境变量

在 `webpanel/.env` 中配置（模板见 `webpanel/.env.example`）：

```ini
# 共享 FRP Token：留空则首次生成安装脚本时自动生成强随机值并写回 .env
DEFAULT_AUTH_TOKEN=

# Cloudflare DNS 自动回源（可选）
CLOUDFLARE_API_TOKEN=你的Cloudflare_API_Token
CLOUDFLARE_ZONE_ID=你的Zone_ID

# 后台巡检间隔（秒）与节点离线判定阈值（秒）
FAILOVER_CHECK_INTERVAL=30
NODE_OFFLINE_SECONDS=35
```

说明：

- `DEFAULT_AUTH_TOKEN`：推荐留空。面板第一次需要生成捐赠节点安装脚本时，会生成 `secrets.token_hex(24)` 形式的强随机 Token，并持久化到 `webpanel/.env` 的 `DEFAULT_AUTH_TOKEN=`，之后所有节点安装脚本与主面板 frps 共用该 Token。它不再使用旧的默认值 `旧默认弱令牌（已废弃）`。
- `CLOUDFLARE_API_TOKEN`：Cloudflare API Token，至少需要目标 Zone（如 `mcawa.top`）的 **Zone:Edit / DNS:Edit** 权限（能读取并修改该 Zone 的 DNS 记录）。
- `CLOUDFLARE_ZONE_ID`：域名所在 Zone 的 ID（Cloudflare 控制台域名概览页右下角 / API 可查）。
- `FAILOVER_CHECK_INTERVAL`：面板后台巡检线程的检查周期，默认 `30` 秒，最小 1 秒。
- `NODE_OFFLINE_SECONDS`：节点超过该秒数没有心跳即判定为离线，默认 `35` 秒（节点心跳间隔为 10 秒），最小 1 秒。
- 若 `CLOUDFLARE_API_TOKEN` 或 `CLOUDFLARE_ZONE_ID` 任一为空，后台回源线程不会启动，`/api/admin/failover/status` 返回 `"enabled": false`。

修改后重启面板生效。

### 2.3 使用方法

1. 确认主、备两个捐赠节点都已审核通过且在线，并且都重跑过节点安装脚本（获得相同的共享 Token 与 vhost 端口配置）。
2. 在面板创建或编辑 HTTP/HTTPS 隧道：
   - 设置 `custom_domain`；
   - 主节点 `node_id` 选择首选节点；
   - `backup_node_id` 选择备用节点（可选；创建与编辑均支持）。
3. 把自定义域名的 A 记录交给 Cloudflare（记录位于上述 `CLOUDFLARE_ZONE_ID` 对应 Zone 内，名称与 `custom_domain` 完全匹配；主备节点的 `host` 必须是 IPv4 地址，否则后台会跳过并记录错误）。若 A 记录已存在，面板会 `PATCH` 更新其 `content`；不存在时会自动创建一条 `ttl=60`、`proxied=false`（DNS only）的 A 记录。
4. 面板生成的 frpc 配置中，**启用备用节点的故障转移隧道** 的 `serverAddr` 会使用 `custom_domain` 而不是主节点 IP（`serverPort` 取主节点端口，默认 `7000`）；因此域名 A 记录切到哪个节点，frpc 重连时就会连上当前活跃节点。frpc 端只需定期重连/重启即可跟随切换。
5. 查看状态：

   ```http
   GET /api/admin/failover/status
   ```

   需要管理员登录会话（`admin_required`）。返回字段包括：

   - `enabled`：是否已配置 Cloudflare（后台线程是否启用）；
   - `check_interval` / `node_offline_seconds`：当前生效的巡检间隔与离线阈值；
   - `records`：每条回源隧道的 `tunnel_id`、`domain`、`primary` / `backup` 及名称、`active_node`（当前生效节点）、`last_ip`（最近写入的 IP）、`last_error`、`updated_at`（最近切换时间戳）。

   后台切换日志会打印在面板标准输出（形如 `[failover] demo.example.com -> 1.2.3.4（节点 ...）：...`），`last_error` 会显示最近一次跳过/失败原因。

### 2.4 后台切换逻辑

面板 worker 按 `FAILOVER_CHECK_INTERVAL` 周期执行：

1. 读取所有配置了 `backup_node_id` 且类型为 HTTP/HTTPS、带 `custom_domain` 的隧道；
2. 依据节点最近心跳时间（`NODE_OFFLINE_SECONDS` 阈值）判断主节点与备用节点在线状态；
3. **主节点离线 且 备用节点在线**：调用 Cloudflare API，把自定义域名对应的 A 记录内容更新为**备用节点的公网地址**；
4. **主节点恢复在线**：把 A 记录切回**主节点公网地址**；
4. 主备都不在线或配置不完整（节点缺失、`host` 不是有效 IPv4、域名/A 记录处理失败）时保持现状，不盲目改写记录，并把原因写入 `last_error`；`last_ip` 与目标 IP 相同时不会重复调用 Cloudflare API。

节点在线判定要求节点**已审核通过**且心跳年龄不超过 `NODE_OFFLINE_SECONDS`，与面板节点列表、统计使用同一套心跳时间计算（`webpanel/app/services/node_presence.py` / `failover_service.py` 的 `_node_online()`）；未审核节点在列表中即使有心跳也不会被选为回源目标。

### 2.5 局限性与注意事项

- **仅支持 HTTP/HTTPS 自定义域名隧道**：TCP/UDP、未填 `custom_domain` 的隧道无法使用域名级故障转移；TCP/UDP 需要备用能力时请让用户自行准备多节点/多入口。
- **DNS 生效有延迟**：切换依赖 Cloudflare API 更新 A 记录，实际生效受记录 TTL、递归 DNS 缓存、访客本地缓存以及 Cloudflare 代理缓存影响，通常需要数十秒到数分钟；把 TTL 设为 Auto/较低值可缩短切换时间。
- **frpc 重连延迟**：域名指向新节点后，frpc 需要检测到连接断开并重连（通常数秒，取决于 frpc 的超时/重连参数），期间连接可能中断。
- **两端必须一致**：主节点与备用节点必须使用相同的强随机 `DEFAULT_AUTH_TOKEN`（同一份 `.env` 生成的安装脚本），并都配置了相同的 `VHOST_HTTP_PORT` / `VHOST_HTTPS_PORT` 且已放行防火墙；否则切过去后 frpc 会因 Token 不一致或端口未监听而失败。
- **仅支持 IPv4 A 记录**：节点的 `host` 必须是有效 IPv4 地址；节点只探测到/配置为 IPv6 地址时后台会报错并跳过该域名（`last_error` 提示 "Cloudflare A 记录仅支持 IPv4 地址"），不会写入 AAAA 记录。
- **单活而非双活**：同一时刻只有主或备一个节点承接该域名流量；frpc 只连当前 `serverAddr` 指向的节点。
- **Cloudflare 权限**：Token 需覆盖目标 Zone 的 DNS 编辑权限，且 Zone ID 必须与自定义域名所在 Zone 一致；若域名不在 Cloudflare 托管，面板无法自动切换。
- **frps vhost 依赖**：备用节点同样要重跑新版安装脚本以写入 `vhostHTTPPort` / `vhostHTTPSPort`，否则 DNS 切过去后 80/443 无人监听。

---

## 3. 捐赠安装脚本中的公网面板地址（PUBLIC_PANEL_URL）

海外服务器需要通过公网访问面板来注册、上报心跳和拉取 frps 二进制。面板 `.env` 配置：

```ini
# 面板公网访问地址（不要以 / 结尾），例如：
PUBLIC_PANEL_URL=http://ayane.mcawa.top:3592
```

生成安装脚本时，面板地址按以下优先级取值（`webpanel/app/api/node_api.py` 的 `_install_params()`）：

1. 请求参数显式传入的 `panel`（`?panel=...`）；
2. 环境变量 `PUBLIC_PANEL_URL`；
3. 管理员当前访问面板的请求地址（`request.host_url`）。

因此：

- 配了 `PUBLIC_PANEL_URL` 后，捐赠节点安装脚本/面板 UI 生成脚本时默认使用该公网地址，不会受管理员从内网打开面板的影响；
- 若 `PUBLIC_PANEL_URL` 为空且管理员通过内网 IP（如 `http://192.168.1.10:3592`）打开面板并生成脚本，脚本会回退为内网地址，**海外节点无法访问**，安装时面板健康检查会失败；
- 建议在 `PUBLIC_PANEL_URL` 中填入公网可达的地址/域名，并确保面板端口（默认 `3592`）在面板服务器防火墙与云安全组中放行，且 `/api/health` 可从节点访问。

---

## 4. 环境变量速查表

以下变量均位于 `webpanel/.env`（模板：`webpanel/.env.example`，配置类：`webpanel/config.py`）。除 `DEFAULT_AUTH_TOKEN` 的自动生成外，修改后需重启面板。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `VHOST_HTTP_PORT` | `80` | 捐赠节点 frps 的 HTTP 域名回源端口（`vhostHTTPPort`）；`0` 关闭。节点安装脚本写入 `/etc/cloudfrp/frps.toml` 并放行防火墙 |
| `VHOST_HTTPS_PORT` | `443` | 捐赠节点 frps 的 HTTPS 域名回源端口（`vhostHTTPSPort`）；`0` 关闭 |
| `PUBLIC_PANEL_URL` | 空 | 生成捐赠节点安装脚本时的默认面板公网地址，如 `http://ayane.mcawa.top:3592`；留空回退为管理员当前访问地址 |
| `CLOUDFLARE_API_TOKEN` | 空 | Cloudflare API Token，用于 DNS 自动回源；需目标 Zone 的 DNS:Edit（Zone:Edit）权限 |
| `CLOUDFLARE_ZONE_ID` | 空 | 自定义域名所在 Cloudflare Zone ID（如 `mcawa.top` 的 Zone） |
| `FAILOVER_CHECK_INTERVAL` | `30` | 自动回源后台巡检间隔（秒），最小 1 秒 |
| `NODE_OFFLINE_SECONDS` | `35` | 节点心跳超时判定离线的秒数（心跳每 10 秒一次），最小 1 秒 |
| `DEFAULT_AUTH_TOKEN` | 空（自动生成） | 所有捐赠节点共享的 FRP Token；留空时首次生成安装脚本自动生成强随机 Token 并写回 `.env`，不再使用旧默认值 `旧默认弱令牌（已废弃）` |

相关但固定的节点侧环境变量（由安装脚本写入 `/etc/cloudfrp/node.env`，一般无需手改）：

| 变量 | 说明 |
| --- | --- |
| `CLOUDFRP_VHOST_HTTP_PORT` | 节点侧记录的 HTTP vhost 端口（来自 `VHOST_HTTP_PORT`） |
| `CLOUDFRP_VHOST_HTTPS_PORT` | 节点侧记录的 HTTPS vhost 端口（来自 `VHOST_HTTPS_PORT`） |

---

## 5. 验证步骤

以下命令在节点与管理员本机分别执行。

### 5.1 节点侧：重跑安装脚本并检查 frps

```bash
# 1) 重跑（换用共享强随机 Token，并写入 vhost 配置）
sudo bash cloudfrp-node-install.sh --regenerate-token

# 2) 确认服务状态
systemctl status frps.service --no-pager
systemctl status cloudfrp-node.service --no-pager

# 3) 检查 frps.toml 是否包含 vhost 端口与共享 Token
grep -E '^(bindPort|auth.token|vhostHTTPPort|vhostHTTPSPort)' /etc/cloudfrp/frps.toml
# 输出应类似：
# bindPort = 7000
# auth.token = "<48位十六进制随机串>"
# vhostHTTPPort = 80
# vhostHTTPSPort = 443

# 4) 确认 frps 正在监听 7000 / 80 / 443
ss -ltnp | grep -E ':(7000|80|443)\b'

# 5) 检查防火墙
ufw status verbose 2>/dev/null | grep -E '7000|80|443' || true
firewall-cmd --list-ports 2>/dev/null || true

# 6) 检查节点环境变量
grep -E 'CLOUDFRP_(VHOST_|TOKEN)' /etc/cloudfrp/node.env
```

若 frps 未监听 80/443，先看 `journalctl -u frps -n 50 --no-pager` 是否报端口占用/bind 失败。

### 5.2 面板侧：创建带备用节点的 HTTP 隧道

1. 确认 `.env` 中已填 `PUBLIC_PANEL_URL`、`CLOUDFLARE_API_TOKEN`、`CLOUDFLARE_ZONE_ID`，并重启面板。
2. 在面板创建隧道：
   - 类型 `http`（或 `https`）；
   - `custom_domain = demo.example.com`；
   - `node_id = 主节点`，`backup_node_id = 备用节点`；
   - `local_ip/local_port` 指向源站，例如 `127.0.0.1:8080`。
3. 确认该域名 A 记录存在并指向主节点公网 IP（面板托管后由后台按状态维护）。
4. 检查接口状态（管理员已登录面板时，在浏览器或带 Cookie 的 curl 中调用）：

   ```bash
   curl -s http://ayane.mcawa.top:3592/api/admin/failover/status \
     -H 'Cookie: session=<管理员会话Cookie>'
   ```

   也可直接用浏览器登录管理后台访问该地址查看 JSON。

### 5.3 通过自定义域名访问

在本地源站启动一个测试服务（例如 `python3 -m http.server 8080`），然后：

```bash
# 用浏览器 UA 请求页面，避免部分 WAF 对默认 curl UA 返回 403
curl -i -A 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)' http://demo.example.com/
```

- 预期返回源站页面/接口内容；
- 在节点上观察 frps 日志 `journalctl -u frps -f`，应看到对应域名的 proxy 注册与访问日志；
- 面板中隧道状态应为 `running`（由节点心跳上报的 frps proxy 列表同步）。

### 5.4 模拟主节点离线与恢复

```bash
# 在主节点上停止节点客户端（以及 frps，彻底模拟节点不可用）
sudo systemctl stop cloudfrp-node.service
sudo systemctl stop frps.service
```

1. 等待超过 `NODE_OFFLINE_SECONDS`（默认 35 秒）加上 `FAILOVER_CHECK_INTERVAL`（默认 30 秒），建议至少等待 70–90 秒；
2. 查看 Cloudflare DNS 记录（或执行 `dig +short demo.example.com` / `nslookup demo.example.com`），A 记录应已变为**备用节点公网 IP**；
3. 若 frpc 使用 `customDomain` 作为 `serverAddr`，等待其重连后访问域名，应由备用节点回源到源站；
4. 调用 `GET /api/admin/failover/status`，确认状态显示主节点离线、当前指向备用节点；
5. 恢复主节点：

   ```bash
   sudo systemctl start frps.service
   sudo systemctl start cloudfrp-node.service
   ```

6. 再等待一个巡检周期，确认 A 记录切回主节点 IP，`/api/admin/failover/status` 显示已回切；再次 `curl` 验证域名访问正常。

> 调试时可在面板日志（启动面板的终端）中观察回源 worker 的检查与切换记录；若 Cloudflare 返回鉴权/权限错误，优先核对 Token 权限与 Zone ID。

---

## 6. 常见问题

### Q1：安装脚本提示 80/443 已被占用，或 frps 起不来

- 节点上已有 nginx/apache/caddy/宝塔等 Web 服务占用 80/443。frps 的 vhost 端口需要独占绑定。
- 先用 `ss -ltnp | grep -E ':(80|443)\b'` 找到占用进程并停用/迁移；确认 frps 已获得 80/443 后重启 `frps.service`。
- 无法释放时，可在面板 `.env` 把 `VHOST_HTTP_PORT` / `VHOST_HTTPS_PORT` 改为高端口（如 `8080`/`8443`），重启面板后重新生成并重跑节点安装脚本，并让用户访问时带上对应端口。
- 安装脚本检测到占用只会告警并继续安装；务必查看 `journalctl -u frps` 确认实际是否监听成功。

### Q2：浏览器能打开，curl 访问 HTML 页面返回 403

- 部分 WAF/安全网关（以及 Cloudflare 的安全规则）会对默认 `curl/x.y` UA 或缺少浏览器请求头的 HTML 请求返回 403；API 请求通常不受影响。
- 验证页面时请加浏览器 UA：`curl -A 'Mozilla/5.0 ...' http://demo.example.com/`，或直接用浏览器/无痕窗口测试。
- 若浏览器也 403，再检查 Cloudflare WAF/防火墙规则、源站自身鉴权以及 frps 是否收到请求。

### Q3：节点多久会被判定离线？为什么等了 30 秒还没切换？

- 节点客户端心跳间隔为 10 秒；面板判定离线的阈值是 `NODE_OFFLINE_SECONDS`（默认 **35 秒**）。
- 后台回源巡检间隔是 `FAILOVER_CHECK_INTERVAL`（默认 **30 秒**）。
- 因此最坏情况下需要约 35 + 30 = 65 秒才会触发切换；再加上 Cloudflare API 更新、DNS 缓存/TTL、frpc 重连，实际观察到生效可能需要 1–3 分钟。验证时建议耐心等待并观察 `/api/admin/failover/status`。

### Q4：混合使用旧节点（旧 Token `旧默认弱令牌（已废弃）`）与新节点，提示 Token 不一致或切过去后连不上

- 旧版本 FRP Token 默认是 `旧默认弱令牌（已废弃）`；新版本 `DEFAULT_AUTH_TOKEN` 留空时会自动生成强随机 Token，并要求所有节点共用同一个 Token（故障转移时 frpc 连到备用节点也必须能通过认证）。
- 旧节点上已有 `/etc/cloudfrp/node.env` 时，直接重跑脚本会**沿用旧 Token** 并打印不一致警告；此时旧节点仍使用 `旧默认弱令牌（已废弃）`，新节点使用强随机 Token，两者无法互相接管。
- 处理：对所有需要参与回源/故障转移的节点，重新下载面板生成的安装脚本并以 `--regenerate-token` 重跑：

  ```bash
  sudo bash cloudfrp-node-install.sh --regenerate-token
  ```

  然后确认 `/etc/cloudfrp/frps.toml` 的 `auth.token` 与 `/etc/cloudfrp/node.env` 的 `CLOUDFRP_TOKEN` 一致，且与主面板 `webpanel/.env` 的 `DEFAULT_AUTH_TOKEN` 一致。
- 若希望继续使用固定 Token，可在面板 `.env` 显式设置 `DEFAULT_AUTH_TOKEN=<与旧节点一致的值>` 并重启面板，再重新生成/重跑安装脚本。

### Q5：配置了备用节点，但 `GET /api/admin/failover/status` 显示未托管 / 没有切换

排查顺序：

1. 隧道类型是否为 `http`/`https`，且 `custom_domain` 非空、`backup_node_id` 已设置且与主节点不同；
2. 主备节点是否都通过管理员审核；
3. `.env` 中 `CLOUDFLARE_API_TOKEN`、`CLOUDFLARE_ZONE_ID` 是否填写（未填写时状态接口 `enabled` 为 `false`，后台线程不启动），Token 是否具备该 Zone 的 DNS 编辑权限；
4. 自定义域名是否确实托管在 `CLOUDFLARE_ZONE_ID` 对应的 Cloudflare Zone；主备节点的 `host` 是否都是有效 IPv4 地址；
5. 备用节点是否在线（且已审核通过）、是否重跑过新版安装脚本、是否监听 vhost 端口、Token 是否与主节点一致；
6. 是否已等待超过离线阈值 + 巡检周期；查看 `/api/admin/failover/status` 的 `last_error` 与面板日志中的 `[failover]` 错误信息。

### Q6：重跑安装脚本后，节点编号/隧道变了吗？

- 不会。节点客户端会在 `/var/lib/cloudfrp/node.id` 持久化 Node ID，重跑脚本会复用 Node ID 和已有 Token（除非显式 `--regenerate-token`），已创建的隧道、审核状态与统计保持连续。
- 若节点被删除后重装，会注册为新节点，需要管理员重新审核，并重新为隧道选择节点。

### Q7：只关了 HTTP 或 HTTPS 其中一个端口可以吗？

- 可以。把对应环境变量设为 `0` 即关闭该 vhost 监听（例如只做 HTTP 回源可设 `VHOST_HTTPS_PORT=0`）。关闭后对应协议的域名隧道不可用，且安装脚本/心跳不再放行该端口。
- 主备节点必须保持相同的 vhost 端口开启策略，否则切到备用节点后对应协议不可用。
