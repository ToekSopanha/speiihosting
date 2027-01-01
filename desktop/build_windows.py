#!/usr/bin/env python3
"""Build the Windows installer: python3 desktop/build_windows.py

The app ships a private copy of Python because the core creates a virtual
environment for each hosted Python project and starts its own supervisor.
Works on Windows, and on macOS or Linux with these tools on PATH:
uv, npm, cargo with the target below, llvm-mingw and makensis (NSIS).
"""

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

DESKTOP = Path(__file__).resolve().parent
ROOT = DESKTOP.parent
PAYLOAD = DESKTOP / "payload"
PYTHON = PAYLOAD / "python"
PACKAGES = PYTHON / "Lib/site-packages"
PYTHON_VERSION = "3.12"
DOWNLOADS = {
    "python": (
        "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/"
        "cpython-3.12.16%2B20261215-x86_64-pc-windows-msvc-install_only_stripped.tar.gz",
        "51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da",
    ),
    "cloudflared-license": (
        "https://raw.githubusercontent.com/cloudflare/cloudflared/2026.12.2/LICENSE",
        "58d1e17ffe5109a7ae296caafcadfdbe6a7d176f0bc4ab01e12a689b0499d8bd",
    ),
}
NPM_UNUSED = ("docs", "man")
# Desktop toolkits that a hosted service never opens.
UNUSED = ["tcl", "Lib/idlelib", "Lib/tkinter", "Lib/turtledemo", "Lib/lib2to3"]


def fetch(url: str, digest: str, cache: Path) -> bytes:
    """Download once and accept only the reviewed file."""
    saved = cache / digest
    if not saved.is_file():
        print(f"Downloading {url.rsplit('/', 1)[-1]}")
        with urllib.request.urlopen(url, timeout=60) as response:
            content = response.read()
        cache.mkdir(parents=True, exist_ok=True)
        saved.write_bytes(content)
    content = saved.read_bytes()
    if hashlib.sha256(content).hexdigest() != digest:
        saved.unlink()
        raise SystemExit(f"Checksum mismatch, nothing was used: {url}")
    return content


def run(*command: object, cwd: Path = ROOT, env: dict | None = None) -> str:
    program = shutil.which(str(command[0]))
    if not program:
        raise SystemExit(f"{command[0]} is not installed.")
    result = subprocess.run(
        [program, *map(str, command[1:])],
        cwd=cwd,
        env={**os.environ, **(env or {})},
        stdout=subprocess.PIPE,
        text=True,
    )
    if result.returncode:
        raise SystemExit(f"{result.stdout}\n{command[0]} failed with code {result.returncode}")
    return result.stdout


def add_python(cache: Path) -> None:
    shutil.rmtree(PAYLOAD, ignore_errors=True)
    PAYLOAD.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(fetch(*DOWNLOADS["python"], cache))) as archive:
        archive.extractall(PAYLOAD, filter="data")
    for folder in UNUSED:
        shutil.rmtree(PYTHON / folder)
    for file in [*(PYTHON / "DLLs").glob("t[ck]*.dll"), PYTHON / "DLLs/_tkinter.pyd"]:
        file.unlink()


def add_packages(folder: Path = PACKAGES, platform: str = "x86_64-pc-windows-msvc") -> None:
    install = ["uv", "pip", "install", "--quiet", "--target", folder]
    install += ["--python-version", PYTHON_VERSION, "--python-platform", platform]
    locked = PAYLOAD / "requirements.txt"
    locked.write_text(
        run("uv", "export", "--quiet", "--locked", "--no-dev", "--no-emit-project"),
        encoding="utf-8",
    )
    run(*install, "--require-hashes", "--only-binary", ":all:", "-r", locked)
    locked.unlink()
    # Build from a clean copy: setuptools would ship stale files left in build/.
    with tempfile.TemporaryDirectory() as clean:
        for name in ("pyproject.toml", "README.md", "LICENSE"):
            shutil.copy2(ROOT / name, clean)
        ignored = shutil.ignore_patterns("__pycache__", "*.egg-info")
        shutil.copytree(ROOT / "src", Path(clean) / "src", ignore=ignored)
        run(*install, "--no-deps", "--reinstall", clean)
    if not (folder / "speiihosting/webui/index.html").is_file():
        raise SystemExit("The control panel is missing from the package.")


