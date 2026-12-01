#!/bin/bash
# The hidden-screen harness itself, and the modules that need a real X screen and a bus.
# Never :0: everything runs through nfua_common/testing/hidden.sh.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. nfua_common/testing/hidden.sh
REAL_HOME=$(getent passwd "$(id -u)" | cut -d: -f6)   # home-scan: ok (the test's own folder under ~/.cache)
BASE=$REAL_HOME/.cache/nfua-common-test
mkdir -p "$BASE"
uses() {     # processes of this user whose environment names the folder $1
    local n=0 p
    for p in $(pgrep -u "$(id -u)"); do
        { tr '\0' '\n' < "/proc/$p/environ"; } 2>/dev/null | grep -qF "$1" && n=$((n + 1))
    done
    echo $n
}
portal_before=$(systemctl --user show xdg-document-portal.service -p MainPID -p ActiveState 2>/dev/null | tr '\n' ' ')
real_run() {  # the entries of the real runtime folder that a leaking test bus would add or replace
    ls -di /run/user/"$(id -u)"/{doc,keyring,gvfs,gvfsd,dconf,at-spi,bus,dbus-1,xdg-desktop-portal} 2>/dev/null | tr '
' ' '
}
real_run_before=$(real_run)

# ---- 1. the inner suite on the hidden screen
WORK=$BASE/h-$$
out=$(nfua_hidden --app nfua-common --work "$WORK" --timeout 120 -- python3 tests/hidden_inner.py 2>"$BASE/h-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "inner suite exit code is 0" "exit $rc: $(tail -3 "$BASE/h-$$.err" | tr '\n' ' ')"
[ ! -e "$WORK" ]; nfua_check $? "the work folder is removed after a passing run"
nfua_check "$(uses "$WORK")" "nothing is left running from the hidden session (a detached child was ended)"
rm -f "$BASE/h-$$.err"

# ---- 1b. access-key underlines with real keys (own session: it replaces the application style)
WORK=$BASE/k-$$
out=$(nfua_hidden --app nfua-common --work "$WORK" --timeout 90 -- python3 tests/hidden_accesskeys.py 2>"$BASE/k-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "access-key suite exit code is 0" "exit $rc: $(tail -3 "$BASE/k-$$.err" | tr '\n' ' ')"
rm -f "$BASE/k-$$.err"

# ---- 1c. the key sender (own session: it changes the screen's keyboard layouts)
WORK=$BASE/y-$$
out=$(nfua_hidden --app nfua-common --work "$WORK" --timeout 120 -- python3 tests/hidden_keys.py 2>"$BASE/y-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "key sender suite exit code is 0" "exit $rc: $(tail -3 "$BASE/y-$$.err" | tr '\n' ' ')"
rm -f "$BASE/y-$$.err"

# ---- 1c2. the production key sender nfua_common.keys (0.2.2; own session: layouts, remaps)
WORK=$BASE/s-$$
out=$(nfua_hidden --app nfua-common --work "$WORK" --timeout 150 -- python3 tests/hidden_sendkeys.py 2>"$BASE/s-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "production key sender suite exit code is 0" "exit $rc: $(tail -3 "$BASE/s-$$.err" | tr '\n' ' ')"
rm -f "$BASE/s-$$.err"

# ---- 1c3. the Control Panel navigation bar (0.2.3; real clicks and keys, nothing started)
WORK=$BASE/c-$$
out=$(nfua_hidden --app nfua-common --work "$WORK" --timeout 150 -- python3 tests/hidden_cpanel.py 2>"$BASE/c-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "Control Panel bar suite exit code is 0 (no crash at its end)" "exit $rc: $(tail -3 "$BASE/c-$$.err" | tr '\n' ' ')"
rm -f "$BASE/c-$$.err"

# ---- 1c4. quit_on_signals (0.2.5; an idle window quits at once on SIGTERM / SIGINT / SIGHUP)
WORK=$BASE/q-$$
out=$(nfua_hidden --app nfua-common --work "$WORK" --timeout 120 -- python3 tests/hidden_signals.py 2>"$BASE/q-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "quit_on_signals suite exit code is 0" "exit $rc: $(tail -3 "$BASE/q-$$.err" | tr '\n' ' ')"
rm -f "$BASE/q-$$.err"

# ---- 1c5. spin / time box arrows (0.2.6; testing.spin_check: colours, clicks, hover, disabled)
WORK=$BASE/n-$$
out=$(nfua_hidden --app nfua-common --work "$WORK" --timeout 120 -- python3 tests/hidden_spin.py 2>"$BASE/n-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "spin box suite exit code is 0" "exit $rc: $(tail -3 "$BASE/n-$$.err" | tr '\n' ' ')"
rm -f "$BASE/n-$$.err"

# ---- 1c5b. gameactive fullscreen / monitor / Game Mode detection on real Xvfb + xfwm4 (0.2.53)
WORK=$BASE/ga-$$
out=$(nfua_hidden --app nfua-common --work "$WORK" --timeout 90 -- python3 tests/hidden_gameactive.py 2>"$BASE/ga-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "gameactive hidden suite exit code is 0" "exit $rc: $(tail -3 "$BASE/ga-$$.err" | tr '\n' ' ')"
rm -f "$BASE/ga-$$.err"

# ---- 1c6. the shell's --profile small: screen size and scale from NFUA_TEST_SCREEN / NFUA_TEST_SCALE (0.2.10)
WORK=$BASE/z-$$
out=$(NFUA_TEST_SCREEN=1366x768 NFUA_TEST_SCALE=1 nfua_hidden --app nfua-common --work "$WORK" --timeout 60 -- \
      sh -c 'xrandr --query 2>/dev/null | head -1; echo "scale=$QT_SCREEN_SCALE_FACTORS gdk=$GDK_SCALE"' 2>&1)
case "$out" in *"current 1366 x 768"*"scale=1 gdk=1"*) nfua_check 0 "profile small: the hidden screen is 1366x768 at scale 1";;
    *) nfua_check 1 "profile small: the hidden screen is 1366x768 at scale 1" "$(printf '%s' "$out" | tail -3 | tr '\n' ' ')";; esac
out=$(nfua_hidden --app nfua-common --work "$WORK-2" --timeout 60 -- sh -c 'xrandr --query 2>/dev/null | head -1' 2>&1)
case "$out" in *"current 3840 x 2160"*) nfua_check 0 "no profile: 3840x2160 as before";;
    *) nfua_check 1 "no profile: 3840x2160 as before" "$out";; esac

# ---- 1c7. a fractional --scale: GTK text at the full scale (0.2.37: GDK_DPI_SCALE = S / whole S)
WORK=$BASE/g-$$
out=$(nfua_hidden --app nfua-common --work "$WORK" --scale 1.5 --no-wm --no-bus --timeout 60 -- \
      sh -c 'echo "scale=$QT_SCREEN_SCALE_FACTORS gdk=$GDK_SCALE dpi=${GDK_DPI_SCALE:-none}"; python3 tests/hidden_gtkdpi.py; env -u GDK_DPI_SCALE python3 tests/hidden_gtkdpi.py' 2>&1)
case "$out" in *"scale=1.5 gdk=1 dpi=1.5"*) nfua_check 0 "--scale 1.5: GDK_SCALE 1 and GDK_DPI_SCALE 1.5";;
    *) nfua_check 1 "--scale 1.5: GDK_SCALE 1 and GDK_DPI_SCALE 1.5" "$(printf '%s' "$out" | tail -3 | tr '\n' ' ')";; esac
# width ratio of the same text (heights round coarsely: 28 / 19); C numbers (a decimal comma breaks the match)
ratio=$(printf '%s\n' "$out" | LC_ALL=C awk 'NF==2 && $1 ~ /^[0-9]+$/ {x[++n]=$1} END {if (n==2 && x[2]>0) printf "%.2f", x[1]/x[2]; else print "none"}')
case "$ratio" in 1.4[5-9]|1.5[0-5]) nfua_check 0 "--scale 1.5: a GTK 3 label's text is 1.5x its 96 dpi width ($ratio)";;
    *) nfua_check 1 "--scale 1.5: a GTK 3 label's text is 1.5x its 96 dpi width" "ratio $ratio: $(printf '%s' "$out" | tail -3 | tr '\n' ' ')";; esac
