#!/bin/sh
# Stop hosting before the program files are replaced or removed.
# Projects and settings in each person's home folder are never touched.
core=/usr/lib/SpeiiHosting/speii-core/bin/python3
again=/run/speiihosting-restart
[ -x "$core" ] || exit 0

as_person() {
    person=$1 && shift
    id=$(id -u "$person") || return 1
    home=$(getent passwd "$person" | cut -d: -f6)
    (cd / && runuser -u "$person" -- env HOME="$home" XDG_RUNTIME_DIR="/run/user/$id" "$@") </dev/null
}

rm -f "$again"
for process in /proc/[0-9]*; do
    [ "$(readlink "$process/exe" 2>/dev/null)" = "$core" ] || continue
    tr '\0' ' ' < "$process/cmdline" | grep -q -e '-m speiihosting\.daemon' || continue
    person=$(stat -c %U "$process") || continue
    data=$(tr '\0' '\n' < "$process/environ" | sed -n 's/^SPEIIHOSTING_HOME=//p' | head -n 1)
    echo "Stopping the sites that $person hosts"
    as_person "$person" SPEIIHOSTING_HOME="$data" "$core" -I -m speiihosting service stop >/dev/null
    # An update starts them again in postinst.sh.
    [ "$1" = upgrade ] && (umask 077 && printf '%s\t%s\n' "$person" "$data" >> "$again")
done

if [ "$1" = remove ]; then
    getent passwd | while IFS=: read -r person _ _ _ _ home _; do
        unit=$home/.config/systemd/user/speiihos.service
        # Leave it alone if it belongs to a copy that was installed another way.
        grep -qsF "$core" "$unit" || continue
        as_person "$person" systemctl --user disable speiihos.service >/dev/null 2>&1
        as_person "$person" rm -f "$unit" "$home/.config/systemd/user/default.target.wants/speiihos.service"
    done
fi
exit 0
