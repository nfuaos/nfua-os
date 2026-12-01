#!/bin/bash
# install.py in the throwaway home of nfua_hidden only (fenced): install, status, run the launcher, undo.
[ -n "$W" ] && case "$HOME" in "$W"/*) ;; *) echo "FAIL not in a sandbox home"; exit 1;; esac || { echo "FAIL no harness"; exit 1; }
export NFUA_COMMON_INSTALL_FENCE="$HOME"
pass=0; fail=0
ok() { if [ "$1" = 0 ]; then echo "PASS $2"; pass=$((pass+1)); else echo "FAIL $2"; fail=$((fail+1)); fi; }
! grep -n '"Claude"' install.py; ok $? "install.py names no folder layout (the library is found through nfua_phonelink.wire)"
python3 install.py > "$W/inst.txt" 2>&1; ok $? "install.py installs ($(tail -1 "$W/inst.txt"))"
[ -x "$HOME/.local/bin/nfua-phonelink" ]; ok $? "the launcher is in ~/.local/bin"
D="$HOME/.local/share/applications/nfua-phonelink.desktop"
grep -q '^Name=Phone Link$' "$D"; ok $? "the menu entry"
grep -q '^Exec=.*/nfua-phonelink$' "$D"; ok $? "the menu entry opens the window"
A="$HOME/.config/autostart/nfua-phonelink-daemon.desktop"
grep -q '^Exec=.*/nfua-phonelink --start$' "$A"; ok $? "autostart starts the daemon as a unit (--start)"
grep -q '^OnlyShowIn=XFCE;$' "$A" || grep -q '^NoDisplay=true$' "$A"; ok $? "autostart has the house keys"
[ -s "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-phonelink.png" ]; ok $? "the icon is drawn from its slot"
python3 install.py --status > /dev/null; ok $? "--status says installed"
out=$("$HOME/.local/bin/nfua-phonelink" --version); ok $? "the launcher runs the program"
[ "${out%% *}" = "nfua-phonelink" ]; ok $? "it is Phone Link ($out)"
! grep -rqi 'kde' "$D" "$A"; ok $? "no third-party names in the entries"
python3 install.py --undo > /dev/null 2>&1; ok $? "--undo"
[ ! -e "$HOME/.local/bin/nfua-phonelink" ] && [ ! -e "$D" ] && [ ! -e "$A" ]; ok $? "--undo removed launcher, menu and autostart entries"
[ ! -e "$HOME/.config/nfua/phonelink/install-state.json" ]; ok $? "--undo left no state file"
python3 install.py --status > /dev/null; [ $? = 1 ]; ok $? "--status says not installed"
echo "install: $pass passed, $fail failed"
[ "$fail" = 0 ]
