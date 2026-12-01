#!/bin/bash
# The look sheet for the user: the window on a hidden 4K screen at 200 %, dark and light, read
# from the REAL Steam library, Games folder and menu entries (read only; nothing starts; Game
# Mode / Presets / overlay are the test stand-ins). Pictures go to OUT (default
# <apps>/notes/shots/nfua-games, not tracked by any repo).  GAMES="steam:570 steam:2357570" picks games.
# STANDIN=1: the test's stand-in library instead of the real one.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
OUT=${1:-$(dirname "$PWD")/notes/shots/nfua-games}
lib() { local d; for d in "$NFUA_COMMON" "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do d=${d%/}; case "$d" in *-dev) continue;; esac; [ -f "$d/nfua_common/testing/hidden.sh" ] && { echo "$d"; return; }; done; }
NFUA_COMMON=$(lib); export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
H=$(getent passwd "$(id -u)" | cut -d: -f6)
STEAM=$(realpath "$H/.steam/steam" 2>/dev/null)
for mode in dark light; do
  if [ -n "${STANDIN:-}" ]; then
    nfua_hidden --app nfua-games --screen 3840x2160 --scale 2 --look fonts --timeout 180 \
      -- python3 tools/look_sheet.py "$OUT" "$mode" ${GAMES:-}
  else
    nfua_hidden --app nfua-games --screen 3840x2160 --scale 2 --look fonts --timeout 180 \
      --env NFUA_GAMES_STEAM_ROOT="$STEAM" --env NFUA_GAMES_DIR="$H/Games" \
      --env NFUA_GAMES_DESKTOP_DIRS="$H/.local/share/applications:$H/Desktop" \
      -- python3 tools/look_sheet.py "$OUT" "$mode" ${GAMES:-}
  fi
done
