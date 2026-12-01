#!/bin/sh
# The build's local repository (build/repo, copy:// [trusted=yes]) served only mmdebstrap's own install of
# the NFUA packages; inside the chroot its host path does not exist, so the later hooks' `apt-get update`
# would fail on it. First hook: its sources line and its package lists leave the image (they would also
# name the build folder). The NFUA packages are installed by then (hook 15 checks them).
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
for f in "$root/etc/apt/sources.list" "$root"/etc/apt/sources.list.d/*.list; do
    [ -f "$f" ] || continue
    grep -v '^deb \[trusted=yes\] copy://' "$f" > "$f.nfua-new" || true
    cat "$f.nfua-new" > "$f"
    rm -f "$f.nfua-new"
done
find "$root/var/lib/apt/lists" -maxdepth 1 -type f -name '*_repo_._*' -delete 2>/dev/null || true
if grep -rqs 'copy://' "$root/etc/apt/sources.list" "$root/etc/apt/sources.list.d"; then
    echo "05-local-repo: the local repository is still in the image's sources" >&2
    exit 1
fi
echo "05-local-repo: the build's local repository left the image's sources"
