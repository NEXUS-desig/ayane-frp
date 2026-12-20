# 绫音FRP Web 面板（webpanel）

完整部署、安全策略与排错见根目录 [绫音FRP-使用与运维文档.md](../绫音FRP-使用与运维文档.md)，
日常使用见 [使用说明.md](使用说明.md)。环境变量模板见 [.env.example](.env.example)。

## 新增能力：HTTP/HTTPS 域名回源与离线自动回源

- **节点 vhost 端口**：捐赠节点安装脚本会在托管的 `frps.toml` 中写入
  `vhostHTTPPort` / `vhostHTTPSPort`，并在 ufw / firewalld / Windows 防火墙放行对应 TCP 端口。
  默认 `80/443`，通过 `.env` 的 `VHOST_HTTP_PORT` / `VHOST_HTTPS_PORT` 修改，设为 `0` 关闭。
  域名隧道要求自定义域名的 DNS A 记录指向节点公网 IP；已有节点需重新执行安装脚本以更新配置与防火墙。
- **共享 FRP Token**：`DEFAULT_AUTH_TOKEN` 留空时，首次生成安装脚本会在进程锁 + 文件锁保护下
  生成 `secrets.token_hex(24)` 并原子写回 `webpanel/.env`（不存在则创建，权限 0600），同时更新内存
  中的 `config.DEFAULT_AUTH_TOKEN`，之后所有捐赠节点脚本共享同一个 Token（主备节点切换的前提）。
  若 `.env` 确实不可写，会打印醒目警告并仅保留进程内存 Token（面板重启后会重新生成，需修复权限或
  手动配置 `DEFAULT_AUTH_TOKEN`，已有节点需重新执行安装脚本）。
  已有节点重新执行安装脚本时默认沿用旧 Token；如需统一为面板共享 Token，请加 `--regenerate-token`。
- **面板公网地址**：`.env` 设置 `PUBLIC_PANEL_URL`（如 `http://ayane.mcawa.top:3592`）后，
  后台「捐赠节点 → 一键安装」默认填入该地址，避免通过内网 IP 打开面板时生成节点无法访问的地址。
- **备用节点 / Cloudflare DNS 自动回源**：创建或编辑 HTTP/HTTPS + 自定义域名隧道时可选备用节点。
  面板后台线程按 `FAILOVER_CHECK_INTERVAL`（默认 30 秒）检查主节点心跳（超过
  `NODE_OFFLINE_SECONDS` 默认 35 秒判离线）：主节点离线且备用节点在线时，自动把域名 A 记录切到备用节点；
  主节点恢复后自动切回。需要 `.env` 配置 `CLOUDFLARE_API_TOKEN`（该 Zone 的 DNS:Edit 权限）与
  `CLOUDFLARE_ZONE_ID`，并确保主备节点使用同一 FRP Token、都已放行 vhost 端口。
  A 记录仅支持 IPv4：节点 `host` 为 IPv6/主机名时会跳过并在状态接口给出清晰 `last_error`。
  主节点在线时即使备用节点被删除/引用悬空也会照常把 DNS 回切主节点；删除节点会解除其他隧道的
  备用引用并尽力立即回切主节点 DNS；撤销/驳回节点审核会立即停用引用它的隧道，配置/安装脚本入口
  会重新校验主备节点审核状态并拒绝下发。隧道 frpc 配置的 `serverAddr` 会自动改为自定义域名，
  DNS 切换同时迁移控制连接与 HTTP 入口。
  管理员可通过 `GET /api/admin/failover/status` 查看当前回源状态、在线状态与最近一次 `last_error`。

## 新增能力：节点元数据 / 延迟探测 / 安装票据 / 代理协议 / 证书管理

- **节点扩展字段**：`nodes` 表新增 `region`（区域）、`bandwidth_mbps`（带宽 Mbit/s，0-100000）、
  `admin_port`（管理端口，0-65535）、`allowed_ports`（允许的远程端口范围，复用既有格式如
  `10000-20000,30000`）、`expires_at`（到期日 `YYYY-MM-DD`，按北京时间自然日，到期日当天仍可用，
  次日起视为过期/离线且不可用于新建隧道与回源）、`is_overseas`（0/1）、`latency_ms`（实测延迟，
  毫秒，`-1` 表示不可达）与 `latency_checked_at`。节点注册接口 `/api/nodes/register` 与管理员
  编辑接口 `PUT /api/nodes/<id>/meta` 均支持这些字段（`/meta` 为部分更新），节点列表接口统一返回。
- **允许端口强制**：节点设置 `allowed_ports` 后，创建/更新隧道时远程端口必须落在范围内，
  否则返回「端口不在该节点允许范围内」；HTTP/HTTPS 未填写远程端口时不受限。
- **延迟后台探测**：后台线程每 `NODE_LATENCY_INTERVAL` 秒（默认 60）并发 TCP 连接各节点
  `host:port`（超时 `LATENCY_TIMEOUT` 秒，默认 3），把 RTT 或 `-1.0` 写回节点记录。
- **安装票据**：管理员 `POST /api/admin/donation-ticket`（需 `X-Requested-With` 头）携带安装参数
  `{panel,name,host,port,speed,ipv6,region,bandwidth_mbps,admin_port,allowed_ports,expires_at,is_overseas}`
  生成限时票据（有效期 `NODE_INSTALL_TICKET_TTL` 秒，默认 1800），返回 `url` / `ps1_url`。持有效票据
  可在无登录状态下下载 `/api/nodes/donate-install.sh?ticket=...` 或 `.ps1?ticket=...`（有效期内可重复
  下载并刷新 `used_at`）；无票据时仍按原逻辑校验管理员会话；无效/过期票据返回 403。
- **proxy_protocol**：隧道新增 `proxy_protocol`（`''` / `v1` / `v2`，`none` 归一化为 `''`），
  适用于 tcp/udp/https，HTTP 类型会被拒绝；frpc 配置生成 TOML
  `transport.proxyProtocolVersion = "v2"`（位于 `transport.useEncryption` 之后）与 INI
  `proxy_protocol_version = v2`。
- **证书管理 API**（管理员，写操作需 `X-Requested-With`）：`GET/POST /api/admin/certs`、
  `PUT/DELETE /api/admin/certs/<id>`、`GET /api/admin/certs/<id>/download?part=cert|key`。
  PEM 文本校验 `-----BEGIN CERTIFICATE-----` / `PRIVATE KEY` 标记且单文件不超过 128KB；文件保存在
  `CERTS_DIR`（默认 `webpanel/data/certs`，目录 0700 / 文件 0600），删除记录时同步清理文件。
