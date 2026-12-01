#!/bin/bash
# install.py inside the harness: throwaway HOME (fenced). Run through nfua_hidden.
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
[ -n "$OLD" ]; nfua_check $? "the old name comes from the transition table" "$OLD"
BIN="$HOME/.local/bin"; A="$HOME/.local/share/applications"; C="${XDG_CONFIG_HOME:-$HOME/.config}"
mkdir -p "$BIN" "$A" "$C/$OLD"
printf '#!/bin/sh\necho old build\n' > "$BIN/$OLD"; chmod 755 "$BIN/$OLD"
printf '[Desktop Entry]\nType=Application\nName=Disk Management\nExec=%s\n' "$BIN/$OLD" > "$A/$OLD.desktop"
cp "$A/$OLD.desktop" "$W/old.desktop"
echo '{"folders": ["kept"]}' > "$C/$OLD/keep.json"

out=$(python3 install.py 2>&1); nfua_check $? "install.py exits 0" "$out"
B="$BIN/nfua-diskmgmt"
[ -x "$B" ] && grep -q "run.py" "$B"; nfua_check $? "launcher ~/.local/bin/nfua-diskmgmt runs run.py"
D="$A/nfua-diskmgmt.desktop"
grep -q "^Name=Disk Management$" "$D" && grep -q "^Exec=$B$" "$D" && grep -q '^Icon=nfua-diskmgmt$' "$D" && grep -q '^StartupWMClass=nfua-diskmgmt$' "$D"
nfua_check $? "nfua-diskmgmt.desktop (Name, Exec, Icon, window class)"
! grep -q '\.msc' "$D"; nfua_check $? "diskmgmt.msc is no keyword (only a Run-box alias)"
n=$(ls "$HOME"/.local/share/icons/hicolor/*/apps/nfua-diskmgmt.png 2>/dev/null | wc -l)
nfua_check $([ "$n" = 9 ]; echo $?) "icon in 9 hicolor sizes ($n)"
UW="$BIN/nfua-usbwriter"; UD="$A/nfua-usbwriter.desktop"
[ -x "$UW" ] && grep -q -- "--write-image" "$UW" && grep -q "^Name=USB Image Writer$" "$UD" && grep -q "^Exec=$UW %f$" "$UD"
nfua_check $? "USB Image Writer: launcher (run.py --write-image) and menu entry"
! grep -qi "rufus\|windows\|microsoft" "$UD"; nfua_check $? "USB Image Writer entry: brand clean"
python3 install.py --status | grep -q installed; nfua_check $? "--status lists the files"
[ ! -e "$HOME/.config/autostart/nfua-diskmgmt.desktop" ]; nfua_check $? "no autostart (not resident)"
[ ! -L "$BIN/$OLD" ] && grep -q "old build" "$BIN/$OLD"; nfua_check $? "an old command still there is left alone (not relinked)"
cmp -s "$W/old.desktop" "$A/$OLD.desktop"; nfua_check $? "an old menu entry still there is left alone (not hidden / rewritten)"
grep -q '"kept"' "$C/nfua/diskmgmt/keep.json" && [ -f "$C/nfua/diskmgmt/.migrated-from" ]; nfua_check $? "old settings copied to nfua/diskmgmt"
[ ! -e "$C/$OLD" ] && ls -d "$C/$OLD".migrated-* >/dev/null 2>&1 && grep -q '"kept"' "$C/$OLD".migrated-*/keep.json
nfua_check $? "the old settings folder is renamed <old>.migrated-<date>, kept with its files" "$(ls -d "$C"/* 2>&1)"
r=$(python3 -c "import wire; print(wire.migrate()['why'])"); case "$r" in "new exists"|"no old") true;; *) false;; esac; nfua_check $? "second start: no second copy (old folder renamed: nothing to copy)" "$r"
out=$(python3 install.py 2>&1); nfua_check $? "a second install exits 0" "$out"
ls -d "$C/$OLD".migrated-* 2>/dev/null | wc -l | grep -qx 1; nfua_check $? "a second install renames nothing more"
python3 - <<'PY'
# an earlier version's state still lists an old-name link that the clean-up moved out
import json, os
import wire
from nfua_common import paths
p = paths.config_dir(wire.FILES, "install-state.json")
st = json.load(open(p))
old = os.path.expanduser("~/.local/bin/" + wire.old_names()[0] + "-gone")
st["files"][os.path.expanduser("~/.local/bin/" + wire.old_names()[0]) + ".retired-test"] = {"ours": "link:x", "before": {"kind": "none"}}
json.dump(st, open(p, "w"))
PY
st=$(python3 install.py --status 2>&1); echo "$st" | grep -q '"retired"' && ! echo "$st" | grep -q '"missing"'
nfua_check $? "--status: a moved-out old name is 'retired', not missing" "$st"
out=$(python3 install.py --undo 2>&1); nfua_check $? "--undo exits 0" "$out"
[ -d "$C/$OLD" ] && grep -q '"kept"' "$C/$OLD/keep.json" && ! ls -d "$C/$OLD".migrated-* >/dev/null 2>&1
nfua_check $? "undo: the old settings folder has its name back"
[ ! -e "$B" ] && [ ! -e "$D" ] && [ ! -e "$UW" ] && [ ! -e "$UD" ]; nfua_check $? "undo: launchers and .desktop files removed"
n=$(ls "$HOME"/.local/share/icons/hicolor/*/apps/nfua-diskmgmt.png 2>/dev/null | wc -l)
nfua_check $([ "$n" = 0 ]; echo $?) "undo: icons removed"
[ ! -L "$BIN/$OLD" ] && grep -q "old build" "$BIN/$OLD"; nfua_check $? "undo leaves the old launcher as it was"
cmp -s "$W/old.desktop" "$A/$OLD.desktop"; nfua_check $? "undo leaves the old menu entry as it was"
rm -f "$BIN/$OLD" "$A/$OLD.desktop"
python3 install.py >/dev/null 2>&1 && python3 install.py --undo >/dev/null 2>&1; nfua_check $? "fresh account: install + undo"
[ ! -e "$BIN/$OLD" ] && [ ! -e "$A/$OLD.desktop" ] && [ ! -e "$B" ]; nfua_check $? "... leaves nothing behind"
python3 install.py >/dev/null 2>&1; [ ! -e "$BIN/$OLD" ] && [ ! -e "$A/$OLD.desktop" ]; nfua_check $? "fresh account: no old-name command or menu alias created"
st=$(python3 install.py --status 2>&1); ! echo "$st" | grep -q "$OLD"; nfua_check $? "--status does not mention the old names" "$st"
python3 install.py --undo >/dev/null 2>&1
nfua_summary
