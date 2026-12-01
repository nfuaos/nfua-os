#!/bin/bash
# The real switch, rehearsed in a throwaway Xfce session on a private hidden screen:
# xfce4-session with xfdesktop -> install.py --now (xfdesktop out, new desktop in, its icon
# positions taken over) -> log out and in again (desktop autostarts, no xfdesktop) -> crash
# fallback -> install.py --undo -> log in again (xfdesktop back).
# Throwaway HOME, private Xvfb / D-Bus / XDG_RUNTIME_DIR (win10common `nfua_hidden`); nothing of the
# real session is touched.
#   tests/xfce_session.sh [outdir]
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=$(realpath -m "${1:-$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/w10d-xfce-XXXXXX")}")
[ ${#OUT} -gt 56 ] && { echo "outdir path too long (max 56): $OUT"; exit 2; }
T=$OUT/t
[ -e "$T" ] && { echo "$T exists already: use a fresh outdir"; exit 2; }
mkdir -p "$T/home/.config/xfce4/xfconf/xfce-perchannel-xml" "$T/home/.config/xfce4/desktop" \
         "$T/home/Desktop/Folder" "$T/home/.local/share" "$T/xdg" "$T/run"; chmod 700 "$T/run"
cp -r /etc/xdg/xfce4 "$T/xdg/"
cp ~/.config/xfce4/xfconf/xfce-perchannel-xml/{xsettings,xfwm4,xfce4-desktop}.xml \
   "$T/home/.config/xfce4/xfconf/xfce-perchannel-xml/" 2>/dev/null
cp -r ~/.config/gtk-3.0 "$T/home/.config/" 2>/dev/null
# xfce4-session starts an ssh-agent (and can start a gpg-agent) at every login; the agent detaches
# from the session and would stay for ever after each of the three logins here: switched off
# (notes/ssh-agent-leak-job.md).  install.py adds its own keys to this channel later.
cat > "$T/home/.config/xfce4/xfconf/xfce-perchannel-xml/xfce4-session.xml" <<XML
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
echo one > "$T/home/Desktop/a.txt"; echo two > "$T/home/Desktop/b.txt"
# where xfdesktop "had" the icons (its own file format), to see them taken over
cat > "$T/home/.config/xfce4/desktop/icons.screen0.yaml" <<YAML
configs:
- level: 0
  monitors:
  - id: "test"
    display_name: "Xvfb"
    geometry:
      x: 0
      y: 0
      width: 3840
      height: 2160
  icons:
    "$T/home/Desktop/a.txt":
      row: 5
      col: 7
    "$T/home/Desktop/Folder":
      row: 2
      col: 3
    "trash:///":
      row: 9
      col: 23
YAML
cp "$T/home/.config/xfce4/desktop/icons.screen0.yaml" "$T/icons.yaml.orig"
# no system autostart programs in the rehearsal (power manager, screensaver, nvidia-settings ...)
mkdir -p "$T/home/.config/autostart"
for f in /etc/xdg/autostart/*.desktop; do
    printf '[Desktop Entry]\nType=Application\nName=off\nExec=true\nHidden=true\n' > "$T/home/.config/autostart/$(basename "$f")"
done
# the private screen, the clean environment, the blocked portal / keyring and the power stand-ins
# come from the shell's harness; each login below runs its own D-Bus session with xfce4-session,
# so the harness starts neither a bus nor a window manager
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
for v in $(compgen -v WIN10DESKTOP_) $(compgen -v WIN10EXPLORER_) $(compgen -v NFUA_DESKTOP_) $(compgen -v NFUA_EXPLORER_); do unset "$v"; done
export NFUA_DESKTOP_FENCE="$T" NFUA_EXPLORER_CONFIG="$T/explorer-config.json" \
       NFUA_EXPLORER_SERVER="$T/run/explorer-test.sock"
export WIN10DESKTOP_FENCE="$T" WIN10EXPLORER_CONFIG="$NFUA_EXPLORER_CONFIG" WIN10EXPLORER_SERVER="$NFUA_EXPLORER_SERVER"
nfua_hidden --app nfua-desktop --work "$T" --home "$T/home" --no-bus --no-wm --keep --timeout 600 \
    --pass-prefix NFUA_DESKTOP_ --pass-prefix NFUA_EXPLORER_ --pass-prefix WIN10DESKTOP_ --pass-prefix WIN10EXPLORER_ \
    --env T="$T" --env ROOT="$ROOT" --env OUT="$OUT" --env XDG_CONFIG_DIRS="$T/xdg" \
    -- bash "$ROOT/tests/xfce_session_inner.sh"
RC=$?
echo "output: $OUT"
exit $RC
