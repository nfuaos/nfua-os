#!/bin/bash
# Dictation tests through the shared harness: no display, private runtime folder, recorded audio
# instead of the microphone, fake gdbus / key sender for the paste path. Never touches :0.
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
# Whisper's venv is ignored by git, so a worktree or commit snapshot has none: this folder's own,
# else the one in the app's folder (nfua_common.apps.folder), else next to the installed command
# (nfua_common.apps.command, links resolved); $NFUA_DICTATE_PYTHON wins.
PY=${NFUA_DICTATE_PYTHON:-.venv/bin/python}
if [ -z "$NFUA_DICTATE_PYTHON" ] && [ ! -x "$PY" ]; then
    PY=$(PYTHONPATH="$NFUA_COMMON" python3 -c '
import os
from nfua_common import apps
places = [apps.folder("nfua-dictate")] + [os.path.dirname(os.path.realpath(c)) for c in [apps.command("nfua-dictate")] if c]
print(next((os.path.join(d, ".venv/bin/python") for d in places if d and os.path.exists(os.path.join(d, ".venv/bin/python"))), ""))')
fi
[ -n "$PY" ] && [ -x "$PY" ] || { echo "no Whisper venv (.venv here, in the app's folder or next to its command; set NFUA_DICTATE_PYTHON)"; exit 1; }
echo "Whisper venv: $PY"
RC=0
$PY -m py_compile wire.py hotkeys.py paste.py settings.py edit.py dictated.py osd.py speech_engine.py tests/*.py || RC=1
/usr/bin/python3 -m py_compile install.py || RC=1
python3 -c 'import ast; ast.parse(open("nfua-dictate").read())' || RC=1
nfua_noscreen $PY tests/test_paste.py || RC=1
nfua_noscreen $PY tests/test_edit.py || RC=1
nfua_noscreen $PY tests/test_hint.py || RC=1
nfua_noscreen /usr/bin/python3 tests/test_install.py || RC=1
nfua_noscreen $PY tests/test_log.py || RC=1
nfua_noscreen $PY tests/test_settings.py || RC=1
nfua_noscreen $PY tests/test_daemon.py || RC=1
nfua_offscreen /usr/bin/python3 tests/test_osd.py || RC=1      # the pill runs on the system Python (PyQt6)
nfua_offscreen /usr/bin/python3 tests/test_system_stage.py || RC=1
nfua_hidden --app nfua-dictate --no-wm --timeout 300 -- $PY tests/test_press.py || RC=1
nfua_hidden --app nfua-dictate --timeout 180 -- $PY tests/test_hotkeys.py || RC=1      # its private xfconfd
[ $RC = 0 ] && echo "ALL TESTS PASSED" || echo "TESTS FAILED"
exit $RC
