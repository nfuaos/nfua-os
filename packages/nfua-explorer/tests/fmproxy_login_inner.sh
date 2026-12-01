#!/bin/bash
# Login race (inside fmproxy_test.sh's private bus): XFCE starts `Thunar --daemon` first.
# Thunar itself is uninstalled (2026-11-16): tests/thunar_standin.py claims the same names, queues
# like it, shows a window of class "Thunar" and quits on Terminate, so the logic stays covered.
set -u
fails=0
check() { if [ "$2" = 0 ]; then echo "PASS $1"; else echo "FAIL $1"; fails=$((fails+1)); fi; }
owner() { gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
  --method org.freedesktop.DBus.GetConnectionUnixProcessID "$1" 2>/dev/null | sed -E 's/.*uint32 ([0-9]+).*/\1/'; }
is() { grep -qa "$2" /proc/"$(owner "$1")"/cmdline 2>/dev/null; }
if [ "${1:-window}" = window ]; then
# 1: a Thunar window is open -> fmproxy must leave Thunar alone
python3 "$HERE/tests/thunar_standin.py" "$SB/files" >/dev/null 2>&1 & sleep 2.5
is org.xfce.FileManager thunar_standin.py; check "Thunar (with a window) holds org.xfce.FileManager first" $?
python3 "$HERE/fmproxy.py" & P=$!; sleep 7
is org.xfce.FileManager thunar_standin.py; check "fmproxy leaves Thunar alone while its window is open" $?
[ -n "$(xdotool search --onlyvisible --class Thunar 2>/dev/null)" ]; check "the Thunar window is still open" $?
for w in $(xdotool search --class Thunar 2>/dev/null); do xdotool windowclose "$w" 2>/dev/null; done
sleep 5.5
is org.xfce.FileManager fmproxy.py; check "after the window closes, fmproxy gets the names (within 5 s)" $?
is org.freedesktop.FileManager1 fmproxy.py; check "... both names" $?
kill $P
else
# 2: idle daemon first, like a real XFCE login
python3 "$HERE/tests/thunar_standin.py" --daemon >/dev/null 2>&1 & sleep 2
is org.xfce.FileManager thunar_standin.py; check "idle Thunar daemon holds the names first" $?
t=$(date +%s.%N); python3 "$HERE/fmproxy.py" & P=$!
for i in $(seq 50); do is org.xfce.FileManager fmproxy.py && break; sleep 0.1; done
is org.xfce.FileManager fmproxy.py; check "fmproxy takes them from the idle daemon ($(echo "$(date +%s.%N) - $t" | bc | cut -c1-4) s)" $?
python3 "$HERE/tests/thunar_standin.py" --daemon >/dev/null 2>&1 & sleep 2       # the session manager restarts it
is org.xfce.Thunar thunar_standin.py; check "restarted Thunar keeps org.xfce.Thunar" $?
is org.xfce.FileManager fmproxy.py; check "fmproxy keeps org.xfce.FileManager after the restart" $?
r=$(gdbus call --session --dest org.xfce.FileManager --object-path /org/xfce/FileManager --method org.xfce.Trash.QueryTrash 2>&1)
case "$r" in "(true,)"|"(false,)") true;; *) false;; esac; check "forwarding still works ($r)" $?
kill $P
fi
for p in $(pgrep -f "tests/thunar_standin.py"); do tr '\0' '\n' </proc/$p/environ 2>/dev/null | grep -q "^DISPLAY=$DISPLAY$" && kill $p; done
echo "$fails failed"; [ "$fails" = 0 ]
