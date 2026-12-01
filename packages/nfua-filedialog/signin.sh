#!/bin/sh
# nfua-filedialog-signin: a fresh desktop portal for every X sign-in.
#
# Called once from ~/.xsessionrc (install.py adds a marked block; --undo removes it), so it runs at
# every sign-in BEFORE xfce4-session starts any client. The user's systemd manager outlives a
# sign-out: the desktop portal (xdg-desktop-portal) and its display-bound backends
# (xdg-desktop-portal-gtk, -xapp, ..., and this app's nfua-filedialog backend) started in the
# earlier session keep running with that session's broken state (the GTK backend died with the old
# X server, the frontend keeps waiting on it). Every app of the new session that asks the portal
# (Settings.ReadAll at start) then waited for the 25 s D-Bus timeout (2026-11-25 re-login).
# Here those units are stopped and their failed state reset; D-Bus activation starts them again at
# the first call, after the session's DISPLAY / XAUTHORITY are in the activation environment.
# Nothing else is touched: the document portal and the permission store do not depend on the
# display and keep running.
#
# Changes nothing when: no unit of that kind runs (the first sign-in after boot); another graphical
# session of this user is active or online (its apps use the portal); this session's id is unknown;
# an automation session runs it without the test stand-ins (prints the plan only). Never blocks longer
# than NFUA_FILEDIALOG_SIGNIN_TIMEOUT seconds per call (default 10). Always exits 0.
#   nfua-filedialog-signin [--dry-run]
# Log: ${XDG_CACHE_HOME:-~/.cache}/nfua/filedialog/signin.log (one line per sign-in).
# Tests: NFUA_FILEDIALOG_SYSTEMCTL / NFUA_FILEDIALOG_LOGINCTL name stand-ins.

SYSTEMCTL=${NFUA_FILEDIALOG_SYSTEMCTL:-systemctl}
LOGINCTL=${NFUA_FILEDIALOG_LOGINCTL:-loginctl}
WAIT=${NFUA_FILEDIALOG_SIGNIN_TIMEOUT:-10}
LOG=${NFUA_FILEDIALOG_SIGNIN_LOG:-${XDG_CACHE_HOME:-$HOME/.cache}/nfua/filedialog/signin.log}
PATTERNS="xdg-desktop-portal.service xdg-desktop-portal-*.service nfua-filedialog.service"
DRY=
[ "${1:-}" = "--dry-run" ] && DRY=1
if [ -z "$DRY" ] && [ -z "$NFUA_FILEDIALOG_SYSTEMCTL" ]; then
    HERE=$(dirname -- "$(realpath -- "$0" 2>/dev/null || printf '%s' "$0")")
    if ! python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import fdwire; fdwire.setup(); from nfua_common import automation; sys.exit(1 if automation.in_environ() else 0)' "$HERE" >/dev/null 2>&1; then
        DRY=1                           # an automation session (or missing guard) never stops the real portal
    fi
fi

say() {
    line="$(date '+%Y-%m-%d %H:%M:%S') session ${XDG_SESSION_ID:-?}: $*"
    [ -n "$DRY" ] && { echo "$line"; return; }
    mkdir -p "$(dirname "$LOG")" 2>/dev/null || return
    if [ -f "$LOG" ] && [ "$(wc -c < "$LOG" 2>/dev/null || echo 0)" -gt 65536 ]; then
        mv -f "$LOG" "$LOG.old" 2>/dev/null
    fi
    echo "$line" >> "$LOG" 2>/dev/null
}

me=${XDG_SESSION_ID:-}
if [ -z "$me" ]; then
    say "skipped: no XDG_SESSION_ID (cannot tell this session from others)"
    exit 0
fi

# another graphical session of this user that is still in use: leave its portal alone
for s in $(timeout "$WAIT" "$LOGINCTL" show-user "$(id -u)" -p Sessions --value 2>/dev/null); do
    [ "$s" = "$me" ] && continue
    info=$(timeout "$WAIT" "$LOGINCTL" show-session "$s" -p State -p Type -p Class 2>/dev/null)
    case "$info" in *Class=user*) ;; *) continue ;; esac
    case "$info" in *Type=x11*|*Type=wayland*|*Type=mir*) ;; *) continue ;; esac
    case "$info" in
        *State=active*|*State=online*)
            say "skipped: graphical session $s of this user is still in use"
            exit 0 ;;
    esac
done

# shellcheck disable=SC2086  # the patterns are passed to systemctl as they are
rows=$(timeout "$WAIT" "$SYSTEMCTL" --user list-units --all --plain --no-legend --no-pager $PATTERNS 2>/dev/null)
running=$(printf '%s\n' "$rows" | awk '$3=="active"||$3=="activating"||$3=="reloading"||$3=="deactivating"{print $1}' | tr '\n' ' ')
failed=$(printf '%s\n' "$rows" | awk '$3=="failed"{print $1}' | tr '\n' ' ')
running=${running% }
failed=${failed% }
if [ -z "$running" ] && [ -z "$failed" ]; then
    say "nothing to do: no portal left from an earlier session"
    exit 0
fi
if [ -n "$DRY" ]; then
    say "would stop: ${running:-none}; would reset failed: ${failed:-none}"
    exit 0
fi
rc=0
if [ -n "$running" ]; then
    # shellcheck disable=SC2086
    timeout "$WAIT" "$SYSTEMCTL" --user stop $running >/dev/null 2>&1 || rc=$?
fi
# shellcheck disable=SC2086
timeout "$WAIT" "$SYSTEMCTL" --user reset-failed $running $failed >/dev/null 2>&1
say "stopped: ${running:-none} (exit $rc); reset failed: ${failed:-none}; D-Bus activation starts them fresh"
exit 0
