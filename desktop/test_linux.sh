#!/bin/sh
# Install, use, update and remove the Ubuntu package as a person would.
# It changes the system it runs on, so use it on a test machine:
#   sh desktop/test_linux.sh dist/SpeiiHosting-*.deb
set -eu
package=$(realpath "$1")
program=/usr/lib/SpeiiHosting
core=$program/speii-core/bin/python3
if [ -e "$HOME/.speiihosting" ] || [ -e "$program" ]; then
    echo "SpeiiHosting is already used here. Run this on a test machine." >&2
    exit 1
fi

say() { printf '\n== %s\n' "$*"; }
wait_for() {
    for _ in $(seq 60); do
        if "$@" >/dev/null 2>&1; then return; fi
        sleep 0.5
    done
    echo "Gave up waiting for: $*" >&2
    cat "$HOME"/.local/share/io.speiihosting.desktop/logs/core.log 2>/dev/null >&2 || true
    exit 1
}
gone() { ! "$@"; }
speii() { "$core" -I -m speiihosting "$@"; }
apt() { sudo env DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 apt-get "$@" -y -qq >/dev/null; }
install_package() { apt install "$@" "$package"; }

say "Install"
install_package
"$program/speii-core/speii-bin/nginx" -v
"$program/speii-core/speii-bin/cloudflared" --version
"$program/speii-core/speii-bin/node/bin/npm" --version

say "Open the window; its core starts and stops with it"
# Without a desktop session of its own, the window waits half a minute for one.
xvfb-run -a dbus-run-session -- speiihosting-desktop >/dev/null 2>&1 &
window=$!
trap 'pkill -x speiihosting-de || true' EXIT
wait_for pgrep -f 'speiihosting\.api --parent'
pkill -x speiihosting-de
wait_for gone pgrep -f 'speiihosting\.api --parent'
wait "$window" || true

say "Host a site on this computer only"
site=$(mktemp -d)
echo '<h1>Hello from Ubuntu</h1>' > "$site/index.html"
(cd "$site" && speii host-front --name hello --local)
address=$(speii list --json | grep -o 'http://127\.0\.0\.1:[0-9]*' | head -n 1)
served() { curl -fsS "$address" | grep -q 'Hello from Ubuntu'; }
wait_for served
echo "$address answers"

say "Root is told to use a normal user, before every page is an error 500"
told=$(cd "$site" && sudo -H "$core" -I -m speiihosting host-front --name root --local 2>&1) && exit 1
echo "$told" | tr '\n' ' ' | grep -q 'normal user'

say "Host a small JavaScript app with the Node.js inside the app"
app=$(mktemp -d)
echo '{"name": "first", "scripts": {"start": "node index.js"}}' > "$app/package.json"
echo 'require("http").createServer((_, answer) => answer.end("Node " + process.execPath))
  .listen(process.env.PORT, "127.0.0.1")' > "$app/index.js"
"$core" -I -m speiihosting service stop
# Without the folders where a test machine keeps its own Node.js.
(cd "$app" && PATH=/usr/sbin:/usr/bin:/sbin:/bin speii host-dynamic --name first --local --port 3000)
wait_for sh -c "curl -fsS http://127.0.0.1:3000 | grep -q $program"
curl -fsS http://127.0.0.1:3000; echo

say "Update the app; the site comes back by itself"
install_package --reinstall
wait_for served

say "Remove the app; hosting stops and the project stays"
apt remove speii-hosting
wait_for gone served
if [ -e "$program" ]; then
    echo "Files were left behind:" >&2
    find "$program" | head >&2
    exit 1
fi
if [ -e "$HOME/.config/systemd/user/speiihos.service" ]; then
    echo "It still starts at sign-in." >&2
    exit 1
fi
test -f "$HOME/.speiihosting/sites/hello/live/index.html"
say "Everything works"
