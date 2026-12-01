#!/bin/bash
# tests/scalefile.sh [binary]: where edge-grab reads the shell scale: $NFUA_SHELL_SCALE_FILE,
# then $XDG_CONFIG_HOME/nfua/shell/scale.json. No display: edge-grab prints its zone sizes (EDGE_GRAB_DEBUG=1) before it opens one.
# No (valid) file (Wave B2, 2026-11-27; was a fixed 2): a fresh user's scale as nfua_common.scale.default_shell_scale():
# $NFUA_SHELL_SCALE_DEFAULT, else the screen's own (fit_scale of the widest connected monitor's EDID under
# $NFUA_SYSROOT/sys/class/drm, else the RandR monitor / X screen), read once the display is open: checked on a
# private Xvfb (:170 and up, never :0) with stand-in EDIDs (a fake sysfs). This PC's own file (scale 2) still wins.
# Then tests/displaywait.sh (the start without an answering X display; its checks are counted here).
cd "$(dirname "$(realpath "$0")")/.." || exit 1
W=$(mktemp -d); pass=0; fails=0
if [ -n "${1:-}" ]; then
    G=$(realpath "$1")
elif [ -x "./edge-grab" ]; then
    G=$(realpath "./edge-grab")
else
    cc -O2 -Wall -Wextra -o "$W/edge-grab" "./edge-grab.c" -lX11 -lXi -lXrandr -lXfixes || { echo "FAIL edge-grab build"; echo "0 passed, 1 failed"; exit 1; }
    G="$W/edge-grab"
fi
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
zone() { env -i HOME="$W/home" XDG_CONFIG_HOME="$W/cfg" EDGE_GRAB_DEBUG=1 "$@" "$G" 2>&1 | sed -n 's/^scale \([0-9.]*\): zone \([0-9]*\) px.*/\1 \2/p'; }
mkdir -p "$W/cfg/nfua/shell" "$W/home"
ok "no file, no display: no fixed scale (it waits for the screen)" '[ -z "$(zone)" ] && env -i HOME="$W/home" XDG_CONFIG_HOME="$W/cfg" EDGE_GRAB_DEBUG=1 "$G" 2>&1 | grep -q "taken from the screen"'
ok "no file, \$NFUA_SHELL_SCALE_DEFAULT=1.5 (the library's harness default): scale 1.5, zone 11" '[ "$(zone env NFUA_SHELL_SCALE_DEFAULT=1.5)" = "1.50 11" ]'
echo '{"scale": 9}' > "$W/bad.json"
ok "a file with no valid scale: the default too (1, zone 8; was 2)" '[ "$(zone env NFUA_SHELL_SCALE_FILE="$W/bad.json" NFUA_SHELL_SCALE_DEFAULT=1)" = "1.00 8" ]'

