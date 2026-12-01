#!/bin/bash
# install.py / --status / --undo in the throwaway HOME of nfua_hidden (never the real HOME).
set -u
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
case "$HOME" in "$(getent passwd "$(id -u)" | cut -d: -f6)"|"") echo "FAIL real HOME"; exit 1;; esac
real="$(getent passwd "$(id -u)" | cut -d: -f6)/.local/share/applications/nfua-devices.desktop"
before=$(stat -c %Y "$real" 2>/dev/null || echo absent)
python3 install.py >/dev/null; nfua_check $? "install.py exits 0"
[ -x "$HOME/.local/bin/nfua-devices" ]; nfua_check $? "launcher installed"
d="$HOME/.local/share/applications/nfua-devices.desktop"
grep -q "^Name=Devices and Printers" "$d" && grep -q -- "--printers" "$d"; nfua_check $? "desktop entry with the Printers action"
[ -s "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-devices.png" ]; nfua_check $? "48 px icon"
python3 tests/icon_colour.py "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-devices.png"
nfua_check $? "the installed icon is drawn in the accent colour (M-52)"
a="$HOME/.config/autostart/nfua-devices-watch.desktop"
grep -q "^Exec=$HOME/.local/bin/nfua-devices --watch$" "$a"; nfua_check $? "printer watcher autostart entry"
"$HOME/.local/bin/nfua-devices" --status | grep -q '"running": false'; nfua_check $? "launcher runs --status"
python3 install.py --status | grep -q "nfua-devices.desktop"; nfua_check $? "--status lists the files"
python3 install.py --undo >/dev/null; nfua_check $? "--undo exits 0"
[ ! -e "$HOME/.local/bin/nfua-devices" ] && [ ! -e "$d" ] && [ ! -e "$a" ] && [ ! -e "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-devices.png" ]
nfua_check $? "--undo removes it all"
[ "$before" = "$(stat -c %Y "$real" 2>/dev/null || echo absent)" ]; nfua_check $? "the real desktop file is untouched"
nfua_summary
