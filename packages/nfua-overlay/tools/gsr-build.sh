#!/bin/bash
# Build and install gpu-screen-recorder for this user only (no root, no setcap, no system files).
#
#   tools/gsr-build.sh            download, verify, build, install into ~/.local
#   tools/gsr-build.sh --check    download + verify + dependency check only (installs nothing)
#   tools/gsr-build.sh --undo     remove exactly the files the last install wrote (only under ~/.local)
#   tools/gsr-build.sh --status   installed version and capture options (read only)
#
# Source: the author's own git, tag 6.1.7 (an unsigned tag), checked twice:
#   commit 1d4946a16139b446e6308f741e9ba99f2ed5b3a7, and
#   sha512 of `git archive --format tar 6.1.7` = the checksum Arch Linux's official package pins
#   (independent of the author's server). The snapshot tarball of the same tag
#   (https://dec05eba.com/snapshot/gpu-screen-recorder.git.6.1.7.tar.gz) has sha256
#   17be095ed8c6200c467c1477cc127c97b056b25071443d015e0ef026cf3fcd73 and the identical tree.
# Build switches: no capability helper (-Dcapabilities=false: the KMS helper is not used on X11
# with NVIDIA), no systemd unit, no modprobe file, no desktop portal (Wayland only), application
# audio on (PipeWire). License of the program: GPL-3.0.
set -euo pipefail

VERSION=6.1.7
COMMIT=1d4946a16139b446e6308f741e9ba99f2ed5b3a7
SHA512=26b1b3c954c62498c770f1e7b36bae6df132c71a02252fa1809744da6acd321732c4f9b724d1e3816ae7696f359527381c36ec70fe1f8b552cbc7c710f4eb128
REPO=https://repo.dec05eba.com/gpu-screen-recorder
PREFIX="$HOME/.local"
STATE="${XDG_DATA_HOME:-$HOME/.local/share}/nfua/overlay"
LOG="$STATE/gsr-install-files.txt"
PCS="x11 xcomposite xrandr xfixes xdamage libpulse libavcodec libavformat libavutil libswresample libavfilter
     libva libva-drm libdrm wayland-egl wayland-client wayland-scanner dbus-1 libcap libpipewire-0.3 libspa-0.2 vulkan"

say() { printf 'gsr-build: %s\n' "$*"; }
die() { printf 'gsr-build: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" != 0 ] || die "run this as your own user, not as root"
MODE=${1:-install}

case "$MODE" in
    --status)
        if command -v gpu-screen-recorder >/dev/null 2>&1; then
            gpu-screen-recorder --version
            gpu-screen-recorder --list-capture-options 2>&1 | head -20
        else
            say "not installed"; exit 1
        fi
        exit 0;;
    --undo)
        [ -f "$LOG" ] || die "no install log ($LOG): nothing to undo"
        n=0
        while IFS= read -r f; do
            case "$f" in "$PREFIX"/*) ;; *) say "skipped (outside $PREFIX): $f"; continue;; esac
            if [ -f "$f" ] || [ -L "$f" ]; then rm -f -- "$f"; n=$((n+1)); fi
        done < "$LOG"
        rmdir --ignore-fail-on-non-empty "$PREFIX/include/gsr" "$PREFIX/share/gpu-screen-recorder/scripts" \
              "$PREFIX/share/gpu-screen-recorder" 2>/dev/null || true
        mv -f -- "$LOG" "$LOG.undone"
        say "removed $n files"; exit 0;;
    --check|install) ;;
    *) die "usage: gsr-build.sh [--check | --undo | --status]";;
esac

for tool in git meson ninja pkg-config cc; do
    command -v "$tool" >/dev/null 2>&1 || die "missing tool: $tool"
done
missing=""
for pc in $PCS; do pkg-config --exists "$pc" || missing="$missing $pc"; done

WORK=$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/nfua-overlay-gsr-build.XXXXXX")
cleanup() { case "$WORK" in "${XDG_CACHE_HOME:-$HOME/.cache}"/nfua-overlay-gsr-build.??????) rm -rf -- "$WORK";; esac; }
trap cleanup EXIT
say "downloading tag $VERSION into $WORK"
git -c advice.detachedHead=false clone -q --depth 1 --branch "$VERSION" "$REPO" "$WORK/src"
got=$(git -C "$WORK/src" rev-parse HEAD)
[ "$got" = "$COMMIT" ] || die "commit mismatch: got $got, want $COMMIT (not building)"
sum=$(git -C "$WORK/src" -c core.abbrev=no archive --format tar "$VERSION" | sha512sum | cut -d' ' -f1)
[ "$sum" = "$SHA512" ] || die "sha512 mismatch: got $sum (not building)"
say "verified: commit $COMMIT, sha512 matches the pinned value"
[ -z "$missing" ] || die "missing build packages for:$missing (install libva-dev / libcap-dev first)"
if [ "$MODE" = --check ]; then say "check ok: every dependency found"; exit 0; fi

cd "$WORK/src"
meson setup build --buildtype=release --prefix="$PREFIX" -Dstrip=true \
    -Dcapabilities=false -Dsystemd=false -Dnvidia_suspend_fix=false -Dportal=false -Dapp_audio=true >/dev/null
ninja -C build
meson install -C build --no-rebuild >/dev/null
mkdir -p "$STATE"
grep -v '^#' build/meson-logs/install-log.txt > "$LOG"
say "installed $(wc -l < "$LOG") files into $PREFIX (list: $LOG)"
"$PREFIX/bin/gpu-screen-recorder" --version
