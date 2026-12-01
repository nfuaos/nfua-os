#!/bin/bash
# Runs inside nfua_hidden (see exercise.sh): the shell's dark / light mode (theme.json key "shell").
#   theme_inner.sh FILE dark|light|live OUTDIR
# dark / light: the harness pins WIN10SHELL_THEME; picture + colour checks of the open menu.
# live: WIN10SHELL_THEME empty, the throwaway $XDG_CONFIG_HOME/win10shell/theme.json is written
# while the menu is open (never the real file).
F=$1; MODE=$2; OUT=$3
. "${NFUA_COMMON:-$REAL_HOME/Claude/nfua-common}/nfua_common/testing/hidden.sh"
case "$DISPLAY" in :0|:0.*|'') echo "FAIL refusing display '$DISPLAY'"; exit 1;; esac
case "$XDG_CONFIG_HOME" in "$REAL_HOME"/.config|'') echo "FAIL config folder is the real one"; exit 1;; esac
pass(){ echo "PASS $1"; } ; fail(){ echo "FAIL $1"; }
mkdir -p "$HOME/.local/share/applications" "$HOME/.config/nfua/startmenu" "$OUT"
cp -r "$REAL_HOME/.local/share/applications/." "$HOME/.local/share/applications/" 2>/dev/null
for d in "$REAL_HOME/.config/nfua/startmenu" "$REAL_HOME/.config/win7startmenu"; do   # the real settings (new folder, else the old name)
    [ -f "$d/config.json" ] && { cp "$d/"{config,usage}.json "$HOME/.config/nfua/startmenu/" 2>/dev/null; break; }
done
export NFUA_STARTMENU_DRYRUN=1 QT_SCALE_FACTOR=1 XDG_CURRENT_DESKTOP=XFCE
log=$W/menu.log
python3 "$F" --daemon >"$log" 2>&1 & dp=$!
sleep 3
st(){ timeout 10 python3 "$F" --status; }
px(){ python3 "$(dirname "$0")/theme_pixels.py" "$@"; }
TF=$XDG_CONFIG_HOME/win10shell/theme.json
case $MODE in
dark|light)
    t=$(st | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("theme"), d.get("theme_which"))')
    [ "$t" = "$MODE shell" ] && pass "$MODE: --status says theme $t" || fail "$MODE: --status says '$t'"
    timeout 10 python3 "$F"; sleep 1.2
    nfua_shot "$OUT/$MODE.png" && pass "$MODE: picture $OUT/$MODE.png" || fail "$MODE: no picture"
    nfua_mouse move 600 1712; sleep 0.1; nfua_mouse move 602 1718; sleep 1.2      # Control Panel submenu
    nfua_shot "$OUT/$MODE-submenu.png"
    px check "$MODE" "$OUT/$MODE.png" "$OUT/$MODE-submenu.png"
    ;;
live)
    [ ! -e "$TF" ] && pass "live: no theme file at start" || fail "live: a theme file exists"
    timeout 10 python3 "$F"; sleep 1.2
    nfua_key type note; sleep 0.8                                     # state that must survive
    nfua_shot "$OUT/live-0.png"; px bg "$OUT/live-0.png" dark "live: no file = dark"
    mkdir -p "${TF%/*}"; printf '{"apps": "dark", "shell": "light"}\n' > "$TF.tmp"; mv "$TF.tmp" "$TF"
    sleep 1.5
    nfua_shot "$OUT/live-1.png"; px bg "$OUT/live-1.png" light "live: file says light, open menu turned light"
    s=$(st); grep -q '"theme": "light"' <<<"$s" && pass "live: --status follows" || fail "live: --status: $s"
    grep -q '"open": true' <<<"$s" && pass "live: menu stayed open" || fail "live: menu closed"
    px same_search "$OUT/live-0.png" "$OUT/live-1.png" "live: typed search kept"
    printf '{"apps": "dark", "shell": "dark"}\n' > "$TF.tmp"; mv "$TF.tmp" "$TF"; sleep 1.5
    nfua_shot "$OUT/live-2.png"; px bg "$OUT/live-2.png" dark "live: back to dark"
    px identical "$OUT/live-0.png" "$OUT/live-2.png" "live: dark again is the first picture"
    pid0=$(st | python3 -c 'import json,sys; print(json.load(sys.stdin)["pid"])')
    [ "$pid0" = "$dp" ] && pass "live: same process (no restart)" || fail "live: pid $pid0 != $dp"
    ;;
esac
nfua_key press Escape; sleep 0.3
timeout 10 python3 "$F" --quit
wait $dp; rc=$?
[ $rc = 0 ] && pass "$MODE: menu quit with exit code 0" || fail "$MODE: menu exit code $rc"
grep -q Traceback "$log" && { fail "$MODE: traceback in menu log"; cat "$log"; } || pass "$MODE: no tracebacks"