out=$(nfua_hidden --app nfua-common --work "$WORK-2" --scale 2 --no-wm --no-bus --timeout 60 -- \
      sh -c 'echo "gdk=$GDK_SCALE dpi=${GDK_DPI_SCALE:-none}"' 2>&1)
case "$out" in *"gdk=2 dpi=none"*) nfua_check 0 "--scale 2: no GDK_DPI_SCALE (whole scales as before)";;
    *) nfua_check 1 "--scale 2: no GDK_DPI_SCALE (whole scales as before)" "$out";; esac

# ---- 1d. what wakes an idle Qt app on a real X screen (control app against the library)
WORK=$BASE/i-$$
out=$(nfua_hidden --app nfua-common --work "$WORK" --timeout 90 -- python3 tests/hidden_idle.py 2>"$BASE/i-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "idle suite exit code is 0" "exit $rc: $(tail -3 "$BASE/i-$$.err" | tr '\n' ' ')"
rm -f "$BASE/i-$$.err"

# ---- 1e. the real look is outside the sandbox HOME; visible is not painted (0.1.11)
WORK=$BASE/l-$$
icons_before=$(find "$REAL_HOME/.local/share/icons" 2>/dev/null | wc -l)
out=$(nfua_hidden --app nfua-common --work "$WORK" --timeout 120 -- python3 tests/hidden_look.py 2>"$BASE/l-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "look suite exit code is 0" "exit $rc: $(tail -3 "$BASE/l-$$.err" | tr '\n' ' ')"
[ "$icons_before" = "$(find "$REAL_HOME/.local/share/icons" 2>/dev/null | wc -l)" ]
nfua_check $? "the real icons folder has the same number of entries after the run"
rm -f "$BASE/l-$$.err"
out=$(nfua_hidden --app nfua-common --no-wm --look fonts -- sh -c 'ls "$W/look"; ls -d "$HOME/.local/share/icons" 2>&1' 2>/dev/null)
case "$out" in "fonts"*"No such file"*) true;; *) false;; esac
nfua_check $? "--look fonts: only the fonts are readable, no icons folder is made" "$out"

# ---- 1f. a blocked service that ran all the same fails the session (0.1.11)
nfua_hidden --app nfua-common --work "$BASE/b0-$$" --no-wm -- true 2>"$BASE/b-$$.err"; rc=$?
[ $rc = 0 ] && ! grep -q "hidden: FAIL" "$BASE/b-$$.err"; nfua_check $? "a clean session passes the portal / keyring check" "exit $rc"
OWN='import subprocess, sys, time
hold = """import sys
from gi.repository import Gio, GLib
Gio.bus_own_name(Gio.BusType.SESSION, sys.argv[1], 0, None, lambda *a: print("owned", flush=True), lambda *a: sys.exit(3))
GLib.MainLoop().run()"""
p = subprocess.Popen([sys.executable, "-c", hold, sys.argv[1]], stdout=subprocess.PIPE, text=True)   # stays, like a service
assert p.stdout.readline().strip() == "owned"
print("3 passed, 0 failed")'
WORK=$BASE/b1-$$
out=$(nfua_hidden --app nfua-common --work "$WORK" --no-wm -- python3 -c "$OWN" org.freedesktop.portal.Desktop 2>"$BASE/b-$$.err"); rc=$?
[ $rc = 97 ] && grep -q "hidden: FAIL: blocked service(s) ran in this session: org.freedesktop.portal.Desktop" "$BASE/b-$$.err"
nfua_check $? "a portal on the private bus fails the session loudly (exit 97) although the suite printed 0 failed" "exit $rc: $(tail -2 "$BASE/b-$$.err" | tr '\n' ' ')"
grep -q "XDG_DATA_DIRS" "$BASE/b-$$.err"; nfua_check $? "...and the message names the usual cause (a replaced XDG_DATA_DIRS)"
[ -f "$WORK/blocked-ran" ]; nfua_check $? "...the work folder is kept, with the names in blocked-ran"
python3 -c "
import sys; sys.path.insert(0, '.')
from nfua_common.testing import hidden
hidden.remove_work(sys.argv[1])" "$WORK"
nfua_hidden --app nfua-common --no-wm --allow org.freedesktop.portal.Desktop -- python3 -c "$OWN" org.freedesktop.portal.Desktop >/dev/null 2>"$BASE/b-$$.err"; rc=$?
[ $rc = 0 ]; nfua_check $? "the same with --allow NAME passes" "exit $rc: $(tail -2 "$BASE/b-$$.err" | tr '\n' ' ')"
WORK=$BASE/b2-$$
nfua_hidden --app nfua-common --work "$WORK" --no-wm -- sh -c 'mkdir "$XDG_RUNTIME_DIR/keyring"' 2>"$BASE/b-$$.err"; rc=$?
[ $rc = 97 ] && grep -q "org.gnome.keyring (left keyring in the runtime folder)" "$BASE/b-$$.err"
nfua_check $? "a keyring folder left in the private runtime folder fails the session too" "exit $rc"
python3 -c "
import sys; sys.path.insert(0, '.')
from nfua_common.testing import hidden
hidden.remove_work(sys.argv[1])" "$WORK"
WORK=$BASE/b3-$$
nfua_hidden --app nfua-common --work "$WORK" --no-wm --timeout 60 -- sh -c 'XDG_DATA_DIRS=/usr/local/share:/usr/share gdbus call --session --timeout 5 -d org.freedesktop.DBus -o /org/freedesktop/DBus -m org.freedesktop.DBus.StartServiceByName org.freedesktop.portal.Desktop 0 >/dev/null 2>&1; true' 2>"$BASE/b-$$.err"; rc=$?
[ $rc = 0 ]; nfua_check $? "the bus itself keeps the blockers when only a CHILD replaces XDG_DATA_DIRS (activation still refused)" "exit $rc: $(tail -2 "$BASE/b-$$.err" | tr '\n' ' ')"
python3 -c "
import sys; sys.path.insert(0, '.')
from nfua_common.testing import hidden
hidden.remove_work(sys.argv[1])" "$WORK"
rm -f "$BASE/b-$$.err"

