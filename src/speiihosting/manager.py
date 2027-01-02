from __future__ import annotations

import re
import shutil
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import blocks, cloudflare, pairs, reporting, saved
from .config import HealthCheck, Resources, Service, SpeiiError, upgrade_service, valid_domain
from .isolation import adapter, refuse_root
from .nginx import Nginx
from .ports import allocate, listening
from .process import alive, ensure_daemon, environment, wait_service
from .projects import (
    Release,
    browser_python,
    copy_source,
    executable,
    fingerprint,
    has_build,
    has_php,
    has_python,
    prepare,
    project_name,
    run_build,
    shell_command,
    static_directory,
)
from .storage import Store, read_json, write_json
from .transactions import Phase, Transaction, check_budget, recover

# Loopback listeners for sites without a domain start here.
LOCAL_PORTS = 41000
# Folders of a site that outlive it: SPEII_DATA_DIR, and what its app had saved
# next to its code when it was removed.
SAVED = ("data", "kept")


@dataclass
class Change:
    """A prepared release of one project that visitors do not see yet."""

    original: Service
    service: Service
    release: Release
    keep: bool  # Bring what the app saved along.
    same: bool  # The project folder has not changed since the release in use.
    rollback: bool


class Manager:
    def __init__(self, store: Store, progress=None):
        self.store = store
        # Reports "prepare", "start" and "address" to the graphical app.
        self.progress = progress or (lambda step: None)
        # What the user should know about a finished step.
        self.notes: list[str] = []
        # The localhost addresses that a website now reaches through its own address.
        self.connected: list[str] = []
        # All parts of one project get the same time, and can go back together.
        self.now = datetime.now(timezone.utc)

    @contextmanager
    def lock(self):
        with self.store.lock():
            recover(self.store)
            yield

    def public_domain(self, subdomain: str, domain: str | None) -> str:
        settings = self.store.settings()
        root = valid_domain(domain or settings.default_domain)
        if not root or not settings.tunnel_id:
            raise SpeiiError("Run speiihos init before publishing a public site.")
        if subdomain in {"@", ""}:
            return root
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", subdomain):
            raise SpeiiError(
                "Use one lowercase DNS label for --subdomain, or @ for the root domain."
            )
        return f"{subdomain}.{root}"

    def revision(self, service: Service) -> str:
        return fingerprint(service, self.store.env_file(service.name))

    def copy_public(
        self, service: Service, pages: Path, candidate: Path, without: Path | None = None
    ) -> None:
        copy_source(pages, candidate, public=True, without=without)
        if has_php(pages, without):
            self.notes.append(
                f"{service.name}: the PHP files were left out, because SpeiiHosting cannot run them."
            )
        if has_python(pages, without):
            self.notes.append(
                f"{service.name}: a page runs Python in the browser, so visitors can read its .py "
                "files. Keep passwords out of them."
                if browser_python(pages, without)
                else f"{service.name}: the Python files were left out, because a website does not "
                "run them and visitors could read them."
            )

    def stage(
        self,
        service: Service,
        release: Release,
        build_front: bool = False,
        install: bool = True,
        fresh: bool = False,
    ) -> None:
        """Prepare a candidate. Runs outside the registry lock; builds can take minutes."""
        if release.candidate.exists():
            shutil.rmtree(release.candidate)
        log = self.store.home / "logs" / (service.name + ".build.log")
        # The other part of the same project can be a folder inside this one.
        other = next(
            (s.source for s in self.store.services().values() if s.part_of == service.name), None
        )
        if service.type == "frontend":
            relative = (
                Path(service.static_dir).relative_to(service.source) if service.static_dir else None
            )
            if build_front and (service.build_command or has_build(service.source)):
                workspace = release.site / "build-candidate"
                if workspace.exists():
                    shutil.rmtree(workspace)
                try:
                    copy_source(service.source, workspace, without=other)
                    prepare(service, workspace, release.site, log, install)
                    command = (
                        shell_command(service.build_command)
                        if service.build_command
                        else [executable("npm"), "run", "build"]
                    )
                    run_build(command, workspace, log, environment(service, workspace, self.store))
                    output = static_directory(workspace, relative)
                    built = output.resolve().relative_to(workspace.resolve())
                    service.static_dir = str(service.source / built)
                    self.copy_public(service, output, release.candidate)
                finally:
                    if workspace.exists():
                        shutil.rmtree(workspace)
            else:
                output = static_directory(service.source, relative)
                service.static_dir = str(output)
                self.copy_public(service, output, release.candidate, other)
        else:
            copy_source(service.source, release.candidate, without=other)
            if service.isolation == "podman":
                service.command = (
                    shell_command(service.custom_command) if service.custom_command else ["{image}"]
                )
                service.framework = "container"
            else:
                prepare(service, release.candidate, release.site, log, install)
            saved.record(release.candidate, fresh)
        if other and service.backend:
            self.connected = sorted(pairs.connect(release.candidate, service))
        check_budget(self.store, release.site)

    def routing(
        self, services: dict[str, Service], old: dict[str, Service], remote: bool = True
    ) -> None:
        if not any(s.proxied for s in [*services.values(), *old.values()]):
            return
        Nginx(self.store).apply(services)
        if not any(s.full_domain for s in [*services.values(), *old.values()]):
            return
        if self.store.settings().tunnel_mode == "local":
            cloudflare.configure_local(self.store, services)
            return

        def routes(entries):
            return {
                s.full_domain for s in entries.values() if s.full_domain and s.status == "running"
            }

        if remote and routes(services) != routes(old):
            cloudflare.sync_routes(
                self.store, services, {s.full_domain for s in old.values() if s.full_domain}
            )

    def pause(self, service: Service, services: dict[str, Service]) -> None:
        paused = service.model_copy(deep=True)
        paused.status = "stopped"
        paused.generation += 1
        services[paused.name] = paused
        self.store.save_services(services)
        if alive(self.store, "speii-daemon"):
            wait_service(self.store, paused, running=False)

    def require(self, *names: str) -> None:
        from .doctor import find_binary

        for name in names:
            if not find_binary(name, self.store):
                raise SpeiiError(f"{name} is missing. Run speiihos doctor --install.")

    def taken_ports(self, services: dict[str, Service], exclude: str | None = None) -> set[int]:
        ports = {self.store.settings().nginx_port}
        for service in services.values():
            if service.name != exclude:
                ports |= {p for p in (service.port, service.local_port) if p}
        for record in self.store.reservations(exclude):
            ports |= set(record.get("ports", []))
        return ports

    def allocate_local(self, services: dict[str, Service], extra: int | None = None) -> int:
        reserved = self.taken_ports(services) | ({extra} if extra else set())
        return allocate(LOCAL_PORTS, reserved, auto=True)

    def require_hostname(self, hostname: str, services: dict[str, Service], name: str) -> None:
        if any(s.full_domain == hostname and s.name != name for s in services.values()) or any(
            record.get("full_domain") == hostname for record in self.store.reservations(name)
        ):
            raise SpeiiError("That hostname already belongs to another service.")

    def discard(self, release: Release) -> None:
        """Drop everything a failed or removed service left behind, except its saved data."""
        if not release.site.exists():
            return
        keep = [
            path
            for path in (release.site / name for name in SAVED)
            if path.is_dir() and any(path.iterdir())
        ]
        if not keep:
            shutil.rmtree(release.site)
            return
        for path in release.site.iterdir():
            if path not in keep:
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink()

    def host(
        self,
        kind: str,
        source: Path,
        name: str | None = None,
        port: int | None = None,
        subdomain: str | None = None,
        domain: str | None = None,
        directory: Path | None = None,
        run: str | None = None,
        build: str | None = None,
        existing: bool = False,
        auto_port: bool = False,
        backend: str | None = None,
        frontend: str | None = None,
        install: bool = True,
        health: HealthCheck | None = None,
        env_allow: list[str] | None = None,
        isolation: str = "process",
        image: str | None = None,
        resources: Resources | None = None,
        streaming: bool = False,
        strict_dependencies: bool = False,
        reuse_data: bool = False,
        share: str | None = None,
        prefix: str = "/api",
        strip_prefix: bool = True,
        part_of: str | None = None,
    ) -> Service:
        blocks.require_not_banned(self.store)
        source = source.expanduser().resolve()
        if not source.is_dir():
            raise SpeiiError(f"Source directory does not exist: {source}")
        if share not in {None, "quick", "local"}:
            raise SpeiiError("share must be quick or local.")
        if share and subdomain is not None:
            raise SpeiiError("Choose either a domain or the free address, not both.")
        chosen = project_name(source, name or (subdomain if subdomain != "@" else None), port)
        if share == "quick" or subdomain is not None or kind == "bot":
            reporting.require_answer(self.store)
            blocks.require_allowed(self.store, chosen, kind)
        with self.store.service_lock(chosen):
            with self.lock():
                old = self.store.services()
                service = Service(
                    name=chosen,
                    type=kind,
                    source=source,
                    port=port,
                    custom_command=run,
                    build_command=build,
                    external=existing,
                    autostart=self.store.settings().autostart,
                    health=health or (HealthCheck(expected_status=None) if port else None),
                    env_allow=env_allow or [],
                    isolation=isolation,
                    image=image,
                    resources=resources or Resources(),
                    streaming=streaming,
                    strict_dependencies=strict_dependencies,
                    quick_tunnel=share == "quick",
                    api_prefix=prefix,
                    api_strip_prefix=strip_prefix,
                    part_of=part_of,
                    released_at=self.now,
                )
                if not existing:
                    refuse_root()
                    if kind != "frontend":
                        adapter(service).validate(service)
                if service.name in old:
                    raise SpeiiError(f"{service.name} already exists; use deploy or choose --name.")
                site = self.store.site(service.name)
                if site.exists() and (
                    not reuse_data or any(path.name not in SAVED for path in site.iterdir())
                ):
                    raise SpeiiError(
                        f"Saved data exists for {service.name}; inspect it and use --reuse-data to attach it."
                    )
                if subdomain is not None:
                    self.require("nginx", "cloudflared")
                    service.full_domain = self.public_domain(subdomain, domain)
                    self.require_hostname(service.full_domain, old, service.name)
                elif share:
                    self.require("nginx", *(["cloudflared"] if share == "quick" else []))
                # Building replaces a stale output folder unless the user chose a
                # finished one with --dir and gave no build command.
                build_front = kind == "frontend" and bool(
                    build or (directory is None and has_build(source))
                )
                if kind == "frontend":
                    if directory:
                        selected = (source / directory).resolve()
                        if not selected.is_relative_to(source):
                            raise SpeiiError("The build folder must be inside the project.")
                        service.static_dir = str(selected)
                    if not build_front:
                        service.static_dir = str(static_directory(source, directory))
                if port:
                    reserved = self.taken_ports(old, service.name)
                    if existing:
                        if port in reserved or not listening(port):
                            raise SpeiiError(
                                "An existing service must listen on an unregistered local port."
                            )
                    else:
                        service.port = allocate(port, reserved, auto_port)
                if share:
                    service.local_port = self.allocate_local(old, service.port)
                if backend:
                    target = self.store.resolve(backend)
                    if target.type != "backend":
                        raise SpeiiError("--backend must identify a backend service.")
                    service.backend = target.name
                if frontend and self.store.resolve(frontend).type not in {"frontend", "dynamic"}:
                    raise SpeiiError("--frontend must identify a frontend or dynamic site.")
                release = Release(site)
                self.store.env_file(service.name).parent.mkdir(
                    parents=True, exist_ok=True, mode=0o700
                )
                (release.site / "data").mkdir(exist_ok=True, mode=0o700)
                reservation = self.store.reserve(service)
                reservation.__enter__()
            try:
                self.progress("prepare")
                if not existing:
                    service.revision = self.revision(service)
                    self.stage(service, release, build_front=build_front, install=install)
                    self.restore(service, release)
                self.progress("start")
                with self.lock():
                    self.activate(service, release, frontend if kind == "backend" else None)
            except BaseException:
                if service.name not in self.store.services():
                    self.discard(release)
                raise
            finally:
                reservation.__exit__(None, None, None)
            return service

    def activate(self, service: Service, release: Release, frontend: str | None) -> None:
        """Publish a prepared new service. The caller holds the registry lock."""
        old = self.store.services()
        # The registry may have changed while the build ran without the lock.
        if service.name in old:
            raise SpeiiError(f"{service.name} already exists; use deploy or choose --name.")
        if service.backend and service.backend not in old:
            raise SpeiiError(f"{service.backend} was removed while this project was building.")
        services = {k: v.model_copy(deep=True) for k, v in old.items()}
        services[service.name] = service
        if frontend:
            services[self.store.resolve(frontend).name].backend = service.name
        promoted = False
        transaction = Transaction(self.store, service, old)
        try:
            if not service.external:
                transaction.begin()
                transaction.phase(Phase.PROMOTING)
                release.promote()
                promoted = True
            self.routing(services, old, remote=False)
            self.store.save_services(services)
            ensure_daemon(self.store)
            wait_service(self.store, service)
            if service.full_domain:
                self.bind(service)
                self.store.save_services(services)
                cloudflare.sync_routes(self.store, services)
            if not service.external:
                transaction.phase(Phase.COMMITTED)
        except Exception:
            self.pause(service, services)
            if transaction.path.exists():
                recover(self.store)
            else:
                self.store.save_services(old)
                if promoted:
                    release.revert()
                self.routing(old, services, remote=False)
            self.unbind(service)
            raise
        if not service.external:
            transaction.finish()
            if service.type != "frontend" and (release.site / "kept").exists():
                shutil.rmtree(release.site / "kept")

    def restore(self, service: Service, release: Release) -> None:
        """Give a project that is hosted again what it had saved before it was removed."""
        kept = release.site / "kept"
        if service.type == "frontend" or not kept.is_dir():
            return
        names = sorted(saved.saved(kept))
        saved.carry(kept, release.candidate)
        self.notes.append(f"{service.name} has its saved files back: {saved.sentence(names)}.")

    def keep_saved(self, release: Release) -> list[str]:
        """Move on with the newest database and uploads. Call this while the app is stopped."""
        needed = saved.size(release.live)
        if shutil.disk_usage(release.site).free < needed + 128 * 1024 * 1024:
            raise SpeiiError(
                "Not enough free disk space to update. The files your app saved need "
                f"{needed // 1_000_000 + 1} MB for a second copy."
            )
        return saved.carry(release.live, release.candidate)

    def bind(self, service: Service) -> None:
        settings = self.store.settings()
        if settings.tunnel_mode == "local":
            cloudflare.local_command(
                self.store, "tunnel", "route", "dns", settings.tunnel_id, service.full_domain
            )
            return
        client = cloudflare.Cloudflare(settings)
        try:
            client.bind(service)
        finally:
            client.close()

    def unbind(self, service: Service) -> None:
        if not service.dns_owned or self.store.settings().tunnel_mode != "remote":
            return
        client = cloudflare.Cloudflare(self.store.settings())
        try:
            client.unbind(service)
        finally:
            client.close()

    def set_visibility(
        self, identifier: str, mode: str, subdomain: str | None = None, domain: str | None = None
    ) -> Service:
        """Switch between this computer only, the free address and the user's domain."""
        if mode not in {"local", "quick", "domain"}:
            raise SpeiiError("Choose local, quick or domain.")
        blocks.require_not_banned(self.store)
        if mode != "local":
            reporting.require_answer(self.store)
        with self.lock():
            old = self.store.services()
            original = self.store.resolve(identifier)
            if original.type not in {"frontend", "dynamic"} and not original.proxied:
                raise SpeiiError("Only websites and web apps can have an address. Link an API.")
            if mode != "local":
                blocks.require_allowed(self.store, original.name)
            self.require("nginx", *([] if mode == "local" else ["cloudflared"]))
            service = original.model_copy(deep=True)
            # Asking for a free address again gives a new one: another port makes the
            # supervisor replace the tunnel.
            renew = mode == "quick" and original.visibility == "quick"
            if renew or not service.local_port:
                service.local_port = self.allocate_local(old)
            service.quick_tunnel = mode == "quick"
            service.public_verified = False
            if mode == "domain":
                service.full_domain = self.public_domain(subdomain or service.name.lower(), domain)
                self.require_hostname(service.full_domain, old, service.name)
            else:
                service.full_domain = None
            moved = service.full_domain != original.full_domain
            if moved:
                service.zone_id = service.dns_record_id = None
                service.dns_owned = False
            services = {**old, service.name: service}
            try:
                if moved and service.full_domain:
                    self.bind(service)
                self.routing(services, old)
                self.store.save_services(services)
                if service.status == "running":
                    ensure_daemon(self.store)
                    wait_service(self.store, service)
            except Exception:
                self.store.save_services(old)
                self.routing(old, services)
                if moved:
                    self.unbind(service)
                raise
            if moved:
                self.unbind(original)
            return service

    def deploy(
        self,
        identifier: str | None,
        install: bool = True,
        rollback: bool = False,
        reset_data: bool = False,
    ) -> Service:
        """Replace the code. What the app saved next to it stays, unless reset_data."""
        with self.staged(identifier, install, rollback, reset_data) as change:
            self.progress("start")
            return self.publish(change)

    @contextmanager
    def staged(
        self,
        identifier: str | None,
        install: bool = True,
        rollback: bool = False,
        reset_data: bool = False,
        same: bool | None = None,
    ):
        """Build a new release next to the one in use. publish() puts it in place.

        same: whether the project folder is unchanged, when the caller knows better.
        """
        blocks.require_not_banned(self.store)
        refuse_root()
        with self.store.service_lock(self.store.resolve(identifier).name):
            with self.lock():
                original = self.store.resolve(identifier)
                if original.type == "bot":
                    blocks.require_allowed(self.store, original.name, "bot")
                if original.external:
                    raise SpeiiError(
                        "External services are managed by their owner and cannot be deployed."
                    )
                if not rollback and not original.source.is_dir():
                    raise SpeiiError(
                        f"The project folder has moved or was deleted: {original.source}"
                    )
                service = (
                    original.model_copy(deep=True)
                    if rollback
                    else self.release_configuration(original)
                )
                service.public_verified = False
                release = Release(self.store.site(service.name))
            self.progress("prepare")
            try:
                keep = service.type != "frontend" and not reset_data
                if not rollback:
                    service.revision = self.revision(service)
                    if same is None:
                        same = service.revision == original.revision
                    if not same or reset_data:
                        service.released_at = self.now
                if rollback:
                    # Going back from a release that started over brings the old data back.
                    keep = keep and not saved.is_fresh(release.live)
                    self.stage_previous(service, release, keep)
                else:
                    self.stage(
                        service, release, build_front=True, install=install, fresh=reset_data
                    )
            except BaseException:
                if release.candidate.exists():
                    shutil.rmtree(release.candidate)
                self.cleanup_environments(original)
                raise
            same = bool(same) and not rollback and not reset_data
            try:
                yield Change(original, service, release, keep, same, rollback)
            finally:
                # Another part of the project failed, so this one was not published.
                if release.candidate.exists():
                    shutil.rmtree(release.candidate)
                    self.cleanup_environments(original)

    def publish(self, change: Change) -> Service:
        service = change.service
        with self.lock():
            unused = self.promote(service, change.release, change.keep, change.same)
        if unused and not change.rollback:
            self.notes.append(
                f"{service.name} kept what it had saved in {saved.sentence(unused)}. "
                "The one in your project folder was not used. "
                "Run speiihos deploy --reset-data to use it."
            )
        return service

    # ---- a website and its API as one project -------------------------------
    def host_pair(self, website: dict, api: dict, step=None) -> Service:
        """Host the API first, then the website that visitors reach it through."""
        step = step or (lambda part, phase: None)
        name = website["name"]
        back = pairs.api_name(name)
        kept = self.store.site(back)
        had_data = any(
            (kept / folder).is_dir() and any((kept / folder).iterdir()) for folder in SAVED
        )
        self.progress = lambda phase: step("api", phase)
        self.host("backend", **api, name=back, part_of=name, auto_port=True, reuse_data=True)
        self.progress = lambda phase: step("website", phase)
        try:
            service = self.host(**website, backend=back, reuse_data=True)
        except BaseException:
            # Nobody can reach an API without its website. Do not leave half a project.
            self.remove(back, purge_data=not had_data)
            raise
        for address in self.connected:
            self.notes.append(
                f"Your website called its API at {address}. Online it uses {service.api_prefix} "
                "instead. Your own files did not change."
            )
        return service

    def deploy_pair(self, name: str, rollback: bool = False, reset_data: bool = False) -> Service:
        """Change both parts, or neither. Builds finish before anything is replaced."""
        services = self.store.services()
        website, api = services[name], pairs.api_of(services, name)
        if rollback:
            taken = self.version_before(website)
            if taken is None or self.version_before(api) != taken:
                # The API had no change in that version.
                return self.deploy(name, rollback=True)
        same = not rollback and all(
            part.source.is_dir()
            and self.revision(self.release_configuration(part)) == part.revision
            for part in (website, api)
        )
        with (
            self.staged(api.name, rollback=rollback, reset_data=reset_data, same=same) as back,
            self.staged(name, rollback=rollback, same=same) as front,
        ):
            self.progress("start")
            # An API that starts over with its data makes a new version of both.
            front.service.released_at = back.service.released_at
            front.same = back.same
            self.publish(back)
            try:
                return self.publish(front)
            except Exception:
                if not back.same:
                    self.restore_previous(back)
                raise

    def lifecycle_pair(self, name: str, action: str) -> None:
        api = pairs.api_of(self.store.services(), name)
        for part in (name, api.name) if action == "stop" else (api.name, name):
            self.lifecycle(part, action)

    def remove_pair(self, name: str, purge_data: bool = False) -> None:
        api = pairs.api_of(self.store.services(), name)
        self.remove(name, purge_data)
        self.remove(api.name, purge_data)

    def version_before(self, service: Service) -> str | None:
        site = self.store.site(service.name)
        if not (site / "previous").is_dir():
            return None
        return (read_json(site / "previous.json", None) or {}).get("released_at")

    def restore_previous(self, change: Change) -> None:
        """Undo publish(). The caller still holds the lock of this project."""
        service = self.store.resolve(change.service.name)
        keep = change.keep and not saved.is_fresh(change.release.live)
        self.stage_previous(service, change.release, keep)
        with self.lock():
            self.promote(service, change.release, keep)

    def stage_previous(self, service: Service, release: Release, keep: bool) -> None:
        if not release.previous.exists():
            raise SpeiiError("There is no previous release to roll back to.")
        metadata = read_json(release.site / "previous.json", None)
        if metadata:
            previous = Service.model_validate(upgrade_service(metadata))
            for field in (
                "command",
                "health",
                "isolation",
                "image",
                "resources",
                "env_allow",
                "streaming",
                "strict_dependencies",
                "custom_command",
                "build_command",
                "framework",
                "environment_dir",
                "released_at",
                "revision",
            ):
                setattr(service, field, getattr(previous, field))
        else:
            service.released_at = service.revision = None
        if release.candidate.exists():
            shutil.rmtree(release.candidate)
        shutil.copytree(release.previous, release.candidate, symlinks=True)
        if keep:
            saved.prepare_rollback(release.candidate)
        check_budget(self.store, release.site)

    def promote(
        self, service: Service, release: Release, keep: bool, same: bool = False
    ) -> list[str]:
        """Swap in a prepared release. The caller holds the registry lock.

        same: it is the version in use, built again. Going back then still leads to
        the version before it, and not to a copy of this one.
        Returns the changed project files that saved ones replaced.
        """
        old = self.store.services()
        original = old.get(service.name)
        if original is None:
            self.discard(release)
            raise SpeiiError(f"{service.name} was removed while it was building.")
        # Keep what the user changed while the build ran without the lock.
        for field in (
            "status",
            "autostart",
            "backend",
            "api_prefix",
            "api_strip_prefix",
            "full_domain",
            "local_port",
            "quick_tunnel",
            "zone_id",
            "dns_record_id",
            "dns_owned",
            "part_of",
        ):
            setattr(service, field, getattr(original, field))
        services = {k: v.model_copy(deep=True) for k, v in old.items()}
        service.generation = original.generation + 2
        transaction = Transaction(self.store, service, old)
        transaction.begin()
        try:
            transaction.phase(Phase.PROMOTING)
            if original.status == "running" and original.command:
                self.pause(original, services)
            unused = self.keep_saved(release) if keep else []
            release.promote()
            service.generation = services[service.name].generation + 1
            services[service.name] = service
            self.routing(services, old, remote=False)
            self.store.save_services(services)
            if service.status == "running":
                ensure_daemon(self.store)
                wait_service(self.store, service)
        except Exception:
            self.pause(service, services)
            recover(self.store)
            original = self.store.resolve(original.name)
            if original.status == "running":
                ensure_daemon(self.store)
                wait_service(self.store, original)
            self.cleanup_environments(original)
            raise
        # Promotion is committed. A backup cleanup failure must never undo a
        # healthy release after its old dependencies have already been trimmed.
        if not same:
            write_json(release.site / "previous.json", original.model_dump(mode="json"))
        transaction.phase(Phase.COMMITTED)
        if same:
            try:
                release.keep_older()
            except OSError:
                pass  # recover() or finish() tidies up. The new release works.
        transaction.finish()
        self.cleanup_environments(service)
        return unused

    def release_configuration(self, original: Service) -> Service:
        from .project_config import load

        service = original.model_copy(deep=True)
        if not (service.source / "speiihosting.toml").exists():
            return service
        config = load(service.source, service.type)
        for name in (
            "health",
            "env_allow",
            "isolation",
            "image",
            "resources",
            "streaming",
            "strict_dependencies",
        ):
            if name in config.model_fields_set:
                setattr(service, name, getattr(config, name))
        if "run" in config.model_fields_set:
            service.custom_command = config.run
        if "build" in config.model_fields_set:
            service.build_command = config.build
        return service

    def cleanup_environments(self, service: Service) -> None:
        previous = read_json(self.store.site(service.name) / "previous.json", {})
        keep = {str(service.environment_dir), str(previous.get("environment_dir"))}
        root = self.store.site(service.name) / "environments"
        if root.exists():
            for path in root.iterdir():
                if str(path) not in keep:
                    shutil.rmtree(path)

    def lifecycle(self, identifier: str, action: str) -> Service:
        if action != "stop":
            blocks.require_not_banned(self.store)
        with self.lock():
            old = self.store.services()
            service = self.store.resolve(identifier)
            if service.type == "bot" and action != "stop":
                blocks.require_allowed(self.store, service.name, "bot")
            service.status = "stopped" if action == "stop" else "running"
            service.public_verified = False
            service.generation += 1
            services = {**old, service.name: service}
            try:
                self.routing(services, old)
                self.store.save_services(services)
                if service.status == "running":
                    ensure_daemon(self.store)
                if alive(self.store, "speii-daemon"):
                    wait_service(self.store, service, running=service.status == "running")
            except Exception:
                self.store.save_services(old)
                self.routing(old, services)
                raise
            return service

    def set_browser_errors(self, identifier: str, wanted: bool) -> None:
        with self.lock():
            old = self.store.services()
            name = self.store.resolve(identifier).name
            services = {key: value.model_copy(deep=True) for key, value in old.items()}
            services[name].browser_errors = wanted
            self.routing(services, old, remote=False)
            self.store.save_services(services)

    def link(self, frontend: str, backend: str, prefix: str, *, strip_prefix: bool = True) -> None:
        with self.lock():
            services = self.store.services()
            front = self.store.resolve(frontend)
            back = self.store.resolve(backend)
            if front.type not in {"frontend", "dynamic"} or back.type != "backend":
                raise SpeiiError("Link requires a frontend/dynamic site and a backend.")
            front.backend, front.api_prefix = back.name, prefix
            front.api_strip_prefix = strip_prefix
            services[front.name] = front
            self.routing(services, self.store.services(), remote=False)
            self.store.save_services(services)

    def remove(self, identifier: str, purge_data: bool = False) -> None:
        with self.store.service_lock(self.store.resolve(identifier).name), self.lock():
            old = self.store.services()
            service = self.store.resolve(identifier)
            links = [s.name for s in old.values() if s.backend == service.name]
            if links:
                raise SpeiiError(
                    "Backend is linked to "
                    + ", ".join(links)
                    + "; remove or relink these sites first."
                )
            services = dict(old)
            self.pause(service, services)
            services.pop(service.name)
            try:
                self.routing(services, old)
                self.unbind(service)
                self.store.save_services(services)
            except Exception:
                self.store.save_services(old)
                self.routing(old, services)
                raise
            site = self.store.site(service.name)
            if site.exists():
                if purge_data:
                    shutil.rmtree(site)
                else:
                    if service.type != "frontend":
                        saved.put_aside(site / "live", site / "kept")
                    self.discard(Release(site))
            for kind in ("log", "build.log", "tunnel.log", "access.log", "browser.log"):
                for path in (self.store.home / "logs").glob(f"{service.name}.{kind}*"):
                    path.unlink()

    def unlink(self, identifier: str) -> None:
        with self.lock():
            services = self.store.services()
            service = self.store.resolve(identifier)
            if service.type not in {"frontend", "dynamic"}:
                raise SpeiiError("Only a frontend or dynamic app has a linked API route.")
            service.backend = None
            services[service.name] = service
            self.routing(services, self.store.services(), remote=False)
            self.store.save_services(services)
