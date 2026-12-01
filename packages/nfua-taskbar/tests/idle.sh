#!/bin/bash
# The idle cost of the taskbar as a test, on a private hidden screen (never :0): starts the bar with
# every timer / idle / fd watch counted (tests/wakes.py), leaves it alone for 20 s and checks that
# nothing repeats and the main thread stays asleep.   tests/idle.sh [workdir] [seconds]
# Last line: "N checks, M failed".
HERE=$(dirname "$(realpath "$0")")
W=${1:-$(mktemp -d "${TMPDIR:-/tmp}/win10taskbar-idle.XXXXXX")}
case "$(realpath "$W")" in "$(realpath "$HERE/..")"|"$HERE") echo "work dir must not be the project folder"; exit 2;; esac
HIDDEN_TIMEOUT=120 "$HERE/hidden.sh" "$W" python3 "$HERE/wakes.py" "${2:-20}" 2>&1 | grep -v "Wnck-CRITICAL\|^$\|^display \|^hidden: "
RC=${PIPESTATUS[0]}
# and once more while a window's title changes 5 times a second (tests/fakebusy.py title): the bar follows
# the titles through libwnck on GDK's connection, its own X connection must not be woken for them
mkdir -p "$W/busy"
HIDDEN_TIMEOUT=120 "$HERE/hidden.sh" "$W/busy" python3 "$HERE/wakes.py" 10 busy=title 2>&1 | grep -v "Wnck-CRITICAL\|^$\|^display \|^hidden: "
[ "${PIPESTATUS[0]}" = 0 ] || RC=1
# an old-style tray icon that repaints only when cleared, never the same twice: no 1 Hz look-clear loop
mkdir -p "$W/xembed"
HIDDEN_TIMEOUT=120 "$HERE/hidden.sh" "$W/xembed" python3 "$HERE/test_xembed_quiet.py" 2>&1 | grep -v "Wnck-CRITICAL\|^$\|^display \|^hidden: "
[ "${PIPESTATUS[0]}" = 0 ] || RC=1
echo "work dir: $W"
exit $RC
