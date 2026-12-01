"""Read-only hardware inventory for NFUA Performance Index (sanitized via privacy.py)."""
import os
import re
import shutil
import subprocess

from nfua_common import gpu as nfua_gpu
from nfua_common import hw, paths

from . import privacy

_VM_SIGNATURES = (
    ("qemu", "qemu"),
    ("kvm", "kvm"),
    ("bochs", "bochs"),
    ("vmware", "vmware"),
    ("virtualbox", "oracle"),
    ("vbox", "oracle"),
    ("innotek", "oracle"),
    ("xen", "xen"),
    ("hyper-v", "hyperv"),
    ("virtual machine", "vm"),
    ("bhyve", "bhyve"),
    ("parallels", "parallels"),
    ("virtio", "kvm"),
)

_LAPTOP_CHASSIS = frozenset({8, 9, 10, 11, 14, 30, 31, 32})
_SERVER_CHASSIS = frozenset({17, 23, 25, 28, 29})
_DESKTOP_CHASSIS = frozenset({3, 4, 5, 6, 7, 13, 15, 16, 24, 35, 36})


def _cpu_model():
    raw = hw.read("/proc/cpuinfo", "") or ""
    model = ""
    for line in raw.splitlines():
        k, sep, v = line.partition(":")
        if sep and k.strip() in ("model name", "Hardware", "Processor"):
            model = v.strip()
            break
    if not model:
        model = "x86_64 Processor"
    model = re.sub(r"\((?:R|TM)\)", "", model, flags=re.I)
    model = re.sub(r"\s+(?:CPU|Processor)\s*@.*$", "", model, flags=re.I)
    model = re.sub(r"\b\d+-Core\b", "", model, flags=re.I)
    model = re.sub(r"\s{2,}", " ", model).strip()
    cpu_info = hw.cpu()
    cores = len(cpu_info.get("cores") or []) or os.cpu_count() or 1
    threads = len(cpu_info.get("cpus") or []) or os.cpu_count() or 1
    if cores == threads:
        return "%s (%dC)" % (model, cores)
    return "%s (%dC/%dT)" % (model, cores, threads)


def _gpu_model(gl_renderer=None):
    if gl_renderer:
        r = str(gl_renderer).strip()
        low = r.lower()
        if any(s in low for s in ("llvmpipe", "softpipe", "swrast", "swiftshader", "lavapipe")):
            cards = nfua_gpu.real_gpus(nfua_gpu.cards())
            disp = nfua_gpu.display_card(cards) if cards else None
            if disp and disp.get("name"):
                return "%s (SW GL)" % disp["name"]
            return "Software Rasterizer (%s)" % r.split("(")[0].strip()
        if low not in ("opengl", "unknown opengl", "offscreen (no gl)", "offscreen"):
            # Attribute the active OpenGL GPU directly (critical on Optimus/hybrid laptops).
            r = re.sub(r"/PCIe/SSE2$", "", r).strip()
            r = re.sub(r"\s*\([^)]*(?:LLVM|DRM|radeonsi|nouveau|virgl)[^)]*\)$", "", r, flags=re.I).strip()
            if r:
                return r
    cards = nfua_gpu.real_gpus(nfua_gpu.cards())
    if cards:
        best = next((c for c in cards if c.get("boot_vga")), cards[0])
        if best.get("name"):
            return best["name"]
    pcis = nfua_gpu.gpus_pci() if hasattr(nfua_gpu, "gpus_pci") else hw.gpus_pci()
    if pcis:
        return pcis[0].get("name") or "Graphics Adapter"
    return "Graphics Adapter"


def _ram_gb():
    raw = hw.read("/proc/meminfo", "") or ""
    for line in raw.splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                kb = int(parts[1])
                gb = kb / (1024.0 * 1024.0)
                if gb >= 8:
                    return int(round(gb))
                return round(gb, 1)
    return 0


def _ram_total():
    gb = _ram_gb()
    if not gb:
        return "Unknown RAM"
    if isinstance(gb, int):
        return "%d GB RAM" % gb
    return "%.1f GB RAM" % gb


def detect_virtualization():
    """Detect whether running inside a VM using DMI sysfs, /proc/cpuinfo, and systemd-detect-virt."""
    dmi_fields = []
    for key in ("sys_vendor", "product_name", "board_vendor", "bios_vendor", "chassis_vendor"):
        val = (hw.read("/sys/class/dmi/id/" + key, "") or "").strip()
        if val:
            dmi_fields.append(val.lower())
    joined = " ".join(dmi_fields)
    for token, virt_name in _VM_SIGNATURES:
        if token in joined:
            return {"is_vm": True, "virt": virt_name}

    if not paths.test_env("NFUA_SYSROOT"):
        sdv = shutil.which("systemd-detect-virt")
        if sdv:
            try:
                r = subprocess.run([sdv, "--vm"], capture_output=True, text=True,
                                   timeout=1.5, stdin=subprocess.DEVNULL)
                ans = (r.stdout or "").strip().lower()
                if r.returncode == 0 and ans and ans != "none":
                    return {"is_vm": True, "virt": ans}
            except (OSError, subprocess.SubprocessError):
                pass

    cpuinfo = (hw.read("/proc/cpuinfo", "") or "").lower()
    for line in cpuinfo.splitlines():
        if line.startswith("flags") and re.search(r"\bhypervisor\b", line):
            return {"is_vm": True, "virt": "hypervisor"}

    return {"is_vm": False, "virt": "none"}


