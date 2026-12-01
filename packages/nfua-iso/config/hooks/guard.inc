# Sourced by every hook: $1 must be mmdebstrap's chroot inside the build folder's tmp, never
# anything else (a hook runs as root of a user namespace that also owns the user's files).
set -eu
root="${1:-}"
case "$root" in
    "$NFUA_ISO_BUILD"/tmp/mmdebstrap.*) ;;
    *) echo "hook: refusing chroot path '$root'" >&2; exit 1 ;;
esac
[ -d "$root/etc" ] || { echo "hook: '$root' is not an image" >&2; exit 1; }
