#!/bin/bash
# All tests of nfua-keys. Last line: "N passed, M failed". Hidden X server only, never :0.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
# the real home's switch files and the real helper's pids: snapshot now, compared at the end
REALSNAP=$(mktemp) || exit 1; trap 'rm -f "$REALSNAP"' EXIT
/usr/bin/python3 -I tests/realfiles.py snap "$REALSNAP" || { echo "FAIL: snapshot of the real files"; echo "0 passed, 1 failed"; exit 1; }
./build.sh || { echo "FAIL: build"; echo "0 passed, 1 failed"; exit 1; }
cc -O2 -Wall -Wextra -Wno-unused-function -o tests/test-tap tests/test-tap.c || exit 1
cc -O2 -Wall -o tests/keyinject tests/keyinject.c -lX11 -lXi -lXtst || exit 1
cc -O2 -Wall -o tests/classwin tests/classwin.c -lX11 || exit 1
# each step: its output and exit status to nfua_count, which also fails a step that crashed or
# printed no "N passed, M failed" line
show() { echo "$1" | grep -v '^PASS'; nfua_count "$1" "$2" "$3"; }
out=$(./tests/test-tap); rc=$?;                                                  show "$out" $rc test-tap
out=$(nfua_noscreen python3 tests/system_stage.py 2>&1); rc=$?;                 show "$out" $rc system_stage.py
out=$(bash tests/displaywait.sh ./nfua-keys-watch 2>&1); rc=$?;                  show "$out" $rc displaywait.sh
out=$(bash tests/sigwait.sh ./nfua-keys-watch 2>&1); rc=$?;                     show "$out" $rc sigwait.sh
out=$(nfua_hidden --app nfua-keys --screen 1280x800 --scale 0 --timeout 600 -- python3 tests/hidden.py 2>&1); rc=$?
show "$out" $rc hidden.py
out=$(/usr/bin/python3 -I tests/realfiles.py compare "$REALSNAP"); rc=$?;       show "$out" $rc realfiles.py
nfua_summary
