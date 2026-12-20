# 绫音FRP 捐赠节点客户端

把自己的一台公网服务器接入 绫音FRP，作为 FRP 节点供面板上的用户创建隧道时选择。
节点只做流量转发，不保存任何用户数据。

## 一、准备条件

| 项目 | 要求 |
|---|---|
| 服务器 | 有公网 IP（或域名解析到本机），1 核 1G 起 |
| 端口 | 对 frpc 开放 `7000`（或你自定义的 `--port`） |
| frps | 本机已启动 frps，配置与面板一致（`bindPort`、`auth.token`） |
| Python | 3.8+（Debian/Ubuntu 自带 `python3`） |

## 二、快速开始

把整个 `cloudfrp节点捐赠` 目录上传到服务器，进入目录：

### Linux / Debian / Ubuntu

```bash
./start-node.sh --host 203.0.113.10 --panel http://面板地址:3592
```

- 首次运行会自动安装 `python3-requests`、`python3-psutil`
- 后台运行：`./start-node.sh --background --host ... --panel ...`（日志 `node.log`，PID 在 `node.pid`）
- 自定义：`--port 7000`（frps 端口）、`--name "hz01"`（节点名，缺省自动命名）、`--interval 30`（心跳秒数）

### Windows（如果节点是 Windows 服务器）

```bat
start-node.bat --host 你的公网IP --panel http://面板地址:3592 --port 7000 --name hz01
```

### 手动运行（不用脚本）

```bash
sudo apt install -y python3-requests python3-psutil   # 仅 Debian/Ubuntu 需要
python3 node_client.py --host 203.0.113.10 --panel http://面板地址:3592 --port 7000
```

## 三、参数说明

| 参数 | 必填 | 说明 |
|---|---|---|
| `--host` | ✅ | 节点对外的公网 IP 或域名（`frps` 上用户连的地址） |
| `--panel` | ✅ | 面板地址，**必须是这台服务器能访问到的地址**；`127.0.0.1` 仅当面板与节点同机时可用 |
| `--port` | | frps 监听端口，默认 `7000` |
| `--name` | | 节点名称，缺省按地区/运营商自动命名 |
| `--interval` | | 心跳间隔（秒），默认 `30` |
| `--token` | | FRP 认证令牌，缺省自动生成（需与 frps 一致） |

## 四、确认成功

1. 终端出现 `login to server success`、`节点注册成功` 等日志
2. 面板「节点管理」里能看到该节点，状态为「在线」
3. 管理员后台「捐赠节点」页可见并审核（普通用户端不再显示捐赠入口）

日志异常参考面板 `/docs` 第八章排错表；常见原因：`--panel` 不可达、7000 端口未放行、frps 未运行、Token 不一致。

## 五、开机自启（Linux systemd）

```bash
sudo tee /etc/systemd/system/cloudfrp-node.service <<'EOF'
[Unit]
Description=绫音FRP donated node client
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=/opt/cloudfrp节点捐赠
ExecStart=/usr/bin/python3 /opt/cloudfrp节点捐赠/node_client.py --host 203.0.113.10 --panel http://面板地址:3592 --port 7000
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now cloudfrp-node
journalctl -u cloudfrp-node -f
```

## 六、退出捐赠

停止 node_client（前台 `Ctrl+C`；后台 `kill $(cat node.pid)`；systemd `systemctl disable --now cloudfrp-node`），
并在防火墙关闭 7000 端口即可。面板上的离线节点可让管理员删除。

## 七、目录内容

| 文件 | 说明 |
|---|---|
| `node_client.py` | 节点客户端（注册 / 心跳 / frps 健康探针） |
| `start-node.sh` / `start-node.bat` | 一键启动（自动装依赖，可后台） |
| `frps` / `frps.exe` + `frps*.ini` | FRP 服务端程序与示例配置 |
| `frpc*` | FRP 客户端程序与示例配置（本节点不需要，保留备用） |
| `LICENSE` | 许可 |
