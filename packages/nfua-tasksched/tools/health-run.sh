#!/bin/bash
# Nightly shell health run: the action of the proposed Task Scheduler task
# "Nightly shell health run" (the project notes). Not installed by anything here.
#
#   nfua-shell --doctor     read-only checks of the live shell
#   nfua-shell --test       every app's suite (~40 min), private screens only
#
# The shell tool is found through the library (nfua_common.apps: the new command, else the one
# it had before the rename).
#
# Both always run. Log: ~/.local/share/nfua/tasksched/health-run/health-run-YYYY-MM-DD-HHMM.log,
# the newest 7 are kept. Only when something failed: one critical notification whose body is
# the doctor's summary (if it failed), the "TOTAL:" line and the failing suite lines, and exit 1
# (the task's Last Run Result then reads "Exit code 1. (0x1)").
# Test stand-ins: NFUA_SHELL_BIN, HEALTH_NOTIFY, HEALTH_LOG_DIR.
set -u
B="${NFUA_SHELL_BIN:-$(python3 "$(dirname "$(realpath "$0")")/../wire.py" --command nfua-shell)}"
[ -x "$B" ] || { echo "health-run: the shell tool (nfua-shell) is not installed" >&2; exit 2; }
N=$(basename "$B")
NOTIFY="${HEALTH_NOTIFY:-notify-send}"
DIR="${HEALTH_LOG_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/nfua/tasksched/health-run}"
mkdir -p "$DIR" || exit 2
LOG="$DIR/health-run-$(date +%F-%H%M).log"
DOC="$DIR/.doctor.$$"
TST="$DIR/.test.$$"
"$B" --doctor >"$DOC" 2>&1; doc_rc=$?
"$B" --test >"$TST" 2>&1; test_rc=$?
{
    echo "== $(date '+%F %T')  $N --doctor (exit $doc_rc)"
    cat "$DOC"
    echo
    echo "== $(date '+%F %T')  $N --test (exit $test_rc)"
    cat "$TST"
} >"$LOG"
# keep the newest 7 logs (only this script's own dated files)
ls -1t "$DIR"/health-run-*.log 2>/dev/null | tail -n +8 | while IFS= read -r old; do rm -f -- "$old"; done
if [ "$doc_rc" -ne 0 ] || [ "$test_rc" -ne 0 ]; then
    body=""
    if [ "$doc_rc" -ne 0 ]; then
        body="Doctor: $(grep -E '^[0-9]+ checks, ' "$DOC" | tail -1)"$'\n'
        body+="$(grep -E '^(PROBLEM|UNKNOWN) ' "$DOC" | head -5)"$'\n'
    fi
    total=$(grep -E '^TOTAL: ' "$TST" | tail -1)
    body+="${total:-TOTAL: (no total line; $N --test exit $test_rc)}"$'\n'
    body+="$(grep -E '^not ok: ' "$TST" | sed 's/  .*//' | head -12)"
    rm -f "$DOC" "$TST"
    "$NOTIFY" -u critical -a "Task Scheduler" "Nightly health run failed" "$(printf '%s' "$body" | sed '/^$/d')"
    exit 1
fi
rm -f "$DOC" "$TST"
exit 0
