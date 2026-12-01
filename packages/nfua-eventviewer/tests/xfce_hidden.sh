#!/bin/bash
# The Event Viewer + tray watcher inside a real Xfce session on a private hidden screen.
#   tests/xfce_hidden.sh [outdir]
# Inside the shared harness (nfua_hidden: private Xvfb, private D-Bus + runtime folder,
# throwaway HOME, time limit with clean-up); xfce4-session with xfwm4, and the shell's
# taskbar as the tray host like the real desktop since 2026-11-13 (it replaced
# xfce4-panel); Xft.dpi 96 + QT_SCREEN_SCALE_FACTORS=2 like the real Xfce login.
# Checks: badge icon registers with Xfce's tray on a Critical event, clicking it (SNI Activate)
# opens the viewer filtered, both apps survive, and a logout with "save session" records neither
# of them for relaunch (a plain Qt app is the control that does get recorded).
# Uses a synthetic JSONL journal stream via fake_evtread.py (never writes to the real journal).
set -u
cd "$(dirname "$(realpath "$0")")/.." || exit 2
NFUA_COMMON=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import libpath; print(libpath.LIB)' "$PWD") && export NFUA_COMMON   # the shared library (libpath.py: the ONE lookup)
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
if [ -z "${W:-}" ]; then            # outside: run this same script inside the harness
    OUT=${1:-$(mktemp -d "${TMPDIR:-/tmp}/evtv-xfce-XXXXXX")}
    mkdir -p "$OUT"
    nfua_hidden --app nfua-eventviewer --no-wm --scale 0 --dpi 192 --timeout 300 --env OUT="$OUT" \
        -- bash "$PWD/tests/xfce_hidden.sh"
    exit $?
fi
ROOT=$PWD
T=$W/t
D=$DISPLAY
mkdir -p "$T"
TASKBAR_DIR=$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import libpath; from nfua_common import apps; print(apps.folder("nfua-taskbar") or "")' "$ROOT")
TASKBAR=$TASKBAR_DIR/taskbar.py
echo "private display $D, home $T/home, output $OUT"
echo "Xft.dpi: 96" | xrdb -merge

mkdir -p "$T/home/.config/xfce4/xfconf/xfce-perchannel-xml" "$T/xdg" "$T/data"
cp -r /etc/xdg/xfce4 "$T/xdg/"                     # Xfce defaults, but no system autostart entries
cp /etc/xdg/xfce4/panel/default.xml "$T/home/.config/xfce4/xfconf/xfce-perchannel-xml/xfce4-panel.xml"
cat > "$T/home/.config/xfce4/xfconf/xfce-perchannel-xml/xfce4-session.xml" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<channel name="xfce4-session" version="1.0">
  <property name="general" type="empty">
    <property name="SaveOnExit" type="bool" value="true"/>
    <property name="PromptOnLogout" type="bool" value="false"/>
  </property>
  <property name="startup" type="empty">
    <!-- no ssh-agent / gpg-agent per test login: ssh-agent detaches and outlived every run (2026-11-16) -->
    <property name="ssh-agent" type="empty"><property name="enabled" type="bool" value="false"/></property>
    <property name="gpg-agent" type="empty"><property name="enabled" type="bool" value="false"/></property>
  </property>
</channel>
EOF
# like the real Xfce panel here: new tray icons hidden, the old watcher ID in the hidden list
python3 - "$T/home/.config/xfce4/xfconf/xfce-perchannel-xml/xfce4-panel.xml" <<'PYEOF'
import sys, xml.etree.ElementTree as ET
t = ET.parse(sys.argv[1]); r = t.getroot()
for p in r.find("property[@name='plugins']"):
    if p.get("value") == "systray":
        for name, vals in (("hide-new-items", None), ("hidden-items", ["watcher.py", "steam"]),
                           ("known-items", ["watcher.py", "steam"])):
            old = p.find(f"property[@name='{name}']")
            if old is not None:
                p.remove(old)
            if vals is None:
                ET.SubElement(p, "property", name=name, type="bool", value="true")
            else:
                e = ET.SubElement(p, "property", name=name, type="array")
                for v in vals:
                    ET.SubElement(e, "value", type="string", value=v)
t.write(sys.argv[1])
PYEOF
cat > "$T/watcher.json" <<'EOF'
{"ignore_selftest": false, "ignore_automation_sessions": false, "notify_critical": false, "show_icon": "critical",
 "context_delay_seconds": 1}
