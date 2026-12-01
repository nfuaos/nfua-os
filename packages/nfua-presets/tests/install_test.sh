#!/bin/bash
# install.py in the throwaway home of nfua_hidden only (fenced): install, the desktop hook through a
# stand-in Desktop (with and without --set), status, the launcher, exact undo.
[ -n "$W" ] && case "$HOME" in "$W"/*) ;; *) echo "FAIL not in a sandbox home"; exit 1;; esac || { echo "FAIL no harness"; exit 1; }
export NFUA_COMMON_INSTALL_FENCE="$HOME" NFUA_PRESETS_FENCE="$HOME"
pass=0; fail=0
ok() { if [ "$1" = 0 ]; then echo "PASS $2"; pass=$((pass+1)); else echo "FAIL $2"; fail=$((fail+1)); fi; }
desk() {   # a stand-in Desktop in the sandbox's ~/.local/bin; $1 = has --set (True/False)
    python3 -c "import sys; sys.path.insert(0, 'tests'); import standins, os
standins.standin(os.environ['HOME'], os.environ['HOME'], 'nfua-desktop', dict(standins.INITIAL['nfua-desktop'], has_set=$1))"
    rm -f "$HOME/nfua-desktop.json"
}
mc() { python3 -c "import json, os; print(json.load(open(os.environ['HOME'] + '/nfua-desktop.json')).get('middle_click'))" 2>/dev/null; }
! grep -n '"Claude"' install.py; ok $? "install.py names no folder layout"
desk True
python3 install.py > "$W/inst.txt" 2>&1; ok $? "install.py installs ($(tail -1 "$W/inst.txt"))"
B="$HOME/.local/bin/nfua-presets"
[ -x "$B" ]; ok $? "the launcher is in ~/.local/bin"
D="$HOME/.local/share/applications/nfua-presets.desktop"
grep -q '^Name=Performance Presets$' "$D"; ok $? "the menu entry"
grep -q 'nfua-presets --wheel' "$D"; ok $? "its action: Show the wheel"
grep -q "^Exec=$B --daemon" "$HOME/.config/autostart/nfua-presets.desktop"; ok $? "the wheel starts at sign-in (--daemon)"
[ -s "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-presets.png" ]; ok $? "the icon is drawn from its slot"
[ "$(mc)" = "$B --wheel" ]; ok $? "the desktop's middle click shows the wheel ($(mc))"
python3 install.py > /dev/null 2>&1; ok $? "a second install"
python3 -c "import json, os; d = json.load(open(os.environ['HOME'] + '/.config/nfua/presets/install-desktop.json')); assert d['old'] == 'old-command --x', d"
ok $? "the value from before the first install is kept"
python3 install.py --status > /dev/null; ok $? "--status says installed"
out=$("$B" --version); ok $? "the launcher runs the program ($out)"
python3 install.py --undo > "$W/undo.txt" 2>&1; ok $? "--undo ($(tail -1 "$W/undo.txt"))"
[ "$(mc)" = "old-command --x" ]; ok $? "--undo put the old middle click back"
[ ! -e "$B" ] && [ ! -e "$D" ] && [ ! -e "$HOME/.config/autostart/nfua-presets.desktop" ]; ok $? "--undo removed launcher, menu entry, autostart"
[ ! -e "$HOME/.config/nfua/presets/install-desktop.json" ] && [ ! -e "$HOME/.config/nfua/presets/install-state.json" ]; ok $? "--undo left no state files"
python3 install.py --status > /dev/null; [ $? = 1 ]; ok $? "--status says not installed"

# middle click changed by the user meanwhile: undo leaves it alone
desk True
python3 install.py > /dev/null 2>&1
python3 -c "import json, os; p = os.environ['HOME'] + '/nfua-desktop.json'; d = json.load(open(p)); d['middle_click'] = 'mine'; json.dump(d, open(p, 'w'))"
python3 install.py --undo > "$W/undo2.txt" 2>&1
[ "$(mc)" = "mine" ] && grep -q "left alone" "$W/undo2.txt"; ok $? "a middle click the user changed since is left alone"

# middle click started empty ("") -> --undo puts "" back cleanly (Handover #7)
desk True
python3 -c "import json, os; json.dump({'has_set': True, 'middle_click': ''}, open(os.environ['HOME'] + '/nfua-desktop.json', 'w'))"
python3 install.py > /dev/null 2>&1; ok $? "install when middle_click started empty"
python3 -c "import json, os; d = json.load(open(os.environ['HOME'] + '/.config/nfua/presets/install-desktop.json')); assert d['old'] == '', d"
ok $? "empty old middle_click recorded"
[ "$(mc)" = "$B --wheel" ]; ok $? "middle_click hooked when it started empty"
python3 install.py --undo > "$W/undo_empty.txt" 2>&1; ok $? "--undo when middle_click started empty"
[ "$(mc)" = "" ] && grep -q "back to ''" "$W/undo_empty.txt"; ok $? "--undo restores empty middle_click cleanly ($(mc))"

# middle click started as the fresh-user default ("nfua-presets --wheel") -> --undo puts it back
desk True
python3 -c "import json, os; json.dump({'has_set': True, 'middle_click': 'nfua-presets --wheel'}, open(os.environ['HOME'] + '/nfua-desktop.json', 'w'))"
python3 install.py > "$W/inst_wheel.txt" 2>&1; ok $? "install on fresh user with default middle_click"
python3 -c "import json, os; d = json.load(open(os.environ['HOME'] + '/.config/nfua/presets/install-desktop.json')); assert d['old'] == 'nfua-presets --wheel', d"
ok $? "fresh-user default middle_click recorded in install-desktop.json"
[ "$(mc)" = "$B --wheel" ]; ok $? "middle_click hooked on fresh user"
python3 install.py --undo > "$W/undo_wheel.txt" 2>&1; ok $? "--undo on fresh user with default middle_click"
[ "$(mc)" = "nfua-presets --wheel" ] && grep -q "back to 'nfua-presets --wheel'" "$W/undo_wheel.txt"; ok $? "--undo restores fresh-user default middle_click ($(mc))"
[ ! -e "$HOME/.config/nfua/presets/install-desktop.json" ] && [ ! -e "$HOME/.config/nfua/presets/install-state.json" ]; ok $? "--undo on fresh user removes state files"

# middle click absent from desktop state, and install-desktop.json old=None -> --undo restores "" cleanly
desk True
python3 -c "import json, os; json.dump({'has_set': True}, open(os.environ['HOME'] + '/nfua-desktop.json', 'w'))"
python3 install.py > /dev/null 2>&1; ok $? "install when middle_click key is absent"
python3 -c "import json, os; p = os.environ['HOME'] + '/.config/nfua/presets/install-desktop.json'; d = json.load(open(p)); d['old'] = None; json.dump(d, open(p, 'w'))"
python3 install.py --undo > "$W/undo_none.txt" 2>&1; ok $? "--undo when recorded old middle_click is None"
[ "$(mc)" = "" ] && grep -q "back to ''" "$W/undo_none.txt"; ok $? "--undo restores absent/None old middle_click to '' ($(mc))"
[ ! -e "$HOME/.config/nfua/presets/install-desktop.json" ]; ok $? "--undo removes install-desktop.json after None old"

# a Desktop without --set
desk False
python3 install.py > "$W/inst3.txt" 2>&1; ok $? "install with a Desktop that has no --set still works"
grep -q "has no --get / --set middle_click" "$W/inst3.txt"; ok $? "and says the middle click is not hooked"
[ ! -e "$HOME/.config/nfua/presets/install-desktop.json" ]; ok $? "nothing recorded for the desktop"
python3 install.py --undo > /dev/null 2>&1; ok $? "--undo"
python3 install.py --no-desktop-hook > "$W/inst4.txt" 2>&1; ok $? "--no-desktop-hook"
! grep -q "middle click" "$W/inst4.txt"; ok $? "--no-desktop-hook does not ask the Desktop"
python3 install.py --undo > /dev/null 2>&1
echo "install: $pass passed, $fail failed"
[ "$fail" = 0 ]
