#!/bin/sh
# The NVIDIA ISO only (README 7): the exact packages the installer purges on a computer whose live
# session does not drive an NVIDIA graphics device (install-step gpudriver): every installed
# NVIDIA driver package plus what only they needed, after the live-only packages are gone (both
# purges simulated together, the live-only part taken off). Fails if the list would touch a
# package of the system lists. Also gives each NVIDIA unit of the live image the GPU condition
# (a live-only drop-in, removed at install like the other live files; nfua-hwsetup writes the
# installed system's own). An image without NVIDIA driver packages gets neither.
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
lists="$NFUA_ISO_CONFIG/packages"
share="$root/usr/share/nfua-live"
out="$share/remove-nvidia.list"
# NVIDIA driver package patterns (nvidia-* incl. nvidia-firmware-* leaves; linux-firmware-nvidia-graphics
# is required by linux-firmware and loaded by nouveau, so it stays as a system firmware dependency).
rx='^(nvidia-|libnvidia-|linux-modules-nvidia-|linux-objects-nvidia-|linux-signatures-nvidia-|xserver-xorg-video-nvidia|nfua-os-nvidia$)'
nv="$(awk 'BEGIN { RS = ""; FS = "\n" }
    { p = ""; s = ""
      for (i = 1; i <= NF; i++) { if ($i ~ /^Package: /) p = substr($i, 10); else if ($i ~ /^Status: /) s = $i }
      if (p != "" && s ~ / installed$/) print p }' "$root/var/lib/dpkg/status" | grep -E "$rx" | sort -u | xargs)"
rm -f "$out"
if [ -z "$nv" ]; then
    echo "77-nvidia-lists: no NVIDIA driver in this image: no removal list, no unit conditions"
    exit 0
fi
live="$(sed -e 's/#.*//' "$lists/live-only.list" | xargs)"
# shellcheck disable=SC2086
chroot "$root" apt-get -s -o Debug::NoLocking=1 --autoremove purge $live $nv \
    | sed -nE 's/^Purg ([^ ]+).*/\1/p' | sed 's/:amd64$//' | sort -u \
    | grep -vxF -f "$share/remove-packages.list" > "$out" || true
for p in $nv; do grep -qx "$p" "$out" || { echo "77-nvidia-lists: $p missing from the NVIDIA removal list" >&2; exit 1; }; done
for f in "$lists"/*.list; do
    case "$(basename "$f")" in live-only.list|never.list|m1-placeholder.list|nvidia.list) continue ;; esac
    for p in $(sed -e 's/#.*//' "$f"); do
        if grep -qx "$p" "$out"; then echo "77-nvidia-lists: would remove system package $p" >&2; exit 1; fi
    done
done
echo "77-nvidia-lists: $(wc -l < "$out") packages leave on computers without an NVIDIA driver in use"
# the live session: NVIDIA units start only where the driver drives a card
n=0
for u in "$root"/usr/lib/systemd/system/nvidia*.service; do
    [ -f "$u" ] || continue
    unit="${u##*/}"
    d="/etc/systemd/system/$unit.d"
    mkdir -p "$root$d"
    cat > "$root$d/59-nfua-live-needs-driver.conf" <<END
# NFUA OS live session (the installer removes this file): $unit starts only where NVIDIA's
# driver drives a graphics card. The installed system gets nfua-hwsetup's own drop-in.
[Unit]
ConditionPathExists=/proc/driver/nvidia/gpus
END
    echo "$d/59-nfua-live-needs-driver.conf" >> "$share/remove-files.list"
    n=$((n + 1))
done
echo "77-nvidia-lists: $n NVIDIA unit(s) of the live session wait for the driver"
