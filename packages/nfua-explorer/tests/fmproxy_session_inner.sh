#!/bin/bash
# fmproxy ends with its own session (inside fmproxy_test.sh's private bus and hidden X; no
# Explorer is started here).  1: a second fmproxy takes the names -> the first one ends;
# 2: a stand-in logind on the private bus says the session is closing / gone -> it ends;
# a proxy in an active session, or waiting behind Thunar, stays.
set -u
fails=0
check() { if [ "$2" = 0 ]; then echo "PASS $1"; else echo "FAIL $1"; fails=$((fails+1)); fi; }
owner() { gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
  --method org.freedesktop.DBus.GetConnectionUnixProcessID "$1" 2>/dev/null | sed -E 's/.*uint32 ([0-9]+).*/\1/'; }
owns() { [ "$(owner org.freedesktop.FileManager1)" = "$1" ] && [ "$(owner org.xfce.FileManager)" = "$1" ]; }
alive() { kill -0 "$1" 2>/dev/null && ! grep -q '^State:.*Z' /proc/"$1"/status 2>/dev/null; }
until_gone() { local i; for i in $(seq "$2"); do alive "$1" || return 0; sleep 0.1; done; return 1; }
until_owns() { local i; for i in $(seq "$2"); do owns "$1" && return 0; sleep 0.1; done; return 1; }
ctl() { gdbus call --session --dest org.freedesktop.login1 --object-path /test --method test.Control."$@" >/dev/null; }
LOG=${XDG_CACHE_HOME:-$HOME/.cache}/nfua/explorer/fmproxy.log
export NFUA_EXPLORER_FMPROXY_LOGIN_BUS=session        # logind = the stand-in on this private bus, never the real one
proxy() { python3 "$HERE/fmproxy.py" >&2 & echo $!; }   # not on stdout: $(...) would wait for it
PIDS=()
trap 'for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null; done' EXIT

# ---- 1: takeover (no logind here: "not in a login session")
A=$(proxy); PIDS+=("$A")
until_owns "$A" 50; check "first fmproxy owns both names" $?
sleep 2; alive "$A"; check "it stays while nothing happens (no Explorer running)" $?
B=$(proxy); PIDS+=("$B")
until_owns "$B" 50; check "a second fmproxy (the next session's) takes both names" $?
until_gone "$A" 50; check "the first one ends within 5 s" $?
grep -q "was taken by another fmproxy (pid $B)" "$LOG"; check "its log says why" $?
alive "$B"; check "the new one keeps running" $?
kill "$B"; until_gone "$B" 30

# ---- 2: waiting behind Thunar is not a loss
python3 "$HERE/tests/thunar_standin.py" "$SB/files" >/dev/null 2>&1 & T=$!; sleep 2.5      # a window: fmproxy must leave it alone
C=$(proxy); PIDS+=("$C"); sleep 4
alive "$C"; check "a fmproxy queued behind Thunar (never owned the names) stays" $?
kill "$C"; until_gone "$C" 30
for p in $(pgrep -f "tests/thunar_standin.py"); do tr '\0' '\n' </proc/$p/environ 2>/dev/null | grep -q "^DISPLAY=$DISPLAY$" && kill $p; done
sleep 1

# ---- 3: the login session closes (stand-in logind)
python3 "$HERE/tests/login1_standin.py" active & L=$!; PIDS+=("$L")
for i in $(seq 50); do [ -n "$(owner org.freedesktop.login1)" ] && break; sleep 0.1; done
D=$(proxy); PIDS+=("$D")
until_owns "$D" 50; check "fmproxy in an active session owns the names" $?
sleep 2; alive "$D"; check "it stays while the session is active" $?
grep -q "runs in login session /org/freedesktop/login1/session/t1 (active)" "$LOG"; check "it found its session through logind" $?
t=$(date +%s.%N); ctl SetState closing
until_gone "$D" 50; check "session goes to 'closing' (log-off): it ends within 5 s ($(echo "$(date +%s.%N) - $t" | bc | cut -c1-4) s)" $?
grep -q "ends: its login session is closing" "$LOG"; check "its log says why" $?
E=$(proxy); PIDS+=("$E")
until_gone "$E" 50; check "a fmproxy started into a closing session ends at once" $?
ctl SetState active
F=$(proxy); PIDS+=("$F"); until_owns "$F" 50; sleep 1
ctl Remove
until_gone "$F" 50; check "session removed: it ends within 5 s" $?
G=$(proxy); PIDS+=("$G"); until_owns "$G" 50; sleep 1.5
alive "$G"; check "with no session for it (D-Bus activation), it stays" $?
kill "$G"; until_gone "$G" 30; kill "$L" 2>/dev/null
cp "$LOG" "$OUT/fmproxy-session.log" 2>/dev/null
echo "$fails failed"; [ "$fails" = 0 ]
