#!/bin/bash
# 40 quick starts and quits of every window (inside nfua_hidden, run by tests/all.sh): none may
# end by a crash or stay behind. A crash at exit shows only some of the time, so one start is
# not enough (nfua-common README, "Leaving without a crash at exit").
. "${NFUA_COMMON:-$WIN10COMMON}/nfua_common/testing/hidden.sh"
RC=0
one() {     # one <label> <app> [--hold S] -- command...
    local label=$1; shift
    local out
    out=$(nfua_quick_starts -n 40 --app "$@" 2>&1); local rc=$?
    echo "quick starts, $label: $(echo "$out" | tail -n 1)"
    [ $rc = 0 ] || { echo "$out" | tail -n 8; RC=1; }
}
one "main window" nfua-settings -- python3 run.py
one "Network page" nfua-settings -- python3 run.py --page network
one "Storage page, quit after 0.3 s" nfua-settings --hold 0.3 -- python3 run.py --page storage
one "System window" nfua-settings-system -- python3 run.py --system
one "Mouse Properties" nfua-settings-mouse -- python3 run.py --mouse
[ $RC = 0 ] && echo "quick starts: ALL OK" || echo "quick starts: FAILED"
exit $RC
