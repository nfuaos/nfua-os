#!/bin/bash
# install.py / --undo in the throwaway HOME of nfua_hidden (fenced): the new names, no old-name
# command / menu entry created (an old one on disk is left alone), the one-time copy of the old settings (with the user's protected.toml) and
# logs, and the exact undo.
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
export NFUA_COMMON_INSTALL_FENCE="$HOME"
# --status scans: on the stand-in machine (system side only; its user side is a separate folder),
# never the real one
python3 tests/fixture.py "$W/root" "$W/fxhome" >/dev/null
export NFUA_PROGRAMS_ROOT="$W/root" NFUA_PROGRAMS_BIN="$W/root/bin" NFUA_PROGRAMS_SHELL_DIR="$W/fxhome/shell"
OLD=$(python3 -c "import wire; print((wire.old_names() or [''])[0])")
B="$HOME/.local/bin"; A="$HOME/.local/share/applications"
C="${XDG_CONFIG_HOME:-$HOME/.config}"; S="${XDG_DATA_HOME:-$HOME/.local/share}"
mkdir -p "$B" "$A"
if [ -n "$OLD" ]; then
    mkdir -p "$C/$OLD" "$S/$OLD/log"
    printf '#!/bin/sh\necho old build\n' > "$B/$OLD"; chmod 755 "$B/$OLD"
    printf '[Desktop Entry]\nType=Application\nName=Old entry\nExec=%s\n' "$B/$OLD" > "$A/$OLD.desktop"
    cp "$A/$OLD.desktop" "$W/old.desktop"
    echo '{"show_tools": true}' > "$C/$OLD/config.json"
    printf '[[package]]\nname = "my-own-tool"\nwhy = "the user protects it"\n' > "$C/$OLD/protected.toml"
    echo "an old log" > "$S/$OLD/log/20261115-uninstall-x.log"
fi

