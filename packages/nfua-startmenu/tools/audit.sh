#!/bin/bash
# audit.py inside the shared harness: private hidden screen and bus, the REAL home read only
# (audit.py builds every launch command from the real launchers and icons; it launches nothing).
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
nfua_hidden --app nfua-startmenu --real-home --no-wm --timeout 240 --pass PATH \
    --env XDG_CURRENT_DESKTOP=XFCE --env NFUA_STARTMENU_DRYRUN=1 -- python3 audit.py
