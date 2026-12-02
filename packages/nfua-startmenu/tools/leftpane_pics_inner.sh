#!/bin/bash
# Preview pictures of the whole open menu for one left-pane look (inside nfua_hidden, 3840x2160 at scale 2):
#   nfua_hidden --app nfua-startmenu --pass PATH --env WIN10SHELL_THEME=dark|light \
#       -- bash tools/leftpane_pics_inner.sh <menu file> <out folder> <name>
# Pictures: <name>-1-open, -2-hover, -3-rightclick, -4-allprograms-hover, -5-search (typed, box active).
F=$1; OUT=$2; N=$3
. "${NFUA_COMMON:-$REAL_HOME/Claude/nfua-common}/nfua_common/testing/hidden.sh"
case "$DISPLAY" in :0|:0.*|'') echo "FAIL refusing display '$DISPLAY'"; exit 1;; esac
mkdir -p "$HOME/.local/share/applications" "$HOME/.config/nfua/startmenu" "$OUT"
cp -r "$REAL_HOME/.local/share/applications/." "$HOME/.local/share/applications/" 2>/dev/null
for d in "$REAL_HOME/.config/nfua/startmenu" "$REAL_HOME/.config/win7startmenu"; do   # the real settings (new folder, else the old name)
    [ -f "$d/config.json" ] && { cp "$d/"{config,usage}.json "$HOME/.config/nfua/startmenu/" 2>/dev/null; break; }
done
mkdir -p "$HOME/.local/share/icons"; cp -r "$REAL_HOME/.local/share/icons/." "$HOME/.local/share/icons/" 2>/dev/null
export PYTHONPATH="${NFUA_COMMON:-$REAL_HOME/Claude/nfua-common}${PYTHONPATH:+:$PYTHONPATH}"
export NFUA_STARTMENU_DRYRUN=1 QT_SCALE_FACTOR=1 XDG_CURRENT_DESKTOP=XFCE
python3 "$F" --daemon >"$W/menu.log" 2>&1 & dp=$!
sleep 3
# the copied config is the user's own: the look under test is set here, never taken from it
timeout 10 python3 "$F" --set "left_theme=${LEFT:-follow}" category_icons=nfua >/dev/null; sleep 1.5
shot(){ nfua_shot "$OUT/$N-$1.png" && echo "PASS picture $N-$1"; }
timeout 10 python3 "$F"; sleep 1.2
nfua_mouse move 1500 300; sleep 0.5; shot 1-open
timeout 10 python3 "$F" --status > "$OUT/$N-status.json"
nfua_mouse move 300 1620; sleep 0.1; nfua_mouse move 302 1622; sleep 0.8; shot 2-hover
nfua_mouse click --button 3; sleep 0.8; shot 3-rightclick
nfua_key press Escape; sleep 0.5
nfua_mouse move 200 1950; sleep 0.3; nfua_mouse move 200 2042; sleep 0.3; nfua_mouse move 205 2044; sleep 1.2
YTOP=$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['rect'][1])" "$OUT/$N-status.json")
r=$((YTOP + 34)); nfua_mouse move 200 $r; sleep 0.1; nfua_mouse move 205 $r; sleep 1.2; shot 4-allprograms-hover
nfua_key press Escape; sleep 0.4; nfua_key press Escape; sleep 0.4
timeout 10 python3 "$F"; sleep 1; nfua_key type cal; sleep 1.5; shot 5-search
nfua_key press Escape; sleep 0.3; nfua_key press Escape; sleep 0.3
if [ -n "$LIVE" ]; then      # follow: the shell's mode changed while the menu runs (throwaway theme file)
    TF=$(python3 -c 'from nfua_common import theme; print(theme.mode_file())')
    case "$TF" in "$REAL_HOME"/.config/*|'') echo "FAIL theme file $TF is the real one"; exit 1;; esac
    mkdir -p "${TF%/*}"
    for m in light dark light dark; do
        printf '{"apps": "dark", "shell": "%s"}\n' $m > "$TF.tmp"; mv "$TF.tmp" "$TF"; sleep 1.5
        timeout 10 python3 "$F" --status > "$OUT/$N-live-$m.json"
    done
    timeout 10 python3 "$F"; sleep 1; nfua_mouse move 1500 300; sleep 0.5; shot 6-live-dark-open
fi
timeout 10 python3 "$F" --quit; wait $dp
grep -q Traceback "$W/menu.log" && { echo "FAIL traceback"; cat "$W/menu.log"; } || echo "PASS no tracebacks"
