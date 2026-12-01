#!/bin/bash
# Inside nfua_hidden: the private xfconfd + the hidden X server are the live sources. Nothing
# here reaches the real session (private bus, private screen, throwaway HOME).
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. tests/lib.sh
SHOTS=${NFUA_KEYBINDER_SHOTS:-$W/shots}
mkdir -p "$SHOTS"
case "$DISPLAY" in :[0-9]|:[0-9][0-9]|:[0-9].*|:[0-9][0-9].*|"") echo "FAIL not a hidden screen: $DISPLAY"; exit 1;; esac

q() { xfconf-query -c xfce4-keyboard-shortcuts "$@"; }
q -p /commands/custom/override -n -t bool -s true
q -p '/commands/custom/<Alt>k' -n -t string -s '/usr/games/gamelauncher'
q -p '/commands/custom/<Super>space' -n -t string -s ''
q -p '/commands/custom/Menu' -n -t string -s 'notes-app --quick'
q -p '/commands/custom/XF86AudioMute' -n -t string -s 'nfua-osd volume mute'
q -p '/xfwm4/custom/override' -n -t bool -s true
q -p '/xfwm4/custom/<Super>Left' -n -t string -s tile_left_key
setxkbmap -display "$DISPLAY" -layout us,ua -option '' -option caps:menu || echo "FAIL setxkbmap on the hidden screen"

out=$(NFUA_KEYBINDER_XFCONF=query python3 run.py --list --json 2>"$W/list.err")
echo "$out" > "$W/list.json"
python3 tests/check_live.py "$W/list.json"

# the window on the hidden screen at 2x, Alt layer, A key selected
python3 run.py --layer alt --key AC02 >"$W/window.log" 2>&1 &
pid=$!
wid=""
for _ in $(seq 1 100); do
    wid=$(xdotool search --name '^Key Binder$' 2>/dev/null | head -1)
    [ -n "$wid" ] && break
    sleep 0.1
done
test -n "$wid"; nfua_check $? "window appears"
if [ -n "$wid" ]; then
    nfua_wait_painted "$wid" 10 && echo "PASS window painted" || echo "FAIL window painted"
    sleep 0.5
    nfua_shot "$SHOTS/hidden-window.png" && echo "PASS screen shot $SHOTS/hidden-window.png" || echo "FAIL screen shot"
    nfua_shot "$SHOTS/hidden-window-only.png" "$wid" >/dev/null 2>&1
fi
kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
grep -q Traceback "$W/window.log" && { echo "FAIL window log has a traceback"; cat "$W/window.log"; }
true
