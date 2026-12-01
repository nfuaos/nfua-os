#!/bin/bash
# Installs the Explorer's two launchers and both icon sets (File Explorer, This PC) into the user's folders
# (2026-11-16: "File Explorer" = nfua-explorer.desktop with the folder icon, "This PC" =
# nfua-explorer-this-pc.desktop with the monitor icon).
# Rebrand phase 2b (2026-11-20): migrate.py moves mimeapps.list, the Xfce helper and the autostarts
# to the current names.  Since phase 4 wave 2c (2026-11-21) nothing is created under a legacy name;
# old files still there are left alone (the coordinator removes them).
#   install.sh           install / update (safe to run again, also over a half-done earlier run)
#   install.sh --undo    put legacy ids back (launchers, mimeapps.list, helper, autostarts, old folders)
#   install.sh --retire-old   rename legacy config/data folders (copied to nfua/explorer) to
#                        <old>.migrated-<date>; never deleted, --undo puts them back  The launchers
# it replaces are kept in $XDG_DATA_HOME/nfua/explorer/install-backup/ with a time stamp first.
# The launchers and fmproxy's activation files in the repo say @APP_DIR@ where the app's folder
# goes (no user's home folder in the repo): they are written here with this copy's folder.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
if [ "${1:-}" = "--retire-old" ]; then
    exec python3 "$HERE/migrate.py" retire-old
fi
if [ "${1:-}" = "--undo" ]; then
    python3 "$HERE/migrate.py" undo
    DATA=${XDG_DATA_HOME:-$HOME/.local/share}
    update-desktop-database "$DATA/applications" 2>/dev/null || true
    exit 0
fi
APP_DIR=$(cd "$HERE/.." && pwd)
DATA=${XDG_DATA_HOME:-$HOME/.local/share}
APPS=$DATA/applications
ICONS=$DATA/icons/hicolor
BACKUP=$(python3 "$HERE/migrate.py" backup-dir)      # ~/.local/share/nfua/explorer/install-backup (the old folder copied once)
STAMP=$(date +%Y%m%d-%H%M%S)
mkdir -p "$APPS" "$BACKUP"
render() {      # template -> target, @APP_DIR@ filled in; the replaced file is kept first
    [ -f "$2" ] && cp -p "$2" "$BACKUP/$(basename "$2").before-$STAMP"
    sed "s|@APP_DIR@|$APP_DIR|g" "$1" > "$2.new.$$" && mv -f "$2.new.$$" "$2"
}
for f in nfua-explorer.desktop nfua-explorer-this-pc.desktop; do
    render "$HERE/$f" "$APPS/$f"
done
# fmproxy: D-Bus activation files and its autostart entry
mkdir -p "$DATA/dbus-1/services" "${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
for f in org.freedesktop.FileManager1.service org.xfce.FileManager.service; do
    render "$APP_DIR/dbus/$f" "$DATA/dbus-1/services/$f"
done
render "$APP_DIR/dbus/nfua-explorer-fmproxy.desktop" "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/nfua-explorer-fmproxy.desktop"
# the icons: File Explorer's app icon (nfua-explorer.png/.svg = the user's icon, icons/app/SOURCE.txt;
# 2026-11-20) and This PC's monitor set; the installed ones are kept first.  Nothing under an old
# name is written (phase 4 wave 2c); old-name icons that are still there are left alone.
for d in "$HERE"/icons/hicolor/*/apps; do
    size=$(basename "$(dirname "$d")")
    mkdir -p "$ICONS/$size/apps"
    for f in "$d"/*; do
        name=$(basename "$f")
        if [ -f "$ICONS/$size/apps/$name" ]; then
            mkdir -p "$BACKUP/explorer-icons.before-$STAMP/$size"
            cp -p "$ICONS/$size/apps/$name" "$BACKUP/explorer-icons.before-$STAMP/$size/"
        fi
        cp "$f" "$ICONS/$size/apps/$name"
    done
done
python3 "$HERE/migrate.py" install
update-desktop-database "$APPS"
[ -f "$ICONS/icon-theme.cache" ] && gtk-update-icon-cache -f -t "$ICONS" >/dev/null
echo "installed: $APPS/nfua-explorer.desktop, $APPS/nfua-explorer-this-pc.desktop fmproxy's D-Bus files + autostart, $ICONS/<size>/apps/nfua-explorer{,-this-pc}.png + scalable nfua-explorer.svg (backups in $BACKUP, *.before-$STAMP)"