EOF
cat > "$T/control.py" <<'EOF'
from PyQt6.QtWidgets import QApplication, QLabel
app = QApplication(["xfce-sm-control-app"])
w = QLabel("control"); w.show()
app.exec()
EOF

export T ROOT OUT D TASKBAR TASKBAR_DIR
bash -c '
set -u
export HOME=$T/home XDG_CONFIG_HOME=$T/home/.config XDG_CACHE_HOME=$T/home/.cache XDG_DATA_HOME=$T/home/.local/share
export XDG_CONFIG_DIRS=$T/xdg XDG_CURRENT_DESKTOP=XFCE DISPLAY=$D QT_SCREEN_SCALE_FACTORS=2
unset QT_SCALE_FACTOR QT_QPA_PLATFORM SESSION_MANAGER SSH_AUTH_SOCK SSH_AGENT_PID
export NFUA_EVENTVIEWER_DATA=$T/data NFUA_EVENTVIEWER_WATCHER_CONFIG=$T/watcher.json
export NFUA_EVENTVIEWER_CONFIG=$T/viewer.json EVENTVIEWER_WATCHER_LOG=1 PYTHONDEVMODE=1
export EVENTVIEWER_EVTREAD=$ROOT/tests/fake_evtread.py EVENTVIEWER_FAKE_JOURNAL=$T/journal.jsonl
: > "$EVENTVIEWER_FAKE_JOURNAL"
ok()  { echo "ok   $*"; echo ok >> $T/results; }
bad() { echo "FAIL $*"; echo bad >> $T/results; }
# settings of the taskbar: its new folder, and the folder named like its own folder while it is not renamed yet
for d in "$T/home/.config/nfua/taskbar" "$T/home/.config/$(basename "$TASKBAR_DIR")"; do
    mkdir -p "$d"; echo "{\"tray\": {\"shown\": [\"nfua-eventviewer-watcher\"]}}" > "$d/config.json"
done
# xfconfd is started by D-Bus activation with the environment of the bus daemon: without this it reads the
# harness home, not $T/home, and none of the channel files above apply (the agents were started anyway)
dbus-update-activation-environment HOME XDG_CONFIG_HOME XDG_CACHE_HOME XDG_DATA_HOME XDG_CONFIG_DIRS DISPLAY
xfce4-session > $T/session.log 2>&1 &
SPID=$!
sleep 2
python3 $TASKBAR > $T/taskbar.log 2>&1 &
owner() {   # comm of the process that really owns a bus name (busctl list also shows activatable ones)
    pid=$(busctl --user call org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus \
          GetConnectionUnixProcessID s "$1" 2>/dev/null | awk "{print \$2}")
    [ -n "$pid" ] && tr "\0" " " < /proc/$pid/cmdline | cut -c1-60
}
for _ in $(seq 150); do [ -n "$(owner org.kde.StatusNotifierWatcher)" ] && break; sleep 0.2; done
SNW=$(owner org.kde.StatusNotifierWatcher)
[ -n "$SNW" ] && ok "Xfce session up; tray protocol served by: $SNW" || bad "nobody owns org.kde.StatusNotifierWatcher"
sleep 2
SM=""                                   # from a child of OUR xfce4-session (other sessions run Xfce tests too)
for _ in $(seq 50); do                  # its children appear a moment after the tray host is up
    for c in $(pgrep -P $SPID); do
        SM=$(tr "\0" "\n" < /proc/$c/environ 2>/dev/null | sed -n "s/^SESSION_MANAGER=//p")
        [ -n "$SM" ] && { tr "\0" "\n" < /proc/$c/environ | sed -n "s/^SSH_AGENT_PID=//p" > $T/agentpid; break; }
    done
    [ -n "$SM" ] && break; sleep 0.2
done
[ -n "$SM" ] && ok "session manager address found" || bad "no SESSION_MANAGER from xfce4-session"
export SESSION_MANAGER=$SM
python3 -X faulthandler $ROOT/watcher.py > $T/watcher.log 2>&1 &
WPID=$!
python3 -X faulthandler $ROOT/eventviewer.py system > $T/viewer.log 2>&1 &
VPID=$!
python3 $T/control.py > /dev/null 2>&1 &
CPID=$!
for _ in $(seq 100); do grep -q "caught up" $T/watcher.log && break; sleep 0.1; done

items() { busctl --user get-property org.kde.StatusNotifierWatcher /StatusNotifierWatcher \
              org.kde.StatusNotifierWatcher RegisteredStatusNotifierItems 2>/dev/null; }
