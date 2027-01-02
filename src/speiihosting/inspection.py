from __future__ import annotations

from datetime import datetime

from . import blocks
from .cloudflare import QuickTunnel
from .config import Service
from .process import alive
from .storage import Store, read_json
from .transactions import tree_bytes


def moment(text: str) -> datetime:
    # Python 3.10 does not read the "Z" that the registry uses for UTC.
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def describe(store: Store, service: Service, *, disk: bool = True) -> dict:
    runtime = read_json(store.home / "runtime.json", {}) if alive(store, "speii-daemon") else {}
    state = runtime.get("services", {}).get(service.name, {})
    infrastructure = runtime.get("infrastructure", {})
    connected = False
    path = store.home / "pids/tunnel-connected.pid"
    if path.exists():
        try:
            connected = int(path.read_text().strip()) == infrastructure.get("cloudflared", {}).get(
                "pid"
            )
        except (OSError, ValueError):
            pass
    tunnel = infrastructure.get(QuickTunnel.worker_name(service.name), {})
    if service.quick_tunnel and not service.full_domain:
        connected = bool(tunnel.get("connected"))
    public = bool(service.full_domain or service.quick_tunnel)
    url = f"https://{service.full_domain}" if service.full_domain else tunnel.get("url")
    listener = service.local_port or service.port
    site = store.site(service.name)
    routes = (
        [
            {
                "path": service.api_prefix,
                "strip_prefix": service.api_strip_prefix,
                "backend": service.backend,
                "public": public,
            }
        ]
        if service.backend
        else []
    )
    if service.type == "backend":
        routes.extend(
            {
                "frontend": front.name,
                "path": front.api_prefix,
                "strip_prefix": front.api_strip_prefix,
                "public": front.visibility in {"domain", "quick"},
                "url": f"https://{front.full_domain}{front.api_prefix}"
                if front.full_domain
                else None,
            }
            for front in store.services().values()
            if front.backend == service.name
        )
    older = None
    if (site / "previous").is_dir():
        text = (read_json(site / "previous.json", None) or {}).get("released_at")
        taken, since = moment(text) if text else None, service.released_at
        older = {
            "released_at": taken.isoformat() if taken else None,
            # After going back, the version that was replaced is the newer one.
            "newer": bool(taken and (since is None or taken > since)),
        }
    return {
        "name": service.name,
        "type": service.type,
        "source": str(service.source),
        "source_exists": service.source.is_dir(),
        "env_file": str(store.env_file(service.name)),
        "env_file_present": store.env_file(service.name).is_file(),
        "port": service.port,
        "url": url,
        "visibility": service.visibility,
        "local_url": f"http://127.0.0.1:{listener}" if listener else None,
        "framework": service.framework,
        "external": service.external,
        "rollback_available": older is not None,
        "released_at": service.released_at.isoformat() if service.released_at else None,
        "previous": older,
        "part_of": service.part_of,
        "desired_status": service.status,
        "blocked": bool(state.get("blocked")),
        # What became of the user's question about the block: "open", "kept" or None.
        "review": blocks.review(blocks.load(store), blocks.site_key(service.name)),
        "status": state.get("status", "inactive" if service.status == "running" else "stopped"),
        "health": state.get(
            "health", {"status": "not_configured" if not service.health else "unknown"}
        ),
        "pid": state.get("pid"),
        "restarts": state.get("restarts", 0),
        "retry_in": state.get("retry_in", 0),
        "cpu_percent": state.get("cpu", 0),
        "memory_bytes": state.get("memory", 0),
        "isolation": service.isolation,
        "resource_limits": service.resources.model_dump(),
        "metrics_scope": "Podman client process tree; use podman stats for container payload usage"
        if service.isolation == "podman"
        else "native process tree",
        "isolation_boundary": "rootless container"
        if service.isolation == "podman"
        else "trusted code under the current OS user",
        "resource_enforcement": {
            "memory": "cgroup"
            if service.isolation == "podman"
            else "best-effort process-tree RSS monitor",
            "cpus": "cgroup" if service.isolation == "podman" else "not enforced",
            "pids": "cgroup" if service.isolation == "podman" else "not enforced",
        },
        "public_verified_at": service.public_verified_at.isoformat()
        if service.public_verified_at
        else None,
        "data_directory": str(site / "data"),
        "routes": routes,
        "stages": {
            "process_started": state.get("status") == "running",
            "application_health": state.get("health", {}).get("status", "unknown"),
            "connector_process_started": (
                infrastructure.get("cloudflared", {}) if service.full_domain else tunnel
            ).get("status")
            == "running"
            if public
            else None,
            "tunnel_connected": connected if public else None,
            "address_ready": (connected if service.full_domain else bool(tunnel.get("ready")))
            if public
            else None,
            "public_url_verified": service.public_verified if public else None,
        },
        # Why there is no free address yet, and when it is asked for again.
        "address_problem": tunnel.get("problem"),
        "address_retry_in": tunnel.get("retry_in", 0),
        "disk_bytes": {
            name: tree_bytes(site / name) for name in ("live", "previous", "data", "environments")
        }
        if disk
        else None,
        "recovery_pending": (site / "transaction.json").exists(),
        # The user's own databases that this project uses, and what to change in its settings.
        "databases": state.get("databases", []),
        "database_advice": state.get("advice", []),
        "error": state.get("error")
        or (runtime.get("infrastructure_error") if service.proxied else None)
        or None,
    }
