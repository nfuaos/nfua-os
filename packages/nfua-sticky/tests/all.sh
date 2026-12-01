#!/bin/bash
# Every test of Sticky Notes, through the shared harness only: never :0, never the real notes
# or settings (throwaway home), a private bus with a stand-in tray host.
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
    echo "$out" | grep -E "passed, [0-9]+ failed|quick starts" | tail -1
    echo "$out" | grep -E '^FAIL|Traceback|Error' | head -20
    nfua_count "$out" "$rc" "$label"
}
ONLY=${ONLY:-}
want() { [ -z "$ONLY" ] || [[ ",$ONLY," == *",$1,"* ]]; }
python3 -m py_compile run.py install.py nfua_sticky/*.py nfua_sticky/ui/*.py tests/*.py; nfua_check $? "everything compiles"
want store   && step store   nfua_noscreen python3 tests/test_store.py
want dark    && step dark    nfua_hidden --app nfua-sticky --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py dark
want light   && step light   nfua_hidden --app nfua-sticky --screen 3840x2160 --scale 2 --look fonts --env NFUA_SHELL_THEME=light --timeout 300 -- python3 tests/gui_test.py light
want cli     && step cli     nfua_hidden --app nfua-sticky --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/test_cli.py
want install && step install nfua_hidden --app nfua-sticky --no-wm --look fonts --timeout 120 -- bash tests/install_test.sh
want stage   && step stage   nfua_hidden --app nfua-sticky --no-wm --look fonts --timeout 600 -- python3 tests/test_system_stage.py   # the package + the user install unchanged
want quick   && step quick   nfua_hidden --app nfua-sticky --look fonts --timeout 300 -- python3 -c 'import os, subprocess, sys
r, w = os.pipe()
p1 = os.fork()
if p1 == 0:
    os.close(r); p2 = os.fork()
    if p2 == 0:
        cmd = ". \"$NFUA_COMMON/nfua_common/testing/hidden.sh\"; python3 run.py --set tray=false >/dev/null; nfua_quick_starts -n 20 --app nfua-sticky -- python3 run.py"
        rc = subprocess.run(["bash", "-c", cmd], stdout=w, stderr=w).returncode
        os.write(w, b"\0%d" % rc); os._exit(0)
    os.close(w); os._exit(0)
os.close(w); os.waitpid(p1, 0); data = bytearray()
with os.fdopen(r, "rb") as f:
    while (b := f.read(65536)): data.extend(b)
out, _, rc_b = data.rpartition(b"\0")
sys.stdout.buffer.write(out); sys.exit(int(rc_b) if rc_b.isdigit() else 1)'
nfua_summary
