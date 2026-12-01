#!/bin/bash
# tests/app-test.sh [workdir]: runs examples/app-window (a Chrome --app window of a local test
# page) with this project's nfua-window-memory on a private 4K Xvfb + throwaway xfwm4 with a throwaway
# Chrome profile, and checks the window comes back at its saved spot and size: Chrome not
# running, Chrome already running, and an older app window still open (minimized). Never
# touches :0. No network needed.
HERE=$(dirname "$(realpath "$0")")
# the event-driven recorder's own suite (tests/track_test.py, its own private screen) rides along here until
# apps.toml gives it a row of its own (then NFUA_WM_SPLIT=1); its summary line is counted by the harness
track_rc=0
if [ -z "$NFUA_WM_SPLIT" ]; then python3 "$HERE/track_test.py"; track_rc=$?; fi
W=${1:-$(mktemp -d /tmp/wm-app-test.XXXX)}; rm -rf "$W"; mkdir -p "$W"
source "$HERE/app-env.sh" "$W" >/dev/null || exit 1
STATE="$XDG_STATE_HOME/nfua/window-memory/spots/test-app"
fail=0; n=0
ok()  { n=$((n+1)); echo "ok   $*"; }
bad() { n=$((n+1)); fail=$((fail+1)); echo "FAIL $*"; }
cleanup() { # never kill by name: only the test browser, by pid, found by its own profile folder
            for p in $(ps -eo pid,args | awk -v d="user-data-dir=$W/chrome" 'index($0, d){print $1}'); do
                [ "$p" != "$$" ] && kill $p 2>/dev/null; done
            for p in $(ps -eo pid,args | awk '/[w]indow-memory track test-app/{print $1}'); do
                grep -qz "XDG_STATE_HOME=$W/state" /proc/$p/environ 2>/dev/null && kill $p; done
            "$FR/stop.sh" "$W"; }
trap cleanup EXIT

app_windows() { X search --onlyvisible --classname "$APP_CLASS" | sort; }
# frame x, frame y, client w, client h (what window-memory saves)
spot() { local g; g=$(X getwindowgeometry --shell "$1") || return 1; eval "$g"
         local e; e=$(xprop -id "$1" _NET_FRAME_EXTENTS | sed 's/.*= //; s/,//g'); set -- $e
         echo "$((X - $1)) $((Y - $3)) $WIDTH $HEIGHT"; }
launch() {  # launch the app window, print the new window id
    local before new; before=$(app_windows)
    app-window test-app "$APP_URL" >/dev/null 2>&1 & disown
    for _ in $(seq 100); do
        new=$(comm -13 <(echo "$before") <(app_windows) | tail -1); [ -n "$new" ] && break; sleep 0.01
    done
    spot "$new" > "$W/first"   # where it showed up first (must already be the saved spot)
    sleep 3   # let Chrome and window-memory settle
    echo "$new"; }
set_spot() {
    python3 -c '
import ctypes, sys
X = ctypes.CDLL("libX11.so.6")
X.XOpenDisplay.restype = ctypes.c_void_p
X.XOpenDisplay.argtypes = [ctypes.c_char_p]
X.XResizeWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_uint, ctypes.c_uint]
X.XMoveWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int]
X.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
X.XCloseDisplay.argtypes = [ctypes.c_void_p]
w, x, y, ww, hh = (int(a) for a in sys.argv[1:6])
d = X.XOpenDisplay(None)
X.XResizeWindow(d, w, ww, hh)
X.XMoveWindow(d, w, x, y)
X.XSync(d, 0)
X.XCloseDisplay(d)
' "$1" "$2" "$3" "$4" "$5"
    sleep 1.5
}
close() { X windowactivate --sync "$1" 2>/dev/null; X key --window "$1" ctrl+w 2>/dev/null
          for _ in $(seq 50); do X getwindowname "$1" >/dev/null 2>&1 || return 0; sleep 0.1; done; }
chrome_running() { pgrep -f "^$APP_WINDOW_CHROME --user-data-dir=$W/chrome" >/dev/null; }
expect() {  # expect WIN "x y w h" label
    local s; s=$(cat "$W/first")
    [ "$s" = "$2" ] && ok "$3: appeared right there" || bad "$3: appeared at '$s', then moved"
    s=$(spot "$1"); [ "$s" = "$2" ] && ok "$3: at $s" || bad "$3: at '$s', expected '$2'"
    sleep 2; s=$(spot "$1"); [ "$s" = "$2" ] && ok "$3: still there 2 s later" || bad "$3: moved to '$s' later"; }

# 1. first launch, nothing saved: just recorded
w=$(launch); [ -n "$w" ] && ok "first launch opened $w" || { bad "no window"; exit 1; }
set_spot "$w" 900 500 1600 1000
[ "$(cut -d' ' -f1-4 "$STATE")" = "900 500 1600 1000" ] && ok "spot saved: $(cat "$STATE")" || bad "saved '$(cat "$STATE")'"
close "$w"; for _ in $(seq 50); do chrome_running || break; sleep 0.1; done
chrome_running && bad "Chrome still running after close" || ok "Chrome quit"

# 2. Chrome not running: --window-position/--window-size (+ move)
w=$(launch); expect "$w" "900 500 1600 1000" "cold start"
set_spot "$w" 300 700 1400 900
[ "$(cut -d' ' -f1-4 "$STATE")" = "300 700 1400 900" ] && ok "new spot saved" || bad "saved '$(cat "$STATE")'"

# 3. Chrome already running (a normal browser window stays open)
"$APP_WINDOW_CHROME" $APP_WINDOW_CHROME_ARGS --new-window about:blank >/dev/null 2>&1 & disown; sleep 2
close "$w"; chrome_running && ok "Chrome still running (browser window)" || bad "Chrome quit"
w=$(launch); expect "$w" "300 700 1400 900" "Chrome running"
set_spot "$w" 1200 300 2000 1500; close "$w"
w=$(launch); expect "$w" "1200 300 2000 1500" "Chrome running, 2nd time"

# 4. older app window minimized, launched again: new window placed and recorded too
X windowminimize "$w"; sleep 1
w2=$(launch); expect "$w2" "1200 300 2000 1500" "with a minimized app window"
set_spot "$w2" 500 400 1700 1100
[ "$(cut -d' ' -f1-4 "$STATE")" = "500 400 1700 1100" ] && ok "2nd window's spot saved" || bad "saved '$(cat "$STATE")'"
close "$w2"; close "$w"; sleep 1
[ "$(cut -d' ' -f1-4 "$STATE")" = "500 400 1700 1100" ] && ok "closing the minimized one kept the spot" || bad "saved '$(cat "$STATE")'"

echo "$((n-fail))/$n passed (workdir $W)"; [ $fail = 0 ] && [ $track_rc = 0 ]