# ---- the screen's own scale, on a private Xvfb with stand-in EDIDs
free() { for n in $(seq "$1" "$2"); do [ -e /tmp/.X$n-lock ] || [ -e /tmp/.X11-unix/X$n ] || { echo $n; return; }; done; }
XN=$(free 170 199); XP=
if [ -z "$XN" ]; then echo "FAIL no free display number from :170"; fails=$((fails+1)); else
Xvfb :$XN -screen 0 1280x800x24 -nolisten tcp >/dev/null 2>&1 & XP=$!
trap '[ -n "$XP" ] && kill $XP 2>/dev/null' EXIT
for i in $(seq 50); do [ -e /tmp/.X11-unix/X$XN ] && break; sleep 0.1; done
edid() {  # edid DIR CONNECTOR STATUS W H WMM HMM: a 128-byte EDID with one preferred timing
    mkdir -p "$1/sys/class/drm/$2"; echo "$3" > "$1/sys/class/drm/$2/status"
    python3 -c '
import sys
w, h, wmm, hmm = map(int, sys.argv[2:6])
d = bytearray(128); d[0:8] = bytes([0, 255, 255, 255, 255, 255, 255, 0]); d[21], d[22] = wmm // 10, hmm // 10
t = d[54:72]; t[0], t[1] = 0x01, 0x1d; t[2], t[4] = w & 255, (w >> 8) << 4; t[5], t[7] = h & 255, (h >> 8) << 4
t[12], t[13], t[14] = wmm & 255, hmm & 255, ((wmm >> 8) << 4) | (hmm >> 8); d[54:72] = t
open(sys.argv[1], "wb").write(bytes(d))' "$1/sys/class/drm/$2/edid" "$4" "$5" "$6" "$7"
}
zonex() {  # zonex SYSROOT [VAR=value...]: the zone line once edge-grab has the screen
    rm -f "$W/zx"
    env -i PATH=/usr/bin:/bin HOME="$W/home" XDG_CONFIG_HOME="$W/cfg2" XDG_RUNTIME_DIR="$W/run" DISPLAY=:$XN \
        NFUA_SYSROOT="$1" EDGE_GRAB_DEBUG=1 "${@:2}" prlimit --core=1 -- "$G" 2>"$W/zx" & local p=$!
    for i in $(seq 60); do grep -q "^scale [0-9.]*: zone" "$W/zx" 2>/dev/null && break; sleep 0.05; done
    kill $p 2>/dev/null; wait $p 2>/dev/null
    sed -n 's/^scale \([0-9.]*\): zone \([0-9]*\) px.*/\1 \2/p' "$W/zx"
}
mkdir -p "$W/cfg2" "$W/run"; chmod 700 "$W/run"
edid "$W/s1" card0-eDP-1 connected 1366 768 344 194
ok "15.6\" 1366x768 laptop panel: scale 1, zone 8" '[ "$(zonex "$W/s1")" = "1.00 8" ]'
ok "... the vertical maximize preview outline scales too: 4 px at 100 % (a fixed 8 before)" 'grep -q "^scale 1.00: .*outline 4 px" "$W/zx"'
edid "$W/s2" card0-eDP-1 connected 1920 1080 344 194
ok "15.6\" 1080p panel: scale 1.5, zone 11" '[ "$(zonex "$W/s2")" = "1.50 11" ]'
edid "$W/s3" card0-DP-1 connected 3840 2160 597 336
ok "27\" 4K: scale 1.75, zone 12" '[ "$(zonex "$W/s3")" = "1.75 12" ]'
edid "$W/s4" card0-HDMI-A-1 disconnected 3840 2160 597 336; edid "$W/s4" card0-eDP-1 connected 1366 768 344 194
ok "a disconnected 4K connector is not counted: scale 1" '[ "$(zonex "$W/s4")" = "1.00 8" ]'
edid "$W/s5" card0-DP-1 connected 1920 1080 344 194; edid "$W/s5" card0-DP-2 connected 3840 2160 697 392
ok "two monitors: the widest decides (32\" 4K: 1.5)" '[ "$(zonex "$W/s5")" = "1.50 11" ]'
edid "$W/s6" card0-DP-1 connected 3840 2160 0 0
ok "no believable size, 2160 px high: 2" '[ "$(zonex "$W/s6")" = "2.00 13" ] && grep -q "(EDID)" "$W/zx"'
mkdir -p "$W/s7/sys/class/drm"
ok "no EDID at all: the RandR monitor of the 1280x800 screen (1)" '[ "$(zonex "$W/s7")" = "1.00 8" ] && grep -q "(RandR monitor)" "$W/zx"'
mkdir -p "$W/cfg2/nfua/shell"; echo '{"scale": 2}' > "$W/cfg2/nfua/shell/scale.json"
ok "a scale file (this PC: 2) still wins over a screen that asks 1.5" '[ "$(zonex "$W/s5")" = "2.00 13" ] && ! grep -q "from the screen" "$W/zx"'
ok "... outline 8 px at 200 % (as before on this PC)" 'grep -q "^scale 2.00: .*outline 8 px" "$W/zx"'
kill $XP 2>/dev/null; wait $XP 2>/dev/null; XP=
fi
echo '{"scale": 1.5}' > "$W/cfg/nfua/shell/scale.json"
ok "scale file (\$XDG_CONFIG_HOME/nfua/shell/scale.json) is read (scale 1.5, zone 11)" '[ "$(zone)" = "1.50 11" ]'
echo '{"scale": 2.5}' > "$W/s.json"
ok "\$NFUA_SHELL_SCALE_FILE wins (scale 2.5, zone 16)" '[ "$(zone env NFUA_SHELL_SCALE_FILE="$W/s.json")" = "2.50 16" ]'
# the start without an answering display (2026-11-26): tests/displaywait.sh, counted here
out=$(bash tests/displaywait.sh "$G" 2>&1); echo "$out" | grep -vE "^[0-9]+ passed, [0-9]+ failed$"
n=$(echo "$out" | sed -n 's/^\([0-9]*\) passed, \([0-9]*\) failed$/\1 \2/p' | tail -1)
if [ -n "$n" ]; then pass=$((pass + ${n% *})); fails=$((fails + ${n#* })); else echo "FAIL tests/displaywait.sh printed no result line"; fails=$((fails + 1)); fi
python3 -c "import shutil,sys,tempfile; p=sys.argv[1]; assert p.startswith(tempfile.gettempdir()+'/tmp.'); shutil.rmtree(p)" "$W"
echo "$pass passed, $fails failed"
[ $fails = 0 ]
