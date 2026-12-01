#!/bin/bash
# install.py in the throwaway home of nfua_hidden only (fenced): install, status, run the launcher, undo.
[ -n "$W" ] && case "$HOME" in "$W"/*) ;; *) echo "FAIL not in a sandbox home"; exit 1;; esac || { echo "FAIL no harness"; exit 1; }
export NFUA_COMMON_INSTALL_FENCE="$HOME"
pass=0; fail=0
ok() { if [ "$1" = 0 ]; then echo "PASS $2"; pass=$((pass+1)); else echo "FAIL $2"; fail=$((fail+1)); fi; }
! grep -n '"Claude"' install.py; ok $? "install.py names no folder layout (the library is found through nfua_studio.wire)"
python3 install.py > "$W/inst.txt" 2>&1; ok $? "install.py installs ($(tail -1 "$W/inst.txt"))"
grep -q "NFUA_COMMON=$NFUA_COMMON" "$HOME/.local/bin/nfua-studio"; ok $? "a library given by \$NFUA_COMMON is written into the launcher"
[ -x "$HOME/.local/bin/nfua-studio" ]; ok $? "the launcher is in ~/.local/bin"
D="$HOME/.local/share/applications/nfua-studio.desktop"
grep -q '^Name=NFUA Studio$' "$D"; ok $? "the menu entry"
[ -s "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-studio.png" ]; ok $? "the icon is drawn from its slot"
python3 install.py --status > /dev/null; ok $? "--status says installed"
out=$("$HOME/.local/bin/nfua-studio" --version); ok $? "the launcher runs the program"
[ "${out%% *}" = "nfua-studio" ]; ok $? "it is NFUA Studio ($out)"
python3 install.py --undo > /dev/null 2>&1; ok $? "--undo"
[ ! -e "$HOME/.local/bin/nfua-studio" ] && [ ! -e "$D" ]; ok $? "--undo removed launcher and menu entry"
[ ! -e "$HOME/.config/nfua/studio/install-state.json" ]; ok $? "--undo left no state file"
python3 install.py --status > /dev/null; [ $? = 1 ]; ok $? "--status says not installed"
echo "install: $pass passed, $fail failed"
[ "$fail" = 0 ]
