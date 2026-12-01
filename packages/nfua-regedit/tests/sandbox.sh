#!/bin/bash
# Prepare the stand-in machine and run a command inside nfua_hidden with it:
#   tests/sandbox.sh NAME TIMEOUT -- command...
# The throwaway HOME (copies of the xfconf channels + a test channel) lives under
# ~/.cache/nfua-regedit-test/<NAME>-<pid> and is removed afterwards; the private xfconfd of the
# harness reads it, XDG_CONFIG_DIRS points at private system defaults, a private dconf-service is
# started inside, and the shell apps are stand-ins (tests/fakeapp.py).
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(cd "$(dirname "$(realpath "$0")")/../.." && pwd)/nfua-common}/nfua_common/testing/hidden.sh"
name=$1; timeout=$2; shift 2; [ "$1" = "--" ] && shift
base="$HOME/.cache/nfua-regedit-test/$name-$$"
mkdir -p "$base"
python3 tests/fixture.py home "$base/home" >/dev/null || exit 2
look=${REGEDIT_LOOK:-fonts}
nfua_hidden --app nfua-regedit --home "$base/home" --look "$look" --timeout "$timeout" \
    ${REGEDIT_SCREEN:+--screen "$REGEDIT_SCREEN"} ${REGEDIT_SCALE:+--scale "$REGEDIT_SCALE"} \
    --wm-key '<Alt>F4=close_window_key' \
    --env XDG_CONFIG_DIRS="$base/xdg" --env NFUA_REGEDIT_APPS="$base/apps/apps.toml" \
    --env NFUA_REGEDIT_APPS_DIR="$base/apps" --env NFUA_REGEDIT_PROJECT="$PWD" \
    --pass-prefix REGEDIT_ \
    -- bash -c 'cd "$NFUA_REGEDIT_PROJECT" && python3 tests/fixture.py dconf >/dev/null && exec "$@"' sandbox "$@"
rc=$?
case "$base" in "$HOME"/.cache/nfua-regedit-test/"$name"-*) rm -rf -- "$base";; esac
exit $rc
