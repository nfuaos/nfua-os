#!/bin/sh
# Copy config/files/common into the image (owned by root of the image), and record the live-only
# paths the installer deletes after it purged the live-only packages (README 6): the live parts are
# the packages nfua-live and nfua-calamares-settings since M3 (debs/), so this list only names their
# folders and the lists the build writes there (hooks 75 / 77), which no package owns.
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
cp -r --no-preserve=ownership "$NFUA_ISO_CONFIG/files/common/." "$root/"
if [ -f "$root/etc/netplan/01-network-manager-all.yaml" ]; then
    chmod 0600 "$root/etc/netplan/01-network-manager-all.yaml"
fi
mkdir -p "$root/usr/share/nfua-live"
printf '%s\n' /etc/calamares /usr/libexec/nfua-live /usr/share/nfua-live \
    /usr/share/applications/nfua-install-os.desktop /etc/xdg/autostart/nfua-live-session.desktop \
    > "$root/usr/share/nfua-live/remove-files.list"
