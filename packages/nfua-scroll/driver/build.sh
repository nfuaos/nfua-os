#!/bin/bash
# Reproducible build of the patched X input driver (libinput_drv.so) WITHOUT installing anything.
#
#   driver/build.sh           build driver/out/libinput_drv.so (+ build-info.json), run the unit test
#   driver/build.sh --fetch   first fetch and VERIFY every input (driver/fetch.py: the source package by
#                             `apt-get source` when deb-src entries exist, else over HTTPS checked with gpgv
#                             against the archive keyring apt uses; the header packages by `apt-get
#                             download` checked against apt's signed package lists) and record their
#                             checksums in driver/SOURCES.sha256. No plain HTTP, nothing trusted on first use.
#
# Inputs (driver/dl or $NFUA_SCROLL_DL, checked against driver/SOURCES.sha256; a build refuses any
# input without a recorded checksum, which only a verified --fetch writes):
#   the Ubuntu source of xserver-xorg-input-libinput (orig tarball + Debian diff) of the INSTALLED
#   version (or recorded in SOURCES.sha256 in a minimal builder root), and the header packages
#   xserver-xorg-dev, libinput-dev, libudev-dev. The .deb files are only unpacked into $WORK/sysroot.
# Optional paths (for read-only source trees during package staging):
#   NFUA_SCROLL_DL    directory holding cached .deb / source files (default: driver/dl; falls back to driver/dl)
#   NFUA_SCROLL_WORK  writable scratch folder for sysroot/ and build/ (default: driver/)
#   NFUA_SCROLL_OUT   writable output folder (default: driver/out)
# The one change to the source is driver/scroll-wheel-factor.patch.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
D=$PWD
DL=${NFUA_SCROLL_DL:-$D/dl}
WORK=${NFUA_SCROLL_WORK:-$D}
OUT=${NFUA_SCROLL_OUT:-$D/out}
SRCPKG=xserver-xorg-input-libinput
inst() { dpkg-query -W -f='${Version}\n' "$1" 2>/dev/null | head -1 || true; }
rec_ver() {
    [ -f "$D/SOURCES.sha256" ] || return 0
    awk -v pat="$1" '$2 ~ pat { print $2; exit }' "$D/SOURCES.sha256"
}
DRV_VER=""; CORE_VER=""; LI_VER=""; UDEV_VER=""
if [ "${1-}" != --fetch ] && [ -f "$D/SOURCES.sha256" ]; then
    f=$(rec_ver "/${SRCPKG}_[^/]*\\.diff\\.gz$")
    [ -n "$f" ] && DRV_VER=${f#*"${SRCPKG}_"} && DRV_VER=${DRV_VER%.diff.gz}
    f=$(rec_ver '/xserver-xorg-dev_[^/]*\.deb$')
    if [ -n "$f" ]; then
        CORE_VER=${f#*xserver-xorg-dev_}
        CORE_VER=${CORE_VER%_*.deb}
        CORE_VER=${CORE_VER//%3a/:}
    fi
    f=$(rec_ver '/libinput-dev_[^/]*\.deb$')
    [ -n "$f" ] && LI_VER=${f#*libinput-dev_} && LI_VER=${LI_VER%_*.deb}
    f=$(rec_ver '/libudev-dev_[^/]*\.deb$')
    [ -n "$f" ] && UDEV_VER=${f#*libudev-dev_} && UDEV_VER=${UDEV_VER%_*.deb}
fi
[ -n "$DRV_VER" ] || DRV_VER=$(inst $SRCPKG)
[ -n "$CORE_VER" ] || CORE_VER=$(inst xserver-xorg-core)
[ -n "$LI_VER" ] || LI_VER=$(inst libinput10)
[ -n "$UDEV_VER" ] || UDEV_VER=$(inst libudev1)
[ -n "$DRV_VER" ] && [ -n "$CORE_VER" ] && [ -n "$LI_VER" ] || { echo "build: installed driver / server / libinput not found"; exit 1; }
UP=${DRV_VER%%-*}                               # 1.5.0-1build1 -> 1.5.0
ORIG=${SRCPKG}_$UP.orig.tar.gz; DIFF=${SRCPKG}_$DRV_VER.diff.gz
[ -d "$DL" ] || mkdir -p "$DL"
if [ "${1-}" = --fetch ]; then
    /usr/bin/python3 -I "$D/fetch.py" "$DL" "$D/SOURCES.sha256" --source "$SRCPKG=$DRV_VER" \
        --deb "xserver-xorg-dev=$CORE_VER" --deb "libinput-dev=$LI_VER" --deb "libudev-dev=$UDEV_VER" \
        || { echo "build: the verified fetch failed: nothing was recorded, nothing built"; exit 1; }
fi
find_in() {
    for dir in "$DL" "$D/dl"; do
        for p in "$dir"/$1; do
            if [ -f "$p" ]; then echo "$p"; return 0; fi
        done
    done
    echo "$DL/$1"
    return 1
}
ORIG_F=$(find_in "$ORIG") || true
DIFF_F=$(find_in "$DIFF") || true
CORE_DEB=$(find_in "xserver-xorg-dev_*${CORE_VER#*:}_*.deb") || true
LI_DEB=$(find_in "libinput-dev_${LI_VER}_*.deb") || true
UDEV_DEB=$(find_in "libudev-dev_${UDEV_VER}_*.deb") || true
DEBS=("$CORE_DEB" "$LI_DEB" "$UDEV_DEB")
for f in "$ORIG_F" "$DIFF_F" "${DEBS[@]}"; do
    [ -f "$f" ] || { echo "build: missing $f (the installed versions changed? run: driver/build.sh --fetch)"; exit 1; }
    rec_key="dl/$(basename "$f")"
    # no trust on first use: every input needs a checksum that a verified fetch recorded
    want=$([ -f "$D/SOURCES.sha256" ] && awk -v k="$rec_key" '$2 == k { print $1; exit }' "$D/SOURCES.sha256" || true)
    [ -n "$want" ] ||
        { echo "build: no verified checksum for $rec_key in SOURCES.sha256: run driver/build.sh --fetch (it checks the archive's signature, then records them); new driver version: review the patch!"; exit 1; }
    got=$(sha256sum "$f" | cut -d' ' -f1)
    [ "$got" = "$want" ] || { echo "build: an input does not match SOURCES.sha256 ($rec_key)"; exit 1; }
done
if [ "$DL" = "$D/dl" ]; then
    sha256sum --quiet --strict -c "$D/SOURCES.sha256" || { echo "build: an input does not match SOURCES.sha256"; exit 1; }
fi
rm -rf "$WORK/sysroot" "$WORK/build" "$OUT"
mkdir -p "$WORK/sysroot" "$WORK/build" "$OUT"
for f in "${DEBS[@]}"; do dpkg-deb -x "$f" "$WORK/sysroot"; done
SYS=$WORK/sysroot
export CFLAGS="-g -O2 -Werror=implicit-function-declaration -fno-omit-frame-pointer -mno-omit-leaf-frame-pointer -ffile-prefix-map=$WORK=. -flto=auto -ffat-lto-objects -fstack-protector-strong -fstack-clash-protection -Wformat -Werror=format-security -fcf-protection"
export CPPFLAGS="-Wdate-time -D_FORTIFY_SOURCE=3"
export LDFLAGS="-Wl,-Bsymbolic-functions -flto=auto -ffat-lto-objects -Wl,-z,relro"
export XORG_CFLAGS="-I$SYS/usr/include/xorg -I/usr/include/pixman-1 -I/usr/include/X11/dri -fvisibility=hidden"
export XORG_LIBS=" "
export LIBINPUT_CFLAGS="-I$SYS/usr/include"
export LIBINPUT_LIBS="-l:libinput.so.10"
export PKG_CONFIG_PATH="$SYS/usr/lib/x86_64-linux-gnu/pkgconfig:$SYS/usr/share/pkgconfig"
export SOURCE_DATE_EPOCH=1700000000

# one_build DIR PATCH(yes|no): unpack the Ubuntu source into $WORK/build/DIR and build it there.
# Both trees have paths of the same length, so the two builds differ only by the patch.
one_build() {
    mkdir -p "$WORK/build/$1"
    tar xzf "$ORIG_F" -C "$WORK/build/$1" --strip-components=1
    zcat "$DIFF_F" | patch -s -p1 -d "$WORK/build/$1"
    if [ -s "$WORK/build/$1/debian/patches/series" ] && grep -qv '^#' "$WORK/build/$1/debian/patches/series"; then
        echo "build: this Debian revision carries its own patches: not handled, stop"; exit 1
    fi
    [ "$2" = no ] || patch -s -p1 --fuzz=0 -d "$WORK/build/$1" < "$D/scroll-wheel-factor.patch"
    ( cd "$WORK/build/$1" && mkdir -p _b && cd _b &&
      ../configure --prefix=/usr --libdir=/usr/lib --with-xorg-module-dir=/usr/lib/xorg/modules/input \
           --with-sdkdir=/usr/include/xorg --disable-static >configure.log 2>&1 || { tail -30 configure.log; exit 1; }
      make -j"$(nproc)" >make.log 2>&1 || { tail -40 make.log; exit 1; } )
}
text_sha() { objcopy -O binary --only-section=.text "$1" /dev/stdout | sha256sum | cut -d' ' -f1; }

# 1. Control build WITHOUT the patch: when the stock binary is present, its machine code must
#    equal Ubuntu's own (the installed stock file, or its kept copy when patched is installed).
STOCK=/usr/lib/xorg/modules/input/libinput_drv.so
FAKE=${NFUA_SCROLL_ROOT-}
KEPT="$FAKE/var/lib/nfua-scroll/libinput_drv.so.stock-$DRV_VER"
[ -f "$KEPT" ] && STOCK=$KEPT
SAME_AS_UBUNTU=null
STOCK_SHA=""
STOCK_TEXT_SHA=""
if [ -f "$STOCK" ]; then
    one_build plain no
    SAME_AS_UBUNTU=false
    STOCK_SHA=$(sha256sum "$STOCK" | cut -d' ' -f1)
    STOCK_TEXT_SHA=$(text_sha "$STOCK")
    [ "$(text_sha "$WORK/build/plain/_b/src/.libs/libinput_drv.so")" = "$STOCK_TEXT_SHA" ] && SAME_AS_UBUNTU=true
    $SAME_AS_UBUNTU && echo "control build without the patch: machine code identical to Ubuntu's $STOCK" \
                    || echo "build: WARNING: the control build without the patch is NOT identical to $STOCK (other compiler version?)"
else
    echo "build: no stock driver at $STOCK (minimal build root): skipping control build comparison"
fi
# 2. The patched build.
one_build patch yes
SRC=$WORK/build/patch
cp "$SRC/_b/src/.libs/libinput_drv.so" "$OUT/libinput_drv.so"
strip --remove-section=.comment --remove-section=.note --strip-unneeded "$OUT/libinput_drv.so"
grep -E '^#define (HAVE_|PACKAGE_VERSION)' "$SRC/_b/config.h" | sort > "$OUT/config-defines.txt"
cat > "$OUT/build-info.json" <<J
{
 "driver_package": "$SRCPKG",
 "driver_version": "$DRV_VER",
 "xserver_xorg_core": "$CORE_VER",
 "libinput10": "$LI_VER",
 "libudev": "$UDEV_VER",
 "source_orig_sha256": "$(sha256sum "$ORIG_F" | cut -d' ' -f1)",
 "source_diff_sha256": "$(sha256sum "$DIFF_F" | cut -d' ' -f1)",
 "patch_sha256": "$(sha256sum "$D/scroll-wheel-factor.patch" | cut -d' ' -f1)",
 "stock_sha256_at_build": "$STOCK_SHA",
 "control_build_identical_to_ubuntu": $SAME_AS_UBUNTU,
 "stock_text_sha256": "$STOCK_TEXT_SHA",
 "built_sha256": "$(sha256sum "$OUT/libinput_drv.so" | cut -d' ' -f1)",
 "compiler": "$(gcc --version | head -1)"
}
J
# the patched wheel function, tested in isolation (taken out of the PATCHED source text)
awk '/^scale_wheel_value\(double value, float factor\)/{f=1; print "static inline double"} f{print} f&&/^}/{exit}' "$SRC/src/xf86libinput.c" > "$OUT/scale_wheel_value.inc"
[ -s "$OUT/scale_wheel_value.inc" ] || { echo "build: scale_wheel_value not found in the patched source"; exit 1; }
cc -O2 -Wall -Wextra -I"$OUT" -o "$OUT/test-wheel" "$D/test-wheel.c" -lm
"$OUT/test-wheel" | tail -1
echo "built $OUT/libinput_drv.so for $SRCPKG $DRV_VER"
