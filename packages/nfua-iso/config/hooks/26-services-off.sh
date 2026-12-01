#!/bin/sh
# Services that ship in the image but stay off until the user turns them on (README 4.1): folder sharing
# (Samba + the network discovery daemon: nfua-sharing's helper starts them when the user turns sharing on).
# Also enables the image's own one-shot that gives Task Manager's GPU counter helper its real capability
# at boot (config/files/common/etc/systemd/system/nfua-pmu-capability.service).
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
for u in smbd.service nmbd.service samba-ad-dc.service wsdd-server.service cups-browsed.service \
         apt-daily.timer apt-daily-upgrade.timer fwupd-refresh.timer; do
    if [ -e "$root/usr/lib/systemd/system/$u" ]; then
        chroot "$root" systemctl disable "$u" >/dev/null 2>&1 || true
        [ "$(chroot "$root" systemctl is-enabled "$u" 2>/dev/null)" = enabled ] \
            && { echo "26-services-off: $u is still enabled" >&2; exit 1; }
    fi
done
if [ -e "$root/usr/sbin/mount.cifs" ]; then
    if [ -z "$(chroot "$root" dpkg-statoverride --list /usr/sbin/mount.cifs 2>/dev/null || true)" ]; then
        chroot "$root" dpkg-statoverride --update --add root root 0755 /usr/sbin/mount.cifs >/dev/null 2>&1 || true
    fi
    chmod u-s "$root/usr/sbin/mount.cifs"
fi
for zd in "$root"/usr/lib/modules/*/ubuntu/dkms/zfs; do
    [ -d "$zd" ] || continue
    rm -rf -- "$zd"
    kdir="${zd%/ubuntu/dkms/zfs}"
    k="${kdir##*/}"
    chroot "$root" depmod -a "$k" >/dev/null 2>&1 || true
done
chroot "$root" systemctl enable nfua-pmu-capability.service
if [ -f "$root/etc/samba/smb.conf" ]; then
    sed -i -E 's/^([[:space:]]*server string[[:space:]]*=).*/\1 %h (NFUA OS)/' "$root/etc/samba/smb.conf"
fi
echo "26-services-off: sharing services off, nfua-pmu-capability enabled"
