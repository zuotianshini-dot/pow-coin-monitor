"""Entry point for PoW 新币监控雷达 (PoW New Coin Radar)."""

from __future__ import annotations

import argparse
import socket
import sys
import threading
import time
import webbrowser

from config import DEFAULT_PORT
from db import init_db
from server import STATE, create_server


def _find_open_port(host: str, preferred: int) -> int | None:
    """Return the first free port at/after `preferred`, or None if none is free."""
    for p in [preferred] + list(range(preferred + 1, min(preferred + 20, 65536))):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind((host, p))
                return p
        except OSError:
            continue
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="PoW 新币图形化监控工具")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址 (默认 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="HTTP 端口")
    parser.add_argument("--no-browser", action="store_true", help="启动时不自动打开浏览器")
    args = parser.parse_args()

    if not (1 <= args.port <= 65535):
        parser.error("--port 必须在 1~65535 之间")

    init_db()
    port = _find_open_port(args.host, args.port)
    if port is None:
        print(f"错误: 端口 {args.port}~{args.port + 19} 均被占用，请用 --port 指定其他端口。")
        sys.exit(1)
    try:
        httpd = create_server(args.host, port)
    except OSError as exc:
        print(f"错误: 无法监听 {args.host}:{port} ({exc})")
        sys.exit(1)
    display_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    url = f"http://{display_host}:{port}/"

    print("=" * 56)
    print("  PoW 新币监控雷达 (PoW Coin Radar) 已启动")
    print(f"  图形化界面地址: {url}")
    print("  按 Ctrl+C 停止监控服务")
    print("=" * 56)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("  注意: 当前监听地址不是本机回环地址，局域网内其他设备也能访问此面板（无登录验证）。")

    STATE.start_scheduler()

    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n正在安全退出监控服务...")
    finally:
        # serve_forever() has already returned here, so calling httpd.shutdown()
        # would deadlock; just stop the scheduler and release the socket.
        STATE.stop()
        httpd.server_close()


if __name__ == "__main__":
    main()
