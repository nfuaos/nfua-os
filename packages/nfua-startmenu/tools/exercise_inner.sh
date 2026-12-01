#!/bin/bash
# Runs inside nfua_hidden (see exercise.sh). $HOME is throwaway, $REAL_HOME the real one.
F=$1
. "${NFUA_COMMON:-$REAL_HOME/Claude/nfua-common}/nfua_common/testing/hidden.sh"
case "$DISPLAY" in :0|:0.*|'') echo "FAIL refusing display '$DISPLAY'"; exit 1;; esac
pass(){ echo "PASS $1"; } ; fail(){ echo "FAIL $1"; }
# the real launchers (read-only copies) so pins and the Steam jump list exist
mkdir -p "$HOME/.local/share/applications" "$HOME/.local/bin" "$HOME/.config/nfua/startmenu"
cp -r "$REAL_HOME/.local/share/applications/." "$HOME/.local/share/applications/" 2>/dev/null
for d in "$REAL_HOME/.config/nfua/startmenu" "$REAL_HOME/.config/win7startmenu"; do   # the real settings (new folder, else the old name)
    [ -f "$d/config.json" ] && { cp "$d/"{config,usage}.json "$HOME/.config/nfua/startmenu/" 2>/dev/null; break; }
done
# stand-in Settings command: dry run only prints what it would start
printf '#!/bin/sh\nexit 0\n' > "$HOME/.local/bin/nfua-settings"; chmod +x "$HOME/.local/bin/nfua-settings"
export NFUA_STARTMENU_DRYRUN=1 QT_SCALE_FACTOR=1 XDG_CURRENT_DESKTOP=XFCE
log=$W/menu.log
python3 "$F" --daemon >"$log" 2>&1 & dp=$!
sleep 3
o(){ timeout 10 python3 "$F"; sleep 0.8; }
e(){ nfua_key press Escape; sleep 0.2; nfua_key press Escape; sleep 0.3; }
m(){ nfua_mouse move "$1" "$2"; [ "$3" = click ] && nfua_mouse click --button "$4"; }
o; m 210 1555; sleep 0.1; m 212 1560; sleep 1; e                                   # Steam jump list
o; m 200 1950; sleep 0.1; m 200 2042; sleep 1                                      # All Programs
r=$((1192 + 20 + 2*(39*1 + 19))); m 200 $r; sleep 0.1; m 205 $r; sleep 1; e        # Games flyout
o; m 600 1712; sleep 0.1; m 602 1718; sleep 1.2; e                                 # Control Panel submenu
o; m 600 1578; sleep 0.1; m 602 1583; sleep 1.2; e                                 # Recent Items
o; nfua_key type term; sleep 0.5; e                                                 # search
o; m 210 1620; sleep 0.3; nfua_mouse click --button 3; sleep 0.6; e                            # right-click menu
o; m 690 2110; sleep 0.2; m 699 2116 click 1; sleep 0.6; e                         # power menu
# This PC (right column, row 7) right-click -> Properties = nfua-settings --system
n0=$(grep -c '^RUN' "$log")
o; m 600 1640; sleep 0.1; m 602 1645; sleep 0.3; nfua_mouse click --button 3; sleep 0.8
nfua_key press Down; nfua_key press Down; nfua_key press Return; sleep 0.8
got=$(grep "^RUN" "$log" | tail -n +$((n0+1))); grep -q "nfua-settings', '--system'" <<<"$got" \
    && pass "This PC > Properties runs nfua-settings --system" || fail "This PC > Properties runs nfua-settings --system"
# ... -> Open = This PC (Explorer)
n0=$(grep -c '^RUN' "$log")
o; m 600 1640; sleep 0.1; m 602 1645; sleep 0.3; nfua_mouse click --button 3; sleep 0.8
nfua_key press Down; nfua_key press Return; sleep 0.8
new=$(grep '^RUN' "$log" | tail -n +$((n0+1)))
[ -n "$new" ] && ! grep -q -- '--system' <<<"$new" && pass "This PC > Open runs: $new" || fail "This PC > Open ran: '$new'"
# right column "Uninstall a program" (replaced Default Programs, 2026-11-16): row 10, device y 1847
n0=$(grep -c '^RUN' "$log")
o; m 600 1842; sleep 0.1; m 602 1847 click 1; sleep 0.8
new=$(grep '^RUN' "$log" | tail -n +$((n0+1)))
grep -q "nfua-programs'\]" <<<"$new" && pass "right column Uninstall a program runs: $new" || { fail "Uninstall a program ran: '$new'"; e; }
# right column "Control Panel" click = classic Control Panel window (2026-11-16): row 8, device y 1712
n0=$(grep -c '^RUN' "$log")
o; m 600 1708; sleep 0.1; m 602 1712 click 1; sleep 0.8
new=$(grep '^RUN' "$log" | tail -n +$((n0+1)))
grep -q "nfua-settings', '--control'\]" <<<"$new" && pass "right column Control Panel click runs: $new" || { fail "Control Panel click ran: '$new'"; e; }
m 300 1300; sleep 0.3        # off the row: a pointer resting there would open its hover list on the next open
# Control Panel pages found by typing (2026-11-15): Enter starts the chosen result
# ("uninstall": second row, under DaVinci Resolve's own "Uninstall DaVinci Resolve")
for qe in "appwiz.cpl|nfua-programs'|0" "uninstall|nfua-programs'|1" "programs|nfua-programs'|0" "main.cpl|'--mouse'|0" "mouse|'--mouse'|0"; do
    q=${qe%%|*}; rest=${qe#*|}; want=${rest%|*}; downs=${rest##*|}
    n0=$(grep -c '^RUN' "$log")
    o; nfua_key type "$q"; sleep 1.2
    for _ in $(seq "$downs"); do nfua_key press Down; sleep 0.2; done
    nfua_key press Return; sleep 0.8
    new=$(grep '^RUN' "$log" | tail -n +$((n0+1)))
    grep -qF -- "$want" <<<"$new" && pass "search '$q' + Enter runs: $new" || { fail "search '$q' + Enter ran: '$new'"; e; }
done
timeout 10 python3 "$F" --quit
wait $dp; rc=$?
[ $rc = 0 ] && pass "menu quit with exit code 0" || fail "menu exit code $rc"
grep -q Traceback "$log" && { fail "traceback in menu log"; cat "$log"; } || pass "no tracebacks"
