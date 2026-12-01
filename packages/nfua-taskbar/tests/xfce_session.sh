#!/bin/bash
# The real switch, rehearsed in a throwaway Xfce session on a private hidden screen:
# xfce4-session with a COPY of the real panel config -> install.py --now (panel out, taskbar in)
# -> log out and in again (taskbar autostarts, no xfce4-panel) -> crash fallback -> install.py --undo.
# On the shared harness (nfua_common nfua_hidden): private Xvfb, throwaway HOME, private runtime
# folder, power stand-ins; the D-Bus sessions and the window manager are the rehearsal's own
# (xfce4-session, one bus per login), so the harness starts neither.
#   tests/xfce_session.sh [outdir]
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=$(realpath -m "${1:-$(mktemp -d "${TMPDIR:-/tmp}/win10taskbar-xfce.XXXXXX")}")
T=$OUT/t; rm -rf "$T"; mkdir -p "$T/home/.config" "$T/xdg"
cp -r /etc/xdg/xfce4 "$T/xdg/"
cp -r ~/.config/xfce4 "$T/home/.config/"; cp -r ~/.config/gtk-3.0 "$T/home/.config/"
cp -r ~/.config/fontconfig "$T/home/.config/" 2>/dev/null
cp -rL ~/.config/xfce4-docklike-plugin "$T/home/.config/" 2>/dev/null
rm -rf "$T/home/.config/xfce4/xfconf/xfce-perchannel-xml/xfce4-keyboard-shortcuts.xml"
# start from Xfce's default login list (the real one no longer starts xfce4-panel once this is installed)
rm -f "$T/home/.config/xfce4/xfconf/xfce-perchannel-xml/xfce4-session.xml"
# ... but without its ssh-agent and gpg-agent: xfce4-session starts both at every login, they detach
# from the session and stay for ever after the rehearsal (120 orphans in one day, 2026-11-16)
cat > "$T/home/.config/xfce4/xfconf/xfce-perchannel-xml/xfce4-session.xml" <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<channel name="xfce4-session" version="1.0">
  <property name="startup" type="empty">
    <property name="ssh-agent" type="empty">
      <property name="enabled" type="bool" value="false"/>
    </property>
    <property name="gpg-agent" type="empty">
      <property name="enabled" type="bool" value="false"/>
    </property>
  </property>
</channel>
XML
# no system autostart programs in the rehearsal (power manager, screensaver, nvidia-settings …)
mkdir -p "$T/home/.config/autostart"
for f in /etc/xdg/autostart/*.desktop; do
    printf '[Desktop Entry]\nType=Application\nName=off\nExec=true\nHidden=true\n' > "$T/home/.config/autostart/$(basename "$f")"
done
printf '[Desktop Entry]\nType=Application\nName=Volume pop-up\nExec=true\nOnlyShowIn=XFCE;\n' > "$T/home/.config/autostart/volume-osd.desktop"
mkdir -p "$T/home/.config/win10taskbar"
cat > "$T/home/.config/win10taskbar/config.json" <<JSON
{"start": {"command": "true"}, "actioncenter": {"command": "true"}, "taskview": {"command": "true"}, "search": {"command": "true"}, "tray": {}}
JSON
cp "$T/home/.config/win10taskbar/config.json" "$T/config-before.json"      # the user's file as it was
. "${NFUA_COMMON:-${WIN10COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}}/nfua_common/testing/hidden.sh"
# XDG_DATA_DIRS is the harness's own (its service blockers and the real look, read-only).
nfua_hidden --app nfua-taskbar --home "$T/home" --no-bus --no-wm --screen 3840x2160 --scale 2 \
    --path "$ROOT/tests/bin" --pass LANG --timeout 300 \
    --env T="$T" --env ROOT="$ROOT" --env OUT="$OUT" --env XDG_CONFIG_DIRS="$T/xdg" \
    --env CLAUDE_TEST_MARK=1 --env FAKE_PACTL_DIR="$T" --env NFUA_TASKBAR_NET_DRYRUN="$T/net.log" \
    --env NFUA_TASKBAR_UDISKS_BUS="unix:path=$T/udisks-bus" \
    --env NFUA_TASKBAR_PROFILES_BUS="unix:path=$T/profiles-bus" --env NFUA_TASKBAR_OSD="$T/no-osd" \
    --env NFUA_TASKBAR_LOGIND_BUS="unix:path=$T/logind-bus" \
    -- bash "$ROOT/tests/xfce_session_inner.sh"
RC=$?
echo "output: $OUT"
exit $RC
