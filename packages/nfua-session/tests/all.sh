#!/bin/bash
# nfua-session test suite: stages the package into a temporary folder (fake HOME) and checks every
# file and key, the hotkey generator, the sign-in step against a stand-in NFUA Startup, the
# maintainer scripts in a fake dpkg root, and the xfconf merge on a private bus (own XDG folders,
# own runtime folder, no service folders). Never touches the real session, HOME, /usr or /etc.
# Prints PASS / FAIL lines and "N passed, M failed".
set -u
cd "$(dirname "$0")/.." || exit 1
unset DISPLAY WAYLAND_DISPLAY SESSION_MANAGER QT_SCREEN_SCALE_FACTORS
export QT_QPA_PLATFORM=offscreen
exec prlimit --core=1:1 -- python3 -I -B tests/test_session.py "$@"