def add_servers(cache: Path) -> None:
    pinned = json.loads((ROOT / "src/speiihosting/binaries.json").read_text(encoding="utf-8"))
    target = PYTHON / "speii-bin"
    target.mkdir()
    tunnel = pinned["cloudflared"]["assets"]["cloudflared-windows-amd64.exe"]
    (target / "cloudflared.exe").write_bytes(fetch(tunnel["url"], tunnel["sha256"], cache))
    (target / "cloudflared-LICENSE.txt").write_bytes(
        fetch(*DOWNLOADS["cloudflared-license"], cache)
    )
    nginx = pinned["nginx_windows"]
    with zipfile.ZipFile(io.BytesIO(fetch(nginx["url"], nginx["sha256"], cache))) as archive:
        archive.extractall(target)
    next(target.glob("nginx-*")).rename(target / "nginx")
    shutil.rmtree(target / "nginx/contrib")


def add_node(cache: Path) -> None:
    """Students should not have to install Node.js before their first React site."""
    pinned = json.loads((ROOT / "src/speiihosting/binaries.json").read_text(encoding="utf-8"))
    name = f"node-v{pinned['node']['version']}-win-x64"
    asset = pinned["node"]["assets"][f"{name}.zip"]
    target = PYTHON / "speii-bin"
    wanted = ("node.exe", "npm", "npm.cmd", "npx", "npx.cmd", "LICENSE")
    with zipfile.ZipFile(io.BytesIO(fetch(asset["url"], asset["sha256"], cache))) as archive:
        members = [f"{name}/{file}" for file in wanted]
        members += [
            member
            for member in archive.namelist()
            if member.startswith(f"{name}/node_modules/npm/")
            and not member.startswith(tuple(f"{name}/node_modules/npm/{x}/" for x in NPM_UNUSED))
        ]
        archive.extractall(target, members)
    (target / name).rename(target / "node")


def bundle(target: str) -> Path:
    version = (ROOT / "VERSION").read_text().strip()
    resources = {"../payload/python/": "speii-core/"}
    if target.endswith("gnullvm"):
        # The Microsoft toolchain links this file in; the GNU one loads it at start.
        found = sorted(cargo_target().glob(f"{target}/release/build/**/x64/WebView2Loader.dll"))
        if not found:
            run("cargo", "build", "--release", "--target", target, cwd=DESKTOP / "src-tauri")
            found = sorted(cargo_target().glob(f"{target}/release/build/**/x64/WebView2Loader.dll"))
        shutil.copy2(found[0], PAYLOAD / "WebView2Loader.dll")
        resources["../payload/WebView2Loader.dll"] = "WebView2Loader.dll"
    config = {"version": version, "bundle": {"resources": resources}}
    run("npm", "run", "tauri", "--", "build", "--target", target, "--bundles", "nsis",
        "--config", json.dumps(config), cwd=DESKTOP)  # fmt: skip
    folder = cargo_target() / target / "release/bundle/nsis"
    result = ROOT / "dist" / f"SpeiiHosting-{version}-setup.exe"
    result.parent.mkdir(exist_ok=True)
    shutil.copy2(folder / f"SpeiiHosting_{version}_x64-setup.exe", result)
    return result


def cargo_target() -> Path:
    return Path(os.environ.get("CARGO_TARGET_DIR") or DESKTOP / "src-tauri/target")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    default = "x86_64-pc-windows-" + ("msvc" if os.name == "nt" else "gnullvm")
    parser.add_argument("--target", default=default)
    parser.add_argument("--cache", type=Path, default=DESKTOP / ".cache")
    options = parser.parse_args()
    print("Building the control panel")
    run("npm", "run", "ui", cwd=DESKTOP)
    print("Collecting Python, packages, servers and Node.js")
    add_python(options.cache)
    add_packages()
    add_servers(options.cache)
    add_node(options.cache)
    print("Building the installer")
    result = bundle(options.target)
    digest = hashlib.sha256(result.read_bytes()).hexdigest()
    print(f"{result}\n{result.stat().st_size / 1e6:.0f} MB, SHA-256 {digest}")


if __name__ == "__main__":
    main()
