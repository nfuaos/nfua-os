#!/bin/bash
# The stress, leak and hostile-input test as a sweep entry, on a private hidden screen (never :0):
# tests/stress.py, an unmeasured warm-up round + 3 measured rounds (about 7 minutes).   tests/stress.sh [workdir] [rounds] [section...]
# Last line but one: "N checks, M failed".
HERE=$(dirname "$(realpath "$0")")
W=${1:-$(mktemp -d "${TMPDIR:-/tmp}/win10taskbar-stress.XXXXXX")}; shift
R=${1:-3}; shift
case "$(realpath "$W")" in "$(realpath "$HERE/..")"|"$HERE") echo "work dir must not be the project folder"; exit 2;; esac
HIDDEN_TIMEOUT=900 "$HERE/hidden.sh" "$W" python3 "$HERE/stress.py" "$R" "$@"
RC=$?
echo "work dir: $W   (taskbar log: $W/taskbar.log)"
exit $RC
