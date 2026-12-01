#!/bin/bash
# Runs inside the private environment made by xfce_session.sh.
set -u
case "$DISPLAY" in :0|:0.0|"") echo "never :0"; exit 2;; esac
unset SSH_AUTH_SOCK SSH_AGENT_PID GPG_AGENT_INFO      # nothing of the real session's agent in here
OLD_APP=$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import wire; wire.setup(); print(wire.OLD_APP or "")' "$ROOT")
export OLD_APP
agents() { { pgrep -u "$(id -u)" -x ssh-agent; pgrep -u "$(id -u)" -x gpg-agent; } | sort -n; }
AGENTS_BEFORE=" $(agents | tr '\n' ' ')"
PASS=0; FAIL=0
ok()  { echo "ok    $*"; PASS=$((PASS + 1)); }
bad() { echo "FAIL  $*"; FAIL=$((FAIL + 1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
waitfor() { local n=$(( $2 * 10 )); while [ $n -gt 0 ]; do eval "$1" && return 0; sleep 0.1; n=$((n - 1)); done; return 1; }
old_up() { pgrep -u "$(id -u)" -x xfdesktop | while read p; do grep -qz "^DISPLAY=$DISPLAY" /proc/$p/environ 2>/dev/null && echo $p; done | grep -q .; }
new_up() { /usr/bin/python3 "$ROOT/desktop.py" --status 2>/dev/null | grep -q '"running": true'; }
status() { /usr/bin/python3 "$ROOT/desktop.py" --status 2>/dev/null; }
cell() { status | python3 -c "import json,sys; d=json.load(sys.stdin); print([i['cell'] for i in d['items'] if i['id']=='$1'])"; }
session() {   # one login: runs "$@" inside a fresh D-Bus session with xfce4-session
    dbus-run-session -- bash -c '
        # xfconfd is started by D-Bus activation with the environment of the bus daemon: give it the
        # home and settings folders of this test, or it may read another home and the channel files
        # here (ssh-agent / gpg-agent switched off) would not apply
        dbus-update-activation-environment HOME XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME XDG_CONFIG_DIRS XDG_RUNTIME_DIR DISPLAY
        xfce4-session > "$T/session.log" 2>&1 &
        SP=$!
        '"$(declare -f ok bad check waitfor old_up new_up status cell login1 login2 login3)"'
        PASS=0; FAIL=0
        "$@"
        echo "$PASS $FAIL" > "$T/counts"
        # the agent this login started, if any: xfce4-session hands its pid to its children
        for c in $(pgrep -P $SP); do
            tr "\0" "\n" < /proc/$c/environ 2>/dev/null | sed -n "s/^SSH_AGENT_PID=//p"
        done | sort -u >> "$T/agentpids"
        python3 "$ROOT/desktop.py" --quit --force >/dev/null 2>&1
        old_up && timeout 5 xfdesktop --quit >/dev/null 2>&1
        sleep 1          # let the private xfconfd write its settings before it is stopped
        for p in $(pgrep -u "$(id -u)" -x xfconfd); do
            grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill -TERM $p 2>/dev/null
        done
        sleep 0.5
        kill $SP 2>/dev/null
        for _ in $(seq 30); do kill -0 $SP 2>/dev/null || break; sleep 0.1; done
        kill -9 $SP 2>/dev/null
        for n in xfce4-session xfwm4 xfdesktop xfsettingsd Thunar xfce4-panel xfconfd xiccd win10desktop nfua-desktop; do
            for p in $(pgrep -u "$(id -u)" -x $n); do
                grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill -9 $p 2>/dev/null
            done
        done
    ' _ "$@" 2>>"$T/dbus.log"
    read p f < "$T/counts"; PASS=$((PASS + p)); FAIL=$((FAIL + f))
}

login1() {
    check "Xfce session comes up with xfdesktop" "waitfor old_up 20"
    sleep 4
    cp "$T/icons.yaml.orig" "$HOME/.config/xfce4/desktop/icons.screen0.yaml"   # (xfdesktop rewrote its file)
    # an install of the old names (when a transition table is present): its autostart entry and menu file must go
    if [ -n "$OLD_APP" ]; then
        mkdir -p "$HOME/.config/autostart" "$HOME/.local/share/kio/servicemenus"
        printf '[Desktop Entry]\nType=Application\nName=Desktop\nExec=true\n' > "$HOME/.config/autostart/$OLD_APP.desktop"
        printf '[Desktop Entry]\nType=Service\n' > "$HOME/.local/share/kio/servicemenus/$OLD_APP-wallpaper.desktop"
        mkdir -p "$HOME/.local/bin"; ln -sfn /bin/true "$HOME/.local/bin/$OLD_APP"   # an old command link someone else owns
    fi
    python3 "$ROOT/install.py" --now > "$OUT/install-now.txt" 2>&1
    check "install.py --now ends without error" "[ $? -eq 0 ]"
    check "the new desktop is up" "waitfor new_up 10"
    check "it was started as a scope unit of its own (nfua_common.restart, recorded in test mode)" "grep '\"op\": \"start\"' $T/restart-calls | grep '\"unit\": \"nfua-desktop-[0-9]*\"' | grep -q '\"scope\": true'"
    sleep 4
    check "xfdesktop is gone and stays gone" "! old_up"
    if [ -n "$OLD_APP" ]; then
        check "launcher link nfua-desktop exists; the old command link is left as it was, not made again (wave 2c)" "[ -L $HOME/.local/bin/nfua-desktop ] && [ \"\$(readlink $HOME/.local/bin/$OLD_APP)\" = /bin/true ]"
        check "autostart entry nfua-desktop.desktop is Xfce-only and starts nfua-desktop" "grep -q OnlyShowIn=XFCE $HOME/.config/autostart/nfua-desktop.desktop && grep -q '^Exec=.*/nfua-desktop$' $HOME/.config/autostart/nfua-desktop.desktop"
        check "the old autostart entry and menu file are gone (one desktop at login)" "[ ! -e $HOME/.config/autostart/$OLD_APP.desktop ] && [ ! -e $HOME/.local/share/kio/servicemenus/$OLD_APP-wallpaper.desktop ]"
    else
        check "launcher link nfua-desktop exists" "[ -L $HOME/.local/bin/nfua-desktop ]"
        check "autostart entry nfua-desktop.desktop is Xfce-only and starts nfua-desktop" "grep -q OnlyShowIn=XFCE $HOME/.config/autostart/nfua-desktop.desktop && grep -q '^Exec=.*/nfua-desktop$' $HOME/.config/autostart/nfua-desktop.desktop"
    fi
    check "session start list no longer has xfdesktop" "! python3 $ROOT/install.py --status | grep 'login list' | grep -q xfdesktop"
    check "the rest of the start list is unchanged (xfwm4, xfsettingsd, panel, Thunar)" "python3 $ROOT/install.py --status | grep 'login list' | grep -q 'xfwm4, xfsettingsd, xfce4-panel, Thunar'"
    check "icon positions were taken over from xfdesktop (a.txt at column 7, row 5)" "[ \"\$(cell a.txt)\" = '[[7, 5]]' ]"
    check "... the folder too (column 3, row 2)" "[ \"\$(cell Folder)\" = '[[3, 2]]' ]"
    check "... and the Recycle Bin (column 23, row 9)" "[ \"\$(cell ::trash)\" = '[[23, 9]]' ]"
    check "a file xfdesktop had no place for gets a free cell" "[ \"\$(cell b.txt)\" != '[]' ]"
    check "the desktop window is a desktop-type window" "xprop -id \$(status | python3 -c 'import json,sys; print(json.load(sys.stdin)[\"window\"])') _NET_WM_WINDOW_TYPE | grep -q _NET_WM_WINDOW_TYPE_DESKTOP"
    check "Set as desktop background is offered to the Explorer" "[ -f $HOME/.local/share/kio/servicemenus/nfua-desktop-wallpaper.desktop ]"
    python3 "$ROOT/tests/shot.py" "$OUT/after-switch.png"
    # xfdesktop started behind our back (something put it back): the desktop makes it quit
    setsid xfdesktop >/dev/null 2>&1 &
    waitfor old_up 5
    python3 "$ROOT/desktop.py" --restart >/dev/null 2>&1
    check "an xfdesktop that shows up next to the new desktop is told to quit" "waitfor '! old_up' 14"
    check "the new desktop is still up" "waitfor new_up 5"
}
login2() {
    local t0=$(date +%s.%N)
    check "after a new login the desktop starts by itself" "waitfor new_up 25"
    echo "session start -> desktop answering: $(echo "$(date +%s.%N) - $t0" | bc) s" | tee "$OUT/login-time.txt"
    sleep 3
    check "and xfdesktop does not" "! old_up"
    check "icons are where they were before the logout" "[ \"\$(cell a.txt)\" = '[[7, 5]]' ]"
    python3 "$ROOT/tests/shot.py" "$OUT/after-login.png"
    # supervisor: a killed desktop comes back
    PID=$(status | python3 -c 'import json,sys; print(json.load(sys.stdin)["health"]["pid"])')
    kill -9 "$PID"
    check "a killed desktop is started again by its launcher" "waitfor 'new_up && [ \"\$(status | python3 -c \"import json,sys; print(json.load(sys.stdin)[\\\"health\\\"][\\\"pid\\\"])\")\" != \"$PID\" ]' 12"
    # crash fallback: a desktop that dies at once -> the launcher starts xfdesktop
    python3 "$ROOT/desktop.py" --quit; sleep 1.5
    NFUA_DESKTOP_PYTHON=/bin/false NFUA_DESKTOP_LOG="$T/crash.log" setsid "$HOME/.local/bin/nfua-desktop" >/dev/null 2>&1 &
    check "after 3 crashes in a row the launcher starts xfdesktop instead" "waitfor old_up 15"
    check "the crashes are written down" "grep -q 'giving up' $T/crash.log"
    timeout 5 xfdesktop --quit; waitfor '! old_up' 6
    setsid "$HOME/.local/bin/nfua-desktop" >/dev/null 2>&1 &
    waitfor new_up 10
    python3 "$ROOT/install.py" --undo > "$OUT/undo.txt" 2>&1
    check "install.py --undo brings xfdesktop back" "waitfor old_up 10"
    check "and stops the new desktop" "! new_up"
    if [ -n "$OLD_APP" ]; then
        check "launcher link, autostart and menu file are removed; the old command link someone else owns stays" "[ ! -e $HOME/.local/bin/nfua-desktop ] && [ \"\$(readlink $HOME/.local/bin/$OLD_APP)\" = /bin/true ] && [ ! -e $HOME/.config/autostart/nfua-desktop.desktop ] && [ ! -e $HOME/.local/share/kio/servicemenus/nfua-desktop-wallpaper.desktop ]"
    else
        check "launcher link, autostart and menu file are removed" "[ ! -e $HOME/.local/bin/nfua-desktop ] && [ ! -e $HOME/.config/autostart/nfua-desktop.desktop ] && [ ! -e $HOME/.local/share/kio/servicemenus/nfua-desktop-wallpaper.desktop ]"
    fi
    check "session start list has xfdesktop again" "python3 $ROOT/install.py --status | grep 'login list' | grep -q xfdesktop"
    check "the new desktop's settings and positions are kept for a later return" "[ -f $HOME/.config/nfua/desktop/positions.json ]"
}
login3() {
    check "next login after undo: xfdesktop starts" "waitfor old_up 20"
    sleep 2
    check "and no new desktop" "! new_up"
}
session login1
session login2
session login3
# no agent of the three logins is left.  Two ways to see one: the SSH_AGENT_PID this test's own
# sessions handed to their children, and any ssh-agent / gpg-agent that is new since the start
# (AGENTS_BEFORE holds the real session's agent and all that ran before).  One that is left is
# ended by its pid, never by name.
sleep 0.5
LEFT=""
for p in $(cat "$T/agentpids" 2>/dev/null); do
    kill -0 "$p" 2>/dev/null && LEFT="$LEFT $p"
done
for p in $(agents); do
    case "$AGENTS_BEFORE $LEFT " in *" $p "*) ;; *) LEFT="$LEFT $p";; esac
done
for p in $LEFT; do kill "$p" 2>/dev/null; done
echo "agents started by the logins: $(cat "$T/agentpids" 2>/dev/null | tr '\n' ' ')| left:${LEFT:- none}" > "$OUT/agents.txt"
check "no ssh-agent or gpg-agent started by this test is left" "[ -z \"$LEFT\" ]"
echo; echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
