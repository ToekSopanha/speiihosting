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

## 4. Tell the app

Put the address, with `/report` at the end, in `DEFAULT_REPORT_URL` in
`src/speiihosting/reporting.py` and build the installer. Read
[the relay's main page](https://github.com/ToekSopanha/speiihosting/tree/main/telegram-relay#readme)
for what a report holds and what you owe your users.
