#!/bin/bash
# Whole-shell test: the real Windows 10 shell apps running TOGETHER on one private hidden X
# screen, with a private session D-Bus and a throwaway HOME, and checks of the joins between
# them (tests/shell_inner.py has the list).  Screen, bus, clean environment, power and
# kill-by-name stand-ins, the portal / keyring block, the time limit and the sweep of leftovers
# come from the shared harness (win10common `w10_hidden`); this file prepares the sandbox HOME
# and the source tree, and checks the real system afterwards.
#   tests/shell.sh [section…]        sections: see shell_inner.py; none = all
#   KEEP=1 tests/shell.sh            keep the work folder even when everything passes
#   BREAK=mime,theme,events tests/shell.sh  self-check: breaks those joins in the sandbox; the test must FAIL
#   SHELL_TEST_TIMEOUT=900           seconds after which the harness ends everything (exit 124)
#   NFUA_SHELL_LIVE_TREE=1 tests/shell.sh   run every project from its working tree (old name: WIN10SHELL_LIVE_TREE)
# A project with uncommitted changes (its chat is editing) runs from a snapshot of its last
# commit inside the work folder (../snapshot.py); its working tree is never read or touched.
# Never :0, never the real config, files, clipboard, notifications or search index.
# The only thing that reaches the real system: a few `eventviewer-selftest-…` lines and one
# (no crash: since 2026-11-16 no test makes a real core dump).
set -u
HERE=$(dirname "$(realpath "$0")")
# the folder holding every app: snapshot.apps_root() ($WIN10SHELL_ROOT from win10shell, $NFUA_APPS_DIR,
# win10shell's parent folder; inside a commit export found through the export's links)
REALC=$(/usr/bin/python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import snapshot; print(snapshot.ROOT)' "$HERE/..") \
    && [ -d "$REALC" ] || { echo "cannot find the apps folder"; exit 2; }
C=$REALC
REAL_HOME=$HOME
TOKEN=w10sh$$x$RANDOM
mkdir -p "$HOME/.cache"
W=$(mktemp -d "$HOME/.cache/w10sh-XXXX")
[ ${#W} -gt 60 ] && { echo "workdir path too long: $W"; exit 2; }
case "$W" in "$REAL_HOME"/.cache/w10sh-*) ;; *) echo "refusing workdir $W"; exit 2;; esac

H=$W/home
mkdir -p "$H/Desktop/Screenshots" "$H/Documents/shellfolder$TOKEN" "$H/Pictures" "$H/.config" "$H/.cache" \
         "$H/.local/share/applications" "$H/.local/share/dbus-1/services" "$H/.local/bin" \
         "$W/tbcfg" "$W/sb/cfg" "$W/sb/cache" "$W/sb/data" "$W/stub" "$W/logs"
# what the real desktop looked like before (compared at the end)
/usr/bin/python3 "$HERE/desktop_snapshot.py" take "$REAL_HOME/Desktop" "$W/real-desktop.json"

# links to the real programs (several apps find each other in the projects folder and ~/.local/bin by
# fixed path).  The real look (fonts, icons, themes) is NOT linked into this HOME any more: the
# harness makes it readable from outside ($W/look on XDG_DATA_DIRS, fonts through fontconfig).
for b in snip snip-print-watch \
         nfua-taskbar nfua-taskmgr nfua-taskmgr-gpu nfua-notepad nfua-paint nfua-actioncenter nfua-clipboard nfua-search nfua-desktop nfua-commander nfua-tray nfua-startup \
         win10taskbar win10taskmgr win10taskmgr-gpu notepad win10notepad paint win10paint \
         win10actioncenter win10clipboard win10search win10desktop twincmd win10tray autorunstuner; do
    [ -e "$REAL_HOME/.local/bin/$b" ] && ln -sfn "$REAL_HOME/.local/bin/$b" "$H/.local/bin/$b"
done
# the source tree the apps run from: links to the real projects, commit snapshots of the dirty ones
SRC=$W/src
LIVE_TREE=${NFUA_SHELL_LIVE_TREE:-${WIN10SHELL_LIVE_TREE:-}}      # the new name first, the old one still read
/usr/bin/python3 "$HERE/../snapshot.py" tree "$SRC" ${LIVE_TREE:+--live-tree} --bin "$H/.local/bin" \
    || { echo "could not build the source tree"; exit 2; }
C=$SRC
# apps find each other at the same place below HOME as on the real system
case "$REALC" in "$REAL_HOME"/?*) REL=${REALC#"$REAL_HOME"/};; *) REL=$(basename "$REALC");; esac
mkdir -p "$(dirname "$H/$REL")"; ln -sfn "$C" "$H/$REL"
cp -r "$REAL_HOME/.config/fontconfig" "$H/.config/" 2>/dev/null
cp "$REAL_HOME/.config/mimeapps.list" "$H/.config/" 2>/dev/null
# the launchers the live defaults name (mimeapps.list: nfua-* since the apps' wave 1); the old win10* names
# too while a PC still has them (each copied only when it exists)
for f in nfua-explorer nfua-explorer-this-pc nfua-notepad nfua-photoviewer nfua-paint nfua-eventviewer nfua-fontview \
         nfua-commander twincmd net.local.snip \
         win10explorer win10notepad win10photoviewer win10paint win10eventviewer; do
    cp "$REAL_HOME/.local/share/applications/$f.desktop" "$H/.local/share/applications/" 2>/dev/null
done
mkdir -p "$H/.local/share/xfce4/helpers"
cp "$REAL_HOME/.local/share/xfce4/helpers"/*.desktop "$H/.local/share/xfce4/helpers/" 2>/dev/null
cp "$C"/nfua-explorer/dbus/*.service "$H/.local/share/dbus-1/services/" 2>/dev/null
# the Explorer's activation files are templates since its 2026-11-18 clean-up (@APP_DIR@ = its folder,
# filled by its launcher/install.sh); older ones name the real path (repointed below)
sed -i "s|@APP_DIR@|$C/nfua-explorer|g" "$H"/.local/share/dbus-1/services/*.service 2>/dev/null
# launchers, helpers and D-Bus services name the projects by their real path: point them at the source tree
sed -i "s|$REALC/|$C/|g" "$H"/.local/share/applications/*.desktop "$H"/.local/share/xfce4/helpers/*.desktop "$H"/.local/share/dbus-1/services/*.service 2>/dev/null
X="$H/.config/xfce4/xfconf/xfce-perchannel-xml"; mkdir -p "$X"
cp "$REAL_HOME/.config/xfce4/helpers.rc" "$H/.config/xfce4/" 2>/dev/null
cp "$REAL_HOME"/.config/xfce4/xfconf/xfce-perchannel-xml/{xsettings,xfwm4}.xml "$X/" 2>/dev/null
# scale pass (tools/scale-audit): W10SHELL_SCALE=1|1.5|2|2.5 sets what a sign-in at that scale would
# set, in the SANDBOX only: Qt factor, GTK integer factor + Xft/DPI for the fractional rest, cursor size
SCALE=${W10SHELL_SCALE:-2}
INNER=${W10SHELL_INNER:-$HERE/shell_inner.py}
read -r GTKS XDPI CURS SDPI < <(/usr/bin/python3 -c '
import sys; s = float(sys.argv[1]); g = max(1, int(s))
print(g, round(96 * s / g), round(30 * s), round(96 * s))' "$SCALE")
EXTRA=()
if [ "$SCALE" != 2 ] || [ -n "${W10SHELL_INNER:-}" ]; then
    /usr/bin/python3 - "$X/xsettings.xml" "$GTKS" "$XDPI" "$CURS" <<'PY'
import re, sys
p, g, dpi, cur = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
s = open(p).read()
s = re.sub(r'(<property name="WindowScalingFactor" type="int" value=")\d+', r"\g<1>" + g, s)
s = re.sub(r'<property name="DPI" type="[^"]*"( value="[^"]*")?/>', '<property name="DPI" type="int" value="%s"/>' % dpi, s)
s = re.sub(r'(<property name="CursorThemeSize" type="int" value=")\d+', r"\g<1>" + cur, s)
open(p, "w").write(s)
PY
    EXTRA=(--xfsettingsd --env "XCURSOR_SIZE=$CURS" --env "W10SHELL_SCALE=$SCALE" --env "W10SHELL_XFT_DPI=$XDPI"
           --env "W10SHELL_CURSOR=$CURS" --env "W10SHELL_GTK_SCALE=$GTKS" --env "SCALE_SHOTS=${SCALE_SHOTS:-$W/shots}")
fi
cat > "$X/xfce4-keyboard-shortcuts.xml" <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<channel name="xfce4-keyboard-shortcuts" version="1.0">
  <property name="commands" type="empty"><property name="custom" type="empty">
    <property name="override" type="bool" value="true"/></property></property>
  <property name="xfwm4" type="empty"><property name="custom" type="empty">
    <property name="override" type="bool" value="true"/></property></property>
</channel>
XML

# BREAK=mime / BREAK=theme (BREAK=events: below, after watcher.json): break one join on purpose, to see that the test notices (self-check)
case "${BREAK:-}" in
    *mime*)  sed -i 's/^text\/plain=.*/text\/plain=win10photoviewer.desktop/' "$H/.config/mimeapps.list";;
esac
case "${BREAK:-}" in
    *theme*) sed -i -e 's/Windows10-Toss/Default/' -e 's/"NFUA-Alt"/"Default"/' -e 's/"NFUA"/"Default"/' "$X/xfwm4.xml";;
