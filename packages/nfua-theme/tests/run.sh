#!/bin/bash
# tests/run.sh [outdir]: build the theme, show it on a private 4K Xvfb with a throwaway xfwm4
# (copy of the real xfwm4 settings), compare with the reference snips. Never uses :0.
cd "$(dirname "$(realpath "$0")")/.." || exit 1
OUT=${1:-$(mktemp -d)}; mkdir -p "$OUT"; ROOT=$PWD
source tests/isolate.sh
python3 make_theme.py >/dev/null || exit 1
source tests/env.sh "$OUT" "${THEME:-NFUA}" || exit 1
python3 "$ROOT/tests/win.py" "Second window" 1500 300 450 300 folder 2>/dev/null & echo $! >> "$OUT/pids"
sleep 1
python3 "$ROOT/tests/win.py" "Task Manager" 400 300 684 400 utilities-system-monitor 2>/dev/null & export MAIN_WIN_PID=$!; echo $! >> "$OUT/pids"
sleep 1.5
python3 "$ROOT/tests/check.py" "$OUT"; rc=$?
[ -n "$KEEP" ] || "$ROOT/tests/stop.sh" "$OUT"
if isolate_unchanged; then echo "ok   $ISO_LABEL"; echo "isolation: 1 passed, 0 failed"
else echo "FAIL $ISO_LABEL"; isolate_diff; echo "isolation: 0 passed, 1 failed"; rc=1; fi
echo "screenshots in $OUT"; exit $rc
