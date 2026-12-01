#!/bin/bash
# The Explorer's window place under the real window manager (xfwm4, compositor off) on a hidden
# screen of the shared harness: maximise / restore, save and restore, close maximized and come
# back.  No mouse, no keys.  Never touches :0.
cd "$(dirname "$(readlink -f "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
nfua_hidden --app nfua-explorer --timeout 180 -- python3 tests/wm_inner.py 2>&1 | grep -v "propagateSizeHints\|qt.qpa.theme.gnome"
exit ${PIPESTATUS[0]}
