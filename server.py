"""Local HTTP API and static web dashboard server with background polling."""

from __future__ import annotations

import csv
import io
import ipaddress
import json
import mimetypes
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from collectors import run_all_collectors
from config import WEB_DIR
from db import (
    acknowledge_alerts,
    clear_alerts,
    get_dashboard_data,
    get_settings,
    update_settings,
)


class MonitorState:
    """Thread-safe coordinator for scheduled and manual data refreshes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.is_refreshing = False
        self.last_refresh_at = 0
        self.next_refresh_at = 0
        self.last_result: dict[str, Any] = {}
        self._stop_event = threading.Event()

    def trigger_refresh(self, wait: bool = True) -> dict[str, Any]:
        with self._lock:
            if self.is_refreshing:
                return {"status": "already_running"}
            self.is_refreshing = True

        def _job() -> dict[str, Any]:
            status = "ok"
            res: dict[str, Any] = {}
            try:
                try:
                    res = run_all_collectors()
                    self.last_result = res
                except Exception as exc:  # never let one bad cycle kill the scheduler
                    status = "error"
                    res = {"error": str(exc)}
                self.last_refresh_at = int(time.time())
                interval = _safe_interval(get_settings())
                if interval > 0:
                    self.next_refresh_at = self.last_refresh_at + interval
                else:
                    self.next_refresh_at = 0
                return {"status": status, "result": res}
            finally:
                with self._lock:
                    self.is_refreshing = False

        if wait:
            return _job()
        threading.Thread(target=_job, daemon=True).start()
        return {"status": "started"}

    def start_scheduler(self) -> None:
        def _loop() -> None:
            # Initial fetch right on startup
            self.trigger_refresh(wait=True)
            while not self._stop_event.wait(2.0):
                try:
                    interval = _safe_interval(get_settings())
                except Exception:
                    interval = 120
                if interval <= 0:
                    self.next_refresh_at = 0
                    continue
                now = int(time.time())
                if self.next_refresh_at == 0:
                    self.next_refresh_at = now + interval
                elif now >= self.next_refresh_at and not self.is_refreshing:
                    self.trigger_refresh(wait=True)

        threading.Thread(target=_loop, name="PowScheduler", daemon=True).start()

    def stop(self) -> None:
        self._stop_event.set()


STATE = MonitorState()

MAX_BODY_BYTES = 64 * 1024
_LOOPBACK_NAMES = {"localhost"}


def _safe_interval(settings: dict[str, str], default: int = 120) -> int:
    try:
        return int(float(settings.get("refresh_interval_sec", default) or default))
    except (TypeError, ValueError):
        return default


def _csv_safe(value: Any) -> Any:
    """Neutralise spreadsheet formula injection in exported text cells."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _hostname_of(value: str) -> str:
    """Extract the hostname from a Host header or Origin URL."""
    value = (value or "").strip()
    if "://" in value:
        value = urlparse(value).netloc
    if value.startswith("["):  # IPv6 literal [::1]:port
        return value[1:].split("]", 1)[0].lower()
    return value.rsplit(":", 1)[0].lower() if value.count(":") == 1 else value.lower()


