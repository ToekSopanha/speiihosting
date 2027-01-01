#!/usr/bin/env python3
"""Build the Ubuntu package: python3 desktop/build_linux.py

Everything the app needs is inside: Python, the locked packages, Nginx and
cloudflared. Run it on the oldest Ubuntu you support (22.04), because programs
built there also run on newer versions, but not the other way round.

It needs uv, npm, cargo and these Ubuntu packages:
  build-essential file libwebkit2gtk-4.1-dev libpcre2-dev zlib1g-dev
"""

import argparse
import hashlib
import io
import json
import platform
import shutil
import tarfile
import tempfile
from pathlib import Path

from build_windows import (
    DESKTOP,
    DOWNLOADS,
    NPM_UNUSED,
    PAYLOAD,
    ROOT,
    add_packages,
    cargo_target,
    fetch,
    run,
)

PYTHON = PAYLOAD / "python"
LIBRARY = PYTHON / "lib/python3.12"
SERVERS = PYTHON / "speii-bin"
RELEASE = "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/"
# Per processor: Rust target, Debian name, SHA-256 of the Python build.
MACHINES = {
    "x86_64": (
        "x86_64-unknown-linux-gnu",
        "amd64",
        "482ab7e324d42b0701f9ae88a8a86e9591b84a9a89d69e91d760796474609aad",
    ),
    "aarch64": (
        "aarch64-unknown-linux-gnu",
        "arm64",
        "377068f63325422b75679c9c1b3f9a73d5630ea545b289cfe4bc6b969dfd1c20",
    ),
}
# Checked against the signature of the Nginx release manager as well.
NGINX = (
    "https://nginx.org/download/nginx-1.30.9.tar.gz",
    "ac9d2bdee6da1f98e12eedf25775048dab2ca2253a4979f54f0402eaaf414039",
)
# Desktop toolkits and developer files that a hosted service never opens.
UNUSED = ["lib/pkgconfig", "lib/python3.12/idlelib", "lib/python3.12/tkinter"]
UNUSED += ["lib/python3.12/turtledemo", "lib/python3.12/lib2to3"]
UNUSED_FILES = ["lib/libpython*", "lib/libtcl*", "lib/python3.12/lib-dynload/_tkinter*"]
UNUSED_FOLDERS = ["lib/tcl*", "lib/tk*", "lib/itcl*", "lib/thread*"]


def add_python(target: str, digest: str, cache: Path) -> None:
    shutil.rmtree(PAYLOAD, ignore_errors=True)
    PAYLOAD.mkdir(parents=True)
    name = f"cpython-3.12.16%2B20261215-{target}-install_only_stripped.tar.gz"
    with tarfile.open(fileobj=io.BytesIO(fetch(RELEASE + name, digest, cache))) as archive:
        # Python 3.10 on Ubuntu 22.04 rejects the harmless links in share/.
        wanted = [item for item in archive if not item.name.startswith("python/share/")]
        archive.extractall(PAYLOAD, wanted, filter="data")
    for folder in UNUSED:
        shutil.rmtree(PYTHON / folder)
    for pattern in UNUSED_FILES:
        for file in PYTHON.glob(pattern):
            file.unlink()
    for pattern in UNUSED_FOLDERS:
        for folder in PYTHON.glob(pattern):
            shutil.rmtree(folder)
    # The package would store each link as one more full copy of Python.
    program = (PYTHON / "bin/python3").resolve()
    for file in (PYTHON / "bin").iterdir():
        if file != program:
            file.unlink()
    program.rename(PYTHON / "bin/python3")


