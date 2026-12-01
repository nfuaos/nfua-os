#!/bin/bash
# install.py in the throwaway home of nfua_hidden only (fenced): install, status, run the launcher, undo.
[ -n "$W" ] && case "$HOME" in "$W"/*) ;; *) echo "FAIL not in a sandbox home"; exit 1;; esac || { echo "FAIL no harness"; exit 1; }
export NFUA_COMMON_INSTALL_FENCE="$HOME"
pass=0; fail=0
ok() { if [ "$1" = 0 ]; then echo "PASS $2"; pass=$((pass+1)); else echo "FAIL $2"; fail=$((fail+1)); fi; }
! grep -n '"Claude"' install.py; ok $? "install.py names no folder layout (the library is found through nfua_security.wire)"
python3 install.py > "$W/inst.txt" 2>&1; ok $? "install.py installs ($(tail -1 "$W/inst.txt"))"
[ -x "$HOME/.local/bin/nfua-security" ]; ok $? "the launcher is in ~/.local/bin"
D="$HOME/.local/share/applications/nfua-security.desktop"
grep -q '^Name=NFUA Security$' "$D"; ok $? "the menu entry"
grep -q '^Categories=System;Security;Qt;$' "$D"; ok $? "menu categories"
[ -s "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-security.png" ]; ok $? "the icon is installed from its slot"
for z in 16 24 32 48 64 128 256; do
    cmp -s "$HOME/.local/share/icons/hicolor/${z}x${z}/apps/nfua-security.png" "icons/app/png-full/nfua-sec-c03-gold-bezel-azure-lime_${z}.png"
    ok $? "the ${z} px icon is the user's ${z} px picture, byte for byte"
done
[ ! -e "$HOME/.config/autostart/nfua-security.desktop" ]; ok $? "no autostart (an on-demand app)"
python3 install.py --status > /dev/null; ok $? "--status says installed"
out=$("$HOME/.local/bin/nfua-security" --version); ok $? "the launcher runs the program"
[ "${out%% *}" = "nfua-security" ]; ok $? "it is Security ($out)"
python3 install.py --undo > /dev/null 2>&1; ok $? "--undo"
[ ! -e "$HOME/.local/bin/nfua-security" ] && [ ! -e "$D" ]; ok $? "--undo removed launcher and menu entry"
[ ! -e "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-security.png" ]; ok $? "--undo removed the icon"
[ ! -e "$HOME/.config/nfua/security/install-state.json" ]; ok $? "--undo left no state file"
python3 install.py --status > /dev/null; [ $? = 1 ]; ok $? "--status says not installed"
echo "install: $pass passed, $fail failed"
[ "$fail" = 0 ]