mine() {   # the watcher'"'"'s item, as "service path"
    for it in $(items | grep -o "\"[^\"]*\"" | tr -d "\""); do
        svc=${it%%/*}; path=/${it#*/}; [ "$path" = "/$it" ] && path=/StatusNotifierItem
        pid=$(busctl --user call org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus \
              GetConnectionUnixProcessID s "$svc" 2>/dev/null | awk "{print \$2}")
        [ "$pid" = "$WPID" ] && { echo "$svc $path"; return; }
    done
}
# The watcher reads the REAL journal: other errors may land during a busy run (official run
# 20261120-032805 counted "2 new errors").  So every count check below is relative: our own event must
# be in the watcher'"'"'s recent list, and any extra count must be other (real) sources.
STATE=$T/data/watcher-state.json
others() {   # $1 = rt (usec) or 0: number of recent entries newer than $1 that are not this test'"'"'s event
    sleep 2.5                                  # the watcher saves its state 2 s after a change
    python3 -c "
import json,sys
r=json.load(open(sys.argv[1])).get(\"recent\",[])
print(sum(1 for e in r if e[\"rt\"]>int(sys.argv[2]) and e[\"source\"]!=sys.argv[3]))" "$STATE" "$1" "${TAG:-none}" 2>/dev/null || echo 0
}
ours() {     # our Critical event is in the recent list
    python3 -c "
import json,sys
r=json.load(open(sys.argv[1])).get(\"recent\",[])
sys.exit(0 if any(e[\"source\"]==sys.argv[2] and e[\"level\"] in (1,\"Critical\") for e in r) else 1)" "$STATE" "$TAG" 2>/dev/null
}
if [ -z "$(mine)" ]; then ok "quiet: no tray icon while nothing is unseen"
else X=$(others 0)
    [ "$X" -gt 0 ] && ok "quiet: tray icon shown only for $X real journal error(s) that landed during the run" \
                   || bad "tray icon shown while all is quiet"
fi
TAG=eventviewer-selftest-xfce$RANDOM
python3 -c '\''
import json, os, sys, time
with open(os.environ["EVENTVIEWER_FAKE_JOURNAL"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"rt": int(time.time() * 1_000_000), "prio": 2, "source": sys.argv[1],
                        "message": "xfce tray test critical event (please ignore)"}) + "\n")
'\'' "$TAG"
for _ in $(seq 60); do [ -n "$(mine)" ] && break; sleep 0.2; done
IT=$(mine)
[ -n "$IT" ] && ok "Critical event: badge icon registered with the Xfce tray ($IT)" || bad "no tray item after a Critical event"
sleep 1.5
python3 $NFUA_COMMON/nfua_common/testing/hidden.py --shot $OUT/xfce-panel.png > /dev/null 2>&1
TS=$(python3 $TASKBAR --status 2>/dev/null)
echo "$TS" | python3 -c "
import json,sys; t=json.load(sys.stdin).get(\"tray\",{})
sys.exit(0 if \"nfua-eventviewer-watcher\" in t.get(\"shown\",[]) else 1)" \
    && ok "taskbar tray: alert icon shown next to the clock, not behind ^" \
    || bad "taskbar tray status: $(echo "$TS" | head -c 300)"
ID=$(busctl --user get-property ${IT% *} ${IT#* } org.kde.StatusNotifierItem Id 2>/dev/null)
echo "$ID" | grep -q "nfua-eventviewer-watcher" && ok "tray item ID is nfua-eventviewer-watcher" || bad "tray item ID: $ID"
TIP=$(busctl --user get-property ${IT% *} ${IT#* } org.kde.StatusNotifierItem ToolTip 2>/dev/null | head -c 300)
N=$(echo "$TIP" | grep -o "[0-9][0-9,]* new error" | head -1 | tr -dc 0-9); N=${N:-0}
C=$(echo "$TIP" | grep -o "([0-9][0-9,]* critical)" | head -1 | tr -dc 0-9); C=${C:-0}
X=$(others 0)
if [ "$N" = 1 ] && [ "$C" = 1 ]; then ok "tooltip says 1 new error (1 critical)"
elif [ "$N" -ge 1 ] && [ "$C" -ge 1 ] && [ "$N" -le $((1 + X)) ] && ours; then
    ok "tooltip counts our critical event: $N new error(s), $C critical ($X real journal error(s) landed during the run)"
else bad "tooltip: $TIP (other recent errors: $X)"; fi
ours && ok "our Critical event is in the watcher'"'"'s recent list" || bad "our event $TAG not in the recent list"
BEFORE=$(pgrep -fc "eventviewer.py admin --levels")
CLICK=$(date +%s%6N)
busctl --user call ${IT% *} ${IT#* } org.kde.StatusNotifierItem Activate ii 100 100 2>/dev/null
for _ in $(seq 50); do [ "$(pgrep -fc "eventviewer.py admin --levels")" -gt "$BEFORE" ] && break; sleep 0.1; done
[ "$(pgrep -fc "eventviewer.py admin --levels")" -gt "$BEFORE" ] && ok "click on the tray icon opens the viewer on the new errors" \
    || bad "click did not open the viewer"
for _ in $(seq 50); do [ -z "$(mine)" ] && break; sleep 0.1; done
if [ -z "$(mine)" ]; then ok "icon hides again once seen"
else X=$(others $CLICK)                # a real error after the click shows it again, rightly
    [ "$X" -gt 0 ] && ok "icon seen; shown again for $X real journal error(s) after the click" \
                   || bad "icon still shown after the click"
fi
sleep 2
python3 $NFUA_COMMON/nfua_common/testing/hidden.py --shot $OUT/xfce-viewer.png > /dev/null 2>&1
kill -0 $WPID 2>/dev/null && kill -0 $VPID 2>/dev/null && ok "watcher and viewer running under Xfce" || bad "an app died"

# save the session the way logout with "Save session" does (xfce4-session Checkpoint)
busctl --user call org.xfce.SessionManager /org/xfce/SessionManager org.xfce.Session.Manager Checkpoint s "" > /dev/null 2>&1
for _ in $(seq 50); do ls $T/home/.cache/sessions/xfce4-session-* > /dev/null 2>&1 && break; sleep 0.2; done
sleep 1
SESS=$(ls $T/home/.cache/sessions/xfce4-session-* 2>/dev/null | head -1)
cp "$SESS" $OUT/ 2>/dev/null
if [ -z "$SESS" ]; then bad "no saved session file"; else
    grep -q "xfce-sm-control-app" $SESS && ok "control: a plain Qt app IS saved for relaunch" || bad "control app not saved (test proves nothing)"
    grep -q "eventviewer.py" $SESS && bad "viewer saved for relaunch" || ok "viewer not saved for relaunch"
    grep -q "watcher.py" $SESS && bad "watcher saved for relaunch" || ok "watcher not saved for relaunch"
fi
/usr/bin/xfce4-session-logout --logout   # the real one: PATH has power stand-ins first > /dev/null 2>&1
for _ in $(seq 100); do kill -0 $SPID 2>/dev/null || break; sleep 0.2; done
for _ in $(seq 30); do kill -0 $WPID 2>/dev/null || kill -0 $VPID 2>/dev/null || break; sleep 0.1; done
kill -0 $WPID 2>/dev/null || kill -0 $VPID 2>/dev/null && bad "an app outlived the Xfce logout" || ok "both apps quit with the Xfce logout"
kill $WPID $VPID $CPID 2>/dev/null; sleep 0.5
grep -E "Traceback|Fatal Python|Segmentation" $T/watcher.log $T/viewer.log > /dev/null \
    && bad "tracebacks: $(grep -h -A3 Traceback $T/watcher.log $T/viewer.log | head -8)" \
    || ok "no tracebacks or fatal errors in either app"
'
# proof: no ssh-agent started by THIS test's login is left.  xfce4-session hands the agent it starts
# to its children as SSH_AGENT_PID (read above from our own session's child, so other tests running
# at the same time do not count); the real session's agent is never looked at.  Stopped by pid only.
AP=$(cat "$T/agentpid" 2>/dev/null)
if [ -z "$AP" ]; then echo "ok   no ssh-agent started by this test's Xfce login"; echo ok >> "$T/results"
elif ! kill -0 "$AP" 2>/dev/null; then echo "ok   this test's ssh-agent ($AP) is gone"; echo ok >> "$T/results"
else echo "FAIL ssh-agent $AP left by this test's login (stopped)"; echo bad >> "$T/results"; kill "$AP" 2>/dev/null; fi
PASS=$(grep -c ok "$T/results" 2>/dev/null); FAIL=$(grep -c bad "$T/results" 2>/dev/null)
echo
echo "$PASS/$((PASS + FAIL)) checks passed (screenshots in $OUT)"
[ "$FAIL" = 0 ]
