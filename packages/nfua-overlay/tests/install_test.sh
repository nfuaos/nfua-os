#!/bin/bash
# install.py in the throwaway home of nfua_hidden only (fenced): install, status, run the launcher, undo.
[ -n "$W" ] && case "$HOME" in "$W"/*) ;; *) echo "FAIL not in a sandbox home"; exit 1;; esac || { echo "FAIL no harness"; exit 1; }
export NFUA_COMMON_INSTALL_FENCE="$HOME"
pass=0; fail=0
ok() { if [ "$1" = 0 ]; then echo "PASS $2"; pass=$((pass+1)); else echo "FAIL $2"; fail=$((fail+1)); fi; }
! grep -n '"Claude"' install.py; ok $? "install.py names no folder layout"
python3 install.py > "$W/inst.txt" 2>&1; ok $? "install.py installs ($(tail -1 "$W/inst.txt"))"
[ -x build/nfua-overlay-x ]; ok $? "the helper is built"
[ -x "$HOME/.local/bin/nfua-overlay" ]; ok $? "the launcher is in ~/.local/bin"
D="$HOME/.local/share/applications/nfua-overlay.desktop"
grep -q '^Name=NFUA Overlay$' "$D"; ok $? "the menu entry"
grep -q 'nfua-overlay --benchmarks' "$D"; ok $? "its Benchmarks action"
[ -s "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-overlay.png" ]; ok $? "the icon is drawn from its slot"
A="$HOME/.config/autostart/nfua-overlay.desktop"
grep -q 'nfua-overlay --key-helper$' "$A"; ok $? "the sign-in step starts the helper"
! grep -rq 'xfce4-keyboard-shortcuts' "$HOME/.config" 2>/dev/null; ok $? "no desktop shortcut was added (raw keys)"
python3 install.py --status > /dev/null; ok $? "--status says installed"
out=$("$HOME/.local/bin/nfua-overlay" --version); ok $? "the launcher runs the program"
[ "${out%% *}" = "nfua-overlay" ]; ok $? "it is the overlay ($out)"
M="$HOME/.config/MangoHud/MangoHud.conf"; mkdir -p "${M%/*}"; printf 'position=top-right\n' > "$M"
"$HOME/.local/bin/nfua-overlay" --hotkey fps; grep -q 'NFUA Overlay: start' "$M"; ok $? "the FPS key writes our block into MangoHud.conf"
python3 install.py --undo > /dev/null 2>&1; ok $? "--undo"
! grep -q 'NFUA Overlay' "$M" && grep -qx 'position=top-right' "$M"; ok $? "--undo takes our block out, the user's line stays"
[ ! -e "$HOME/.local/bin/nfua-overlay" ] && [ ! -e "$D" ] && [ ! -e "$A" ]; ok $? "--undo removed launcher, menu entry and sign-in step"
[ ! -e "$HOME/.config/nfua/overlay/install-state.json" ]; ok $? "--undo left no state file"
python3 install.py --status > /dev/null; [ $? = 1 ]; ok $? "--status says not installed"
echo "install: $pass passed, $fail failed"
[ "$fail" = 0 ]
