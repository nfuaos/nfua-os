#!/bin/bash
# Install NFUA Startup: start-menu launcher, icon, `nfua-startup` command and the login check.
#   install.sh          install (over an older install too: its old names are tidied, see below)
#   install.sh --undo   remove what install.sh added (saved choices and backups are kept: the
#                       settings folder of the old name is put back if install.sh renamed it)
#
# Names before the rename (`autorunstuner`), kept ONLY for callers outside this repo (removed by the
# coordinator in rename wave 2 once those callers moved):
#   ~/.local/bin/autorunstuner            Settings (Apps page / System Tools "tool"), shell tests, scale-audit
#   applications/autorunstuner.desktop    hidden alias (NoDisplay): Settings' launcher / icon lookup, Search
# Not installed any more (left in place if an older install made them; wave 2 removes them):
#   hicolor */apps/autorunstuner.png
# The old login check (autostart/autorunstuner-check.desktop) is replaced by nfua-startup-check.desktop.
# Settings folders: ~/.config|.local/share|.cache/autorunstuner are copied once to .../nfua/startup
# (nfua_common.paths.migrate) and the old ones renamed to <old>.migrated-<date> (never deleted).
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
APPS=~/.local/share/applications
ICONS=~/.local/share/icons/hicolor
NAME=nfua-startup
OLD=autorunstuner                        # the name before the rename
SIZES="16 24 32 48 64 96 128 192 256"    # the user's set picture (icons/app), copied byte for byte; the set has no 22
HOOK=~/.config/autostart/$NAME-check.desktop
OLD_HOOK=~/.config/autostart/$OLD-check.desktop
CONFIG=${XDG_CONFIG_HOME:-$HOME/.config}
DATA=${XDG_DATA_HOME:-$HOME/.local/share}
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}

if [ "${1:-}" = "--undo" ]; then
    rm -f "$APPS/$NAME.desktop" "$APPS/$OLD.desktop" "$HOOK" "$OLD_HOOK" ~/.local/bin/$NAME ~/.local/bin/$OLD
    for z in $SIZES 22; do rm -f "$ICONS/${z}x$z/apps/$NAME.png" "$ICONS/${z}x$z/apps/$OLD.png"; done
    for base in "$CONFIG" "$DATA" "$CACHE"; do       # the old settings folder back where an older build reads it
        last=$(ls -d "$base/$OLD".migrated-* 2>/dev/null | sort | tail -1 || true)
        if [ -n "$last" ] && [ ! -e "$base/$OLD" ]; then mv -- "$last" "$base/$OLD"; fi
    done
    update-desktop-database "$APPS" >/dev/null 2>&1 || true
    echo "removed launcher, icon, commands and login check (settings, choices and backups kept)"
    exit 0
fi

mkdir -p "$APPS" ~/.config/autostart ~/.local/bin
for z in $SIZES; do
    mkdir -p "$ICONS/${z}x$z/apps"
    cp "$HERE/icons/app/app-startup_$z.png" "$ICONS/${z}x$z/apps/$NAME.png"
done
rm -f "$ICONS/22x22/apps/$NAME.png"
gtk-update-icon-cache -q -t "$ICONS" >/dev/null 2>&1 || true
ln -sfn "$HERE/run.py" ~/.local/bin/$NAME
ln -sfn "$HERE/run.py" ~/.local/bin/$OLD           # kept for outside callers (see the top)

launcher() {  # launcher FILE NODISPLAY
    cat > "$1" <<EOD
[Desktop Entry]
Type=Application
Name=NFUA Startup
GenericName=Startup items
Comment=Switch the custom things that start at login on and off
Exec=/usr/bin/python3 $HERE/run.py
Icon=$NAME
Terminal=false
Categories=System;Settings;
Keywords=autostart;startup;login;daemon;
StartupWMClass=$NAME
EOD
    if [ "$2" = yes ]; then echo "NoDisplay=true" >> "$1"; fi
}
launcher "$APPS/$NAME.desktop" no
launcher "$APPS/$OLD.desktop" yes                  # hidden alias, kept for outside callers

cat > "$HOOK" <<EOD
[Desktop Entry]
Type=Application
Name=NFUA Startup login check
Comment=Re-applies the choices saved in NFUA Startup if a project switched an item back; records start costs
Exec=/usr/bin/python3 $HERE/run.py --check
NoDisplay=true
Terminal=false
EOD
rm -f "$OLD_HOOK"                                    # the old login check: two would run at login

# settings folders: copy once to the new place, then rename the old one (kept, never deleted)
python3 -c "import sys; sys.path.insert(0, sys.argv[1]); import engine; engine.Paths().settle(migrate=True)" "$HERE"
stamp=$(date +%Y%m%d-%H%M%S)
for base in "$CONFIG" "$DATA" "$CACHE"; do
    new="$base/nfua/startup"
    if [ -d "$base/$OLD" ] && [ ! -L "$base/$OLD" ] && [ -f "$new/.migrated-from" ]; then
        mv -- "$base/$OLD" "$base/$OLD.migrated-$stamp"
    fi
done
update-desktop-database "$APPS" >/dev/null 2>&1 || true
echo "installed: start menu → System → NFUA Startup, command '$NAME', login check $HOOK"
