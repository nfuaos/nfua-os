#!/bin/bash
# Runs inside the private environment made by xfce_session.sh.
set -u
case "$DISPLAY" in :0|:0.0|"") echo "never :0"; exit 2;; esac
unset SSH_AUTH_SOCK SSH_AGENT_PID GPG_AGENT_INFO      # nothing of the real session's agents in here
# The agents running before the rehearsal (the real session's among them: never touched). ssh-agent
# hides its environment (/proc/<pid>/environ cannot be read), so "ours" = the ones that are new.
agents() { { pgrep -u "$(id -u)" -x ssh-agent; pgrep -u "$(id -u)" -x gpg-agent; } | sort -n | tr '\n' ' '; }
AGENTS_BEFORE=" $(agents)"
PASS=0; FAIL=0
ok()  { echo "ok    $*"; PASS=$((PASS + 1)); }
bad() { echo "FAIL  $*"; FAIL=$((FAIL + 1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
waitfor() { local n=$(( $2 * 10 )); while [ $n -gt 0 ]; do eval "$1" && return 0; sleep 0.1; n=$((n - 1)); done; return 1; }
desktop_up() { pgrep -u "$(id -u)" -x xfdesktop | while read p; do grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && echo $p; done | grep -q .; }
panel_up() { pgrep -u "$(id -u)" -x xfce4-panel | while read p; do grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && echo $p; done | grep -q .; }
# --status answers (exit 0) also when no taskbar runs: look at what it says
bar_up() { /usr/bin/python3 "$ROOT/taskbar.py" --status 2>/dev/null | grep -q '"running": true'; }
status() { /usr/bin/python3 "$ROOT/taskbar.py" --status 2>/dev/null; }
# The copied real panel config names plug-ins that are no longer installed (genmon): the old panel
# then shows "Plugin loading failure" boxes, and while one is open it does not act on --quit.
close_plugin_dialogs() {
    local n ws w
    for n in 1 2 3 4 5 6 7 8 9 10; do
        ws=$(/usr/bin/xdotool search --name "^Plugin loading failure$" 2>/dev/null)
        [ -z "$ws" ] && return 0
        for w in $ws; do /usr/bin/xdotool windowclose "$w" 2>/dev/null; done
        sleep 0.5
    done
}
session() {   # one login: runs "$@" inside a fresh D-Bus session with xfce4-session
    dbus-run-session -- bash -c '
        xfce4-session > "$T/session.log" 2>&1 &
        SP=$!
        '"$(declare -f ok bad check waitfor panel_up desktop_up bar_up status close_plugin_dialogs login1 login2 login3)"'
        PASS=0; FAIL=0
        "$@"
        echo "$PASS $FAIL" > "$T/counts"
        python3 "$ROOT/taskbar.py" --quit >/dev/null 2>&1
        close_plugin_dialogs
        panel_up && timeout 5 xfce4-panel --quit >/dev/null 2>&1
        sleep 1          # let the private xfconfd write its settings before it is stopped
        for p in $(pgrep -u "$(id -u)" -x xfconfd); do
            grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill -TERM $p 2>/dev/null
        done
        sleep 0.5
        kill $SP 2>/dev/null
        for _ in $(seq 30); do kill -0 $SP 2>/dev/null || break; sleep 0.1; done
        kill -9 $SP 2>/dev/null
        for n in xfce4-session xfwm4 xfdesktop xfsettingsd Thunar xfce4-panel xfconfd xiccd nfua-taskbar win10taskbar; do
            for p in $(pgrep -u "$(id -u)" -x $n); do
                grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill -9 $p 2>/dev/null
            done
        done
    ' _ "$@" 2>>"$T/dbus.log"
    read p f < "$T/counts"; PASS=$((PASS + p)); FAIL=$((FAIL + f))
}

login1() {
    check "Xfce session comes up with the old panel" "waitfor panel_up 20"
    sleep 3
    python3 "$ROOT/tests/fakesni.py" alpha qbittorrent &
    python3 "$ROOT/tests/fakewin.py" Google-chrome "A window" &
    sleep 2
    close_plugin_dialogs
    # an install of before the rename (rebrand 2a): its autostart entry and mixer launcher must go
    mkdir -p "$HOME/.config/autostart" "$HOME/.local/share/applications"
    printf '[Desktop Entry]\nType=Application\nName=Win10 Taskbar\nExec=%s/.local/bin/win10taskbar\n' "$HOME" > "$HOME/.config/autostart/win10taskbar.desktop"
    printf '[Desktop Entry]\nType=Application\nName=Volume Mixer\nExec=%s/.local/bin/win10taskbar --mixer\nNoDisplay=true\n' "$HOME" > "$HOME/.local/share/applications/win10taskbar-mixer.desktop"
    python3 "$ROOT/install.py" --now > "$OUT/install-now.txt" 2>&1
    check "install.py --now ends without error" "[ $? -eq 0 ]"
    check "taskbar is up" "waitfor bar_up 10"
    # the start goes through nfua_common.restart (recorded in test mode): an own scope, and
    # nothing of a Claude session in its environment (CLAUDE_TEST_MARK is set for this rehearsal)
    check "the taskbar was started as its own scope with a filtered environment" "python3 -c '
import sys; sys.path.insert(0, \"$ROOT\"); import wire
from nfua_common import automation, restart
c = [x for x in restart.test_calls() if x[\"op\"] == \"start\" and x[\"unit\"].startswith(\"nfua-taskbar\")]
sys.exit(0 if c and c[-1][\"scope\"] and not c[-1][\"fixed\"] and c[-1][\"argv\"][0].endswith(\"/.local/bin/nfua-taskbar\")
         and \"DISPLAY\" in c[-1][\"env\"] and not automation.in_environ(c[-1][\"env\"]) else 1)'"
    sleep 4
    check "xfce4-panel is gone and stays gone" "! panel_up"
    check "launcher link nfua-taskbar exists; the old name win10taskbar is not made" "[ -L $HOME/.local/bin/nfua-taskbar ] && [ ! -e $HOME/.local/bin/win10taskbar ]"
    check "the launcher shows as nfua-taskbar in the process list" "pgrep -x nfua-taskbar >/dev/null"
    check "the old autostart entry and mixer launcher are gone, kept in install-state.json" "[ ! -e $HOME/.config/autostart/win10taskbar.desktop ] && [ ! -e $HOME/.local/share/applications/win10taskbar-mixer.desktop ] && grep -q old_files $HOME/.config/nfua/taskbar/install-state.json"
    NEWC="$HOME/.config/nfua/taskbar"; OLDC="$HOME/.config/win10taskbar"
    check "the settings folder from before the rename is copied to ~/.config/nfua/taskbar: the old one kept byte for byte, every setting of it in the new config.json (the running bar may have saved more since)" "cmp -s $T/config-before.json \$(ls -d \$OLDC.migrated-*)/config.json && [ -e \$NEWC/.migrated-from ] && python3 -c 'import json, sys; o = json.load(open(sys.argv[1])); n = json.load(open(sys.argv[2])); sys.exit(0 if all(n.get(k) == v or (isinstance(v, dict) and isinstance(n.get(k), dict) and all(n[k].get(a) == b for a, b in v.items())) for k, v in o.items()) else 1)' $T/config-before.json \$NEWC/config.json"
    check "the old folder is renamed <old>.migrated-<date> (one), no link is made under its old name" "[ \$(ls -d \$OLDC.migrated-* | wc -l) -eq 1 ] && [ ! -e \$OLDC ]"
    check "install.py --status: the old names are gone, as they should be" "python3 $ROOT/install.py --status | grep -q 'old name.*gone' && python3 $ROOT/install.py --status | grep -q 'old folder.*gone'"
    M="$HOME/.local/share/applications/nfua-taskbar-mixer.desktop"
    check "the hidden Volume Mixer launcher for Search is installed" "grep -q '^Exec=.*/nfua-taskbar --mixer' $M && grep -q '^Icon=nfua-taskbar-mixer' $M && grep -q '^NoDisplay=true' $M && grep -q '^X-NFUA-Search=true' $M && grep -q '^Keywords=sndvol;mmsys.cpl;volume;mixer;sound;' $M && desktop-file-validate $M"
    check "autostart entry nfua-taskbar.desktop, Xfce-only, plain name" "grep -q OnlyShowIn=XFCE $HOME/.config/autostart/nfua-taskbar.desktop && grep -q '^Name=Taskbar$' $HOME/.config/autostart/nfua-taskbar.desktop"
    python3 "$ROOT/install.py" --undo-rename > "$OUT/undo-rename.txt" 2>&1
    check "install.py --undo-rename: the old names back (the user's own entries as they were), the new ones gone" "grep -q 'Name=Win10 Taskbar' $HOME/.config/autostart/win10taskbar.desktop && [ -e $HOME/.local/share/applications/win10taskbar-mixer.desktop ] && [ ! -e $HOME/.config/autostart/nfua-taskbar.desktop ] && [ ! -e $HOME/.local/bin/nfua-taskbar ] && [ -L $HOME/.local/bin/win10taskbar ]"
    check "install.py --undo-rename: the old settings folder is back where it was (a folder, today's config.json in it), no .migrated-* left" "[ -d \$OLDC ] && [ ! -L \$OLDC ] && cmp -s \$OLDC/config.json \$NEWC/config.json && ! ls -d \$OLDC.migrated-* >/dev/null 2>&1"
    python3 "$ROOT/install.py" > "$OUT/install-again.txt" 2>&1
    check "install.py again: the new names once more" "[ -e $HOME/.config/autostart/nfua-taskbar.desktop ] && [ ! -e $HOME/.config/autostart/win10taskbar.desktop ] && [ -L $HOME/.local/bin/nfua-taskbar ]"
    check "install.py again over that: the folder copied once only, the old one renamed again, no link; the old command link --undo-rename made is left alone" "[ ! -e \$OLDC ] && [ \$(ls -d \$OLDC.migrated-* | wc -l) -eq 1 ] && cmp -s \$NEWC/config.json \$(ls -d \$OLDC.migrated-*)/config.json && [ -L $HOME/.local/bin/win10taskbar ]"
    check "another program's autostart entry (the old volume pop-up) is left as it was" "! grep -q Hidden=true $HOME/.config/autostart/volume-osd.desktop"
    check "session start list no longer has xfce4-panel" "! python3 $ROOT/install.py --status | grep 'login list' | grep -q xfce4-panel"
    check "the tray app moved over to the taskbar" "waitfor 'status | grep -q alpha' 8"
    timeout 5 xfce4-panel --plugin-event=genmon-25:refresh:bool:true
    check "old 'xfce4-panel --plugin-event' commands return at once instead of hanging" "[ $? -eq 0 ]"
    check "and do not start a panel" "! panel_up"
    check "the open window has a button" "status | grep -q 'app:google-chrome'"
    check "work area ends above the taskbar (default size normal: 80 px)" "xprop -root _NET_WORKAREA | grep -q '0, 0, 3840, 2080'"
    python3 "$ROOT/tests/shot.py" "$OUT/after-switch.png" 0 2080 3840 80
    kill %1 %2 2>/dev/null
}
login2() {
    local t0=$(date +%s.%N)
    check "after a new login the taskbar starts by itself" "waitfor bar_up 25"
    echo "session start -> taskbar answering: $(echo "$(date +%s.%N) - $t0" | bc) s" | tee "$OUT/login-time.txt"
    sleep 2
    check "and xfce4-panel does not" "! panel_up"
    check "the desktop (xfdesktop) still starts" "waitfor 'desktop_up' 10"
    python3 "$ROOT/tests/shot.py" "$OUT/after-login.png" 0 2080 3840 80
    # crash fallback: a taskbar that dies at once -> the launcher starts xfce4-panel
    python3 "$ROOT/taskbar.py" --quit; sleep 1
    NFUA_TASKBAR_PYTHON=/bin/false NFUA_TASKBAR_LOG="$T/crash.log" setsid "$HOME/.local/bin/nfua-taskbar" >/dev/null 2>&1 &
    check "after 3 crashes in a row the launcher starts xfce4-panel instead" "waitfor panel_up 15"
    check "the crashes are written down" "grep -q 'giving up' $T/crash.log"
    timeout 5 xfce4-panel --quit; sleep 1
    setsid "$HOME/.local/bin/nfua-taskbar" >/dev/null 2>&1 &
    waitfor bar_up 10
    python3 "$ROOT/install.py" --undo > "$OUT/undo.txt" 2>&1
    check "install.py --undo brings xfce4-panel back" "waitfor panel_up 10"
    check "and stops the taskbar" "! bar_up"
    check "undo leaves it as it was too" "! grep -q Hidden=true $HOME/.config/autostart/volume-osd.desktop"
    check "launcher links (both names), autostart and the mixer launcher are removed" "[ ! -e $HOME/.local/bin/nfua-taskbar ] && [ ! -e $HOME/.local/bin/win10taskbar ] && [ ! -e $HOME/.config/autostart/nfua-taskbar.desktop ] && [ ! -e $HOME/.config/autostart/win10taskbar.desktop ] && [ ! -e $HOME/.local/share/applications/nfua-taskbar-mixer.desktop ]"
    check "install.py --undo: the old settings folder is a folder again with the settings in it" "[ -d $HOME/.config/win10taskbar ] && [ ! -L $HOME/.config/win10taskbar ] && [ -s $HOME/.config/win10taskbar/config.json ]"
    check "session start list has xfce4-panel again" "python3 $ROOT/install.py --status | grep 'login list' | grep -q xfce4-panel"
}
login3() {
    check "next login after undo: the old panel starts" "waitfor panel_up 20"
    sleep 2
    check "and no taskbar" "! bar_up"
}
session login1
session login2
session login3
sleep 1
LEFT=""; for p in $(agents); do case "$AGENTS_BEFORE" in *" $p "*) ;; *) LEFT="$LEFT$p ";; esac; done
check "no ssh-agent or gpg-agent started by the three logins is left (${LEFT:-none})" "[ -z \"\$LEFT\" ]"
for p in $LEFT; do kill -TERM "$p" 2>/dev/null; done     # by pid, only the new ones
echo; echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
