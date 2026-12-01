#!/bin/sh
# Leftovers of the build: temp files, shell history, logs.
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
# mmdebstrap keeps its own apt config in the chroot's /tmp until it finishes: leave it.
find "$root/tmp" "$root/var/tmp" -mindepth 1 -maxdepth 1 ! -name 'mmdebstrap.*' -exec rm -rf -- {} +
rm -f "$root/root/.bash_history" "$root/etc/apt/apt.conf.d/99mmdebstrap"
rm -rf "$root"/usr/lib/modules/*/ubuntu/dkms/zfs
chmod 0600 "$root"/boot/initrd.img-* 2>/dev/null || true
find "$root/var/crash" -mindepth 1 -delete 2>/dev/null || true
find "$root/var/log" -type f -delete
