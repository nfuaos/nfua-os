#!/bin/bash
# install.py inside the harness: throwaway HOME (fenced). Run through nfua_hidden.
# The upgrade path as on the live system: an install under the old name (launcher, menu entry,
# icons, install state in the old settings folder, as the build before the rename made it) first;
# then this install.py runs over it, twice, and --undo; then a fresh account.
set -u
cd "$(dirname "$(realpath "$0")")/.." || exit 2
lib() {
    local d
    for d in "${NFUA_COMMON:-}" "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do
        d=${d%/}
        case "$d" in ""|*-dev) continue;; esac
        [ -f "$d/nfua_common/testing/hidden.sh" ] && { echo "$d"; return; }
    done
}
NFUA_COMMON=$(lib); export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
case "$HOME" in "$REAL_HOME") echo "FAIL real HOME"; exit 1;; esac
export NFUA_COMMON_INSTALL_FENCE="$HOME"
OLD=$(python3 -c "import wire; print((wire.old_names() or [''])[0])")
if [ -z "$OLD" ]; then
    mkdir -p "$W/legacy-apps/nfua-shell"
    printf 'folder nfua-sound legacysound\ncommand nfua-sound legacysound\n' > "$W/legacy-apps/nfua-shell/legacy-names.txt"
    export NFUA_APPS_DIR="$W/legacy-apps"
    OLD=$(python3 -c "import wire; print((wire.old_names() or [''])[0])")
