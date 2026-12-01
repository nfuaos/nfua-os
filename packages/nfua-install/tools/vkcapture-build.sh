#!/bin/bash
# Build and install obs-vkcapture for this user only (no root, no system files): OBS "Game Capture" for
# Vulkan and OpenGL games, the way the native game capture works on other systems.
#
#   tools/vkcapture-build.sh            download the pinned source, verify it, build, install (user space)
#   tools/vkcapture-build.sh --check    download + verify + dependency check only (installs nothing)
#   tools/vkcapture-build.sh --undo     remove exactly the files and links the last install wrote
#   tools/vkcapture-build.sh --status   installed or not (read only, no download)
#   tools/vkcapture-build.sh --pinned   exit 0 when the source is pinned (read only)
#   tools/vkcapture-build.sh --pin TAG  download TAG once and PRINT its commit and sha512 (changes nothing);
#                                       the values are then compared with an independent source and written
#                                       below by hand
#
# Source: the author's own git (https://github.com/nowrep/obs-vkcapture). Not in the Ubuntu 26.04 archive.
# It is built only when the tag, its commit and the sha512 of `git archive TAG` match the PINNED values
# below; until they are pinned the script refuses to build. License of the program: GPL-2.0.
# Where things go:
#   ~/.local/lib, ~/.local/bin (obs-gamecapture / obs-vkcapture / obs-glcapture wrappers),
#   ~/.local/share/vulkan/implicit_layer.d (the Vulkan layer: the loader reads it there; the layer's own
#     description switches it on only with OBS_VKCAPTURE=1, which obs-gamecapture sets, so other programs are
#     left alone; checked in v1.5.6's src/obs_vkcapture.json.in: enable_environment OBS_VKCAPTURE=1),
#   ~/.config/obs-studio/plugins/linux-vkcapture/{bin/64bit,data} (links: where OBS looks for user plugins).
# Build packages (through App Installer, with the plan shown): cmake, libobs-dev, libvulkan-dev,
# libwayland-dev, libx11-xcb-dev, libegl-dev, libgl-dev, glslang-tools, pkg-config, git, build-essential.
set -euo pipefail

# Pinned 2026-11-19 (the user's OK to fetch the source once). Checked independently: GitHub's release tarball
# obs-vkcapture-1.5.6.tar.gz has the sha512 the AUR package pins (pkgver 1.5.6, sha512sums 23aed97f...101c43c),
# the commit written inside that tarball is the commit below, and its files are identical to that commit's tree.
VERSION="v1.5.6"
COMMIT="a9ea91fe1994708067e95d4159852b11b4209a16"
SHA512="0f019c37c3822983586a6c31a8dc687f5063613df4b0fe355cc2647dc0ac70cd751f577cb8c0cd085393272f3a99f406785b447417a6785fc32c21c2b015400e"
REPO=https://github.com/nowrep/obs-vkcapture
PREFIX="$HOME/.local"
OBSPLUG="${XDG_CONFIG_HOME:-$HOME/.config}/obs-studio/plugins/linux-vkcapture"
STATE="${XDG_DATA_HOME:-$HOME/.local/share}/nfua/install"
LOG="$STATE/vkcapture-install-files.txt"
TOOLS="git cmake make pkg-config cc c++ glslangValidator"
PCS="libobs vulkan wayland-client x11-xcb egl gl"

