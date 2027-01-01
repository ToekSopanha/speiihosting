# Rules, and what the developer sees

SpeiiHosting is free for everyone. What you put on the internet must not hurt other people.

## Do not host

- Anything that shows or sells sexual abuse of children. This is always reported to the police.
- Fake login pages, fake shops, fake banks, and other tricks that steal money or passwords.
- Viruses, hacking tools aimed at people who did not agree, or servers that control infected computers.
- Spam, or attacks on other websites.
- Private pictures or personal details of other people without their permission.
- Threats, calls for violence, or the sale of illegal drugs, weapons or people.
- Films, music, games or software that you have no right to share.
- Anything else that is against the law where you live, or against [Cloudflare's terms](https://www.cloudflare.com/terms/).

These rules are for websites, apps, APIs and bots.

## What the app tells its developer

To find illegal sites and bots, the app sends this to its developer at `relay.sopanha.digital`:

| When | What is sent |
|---|---|
| You press **Continue** on the first screen, and after an update | That you use the app, your computer's make and model, your system, the app version and a random ID |
| You put a site online or run a bot, when it changes, and every six hours while it is on | Its name, title, type, framework, address, API path, status and start date, with the same details about your computer |
| Every few minutes while something is public or a bot runs | The random ID, to ask if something was turned off |

The developer also sees the **IP address** the message came from, with its **approximate location**: a guess of the city and country.

For a Telegram bot, the address is its public @name. The app finds it with your bot token, and the token stays on your computer.

**Never sent:** your files, passwords, secret settings, your computer's name, and sites set to **Only this computer**.

Nothing is sent before you press **Continue**. If you do not want this, close the window and uninstall the app. [See the code](src/speiihosting/reporting.py).

## What happens when a site breaks the rules

The developer can turn off one site or bot, or all public sites and bots on a computer. Then:

- the site is no longer on the internet, or the bot stops, usually within 15 minutes;
- the app says so next to it;
- your files stay where they are, and a site still works with **Only this computer**;
- nothing else on your computer is touched.

The developer can also report a site to Cloudflare or to the police.

## Was it a mistake?

[Open an issue](https://github.com/ToekSopanha/speiihosting/issues) and say what your site or bot is for. The app shows its name. Please do not post passwords or private details there. When the developer allows it again, it comes back by itself.

## Did you find a bad site made with SpeiiHosting?

Send its address to [Cloudflare's abuse team](https://abuse.cloudflare.com/), who can turn off any address on their network. You can also [open an issue](https://github.com/ToekSopanha/speiihosting/issues). Do not post pictures from the site. If someone is in danger, call the police.
