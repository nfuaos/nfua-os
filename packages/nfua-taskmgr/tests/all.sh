#!/bin/bash
# Every test. Each one runs on its own private X screen (Xvfb on :100 and up, never :0-:99) with a private
# D-Bus session and its own config folders; only processes / units the tests start
# themselves are ever signalled.   ~12 min   (tests/all.sh --quick: ~6 min, shorter measurements)
#   TM_BIN=/path/to/nfua-taskmgr tests/all.sh    test another build (e.g. build-asan)
#   ONLY=tabs tests/all.sh                        one suite (endtask, app, tabs, hooks, theme, install, system_stage, look, gpu, gpulayout, cpu, disks, units, actions, privileges, idle, screen, display, perf)
cd "$(dirname "$0")"
rc=0
# The build the tests use. The folder's own build/ only when it is newer than every source file:
# an export (`nfua-shell --test taskmgr --tree …` leaves out the 370 MB build folder) or a folder
# whose build is older than its sources (a pulled commit, a link to the live folder) gets a fresh
# build in a private folder under ~/.cache, removed at the end; so does a build/ without the test helpers. Nothing is written to the tested folder.
if [ -z "$TM_BIN" ] && [ -z "$TM_BUILD" ]; then
    SRCS="../src ../helper ../CMakeLists.txt ../tests/dummies.c ../tests/xclose.c ../tests/strut.c ../tests/fakenvml.c ../tests/opencount.c ../tests/capfail.c"
    # The test helpers too: install.py builds only the app and the GPU helper, so a live build/
    # can be fresh and still lack them (tm-fakenvml was missing there, 2026-11-19).
    HELPERS_OK=1
    for h in nfua-taskmgr-gpu nfua-taskmgr-gpu-pmu tm-dummies tm-xclose tm-strut libtm-fakenvml.so libtm-opencount.so libtm-capfail.so; do [ -e "../build/$h" ] || HELPERS_OK=; done
    if [ ! -x ../build/nfua-taskmgr ] || [ -z "$HELPERS_OK" ] || [ -n "$(find $SRCS -newer ../build/nfua-taskmgr -print -quit 2>/dev/null)" ]; then
        mkdir -p "$HOME/.cache/nfua-taskmgr-tests"
        TM_BUILD=$(mktemp -d "$HOME/.cache/nfua-taskmgr-tests/build.XXXXXX") || { echo "   FAIL no build folder"; exit 1; }
        export TM_BUILD
        trap 'case "$TM_BUILD" in "$HOME"/.cache/nfua-taskmgr-tests/build.??????) rm -rf -- "$TM_BUILD" ;; esac' EXIT
        echo "### build ($( [ ! -x ../build/nfua-taskmgr ] && echo "no build/nfua-taskmgr" || { [ -z "$HELPERS_OK" ] && echo "build/ lacks the test helpers"; } || echo "build/ is older than the sources") in $(cd .. && pwd); building in $TM_BUILD)"
        { cmake -S .. -B "$TM_BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Release >/dev/null && cmake --build "$TM_BUILD" >/dev/null; } 2>&1 | tail -20
        [ -x "$TM_BUILD/nfua-taskmgr" ] || { echo "   FAIL the build"; echo "### all.sh exit 1"; exit 1; }
    fi
fi
. ./privatebus.sh                                     # stand-ins for the shell's own services + the portals; core limit
run() {
    echo "### $1"
    shift
    # The private bus gets its own runtime folder: services it activates (portals, keyring) must
    # never land in the real /run/user/<uid> (a run once killed the real document portal).
    local R
    R=$(mktemp -d "/run/user/$(id -u)/w10tm.XXXXXX") || { echo "no private runtime folder"; rc=1; return; }
    # ...but the user's systemd manager stays reachable: the Services tab lists the real units (read only).
    ln -s "/run/user/$(id -u)/systemd" "$R/systemd"
    # ...and never starts a live shell app or a portal: their names lead to stand-ins that refuse
    # (tests/privatebus.sh); every process, the bus and what it activates too, has a 1-byte core limit.
    tm_private_services "$R"
    XDG_RUNTIME_DIR=$R QT_NO_XDG_DESKTOP_PORTAL=1 $(tm_nocore) timeout 900 dbus-run-session -- python3 "$@" 2>&1 | grep -E '^ +FAIL|^== |^   [a-zA-Z]|Traceback|Error'
    [ "${PIPESTATUS[0]}" -eq 0 ] || rc=1
    [ -s "$R/activations.log" ] && echo "   (private bus: refused to start $(sort -u "$R/activations.log" | tr '\n' ' '))"
    case "$R" in /run/user/*/w10tm.??????) rm -rf -- "$R" ;; esac
}
# The looks suite presses real keys: it runs on the shared harness's hidden screen (the library's
# nfua_hidden: private Xvfb, bus, runtime folder and throwaway HOME), where the shared key sender is allowed to work.
LIB="${NFUA_COMMON:-}"
if [ -z "$LIB" ]; then
    APPS="$(cd ../.. && pwd)"                        # this script runs in tests/ (cd above)
    for d in nfua-common; do [ -d "$APPS/$d" ] && { LIB="$APPS/$d"; break; }; done
fi
. "$LIB/nfua_common/testing/hidden.sh"
run_look() {
    echo "### looks"
    nfua_hidden --app nfua-taskmgr --timeout 900 --pass TM_BIN --pass TM_BUILD -- python3 test_look.py 2>&1 | grep -E '^ +FAIL|^== |^   [a-zA-Z]|Traceback|Error|Refused'
    [ "${PIPESTATUS[0]}" -eq 0 ] || rc=1
}
[ "$ONLY" = look ] && { run_look; echo "### all.sh exit $rc"; exit $rc; }
[ -n "$ONLY" ] && { run "$ONLY" "test_$ONLY.py"; echo "### all.sh exit $rc"; exit $rc; }
run "end task"      test_endtask.py
run "app"           test_app.py
run "tabs"          test_tabs.py
run "hooks"         test_hooks.py
run "theme"         test_theme.py
run "install"       test_install.py
run "system stage"  test_system_stage.py                  # the package: staged, built with installed paths, postinst; the user install unchanged
echo "### app icon"
nfua_hidden --app nfua-taskmgr --timeout 300 --pass TM_BIN --pass TM_BUILD -- python3 appicon_test.py 2>&1 | grep -E '^ +FAIL|^== |Traceback|Error'
[ "${PIPESTATUS[0]}" -eq 0 ] || rc=1
run_look
run "gpu"           test_gpu.py
run "gpu layout"    test_gpulayout.py
run "cpu"           test_cpu.py
run "disks"         test_disks.py
run "units"         test_units.py
run "actions"       test_actions.py
run "privileges"    test_privileges.py
run "idle"          test_idle.py
run "screen"        test_screen.py
run "display"       test_display.py
run "performance"   test_perf.py "$@"
echo "### all.sh exit $rc"
exit $rc
