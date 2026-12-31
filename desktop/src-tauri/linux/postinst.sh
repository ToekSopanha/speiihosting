#!/bin/sh
# Start the sites again that prerm.sh stopped for an update.
core=/usr/lib/SpeiiHosting/speii-core/bin/python3
again=/run/speiihosting-restart
[ "$1" = configure ] && [ -f "$again" ] || exit 0
while IFS="$(printf '\t')" read -r person data; do
    id=$(id -u "$person") || continue
    home=$(getent passwd "$person" | cut -d: -f6)
    echo "Starting the sites that $person hosts"
    (cd / && runuser -u "$person" -- env HOME="$home" XDG_RUNTIME_DIR="/run/user/$id" \
        SPEIIHOSTING_HOME="$data" "$core" -I -m speiihosting service start </dev/null >/dev/null) || true
done < "$again"
rm -f "$again"
exit 0
