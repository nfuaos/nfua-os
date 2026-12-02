#!/bin/sh
# Copy config/files/common into the image (owned by root of the image), and record the live-only
# paths the installer deletes after it purged the live-only packages (README 6): the live parts are
# the packages nfua-live and nfua-calamares-settings since M3 (debs/), so this list only names their
# folders and the lists the build writes there (hooks 75 / 77), which no package owns.
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
umask 022
cp -r --no-preserve=ownership "$NFUA_ISO_CONFIG/files/common/." "$root/"
for f in \
    "$root/etc/systemd/system.conf.d/90-nfua-fast-shutdown.conf" \
    "$root/etc/systemd/user.conf.d/90-nfua-fast-shutdown.conf" \
    "$root/etc/sysctl.d/90-nfua-usb-writeback.conf" \
    "$root/etc/NetworkManager/conf.d/90-nfua-wifi-powersave.conf" \
    "$root/etc/udev/rules.d/90-nfua-hid-no-autosuspend.rules" \
    "$root/etc/sysctl.d/90-nfua-gaming.conf" \
    "$root/etc/security/limits.d/90-nfua-nofile.conf" \
    "$root/etc/systemd/system.conf.d/90-nfua-nofile.conf" \
    "$root/etc/systemd/user.conf.d/90-nfua-nofile.conf"; do
    if [ -f "$f" ]; then
        chmod 0644 "$f"
    fi
done
if [ -f "$root/etc/netplan/01-network-manager-all.yaml" ]; then
    chmod 0600 "$root/etc/netplan/01-network-manager-all.yaml"
fi
if [ -d "$root/etc/sudoers.d" ]; then
    chmod 0750 "$root/etc/sudoers.d"
fi
if [ -f "$root/etc/sudoers.d/90-nfua-pwfeedback" ]; then
    chmod 0440 "$root/etc/sudoers.d/90-nfua-pwfeedback"
    if [ "$(id -u)" -eq 0 ]; then
        chown 0:0 "$root/etc/sudoers.d" "$root/etc/sudoers.d/90-nfua-pwfeedback"
    fi
fi
mkdir -p "$root/usr/share/nfua-live"
printf '%s\n' /etc/calamares /usr/libexec/nfua-live /usr/share/nfua-live \
    /usr/share/applications/nfua-install-os.desktop /etc/xdg/autostart/nfua-live-session.desktop \
    > "$root/usr/share/nfua-live/remove-files.list"
