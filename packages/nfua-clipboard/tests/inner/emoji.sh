#!/bin/bash
# Body of ../emoji.sh, run inside the shared harness (nfua_hidden).
OUT=$1; HERE=$2
T=$(mktemp -d "$OUT/env.XXXX")
export QT_QPA_PLATFORM=xcb
export XDG_CONFIG_HOME=$T/cfg XDG_DATA_HOME=$T/data XDG_CACHE_HOME=$T/cache XDG_STATE_HOME=$T/state
export NFUA_CLIPBOARD_LOG=$OUT/daemon.log NFUAC_XFCE=1 NFUA_CLIPBOARD_BIN_DIR=$T/home-bin NFUA_CLIPBOARD_NO_TRAY=1
unset SESSION_MANAGER XDG_SESSION_ID XDG_SESSION_PATH DESKTOP_STARTUP_ID
export GTK_USE_PORTAL=0 LIBGL_ALWAYS_SOFTWARE=1 __GLX_VENDOR_LIBRARY_NAME=mesa
mkdir -p $T/cfg $T/data $T/cache $T/home-bin
cc -O2 -o $T/nfua-clipboard "$HERE/client.c" -DRUN_PY="\"$HERE/run.py\"" || exit 1
export EMOJI_CLIENT=$T/nfua-clipboard
xfwm4 --compositor=off --sm-client-disable > $OUT/xfwm4.log 2>&1 & WM=$!
sleep 2
python3 "$HERE/tests/emoji_hidden_test.py" "$OUT" "$HERE"; RC=$?
python3 "$HERE/run.py" --quit >/dev/null 2>&1
sleep 0.3
kill $WM 2>/dev/null; wait $WM 2>/dev/null
rm -rf "$T"
exit $RC
