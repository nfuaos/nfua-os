#!/bin/bash
# The front end as other programs use it: --status (running and not), --list, single instance
# (a second start hands over), --tab, --device, --set theme, mmsys.cpl, --quit, and that no child
# process (pactl subscribe, parec) outlives the window. Inside nfua_hidden, against the stand-ins;
# the real sound server is never reached (pa.tool refuses tools outside the sandbox).
set -u
cd "$(dirname "$(realpath "$0")")/.." || exit 2
lib() {
    local d
    for d in "${NFUA_COMMON:-}" "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do
        d=${d%/}
        case "$d" in ""|*-dev) continue;; esac
        [ -f "$d/nfua_common/testing/hidden.sh" ] && { echo "$d"; return; }
    done
}
NFUA_COMMON=$(lib); export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
case "$DISPLAY" in ""|":0"|":0.0") echo "FAIL not on a hidden screen"; exit 1;; esac
FAKE="$W/fake-proc"
BIN=$(python3 tests/fakepactl.py install "$FAKE")
export W="$FAKE" NFUA_SOUND_SANDBOX="$FAKE" PATH="$BIN:$PATH" PULSE_SERVER=unix:/nonexistent/nfua-sound-test
export NFUA_SOUND_SERVER="$FAKE/sound.sock"
st() { python3 run.py --status 2>&1; }
field() { python3 -c "import json,sys; d=json.load(sys.stdin); print(d$1)" 2>/dev/null; }
wait_for() { for _ in $(seq 1 100); do eval "$1" && return 0; sleep 0.1; done; return 1; }

s=$(st); nfua_check $? "--status when not running exits 0" "$s"
[ "$(echo "$s" | field '["running"]')" = False ]; nfua_check $? "... says not running" "$s"
[ "$(echo "$s" | field '["playback"]')" = 3 ] && [ "$(echo "$s" | field '["recording"]')" = 2 ]
nfua_check $? "... with the device counts (3 / 2), read from the stand-in" "$s"
python3 run.py --get theme | grep -qx '"follow"'; nfua_check $? "--get theme: follow"
python3 run.py --get enable_event_sounds | grep -qx 'true'; nfua_check $? "--get enable_event_sounds: true"
python3 run.py --get sound_scheme | grep -qx '"nfua-default"'; nfua_check $? "--get sound_scheme: nfua-default"
python3 run.py --status --json | grep -q '"enable_event_sounds"'; nfua_check $? "--status --json exposes enable_event_sounds"
for ev in empty_trash "Empty Trash" empty_recycle_bin notification Notification error Error exclamation Exclamation device_connect "Device Connect" device_disconnect "Device Disconnect"; do
    python3 run.py --play "$ev" --wait; nfua_check $? "--play $ev exits 0"
done
grep -q "message.wav" "$FAKE/sound.calls" && grep -q "trash-empty.wav" "$FAKE/sound.calls" && grep -q "dialog-error.wav" "$FAKE/sound.calls"
nfua_check $? "--play mapped labels & IDs to WAVs"
python3 run.py --set enable_event_sounds=false >/dev/null; nfua_check $? "--set enable_event_sounds=false"
n_before=$(wc -l < "$FAKE/sound.calls")
python3 run.py --play notification --wait; nfua_check $? "--play while disabled exits 0 silently"
[ "$(wc -l < "$FAKE/sound.calls")" = "$n_before" ]; nfua_check $? "... played nothing while disabled"
python3 run.py --set enable_event_sounds=true >/dev/null
python3 run.py --set sound_scheme=none >/dev/null
python3 run.py --play error --wait; nfua_check $? "--play under No Sounds exits 0 silently"
[ "$(wc -l < "$FAKE/sound.calls")" = "$n_before" ]; nfua_check $? "... played nothing under No Sounds"
python3 run.py --set sound_scheme=nfua-default >/dev/null
python3 run.py --play >/dev/null 2>&1; nfua_check $([ $? = 2 ]; echo $?) "--play without event: exit 2"
python3 run.py --set theme=purple >/dev/null 2>&1; nfua_check $([ $? = 1 ]; echo $?) "--set theme=purple refused (exit 1)"
python3 run.py --bogus >/dev/null 2>&1; nfua_check $([ $? = 2 ]; echo $?) "unknown option: exit 2"
python3 run.py --tab nowhere >/dev/null 2>&1; nfua_check $([ $? = 2 ]; echo $?) "--tab unknown: exit 2"
out=$(python3 run.py --list); nfua_check $? "--list exits 0"
echo "$out" | grep -q "MON27Q .*Ready" && echo "$out" | grep -q "Front Microphone .*Not plugged in"
nfua_check $? "--list shows titles and states" "$out"

