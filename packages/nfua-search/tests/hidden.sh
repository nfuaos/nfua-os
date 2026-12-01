#!/bin/bash
# Run a command on a private, invisible X screen (the shared nfua_hidden harness) with its own
# D-Bus session, a throwaway HOME and private Search folders.  Nothing here can reach the real desktop (:0) or real files.
#
#   tests/hidden.sh <sandbox dir> <command...>
#
# The sandbox dir must have been made by tests/gen_tree.py (it holds .nfua-search-sandbox).
# Inside the command: DISPLAY = the private screen (3840x2160, 192 dpi), QT_SCALE_FACTOR=2,
# HOME = <sandbox>/home, NFUA_SEARCH_* point into the sandbox, NFUA_SEARCH_DRYRUN=1.
set -u
SB=$(realpath "$1"); shift
[ -f "$SB/.nfua-search-sandbox" ] || { echo "not a Search sandbox: $SB" >&2; exit 2; }
mkdir -p "$SB/cfg" "$SB/cache" "$SB/data" "$SB/share/applications"
# A sandbox searchd must never see real folders.  Without a config file it would use the built-in
# location list, which names the real data drives: write a sandbox-only one, and fence the
# service (NFUA_SEARCH_FENCE, see config.fence_dirs) so that no config can name a folder outside.
[ -f "$SB/cfg/config.json" ] || python3 - "$SB" <<'PYEOF'
import json, sys
sb = sys.argv[1]
with open(sb + "/cfg/config.json", "w") as f:
    json.dump({"locations": ["~", sb + "/drives/*"], "pause": {"fullscreen": False, "cpu_percent": 0}, "nightly": ""}, f)
PYEOF
# The private screen, D-Bus and runtime folder come from the shared harness (win10common
# nfua_hidden: Xvfb -displayfd, clean environment, power stand-ins, sweep afterwards); its real-key
# sender (nfua_key / nfua_common.testing.keys) only works inside it.  No window manager, as before;
# HOME and the XDG folders are moved to the sandbox's own home, which holds the indexed tree.
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
H="$SB/home"
# The harness's own share folder must come first in XDG_DATA_DIRS: it holds the files that keep
# the desktop portal and the keyring from being started on the private bus.
WORK="$HOME/.cache/nfua-search-test/run-$$"
nfua_hidden --app nfua-search --work "$WORK" --no-wm --dpi 192 --scale 0 --look fonts,icons,themes \
    --env HOME="$H" --env XDG_CONFIG_HOME="$H/.config" --env XDG_CACHE_HOME="$H/.cache" \
    --env XDG_DATA_HOME="$H/.local/share" --env XDG_DATA_DIRS="$WORK/share:$SB/share" --env QT_SCALE_FACTOR=2 \
    --env NFUA_SEARCH_CONFIG_DIR="$SB/cfg" --env NFUA_SEARCH_CACHE_DIR="$SB/cache" \
    --env NFUA_SEARCH_DATA_DIR="$SB/data" --env NFUA_SEARCH_LOG="$SB/log.txt" --env NFUA_SEARCH_DRYRUN=1 \
    --env NFUA_SEARCH_FENCE="$SB" --env WIN10EXPLORER_CONFIG="$SB/cfg/explorer.json" --env NFUA_EXPLORER_CONFIG="$SB/cfg/explorer.json" --env SEARCH_TEST_SANDBOX="$SB" \
    --timeout 900 -- \
    bash -c 'n=${DISPLAY#:}; n=${n%%.*}
        # test screens are :100 and up (:0-:99 are the real session, LightDM user switching and
        # Claude'"'"'s own browser on :99); the library picks them since 0.1.22.1
        case $n in ""|*[!0-9]*) echo "refusing: no private screen (DISPLAY=$DISPLAY)" >&2; exit 3;; esac
        [ "$n" -ge 100 ] || { echo "refusing: test screen $DISPLAY is below :100 (an older library?)" >&2; exit 3; }
        export NFUA_SEARCH_RUNTIME_DIR="$XDG_RUNTIME_DIR" SEARCH_TEST_DISPLAY="$DISPLAY"; exec "$@"' inner "$@"
