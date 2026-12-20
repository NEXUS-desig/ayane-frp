"""绫音FRP Web Panel — 进程入口。

只负责：加载 .env → 创建应用 → 启动。
应用装配见 app/factory.py，页面路由见 app/pages.py，JSON API 见 app/api/。

Run:  python server.py
Port: 3592（可用 PANEL_PORT 覆盖）
"""
import os

from dotenv import load_dotenv

_HERE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(_HERE, ".env"))

from app.factory import create_app  # noqa: E402  (必须在 load_dotenv 之后)

app = create_app()

from config import config  # noqa: E402

PANEL_HOST = config.PANEL_HOST
PANEL_PORT = config.PANEL_PORT


def main():
    print("=" * 50)
    print("绫音FRP Web Panel")
    print("=" * 50)
    print(f"URL   : http://localhost:{PANEL_PORT}")
    print("=" * 50)
    app.run(host=PANEL_HOST, port=PANEL_PORT, debug=False)


if __name__ == "__main__":
    main()
