#!/bin/bash
# Every test of NFUA Overlay, through the shared harness only: a private hidden screen and bus,
# a throwaway HOME, stand-in sound tracks (tone generators: never the real microphone or the
# real desktop sound), the processor encoder, ring and clips inside the test folder.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
lib() {
    local d
    for d in "$NFUA_COMMON" "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do
        d=${d%/}
        case "$d" in *-dev) continue;; esac
        [ -f "$d/nfua_common/testing/hidden.sh" ] && { echo "$d"; return; }
    done
}
NFUA_COMMON=$(lib); export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
step() {
    local label=$1; shift
    local out rc; out=$("$@" 2>&1); rc=$?
    echo "$out" | grep -E "passed, [0-9]+ failed" | tail -1
    echo "$out" | grep -E '^FAIL|Traceback|Error' | head -20
    nfua_count "$out" "$rc" "$label"
}
ONLY=${ONLY:-}
want() { [ -z "$ONLY" ] || [[ ",$ONLY," == *",$1,"* ]]; }
python3 -m py_compile run.py install.py nfua_overlay/*.py nfua_overlay/ui/*.py tests/*.py; nfua_check $? "everything compiles"
bash build.sh 2>&1 | grep -E 'error|warning' ; [ -x build/nfua-overlay-x ]; nfua_check $? "the helper builds without warnings"
want units  && step units  nfua_hidden --app nfua-overlay --no-wm --timeout 300 -- python3 tests/test_units.py
want helper && step helper nfua_hidden --app nfua-overlay --no-wm --screen 1920x1080 --timeout 200 -- python3 tests/test_helper.py
want bench  && step bench  nfua_hidden --app nfua-overlay --no-wm --timeout 300 -- python3 tests/test_bench.py
want gpu    && step gpu    nfua_hidden --app nfua-overlay --no-wm --timeout 200 -- python3 tests/test_gpu.py
want mon    && step mon    nfua_hidden --app nfua-overlay --no-wm --screen 3840x2160 --timeout 200 -- python3 tests/test_monitors.py
want dark   && step dark   nfua_hidden --app nfua-overlay --screen 3840x2160 --scale 2 --look fonts --pass-prefix NFUA_OVERLAY_SHOTS --timeout 300 -- python3 tests/test_panel.py dark
want light  && step light  nfua_hidden --app nfua-overlay --screen 3840x2160 --scale 2 --look fonts --pass-prefix NFUA_OVERLAY_SHOTS --timeout 300 -- python3 tests/test_panel.py light
want poff   && step poff   nfua_hidden --app nfua-overlay --no-wm --look fonts --timeout 120 -- env -u DISPLAY -u QT_SCREEN_SCALE_FACTORS -u SESSION_MANAGER QT_QPA_PLATFORM=offscreen python3 tests/test_panel_offscreen.py
want sdark  && step sdark  nfua_hidden --app nfua-overlay --screen 3840x2160 --scale 2 --look fonts --pass-prefix NFUA_OVERLAY_SHOTS --timeout 300 -- python3 tests/test_settings.py dark
want slight && step slight nfua_hidden --app nfua-overlay --screen 3840x2160 --scale 2 --look fonts --pass-prefix NFUA_OVERLAY_SHOTS --timeout 300 -- python3 tests/test_settings.py light
want hud    && step hud    nfua_hidden --app nfua-overlay --screen 3840x2160 --scale 2 --look fonts --pass-prefix NFUA_OVERLAY_SHOTS --timeout 400 -- python3 tests/test_hud.py dark
want hudl   && step hudl   nfua_hidden --app nfua-overlay --screen 3840x2160 --scale 2 --look fonts --pass-prefix NFUA_OVERLAY_SHOTS --timeout 400 -- python3 tests/test_hud.py light
want life   && step life   nfua_hidden --app nfua-overlay --screen 3840x2160 --scale 2 --look fonts --timeout 200 -- python3 tests/test_shell_life.py   # Browse…, QSS on Dark<->Light, idle quit vs Benchmarks
want clicks && step clicks nfua_hidden --app nfua-overlay --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/test_panel_clicks.py
want psig   && step psig   nfua_hidden --app nfua-overlay --screen 1920x1080 --scale 2 --look fonts --timeout 300 -- python3 tests/test_panel_signals.py
want install && step install nfua_hidden --app nfua-overlay --no-wm --look fonts --timeout 200 -- bash tests/install_test.sh
want gsr    && step gsr    nfua_hidden --app nfua-overlay --no-wm --screen 1280x720 --timeout 400 -- python3 tests/test_gsr.py
want gstop  && step gstop  nfua_hidden --app nfua-overlay --no-wm --screen 1280x720 --timeout 400 -- python3 tests/test_gsr_stop.py
want greplay && step greplay nfua_hidden --app nfua-overlay --no-wm --screen 1280x720 --timeout 400 -- python3 tests/test_gamereplay.py
want daemon && step daemon nfua_hidden --app nfua-overlay --no-wm --screen 1280x720 --timeout 400 -- python3 tests/test_daemon.py
want stage  && step stage  nfua_hidden --app nfua-overlay --no-wm --look fonts --timeout 400 -- python3 tests/test_system_stage.py
nfua_summary