out=$(python3 install.py 2>&1); nfua_check $? "install.py exits 0" "$out"
L="$B/nfua-programs"
[ -x "$L" ] && grep -q "run.py" "$L"; nfua_check $? "launcher ~/.local/bin/nfua-programs runs run.py"
D="$A/nfua-programs.desktop"
grep -q '^Name=Uninstall a program$' "$D" && grep -q "^Exec=$L$" "$D" && grep -q '^Icon=nfua-programs$' "$D" && grep -q '^StartupWMClass=nfua-programs$' "$D"
nfua_check $? "nfua-programs.desktop (Name, Exec, Icon, window class)"
grep -q 'Add or remove programs' "$D" && grep -q 'uninstall' "$D"
nfua_check $? ".desktop keywords: Add or remove programs, uninstall"
! grep -q 'appwiz' "$D"; nfua_check $? "appwiz.cpl is not a keyword (only a Run-box alias)"
n=$(ls "$HOME"/.local/share/icons/hicolor/*/apps/nfua-programs.png 2>/dev/null | wc -l)
nfua_check $([ "$n" = 9 ]; echo $?) "icon in 9 hicolor sizes ($n)"
cmp -s icons/nfua-programs-16.png "$HOME/.local/share/icons/hicolor/16x16/apps/nfua-programs.png" && cmp -s icons/nfua-programs-256.png "$HOME/.local/share/icons/hicolor/256x256/apps/nfua-programs.png"
nfua_check $? "the installed icons are the files of icons/ (each size its own drawing)"
SF=$(python3 -c "import wire; print(wire.config_dir('install-state.json'))")
if [ -n "$OLD" ]; then
    [ ! -L "$B/$OLD" ] && grep -q "old build" "$B/$OLD"; nfua_check $? "the old command is left alone (not made a link)"
    cmp -s "$W/old.desktop" "$A/$OLD.desktop"; nfua_check $? "the old menu entry is left alone (not rewritten)"
    [ -f "$SF" ] && ! grep -q "/$OLD" "$SF"
    nfua_check $? "the install state records no old-name file"
    grep -q '"show_tools": true' "$C/nfua/programs/config.json" && [ -f "$C/nfua/programs/.migrated-from" ]
    nfua_check $? "old settings copied to nfua/programs"
    grep -q 'my-own-tool' "$C/nfua/programs/protected.toml"; nfua_check $? "the user's own protected.toml was copied too"
    grep -q "an old log" "$S/nfua/programs/log/20261115-uninstall-x.log"; nfua_check $? "the old logs were copied to nfua/programs/log"
    [ -f "$C/$OLD/protected.toml" ] && [ -f "$S/$OLD/log/20261115-uninstall-x.log" ]; nfua_check $? "... and the old copies stay"
    f=$(python3 -c "import protect; print(protect.user_list_file())")
    [ "$f" = "$C/nfua/programs/protected.toml" ]; nfua_check $? "the protected set reads the new user file" "$f"
    "$L" --get show_tools | grep -q true; nfua_check $? "the copied setting is in force" "$("$L" --get show_tools 2>&1)"
    r=$(python3 -c "import wire; print(wire.migrate()['config']['why'])"); [ "$r" = "new exists" ]; nfua_check $? "second start: no second copy" "$r"
    ln -sf "$L" "$B/$OLD.link-test"
    out=$(python3 install.py 2>&1); nfua_check $? "a second install.py exits 0" "$out"
    grep -q "old build" "$B/$OLD" && [ "$(readlink "$B/$OLD.link-test")" = "$L" ]; nfua_check $? "re-run: old files still on disk are left alone"
    rm -f "$B/$OLD.link-test"
else
    [ -f "$SF" ]; nfua_check $? "the install state exists"
fi
"$L" --status | grep -q '"visible": false'; nfua_check $? "launcher runs --status"
python3 install.py --status | grep -q installed; nfua_check $? "--status lists the files"
[ ! -e "$HOME/.config/autostart/nfua-programs.desktop" ] && [ -z "$OLD" -o ! -e "$HOME/.config/autostart/$OLD.desktop" ]; nfua_check $? "no autostart (not resident)"
out=$(python3 install.py --undo 2>&1); nfua_check $? "--undo exits 0" "$out"
[ ! -e "$L" ] && [ ! -e "$D" ]; nfua_check $? "undo: launcher and .desktop removed"
n=$(ls "$HOME"/.local/share/icons/hicolor/*/apps/nfua-programs.png 2>/dev/null | wc -l)
nfua_check $([ "$n" = 0 ]; echo $?) "undo: icons removed"
if [ -n "$OLD" ]; then
    [ ! -L "$B/$OLD" ] && grep -q "old build" "$B/$OLD"; nfua_check $? "undo: the old launcher is untouched"
    cmp -s "$W/old.desktop" "$A/$OLD.desktop"; nfua_check $? "undo: the old menu entry is untouched"
    # an earlier version's state: it made the old link (over an old launcher); the coordinator
    # moved the link out. --status calls that "retired", --undo still puts the old launcher back.
    python3 install.py >/dev/null
    python3 - "$SF" "$B/$OLD" "$L" <<'PY'
import json, sys
sf, old, new = sys.argv[1:]
st = json.load(open(sf))
st["files"][old] = {"before": {"kind": "text", "text": "#!/bin/sh\necho old build\n", "mode": 493}, "ours": "link:" + new}
json.dump(st, open(sf, "w"))
PY
    rm -f "$B/$OLD"
    st=$(python3 install.py --status); echo "$st" | grep -q "\"$B/$OLD\": \"retired\"" && ! echo "$st" | grep -q missing
    nfua_check $? "--status: the moved-out old link is retired, nothing missing" "$st"
    out=$(python3 install.py 2>&1); nfua_check $? "install.py over an earlier state exits 0" "$out"
    [ ! -e "$B/$OLD" ]; nfua_check $? "... and does not bring the old link back"
    out=$(python3 install.py --undo 2>&1); nfua_check $? "--undo over an earlier state exits 0" "$out"
    [ ! -L "$B/$OLD" ] && grep -q "old build" "$B/$OLD"; nfua_check $? "... and still puts the old launcher back (the rename's undo)"
    rm -f "$B/$OLD" "$A/$OLD.desktop"
fi
python3 install.py >/dev/null && python3 install.py --undo >/dev/null; nfua_check $? "fresh account: install + undo"
[ -z "$OLD" -o ! -e "$B/$OLD" ] && [ -z "$OLD" -o ! -e "$A/$OLD.desktop" ] && [ ! -e "$L" ]; nfua_check $? "... leaves nothing behind"
nfua_summary
