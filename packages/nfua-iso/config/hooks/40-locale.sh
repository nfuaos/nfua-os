#!/bin/sh
# Locales of the ISO languages (README 13.6); English is the default.
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
for l in en_US.UTF-8 uk_UA.UTF-8; do
    grep -q "^$l " "$root/etc/locale.gen" 2>/dev/null || printf '%s UTF-8\n' "$l" >> "$root/etc/locale.gen"
done
chroot "$root" locale-gen
printf 'LANG=en_US.UTF-8\n' > "$root/etc/default/locale"