esac

# No real power action, ever: the harness puts stand-ins on PATH (they only write a line to
# $W/power-calls) and sets the dry-run switches of the taskbar's power menu, the restart-to-another-system command, the
# shutdown countdown and the start menu.  The test fails if any of them was reached.

# fixtures: a text file, a picture and a folder that Search must find and the right app must open
echo "whole-shell test note $TOKEN" > "$H/Documents/shellnote$TOKEN.txt"
echo "inside" > "$H/Documents/shellfolder$TOKEN/inside.txt"
# Twin Commander: single-window mode, so that its copy / cut / paste commands have a window to talk to
mkdir -p "$H/.config/twincmd" "$H/Documents/xfer$TOKEN/from-tc" "$H/Documents/xfer$TOKEN/from-explorer"
printf '[General]\nsingle_instance=true\n' > "$H/.config/twincmd/twincmd.conf"
for n in a b c d; do echo "xfer $n $TOKEN" > "$H/Documents/xfer$TOKEN/$n.txt"; done
QT_QPA_PLATFORM=offscreen python3 -c '
import sys
from PyQt6.QtGui import QGuiApplication, QImage, QColor
a = QGuiApplication(sys.argv)
i = QImage(320, 200, QImage.Format.Format_RGB32); i.fill(QColor(30, 120, 200)); i.save(sys.argv[1])
' "$H/Pictures/shellpic$TOKEN.png" 2>/dev/null
# Search: index the sandbox folders only (the built-in list names the real drives)
# the indexer pauses by design while the CPU is busy or a full-screen window is in front; other
# chats' tests keep the machine busy, so both are off here (as in Search's own test sandboxes)
printf '{"locations": ["%s", "%s"], "pause": {"fullscreen": false, "cpu_percent": 0}, "nightly": ""}\n' \
    "$H/Documents" "$H/Pictures" > "$W/sb/cfg/config.json"
