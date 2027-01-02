from __future__ import annotations

import hashlib
import os
import platform
import signal
import subprocess
import time

from . import blocks
from .cloudflare import QuickTunnel
from .config import SpeiiError
from .databases import DatabaseMonitor
from .doctor import find_binary
from .health import HealthMonitor
from .isolation import adapter, refuse_root
from .nginx import Nginx
from .ports import listening
from .process import (
    LOG_BYTES,
    Worker,
    close_logger,
    identity,
    logger_for,
    matches,
    terminate_tree,
)
from .reporting import Reporter
from .security import safe_environment
from .storage import Store, atomic_write, file_lock, read_json, write_json
from .system import stay_awake
from .transactions import pending, recover


def fingerprint(store: Store) -> tuple:
    """Cheap change detection for every file that can alter the desired state."""

    def stamp(path):
        try:
            stat = path.stat()
            return stat.st_mtime_ns, stat.st_size, stat.st_ino
        except OSError:
            return None

    return tuple(
        stamp(store.home / name)
        for name in ("services.json", "config.json", "credentials.json", "pids/stop.json", "sites")
    )


def idle(store: Store, workers: dict[str, Worker], stopping_now) -> None:
    """Wait for work: react within 100 ms to changes, but sleep while all is stable.

    A full cycle validates the registry and samples processes. Running it only when
    something changed, or once a second, keeps an idle computer quiet.
    """
    settled = all(w.process and time.monotonic() - w.started_at > 3 for w in workers.values())
    deadline = time.monotonic() + (1 if settled else 0.25)
    before = fingerprint(store)
    while time.monotonic() < deadline:
        time.sleep(0.1)
        if (
            stopping_now()
            or fingerprint(store) != before
            or any(w.process and w.process.poll() is not None for w in workers.values())
        ):
            return


