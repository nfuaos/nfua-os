#!/bin/sh
# No identity of the build machine (README 5.7): generic host name, empty machine id,
# resolver link, no host keys, no random seed.
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
printf 'nfua-os\n' > "$root/etc/hostname"
printf '127.0.0.1\tlocalhost\n127.0.1.1\tnfua-os\n::1\tlocalhost ip6-localhost ip6-loopback\nff02::1\tip6-allnodes\nff02::2\tip6-allrouters\n' > "$root/etc/hosts"
rm -f "$root/etc/resolv.conf"
ln -s ../run/systemd/resolve/stub-resolv.conf "$root/etc/resolv.conf"
: > "$root/etc/machine-id"
rm -f "$root/var/lib/dbus/machine-id" "$root/var/lib/systemd/random-seed"
rm -f "$root"/etc/ssh/ssh_host_*
# ssl-cert made a "snakeoil" key pair at install: every system would share it. Removed here;
# nfua-snakeoil.service makes a fresh pair at first boot (live session and installed system).
rm -f "$root/etc/ssl/private/ssl-cert-snakeoil.key" "$root/etc/ssl/certs/ssl-cert-snakeoil.pem"
if [ -x "$root/usr/sbin/make-ssl-cert" ]; then
    mkdir -p "$root/etc/systemd/system/multi-user.target.wants"
    ln -sf ../nfua-snakeoil.service "$root/etc/systemd/system/multi-user.target.wants/nfua-snakeoil.service"
else
    rm -f "$root/etc/systemd/system/nfua-snakeoil.service"
fi
if [ -f "$root/etc/chrony/sources.d/nfua-ntp-pools.sources" ]; then
    rm -f "$root/etc/chrony/sources.d/ubuntu-ntp-pools.sources" "$root/etc/chrony/conf.d/ubuntu-nts.conf"
fi
