"""Tab 4: Storage, Memory & Packages + 3-tier RAM Diagnostics (MCE/EDAC/Dual-channel/XMP, Live mmap Test, Boot memtest86+)."""
import ctypes
import mmap
import os
import re
import shlex
import shutil
import subprocess

from . import safety, sysroot

_GRUB_MEMTEST_RX = re.compile(r"""menuentry\s+['"]([^'"]*memtest86[^'"]*)['"]""", re.I)


def _disk_space(mount_point):
    p = sysroot.path(mount_point)
    if not os.path.exists(p):
        return None
    try:
        st = os.statvfs(p)
        total = st.f_blocks * st.f_frsize
        avail = st.f_bavail * st.f_frsize
        used = max(0, total - avail)
        pct = round((used / total) * 100.0, 1) if total else 0.0
        return {
            "mount": mount_point,
            "total_gb": round(total / (1024 ** 3), 2),
            "free_gb": round(avail / (1024 ** 3), 2),
            "free_mb": int(avail // (1024 * 1024)),
            "used_pct": pct,
        }
    except OSError:
        return None


def _read_ntfs_ro():
    raw = sysroot.read_text("/proc/mounts") or ""
    ro_mounts = []
    for line in raw.splitlines():
        cols = line.split()
        if len(cols) >= 4 and cols[2] in ("ntfs", "ntfs3", "fuseblk"):
            opts = cols[3].split(",")
            if "ro" in opts:
                ro_mounts.append({"device": cols[0], "mount": cols[1], "fs": cols[2]})
    return ro_mounts


def _nvme_sysfs():
    out = []
    for name in sysroot.listdir("/sys/class/nvme"):
        base = "/sys/class/nvme/" + name
        model = sysroot.read_text(base + "/model") or name
        fw = sysroot.read_text(base + "/firmware_rev") or ""
        state = sysroot.read_text(base + "/state") or "unknown"
        out.append({"name": name, "model": model, "firmware": fw, "state": state})
    return out


def _smart_summary(run_smart=False):
    """Read unprivileged SMART/health info via UDisks2 over D-Bus (never calls sudo -n)."""
    if not run_smart or sysroot.root():
        return []
    out = []
    if shutil.which("udisksctl"):
        try:
            r = subprocess.run(["udisksctl", "dump"], capture_output=True, text=True, timeout=2.5)
            if r.returncode == 0 and r.stdout:
                cur_model = ""
                cur_dev = ""
                cur_smart = None
                cur_temp_k = None
                for line in r.stdout.splitlines():
                    s = line.strip()
                    if s.startswith("/org/freedesktop/UDisks2/drives/"):
                        if cur_dev and cur_smart is not None:
                            out.append({"device": cur_dev, "healthy": cur_smart, "wear": "—"})
                        cur_model, cur_dev, cur_smart, cur_temp_k = "", "", None, None
                    elif s.startswith("Model:"):
                        cur_model = s.split(":", 1)[1].strip()
                    elif s.startswith("Id:"):
                        cur_dev = cur_model or s.split(":", 1)[1].strip()
                    elif s.startswith("SmartFailing:"):
                        cur_smart = s.split(":", 1)[1].strip().lower() == "false"
                    elif s.startswith("SmartEnabled:") and cur_smart is None:
                        if s.split(":", 1)[1].strip().lower() == "true":
                            cur_smart = True
                if cur_dev and cur_smart is not None:
                    out.append({"device": cur_dev, "healthy": cur_smart, "wear": "—"})
        except (OSError, subprocess.SubprocessError):
            pass
    if not out:
        for nv in _nvme_sysfs():
            out.append({
                "device": nv["model"] or nv["name"],
                "healthy": nv["state"] == "live",
                "wear": "Requires admin tool (unprivileged sysfs)",
            })
    return out


def scan_storage(run_smart=False):
    root_fs = _disk_space("/")
    efi_fs = _disk_space("/boot/efi")
    trim_status = "unknown"
    if not sysroot.root() and shutil.which("systemctl"):
        try:
            r = subprocess.run(["systemctl", "is-enabled", "fstrim.timer"],
                               capture_output=True, text=True, timeout=1.0)
            trim_status = r.stdout.strip() or "disabled"
        except (OSError, subprocess.SubprocessError):
            pass
    ntfs_ro = _read_ntfs_ro()
    nvme = _nvme_sysfs()
    smart = _smart_summary(run_smart=run_smart)

    issues = []
    if root_fs and (root_fs["used_pct"] >= 92.0 or root_fs["free_mb"] < 1024):
        issues.append("Root filesystem (/) is low on space (%.1f%% used, %d MB free)." % (
            root_fs["used_pct"], root_fs["free_mb"],
        ))
    if efi_fs and (efi_fs["used_pct"] >= 90.0 or efi_fs["free_mb"] < 25):
        issues.append("/boot/efi is critically low on space (%d MB free)." % efi_fs["free_mb"])
    if trim_status not in ("enabled", "static", "unknown"):
        issues.append("SSD TRIM timer (fstrim.timer) is %s." % trim_status)
    if ntfs_ro:
        issues.append(
            "Read-only NTFS drive(s) detected (%s): dual-boot OS Fast Startup / hibernation leaves "
            "NTFS partitions locked read-only. Shut down the other OS fully (disable Fast Startup) to write safely."
            % ", ".join(m["mount"] for m in ntfs_ro)
        )
    return {
        "root": root_fs,
        "efi": efi_fs,
        "trim_timer": trim_status,
        "ntfs_ro": ntfs_ro,
        "nvme": nvme,
        "smart": smart,
        "issues": issues,
        "ok": not issues,
    }


def scan_packages():
    """Read-only dpkg --audit and apt-get check."""
    if sysroot.root():
        return {"audit": [], "apt_ok": True, "issues": [], "ok": True}
    issues = []
    audit_lines = []
    if shutil.which("dpkg"):
        try:
            r = subprocess.run(["dpkg", "--audit"], capture_output=True, text=True, timeout=4.0)
            if r.stdout.strip():
                audit_lines = r.stdout.strip().splitlines()[:20]
                issues.append("dpkg --audit reported unconfigured/broken packages.")
        except (OSError, subprocess.SubprocessError):
            pass
    apt_ok = True
    if shutil.which("apt-get"):
        try:
            r = subprocess.run(["apt-get", "-s", "check"], capture_output=True, text=True, timeout=5.0)
            if r.returncode != 0:
                apt_ok = False
                issues.append("apt-get check reported broken dependencies.")
        except (OSError, subprocess.SubprocessError):
            pass
    return {"audit": audit_lines, "apt_ok": apt_ok, "issues": issues, "ok": not issues}


def repair_packages():
    """User-confirmed Polkit repair (`pkexec dpkg --configure -a` + `apt-get install -f`)."""
    why = safety.gate(root=True)
    if why:
        return {"ok": False, "refused": True, "message": why}
    if not shutil.which("pkexec"):
        return {"ok": False, "refused": False, "message": "pkexec not found."}
    cmd = ["pkexec", "/bin/sh", "-c", "dpkg --configure -a && apt-get install -f -y"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        return {"ok": False, "refused": False, "message": (r.stderr or r.stdout).strip() or "Repair failed."}
    return {"ok": True, "refused": False, "message": "Package configuration and dependencies repaired."}


def parse_dmi_memory(text):
    """Parse `dmidecode -t memory` output for channel balance and speed vs configured clock."""
    slots = []
    cur = {}
    for line in (text or "").splitlines():
        s = line.strip()
        if s == "Memory Device":
            if cur:
                slots.append(cur)
            cur = {}
        elif ":" in s and cur is not None:
            k, v = s.split(":", 1)
            cur[k.strip()] = v.strip()
    if cur:
        slots.append(cur)

    populated = []
    channels = set()
    below_rated = []
    for sl in slots:
        sz = sl.get("Size", "")
        if not sz or "No Module Installed" in sz:
            continue
        loc = sl.get("Bank Locator") or sl.get("Locator") or ""
        if loc:
            channels.add(loc.split()[0])
        spd_s = sl.get("Speed", "")
        cfg_s = sl.get("Configured Memory Speed", "")
        m_spd = re.search(r"(\d+)", spd_s)
        m_cfg = re.search(r"(\d+)", cfg_s)
        rated = int(m_spd.group(1)) if m_spd else None
        conf = int(m_cfg.group(1)) if m_cfg else None
        if rated and conf and conf < rated:
            below_rated.append((sl.get("Locator") or "DIMM", conf, rated))
        populated.append({"locator": sl.get("Locator", "DIMM"), "size": sz, "speed": rated, "configured": conf})

    channel_mode = "Single-channel" if len(populated) == 1 or (populated and len(channels) == 1 and len(populated) < 2) else (
        "Dual/Multi-channel" if len(populated) >= 2 else "Unknown"
    )
    return {
        "populated_slots": populated,
        "channel_mode": channel_mode,
        "below_rated": below_rated,
    }


def scan_ram_health():
    """Tier 1 instant read-only RAM check: EDAC/MCE kernel errors, OOM kills, Single-vs-Dual channel, XMP/EXPO."""
    edac_ce = 0
    edac_ue = 0
    for mc in sysroot.listdir("/sys/devices/system/edac/mc"):
        if not mc.startswith("mc"):
            continue
        ce = sysroot.read_text("/sys/devices/system/edac/mc/%s/ce_count" % mc)
        ue = sysroot.read_text("/sys/devices/system/edac/mc/%s/ue_count" % mc)
        if ce and ce.isdigit():
            edac_ce += int(ce)
        if ue and ue.isdigit():
            edac_ue += int(ue)

    oom_kills = 0
    vmstat = sysroot.read_text("/proc/vmstat") or ""
    for line in vmstat.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "oom_kill" and parts[1].isdigit():
            oom_kills = int(parts[1])

    mem_total_mb = None
    mem_avail_mb = None
    meminfo = sysroot.read_text("/proc/meminfo") or ""
    for line in meminfo.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].isdigit():
            if parts[0] == "MemTotal:":
                mem_total_mb = int(parts[1]) // 1024
            elif parts[0] == "MemAvailable:":
                mem_avail_mb = int(parts[1]) // 1024

    mce_errors = []
    mock_mce = sysroot.read_text("/var/log/mce_errors.log")
    if mock_mce:
        mce_errors = [ln.strip() for ln in mock_mce.splitlines() if ln.strip()][:10]

    # Never call sudo -n dmidecode: read unprivileged DMI text when exposed, else report restricted
    dmi_txt = sysroot.read_text("/sys/firmware/dmi/memory_text")
    dmi = parse_dmi_memory(dmi_txt) if dmi_txt else {
        "populated_slots": [],
        "channel_mode": "Unprivileged DMI restricted (requires root)",
        "below_rated": [],
    }

    issues = []
    if edac_ue > 0:
        issues.append("EDAC reported %d uncorrectable hardware memory error(s)!" % edac_ue)
    if edac_ce > 0:
        issues.append("EDAC reported %d correctable memory ECC error(s)." % edac_ce)
    if mce_errors:
        issues.append("Machine Check Exception (MCE) memory hardware errors logged.")
    if oom_kills > 0:
        issues.append("Kernel recorded %d out-of-memory (OOM) process kill(s) this boot." % oom_kills)
    if dmi.get("channel_mode") == "Single-channel":
        issues.append("RAM appears to be running in Single-channel mode (reduced memory bandwidth).")
    for loc, conf, rated in dmi.get("below_rated", []):
        issues.append("%s running at %d MT/s below rated %d MT/s (check XMP/EXPO in BIOS)." % (loc, conf, rated))

    return {
        "total_mb": mem_total_mb if mem_total_mb is not None else 0,
        "available_mb": mem_avail_mb,
        "edac_ce": edac_ce,
        "edac_ue": edac_ue,
        "oom_kills": oom_kills,
        "mce_errors": mce_errors,
        "dmi": dmi,
        "memtest_entry": find_memtest_grub_entry(),
        "issues": issues,
        "ok": edac_ue == 0 and not mce_errors,
    }


def run_quick_ram_test(target_mb=32, progress_cb=None, cancel_flag=None):
    """Tier 2 safe on-demand Quick Live RAM Test (mmap walking-bit/checkerboard over free-RAM chunk).

    Preserves generous OS headroom (leaves >= 1024 MB available and caps test chunk at 10% of free RAM).
    """
    info = scan_ram_health()
    avail_mb = info.get("available_mb")
    if avail_mb is None or avail_mb <= 0 or int(target_mb) <= 0:
        return {
            "ran": False,
            "ok": True,
            "tested_mb": 0,
            "errors": 0,
            "message": "Skipped: available RAM is unknown or 0 MB (%s)." % avail_mb,
        }
    headroom_mb = 1024
    usable_mb = max(0, avail_mb - headroom_mb)
    safe_mb = min(int(target_mb), max(4, usable_mb // 10))
    if usable_mb < 64 or safe_mb <= 0:
        return {
            "ran": False,
            "ok": True,
            "tested_mb": 0,
            "errors": 0,
            "message": "Skipped: available RAM (%d MB) is below safe headroom." % avail_mb,
        }

    size_bytes = safe_mb * 1024 * 1024
    word_count = size_bytes // 8
    patterns = (0xAAAAAAAAAAAAAAAA, 0x5555555555555555, 0xFFFFFFFFFFFFFFFF, 0x0000000000000000, 0x0123456789ABCDEF)
    errors = 0
    cancelled = False

    mm = mmap.mmap(-1, size_bytes)
    try:
        arr = (ctypes.c_uint64 * word_count).from_buffer(mm)
        total_steps = len(patterns)
        stride = 64  # every 512 bytes exercises all 4K pages multiple times
        for step, pat in enumerate(patterns):
            if cancel_flag and cancel_flag():
                cancelled = True
                break
            for i in range(0, word_count, stride):
                arr[i] = pat
            for i in range(0, word_count, stride):
                if arr[i] != pat:
                    errors += 1
            if progress_cb:
                progress_cb(step + 1, total_steps)
    finally:
        try:
            del arr
        except UnboundLocalError:
            pass
        mm.close()

    if cancelled:
        return {"ran": True, "ok": errors == 0, "cancelled": True, "tested_mb": safe_mb,
                "errors": errors, "message": "Quick RAM test cancelled."}
    return {
        "ran": True,
        "ok": errors == 0,
        "cancelled": False,
        "tested_mb": safe_mb,
        "errors": errors,
        "message": ("Passed (%d MB tested, 0 bit errors)." % safe_mb) if errors == 0
        else ("FAILED: %d bit mismatch(es) in %d MB live test!" % (errors, safe_mb)),
    }


def find_memtest_grub_entry():
    """Find open-source memtest86+ GRUB entry in /boot/grub/grub.cfg (honors $NFUA_SYSROOT)."""
    cfg = sysroot.read_text("/boot/grub/grub.cfg") or ""
    m = _GRUB_MEMTEST_RX.search(cfg)
    return m.group(1) if m else None


def trigger_boot_memtest(reboot_now=False):
    """Tier 3: 1-click Restart & Run Full Boot Memory Test (`pkexec grub-reboot <entry>`).

    STRICTLY refused in agent sessions (M-110, including cleared-env /proc ancestors) and test harnesses.
    """
    why = safety.gate(root=True)
    if why:
        return {"ok": False, "refused": True, "message": why}
    entry = find_memtest_grub_entry()
    if not entry:
        return {"ok": False, "refused": False,
                "message": "No memtest86+ boot entry found in /boot/grub/grub.cfg (install package memtest86+)."}
    if not shutil.which("pkexec") or not shutil.which("grub-reboot"):
        return {"ok": False, "refused": False, "message": "pkexec or grub-reboot not available."}
    cmd = "grub-reboot " + shlex.quote(entry)
    if reboot_now:
        cmd += " && systemctl reboot"
    r = subprocess.run(["pkexec", "/bin/sh", "-c", cmd], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        return {"ok": False, "refused": False, "message": (r.stderr or r.stdout).strip() or "grub-reboot failed."}
    return {"ok": True, "refused": False,
            "message": "Next boot set once to '%s' (automatically returns to NFUA OS afterwards)." % entry}


def scan(run_smart=False):
    return {
        "storage": scan_storage(run_smart=run_smart),
        "ram": scan_ram_health(),
        "packages": scan_packages(),
    }
