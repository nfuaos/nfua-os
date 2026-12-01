"""Read-only NVIDIA PCI GPU driver check and Device Manager launcher for Welcome.

Inspects `/sys/bus/pci/devices` (or `$NFUA_WELCOME_SYSROOT` / `$NFUA_SYSROOT` in tests) for
NVIDIA display controllers (`0x10de`, VGA `0x0300*` or 3D controller `0x0302*`). When any NVIDIA
display controller is not bound to the `nvidia` kernel driver (`nouveau`, `efifb`, unbound, etc.),
Welcome shows a warning banner explaining UEFI Secure Boot MOK enrollment and GTX 10-series
(Pascal) / older GPU closed-module requirements, with buttons to open Device Manager
(`nfua-devmgr --view drivers`) or view driver setup guidance. Never runs `sudo` or installs
packages itself.
"""
import glob
import os
import subprocess

from nfua_common import paths

from . import safety

DEVMGR_APP = "nfua-devmgr"
NVIDIA_VENDOR = "0x10de"
GPU_CLASS_PREFIXES = ("0x0300", "0x0302")


def sysroot():
    """System root to inspect for sysfs PCI devices (`/` outside tests)."""
    for var in ("NFUA_WELCOME_SYSROOT", "NFUA_SYSROOT"):
        val = (paths.test_env(var) or "").strip()
        if val:
            return val.rstrip("/") or "/"
    return "/"


def _read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def _read_driver(dev_dir):
    drv_link = os.path.join(dev_dir, "driver")
    if os.path.islink(drv_link):
        try:
            target = os.readlink(drv_link).rstrip("/")
            return os.path.basename(target)
        except OSError:
            return ""
    if os.path.exists(drv_link):
        return os.path.basename(os.path.realpath(drv_link).rstrip("/"))
    return ""


def pci_gpus(root=None):
    """Return [{"slot", "vendor", "device", "class", "driver"}] for VGA/3D PCI devices."""
    base = sysroot() if root is None else (root.rstrip("/") or "/")
    pci_dir = os.path.join(base, "sys/bus/pci/devices") if base == "/" else os.path.join(base, "sys", "bus", "pci", "devices")
    if not os.path.isdir(pci_dir):
        return []
    out = []
    try:
        slots = sorted(os.listdir(pci_dir))
    except OSError:
        return []
    for slot in slots:
        dev_dir = os.path.join(pci_dir, slot)
        vendor = _read_text(os.path.join(dev_dir, "vendor")).lower()
        cls = _read_text(os.path.join(dev_dir, "class")).lower()
        if not vendor or not cls or not cls.startswith(GPU_CLASS_PREFIXES):
            continue
        device = _read_text(os.path.join(dev_dir, "device")).lower()
        driver = _read_driver(dev_dir)
        out.append({"slot": slot, "vendor": vendor, "device": device, "class": cls, "driver": driver})
    return out


def secure_boot_enabled(root=None):
    """Best-effort read of UEFI SecureBoot variable: True, False, or None if unreadable."""
    base = sysroot() if root is None else (root.rstrip("/") or "/")
    efivars = os.path.join(base, "sys/firmware/efi/efivars") if base == "/" else os.path.join(base, "sys", "firmware", "efi", "efivars")
    for p in sorted(glob.glob(os.path.join(efivars, "SecureBoot-*"))):
        try:
            with open(p, "rb") as f:
                data = f.read(8)
            if len(data) >= 5:
                return bool(data[4] & 1)
        except OSError:
            continue
    return None


def devmgr_command():
    """Path of Device Manager (`nfua-devmgr`), or None when not installed."""
    from nfua_common import apps
    return apps.command(DEVMGR_APP)


