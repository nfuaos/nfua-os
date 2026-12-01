#!/bin/bash
# install.py in the throwaway home of nfua_hidden only (fenced): install, status, run the launcher, undo.
[ -n "$W" ] && case "$HOME" in "$W"/*) ;; *) echo "FAIL not in a sandbox home"; exit 1;; esac || { echo "FAIL no harness"; exit 1; }
export NFUA_COMMON_INSTALL_FENCE="$HOME"
pass=0; fail=0
ok() { if [ "$1" = 0 ]; then echo "PASS $2"; pass=$((pass+1)); else echo "FAIL $2"; fail=$((fail+1)); fi; }
! grep -n '"Claude"' install.py; ok $? "install.py names no folder layout (the library is found through nfua_import.wire)"
python3 install.py > "$W/inst.txt" 2>&1; ok $? "install.py installs ($(tail -1 "$W/inst.txt"))"
[ -x "$HOME/.local/bin/nfua-import" ]; ok $? "the launcher is in ~/.local/bin"
D="$HOME/.local/share/applications/nfua-import.desktop"
grep -q '^Name=Import photos and videos$' "$D"; ok $? "the menu entry"
grep -q '^MimeType=x-content/image-dcf;$' "$D"; ok $? "offered for camera folders (x-content/image-dcf)"
grep -q '^Exec=.*nfua-import %u$' "$D"; ok $? "a device URI is passed on (%u)"
[ -s "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-import.png" ]; ok $? "the icon is drawn from its slot"
python3 install.py --status > /dev/null; ok $? "--status says installed"
out=$("$HOME/.local/bin/nfua-import" --version); ok $? "the launcher runs the program"
[ "${out%% *}" = "nfua-import" ]; ok $? "it is Import photos and videos ($out)"
python3 install.py --undo > /dev/null 2>&1; ok $? "--undo"
[ ! -e "$HOME/.local/bin/nfua-import" ] && [ ! -e "$D" ]; ok $? "--undo removed launcher and menu entry"
[ ! -e "$HOME/.config/nfua/import/install-state.json" ]; ok $? "--undo left no state file"
python3 install.py --status > /dev/null; [ $? = 1 ]; ok $? "--status says not installed"
echo "install: $pass passed, $fail failed"
[ "$fail" = 0 ]
