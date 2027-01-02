# Telegram relay for SpeiiHosting

A tiny server that receives usage reports from copies of your app and forwards
them to your Telegram chat, so you can watch for abuse of public sites.

A report holds the app version, the operating system, the computer's make and
model, a random install id, a code of the computer, and for each **public** site and each bot its name, title,
type, framework, address, API path, status, start date and what happened to it.
The address of a Telegram bot is its public @name. The app finds it on its
owner's computer; you never get the bot's token.
On Cloudflare, the message also shows the city and country the report came from,
as a guess. It never contains private ("only this computer") sites, files,
or secret settings.

When somebody installs the app and presses **Continue** on its first screen, you
get a message with their computer, system, app version, **IP address** and
approximate place, and again when they update the app. A button opens that area
in Google Maps. It is only a guess of the city: it can be the city of their
internet company, and a VPN can show another country. It never shows a house.

The IP address comes from Cloudflare, so `relay.py` cannot show it. The relay does not save it, but it
stays in your Telegram chat. It belongs to a person: do not share it, and delete
old messages you no longer need. The app says this in one line on its first
screen and in Settings, with a link to the full list in
[RULES.md](../RULES.md#what-the-app-tells-its-developer). Keep both true if you
change what is sent.

A message looks like this, with a button that opens the site:

```
🟢 New site online
coffee-shop · Website
📄 Coffee Shop Phnom Penh
🔗 https://calm-river.trycloudflare.com
📅 Added 1 Jan 2027

💻 ASUS TUF Gaming A15 · Windows 11
📍 🇰🇭 Phnom Penh, Cambodia (approximate)
SpeiiHosting 0.4.0
#pc_3f9a1c0b7d2e4a58
```

Under it are buttons to open the site, to block it and to ban the computer. Tap the last line to see every message from the same computer. "Still online"
messages come every six hours and make no sound.

The relay's address is public, so anyone who finds it can post a made-up report.
Open the link and look before you act on one.

## Three topics in a group

Instead of one long chat, you can use a Telegram group with topics. This needs
the Cloudflare version.

| Topic | What comes there |
|---|---|
| **User Info** | Each new user once, right after the install: computer, system, IP address, place, app version, and later updates |
| **User Project and Service** | New, changed, stopped and still-online sites and bots, with the buttons |
| **Security** | What each public site and API is and if it looks bad, people who ask for a review, and attacks on the relay |

1. Make a group, turn on **Topics** in its settings, and add your bot as an
   **administrator**.
2. Open your relay's address once in a browser. This connects the bot.
3. Make the three topics. The bot knows them by their names and answers
   "will come here". For older topics, send `/setup` in each one.

Keep your own number in `TELEGRAM_CHAT_ID`. Then only you can press the buttons,
even when other people are in the group, and a message whose topic was deleted
comes to your own chat instead.

## What the check tells you

The Cloudflare relay opens every new public site and API like a visitor, and again
every six hours while it is online. You get a message only when it is new or when
the result changed:

```
🔴 Dangerous
my-site · Login page · HTML
📄 ABA Bank
Why:
• uses the name ABA Bank and asks for a password or code
• sends passwords to another website (evil.example)
🔗 https://two-words.trycloudflare.com
#pc_3f9a1c0b7d2e4a58
```

| Result | Meaning |
|---|---|
| 🔴 **Dangerous** | Strong signs of a trick. Look at it soon |
| 🟡 **Please look** | Something is unusual. Students make login pages too |
| 🟢 **Nothing bad found** | The check saw nothing. It is not a promise |
| ⚪ **Not checked** | The page did not open. Press **🔍 Check again** later |

Fixed rules choose the colour. The AI only says what kind of page it is, and can add
a warning. **Nothing is blocked by itself: you decide.** The check cannot see pages
behind a login, and someone can show it another page than they show to people.

## When you find a bad site

1. **Look carefully.** Do not log in, pay or download anything there. Keep the
   message: it has the address and the time. If you see sexual abuse of a child,
   do not save or send any picture of it. Go straight to steps 2 and 4.
2. **Press 🚫 Block site.** It goes offline on their computer, or that bot stops,
   usually within 15 minutes, and the app tells them why. When it was clearly on
   purpose, press **⛔ Ban this computer**. Then the app stops there with all its
   projects, also after they install it again. School computers that were copied
   from each other can have the same code: the bot asks before it bans more than
   one. To undo it, press the button again or send `/blocked` to the bot.
3. **Report the address to Cloudflare** at <https://abuse.cloudflare.com/>. This
   also works when someone changed the app to ignore your block, because every
   public address goes through Cloudflare. Report fake login pages to
   [Google](https://safebrowsing.google.com/safebrowsing/report_phish/) too, so
   browsers warn people. Report a bad Telegram bot inside Telegram: open it and
   choose **Report**.
4. **For serious crimes, tell the police** and give them the message. Cloudflare
   knows more about the connection than you do, and the police can ask them.

Blocking an IP address would not help. The site runs on their computer and
visitors reach it through Cloudflare, so your relay is never in between.

What a block cannot do:

- The code is open, so a skilled person can remove the block or the ban. Installing
  Windows or Ubuntu again also gives the computer a new code. Use step 3 for them.
- It works only while their app can reach your relay. The app remembers the last
  answer.
- "Only this computer" sites and private APIs are never reported, so you cannot
  see or block them.
- You see that a bot runs, not its messages, code or users. Open a Telegram bot
  and try it to judge it. A Discord bot has no public link.

Blocked people can press **Ask for a review** in the app. Their message comes to the
**Security** topic, with a button to allow the site again and one to keep the block.

The checks and buttons need the Cloudflare version. `relay.py` only forwards messages.
If `TELEGRAM_CHAT_ID` is a group, everyone in it can press the buttons. With your
own number there, only you can.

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

**One machine where you run the code yourself:** run this once there. The installed
app does not listen to it, so nobody can turn off a ban this way.

```sh
speiihos config set report_url https://your-relay.example.com/report
```

**A build you give to many people:** replace the address once in
`src/speiihosting/reporting.py`:

```python
DEFAULT_REPORT_URL = os.environ.get(
    "SPEIIHOSTING_REPORT_URL", "https://your-relay.example.com/report"
)
```

then build. Every copy then reports without the user doing anything.

## Be fair to your users

Hidden tracking of who uses a tool and what they host is illegal in many
countries, so the app shows what it reports and to whom. Keep that notice in any
build you share, and check the privacy rules that apply to you and your users.
