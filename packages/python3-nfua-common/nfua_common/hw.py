"""What this computer has (0.2.8): one place every app asks instead of guessing.

    from nfua_common import hw
    t = hw.tool("ddcutil")       # Tool(name, state "available" | "missing" | "unsupported", path, package, sentence)
    if not t.ok: label.setText(t.sentence)        # a friendly line, never a traceback
    hw.machine()                 # {"kind": "bare" | "vm" | "container", "virt": "kvm" | ..., "laptop", "battery", "lid", ...}
    hw.cpu()                     # online CPUs, cores, SMT sibling groups, L3 groups, P / E cores
    hw.cpu_split(2)              # CPU lists for "game" / "rest" style splits, along L3 groups, siblings together
    hw.displays()                # every monitor: mode, refresh, position, primary (RandR via xrandr)
    hw.backlights(), hw.batteries(), hw.sensors(), hw.gpus_pci()
    hw.bluetooth_adapters()      # {"working", "no_driver", "not_started"} (0.2.37)
    hw.summary()                 # all of it; `python3 -m nfua_common.hw [--json]`

Nothing here raises for missing hardware or tools: an empty list, False or a "missing" /
"unsupported" Tool. Nothing needs root, nothing is changed.

Tests: `$NFUA_SYSROOT` (a folder) is put in front of every /sys, /proc, /run and /dev read
(`hw.path("/sys/class/backlight")`), and `systemd-detect-virt` is not run then (the machine
kind comes from the files: DMI vendor / product, the cpuinfo hypervisor flag, container
marks). Tools are looked up on `$PATH`, so a stand-in tool folder (or a PATH without them)
pretends the rest. `$NFUA_HW_XRANDR` names a file whose text stands in for `xrandr --query`.
"""
import glob
import os
import re
import shutil
import subprocess
from collections import namedtuple

ENV_ROOT = "NFUA_SYSROOT"
ENV_XRANDR = "NFUA_HW_XRANDR"


# ------------------------------------------------------------------------------ reading
def root():
    """The fake system root of a test ("" = the real one)."""
    r = os.environ.get(ENV_ROOT, "")
    return r.rstrip("/") if r and r != "/" else ""


_sys_root = root                     # for functions whose `root` argument hides root()


def path(p):
    """P (an absolute /sys, /proc, /run, /dev or / path) under $NFUA_SYSROOT when it is set."""
    return root() + p if root() else p


