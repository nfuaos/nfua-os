#!/bin/bash
# Picture of All Programs with the category icons in one colourway (inside nfua_hidden, 3840x2160 at scale 2).
#   nfua_hidden --app nfua-startmenu --pass PATH --env CWS=multi -- bash tools/caticons_pics_inner.sh <menu file> <shots folder>
# One colourway per run: a second open in the same run does not open All Programs by hover in the sandbox
# (also on the code before 2026-11-19; not seen on the real desktop, unchecked).
F=$1; OUT=$2
. "${NFUA_COMMON:-$REAL_HOME/Claude/nfua-common}/nfua_common/testing/hidden.sh"
case "$DISPLAY" in :0|:0.*|'') echo "FAIL refusing display '$DISPLAY'"; exit 1;; esac
export NFUA_STARTMENU_DRYRUN=1 QT_SCALE_FACTOR=1 XDG_CURRENT_DESKTOP=XFCE
python3 "$F" --daemon >"$W/menu.log" 2>&1 & dp=$!
sleep 3
for cw in ${CWS:-nfua}; do
    timeout 10 python3 "$F" --set category_icons $cw >/dev/null; sleep 1
    timeout 10 python3 "$F"; sleep 0.8
    nfua_mouse move 200 1950; sleep 0.3; nfua_mouse move 200 2042; sleep 0.3; nfua_mouse move 205 2044; sleep 1.2
    nfua_shot "$OUT/all-programs-$cw.png"; echo "PASS picture $cw"
    nfua_key press Escape; sleep 0.3; nfua_key press Escape; sleep 0.3
done
timeout 10 python3 "$F" --quit; wait $dp
