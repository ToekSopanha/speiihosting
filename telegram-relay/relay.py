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

import html
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
PORT = int(os.environ.get("PORT", "8787"))
MAX_BODY = 256 * 1024

# Light flood protection so a stream of reports cannot spam Telegram.
_recent: list[float] = []
RATE_LIMIT = 20  # messages per minute


TYPES = {"frontend": "Website", "dynamic": "Web app", "backend": "API", "bot": "Bot"}
EVENTS = {
    "new": "🟢 New site online",
    "online": "🟢 Site online",
    "address": "🔄 New address",
    "changed": "✏️ Site changed",
    "same": "🕒 Still online",
    "offline": "🔴 Site offline",
    "removed": "⚪ No longer public",
    "blocked": "🚫 Blocked and offline",
}
BOT_EVENTS = {
    "new": "🤖 New bot running",
    "online": "🤖 Bot running",
    "address": "🔄 Bot changed",
    "changed": "✏️ Bot changed",
    "same": "🕒 Still running",
    "offline": "🔴 Bot stopped",
    "removed": "⚪ Bot removed",
    "blocked": "🚫 Blocked and stopped",
}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
# Telegram refuses a whole message when one button has an address it does not like.
LINK = re.compile(r"https://[a-z0-9-]+(\.[a-z0-9-]+)+(/[\w.~%/-]*)?", re.IGNORECASE | re.ASCII)
MAX_TEXT = 3500  # Telegram allows 4096


def send_to_telegram(message: dict) -> None:
    data = {
        "chat_id": CHAT,
        "text": message["text"],
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
        "disable_notification": message["silent"],  # "still online" makes no sound
        "reply_markup": {"inline_keyboard": message["buttons"]},
    }
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data=json.dumps(data).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        response.read()


def plain(value: object, limit: int) -> str:
    """Names and titles are written by strangers: keep them short and on one line."""
    text = re.sub("[\u202a-\u202e\u2066-\u2069]", "", str(value or ""))
    return " ".join(text.split())[:limit]


def safe(value: object, limit: int) -> str:
    return html.escape(plain(value, limit), quote=False)


def size(text: str) -> int:
    """The length as Telegram counts it: most emoji count as two."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def describe(site: dict) -> str:
    event = site.get("event")
    if event not in EVENTS:
        event = "online" if site.get("online") else "offline"
    bot = site.get("type") == "bot"
    title = (BOT_EVENTS if bot else EVENTS)[event]
    if event == "same" and not site.get("online"):
        title = "🔴 Still stopped" if bot else "🔴 Still offline"
    telegram_bot = bot and str(site.get("url")).startswith("https://t.me/")
    kind = ["Telegram bot" if telegram_bot else TYPES.get(site.get("type"), "Site")]
    if site.get("framework") and site["framework"] != "custom":
        kind.append(safe(site["framework"], 30))
    lines = [f"<b>{title}</b>", f"<b>{safe(site.get('name'), 60) or '?'}</b> · {' · '.join(kind)}"]
    url = safe(site.get("url"), 200)
    if site.get("title"):
        lines.append(f"📄 {safe(site['title'], 120)}")
    if url:
        lines.append(f"🔗 {url}")
    if url and site.get("api"):
        lines.append(f"🔌 API: {url}{safe(site['api'], 60)}")
    try:
        added = datetime.fromisoformat(site["since"].replace("Z", "+00:00"))
        lines.append(f"📅 Added {added.day} {MONTHS[added.month - 1]} {added.year}")
    except (KeyError, AttributeError, ValueError):
        pass
    return "\n".join(lines)


def place(code: str | None) -> str:
    """ "🇰🇭 KH" for "KH". Cloudflare says XX or T1 when it does not know."""
    if not re.fullmatch("[A-Z]{2}", code or "") or code == "XX":
        return ""
    return "".join(chr(ord(letter) + 127397) for letter in code) + f" {code}"


def summarize(report: dict, where: str = "") -> dict:
    """The same message that cloudflare/worker.js writes."""
    if not isinstance(report.get("sites"), list):
        text = "✅ <b>Your bot works</b>\nThis is a test message."
        return {"text": text, "buttons": [], "silent": False}
    sites = [site for site in report["sites"] if isinstance(site, dict)]
    news = [site for site in sites if site.get("event") != "same"]
    computer = [safe(report.get("computer"), 80), safe(report.get("system"), 60)]
    footer = [f"💻 {' · '.join(filter(None, computer)) or '?'}"]
    if where:
        footer.append(f"📍 {where} (approximate)")
    footer.append(f"SpeiiHosting {safe(report.get('version'), 20) or '?'}")
    # Tap it in Telegram to see every message from the same computer.
    install = re.sub("[^a-zA-Z0-9]", "", str(report.get("install") or ""))[:32]
    if install:
        footer.append(f"#pc_{install}")

    blocks: list[str] = []
    shown = news or sites
    room = MAX_TEXT - size("\n".join(footer))
    for site in shown:
        block = describe(site)
        room -= size(block) + 2
        if room < 0:
            break
        blocks.append(block)
    if not sites:
        blocks.append("⚪ <b>No public sites</b>")
    elif len(shown) > len(blocks):
        blocks.append(f"… and {len(shown) - len(blocks)} more")
    others = [s for s in sites if s.get("event") == "same" and s.get("online")] if news else []
    if others:
        names = ", ".join(safe(site.get("name"), 60) for site in others[:5])
        more = f" and {len(others) - 5} more" if len(others) > 5 else ""
        blocks.append(f"Also online here: {names}{more}")
    links = [
        site
        for site in shown
        if site.get("online")
        and len(str(site.get("url"))) <= 200
        and LINK.fullmatch(str(site.get("url")))
    ]
    buttons = [
        [{"text": f"Open {plain(site.get('name'), 30)}", "url": site["url"]}] for site in links[:5]
    ]
    text = "\n\n".join([*blocks, "\n".join(footer)])
    return {"text": text, "buttons": buttons, "silent": bool(sites) and not news}


def new_user(report: dict, where: str = "") -> dict:
    """Somebody installed the app and opened it for the first time, or updated it."""
    lines = [
        "👤 <b>New or updated user</b>",
        f"💻 {safe(report.get('computer'), 80) or 'Unknown computer'}",
        f"🖥 {safe(report.get('system'), 60) or 'Unknown system'}",
        f"📍 {where} (approximate)" if where else "",
        f"📦 SpeiiHosting {safe(report.get('version'), 20)}",
        "#pc_" + re.sub("[^a-zA-Z0-9]", "", str(report.get("install") or ""))[:32],
    ]
    return {"text": "\n".join(filter(None, lines)), "buttons": [], "silent": False}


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
        # The app asks what is blocked. Only the Cloudflare version has Block buttons.
        if report.get("check") is True:
            self.reply(204)
            return
        # Any error answer makes the app send the report again a few minutes later.
        if not allowed():
            self.reply(429)
            return
        try:
            where = place(self.headers.get("CF-IPCountry"))
            write = new_user if report.get("hello") is True else summarize
            send_to_telegram(write(report, where))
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
