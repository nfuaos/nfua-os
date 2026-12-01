#!/bin/bash
# Computer Management hook (nfua_common embed, 0.1.26): the viewer inside a stand-in host on a
# hidden screen, and --embed-into without a host (bad id, a window that does not exist, the
# host's wire closed) ending cleanly. Inside the shared harness (nfua_hidden); never :0.
set -u
cd "$(dirname "$(realpath "$0")")/.." || exit 2
NFUA_COMMON=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import libpath; print(libpath.LIB)' "$PWD") && export NFUA_COMMON   # the shared library (libpath.py: the ONE lookup)
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
if [ -z "${W:-}" ]; then
    nfua_hidden --app nfua-eventviewer --scale 0 --screen 1600x1000 --timeout 150 -- bash "$PWD/tests/hidden_embed.sh"
    exit $?
fi
case "$DISPLAY" in :0|:0.0|"") echo "refusing: not a private display"; exit 2;; esac
ROOT=$PWD
export QT_QPA_PLATFORM=xcb
export NFUA_EVENTVIEWER_CONFIG=$W/viewer.json NFUA_EVENTVIEWER_DATA=$W/data
NFUA_PASSED=0; NFUA_FAILED=0
ends() {   # ends SECONDS CMD... : rc of CMD, 124 when it is still running after SECONDS
    local s=$1; shift
    "$@" & local p=$!
    for _ in $(seq $((s * 10))); do kill -0 $p 2>/dev/null || break; sleep 0.1; done
    if kill -0 $p 2>/dev/null; then kill -9 $p; wait $p 2>/dev/null; return 124; fi
    wait $p
}
run() { shift; python3 $ROOT/eventviewer.py "$@"; }
ends 15 run x system --embed-into < /dev/null > $W/a.out 2> $W/a.err; rc=$?
nfua_check $([ $rc = 2 ] && grep -q "needs a window id" $W/a.err && echo 0 || echo 1) "--embed-into without an id: message, exit 2" "rc $rc"
ends 15 run x system --embed-into nope < /dev/null > $W/b.out 2> $W/b.err; rc=$?
nfua_check $([ $rc = 2 ] && grep -q "bad window id" $W/b.err && echo 0 || echo 1) "--embed-into nope: message, exit 2" "rc $rc"
echo '{"geometry": "kept"}' > $NFUA_EVENTVIEWER_CONFIG
ends 30 run x system --embed-into 0x3fffff0 --embed-top 0x3fffff1 < /dev/null > $W/c.out 2> $W/c.err; rc=$?
nfua_check $([ $rc != 124 ] && ! grep -q Traceback $W/c.err && echo 0 || echo 1) "no host (window does not exist, wire closed): ends by itself, no traceback" "rc $rc"
(sleep 4) | ends 30 run x system --embed-into 0x3fffff0 > $W/d.out 2> $W/d.err; rc=$?
nfua_check $([ $rc != 124 ] && ! grep -q Traceback $W/d.err && echo 0 || echo 1) "no host, wire closed after 4 s: ends, no traceback" "rc $rc"
nfua_check $(grep -q '"geometry": "kept"' $NFUA_EVENTVIEWER_CONFIG && [ "$(grep -c . $NFUA_EVENTVIEWER_CONFIG)" = 1 ] && echo 0 || echo 1) "embedded runs never save the window state"
out=$(python3 $ROOT/tests/embed_host.py $ROOT/eventviewer.py 2> $W/host.err); rc=$?; echo "$out"; nfua_count "$out" "$rc" embed_host
nfua_check $(grep -q Traceback $W/host.err && echo 1 || echo 0) "no traceback in the hosted viewer"
nfua_check $(grep -q '"geometry": "kept"' $NFUA_EVENTVIEWER_CONFIG && echo 0 || echo 1) "hosted run left the window state alone"
nfua_summary
