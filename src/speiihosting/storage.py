from __future__ import annotations

import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from pydantic import ValidationError

from .config import Service, Settings, SpeiiError, upgrade_service, valid_name

# Windows refuses to replace a file that another program is reading, and to open one
# that is being replaced. Both last an instant, so they are worth another try.
SHARES_FILES = os.name != "nt"
PATIENCE_SECONDS = 3
HOME_VARIABLE = "SPEIIHOSTING_HOME"
# In the usual data folder, when the user chose another one: see location.py.
POINTER = "location.json"


def patiently(action):
    deadline = time.monotonic() + PATIENCE_SECONDS
    while True:
        try:
            return action()
        except PermissionError:
            if SHARES_FILES or time.monotonic() >= deadline:
                raise
            time.sleep(0.005)


def atomic_write(path: Path, data: str | bytes, *, durable: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data.encode("utf-8") if isinstance(data, str) else data)
            handle.flush()
            if durable:
                os.fsync(handle.fileno())
        # On Windows, tempfile.mkstemp() creates the file with a restrictive
        # ACL (owner-only).  os.replace() preserves that ACL on the destination,
        # so any other process (or the same process running as a different thread
        # owner) gets EACCES when it later tries to read the file.
        # chmod to 0o644 before the rename so the replaced file is world-readable
        # within the already-restricted parent directory (0o700 / Windows equiv).
        if os.name == "nt":
            os.chmod(name, 0o644)
        patiently(lambda: os.replace(name, path))
        if durable and os.name != "nt":
            descriptor = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def write_json(path: Path, value: object, *, durable: bool = True) -> None:
    atomic_write(path, json.dumps(value, indent=2) + "\n", durable=durable)


