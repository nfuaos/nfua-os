#!/bin/bash
# Lock screen states at each scale, alone on a private hidden screen (as nfua-lockscreen/tests/mockups.sh,
# plus the sign-in scale variables).  lock.sh OUT_SHOTS_DIR [scales…]
OUT=$(realpath -m "$1"); shift; SCALES=("$@"); [ ${#SCALES[@]} -eq 0 ] && SCALES=(1 1.5 2 2.5)
ROOT=${NFUA_SHELL_ROOT:-${WIN10SHELL_ROOT:-${NFUA_APPS_DIR:-}}}   # the folder holding every app; else three levels above this script
[ -n "$ROOT" ] || ROOT=$(realpath "$(dirname "$(realpath "$0")")/../../..")
LIB=${NFUA_COMMON:-${WIN10COMMON:-$ROOT/nfua-common}}
. "$LIB/nfua_common/testing/hidden.sh"
for s in "${SCALES[@]}"; do
  pct=$(python3 -c "print(round($s*100))"); mkdir -p "$OUT/$pct"
  nfua_hidden --app scaleaudit-lock --no-wm --scale "$s" --timeout 300 --env QT_QPA_PLATFORMTHEME=qt6ct \
      --env OUT="$OUT/$pct" --env SRC="$ROOT/nfua-lockscreen" -- bash -c '
    for d in lock signin typing power; do
      python3 "$SRC/ui/lockui.py" --demo $d --shot "$OUT/lockscreen-$d.png" >/dev/null 2>&1 || echo "FAIL $d"
    done'
done
