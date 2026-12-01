#!/bin/bash
# Runs inside fmproxy_test.sh's private D-Bus session.  Prints PASS/FAIL per check.
set -u
F=$SB/files
fails=0
check() { if [ "$2" = 0 ]; then echo "PASS $1"; else echo "FAIL $1"; fails=$((fails+1)); fi; }
names() { for w in $(xdotool search --onlyvisible --class "$1" 2>/dev/null); do xdotool getwindowname "$w"; done | sort; }
waitfor() {  # waitfor <class> <title regex> <seconds>
  local end=$((SECONDS + $3))
  while [ $SECONDS -lt $end ]; do names "$1" | grep -qE "$2" && return 0; sleep 0.2; done
  return 1
}
owner() { gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
  --method org.freedesktop.DBus.GetConnectionUnixProcessID "$1" 2>/dev/null | sed -E 's/.*uint32 ([0-9]+).*/\1/'; }
fm1() { gdbus call --session --dest org.freedesktop.FileManager1 --object-path /org/freedesktop/FileManager1 \
  --method org.freedesktop.FileManager1."$1" "$2" "" >/dev/null 2>&1; }
xfm() { gdbus call --session --dest org.xfce.FileManager --object-path /org/xfce/FileManager --method "$@" >/dev/null 2>&1; }

t0=$(date +%s.%N)
fm1 ShowFolders "['file://$F']"; check "ShowFolders call answered (activates fmproxy)" $?
waitfor nfua-explorer '^files' 15; check "ShowFolders opens the folder in Explorer" $?
echo "  first window after $(echo "$(date +%s.%N) - $t0" | bc | cut -c1-4) s (incl. starting fmproxy + Explorer)"
pp=$(owner org.xfce.FileManager); fp=$(owner org.freedesktop.FileManager1)
grep -qa fmproxy.py /proc/"$pp"/cmdline 2>/dev/null; check "org.xfce.FileManager owned by fmproxy" $?
[ "$pp" = "$fp" ]; check "org.freedesktop.FileManager1 owned by the same fmproxy" $?

fm1 ShowItems "['file://$F/sub/b.txt']"; check "ShowItems answered" $?
waitfor nfua-explorer '^sub' 8; check "ShowItems opens the item's folder" $?

xfm org.xfce.FileManager.DisplayFolder "file://$F/sub" "" ""; check "xfce DisplayFolder answered" $?
n=$(names nfua-explorer | grep -c '^sub'); [ "$n" -ge 2 ]; check "xfce DisplayFolder opens another Explorer window ($n 'sub')" $?

xfm org.xfce.FileManager.DisplayFolderAndSelect "file://$F" "a.txt" "" ""; check "xfce DisplayFolderAndSelect answered" $?
n=$(names nfua-explorer | grep -c '^files'); [ "$n" -ge 2 ]; check "DisplayFolderAndSelect opens Explorer ($n 'files')" $?

xfm org.xfce.Trash.DisplayTrash "" ""; check "DisplayTrash answered" $?
waitfor nfua-explorer 'Recycle Bin' 8; check "DisplayTrash opens the Explorer Recycle Bin" $?

fm1 ShowItemProperties "['file://$F/a.txt']"; check "ShowItemProperties answered" $?
waitfor nfua-explorer 'a\.txt Properties' 8; check "ShowItemProperties opens Explorer's Properties" $?
xfm org.xfce.FileManager.DisplayFileProperties "file://$F/sub" "" ""
waitfor nfua-explorer 'sub Properties' 8; check "xfce DisplayFileProperties opens Explorer's Properties" $?

r=$(gdbus call --session --dest org.xfce.FileManager --object-path /org/xfce/FileManager --method org.xfce.Trash.QueryTrash 2>&1)
[ "$r" = "(false,)" ]; check "QueryTrash forwarded to Thunar ($r)" $?
tp=$(owner org.xfce.Thunar); grep -qa thunar_standin.py /proc/"$tp"/cmdline 2>/dev/null; check "Thunar runs under its own name (pid $tp)" $?
[ "$(owner org.xfce.FileManager)" = "$pp" ]; check "fmproxy keeps org.xfce.FileManager after Thunar started" $?

dbus-monitor --session "type='signal',interface='org.xfce.Trash',member='TrashChanged'" > "$OUT/signals.txt" 2>/dev/null & M=$!
sleep 0.5; gio trash "$F/sub/b.txt"; sleep 2.5; kill $M 2>/dev/null
grep -q "sender=$(gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus --method org.freedesktop.DBus.GetNameOwner org.xfce.FileManager | tr -d "(',)")" "$OUT/signals.txt"
check "TrashChanged re-sent by fmproxy (where the desktop listens)" $?
r=$(gdbus call --session --dest org.xfce.FileManager --object-path /org/xfce/FileManager --method org.xfce.Trash.QueryTrash 2>&1)
[ "$r" = "(true,)" ]; check "QueryTrash sees the full Recycle Bin ($r)" $?

xfm org.xfce.FileManager.CopyInto "$F" "['$F/a.txt']" "$F/sub" "" ""; check "CopyInto forwarded to Thunar" $?
for i in $(seq 25); do [ -f "$F/sub/a.txt" ] && break; sleep 0.2; done
[ -f "$F/sub/a.txt" ]; check "Thunar did the desktop copy" $?
[ -z "$(names Thunar)" ]; check "no Thunar window opened" $?
names nfua-explorer > "$OUT/windows.txt"
import -window root "$OUT/screen.png" 2>/dev/null
echo "$fails failed"
[ "$fails" = 0 ]
