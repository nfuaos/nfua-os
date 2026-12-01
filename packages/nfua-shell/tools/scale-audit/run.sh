#!/bin/bash
# Scale pass: the whole shell drawn at 100 / 150 / 200 / 250 % on private hidden screens (report only).
#   tools/scale-audit/run.sh [OUT] [scales…]     default OUT <nfua-shell>/scale-audit-out, scales 1 1.5 2 2.5
# Each scale is one whole-shell sandbox (tests/shell.sh with W10SHELL_SCALE and this folder's
# scale_inner.py); pictures in OUT/shots/<percent>/, sheets in OUT/sheets/.
HERE=$(dirname "$(realpath "$0")")
OUT=$(realpath -m "${1:-$HERE/../../scale-audit-out}"); shift
SCALES=("$@"); [ ${#SCALES[@]} -eq 0 ] && SCALES=(1 1.5 2 2.5)
mkdir -p "$OUT/shots" "$OUT/logs"
for s in "${SCALES[@]}"; do
    echo "== scale $s"
    SCALE_SHOTS="$OUT/shots" W10SHELL_SCALE=$s W10SHELL_INNER="$HERE/scale_inner.py" SHELL_TEST_TIMEOUT=1500 \
        bash "$HERE/../../tests/shell.sh" > "$OUT/logs/scale-$s.log" 2>&1
    echo "exit $?"; grep -E "^(VIEW|MISS)" "$OUT/logs/scale-$s.log" | awk '{print $1}' | sort | uniq -c
done
python3 "$HERE/sheet.py" "$OUT/shots" "$OUT/sheets"