def _is_loopback_name(name: str) -> bool:
    if name in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "PowCoinRadar/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress noisy per-request console logs
        return

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            return {}
        if length <= 0:
            return {}
        if length > MAX_BODY_BYTES:
            raise ValueError("request body too large")
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}

    def _serve_static(self, rel_path: str) -> None:
        clean = unquote(rel_path).lstrip("/") or "index.html"
        web_root = WEB_DIR.resolve()
        try:
            target = (web_root / clean).resolve()
        except (OSError, ValueError):
            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
            return
        if not target.is_relative_to(web_root) or not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
            return
        mime, _ = mimetypes.guess_type(str(target))
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _request_allowed(self, check_origin: bool) -> bool:
        """Block DNS-rebinding (foreign Host header) and cross-site POST requests.

        Only enforced when the server is bound to a loopback address, so LAN
        deployments via --host 0.0.0.0 keep working as before.
        """
        bound = str(self.server.server_address[0])
        if not _is_loopback_name(bound):
            return True
        if not _is_loopback_name(_hostname_of(self.headers.get("Host", ""))):
            return False
        if check_origin:
            origin = self.headers.get("Origin")
            if origin and origin != "null" and not _is_loopback_name(_hostname_of(origin)):
                return False
            if origin == "null":
                return False
        return True

    def do_GET(self) -> None:
        if not self._request_allowed(check_origin=False):
            self.send_error(HTTPStatus.FORBIDDEN, "Forbidden host")
            return
        try:
            self._do_GET()
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def _do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/dashboard":
            data = get_dashboard_data()
            data["poll"] = {
                "is_refreshing": STATE.is_refreshing,
                "last_refresh_at": STATE.last_refresh_at,
                "next_refresh_at": STATE.next_refresh_at,
            }
            self._send_json(data)
            return

        if path == "/api/export.csv":
            data = get_dashboard_data()
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(
                [
                    "来源",
                    "币种代码",
                    "名称",
                    "算法",
                    "硬件类型",
                    "区块高度",
                    "矿工数",
                    "池算力",
                    "全网算力",
                    "难度",
                    "区块奖励",
                    "24h出块",
                    "新发现",
                    "早期头矿",
                    "链接",
                ]
            )
            for c in data["pool_coins"]:
                links = c.get("links") or {}
                main_link = links.get("pool") or links.get("site") or links.get("bitcointalk") or ""
                writer.writerow(
                    [_csv_safe(v) for v in [
                        c["source"],
                        c["symbol"],
                        c["name"],
                        c["algo"],
                        c["hw_type"],
                        c["height"] or "",
                        c["workers"] if c["workers"] is not None else "",
                        c["hashrate"] if c["hashrate"] is not None else "",
                        c["network_hashrate"] if c["network_hashrate"] is not None else "",
                        c["difficulty"] if c["difficulty"] is not None else "",
                        c["reward"] if c["reward"] is not None else "",
                        c["blocks_24h"] if c["blocks_24h"] is not None else "",
                        "是" if c["is_new"] else "否",
                        "是" if c["is_early"] else "否",
                        main_link,
                    ]]
                )
            csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="pow_coins.csv"')
            self.send_header("Content-Length", str(len(csv_bytes)))
            self.end_headers()
            self.wfile.write(csv_bytes)
            return

        if path == "/" or path == "/index.html":
            self._serve_static("index.html")
            return

        self._serve_static(path)

    def do_POST(self) -> None:
        if not self._request_allowed(check_origin=True):
            self.send_error(HTTPStatus.FORBIDDEN, "Forbidden host or origin")
            return
        try:
            self._do_POST()
        except (BrokenPipeError, ConnectionResetError):
            return
        except ValueError as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def _do_POST(self) -> None:
        path = urlparse(self.path).path

        if path == "/api/refresh":
            res = STATE.trigger_refresh(wait=True)
            data = get_dashboard_data()
            data["poll"] = {
                "is_refreshing": STATE.is_refreshing,
                "last_refresh_at": STATE.last_refresh_at,
                "next_refresh_at": STATE.next_refresh_at,
            }
            data["refresh_status"] = res.get("status")
            self._send_json(data)
            return

        if path == "/api/settings":
            body = self._read_json_body()
            updated = update_settings(body)
            interval = _safe_interval(updated)
            if interval > 0 and STATE.last_refresh_at:
                STATE.next_refresh_at = STATE.last_refresh_at + interval
            elif interval <= 0:
                STATE.next_refresh_at = 0
            self._send_json({"ok": True, "settings": updated})
            return

        if path == "/api/alerts/ack":
            acknowledge_alerts()
            self._send_json({"ok": True})
            return

        if path == "/api/alerts/clear":
            clear_alerts()
            self._send_json({"ok": True})
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Unknown API endpoint")


def create_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), DashboardHandler)
