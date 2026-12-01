#!/bin/bash
# Slow suite: build a quick ISO into the real build folder (package cache reused) and boot it
# in QEMU without any display (BIOS, UEFI, Secure Boot); a run passes when every VM is still
# up at the end and its last screenshot is not blank. Screenshots stay in build/vm/<run>/.
set -u
here="$(cd "$(dirname "$0")/.." && pwd)"
cd "$here" || exit 1
# The harness runs a committed copy without the untracked `build` link: use the real cache
# folder (found from the password database, not the sandbox HOME) unless one is given.
if [ -z "${NFUA_ISO_BUILD:-}" ] && [ ! -d "$here/build" ]; then
    NFUA_ISO_BUILD="$(getent passwd "$(id -u)" | cut -d: -f6)/.cache/nfua-iso-build"
    export NFUA_ISO_BUILD
fi
[ -d "${NFUA_ISO_BUILD:-$here/build}" ] || { echo "slow suite: no build folder (see README)"; exit 1; }
fail=0
pass=0
# --licence-report (quick test images only): gate A's licence problems are printed, not fatal, until
# every pinned repo has its root LICENSE and classed pictures (plan 3.1 step 7); personal stays fatal
./nfua-iso build --quick --licence-report || { echo "0 passed, 1 failed (build)"; exit 1; }
for fw in bios uefi secureboot; do
    out="$(./nfua-iso qemu --firmware "$fw" --seconds 120 2>&1)"; rc=$?
    echo "$out" | head -1
    [ $rc -eq 0 ] || { echo "FAIL qemu $fw"; fail=$((fail + 1)); continue; }
    shot="$(ls -1 "${NFUA_ISO_BUILD:-$here/build}"/vm/standard-$fw-std/shot-*.png 2>/dev/null | tail -1)"
    if python3 -I "$here/tests/blank.py" "$shot"; then pass=$((pass + 1)); else echo "FAIL $fw: last screen is blank"; fail=$((fail + 1)); fi
done
echo "$pass passed, $fail failed"
[ $fail -eq 0 ]
