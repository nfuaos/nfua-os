#!/bin/bash
# install.py in the throwaway home of nfua_hidden only (fenced): install, status, run the launcher, undo.
[ -n "$W" ] && case "$HOME" in "$W"/*) ;; *) echo "FAIL not in a sandbox home"; exit 1;; esac || { echo "FAIL no harness"; exit 1; }
export NFUA_COMMON_INSTALL_FENCE="$HOME"
pass=0; fail=0
ok() { if [ "$1" = 0 ]; then echo "PASS $2"; pass=$((pass+1)); else echo "FAIL $2"; fail=$((fail+1)); fi; }
mkdir -p "$HOME/.local/share/nfua/sticky/notes"
echo '{"id": "0123456789abcdef", "text": "keep"}' > "$HOME/.local/share/nfua/sticky/notes/0123456789abcdef.json"
python3 install.py > "$W/inst.txt" 2>&1; ok $? "install.py installs ($(tail -1 "$W/inst.txt"))"
[ -x "$HOME/.local/bin/nfua-sticky" ]; ok $? "the launcher is in ~/.local/bin"
grep -q "NFUA_COMMON=$NFUA_COMMON" "$HOME/.local/bin/nfua-sticky"; ok $? "a library given by \$NFUA_COMMON is written into the launcher"
D="$HOME/.local/share/applications/nfua-sticky.desktop"
grep -q '^Name=Sticky Notes$' "$D"; ok $? "the menu entry"
grep -q 'nfua-sticky --new$' "$D" && grep -q 'nfua-sticky --notes$' "$D"; ok $? "its actions New note / Notes list"
[ -s "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-sticky.png" ]; ok $? "the icon is drawn from its slot"
A="$HOME/.config/autostart/nfua-sticky.desktop"
grep -q 'nfua-sticky --restore$' "$A"; ok $? "the sign-in step reopens the notes"
python3 install.py --status > /dev/null; ok $? "--status says installed"
out=$("$HOME/.local/bin/nfua-sticky" --version); ok $? "the launcher runs the program"
[ "${out%% *}" = "nfua-sticky" ]; ok $? "it is Sticky Notes ($out)"
python3 install.py --undo > /dev/null 2>&1; ok $? "--undo"
[ ! -e "$HOME/.local/bin/nfua-sticky" ] && [ ! -e "$D" ] && [ ! -e "$A" ]; ok $? "--undo removed launcher, menu entry and sign-in step"
[ -s "$HOME/.local/share/nfua/sticky/notes/0123456789abcdef.json" ]; ok $? "--undo leaves the notes alone"
python3 install.py --status > /dev/null; [ $? = 1 ]; ok $? "--status says not installed"
echo "install: $pass passed, $fail failed"
[ "$fail" = 0 ]
