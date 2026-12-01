"""The hardware model: this machine's devices sorted into the familiar Device Manager categories.

Strictly read-only. Everything comes from
    - the udev database (`udevadm info --export-db`: device paths, drivers, properties,
      vendor / model names udev already looked up in the hardware databases),
    - sysfs attributes under /sys (class, ids, resources, IRQs, power state, EDID, status),
    - /proc (cpuinfo, interrupts, asound), the DMI table, and
    - the hardware databases in /usr/share/hwdata (pci.ids / usb.ids as fallback, pnp.ids
      for monitor makers).
No file is ever written, nothing under /sys is changed, no driver is bound or unbound, no
module is loaded, no root, no network. Standard library only (no Qt): `--status` and the
tests use it without a screen.

A stand-in machine: NFUA_DEVMGR_ROOT=<dir> makes every path relative to <dir> (<dir>/sys,
<dir>/proc, <dir>/usr/share/hwdata...) and reads the udev database from <dir>/udev-db.txt,
module information from <dir>/modinfo/<module>.txt, printer queues from <dir>/printers.txt,
the kernel log from <dir>/kernel.log and the host name from <dir>/etc/hostname.
"""

import datetime
import os
import re
import socket
import subprocess
import time

import pwd
import sys

try:
    import nfua_common  # noqa: F401  (the caller found the library already)
except ImportError:      # started on its own: this folder's wire.py finds it (loaded by path:
    import importlib.util  # a caller's own module may also be called `wire`)
    _spec = importlib.util.spec_from_file_location(
        "_nfua_devmgr_wire", os.path.join(os.path.dirname(os.path.realpath(__file__)), "wire.py"))
    _spec.loader.exec_module(importlib.util.module_from_spec(_spec))
from nfua_common import fmt     # numbers and dates in the user's regional format (Region page)

# ------------------------------------------------------------------ categories
# key -> display name. The tree shows them sorted by display name.
CATEGORIES = {
    "audioendpoint": "Audio inputs and outputs",
    "battery": "Batteries",
    "bluetooth": "Bluetooth",
    "camera": "Cameras",
    "computer": "Computer",
    "cdrom": "DVD/CD-ROM drives",
    "disk": "Disk drives",
    "display": "Display adapters",
    "firmware": "Firmware",
    "hid": "Human Interface Devices",
    "hdc": "IDE ATA/ATAPI controllers",
    "1394": "IEEE 1394 host controllers",
    "keyboard": "Keyboards",
    "mouse": "Mice and other pointing devices",
    "monitor": "Monitors",
    "net": "Network adapters",
    "other": "Other devices",
    "ports": "Ports (COM & LPT)",
    "printqueue": "Print queues",
    "processor": "Processors",
    "security": "Security devices",
    "softwaredevice": "Software devices",
    "media": "Sound, video and game controllers",
    "scsiadapter": "Storage controllers",
    "system": "System devices",
    "usb": "Universal Serial Bus controllers",
    "usbdevice": "Universal Serial Bus devices",
}

PROBLEM_TEXT = {
    28: "No driver is installed for this device. (Code 28)",
    22: "This device is disabled. (Code 22)",
    24: "This device is missing, not working, or lacks a driver. (Code 24)",
    45: "This hardware is not connected to the computer right now. (Code 45)",
}
WORKING = "This device is working properly."

# ACPI ids -> a readable name, for the ACPI devices listed under System devices.
ACPI_NAMES = {
    "PNP0000": "Programmable interrupt controller",
    "PNP0100": "System timer",
    "PNP0103": "High precision event timer",
    "PNP0200": "Direct memory access controller",
    "PNP0800": "System speaker",
    "PNP0A03": "PCI Bus",
    "PNP0A08": "PCI Express Root Complex",
    "PNP0B00": "System CMOS/real time clock",
    "PNP0C01": "System board",
    "PNP0C02": "Motherboard resources",
    "PNP0C04": "Numeric data processor",
    "PNP0C09": "ACPI Embedded Controller",
    "PNP0C0A": "ACPI-Compliant Control Method Battery",
    "PNP0C0C": "ACPI Power Button",
    "PNP0C0D": "ACPI Lid",
    "PNP0C0E": "ACPI Sleep Button",
    "PNP0C14": "ACPI WMI interface",
    "PNP0C33": "ACPI Error Device",
    "PNP0C80": "Memory device",
    "LNXSYSTM": "ACPI-Compliant System",
    "LNXPWRBN": "ACPI Fixed Feature Button",
    "LNXSLPBN": "ACPI Sleep Button",
    "ACPI0003": "AC Adapter",
    "ACPI0010": "ACPI Processor Aggregator",
    "AMDI0030": "AMD GPIO Controller",
    "AMDI0010": "AMD I2C Controller",
    "INT33C2": "Intel I2C Controller",
    "MSFT0101": "Trusted Platform Module 2.0",
}
ACPI_SKIP = {"ACPI0007", "PNP0303", "PNP0F13", "PNP0A08"}   # shown by other means

# PCI classes that work without a driver of their own (System devices, normal status): host / ISA / PCI-PCI /
# other bridges, the IOMMU, instrumentation, RAM controllers (0x0500, e.g. shared SRAM) and "other system
# peripheral" (0x0880, e.g. a neural accelerator the kernel has no driver for yet) -- M-41
PCI_NO_DRIVER_NEEDED = ("0600", "0601", "0602", "0680", "0806", "13", "0500", "0880")
# USB interface classes that never get a driver: Billboard (0x11) only describes the USB-C alternate
# modes the device supports (Universal Serial Bus devices, normal status) -- M-41
USB_NO_DRIVER_NEEDED = ("11",)


# ------------------------------------------------------------------ small helpers
def decode_enc(s):
    """udev's *_ENC values: \\x20 escapes."""
    if not s:
        return ""
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), s).strip()


def short_vendor(v):
    """'Advanced Micro Devices, Inc. [AMD]' -> 'AMD', 'NVIDIA Corporation' -> 'NVIDIA'."""
    if not v:
        return ""
    m = re.search(r"\[([^\]]+)\]\s*$", v)
    if m:
        return m.group(1).split("/")[0].strip()
    prev = None
    while prev != v:
        prev = v
        v = _strip_suffix(v)
    return v.strip(" ,")


def _strip_suffix(v):
    v = re.sub(r"[,.]?\s+(Inc\.?|Corporation|Corp\.?|Co\.,? ?Ltd\.?|Ltd\.?|LLC\.?|GmbH|AG|"
               r"Limited|Company|Incorporated|S\.A\.)$", "", v.strip())
    v = re.sub(r",?\s+(Inc\.?|Corporation|Co\.,? ?Ltd\.?|Ltd\.?)$", "", v)
    v = re.sub(r"\s+(Semiconductor|Electronics|Technology|Technologies|International|"
               r"Microelectronics|Systems)$", "", v)
    return v.strip(" ,")


def join_name(vendor, model):
    """'NVIDIA' + 'GA106 [GeForce RTX 3060]' -> 'NVIDIA GeForce RTX 3060'."""
    model = (model or "").strip()
    m = re.match(r"^(\S+(?: \S+)?)\s\[([^\]]*[a-z ][^\]]*)\]$", model)
    if m and "(" not in model and re.search(r"\d", m.group(1)):
        model = m.group(2)          # 'GA106 [GeForce RTX 3060]': the code name goes
    vendor = (vendor or "").strip()
    if not model:
        return vendor
    if not vendor or model.lower().startswith(vendor.lower()):
        return model
    return "%s %s" % (vendor, model)


