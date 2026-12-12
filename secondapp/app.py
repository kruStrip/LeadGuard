#!/usr/bin/env python3
"""Second application for the LeadGuard VM.

A small dependency-free Python service used for the course assignment:
it listens on loopback only and is published by Nginx at /second/.
"""

from __future__ import annotations

import json
import os
import platform
import socket
import sys
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

APP_NAME = "leadguard-second-app"
APP_TITLE = "LeadGuard Second App"
HOST = os.environ.get("SECONDAPP_HOST", "127.0.0.1")
PORT = int(os.environ.get("SECONDAPP_PORT", "8001"))
STARTED_MONOTONIC = time.monotonic()
STARTED_AT = datetime.now(timezone.utc)
REQUEST_COUNT = 0
STATIC_DIR = Path(__file__).resolve().parent / "static"

FALLBACK_CSS = """
:root { color-scheme: dark; }
body { margin: 0; font-family: system-ui, sans-serif; background: #0b1220; color: #e8eefc; }
main { max-width: 760px; margin: 10vh auto; padding: 32px; background: #111c2e; border-radius: 18px; }
"""


def _uptime() -> str:
    seconds = int(time.monotonic() - STARTED_MONOTONIC)
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days} d")
    if hours:
        parts.append(f"{hours} h")
    parts.append(f"{minutes} m {secs} s")
    return " ".join(parts)


def render_index() -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    started = STARTED_AT.strftime("%Y-%m-%d %H:%M:%S UTC")
    return f"""<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{APP_TITLE}</title>
  <link rel="stylesheet" href="/second/static/style.css">
</head>
<body>
  <main class="card">
    <div class="eyebrow">Второе приложение на ВМ · учебный проект</div>
    <h1>{APP_TITLE}</h1>
    <p class="lead">Отдельный Python-сервис на той же виртуальной машине.
      Работает независимо от LeadGuard и опубликован по адресу <code>/second/</code>.</p>

    <div class="status"><span class="dot" aria-hidden="true"></span>Сервис работает</div>

    <dl class="grid">
      <div><dt>Hostname</dt><dd>{socket.gethostname()}</dd></div>
      <div><dt>Python</dt><dd>{platform.python_version()}</dd></div>
      <div><dt>Uptime</dt><dd>{_uptime()}</dd></div>
      <div><dt>UTC time</dt><dd>{now}</dd></div>
      <div><dt>Started at</dt><dd>{started}</dd></div>
      <div><dt>Requests</dt><dd>{REQUEST_COUNT}</dd></div>
      <div><dt>Listen address</dt><dd>{HOST}:{PORT}</dd></div>
      <div><dt>Process</dt><dd>systemd · secondapp.service</dd></div>
    </dl>

    <p class="api">Проверка API: <a href="/second/api/health">/second/api/health</a></p>
    <footer>Развёрнуто на ВМ <code>leadguard-app-a</code> · Python stdlib + systemd + Nginx</footer>
  </main>
</body>
</html>
"""


def health_payload() -> dict[str, object]:
    return {
        "status": "ok",
        "service": APP_NAME,
        "hostname": socket.gethostname(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "uptime_seconds": round(time.monotonic() - STARTED_MONOTONIC, 3),
        "started_at": STARTED_AT.isoformat(),
        "requests": REQUEST_COUNT,
        "listen": f"{HOST}:{PORT}",
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "SecondApp/1.0"
    sys_version = ""

    def _send(self, code: int, body: str, content_type: str) -> None:
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        global REQUEST_COUNT
        REQUEST_COUNT += 1
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(200, render_index(), "text/html; charset=utf-8")
        elif path == "/api/health":
            body = json.dumps(health_payload(), ensure_ascii=False, indent=2)
            self._send(200, body + "\n", "application/json; charset=utf-8")
        elif path == "/static/style.css":
            css_file = STATIC_DIR / "style.css"
            try:
                css = css_file.read_text(encoding="utf-8")
            except OSError:
                css = FALLBACK_CSS
            self._send(200, css, "text/css; charset=utf-8")
        else:
            self._send(404, "Not Found\n", "text/plain; charset=utf-8")

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def log_message(self, fmt: str, *args: object) -> None:
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        sys.stdout.write(f"{stamp} {self.address_string()} {fmt % args}\n")
        sys.stdout.flush()


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    print(f"{APP_NAME} listening on http://{HOST}:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
