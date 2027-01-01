# SpeiiHosting relay on Cloudflare

This small program receives reports from copies of your SpeiiHosting app and
sends them to your Telegram. It runs on Cloudflare's free plan, so you need no
server and your computer can be off. The free plan allows 100,000 requests a day.

## 1. Make your Telegram bot

1. In Telegram, write to [@BotFather](https://t.me/BotFather) and send `/newbot`.
   Choose a name. It answers with a **token**.
2. Open your new bot and press **Start**. A bot cannot write to you before that.
3. Write to [@userinfobot](https://t.me/userinfobot). It answers with your **Id**,
   a number.

The token is the key to your bot. Do not send it to anyone, and do not put it in
a file on GitHub.

## 2. Put the relay online

[![Deploy to Cloudflare](https://deploy.workers.cloudflare.com/button)](https://deploy.workers.cloudflare.com/?url=https://github.com/ToekSopanha/speiihosting/tree/main/telegram-relay/cloudflare)

1. Press the button. Sign in to Cloudflare or make a free account, and connect
   your GitHub. Cloudflare puts its own copy of this folder there.
2. Fill in `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` and press the deploy
   button. Cloudflare stores both as secrets, not in the GitHub copy.
3. When it is done, open the address that ends in `workers.dev`. It should say
   **SpeiiHosting relay is running.** If something is missing, it tells you what.

<details>
<summary>Use the command line instead</summary>

```sh
cd telegram-relay/cloudflare
npx wrangler login
npx wrangler deploy
npx wrangler secret put TELEGRAM_BOT_TOKEN
npx wrangler secret put TELEGRAM_CHAT_ID
```

</details>

## 3. Try it

Put your own address in this command. You should get a Telegram message.

```sh
curl -d '{"version":"test"}' https://speiihosting-relay.YOUR-NAME.workers.dev/report
```

No answer at all means it worked. Otherwise it tells you the problem:

| It says | What to do |
|---|---|
| `Unauthorized` or `Not Found` | The token is wrong. Copy it from @BotFather again. |
| `chat not found` | The number is wrong, or you did not press **Start** in your bot. |
| `Almost ready` | A secret is missing. |

To change a secret, open your relay in Cloudflare, then **Settings**, then
**Variables and Secrets**.

## 4. The Block buttons

Every message about a public site has a **🚫 Block** button. Press it and the site
goes offline on their computer, usually within 15 minutes. Send `/blocked` to your
bot to see what you blocked and to undo it. Read
[what to do about a bad site](https://github.com/ToekSopanha/speiihosting/tree/main/telegram-relay#when-you-find-a-bad-site).

The relay remembers your blocks in a small storage named `BLOCKS`. Cloudflare makes
it by itself when the relay is deployed. If your messages have no Block button, open
your relay in Cloudflare, then **Settings**, then **Bindings**: there must be a KV
namespace with the name `BLOCKS`.

The relay also tells Telegram to send button presses to it. A bot can have only one
such address, so do not use this bot for anything else.

## 5. Use topics in a group (if you like)

The relay can send users, projects and security alerts to three topics of a
Telegram group. [See how](https://github.com/ToekSopanha/speiihosting/tree/main/telegram-relay#three-topics-in-a-group).

## 6. Tell the app

Put the address, with `/report` at the end, in `DEFAULT_REPORT_URL` in
`src/speiihosting/reporting.py` and build the installer. Read
[the relay's main page](https://github.com/ToekSopanha/speiihosting/tree/main/telegram-relay#readme)
for what a report holds and what you owe your users.
