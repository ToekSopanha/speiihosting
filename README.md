<!-- version:0.4.0 -->

<div align="center">

<img src="assets/banner.svg" width="768" alt="SpeiiHosting. Pixel-art mustard greens labeled web, app, API and bot grow around a laptop while day turns to night.">

### Put your website, app, API or bot online from your own computer

Choose a folder, press one button, share the link.<br>
No server to rent, no router to set up, no open ports.

<a href="https://github.com/ToekSopanha/speiihosting/releases/latest"><img src="assets/download.svg" width="396" alt="Download for Windows"></a>

Free and open source. There is also [an app for Ubuntu](#ubuntu). On a Mac or another Linux, [install it from the source](#macos-and-other-linux).

[![License: MIT](https://img.shields.io/badge/license-MIT-43953a.svg)](LICENSE)
[![Python 3.10 or newer](https://img.shields.io/badge/python-3.10+-43953a.svg)](https://www.python.org/downloads/)
[![Runs on Windows, macOS and Linux](https://img.shields.io/badge/runs_on-Windows_·_macOS_·_Linux-43953a.svg)](#install)

[See it work](#see-it-work) · [How it works](#how-it-works) · [Install](#install) · [Commands](#use-it-from-the-command-line) · [User guide](USERGUIDE.md)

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
- **Safe updates.** A new version is built first and only then swapped in. If it fails, the old one stays. You can also go back one version.
- **You choose who can open a site.** Anyone with a free address, only this computer, or your own domain.
- **Private by default.** APIs and bots have no public address. Secret settings stay on your computer.
- **Easy to look inside.** See visitors, messages and build logs in the same window.

## How it works

<p align="center">
<img src="assets/how-it-works.svg" width="768" alt="Your project goes to your computer. Your computer connects out to Cloudflare, and visitors reach your site through Cloudflare.">
</p>

1. **You choose a folder.** SpeiiHosting finds out what it is, builds it and runs it from a separate copy, so your edits never break the live site.
2. **Your computer connects out to Cloudflare.** Nothing connects in, so there is no router setting to change and no port to open.
3. **Visitors open the address over HTTPS.** Cloudflare passes them through to your computer, and your home IP address stays hidden.

## Install

### Windows

1. **[Download the installer](https://github.com/ToekSopanha/speiihosting/releases/latest)**: the file named `SpeiiHosting-…-setup.exe`.
2. Open it. It needs no administrator rights and brings everything it uses, including Python, Nginx and cloudflared.
3. Choose your project folder, or drop it on the window.

Windows may show a blue "Windows protected your PC" box, because the installer is not signed yet. Choose **More info**, then **Run anyway**. Projects built with JavaScript also need [Node.js](https://nodejs.org).

Uninstalling removes the app and keeps your projects and their data.

### Ubuntu

Works on Ubuntu 22.04 and newer, with an Intel or AMD processor.

1. **[Download the package](https://github.com/ToekSopanha/speiihosting/releases/latest)**: the file named `SpeiiHosting-…-ubuntu-amd64.deb`.
2. Install it from the folder you saved it in:

   ```sh
   sudo apt install ./SpeiiHosting-*-ubuntu-amd64.deb
   ```

3. Open **SpeiiHosting** from your apps and choose your project folder.

It brings Python, Nginx and cloudflared too, and JavaScript projects also need [Node.js](https://nodejs.org). To update, install the newer file the same way; your sites start again by themselves. `sudo apt remove speii-hosting` removes the app and keeps your projects and their data.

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

- **Your computer is the server.** Your sites are online while it is on, awake and connected.
- **Free addresses are for sharing and testing.** Cloudflare needs from one minute to fifteen to publish one, makes no uptime promise, and the address changes when hosting restarts. Use your own domain for a permanent site.
- **Uploads stop at 100 MB** on Cloudflare's free plan.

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
  data/           uploads and databases, kept across updates
  environments/   Python packages
```

Give your app the `SPEII_DATA_DIR` folder for anything it must keep.

</details>

## If you share your own build

You can have your build tell you which **public** sites people put online, so you can catch illegal ones. It is off by default, never includes private sites, files, secret settings or IP addresses, and the app always shows its users that it is on. The relay that sends you the messages [runs free on Cloudflare](telegram-relay/cloudflare/README.md), or [on your own server](telegram-relay/README.md).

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

SpeiiHosting stands on [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/), [Nginx](https://nginx.org), [Tauri](https://tauri.app), [Typer](https://typer.tiangolo.com) and [Podman](https://podman.io). It is free under the [MIT License](LICENSE).

<div align="center">
<br>
<img src="assets/garden.svg" width="768" alt="A row of mustard greens growing from sprouts, with a snail passing by.">
</div>
