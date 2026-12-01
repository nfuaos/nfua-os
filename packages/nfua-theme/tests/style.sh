#!/bin/bash
# tests/style.sh [workdir]: title bar styles + rounded corners (make_theme.py --set/--apply/--reset)
# on a private 4K Xvfb with its own xfwm4 and a green desktop behind the windows. Never uses :0.
cd "$(dirname "$(realpath "$0")")/.." || exit 1
W=${1:-$(mktemp -d)}; mkdir -p "$W"; ROOT=$PWD
export NFUA_FRAMES_SETTINGS=$W/settings.json NFUA_FRAMES_BUILD=$W/build; unset WIN10FRAMES_SETTINGS WIN10FRAMES_BUILD
python3 make_theme.py >/dev/null || exit 1
# settings folder move (no display): old ~/.config/win10frames is read, the first write goes to
# ~/.config/nfua/frames (copied once, the old file stays)
python3 "$ROOT/tests/style.py" --migration "$W/mig" || MIGFAIL=1
source tests/env.sh "$W" || exit 1
xsetroot -solid '#22aa44'
python3 "$ROOT/tests/win.py" "Second window" 400 1100 1400 300 folder 2>/dev/null & echo $! >> "$W/pids"; sleep 1
python3 "$ROOT/tests/win.py" "Task Manager" 400 300 1400 400 utilities-system-monitor 2>/dev/null & export MAIN_WIN_PID=$!; echo $! >> "$W/pids"
sleep 2
python3 "$ROOT/tests/style.py" "$W"; rc=$?
"$ROOT/tests/stop.sh" "$W"
[ -z "$MIGFAIL" ] || rc=1
echo "pictures in $W"; exit $rc
