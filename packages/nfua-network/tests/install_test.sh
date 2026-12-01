#!/bin/bash
# install.py in the throwaway home of nfua_hidden only (fenced): install, status, run the launcher, undo.
[ -n "$W" ] && case "$HOME" in "$W"/*) ;; *) echo "FAIL not in a sandbox home"; exit 1;; esac || { echo "FAIL no harness"; exit 1; }
export NFUA_COMMON_INSTALL_FENCE="$HOME"
pass=0; fail=0
ok() { if [ "$1" = 0 ]; then echo "PASS $2"; pass=$((pass+1)); else echo "FAIL $2"; fail=$((fail+1)); fi; }
python3 -c 'import sys; from nfua_common import brand; r = brand.scan_paths(".", ["install.py"], brand.load(local=False)); sys.exit(0 if r["clean"] and r["personal_clean"] else 1)'
ok $? "install.py passes brand & personal check (no folder layout hardcodes)"
python3 install.py > "$W/inst.txt" 2>&1; ok $? "install.py installs"
# install.py writes NFUA_COMMON into the launcher only when it points away from the documented spot
# (nfua_network.wire.DEFAULT); a run against the library in that spot gets a launcher without it
DEFLIB=$(python3 -c 'import os,sys; sys.path.insert(0, "."); from nfua_network import wire; print(os.path.realpath(wire.DEFAULT))')
if [ -n "$NFUA_COMMON" ] && [ "$(realpath "$NFUA_COMMON")" != "$DEFLIB" ]; then
    grep -q "NFUA_COMMON=$NFUA_COMMON" "$HOME/.local/bin/nfua-network"; ok $? "a library given by \$NFUA_COMMON is written into the launcher"
else
    ! grep -q "NFUA_COMMON=" "$HOME/.local/bin/nfua-network"; ok $? "the library in its documented spot is not written into the launcher"
fi
[ -x "$HOME/.local/bin/nfua-network" ]; ok $? "the launcher is in ~/.local/bin"
grep -q '^Name=Network Settings$' "$HOME/.local/share/applications/nfua-network.desktop"; ok $? "the menu entry"
grep -q 'nfua-network --page adapters' "$HOME/.local/share/applications/nfua-network.desktop"; ok $? "its Network Connections action"
for z in 16 22 24 32 48 64 128 256 512; do
    cmp -s "assets/icons/nfua-network-center-${z}.png" "$HOME/.local/share/icons/hicolor/${z}x${z}/apps/nfua-network.png"
    ok $? "${z}x${z} hicolor icon matches bundled asset"
done
grep -q 'nfua-network --agent$' "$HOME/.config/autostart/nfua-network-agent.desktop"; ok $? "the password agent's autostart entry"
python3 install.py --status > /dev/null; ok $? "--status says installed"
out=$(NFUA_NETWORK_TEST_BUS= "$HOME/.local/bin/nfua-network" --version); ok $? "the launcher runs the program"
[ "${out%% *}" = "Network" ]; ok $? "it is Network Settings ($out)"
python3 install.py --undo > /dev/null 2>&1; ok $? "--undo"
[ ! -e "$HOME/.local/bin/nfua-network" ] && [ ! -e "$HOME/.local/share/applications/nfua-network.desktop" ]
ok $? "--undo removed launcher and menu entry"
for z in 16 22 24 32 48 64 128 256 512; do
    [ ! -e "$HOME/.local/share/icons/hicolor/${z}x${z}/apps/nfua-network.png" ]
    ok $? "--undo removed ${z}x${z} icon"
done
[ ! -e "$HOME/.config/autostart/nfua-network-agent.desktop" ]; ok $? "--undo removed the agent's autostart entry"
[ ! -e "$HOME/.config/nfua/network/install-state.json" ]; ok $? "--undo left no state file"
[ ! -e "$HOME/.config/nfua/network/app-icon.json" ]; ok $? "--undo left no app icon stamp"
echo "install: $pass passed, $fail failed"
[ "$fail" = 0 ]
