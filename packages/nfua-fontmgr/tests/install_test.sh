#!/bin/bash
# install.py inside the harness: throwaway HOME (fenced). Run through nfua_hidden.
set -u
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
cd "$(dirname "$(realpath "$0")")/.." || exit 2
case "$HOME" in "$REAL_HOME") echo "FAIL real HOME"; exit 1;; esac
export NFUA_COMMON_INSTALL_FENCE="$HOME"
BIN="$HOME/.local/bin"; APPS="$HOME/.local/share/applications"
M="$HOME/.config/mimeapps.list"; before=$(cat "$M" 2>/dev/null)
# the old names as the live system had them before the rename (the old name comes from the table)
OLD=$(python3 -c 'import wire; from nfua_common import apps; print((apps.names("nfua-fontmgr", "command")[1:] or [""])[0])')
[ -n "$OLD" ]; nfua_check $? "the rename table knows the old command ($OLD)"
OB="$BIN/$OLD"; OM="$APPS/old-fonts-test.desktop"; OV="$APPS/old-fontview-test.desktop"
mkdir -p "$BIN" "$APPS"
printf '#!/bin/sh\necho old\n' > "$OB"; chmod 755 "$OB"
printf '[Desktop Entry]\nType=Application\nName=Fonts\nExec=%s\n' "$OB" > "$OM"
printf '[Desktop Entry]\nType=Application\nName=Font Viewer\nNoDisplay=true\nExec=%s --view %%f\n' "$OB" > "$OV"
om_before=$(cat "$OM"); ov_before=$(cat "$OV")
out=$(python3 install.py 2>&1); nfua_check $? "install.py exits 0" "$out"
B="$BIN/nfua-fontmgr"
[ -x "$B" ] && grep -q "run.py" "$B"; nfua_check $? "launcher ~/.local/bin/nfua-fontmgr runs run.py"
D="$APPS/nfua-fontmgr.desktop"
grep -q '^Name=Fonts$' "$D" && grep -q "^Exec=$B$" "$D" && grep -q '^Icon=nfua-fontmgr$' "$D"
nfua_check $? "nfua-fontmgr.desktop (Name Fonts, Exec, Icon)"
grep -q 'fonts;' "$D"; nfua_check $? ".desktop keyword fonts"
V="$APPS/nfua-fontview.desktop"
grep -q '^Name=Font Viewer$' "$V" && grep -q "^Exec=$B --view %f$" "$V" && grep -q '^NoDisplay=true$' "$V"
nfua_check $? "nfua-fontview.desktop (Font Viewer, --view %f, hidden from menus)"
grep -q '^MimeType=.*font/ttf;.*font/otf;.*font/woff2;.*application/x-font-ttf;' "$V"; nfua_check $? "Font Viewer MimeType lists the font types"
[ "$(cat "$M" 2>/dev/null)" = "$before" ]; nfua_check $? "mimeapps.list untouched"
[ ! -L "$OB" ] && grep -q '^echo old$' "$OB"; nfua_check $? "wave 2c: an existing old command is left alone (no link made)" "$(ls -l "$OB")"
[ "$(cat "$OM")" = "$om_before" ] && [ "$(cat "$OV")" = "$ov_before" ]; nfua_check $? "wave 2c: old menu entries left alone"
n=$(ls "$HOME"/.local/share/icons/hicolor/*/apps/nfua-fontmgr.png 2>/dev/null | wc -l)
nfua_check $([ "$n" = 9 ]; echo $?) "icon in 9 hicolor sizes ($n)"
python3 install.py --status | grep -q installed; nfua_check $? "--status lists the files"
[ ! -e "$HOME/.config/autostart/nfua-fontmgr.desktop" ]; nfua_check $? "no autostart (not resident)"
out=$(python3 install.py 2>&1); nfua_check $? "a second install exits 0" "$out"
[ ! -L "$OB" ] && grep -q '^echo old$' "$OB"; nfua_check $? "second install: old command still left alone"
out=$(python3 install.py --undo 2>&1); nfua_check $? "--undo exits 0" "$out"
[ ! -e "$B" ] && [ ! -e "$D" ] && [ ! -e "$V" ]; nfua_check $? "undo: new launcher and both .desktop files removed"
[ ! -L "$OB" ] && grep -q '^echo old$' "$OB"; nfua_check $? "undo: old launcher untouched"
[ "$(cat "$OM")" = "$om_before" ] && [ "$(cat "$OV")" = "$ov_before" ]; nfua_check $? "undo: old entries untouched"
n=$(ls "$HOME"/.local/share/icons/hicolor/*/apps/nfua-fontmgr.png 2>/dev/null | wc -l)
nfua_check $([ "$n" = 0 ]; echo $?) "undo: icons removed"

