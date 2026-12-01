#!/bin/bash
# source tests/app-env.sh <workdir>: private 4K Xvfb + throwaway xfwm4 (the frames repo's tests/env.sh;
# the nfua-frames repo next to this one, or $NFUA_FRAMES_DIR), this project's nfua-window-memory (+ its old name) and
# examples first on PATH, a throwaway Chrome profile and a local page to open as an app window.
W=$(realpath -m "$1"); mkdir -p "$W"
ROOT=$(dirname "$(dirname "$(realpath "${BASH_SOURCE[0]}")")")
FR=${NFUA_FRAMES_DIR:-$(dirname "$ROOT")/nfua-frames}/tests
source "$FR/env.sh" "$W" || return 1
export XDG_STATE_HOME="$W/state" PATH="$HOME/bin:$PATH"
mkdir -p "$HOME/bin"; ln -sf /usr/bin/xdotool "$HOME/bin/xdotool"   # no :0 guard needed here
ln -sf "$ROOT/nfua-window-memory" "$HOME/bin/nfua-window-memory"; ln -sf "$ROOT/nfua-window-memory" "$HOME/bin/window-memory"; ln -sf "$ROOT/examples/app-window" "$HOME/bin/app-window"
export APP_WINDOW_CHROME=${WM_TEST_CHROME:-/opt/google/chrome/chrome}
export APP_WINDOW_CHROME_ARGS="--user-data-dir=$W/chrome --no-first-run --no-default-browser-check --password-store=basic --disable-gpu"
# a local page instead of a real service: no network needed
python3 -c '
import http.server, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        b = b"<!doctype html><title>window-memory test</title><p>window-memory test page"
        self.send_response(200); self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass
s = http.server.HTTPServer(("127.0.0.1", 0), H)
open(sys.argv[1], "w").write(str(s.server_address[1])); s.serve_forever()' "$W/port" &
echo $! >> "$W/pids"
for _ in $(seq 50); do [ -s "$W/port" ] && break; sleep 0.1; done
export APP_URL="http://127.0.0.1:$(cat "$W/port")/" APP_CLASS='^127\.0\.0\.1$'
X() { /usr/bin/xdotool "$@"; }
