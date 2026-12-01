#!/bin/bash
# xfwm4-patch/install.sh [--dry-run] | --undo [--dry-run] | --status
# User space only, no root, never touches /usr/bin/xfwm4:
#   ~/.local/lib/nfua-xfwm4/xfwm4      the patched binary (from build.sh's output folder)
#   ~/.local/lib/nfua-xfwm4/BUILT_FOR  the xfwm4 package version it was built for
#   ~/.local/bin/xfwm4                 the wrapper (xfwm4-wrapper): patched xfwm4 with fallbacks to the stock one
# It does NOT switch the running window manager. That is a separate step for the coordinator, with the
# user's OK, in the session's own environment:  xfwm4 --replace  (then the wrapper's patched binary
# runs; the next login uses it anyway). Undo: install.sh --undo, then /usr/bin/xfwm4 --replace.
# BUILD_DIR (env) = build.sh's folder, default ~/.cache/nfua-xfwm4-build.
set -e
HERE=$(dirname "$(realpath "$0")")
B=${BUILD_DIR:-$HOME/.cache/nfua-xfwm4-build}
LIB=$HOME/.local/lib/nfua-xfwm4
BIN=$HOME/.local/bin/xfwm4
DRY=; case " $* " in *" --dry-run "*) DRY=1;; esac
do_() { if [ -n "$DRY" ]; then echo "would: $*"; else "$@"; fi; }
case "$1" in
    --status)
        echo "wrapper:   $([ -e "$BIN" ] && echo "$BIN" || echo "not installed")"
        echo "patched:   $([ -x "$LIB/xfwm4" ] && echo "$LIB/xfwm4 (built for $(cat "$LIB/BUILT_FOR" 2>/dev/null))" || echo "not installed")"
        echo "package:   xfwm4 $(dpkg-query -W -f='${Version}' xfwm4)"
        for p in $(pgrep -xu "$(id -u)" xfwm4); do echo "running:   pid $p $(readlink /proc/$p/exe)"; done
        f=${XDG_RUNTIME_DIR:-/tmp}/nfua-xfwm4/fallback; [ -e "$f" ] && echo "fallback:  active this login ($f)"
        exit 0;;
    --undo|--undo\ *)
        [ -e "$BIN" ] && grep -q "nfua-xfwm4" "$BIN" && do_ rm -f "$BIN"
        [ -d "$LIB" ] && do_ rm -rf "$LIB"
        echo "removed; switch back now with: /usr/bin/xfwm4 --replace (in the session environment)"
        exit 0;;
esac
[ -x "$B/out/xfwm4-nfua" ] && [ -s "$B/out/BUILT_FOR" ] || { echo "no build in $B/out (run build.sh first)" >&2; exit 1; }
# the patch's --version line is in the binary's text: read it from the file (xfwm4 --version opens the X display
# first and fails without one, so the old `--version | grep` probe passed only when the caller had DISPLAY=:0)
grep -qaF "NFUA bottom corner radius" "$B/out/xfwm4-nfua" || { echo "$B/out/xfwm4-nfua is not the patched xfwm4" >&2; exit 1; }
[ "$(cat "$B/out/BUILT_FOR")" = "$(dpkg-query -W -f='${Version}' xfwm4)" ] || { echo "build is for $(cat "$B/out/BUILT_FOR"), installed xfwm4 is $(dpkg-query -W -f='${Version}' xfwm4): rebuild" >&2; exit 1; }
if [ -e "$BIN" ] && ! grep -q "nfua-xfwm4" "$BIN"; then echo "$BIN exists and is not ours: not overwriting" >&2; exit 1; fi
do_ mkdir -p "$LIB" "$(dirname "$BIN")"
do_ install -m 755 "$B/out/xfwm4-nfua" "$LIB/xfwm4.new"
do_ mv -f "$LIB/xfwm4.new" "$LIB/xfwm4"
do_ install -m 644 "$B/out/BUILT_FOR" "$LIB/BUILT_FOR"
do_ install -m 755 "$HERE/xfwm4-wrapper" "$BIN.new"
do_ mv -f "$BIN.new" "$BIN"
echo "installed (not switched): run  xfwm4 --replace  in the session environment to use it now"
