#!/bin/bash
# End to end on a hidden screen: private bus + runtime folder, throwaway HOME, the real
# xdg-desktop-portal on the PRIVATE bus (permission store let through, document portal = stand-in).
# Usage: bash tests/e2e.sh [light]     (pictures and logs: $E2E_OUT, default tests/out/e2e-<look>)
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(dirname "$PWD")/nfua-common}/nfua_common/testing/hidden.sh"
LOOK=${1:-dark}
export E2E_OUT=${E2E_OUT:-$PWD/tests/out/e2e-$LOOK}
mkdir -p "$E2E_OUT"; : > "$E2E_OUT/marks.jsonl"
export NFUA_FILEDIALOG_MARKS=$E2E_OUT/marks.jsonl
nfua_hidden --app nfua-filedialog --timeout 420 \
    --env GIO_USE_VFS=local --env GVFS_REMOTE_VOLUME_MONITOR_IGNORE=1 --env NFUA_SHELL_THEME=$LOOK \
    --pass E2E_OUT --pass NFUA_FILEDIALOG_MARKS --pass E2E_NO_CHROME --pass E2E_QT_PLUGIN_PATH --pass E2E_ELECTRON \
    -- python3 tests/e2e_inner.py
