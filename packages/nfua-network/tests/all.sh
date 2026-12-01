#!/bin/bash
# Network Settings: every suite. Never touches :0, the real NetworkManager or the real system bus:
#  - a stand-in NetworkManager (tests/fakenm.py) on a private dbus-daemon in the test's work folder serves
#    every test; inside the harness the program refuses the real system bus, reads included;
#  - windows on a private hidden screen (:100+) with a throwaway HOME (nfua_hidden);
#  - the real NetworkManager's profiles, devices and radios are fingerprinted read-only (nmcli -t) before and
#    after: they must be unchanged.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
_find_lib() {
    local d
    for d in "$NFUA_COMMON" "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do
        d=${d%/}
        case "$d" in *-dev) continue;; esac
        [ -f "$d/nfua_common/testing/hidden.sh" ] && { echo "$d"; return; }
    done
}
. "$(_find_lib)/nfua_common/testing/hidden.sh"
step() {        # step <label> <command...>: one line per suite, every FAIL line shown
    local label=$1; shift
    local out rc
    out=$("$@" 2>&1); rc=$?
    echo "$out" | grep -E "passed, [0-9]+ failed|quick starts" | tail -1 | sed "s/^/$label: /"
    echo "$out" | grep -E '^FAIL|Traceback|Error' | head -20
    nfua_count "$out" "$rc"
}
REAL_BEFORE=$(python3 -I tests/realnm.py)
python3 -m py_compile run.py install.py nfua_network/*.py nfua_network/ui/*.py tests/*.py; nfua_check $? "everything compiles"
# A program or test file that .gitignore hides passes in the worktree but never reaches main
# (2026-11-19: tests/fakesecrets.py matched "*secret*", main's agent suite had no stand-in keyring).
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    HIDDEN=$(git ls-files --others --ignored --exclude-standard -- '*.py' '*.sh' '*.json' '*.desktop' '*.svg' '*.png' \
             | grep -v '/__pycache__/' | grep -v '^shots/')
    [ -z "$HIDDEN" ]; nfua_check $? "no program or test file hidden by .gitignore${HIDDEN:+: $(echo $HIDDEN)}"
fi
! grep -nE "[\"'](sudo|pkexec|nmcli)[\"']|shell=True|os\.system|os\.popen" run.py nfua_network/*.py nfua_network/ui/*.py
nfua_check $? "no sudo / pkexec / nmcli call and no shell in the program"
python3 -I -c "import json,sys; d=json.load(open('assets/slots.json')); sys.exit(0 if d['app']=='network' and len(d['slots'])>=30 else 1)"
nfua_check $? "icon slot manifest present"
PYTHONPATH="$NFUA_COMMON_ROOT" python3 -m nfua_common.assets --check assets/slots.json | python3 -c "import json,sys; d=json.load(sys.stdin); sys.exit(1 if d['problems'] else 0)"
nfua_check $? "icon slot manifest passes the library's check"
step logic nfua_hidden --app nfua-network --no-wm --timeout 120 -- python3 -u tests/test_logic.py
step wifi_uaf nfua_hidden --app nfua-network --no-wm --timeout 120 -- python3 -u tests/test_wifi_uaf.py
step bus   nfua_hidden --app nfua-network --no-wm --timeout 300 -- python3 -u tests/test_bus.py
step cli   nfua_hidden --app nfua-network --no-wm --timeout 300 -- python3 -u tests/test_cli.py
mkdir -p shots
step gui   nfua_hidden --app nfua-network --no-wm --scale 2 --look fonts --env NFUA_NETWORK_SHOTS="$PWD/shots" \
               --timeout 400 -- python3 -u tests/gui_test.py
step fit   nfua_hidden --app nfua-network --scale 1 --screen 1366x768 --look fonts --timeout 300 -- python3 -u tests/fit_test.py   # X5: 1366x768 at 100 %
step agent nfua_hidden --app nfua-network --no-wm --scale 2 --look fonts --env NFUA_NETWORK_SHOTS="$PWD/shots" \
               --timeout 300 -- python3 -u tests/test_agent.py
step appicon nfua_hidden --app nfua-network --no-wm --look fonts --env NFUA_NETWORK_SHOTS="$PWD/shots" --timeout 200 -- \
               python3 -u tests/test_appicon.py
step install nfua_hidden --app nfua-network --no-wm --look fonts --timeout 120 -- bash tests/install_test.sh
step stage nfua_hidden --app nfua-network --no-wm --timeout 300 -- python3 -u tests/test_system_stage.py   # the package's staged install
step quickstart nfua_hidden --app nfua-network --no-wm --look fonts --timeout 300 -- \
               bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_quick_starts -n 20 --app nfua-network -- python3 run.py'
[ "$(python3 -I tests/realnm.py)" = "$REAL_BEFORE" ]; nfua_check $? "the real NetworkManager and proxy settings are unchanged (profiles, devices, radios, proxy)"
nfua_summary