# ---- 1g. killing by name inside the session never reaches a process outside it (0.1.15)
VICTIM=$BASE/nfuavic-$$
printf '#!/usr/bin/python3\nimport time\ntime.sleep(600)\n' > "$VICTIM"; chmod +x "$VICTIM"
"$VICTIM" & OUTSIDE=$!                         # same name, OUTSIDE the session: it must survive everything below
sleep 0.3
out=$(nfua_hidden --app nfua-common --work "$BASE/kn-$$" --no-wm --timeout 90 -- bash tests/hidden_kill.sh "$VICTIM" 2>"$BASE/kn-$$.err"); rc=$?
printf '%s\n' "$out"
NFUA_PASSED=$((NFUA_PASSED + $(printf '%s\n' "$out" | grep -c '^PASS ')))
NFUA_FAILED=$((NFUA_FAILED + $(printf '%s\n' "$out" | grep -c '^FAIL ')))
[ $rc = 0 ] && [ "$(printf '%s\n' "$out" | grep -c '^PASS ')" -ge 12 ]; nfua_check $? "the kill-by-name checks ran to their end inside the session" "exit $rc: $(tail -2 "$BASE/kn-$$.err" | tr '\n' ' ')"
kill -0 $OUTSIDE 2>/dev/null && [ "$(cat /proc/$OUTSIDE/comm 2>/dev/null)" = "$(basename "$VICTIM" | cut -c1-15)" ]
nfua_check $? "the same-named process OUTSIDE the session survived pkill, pkill -9, killall and nfua_kill_session_procs"
kill $OUTSIDE 2>/dev/null; wait $OUTSIDE 2>/dev/null
out=$(env -u NFUA_HIDDEN_DISPLAY python3 nfua_common/testing/sessionkill.py pkill -f "nfuavic-$$" 2>&1); rc=$?
[ $rc != 0 ] && printf '%s' "$out" | grep -q "not inside a hidden session"; nfua_check $? "outside a hidden session the stand-in signals nothing at all" "rc $rc $out"
rm -f "$VICTIM" "$BASE/kn-$$.err"

# ---- 1h. the region FILE can be tested: the variable empty, not pinned (0.1.16)
out=$(nfua_hidden --app nfua-common --work "$BASE/rg-$$" --no-wm --env NFUA_SHELL_REGION= -- sh -c 'echo "[${NFUA_SHELL_REGION-unset}]"' 2>/dev/null)
[ "$out" = "[]" ]; nfua_check $? "nfua_hidden --env NFUA_SHELL_REGION= gives the command an EMPTY variable (the region file is read)" "$out"
out=$(nfua_hidden --app nfua-common --work "$BASE/rg2-$$" --no-wm -- sh -c 'echo "[${NFUA_SHELL_REGION-unset}]"' 2>/dev/null)
[ "$out" = "[en_US:en_US]" ]; nfua_check $? "...and without it the session is pinned to en_US" "$out"

# ---- 1i. leaving a big app: PyQt's exit hook crashes it, leave() must not run that hook (0.1.17)
big() {   # big N WORDS… -> the one result line of N quick starts and quits of tests/bigapp.py
    local n=$1; shift
    nfua_hidden --app nfua-common --work "$BASE/big-$$" --timeout 120 --env BIGAPP_MARK="$BASE/big-$$.mark" -- \
        python3 -m nfua_common.testing.startquit -n "$n" --window "Big Commander" -- python3 tests/bigapp.py "$@" 2>/dev/null | grep "quick starts and quits"
}
out=$(big 12 hook pool); case "$out" in FAIL*crashed:*SIG*) rc=0;; *) rc=1;; esac
nfua_check $rc "the stand-in is hard enough: with PyQt's exit hook run at the end (leave() of 0.1.14 to 0.1.16) it crashes" "$out"
# "some of the time": since 2026-11-16 ~16:40 this machine shows 0 of 30 here (also on the code
# that passed it in the morning), so this one only reports; the control above proves the stand-in
out=$(big 30 hook noworkers pool); case "$out" in FAIL*SIGSEGV*|PASS*" 0 crashed"*) rc=0;; *) rc=1;; esac
nfua_check $rc "...also without running QThreads: the hook may SIGSEGV some of the time (reported, not required): ${out#* }" "$out"
rm -f "$BASE/big-$$.mark"
out=$(big 40 leave pool tick); case "$out" in "PASS 40 quick starts and quits"*"0 crashed, 0 stuck") rc=0;; *) rc=1;; esac
nfua_check $rc "leave.leave(): 40 quick starts and quits of the same app, running QThreads and all: no crash, nothing stuck" "$out"
[ "$(cat "$BASE/big-$$.mark" 2>/dev/null)" = "$(printf 'x%.0s' $(seq 1 40))" ]; nfua_check $? "...and the function given to leave.at_exit() ran in every one of the 40" "$(wc -c < "$BASE/big-$$.mark" 2>/dev/null)"
out=$(big 40 leave noworkers pool); case "$out" in "PASS 40 quick starts and quits"*"0 crashed, 0 stuck") rc=0;; *) rc=1;; esac
nfua_check $rc "leave.leave() without running QThreads: 40 of 40 clean" "$out"
python3 -c "
import sys; sys.path.insert(0, '.')
from nfua_common.testing import hidden
hidden.remove_work(sys.argv[1])" "$BASE/big-$$" 2>/dev/null
rm -f "$BASE/big-$$.mark"

# ---- 1j. the dark / light mode is pinned to dark in a hidden session (0.1.18)
out=$(nfua_hidden --app nfua-common --work "$BASE/tm-$$" --no-wm -- sh -c 'echo "[$NFUA_SHELL_THEME] $(python3 -m nfua_common.theme --mode)"' 2>/dev/null)
[ "$out" = "[dark] dark" ]; nfua_check $? "nfua_hidden pins NFUA_SHELL_THEME=dark" "$out"
out=$(nfua_hidden --app nfua-common --work "$BASE/tm2-$$" --no-wm --env NFUA_SHELL_THEME=light:dark -- sh -c 'echo "$(python3 -m nfua_common.theme --mode apps) $(python3 -m nfua_common.theme --mode shell)"' 2>/dev/null)
[ "$out" = "light dark" ]; nfua_check $? "...and --env NFUA_SHELL_THEME=light:dark gives a suite the other look" "$out"

