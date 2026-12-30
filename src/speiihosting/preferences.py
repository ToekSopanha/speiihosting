"""Change one global setting, with its operating-system side effects."""

from __future__ import annotations

import platform

from . import power, startup
from .config import SpeiiError
from .nginx import Nginx
from .process import alive, ensure_daemon, stop_daemon
from .storage import Store


def change(store: Store, key: str, value: str) -> None:
    with store.lock():
        settings = store.settings()
        if key == "domain":
            settings.default_domain = value
        elif key in {"autostart", "sleep_prevent"}:
            if value.lower() not in {"on", "off", "true", "false"}:
                raise SpeiiError("Use on or off for boolean settings.")
            enabled = value.lower() in {"on", "true"}
            if key == "autostart":
                was_running = alive(store, "speii-daemon")
                startup.configure(store, enabled)
                if not enabled and was_running and platform.system() == "Darwin":
                    # bootout can stop a launchd-owned supervisor; disabling
                    # future startup should leave current services available.
                    stop_daemon(store)
                    ensure_daemon(store)
            else:
                power.configure(store, enabled)
            setattr(settings, key, enabled)
        elif key == "nginx_port":
            settings.nginx_port = int(value)
            if any(s.full_domain for s in store.services().values()):
                raise SpeiiError(
                    "Stop/remove public sites before changing nginx_port, then run init --nginx-port."
                )
        elif key == "max_upload_mb":
            settings.max_upload_mb = int(value)
            store.save_settings(settings)
            if any(s.proxied for s in store.services().values()):
                Nginx(store).apply(store.services())
        elif key == "report_url":
            settings.report_url = value or None
        elif key == "metrics_interval":
            settings.metrics_interval = float(value)
        elif key == "release_budget_mb":
            settings.release_budget_mb = int(value)
        elif key == "credential_store":
            old_provider = settings.credential_store
            settings.credential_store = value
            # Save to the new backend and publish its selection before removing
            # the old credential copy. A failed write leaves the old store usable.
            store.save_settings(settings)
            if old_provider == "file" and value == "keyring":
                (store.home / "credentials.json").unlink(missing_ok=True)
        else:
            raise SpeiiError(
                "Supported settings: domain, nginx_port, autostart, sleep_prevent, "
                "metrics_interval, max_upload_mb, release_budget_mb, credential_store, "
                "report_url."
            )
        store.save_settings(settings)
        if key == "sleep_prevent" and settings.sleep_prevent:
            ensure_daemon(store)