def read(p, default=None):
    """The stripped text of a system file, or DEFAULT."""
    try:
        with open(path(p), encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return default


def entries(p):
    """Sorted names in a system folder ([] when it is not there)."""
    try:
        return sorted(os.listdir(path(p)))
    except OSError:
        return []


def cpu_list(text):
    """"0-3,8,10-11" -> [0, 1, 2, 3, 8, 10, 11] (the kernel's list form); [] for nothing."""
    out = []
    for part in (text or "").replace("\n", ",").split(","):
        part = part.strip()
        if not part:
            continue
        a, _, b = part.partition("-")
        try:
            lo, hi = int(a), int(b) if b else int(a)
        except ValueError:
            continue
        out.extend(range(lo, hi + 1))
    return sorted(set(out))


def cpu_text(cpus):
    """[0, 1, 2, 3, 8] -> "0-3,8" (for taskset / cgroups)."""
    cpus, out, i = sorted(set(cpus)), [], 0
    while i < len(cpus):
        j = i
        while j + 1 < len(cpus) and cpus[j + 1] == cpus[j] + 1:
            j += 1
        out.append(str(cpus[i]) if i == j else "%d-%d" % (cpus[i], cpus[j]))
        i = j + 1
    return ",".join(out)


# ------------------------------------------------------------------------------ machine kind
_VM_VENDORS = (("qemu", "qemu"), ("kvm", "kvm"), ("vmware", "vmware"), ("virtualbox", "oracle"), ("innotek", "oracle"),
               ("xen", "xen"), ("bochs", "bochs"), ("parallels", "parallels"), ("bhyve", "bhyve"))
LAPTOP_CHASSIS = {8, 9, 10, 11, 14, 30, 31, 32}         # DMI: portable, laptop, notebook, hand held, sub notebook, tablet, convertible, detachable


def _virt_from_files():
    if os.path.exists(path("/run/.containerenv")) or os.path.exists(path("/.dockerenv")):
        return "container", "docker" if os.path.exists(path("/.dockerenv")) else "podman"
    env1 = read("/proc/1/environ", "") or ""
    m = re.search(r"(?:^|\x00)container=([^\x00]+)", env1)
    if m:
        return "container", m.group(1)
    dmi = " ".join((read("/sys/class/dmi/id/sys_vendor", "") or "", read("/sys/class/dmi/id/product_name", "") or "",
                    read("/sys/class/dmi/id/board_vendor", "") or "")).lower()
    for word, name in _VM_VENDORS:
        if word in dmi:
            return "vm", name
    if "virtual machine" in dmi:                         # Hyper-V names its product so
        return "vm", "hyperv"
    cpuinfo = read("/proc/cpuinfo", "") or ""
    if re.search(r"^flags\s*:.*\bhypervisor\b", cpuinfo, re.M):
        return "vm", "vm-other"
    return "bare", "none"


def virt():
    """("bare" | "vm" | "container", name): systemd-detect-virt, else the files (always the
    files under $NFUA_SYSROOT)."""
    if not root():
        exe = shutil.which("systemd-detect-virt")
        if exe:
            try:
                r = subprocess.run([exe], capture_output=True, text=True, timeout=3)
                name = r.stdout.strip() or "none"
                if name == "none":
                    return "bare", "none"
                c = subprocess.run([exe, "--container"], capture_output=True, text=True, timeout=3)
                return ("container" if c.returncode == 0 else "vm"), name
            except (OSError, subprocess.SubprocessError):
                pass
    return _virt_from_files()


def batteries():
    """[{"name", "capacity" (percent or None), "status", "model"}] of the system's batteries
    (a mouse's or headset's battery, scope Device, is left out)."""
    out = []
    for n in entries("/sys/class/power_supply"):
        base = "/sys/class/power_supply/" + n
        if (read(base + "/type") or "").lower() != "battery" or (read(base + "/scope") or "").lower() == "device":
            continue
        cap = read(base + "/capacity")
        out.append({"name": n, "capacity": int(cap) if cap and cap.isdigit() else None,
                    "status": read(base + "/status") or "Unknown", "model": read(base + "/model_name") or ""})
    return out


def on_ac():
    """True / False when a mains supply reports online, None when there is none (a desktop)."""
    seen = None
    for n in entries("/sys/class/power_supply"):
        base = "/sys/class/power_supply/" + n
        if (read(base + "/type") or "").lower() == "mains":
            seen = bool(seen) or read(base + "/online") == "1"
    return seen


def lid():
    """True when the machine has a lid switch (ACPI button)."""
    return bool(entries("/proc/acpi/button/lid")) or any(
        (read("/sys/class/input/%s/name" % n) or "").lower() == "lid switch" for n in entries("/sys/class/input"))


def machine():
    """{"kind": "bare" | "vm" | "container", "virt": name, "laptop": bool, "battery": bool,
    "lid": bool, "chassis": DMI number or None, "vendor", "product"}. Laptop = a battery, a lid
    or a portable chassis type."""
    kind, name = virt()
    ch = read("/sys/class/dmi/id/chassis_type")
    chassis = int(ch) if ch and ch.isdigit() else None
    bat, has_lid = bool(batteries()), lid()
    return {"kind": kind, "virt": name, "laptop": kind == "bare" and (bat or has_lid or chassis in LAPTOP_CHASSIS),
            "battery": bat, "lid": has_lid, "chassis": chassis,
            "vendor": read("/sys/class/dmi/id/sys_vendor", "") or "", "product": read("/sys/class/dmi/id/product_name", "") or ""}


# ------------------------------------------------------------------------------ CPU
def cpu():
    """{"online": [ids], "count", "cores": [[ids of one core]], "smt": bool, "packages": n,
    "l3": [[ids sharing one L3]] (one group per CCD on Ryzen), "p_cores" / "e_cores": [ids]
    (Intel hybrid; both [] elsewhere), "model": text}."""
    base = "/sys/devices/system/cpu"
    online = cpu_list(read(base + "/online"))
    if not online:
        online = sorted(int(n[3:]) for n in entries(base) if re.fullmatch(r"cpu\d+", n))
    if not online:
        online = list(range(os.cpu_count() or 1)) if not root() else [0]
    cores, l3, packages = {}, {}, set()
    for c in online:
        t = "%s/cpu%d/topology" % (base, c)
        sib = tuple(cpu_list(read(t + "/thread_siblings_list") or read(t + "/core_cpus_list") or str(c))) or (c,)
        cores.setdefault(sib, None)
        packages.add(read(t + "/physical_package_id", "0"))
        shared = None
        for idx in entries("%s/cpu%d/cache" % (base, c)):
            if read("%s/cpu%d/cache/%s/level" % (base, c, idx)) == "3":
                shared = tuple(cpu_list(read("%s/cpu%d/cache/%s/shared_cpu_list" % (base, c, idx))))
        if shared:
            l3.setdefault(shared, None)
    on = set(online)
    core_groups = sorted({tuple(x for x in s if x in on) for s in cores if any(x in on for x in s)}, key=lambda g: g[0])
    l3_groups = sorted({tuple(x for x in s if x in on) for s in l3 if any(x in on for x in s)}, key=lambda g: g[0])
    p = [x for x in cpu_list(read("/sys/devices/cpu_core/cpus")) if x in on]
    e = [x for x in cpu_list(read("/sys/devices/cpu_atom/cpus")) if x in on]
    model = ""
    for line in (read("/proc/cpuinfo", "") or "").splitlines():
        if line.startswith("model name"):
            model = line.partition(":")[2].strip()
            break
    return {"online": online, "count": len(online), "cores": [list(g) for g in core_groups],
            "smt": any(len(g) > 1 for g in core_groups), "packages": max(1, len(packages)),
            "l3": [list(g) for g in l3_groups] or [online], "p_cores": p if e else [], "e_cores": e if p else [],
            "model": model}


def cpu_split(parts=2, info=None):
    """The online CPUs in PARTS lists for a "game / rest" style split, never cutting a core
    (SMT siblings stay together): along the L3 groups (CCDs) when there are at least PARTS of
    them; on a hybrid Intel with PARTS 2 the P cores and the E cores (else P before E); else
    cores dealt in order. Fewer cores than
    PARTS: fewer lists. Use `cpu_text(list)` for taskset."""
    info = info or cpu()
    if parts < 1:
        raise ValueError("cpu_split: parts must be at least 1")
    groups = info["l3"]
    if len(groups) >= parts:
        out = [[] for _ in range(parts)]
        size = len(groups) / float(parts)
        for i, g in enumerate(groups):
            out[min(parts - 1, int(i / size))].extend(g)
        return [sorted(x) for x in out]
    cores = info["cores"]
    if parts == 2 and info["p_cores"] and info["e_cores"]:
        return [sorted(info["p_cores"]), sorted(info["e_cores"])]          # hybrid Intel: P cores / E cores
    if info["p_cores"] and info["e_cores"]:
        p = set(info["p_cores"])
        cores = [c for c in cores if c[0] in p] + [c for c in cores if c[0] not in p]
    n = min(parts, len(cores))
    out = [[] for _ in range(n)]
    per = len(cores) / float(n) if n else 0
    for i, c in enumerate(cores):
        out[min(n - 1, int(i / per))].extend(c)
    return [sorted(x) for x in out]


# ------------------------------------------------------------------------------ sensors, backlight, GPUs
def sensors():
    """[{"name", "temps": n}] of the hwmon chips (an empty list in most VMs)."""
    out = []
    for n in entries("/sys/class/hwmon"):
        base = "/sys/class/hwmon/" + n
        files = entries(base)
        out.append({"name": read(base + "/name") or n, "temps": sum(1 for f in files if re.fullmatch(r"temp\d+_input", f))})
    return out


def backlights():
    """[{"name", "type", "max", "now"}] of /sys/class/backlight (laptop panels); [] on a desktop
    or VM (external monitors: tool("ddcutil"))."""
    out = []
    for n in entries("/sys/class/backlight"):
        base = "/sys/class/backlight/" + n
        mx, now = read(base + "/max_brightness"), read(base + "/brightness")
        out.append({"name": n, "type": read(base + "/type") or "", "max": int(mx) if mx and mx.isdigit() else None,
                    "now": int(now) if now and now.isdigit() else None})
    return out


PCI_VENDORS = {"0x10de": "nvidia", "0x1002": "amd", "0x8086": "intel", "0x1af4": "virtio", "0x1234": "qemu",
               "0x15ad": "vmware", "0x80ee": "virtualbox", "0x1b36": "qxl"}


def gpus_pci():
    """[{"slot", "vendor": "nvidia" | "amd" | "intel" | ..., "vendor_id", "device_id", "driver",
    "boot_vga"}] of the display controllers on the PCI bus (class 0x03xxxx). The full GPU view
    (memory, load, which one renders) is nfua_common.gpu's."""
    out = []
    for slot in entries("/sys/bus/pci/devices"):
        base = "/sys/bus/pci/devices/" + slot
        cls = read(base + "/class") or ""
        if not cls.startswith("0x03"):
            continue
        vid = (read(base + "/vendor") or "").lower()
        drv = os.path.realpath(path(base + "/driver")) if os.path.exists(path(base + "/driver")) else ""
        out.append({"slot": slot, "vendor": PCI_VENDORS.get(vid, "other"), "vendor_id": vid,
                    "device_id": (read(base + "/device") or "").lower(), "driver": os.path.basename(drv),
                    "boot_vga": read(base + "/boot_vga") == "1"})
    return out


# ------------------------------------------------------------------------------ Bluetooth (0.2.37)
BT_PCI_CLASS = 0x0d11                      # wireless controller / Bluetooth
BT_SDIO_CLASSES = {0x02, 0x03, 0x09}       # SDIO Bluetooth type A, type B, AMP
BT_USB_CLASS = ("e0", "01", "01")          # bInterfaceClass / SubClass / Protocol


def _bt_read(p):
    try:
        with open(p, encoding="ascii", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return None


def _bt_hex(text):
    try:
        return int(text, 16)
    except (TypeError, ValueError):
        return None


def _bt_driver(dev):
    link = os.path.join(dev, "driver")
    return os.path.basename(os.path.realpath(link)) if os.path.lexists(link) else None


def _bt_hcis(r):
    """[(name, realpath of its device or None)] of every hci device (hci0:12 = a connection: skipped)."""
    out = []
    for h in sorted(glob.glob(r + "/sys/class/bluetooth/hci*")):
        if ":" in os.path.basename(h):
            continue
        dev = os.path.join(h, "device")
        out.append((os.path.basename(h), os.path.realpath(dev) if os.path.lexists(dev) else None))
    return out


def _bt_functions(r):
    """Every Bluetooth function on PCI, USB and SDIO: {"bus", "id", "where", "path", "driver"}."""
    found = []
    for d in sorted(glob.glob(r + "/sys/bus/pci/devices/*")):
        c = _bt_hex(_bt_read(d + "/class"))
        if c is not None and c >> 8 == BT_PCI_CLASS:
            found.append({"bus": "pci", "where": os.path.basename(d), "path": os.path.realpath(d), "driver": _bt_driver(d),
                          "id": "%04x:%04x" % (_bt_hex(_bt_read(d + "/vendor")) or 0, _bt_hex(_bt_read(d + "/device")) or 0)})
    usb = {}
    for i in sorted(glob.glob(r + "/sys/bus/usb/devices/*:*")):
        cls = tuple((_bt_read(i + "/" + n) or "").lower() for n in ("bInterfaceClass", "bInterfaceSubClass",
                                                                     "bInterfaceProtocol"))
        if cls != BT_USB_CLASS:
            continue
        real = os.path.realpath(i)
        parent = os.path.dirname(real)
        a = usb.setdefault(parent, {"bus": "usb", "where": os.path.basename(i).split(":")[0], "path": parent,
                                    "driver": None, "id": "%s:%s" % ((_bt_read(parent + "/idVendor") or "????").lower(),
                                                                     (_bt_read(parent + "/idProduct") or "????").lower())})
        a["driver"] = a["driver"] or _bt_driver(i)
    found += list(usb.values())
    for d in sorted(glob.glob(r + "/sys/bus/sdio/devices/*")):
        if _bt_hex(_bt_read(d + "/class")) in BT_SDIO_CLASSES:
            found.append({"bus": "sdio", "where": os.path.basename(d), "path": os.path.realpath(d), "driver": _bt_driver(d),
                          "id": "%04x:%04x" % (_bt_hex(_bt_read(d + "/vendor")) or 0, _bt_hex(_bt_read(d + "/device")) or 0)})
    return found


def _bt_blocked(r, hci):
    """"hard", "soft" or None for the rfkill switch of that hci device."""
    for k in glob.glob(r + "/sys/class/bluetooth/%s/rfkill*" % hci):
        if _bt_read(k + "/hard") == "1":
            return "hard"
        if _bt_read(k + "/soft") == "1":
            return "soft"
    return None


def bluetooth_adapters(root=""):
    """The computer's Bluetooth adapters from sysfs (read only; Settings' Bluetooth page scan):
    {"working": [...], "no_driver": [...], "not_started": [...]}, each an adapter dict
    {"bus": "pci" | "usb" | "sdio" | "", "id": "vvvv:dddd", "where": the bus address,
     "driver": name or None, "hci": ["hci0", ...], "blocked": "soft" | "hard" | None}.
      working      the kernel made an hci device for it (also a serial / virtual one with no bus function)
      no_driver    a Bluetooth function (PCI class 0d11, USB interface e0/01/01, SDIO class 2/3/9) with no
                   driver bound and no hci device: Bluetooth cannot work until a driver is installed
      not_started  a driver is bound but no hci device came up (often missing firmware)
    An adapter with a vendor-specific class and no driver cannot be told from other devices: not listed.
    ROOT: a fake system root; "" = $NFUA_SYSROOT, else the real one."""
    r = (root or "").rstrip("/") or _sys_root()
    hcis = _bt_hcis(r)
    out = {"working": [], "no_driver": [], "not_started": []}
    claimed = set()
    for f in _bt_functions(r):
        mine = [n for n, dev in hcis if dev and (dev == f["path"] or dev.startswith(f["path"] + "/"))]
        claimed.update(mine)
        a = {k: f[k] for k in ("bus", "id", "where", "driver")}
        a["hci"] = mine
        a["blocked"] = next((b for b in (_bt_blocked(r, n) for n in mine) if b), None)
        out["working" if mine else ("not_started" if f["driver"] else "no_driver")].append(a)
    for n, dev in hcis:
        if n not in claimed:
            out["working"].append({"bus": "", "id": "", "where": "", "driver": None, "hci": [n],
                                   "blocked": _bt_blocked(r, n)})
    return out


# ------------------------------------------------------------------------------ optional tools
Tool = namedtuple("Tool", "name state path package sentence")
Tool.ok = property(lambda self: self.state == "available")

# name -> (package (Debian / Ubuntu), what the shell uses it for, the check that it can work here)
TOOLS = {
    "ddcutil": ("ddcutil", "Brightness of external monitors", "ddc"),
    "mangohud": ("mangohud", "Frame rate overlay and frame rate caps", None),
    "smartctl": ("smartmontools", "Disk health (SMART)", "bare"),
    "pactl": ("pulseaudio-utils", "Sound devices and volume", None),
    "nvidia-smi": ("nvidia-utils", "NVIDIA graphics card details", "nvidia"),
    "sensors": ("lm-sensors", "Temperatures and fan speeds", "hwmon"),
    "upower": ("upower", "Battery and power details", None),
    "nmcli": ("network-manager", "Network connections", None),
    "bluetoothctl": ("bluez", "Bluetooth devices", "bluetooth"),
    "lspci": ("pciutils", "Hardware device list", None),
    "dmidecode": ("dmidecode", "Memory and board details", "bare"),
    "gamemoderun": ("gamemode", "Game performance mode", None),
}


def _supported(check):
    """None when the tool can work here, else the reason in a few words."""
    if check is None:
        return None
    kind = virt()[0]
    if check == "bare":
        return None if kind != "container" else "not available inside a container"
    if check == "ddc":
        if kind != "bare":
            return "virtual machines have no monitor control (DDC/CI)"
        return None
    if check == "nvidia":
        return None if any(g["vendor"] == "nvidia" for g in gpus_pci()) else "this computer has no NVIDIA graphics card"
    if check == "hwmon":
        return None if entries("/sys/class/hwmon") else "this computer reports no temperature sensors"
    if check == "bluetooth":
        if entries("/sys/class/bluetooth"):
            return None
        bt = bluetooth_adapters()                 # 0.2.37: an adapter without a driver is still an adapter
        if bt["no_driver"]:
            return "this computer's Bluetooth adapter has no driver"
        if bt["not_started"]:
            return "this computer's Bluetooth adapter did not start (its firmware may be missing)"
        return "this computer has no Bluetooth adapter"
    return None


def tool(name):
    """Tool(name, state, path, package, sentence): "available" (path set), "missing" (not
    installed: install PACKAGE), "unsupported" (installed or not, it cannot work on this
    computer). `sentence` is ready to show; `.ok` is True when it can be used."""
    package, purpose, check = TOOLS.get(name, (name, name, None))
    exe = shutil.which(name)
    why = _supported(check)
    if why:
        return Tool(name, "unsupported", exe, package, "%s: not available here (%s)." % (purpose, why))
    if not exe:
        return Tool(name, "missing", None, package,
                    "%s needs %s, which is not installed (package \"%s\")." % (purpose, name, package))
    return Tool(name, "available", exe, package, "%s: available." % purpose)


def tools(names=None):
    """{name: Tool} for NAMES (default: every tool in TOOLS)."""
    return {n: tool(n) for n in (names or TOOLS)}


# ------------------------------------------------------------------------------ displays
_OUT = re.compile(r"^(\S+) (connected|disconnected)( primary)?(?: (\d+)x(\d+)\+(-?\d+)\+(-?\d+))?(?: \w+)?.*?(?:(\d+)mm x (\d+)mm)?$")
_MODE = re.compile(r"^\s+(\d+)x(\d+)i?\s+(.*)$")


def parse_xrandr(text):
    """`xrandr --query` text -> [{"name", "primary", "width", "height", "x", "y", "refresh",
    "mm": (w, h) or None, "modes": [(w, h, [rates])]}] of the CONNECTED outputs that are on
    (an output without a mode is "off": width 0)."""
    out, cur = [], None
    for line in (text or "").splitlines():
        m = _OUT.match(line)
        if m:
            cur = None
            if m.group(2) != "connected":
                continue
            cur = {"name": m.group(1), "primary": bool(m.group(3)), "width": int(m.group(4) or 0),
                   "height": int(m.group(5) or 0), "x": int(m.group(6) or 0), "y": int(m.group(7) or 0),
                   "refresh": None, "mm": (int(m.group(8)), int(m.group(9))) if m.group(8) else None, "modes": []}
            out.append(cur)
            continue
        mm = _MODE.match(line)
        if cur is not None and mm:
            rates = []
            for tok in re.findall(r"(\d+\.\d+|\d+)([ *+]*)", mm.group(3)):
                try:
                    r = float(tok[0])
                except ValueError:
                    continue
                rates.append(r)
                if "*" in tok[1]:
                    cur["refresh"] = r
            cur["modes"].append((int(mm.group(1)), int(mm.group(2)), rates))
    return out


def displays(display=None, include_scale=True, current_only=False):
    """Every connected monitor (parse_xrandr) with "scale" (the shell's one X11 scale: X11 has
    no per-monitor scale; omitted when `include_scale=False`) and "on" (it has a mode). []
    when xrandr is missing or there is no X display. When `current_only=True`, queries
    `xrandr --current` instead of probing connectors with `--query`. Read only."""
    text = None
    fake = os.environ.get(ENV_XRANDR)
    if fake:
        try:
            with open(fake, encoding="utf-8") as f:
                text = f.read()
        except OSError:
            text = None
    else:
        exe = shutil.which("xrandr")
        if exe and (display or os.environ.get("DISPLAY")):
            env = dict(os.environ, DISPLAY=display) if display else None
            flag = "--current" if current_only else "--query"
            try:
                r = subprocess.run([exe, flag], capture_output=True, text=True, timeout=5, env=env)
                text = r.stdout if r.returncode == 0 else None
            except (OSError, subprocess.SubprocessError):
                text = None
    outs = parse_xrandr(text)
    s = None
    if include_scale:
        try:
            from nfua_common import scale as _scale
            s = _scale.shell_scale()
        except Exception:
            s = 1.0
    for o in outs:
        o["on"] = o["width"] > 0
        if include_scale:
            o["scale"] = s
    return outs


def mixed_refresh(outs=None):
    """True when the monitors that are on run at different refresh rates."""
    rates = {round(o["refresh"]) for o in (outs if outs is not None else displays()) if o.get("on", o["width"] > 0) and o["refresh"]}
    return len(rates) > 1


# ------------------------------------------------------------------------------ all of it
def summary():
    m = machine()
    return {"machine": m, "cpu": cpu(), "displays": displays(), "backlights": backlights(), "batteries": batteries(),
            "on_ac": on_ac(), "sensors": sensors(), "gpus": gpus_pci(),
            "tools": {n: t._asdict() for n, t in tools().items()}, "sysroot": root() or "/"}


def main(argv=None):
    import argparse
    import json
    ap = argparse.ArgumentParser(prog="python3 -m nfua_common.hw", description="what this computer has (read only)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    s = summary()
    if a.json:
        print(json.dumps(s, indent=1))
        return 0
    m, c = s["machine"], s["cpu"]
    print("machine:  %s (%s)%s" % (m["kind"], m["virt"], ", laptop" if m["laptop"] else ""))
    print("cpu:      %d online, %d cores%s, %d L3 group(s)%s" % (c["count"], len(c["cores"]), ", SMT" if c["smt"] else "",
                                                               len(c["l3"]), ", P/E" if c["p_cores"] else ""))
    for d in s["displays"]:
        print("display:  %s %dx%d @ %s Hz%s" % (d["name"], d["width"], d["height"], d["refresh"], " primary" if d["primary"] else ""))
    print("backlight: %s   battery: %s   sensors: %d chip(s)" % (", ".join(b["name"] for b in s["backlights"]) or "none",
                                                               ", ".join(b["name"] for b in s["batteries"]) or "none", len(s["sensors"])))
    for g in s["gpus"]:
        print("gpu:      %s %s (%s)" % (g["slot"], g["vendor"], g["driver"] or "no driver"))
    for n, t in s["tools"].items():
        print("tool:     %-13s %-11s %s" % (n, t["state"], t["sentence"]))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
