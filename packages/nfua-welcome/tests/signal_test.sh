#!/bin/bash
# The new-app rule of 2026-11-19: an IDLE Welcome window quits at once on SIGTERM / SIGHUP (the end
# of the session), with the marker written. Inside nfua_hidden only; the process is ours, killed by pid.
[ -n "$W" ] && case "$HOME" in "$W"/*) ;; *) echo "FAIL not in a sandbox home"; exit 1;; esac || { echo "FAIL no harness"; exit 1; }
export NFUA_WELCOME_FENCE="$W"
unset $(env | grep -oE '^(CLAUDE|ANTIGRAVITY_|AGY_)[A-Za-z0-9_]*')
pass=0; fail=0
ok() { if [ "$1" = 0 ]; then echo "PASS $2"; pass=$((pass+1)); else echo "FAIL $2"; fail=$((fail+1)); fi; }
for sig in TERM HUP; do
    rm -rf "$HOME/.config/nfua/welcome"
    python3 run.py --first-sign-in & pid=$!
    for _ in $(seq 100); do
        python3 run.py --status 2>/dev/null | grep -q '"painted": true' && break
        sleep 0.1
    done
    python3 run.py --status | grep -q '"painted": true'; ok $? "SIG$sig: the window is up (first sign-in, no marker)"
    sleep 1                                         # idle: nothing wakes Qt's loop by itself
    t0=$(date +%s%N); kill -$sig "$pid"
    for _ in $(seq 50); do kill -0 "$pid" 2>/dev/null || break; sleep 0.05; done
    t1=$(date +%s%N); ms=$(( (t1-t0)/1000000 ))
    if kill -0 "$pid" 2>/dev/null; then kill -9 "$pid"; ok 1 "SIG$sig: still running after $ms ms"; else
        wait "$pid"; ok 0 "SIG$sig: quit in $ms ms"; fi
    [ "$ms" -lt 2000 ]; ok $? "SIG$sig: under 2 s"
    grep -q '"how": "shown"' "$HOME/.config/nfua/welcome/done"; ok $? "SIG$sig: the marker was written when it showed"
done
echo "signal: $pass passed, $fail failed"
[ "$fail" = 0 ]
