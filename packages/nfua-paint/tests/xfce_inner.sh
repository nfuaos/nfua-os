#!/bin/bash
# The real-X tests under xfwm4.  Run INSIDE a harness session that has the window manager
# (nfua_hidden without --no-wm, see all.sh); DISPLAY is the private screen.
cd "$(dirname "$0")/.." || exit 1
D=$DISPLAY
T=$HOME/.cache/nfua-paint-test/xfce
mkdir -p "$T"
rc=0
python3 tests/hidden_e2e.py "$D" 2>&1 | grep -E "^(ok|FAIL)|failed"
[ "${PIPESTATUS[0]}" = 0 ] || rc=1
python3 tests/hidden_clipboard.py "$D" 2>&1 | grep -E "^(ok|FAIL)|failed"
[ "${PIPESTATUS[0]}" = 0 ] || rc=1
python3 tests/stress_hidden.py "$D" 8 2>&1 | grep -E "^FAIL|problems"
[ "${PIPESTATUS[0]}" = 0 ] || rc=1
python3 tests/xfce_window.py "$D" "$T" 2>&1 | grep -E "^(ok|FAIL)|failed|saved"
[ "${PIPESTATUS[0]}" = 0 ] || rc=1
exit $rc
