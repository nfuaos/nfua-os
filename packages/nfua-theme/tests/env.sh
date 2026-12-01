#!/bin/bash
# source tests/env.sh <workdir> [theme-name]: private Xvfb (4K) + private D-Bus + throwaway HOME +
# xfwm4 with a copy of the real xfwm4 settings and the built theme. Never touches :0 except
# reading its X resources / XSETTINGS (so text is drawn hard-pixel like the real session).
W=$(realpath "$1"); THEME=${2:-NFUA}
HERE=$(dirname "$(realpath "${BASH_SOURCE[0]}")")/..
mkdir -p "$W/home/.local/share/themes" "$W/home/.config" "$W/run"; chmod 700 "$W/run"
REAL_DISPLAY=${REAL_DISPLAY:-:0.0}
DISPLAY=$REAL_DISPLAY xrdb -query > "$W/xresources" 2>/dev/null
DISPLAY=$REAL_DISPLAY dump_xsettings > "$W/xsettings" 2>/dev/null
# FRAMES_SCALE=1 (or 2, default): GTK window scaling factor of the test session, as a sign-in at that
# scale would set it (Xft/DPI stays 96 for whole-number scales)
[ -n "$FRAMES_SCALE" ] && sed -i "s|^Gdk/WindowScalingFactor .*|Gdk/WindowScalingFactor $FRAMES_SCALE|" "$W/xsettings"
xfconf-query -c xfwm4 -l -v > "$W/xfwm4-real.txt"
# only the builds of this project's current theme names (+ the asked THEME): build/ is git-ignored and an
# older checkout keeps stale folders there (main's build/ still held the old-name builds from before
# phase 4; copying all of build/ put them into the test HOME and failed cli.sh's no-old-name checks)
for T in $(python3 "$HERE/make_theme.py" --theme-names 2>/dev/null) "$THEME"; do
  [ -d "$HERE/build/$T" ] && [ ! -e "$W/home/.local/share/themes/$T" ] && cp -a "$HERE/build/$T" "$W/home/.local/share/themes/"
done
unset SESSION_MANAGER XDG_SESSION_ID XDG_SESSION_PATH DESKTOP_STARTUP_ID DBUS_SESSION_BUS_ADDRESS
export HOME="$W/home" XDG_CONFIG_HOME="$W/home/.config" XDG_DATA_HOME="$W/home/.local/share" \
       XDG_CACHE_HOME="$W/home/.cache" XDG_RUNTIME_DIR="$W/run" XDG_CURRENT_DESKTOP=XFCE
unset GDK_SCALE GDK_DPI_SCALE QT_SCREEN_SCALE_FACTORS QT_QPA_PLATFORM
mkdir -p "$XDG_CONFIG_HOME/fontconfig"; cp "$(getent passwd "$(id -u)" | cut -d: -f6)/.config/fontconfig/fonts.conf" "$XDG_CONFIG_HOME/fontconfig/" 2>/dev/null
# Test X servers use :100 and up, never :0-:99 (LightDM needs :1.. for Switch user, :99 is Claude's
# own browser). Xvfb does not search upward from a given number, so try the next one when it refuses.
: > "$W/disp"
for N in $(seq 100 199); do
  [ -e /tmp/.X$N-lock ] || [ -e /tmp/.X11-unix/X$N ] && continue
  Xvfb :$N -displayfd 5 -screen 0 3840x2160x24 -nolisten tcp -noreset 5>"$W/disp" >/dev/null 2>&1 &
  XP=$!
  for i in $(seq 50); do [ -s "$W/disp" ] && break; kill -0 $XP 2>/dev/null || break; sleep 0.1; done
  [ -s "$W/disp" ] && break
  kill $XP 2>/dev/null; wait $XP 2>/dev/null
done
echo $XP > "$W/pids"
[ -s "$W/disp" ] || { echo "no free test display :100-:199"; return 1; }
export DISPLAY=:$(cat "$W/disp")
[ "$(cat "$W/disp")" -ge 100 ] || { echo "refusing display $DISPLAY (tests use :100 and up)"; return 1; }
xrdb -nocpp -load "$W/xresources"
# Private session bus: dbus-run-session with the private XDG_RUNTIME_DIR on its own command line
# (so nothing it activates lands in the real /run/user/<uid>) and no desktop portal. Its inner
# command only publishes the bus address and then sleeps; killing that sleep (pid in $W/pids,
# stop.sh) makes dbus-run-session end its bus daemon and exit.
export QT_NO_XDG_DESKTOP_PORTAL=1
: > "$W/bus"
XDG_RUNTIME_DIR="$W/run" QT_NO_XDG_DESKTOP_PORTAL=1 setsid dbus-run-session -- \
  sh -c 'printf "%s\n%s\n" "$$" "$DBUS_SESSION_BUS_ADDRESS" > "$1.tmp" && mv "$1.tmp" "$1"; exec sleep infinity' sh "$W/bus" \
  >/dev/null 2>&1 &
for i in $(seq 50); do [ -s "$W/bus" ] && break; sleep 0.1; done
[ -s "$W/bus" ] || { echo "private D-Bus did not start"; return 1; }
sed -n 1p "$W/bus" >> "$W/pids"
export DBUS_SESSION_BUS_ADDRESS=$(sed -n 2p "$W/bus")
case "$DBUS_SESSION_BUS_ADDRESS" in *"$W/run"*|unix:abstract=*|unix:tmpdir=*|unix:path=/tmp/*) ;; *) echo "unexpected bus $DBUS_SESSION_BUS_ADDRESS"; return 1;; esac
(setsid xsettingsd -c "$W/xsettings" >/dev/null 2>&1 & echo $! >> "$W/pids")
while read -r k v; do
  case "$k" in /general/workspace_names) continue;; esac
  case "$v" in true|false) t=bool;; ''|*[!0-9-]*) t=string;; *) t=int;; esac
  xfconf-query -c xfwm4 -n -p "$k" -t $t -s "$v" 2>/dev/null
done < "$W/xfwm4-real.txt"
xfconf-query -c xfwm4 -n -p /general/theme -t string -s "$THEME"
# the title font is frames' setting too (xfconf, not the theme): take it from the test's own settings
# (tests/isolate.sh: the default look), not from the copied live value
TF=$(python3 "$HERE/make_theme.py" --status 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin).get("title_font_value", ""))' 2>/dev/null)
[ -n "$TF" ] && xfconf-query -c xfwm4 -n -p /general/title_font -t string -s "$TF"
xfwm4 --replace > "$W/xfwm4.log" 2>&1 &
echo $! >> "$W/pids"
sleep 1.5
echo "test display $DISPLAY, theme $(xfconf-query -c xfwm4 -p /general/theme)"
cat > "$W/envvars" <<EOF
export DISPLAY=$DISPLAY DBUS_SESSION_BUS_ADDRESS='$DBUS_SESSION_BUS_ADDRESS' HOME=$HOME XDG_CONFIG_HOME=$XDG_CONFIG_HOME XDG_DATA_HOME=$XDG_DATA_HOME XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR XDG_CACHE_HOME=$XDG_CACHE_HOME XDG_CURRENT_DESKTOP=XFCE QT_NO_XDG_DESKTOP_PORTAL=1
unset SESSION_MANAGER GDK_SCALE GDK_DPI_SCALE
EOF
