#!/bin/bash
# Body of ../run-hidden-xfce.sh, run inside the shared harness (nfua_hidden).
OUT=$1; HERE=$2
T=$(mktemp -d "$OUT/env.XXXX")
export QT_QPA_PLATFORM=xcb
export XDG_CURRENT_DESKTOP=XFCE QT_QPA_PLATFORMTHEME=qt6ct    # like ~/.xsessionrc; the daemon must override it
export XDG_CONFIG_HOME=$T/cfg XDG_DATA_HOME=$T/data XDG_CACHE_HOME=$T/cache XDG_STATE_HOME=$T/state
mkdir -p $T/shots
export NFUA_CLIPBOARD_SHOT_DIR=$T/shots
export NFUA_CLIPBOARD_LOG=$OUT/daemon.log NFUAC_XFCE=1 NFUA_CLIPBOARD_BIN_DIR=$T/home-bin
unset SESSION_MANAGER XDG_SESSION_ID XDG_SESSION_PATH DESKTOP_STARTUP_ID
export GTK_USE_PORTAL=0 LIBGL_ALWAYS_SOFTWARE=1 __GLX_VENDOR_LIBRARY_NAME=mesa
export PULSE_SERVER=unix:/nonexistent PIPEWIRE_REMOTE=/nonexistent
X=$T/cfg/xfce4/xfconf/xfce-perchannel-xml
mkdir -p $X $T/data $T/cache
cc -O2 -o $T/nfua-clipboard "$HERE/client.c" -DRUN_PY="\"$HERE/run.py\"" || exit 1
cat > $X/xfce4-keyboard-shortcuts.xml <<EOD
<?xml version="1.0" encoding="UTF-8"?>
<channel name="xfce4-keyboard-shortcuts" version="1.0">
  <property name="commands" type="empty">
    <property name="custom" type="empty">
      <property name="override" type="bool" value="true"/>
      <property name="Insert" type="string" value="$T/nfua-clipboard"/>
      <property name="&lt;Super&gt;v" type="string" value="$T/nfua-clipboard"/>
    </property>
  </property>
</channel>
EOD
printf '<?xml version="1.0" encoding="UTF-8"?>\n<channel name="xsettings" version="1.0"><property name="Net" type="empty"><property name="IconThemeName" type="string" value="breeze-dark"/></property></channel>\n' > $X/xsettings.xml
mkdir -p $T/home-bin
cp -r $REAL_HOME/.config/fontconfig $T/cfg/ 2>/dev/null
ln -s $REAL_HOME/.local/share/fonts $T/data/fonts; ln -s $REAL_HOME/.local/share/icons $T/data/icons 2>/dev/null
python3 "$NFUA_COMMON/nfua_common/testing/fake_sni_watcher.py" $OUT/sni.log & SNI=$!
# own xfconfd on OUR config home: a bus-activated one would inherit the bus's environment, not
# this script's, and never read the private shortcuts file above
/usr/lib/x86_64-linux-gnu/xfce4/xfconf/xfconfd > $OUT/xfconfd.log 2>&1 & XC=$!
sleep 0.5
xfwm4 --compositor=off --sm-client-disable > $OUT/xfwm4.log 2>&1 & WM=$!
xfsettingsd --no-daemon --sm-client-disable > $OUT/xfsettingsd.log 2>&1 & XS=$!
sleep 3
NFUA_CLIPBOARD_BIN_DIR=$T/home-bin python3 "$HERE/tests/hidden_test.py" "$OUT" "$HERE"; RC=$?
NFUA_CLIPBOARD_BIN_DIR=$T/home-bin python3 "$HERE/run.py" --quit >/dev/null 2>&1
sleep 0.3
kill $WM $XS $SNI $XC 2>/dev/null; wait $WM $XS $SNI $XC 2>/dev/null
rm -rf "$T"
exit $RC
