#!/bin/bash
# install.py inside the harness: throwaway HOME (fenced). Run through nfua_hidden.
set -u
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
cd "$(dirname "$(realpath "$0")")/.." || exit 2
case "$HOME" in "$REAL_HOME") echo "FAIL real HOME"; exit 1;; esac
export NFUA_COMMON_INSTALL_FENCE="$HOME"
OLD=$(python3 -c "import wire; print((wire.old_names() or [''])[0])")
[ -n "$OLD" ]; nfua_check $? "the old name comes from the transition table" "$OLD"
B="$HOME/.local/bin"; A="$HOME/.local/share/applications"; C="${XDG_CONFIG_HOME:-$HOME/.config}"
DD="${XDG_DATA_HOME:-$HOME/.local/share}"
mkdir -p "$B" "$A" "$C/$OLD" "$DD/$OLD/deleted/20260101-000000"
printf '#!/bin/sh\necho old build\n' > "$B/$OLD"; chmod 755 "$B/$OLD"
printf '[Desktop Entry]\nType=Application\nName=Task Scheduler\nExec=%s\n' "$B/$OLD" > "$A/$OLD.desktop"
cp "$A/$OLD.desktop" "$W/old.desktop"
echo '{"theme": "light"}' > "$C/$OLD/settings.json"
echo "old log line" > "$DD/$OLD/changes.log"

out=$(python3 install.py 2>&1); nfua_check $? "install.py exits 0" "$out"
L="$B/nfua-tasksched"
[ -x "$L" ] && grep -q "run.py" "$L"; nfua_check $? "launcher ~/.local/bin/nfua-tasksched runs run.py"
D="$A/nfua-tasksched.desktop"
grep -q '^Name=Task Scheduler$' "$D" && grep -q "^Exec=$L$" "$D" && grep -q '^Icon=nfua-tasksched$' "$D" \
    && grep -q '^StartupWMClass=nfua-tasksched$' "$D"
nfua_check $? "nfua-tasksched.desktop (Name, Exec, Icon, window class)"
! grep -q 'msc' "$D"; nfua_check $? "taskschd.msc is not a keyword (only a Run alias)"
n=$(ls "$HOME"/.local/share/icons/hicolor/*/apps/nfua-tasksched.png 2>/dev/null | wc -l)
nfua_check $([ "$n" = 9 ]; echo $?) "icon in 9 hicolor sizes ($n)"
python3 install.py --status | grep -q installed; nfua_check $? "--status lists the files"
[ ! -e "$HOME/.config/autostart/nfua-tasksched.desktop" ]; nfua_check $? "no autostart (not resident)"
[ ! -L "$B/$OLD" ] && grep -q "old build" "$B/$OLD"; nfua_check $? "wave 2c: an old command still there is left alone"
cmp -s "$W/old.desktop" "$A/$OLD.desktop"; nfua_check $? "wave 2c: an old menu entry still there is left alone"
grep -q '"light"' "$C/nfua/tasksched/settings.json" && [ -f "$C/nfua/tasksched/.migrated-from" ]
nfua_check $? "old settings copied to nfua/tasksched"
grep -q "old log line" "$DD/nfua/tasksched/changes.log" && [ -d "$DD/nfua/tasksched/deleted/20260101-000000" ]
nfua_check $? "old data (changes.log, deleted/) copied to nfua/tasksched"
[ -f "$C/$OLD/settings.json" ] && [ -f "$DD/$OLD/changes.log" ]; nfua_check $? "... and the old copies stay"
"$L" --status | grep -q '"running": false'; nfua_check $? "launcher runs --status"
"$L" --get theme | grep -q light; nfua_check $? "--get reads the copied setting"
r=$(python3 -c "import wire; print(sorted(v['why'] for v in wire.migrate().values()))")
[ "$r" = "['new exists', 'new exists']" ]; nfua_check $? "second start: no second copy" "$r"
python3 install.py >/dev/null; nfua_check $? "a second install exits 0"
out=$(python3 install.py --undo 2>&1); nfua_check $? "--undo exits 0" "$out"
[ ! -e "$L" ] && [ ! -e "$D" ]; nfua_check $? "undo: new launcher and .desktop removed"
n=$(ls "$HOME"/.local/share/icons/hicolor/*/apps/nfua-tasksched.png 2>/dev/null | wc -l)
nfua_check $([ "$n" = 0 ]; echo $?) "undo: icons removed"
[ ! -L "$B/$OLD" ] && grep -q "old build" "$B/$OLD"; nfua_check $? "undo puts the old launcher back"
cmp -s "$W/old.desktop" "$A/$OLD.desktop"; nfua_check $? "undo puts the old menu entry back"
rm -f "$B/$OLD" "$A/$OLD.desktop"
python3 install.py >/dev/null && python3 install.py --undo >/dev/null; nfua_check $? "fresh account: install + undo"
[ ! -e "$B/$OLD" ] && [ ! -e "$A/$OLD.desktop" ] && [ ! -e "$L" ]; nfua_check $? "... leaves nothing behind"
python3 install.py >/dev/null
[ ! -e "$B/$OLD" ] && [ ! -e "$A/$OLD.desktop" ]; nfua_check $? "wave 2c: a fresh install creates no old name"
! ls "$B" "$A" | grep -q '^win'; nfua_check $? "... nothing named win* at all" "$(ls "$B" "$A")"
# an earlier install made the old link (pre-2c state file), the clean-up then moved it away:
python3 -c "import install; i = install.ins(); i.link(i.bin('$OLD'), i.bin(install.APP)); i.finish()" >/dev/null
[ -L "$B/$OLD" ]; nfua_check $? "set-up: old link recorded by an earlier install"
python3 install.py >/dev/null
[ "$(readlink "$B/$OLD")" = "$L" ]; nfua_check $? "an old link still there is left alone (not deleted)"
rm -f "$B/$OLD"                          # the clean-up moved it away
python3 install.py >/dev/null; nfua_check $? "install after the clean-up exits 0"
[ ! -e "$B/$OLD" ]; nfua_check $? "... and does not bring the old link back"
st=$(python3 install.py --status)
! echo "$st" | grep -q missing; nfua_check $? "--status: the moved old link is no problem" "$st"
python3 install.py --undo >/dev/null; nfua_check $? "undo after the clean-up exits 0"
[ ! -e "$B/$OLD" ] && [ ! -e "$L" ]; nfua_check $? "... leaves nothing behind"
nfua_summary
