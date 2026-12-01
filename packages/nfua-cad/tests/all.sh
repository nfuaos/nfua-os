#!/bin/bash
# nfua-cad tests: hidden screens :100+ only, stand-ins for every real command.
# Last line: "N passed, M failed". NFUA_CAD_ONLY=show,raw,... limits the GUI sections.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
[ -n "$NFUA_COMMON" ] || NFUA_COMMON=$(python3 -I -c 'import sys; sys.path.insert(0, "."); from nfua_cad import lib; print(lib.LIB)')
export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
./build.sh >/dev/null || { echo "build failed"; echo "0 passed, 1 failed"; exit 1; }
SHOTS="${NFUA_CAD_SHOTS:-$PWD/shots}"
out=$(nfua_noscreen python3 tests/test_logic.py 2>&1);                     echo "$out" | grep -v '^PASS'; nfua_count "$out"
out=$(nfua_noscreen python3 tests/system_stage.py 2>&1);                  echo "$out" | grep -v '^PASS'; nfua_count "$out"   # package layout
out=$(bash tests/displaywait_test.sh 2>&1);                                   echo "$out" | grep -v '^PASS'; nfua_count "$out"
for look in dark light; do
  out=$(nfua_hidden --app nfua-cad --timeout 400 --env NFUA_SHELL_THEME=$look --env NFUA_CAD_SHOTS="$SHOTS" \
        --pass NFUA_CAD_ONLY --pass NFUA_CAD_LISTS -- python3 tests/gui_test.py 2>&1);            echo "$out" | grep -v '^PASS'; nfua_count "$out"
done
out=$(nfua_hidden --app nfua-cad --timeout 180 -- bash tests/install_test.sh 2>&1);             echo "$out" | grep -v "^PASS"; nfua_count "$out"
out=$(nfua_hidden --app nfua-cad --timeout 120 -- python3 tests/appicon_test.py 2>&1);          echo "$out" | grep -v "^PASS"; nfua_count "$out"
out=$(nfua_hidden --app nfua-cad --timeout 180 -- bash tests/build_test.sh 2>&1);               echo "$out" | grep -v "^PASS"; nfua_count "$out"
nfua_summary
