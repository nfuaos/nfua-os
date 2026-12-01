#!/bin/bash
# Idle wake-ups of the resident menu, per thread, on a quiet private hidden screen
# (README of nfua_common, "Zero work while idle"): start it hidden, let start-up finish,
# then count voluntary context switches per thread over SECONDS (default 10). Expected: 0.
#   tools/idle.sh [file-to-test] [seconds]
cd "$(dirname "$(realpath "$0")")/.." || exit 2
F=$(realpath "${1:-nfua-startmenu.py}"); SECS=${2:-10}
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
nfua_hidden --app nfua-startmenu --look fonts --timeout 120 --env XDG_CURRENT_DESKTOP=XFCE --env NFUA_STARTMENU_DRYRUN=1 \
    -- bash -c '
F=$1; SECS=$2
python3 "$F" --daemon >"$W/menu.log" 2>&1 & pid=$!
for _ in $(seq 100); do python3 "$F" --status 2>/dev/null | grep -q "\"running\": true" && break; sleep 0.1; done
sleep 5                                       # prewarm and first paint done
snap(){ for t in /proc/$pid/task/*; do printf "%s %s %s\n" "${t##*/}" "$(cat $t/comm)" "$(grep ^voluntary_ctxt $t/status | cut -f2)"; done; }
a=$(snap); sleep "$SECS"; b=$(snap)
echo "idle wake-ups in $SECS s (pid $pid):"
join <(echo "$a" | sort) <(echo "$b" | sort) | awk "{printf \"  %-8s %-18s %d\n\", \$1, \$2, \$5-\$3; s+=\$5-\$3} END {print \"  total \" s}"
python3 "$F" --quit; wait $pid
' idle "$F" "$SECS"
