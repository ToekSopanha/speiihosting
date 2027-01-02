# SpeiiHosting 0.2 operating manual

## What changed in 0.2.0

Implementation record dated 2026-10-20. These features are implemented in this checkout; registry publication remains a separate release step.

| Area | Added or updated | Benefit for users |
| --- | --- | --- |
| API exposure | New backends stay private until explicitly linked; `unlink` and route inspection are available. | Users choose which APIs become public. |
| Credentials and environments | Hosting credentials are stored separately from settings, with an optional secure OS keyring; app/build environments exclude hosting tokens. | Reduces accidental credential exposure. |
| Health and status | Configurable HTTP checks, ongoing monitoring, restart thresholds and explicit public HTTPS verification. | Reports application readiness and helps recover unhealthy managed services. |
| Deployment recovery | Durable promotion journals, automatic recovery and one complete previous release with dependencies. | Interrupted deployments can recover; rollback needs no package downloads or rebuild. |
| Persistent storage | A separate application data directory and a configurable release disk budget. | Deployments retain uploads/databases and bound release storage. |
| CLI usability | Validated `speiihosting.toml`, `project init`/`validate`, dry-run previews, JSON output, `inspect`, `recover`, `migrate` and `verify`. | Makes setup repeatable and planned changes easier to review. |
| Performance | Cached configuration, less frequent metrics writes, upstream keepalive, conservative asset caching and streaming support. | Reduces repeated work while keeping HTML fresh and streams usable. |
| Runtime isolation | Optional Linux rootless Podman adapter with pinned images and CPU/memory/PID limits. | Provides stronger isolation than native processes for compatible projects. |
| Logs and dependencies | Separate build logs, strict dependency installation, locked development dependencies, checksum-verified binaries and hardened CI configuration. | Makes troubleshooting and dependency changes easier to review. |

### Existing installation migration

1. Run `speiihos migrate` to persist version 2 state and move hosting credentials out of general settings.
2. Review each site's public routes with `speiihos inspect NAME`; existing recorded links are preserved. Use `speiihos unlink FRONTEND` to remove an unwanted API mapping.
3. Store writable uploads/databases in `SPEII_DATA_DIR` (or `/data` with Podman). Files an app writes next to its own code are also carried from release to release; see below.
4. Configure a meaningful health endpoint in the project manifest or hosting options, then use `speiihos verify NAME` when public HTTPS should be checked.

New installations default to loopback Nginx port **8080**. Migration preserves an existing configured port. Native apps still share their OS user's file permissions; the optional container adapter requires an appropriate Linux runtime.