def dedupe_words(name):
    """'Acme Corp Acme Corp Wireless Dongle' -> 'Acme Corp Wireless Dongle'."""
    w = name.split()
    for n in range(len(w) // 2, 0, -1):
        if w[:n] == w[n:2 * n]:
            return " ".join(w[n:])
    return name


def hexid(v, width=4):
    try:
        return "%0*X" % (width, int(str(v), 16))
    except (TypeError, ValueError):
        return ""


# ------------------------------------------------------------------ the device
class Device:
    __slots__ = ("id", "name", "category", "devpath", "subsystem", "driver", "module", "props",
                 "problem", "hidden", "manufacturer", "location", "hwids", "compatids",
                 "parent", "kind", "extra", "resources", "conn_parent", "faded", "icon")

    def __init__(self, id, name, category, devpath=None, props=None, **kw):
        self.id = id
        self.name = name
        self.category = category
        self.devpath = devpath
        self.props = props or {}
        self.subsystem = self.props.get("SUBSYSTEM", "")
        self.driver = self.props.get("DRIVER", "")
        self.module = None
        self.problem = None          # (code, text) or None
        self.hidden = False
        self.faded = False           # not present (drawn faded: a ghost device)
        self.manufacturer = ""
        self.location = ""
        self.hwids = []
        self.compatids = []
        self.parent = None           # devpath of the sysfs parent used for "by connection"
        self.conn_parent = None      # id of the shown device above this one (filled later)
        self.kind = ""               # pci, usb, hid, input, block, acpi, cpu, synthetic...
        self.extra = {}              # Details values that are not udev properties
        self.resources = []          # [(type, text)]
        self.icon = None             # icon key (default: the category's)
        for k, v in kw.items():
            setattr(self, k, v)

    @property
    def category_name(self):
        return CATEGORIES.get(self.category, self.category)

    @property
    def status_text(self):
        return self.problem[1] if self.problem else WORKING

    def __repr__(self):
        return "<Device %s %r %s>" % (self.category, self.name, self.id)


# ------------------------------------------------------------------ the source
class Source:
    """Where the facts come from: the real machine, or a stand-in folder (tests)."""

    def __init__(self, root=None):
        root = root if root is not None else os.environ.get("NFUA_DEVMGR_ROOT") or "/"
        self.root = os.path.abspath(root)
        self.fake = self.root != "/"
        self._ids = {}

    def path(self, p):
        return os.path.join(self.root, p.lstrip("/"))

    def read(self, p, limit=65536):
        try:
            with open(self.path(p), "rb") as f:
                return f.read(limit).decode("utf-8", "replace").strip()
        except OSError:
            return None

    def read_bytes(self, p, limit=65536):
        try:
            with open(self.path(p), "rb") as f:
                return f.read(limit)
        except OSError:
            return None

    def exists(self, p):
        return os.path.lexists(self.path(p))

    def listdir(self, p):
        try:
            return sorted(os.listdir(self.path(p)))
        except OSError:
            return []

    def link_name(self, p):
        """Base name of where a symlink points (driver -> 'nvidia'), or ''."""
        try:
            return os.path.basename(os.readlink(self.path(p)))
        except OSError:
            return ""

    def realpath(self, p):
        """A symlink under /sys resolved, given back as a /sys-relative devpath."""
        try:
            real = os.path.realpath(self.path(p))
        except OSError:
            return None
        base = self.path("/sys")
        if real.startswith(base + os.sep):
            return real[len(base):]
        return None

    def attr(self, devpath, name):
        return self.read("/sys" + devpath + "/" + name)

    # -------------------------------------------------------------- udev database
    def udev_text(self):
        if self.fake:
            try:
                with open(self.path("udev-db.txt"), encoding="utf-8", errors="replace") as f:
                    return f.read()
            except OSError:
                return ""
        try:
            r = subprocess.run(["udevadm", "info", "--export-db"], capture_output=True, timeout=15,
                               env=dict(os.environ, LC_ALL="C"))
            return r.stdout.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            return ""

    def hostname(self):
        if self.fake:
            return self.read("/etc/hostname") or "localhost"
        return socket.gethostname().split(".")[0]

    def kernel_release(self):
        if self.fake:
            return self.read("/proc/sys/kernel/osrelease") or "0.0.0-test"
        return os.uname().release

    def machine(self):
        if self.fake:
            return self.read("/proc/sys/kernel/arch") or "x86_64"
        return os.uname().machine

    def printers(self):
        if self.fake:
            t = self.read("/printers.txt")
            return [l.strip() for l in (t or "").splitlines() if l.strip()]
        try:
            r = subprocess.run(["lpstat", "-e"], capture_output=True, text=True, timeout=2,
                               env=dict(os.environ, LC_ALL="C"))
            return [l.strip() for l in r.stdout.splitlines() if l.strip()] if r.returncode == 0 else []
        except (OSError, subprocess.SubprocessError):
            return []

    def modinfo(self, module):
        """modinfo's fields as {key: [values]} (read-only; never loads anything)."""
        if self.fake:
            text = self.read("/modinfo/%s.txt" % module) or ""
        else:
            try:
                r = subprocess.run(["modinfo", "-k", self.kernel_release(), module],
                                   capture_output=True, timeout=5,
                                   env=dict(os.environ, LC_ALL="C"))
                text = r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""
            except (OSError, subprocess.SubprocessError):
                text = ""
        out = {}
        key = None
        for line in text.splitlines():
            m = re.match(r"^([A-Za-z0-9_.-]+):\s*(.*)$", line)
            if m and not line.startswith(" "):
                key = m.group(1)
                out.setdefault(key, []).append(m.group(2).strip())
            elif key and line.startswith(("\t", " ")):
                out[key][-1] += " " + line.strip()
        return out

    def kernel_log(self, pattern, limit=200):
        """Kernel log lines of this boot that match `pattern` (a regex): [(time, text)].
        Read through journalctl without root (the user is in the adm group); [] when not
        allowed."""
        rx = re.compile(pattern)
        lines = []
        if self.fake:
            for l in (self.read("/kernel.log", 1 << 20) or "").splitlines():
                if rx.search(l):
                    lines.append(l)
        else:
            try:
                r = subprocess.run(["journalctl", "-k", "-b", "--no-pager", "-q", "-o", "short-iso",
                                    "-g", pattern], capture_output=True, timeout=8,
                                   env=dict(os.environ, LC_ALL="C", SYSTEMD_COLORS="0"))
                lines = r.stdout.decode("utf-8", "replace").splitlines() if r.returncode == 0 else []
            except (OSError, subprocess.SubprocessError):
                lines = []
        out = []
        for l in lines[-limit:]:
            m = re.match(r"^(\S+)\s+\S+\s+kernel:\s?(.*)$", l)
            out.append((m.group(1), m.group(2)) if m else ("", l))
        return out

    # -------------------------------------------------------------- hardware databases
    def ids_lookup(self, db, vendor, device=None):
        """pci.ids / usb.ids: (vendor name, device name) for hex ids (fallback when udev has
        no *_FROM_DATABASE value)."""
        table = self._ids.get(db)
        if table is None:
            table = {}
            for p in ("/usr/share/hwdata/%s" % db, "/usr/share/misc/%s" % db):
                try:
                    with open(self.path(p), encoding="utf-8", errors="replace") as f:
                        cur = None
                        for line in f:
                            if not line.strip() or line.startswith("#"):
                                continue
                            if line.startswith("C "):
                                break
                            if not line.startswith("\t"):
                                vid, _, name = line.strip().partition("  ")
                                cur = vid.lower()
                                table[cur] = [name.strip(), {}]
                            elif cur and not line.startswith("\t\t"):
                                did, _, name = line.strip().partition("  ")
                                table[cur][1][did.lower()] = name.strip()
                    break
                except OSError:
                    continue
            self._ids[db] = table
        v = table.get((vendor or "").lower())
        if not v:
            return "", ""
        return v[0], v[1].get((device or "").lower(), "")

    def pnp_vendor(self, code):
        table = self._ids.get("pnp")
        if table is None:
            table = {}
            t = self.read("/usr/share/hwdata/pnp.ids", 1 << 20) or ""
            for line in t.splitlines():
                k, _, v = line.partition("\t")
                if len(k) == 3:
                    table[k.upper()] = v.strip()
            self._ids["pnp"] = table
        return table.get(code.upper(), "")


def parse_udev(text):
    """`udevadm info --export-db` text -> [record]; record = dict of E: properties plus
    '_P' (devpath), '_S' (symlinks)."""
    recs = []
    for block in text.split("\n\n"):
        r = {}
        links = []
        for line in block.splitlines():
            if len(line) < 3 or line[1] != ":":
                continue
            k, v = line[0], line[3:]
            if k == "P":
                r["_P"] = v
            elif k == "E":
                name, _, val = v.partition("=")
                r[name] = val
            elif k == "S":
                links.append(v)
        if "_P" in r:
            r.setdefault("DEVPATH", r["_P"])
            r["_S"] = links
            recs.append(r)
    return recs


# ------------------------------------------------------------------ EDID
def parse_edid(data, src=None):
    """The facts shown for a monitor, from the raw EDID block."""
    if not data or len(data) < 128 or data[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return None
    m = (data[8] << 8) | data[9]
    code = "".join(chr(((m >> s) & 31) + 64) for s in (10, 5, 0))
    product = data[10] | (data[11] << 8)
    serial_num = int.from_bytes(data[12:16], "little")
    week, year = data[16], data[17] + 1990
    name = serial = ""
    for off in (54, 72, 90, 108):
        d = data[off:off + 18]
        if d[0:2] == b"\x00\x00" and d[2] == 0:
            text = d[5:18].split(b"\x0a")[0].decode("ascii", "replace").strip()
            if d[3] == 0xFC:
                name = text
            elif d[3] == 0xFF:
                serial = text
    maker = src.pnp_vendor(code) if src else ""
    return {"code": code, "product": "%04X" % product, "name": name, "serial": serial or (
        str(serial_num) if serial_num else ""), "week": week, "year": year,
        "version": "%d.%d" % (data[18], data[19]), "width_cm": data[21], "height_cm": data[22],
        "maker": maker, "hwid": "MONITOR\\%s%04X" % (code, product)}


# ------------------------------------------------------------------ the scan
class Scan:
    """One read of the machine: .devices (id -> Device), .host, .categories() ..."""

    def __init__(self, src=None, counts_only=False):
        self.src = src or Source()
        self.counts_only = counts_only
        self.t0 = time.monotonic()
        self.recs = parse_udev(self.src.udev_text())
        self.by_path = {r["_P"]: r for r in self.recs}
        self.host = "" if counts_only else self.src.hostname()
        self.devices = {}
        self.aliases = {}             # devpath -> device id standing for it (PCI root...)
        self._interrupts = None
        self._build()
        self.elapsed = time.monotonic() - self.t0

    # ---------------------------------------------------------------- helpers
    def add(self, dev):
        if dev.id in self.devices:
            return self.devices[dev.id]
        self.devices[dev.id] = dev
        return dev

    def children_of(self, devpath, subsystem=None, devtype=None):
        pre = devpath + "/"
        for r in self.recs:
            if r["_P"].startswith(pre) and (subsystem is None or r.get("SUBSYSTEM") == subsystem) \
                    and (devtype is None or r.get("DEVTYPE") == devtype):
                yield r

    def module_of(self, devpath, driver):
        if self.counts_only or not driver:
            return None
        sub = self.by_path.get(devpath, {}).get("SUBSYSTEM", "")
        mod = self.src.link_name("/sys%s/driver/module" % devpath)
        if not mod and sub:
            mod = self.src.link_name("/sys/bus/%s/drivers/%s/module" % (sub, driver))
        return mod or None

    def interrupts(self):
        if self._interrupts is None:
            rows = []
            for line in (self.src.read("/proc/interrupts", 1 << 20) or "").splitlines()[1:]:
                parts = line.split()
                if parts and parts[0].rstrip(":").isdigit():
                    rows.append((int(parts[0].rstrip(":")), line))
            self._interrupts = rows
        return self._interrupts

    def common(self, dev, r):
        """Fields every device from a udev record gets."""
        dev.driver = r.get("DRIVER", "") or self.src.link_name("/sys%s/driver" % r["_P"])
        dev.module = self.module_of(r["_P"], dev.driver)
        p = os.path.dirname(r["_P"])
        dev.parent = p

    # ---------------------------------------------------------------- build
    def _build(self):
        self._computer()
        self._firmware()
        self._acpi()
        self._pci()
        self._usb()
        self._hid_input()
        self._block()
        self._cpus()
        self._monitors()
        self._sound()
        self._net()
        self._misc()
        if not self.counts_only:
            self._connections()
        self._disabled()

    def _disabled(self):
        """Devices the helper disabled (its world-readable state file): Code 22."""
        try:
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "service"))
            import devservice as ds
            st = ds.Machine(ds.Paths(self.src.root)).state()["disabled"]
        except Exception:
            return
        for d in self.devices.values():
            if d.devpath in st:
                d.problem = (22, PROBLEM_TEXT[22])

    # computer, firmware ------------------------------------------------
    def dmi(self, name):
        return self.src.read("/sys/class/dmi/id/%s" % name) or ""

    def _computer(self):
        arch = self.src.machine()
        name = {"x86_64": "ACPI x64-based PC", "i686": "ACPI x86-based PC",
                "aarch64": "ACPI ARM64-based PC"}.get(arch, "ACPI %s-based PC" % arch)
        d = Device("computer", name, "computer", kind="synthetic")
        d.manufacturer = self.dmi("sys_vendor") or "(Standard computers)"
        d.location = ""
        d.extra = {"System manufacturer": self.dmi("sys_vendor"),
                   "System model": self.dmi("product_name"),
                   "Baseboard": " ".join(x for x in (self.dmi("board_vendor"), self.dmi("board_name")) if x),
                   "Architecture": arch, "Kernel release": self.src.kernel_release()}
        d.hwids = ["acpiapic"] if arch.startswith(("x86", "i")) else []
        self.add(d)

    def _firmware(self):
        if not self.src.exists("/sys/firmware/efi"):
            return
        d = Device("firmware", "System Firmware", "firmware", kind="synthetic")
        d.manufacturer = self.dmi("bios_vendor")
        d.extra = {"Firmware vendor": self.dmi("bios_vendor"),
                   "Firmware version": self.dmi("bios_version"),
                   "Firmware date": dmi_date(self.dmi("bios_date")),
                   "Firmware type": "UEFI"}
        d.hwids = ["UEFI\\RES_{%s}" % "firmware"] if False else []
        d.conn_parent = "computer"
        self.add(d)

    # ACPI ----------------------------------------------------------------
    def _acpi(self):
        for r in self.recs:
            if r.get("SUBSYSTEM") != "acpi":
                continue
            p = r["_P"]
            hid = self.src.attr(p, "hid") or ""
            if not hid:
                m = re.match(r"acpi:([A-Z0-9]+):", r.get("MODALIAS", ""))
                hid = m.group(1) if m else ""
            if not hid:
                continue
            base = hid
            if base == "PNP0A08":
                name = "PCI Express Root Complex"
            elif base in ACPI_SKIP:
                continue
            else:
                name = ACPI_NAMES.get(base)
            status = self.src.attr(p, "status")
            present = status is None or status.strip() not in ("0", "")
            d = Device(p, name or ("ACPI device %s" % hid), "system", p, r, kind="acpi")
            d.hidden = name is None or not present
            if not self.counts_only:
                self.common(d, r)
                d.manufacturer = "(Standard system devices)"
                d.hwids = ["ACPI\\%s" % hid, "*%s" % hid]
                mod = r.get("MODALIAS", "")
                d.compatids = ["ACPI\\%s" % c for c in mod.split(":")[2:] if c]
                d.faded = not present
                d.extra["ACPI path"] = self.src.attr(p, "path") or ""
                d.extra["ACPI status"] = status or ""
                if base == "PNP0A08":
                    self.aliases["/devices/pci0000:00"] = p
                    for pr in self.recs:   # every PCI root of this host bridge
                        if pr["_P"].startswith("/devices/pci") and pr["_P"].count("/") == 2:
                            fw = self.src.realpath("/sys%s/firmware_node" % pr["_P"])
                            if fw == p:
                                self.aliases[pr["_P"]] = p
            self.add(d)

    # PCI -------------------------------------------------------------------
    def pci_category(self, cls, has_driver):
        c2, c4 = cls[:2], cls[:4]
        if c2 == "03":
            return "display"
        if c4 in ("0101", "0106"):
            return "hdc"
        if c2 == "01":
            return "scsiadapter"
        if c2 in ("02", "0d"):
            return "net"
        if c4 == "0403":
            return "system"          # "High Definition Audio Controller"
        if c2 == "04":
            return "media"
        if c4 == "0c03":
            return "usb"
        if c4 == "0c00":
            return "1394"
        if c2 == "10":
            return "security"
        return "system"

    def _pci(self):
        for r in self.recs:
            if r.get("SUBSYSTEM") != "pci":
                continue
            p = r["_P"]
            cls = "%06x" % int(r.get("PCI_CLASS", "0") or "0", 16)
            drv = r.get("DRIVER", "") or self.src.link_name("/sys%s/driver" % p)
            needs = not cls.startswith(PCI_NO_DRIVER_NEEDED)
            cat = self.pci_category(cls, bool(drv))
            if self.counts_only:
                d = Device(p, "PCI Device", cat, p, r, kind="pci")
                d.driver = drv
                if not drv and needs:
                    d.problem = (28, PROBLEM_TEXT[28])
                    d.category = "other"
                self.add(d)
                continue
            vid, did = (r.get("PCI_ID", ":").split(":") + [""])[:2]
            vendor = r.get("ID_VENDOR_FROM_DATABASE", "")
            model = r.get("ID_MODEL_FROM_DATABASE", "")
            if not vendor or not model:
                v2, m2 = self.src.ids_lookup("pci.ids", vid, did)
                vendor, model = vendor or v2, model or m2
            name = join_name(short_vendor(vendor), model) or "PCI Device"
            d = Device(p, name, cat, p, r, kind="pci")
            self.common(d, r)
            d.manufacturer = vendor or "(Unknown)"
            slot = r.get("PCI_SLOT_NAME", os.path.basename(p))
            try:
                _dom, bus, devfn = slot.split(":")
                dev_no, fn = devfn.split(".")
                d.location = "PCI bus %d, device %d, function %d" % (int(bus, 16), int(dev_no, 16), int(fn, 16))
            except ValueError:
                d.location = slot
            rev = self.src.attr(p, "revision") or ""
            sv, sd = (r.get("PCI_SUBSYS_ID", ":").split(":") + [""])[:2]
            V, D = hexid(vid), hexid(did)
            sub = (hexid(sd) + hexid(sv)) if sv else ""
            ids = []
            if sub:
                if rev:
                    ids.append("PCI\\VEN_%s&DEV_%s&SUBSYS_%s&REV_%s" % (V, D, sub, hexid(rev, 2)))
                ids.append("PCI\\VEN_%s&DEV_%s&SUBSYS_%s" % (V, D, sub))
            ids += ["PCI\\VEN_%s&DEV_%s&CC_%s" % (V, D, cls.upper()),
                    "PCI\\VEN_%s&DEV_%s&CC_%s" % (V, D, cls[:4].upper())]
            d.hwids = ids
            d.compatids = ["PCI\\VEN_%s&CC_%s" % (V, cls.upper()), "PCI\\VEN_%s" % V,
                           "PCI\\CC_%s" % cls.upper(), "PCI\\CC_%s" % cls[:4].upper()]
            d.extra["PCI class"] = " / ".join(x for x in (
                r.get("ID_PCI_CLASS_FROM_DATABASE"), r.get("ID_PCI_SUBCLASS_FROM_DATABASE"),
                r.get("ID_PCI_INTERFACE_FROM_DATABASE")) if x) + " (0x%s)" % cls
            d.extra["Subsystem"] = ("%s:%s" % (sv.lower(), sd.lower())) if sv else ""
            d.extra["Revision"] = rev
            if not drv and needs:
                d.problem = (28, PROBLEM_TEXT[28])
                d.category = "other"
            elif not drv:
                d.extra["Driver note"] = "No driver files are required or have been loaded for this device."
            d.resources = self.pci_resources(p, slot)
            if cat == "system" and cls.startswith("0403"):
                d.name = "%s High Definition Audio Controller" % short_vendor(vendor) if vendor else \
                    "High Definition Audio Controller"
                d.extra["Model"] = model
            self.add(d)

    def pci_resources(self, p, slot):
        out = []
        t = self.src.attr(p, "resource") or ""
        for i, line in enumerate(t.splitlines()):
            try:
                a, b, fl = (int(x, 16) for x in line.split())
            except ValueError:
                continue
            if a == 0 and b == 0:
                continue
            if fl & 0x100:
                out.append(("I/O Range", "%04X - %04X" % (a, b)))
            elif fl & 0x200:
                out.append(("Memory Range", "%016X - %016X" % (a, b)))
        irqs = self.src.listdir("/sys%s/msi_irqs" % p)
        short = slot.split(":", 1)[1] if slot.count(":") == 2 else slot
        if irqs:
            nums = sorted(int(x) for x in irqs if x.isdigit())
            for n in nums:
                out.append(("IRQ", "0x%08X (%d)" % (n, n)))
        else:
            irq = self.src.attr(p, "irq")
            if irq and irq.isdigit() and int(irq) > 0:
                n = int(irq)
                out.append(("IRQ", "0x%08X (%d)" % (n, n)))
        if not irqs and not any(k == "IRQ" for k, _ in out):
            for n, line in self.interrupts():
                if short in line.split():
                    out.append(("IRQ", "0x%08X (%d)" % (n, n)))
        return out

    # USB -----------------------------------------------------------------
    def usb_name(self, r):
        vendor = decode_enc(r.get("ID_VENDOR_ENC")) or r.get("ID_VENDOR_FROM_DATABASE", "")
        model = decode_enc(r.get("ID_MODEL_ENC"))
        if not model or re.fullmatch(r"[0-9a-fA-F]{4}", model):
            model = r.get("ID_MODEL_FROM_DATABASE", "") or model
        attr_model = self.src.attr(r["_P"], "product")
        model = attr_model or model
        vendor = self.src.attr(r["_P"], "manufacturer") or vendor
        if not model:
            v2, m2 = self.src.ids_lookup("usb.ids", r.get("ID_VENDOR_ID", ""), r.get("ID_MODEL_ID", ""))
            vendor, model = vendor or v2, m2
        return dedupe_words(join_name(short_vendor(vendor), model)) or "USB Device", vendor

    def usb_ids(self, r, mi=None):
        vid = hexid(r.get("ID_VENDOR_ID") or r.get("ID_USB_VENDOR_ID") or "")
        pid = hexid(r.get("ID_MODEL_ID") or r.get("ID_USB_MODEL_ID") or "")
        rev = (r.get("ID_REVISION") or "").upper()
        tail = "&MI_%s" % mi if mi is not None else ""
        ids = []
        if rev:
            ids.append("USB\\VID_%s&PID_%s&REV_%s%s" % (vid, pid, rev, tail))
        ids.append("USB\\VID_%s&PID_%s%s" % (vid, pid, tail))
        return ids

    def _usb(self):
        devs = [r for r in self.recs if r.get("SUBSYSTEM") == "usb" and r.get("DEVTYPE") == "usb_device"]
        for r in devs:
            p = r["_P"]
            base = os.path.basename(p)
            ifaces = [x for x in self.recs if x.get("SUBSYSTEM") == "usb"
                      and x.get("DEVTYPE") == "usb_interface" and os.path.dirname(x["_P"]) == p]
            dclass = (self.src.attr(p, "bDeviceClass") or "00").lower()
            if self.counts_only:
                if re.fullmatch(r"usb\d+", base) or dclass == "09":
                    self.add(Device(p, "USB Hub", "usb", p, r, kind="usb"))
                    continue
                composite = len(ifaces) > 1
                if composite:
                    d = Device(p, "USB Composite Device", "usb", p, r, kind="usb")
                    if self.src.attr(p, "authorized") == "0":
                        d.problem = (22, PROBLEM_TEXT[22])
                    self.add(d)
                for itf in ifaces:
                    self._usb_interface(itf, r, "USB Device", "", "", "", composite)
                continue
            name, vendor = self.usb_name(r)
            speed = self.src.attr(p, "speed") or ""
            port = re.split(r"[.-]", base)[-1]
            hub = os.path.basename(os.path.dirname(p))
            loc = "Port %s on USB hub %s" % (port, hub) if "-" in base else ""
            authorized = self.src.attr(p, "authorized")
            if re.fullmatch(r"usb\d+", base):
                ver = {"20000": "USB 3.2", "10000": "USB 3.1", "5000": "USB 3.0"}.get(speed)
                d = Device(p, "USB Root Hub (%s)" % ver if ver else "USB Root Hub", "usb", p, r, kind="usb")
                self.common(d, r)
                d.driver = ifaces[0].get("DRIVER", "hub") if ifaces else d.driver
                d.module = self.module_of(ifaces[0]["_P"], d.driver) if ifaces else d.module
                d.manufacturer = "(Standard USB HUBs)"
                d.icon = "usbhub"
                d.hwids = ["USB\\ROOT_HUB%s&VID%s&PID%s" % (
                    "30" if speed and int(speed) >= 5000 else "20",
                    hexid(r.get("ID_VENDOR_ID", "")), hexid(r.get("ID_MODEL_ID", "")))]
                self._usb_common(d, r, speed)
                self.add(d)
                continue
            if dclass == "09":
                fast = speed.isdigit() and int(speed) >= 5000
                d = Device(p, "Generic SuperSpeed USB Hub" if fast else "Generic USB Hub", "usb", p, r, kind="usb")
                self.common(d, r)
                if ifaces:
                    d.driver = ifaces[0].get("DRIVER", "") or d.driver
                    d.module = self.module_of(ifaces[0]["_P"], d.driver)
                d.manufacturer = "(Generic USB Hub)"
                d.icon = "usbhub"
                d.location = loc
                d.hwids = self.usb_ids(r)
                d.compatids = ["USB\\Class_09", "USB\\DevClass_09"]
                d.extra["Bus reported device description"] = name
                self._usb_common(d, r, speed)
                self.add(d)
                continue
            composite = len(ifaces) > 1
            if composite:
                d = Device(p, "USB Composite Device", "usb", p, r, kind="usb")
                self.common(d, r)
                d.manufacturer = "(Standard USB Host Controller)"
                d.location = loc
                d.icon = "usbdev"
                d.hwids = self.usb_ids(r)
                d.compatids = ["USB\\COMPOSITE", "USB\\Class_%s" % dclass.upper()]
                d.extra["Bus reported device description"] = name
                self._usb_common(d, r, speed)
                if authorized == "0":
                    d.problem = (22, PROBLEM_TEXT[22])
                self.add(d)
            for itf in ifaces:
                self._usb_interface(itf, r, name, vendor, loc, speed, composite)

    def _usb_common(self, d, r, speed):
        d.extra["USB speed"] = ("%s Mbit/s" % fmt.num(int(speed))) if speed.isdigit() else ""
        d.extra["USB version"] = (self.src.attr(r["_P"], "version") or "").strip()
        d.extra["Bus number"] = (r.get("BUSNUM") or "").lstrip("0")
        d.extra["Address"] = (r.get("DEVNUM") or "").lstrip("0")
        d.extra["Serial number"] = r.get("ID_SERIAL_SHORT", "")
        d.extra["Power"] = self.usb_power(r["_P"])

    def usb_power(self, p):
        mp = self.src.attr(p, "bMaxPower") or ""
        return ("%s maximum" % mp) if mp else ""

    def _usb_interface(self, itf, dev_rec, name, vendor, loc, speed, composite):
        p = itf["_P"]
        cls = (self.src.attr(p, "bInterfaceClass") or itf.get("INTERFACE", "0/0/0").split("/")[0]).lower()
        try:
            cls = "%02x" % int(cls, 16)
        except ValueError:
            cls = "00"
        drv = itf.get("DRIVER", "") or self.src.link_name("/sys%s/driver" % p)
        mi = (self.src.attr(p, "bInterfaceNumber") or "00").upper()
        # functions that other parts show (HID devices, sound cards, disks, network...)
        if drv and cls in ("03", "01"):
            return
        has_shown_child = any(x.get("SUBSYSTEM") in ("hid", "sound", "net", "block", "scsi", "tty",
                                                        "video4linux", "bluetooth", "input")
                              for x in self.children_of(p))
        if drv and has_shown_child and cls not in ("08",):
            return
        label = name
        cat = "usbdevice"
        icon = "usbdev"
        if cls == "08":
            label, cat = "USB Mass Storage Device", "usb"
        elif cls == "e0":
            label, cat = name, "bluetooth"
        elif cls == "0e":
            label, cat = name, "camera"
        elif cls == "11":
            label = name if "billboard" in name.lower() else (
                "%s (USB Billboard Device)" % name if name else "USB Billboard Device")
        needs = cls not in USB_NO_DRIVER_NEEDED
        if not drv and needs:
            cat = "other"
        if self.counts_only:
            d = Device(p, label, cat, p, itf, kind="usbif")
            d.driver = drv
            if not drv and needs:
                d.problem = (28, PROBLEM_TEXT[28])
            self.add(d)
            return
        d = Device(p, label, cat, p, itf, kind="usbif")
        self.common(d, itf)
        d.driver = drv
        d.module = self.module_of(p, drv)
        d.manufacturer = vendor or "(Unknown)"
        d.location = ("%s, interface %d" % (loc, int(mi, 16))) if composite else loc
        d.icon = icon if cat in ("usbdevice", "usb") else None
        d.hwids = self.usb_ids(dev_rec, mi if composite else None)
        sub = (self.src.attr(p, "bInterfaceSubClass") or "00").upper()
        proto = (self.src.attr(p, "bInterfaceProtocol") or "00").upper()
        d.compatids = ["USB\\Class_%s&SubClass_%s&Prot_%s" % (cls.upper(), sub, proto),
                       "USB\\Class_%s&SubClass_%s" % (cls.upper(), sub), "USB\\Class_%s" % cls.upper()]
        d.extra["Bus reported device description"] = name
        d.extra["USB interface class"] = "0x%s" % cls
        if not composite:
            self._usb_common(d, dev_rec, speed)
            d.parent = os.path.dirname(dev_rec["_P"])
        if not drv and needs:
            d.problem = (28, PROBLEM_TEXT[28])
        elif not drv:
            d.extra["Driver note"] = "No driver files are required or have been loaded for this device."
        self.add(d)

    # HID and input ------------------------------------------------------
    def _hid_input(self):
        for r in self.recs:
            if r.get("SUBSYSTEM") != "hid":
                continue
            p = r["_P"]
            if self.counts_only:
                d = Device(p, "HID device", "hid", p, r, kind="hid")
                d.driver = r.get("DRIVER", "") or self.src.link_name("/sys%s/driver" % p)
                if not d.driver:
                    d.problem = (28, PROBLEM_TEXT[28])
                    d.category = "other"
                self.add(d)
                continue
            hname = dedupe_words(r.get("HID_NAME", "").strip()) or "HID device"
            d = Device(p, hname, "hid", p, r, kind="hid")
            self.common(d, r)
            bus, vid, pid = (r.get("HID_ID", "0:0:0").split(":") + ["", ""])[:3]
            busname = {"0003": "USB", "0005": "Bluetooth", "0018": "I2C"}.get(bus[-4:].upper(), "")
            d.extra["Bus reported device description"] = hname
            d.extra["HID bus"] = busname or bus
            usbif = self.by_path.get(os.path.dirname(p), {})
            mi = None
            if usbif.get("DEVTYPE") == "usb_interface":
                mi = (self.src.attr(usbif["_P"], "bInterfaceNumber") or "00").upper()
                dev = self.by_path.get(os.path.dirname(usbif["_P"]), {})
                d.manufacturer = decode_enc(dev.get("ID_VENDOR_ENC")) or dev.get("ID_VENDOR_FROM_DATABASE", "")
                m = d.manufacturer
                if m and hname.lower().startswith(m.lower() + " "):
                    hname = join_name(short_vendor(m), hname[len(m):].strip())
                d.location = "%s Input Device, interface %d" % (busname or "USB", int(mi, 16))
                d.name = "%s (%s Input Device)" % (hname, busname) if busname else hname
            d.hwids = ["HID\\VID_%s&PID_%s%s" % (hexid(vid[-4:]), hexid(pid[-4:]),
                                                  "&MI_%s" % mi if mi else "")]
            d.compatids = ["HID_DEVICE_SYSTEM_%s" % (busname or "BUS"), "HID_DEVICE"]
            if not d.driver:
                d.problem = (28, PROBLEM_TEXT[28])
                d.category = "other"
            self.add(d)
        for r in self.recs:
            if r.get("SUBSYSTEM") != "input" or "DEVNAME" in r or not re.search(r"/input\d+$", r["_P"]):
                continue
            p = r["_P"]
            name = dedupe_words((r.get("NAME") or "").strip('"').strip()) or "Input device"
            virtual = p.startswith("/devices/virtual/")
            if r.get("ID_INPUT_KEYBOARD") == "1":
                cat = "keyboard"
                if "i8042" in p:
                    name = "Standard PS/2 Keyboard"
            elif r.get("ID_INPUT_MOUSE") == "1" or r.get("ID_INPUT_TOUCHPAD") == "1" or \
                    r.get("ID_INPUT_TABLET") == "1" or r.get("ID_INPUT_POINTINGSTICK") == "1":
                cat = "mouse"
            elif r.get("ID_INPUT_JOYSTICK") == "1":
                cat = "hid"
                name = "%s (game controller)" % name
            elif r.get("ID_INPUT_KEY") == "1" and not virtual and "/0003:" in p:
                cat = "hid"
                lname = name.lower()
                if "system control" in lname:
                    name = "HID-compliant system controller"
                else:
                    name = "HID-compliant consumer control device"
            else:
                cat = None
            if cat is None:
                if virtual:
                    cat = "softwaredevice"
                else:
                    continue
            if virtual:
                cat = "softwaredevice"
            if self.counts_only:
                d = Device(p, "Input device", cat, p, r, kind="input")
                if cat == "softwaredevice" and r.get("ID_INPUT_KEYBOARD") != "1" and r.get("ID_INPUT_MOUSE") != "1":
                    d.hidden = True
                self.add(d)
                continue
            d = Device(p, name, cat, p, r, kind="input")
            self.common(d, r)
            bus, vid, pid, ver = (r.get("PRODUCT", "0/0/0/0").split("/") + ["0"] * 4)[:4]
            d.hwids = ["INPUT\\BUS_%s&VID_%s&PID_%s" % (hexid(bus), hexid(vid), hexid(pid))]
            d.extra["Input device name"] = (r.get("NAME") or "").strip('"')
            d.extra["Physical path"] = (r.get("PHYS") or "").strip('"')
            # the event / mouse nodes below it
            nodes = [x.get("DEVNAME", "") for x in self.children_of(p) if x.get("DEVNAME")]
            d.extra["Device nodes"] = ", ".join(n for n in nodes if n)
            d.driver = d.driver or "evdev" if nodes else d.driver
            hid = self.by_path.get(os.path.dirname(os.path.dirname(p)), {})
            if hid.get("SUBSYSTEM") == "hid":
                d.manufacturer = self.devices.get(hid["_P"]).manufacturer if hid["_P"] in self.devices else ""
                d.driver = hid.get("DRIVER", "") or d.driver
                d.module = self.module_of(hid["_P"], d.driver)
                d.location = "on %s" % (self.devices[hid["_P"]].name if hid["_P"] in self.devices else "HID")
            elif "i8042" in p:
                d.manufacturer = "(Standard keyboards)"
                d.location = "plugged in to keyboard port"
                d.driver = d.driver or "atkbd"
                drv = self.by_path.get(os.path.dirname(p), {}).get("DRIVER", "")
                d.driver = drv or "atkbd"
                d.module = self.module_of(os.path.dirname(p), d.driver)
                # an i8042 port with no keyboard behind it still has an input device: the PS/2
                # keyboard the firmware reported is listed too.
            elif virtual:
                d.manufacturer = "(Software device)"
                d.location = "Created by a program (uinput)" if "uinput" in name.lower() or True else ""
            if cat == "softwaredevice" and r.get("ID_INPUT_KEYBOARD") != "1" and r.get("ID_INPUT_MOUSE") != "1":
                d.hidden = True
            self.add(d)

    # disks ------------------------------------------------------------------
    def _block(self):
        for r in self.recs:
            if r.get("SUBSYSTEM") != "block" or r.get("DEVTYPE") != "disk":
                continue
            p = r["_P"]
            kname = os.path.basename(p)
            if kname.startswith(("loop", "ram", "dm-", "md", "nbd")):
                continue
            if self.counts_only:
                cat = "softwaredevice" if kname.startswith("zram") else ("cdrom" if kname.startswith("sr") else "disk")
                self.add(Device(p, kname, cat, p, r, kind="block"))
                continue
            size = self.src.attr(p, "size")
            if kname.startswith("zram"):
                d = Device(p, "%s compressed RAM disk" % kname, "softwaredevice", p, r, kind="block")
                self.common(d, r)
                d.manufacturer = "(Linux kernel)"
                d.driver = "zram"
                d.module = self.module_of("/devices/virtual/block/" + kname, "") or "zram"
                d.icon = "disk"
                self._disk_extra(d, r, size)
                self.add(d)
                continue
            if kname.startswith("sr"):
                cat = "cdrom"
            else:
                cat = "disk"
            model = decode_enc(r.get("ID_MODEL_ENC")) or (r.get("ID_MODEL") or "").replace("_", " ")
            model = model or self.src.attr(p, "device/model") or kname
            vendor = (r.get("ID_VENDOR") or "").replace("_", " ").strip()
            if r.get("ID_BUS") == "ata" or r.get("ID_BUS") == "nvme" or vendor.upper() == "ATA":
                vendor = ""
            name = join_name(vendor, model.strip())
            if r.get("ID_BUS") == "usb":
                name = "%s USB Device" % name
            d = Device(p, name, cat, p, r, kind="block")
            self.common(d, r)
            parent = self.by_path.get(os.path.dirname(os.path.dirname(p)), {})
            drvp = os.path.dirname(os.path.dirname(p))
            if kname.startswith("nvme"):
                d.driver = "nvme"
                ctrl = re.sub(r"n\d+$", "", kname)
                pci = self.src.realpath("/sys/class/nvme/%s/device" % ctrl)
                d.module = self.module_of(pci, "nvme") if pci else None
                d.module = d.module or "nvme"
                if pci and pci in self.devices:
                    d.location = "on %s" % self.devices[pci].name
            else:
                sd = self.by_path.get(drvp, {})
                d.driver = sd.get("DRIVER", "") or self.src.link_name("/sys%s/driver" % drvp) or "sd"
                d.module = self.module_of(drvp, d.driver) or ("sd_mod" if d.driver == "sd" else None)
                hctl = os.path.basename(drvp)
                if re.fullmatch(r"\d+:\d+:\d+:\d+", hctl):
                    h, c, t, l = hctl.split(":")
                    d.location = "Bus Number %s, Target Id %s, LUN %s" % (c, t, l)
            d.manufacturer = vendor or (model.split()[0] if model.split() else "(Standard disk drives)")
            d.hwids = [x for x in ("%s\\Disk%s" % ((r.get("ID_BUS") or "SCSI").upper(),
                                                    (r.get("ID_MODEL") or "").replace(" ", "_")),) if x]
            d.compatids = ["GenDisk"] if cat == "disk" else ["GenCdRom"]
            self._disk_extra(d, r, size)
            self.add(d)
            _ = parent

    def _disk_extra(self, d, r, size):
        try:
            gb = int(size) * 512 / 1e9
            d.extra["Capacity"] = "%s GB (%s)" % (fmt.num(gb, 1), fmt.byte_count(int(size) * 512))
        except (TypeError, ValueError):
            pass
        d.extra["Device name"] = r.get("DEVNAME", "")
        d.extra["Serial number"] = r.get("ID_SERIAL_SHORT", "")
        d.extra["Firmware revision"] = r.get("ID_REVISION", "")
        d.extra["Partition table"] = r.get("ID_PART_TABLE_TYPE", "")
        d.extra["Removable"] = "Yes" if self.src.attr(d.devpath, "removable") == "1" else "No"
        rot = self.src.attr(d.devpath, "queue/rotational")
        d.extra["Rotational"] = {"1": "Yes", "0": "No (solid state)"}.get(rot or "", "")

    # CPUs --------------------------------------------------------------------
    def _cpus(self):
        if self.counts_only:
            for r in self.recs:
                if r.get("SUBSYSTEM") != "cpu" or not re.fullmatch(r"/devices/system/cpu/cpu\d+", r["_P"]):
                    continue
                p = r["_P"]
                if self.src.attr(p, "online") == "0":
                    continue
                self.add(Device(p, "Processor", "processor", p, r, kind="cpu"))
            return
        info = self.src.read("/proc/cpuinfo", 1 << 21) or ""
        names, vendors = {}, {}
        cur = None
        for line in info.splitlines():
            k, _, v = line.partition(":")
            k, v = k.strip(), v.strip()
            if k == "processor":
                cur = v
            elif k == "model name" and cur is not None:
                names[cur] = re.sub(r"\s+", " ", v)
            elif k == "vendor_id" and cur is not None:
                vendors[cur] = v
        for r in self.recs:
            if r.get("SUBSYSTEM") != "cpu" or not re.fullmatch(r"/devices/system/cpu/cpu\d+", r["_P"]):
                continue
            p = r["_P"]
            n = p.rsplit("cpu", 1)[1]
            online = self.src.attr(p, "online")
            if online == "0":
                continue
            name = names.get(n) or next(iter(names.values()), "Processor")
            d = Device(p, name, "processor", p, r, kind="cpu")
            self.common(d, r)
            ven = vendors.get(n, "")
            d.manufacturer = {"AuthenticAMD": "Advanced Micro Devices", "GenuineIntel": "Intel"}.get(ven, ven)
            d.location = "Logical processor %s" % n
            d.hwids = ["ACPI\\%s_-_%s" % (ven, re.sub(r"\W+", "_", name))] if ven else []
            d.compatids = ["ACPI\\Processor"]
            d.extra["Logical processor"] = n
            core = self.src.attr(p, "topology/core_id")
            pkg = self.src.attr(p, "topology/physical_package_id")
            d.extra["Core / package"] = "core %s, package %s" % (core, pkg) if core else ""
            d.extra["Frequency driver"] = self.src.attr(p, "cpufreq/scaling_driver") or ""
            mx = self.src.attr(p, "cpufreq/cpuinfo_max_freq")
            d.extra["Maximum frequency"] = "%s MHz" % fmt.num(int(mx) // 1000) if mx and mx.isdigit() else ""
            d.parent = None
            self.add(d)

    # monitors ------------------------------------------------------------
    def _monitors(self):
        for r in self.recs:
            if r.get("SUBSYSTEM") != "drm" or r.get("DEVTYPE") != "drm_connector":
                continue
            p = r["_P"]
            if (self.src.attr(p, "status") or "") != "connected":
                continue
            if self.counts_only:
                self.add(Device(p, "Generic PnP Monitor", "monitor", p, r, kind="monitor"))
                continue
            e = parse_edid(self.src.read_bytes("/sys%s/edid" % p), self.src)
            conn = os.path.basename(p).split("-", 1)[1] if "-" in os.path.basename(p) else os.path.basename(p)
            if e:
                maker_short = short_vendor(e["maker"]) or e["code"]
                name = join_name(maker_short, e["name"]) if e["name"] else "Generic PnP Monitor"
            else:
                name = "Generic PnP Monitor"
            d = Device(p, name, "monitor", p, r, kind="monitor")
            self.common(d, r)
            d.driver = "drm (%s)" % conn
            gpu = os.path.dirname(os.path.dirname(os.path.dirname(p)))
            gdrv = self.by_path.get(gpu, {}).get("DRIVER", "")
            d.driver = gdrv or ""
            d.module = self.module_of(gpu, gdrv) if gdrv else None
            if gdrv == "nvidia":
                d.module = "nvidia_drm" if self.src.exists("/sys/module/nvidia_drm") else d.module
            d.manufacturer = (e or {}).get("maker") or "(Standard monitor types)"
            d.location = "%s connector" % conn
            if e:
                d.hwids = [e["hwid"]]
                d.compatids = ["*PNP09FF"]
                d.extra["Monitor name (EDID)"] = e["name"]
                d.extra["Manufacturer code"] = e["code"]
                d.extra["Product code"] = e["product"]
                d.extra["Serial number"] = e["serial"]
                d.extra["Manufactured"] = "week %d, %d" % (e["week"], e["year"]) if e["week"] <= 53 else str(e["year"])
                d.extra["EDID version"] = e["version"]
                if e["width_cm"]:
                    inch = ((e["width_cm"] ** 2 + e["height_cm"] ** 2) ** .5) / 2.54
                    d.extra["Screen size"] = "%d x %d cm (%s\")" % (e["width_cm"], e["height_cm"], fmt.num(inch, 1))
            d.extra["Connector"] = conn
            modes = (self.src.attr(p, "modes") or "").splitlines()
            d.extra["Preferred mode"] = modes[0] if modes else ""
            self.add(d)

    # sound -----------------------------------------------------------------
    def _sound(self):
        for r in self.recs:
            if r.get("SUBSYSTEM") != "sound" or not re.search(r"/card\d+$", r["_P"]):
                continue
            p = r["_P"]
            n = p.rsplit("card", 1)[1]
            if self.counts_only:
                d = Device(p, "Audio device", "media", p, r, kind="sound")
                d.devpath = p
                self.add(d)
                self._endpoints(n, d)
                continue
            parent = os.path.dirname(os.path.dirname(p))
            prec = self.by_path.get(parent, {})
            vendor = r.get("ID_VENDOR_FROM_DATABASE", "") or prec.get("ID_VENDOR_FROM_DATABASE", "")
            codecs = []
            for f in self.src.listdir("/proc/asound/card%s" % n):
                if f.startswith("codec#"):
                    t = self.src.read("/proc/asound/card%s/%s" % (n, f), 4096) or ""
                    m = re.search(r"^Codec:\s*(.+)$", t, re.M)
                    if m:
                        codecs.append(m.group(1).strip())
            if prec.get("SUBSYSTEM") == "pci":
                real = [c for c in codecs if "hdmi" not in c.lower() and "nvidia" not in c.lower()
                        and "ati r" not in c.lower()]
                if real:
                    name = "%s High Definition Audio" % real[0]
                else:
                    name = "%s High Definition Audio" % (short_vendor(vendor) or "High Definition")
                manuf = (real[0].split()[0] if real else vendor) or "(Generic)"
            else:
                name = decode_enc(r.get("ID_MODEL_ENC")) or self.src.read("/proc/asound/card%s/id" % n) or "Audio device"
                manuf = decode_enc(r.get("ID_VENDOR_ENC")) or vendor
                if parent and self.by_path.get(parent, {}).get("DEVTYPE") == "usb_interface":
                    parent = os.path.dirname(parent)
            d = Device(p, name, "media", p, r, kind="sound")
            self.common(d, r)
            d.devpath = p
            ctl = self.by_path.get(os.path.dirname(os.path.dirname(p)), {})
            d.driver = ctl.get("DRIVER", "") or d.driver
            d.module = self.module_of(ctl.get("_P", ""), d.driver) if d.driver else None
            d.manufacturer = manuf
            d.location = "on %s" % self.devices[ctl["_P"]].name if ctl.get("_P") in self.devices else \
                ("ALSA card %s" % n)
            d.extra["ALSA card"] = "%s (%s)" % (n, self.src.read("/proc/asound/card%s/id" % n) or "")
            d.extra["Codecs"] = ", ".join(codecs)
            d.hwids = ["SOUND\\CARD%s" % n] + (["HDAUDIO\\%s" % re.sub(r"\W+", "_", c) for c in codecs])
            self.add(d)
            self._endpoints(n, d)

    def _endpoints(self, n, card):
        """Audio inputs and outputs: the PCM devices that are really usable (an HDMI output
        only while a monitor with sound is plugged in, read from its ELD)."""
        base = "/proc/asound/card%s" % n
        eld_by_dev = {}
        for f in self.src.listdir(base):
            if f.startswith("eld#"):
                t = self.src.read("%s/%s" % (base, f), 8192) or ""
                present = re.search(r"^monitor_present\s+1", t, re.M)
                mname = re.search(r"^monitor_name\s+(.+)$", t, re.M)
                eld_by_dev[f] = (bool(present), mname.group(1).strip() if mname else "")
        hdmi_present = [v for v in eld_by_dev.values() if v[0]]
        hdmi_index = 0
        for f in self.src.listdir(base):
            m = re.fullmatch(r"pcm(\d+)([pc])", f)
            if not m:
                continue
            info = self.src.read("%s/%s/info" % (base, f), 4096) or ""
            nm = re.search(r"^name:\s*(.*)$", info, re.M)
            pname = nm.group(1).strip() if nm else f
            is_hdmi = "hdmi" in pname.lower() or "dp" in pname.lower().split()
            playback = m.group(2) == "p"
            if is_hdmi:
                if hdmi_index >= len(hdmi_present):
                    hdmi_index += 1
                    continue
                label = "%s (%s)" % (hdmi_present[hdmi_index][1] or "Digital Display", card.name)
                hdmi_index += 1
            elif playback:
                label = "%s (%s)" % ("Speakers" if "analog" in pname.lower() or card.kind == "sound" and
                                     "usb" in card.devpath else ("Digital Output" if "digital" in pname.lower()
                                                                  else "Speakers"), card.name)
            else:
                label = "%s (%s)" % ("Line In" if "alt" in pname.lower().split() else "Microphone",
                                     card.name)
            pid = "%s/pcmC%sD%s%s" % (card.devpath, n, m.group(1), m.group(2))
            d = Device(pid, label, "audioendpoint", None, {}, kind="endpoint")
            d.driver = card.driver
            d.module = card.module
            d.manufacturer = card.manufacturer
            d.location = "PCM device %s (%s), %s" % (m.group(1), pname, "playback" if playback else "capture")
            d.extra["ALSA device"] = "hw:%s,%s" % (n, m.group(1))
            d.extra["Stream"] = "playback" if playback else "capture"
            d.hwids = ["SWD\\MMDEVAPI\\hw:%s,%s%s" % (n, m.group(1), m.group(2))]
            d.conn_parent = card.id
            d.parent = card.devpath
            self.add(d)

    # network ----------------------------------------------------------------
    def _net(self):
        for r in self.recs:
            if r.get("SUBSYSTEM") != "net":
                continue
            p = r["_P"]
            ifname = r.get("INTERFACE") or os.path.basename(p)
            dev = os.path.dirname(os.path.dirname(p))
            if dev in self.devices:
                d = self.devices[dev]
                if d.category in ("system", "usbdevice", "other") and d.driver:
                    d.category = "net"
                if self.counts_only:
                    continue
                d.extra.setdefault("Network interface", ifname)
                mac = self.src.attr(p, "address")
                if mac:
                    d.extra["MAC address"] = mac
                sp = self.src.attr(p, "speed")
                if sp and sp.lstrip("-").isdigit() and int(sp) > 0:
                    d.extra["Link speed"] = "%s Mbit/s" % fmt.num(int(sp))
                d.extra["Link state"] = self.src.attr(p, "operstate") or ""
                continue
            if p.startswith("/devices/virtual/"):
                if self.counts_only:
                    d = Device(p, ifname, "net", p, r, kind="net")
                    d.hidden = True
                    self.add(d)
                    continue
                if ifname == "lo":
                    name = "Loopback adapter (lo)"
                else:
                    kind = r.get("ID_NET_DRIVER") or r.get("DEVTYPE") or "virtual"
                    name = "%s virtual adapter (%s)" % (kind.capitalize(), ifname)
                d = Device(p, name, "net", p, r, kind="net")
                self.common(d, r)
                d.manufacturer = "(Linux kernel)"
                d.hidden = True
                d.extra["Network interface"] = ifname
                self.add(d)

    # the rest -----------------------------------------------------------
    def _misc(self):
        # ports
        for r in self.recs:
            if r.get("SUBSYSTEM") != "tty":
                continue
            p = r["_P"]
            n = os.path.basename(p)
            if re.fullmatch(r"ttyS\d+", n):
                if (self.src.attr(p, "type") or "0") == "0":
                    continue
                name = "Communications Port (%s)" % n
            elif re.fullmatch(r"tty(USB|ACM)\d+", n):
                name = "USB Serial Device (%s)" % n
            else:
                continue
            dev = os.path.dirname(os.path.dirname(p))
            d = Device(p, name, "ports", p, r, kind="tty")
            self.common(d, r)
            drp = dev if n.startswith("ttyS") else dev
            d.driver = self.by_path.get(drp, {}).get("DRIVER", "") or self.src.link_name("/sys%s/driver" % drp)
            d.module = self.module_of(drp, d.driver)
            d.manufacturer = "(Standard port types)"
            d.extra["Device name"] = r.get("DEVNAME", "")
            self.add(d)
        for r in self.recs:
            if r.get("SUBSYSTEM") == "parport" and re.search(r"/parport\d+$", r["_P"]):
                n = os.path.basename(r["_P"])
                d = Device(r["_P"], "Printer Port (%s)" % n, "ports", r["_P"], r, kind="parport")
                self.common(d, r)
                d.manufacturer = "(Standard port types)"
                self.add(d)
        # TPM
        for r in self.recs:
            if r.get("SUBSYSTEM") == "tpm" and re.search(r"/tpm\d+$", r["_P"]):
                p = r["_P"]
                major = self.src.attr(p, "tpm_version_major") or "2"
                d = Device(p, "Trusted Platform Module %s.0" % major, "security", p, r, kind="tpm")
                self.common(d, r)
                parent = os.path.dirname(os.path.dirname(p))
                d.driver = self.by_path.get(parent, {}).get("DRIVER", "") or "tpm"
                d.module = self.module_of(parent, d.driver)
                d.manufacturer = "(Standard)"
                self.add(d)
        # batteries
        bats = []
        for r in self.recs:
            if r.get("SUBSYSTEM") != "power_supply":
                continue
            p = r["_P"]
            typ = r.get("POWER_SUPPLY_TYPE") or self.src.attr(p, "type") or ""
            scope = r.get("POWER_SUPPLY_SCOPE") or self.src.attr(p, "scope") or ""
            if scope.lower() == "device":
                continue
            if typ == "Battery":
                model = r.get("POWER_SUPPLY_MODEL_NAME") or self.src.attr(p, "model_name") or ""
                name = "ACPI-Compliant Control Method Battery" + (" (%s)" % model if model else "")
                bats.append((p, r, name))
            elif typ == "Mains":
                bats.append((p, r, "AC Adapter"))
        if any("Battery" in b[2] for b in bats):
            for p, r, name in bats:
                d = Device(p, name, "battery", p, r, kind="power")
                self.common(d, r)
                parent = os.path.dirname(os.path.dirname(p))
                d.driver = self.by_path.get(parent, {}).get("DRIVER", "") or "battery"
                d.module = self.module_of(parent, d.driver)
                d.manufacturer = r.get("POWER_SUPPLY_MANUFACTURER", "") or "(Standard system devices)"
                cap = r.get("POWER_SUPPLY_CAPACITY") or self.src.attr(p, "capacity")
                if cap:
                    d.extra["Charge"] = fmt.percent(int(cap)) if str(cap).isdigit() else cap
                self.add(d)
        # bluetooth adapters
        for r in self.recs:
            if r.get("SUBSYSTEM") == "bluetooth" and re.search(r"/hci\d+$", r["_P"]):
                p = r["_P"]
                if self.counts_only:
                    self.add(Device(p, "Bluetooth Adapter", "bluetooth", p, r, kind="bt"))
                    continue
                usbif = os.path.dirname(os.path.dirname(p))
                usbdev = os.path.dirname(usbif)
                name, vendor = self.usb_name(self.by_path.get(usbdev, {"_P": usbdev}))
                d = Device(p, "%s Bluetooth Adapter" % name if "bluetooth" not in name.lower() else name,
                           "bluetooth", p, r, kind="bt")
                self.common(d, r)
                d.driver = self.by_path.get(usbif, {}).get("DRIVER", "") or "btusb"
                d.module = self.module_of(usbif, d.driver)
                d.manufacturer = vendor
                d.extra["Bluetooth address"] = self.src.attr(p, "address") or ""
                self.add(d)
        # cameras
        for r in self.recs:
            if r.get("SUBSYSTEM") != "video4linux" or not re.search(r"/video\d+$", r["_P"]):
                continue
            caps = r.get("ID_V4L_CAPABILITIES", "")
            if "capture" not in caps:
                continue
            p = r["_P"]
            idx = self.src.attr(p, "index")
            if idx not in (None, "0"):
                continue
            name = self.src.attr(p, "name") or decode_enc(r.get("ID_MODEL_ENC")) or "Camera"
            d = Device(p, name, "camera", p, r, kind="v4l")
            self.common(d, r)
            usbif = os.path.dirname(os.path.dirname(p))
            d.driver = self.by_path.get(usbif, {}).get("DRIVER", "") or "uvcvideo"
            d.module = self.module_of(usbif, d.driver)
            d.manufacturer = decode_enc(r.get("ID_VENDOR_ENC")) or r.get("ID_VENDOR_FROM_DATABASE", "")
            d.extra["Device name"] = r.get("DEVNAME", "")
            self.add(d)
        # print queues
        for i, q in enumerate(self.src.printers()):
            d = Device("printqueue:%s" % q, q, "printqueue", kind="printqueue")
            d.manufacturer = "CUPS"
            d.location = "Print queue"
            d.driver = "cups"
            d.conn_parent = "computer"
            d.hwids = ["PRINTENUM\\%s" % q]
            self.add(d)

    # by connection -------------------------------------------------------
    def _connections(self):
        for d in self.devices.values():
            if d.id == "computer" or d.conn_parent:
                continue
            p = d.parent if d.parent is not None else (os.path.dirname(d.devpath) if d.devpath else None)
            found = None
            while p and p not in ("/", "/devices"):
                if p in self.aliases and self.aliases[p] != d.id:
                    found = self.aliases[p]
                    break
                if p in self.devices and p != d.id:
                    found = p
                    break
                p = os.path.dirname(p)
            d.conn_parent = found or "computer"

    # ------------------------------------------------------------------ queries
    def visible(self, show_hidden=False):
        return [d for d in self.devices.values() if show_hidden or not d.hidden]

    def categories(self, show_hidden=False):
        """{category key: [devices]} without empty ones."""
        out = {}
        for d in self.visible(show_hidden):
            out.setdefault(d.category, []).append(d)
        for v in out.values():
            v.sort(key=lambda d: (d.name.lower(), d.id))
        return out

    def counts(self, show_hidden=False):
        cats = self.categories(show_hidden)
        return {"devices": sum(len(v) for v in cats.values()), "categories": len(cats),
                "problems": sum(1 for d in self.visible(show_hidden) if d.problem),
                "by_category": {CATEGORIES.get(k, k): len(v) for k, v in sorted(
                    cats.items(), key=lambda kv: CATEGORIES.get(kv[0], kv[0]).lower())}}

    def shown_parent(self, d, show_hidden=False):
        """The connection parent as the tree shows it: hidden devices in between are skipped."""
        p = self.devices.get(d.conn_parent)
        n = 0
        while p is not None and p.hidden and not show_hidden and p.id != "computer" and n < 64:
            p = self.devices.get(p.conn_parent)
            n += 1
        return p.id if p is not None else ("computer" if d.id != "computer" else None)

    def children(self, dev_id, show_hidden=False):
        out = [d for d in self.visible(show_hidden)
               if d.id != dev_id and d.id != "computer" and self.shown_parent(d, show_hidden) == dev_id]
        out.sort(key=lambda d: (d.name.lower(), d.id))
        return out

    def find(self, text):
        """A device by sysfs path (with or without /sys) or by name (exact, then part)."""
        t = (text or "").strip()
        if not t:
            return None
        p = t[4:] if t.startswith("/sys/") else t
        if p in self.devices:
            return self.devices[p]
        try:
            real = os.path.realpath(self.src.path(t if t.startswith("/sys") else "/sys" + t))
            base = self.src.path("/sys")
            if real.startswith(base):
                rp = real[len(base):]
                while rp and rp != "/":
                    if rp in self.devices:
                        return self.devices[rp]
                    rp = os.path.dirname(rp)
        except OSError:
            pass
        low = t.lower()
        for d in sorted(self.devices.values(), key=lambda d: (d.hidden, d.name)):
            if d.name.lower() == low:
                return d
        for d in sorted(self.devices.values(), key=lambda d: (d.hidden, d.name)):
            if low in d.name.lower():
                return d
        return None

    def resources_by_type(self, show_hidden=False):
        """{type: [(range text, device)]} sorted for the 'Resources by type' view."""
        out = {}
        for d in self.visible(show_hidden):
            for kind, text in d.resources:
                out.setdefault(kind, []).append((text, d))
        for k in out:
            out[k].sort(key=lambda x: (_range_key(x[0]), x[1].name))
        return out

    def snapshot(self, show_hidden=True):
        """What a hot-plug refresh compares: the set of (id, name, category, problem)."""
        return frozenset((d.id, d.name, d.category, d.problem, d.hidden) for d in self.devices.values())


def _range_key(text):
    m = re.search(r"\((\d+)\)|([0-9A-F]{4,})", text)
    if not m:
        return 0
    return int(m.group(1)) if m.group(1) else int(m.group(2), 16)


# ------------------------------------------------------------------ details (lazy)
def driver_info(scan, dev):
    """Driver tab facts: provider, date, version, signer, files. Read lazily (modinfo)."""
    src = scan.src
    out = {"name": dev.driver or "", "module": dev.module or "", "provider": "", "date": "",
           "version": "", "signer": "", "files": [], "description": "", "license": "",
           "builtin": False, "none": False}
    if not dev.driver and not dev.module:
        out["none"] = True
        return out
    mod = dev.module
    rel = src.kernel_release()
    if not mod:
        # a built-in driver: part of the kernel image
        out["builtin"] = True
        out["provider"] = "The Linux kernel"
        out["version"] = rel
        out["files"] = [("/boot/vmlinuz-%s" % rel, "kernel image (driver %s is built in)" % dev.driver)]
        st = _stat(src, "/boot/vmlinuz-%s" % rel)
        out["date"] = _date(st)
        return out
    info = src.modinfo(mod)
    fn = (info.get("filename") or [""])[0]
    if fn == "(builtin)" or not fn:
        out["builtin"] = True
        fn = "/boot/vmlinuz-%s" % rel
    ver = (info.get("version") or [""])[0] or (src.read("/sys/module/%s/version" % mod) or "")
    out["version"] = ver or rel
    out["description"] = (info.get("description") or [""])[0]
    out["license"] = (info.get("license") or [""])[0]
    author = (info.get("author") or [""])
    intree = (info.get("intree") or [""])[0] == "Y"
    if intree:
        out["provider"] = "The Linux kernel"
    else:
        out["provider"] = _provider_from(author, fn)
    out["signer"] = (info.get("signer") or [""])[0]
    st = _stat(src, fn)
    out["date"] = _date(st)
    files = [(fn, out["description"] or mod)]
    for dep in (info.get("depends") or [""])[0].split(","):
        dep = dep.strip()
        if dep:
            di = src.modinfo(dep)
            dfn = (di.get("filename") or [""])[0]
            if dfn:
                files.append((dfn, (di.get("description") or [dep])[0]))
    out["files"] = files
    out["srcversion"] = (info.get("srcversion") or [""])[0]
    out["info"] = info
    return out


def _provider_from(authors, fn):
    a = " ".join(authors)
    if "nvidia" in (a + fn).lower():
        return "NVIDIA Corporation"
    first = authors[0] if authors and authors[0] else ""
    return re.sub(r"\s*<[^>]*>", "", first).strip() or "Out-of-tree module"


def _stat(src, p):
    try:
        return os.stat(src.path(p))
    except OSError:
        return None


def _date(st):
    """A file's date in the user's date format (Region page): the Driver Date."""
    return fmt.date(st.st_mtime) if st else ""


def dmi_date(text):
    """The DMI table writes MM/DD/YYYY; shown in the user's date format."""
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", (text or "").strip())
    if not m:
        return text or ""
    try:
        return fmt.date(datetime.date(int(m.group(3)), int(m.group(1)), int(m.group(2))))
    except ValueError:
        return text


def log_time(iso):
    """'2026-11-15T10:00:01+0200' (journalctl short-iso) -> date and time with seconds in the
    user's format; the text as it is when it cannot be read."""
    try:
        t = datetime.datetime.strptime(iso, "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return iso
    return "%s %s" % (fmt.date(t), fmt.time(t, long=True))


def events_pattern(dev):
    """A kernel log pattern for this device, or None."""
    p = dev.devpath or ""
    b = os.path.basename(p)
    if dev.kind == "pci":
        return re.escape(b)
    if dev.kind in ("usb", "usbif"):
        port = b.split(":")[0]
        return r"usb %s:" % re.escape(port)
    if dev.kind == "block":
        return r"\b%s\b" % re.escape(b)
    if dev.kind == "input":
        name = dev.extra.get("Input device name", "")
        return re.escape("input: %s" % name) if name else None
    if dev.kind == "hid":
        return re.escape(b)
    if dev.kind == "monitor":
        return None
    if dev.kind == "net":
        return r"\b%s\b" % re.escape(dev.extra.get("Network interface", b))
    return None


def details(scan, dev):
    """The Details tab: [(property name, [values])] in the familiar order, then the rest."""
    src = scan.src
    pr = dev.props
    rows = [("Device description", [dev.name])]
    if dev.hwids:
        rows.append(("Hardware Ids", list(dev.hwids)))
    if dev.compatids:
        rows.append(("Compatible Ids", list(dev.compatids)))
    rows.append(("Class", [dev.category_name]))
    rows.append(("Manufacturer", [dev.manufacturer]))
    if dev.devpath:
        rows.append(("Device instance path", [dev.devpath]))
        rows.append(("Sysfs path", ["/sys" + dev.devpath]))
    if pr.get("DEVNAME"):
        rows.append(("Physical device object name", [pr["DEVNAME"]]))
    if dev.location:
        rows.append(("Location information", [dev.location]))
    if pr.get("ID_PATH"):
        rows.append(("Location paths", [pr["ID_PATH"]]))
    rows.append(("Driver", [dev.driver or "(none)"]))
    if dev.module:
        rows.append(("Kernel module", [dev.module]))
    if dev.subsystem:
        rows.append(("Bus / subsystem", [dev.subsystem]))
    if pr.get("MODALIAS"):
        rows.append(("Modalias", [pr["MODALIAS"]]))
    if dev.devpath:
        ps = src.attr(dev.devpath, "power_state")
        rt = src.attr(dev.devpath, "power/runtime_status")
        ctl = src.attr(dev.devpath, "power/control")
        vals = []
        if ps:
            vals.append("Current power state: %s" % ps)
        if rt:
            vals.append("Runtime status: %s" % rt)
        if ctl:
            vals.append("Power control: %s" % ctl)
        if vals:
            rows.append(("Power data", vals))
    rows.append(("Status", [dev.status_text]))
    if dev.problem:
        rows.append(("Problem code", ["%d" % dev.problem[0]]))
    parent = scan.devices.get(dev.conn_parent)
    if parent:
        rows.append(("Parent", ["%s  (%s)" % (parent.name, parent.devpath or parent.id)]))
    kids = scan.children(dev.id, True)
    if kids:
        rows.append(("Children", ["%s  (%s)" % (k.name, k.devpath or k.id) for k in kids]))
    if parent:
        sib = [s for s in scan.children(parent.id, True) if s.id != dev.id]
        if sib:
            rows.append(("Siblings", ["%s  (%s)" % (s.name, s.devpath or s.id) for s in sib]))
    for k, v in dev.extra.items():
        if v:
            rows.append((k, [v] if isinstance(v, str) else list(v)))
    if pr:
        rows.append(("All udev properties", ["%s=%s" % (k, v) for k, v in sorted(pr.items())
                                             if not k.startswith("_")]))
    return rows


def scan(root=None, counts_only=False):
    return Scan(Source(root), counts_only=counts_only)


if __name__ == "__main__":
    import json
    roots = [a for a in sys.argv[1:] if not a.startswith("--")]
    s = scan(roots[0] if roots else None)
    cats = s.categories("--hidden" in sys.argv)
    for k in sorted(cats, key=lambda k: CATEGORIES.get(k, k).lower()):
        print(CATEGORIES.get(k, k))
        for d in cats[k]:
            print("    %s%s   [%s] drv=%s mod=%s" % ("! " if d.problem else "", d.name, d.id, d.driver, d.module))
    print(json.dumps(s.counts(), indent=1), "%.0f ms" % (s.elapsed * 1000))
