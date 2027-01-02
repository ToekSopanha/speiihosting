<!-- version:0.6.1 -->

<div align="center">

<img src="assets/banner.svg" width="768" alt="SpeiiHosting. Pixel-art mustard greens labeled web, app, API and bot grow around a laptop while day turns to night.">

### Put your website, app, API or bot online from your own computer

Choose a folder, press one button, share the link.<br>
No server to rent, no router to set up, no open ports.

<a href="https://github.com/ToekSopanha/speiihosting/releases/latest"><img src="assets/download.svg" width="396" alt="Download for Windows"></a>

Free to use, and the code is public. There is also [an app for Ubuntu](#ubuntu). On a Mac or another Linux, [install it from the source](#macos-and-other-linux).

[![License: PolyForm Shield 1.0.0](https://img.shields.io/badge/license-PolyForm_Shield_1.0.0-43953a.svg)](#license)
[![Python 3.10 or newer](https://img.shields.io/badge/python-3.10+-43953a.svg)](https://www.python.org/downloads/)
[![Runs on Windows, macOS and Linux](https://img.shields.io/badge/runs_on-Windows_·_macOS_·_Linux-43953a.svg)](#install)

[See it work](#see-it-work) · [Find mistakes](#find-what-went-wrong) · [How it works](#how-it-works) · [Install](#install) · [Commands](#use-it-from-the-command-line) · [User guide](USERGUIDE.md)

</div>

## Hello

**SpeiiHosting turns a computer you already own into a home for your projects.** An old laptop in the corner is enough. Your site runs there, and visitors reach it through a free, encrypted Cloudflare address.

The name comes from **ស្ពៃ** (*spei*), Khmer for mustard greens: easy to plant, quick to grow, and happy in a small garden. Your projects can be like that too.

## See it work

<div align="center">
<img src="assets/demo.gif" width="768" alt="Recording of the app: a folder named coffee-shop is chosen, checked and put online, and gets a free web address.">

<sub>The real app publishing a real site. The wait for Cloudflare is cut short.</sub>
</div>

## What you can grow

<table>
<tr>
<td align="center" width="25%"><img src="assets/website.svg" width="60" alt=""><br><b>Websites</b><br><sub>Plain HTML, React, Vue and other sites that build to files</sub></td>
<td align="center" width="25%"><img src="assets/app.svg" width="60" alt=""><br><b>Web apps</b><br><sub>Next.js, Django and other apps that run on a server</sub></td>
<td align="center" width="25%"><img src="assets/api.svg" width="60" alt=""><br><b>APIs</b><br><sub>Private until you connect them to one of your sites</sub></td>
<td align="center" width="25%"><img src="assets/bot.svg" width="60" alt=""><br><b>Bots</b><br><sub>Telegram, Discord and anything that runs all day</sub></td>
</tr>
</table>

<p align="center">
<picture>
<source media="(prefers-color-scheme: dark)" srcset="assets/app-dark.png">
<img src="assets/app-light.png" alt="The SpeiiHosting window with three projects: a website that is online, the API connected to it, and a running bot.">
</picture>
</p>

- **Looks after your projects.** They restart after a crash and come back when the computer does.
- **Frontend and backend together.** Choose the main folder of a project with `frontend/` and `backend/` inside. Both go online as one project, already connected.
- **Safe updates.** A new version is built first and only then swapped in. If it fails, the old one stays. You can also go back one version, and return to the newer one.
- **You choose who can open a site.** Anyone with a free address, only this computer, or your own domain.
- **Private by default.** APIs and bots have no public address. Secret settings stay on your computer.
- **Easy to find mistakes.** Search the logs by time, level and words. Errors show the file and line in your code.

## Find what went wrong

Every project has a **Logs** page in the style of Grafana and Loki, with nothing to set up. A project with a frontend and a backend has one page for each.

<p align="center">
<picture>
<source media="(prefers-color-scheme: dark)" srcset="assets/logs-dark.png">
<img src="assets/logs-light.png" alt="The Backend logs page: filters for time, source and words, a chart of errors, warnings and other messages over 24 hours, and two errors with the file, line and request that caused them.">
</picture>
</p>

- **Filter by date and time.** From the last 15 minutes to dates you choose, or drag over the chart to see one part of it.
- **Search by words, level and source.** `-word` leaves something out. New messages appear by themselves.
- **Errors in plain words.** Each one is listed once, with how often it happened, the line in your code and the request that caused it. Common ones also say what to do.
- **Errors in your visitors' browsers too.** A broken button or a missing picture shows up in the website's logs. For this, a small script is added to your pages while they are served. Your files do not change, the reports stay on your computer, and you can turn it off on that page. Apps with their own server, such as Next.js, do not have this yet.

## How it works

<p align="center">
<img src="assets/how-it-works.svg" width="768" alt="Your project goes to your computer. Your computer connects out to Cloudflare, and visitors reach your site through Cloudflare.">
</p>

1. **You choose a folder.** SpeiiHosting finds out what it is, builds it and runs it from a separate copy, so your edits never break the live site.
2. **Your computer connects out to Cloudflare.** Nothing connects in, so there is no router setting to change and no port to open.
3. **Visitors open the address over HTTPS.** Cloudflare passes them through to your computer, and they never see your home IP address.

## Install

### Windows

1. **[Download the installer](https://github.com/ToekSopanha/speiihosting/releases/latest)**: the file named `SpeiiHosting-…-setup.exe`.
2. Open it. It needs no administrator rights and brings everything it uses: Python, Node.js, Nginx and cloudflared. You do not have to install anything else.
3. Choose your project folder, or drop it on the window.

Windows may show a blue "Windows protected your PC" box, because the installer is not signed yet. Choose **More info**, then **Run anyway**.

Uninstalling removes the app and keeps your projects and their data.

### Ubuntu

Works on Ubuntu 22.04 and newer, with an Intel or AMD processor.

1. **[Download the package](https://github.com/ToekSopanha/speiihosting/releases/latest)**: the file named `SpeiiHosting-…-ubuntu-amd64.deb`.
2. Install it from the folder you saved it in:

   ```sh
   sudo apt install ./SpeiiHosting-*-ubuntu-amd64.deb
   ```

3. Open **SpeiiHosting** from your apps and choose your project folder.

It brings Python, Node.js, Nginx and cloudflared too, so there is nothing else to install. To update, install the newer file the same way; your sites start again by themselves. `sudo apt remove speii-hosting` removes the app and keeps your projects and their data.

### macOS and other Linux

You need Python 3.10 or newer, [Node.js](https://nodejs.org) and, on a Mac, [Homebrew](https://brew.sh).

```sh
git clone https://github.com/ToekSopanha/speiihosting.git
cd speiihosting
(cd desktop && npm ci && npm run ui)    # build the window
python3 -m venv .venv
source .venv/bin/activate
pip install .
speiihos doctor --install               # add Nginx and cloudflared if they are missing
speiihos app                            # open it in your browser
```

## Good to know

- **Your computer is the server**, so you pay nothing for a cloud server. Your sites are online while it is on, awake and connected.
- **Free addresses are for sharing and testing.** Cloudflare needs from one minute to fifteen to publish one, makes no uptime promise, and the address changes when hosting restarts. [Its limits](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) are 200 requests at the same time and no live event streams (SSE). Use your own domain for a permanent site.
- **Your project's own packages are downloaded** the first time you add it, so you need the internet then. A Python project without a `requirements.txt` gets the well-known packages its code uses, such as Flask or python-telegram-bot.
- **Your app's data stays when you update.** SQLite databases such as `app.db`, and folders such as `uploads/`, are kept. To start again with the files in your project folder, press **Reset saved data**.
- **You can choose where hosted copies are kept**, for example on another drive. Do it on the first screen or in **Settings**, before you add a project.
- **Your own database keeps working.** Your project uses the MySQL, MariaDB, PostgreSQL, MongoDB or SQL Server that you made it with, with the same data. You install nothing again. The app shows which one it is and if it runs, and never changes, stops or updates it. After your computer restarts, start your database as usual, for example in XAMPP. Your project then starts by itself. SQLite works too.
- **The database settings come with your project**, in its `.env` file or its code. If you only typed them in a terminal, put them in **Secret settings**.
- **PHP is not included.** PHP files in a website's folder are left out, so nobody can read the code in them.
- **Server code stays private.** Python files and other server code in a website's folder are left out too, except when a page runs Python in the browser, such as PyScript. To offer a code file as a download, put it in a `.zip`. Visitors can always read a website's HTML, CSS, JavaScript and JSON files, so never write a password in those.
- **Uploads stop at 100 MB** on Cloudflare's free plan.
- **The developer sees some information**, so illegal sites can be found: your IP address with its approximate location, your computer's model and system, and the sites and bots you put online. Never your files, passwords or secret settings. [The full list](RULES.md#what-the-app-tells-its-developer).
- **Bad sites and bots are turned off.** Public sites are [checked by a program](RULES.md#how-public-sites-are-checked). If one breaks [the rules](RULES.md), the developer can turn that site or bot off, or ban the computer from the app. Your files stay, and you can ask for a review in the app. [See the code](src/speiihosting/blocks.py).

## Use it from the command line

Everything in the window also works in a terminal.

```sh
cd ~/my-portfolio
speiihos host-front                              # a website, with a free address
speiihos host-front --local                      # only this computer
speiihos host-dynamic --port 3000                # a web app
speiihos host-back --port 8000                   # a private API
speiihos host-bot                                # a bot

speiihos list                                    # what is running
speiihos logs my-portfolio -f                    # follow its messages
speiihos deploy                                  # publish your latest changes
speiihos rollback my-portfolio                   # go back one version
```

<details>
<summary><b>Use your own domain</b></summary>
<br>

You need a domain in a free Cloudflare account and an API token that allows `Account: Cloudflare Tunnel Edit`, `Zone: Read` and `DNS: Edit`.

```sh
speiihos init                                                # connect the domain once
speiihos host-front --subdomain portfolio --dir dist         # https://portfolio.yourdomain.com
speiihos share my-portfolio --subdomain www                  # move a site that has a free address
```

In the app, open **Settings** and follow the steps under **Your own domain**.

</details>

<details>
<summary><b>Connect an API to a site</b></summary>
<br>

An API stays on your computer until you link it to a site:

```sh
speiihos link portfolio api --prefix /api
# https://portfolio.yourdomain.com/api/projects  →  127.0.0.1:8000/projects
```

The page can then call `/api/projects` without any CORS setup. If your API's own routes already start with `/api`, keep the prefix:

```sh
speiihos link portfolio api --prefix /api --preserve-prefix
# https://portfolio.yourdomain.com/api/projects  →  127.0.0.1:8000/api/projects
```

A linked API is public. Make sure it checks who is asking.

</details>

<details>
<summary><b>Keep passwords and tokens out of your project</b></summary>
<br>

In the app, use the **Secret settings** tab. In a terminal, put a `.env` file in `~/.speiihosting/env/<project-name>/`. On Windows:

```cmd
mkdir "%USERPROFILE%\.speiihosting\env\my-api"
copy .env "%USERPROFILE%\.speiihosting\env\my-api\.env"
speiihos restart my-api
```

The folder name must match the project's name in `speiihos list`. These values win over the project's own `.env`, are used for builds too, and stay in place when you update, go back or remove the project. If `SPEIIHOSTING_HOME` is set, use its `env` folder.

</details>

<details>
<summary><b>All the everyday commands</b></summary>
<br>

```sh
# Hosting as a whole
speiihos service start              # start everything
speiihos service stop               # stop everything
speiihos config set autostart on    # start with the computer (default)

# One project
speiihos inspect api --json         # every detail
speiihos start api                  # also: stop, restart
speiihos share portfolio --quick    # a free address, or a different one
speiihos verify portfolio           # test the public address
speiihos remove api                 # take it down

# Updates
speiihos deploy                     # from the project's folder
speiihos rollback api               # bring back the previous version
speiihos recover                    # repair an interrupted update

# Logs and space
speiihos logs api --build           # what happened during the build
speiihos logs size                  # space used by logs
speiihos logs clear --all           # empty all logs
speiihos clean api                  # delete the previous version
```

Add `--dry-run --json` to a `host` command to see what it would do first.

</details>

<details>
<summary><b>Project file, health checks and containers</b></summary>
<br>

`speiihos project init --type backend` writes a `speiihosting.toml` that keeps a project's settings with its code:

```toml
strict_dependencies = true   # require lockfiles with hashes

[health]
path = "/health"
expected_status = 200
interval = 5
failures = 3
startup_timeout = 30
```

A project that fails its health check is restarted. An update that fails it is undone.

On Linux, an API can run in a rootless Podman container with limits:

```sh
speiihos host-back --port 8000 --isolation podman \
  --image 'registry.io/app@sha256:abc123...' \
  --memory-mb 512 --cpus 1 --pids 128
```

</details>

<details>
<summary><b>Where your files live</b></summary>
<br>

```
~/.speiihosting/sites/my-app/
  live/           the version that is running
  previous/       the version before it, complete with its packages
  data/           the SPEII_DATA_DIR folder
  environments/   Python packages
```

If you chose another data folder in the app, `sites/` is in its `SpeiiHosting` folder instead.

An update replaces your code and keeps what your app saved next to it, such as `app.db`, `uploads/` or a changed `data.json`. `speiihos deploy my-app --reset-data` replaces those too, and `rollback` undoes that. Your app can also save in the `SPEII_DATA_DIR` folder, which no update or reset touches.

If a new version needs another table or column, add it when your app starts, not while it builds: the build works on a copy without the newest data.

</details>

## If you build your own copy

You may change SpeiiHosting and build it for yourself, your class or your company. Offering it to others as an app of your own needs permission, see [License](#license).

Reports about public sites go to this project's developer. In your own build, change `DEFAULT_REPORT_URL` in `src/speiihosting/reporting.py` to your own relay, or leave it empty to send none. The same relay can turn off a public site or the whole app, so use one you trust. The app always shows its users where reports go. A relay that sends them to your Telegram [runs free on Cloudflare](telegram-relay/cloudflare/README.md), or [on your own server](telegram-relay/README.md).

## Learn more and help out

- **[User guide](USERGUIDE.md)**: step-by-step tutorials
- **[Technical manual](documentation.md)**: how it works inside, and its [known limits](documentation.md#verification-and-release-limits)
- **[Desktop app](desktop/README.md)**: change the screens or logo, build the installer
- **[Changelog](CHANGELOG.md)**: what is new in each version

Found a bug or have an idea? [Open an issue](https://github.com/ToekSopanha/speiihosting/issues). To work on the code:

```sh
uv sync --locked --all-extras
uv run --locked python -m pytest -q
uv run --locked ruff check src tests
```

The pixel art on this page is drawn by [`assets/draw.py`](assets/draw.py), and version numbers are changed as described in [VERSION_MANAGEMENT.md](VERSION_MANAGEMENT.md).

SpeiiHosting stands on [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/), [Nginx](https://nginx.org), [Tauri](https://tauri.app), [Typer](https://typer.tiangolo.com) and [Podman](https://podman.io).

## License

SpeiiHosting is made by **mr.loverman/ToekSopanha**, under the [PolyForm Shield License 1.0.0](LICENSE). In short:

- **You may** use it for free, also for your business, and host any site that follows [the rules](RULES.md). Your websites, apps and bots stay yours.
- **You may** read the code, change it for your own use, and share copies together with the license.
- **You may not** use the code to offer a product that competes with SpeiiHosting, not even a free one.
- **You may not** use the [name and logo](NAME_AND_LOGO.md) for something else.

The license text itself is what counts. SpeiiHosting 0.5.0 and older were published under the MIT License, and those versions stay under it. To do something the license does not allow, [ask](https://github.com/ToekSopanha/speiihosting/issues).

<div align="center">
<br>
<img src="assets/garden.svg" width="768" alt="A row of mustard greens growing from sprouts, with a snail passing by.">
</div>
