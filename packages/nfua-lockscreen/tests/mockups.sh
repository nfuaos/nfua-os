#!/bin/bash
# Pictures of every lock-screen state, drawn on a private hidden 4K screen at 200 % (the same
# drawing code as the real lock; fixed clock). Usage: tests/mockups.sh [outdir]  (default shots/mockups)
cd "$(dirname "$(realpath "$0")")/.." || exit 2
OUT=$(realpath -m "${1:-shots/mockups}"); mkdir -p "$OUT"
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
nfua_hidden --app nfua-lockscreen --no-wm --timeout 300 --env QT_QPA_PLATFORMTHEME=qt6ct --env OUT="$OUT" --env SRC="$PWD" -- bash -c '
  [ -f "$REAL_HOME/.face" ] && cp "$REAL_HOME/.face" "$HOME/.face"
  for d in lock lock-12h slide signin typing busy caps layout-ua wrong power power-sleep other-user plain-signin minimal welcome locked-out power-failed secondary; do
    python3 "$SRC/ui/lockui.py" --demo $d --shot "$OUT/$d.png" >/dev/null 2>&1 || echo "FAIL $d"
  done
  python3 "$SRC/ui/lockui.py" --demo typing --hard-pixel --shot "$OUT/typing-hard-pixel.png" >/dev/null 2>&1 || echo "FAIL hard"
'
ls "$OUT"
