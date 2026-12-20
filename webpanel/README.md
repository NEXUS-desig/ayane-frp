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
