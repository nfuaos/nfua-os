#!/bin/sh
# The NFUA boot screen (README 6): the nfua-boot-splash package installed the pinned theme as
# /usr/share/plymouth/themes/nfua and offered it as a default.plymouth choice (its postinst, priority 120);
# here the theme is checked and set as the image's choice, before hook 50 makes the live initramfs.
# The installer's initramfs step makes the installed system's boot image from the same files.
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
themes="/usr/share/plymouth/themes"
src="$root$themes/nfua"
[ -f "$src/nfua.plymouth" ] || { echo "35-boot-splash: $src is missing (the nfua-boot-splash package)" >&2; exit 1; }
[ -f "$root/usr/sbin/plymouthd" ] || { echo "35-boot-splash: plymouth is not in the image (config/packages)" >&2; exit 1; }
chroot "$root" dpkg-query -S "$themes/nfua/nfua.plymouth" 2>/dev/null | grep -q '^nfua-boot-splash:' \
    || { echo "35-boot-splash: $themes/nfua/nfua.plymouth is not the nfua-boot-splash package's file" >&2; exit 1; }
grep -qx 'ModuleName=script' "$src/nfua.plymouth" \
    && grep -qx "ScriptFile=$themes/nfua/nfua.script" "$src/nfua.plymouth" \
    && grep -qx "ImageDir=$themes/nfua" "$src/nfua.plymouth" \
    || { echo "35-boot-splash: $src/nfua.plymouth is not the script theme this hook expects" >&2; exit 1; }
# only regular files: PNG pictures, the theme file and its script (no links, no folders)
for f in "$src"/* "$src"/.[!.]*; do
    [ -e "$f" ] || [ -L "$f" ] || continue
    b="${f##*/}"
    if [ -L "$f" ] || [ ! -f "$f" ]; then echo "35-boot-splash: $b is not a regular file" >&2; exit 1; fi
    case "$b" in
        nfua.plymouth|nfua.script) ;;
        *.png) [ "$(head -c 4 "$f" | od -An -c | tr -d ' \n')" = '211PNG' ] \
                   || { echo "35-boot-splash: $b is not a PNG" >&2; exit 1; } ;;
        *) echo "35-boot-splash: unexpected file $b" >&2; exit 1 ;;
    esac
done
chroot "$root" update-alternatives --set default.plymouth "$themes/nfua/nfua.plymouth"
echo "35-boot-splash: $themes/nfua ($(ls "$src" | wc -l) files) is the default boot screen"