def read_json(path: Path, default: object = None):
    try:
        return json.loads(patiently(lambda: path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return default
    except (ValueError, OSError) as error:
        raise SpeiiError(
            f"Cannot read {path}: {error}. Restore a valid file before continuing."
        ) from error


@contextmanager
def file_lock(path: Path, timeout: float = 30, busy: str | None = None):
    """An OS lock, released even when a CLI or supervisor crashes."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        deadline = time.monotonic() + timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise SpeiiError(
                        busy or f"Another Speii process holds {path.name}; try again."
                    ) from None
                time.sleep(0.05)
        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def default_home() -> Path:
    return Path("~/.speiihosting").expanduser().resolve()


def chosen_home() -> Path:
    if value := os.environ.get(HOME_VARIABLE):
        return Path(value)
    value = read_json(default_home() / POINTER, None)
    if value is None:
        return default_home()
    home = Path(value["home"])
    if not home.is_dir():
        # Starting over in an empty folder would look as if every project was lost.
        raise SpeiiError(
            f"Your data folder {home} is missing. If it is on another drive, connect it "
            "and open SpeiiHosting again."
        )
    return home


class Store:
    def __init__(self, home: Path | None = None, *, create: bool = True):
        self._cache: dict[str, tuple[tuple, object]] = {}
        self.home = (home or chosen_home()).expanduser().resolve()
        if create:
            self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
            if os.name != "nt":
                self.home.chmod(0o700)
            for directory in (
                "bin",
                "pids",
                "logs",
                "sites",
                "env",
                "nginx",
                "nginx/logs",
                "nginx/speiihosting.d",
                "locks",
            ):
                (self.home / directory).mkdir(parents=True, exist_ok=True, mode=0o700)

    def lock(self):
        """Short critical section around the registry; never held during a build."""
        return file_lock(self.home / "state.lock", timeout=60)

    def service_lock(self, name: str):
        """Serialize builds and removal of one service without blocking the others."""
        return file_lock(
            self.home / "locks" / (valid_name(name) + ".lock"),
            timeout=0,
            busy=f"{name} is being built or changed; wait for it to finish.",
        )

    @contextmanager
    def reserve(self, service: Service):
        """Keep a new service's ports and hostname while it builds unlocked."""
        from .process import identity

        path = self.home / "locks" / (service.name + ".reserve")
        write_json(
            path,
            {
                **identity(os.getpid()),
                "name": service.name,
                "ports": [p for p in (service.port, service.local_port) if p],
                "full_domain": service.full_domain,
            },
            durable=False,
        )
        try:
            yield
        finally:
            path.unlink(missing_ok=True)

    def reservations(self, exclude: str | None = None) -> list[dict]:
        from .process import matches

        records = []
        for path in (self.home / "locks").glob("*.reserve"):
            record = read_json(path, {})
            if record.get("name") != exclude and matches(record):
                records.append(record)
        return records

    def cached_json(self, name: str, default):
        import copy

        path = self.home / name
        try:
            stat = path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        except FileNotFoundError:
            return copy.deepcopy(default)
        cached = self._cache.get(name)
        if not cached or cached[0] != stamp:
            cached = (stamp, read_json(path, default))
            self._cache[name] = cached
        return copy.deepcopy(cached[1])

    def settings(self) -> Settings:
        try:
            from .security import credentials

            raw = self.cached_json("config.json", {})
            if not isinstance(raw, dict) or raw.get("schema_version", 1) not in {1, 2}:
                raise ValueError("unsupported schema version")
            raw["schema_version"] = 2
            provider = raw.get("credential_store", "file")
            if provider == "file":
                values = self.cached_json("credentials.json", {})
                if not isinstance(values, dict):
                    raise ValueError("invalid credentials")
            else:
                stamp = self._cache.get("config.json", ((),))[0]
                key = "keyring:" + repr(stamp)
                if key not in self._cache:
                    self._cache[key] = ((), credentials(self.home, provider).read())
                values = self._cache[key][1]
            for key in ("cloudflare_api_token", "tunnel_token"):
                if key in values:
                    raw[key] = values[key]
            return Settings.model_validate(raw)
        except (ValidationError, ValueError, TypeError) as error:
            # Pydantic's full error text can include tokens; never print its inputs.
            raise SpeiiError("Invalid config.json. Check its field names and values.") from error

    def save_settings(self, settings: Settings) -> None:
        from .security import credentials

        credentials(self.home, settings.credential_store).write(
            {
                key: secret.get_secret_value()
                for key in ("cloudflare_api_token", "tunnel_token")
                if (secret := getattr(settings, key)) is not None
            }
        )
        write_json(self.home / "config.json", settings.disk_data())

    def services(self) -> dict[str, Service]:
        try:
            raw = self.cached_json("services.json", {})
            if not isinstance(raw, dict):
                raise ValueError("expected an object")
            for value in raw.values():
                if not isinstance(value, dict) or value.get("schema_version", 1) not in {1, 2}:
                    raise ValueError("unsupported schema version")
            services = {
                key: Service.model_validate(upgrade_service(value)) for key, value in raw.items()
            }
            if any(key != service.name for key, service in services.items()):
                raise ValueError("service keys must match names")
            return services
        except (ValidationError, ValueError, TypeError) as error:
            raise SpeiiError(
                "Invalid services.json; check the service names and values."
            ) from error

    def save_services(self, services: dict[str, Service]) -> None:
        ports = [p for s in services.values() for p in (s.port, s.local_port) if p is not None]
        domains = [s.full_domain for s in services.values() if s.full_domain]
        if len(set(ports)) != len(ports) or len(set(domains)) != len(domains):
            raise SpeiiError("Service ports and public hostnames must be unique.")
        write_json(
            self.home / "services.json", {k: v.model_dump(mode="json") for k, v in services.items()}
        )
        write_json(
            self.home / "registry.json",
            {str(s.port): s.name for s in services.values() if s.port is not None},
        )

    def migrate(self) -> None:
        """Version 1 is upgraded in memory on read; persist only under the CLI lock."""
        with self.lock():
            self.save_settings(self.settings())
            self.save_services(self.services())

    def site(self, name: str) -> Path:
        return self.home / "sites" / valid_name(name)

    def env_file(self, name: str) -> Path:
        return self.home / "env" / valid_name(name) / ".env"

    def resolve(self, identifier: str | None, cwd: Path | None = None) -> Service:
        services = self.services()
        if identifier in services:
            return services[identifier]
        if identifier and identifier.isdigit():
            matches = [s for s in services.values() if s.port == int(identifier)]
        elif identifier:
            matches = []
        else:
            current = (cwd or Path.cwd()).resolve()
            matches = [
                s for s in services.values() if s.source == current or s.source in current.parents
            ]
        if len(matches) != 1:
            raise SpeiiError("Specify a unique service name or port (see speiihos list).")
        return matches[0]