# ---- 1k. screenless runs never reach the real session bus (0.1.21; found by the Settings chat)
# Unsetting DBUS_SESSION_BUS_ADDRESS was not enough: libdbus / GDBus / xfconf fall back to
# $XDG_RUNTIME_DIR/bus = /run/user/<uid>/bus. Every helper must lead nowhere.
REALRUN="/run/user/$(id -u)"
probe_bus() {        # probe_bus HELPER... : "<address> <pid> <runtime is private> <gdbus rc> <xfconf rc> <connects to /run/user>"
    local st="$BASE/st-$$-$RANDOM"
    "$@" sh -c 'case "$XDG_RUNTIME_DIR" in /run/user/*|"") r=real;; *) r=private;; esac; echo "$DBUS_SESSION_BUS_ADDRESS ${DBUS_SESSION_BUS_PID-unset} $r"' | tr '\n' ' '
    "$@" timeout 10 gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
        --method org.freedesktop.DBus.GetId >/dev/null 2>&1; printf '%s ' "$?"
    if command -v strace >/dev/null; then
        "$@" timeout 10 strace -f -qq -e trace=connect -o "$st" xfconf-query -l >/dev/null 2>&1; printf '%s ' "$?"
        grep -c "$REALRUN" "$st"; rm -f -- "$st"
    else
        "$@" timeout 10 xfconf-query -l >/dev/null 2>&1; echo "$? -"
    fi
}
NB="unix:path=/nonexistent/nfua-common-no-bus"
out=$(DBUS_SESSION_BUS_PID=4242 probe_bus nfua_noscreen)
[ "$out" = "$NB unset private 1 1 0" ] || [ "$out" = "$NB unset private 1 1 -" ]
nfua_check $? "nfua_noscreen: bus address leads nowhere, no bus pid, own runtime folder; gdbus and xfconf-query cannot connect, no connect() to $REALRUN" "$out"
out=$(DBUS_SESSION_BUS_PID=4242 probe_bus nfua_offscreen)
[ "$out" = "$NB unset private 1 1 0" ] || [ "$out" = "$NB unset private 1 1 -" ]
nfua_check $? "nfua_offscreen: the same" "$out"
out=$(probe_bus python3 -c '
import os, subprocess, sys
sys.path.insert(0, ".")
from nfua_common.testing import offscreen
offscreen.setup(sandbox=False)
sys.exit(subprocess.run(sys.argv[1:]).returncode)')
[ "$out" = "$NB unset private 1 1 0" ] || [ "$out" = "$NB unset private 1 1 -" ]
nfua_check $? "offscreen.setup(sandbox=False): the same (its own runtime folder too)" "$out"
out=$(probe_bus python3 -c '
import os, subprocess, sys
sys.path.insert(0, ".")
from nfua_common.testing import offscreen
offscreen.setup(app="nfua-common")
sys.exit(subprocess.run(sys.argv[1:]).returncode)')
[ "$out" = "$NB unset private 1 1 0" ] || [ "$out" = "$NB unset private 1 1 -" ]
nfua_check $? "offscreen.setup() with its sandbox: the same" "$out"
out=$(XDG_RUNTIME_DIR="$BASE/own-run-$$" nfua_noscreen sh -c 'echo "$XDG_RUNTIME_DIR"')
[ "$out" = "$BASE/own-run-$$" ]; nfua_check $? "a runtime folder the caller set elsewhere is kept" "$out"
before=$(ls -d "${TMPDIR:-/tmp}"/nfua-run-* 2>/dev/null | wc -l)
nfua_noscreen sh -c 'touch "$XDG_RUNTIME_DIR/x"; exit 5'; rc=$?
after=$(ls -d "${TMPDIR:-/tmp}"/nfua-run-* 2>/dev/null | wc -l)
[ "$rc" = 5 ] && [ "$after" -le "$before" ]; nfua_check $? "the throwaway runtime folder goes, the exit code stays" "rc=$rc before=$before after=$after"
out=$(nfua_hidden --app nfua-common --work "$BASE/nb-$$" --no-wm --no-bus -- sh -c 'echo "$DBUS_SESSION_BUS_ADDRESS"; timeout 10 gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus --method org.freedesktop.DBus.GetId >/dev/null 2>&1; echo "rc=$?"' 2>/dev/null | tr '\n' ' ')
[ "$out" = "$NB rc=1 " ]; nfua_check $? "nfua_hidden --no-bus: the same address that leads nowhere" "$out"

# ---- 1l. font smoothing: the setting live, GTK / Qt follow the layers, grey levels (0.1.22)
WORK=$BASE/fs-$$
real_fc=$(cat "$REAL_HOME/.config/fontconfig/fonts.conf" 2>/dev/null | md5sum)
real_xs=$(cat "$REAL_HOME/.config/xfce4/xfconf/xfce-perchannel-xml/xsettings.xml" 2>/dev/null | md5sum)
out=$(nfua_hidden --app nfua-common --work "$WORK" --no-wm --xfsettingsd --env NFUA_SHELL_FONT_SMOOTHING= --timeout 180 \
      -- python3 tests/hidden_fonts.py 2>"$BASE/fs-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "font smoothing suite exit code is 0" "exit $rc: $(grep -v qt.qpa "$BASE/fs-$$.err" | tail -3 | tr '\n' ' ')"
out=$(nfua_hidden --app nfua-common --work "$BASE/fc-$$" --no-wm --xfsettingsd --timeout 240 \
      -- python3 tests/hidden_fontscmd.py 2>"$BASE/fc-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "nfua-fonts command suite exit code is 0" "exit $rc: $(grep -v qt.qpa "$BASE/fc-$$.err" | tail -3 | tr '\n' ' ')"
rm -f "$BASE/fc-$$.err"
[ ! -d "$REAL_HOME/.local/state/nfua-shell/fonts-backup" ] || [ "$(stat -c %Y "$REAL_HOME/.local/state/nfua-shell/fonts-backup")" -lt "$(stat -c %Y "$BASE")" ]
nfua_check $? "no backup was made in the real ~/.local/state"
[ "$real_fc" = "$(cat "$REAL_HOME/.config/fontconfig/fonts.conf" 2>/dev/null | md5sum)" ]
nfua_check $? "the real fonts.conf is unchanged"
[ "$real_xs" = "$(cat "$REAL_HOME/.config/xfce4/xfconf/xfce-perchannel-xml/xsettings.xml" 2>/dev/null | md5sum)" ]
nfua_check $? "the real xsettings file is unchanged (the sandbox changed its own copy)"
[ ! -e "$REAL_HOME/.config/nfua-shell/fonts.json" ] || [ "$(stat -c %Y "$REAL_HOME/.config/nfua-shell/fonts.json")" -lt "$(stat -c %Y "$BASE")" ]
nfua_check $? "the real fonts.json was not written"
rm -f "$BASE/fs-$$.err"

# ---- 1m. the shell-wide scale's sign-in step (0.1.23): a session without xfconfd at the start
real_xs=$(cat "$REAL_HOME/.config/xfce4/xfconf/xfce-perchannel-xml/xsettings.xml" 2>/dev/null | md5sum)
real_wm=$(cat "$REAL_HOME/.config/xfce4/xfconf/xfce-perchannel-xml/xfwm4.xml" 2>/dev/null | md5sum)
out=$(nfua_hidden --app nfua-common --work "$BASE/sc-$$" --no-wm --timeout 240 \
      -- python3 tests/hidden_scale.py 2>"$BASE/sc-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "scale sign-in suite exit code is 0" "exit $rc: $(grep -v qt.qpa "$BASE/sc-$$.err" | tail -3 | tr '\n' ' ')"
rm -f "$BASE/sc-$$.err"
[ "$real_xs" = "$(cat "$REAL_HOME/.config/xfce4/xfconf/xfce-perchannel-xml/xsettings.xml" 2>/dev/null | md5sum)" ]
nfua_check $? "the real xsettings file is unchanged by the scale suite"
[ "$real_wm" = "$(cat "$REAL_HOME/.config/xfce4/xfconf/xfce-perchannel-xml/xfwm4.xml" 2>/dev/null | md5sum)" ]
nfua_check $? "the real xfwm4 file is unchanged by the scale suite"
[ ! -e "$REAL_HOME/.config/nfua-shell/scale.json" ] || [ "$(stat -c %Y "$REAL_HOME/.config/nfua-shell/scale.json")" -lt "$(stat -c %Y "$BASE")" ]
nfua_check $? "the real scale.json was not written"
for f in scale-signin.json scale-signin.log; do
    [ ! -e "$REAL_HOME/.local/state/nfua-shell/$f" ] || [ "$(stat -c %Y "$REAL_HOME/.local/state/nfua-shell/$f")" -lt "$(stat -c %Y "$BASE")" ] || false
done
nfua_check $? "no sign-in state or log in the real ~/.local/state"

# ---- 1n. the taskbar geometry reader (0.1.24): geometry / workarea / watch in both flavours
out=$(nfua_hidden --app nfua-common --work "$BASE/tb-$$" --timeout 180 \
      -- python3 tests/hidden_taskbar.py 2>"$BASE/tb-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "taskbar geometry suite exit code is 0" "exit $rc: $(grep -v qt.qpa "$BASE/tb-$$.err" | tail -3 | tr '\n' ' ')"
rm -f "$BASE/tb-$$.err"
# ---- 1p. embedding in another program's window (0.1.26): the app's half, stand-in host
out=$(nfua_hidden --app nfua-common --work "$BASE/em-$$" --timeout 180 \
      -- python3 tests/hidden_embed.py 2>"$BASE/em-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "embedding suite exit code is 0" "exit $rc: $(grep -v qt.qpa "$BASE/em-$$.err" | tail -3 | tr '\n' ' ')"
rm -f "$BASE/em-$$.err"
# ---- 1q. no root for tests: the sudo shim first on PATH in every harness (0.1.27)
FAKE=$BASE/fake-shim-$$; mkdir -p "$FAKE"; printf '#!/bin/sh\necho fake-shim\nexit 1\n' > "$FAKE/sudo"; chmod 755 "$FAKE/sudo"
probe='echo "$(command -v sudo)|$NFUA_TEST_NO_ROOT|${NFUA_TEST_ROOT-unset}|$NFUA_TEST_SUDO_SHIM|${NFUA_TEST_ROOT_LOG-}"'
DEF=$(python3 -c 'import sys; sys.path.insert(0, "."); from nfua_common import testing as T; print(T.default_shim() if T._shim_ok(T.default_shim()) else T.FALLBACK_SHIM)')
# This suite itself may run under nfua-shell --test, whose shim is already on PATH: the probes get
# a PATH without any sudo stand-in folder (only real sudo folders and the rest), as a hand run has.
CLEAN=$(python3 -c 'import os, sys; sys.path.insert(0, "."); from nfua_common import testing as T
print(":".join(d for d in os.environ["PATH"].split(":") if d and (T.real_sudo(d) or not os.path.exists(os.path.join(d, "sudo")))))')
for h in hidden noscreen offscreen; do
    case $h in hidden) run=(nfua_hidden --app nfua-common --work "$BASE/sq-$$" --timeout 60 --no-wm --);; *) run=("nfua_$h");; esac
    out=$(PATH=$CLEAN NFUA_TEST_SUDO_SHIM=$FAKE NFUA_TEST_NO_ROOT=1 NFUA_TEST_ROOT=fonts NFUA_TEST_ROOT_LOG=/tmp/x.log "${run[@]}" sh -c "$probe" 2>/dev/null | tail -1)
    [ "$out" = "$FAKE/sudo|1|fonts|$FAKE|/tmp/x.log" ]; nfua_check $? "$h: the shim nfua-shell names is first on PATH, its variables passed unchanged" "$out"
    # run by hand = none of the four, under their new or (0.2.0, the runner may still export them) old names
    out=$(for v in NFUA_TEST_SUDO_SHIM NFUA_TEST_NO_ROOT NFUA_TEST_ROOT NFUA_TEST_ROOT_LOG; do unset "$v" ${_NFUA_OLD_ENV[$v]:-}; done
          PATH=$CLEAN "${run[@]}" sh -c "$probe" 2>/dev/null | tail -1)
    [ "$out" = "$DEF/sudo|1||$DEF|" ]; nfua_check $? "$h, run by hand: the installed shim or the library's refuse-all fallback, NFUA_TEST_NO_ROOT=1, NFUA_TEST_ROOT empty" "$out"
done
OWN=$BASE/own-sudo-$$; mkdir -p "$OWN"; printf '#!/bin/sh\necho own\n' > "$OWN/sudo"; chmod 755 "$OWN/sudo"
out=$(NFUA_TEST_SUDO_SHIM=$FAKE nfua_hidden --app nfua-common --work "$BASE/so-$$" --timeout 60 --no-wm --path "$OWN" -- \
      sh -c 'echo "$(command -v sudo)|$PATH"' 2>/dev/null | tail -1)
case "$out" in "$OWN/sudo|"*"$FAKE:/usr/bin"*) r=0;; *) r=1;; esac
nfua_check $r "hidden with the test's own sudo stand-in (--path): it wins, the shim still comes right before /usr/bin" "$out"
out=$(NFUA_TEST_SUDO_SHIM=$FAKE PATH="$OWN:$CLEAN" nfua_noscreen sh -c 'command -v sudo' 2>/dev/null)
[ "$out" = "$OWN/sudo" ]; nfua_check $? "noscreen: a stand-in the suite put first on PATH keeps winning" "$out"
rm -rf -- "$BASE/own-sudo-$$"
# resolve only, never call: under nfua-shell any sudo call is a logged root request (0.1.28)
out=$(unset NFUA_TEST_SUDO_SHIM NFUA_TEST_ROOT_LOG; PATH=$CLEAN nfua_noscreen sh -c 'command -v sudo' 2>/dev/null)
real=$(python3 -c 'import os, sys; sys.path.insert(0, "."); from nfua_common import testing as T; print(T.real_sudo(os.path.dirname(sys.argv[1])))' "$out")
[ -n "$out" ] && [ "$real" = False ]; nfua_check $? "run by hand: sudo resolves to a stand-in, never the real one" "$out"
rm -rf -- "$BASE/fake-shim-$$"

# ---- 1r. nfua_count: a step that ended badly is a failure (0.1.27; a crashed run showed PASS 142/0)
cnt() {   # cnt TEXT [RC [NAME]]: "<passed> <failed> rc=<nfua_count's status>|<its FAIL line>"
    ( NFUA_PASSED=0; NFUA_FAILED=0; line=$(nfua_count "$@"; echo "rc=$?"); echo "$line" | tail -1 | tr '\n' ' '; echo "$NFUA_PASSED|$(echo "$line" | grep '^FAIL')" )
}
NL=$'\n'
got=$(cnt "PASS a${NL}PASS b${NL}2 passed, 0 failed" 0)
[ "$got" = "rc=0 0|" ]; nfua_check $? "a good step: nothing added, status 0" "$got"
out="PASS a${NL}PASS b${NL}2 passed, 0 failed"; ( NFUA_PASSED=0; NFUA_FAILED=0; nfua_count "$out" 0; [ "$NFUA_PASSED $NFUA_FAILED" = "2 0" ] )
nfua_check $? "a good step: its PASS lines counted"
got=$(cnt "PASS a${NL}FAIL b${NL}1 passed, 1 failed" 1)
[ "$got" = "rc=0 0|" ]; nfua_check $? "exit 1 with a FAIL of its own: no extra failure" "$got"
got=$(cnt "PASS a${NL}1 passed, 0 failed" 3 mystep)
case "$got" in "rc=1 0|FAIL mystep: the step ended badly: exit 3 without a FAIL of its own") r=0;; *) r=1;; esac
nfua_check $r "(a) exit 3 without a FAIL: one failure, named, says the exit" "$got"
got=$(cnt "PASS a${NL}Traceback (most recent call last):${NL}  File x${NL}1 passed, 0 failed" 0)
case "$got" in "rc=1 0|FAIL the step ended badly: crash text in its output: Traceback (most recent call last):") r=0;; *) r=1;; esac
nfua_check $r "(b) a traceback in the output: failure" "$got"
got=$(cnt "PASS a${NL}bash: line 1: 77 Segmentation fault (core dumped) python3 x${NL}1 passed, 0 failed")
case "$got" in *"crash text in its output: bash: line 1: 77 Segmentation fault"*) r=0;; *) r=1;; esac
nfua_check $r "(b) Segmentation fault / core dumped: failure" "$got"
got=$(cnt "PASS (b) Segmentation fault / core dumped: failure${NL}FAIL a Traceback (most recent call last) named${NL}1 passed, 1 failed" 1)
[ "$got" = "rc=0 0|" ]; nfua_check $? "(b) crash words inside PASS / FAIL lines (check names) do not count" "$got"
got=$(cnt "PASS one${NL}PASS two" 0)
case "$got" in "rc=1 0|FAIL the step ended badly: no result line (last line: PASS two)") r=0;; *) r=1;; esac
nfua_check $r "(c) PASS lines but no result line: failure, last line shown" "$got"
got=$(cnt "" "")
case "$got" in "rc=1 0|FAIL the step ended badly: no result line"*) r=0;; *) r=1;; esac
nfua_check $r "(c) no output at all: failure" "$got"
got=$(cnt "PASS 40 quick starts and quits in 31.2 s: 0 crashed, 0 stuck" 0)
[ "$got" = "rc=0 0|" ]; nfua_check $? "a nfua_quick_starts line is a result line" "$got"
printf 'PASS a\n' > "$BASE/cnt-$$"
got=$( NFUA_PASSED=0; NFUA_FAILED=0; nfua_count -f "$BASE/cnt-$$" 2 >/dev/null; echo "$NFUA_PASSED $NFUA_FAILED" ); rm -f "$BASE/cnt-$$"
[ "$got" = "1 1" ]; nfua_check $? "-f FILE RC: the same rules" "$got"
# core limit 1: the kernel skips the dump handler, so this deliberate crash leaves nothing in coredumpctl (as startquit)
out=$(nfua_noscreen python3 -c 'import os, sys, resource; resource.setrlimit(resource.RLIMIT_CORE, (1, 1)); print("PASS one"); sys.stdout.flush(); os.kill(os.getpid(), 11)' 2>&1); rc=$?
got=$( NFUA_PASSED=0; NFUA_FAILED=0; nfua_count "$out" "$rc" real >/dev/null; nfua_summary >/dev/null; echo "$NFUA_PASSED $NFUA_FAILED summary=$?" )
[ "$got" = "1 1 summary=1" ] && [ "$rc" != 0 ]; nfua_check $? "a real step killed by SIGSEGV after a PASS: one failure, nfua_summary non-zero" "rc $rc: $got"