# Event Viewer watcher: see self-test lines and this session's crashes, tell the Action Center
cat > "$W/watcher.json" <<'EOF'
{"ignore_selftest": false, "ignore_automation_sessions": false, "notify_critical": true, "show_icon": "critical",
 "context_delay_seconds": 1}
EOF
case "${BREAK:-}" in
    *events*) sed -i 's/^{/{"badge_levels": [], /' "$W/watcher.json";;   # the watcher then records nothing
esac
# Taskbar: Start and the Action Center button act on the sandbox copies
cat > "$W/tbcfg/config.json" <<EOF
{"start": {"command": "/usr/bin/python3 $C/nfua-startmenu/nfua-startmenu.py"},
 "actioncenter": {"command": "$H/.local/bin/nfua-actioncenter"},
 "tray": {"new_icons": "bar"}}
EOF

# the harness of the same source tree the apps run from (the library's snapshot when it is dirty)
LIB="$C/nfua-common"; [ -d "$LIB" ] || LIB="$C/win10common"        # the library folder (old name before the switch)
. "$LIB/nfua_common/testing/hidden.sh" || { echo "no test harness in $LIB"; exit 2; }
echo "workdir $W  token $TOKEN"
E=()                                    # this test's own variables for the apps, one --env each
for kv in \
    C="$C" REALC="$REALC" NFUA_COMMON="$LIB" WIN10COMMON="$LIB" TOKEN="$TOKEN" NFUA_SHELL_INSIDE_TEST=1 WIN10SHELL_INSIDE_TEST=1 \
    SNIP_DIR="$H/Desktop/Screenshots" SNIP_LOG="$W/logs/snip.log" SNIP_BIN="$C/snip/snip.py" \
    NFUA_DESKTOP_FENCE="$W" NFUA_DESKTOP_LOG="$W/logs/desktop.log" NFUA_DESKTOP_CONFIG_DIR="$H/.config/nfua/desktop" \
    WIN10DESKTOP_FENCE="$W" WIN10DESKTOP_LOG="$W/logs/desktop.log" WIN10DESKTOP_CONFIG_DIR="$H/.config/win10desktop" \
    NFUA_EXPLORER_CONFIG="$W/explorer-config.json" NFUA_EXPLORER_SERVER="$W/run/explorer-test.sock" NFUA_EXPLORER_FENCE="$W" \
    WIN10EXPLORER_CONFIG="$W/explorer-config.json" WIN10EXPLORER_SERVER="$W/run/explorer-test.sock" WIN10EXPLORER_FENCE="$W" \
    NFUA_COMMANDER_INSTANCE="$W/run/twincmd.sock" NFUA_COMMANDER_HOOK_ROOT="$W" \
    TWINCMD_INSTANCE="$W/run/twincmd.sock" TWINCMD_HOOK_ROOT="$W" \
    NFUA_TASKBAR_CONFIG_DIR="$W/tbcfg" NFUA_TASKBAR_LOG="$W/logs/taskbar.log" \
    WIN10TASKBAR_CONFIG_DIR="$W/tbcfg" WIN10TASKBAR_LOG="$W/logs/taskbar.log" FAKE_PACTL_DIR="$W" \
    NFUA_AC_STUB="$W/stub" NFUA_AC_DATA="$W/acdata" NFUA_AC_CONFIG="$W/ac.json" NFUA_AC_LOG="$W/logs/ac.log" \
    NFUA_AC_SERVER="$W/run/ac.sock" NFUA_AC_NO_TRAY=1 NFUA_AC_RUN="$C/nfua-actioncenter/run.py" \
    NFUA_CLIPBOARD_SHOT_DIR="$H/Desktop/Screenshots" NFUA_CLIPBOARD_LOG="$W/logs/clipboard.log" \
    WIN10CLIPBOARD_SHOT_DIR="$H/Desktop/Screenshots" WIN10CLIPBOARD_LOG="$W/logs/clipboard.log" \
    NFUA_SEARCH_CONFIG_DIR="$W/sb/cfg" NFUA_SEARCH_CACHE_DIR="$W/sb/cache" NFUA_SEARCH_DATA_DIR="$W/sb/data" \
    NFUA_SEARCH_RUNTIME_DIR="$W/run" NFUA_SEARCH_LOG="$W/logs/search.log" NFUA_SEARCH_FENCE="$W" \
    WIN10SEARCH_CONFIG_DIR="$W/sb/cfg" WIN10SEARCH_CACHE_DIR="$W/sb/cache" WIN10SEARCH_DATA_DIR="$W/sb/data" \
    WIN10SEARCH_RUNTIME_DIR="$W/run" WIN10SEARCH_LOG="$W/logs/search.log" WIN10SEARCH_FENCE="$W" \
    WIN10PHOTOVIEWER_SERVER="$W/run/photoviewer.sock" WIN10PHOTOVIEWER_CONFIG="$W/photoviewer.json" \
    WIN10PHOTOVIEWER_LOG="$W/logs/photoviewer.log" \
    NFUA_PHOTOVIEWER_SERVER="$W/run/photoviewer.sock" NFUA_PHOTOVIEWER_CONFIG="$W/photoviewer.json" \
    NFUA_PHOTOVIEWER_LOG="$W/logs/photoviewer.log" \
    WIN10NOTEPAD_NO_RESTORE=1 NFUA_NOTEPAD_NO_RESTORE=1 \
    NFUA_TASKMGR_INSTANCE="shell$$" NFUA_TASKMGR_TEST=1 NFUA_TASKMGR_NO_SUDO=1 NFUA_TASKMGR_NO_BOOST=1 \
    WIN10TASKMGR_INSTANCE="shell$$" WIN10TASKMGR_TEST=1 WIN10TASKMGR_NO_SUDO=1 WIN10TASKMGR_NO_BOOST=1 \
    WIN10EVENTVIEWER_DATA="$W/evdata" WIN10EVENTVIEWER_WATCHER_CONFIG="$W/watcher.json" \
    WIN10EVENTVIEWER_CONFIG="$W/viewer.json" \
    NFUA_EVENTVIEWER_DATA="$W/evdata" NFUA_EVENTVIEWER_WATCHER_CONFIG="$W/watcher.json" \
    NFUA_EVENTVIEWER_CONFIG="$W/viewer.json" \
    NFUA_STARTMENU_STATE_FILE="$W/run/nfua-startmenu.state"
