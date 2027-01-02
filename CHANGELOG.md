# Changelog

All notable changes to SpeiiHosting will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [0.6.1] - 2027-01-02

### Security
- **Visitors could read Python files in a website's folder.** A folder with an `index.html` and a file such as `database.py` was published as a normal website, so opening `/database.py` gave the code, with any password in it. Python files now stay out of public websites. So do Ruby, Java, C#, Go, Perl and ASP files, and settings such as `config.ini` and `prod.env`. Websites that are already online are protected as soon as the app is updated. **If you put such a project online, change the passwords in those files.**

### Changed
- A website that runs Python in the browser, with PyScript, Brython, Skulpt, Pyodide or stlite, still works: its `.py` files stay public. The app says so, because visitors can read them. Such a folder is now seen as a website, also when it has a `main.py`.
- When a website's folder has Python files, the app says that they are left out and how to run them as an app.

## [0.6.0] - 2027-01-02

### Security
- **Visitors could read PHP files.** A folder with an `index.html` and PHP files, such as `login.php`, was published as a normal website. Opening `/login.php` gave the code itself, with any database password in it. PHP files now stay out of public websites. Websites that are already online are protected as soon as the app is updated. **If you put such a project online, change the passwords in its PHP files.**

### Added
- **The app knows your database.** Your project keeps using the MySQL, MariaDB, PostgreSQL, MongoDB or SQL Server that is already on your computer, with the same data. Nothing new is installed. The app shows which one it is and if it runs, before you add a project and on its page. It only looks: it never changes, stops or updates your database, and it never shows or sends your password.
- When the database is off, the app says so and how to start it, for example in XAMPP. When it is back, a stopped project starts again within seconds. Before, this could take minutes.
- The app warns about settings that work while you develop but not when hosted, such as `PORT=3306` or the Docker address `db`.
- Common database errors are explained in Logs, such as a wrong password or a missing table.
- More database packages are installed by themselves for a Python project without a `requirements.txt`, also the ones that only a database address names.
- **Ask for a review.** When your site or bot was turned off, write a short message in the app. The answer comes in the app too.
- The app says when a new version is ready, with a button to download it.
- **Public sites and APIs are checked.** The developer sees what kind of site it is and if it looks dangerous, and decides. Nothing is turned off by itself. [How it works](RULES.md#how-public-sites-are-checked).
- The developer can ban a computer from the app when somebody breaks the rules on purpose. The app then stops there and shows why. Your files stay.

### Changed
- The app now also sends a code of your computer, made from the ID of Windows or Ubuntu. It asks you once before it does. [The full list](RULES.md#what-the-app-tells-its-developer).
- The command line shows what the developer can see before your first project starts.
- The installed app always reports to its developer's relay. `report_url` works only when you run the code yourself.
- The app says when a project needs PHP, which it cannot run yet, except for Laravel.

### Fixed
- **"500 Internal Server Error" on Ubuntu.** When SpeiiHosting was started as root or with `sudo`, every page of a website was an error 500. It now tells you to start it with a normal user.
- When Cloudflare cannot give a free address, for example with an error 500, the app says so and when it asks again. Before, it stayed on "Getting address".
- An app that answers with an error 500 is no longer shown as "Not answering". The window says that the mistake is in the app, and that the logs show where.

## [0.5.1] - 2027-01-02

### Changed
- **New license.** SpeiiHosting is now under the PolyForm Shield License 1.0.0. Using it stays free, also for a business, and the code stays public, but nobody may use it to offer a competing product. Version 0.5.0 and older stay under the MIT License. The name and logo have [their own rules](NAME_AND_LOGO.md).

### Fixed
- After an app crashed on a request, a form or order sent at the same moment could get a 502 error. Such requests now always get a connection of their own, and are still never sent twice.
- The npm package was missing the script that collects errors from visitors' browsers.

## [0.5.0] - 2027-01-01

### Added
- **A website and its API in one folder.** Choose a folder that holds, for example, `frontend/` and `backend/`, and the app hosts both as one project with one address. Visitors reach the API at `/api`. Both parts are updated, stopped, taken back a version and removed together, and a failed update leaves both as they were. A website that calls its API at an address such as `http://localhost:8000` works online too: the published copy uses `/api` instead, and your own files do not change.
- FastAPI and Flask apps inside a package, such as `app/main.py`, start without a start command. So do apps whose variable is not called `app`.
- Choose your own data folder, on the first screen or in Settings, while you have no projects. Settings and saved files move along. The app refuses folders that hosting cannot work from, such as network drives, OneDrive, or on Windows a path with letters other than English ones, and says why.
- **New Logs page, in the style of Grafana and Loki.** Filter by time (from the last 15 minutes to dates you choose), by source, by level, and by words; `-word` leaves something out. A chart shows errors, warnings and the rest over time; drag over it to see only that part. New entries appear by themselves. A project with a frontend and a backend has a page for each.
- **Errors are explained.** The same error is listed once, with how often it happened, the file and line in your own code, and the request that caused it. Steps inside libraries are folded away. Common ones, such as a missing package, say what to do.
- **Errors in visitors' browsers.** The frontend's page lists JavaScript errors and files that could not load. A small script is added to your pages while they are served; your files do not change, and what it collects stays on your computer. You can turn it off on that page.
- Cloudflare's limits for a free address are shown in small text under the link.
- The app shows which version is in use and the time of the one you can go back to.

### Changed
- Messages and build output are saved with the date and time of each line.
- The web server's settings are renewed when a new version starts, so existing sites get its improvements too.
- The app uses the whole window on a large screen: pages are centered and have two columns.
- After an update that changed nothing, the app says so.
- An app that is still starting is no longer shown in red.
- Files in `assets/` and `static/` are checked for a newer version at every visit. Browsers could show an old one for an hour after an update.

### Fixed
- **Going back to the previous version.** Updating a project that had not changed replaced the older version with a copy of the one in use, so going back changed nothing. The older version now stays. After going back, the button says that it returns to the newer version; before, a second click did that without telling you.
- Going back also clears Cloudflare's cache for a site on your own domain.
- **Updating while the app is open.** On Windows computers with an ARM processor the installer could not close the app, and stopped after it had already removed most of the old version. It now closes the app before it changes anything, and changes nothing when it cannot.
- The desktop icon was blank when the Windows desktop is a shared folder, as in Parallels. Installing this version repairs it.

## [0.4.0] - 2027-01-01

### Added
- Desktop app for Windows (`desktop/`). Choose or drop a project folder, follow the build, share the address, read logs, edit secret settings, update, go back to the previous version and remove projects without a console. The installer includes Python, Nginx and cloudflared. Projects stay online after the window is closed.
- Desktop app for Ubuntu 22.04 and newer, as a `.deb` package with Python, Nginx and cloudflared inside. Updating it starts your sites again; removing it keeps your projects. GitHub builds and tests it whenever the app changes.
- New logo: pixel-art mustard greens (ស្ពៃ, *spei*), used for the app, the installer and the control panel.
- New README with an introduction, a recording of the app and animated pixel art (`assets/draw.py`).
- `speiihos app` opens the same control panel in a browser. It listens on this computer only and needs a random key that changes each time.
- Sites work without a domain. `speiihos host-front --quick` (or `host-dynamic`) gives a site a free temporary `trycloudflare.com` address and `--local` keeps it on this computer. `speiihos share NAME` changes this later. Cloudflare can need 10 minutes or more to publish a free address, and the address changes when hosting restarts. Repeat `share NAME --quick` to get a different one.
- `max_upload_mb` setting (default 100 MB). Uploads were limited to 10 MB before.
- Per-site visitor logs, and the time of each supervisor log line.
- Abuse monitoring. The app reports the **public** sites people put online to the developer's relay, `relay.sopanha.digital`, which forwards them to Telegram (`telegram-relay/`) with the page title, what happened, the computer's model, an approximate location and a button that opens the site. In your own build, change `DEFAULT_REPORT_URL` in `reporting.py`, or leave it empty to send no reports. The relay runs free on Cloudflare Workers (`telegram-relay/cloudflare/`) or on your own server. It never reports private "only this computer" sites, files or secret settings, and the app tells users this in plain words.
- The developer is told once about each new or updated install, with its IP address, approximate place, system and computer model. One line on the first screen says so, [RULES.md](RULES.md#what-the-app-tells-its-developer) has the full list, and nothing is sent before the user presses **Continue**.

- Node.js 24 is included in the Windows and Ubuntu apps, so React, Next.js and Express projects work without installing anything. A Node.js that is already on the computer is used first.
- Python projects without a `requirements.txt` work: the well-known packages their code uses, such as Flask, Django or python-telegram-bot, are installed from a fixed list. Other names are never installed; the build log tells you to add them yourself.
- The Cloudflare relay can send users, projects and security alerts to three topics of a Telegram group, tells you about each new user once, and asks you to look at sites with words that scams often use.
- Bots are reported too, with the public @name of a Telegram bot. The bot's token is used only on its owner's computer to look that up.
- Block buttons in Telegram. The developer can turn off one public site or bot, or all of them on one computer, when they break [the rules](RULES.md). A site only loses its public address and still works on that computer; a bot stops. Files stay. The app says why and how to ask about a mistake. An unblocked site comes back by itself. Needs the Cloudflare relay.

### Security
- Nginx 1.30.9 and cloudflared 2026.12.2 are included. Nginx fixed several security holes after 1.30.6.
- The relay accepts button presses only from Telegram and only from the developer's own chat, refuses very large reports, and limits how many reports one sender can make.
- The desktop window opens only its own control page, and no other program's page on this computer.

### Changed
- A frontend or dynamic site without `--subdomain` now gets a free address instead of stopping with an error.
- Services have no memory limit unless you set one. The old default stopped apps above 512 MB again and again. Records that still hold the old default are upgraded.
- A crashing service is retried forever, with pauses that grow to 5 minutes. Before, it stayed offline after about 30 seconds of failures.
- Builds no longer block other projects. `stop`, `start` and `deploy` for one project work while another one builds.
- The supervisor uses less than half the idle CPU and about half the memory.
- `--json` works for `start`, `stop` and `restart`.

### Fixed
- **Updating a project no longer empties its database.** A database file or an uploads folder next to the app's code was replaced by the copy in the project folder at every update, and was gone after the second one. Both now stay through updates, going back a version, and removing and adding the project again. `speiihos deploy NAME --reset-data`, or **Reset saved data** in the app, starts again with the files in the project folder, and going back a version undoes that.
- A healthy project no longer shows "restarting" for a moment when one of its helper programs ends while the app measures memory.
- A `requirements.txt` saved by PowerShell (UTF-16) is understood when the app looks at a project.
- On Windows, saving could fail with "refused a file operation" while the app was reading the same file. Both now wait a moment and try again.
- An unbuilt frontend project is no longer published as source code. Private files such as `.env`, keys and service-account files are never copied to a public site.
- The first `host-front` runs the build command.
- API routes such as `/api/uploads/photo.png` are no longer answered as missing static files.
- Changes to a site or an API link are reported as done only once Nginx really serves them.
- `/.well-known/` is reachable, as domain verification needs it.
- Apps receive the real visitor address behind Cloudflare instead of `127.0.0.1`.

## [0.3.8]

### Added
- Automatically load per-service variables from `env/<service-name>/.env` inside the Speiihos home directory. These override the project's `.env`, apply to builds and runtime processes, and survive deploys, rollback and removal. Restart a service to apply edits.
- Hosting output, inspection and dry-run previews show the managed environment file path without displaying its contents. UTF-8 environment files with a BOM are supported.

## [0.3.6]

### Fixed
- Live log following retries when rotation temporarily removes a log, detects clear-and-regrow changes, and preserves UTF-8/CRLF sequences split between polls. Follow mode displays an explicit status message.
- Windows backend, bot and infrastructure processes use a windowless console so nested npm/CMD children do not open a terminal window. Build/dependency commands also suppress console windows while retaining captured logs.

### Added
- `speiihos link --preserve-prefix` forwards the public API prefix to backends that already define routes such as `/api/projects`. Existing links keep stripping the prefix by default; `--strip-prefix` explicitly restores that behavior.
- Route inspection reports `strip_prefix`, and the selected mode persists across deploys, rollbacks and restarts.

## [0.3.5] - 2026-10-20

**Major security, reliability, and usability revision**

This release supersedes conflicting behavior from v0.1 architecture. Existing installations should run `speiihos migrate` and review public API routes.

### 🔐 Security Enhancements

#### Added
- **Private-by-default APIs**: New backend services no longer auto-link to frontends
  - Explicit linking required: `speiihos link frontend api --prefix /api`
  - Added `unlink` command to remove public API mappings
  - Inspect shows all current route mappings

- **Credential Isolation**
  - Hosting credentials moved to separate `credentials.json`
  - Optional secure OS keyring support via `credential_store=keyring`
  - Hosting tokens excluded from app/build process environments
  - Migration command moves legacy credentials safely

- **Container Isolation** (Linux + rootless Podman)
  - Read-only `/app` code mount
  - Writable `/data` for persistent storage only
  - Dropped capabilities and no-new-privileges
  - CPU/memory/PID resource limits enforced
  - Secrets via private env file, never command args

- **Environment Sanitization**
  - Apps inherit only platform allowlist + explicit `env_allow`
  - Reserved: `CLOUDFLARE_API_TOKEN`, `SPEIIHOSTING_*` names
  - App `.env` files parsed without shell evaluation

### 🚑 Reliability Improvements

#### Added
- **HTTP Health Monitoring**
  - Configurable path, expected status, body substring matching
  - Per-request timeout, interval, consecutive failure threshold
  - Startup timeout with health gate before promotion
  - Ongoing background checks with auto-restart

- **Durable Deployment Recovery**
  - Journaled promotion phases: `prepared` → `promoting` → `committed`
  - Automatic recovery on next supervisor/CLI pass
  - `speiihos recover` for manual intervention
  - Failed health checks trigger automatic rollback

- **Complete Offline Rollback**
  - Previous release retained with installed dependencies
  - `speiihos rollback` needs no registry downloads or rebuilds
  - Separate Python environments reused across releases

- **Persistent Data Storage**
  - `SPEII_DATA_DIR` (or `/data` in containers) survives deploys
  - `--purge-data` required to delete uploads/databases
  - `--reuse-data` attaches existing data to rehosted service

- **Release Disk Budget**
  - Default 4096 MiB per site (configurable)
  - Includes candidate/live/previous/environments
  - Promotion blocked when budget exceeded or <128 MB free

### 🎯 Usability Features

#### Added
- **Project Manifests** (`speiihosting.toml`)
  - `speiihos project init --type frontend|dynamic|backend|bot`
  - `speiihos project validate` checks schema and sensitive names
  - CLI flags override manifest values explicitly
  - Schema version 1 for projects, version 2 for state

- **Dry-Run Previews**
  - `--dry-run` and `--json` output for all hosting commands
  - Shows commands, ports, routes, health config, isolation
  - No state changes or package installs during preview

- **Inspection and Verification**
  - `speiihos inspect <name>` shows full service details
  - CPU/memory metrics, restart counts, disk usage
  - Recovery state, enforced limits, public routes
  - `speiihos verify <name>` explicitly tests public HTTPS

- **Migration Command**
  - `speiihos migrate` upgrades v1 → v2 state
  - Moves credentials out of `config.json`
  - Preserves existing API links (review with `inspect`)

- **Separate Build Logs**
  - Build output isolated from runtime logs
  - `speiihos logs <name> --build` shows install/build history
  - Both streams rotate at 5 MB with 1 backup

### ⚡ Performance Optimizations

#### Changed
- **Configuration Caching**
  - Cached by file mtime/size/inode
  - Reduces repeated JSON parsing in supervisor loop

- **Metrics Writes**
  - Lifecycle transitions publish immediately
  - Disposable metrics coalesced (default 2s, configurable 1-60s)
  - No fsync for reconstructible runtime state

- **Nginx Improvements**
  - Upstream keepalive for backend connections
  - Conservative immutable caching for hashed assets
  - HTML revalidates with `no-cache`
  - Streaming mode disables proxy buffering (SSE/streaming)
  - Bounded request body size and timeouts

- **Dependency Handling**
  - Package download caches reused safely
  - Writable installed dirs never shared between releases
  - Strict mode requires lockfiles with hashes

### 🏗️ Infrastructure Changes

#### Added
- **Supply Chain Hardening**
  - `binaries.json` requires SHA-256 for direct downloads
  - CI actions pinned to full commit SHAs
  - `uv.lock` and `requirements-dev.lock` with hashes
  - `pip-audit` checks pinned dependencies

- **Test Coverage**
  - 82 tests (up from 78) on Python 3.10/3.12/3.14
  - Real temporary Nginx in integration tests
  - HTTP health failure/auto-restart scenarios
  - Interrupted promotion at each phase boundary
  - Offline rollback with dependency snapshots
  - Secret filtering in real child processes

#### Changed
- **Default Nginx Port**
  - New installations: `127.0.0.1:8080` (unprivileged)
  - Existing ports preserved during migration
  - System Nginx config untouched

- **State Structure**
  - `credentials.json` separate from `config.json`
  - `sites/<name>/candidate/` during deployment
  - `sites/<name>/transaction.json` promotion journal
  - `sites/<name>/previous.json` runtime metadata
  - `sites/<name>/data/` persistent app storage

### 🐛 Bug Fixes

#### Fixed
- **Windows Logging** (2026-10-20 follow-up)
  - Log reader now decodes UTF-8 incrementally
  - Complete lines assembled across pipe reads
  - CRLF normalized, incomplete tail flushed at EOF
  - Long lines segmented at 8192 chars to bound buffers

- **Node Dependencies on Windows**
  - npm rollback fixture uses versioned `.tgz` packages
  - Tests verify physical directories, not junctions
  - Directory links unsafe after release rename on Windows

- **CI Startup Timeouts** (2026-10-20 follow-up)
  - HTTP readiness uses HTTP response directly
  - Concurrent test backends bypass reverse DNS
  - Health tests allow 10s startup, 25s transitions
  - Failed tests include bounded runtime/service logs

### ⚠️ Breaking Changes

#### Changed
- **API Exposure Behavior**
  - Old: Backends auto-linked to frontends
  - New: Explicit `speiihos link` required
  - **Action**: Run `speiihos inspect` on each site after migration

- **Credential Storage**
  - Old: API tokens in `config.json`
  - New: Separate `credentials.json` (or keyring)
  - **Action**: `speiihos migrate` handles this automatically

- **Deployment Semantics**
  - Old: Undefined promotion recovery
  - New: Journals prevent inconsistent state
  - **Action**: Interrupted deploys auto-recover on next command

### 📋 Migration Checklist

If upgrading from v0.1:

1. **Run migration**: `speiihos migrate`
2. **Review API routes**: `speiihos inspect <name>` for each service
3. **Remove unwanted links**: `speiihos unlink <frontend>` if needed
4. **Move persistent data**: Store uploads/DBs in `SPEII_DATA_DIR`
5. **Configure health checks**: Add `[health]` section to manifests
6. **Test public URLs**: `speiihos verify <name>` for HTTPS verification

### 🔮 Known Limitations

- **Platform Verification Incomplete**
  - OS startup/power behavior not tested on all targets
  - Podman cgroup enforcement tested via mocks only
  - Keyring integration needs per-platform validation

- **Operational Constraints**
  - Fixed-port restarts have brief interruptions
  - Database migrations/external APIs not auto-rolled back
  - macOS closed-lid operation hardware-dependent
  - Container image storage outside release budget

See [documentation.md](documentation.md#verification-and-release-limits) for complete list.

---

## [0.1.0] - 2026-XX-XX (Historical Reference)

**Initial implementation** - Original v1 architecture

### Added
- Four hosting modes: frontend, dynamic, backend, bot
- Cloudflare Tunnel integration for HTTPS
- Private Nginx instance on port 80
- Process supervision with auto-restart
- Cross-platform support (Windows, macOS, Linux)
- Deployment from isolated staging directories
- Basic rollback support
- Log rotation at 5 MB per service

### Architecture Notes
- Backends auto-linked to frontends (changed in v0.2)
- Credentials in main `config.json` (changed in v0.2)
- No deployment recovery (added in v0.2)
- Basic process health only (enhanced in v0.2)

---

## Release Schedule

### [released]

#### Planned for 0.3.0
- Registry publication (npm, PyPI)
- Hosted installer URLs
- Complete target-environment validation
- Performance benchmarks
- Multi-tenant scenarios
- Extended framework detection

#### Under Consideration
- Web dashboard UI
- Database backup integration
- Multi-machine clustering
- Let's Encrypt direct integration
- GitHub Actions deployment workflow

---

## Version History Quick Reference

| Version | Date | Key Feature | Status |
|---------|------|-------------|--------|
| **0.2.0** | 2026-10-20 | Security & reliability overhaul | ✅ Local validation |
| 0.1.0 | 2026-XX-XX | Initial implementation | 📚 Historical |

---

## Compatibility Matrix

### v0.2.0 Requirements

| Component | Minimum Version | Tested Versions |
|-----------|----------------|-----------------|
| Python | 3.10 | 3.10, 3.12, 3.14 |
| Nginx | 1.18+ | Latest stable |
| cloudflared | 2024+ | Latest official |
| Podman (optional) | 4.0+ | Rootless mode |
| Node.js (apps) | 18+ | 18 LTS, 20 LTS |

### Platform Support

| OS | Architecture | Status | Notes |
|----|-------------|--------|-------|
| **Linux** | x64, ARM64 | ✅ Tested | CI validated |
| **macOS** | x64, ARM64 | ✅ Tested | CI validated |
| **Windows** | x64 | ✅ Tested | CI validated |
| Windows | ARM64 | ⚠️ Untested | Should work |

---

## Upgrade Paths

### From 0.1.0 → 0.2.0

**Automatic**:
- State schema upgrade on first command
- `speiihos migrate` for explicit upgrade

**Manual Review**:
- Check `speiihos inspect` for each service
- Verify API routes still desired
- Update health checks in manifests

**Breaking Changes**:
- APIs no longer auto-expose
- Credentials storage location changed

### From 0.2.0 → 0.3.0 (future)

**Expected**:
- No breaking changes planned
- Optional new features
- Registry package updates

---

## Support & Resources

- **Documentation**: [USERGUIDE.md](USERGUIDE.md)
- **Architecture**: [documentation.md](documentation.md)
- **Development**: [plan.txt](plan.txt)
- **Issues**: GitHub Issues (when published)
- **License**: MIT

---

*For detailed technical changes, see commit history and [documentation.md](documentation.md)*