# ---- 1s. no gvfs in test sessions (0.1.28; gvfsd started wsdd, which AppArmor keeps us from ending)
for h in hidden noscreen offscreen; do
    case $h in hidden) run=(nfua_hidden --app nfua-common --work "$BASE/gv-$$" --timeout 60 --no-wm --);; *) run=("nfua_$h");; esac
    out=$("${run[@]}" sh -c 'echo "[$GIO_USE_VFS]"' 2>/dev/null | tail -1)
    [ "$out" = "[local]" ]; nfua_check $? "$h: GIO_USE_VFS=local" "$out"
done
out=$(nfua_hidden --app nfua-common --work "$BASE/gv2-$$" --timeout 60 --no-wm -- python3 -c '
import gi; gi.require_version("Gio", "2.0"); from gi.repository import Gio
print(type(Gio.Vfs.get_default()).__name__)' 2>/dev/null | tail -1)
[ "$out" = "LocalVfs" ] || [ "$out" = "GLocalVfs" ]; nfua_check $? "...so GIO in a hidden session uses its local VFS, not gvfs" "$out"

# ---- 1t. the file chooser helper (0.1.28): stand-in portal on the private bus, the Qt fallback
out=$(nfua_hidden --app nfua-common --work "$BASE/fd-$$" --timeout 180 --allow org.freedesktop.portal.Desktop \
      -- python3 tests/hidden_filedialog.py 2>"$BASE/fd-$$.err"); rc=$?
printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
nfua_count "$out" "$rc"
nfua_check $rc "file chooser suite exit code is 0" "exit $rc: $(grep -v qt.qpa "$BASE/fd-$$.err" | tail -3 | tr '\n' ' ')"
rm -f "$BASE/fd-$$.err"

# ---- 1t2. qws.remember with xfwm4 frames (0.2.24): first open centred, the whole frame inside the work
# area also for a window taller than the screen, re-opened at the same place; four screens
for case in "3840x2160 2" "2560x1440 1" "2560x1440 2" "1920x1080 1"; do
    set -- $case
    out=$(NFUA_REMEMBER_CASE="$1@$2" nfua_hidden --app nfua-common --work "$BASE/rem-$1-$2-$$" --screen "$1" --scale "$2" \
          --timeout 120 -- python3 tests/hidden_remember.py 2>"$BASE/rem-$$.err"); rc=$?
    printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed' | grep -v '^screen '
    nfua_count "$out" "$rc"
    nfua_check $rc "remember suite on $1 at x$2: exit code 0" "exit $rc: $(grep -v qt.qpa "$BASE/rem-$$.err" | tail -3 | tr '\n' ' ')"
    rm -f "$BASE/rem-$$.err"
done

# ---- 1u. test crashes stay out of the journal: RLIMIT_CORE 1 byte in every harness (0.1.29)
# The crash below does NOT set the limit itself: the harness must. A broken harness would show here
# as a new coredumpctl entry for that pid (and one entry in the journal: that is the price of the check).
crash='import os, sys; print("PID", os.getpid()); sys.stdout.flush(); os.kill(os.getpid(), 11)'
setup_crash='import sys; sys.path.insert(0, "."); from nfua_common.testing import offscreen; offscreen.setup(app="nfua-common", sandbox=False)
import os; print("PID", os.getpid()); sys.stdout.flush(); os.kill(os.getpid(), 11)'
pids=()
for h in hidden noscreen offscreen setup; do
    case $h in
        hidden) out=$(nfua_hidden --app nfua-common --work "$BASE/cr-$$" --timeout 60 --no-wm -- sh -c 'grep "core file" /proc/self/limits; python3 -c "$0"' "$crash" 2>/dev/null);;
        noscreen|offscreen) out=$("nfua_$h" sh -c 'grep "core file" /proc/self/limits; python3 -c "$0"' "$crash" 2>/dev/null);;
        setup) out=$(env -u NFUA_HARNESS python3 -c "$setup_crash" 2>/dev/null; echo "core file size (in-process setup) 1 1 bytes");;
    esac
    lim=$(printf '%s\n' "$out" | grep "core file" | awk '{print $(NF-2), $(NF-1), $NF}')
    pid=$(printf '%s\n' "$out" | awk '/^PID /{print $2}')
    [ "$lim" = "1 1 bytes" ] && [ -n "$pid" ]; nfua_check $? "$h: RLIMIT_CORE is 1 byte (soft and hard), the crash happened (pid $pid)" "$lim / $out"
    pids+=("$pid")
