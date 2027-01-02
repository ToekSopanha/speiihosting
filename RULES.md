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
| You press **Continue** on the first screen, and after an update | That you use the app, your computer's make and model, your system, the app version, a random ID and the code of your computer |
| You put a site online or run a bot, when it changes, and every six hours while it is on | Its name, title, type, framework, address, API path, status and start date, with the same details about your computer |
| You open the app, and every 15 minutes while it runs (every 2 minutes after something new goes online) | The random ID and the code, to ask if something was turned off and if there is a new version |
| You press **Ask for a review** | Your message, the name of the project, the random ID and the code |

The developer also sees the **IP address** the message came from, with its **approximate location**: a guess of the city and country.

The **code of your computer** is a code made from the ID number that Windows or Ubuntu gives your computer. Nobody can turn it back into that number. It stays the same when you install the app again, so that a banned computer stays banned.

For a Telegram bot, the address is its public @name. The app finds it with your bot token, and the token stays on your computer.

**Never sent:** your files, passwords, secret settings, anything about your databases, your computer's name, and sites set to **Only this computer**.

Nothing is sent before you press **Continue**. On the command line, the same line is shown before your first project starts. If you do not want this, close the window and uninstall the app. [See the code](src/speiihosting/reporting.py).

## How public sites are checked

When your site is new, and every few hours, a program of the developer opens it like a visitor. It reads the page and its scripts, and for an API only its main address and its list of addresses (`openapi.json`). It types nothing and presses nothing. It cannot see private sites, pages behind a login, or what a bot says.

- Fixed rules look for signs of tricks, such as the name of a bank next to a password field.
- Cloudflare's AI reads the page to say what kind of page it is. [Cloudflare does not keep the text or train on it](https://developers.cloudflare.com/workers-ai/platform/data-usage/).
- Google's list of dangerous sites can be asked too. Google gets a short piece of a scrambled address, not the address.

The result goes to the developer. Nothing is turned off without a person looking at it. No copy of your page is kept.

## How long it is kept

- The result of a check: 30 days.
- A block or a ban: until the developer takes it back. A mark to know a blocked page again: one year.
- Your random ID, the code, your computer's model, system and app version: while the developer runs this service.
- The messages, with your IP address: in the developer's private Telegram group, until they are deleted.

## What happens when a site breaks the rules

The developer can turn off **one site or bot**. Then:

- the site is no longer on the internet, or the bot stops, usually within 15 minutes;
- the app says so next to it;
- a site still works with **Only this computer**.

The developer can also **ban a computer**. Then the app stops there, with all its projects, and shows why. This is for people who break the rules on purpose.

Your files always stay where they are, and nothing else on your computer is touched.

The developer can also report a site to Cloudflare or to the police.

## Was it a mistake?

Press **Ask for a review** in the app and say what your site or bot is for. The answer comes in the app. You can also [open an issue](https://github.com/ToekSopanha/speiihosting/issues). Please do not write passwords or private details. When the developer allows it again, it comes back by itself.

## Did you find a bad site made with SpeiiHosting?

Send its address to [Cloudflare's abuse team](https://abuse.cloudflare.com/), who can turn off any address on their network. You can also [open an issue](https://github.com/ToekSopanha/speiihosting/issues). Do not post pictures from the site. If someone is in danger, call the police.
