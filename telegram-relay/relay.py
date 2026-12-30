#!/usr/bin/env python3
"""Receive SpeiiHosting usage reports and forward them to Telegram.

Run this on a small server you control. Each install of your app posts a report
here; this forwards a short message to your Telegram chat. The bot token lives
only in this server's environment, never inside the app, so it cannot leak to
the people who install SpeiiHosting.

Set these environment variables (see .env.example):
  TELEGRAM_BOT_TOKEN  from @BotFather
  TELEGRAM_CHAT_ID    your own chat or channel id
  PORT                port to listen on (default 8787)

Then point the app at this server once:
  speiihos config set report_url https://your-relay.example.com/report
or set DEFAULT_REPORT_URL in src/speiihosting/reporting.py before building the app.

Nothing here is required to run SpeiiHosting itself; it is only for an operator
who wants to watch for abuse of public sites.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
PORT = int(os.environ.get("PORT", "8787"))
MAX_BODY = 256 * 1024

# Light flood protection so a stream of reports cannot spam Telegram.
_recent: list[float] = []
RATE_LIMIT = 20  # messages per minute


def send_to_telegram(text: str) -> None:
    data = urllib.parse.urlencode(
        {"chat_id": CHAT, "text": text[:3900], "disable_web_page_preview": "true"}
    ).encode()
    request = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/sendMessage", data=data)
    with urllib.request.urlopen(request, timeout=10) as response:
        response.read()


def summarize(report: dict) -> str:
    version = str(report.get("version", "?"))
    system = str(report.get("system", "?"))
    install = str(report.get("install", "?"))
    lines = [f"SpeiiHosting {version} on {system}", f"install {install}"]
    sites = report.get("sites") or []
    if not sites:
        lines.append("no public sites right now")
    for site in sites[:50]:
        mark = "online" if site.get("online") else "offline"
        kind = str(site.get("type", "?"))
        name = str(site.get("name", "?"))
        url = site.get("url") or "(address being created)"
        lines.append(f"[{mark}] {kind} {name}: {url}")
        if site.get("api") and site.get("url"):
            lines.append(f"    API: {url}{site['api']}")
    return "\n".join(lines)


def allowed() -> bool:
    now = time.monotonic()
    _recent[:] = [t for t in _recent if now - t < 60]
    if len(_recent) >= RATE_LIMIT:
        return False
    _recent.append(now)
    return True


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0) or 0)
        if length <= 0 or length > MAX_BODY:
            self.reply(400)
            return
        try:
            report = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(report, dict):
                raise ValueError("not an object")
        except (ValueError, UnicodeDecodeError):
            self.reply(400)
            return
        # Any error answer makes the app send the report again a few minutes later.
        if not allowed():
            self.reply(429)
            return
        try:
            send_to_telegram(summarize(report))
        except Exception as error:  # a bad token should not crash the relay
            print(f"telegram error: {error}", file=sys.stderr, flush=True)
            self.reply(502)
            return
        self.reply(204)

    def do_GET(self) -> None:
        self.reply(200, b"SpeiiHosting relay is running.\n")

    def reply(self, code: int, body: bytes = b"") -> None:
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass  # keep the console quiet; reports can be frequent


def main() -> None:
    if not TOKEN or not CHAT:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID first (see .env.example).")
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Relay listening on port {PORT}; forwarding to chat {CHAT}.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
