#!/bin/bash
# Slow suite "install": a quick ISO from the current tree, then a full install + first boot +
# layout check under UEFI, UEFI with Secure Boot and BIOS (tests/install.sh, about 13 min each).
set -u
here="$(cd "$(dirname "$0")/.." && pwd)"
cd "$here" || exit 1
if [ -z "${NFUA_ISO_BUILD:-}" ] && [ ! -d "$here/build" ]; then
    NFUA_ISO_BUILD="$(getent passwd "$(id -u)" | cut -d: -f6)/.cache/nfua-iso-build"; export NFUA_ISO_BUILD
fi
# --licence-report (quick test images only): gate A's licence problems are printed, not fatal, until
# every pinned repo has its root LICENSE and classed pictures (plan 3.1 step 7); personal stays fatal
./nfua-iso build --quick --licence-report || { echo "0 passed, 1 failed (build)"; exit 1; }
tp=0; tf=0
for fw in uefi secureboot bios; do
    echo "== $fw"
    out="$(bash "$here/tests/install.sh" "$fw" 2>&1)"
    echo "$out"
    line="$(echo "$out" | tail -1)"
    p="$(echo "$line" | sed -nE 's/^([0-9]+) passed, ([0-9]+) failed$/\1/p')"
    f="$(echo "$line" | sed -nE 's/^([0-9]+) passed, ([0-9]+) failed$/\2/p')"
    tp=$((tp + ${p:-0})); tf=$((tf + ${f:-1}))
done
echo "$tp passed, $tf failed"
[ $tf -eq 0 ]