python3 run.py --tab recording >"$FAKE/app.log" 2>&1 &
PID=$!
wait_for '[ "$(st | field "[\"running\"]")" = True ]'; nfua_check $? "started: --status says running"
s=$(st)
[ "$(echo "$s" | field '["pid"]')" = "$PID" ] && [ "$(echo "$s" | field '["tab"]')" = recording ]
nfua_check $? "--status: pid, opened on the Recording tab" "$s"
wait_for '[ "$(st | field "[\"subscribed\"]")" = True ]'; nfua_check $? "pactl subscribe runs while open"
timeout 10 python3 run.py; nfua_check $? "a second start exits 0 (hands over)"
n=0; for p in $(pgrep -f "python3 run.py"); do
    [ "$(readlink /proc/$p/cwd)" = "$PWD" ] && tr '\0' '\n' </proc/$p/environ | grep -qx "DISPLAY=$DISPLAY" && n=$((n+1)); done
[ "$n" = 1 ]; nfua_check $? "... no second window process" "$n"
python3 run.py --tab sounds; nfua_check $? "--tab sounds to the open dialog"
wait_for '[ "$(st | field "[\"tab\"]")" = sounds ]'; nfua_check $? "... switched to Sounds"
python3 run.py mmsys.cpl; nfua_check $? "mmsys.cpl (Run box form) exits 0"
python3 run.py --device "MON27Q"; nfua_check $? "--device by title"
wait_for 'st | field "[\"props_open\"]" | grep -q "hdmi-stereo"'; nfua_check $? "... its Properties are open"
python3 run.py --device "no such thing" 2>/dev/null; nfua_check $([ $? = 1 ]; echo $?) "--device unknown: exit 1"
python3 run.py --set theme=light >/dev/null; nfua_check $? "--set theme=light while open"
wait_for '[ "$(st | field "[\"theme\"]")" = light ]'; nfua_check $? "... the dialog is light"
python3 run.py --set theme=follow >/dev/null
children() { local out="" p; for p in $(pgrep -P $PID); do out="$out $p"; done; echo $out; }
kids=$(children)
[ -n "$kids" ]; nfua_check $? "the dialog has child processes while open (subscribe / meters)" "$kids"
python3 run.py --quit; nfua_check $? "--quit exits 0"
wait_for '! kill -0 $PID 2>/dev/null'; nfua_check $? "... the dialog process ends"
gone=1; for p in $kids; do kill -0 $p 2>/dev/null && gone=0; done
[ $gone = 1 ]; nfua_check $? "... and none of its children is left (no wake-ups once closed)" "$kids"
[ "$(st | field '["running"]')" = False ]; nfua_check $? "--status: not running again"

python3 run.py --device Microphone >>"$FAKE/app.log" 2>&1 &
PID=$!
wait_for 'st | field "[\"props_open\"]" | grep -q "alsa_input.usb"'; nfua_check $? "--device when not running: starts with that Properties open"
python3 run.py --quit
wait_for '! kill -0 $PID 2>/dev/null'; nfua_check $? "... and quits"
! grep -v '^pactl\|^parec\|^paplay' "$FAKE/sound.calls" | grep -q .; nfua_check $? "every call went to a stand-in"
! grep -E "set-|load-module|unload-module" "$FAKE/sound.calls" | grep -q .; nfua_check $? "no change was made (no user clicks here)"
! grep -qi "traceback" "$FAKE/app.log"; nfua_check $? "no traceback in the app log" "$(tail -5 "$FAKE/app.log")"
nfua_summary
