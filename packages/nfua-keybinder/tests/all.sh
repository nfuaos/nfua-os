#!/bin/bash
# Key Binder: the whole suite (hidden screen / offscreen / no screen only; about 1 minute).
# Steps: model, view (offscreen 2x), hidden (live readers), write (writers on the private xfconfd +
# hidden X server), overlay-unit, overlay (the key overlay on a hidden screen), theme (both looks, window +
# overlay, pixel checks on a hidden screen), place (the window reopens at its last place),
# install (install.py in a throwaway home), stage (the package's staged install), realstate. The log gets one line per step ("step NAME: N ok, M not ok, S s") and the total at the end.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. tests/lib.sh
STAMP=$(date +%Y%m%d-%H%M%S)
SHOTS=${NFUA_KEYBINDER_SHOTS:-${XDG_CACHE_HOME:-$(getent passwd "$(id -u)" | cut -d: -f6)/.cache}/nfua-keybinder-test/shots/$STAMP}
mkdir -p "$SHOTS"
SNAP=$(mktemp "${TMPDIR:-/tmp}/nfua-keybinder-real-XXXXXX.json")
python3 tests/realstate.py snap "$SNAP"

step() {      # step NAME RC START: count the step's PASS / FAIL lines, one line in the log
    local name=$1 rc=$2 t0=$3 p f
    p=$(grep -c '^PASS' <<<"$out"); f=$(grep -c '^FAIL' <<<"$out")
    echo "step $name: $p ok, $f not ok, exit $rc, $(( $(date +%s) - t0 )) s"
    nfua_count "$out" "$rc"
}

t0=$(date +%s); out=$(nfua_noscreen python3 tests/test_model.py 2>&1); step model "$?" "$t0"
t0=$(date +%s); out=$(NFUA_KEYBINDER_SHOTS="$SHOTS" nfua_offscreen python3 tests/test_view.py 2>&1); step view "$?" "$t0"
t0=$(date +%s); out=$(nfua_hidden --app nfua-keybinder --screen 3840x2160 --scale 2 --timeout 240 \
      --env NFUA_KEYBINDER_SHOTS="$SHOTS" -- bash tests/hidden_live.sh 2>&1); step hidden "$?" "$t0"
t0=$(date +%s); out=$(nfua_hidden --app nfua-keybinder --screen 1920x1080 --scale 1 --timeout 240 \
      -- python3 tests/hidden_write.py 2>&1); step write "$?" "$t0"
t0=$(date +%s); out=$(NFUA_KEYBINDER_SHOTS="$SHOTS" nfua_offscreen python3 tests/test_overlay_unit.py 2>&1); step overlay-unit "$?" "$t0"
t0=$(date +%s); out=$(nfua_hidden --app nfua-keybinder --screen 1920x1080 --scale 1 --timeout 240 \
      --env NFUA_KEYBINDER_SHOTS="$SHOTS" -- python3 tests/hidden_overlay.py 2>&1); step overlay "$?" "$t0"
t0=$(date +%s); out=$(nfua_hidden --app nfua-keybinder --screen 1920x1080 --scale 1 --timeout 240 \
      --env NFUA_KEYBINDER_SHOTS="$SHOTS" -- python3 tests/hidden_theme.py 2>&1); step theme "$?" "$t0"
t0=$(date +%s); out=$(nfua_hidden --app nfua-keybinder --screen 3840x2160 --scale 2 --timeout 240 \
      --env NFUA_KEYBINDER_SHOTS="$SHOTS" -- python3 tests/hidden_spin.py 2>&1); step spin "$?" "$t0"
t0=$(date +%s); out=$(nfua_hidden --app nfua-keybinder --screen 1920x1080 --scale 1 --timeout 120 \
      -- python3 tests/hidden_place.py 2>&1); step place "$?" "$t0"      # reopens at its last place (winstate.remember)
t0=$(date +%s); out=$(nfua_offscreen python3 tests/test_install.py 2>&1); step install "$?" "$t0"
t0=$(date +%s); out=$(nfua_noscreen python3 tests/test_system_stage.py 2>&1); step stage "$?" "$t0"      # the package's staged install (M3)
t0=$(date +%s); out=$(python3 tests/realstate.py compare "$SNAP" 2>&1); step realstate "$?" "$t0"
rm -f -- "$SNAP"
echo "shots: $SHOTS"
nfua_summary