def detect_form_factor(virt_info=None):
    """Detect system form factor: 'VM', 'Laptop', 'Server', or 'Desktop'."""
    v = virt_info if virt_info is not None else detect_virtualization()
    if v.get("is_vm"):
        return "VM"
    raw_chassis = (hw.read("/sys/class/dmi/id/chassis_type", "") or "").strip()
    if raw_chassis.isdigit():
        ct = int(raw_chassis)
        if ct in _LAPTOP_CHASSIS:
            return "Laptop"
        if ct in _SERVER_CHASSIS:
            return "Server"
        if ct in _DESKTOP_CHASSIS:
            return "Desktop"
    try:
        ps_dir = hw.path("/sys/class/power_supply")
        if os.path.isdir(ps_dir) and any(n.startswith("BAT") for n in os.listdir(ps_dir)):
            return "Laptop"
    except OSError:
        pass
    return "Desktop"


def _block_device_for_path(target_path):
    try:
        st_dev = os.stat(target_path).st_dev
        major, minor = os.major(st_dev), os.minor(st_dev)
        dev_path = hw.path("/sys/dev/block/%d:%d" % (major, minor))
        if os.path.exists(dev_path):
            real = os.path.realpath(dev_path)
            # Walk stacked virtual/DM/LUKS/RAID slaves down to the underlying physical device.
            for _ in range(8):
                parent_slaves = os.path.join(real, "slaves")
                if not os.path.isdir(parent_slaves):
                    break
                slaves = sorted(os.listdir(parent_slaves))
                if not slaves:
                    break
                nxt = os.path.realpath(hw.path("/sys/class/block/%s" % slaves[0]))
                if nxt == real or not os.path.exists(nxt):
                    break
                real = nxt
            name = os.path.basename(real)
            part_flag = os.path.join(real, "partition")
            if os.path.isfile(part_flag):
                base = os.path.basename(os.path.dirname(real))
            elif name.startswith(("nvme", "mmcblk")):
                base = re.sub(r"p\d+$", "", name)
            else:
                base = re.sub(r"\d+$", "", name)
            model = hw.read("/sys/block/%s/device/model" % base) or hw.read("/sys/block/%s/device/name" % base)
            rot = hw.read("/sys/block/%s/queue/rotational" % base)
            kind = "NVMe SSD" if base.startswith("nvme") else ("HDD" if rot == "1" else "SSD")
            if model:
                clean_m = re.sub(r"\s{2,}", " ", model).strip()
                return "%s (%s)" % (clean_m, kind)
            return kind
    except OSError:
        pass
    return "System Storage"


def _display_summary():
    try:
        displays = hw.displays()
    except Exception:
        displays = []
    active = [d for d in displays if d.get("mode") or (d.get("w") and d.get("h"))]
    if active:
        prim = next((d for d in active if d.get("primary")), active[0])
        w = prim.get("w") or prim.get("width")
        h = prim.get("h") or prim.get("height")
        hz = prim.get("refresh") or prim.get("hz")
        if w and h:
            if hz:
                return "%dx%d @ %.0f Hz" % (int(w), int(h), float(hz))
            return "%dx%d" % (int(w), int(h))
    return "Offscreen / Headless"


def _os_label():
    raw = hw.read("/etc/os-release", "") or ""
    for line in raw.splitlines():
        if line.startswith("PRETTY_NAME="):
            val = line.split("=", 1)[1].strip().strip('"')
            if val:
                return val
    return "NFUA OS"


def _drive_label(mount_name, target_path, fstype=None):
    """Build a concise drive selector label showing mount name + real drive model."""
    dev = _block_device_for_path(target_path)
    model = re.sub(r"\s*\((?:NVMe SSD|SSD|HDD)\)$", "", dev).strip()
    suffix = " (%s)" % fstype if fstype else ""
    if model and model != "System Storage":
        return "%s · %s%s" % (mount_name, model, suffix)
    return "%s%s" % (mount_name, suffix)


def storage_mounts():
    """Return safe, selectable writable benchmark target directories [(label, path)]."""
    from nfua_common import paths
    targets = []
    cache_dir = paths.cache_dir("bench", create=True)
    targets.append((_drive_label("System (/)", cache_dir), cache_dir))
    if not paths.in_test():
        seen = {os.path.realpath(cache_dir)}
        try:
            with open("/proc/self/mounts", encoding="utf-8", errors="replace") as f:
                for line in f:
                    parts = line.split()
                    if len(parts) < 3:
                        continue
                    dev, mp, fstype = parts[0], parts[1], parts[2]
                    if not dev.startswith("/dev/"):
                        continue
                    if fstype in ("squashfs", "iso9660", "vfat"):
                        continue
                    if mp in ("/", "/boot", "/boot/efi"):
                        continue
                    if os.access(mp, os.W_OK | os.X_OK):
                        rp = os.path.realpath(mp)
                        if rp not in seen:
                            seen.add(rp)
                            targets.append((_drive_label(os.path.basename(mp) or mp, mp, fstype), mp))
        except OSError:
            pass
    return targets


def collect(mount_path=None, gl_renderer=None):
    """Collect sanitized hardware specs (zero personal details, zero serial numbers)."""
    from nfua_common import paths
    storage_target = mount_path or paths.cache_dir("bench", create=False)
    if not os.path.exists(storage_target):
        storage_target = "/"
    raw = {
        "cpu": _cpu_model(),
        "gpu": _gpu_model(gl_renderer=gl_renderer),
        "ram": _ram_total(),
        "storage": _block_device_for_path(storage_target),
        "display": _display_summary(),
        "os": _os_label(),
    }
    clean = privacy.sanitize_specs(raw)
    clean["ram_gb"] = _ram_gb()
    virt_info = detect_virtualization()
    clean["is_vm"] = bool(virt_info.get("is_vm"))
    clean["virt"] = privacy.sanitize_text(virt_info.get("virt") or "none") or "none"
    clean["form_factor"] = detect_form_factor(virt_info)
    return clean
