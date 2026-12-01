#!/bin/bash
# Every test: engine (sandbox Xfce session), window (hidden Xvfb).
# Nothing touches the real session; only a read-only inventory of it is taken.  ~6 min.
cd "$(dirname "$0")"
rc=0
echo "### engine";        python3 test_engine.py      | grep -E 'FAIL|checks passed|^==|ms per round' ; [ ${PIPESTATUS[0]} -eq 0 ] || rc=1
echo "### window";        python3 test_gui.py "$@"  | grep -E 'FAIL|checks passed|start-up|RESULT' ; [ ${PIPESTATUS[0]} -eq 0 ] || rc=1
echo "### app icon"                # a throwaway HOME: install.sh writes only there
T=$(mktemp -d "${TMPDIR:-/tmp}/autoruns-icon-XXXXXX")
env -u XDG_DATA_HOME -u XDG_CONFIG_HOME -u XDG_CACHE_HOME HOME="$T" python3 appicon_test.py | grep -E 'FAIL|appicon:' ; [ ${PIPESTATUS[0]} -eq 0 ] || rc=1
case "$T" in "${TMPDIR:-/tmp}"/autoruns-icon-??????) rm -rf -- "$T";; esac
echo "### admin shield"
python3 adminshield_test.py | grep -E 'FAIL|adminshield:' ; [ ${PIPESTATUS[0]} -eq 0 ] || rc=1
echo "### rename waves"
python3 rename_test.py | grep -E 'FAIL|rename:' ; [ ${PIPESTATUS[0]} -eq 0 ] || rc=1
echo "### catalog"
python3 catalog_test.py | grep -E 'FAIL|catalog:' ; [ ${PIPESTATUS[0]} -eq 0 ] || rc=1
echo "### --keys"                 # the key table, no display (throwaway HOME)
python3 keys_test.py | grep -E 'FAIL|keys:' ; [ ${PIPESTATUS[0]} -eq 0 ] || rc=1
echo "### session profiles"       # sandbox session; the real autostart folder is checked unchanged
python3 profile_test.py | grep -E 'FAIL|profile:' ; [ ${PIPESTATUS[0]} -eq 0 ] || rc=1
echo "### distro layout"           # packaged autostart entries + the Low-RAM sign-in step (sandbox); the real folder unchanged
python3 distro_test.py | grep -E 'FAIL|distro:' ; [ ${PIPESTATUS[0]} -eq 0 ] || rc=1
echo "### package stage"           # install.py --system --destdir (a fresh folder + HOME); install.sh unchanged
python3 test_system_stage.py | grep -E 'FAIL|system stage:' ; [ ${PIPESTATUS[0]} -eq 0 ] || rc=1
echo "### symbols"
python3 symbols_test.py | grep -E 'FAIL|symbols:' ; [ ${PIPESTATUS[0]} -eq 0 ] || rc=1
echo "### ui overhaul (offscreen)"
python3 ui_overhaul_test.py | grep -E 'FAIL|ui_overhaul:|passed, [0-9]+ failed' ; [ ${PIPESTATUS[0]} -eq 0 ] || rc=1
echo "### place"                    # reopens at its last place (winstate.remember), private hidden screen
LIB=$(cd .. && python3 -c 'import wire; print(wire._LIB)')       # the library, as the app finds it
( . "$LIB/nfua_common/testing/hidden.sh"
  nfua_hidden --app nfua-startup --timeout 120 -- python3 place_test.py ) 2>&1 | grep -E 'FAIL|place:|passed, [0-9]+ failed' ; [ ${PIPESTATUS[0]} -eq 0 ] || rc=1
echo "### fit"                      # X5: 1366x768 at 100 % (private hidden screen)
( . "$LIB/nfua_common/testing/hidden.sh"
  nfua_hidden --app nfua-startup --screen 1366x768 --scale 1 --timeout 120 -- python3 fit_test.py ) 2>&1 | grep -E 'FAIL|fit:|passed, [0-9]+ failed' ; [ ${PIPESTATUS[0]} -eq 0 ] || rc=1
echo "### all.sh exit $rc"
exit $rc
