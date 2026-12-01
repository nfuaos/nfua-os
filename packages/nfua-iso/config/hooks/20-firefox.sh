#!/bin/sh
# Firefox from Mozilla's own apt repository (README 13.3). Key fingerprint checked in README
# config notes: 35BAA0B33E9EB396F59CA838C0BA5CE6DC6315A3.
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
install -d -m 0755 "$root/etc/apt/keyrings" "$root/etc/apt/preferences.d" "$root/etc/apt/sources.list.d"
install -m 0644 "$NFUA_ISO_CONFIG/keys/packages.mozilla.org.asc" "$root/etc/apt/keyrings/packages.mozilla.org.asc"
cat > "$root/etc/apt/sources.list.d/mozilla.sources" <<'END'
Types: deb
URIs: https://packages.mozilla.org/apt
Suites: mozilla
Components: main
Signed-By: /etc/apt/keyrings/packages.mozilla.org.asc
END
cat > "$root/etc/apt/preferences.d/mozilla" <<'END'
Package: firefox firefox-*
Pin: origin packages.mozilla.org
Pin-Priority: 990
END
# Mozilla's mirror is sometimes mid-sync (index size mismatch): retry a few times.
ok=0
for i in 1 2 3 4 5; do
    if chroot "$root" apt-get update -q -o Acquire::Retries=3 -o APT::Update::Error-Mode=any \
        -o APT::Get::List-Cleanup=0 \
        -o Dir::Etc::sourcelist=sources.list.d/mozilla.sources -o Dir::Etc::sourceparts=-; then ok=1; break; fi
    sleep 30
done
[ "$ok" = 1 ] || { echo "20-firefox: apt-get update kept failing" >&2; exit 1; }
chroot "$root" env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends firefox firefox-l10n-uk