say() { printf 'vkcapture-build: %s\n' "$*"; }
die() { printf 'vkcapture-build: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" != 0 ] || die "run this as your own user, not as root"
MODE=${1:-install}

case "$MODE" in
    --status)
        if [ -f "$LOG" ] && [ -e "$OBSPLUG/bin/64bit/linux-vkcapture.so" ]; then
            say "installed ($(wc -l < "$LOG") files; plugin in $OBSPLUG)"; exit 0
        fi
        say "not installed"; exit 1;;
    --pinned)
        [ -n "$VERSION" ] && [ -n "$COMMIT" ] && [ -n "$SHA512" ] && { say "pinned: $VERSION"; exit 0; }
        say "not pinned yet"; exit 3;;
    --undo)
        [ -f "$LOG" ] || die "no install log ($LOG): nothing to undo"
        n=0
        while IFS= read -r f; do
            case "$f" in "$PREFIX"/*|"$OBSPLUG"/*) ;; *) say "skipped (outside the install folders): $f"; continue;; esac
            if [ -f "$f" ] || [ -L "$f" ]; then rm -f -- "$f"; n=$((n+1)); fi
        done < "$LOG"
        rmdir --ignore-fail-on-non-empty "$OBSPLUG/bin/64bit" "$OBSPLUG/bin" "$OBSPLUG" 2>/dev/null || true
        mv -f -- "$LOG" "$LOG.undone"
        say "removed $n files"; exit 0;;
    --pin)
        TAG=${2:-}
        [[ "$TAG" =~ ^v?[0-9][0-9.]*$ ]] || die "usage: vkcapture-build.sh --pin TAG (for example v1.5.1)"
        mkdir -p "${XDG_CACHE_HOME:-$HOME/.cache}"
        WORK=$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/nfua-install-vkcapture-pin.XXXXXX")
        trap 'case "$WORK" in "${XDG_CACHE_HOME:-$HOME/.cache}"/nfua-install-vkcapture-pin.??????) rm -rf -- "$WORK";; esac' EXIT
        git -c advice.detachedHead=false clone -q --depth 1 --branch "$TAG" "$REPO" "$WORK/src"
        printf 'VERSION="%s"\nCOMMIT="%s"\nSHA512="%s"\n' "$TAG" "$(git -C "$WORK/src" rev-parse HEAD)" \
            "$(git -C "$WORK/src" -c core.abbrev=no archive --format tar "$TAG" | sha512sum | cut -d' ' -f1)"
        # the release tarball GitHub serves, made again locally (what packagers pin, e.g. the AUR's sha512sums)
        printf 'TARBALL_SHA512="%s"   (obs-vkcapture-%s.tar.gz, made here with git archive)\n' \
            "$(git -C "$WORK/src" archive --format tar.gz --prefix "obs-vkcapture-${TAG#v}/" "$TAG" | sha512sum | cut -d' ' -f1)" "${TAG#v}"
        say "compare these with an independent source before writing them into this script"
        exit 0;;
    --check|install) ;;
    *) die "usage: vkcapture-build.sh [--check | --undo | --status | --pinned | --pin TAG]";;
esac

[ -n "$VERSION" ] && [ -n "$COMMIT" ] && [ -n "$SHA512" ] || \
    die "not pinned yet: the tag, commit and sha512 must be written into this script first (see --pin)"
command -v git >/dev/null 2>&1 || die "missing tool: git"
missing=""
for tool in $TOOLS; do command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"; done
for pc in $PCS; do pkg-config --exists "$pc" 2>/dev/null || missing="$missing $pc"; done

mkdir -p "${XDG_CACHE_HOME:-$HOME/.cache}"
WORK=$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/nfua-install-vkcapture-build.XXXXXX")
cleanup() { case "$WORK" in "${XDG_CACHE_HOME:-$HOME/.cache}"/nfua-install-vkcapture-build.??????) rm -rf -- "$WORK";; esac; }
trap cleanup EXIT
say "downloading tag $VERSION into $WORK"
git -c advice.detachedHead=false clone -q --depth 1 --branch "$VERSION" "$REPO" "$WORK/src"
got=$(git -C "$WORK/src" rev-parse HEAD)
[ "$got" = "$COMMIT" ] || die "commit mismatch: got $got, want $COMMIT (not building)"
sum=$(git -C "$WORK/src" -c core.abbrev=no archive --format tar "$VERSION" | sha512sum | cut -d' ' -f1)
[ "$sum" = "$SHA512" ] || die "sha512 mismatch: got $sum (not building)"
say "verified: commit $COMMIT, sha512 matches the pinned value"
[ -z "$missing" ] || die "missing for the build:$missing (install the build packages with App Installer first)"
if [ "$MODE" = --check ]; then say "check ok: every dependency found"; exit 0; fi

cd "$WORK/src"
cmake -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX" -DCMAKE_INSTALL_LIBDIR=lib >/dev/null
cmake --build build -j"$(nproc)" >/dev/null
cmake --install build >/dev/null
mkdir -p "$STATE"
cp build/install_manifest.txt "$LOG"
plugin=$(grep -m1 '/linux-vkcapture\.so$' "$LOG" || true)
[ -n "$plugin" ] || die "the build did not install the OBS plugin (see $LOG)"
mkdir -p "$OBSPLUG/bin/64bit"
ln -sfn "$plugin" "$OBSPLUG/bin/64bit/linux-vkcapture.so"; echo "$OBSPLUG/bin/64bit/linux-vkcapture.so" >> "$LOG"
data=$(grep -m1 '/obs-plugins/linux-vkcapture/' "$LOG" | sed 's#\(/obs-plugins/linux-vkcapture\)/.*#\1#' || true)
if [ -n "$data" ]; then ln -sfn "$data" "$OBSPLUG/data"; echo "$OBSPLUG/data" >> "$LOG"; fi
layer=$(grep -m1 'implicit_layer.d/.*\.json$' "$LOG" || true)
[ -n "$layer" ] || die "the build did not install the Vulkan layer description (see $LOG)"
lib=$(sed -n 's/.*"library_path"[^"]*"\([^"]*\)".*/\1/p' "$layer")
case "$lib" in /*) [ -f "$lib" ] || die "the Vulkan layer names $lib, which does not exist";; esac
say "installed $(wc -l < "$LOG") files and links (list: $LOG)"
say "in OBS: add the source \"Game Capture\"; start a game with: obs-gamecapture %command% (Steam launch options)"
