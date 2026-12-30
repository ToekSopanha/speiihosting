# SpeiiHosting desktop app

- `ui/` is the control panel (React and TypeScript). `npm run ui` builds it into `src/speiihosting/webui`, where the Python core serves it.
- `src-tauri/` is the window (Tauri 2, Rust). It starts the bundled Python core, shows its page, and offers the folder picker. All hosting logic stays in Python.
- `build_windows.py` collects Python, the locked packages, Nginx and cloudflared, checks every download against its SHA-256, and builds the installer.

## Change the logo

The logo is pixel-art mustard greens (ស្ពៃ, *spei*), drawn as text in `icons.py`. Edit it there and run `python desktop/icons.py` to write every icon file.

## Work on the screens

```sh
cd desktop
npm ci
npm run ui
speiihos app
```

Set `SPEIIHOSTING_HOME` to an empty folder first if you do not want to touch your real projects.

## Build the Windows installer

On Windows, install uv, Node.js and Rust with the Microsoft build tools:

```sh
cd desktop && npm ci && cd ..
python desktop/build_windows.py
```

The result is `dist/SpeiiHosting-<version>-setup.exe`. On macOS and Linux the same script works with [llvm-mingw](https://github.com/mstorsjo/llvm-mingw) and NSIS on PATH and the Rust target `x86_64-pc-windows-gnullvm`; set `CARGO_TARGET_X86_64_PC_WINDOWS_GNULLVM_LINKER=x86_64-w64-mingw32-clang` and `CARGO_TARGET_X86_64_PC_WINDOWS_GNULLVM_RUSTFLAGS="-C target-feature=+crt-static -C link-arg=-static"`.

The installer is not signed. Sign it with your own certificate before sharing it widely.
