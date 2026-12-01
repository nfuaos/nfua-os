#!/bin/bash
# All Voice Commands tests through the shared harness (nfua_common/testing/hidden.sh). Never
# touches :0, the real microphone or the real apps: parser / executor / daemon run with no display
# at all (every action a dry run), the window commands run on a private Xvfb with its own xfwm4.
# The daemon test uses the real Whisper model when it is cached (NFUA_VOICE_TEST_MODEL=0 skips).
cd "$(dirname "$(realpath "$0")")/.." || exit 2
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
RC=0
python3 -m py_compile wire.py hotkeys.py catalog.py parse.py actions.py osd.py voiced.py install.py history.py panel.py uk.py settings.py tests/*.py || RC=1
python3 -c 'import ast,sys; ast.parse(open("nfua-voice").read())' || RC=1
nfua_noscreen python3 tests/test_parse.py || RC=1
nfua_noscreen python3 tests/test_actions.py || RC=1
nfua_noscreen env NFUA_VOICE_TEST_MODEL="${NFUA_VOICE_TEST_MODEL:-1}" python3 tests/test_daemon.py || RC=1
nfua_noscreen python3 tests/test_install.py || RC=1
nfua_noscreen python3 tests/test_settings.py || RC=1
nfua_hidden --app nfua-voice --look fonts --timeout 120 -- python3 tests/test_x11.py || RC=1
nfua_hidden --app nfua-voice --timeout 180 -- python3 tests/test_hotkeys.py || RC=1      # its private xfconfd
nfua_hidden --app nfua-voice --look fonts --no-wm --timeout 150 -- env NFUA_VOICE_TEST_MODEL="${NFUA_VOICE_TEST_MODEL:-1}" python3 tests/test_menu_key.py || RC=1
nfua_hidden --app nfua-voice --look fonts --no-wm --timeout 60 -- python3 tests/test_osd.py || RC=1
nfua_hidden --app nfua-voice --look fonts,icons,themes --timeout 90 -- python3 tests/test_panel.py || RC=1
nfua_offscreen python3 tests/test_system_stage.py || RC=1
[ $RC = 0 ] && echo "ALL TESTS PASSED" || echo "TESTS FAILED"
exit $RC
