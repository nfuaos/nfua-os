#!/bin/sh
# Remove the temporary update-initramfs diversion added in essential_hooks so initramfs-tools'
# real binary is restored before later hooks (e.g. 50-live.sh) rebuild the initramfs.
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
if [ -n "$(chroot "$root" dpkg-divert --list /usr/sbin/update-initramfs)" ]; then
    rm -f "$root/usr/sbin/update-initramfs"
    chroot "$root" dpkg-divert --local --rename --remove /usr/sbin/update-initramfs
fi
[ -x "$root/usr/sbin/update-initramfs" ] || { echo "02-restore-initramfs: /usr/sbin/update-initramfs missing or not executable" >&2; exit 1; }
if [ -n "$(chroot "$root" dpkg-divert --list /usr/sbin/update-initramfs)" ]; then
    echo "02-restore-initramfs: diversion still present" >&2
    exit 1
fi
echo "02-restore-initramfs: restored real /usr/sbin/update-initramfs"
