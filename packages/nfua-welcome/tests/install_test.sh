#!/bin/bash
# install.py in the throwaway home of nfua_hidden only (fenced): fresh desktop vs set-up desktop,
# status, the launcher, the first-sign-in fast exit, undo.
[ -n "$W" ] && case "$HOME" in "$W"/*) ;; *) echo "FAIL not in a sandbox home"; exit 1;; esac || { echo "FAIL no harness"; exit 1; }
export NFUA_COMMON_INSTALL_FENCE="$HOME" NFUA_WELCOME_FENCE="$W"
unset $(env | grep -oE '^(CLAUDE|ANTIGRAVITY_|AGY_)[A-Za-z0-9_]*')
pass=0; fail=0
ok() { if [ "$1" = 0 ]; then echo "PASS $2"; pass=$((pass+1)); else echo "FAIL $2"; fail=$((fail+1)); fi; }
M="$HOME/.config/nfua/welcome/done"
A="$HOME/.config/autostart/nfua-welcome.desktop"
D="$HOME/.local/share/applications/nfua-welcome.desktop"
! grep -n '"Claude"' install.py; ok $? "install.py names no folder layout"
# 1. a fresh desktop: no marker, Welcome will show
python3 install.py > "$W/inst.txt" 2>&1; ok $? "install.py installs on a fresh desktop ($(tail -1 "$W/inst.txt"))"
[ -x "$HOME/.local/bin/nfua-welcome" ]; ok $? "the launcher is in ~/.local/bin"
grep -q '^Name=Welcome$' "$D"; ok $? "the menu entry"
grep -q "^Exec=$HOME/.local/bin/nfua-welcome --first-sign-in$" "$A"; ok $? "the autostart entry runs --first-sign-in"
grep -q '^OnlyShowIn=XFCE;$' "$A" && grep -q '^NoDisplay=true$' "$A"; ok $? "the autostart entry has the house keys"
[ -s "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-welcome.png" ]; ok $? "the icon is drawn from its slot"
[ ! -e "$M" ]; ok $? "fresh desktop: no marker (Welcome shows at the first sign-in)"
python3 install.py --status > "$W/st.txt"; ok $? "--status says installed"
grep -q "^marker     none" "$W/st.txt"; ok $? "--status names the missing marker"
out=$("$HOME/.local/bin/nfua-welcome" --version); ok $? "the launcher runs the program ($out)"
python3 install.py --undo > /dev/null 2>&1; ok $? "--undo"
[ ! -e "$HOME/.local/bin/nfua-welcome" ] && [ ! -e "$D" ] && [ ! -e "$A" ]; ok $? "--undo removed launcher, menu and autostart entries"
# 2. a desktop that is already set up: the marker is written at install time
mkdir -p "$HOME/.config/nfua/studio" "$HOME/.config/nfua/backup"
python3 install.py > "$W/inst2.txt" 2>&1; ok $? "install.py on a set-up desktop"
grep -q "already set up (2 NFUA settings folders)" "$W/inst2.txt"; ok $? "it says why Welcome will not pop up"
python3 -c "import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d['how']=='installed' and d['existing']==['backup','studio'] else 1)" "$M"
ok $? "the marker says installed, with the folders it saw"
t0=$(date +%s%N); "$HOME/.local/bin/nfua-welcome" --first-sign-in; rc=$?; t1=$(date +%s%N)
[ $rc = 0 ]; ok $? "--first-sign-in through the launcher exits 0 ($(( (t1-t0)/1000000 )) ms)"
[ $(( (t1-t0)/1000000 )) -lt 1000 ]; ok $? "and quickly (under 1 s)"
python3 install.py --undo > /dev/null 2>&1; ok $? "--undo again"
[ -e "$M" ]; ok $? "--undo keeps the user's marker"
[ ! -e "$HOME/.config/nfua/welcome/install-state.json" ]; ok $? "--undo left no state file"
python3 install.py --status > /dev/null; [ $? = 1 ]; ok $? "--status says not installed"
echo "install: $pass passed, $fail failed"
[ "$fail" = 0 ]
