#!/bin/sh
# Mark installed NFUA packages as manually installed so apt autoremove never removes
# parts of the desktop when optional apps or live-only packages leave.
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
pkgs="$(chroot "$root" dpkg-query -W -f '${Status}\t${Package}\n' 'nfua-*' 'python3-nfua-common' 'linux-gamecapture' 2>/dev/null \
    | awk -F '\t' '$1 ~ / installed$/ && $2 != "nfua-live" && $2 != "nfua-calamares-settings" && $2 != "nfua-os-nvidia" { print $2 }' \
    | xargs)"
if [ -n "$pkgs" ]; then
    # shellcheck disable=SC2086
    chroot "$root" apt-mark manual $pkgs >/dev/null
fi
echo "85-apt-mark: marked installed NFUA packages as manual"
