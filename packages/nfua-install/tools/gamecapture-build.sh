#!/bin/bash
# Build and install linux-gamecapture for this user only (no root, no system files): always-on Vulkan
# implicit layer + XComposite fallback for OBS Studio Game Capture (zero launch options needed).
#
#   tools/gamecapture-build.sh            build from local linux-gamecapture source & install (user space)
#   tools/gamecapture-build.sh --check    verify source and build dependencies (installs nothing)
#   tools/gamecapture-build.sh --undo     remove files and links written by the last user-space install
#   tools/gamecapture-build.sh --status   installed or not (read only)
set -euo pipefail

APP_DIR=$(cd "$(dirname "$(realpath "$0")")/.." && pwd)
PREFIX="$HOME/.local"
OBSPLUG="${XDG_CONFIG_HOME:-$HOME/.config}/obs-studio/plugins/linux-gamecapture"
STATE="${XDG_DATA_HOME:-$HOME/.local/share}/nfua/install"
LOG="$STATE/gamecapture-install-files.txt"
ROOT="${NFUA_INSTALL_ROOT:-}"
TOOLS="cmake pkg-config cc"
PCS="libobs vulkan x11 xcb xcb-xfixes xrandr egl"

say() { printf 'gamecapture-build: %s\n' "$*"; }
die() { printf 'gamecapture-build: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" != 0 ] || die "run this as your own user, not as root"
MODE=${1:-install}

find_src() {
    if [ -n "${NFUA_GAMECAPTURE_SRC:-}" ] && [ -f "$NFUA_GAMECAPTURE_SRC/CMakeLists.txt" ]; then
        printf '%s\n' "$NFUA_GAMECAPTURE_SRC"
        return 0
    fi
    /usr/bin/python3 - "$APP_DIR" <<'PY'
import os, sys
sys.path.insert(0, sys.argv[1])
try:
    import libpath  # noqa: F401
    from nfua_common import apps
    p = apps.folder("linux-gamecapture")
    if p and os.path.isfile(os.path.join(p, "CMakeLists.txt")):
        print(p)
except Exception:
    pass
PY
}

sys_installed() {
    [ -f "$ROOT/usr/lib/x86_64-linux-gnu/obs-plugins/linux-gamecapture.so" ] && \
        [ -f "$ROOT/usr/share/vulkan/implicit_layer.d/gamecapture_64.json" ]
}

user_installed() {
    [ -f "$LOG" ] && [ -e "$OBSPLUG/bin/64bit/linux-gamecapture.so" ] && \
        [ -f "$PREFIX/share/vulkan/implicit_layer.d/gamecapture_64.json" ]
}

case "$MODE" in
    --status)
        if user_installed; then
            say "installed for user ($(wc -l < "$LOG") files; plugin in $OBSPLUG)"; exit 0
        fi
        if sys_installed; then
            say "installed system-wide"; exit 0
        fi
        say "not installed"; exit 1;;
    --undo)
        if ! [ -f "$LOG" ]; then
            if sys_installed; then
                say "installed system-wide via package; nothing to undo here"; exit 0
            fi
            die "no install log ($LOG): nothing to undo"
        fi
        n=0
        while IFS= read -r f; do
            case "$f" in "$PREFIX"/*|"$OBSPLUG"/*) ;; *) say "skipped (outside the install folders): $f"; continue;; esac
            if [ -f "$f" ] || [ -L "$f" ]; then rm -f -- "$f"; n=$((n+1)); fi
        done < "$LOG"
        rmdir --ignore-fail-on-non-empty "$OBSPLUG/bin/64bit" "$OBSPLUG/bin" "$OBSPLUG" 2>/dev/null || true
        mv -f -- "$LOG" "$LOG.undone"
        say "removed $n files"; exit 0;;
    --ready)
        SRC=$(find_src || true)
        if [ -z "$SRC" ]; then
            say "linux-gamecapture source is not on this PC (install the linux-gamecapture package)"
            exit 1
        fi
        exit 0;;
    --check|install) ;;
    *) die "usage: gamecapture-build.sh [--check | --ready | --undo | --status]";;
esac

SRC=$(find_src || true)
[ -n "$SRC" ] && [ -f "$SRC/CMakeLists.txt" ] || \
    die "linux-gamecapture source folder was not found on this PC (install the linux-gamecapture package instead)"

missing=""
for tool in $TOOLS; do command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"; done
for pc in $PCS; do pkg-config --exists "$pc" 2>/dev/null || missing="$missing $pc"; done
[ -z "$missing" ] || die "missing for the build:$missing (install the build packages with App Installer first)"
if [ "$MODE" = --check ]; then say "check ok: source ($SRC) and build dependencies found"; exit 0; fi

mkdir -p "${XDG_CACHE_HOME:-$HOME/.cache}"
WORK=$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/nfua-install-gamecapture-build.XXXXXX")
cleanup() { case "$WORK" in "${XDG_CACHE_HOME:-$HOME/.cache}"/nfua-install-gamecapture-build.??????) rm -rf -- "$WORK";; esac; }
trap cleanup EXIT

say "building linux-gamecapture from $SRC"
cmake -S "$SRC" -B "$WORK/build" -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX" -DCMAKE_INSTALL_LIBDIR=lib >/dev/null
cmake --build "$WORK/build" -j"$(nproc)" >/dev/null
cmake --install "$WORK/build" >/dev/null

mkdir -p "$STATE"
cp "$WORK/build/install_manifest.txt" "$LOG"
plugin=$(grep -m1 '/linux-gamecapture\.so$' "$LOG" || true)
[ -n "$plugin" ] || die "the build did not install the OBS plugin (see $LOG)"
mkdir -p "$OBSPLUG/bin/64bit"
ln -sfn "$plugin" "$OBSPLUG/bin/64bit/linux-gamecapture.so"; echo "$OBSPLUG/bin/64bit/linux-gamecapture.so" >> "$LOG"
data=$(grep -m1 '/obs-plugins/linux-gamecapture/' "$LOG" | sed 's#\(/obs-plugins/linux-gamecapture\)/.*#\1#' || true)
if [ -n "$data" ]; then ln -sfn "$data" "$OBSPLUG/data"; echo "$OBSPLUG/data" >> "$LOG"; fi
layer=$(grep -m1 'implicit_layer.d/.*\.json$' "$LOG" || true)
[ -n "$layer" ] || die "the build did not install the Vulkan layer description (see $LOG)"
lib=$(sed -n 's/.*"library_path"[^"]*"\([^"]*\)".*/\1/p' "$layer")
case "$lib" in /*) [ -f "$lib" ] || die "the Vulkan layer names $lib, which does not exist";; esac
say "installed $(wc -l < "$LOG") files and links (list: $LOG)"
say "in OBS Studio: add a Game Capture source; games capture automatically with zero launch options"