do E+=(--env "$kv"); done
# --keep: the work folder is read below (results, power calls) and removed here, not by the harness
nfua_hidden --app nfua-shell --work "$W" --dpi "$SDPI" --scale "$SCALE" "${EXTRA[@]}" --keep --timeout "${SHELL_TEST_TIMEOUT:-900}" \
    --path "$C/nfua-taskbar/tests/bin" "${E[@]}" \
    -- python3 "$INNER" "$@" 2>"$W/logs/harness.log"
RC=$?
D=:$(cat "$W/displaynum" 2>/dev/null)
grep "^hidden: " "$W/logs/harness.log" | grep -v "work folder kept"
left=$(sed -n 's/^hidden: \([0-9][0-9]*\) left-over process.*/\1/p' "$W/logs/harness.log" | tail -1)
left=${left:-0}

# ---- the real desktop must be exactly as it was
PASS=$(grep -c "^PASS" "$W/results" 2>/dev/null); FAIL=$(grep -c "^FAIL" "$W/results" 2>/dev/null)
PASS=${PASS:-0}; FAIL=${FAIL:-0}
verdict() { if [ "$1" = 0 ]; then echo "PASS $2"; PASS=$((PASS + 1)); else echo "FAIL $2  ($3)"; FAIL=$((FAIL + 1)); fi; }
echo
echo "-- after the test (real system) --"
desk=$(/usr/bin/python3 "$HERE/desktop_snapshot.py" compare "$REAL_HOME/Desktop" "$W/real-desktop.json" 2>&1); rc=$?
verdict $rc "real ~/Desktop is unchanged ($desk)" "$desk"
! grep -qs "$TOKEN" "$REAL_HOME/.local/share/nfua/actioncenter/history.json" "$REAL_HOME/.local/share/win10actioncenter/history.json"
verdict $? "real Action Center got none of the test notifications" "token $TOKEN found in its history.json"
real_clip=$(gdbus call --session --dest net.local.Clipboard --object-path /Clipboard --method net.local.Clipboard.History 2>/dev/null)
echo "$real_clip" | grep -q "$TOKEN"; [ $? != 0 ]
verdict $? "real clipboard history got none of the test copies" "token $TOKEN found in it"
REAL_EV=$REAL_HOME/.local/share/nfua/eventviewer
[ -d "$REAL_EV" ] || REAL_EV=$REAL_HOME/.local/share/win10eventviewer
# the real watcher's recent list (its state file) must name neither the self-test line nor the crashed dummy
hit=$(/usr/bin/python3 - "$REAL_EV/watcher-state.json" "$TOKEN" "$(cat "$W/crash-pid" 2>/dev/null)" <<'PY'
import json, re, sys
try:
    recent = json.load(open(sys.argv[1])).get("recent", [])
except (OSError, ValueError):
    recent = []
for e in recent:
    if sys.argv[2] in e.get("source", "") or (sys.argv[3] and re.search(r"\bProcess %s\b" % sys.argv[3], e.get("message", ""))):
        print(e.get("source"), e.get("message", "")[:60])
PY
)
[ -z "$hit" ]
verdict $? "real Event Viewer watcher got no test event (self-test line, crashed dummy)" "found: $hit"
# no core dump of this test reached systemd-coredump / the shared journal (since 2026-11-16 no test crashes for real)
dumps=$(journalctl --user -o json --no-pager MESSAGE_ID=fc2e22bc6ee647b6b90729ab34a250b1 --since "@$(stat -c %Y "$W/displaynum" 2>/dev/null || date +%s)" 2>/dev/null \
        | /usr/bin/python3 -c 'import sys, json
for l in sys.stdin:
    d = json.loads(l)
    if sys.argv[1] in (d.get("COREDUMP_CMDLINE") or "") + (d.get("COREDUMP_CWD") or "") + (d.get("COREDUMP_ENVIRON") or ""):
        print(d.get("COREDUMP_PID"), (d.get("COREDUMP_CMDLINE") or "")[:60])' "$W")
[ -z "$dumps" ]
verdict $? "no core dump of this test reached the journal" "found: $dumps"
[ ! -s "$W/power-calls" ] && [ ! -s "$W/power-dryrun.log" ]
verdict $? "no power action (shut down, restart, sign out, sleep) was attempted" "$(cat "$W/power-calls" "$W/power-dryrun.log" 2>/dev/null | head -3 | tr '\n' ' ')"
verdict $left "no test process had to be killed by force" "$left process(es) ignored SIGTERM"
[ "$D" != ":" ] && [ ! -e "/tmp/.X11-unix/X${D#:}" ]
verdict $? "private screen $D is gone" "its socket /tmp/.X11-unix/X${D#:} is still there"
[ ! -e "$W/blocked-ran" ]
verdict $? "no desktop portal and no keyring was started in the sandbox" "$(cat "$W/blocked-ran" 2>/dev/null | tr '\n' ' ')"
[ "$RC" != 124 ]
verdict $? "the test ended inside its time limit" "ended by the harness after ${SHELL_TEST_TIMEOUT:-900} s"

echo
echo "$PASS checks passed, $FAIL failed"
if [ "$FAIL" = 0 ] && [ "$RC" = 0 ] && [ -z "${KEEP:-}" ]; then
    python3 - "$W" "$REAL_HOME" <<'PY'
import shutil, sys, os
w, home = sys.argv[1], sys.argv[2]
assert w.startswith(os.path.join(home, ".cache", "w10sh-")) and not os.path.islink(w)
shutil.rmtree(w)            # links inside (the projects link, fonts…) are removed, never followed
PY
else
    echo "work folder kept: $W  (logs in $W/logs)"
fi
[ "$FAIL" = 0 ] && [ "$RC" = 0 ]
