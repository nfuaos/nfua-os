#!/bin/sh
# Flatpak with its main remote pre-enabled for every user (M-26, README 4.1): the remote's
# .flatpakrepo file (config/flatpak.toml) is downloaded at build time, checked against the pinned
# repository address and signing key (nfua_iso/flatpakrepo.py) and put into
# /etc/flatpak/remotes.d, flatpak's folder of static system remotes. Nothing is installed from it.
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
cfg="$NFUA_ISO_CONFIG/flatpak.toml"
tool="$NFUA_ISO_CONFIG/../nfua_iso/flatpakrepo.py"
[ -x "$root/usr/bin/flatpak" ] || { echo "25-flatpak: flatpak is not in the image (config/packages/apps.list)" >&2; exit 1; }
src="$(python3 -I -B "$tool" source "$cfg")" || exit 1
name="${src%% *}"
from="${src#* }"
tmp="/tmp/nfua-$name.flatpakrepo"
ok=0
for i in 1 2 3; do
    rm -f "$root$tmp"
    if chroot "$root" curl -fsSL --proto '=https' --proto-redir '=https' --max-filesize 65536 -o "$tmp" "$from"; then
        ok=1; break
    fi
    sleep 10
done
[ "$ok" = 1 ] || { echo "25-flatpak: could not download $from" >&2; exit 1; }
mkdir -p "$root/etc/flatpak/remotes.d"
python3 -I -B "$tool" check "$cfg" "$root$tmp" "$root/etc/flatpak/remotes.d/$name.flatpakrepo"
rm -f "$root$tmp"
# G-07: apply /etc/flatpak/remotes.d/*.flatpakrepo into /var/lib/flatpak/repo/config as root now
# so non-root users see the remote immediately without needing root initialization later.
chroot "$root" flatpak remote-list --system >/dev/null
