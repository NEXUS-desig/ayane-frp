# 面板加密与防护部署（HTTPS + Nginx）

> **更新（2026-12-26）**：生产环境已按需求关闭面板 HTTPS，`3592` 端口改为纯 HTTP 反向代理（见 `deploy/nginx/ayane-frp.conf`）。
> 本文档仅作为可选的 HTTPS 部署方案保留；另外 `app/security.py` 的同源校验已改为只比对 Host（忽略 scheme），避免反代 HTTPS/HTTP 切换时误报「请求来源不合法」。

面板自身只讲 HTTP。生产环境建议在前面加一层 Nginx 做 **TLS 终止 + 安全头 + 限速**，
面板（waitress）收缩到 `127.0.0.1:3593`，公网只暴露 `https://<域名>:3592`。

> 需要：一个解析到本机的域名；Cloudflare 托管 DNS（本项目的故障转移/DDNS 也依赖它）。
> 证书用 **DNS-01** 签发，因此 **80/443 不需要对外开放**。

---

## 1. 安装组件

```bash
sudo apt-get update
sudo apt-get install -y nginx certbot python3-certbot-dns-cloudflare
```

## 2. 签发证书（DNS-01）

在面板 `.env` 里已有具备 `Zone:Read + DNS:Edit` 的 `CLOUDFLARE_API_TOKEN`，
复用它给 certbot 建一份凭据文件即可（不写入仓库）：

```bash
sudo sh -c '
set -eu
. /path/to/webpanel/.env
umask 077
printf "dns_cloudflare_api_token = %s\n" "$CLOUDFLARE_API_TOKEN" \
  > /etc/letsencrypt/cloudflare.ini
chmod 600 /etc/letsencrypt/cloudflare.ini
'

sudo certbot certonly --dns-cloudflare \
  --dns-cloudflare-credentials /etc/letsencrypt/cloudflare.ini \
  -d <域名> --agree-tos --register-unsafely-without-email --non-interactive
```

签发后证书在 `/etc/letsencrypt/live/<域名>/`；`certbot.timer` 会每天检查、
到期前自动续期（续期同样走 DNS-01，无需停服务）。

## 3. Nginx 配置

```bash
sudo cp deploy/nginx/ayane-frp.conf /etc/nginx/sites-available/ayane-frp.conf
sudo sed -i 's/<domain>/<域名>/g' /etc/nginx/sites-available/ayane-frp.conf
sudo ln -sf /etc/nginx/sites-available/ayane-frp.conf /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
```

模板里已经包含：

- TLS 1.2/1.3、现代套件、会话缓存、OCSP stapling、`server_tokens off`
- 若同机还有其它站点，80/443 等入口跳转请放在单独的入口配置里，不要和本文件重复监听
- HSTS / nosniff / SAMEORIGIN / no-referrer 四个安全头（应用自身还发 CSP）
- `POST /login` 每 IP 限速（应用内还有账号维度失败锁定）
- 真实客户端 IP / Host / Proto 透传（`X-Forwarded-*`）

## 4. 面板收缩到本机端口

编辑 systemd 服务（`cloudfrp-panel.service`）：

```ini
# 修改前
ExecStart=/srv/webpanel/.venv/bin/python -m waitress --listen=0.0.0.0:3592 --threads=8 \
  --trusted-proxy=127.0.0.1 --trusted-proxy-headers=x-forwarded-proto server:app
# 修改后
ExecStart=/srv/webpanel/.venv/bin/python -m waitress --listen=127.0.0.1:3593 --threads=8 \
  --trusted-proxy=127.0.0.1 --trusted-proxy-headers=x-forwarded-proto server:app
```

```bash
sudo systemctl daemon-reload
sudo systemctl restart cloudfrp-panel
```

面板代码里的 `ProxyFix(x_for=1, x_proto=1, x_host=1)` 会从 Nginx 注入的
`X-Forwarded-For / Proto / Host` 还原真实客户端 IP、协议与端口——限流、登录锁定、
同源校验都依赖这些值，**务必只让 Nginx 能访问 3593**。

## 5. 配置面板公网地址

```bash
# webpanel/.env
PUBLIC_PANEL_URL=https://<域名>:3592
```

这个值会写进节点安装命令/脚本里；改完重启面板。登录会话在 HTTPS 下会自动
带 `Secure` Cookie（`ProxyAwareSessionInterface` 按 `request.is_secure` 判断）。

## 6. 验证

```bash
curl -sI https://<域名>:3592/ | head          # 200 + HSTS 等头
curl -s https://<域名>:3592/api/health        # {"status":"ok",...}
curl -sI https://<域名>:3592/ | grep -i strict-transport-security
openssl s_client -connect <域名>:3592 -servername <域名> </dev/null 2>/dev/null | openssl x509 -noout -issuer -dates
ss -ltn | grep 359                     # 只有 nginx 监听 0.0.0.0:3592；3593 仅 127.0.0.1
```

浏览器打开 `https://<域名>:3592/`：地址栏锁标正常、登录后 Cookie 含 `Secure`，
HTTP 版本的旧地址将不再可用（同一端口无法同时提供 HTTP/HTTPS）。

## 7. 维护

- 续期检查：`sudo certbot renew --dry-run`
- 续期失败排查：`journalctl -u certbot -n 50`、`/var/log/letsencrypt/letsencrypt.log`
- 若更换域名：重新签发证书、改 Nginx `server_name` 与路径、更新 `PUBLIC_PANEL_URL`
- 面板仍保留自身的 WAF（扫描器 UA 封禁、路径过滤、蜜罐、限流、登录锁定、CSRF
  同源校验），Nginx 只是额外的第一层
