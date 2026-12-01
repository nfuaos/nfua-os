#!/bin/bash
# xfwm4-patch/build.sh [BUILD_DIR]: build the patched xfwm4 for the INSTALLED xfwm4 package version
# without installing anything on the host (2026-11-20).
#   1. source: the exact Ubuntu source package (orig tarball + debian tarball) from Launchpad, checked
#      against the .dsc's SHA-256 sums; Ubuntu's own debian/patches (if any) applied, then ours;
#   2. build dependencies: `apt-get download` of the -dev packages (no root, no apt config change),
#      unpacked with `dpkg -x` into a private sysroot; their .so links point to the host's libraries,
#      so the binary links against exactly the libraries the stock xfwm4 uses;
#   3. configure with Debian's flags (dpkg-buildflags, hardening=+all), build common/ and src/ only.
# Output: BUILD_DIR/out/xfwm4-nfua (+ xfwm4-stock, the same source unpatched, for comparisons) and
# BUILD_DIR/out/BUILT_FOR (the package version). Default BUILD_DIR: ~/.cache/nfua-xfwm4-build.
# Needs: curl, apt-get, dpkg, gcc, make, pkg-config, dpkg-buildflags (all on the host already).
set -e
HERE=$(dirname "$(realpath "$0")")
B=${1:-$HOME/.cache/nfua-xfwm4-build}
VER=$(dpkg-query -W -f='${Version}' xfwm4)
UP=${VER%%-*}; UP=${UP#*:}
mkdir -p "$B/src" "$B/debs" "$B/out"
cd "$B/src"
LP=https://launchpad.net/ubuntu/+archive/primary/+sourcefiles/xfwm4/$VER
for f in "xfwm4_$VER.dsc" "xfwm4_$UP.orig.tar.bz2" "xfwm4_$VER.debian.tar.xz"; do
    [ -s "$f" ] || curl -sfLO "$LP/$f"
done
for f in "xfwm4_$UP.orig.tar.bz2" "xfwm4_$VER.debian.tar.xz"; do
    want=$(awk -v f="$f" '/^Checksums-Sha256:/{s=1;next} /^[A-Z]/{s=0} s && $3==f {print $1}' "xfwm4_$VER.dsc")
    have=$(sha256sum "$f" | cut -d' ' -f1)
    [ -n "$want" ] && [ "$want" = "$have" ] || { echo "checksum mismatch: $f" >&2; exit 1; }
done

# private sysroot of the -dev packages (recursive -dev dependencies of the Build-Depends)
SR=$B/sysroot
if [ ! -f "$SR/.done-$VER" ]; then
    seeds=$(awk '/^Build-Depends:/{sub(/^Build-Depends:/,""); print}' "xfwm4_$VER.dsc" | tr ',' '\n' | \
            sed 's/[[(].*//; s/^ *//; s/ *$//' | grep -E -- '-dev$' | grep -v xfce4-dev-tools)
    seeds="$seeds libxrandr-dev libxinerama-dev libxi-dev libsm-dev libice-dev"
    python3 - "$B/devlist.txt" $seeds <<'EOF'
import re, subprocess, sys
out, todo, seen = sys.argv[1], list(sys.argv[2:]), set()
def cand(p):
    o = subprocess.run(["apt-cache", "policy", p], capture_output=True, text=True).stdout
    m = re.search(r"Candidate: (\S+)", o)
    return m and m.group(1) != "(none)"
def provider(p):
    o = subprocess.run(["apt-cache", "showpkg", p], capture_output=True, text=True).stdout
    part = o.split("Reverse Provides:", 1)[1].strip().splitlines() if "Reverse Provides:" in o else []
    return part[0].split()[0] if part else None
while todo:
    p = todo.pop()
    if p in seen or p.startswith("gir1.2-") or p == "libc-dev":
        continue
    if not cand(p):
        q = provider(p)
        seen.add(p)
        if q and q not in seen:
            todo.append(q)
        continue
    seen.add(p)
    o = subprocess.run(["apt-cache", "depends", "--no-recommends", "--no-suggests", "--no-conflicts", "--no-breaks",
                        "--no-replaces", "--no-enhances", p], capture_output=True, text=True).stdout
    for line in o.splitlines():
        m = re.match(r"\s*\|?(Pre)?Depends: <?([^>\s]+)>?", line)
        if m:
            d = m.group(2).split(":")[0]
            if (d.endswith("-dev") or d.startswith("x11proto") or d == "xtrans-dev") and d not in seen:
                todo.append(d)
open(out, "w").write("\n".join(sorted(x for x in seen if cand(x))) + "\n")
EOF
    (cd "$B/debs" && apt-get download $(cat "$B/devlist.txt") >/dev/null)
    rm -rf "$SR"; mkdir -p "$SR"
    for d in "$B"/debs/*.deb; do dpkg -x "$d" "$SR"; done
    # .so links of -dev packages point at runtime files that are not in the sysroot: use the host's
    find "$SR" -name '*.so' -type l | while read -r l; do
        t=$(readlink "$l"); case "$t" in /*) tgt=$SR$t;; *) tgt=$(dirname "$l")/$t;; esac
        [ -e "$tgt" ] && continue
        rel=${l#"$SR"}; hd=$(dirname "$rel"); base=$(basename "$t")
        if [ -e "$hd/$base" ]; then ln -sf "$hd/$base" "$l"; elif [ -e "$rel" ]; then ln -sf "$(readlink -f "$rel")" "$l"; fi
    done
    [ -f /usr/share/pkgconfig/shared-mime-info.pc ] && cp /usr/share/pkgconfig/shared-mime-info.pc "$SR/usr/share/pkgconfig/"
    touch "$SR/.done-$VER"
fi

export PKG_CONFIG_PATH= PKG_CONFIG_LIBDIR=$SR/usr/lib/x86_64-linux-gnu/pkgconfig:$SR/usr/share/pkgconfig PKG_CONFIG_SYSROOT_DIR=$SR
export DEB_BUILD_MAINT_OPTIONS=hardening=+all DEB_LDFLAGS_MAINT_APPEND="-Wl,-O1 -Wl,-z,defs"
export CFLAGS="$(dpkg-buildflags --get CFLAGS)" CPPFLAGS="$(dpkg-buildflags --get CPPFLAGS)"
export LDFLAGS="$(dpkg-buildflags --get LDFLAGS) -L$SR/usr/lib/x86_64-linux-gnu -Wl,-rpath-link,$SR/usr/lib/x86_64-linux-gnu"
build() {   # DIR PATCH(0|1)
    rm -rf "$B/$1"; mkdir -p "$B/$1"; tar xjf "$B/src/xfwm4_$UP.orig.tar.bz2" -C "$B/$1"
    cd "$B/$1/xfwm4-$UP"
    tar xJf "$B/src/xfwm4_$VER.debian.tar.xz"
    if [ -f debian/patches/series ]; then for p in $(grep -v '^#' debian/patches/series); do patch -p1 < "debian/patches/$p"; done; fi
    if [ "$2" = 1 ]; then
        patch -p1 < "$HERE/0001-bottom-corner-radius.patch"
        patch -p1 < "$HERE/0002-fullscreen-clear-uncomposited.patch"
    fi
    ./configure --prefix=/usr --sysconfdir=/etc --localstatedir=/var --libdir=/usr/lib/x86_64-linux-gnu \
        --libexecdir=/usr/libexec --disable-silent-rules > "$B/$1.configure.log" 2>&1
    make -C common -j"$(nproc)" > "$B/$1.build.log" 2>&1
    make -C src -j"$(nproc)" >> "$B/$1.build.log" 2>&1
}
build tree-stock 0; cp "$B/tree-stock/xfwm4-$UP/src/xfwm4" "$B/out/xfwm4-stock"
build tree-nfua 1;  cp "$B/tree-nfua/xfwm4-$UP/src/xfwm4" "$B/out/xfwm4-nfua"
echo "$VER" > "$B/out/BUILT_FOR"
if ldd "$B/out/xfwm4-nfua" | grep -q "not found"; then echo "missing libraries:" >&2; ldd "$B/out/xfwm4-nfua" | grep "not found" >&2; exit 1; fi
# read from the file: xfwm4 --version needs an X display (see install.sh)
grep -qaF "NFUA bottom corner radius" "$B/out/xfwm4-nfua" || { echo "patched binary lacks the version line (bottom corner radius)" >&2; exit 1; }
grep -qaF "NFUA uncomposited fullscreen clear" "$B/out/xfwm4-nfua" || { echo "patched binary lacks the version line (uncomposited fullscreen clear)" >&2; exit 1; }
echo "built for xfwm4 $VER: $B/out/xfwm4-nfua (stock comparison: $B/out/xfwm4-stock)"
