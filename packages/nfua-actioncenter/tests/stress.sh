#!/bin/bash
# Crash/stability pass inside the shared harness (private bus, throwaway HOME; see stress.py).
cd "$(dirname "$(realpath "$0")")" || exit 2
. "${NFUA_COMMON:-${WIN10COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}}/nfua_common/testing/hidden.sh"
nfua_hidden --app nfua-actioncenter --no-wm --timeout 600 -- python3 stress.py
