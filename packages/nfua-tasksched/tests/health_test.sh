#!/bin/bash
# tools/health-run.sh with a stand-in nfua-shell and notify-send in a scratch folder
# (never the real nfua-shell, never a real notification). Run through nfua_noscreen.
set -u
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
cd "$(dirname "$(realpath "$0")")/.." || exit 2
T=$(mktemp -d "${TMPDIR:-/tmp}/health-test.XXXXXX")
export NFUA_SHELL_BIN="$T/nfua-shell" HEALTH_NOTIFY="$T/notify" HEALTH_LOG_DIR="$T/logs"
cat > "$T/notify" <<'X'
#!/bin/bash
printf '%s\n' "$@" > "$(dirname "$0")/notified"
X
cat > "$T/nfua-shell" <<'X'
#!/bin/bash
D=$(dirname "$0")
if [ "$1" = --doctor ]; then
    if [ -e "$D/doctor-bad" ]; then printf 'OK       a\nPROBLEM  units differ\n         - x\n\n12 checks, 1 with problems\n'; exit 1; fi
    printf 'OK       a\n\n12 checks, 0 with problems\n'; exit 0
fi
[ "$1" = --test ] && [ $# = 1 ] || { echo "called with $*"; exit 9; }
echo "calc:all    PASS  4503 passed, 0 failed  20 s"
if [ -e "$D/test-bad" ]; then
    echo "paint:all   FAIL  300 passed, 2 failed  40 s"
    echo "not ok: paint:all  /tmp/logs/paint-all.log"
    echo "not ok: snip:all  /tmp/logs/snip-all.log"
    printf '\nTOTAL: 9000 checks passed, 2 failed; 30 of 32 suites ok\n'; exit 1
fi
printf '\nTOTAL: 9000 checks passed, 0 failed; 32 of 32 suites ok\n'; exit 0
X
chmod +x "$T/notify" "$T/nfua-shell"

bash tools/health-run.sh; nfua_check $? "all good: exit 0"
[ ! -e "$T/notified" ]; nfua_check $? "all good: no notification"
n=$(ls "$T/logs"/health-run-*.log | wc -l); nfua_check $([ "$n" = 1 ]; echo $?) "a dated log ($n)"
grep -q "nfua-shell --test (exit 0)" "$T/logs"/health-run-*.log; nfua_check $? "log holds both runs"

touch "$T/test-bad"
bash tools/health-run.sh; nfua_check $([ $? = 1 ]; echo $?) "a failed suite: exit 1"
b=$(cat "$T/notified" 2>/dev/null)
echo "$b" | grep -qx "critical" && echo "$b" | grep -qx "Nightly health run failed"; nfua_check $? "critical notification" "$b"
echo "$b" | grep -q "^TOTAL: 9000 checks passed, 2 failed; 30 of 32 suites ok$" && echo "$b" | grep -qx "not ok: paint:all" \
  && echo "$b" | grep -qx "not ok: snip:all"; nfua_check $? "body: TOTAL line + failing suites" "$b"
! echo "$b" | grep -q "calc:all\|Doctor"; nfua_check $? "body: nothing else" "$b"

rm -f "$T/notified" "$T/test-bad"; touch "$T/doctor-bad"
bash tools/health-run.sh; nfua_check $([ $? = 1 ]; echo $?) "doctor problem: exit 1"
b=$(cat "$T/notified" 2>/dev/null)
echo "$b" | grep -q "^Doctor: 12 checks, 1 with problems$" && echo "$b" | grep -q "^PROBLEM  units differ" \
  && echo "$b" | grep -q "^TOTAL: 9000 checks passed, 0 failed"; nfua_check $? "body: doctor summary, then TOTAL (the test still ran)" "$b"

for i in 1 2 3 4 5 6 7 8 9; do touch -d "-$((i + 1)) days" "$T/logs/health-run-2026-01-0$i-0340.log"; done
touch "$T/logs/keep-me.txt"
bash tools/health-run.sh >/dev/null
n=$(ls "$T/logs"/health-run-*.log | wc -l); nfua_check $([ "$n" = 7 ]; echo $?) "only the newest 7 logs kept ($n)"
[ ! -e "$T/logs/health-run-2026-01-09-0340.log" ] && [ -e "$T/logs/keep-me.txt" ]; nfua_check $? "oldest dropped, other files untouched"
[ -z "$(ls -A "$T/logs" | grep '^\.')" ]; nfua_check $? "no temp files left"
rm -rf "$T"
nfua_summary