def nvidia_driver_status(root=None):
    """Return NVIDIA GPU driver status dict:
    {"gpus", "nvidia_gpus", "inactive_gpus", "warning", "drivers", "secure_boot", "devmgr_app"}.
    """
    gpus = pci_gpus(root=root)
    nv = [g for g in gpus if g.get("vendor") == NVIDIA_VENDOR]
    inactive = [g for g in nv if g.get("driver") != "nvidia"]
    drivers = []
    for g in inactive:
        drv = g.get("driver") or "unbound"
        if drv not in drivers:
            drivers.append(drv)
    return {
        "gpus": gpus,
        "nvidia_gpus": nv,
        "inactive_gpus": inactive,
        "warning": bool(inactive),
        "drivers": drivers,
        "secure_boot": secure_boot_enabled(root=root),
        "devmgr_app": bool(devmgr_command()),
    }


def _describe_drivers(drivers):
    if not drivers:
        return "no active NVIDIA driver"
    names = ["no active driver (unbound)" if d == "unbound" else d for d in drivers]
    return ", ".join(names)


def banner_message(status):
    """Concise warning message for the Welcome banner when NVIDIA driver != nvidia."""
    st = status or {}
    drv_text = _describe_drivers(st.get("drivers") or [])
    sb = st.get("secure_boot")
    sb_note = " (UEFI Secure Boot is enabled)" if sb is True else ""
    return (
        "An NVIDIA GPU was detected using %s instead of the proprietary NVIDIA driver%s. "
        "This usually happens if UEFI Secure Boot blocked the kernel module (MOK enrollment needed) "
        "or if you have a GTX 10-series (Pascal) or older GPU that requires the closed-module / "
        "legacy driver branch." % (drv_text, sb_note)
    )


def guide_text(status):
    """Detailed read-only guidance shown in the Driver setup guide dialog."""
    st = status or {}
    inactive = st.get("inactive_gpus") or []
    lines = ["NVIDIA GPU driver guidance", ""]
    if inactive:
        lines.append("Detected NVIDIA device(s) not using the nvidia driver:")
        for g in inactive:
            drv = g.get("driver") or "unbound (no driver)"
            dev_id = g.get("device") or "?"
            lines.append("  - %s (device %s): currently using %s" % (g.get("slot") or "?", dev_id, drv))
        lines.append("")
    if st.get("secure_boot") is True:
        lines.append("UEFI Secure Boot status: Enabled")
        lines.append("")

    lines += [
        "1. Turing or newer GPUs (GTX 16-series, RTX 20-series or newer) with Secure Boot:",
        "   - If the NVIDIA kernel module was blocked by UEFI Secure Boot, enroll the Machine Owner",
        "     Key (MOK) on reboot when prompted by the firmware MOK manager, or inspect the driver",
        "     status in Device Manager -> Drivers.",
        "   - Alternatively, you can disable Secure Boot in your UEFI firmware settings.",
        "",
        "2. GTX 10-series (Pascal) or older GPUs (Maxwell / Kepler):",
        "   - The preinstalled open kernel module package (nvidia-driver-595-open) only supports",
        "     Turing (GTX 16-series / RTX 20-series) and newer GPUs.",
        "   - Open Device Manager -> Drivers (nfua-devmgr --view drivers) or App Installer to switch",
        "     to a compatible closed-module / legacy driver branch (such as nvidia-driver-535 or",
        "     the recommended proprietary driver), then reboot.",
        "",
        "3. Next step:",
        "   - Click 'Open Device Manager...' to inspect available driver branches safely.",
        "   - Driver installation always asks for your explicit confirmation and password.",
    ]
    return "\n".join(lines)


def open_devmgr():
    """Open Device Manager on the Drivers view (gated). {"ok", "argv", "error"?}."""
    safety.require()
    cmd = devmgr_command()
    if not cmd:
        return {"ok": False, "argv": None, "error": "Device Manager is not installed."}
    safety.check_program(cmd)
    argv = [cmd, "--view", "drivers"]
    try:
        from nfua_common import scale
        env = scale.child_env(drop_prefixes=("NFUA_WELCOME_",)) if not safety.in_harness() else dict(os.environ)
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env=env, start_new_session=True, cwd=os.path.expanduser("~"))
    except OSError as e:
        return {"ok": False, "argv": argv, "error": str(e)}
    return {"ok": True, "argv": argv}
