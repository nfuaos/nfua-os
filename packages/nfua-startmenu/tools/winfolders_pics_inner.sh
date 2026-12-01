#!/bin/bash
# Pictures of All Programs and the NFUA Administrative Tools / NFUA System flyouts, with the live look
# (the user's launchers, icons and qt6ct config copied into the throwaway HOME: without qt6ct Qt picks the
# missing Yaru icon theme and some rows draw no icon). Run inside nfua_hidden:
#   . ../nfua-common/nfua_common/testing/hidden.sh
#   nfua_hidden --app nfua-startmenu --timeout 180 --pass PATH -- bash tools/winfolders_pics_inner.sh "$PWD/nfua-startmenu.py" "$PWD/shots/winfolders"
F=$1; OUT=$2
. "${NFUA_COMMON:-$REAL_HOME/Claude/nfua-common}/nfua_common/testing/hidden.sh"
case "$DISPLAY" in :0|:0.*|'') echo refusing; exit 1;; esac
mkdir -p "$HOME/.local/share/applications" "$HOME/.config/nfua/startmenu"
cp -r "$REAL_HOME/.local/share/applications/." "$HOME/.local/share/applications/"
mkdir -p "$HOME/.local/share/icons"; cp -r "$REAL_HOME/.local/share/icons/." "$HOME/.local/share/icons/"
for d in "$REAL_HOME/.config/nfua/startmenu" "$REAL_HOME/.config/win7startmenu"; do   # the real settings (new folder, else the old name)
    [ -f "$d/config.json" ] && { cp "$d/"{config,usage}.json "$HOME/.config/nfua/startmenu/" 2>/dev/null; break; }
done
mkdir -p "$HOME/.config/qt6ct"; cp -r "$REAL_HOME/.config/qt6ct/." "$HOME/.config/qt6ct/"; export QT_QPA_PLATFORMTHEME=qt6ct
export NFUA_STARTMENU_DRYRUN=1 QT_SCALE_FACTOR=1 XDG_CURRENT_DESKTOP=XFCE
python3 "$F" --daemon >"$W/m.log" 2>&1 & sleep 3
timeout 10 python3 "$F"; sleep 0.8
nfua_mouse move 200 1950; sleep 0.1; nfua_mouse move 200 2042; sleep 1
nfua_shot "$OUT/all-programs.png"
nfua_mouse move 200 1770; sleep 0.1; nfua_mouse move 205 1777; sleep 1.2; nfua_shot "$OUT/nfua-administrative-tools.png"
nfua_mouse move 200 1830; sleep 0.1; nfua_mouse move 205 1835; sleep 1.2; nfua_shot "$OUT/nfua-system.png"
timeout 10 python3 "$F" --quit
