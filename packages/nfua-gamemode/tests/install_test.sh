#!/bin/bash
# install.py / --undo in the harness's throwaway HOME + private D-Bus (own xfconfd): files and the
# Win+G hotkey appear, no old name is created (rename phase 4, wave 2c: an old launcher / menu
# entry still there is left alone), then everything is as it was before.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
case "$HOME" in /home/*/.cache/*|/tmp/*) ;; *) echo "FAIL not a throwaway HOME: $HOME"; exit 1 ;; esac
BIN="$HOME/.local/bin"; APPS="$HOME/.local/share/applications"; KEY='/commands/custom/<Super>g'
# the old command name, from the shell's transition table (empty after phase 4)
OLD=$(python3 -c 'import wire; from nfua_common import apps; print((apps.names("nfua-gamemode", "command")[1:] or [""])[0])')
mkdir -p "$BIN" "$APPS"
if [ -n "$OLD" ]; then
    # what the previous install left: the old launcher, its menu entry, the hotkey on the old command
    printf '#!/bin/sh\nexec true\n' > "$BIN/$OLD"; chmod 755 "$BIN/$OLD"
    printf '[Desktop Entry]\nType=Application\nName=Game Mode\nExec=%s\n' "$BIN/$OLD" > "$APPS/$OLD.desktop"
    xfconf-query -c xfce4-keyboard-shortcuts -p "$KEY" -n -t string -s "$BIN/$OLD --toggle"
    BEFORE_ENTRY=$(sha256sum < "$APPS/$OLD.desktop")
    BEFORE_BIN=$(sha256sum < "$BIN/$OLD")
fi
python3 install.py >/dev/null 2>&1; nfua_check $? "install runs"
test -x "$BIN/nfua-gamemode"; nfua_check $? "launcher nfua-gamemode"
test -f "$APPS/nfua-gamemode.desktop"; nfua_check $? "menu entry nfua-gamemode.desktop"
grep -q '^Name=Game Mode$' "$APPS/nfua-gamemode.desktop"; nfua_check $? "menu name stays Game Mode"
test -f "$HOME/.local/share/icons/hicolor/48x48/apps/nfua-gamemode.png"; nfua_check $? "icon"
test "$(xfconf-query -c xfce4-keyboard-shortcuts -p "$KEY" 2>/dev/null)" = "$BIN/nfua-gamemode --toggle"; nfua_check $? "hotkey Win+G -> nfua-gamemode --toggle"
if [ -n "$OLD" ]; then
    test -f "$BIN/$OLD" -a ! -L "$BIN/$OLD" -a "$(sha256sum < "$BIN/$OLD")" = "$BEFORE_BIN"
    nfua_check $? "an old launcher still there is left alone (not linked, not changed)"
    test "$(sha256sum < "$APPS/$OLD.desktop")" = "$BEFORE_ENTRY"; nfua_check $? "an old menu entry still there is left alone"
    python3 install.py --status 2>/dev/null | grep -q "$OLD"; test $? -ne 0; nfua_check $? "--status does not name the old command"
fi
python3 install.py --undo >/dev/null 2>&1; nfua_check $? "undo runs"
test ! -e "$BIN/nfua-gamemode"; nfua_check $? "launcher gone"
test ! -e "$APPS/nfua-gamemode.desktop"; nfua_check $? "menu entry gone"
if [ -n "$OLD" ]; then
    test -f "$BIN/$OLD" -a ! -L "$BIN/$OLD"; nfua_check $? "the old launcher is back"
    test "$(sha256sum < "$APPS/$OLD.desktop")" = "$BEFORE_ENTRY"; nfua_check $? "the old menu entry is back as it was"
    test "$(xfconf-query -c xfce4-keyboard-shortcuts -p "$KEY" 2>/dev/null)" = "$BIN/$OLD --toggle"; nfua_check $? "the hotkey runs the old command again"
else
    test -z "$(xfconf-query -c xfce4-keyboard-shortcuts -p "$KEY" 2>/dev/null)"; nfua_check $? "hotkey gone"
fi
# a clean home: install creates no old name at all
[ -n "$OLD" ] && rm -f "$BIN/$OLD" "$APPS/$OLD.desktop"     # the stand-ins this test made
python3 install.py >/dev/null 2>&1; nfua_check $? "install runs in a clean home"
test "$(ls "$BIN")" = "nfua-gamemode"; nfua_check $? "only nfua-gamemode in ~/.local/bin (no old command)"
test "$(cd "$APPS" && ls -- *.desktop)" = "nfua-gamemode.desktop"; nfua_check $? "only nfua-gamemode.desktop in the menu folder"
python3 install.py --undo >/dev/null 2>&1; nfua_check $? "undo runs again"
nfua_summary
