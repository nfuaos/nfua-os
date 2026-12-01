#!/bin/bash
# The watcher's tray icon comes back when the tray host (org.kde.StatusNotifierWatcher, served by the
# taskbar) restarts.  Inside the shared harness (nfua_hidden: private Xvfb, private D-Bus +
# runtime folder, throwaway HOME); the library's stand-in tray host logs every registration.
set -u
cd "$(dirname "$(realpath "$0")")/.." || exit 2
NFUA_COMMON=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import libpath; print(libpath.LIB)' "$PWD") && export NFUA_COMMON   # the shared library (libpath.py: the ONE lookup)
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
if [ -z "${W:-}" ]; then
    nfua_hidden --app nfua-eventviewer --no-wm --timeout 120 -- bash "$PWD/tests/tray_host_restart.sh"
    exit $?
fi
ROOT=$PWD
HOST="python3 $NFUA_COMMON/nfua_common/testing/fake_sni_watcher.py $W/reg.log"
export NFUA_EVENTVIEWER_DATA=$W/data NFUA_EVENTVIEWER_WATCHER_CONFIG=$W/watcher.json QT_QPA_PLATFORM=xcb
echo '{"show_icon": "always", "notify_critical": false, "lookback_hours": 0}' > $W/watcher.json
P=0; F=0
ok()  { echo "ok   $*"; P=$((P+1)); }
bad() { echo "FAIL $*"; F=$((F+1)); }
regs() { cat $W/reg.log 2>/dev/null | wc -l; }
$HOST & H=$!
sleep 0.5
python3 $ROOT/watcher.py > $W/watcher.log 2>&1 & WP=$!
for _ in $(seq 100); do [ "$(regs)" -ge 1 ] && break; sleep 0.1; done
[ "$(regs)" -ge 1 ] && ok "icon registers with the tray host" || bad "no registration at start"
for round in 1 2; do
    kill $H; wait $H 2>/dev/null; sleep 1
    before=$(regs)
    $HOST & H=$!
    for _ in $(seq 100); do [ "$(regs)" -gt "$before" ] && break; sleep 0.1; done
    [ "$(regs)" -gt "$before" ] && ok "icon comes back after tray host restart $round" || bad "icon gone after tray host restart $round"
done
python3 $ROOT/watcher.py --set show_icon critical >/dev/null; sleep 1   # hidden while the host restarts
kill $H; wait $H 2>/dev/null; sleep 1
$HOST & H=$!; sleep 1
before=$(regs)
python3 $ROOT/watcher.py --set show_icon always >/dev/null
for _ in $(seq 100); do [ "$(regs)" -gt "$before" ] && break; sleep 0.1; done
[ "$(regs)" -gt "$before" ] && ok "a hidden icon shows on the new host when it is needed" || bad "hidden icon never reached the new host"
kill -0 $WP 2>/dev/null && ok "watcher still running" || bad "watcher died"
grep -q Traceback $W/watcher.log && bad "traceback: $(grep -A3 Traceback $W/watcher.log | head -5)" || ok "no tracebacks"
kill $WP $H 2>/dev/null; wait 2>/dev/null
echo; echo "$P/$((P+F)) checks passed"
[ $F = 0 ]
