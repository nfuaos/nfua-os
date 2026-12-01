#!/bin/sh
# The ISO's small package pool: the BIOS GRUB package (the image carries the EFI one; the two
# conflict, so a BIOS install swaps them offline). Copied out by the pipeline, then removed.
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
pool="$root/var/cache/nfua-pool"
rm -rf -- "${pool:?}"
mkdir -p "$pool"
chroot "$root" sh -c 'cd /var/cache/nfua-pool && apt-get download -q -o Acquire::Retries=10 -o Acquire::https::Pipeline-Depth=0 -o Acquire::https::Timeout=60 grub-pc grub-gfxpayload-lists'
ls "$pool"/grub-pc_*.deb "$pool"/grub-gfxpayload-lists_*.deb >/dev/null