done
python3 -c 'import sys; sys.path.insert(0, "."); from nfua_common.testing import offscreen; offscreen.setup(app="nfua-common", sandbox=False)
import resource; print(resource.getrlimit(resource.RLIMIT_CORE))' > "$BASE/cl-$$" 2>/dev/null
[ "$(cat "$BASE/cl-$$")" = "(1, 1)" ]; nfua_check $? "offscreen.setup: RLIMIT_CORE (1, 1) in its own process" "$(cat "$BASE/cl-$$")"; rm -f "$BASE/cl-$$"
sleep 2                                         # systemd-coredump would have logged by now
for i in 0 1 2 3; do
    p=${pids[$i]}; [ -n "$p" ] || continue
    n=$(coredumpctl list --no-pager -q "$p" 2>/dev/null | grep -c " $p ")
    [ "$n" = 0 ]; nfua_check $? "a deliberate SIGSEGV under ${p:+the harness} leaves no coredumpctl entry (pid $p)" "$(coredumpctl list --no-pager -q "$p" 2>&1 | tail -1)"
done

# ---- 1o. hidden screens are :100 and above, never LightDM's greeter numbers (0.1.22.1)
dnum() { local o; o=$("$@" --app nfua-common --work "$BASE/d-$$" --timeout 60 --no-wm -- sh -c 'echo "$DISPLAY"' 2>>"$BASE/d-$$.err" | tail -1); echo "${o#:}"; }
n=$(dnum nfua_hidden)
[ -n "$n" ] && [ "$n" -ge 100 ] 2>/dev/null; nfua_check $? "a hidden screen is :100 or above (LightDM's Switch user greeters take :1, :2 ...)" ":$n"
n=$(NFUA_HIDDEN_FIRST_DISPLAY=5 dnum nfua_hidden)
[ -n "$n" ] && [ "$n" -ge 100 ] 2>/dev/null; nfua_check $? "NFUA_HIDDEN_FIRST_DISPLAY below 100 is ignored" ":$n"
free_pair() {   # N with N and N+1 free (no lock, no socket), from 700
    python3 -c 'import sys; sys.path.insert(0, ".")
from nfua_common.testing.hidden import Session as S
print(next(n for n in range(700, 990) if not S.display_taken(n) and not S.display_taken(n + 1)))'
}
N=$(free_pair)
Xvfb ":$N" -screen 0 64x64x24 -nolisten tcp >/dev/null 2>&1 & bpid=$!
for _ in $(seq 50); do [ -S "/tmp/.X11-unix/X$N" ] && break; sleep 0.1; done
[ -S "/tmp/.X11-unix/X$N" ]; nfua_check $? "a blocker Xvfb holds :$N" "pid $bpid"
n=$(NFUA_HIDDEN_FIRST_DISPLAY=$N dnum nfua_hidden)
[ "$n" = $((N + 1)) ]; nfua_check $? "a taken number (lock file) is skipped: :$((N + 1))" ":$n"
# a lost race: the lock is not seen (as when another run takes it in between) -> Xvfb fails on :N, the next is used
n=$(NFUA_HIDDEN_FIRST_DISPLAY=$N dnum python3 -c 'import sys; sys.path.insert(0, "nfua_common/testing"); import hidden
hidden.Session.display_taken = staticmethod(lambda n: False)
sys.argv[0] = hidden.__file__; sys.exit(hidden.main())')
[ "$n" = $((N + 1)) ]; nfua_check $? "a lost race for :$N (Xvfb refuses it) moves on to :$((N + 1))" ":$n"
[ "$(cat "/proc/$bpid/comm" 2>/dev/null)" = Xvfb ] && kill "$bpid"; wait "$bpid" 2>/dev/null
rm -f "$BASE/d-$$.err"

# ---- 2. exit code, time limit, leftovers
nfua_hidden --app nfua-common --work "$BASE/e-$$" --no-wm -- sh -c 'exit 7' 2>/dev/null; [ $? = 7 ]
nfua_check $? "the command's exit code is passed on"
python3 -c "
import sys; sys.path.insert(0, '.')
from nfua_common.testing import hidden
hidden.remove_work(sys.argv[1])" "$BASE/e-$$"
WORK=$BASE/t-$$
start=$(date +%s)
nfua_hidden --app nfua-common --work "$WORK" --no-wm --timeout 2 -- sh -c 'sleep 300 & sleep 300' 2>/dev/null; rc=$?
[ $rc = 124 ] && [ $(( $(date +%s) - start )) -lt 15 ]
nfua_check $? "a hung test is ended at the time limit with exit 124" "exit $rc"
nfua_check "$(uses "$WORK")" "and nothing of it is left running"
[ -d "$WORK/logs" ]; nfua_check $? "the work folder of a failed run is kept for its logs"
pgrep -u "$(id -u)" -x Xvfb | while read -r p; do { tr '\0' '\n' < "/proc/$p/environ"; } 2>/dev/null | grep -qxF "HOME=$WORK" && echo "$p"; done | grep -q . ; [ $? != 0 ]
nfua_check $? "its hidden X server is gone"
python3 -c "
import sys; sys.path.insert(0, '.')
from nfua_common.testing import hidden
sys.exit(0 if hidden.remove_work(sys.argv[1]) else 1)" "$WORK"; nfua_check $? "remove_work() deletes a kept work folder"

# ---- 3. refusals
nfua_hidden --work "$REAL_HOME/Desktop/x" -- true 2>/dev/null; [ $? != 0 ] && [ ! -e "$REAL_HOME/Desktop/x" ]
nfua_check $? "a work folder outside ~/.cache and /tmp is refused"
nfua_hidden --app nfua-common --no-wm --env DISPLAY=:0 -- true 2>/dev/null; [ $? != 0 ]
nfua_check $? "--env DISPLAY=:0 is refused"
python3 -c "
import sys; sys.path.insert(0, '.')
from nfua_common.testing import hidden
sys.exit(0 if hidden.remove_work('$REAL_HOME/.cache') else 1)" 2>/dev/null; [ $? != 0 ]
nfua_check $? "remove_work() refuses a folder it did not make"

# ---- 0.2.0 / 0.2.30: the new face only (the old win10common alias package is gone)
out=$(nfua_hidden --app nfua-common --no-wm --no-bus -- sh -c 'echo "${W10_HIDDEN_DISPLAY:-unset} ${NFUA_HIDDEN_DISPLAY:+set}"' 2>/dev/null)
[ "$out" = "unset set" ]; nfua_check $? "nfua_hidden (new API): only the new names" "$out"

# ---- 4. variants
out=$(nfua_hidden --app nfua-common --no-wm --no-bus --scale 0 --env FOO=bar --pass TERM -- \
      sh -c 'echo "bus=${DBUS_SESSION_BUS_ADDRESS#unix:path=/nonexistent/nfua-common-no-bus} scale=${QT_SCREEN_SCALE_FACTORS:-none} foo=$FOO home=$HOME"' 2>/dev/null)
case "$out" in "bus= scale=none foo=bar home=$BASE/"*) true;; *) false;; esac
nfua_check $? "--no-bus, --scale 0, --env" "$out"
out=$(NFUAT_A=1 NFUAT_B=two OTHER_X=3 nfua_hidden --app nfua-common --no-wm --no-bus --pass-prefix NFUAT_ -- \
      sh -c 'echo "a=${NFUAT_A:-} b=${NFUAT_B:-} other=${OTHER_X:-none} claude=${CLAUDECODE:-none}"' 2>/dev/null)
