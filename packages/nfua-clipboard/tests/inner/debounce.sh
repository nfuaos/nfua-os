#!/bin/bash
# Body of ../debounce.sh, run inside the shared harness (nfua_hidden).
OUT=$1; HERE=$2
T=$(mktemp -d "$OUT/env.XXXX")
export QT_QPA_PLATFORM=xcb
export XDG_CURRENT_DESKTOP=XFCE
export XDG_DATA_HOME=$T/data XDG_CACHE_HOME=$T/cache NFUA_CLIPBOARD_LOG=$OUT/daemon.log
unset SESSION_MANAGER   # never talk to the real session manager (XFCE)
mkdir -p $T/data $T/cache
python3 "$HERE/run.py" --daemon 2>$OUT/daemon.err & D=$!
sleep 2
python3 "$HERE/tests/debounce_test.py" "$OUT" "$HERE"; RC=$?
python3 "$HERE/run.py" --quit >/dev/null; wait $D
du -sh $T/data/nfua/clipboard >> $OUT/disk.txt
rm -rf "$T"
exit $RC
