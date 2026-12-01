# source tests/hidden-env.sh: start a private Xvfb + xfwm4 in the current folder; prints DISPLAY.
# Test X servers use :100 and up, never :0-:99 (LightDM needs :1.. for Switch user, :99 is Claude's
# own browser). Xvfb does not search upward from a given number, so try the next one when it refuses.
: > disp
for N in $(seq 100 199); do
  [ -e /tmp/.X$N-lock ] || [ -e /tmp/.X11-unix/X$N ] && continue
  Xvfb :$N -displayfd 5 -screen 0 3840x2160x24 -nolisten tcp 5>disp >/dev/null 2>&1 &
  XP=$!
  for i in $(seq 50); do [ -s disp ] && break; kill -0 $XP 2>/dev/null || break; sleep 0.1; done
  [ -s disp ] && break
  kill $XP 2>/dev/null; wait $XP 2>/dev/null
done
echo $XP > xvfb.pid
[ -s disp ] || { echo "no free test display :100-:199"; return 1; }
[ "$(cat disp)" -ge 100 ] || { echo "refusing display :$(cat disp) (tests use :100 and up)"; return 1; }
export DISPLAY=:$(cat disp)
unset SESSION_MANAGER XDG_SESSION_ID DESKTOP_STARTUP_ID
dbus-run-session -- xfwm4 --replace >xfwm.log 2>&1 &
echo $! > xfwm.pid
sleep 1.5
echo $DISPLAY
