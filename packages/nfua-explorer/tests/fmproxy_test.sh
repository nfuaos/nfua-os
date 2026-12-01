#!/bin/bash
# fmproxy end to end, never touching the real session.  Runs on the shared hidden harness
# (nfua_common `nfua_hidden`: private Xvfb, private D-Bus with its own runtime folder, portal
# and keyring blocked, clean environment, leftovers ended) with fmproxy's activation files in
# a throwaway HOME, the real Explorer (own socket name) and a Thunar stand-in
# (tests/thunar_standin.py; Thunar was uninstalled 2026-11-16).  The session
# phase uses a stand-in logind on the private bus (tests/login1_standin.py).
#   bash tests/fmproxy_test.sh [outdir]
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
REAL=$(getent passwd "$(id -u)" | cut -d: -f6)
. "${NFUA_COMMON:-$REAL/Claude/nfua-common}/nfua_common/testing/hidden.sh"
OUT=${1:-$(mktemp -d -p "$REAL/.cache" fmproxy-test-XXXX)}
SB=$(mktemp -d -p "$REAL/.cache" fmproxy-sb-XXXX)
case "$SB" in "$REAL"/.cache/fmproxy-sb-*) ;; *) echo "bad sandbox"; exit 1;; esac
trap 'rm -rf "$SB"' EXIT
# the HOME is prepared here (the bus must find the activation files when it starts) and is
# shared by the three sessions below; the harness's own work folder is $SB/w
mkdir -p "$SB/home/.local/share/dbus-1/services" "$SB/files/sub"
for f in "$HERE"/dbus/*.service; do sed "s|@APP_DIR@|$HERE|g" "$f" > "$SB/home/.local/share/dbus-1/services/$(basename "$f")"; done
# Thunar is uninstalled (2026-11-16): org.xfce.Thunar is activated as the stand-in, which wins over
# the leftover system file because the HOME's service folder comes first
printf '[D-BUS Service]\nName=org.xfce.Thunar\nExec=/usr/bin/python3 %s/tests/thunar_standin.py --daemon\n' "$HERE" \
    > "$SB/home/.local/share/dbus-1/services/org.xfce.Thunar.service"
echo hi > "$SB/files/a.txt"; echo x > "$SB/files/sub/b.txt"
session() {     # no window manager and no Qt scale factor, as this test always ran
    nfua_hidden --app nfua-explorer --work "$SB/w" --home "$SB/home" --screen 1600x1000 --scale 0 --no-wm \
        --timeout 120 --env NFUA_EXPLORER_SERVER=fmtest --env NFUA_EXPLORER_CONFIG="$SB/cfg.json" \
        --env SB="$SB" --env OUT="$OUT" --env HERE="$HERE" -- "$@"
}
session bash "$HERE/tests/fmproxy_inner.sh" 2>"$OUT/stderr.txt"
rc=$?
echo "-- login race"
for phase in window daemon; do
  session bash "$HERE/tests/fmproxy_login_inner.sh" $phase 2>>"$OUT/stderr-login.txt" || rc=1
done
echo "-- ends with its session"
session bash "$HERE/tests/fmproxy_session_inner.sh" 2>>"$OUT/stderr-session.txt" || rc=1
echo "output in $OUT"
exit $rc
