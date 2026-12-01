#!/bin/sh
# The installed system's apt sources: the normal archive, not the build's snapshot.
# Also pre-enable 32-bit multiarch (i386) after mmdebstrap and all build-time apt calls finish
# so the offline snapshot build never fetches i386 indices while the live/installed OS is ready.
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
s="$NFUA_ISO_SUITE"
rm -f "$root/etc/apt/sources.list"
cat > "$root/etc/apt/sources.list.d/ubuntu.sources" <<END
Types: deb
URIs: https://archive.ubuntu.com/ubuntu
Suites: $s $s-updates $s-backports
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg

Types: deb
URIs: https://security.ubuntu.com/ubuntu
Suites: $s-security
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
END
chroot "$root" dpkg --add-architecture i386