def add_servers(debian: str, cache: Path) -> None:
    pinned = json.loads((ROOT / "src/speiihosting/binaries.json").read_text(encoding="utf-8"))
    SERVERS.mkdir()
    tunnel = pinned["cloudflared"]["assets"][f"cloudflared-linux-{debian}"]
    program = SERVERS / "cloudflared"
    program.write_bytes(fetch(tunnel["url"], tunnel["sha256"], cache))
    program.chmod(0o755)
    (SERVERS / "cloudflared-LICENSE.txt").write_bytes(
        fetch(*DOWNLOADS["cloudflared-license"], cache)
    )
    # Ubuntu's own Nginx package would also start a web server on port 80.
    with tempfile.TemporaryDirectory() as folder:
        with tarfile.open(fileobj=io.BytesIO(fetch(*NGINX, cache))) as archive:
            archive.extractall(folder, filter="data")
        source = next(Path(folder).glob("nginx-*"))
        static = Path(folder) / "static"
        static.mkdir()
        # With only the static libraries in reach, the program needs no others.
        for library in ("libpcre2-8.a", "libz.a"):
            shutil.copy2(run("cc", f"-print-file-name={library}").strip(), static)
        run(
            "sh",
            "configure",
            "--with-http_realip_module",
            "--with-http_sub_module",
            "--without-http_auth_basic_module",
            "--with-cc-opt=-O2 -fstack-protector-strong -D_FORTIFY_SOURCE=2 -fPIE",
            f"--with-ld-opt=-L{static} -pie -Wl,-z,relro,-z,now",
            cwd=source,
        )
        run("make", "-j4", cwd=source)
        run("strip", "objs/nginx", cwd=source)
        shutil.copy2(source / "objs/nginx", SERVERS / "nginx")
        shutil.copy2(source / "LICENSE", SERVERS / "nginx-LICENSE.txt")
    for library in ("libpcre2-dev", "zlib1g-dev"):
        shutil.copy2(f"/usr/share/doc/{library}/copyright", SERVERS / f"{library}-LICENSE.txt")


def add_node(debian: str, cache: Path) -> None:
    pinned = json.loads((ROOT / "src/speiihosting/binaries.json").read_text(encoding="utf-8"))
    processor = {"amd64": "x64", "arm64": "arm64"}[debian]
    name = f"node-v{pinned['node']['version']}-linux-{processor}"
    asset = pinned["node"]["assets"][f"{name}.tar.xz"]
    npm = f"{name}/lib/node_modules/npm/"
    unused = tuple(f"{npm}{folder}/" for folder in NPM_UNUSED)
    with tarfile.open(fileobj=io.BytesIO(fetch(asset["url"], asset["sha256"], cache))) as archive:
        wanted = [
            item
            for item in archive
            if item.name in (f"{name}/bin/node", f"{name}/LICENSE")
            or (item.name.startswith(npm) and not item.name.startswith(unused))
        ]
        archive.extractall(SERVERS, wanted, filter="data")
    (SERVERS / name).rename(SERVERS / "node")
    # The package stores links as copies, and a copied npm cannot find its own files.
    for command in ("npm", "npx"):
        script = SERVERS / "node/bin" / command
        script.write_text(
            '#!/bin/sh\nhere=$(dirname "$(readlink -f "$0")")\n'
            f'exec "$here/node" "$here/../lib/node_modules/npm/bin/{command}-cli.js" "$@"\n'
        )
        script.chmod(0o755)


def bundle(target: str, debian: str) -> Path:
    version = (ROOT / "VERSION").read_text().strip()
    # The installed files belong to root, so Python cannot save compiled code later.
    run(PYTHON / "bin/python3", "-I", "-m", "compileall", "-q", "--invalidation-mode",
        "unchecked-hash", "-s", PYTHON, "-p", "/usr/lib/SpeiiHosting/speii-core", LIBRARY)  # fmt: skip
    config = {
        "version": version,
        "bundle": {
            "resources": {"../payload/python/": "speii-core/"},
            "linux": {
                "deb": {"files": {"/usr/share/doc/speii-hosting/copyright": "../../LICENSE"}}
            },
        },
    }
    run("npm", "run", "tauri", "--", "build", "--target", target, "--bundles", "deb",
        "--config", json.dumps(config), cwd=DESKTOP)  # fmt: skip
    folder = cargo_target() / target / "release/bundle/deb"
    result = ROOT / "dist" / f"SpeiiHosting-{version}-ubuntu-{debian}.deb"
    result.parent.mkdir(exist_ok=True)
    shutil.copy2(folder / f"SpeiiHosting_{version}_{debian}.deb", result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", type=Path, default=DESKTOP / ".cache")
    options = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() not in MACHINES:
        raise SystemExit("Run this on Ubuntu, on the same kind of processor the package is for.")
    target, debian, digest = MACHINES[platform.machine()]
    print("Building the control panel")
    run("npm", "run", "ui", cwd=DESKTOP)
    print("Collecting Python and packages")
    add_python(target, digest, options.cache)
    add_packages(LIBRARY / "site-packages", target.replace("unknown-linux-gnu", "manylinux_2_28"))
    print("Building Nginx and adding Node.js")
    add_servers(debian, options.cache)
    add_node(debian, options.cache)
    print("Building the package")
    result = bundle(target, debian)
    digest = hashlib.sha256(result.read_bytes()).hexdigest()
    print(f"{result}\n{result.stat().st_size / 1e6:.0f} MB, SHA-256 {digest}")


if __name__ == "__main__":
    main()