Initial implementation validation: **78 tests passed**, including real temporary Nginx and native process workflows; lint, formatting, Python/npm packaging and the hashed dependency audit passed. The audit reported no known vulnerabilities in the checked dependency set. The pinned cloudflared download passed checksum and CLI flag checks without connecting an account. Live Cloudflare account/DNS operations, Podman resource enforcement, secure OS keyring integration and OS startup/power behavior still require their target environments. See [Verification and release limits](#verification-and-release-limits).

### CI startup follow-up (2026-10-20)

GitHub Actions reported readiness timeouts in the health rollback, ongoing health restart and backend supervisor tests. The follow-up changes address resolver dependencies and short timing budgets in those tests, and improve readiness handling:

- HTTP-enabled services use the HTTP response as their listener check, avoiding a separate empty TCP connection. Services without HTTP health retain their TCP listener check. Startup errors include the last process state and HTTP health/status when available.
- Shared test backends use a concurrent loopback HTTP server, bypass reverse DNS and send an explicit Content-Length. Local test requests ignore inherited proxy settings. Health tests allow ten seconds for startup and up to 25 seconds for monitoring transitions; the production default startup timeout remains 30 seconds.
- Failed tests include the last 8 KiB of runtime state and each service/infrastructure log in pytest output, captured before fixture cleanup. Configuration and credential files are excluded.
- New regression cases require a healthy HTTP response for readiness and reject an HTTP 503 response without an extra TCP probe.

Local follow-up validation: **80 tests passed on Python 3.12 and 80 on Python 3.14**, each with real temporary Nginx on macOS. Ruff lint and formatting passed. An intentional isolated failure also confirmed that runtime/log tails appear in the report, earlier log content is bounded, and credential files are excluded.

The [subsequent remote run](https://github.com/ToekSopanha/speiihosting/actions/runs/39372732061) passed every Linux/macOS job on Python 3.10/3.12/3.14. All three Windows jobs reported the Node rollback and bot log failures addressed in the next follow-up.

### Windows logging and local Node dependencies (2026-10-20)

The log reader previously added a newline after every pipe read. A single print can span several reads, so `v1 env-loaded` could become several separate log lines. UTF-8 characters split across reads could also be corrupted. The reader now decodes incrementally and assembles complete lines, normalizes CRLF, flushes an incomplete tail at EOF, and emits long lines in segments of at most 8192 characters to keep buffering bounded. A deterministic fragmented-output regression failed before this fix and passes afterward.

The Node rollback fixture now installs versioned local .tgz packages and verifies that the installed dependency is a physical directory after hosting, deployment and rollback. It checks both the deployed dependency version and the restored original version without reinstalling. This keeps the test focused on a complete runnable dependency snapshot. npm permits local directory dependencies to be linked, and Windows junction targets are absolute, making candidate-directory references unsafe after a release rename. See [npm local package installation](https://docs.npmjs.com/cli/v10/commands/npm-install/) and [Node filesystem link behavior](https://nodejs.org/docs/latest-v22.x/api/fs.html#fssymlinktarget-path-type-callback).

For Windows applications with local dependencies, use packaged .tgz files inside the source project or registry packages, and regenerate/commit the corresponding lockfile. A dependency can be referenced as `"local-dep": "file:./vendor/local-dep-1.0.0.tgz"`. Directory/workspace links tied to a candidate/live path are not portable release snapshots. SpeiiHosting does not automatically rewrite those links.

Local validation: **82 tests passed on Python 3.12 and 82 on Python 3.14**, each including real temporary Nginx on macOS. Ruff lint and formatting passed. The real npm deployment/rollback fixture also passes with the new package archives and physical-directory assertions.

The updated full remote matrix, especially Windows Python 3.10/3.12/3.14, still needs a rerun after these changes are pushed.

## Contract and trust model

The version 2 amendment at the top of plan.txt supersedes the historical version 1 plan. The CLI supports frontend, dynamic, backend and bot services across Windows/macOS/Linux. Optional rootless Podman isolation currently targets Linux with cgroup v2; native process mode remains available for trusted projects on every platform.

A native application and the supervisor use the same OS account. A compromised native app can therefore access files permitted to that account. Detached processes, Python virtual environments, environment allowlists and directory permissions do not create a separate filesystem identity. Stronger isolation uses the Podman adapter or an independently administered OS account. Public `/api` routes still require authorization, including when their backend listens only on loopback. Cloudflare Access can protect private administrative applications.

## Setup, installation and supply chain

Install from source with pip, the npm launcher, or scripts/install.sh / install.ps1. The npm bundle includes the Python source and pinned binary manifest; the first invocation creates a private CLI environment if needed. Publishing registries and installer domains is a separate release activity.

`init` can install Nginx/cloudflared and configure either an API-token-managed tunnel or browser-authenticated local tunnel. New configurations use nginx_port=8080, autostart=true and sleep_prevent=false. Existing nginx_port values remain unchanged on migration. Setup uses a hidden API-token prompt or CLOUDFLARE_API_TOKEN. Noninteractive setup requires a token and an explicit domain when more than one zone is available.

Prefer OS package managers for system dependencies. Direct downloads use only pinned URLs and reviewed SHA-256 checksums in src/speiihosting/binaries.json. Missing platform entries or digests fail with an actionable package-manager alternative. A download is bounded to 128 MiB and checked before installation; unpacked archives are bounded and traversal paths rejected. Hashes protect integrity relative to the checked-in manifest; they do not establish that arbitrary publisher code is safe. Updating the manifest requires a reviewed release change.

Cloudflare token permissions are Account Cloudflare Tunnel Edit, Zone Read and DNS Edit, plus Cache Purge for cache invalidation. Scope tokens to the relevant account/zones and rotate them when exposure is suspected. Browser login cannot automatically delete DNS through the API or purge caches; use the dashboard or switch to token setup.

The repository has a universal uv.lock and a hashed requirements-dev.lock export. CI installs with `uv sync --locked --all-extras`, checks formatting/tests/builds and audits the pinned list. External GitHub Actions are pinned to full commit SHAs, workflow permissions are read-only, and Dependabot proposes uv/action updates. GitHub Actions cannot be tested end-to-end until the workflow runs remotely.

## State, migrations and credentials

`SPEIIHOSTING_HOME` defaults to ~/.speiihosting (also %USERPROFILE% on Windows). When the user chose another data folder in the app, `~/.speiihosting/location.json` names it (`location.py`) and every entry point follows it; the variable still wins. It can change only while no project is registered, because virtual environments and generated files hold full paths. A missing chosen folder is an error, never an empty start.

```text
config.json                      version 2 public settings; no hosting tokens
credentials.json                 private file-backed hosting credentials
env/<name>/.env                   optional per-service app environment overrides
services.json                    versioned desired state and runner definitions
registry.json                    derived port index
runtime.json                     disposable observed status/metrics
state.lock / daemon.lock         OS-backed locks
bin/                             private dependency executables
nginx/nginx.conf                  private main configuration
nginx/speiihosting.d/             enabled and disabled per-site files
tunnel.yml                       JSON-compatible YAML tunnel ingress
pids/                            PID/creation-time/generation records
sites/<name>/live/               current immutable-by-workflow release
sites/<name>/previous/           complete runnable previous release
sites/<name>/previous.json       previous runtime metadata
sites/<name>/candidate/          prepared deployment candidate
sites/<name>/transaction.json    durable promotion/recovery journal
sites/<name>/environments/       referenced Python environments
sites/<name>/data/               persistent writable application data
logs/                            separate bounded worker/build/infrastructure logs
```

Settings and service models reject unknown fields/unsupported future versions. Version 1 files are upgraded in memory; `migrate` persists version 2 and separates credentials. Existing recorded API mappings remain intact because their original intent cannot be inferred; review with inspect and remove unwanted mappings with unlink. General configuration output redacts in-memory tokens, and saved config.json contains none.

App environments load the deployed project's `.env`, followed by `env/<service-name>/.env` under the active Store home. The managed file overrides project values and is used for dependency/build commands, native workers and Podman app environments. Inherited allowlisted variables have lower precedence; Speiihos-controlled `HOST`, `PORT` and data-directory settings are applied last. Both files filter reserved hosting credential names, disable dotenv interpolation and accept UTF-8 with or without a BOM. Values are not added to the service registry or inspection/preview output. The managed file remains outside release copies and survives rollback, remove and `--purge-data`; delete it explicitly when its configuration is no longer needed. Changes take effect at restart or deploy, not while a worker is already running. Static build changes require deploy. The per-service folder is created during hosting; it can also be created manually before the first host command.

The file credential backend uses the private root (POSIX 0700) and files (0600). Optional `credential_store=keyring` requires the secrets extra and a supported secure native keyring; plaintext or unavailable providers fail rather than silently weakening storage. Headless environments should keep the private-file provider when a keyring cannot unlock. Switching to keyring saves credentials and publishes the new provider before deleting the old file copy.

Critical writes use temporary files, file fsync, replacement, and a parent-directory fsync on POSIX. Disposable metrics use replacement without fsync. Configuration reads are cached by modification time, size and inode. services.json is authoritative; registry.json is derived. CLI mutations are serialized by an OS lock; runtime state is written independently by the supervisor.

## Project manifests and command semantics

`project init --type frontend|dynamic|backend|bot` generates speiihosting.toml. Existing files require --force to replace. `project validate` checks schema and sensitive names. The manifest supports name, type, subdomain/domain, port, dir, run/build, explicit backend/frontend links, install/auto_port/existing flags, webhook mode, env_allow, health, resources, streaming, strict_dependencies, isolation, image and reuse_data. Schema version is 1 for project files and 2 for persistent global/service state.

CLI flags override only values actually supplied. The --config option selects an alternate manifest. Deploy refreshes explicitly recorded runtime settings from the source's default manifest; service identity, ports and published routes remain registered management decisions. Use link/unlink to change API mappings.

Hosting commands support --dry-run and --json. Deploy and rollback also preview without mutating hosting state. A preview lists commands, intended builds/installations, requested ports, public routes, isolation and health. It does not claim that a port is free, an image is present, a dependency is installed or a public URL is reachable. Those checks occur when applying the command. `--non-interactive` before the subcommand prevents setup/config prompts. JSON is supported by host/deploy/rollback/list/inspect/recover/migrate/verify and by the global output option for structured commands.

Names, DNS labels/domains, API prefixes, ports, health paths, environment allowlists and pinned image references are validated. Source staging rejects escaping links and directory symlinks. Source control, caches, preexisting node_modules and virtual environments are excluded from source copies; dependencies needed by the candidate are installed independently. Complete previous releases retain their installed dependencies.

## Environments, secrets and builds

The supervisor inherits only a platform environment allowlist. Apps inherit that minimal environment plus explicit env_allow variables and their own .env, parsed without interpolation or shell execution. Hosting API/tunnel variables and SPEIIHOSTING_* names are reserved and are never injected into apps or build commands. Other shell credentials, preload flags, SSH agent sockets and Python paths are absent unless explicitly permitted as app inputs.

Native apps receive loopback HOST/HOSTNAME/NITRO_HOST, selected PORT/NITRO_PORT, PYTHONUNBUFFERED and SPEII_DATA_DIR. Custom applications must honor those values; the tool cannot rewrite a hard-coded listener. A project's own code can still print its secrets, so application logging must avoid credential output.

Node installation uses npm ci when package-lock.json exists and npm install otherwise. In strict mode a lockfile is required. Python uses requirements.lock when present, then requirements.txt, or a pyproject installation. Strict Python mode requires a complete pinned requirements file with hashes and uses pip --require-hashes --only-binary=:all:. Detected ASGI/WSGI server dependencies must already be included in that lock; strict mode does not add unpinned extras. Ordinary mode can install detected server runtimes. Python environments are kept at stable paths outside release directories and cleaned only when neither live nor previous metadata references them.

Next.js/Nuxt and generic dynamic Node build scripts run in the candidate when present. Static initial hosting publishes an existing build; later frontend deploys can rebuild in an isolated workspace. --run and --build are explicit shell commands and execute with the current user's authority in native mode. Trust their source and dependencies.

## Runtime adapters and resource controls

The native adapter runs detached subprocesses with independently drained output and PID creation-time checks. Hosting as root is rejected, for websites too: Nginx started by root reads files as the user `nobody`, who cannot open root's folders, so every page would be an error 500. It provides a best-effort process-tree RSS ceiling; CPU and PID controls are reported as unenforced in inspect. Builds have a finite timeout. Native mode is intended for trusted projects.

On Windows, the supervisor and managed workers use `CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP`, and build/dependency commands use `CREATE_NO_WINDOW`. This allows npm/CMD descendants to inherit a windowless console, with output still captured in Speiihos logs. `DETACHED_PROCESS` alone can allow descendants to open a visible console; combining it with `CREATE_NO_WINDOW` causes Windows to ignore the latter ([Windows process creation flags](https://learn.microsoft.com/en-us/windows/win32/procthread/process-creation-flags), [CPython console-launch issue](https://github.com/python/cpython/issues/85785)). Restart the supervisor after installing this fix so existing workers are relaunched with the new flags. Windows console integration tests exercise a batch launcher and nested child process; they require a Windows runner.

The optional Podman adapter requires a non-root runtime, cgroup v2 and delegated CPU/memory/PID controllers. Images must be prebuilt and referenced by an immutable sha256 digest. It sets a non-root user with keep-id mapping, a read-only root filesystem, no capabilities, no-new-privileges, an init process, bounded tmpfs, memory/CPU/PID limits and loopback-only published ports. Only that service's staged project and data directory are mounted; hosting credentials, runtime sockets and the user's home are not mounted.

The image supplies its runtime/dependencies; host installs/builds are skipped. `/app` is a read-only code mount and `/data` is writable persistent storage. Image dependencies must remain available outside the mounted source tree. Application host/port variables use 0.0.0.0 inside the container. Secrets go through a private env file outside the code mount, never command argument values or the Podman client's environment. Multiline values require a separate data file. Container ownership labels and generation records are checked before cleanup. Outbound networking remains available; enforce API authorization and any required egress restrictions independently.

Contract tests verify the generated restrictions and rejection of rootful/unsupported configurations. Live container isolation/resource enforcement requires a Linux Podman environment and has not been established by mocked tests. It is not a multi-tenant security certification.

## Health, supervision and status

The daemon reconciles processes roughly every 250 ms. Configuration is cached; disposable metrics normally publish every two seconds or immediately on lifecycle transitions. `metrics_interval` is configurable between 1 and 60 seconds. Independent process trees and bounded health probes keep worker failures separate. Infrastructure failures are recorded without preventing unrelated native workers from being supervised.

HTTP health supports a local path, expected status, optional expected response substring, per-request timeout, interval, consecutive-failure threshold and startup timeout. Responses are bounded, redirects disabled and inherited proxy settings ignored. Without an explicit health configuration, newly managed HTTP services use a basic non-5xx response at `/`; configure a meaningful endpoint to validate application dependencies. Bots without a port use process startup checks.

A new app must stay running for at least one second and pass its readiness check before promotion commits. HTTP-enabled services use their HTTP probe as the listener/readiness check; other port-based services use a TCP check. Failed candidates restore the original release. Ongoing health failures trigger restart of the managed app after the configured threshold; externally managed listeners are observed without being killed. Worker exits use exponential delay capped at ten seconds; more than five exits in sixty seconds stops the crash loop. Restart/start changes the generation and clears that worker's crash state.

`list` displays health, restart count, CPU and memory. Native metrics cover the process tree; container payload usage should be checked with podman stats (the local process snapshot covers its client). `inspect` adds routes, configured/enforced limits, disk use, data path, errors and pending recovery. Process startup, local health, cloudflared process startup, tunnel connection (cloudflared's connection PID file) and public HTTPS verification are distinct stages. `verify name` performs an explicit public request and records its result/time; deployments and lifecycle changes invalidate the verified flag. Access-protected sites may require external authenticated validation.

`service stop` preserves desired running states for service start. Closing a CLI terminal does not close managed output pipes or application sessions. Startup restores user-session services through LaunchAgents, systemd user units or Windows logon tasks; Linux before-login startup requires lingering. Native startup/power behavior still needs verification on each target OS.

## Nginx routing and caching

The private Nginx instance uses explicit -p/-c paths, binds loopback and shares one port across server_name vhosts. Unknown hosts return 404. New APIs have no public mapping until an explicit link. By default, `/api/users` becomes `/users` at the backend. Use `speiihos link frontend backend --prefix /api --preserve-prefix` when the backend expects `/api/users`; `--strip-prefix` restores the default. The mode is persisted with the frontend and survives deploy, rollback and restart. Inspect reports `strip_prefix` for frontend and backend routes. Existing service records without `api_strip_prefix` retain prefix stripping. Stopping a backend returns 503 on its linked route. A bot gets public routing only in explicit webhook mode.

When upgrading a running installation to a core that adds service fields, stop the supervisor with `speiihos service stop`, install the updated core, then run `speiihos service start` before changing links. This ensures the supervisor reads the new service format; desired running states are retained during the stop/start.

Changes are validated with nginx -t before reload and restore the previous managed files on failure. Stopped vhosts use .conf.disabled. Dotfiles are denied. HTTP settings disable server version output, bound request-body size/timeouts, enable sendfile/gzip, set nosniff/referrer headers and use upstream keepalive. WebSocket upgrade headers remain supported; streaming=true disables proxy buffering for SSE/streaming routes. API/application responses are not cached by a proxy cache.

HTML/SPA routes revalidate with no-cache. Common assets under assets/static get a short cache. Hexadecimal fingerprinted filenames get a one-year immutable cache; Next.js's versioned static namespace retains immutable caching. Conservative filename detection can leave other build hash formats on shorter caching. Missing assets return 404, not index.html.

Server code never goes into a public web root (`PRIVATE_FILES`, `SERVER_CODE` and `PYTHON_CODE` in `projects.py`), and Nginx answers 404 for the same code names, which also covers releases made before this existed. `.py` files are the exception when a page or script of the site runs Python in the browser (`browser_python`): each release is checked again when its Nginx settings are written. File names cannot show that a `.js` or `.json` file is meant for a server, so those are public.

Cloudflare API mode creates proxied CNAMEs without overwriting unrelated records. Matching reused records are not owned and are not deleted. Ingress retains unrelated hostnames and ends with a catch-all 404. Removing an owned record checks its current target first. DNS/API operations remain external side effects; a network failure or power loss between remote creation and saving its record ID can require dashboard reconciliation. The local filesystem journal does not claim a transaction across Cloudflare and the disk.

## Deployment state machine and storage

A deployment prepares a candidate and its dependencies/build output without changing live. It checks a per-site release/environment budget (default 4096 MiB) and at least 128 MiB free space before promotion. Data files and external container image storage are outside that release budget.

The journal records old desired state, the new runtime, prior metadata and whether live/previous existed. Its phases are:

1. prepared: candidate is ready; live is still original.
2. promoting: intent is durable before pausing and directory changes.
3. committed: new desired state, health and previous metadata are durable; obsolete backup cleanup may finish later.

During promotion, previous moves to .obsolete, live moves to previous, and candidate becomes live. Failures restore old files and runner state. A pending uncommitted journal is recovered on the next supervisor or management pass; a committed journal only finishes cleanup. Recovery is idempotent across interrupted restoration. Unknown/corrupt journals preserve evidence and quarantine affected processes; failures are shown as recovery_required. Public routing is disabled for affected sites when safely possible, and paused if safe quarantine cannot be validated. Other workers continue.

One complete previous release is retained. Rollback copies it as a candidate and reuses its recorded runner/environment; it does not call package registries or build commands. During a promotion the candidate/obsolete directories can temporarily increase disk use, so budget for staging as well as two retained releases. `clean` removes previous and unreferenced environments after pending recovery has been processed.

Fixed-port apps are stopped before the directory switch and restarted afterward. Brief interruptions are expected. Renames are recoverable steps, not a universal atomic directory exchange. Filesystem loss, unreadable original releases and external side effects can still require manual intervention. Journals remain when recovery cannot finish.

Files an app writes next to its own code survive too (`saved.py`). Each release holds `.speiihosting-files.json`, a list of its files with size and time from before its app starts. During an update the app is stopped, and every file that is new or different since then is copied into the next release; the old release keeps its own copy, so a failed update restores the data as it was. Where the project folder has the same file, the saved one wins, except for code, styles and pages. SQLite files move together with their `-wal`, `-shm` and `-journal` files, and a LevelDB folder moves as a whole. Build-tool folders such as `.next`, process leftovers such as `.pid`, and the folders that are never copied (`node_modules`, `tmp`, `.cache` and so on) are left out. Static sites have no running code, so nothing is carried for them. `deploy --reset-data` takes the project folder's files instead. Rollback takes the older code with the newest data, except directly after a reset, which it undoes. Releases made before this existed have no list: databases and folders named `uploads`, `media`, `storage` or `instance` are carried. Normal remove moves saved files to `sites/<name>/kept`, and hosting the project again with saved data brings them back. They do not count toward `release_budget_mb`, but every update needs free space for one more copy. Podman mounts the project read-only, so there only `/data` can be written.

The database a project was made with stays the user's own (`databases.py`). It is recognized from the project's settings, its code, and the connections of the running process tree, in that order of trust; an import alone is only a guess and never turns a project red. Every ten seconds (every two while a stopped project waits for it) a background thread checks if something listens on its port: first in the system's list of listening ports, then with a connection to loopback that sends nothing. When a local database comes back, a crashed worker is tried at once. Passwords and user names are never kept, and nothing about databases is in reports. Podman projects are left out, because they cannot reach loopback.

`SPEII_DATA_DIR` is a separate persistent upload/database location that no update, rollback or reset touches. Normal removal cleans releases/environments/logs while retaining nonempty data; --purge-data explicitly deletes it. Rehosting retained data requires --reuse-data. Database migrations and remote operations need their own backup/rollback plan.

## Logs and daily maintenance

Use logs name -n 500, logs name -f, logs name --build, logs nginx -f and logs speii-daemon. Builds use their own rotating file so concurrent deployment output cannot compete with the live process's rotation handler. `logs size` reports exact file sizes/line counts. Clear with logs clear name or logs clear --all; truncation preserves existing file descriptors. Application handlers rotate at 5,000,000 bytes with one backup. Output is consumed in bounded reads, decoded incrementally and assembled into lines; oversized lines are emitted in segments and incomplete tails flush at EOF. Nginx logs are periodically rotated, so brief overshoot is possible.

Live readers track byte positions and the opened file's identity, retry missing paths during rotation, and compare previously consumed bytes to detect clear-and-regrow changes. Incremental UTF-8 and newline decoding preserve characters and CRLF split between polls. Readers close files between polls so they do not keep Windows logs open across rotation. `-f` displays a status message on stderr and streams application output on stdout; without `-f`, logs is a snapshot. Runtime logs only show application stdout/stderr; `logs nginx -f` shows HTTP access/error logs for public traffic.

Configuration commands support domain, nginx_port, autostart, sleep_prevent, max_upload_mb, metrics_interval, release_budget_mb and credential_store. max_upload_mb (default 100) limits request bodies; Cloudflare applies its own limit of 100 MB on free plans. Sleep prevention is off by default. Linux writes a dedicated logind drop-in effective after reload/reboot; Windows saves/restores the AC lid policy; macOS runs caffeinate, with hardware-specific closed-lid limits. No laptop hardware/thermal or network availability guarantee is implied.

## A website and its API as one project

`pairs.py` recognizes a folder with exactly one website and one API, by what the subfolders contain and then by their names. The API is an ordinary backend service `<name>-api` whose `part_of` names its website; the website links to it as with `link`. The app hides the API service and sends start, stop, update, rollback and remove to both (`Manager.*_pair`). Updates build both releases before either is swapped in, and both get the same `released_at`, so a rollback never mixes versions. CLI commands still act on one service at a time.

`/api` is kept in front of the API's routes when its code has routes that start with it, and stripped otherwise. In the published copy of the website only, `http://localhost:<port>` is replaced by the API's public path.

`released_at` and `revision` (a digest of the project folder, its commands and its secret settings) identify a version. Updating with an unchanged revision still rebuilds, but keeps the older previous release.

## Logs

`process.py` writes each line of a service or a build with an ISO 8601 time and offset. Lines that the supervisor adds start with `SpeiiHosting: `. Nginx writes one access log per site (`speii` format: combined plus the request time) and one log of browser errors. All of them rotate at 5 MB with one older file.

`log_search.py` reads those files for the Logs page. Each file is parsed once, then only its new lines (`LogReader`), and up to 30,000 entries per file stay in memory for two minutes after the last request. Lines of one message, such as a traceback, become one entry. The level comes from what common tools print, from JSON logs, or from an HTTP status. `GET /api/services/<name>/logs/search` takes `last` or `from`/`to` (seconds), `q`, `levels`, `source` and `limit`, and returns entries, counts per level, bars for the chart and the distinct errors. A 5xx request and the error that the API printed within two seconds of it are shown as one problem. This is a small reader for one computer, not Loki: there is no query language and no extra service.

Errors in browsers: Nginx adds `/.well-known/speiihosting/errors.js` after `<head>` with `sub_filter` while it serves a `frontend` site's HTML. The script sends message, stack and page path to `/.well-known/speiihosting/error` on the same site, at most 20 per page view, and Nginx logs them without any other server. `limit_req` allows 30 a minute per visitor address. `browser_errors` on the service turns it off. Pages without a plain `<head>` tag, and sites of type `dynamic`, are served unchanged.

## Free addresses and the control panel

Each site listens on its own loopback port. A site with `--quick` has its own `cloudflared` Quick Tunnel to that port, started with an empty configuration so that a personal `~/.cloudflared/config.yml` is never used. The supervisor asks Cloudflare's DNS service whether the name is published, then requests `/.well-known/speiihosting` through the public address. `inspect` reports `address_ready` only after that request comes back to this computer. The name is not looked up earlier, because some providers answer unknown names themselves and remember that answer.

Deploys and restarts of a project keep its free address. Restarting the supervisor or the computer creates a new one.

## Programs inside the desktop app

The Windows and Ubuntu apps carry Python, Node.js with npm, Nginx and cloudflared, pinned with their SHA-256 in `binaries.json` and the build scripts. `system.py` adds the folder of the bundled Node.js to the end of `PATH`, so a version you installed yourself is used first.

When a Python project has no `requirements.txt`, `requirements.lock` or `pyproject.toml`, `packages.py` reads its imports and installs the ones in its fixed list of well-known packages. An unknown name is never installed, because a typing mistake can be the name of a stranger's harmful package; the build log names it instead. Strict installs (`--strict-dependencies`) never guess.

## Abuse monitoring

The developer can watch for public sites that break the rules. Every copy reports to `DEFAULT_REPORT_URL` in `src/speiihosting/reporting.py`, which is `https://relay.sopanha.digital/report`. In your own build, put your own relay there, or leave it empty to send no reports. When you run the code yourself, `speiihos config set report_url https://...` sends them somewhere else; the installed Windows and Ubuntu apps ignore that setting and `SPEIIHOSTING_REPORT_URL`, so a ban cannot be turned off with it. The supervisor reports the current **public** sites and all bots each time that set changes, and again every six hours while any are public. A report that fails is sent again after five minutes. Each report carries the app version, operating system, the computer's make and model (never its name), a random per-install id, a code of the computer, and for every public site its name, page title, type, framework, public URL, linked API path, start date, whether it is online, and what changed since the last report. The title is read from the site on this computer. Services of the type `bot` are reported once they ran for ten seconds. `bots.py` looks for a Telegram bot token in their environment file, or else in their code, and asks Telegram's `getMe` from this computer for the public @name; only the resulting `https://t.me/` address and the bot's public name are reported, never the token. Short interruptions, such as an update or a restart, are not reported; a site counts as offline after ten minutes, or at once when its owner stops it. On Cloudflare, the relay adds the city and country that Cloudflare guesses for the connection. It never includes private ("only this computer") sites, source files or environment variables. Use an `https://` address so reports are encrypted. Reporting never blocks or fails hosting. The app discloses reporting to its users in the control panel and in the command line. Because the destination is a plain URL, no Telegram token ships in the app; `telegram-relay/` is a small standalone server the operator runs that holds the token and forwards reports to a chat, and `telegram-relay/cloudflare/` does the same on Cloudflare Workers. Tests set `SPEIIHOSTING_REPORT_URL` to an empty value, so their pretend sites are never reported; set it the same way when you develop.

The desktop app and `speiihos app` start with a screen that says what the developer can see. After **Continue**, and after each update, the app posts `{"hello": true}` with the random id, app version, system and computer model. The relay adds the IP address the hello came from, with its approximate place, and sends it to the operator once. It shows the IP address the same way when the first thing it hears from an install is a report, as with the command line, which prints the same notice. It does not save the IP address; it stays in the Telegram chat.

The Cloudflare relay remembers, for each random install id, the app version, system, computer model and the day it was first seen, so it can tell its operator about a new user once.

**The code of the computer** (`machine.py`) is the first 16 hex digits of an HMAC-SHA256, with a fixed key, over Windows' `MachineGuid` or `/etc/machine-id` on Linux. It stays the same after the app is installed again, and changes when the system is. It is sent only after the user accepted the notice that names it. Macs have none.

**Checks** (`telegram-relay/cloudflare/checks.js`). The relay opens each public site and API when it is new and every six hours, reads at most 200 KB of the page and the end of its own scripts, and never follows an address to a private network. Fixed rules choose 🔴, 🟡 or 🟢, for example a bank's name next to a password field, a form that sends passwords to another site, or a page that was blocked before. Workers AI only names the kind of page and describes it in one sentence; it can add a warning but never take one away, because a page can contain text that talks to the AI. Google Safe Browsing is asked too when `SAFE_BROWSING_KEY` is set, with short pieces of hashes instead of addresses. Nothing is blocked by itself. Results are kept for 30 days and the mark of a blocked page for a year.

The relay can also answer that a site is blocked or the computer is banned (`blocks.py`). The supervisor posts `{"check": true}` with the random id and the code of the computer to the same address every 15 minutes, and every 2 minutes in the half hour after a report; the window asks when it opens. The answer is `204`, or `{"blocked": {"computer": false, "sites": ["<first 16 hex digits of the SHA-256 of the site's name>"]}}`. It can also hold `"banned": true`, the reason as `"why"`, the answer to a review as `"review"`, and the newest version as `"latest"`, which the window shows as one line with a link to the download. A ban stops every service and every command except stopping and removing, for each install with the same code. The first public project on a computer waits for one answer from the relay, so a new data folder does not get around a ban. The only effect of a block is that the free address or the domain of that site is no longer served, or that the bot is stopped: no file is touched, a site still works on this computer, private services go on, and nothing from the relay is run. Asking for a new address, updating and restarting do not get around it. The last answer is kept in `blocked.json`, so it holds when the relay cannot be reached. Blocks are accepted only over `https://` (or from this computer), because anyone on the way could change a plain connection. SpeiiHosting's code is public, so someone who changes it can remove this; for them, report the address to Cloudflare. See [RULES.md](RULES.md) for what is not allowed.

`speiihos app` and the desktop app use the same local API (`api.py`). It listens on 127.0.0.1, rejects other Host headers, and requires a random token that is created on every start and never sent in a URL to a server. Anyone who can use your account can control it, as with the command line.

Services have no memory limit unless `--memory-mb` is set. After a crash the supervisor waits 1, 2, 4, 8, 10, 30, 60, 120 and 240 seconds, then tries again every 300 seconds. One minute of stable running resets the delay.

## Verification and release limits

Tests cover secret filtering in real child/build processes, credential migration, previews without side effects, schemas, caching/fsync policy, explicit API exposure, dependency retention, each promotion boundary, recovery retry, HTTP health failure/auto-restart, offline rollback, persistent data, isolation contracts, Nginx validation/routing and package behavior. Real Nginx runs when Nginx is on PATH or SPEII_TEST_NGINX is set.

Cloudflare calls, keyring failure modes and container ownership/restrictions can be tested with mocks. Account authentication/public DNS, native Podman cgroups/keyrings, startup/power changes and remote GitHub Actions require their respective target environments. CI configuration and a passing local suite are not evidence those external integrations have run.

References: [Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/), [Nginx upstream keepalive](https://nginx.org/en/docs/http/ngx_http_upstream_module.html#keepalive), [pip secure installs](https://pip.pypa.io/en/stable/topics/secure-installs/), [Podman run](https://docs.podman.io/en/stable/markdown/podman-run.1.html), [GitHub Actions security](https://docs.github.com/en/actions/reference/security/secure-use).
