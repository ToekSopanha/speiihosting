# Telegram relay for SpeiiHosting

A tiny server that receives usage reports from copies of your app and forwards
them to your Telegram chat, so you can watch for abuse of public sites.

A report holds the app version, the operating system, a random install id, and
for each **public** site its name, type, framework, address, API path, status and
start date. It never contains private ("only this computer") sites, files, secret
settings or the user's IP address. Like any web server, the relay sees the IP
address that connects to it, but it does not log or forward it. The app tells its
users about the reports in Settings and wherever they make a site public.

The relay's address is public, so anyone who finds it can post a made-up report.
Open the link and look before you act on one.

## Why a relay?

Your Telegram bot token must stay secret. If it shipped inside the app, anyone
who installed the app could pull it out and take over your bot. So the token
lives only here, on a server you control, and the app just posts to this
server's URL.

## Run it free on Cloudflare

The easiest way: no server, and an address that never changes.
[Follow these steps](cloudflare/README.md).

## Run it on your own server

1. In Telegram, message **@BotFather**, create a bot, and copy its token.
2. Get your chat id (for example by messaging **@userinfobot**).
3. Copy the settings and fill them in:

   ```sh
   cp .env.example .env
   # edit .env
   ```

4. Start it:

   ```sh
   set -a; . ./.env; set +a
   python3 relay.py
   ```

   It needs only the Python standard library. Put it behind HTTPS (for example
   with a reverse proxy, or your own SpeiiHosting on a domain).

## Point the app at it

**One machine:** run this once there.

```sh
speiihos config set report_url https://your-relay.example.com/report
```

**A build you give to many people:** set the address once in
`src/speiihosting/reporting.py`:

```python
DEFAULT_REPORT_URL = "https://your-relay.example.com/report"
```

then build. Every copy then reports without the user doing anything.

## Be fair to your users

Hidden tracking of who uses a tool and what they host is illegal in many
countries, so the app shows what it reports and to whom. Keep that notice in any
build you share, and check the privacy rules that apply to you and your users.
