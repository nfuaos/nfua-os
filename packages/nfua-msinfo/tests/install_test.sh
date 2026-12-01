#!/bin/bash
# install.py / --undo in the throwaway HOME of nfua_hidden.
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
case "$HOME" in "$(getent passwd "$(id -u)" | cut -d: -f6)") echo "FAIL real HOME"; exit 1;; esac
OLD=$(python3 -c "import wire; print((wire.old_names() or [''])[0])")
[ -n "$OLD" ]; nfua_check $? "the old name comes from the transition table" "$OLD"
B="$HOME/.local/bin"; A="$HOME/.local/share/applications"; C="${XDG_CONFIG_HOME:-$HOME/.config}"
mkdir -p "$B" "$A" "$C/$OLD"
printf '#!/bin/sh\necho old build\n' > "$B/$OLD"; chmod 755 "$B/$OLD"
printf '[Desktop Entry]\nType=Application\nName=System Information\nExec=%s\n' "$B/$OLD" > "$A/$OLD.desktop"
cp "$A/$OLD.desktop" "$W/old.desktop"
echo '{"marker": 7}' > "$C/$OLD/state.json"

python3 install.py >/dev/null; nfua_check $? "install.py exits 0"
[ -x "$B/nfua-msinfo" ]; nfua_check $? "launcher nfua-msinfo installed"
d="$A/nfua-msinfo.desktop"
grep -q "^Name=System Information" "$d" && grep -q "^StartupWMClass=nfua-msinfo" "$d"; nfua_check $? "desktop entry nfua-msinfo"
! grep -q "msinfo32" "$d"; nfua_check $? "msinfo32 is not a keyword (only a Run alias)"
[ -s "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-msinfo.png" ]; nfua_check $? "48 px icon"
[ ! -L "$B/$OLD" ] && grep -q "old build" "$B/$OLD"; nfua_check $? "an old command still there is left alone (phase 4 wave 2c: no old link made)"
cmp -s "$W/old.desktop" "$A/$OLD.desktop"; nfua_check $? "an old menu entry still there is left alone (not rewritten)"
grep -q '"marker": 7' "$C/nfua/msinfo/state.json" && [ -f "$C/nfua/msinfo/.migrated-from" ]; nfua_check $? "old settings copied to nfua/msinfo"
[ -f "$C/$OLD/state.json" ]; nfua_check $? "... and the old copy stays"
"$B/nfua-msinfo" --status | grep -q '"running": false'; nfua_check $? "launcher runs --status"
r=$(python3 -c "import wire; print(wire.migrate()['why'])"); [ "$r" = "new exists" ]; nfua_check $? "second start: no second copy" "$r"
python3 install.py >/dev/null; nfua_check $? "a second install exits 0"
python3 install.py --undo >/dev/null; nfua_check $? "--undo exits 0"
[ ! -e "$B/nfua-msinfo" ] && [ ! -e "$d" ] && [ ! -e "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-msinfo.png" ]; nfua_check $? "--undo removes the new names"
[ ! -L "$B/$OLD" ] && grep -q "old build" "$B/$OLD"; nfua_check $? "--undo leaves the old launcher as it was"
cmp -s "$W/old.desktop" "$A/$OLD.desktop"; nfua_check $? "--undo leaves the old menu entry as it was"
rm -f "$B/$OLD" "$A/$OLD.desktop"
python3 install.py >/dev/null && python3 install.py --undo >/dev/null; nfua_check $? "fresh account: install + undo"
[ ! -e "$B/$OLD" ] && [ ! -e "$A/$OLD.desktop" ] && [ ! -e "$B/nfua-msinfo" ]; nfua_check $? "... leaves nothing behind"
# the live state: an install between phase 2b and wave 2c recorded an old link and hidden entry
# (nothing there before them), then the clean-up moved both out
python3 install.py >/dev/null
python3 - "$OLD" <<'PY'
import sys
sys.path.insert(0, ".")
import install, wire
i = install.ins()
i.link(i.bin(sys.argv[1]), i.bin(wire.APP))
i.desktop_entry(sys.argv[1], Name="System Information", Exec=i.bin(wire.APP), Icon=wire.APP, NoDisplay=True)
PY
rm -f "$B/$OLD" "$A/$OLD.desktop"
st=$(python3 install.py --status); echo "$st" | grep -q '"moved out (old name)"'
nfua_check $? "--status shows the moved-out old files as moved out, not missing" "$st"
python3 install.py >/dev/null; nfua_check $? "install over the moved-out state exits 0"
[ ! -e "$B/$OLD" ] && [ ! -e "$A/$OLD.desktop" ]; nfua_check $? "... the old command and entry are not created again"
st=$(python3 install.py --status); ! echo "$st" | grep -q '"missing"\|moved out'
nfua_check $? "... and their records are gone (nothing to put back)" "$st"
python3 install.py --undo >/dev/null && [ ! -e "$B/nfua-msinfo" ] && [ ! -e "$B/$OLD" ]; nfua_check $? "... undo leaves nothing behind"
nfua_summary
