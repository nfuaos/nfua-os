#!/bin/bash
# Smoke test on the shared harness's private hidden screen (nfua_common nfua_hidden: own Xvfb,
# own D-Bus, throwaway HOME, 3840x2160 at scale 2): start a resident copy, open the menu and use
# most features (Steam jump list, All Programs + Games flyout, Control Panel, Recent Items,
# search, right-click menu, power menu, This PC right-click Open / Properties), quit.
# Then three passes of the shell's dark / light mode (tools/theme_inner.sh).
# Keys and the mouse go through the harness (nfua_key, nfua_mouse); never xdotool.
#   tools/exercise.sh [file-to-test]      default: ../nfua-startmenu.py
# Exit 0 = all checks passed.
T=$(cd "$(dirname "$0")" && pwd)
F=$(realpath "${1:-$T/../nfua-startmenu.py}")
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
out=$(nfua_hidden --app nfua-startmenu --timeout 240 --pass PATH -- bash "$T/exercise_inner.sh" "$F")
echo "$out"
# the shell's dark / light mode (2026-11-15): pinned dark, pinned light, and theme.json changed while
# the menu is open (WIN10SHELL_THEME empty, throwaway config folder). Pictures in shots/.
SHOTS=$(realpath "$T/../shots")
for mode in dark light live; do
    pin=$mode; [ $mode = live ] && pin=
    o=$(nfua_hidden --app nfua-startmenu --timeout 120 --pass PATH --env WIN10SHELL_THEME="$pin" \
        -- bash "$T/theme_inner.sh" "$F" $mode "$SHOTS")
    echo "$o"; out+=$'\n'"$o"
done
# drops onto the menu opened for a drag (2026-11-15): tools/drop_inner.py, picture shots/drop-insertion-mark.png
o=$(nfua_hidden --app nfua-startmenu --timeout 240 --pass PATH -- python3 "$T/drop_inner.py" "$F" "$SHOTS")
echo "$o"; out+=$'\n'"$o"
# the right column used by hand (2026-11-16): flyouts on the way, one click = one launch + closed,
# no row left drawn hovered on the next open (tools/rightcol_inner.py, pictures in shots/rightcol/)
mkdir -p "$SHOTS/rightcol"
o=$(nfua_hidden --app nfua-startmenu --timeout 300 --pass PATH -- python3 "$T/rightcol_inner.py" "$F" "$SHOTS/rightcol")
echo "$o"; out+=$'\n'"$o"
# the taskbar on every edge (2026-11-16, notes/taskbar-geometry.md): stand-in geometry files, pictures in shots/edges/
mkdir -p "$SHOTS/edges"
o=$(nfua_hidden --app nfua-startmenu --timeout 240 --pass PATH -- python3 "$T/edges_inner.py" "$F" "$SHOTS/edges")
echo "$o"; out+=$'\n'"$o"
nfua_count "$out"
nfua_summary
