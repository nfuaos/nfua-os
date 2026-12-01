#!/bin/bash
# Body of ../crash.sh, run inside the shared harness (nfua_hidden).
OUT=$1; HERE=$2
T=$(mktemp -d "$OUT/env.XXXX")
export QT_QPA_PLATFORM=xcb
export XDG_CURRENT_DESKTOP=XFCE
export XDG_DATA_HOME=$T/data XDG_CACHE_HOME=$T/cache XDG_CONFIG_HOME=$T/cfg NFUA_CLIPBOARD_LOG=$OUT/daemon.log
unset CLAUDECODE ANTIGRAVITY_AGENT AGY_TOKEN SESSION_MANAGER   # never talk to the real session manager (XFCE)
mkdir -p $T/data $T/cache $T/cfg
cc -O2 -o $T/client "$HERE/client.c" -DRUN_PY="\"$HERE/run.py\"" && export NFUAC_CLIENT=$T/client
SMALL=$T/small; mkdir -p $SMALL
# Full-disk case without root: a private mount namespace (unshare -rm) holds a 6 MB tmpfs, then a nested
# user namespace maps us back to our own uid (the bus must see the real uid). Nothing on the host changes.
# Where unprivileged user namespaces are blocked the case is reported NOT TESTED: needs root.
if unshare -rm sh -c 'mount -t tmpfs -o size=6m,mode=700 tmpfs "$0" && unshare -U --map-user=$1 --map-group=$2 true' "$SMALL" $(id -u) $(id -g) 2>/dev/null; then
    export NFUAC_SMALLFS=$SMALL
else
    echo "     NOT TESTED: full-disk case needs root (unprivileged user namespaces blocked)" 
fi
if [ -n "$NFUAC_SMALLFS" ]; then
    unshare -rm sh -c 'mount -t tmpfs -o size=6m,mode=700 tmpfs "$0" && exec unshare -U --map-user=$1 --map-group=$2 python3 "$3" "$4" "$5"' \
        "$SMALL" $(id -u) $(id -g) "$HERE/tests/crash_test.py" "$OUT" "$HERE"; RC=$?
else
    python3 "$HERE/tests/crash_test.py" "$OUT" "$HERE"; RC=$?
fi
python3 "$HERE/run.py" --quit >/dev/null 2>&1
rm -rf "$T"
exit $RC
