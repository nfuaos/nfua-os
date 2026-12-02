#!/bin/bash
# Snip full verification runner (never :0; offscreen + hidden Xvfb :100+).
set -u
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"

total_p=0
total_f=0
count() {
    local name=$1 out=$2 line p=0 f=0
    line=$(printf '%s\n' "$out" | grep -E "^[0-9]+/[0-9]+ checks passed|[a-z_]+: [0-9]+ passed, [0-9]+ failed" | tail -1)
    if printf '%s\n' "$line" | grep -q "checks passed"; then
        p=$(printf '%s\n' "$line" | sed -E 's#^([0-9]+)/([0-9]+) checks passed.*#\1#')
        local tot; tot=$(printf '%s\n' "$line" | sed -E 's#^([0-9]+)/([0-9]+) checks passed.*#\2#')
        f=$((tot - p))
    elif [ -n "$line" ]; then
        p=$(printf '%s\n' "$line" | sed -E 's/.*: ([0-9]+) passed, ([0-9]+) failed.*/\1/')
        f=$(printf '%s\n' "$line" | sed -E 's/.*: ([0-9]+) passed, ([0-9]+) failed.*/\2/')
    else
        p=$(printf '%s\n' "$out" | grep -c '^PASS ')
        f=$(printf '%s\n' "$out" | grep -c '^FAIL ')
        [ "$p$f" = "00" ] && f=1
    fi
    printf '%-24s %4d passed, %d failed\n' "$name" "$p" "$f"
    printf '%s\n' "$out" | grep -E "FAIL|Traceback|Error:" | head -8 | sed 's/^/    /'
    total_p=$((total_p + p))
    total_f=$((total_f + f))
}

count bar_and_color_test.py "$(nfua_offscreen python3 tests/bar_and_color_test.py 2>&1)"
count desktop_apps.sh "$(tests/desktop_apps.sh 2>&1)"
SCENARIOS=${*:-lifecycle,color,bar,ocrfail,escgrab,full,lock,delaygrab}
for sc in $(printf '%s' "$SCENARIOS" | tr ',' ' '); do
    count "stress($sc)" "$(python3 tests/stress.py --only "$sc" 2>&1)"
done

echo "all: $total_p passed, $total_f failed"
[ "$total_f" = 0 ]
