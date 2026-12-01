#!/bin/sh
# The live session's user and host (casper reads this file, also inside the initramfs).
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
cat > "$root/etc/casper.conf" <<'END'
# NFUA OS live session (casper)
export USERNAME="nfua"
export USERFULLNAME="Live session"
export HOST="nfua-os"
export BUILD_SYSTEM="Ubuntu"
export FLAVOUR="NFUA OS"
END
count=0
for vml in "$root"/boot/vmlinuz-*; do
    [ -e "$vml" ] || continue
    k="${vml##*/vmlinuz-}"
    if [ -e "$root/boot/initrd.img-$k" ]; then
        chroot "$root" update-initramfs -u -k "$k"
    else
        chroot "$root" update-initramfs -c -k "$k"
    fi
    [ -s "$root/boot/initrd.img-$k" ] || { echo "50-live: initrd.img-$k missing after update-initramfs" >&2; exit 1; }
    count=$((count + 1))
done
[ "$count" -gt 0 ] || { echo "50-live: no kernel found under /boot/vmlinuz-*" >&2; exit 1; }