[ "$out" = "a=1 b=two other=none claude=none" ]; nfua_check $? "--pass-prefix copies the app's own variables and nothing else" "$out"
nfua_hidden --app nfua-common --no-wm --pass-prefix CLAUDE -- true 2>/dev/null; [ $? != 0 ]
nfua_check $? "--pass-prefix CLAUDE is refused"
nfua_hidden --app nfua-common --no-wm --pass-prefix ANTIGRAVITY_ -- true 2>/dev/null; [ $? != 0 ]
nfua_check $? "--pass-prefix ANTIGRAVITY_ is refused"
nfua_hidden --app nfua-common --no-wm --pass-prefix AGY_ -- true 2>/dev/null; [ $? != 0 ]
nfua_check $? "--pass-prefix AGY_ is refused"
ANTIGRAVITY_AGENT=1 nfua_hidden --app nfua-common --no-wm --pass ANTIGRAVITY_AGENT -- true 2>/dev/null; [ $? != 0 ]
nfua_check $? "--pass ANTIGRAVITY_AGENT is refused"
AGY_SESSION=1 nfua_hidden --app nfua-common --no-wm --pass AGY_SESSION -- true 2>/dev/null; [ $? != 0 ]
nfua_check $? "--pass AGY_SESSION is refused"
nfua_hidden --app nfua-common --no-wm --pass-prefix X -- true 2>/dev/null; [ $? != 0 ]
nfua_check $? "a prefix shorter than four letters is refused"
MYHOME=$BASE/hm-$$/myhome
mkdir -p "$MYHOME/.config/app"; echo prepared > "$MYHOME/.config/app/seed"
out=$(nfua_hidden --app nfua-common --work "$BASE/hw-$$" --home "$MYHOME" --no-wm -- \
      sh -c 'echo "$HOME $XDG_CONFIG_HOME $(cat "$XDG_CONFIG_HOME/app/seed") $W"' 2>/dev/null)
