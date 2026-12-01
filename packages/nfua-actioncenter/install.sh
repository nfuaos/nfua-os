#!/bin/bash
# Install the Notification Center on Xfce: C launcher, Super+A shortcut, autostart, the D-Bus
# activation file that makes it the notification server, xfce4-notifyd kept off.
#   install.sh                    install (restarts the daemon); safe over an older install
#   install.sh --undo             remove all of it (xfce4-notifyd becomes the notification server
#                                 again); the old config / history folders are put back
#   install.sh --migrate-folders  only the folder step (also run by install; tests use it alone)
#
# Names (NFUA phase 4, 2026-11-20): command nfua-actioncenter (the folder of this repo is built in
# at install), autostart / menu entry nfua-actioncenter.desktop, icon nfua-actioncenter, config
# ~/.config/nfua/actioncenter, history ~/.local/share/nfua/actioncenter (copied once by the daemon
# from the old folders, paths.migrate).  No old name is created any more (wave 2c, 2026-11-21): an old
# link that is still there is left alone (the coordinator owns removal); --undo still restores the
# old folders.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
BINDIR=$HOME/.local/bin
BIN=$BINDIR/nfua-actioncenter
OLD_APP=$(python3 -c "import sys; sys.path.insert(0, '$HERE'); import options; print(options.OLD_APP or '')" 2>/dev/null || true)
OLD_BIN=${OLD_APP:+$BINDIR/$OLD_APP}
AUTO=$HOME/.config/autostart/nfua-actioncenter.desktop
OLD_AUTO=${OLD_APP:+$HOME/.config/autostart/$OLD_APP.desktop}
MENU=$HOME/.local/share/applications/nfua-actioncenter.desktop   # the app's identity (setDesktopFileName)
OLD_MENU=${OLD_APP:+$HOME/.local/share/applications/net.local.$OLD_APP.desktop}
NOTIFYD=$HOME/.config/autostart/xfce4-notifyd.desktop
DBUS=$HOME/.local/share/dbus-1/services/org.freedesktop.Notifications.service
KEY='/commands/custom/<Super>a'
SIZES="16 22 24 32 48 64 96 128 256"   # app icon: the user's set picture (icons/app), byte for byte
CFG=${XDG_CONFIG_HOME:-$HOME/.config}
DATA=${XDG_DATA_HOME:-$HOME/.local/share}
STAMP=$(date +%Y%m%d)

# old folder -> <old>.migrated-<date> once the new one holds the copy (marker of paths.migrate)
migrate_one() {
    local old=$1 new=$2
    [ -f "$new/.migrated-from" ] || return 0     # paths.migrate copied it (its marker)
    if [ -d "$old" ] && [ ! -L "$old" ]; then
        mv "$old" "$old.migrated-$STAMP"
    fi
}
migrate_folders() {
    [ -n "$OLD_APP" ] || return 0
    migrate_one "$CFG/$OLD_APP" "$CFG/nfua/actioncenter"
    migrate_one "$DATA/$OLD_APP" "$DATA/nfua/actioncenter"
}
unmigrate_one() {
    local old=$1 back
    back=$(ls -d "$old".migrated-* 2>/dev/null | sort | tail -1 || true)
    [ -n "$back" ] || return 0
    [ -L "$old" ] && rm -f "$old"
    [ -e "$old" ] || mv "$back" "$old"
}

case "${1:-}" in
--migrate-folders)
    migrate_folders
    exit 0;;
--undo)
    python3 "$HERE/run.py" --quit || true
    xfconf-query -c xfce4-keyboard-shortcuts -p "$KEY" -r 2>/dev/null || true
    rm -f "$AUTO" "$BIN" "$DBUS" "$MENU"
    [ -n "$OLD_APP" ] && rm -f "$OLD_AUTO" "$OLD_BIN" "$OLD_MENU"
    python3 "$HERE/appicon.py" --undo nfua-actioncenter $SIZES
    [ -n "$OLD_APP" ] && python3 "$HERE/appicon.py" --undo "$OLD_APP" $SIZES
    grep -q "Hidden=true" "$NOTIFYD" 2>/dev/null && rm -f "$NOTIFYD"
    if [ -n "$OLD_APP" ]; then
        unmigrate_one "$CFG/$OLD_APP"
        unmigrate_one "$DATA/$OLD_APP"
    fi
    echo "removed; xfce4-notifyd is the notification server again (next notification starts it);" \
         "the old config / history folders are back"
    exit 0;;
"") ;;
*)  echo "usage: install.sh [--undo | --migrate-folders]" >&2; exit 2;;
esac

mkdir -p "$(dirname "$AUTO")" "$(dirname "$DBUS")" "$(dirname "$MENU")" "$BINDIR"
cc -O2 -Wall -DRUN_PY="\"$HERE/run.py\"" -o "$BIN.new" "$HERE/client.c"
mv -f "$BIN.new" "$BIN"
python3 "$HERE/appicon.py" --install nfua-actioncenter $SIZES
[ -n "$OLD_APP" ] && rm -f "$OLD_AUTO" "$OLD_MENU"            # never two autostarts: one daemon only
cat > "$AUTO" <<D
[Desktop Entry]
Type=Application
Name=Notification center
Comment=The desktop's notification server and the Notification Center (kept ready)
Exec=python3 $HERE/run.py --daemon
Icon=nfua-actioncenter
NoDisplay=true
StartupNotify=false
D
cat > "$MENU" <<D
[Desktop Entry]
Type=Application
Name=Notification Center
Comment=Notification history and quick actions (Super+A)
Exec=$BIN
Icon=nfua-actioncenter
NoDisplay=true
StartupNotify=false
D
printf '[Desktop Entry]\nType=Application\nName=xfce4-notifyd\nHidden=true\n' > "$NOTIFYD"
printf '[D-BUS Service]\nName=org.freedesktop.Notifications\nExec=%s/notifications-activate\n' "$HERE" > "$DBUS"
xfconf-query -c xfce4-keyboard-shortcuts -p "$KEY" -n -t string -s "$BIN" 2>/dev/null \
    || xfconf-query -c xfce4-keyboard-shortcuts -p "$KEY" -s "$BIN"
# (re)start the daemon as the user unit nfua-actioncenter with the desktop session's environment
# (nfua_common.restart: never this shell's agent-session variables); a running daemon of the old name is
# asked to quit on its old socket.  Its first start copies the old folders; then they are renamed.
python3 "$HERE/run.py" --restart
migrate_folders
echo "installed: Super+A -> $BIN"
