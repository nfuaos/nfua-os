#!/bin/bash
# Every test, each inside the shared harness (nfua_common nfua_hidden: throwaway HOME, private
# runtime folder, private D-Bus, private hidden screen; never :0): offscreen units, features,
# the Xfce tiles, the settings hook, the crash/stability pass, the server on the private bus,
# then the hidden end-to-end run under xfwm4.  ~5 min.  tests/all.sh
cd "$(dirname "$(realpath "$0")")" || exit 2
. "${NFUA_COMMON:-${WIN10COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}}/nfua_common/testing/hidden.sh"
H() { nfua_hidden --app nfua-actioncenter --no-wm --timeout 600 -- "$@"; }
R=0
run() { echo "== $1"; shift; "$@" 2>&1 | grep -v -E "does not support|not support raise" | grep -E "FAIL|passed|stress:|first paint|RSS|idle|Traceback|Error:"; [ "${PIPESTATUS[0]}" = 0 ] || R=1; }
run offscreen H python3 test_offscreen.py
run features H python3 test_features.py
run v2 H python3 test_v2.py
run fit H python3 test_fit.py
run b2 H python3 test_b2.py
run xfce H python3 test_xfce.py
run options H python3 test_options.py
run ha H python3 test_ha.py
run stress H python3 stress.py
run server H python3 test_server.py
run holds H python3 test_holds.py
run bluetooth H python3 test_bluetooth.py
run hardware H python3 test_hardware.py
run airplane-panel H python3 test_airplane_panel.py
run critical-close H python3 test_critical_close.py
run phonelink H python3 test_phonelink.py
run migrate H python3 test_migrate.py
run theme-light nfua_hidden --app nfua-actioncenter --no-wm --timeout 600 --env NFUA_SHELL_THEME=light -- python3 test_theme.py light
run theme-live H python3 test_theme.py live
run tiles H python3 test_tiles.py dark
run snip-cmd H python3 test_snip_cmd.py
run tile-slots H python3 test_tile_slots.py dark
run tile-slots-light nfua_hidden --app nfua-actioncenter --no-wm --timeout 600 --env NFUA_SHELL_THEME=light -- python3 test_tile_slots.py light
run net-tile H python3 test_net_tile.py dark
run net-tile-light nfua_hidden --app nfua-actioncenter --no-wm --timeout 600 --env NFUA_SHELL_THEME=light -- python3 test_net_tile.py light
run edit-link H python3 test_edit_link.py dark
run edit-link-light nfua_hidden --app nfua-actioncenter --no-wm --timeout 600 --env NFUA_SHELL_THEME=light -- python3 test_edit_link.py light
run tiles-light nfua_hidden --app nfua-actioncenter --no-wm --timeout 600 --env NFUA_SHELL_THEME=light -- python3 test_tiles.py light
run edges H python3 test_edges.py
run screens nfua_hidden --app nfua-actioncenter --no-wm --scale 0 --env QT_SCALE_FACTOR=2 --screen 5760x2160 --timeout 300 -- python3 test_screens.py
run screens-mixed nfua_hidden --app nfua-actioncenter --no-wm --scale 0 --env QT_SCALE_FACTOR=2 --screen 5760x2160 --timeout 300 -- python3 test_screens.py mixed
run prune H python3 test_prune.py
run appicon H python3 appicon_test.py
run system-stage H python3 test_system_stage.py
run wave-c2c H python3 test_wave_c2c.py
run lockwatch H python3 test_lockwatch.py
run perf-ac H python3 test_perf_actioncenter.py
run hidden-xfce ./run-hidden-xfce.sh
[ $R = 0 ] && echo "ALL PASSED" || { echo "SOME FAILED"; exit 1; }