[ "$out" = "$MYHOME $MYHOME/.config prepared $BASE/hw-$$" ]; nfua_check $? "--home DIR: HOME at the chosen path, prepared files kept" "$out"
[ -f "$MYHOME/.config/app/seed" ] && [ ! -e "$BASE/hw-$$" ]
nfua_check $? "...the work folder is removed after the run, a HOME outside it stays for the suite"
nfua_hidden --app nfua-common --no-wm --home "$REAL_HOME/Documents/x" -- true 2>/dev/null; [ $? != 0 ] && [ ! -e "$REAL_HOME/Documents/x" ]
nfua_check $? "--home outside ~/.cache and /tmp is refused"
nfua_hidden --app nfua-common --no-wm --real-home --home "$MYHOME" -- true 2>/dev/null; [ $? != 0 ]
nfua_check $? "--home with --real-home is refused"
python3 -c "
import os, shutil, sys
p, base = os.path.realpath(sys.argv[1]), os.path.realpath(sys.argv[2])
if p.startswith(base + os.sep) and os.path.basename(p).startswith('hm-'): shutil.rmtree(p)" "$BASE/hm-$$" "$BASE"
nfua_hidden --app nfua-common --wm-key '<Alt>F4=rm -rf x' -- true 2>/dev/null; [ $? != 0 ]
nfua_check $? "--wm-key with something that is not an xfwm4 action is refused"
nfua_hidden --app nfua-common --no-wm --wm-key '<Alt>F4=close_window_key' -- true 2>/dev/null; [ $? != 0 ]
nfua_check $? "--wm-key without the window manager is refused"
for mode in seeded plain; do
    if [ $mode = seeded ]; then set -- --wm-key '<Alt>F4=close_window_key' --wm-key '<Primary><Alt>d=show_desktop_key'; else set --; fi
    out=$(nfua_hidden --app nfua-common --work "$BASE/wk-$$" --timeout 90 "$@" -- python3 tests/hidden_wmkeys.py $mode 2>"$BASE/wk-$$.err"); rc=$?
    printf '%s\n' "$out" | grep -v '[0-9] passed, [0-9]* failed'
    nfua_count "$out" "$rc"
    nfua_check $rc "wm keys ($mode) suite exit code is 0" "exit $rc: $(tail -3 "$BASE/wk-$$.err" | tr '\n' ' ')"
    rm -f "$BASE/wk-$$.err"
done
REAL_XFWM=$REAL_HOME/.config/xfce4/xfconf/xfce-perchannel-xml/xfwm4.xml
real_before=$(md5sum "$REAL_XFWM" 2>/dev/null)
out=$(nfua_hidden --app nfua-common --compositor -- python3 -c '
import subprocess
from nfua_common import x11
v = subprocess.run(["xfconf-query", "-c", "xfwm4", "-p", "/general/use_compositing"], capture_output=True, text=True).stdout.strip()
print(x11.compositor_running(), x11.wm_running(), v)' 2>/dev/null)
[ "$out" = "True True true" ]; nfua_check $? "--compositor: xfwm4 really composites (_NET_WM_CM_S0 has an owner, the sandbox setting is true)" "$out"
out=$(nfua_hidden --app nfua-common -- python3 -c '
from nfua_common import x11
print(x11.compositor_running(), x11.wm_running())' 2>/dev/null)
[ "$out" = "False True" ]; nfua_check $? "without the option the compositor is off, as before" "$out"
nfua_hidden --app nfua-common --real-home --compositor -- true 2>/dev/null; [ $? != 0 ]
nfua_check $? "--compositor with --real-home is refused"
[ "$(md5sum "$REAL_XFWM" 2>/dev/null)" = "$real_before" ]; nfua_check $? "the real xfwm4 settings file is untouched"
# a launcher of the real ~/.local/bin that no system folder has (the library's own name changes at the switch)
LAUNCHER=none
for f in "$REAL_HOME"/.local/bin/*; do
    n=${f##*/}
    case "$n" in *[!A-Za-z0-9._-]*) continue;; esac
    [ -f "$f" ] && [ -x "$f" ] && ! [ -e "/usr/bin/$n" ] && ! [ -e "/bin/$n" ] && ! [ -e "/usr/local/bin/$n" ] && { LAUNCHER=$n; break; }
done
out=$(nfua_hidden --app nfua-common --no-wm --no-bus -- sh -c "command -v $LAUNCHER || echo none; echo \"\$PATH\"" 2>/dev/null)
case "$out" in "none"*) case "$out" in *"$REAL_HOME/.local/bin"*) false;; *) true;; esac;; *) false;; esac
nfua_check $? "by default the real ~/.local/bin is not on PATH (other apps' launchers are not found)" "$out"
out=$(nfua_hidden --app nfua-common --no-wm --no-bus --real-bin -- sh -c "command -v $LAUNCHER; command -v xdotool; echo \"\${PATH##*:}\"" 2>/dev/null)
[ "$out" = "$REAL_HOME/.local/bin/$LAUNCHER
/usr/bin/xdotool
$REAL_HOME/.local/bin" ]; nfua_check $? "--real-bin: launchers are found, at the END of PATH (system programs still win)" "$out"
out=$(nfua_hidden --app nfua-common --no-wm --real-home -- sh -c 'echo "$HOME $XDG_RUNTIME_DIR"' 2>/dev/null)
case "$out" in "$REAL_HOME $BASE/"*"/run") true;; *) false;; esac
nfua_check $? "--real-home keeps HOME but the runtime folder stays private" "$out"
out=$(nfua_hidden --app nfua-common --work "$BASE/w-$$" --no-wm -- python3 -c '
from PyQt6.QtWidgets import QApplication, QWidget
from nfua_common.testing import wmcheck
from nfua_common.testing.check import Checks
a = QApplication([]); w = QWidget(); t = Checks(out=open("/dev/null", "w"))
print(wmcheck.maximize_restore(t, w), t.failed, t.failures[0])' 2>/dev/null)
[ "$out" = "False 1 wmcheck: needs a window manager" ]; nfua_check $? "wmcheck fails clearly without a window manager" "$out"
python3 -c "
import sys; sys.path.insert(0, '.')
from nfua_common.testing import hidden
hidden.remove_work(sys.argv[1])" "$BASE/w-$$"
out=$(nfua_offscreen python3 -c 'import os; print(os.environ["QT_QPA_PLATFORM"], os.environ.get("DISPLAY"), os.environ.get("SESSION_MANAGER"), os.environ.get("DBUS_SESSION_BUS_ADDRESS")); import nfua_common')
[ "$out" = "offscreen None None unix:path=/nonexistent/nfua-common-no-bus" ]; nfua_check $? "nfua_offscreen forces the platform and drops the session (bus: nowhere)" "$out"
out=$(nfua_noscreen python3 -c 'import os; print(os.environ.get("DISPLAY"), os.environ.get("QT_QPA_PLATFORM") == "offscreen")')
[ "$out" = "None False" ]; nfua_check $? "nfua_noscreen has no display" "$out"

# ---- 5. the real session was not touched
portal_after=$(systemctl --user show xdg-document-portal.service -p MainPID -p ActiveState 2>/dev/null | tr '\n' ' ')
[ "$portal_before" = "$portal_after" ]; nfua_check $? "the real document portal is as it was" "$portal_before -> $portal_after"
real_run_after=$(real_run)
[ "$real_run_before" = "$real_run_after" ]; nfua_check $? "the real runtime folder's bus, portal and keyring entries are the same files" \
    "$real_run_before -> $real_run_after"
rmdir "$BASE" 2>/dev/null
nfua_summary
