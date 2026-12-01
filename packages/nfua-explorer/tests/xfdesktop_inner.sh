#!/bin/bash
# Runs inside xfdesktop_test.sh's hidden session (nfua_hidden).
set -u
names() { for w in $(xdotool search --onlyvisible --class nfua-explorer 2>/dev/null); do xdotool getwindowname "$w"; done; }
grab() { python3 -c "
import os; os.environ['QT_QPA_PLATFORM']='xcb'
from PyQt6.QtWidgets import QApplication
a=QApplication([]); a.primaryScreen().grabWindow(0).save('$OUTD/$1.png')" 2>/dev/null; }
dbus-monitor --session "type='method_call',interface='org.xfce.FileManager'" "type='method_call',interface='org.xfce.Trash'" "type='method_call',interface='org.freedesktop.FileManager1'" > $OUTD/calls.txt 2>/dev/null &
touch $XDG_CACHE_HOME/win10explorer-dnd-trace      # xfwm4 (compositor off) is the harness's
xfdesktop >/dev/null 2>&1 & sleep 4; grab desk
# 1. Trash icon double-click
xdotool mousemove 126 520 click --repeat 2 --delay 80 1; sleep 4
echo "after trash double-click: $(names | tr '\n' '|')"
grab trash
# 2. Explorer window on ~/target at the right, then drag drag.txt into it
gdbus call --session --dest org.freedesktop.FileManager1 --object-path /org/freedesktop/FileManager1 --method org.freedesktop.FileManager1.ShowFolders "['file://$HOME/target']" "" >/dev/null
for i in $(seq 40); do W=$(xdotool search --onlyvisible --name '^target' | head -1); [ -n "$W" ] && break; sleep 0.2; done
echo "windows now: $(names | tr '\n' '|') W=$W"
[ -z "$W" ] && exit 1
xdotool windowmove $W 1200 200 windowsize $W 1800 1200; sleep 1
grab before-drag
xdotool mousemove 126 1600 mousedown 1 sleep 0.3 mousemove 180 1560 sleep 0.2 mousemove 600 1200 sleep 0.2 mousemove 1800 800 sleep 0.3 mousemove 2000 900 sleep 0.5
grab during-drag
xdotool mouseup 1; sleep 3
grab after-drag
cp $XDG_CACHE_HOME/win10explorer-dnd-trace.log $OUTD/ 2>/dev/null; echo "target: $(ls $HOME/target | tr '\n' ' ')  desktop: $(ls $HOME/Desktop | tr '\n' ' ')"
