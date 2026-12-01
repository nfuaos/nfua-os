# Sourced by tests/all.sh (and usable by hand): what the suites' private session bus may start.
#
# tm_private_services RUNTIME_DIR
#   The private bus (dbus-run-session with XDG_RUNTIME_DIR=RUNTIME_DIR) looks for activatable services
#   in $XDG_RUNTIME_DIR/dbus-1/services FIRST (the standard session service directories; the first
#   file for a name wins). Stand-ins are put there for every service of the user's own shell apps
#   (~/.local/share/dbus-1/services: the file dialog portal backend, file manager, notification
#   server ...) and every portal service of the system: asked for on the private bus, the stand-in
#   only notes the name in RUNTIME_DIR/activations.log and fails, so no live shell app or portal is
#   ever started inside a test (2026-11-26: a test bus started the live file dialog backend, which
#   aborted without a display and reached the journal).
#
# tm_nocore
#   The command prefix for RLIMIT_CORE = 1 byte, soft and hard, for everything a suite starts, the
#   bus and what it activates included (the kernel then skips the dump handler, nothing reaches the
#   journal; `ulimit -c 1` would be 1 KiB and 0 still calls systemd-coredump).
tm_private_services() {
    local run="$1" dir stub name f
    dir="$run/dbus-1/services"
    mkdir -p "$dir" || return 1
    chmod 700 "$run/dbus-1" "$dir"             # the bus ignores a folder others could write to
    stub="$run/refused-service"
    printf '#!/bin/sh\necho "$1" >> "%s/activations.log"\nexit 1\n' "$run" > "$stub"
    chmod 755 "$stub"
    for f in "${XDG_DATA_HOME:-$HOME/.local/share}"/dbus-1/services/*.service \
             /usr/local/share/dbus-1/services/*portal*.service /usr/share/dbus-1/services/*portal*.service; do
        [ -f "$f" ] || continue
        name=$(sed -n 's/^Name=//p' "$f" | head -1)
        [ -n "$name" ] || continue
        case "$name" in *[!A-Za-z0-9._-]*) continue ;; esac
        printf '[D-BUS Service]\nName=%s\nExec=%s %s\n' "$name" "$stub" "$name" > "$dir/$name.service"
    done
}
tm_nocore() {
    command -v prlimit >/dev/null 2>&1 && echo "prlimit --core=1:1 --"
}
