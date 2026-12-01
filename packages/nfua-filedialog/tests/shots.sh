#!/bin/bash
# Pictures of every mode in one look: bash tests/shots.sh dark|light [OUTDIR]
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(dirname "$PWD")/nfua-common}/nfua_common/testing/hidden.sh"
LOOK=${1:-dark}
OUT=${2:-$PWD/tests/out/shots}
mkdir -p "$OUT"; export SHOTS_OUT=$OUT
export NFUA_FILEDIALOG_MARKS=$OUT/marks-$LOOK.jsonl; : > "$NFUA_FILEDIALOG_MARKS"
nfua_hidden --app nfua-filedialog --timeout 300 \
    --env GIO_USE_VFS=local --env GVFS_REMOTE_VOLUME_MONITOR_IGNORE=1 --env NFUA_SHELL_THEME=$LOOK \
    --pass SHOTS_OUT --pass NFUA_FILEDIALOG_MARKS \
    -- python3 tests/shots_inner.py "$OUT" "$LOOK"