# upgrade path: an earlier version (it linked the old command and rewrote the old entries), then this one
PREV=c505d4e
PREVPY="$PWD/tests/fixtures/install_c505d4e.py"   # git show c505d4e:install.py (kept: snapshots have no .git)
prev() {
    python3 -c 'import sys
f, repo = sys.argv[1], sys.argv[2]
sys.argv = ["install.py"] + sys.argv[3:]
g = {"__name__": "__main__", "__file__": repo + "/install.py"}
exec(compile(open(f).read(), g["__file__"], "exec"), g)' "$PREVPY" "$PWD" "$@"
}
if [ -f "$PREVPY" ]; then
    out=$(prev 2>&1); nfua_check $? "earlier version ($PREV) installs" "$out"
    [ -L "$OB" ] && [ "$(readlink "$OB")" = "$B" ]; nfua_check $? "earlier version: old command linked" "$(ls -l "$OB")"
    [ "$(cat "$OM")" != "$om_before" ]; nfua_check $? "earlier version: old entries rewritten"
    out=$(python3 install.py 2>&1); nfua_check $? "this version over the earlier one exits 0" "$out"
    [ -L "$OB" ] && [ "$(readlink "$OB")" = "$B" ]; nfua_check $? "this version: an existing old link is left alone (not deleted)"
    st=$(python3 install.py --status)
    echo "$st" | grep -qF "\"$OB\": \"old name (left alone"; nfua_check $? "--status: an existing old link = old name, left alone" "$st"
    mv "$OB" "$HOME/moved-out"                 # what wave 2b did on the live system
    st=$(python3 install.py --status)
    ! echo "$st" | grep -q '"missing"' && echo "$st" | grep -qF "\"$OB\": \"old name (moved out"
    nfua_check $? "--status: a moved-out old link is not reported missing" "$st"
    out=$(python3 install.py 2>&1); nfua_check $? "reinstall after the move-out exits 0" "$out"
    [ ! -e "$OB" ] && [ ! -L "$OB" ]; nfua_check $? "reinstall does not bring the old link back"
    out=$(python3 install.py --undo 2>&1); nfua_check $? "--undo over earlier + this version exits 0" "$out"
    [ ! -L "$OB" ] && grep -q '^echo old$' "$OB"; nfua_check $? "undo: the old launcher from before the rename is back" "$(ls -l "$OB" 2>&1)"
    [ "$(cat "$OM")" = "$om_before" ] && [ "$(cat "$OV")" = "$ov_before" ]; nfua_check $? "undo: old entries from before the rename are back"
    [ ! -e "$B" ] && [ ! -e "$D" ] && [ ! -e "$V" ]; nfua_check $? "undo: new files removed"
else
    nfua_check 1 "earlier version fixture $PREVPY is there"
fi
rm -f "$OB" "$OM" "$OV" "$HOME/moved-out"

out=$(python3 install.py 2>&1); nfua_check $? "fresh account (no old install): install" "$out"
old=$(ls -A "$BIN" "$APPS" 2>/dev/null | grep -v -e '^nfua-' -e '^$' -e ':$' -e '\.cache$' -e '^mimeinfo')
[ -z "$old" ]; nfua_check $? "fresh account: only nfua-* names made in bin + applications" "$old"
out=$(python3 install.py --undo 2>&1); nfua_check $? "fresh account: undo" "$out"
nfua_summary
