#!/bin/bash
# All tests of nfua_common. Never :0, never the real settings:
#   test_neutral.py       no display at all, throwaway folder
#   test_nfua.py          0.2.0: legacy, paths, font roles, assets, dbus, brand; 0.2.1: apps; 0.2.2: keys guard (no display)
#   test_installed.py     0.2.15: installed layout, scale from the screen, staged system install (fake root)
#   test_packaging.py     0.2.42: K1 Stage extensions, helper_path, is_live, automation guard, stage test helper, package.toml, wire template, Q5 fonts; 0.2.43: Stage.code .git file + packaging/, Stage.link, session service SystemdService
#   test_launchers.py     0.2.12: launcher icons follow icons.json (throwaway HOME, Qt offscreen)
#   test_moved.py         0.2.37: helpers moved in from the apps (snap, cpu, elf, Bluetooth, touchpads, airplane key, GPU parts)
#   test_airplane.py      0.2.34: nfua_common.airplane on a stand-in /sys + runner (no display)
#   test_gpu.py           0.2.10: nfua_common.gpu on the GPU sweep's stand-in trees (no display)
#   test_i18n.py          0.2.9: nfua_common.i18n: extract, compile, load, plurals, the unwrapped-text check
#   test_hw.py            0.2.8: nfua_common.hw against fake system roots (no display)
#   test_cpanel.py        0.2.3: the Control Panel tree and the address bar's logic (no display)
#   test_qt_offscreen.py  Qt's offscreen platform, throwaway HOME
#   stress_slots.py       0.2.18: slot pictures on the GUI thread vs decode threads + a Python message handler (watchdog)
#   test_display_wait.py  0.2.38/0.2.40: x11.wait_for_display / require_display / the lock's display gate, auth refusal, bounded 75s (stand-ins + private Xvfb :900 and up)
#   test_hidden.sh        private Xvfb + private D-Bus (own runtime folder) + throwaway HOME
#   tests/all.sh [neutral|qt|hidden]...     none = all
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. nfua_common/testing/hidden.sh
want=" ${*:-neutral qt hidden} "
python3 -m py_compile nfua_common/*.py nfua_common/*/*.py tests/*.py install-library.py
nfua_check $? "every file compiles"
bash -n nfua_common/testing/hidden.sh && bash -n tests/test_hidden.sh
nfua_check $? "the shell files parse"
run() {      # name, command...: PASS/FAIL lines are counted; a step that ended badly (exit, crash text, no result line) fails (0.1.27)
    local name=$1 out rc; shift
    out=$("$@" 2>&1); rc=$?
    printf '%s\n' "$out" | grep -v -e '^PASS' -e '[0-9] passed, [0-9]* failed'      # one result line only, at the end
    nfua_count "$out" "$rc" "$name" && nfua_check 0 "$name ran to its end"
}
case "$want" in *" neutral "*) run "neutral suite" nfua_noscreen python3 tests/test_neutral.py;; esac
case "$want" in *" neutral "*) run "new parts (0.2.0)" nfua_noscreen python3 tests/test_nfua.py;; esac
case "$want" in *" neutral "*) run "installed layout (0.2.15)" nfua_noscreen python3 tests/test_installed.py;; esac
case "$want" in *" neutral "*) run "packaging foundations (0.2.42)" nfua_noscreen python3 tests/test_packaging.py;; esac
case "$want" in *" neutral "*) run "launcher icons (0.2.12)" nfua_noscreen python3 tests/test_launchers.py;; esac
case "$want" in *" neutral "*) run "moved-in helpers (0.2.37)" nfua_noscreen python3 tests/test_moved.py;; esac
case "$want" in *" neutral "*) run "airplane mode (0.2.34)" nfua_noscreen python3 tests/test_airplane.py;; esac
case "$want" in *" neutral "*) run "graphics cards (0.2.10)" nfua_noscreen python3 tests/test_gpu.py;; esac
case "$want" in *" neutral "*) run "translations (0.2.9)" nfua_noscreen python3 tests/test_i18n.py;; esac
case "$want" in *" neutral "*) run "hardware (0.2.8)" nfua_noscreen python3 tests/test_hw.py;; esac
case "$want" in *" neutral "*) run "Control Panel tree (0.2.3)" nfua_noscreen python3 tests/test_cpanel.py;; esac
case "$want" in *" neutral "*) run "lock watch (0.2.51)" nfua_noscreen python3 tests/test_lockwatch.py;; esac
case "$want" in *" neutral "*) run "gameactive (0.2.53)" nfua_noscreen python3 tests/test_gameactive.py;; esac
case "$want" in *" qt "*) run "Qt offscreen suite" nfua_offscreen python3 tests/test_qt_offscreen.py;; esac
case "$want" in *" qt "*) run "slot pictures under decode threads (0.2.18)" nfua_offscreen python3 tests/stress_slots.py 10 6;; esac
case "$want" in *" hidden "*) run "display wait at a start (0.2.38, 0.2.40)" nfua_noscreen python3 tests/test_display_wait.py;; esac
case "$want" in *" hidden "*) run "hidden-screen suite" bash tests/test_hidden.sh;; esac
nfua_summary