def run(store: Store) -> None:
    with file_lock(store.home / "daemon.lock", timeout=0):
        # Reclaim only recorded process identities from a previous supervisor.
        for path in (store.home / "pids").glob("*.json"):
            record = read_json(path, {})
            if record.get("isolation") == "podman":
                service = store.services().get(path.stem)
                if service:
                    previous = service.model_copy(update={"generation": record["generation"]})
                    adapter(previous).stop(store, previous)
            if matches(record):
                terminate_tree(record["pid"], record["created"])
            path.unlink(missing_ok=True)
        logger = logger_for(store.home / "logs/speii-daemon.log", "%(asctime)s %(message)s")
        workers: dict[str, Worker] = {}
        monitor = HealthMonitor()
        databases = DatabaseMonitor()
        reporter = Reporter()
        last_write = 0.0
        last_transition = None
        failed = {}
        last_recovery_error = None
        quarantined: set[str] = set()
        quarantined_routing = None
        quarantine_public_block = False
        # None until the web server's settings were written by this version.
        unrouted: set[str] | None = None
        stopping = False
        awake = False

        def shutdown(*_):
            nonlocal stopping
            stopping = True

        signal.signal(signal.SIGTERM, shutdown)
        signal.signal(signal.SIGINT, shutdown)
        if hasattr(signal, "SIGHUP"):
            signal.signal(signal.SIGHUP, signal.SIG_IGN)
        (store.home / "pids/stop.json").unlink(missing_ok=True)
        write_json(store.home / "pids/speii-daemon.json", identity(os.getpid()))
        logger.info("Supervisor started")
        try:
            while not stopping:
                if (store.home / "pids/stop.json").exists():
                    break
                try:
                    try:
                        if pending(store):
                            with file_lock(store.home / "state.lock", timeout=0):
                                names = recover(store)
                                if names:
                                    logger.info(
                                        "Recovered interrupted deployment: %s", ", ".join(names)
                                    )
                        last_recovery_error = None
                        quarantined = set()
                    except (SpeiiError, OSError, ValueError) as error:
                        if "Another Speii process holds" not in str(error):
                            quarantined = {p.parent.name for p in pending(store)}
                            if str(error) != last_recovery_error:
                                logger.error("Recovery required: %s", error)
                                last_recovery_error = str(error)
                    settings = store.settings()
                    services = store.services()
                    affected_public = any(
                        s.proxied and (s.name in quarantined or s.backend in quarantined)
                        for s in services.values()
                    )
                    if affected_public:
                        signature = repr(
                            [
                                (name, s.generation, s.status, s.backend)
                                for name, s in services.items()
                            ]
                        ) + repr(sorted(quarantined))
                        if signature != quarantined_routing:
                            try:
                                with file_lock(store.home / "state.lock", timeout=0):
                                    safe = {
                                        name: s.model_copy(deep=True)
                                        for name, s in services.items()
                                    }
                                    for name in quarantined:
                                        if name in safe:
                                            safe[name].status = "stopped"
                                    Nginx(store).apply(safe)
                                    quarantined_routing = signature
                                    quarantine_public_block = False
                            except (SpeiiError, OSError, ValueError, subprocess.SubprocessError):
                                quarantine_public_block = True
                    else:
                        quarantine_public_block = False
                        quarantined_routing = None
                    # The developer's blocks take effect here, whatever the saved settings say.
                    blocked = blocks.blocked(store, services)
                    services = blocks.without_blocked_bots(services, blocked)
                    domains = {name for name in blocked if services[name].full_domain}
                    if domains != unrouted:
                        try:
                            with file_lock(store.home / "state.lock", timeout=0):
                                if any(s.proxied for s in services.values()):
                                    Nginx(store).apply(services)
                            unrouted = domains
                        except (
                            SpeiiError,
                            OSError,
                            ValueError,
                            subprocess.SubprocessError,
                        ) as error:
                            # When another command is busy, try again in the next round.
                            if unrouted is None and "Another Speii process holds" not in str(error):
                                logger.error("Kept the old web server settings: %s", error)
                                unrouted = set()
                    # On a banned computer nothing runs, but the questions to the relay go on.
                    banned = blocks.banned(store) is not None
                    if banned:
                        services = blocks.all_stopped(services)
                    wanted: dict[str, tuple] = {}
                    running = [s for s in services.values() if s.status == "running"]
                    public = any(s.full_domain for s in running)
                    observers: dict[str, QuickTunnel] = {}
                    infrastructure_error = None
                    try:
                        if any(s.proxied for s in running):
                            nginx = Nginx(store)
                            wanted["nginx"] = (
                                nginx.command("-g", "daemon off;"),
                                nginx.root,
                                settings.nginx_port,
                                safe_environment(),
                                None,
                            )
                        quick = [
                            s
                            for s in running
                            if s.quick_tunnel and not s.full_domain and s.name not in blocked
                        ]
                        cloudflared = find_binary("cloudflared", store) if public or quick else None
                        if (public or quick) and not cloudflared:
                            raise SpeiiError("cloudflared is missing; run doctor --install.")
                        for service in quick:
                            if service.name in quarantined:
                                continue
                            empty = store.home / "quick-tunnel.yml"
                            if not empty.exists():
                                atomic_write(empty, "{}\n")
                            name = QuickTunnel.worker_name(service.name)
                            wanted[name] = (
                                QuickTunnel.command(cloudflared, str(empty), service.local_port),
                                store.home,
                                service.local_port,
                                safe_environment(),
                                None,
                            )
                            observers[name] = QuickTunnel(service.name)
                        if public:
                            if settings.tunnel_mode == "remote":
                                token = (
                                    settings.tunnel_token.get_secret_value()
                                    if settings.tunnel_token
                                    else ""
                                )
                                env = safe_environment()
                                env["TUNNEL_TOKEN"] = token
                                source = []
                                # A hash is safe to persist as the runtime generation.
                                revision = hashlib.sha256(
                                    repr((settings.tunnel_id, token)).encode()
                                ).hexdigest()
                            else:
                                env = safe_environment()
                                source = ["--config", str(store.home / "tunnel.yml")]
                                revision = (store.home / "tunnel.yml").stat().st_mtime_ns
                            command = [
                                cloudflared,
                                "tunnel",
                                *source,
                                "--no-autoupdate",
                                "--pidfile",
                                str(store.home / "pids/tunnel-connected.pid"),
                                "run",
                            ]
                            wanted["cloudflared"] = (command, store.home, revision, env, None)
                    except (SpeiiError, OSError, ValueError, subprocess.SubprocessError) as error:
                        infrastructure_error = str(error)
                        if failed.get("infrastructure") != infrastructure_error:
                            logger.error("Public routing unavailable: %s", infrastructure_error)
                            failed["infrastructure"] = infrastructure_error
                    else:
                        failed.pop("infrastructure", None)
                    if quarantine_public_block:
                        wanted.pop("nginx", None)
                        infrastructure_error = "Public routing paused because recovery could not safely quarantine a site."
                    if settings.sleep_prevent != awake:
                        awake = settings.sleep_prevent
                        stay_awake(awake)
                    if settings.sleep_prevent and platform.system() == "Darwin":
                        wanted["sleep"] = (
                            ["/usr/bin/caffeinate", "-is"],
                            store.home,
                            1,
                            safe_environment(),
                            None,
                        )
                    for service in services.values():
                        if service.name in quarantined:
                            continue
                        if service.status == "running" and service.command and not service.external:
                            current = workers.get(service.name)
                            try:
                                if current and current.generation == service.generation:
                                    wanted[service.name] = (
                                        current.command,
                                        current.cwd,
                                        service.generation,
                                        current.env,
                                        service,
                                    )
                                else:
                                    spec = adapter(service).launch(store, service)
                                    wanted[service.name] = (
                                        spec.command,
                                        spec.cwd,
                                        service.generation,
                                        spec.env,
                                        service,
                                    )
                                failed.pop(service.name, None)
                            except (SpeiiError, OSError, ValueError) as error:
                                message = str(error)
                                if failed.get(service.name) != message:
                                    logger.error("%s: %s", service.name, message)
                                failed[service.name] = message
                        elif service.status == "running" and service.type == "frontend":
                            # Hosted by root in an older version: say why every page fails.
                            try:
                                refuse_root()
                                failed.pop(service.name, None)
                            except SpeiiError as error:
                                failed[service.name] = str(error)
                    for name in list(workers):
                        if name not in wanted or workers[name].generation != wanted[name][2]:
                            workers.pop(name).stop()
                    for name, (command, cwd, generation, env, service) in wanted.items():
                        if name not in workers:
                            if name == "cloudflared":
                                (store.home / "pids/tunnel-connected.pid").unlink(missing_ok=True)
                            workers[name] = Worker(
                                store,
                                name,
                                command,
                                cwd,
                                generation,
                                env,
                                service,
                                observers.get(name),
                            )
                        workers[name].tick()
                        if workers[name].observer:
                            workers[name].observer.poll(monitor.pool, time.monotonic())
                    states = {}
                    health_states = monitor.poll(
                        {k: v for k, v in services.items() if k not in quarantined}, workers
                    )
                    database_states = databases.poll(store, services, workers)
                    for service in services.values():
                        if service.name in quarantined:
                            state = {
                                "status": "recovery_required",
                                "generation": service.generation,
                                "error": last_recovery_error,
                            }
                        elif service.status != "running":
                            state = {"status": "stopped", "generation": service.generation}
                        elif service.name in workers:
                            state = workers[service.name].status()
                        elif service.name in failed:
                            state = {
                                "status": "crashed",
                                "generation": service.generation,
                                "error": failed[service.name],
                            }
                        else:
                            state = {
                                "status": "running"
                                if not service.external or listening(service.port)
                                else "offline",
                                "generation": service.generation,
                                "pid": None,
                            }
                        state["health"] = health_states.get(
                            service.name,
                            {"status": "starting" if service.health else "not_configured"},
                        )
                        state |= database_states.get(service.name, {})
                        state["isolation"] = service.isolation
                        state["blocked"] = banned or service.name in blocked
                        states[service.name] = state
                    payload = {
                        "updated": time.time(),
                        "infrastructure_error": infrastructure_error,
                        "services": states,
                        "infrastructure": {
                            k: w.status() for k, w in workers.items() if k not in services
                        },
                    }
                    transition = repr(
                        [
                            (
                                name,
                                state.get("status"),
                                state.get("generation"),
                                state.get("pid"),
                                state.get("health", {}).get("status"),
                                state.get("uptime", 0) >= 1,
                                state.get("url"),
                                state.get("connected"),
                                state.get("ready"),
                                state.get("problem"),
                                state.get("blocked"),
                                state.get("databases"),
                            )
                            for name, state in {**states, **payload["infrastructure"]}.items()
                        ]
                    )
                    now = time.monotonic()
                    if (
                        transition != last_transition
                        or now - last_write >= settings.metrics_interval
                    ):
                        write_json(store.home / "runtime.json", payload, durable=False)
                        last_write, last_transition = now, transition
                    # Report public sites for abuse monitoring, if a destination is set.
                    reporter.tick(store, services, payload)
                    # Nginx writes its own logs: rotate and signal it to reopen.
                    rotated = False
                    logs = store.home / "logs"
                    for path in [
                        logs / "nginx_access.log",
                        logs / "nginx_error.log",
                        *logs.glob("*.access.log"),
                        *logs.glob("*.browser.log"),
                    ]:
                        if path.exists() and path.stat().st_size >= LOG_BYTES:
                            if os.name == "nt":
                                # Windows cannot rename an open Nginx file.
                                import shutil

                                shutil.copyfile(path, path.with_suffix(".log.1"))
                                with path.open("w"):
                                    pass
                            else:
                                path.replace(path.with_suffix(".log.1"))
                                path.touch(mode=0o600)
                                rotated = True
                    if rotated and "nginx" in workers:
                        Nginx(store).signal("reopen")
                except Exception as error:
                    logger.error("Supervisor cycle failed: %s", error)
                idle(store, workers, stopping_now=lambda: stopping)
        finally:
            monitor.close()
            databases.close()
            reporter.close()
            for worker in workers.values():
                worker.stop()
            write_json(
                store.home / "runtime.json", {"services": {}, "infrastructure": {}}, durable=False
            )
            (store.home / "pids/tunnel-connected.pid").unlink(missing_ok=True)
            (store.home / "pids/speii-daemon.json").unlink(missing_ok=True)
            logger.info("Supervisor stopped")
            close_logger(logger)


if __name__ == "__main__":
    store = Store()
    try:
        run(store)
    except SpeiiError:
        from .process import alive

        raise SystemExit(0 if alive(store, "speii-daemon") else 1)
