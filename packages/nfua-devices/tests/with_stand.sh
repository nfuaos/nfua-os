#!/bin/bash
# Inside nfua_hidden: start the stand-ins in the session's work folder, run the command, stop
# them by pid.   bash tests/with_stand.sh [stand.py options] -- command...
opts=()
while [ $# -gt 0 ] && [ "$1" != "--" ]; do opts+=("$1"); shift; done
shift
[ -n "${W:-}" ] && [ -d "$W" ] || { echo "FAIL with_stand.sh: no work folder (\$W): run it inside nfua_hidden"; exit 1; }
exports=$(python3 tests/stand.py "$W/stand-$$" "${opts[@]}") || { echo "FAIL the stand-ins did not start"; exit 1; }
eval "$exports"
[ -n "${NFUA_DEVICES_SYSTEM_BUS:-}" ] && [ -n "${NFUA_DEVICES_ROOT:-}" ] || { echo "FAIL stand-in variables missing"; exit 1; }
trap 'kill $NFUA_DEVICES_STAND_PIDS 2>/dev/null' EXIT
"$@"
