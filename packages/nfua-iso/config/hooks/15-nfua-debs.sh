#!/bin/sh
# The NFUA packages (README 3 step 3, 4.3): mmdebstrap installed them from the build's local repository
# (build/repo, nfua_iso/localrepo.py) through the lists (nfua.list: nfua-os-desktop and what it depends on;
# live-only.list: nfua-live, nfua-calamares-settings). Here: every package of that repository is in the
# image at exactly the version the build made (never an older copy from a cache or another source).
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
index="$NFUA_ISO_BUILD/repo/Packages"
[ -s "$index" ] || { echo "15-nfua-debs: no $index (the packages step did not run)" >&2; exit 1; }
n=0
pkg=""
while IFS= read -r line; do
    case "$line" in
        "Package: "*) pkg="${line#Package: }" ;;
        "Version: "*)
            want="${line#Version: }"
            # nfua-os-nvidia is built into the local repo for every build, but only installed in
            # variants whose lists include "nvidia".
            if [ "$pkg" = nfua-os-nvidia ] && [ -n "${NFUA_ISO_VARIANT:-}" ] \
                    && ! grep -qE '^[[:space:]]*lists[[:space:]]*=.*["'\'']nvidia["'\'']' "$NFUA_ISO_CONFIG/variants/$NFUA_ISO_VARIANT.toml" 2>/dev/null; then
                continue
            fi
            have="$(chroot "$root" dpkg-query -W -f '${Status} ${Version}' "$pkg" 2>/dev/null || true)"
            if [ "$have" != "install ok installed $want" ]; then
                echo "15-nfua-debs: $pkg $want is not installed (dpkg: '${have:-not known}')" >&2
                exit 1
            fi
            n=$((n + 1)) ;;
    esac
done < "$index"
echo "15-nfua-debs: $n NFUA package(s) installed at the built versions"