fi
[ -n "$OLD" ]; nfua_check $? "the old name comes from the transition table" "$OLD"
B="$HOME/.local/bin"; A="$HOME/.local/share/applications"; C="${XDG_CONFIG_HOME:-$HOME/.config}"
I="$HOME/.local/share/icons/hicolor"
# the old install as the build before the rename made it (same installer, state in the old folder)
out=$(python3 - "$OLD" "$C/$OLD/install-state.json" "$W/old-run.py" <<'PY' 2>&1
import sys
import wire  # noqa: F401  (finds the library)
from nfua_common import installer
old, state, run = sys.argv[1:]
i = installer.Installer(old, state_file=state)
i.launcher(old, ["/usr/bin/python3", run])
i.desktop_entry(old, Name="Sound", Exec=i.bin(old), Icon=old, StartupWMClass=old,
                Keywords="sound;mmsys.cpl;")
for size in (16, 22, 24, 32, 48, 64, 96, 128, 256):
    i.icon_bytes(old, size, b"old icon %d" % size)
i.finish()
PY
); nfua_check $? "old build installed (old names)" "$out"
[ -x "$B/$OLD" ] && [ -f "$A/$OLD.desktop" ] && [ -f "$C/$OLD/install-state.json" ]
nfua_check $? "... old launcher, menu entry and install state" "$(ls "$B" "$A" "$C" 2>&1)"
n=$(ls "$I"/*/apps/"$OLD".png 2>/dev/null | wc -l); [ "$n" = 9 ]; nfua_check $? "... old icons ($n)"
echo "2026-11-20 marker change" >> "$C/$OLD/changes.log"
echo '{"theme": "light"}' > "$C/$OLD/settings.json"

out=$(python3 install.py 2>&1); nfua_check $? "install.py over the old install exits 0" "$out"
L="$B/nfua-sound"
[ -x "$L" ] && grep -q "$PWD/run.py" "$L"; nfua_check $? "launcher ~/.local/bin/nfua-sound runs this run.py" "$(cat "$L" 2>&1)"
D="$A/nfua-sound.desktop"
grep -q '^Name=Sound$' "$D" && grep -q "^Exec=$L$" "$D" && grep -q '^Icon=nfua-sound$' "$D" && grep -q '^StartupWMClass=nfua-sound$' "$D"
nfua_check $? "nfua-sound.desktop (Name, Exec, Icon, StartupWMClass)" "$(cat "$D" 2>&1)"
grep -q 'mmsys.cpl' "$D"; nfua_check $? ".desktop keyword mmsys.cpl"
! grep -q "^NoDisplay" "$D"; nfua_check $? "the new menu entry is shown"
n=$(ls "$I"/*/apps/nfua-sound.png 2>/dev/null | wc -l); [ "$n" = 9 ]; nfua_check $? "icon in 9 hicolor sizes ($n)"
n=$(ls "$I"/*/apps/"$OLD".png 2>/dev/null | wc -l); [ "$n" = 0 ]; nfua_check $? "the old-name icons are gone ($n)"
[ ! -L "$B/$OLD" ] && grep -q "old-run.py" "$B/$OLD"; nfua_check $? "an old command still there is left alone (not linked, not deleted)" "$(ls -l "$B/$OLD" 2>&1)"
! grep -q "^NoDisplay" "$A/$OLD.desktop" && grep -q "^Exec=$B/$OLD$" "$A/$OLD.desktop"; nfua_check $? "... the old menu entry too (not rewritten)"
N="$C/nfua/sound"
grep -q "marker change" "$N/changes.log" && grep -q light "$N/settings.json" && [ -f "$N/.migrated-from" ]
nfua_check $? "old settings copied to ~/.config/nfua/sound" "$(ls -a "$N" 2>&1)"
[ -f "$N/install-state.json" ]; nfua_check $? "install state in the new folder"
[ ! -e "$C/$OLD" ] && ls -d "$C/$OLD".migrated-* >/dev/null 2>&1 && grep -q "marker change" "$C/$OLD".migrated-*/changes.log
nfua_check $? "the old folder renamed to $OLD.migrated-<date> (kept, not deleted)" "$(ls -d "$C"/* 2>&1)"
python3 install.py --status | grep -q installed; nfua_check $? "--status lists the files"
[ ! -e "$HOME/.config/autostart/nfua-sound.desktop" ]; nfua_check $? "no autostart (not resident)"
"$L" --get theme | grep -qx '"light"'; nfua_check $? "nfua-sound reads the migrated settings"
r=$(python3 -c "import wire; print(wire.migrate())"); [ "$r" = None ]; nfua_check $? "second start: nothing to copy" "$r"
out=$(python3 install.py 2>&1); nfua_check $? "a second install exits 0" "$out"
n=$(ls -d "$C/$OLD"* 2>/dev/null | wc -l); [ "$n" = 1 ]; nfua_check $? "... nothing renamed twice ($n)"
# the live case since wave 2b: the old link and hidden entry were moved out by the coordinator
mkdir -p "$W/moved" && mv "$B/$OLD" "$A/$OLD.desktop" "$W/moved/"
out=$(python3 install.py 2>&1); nfua_check $? "install after the old names were moved out exits 0" "$out"
[ ! -e "$B/$OLD" ] && [ ! -e "$A/$OLD.desktop" ]; nfua_check $? "... the old command and menu entry are not created again"
s=$(python3 install.py --status); ! echo "$s" | grep -q '"missing"' && echo "$s" | grep -q "moved out (old name)"
nfua_check $? "--status: a moved-out old name is not reported missing" "$s"

out=$(python3 install.py --undo 2>&1); nfua_check $? "--undo exits 0" "$out"
[ ! -e "$L" ] && [ ! -e "$D" ]; nfua_check $? "undo: launcher and .desktop removed"
n=$(ls "$I"/*/apps/nfua-sound.png 2>/dev/null | wc -l); [ "$n" = 0 ]; nfua_check $? "undo: icons removed ($n)"
[ ! -e "$B/$OLD" ] && [ ! -e "$A/$OLD.desktop" ]; nfua_check $? "undo: no old command or old menu entry made"
[ -d "$C/$OLD" ] && grep -q "marker change" "$C/$OLD/changes.log" && ! ls -d "$C/$OLD".migrated-* >/dev/null 2>&1
nfua_check $? "undo: the old settings folder is back under its old name" "$(ls -d "$C"/* 2>&1)"
[ ! -e "$N/install-state.json" ]; nfua_check $? "undo: no install state left"

# the copy at start (no install.py run): run.py copies an old folder once and leaves it in place
X="$W/cfg-start"; mkdir -p "$X/$OLD"; echo '{"theme": "dark"}' > "$X/$OLD/settings.json"
r=$(XDG_CONFIG_HOME="$X" python3 run.py --get theme); [ "$r" = '"dark"' ]; nfua_check $? "start: settings read after the copy" "$r"
[ -f "$X/nfua/sound/settings.json" ] && [ -f "$X/$OLD/settings.json" ]; nfua_check $? "start: copied to nfua/sound, old one left"
XDG_CONFIG_HOME="$X" python3 run.py --set theme=light >/dev/null
grep -q dark "$X/$OLD/settings.json" && grep -q light "$X/nfua/sound/settings.json"; nfua_check $? "start: later changes go to the new folder only"

case "$C/$OLD" in "$HOME"/*/?*) rm -r -- "$C/$OLD" "$N";; esac     # only inside the throwaway HOME
out=$(python3 install.py 2>&1 && python3 install.py --undo 2>&1); nfua_check $? "fresh account: install + undo" "$out"
[ ! -e "$B/$OLD" ] && [ ! -e "$A/$OLD.desktop" ] && [ ! -e "$L" ] && [ ! -e "$C/$OLD" ]; nfua_check $? "... leaves nothing behind"
nfua_summary
