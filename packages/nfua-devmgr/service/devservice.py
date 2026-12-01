#!/usr/bin/python3 -I
"""nfua-devmgr root helper: Enable device / Disable device for Device Manager.

A system D-Bus service (io.github.nfuaos.DevMgr1), bus-activated as root, standard library + gi only.
install.py (run by the user) copies this file and its minimal `nfua_common.automation` bundle to
/usr/local/libexec/nfua-devmgr/; the nfua-devmgr package installs the same helper as
/usr/libexec/nfua/nfua-devmgr-helper (using `/usr/lib/python3/dist-packages/nfua_common`; the udev
rules name the copy that wrote them). Root never runs code from the user's home. It exits after 60 s idle (never while a keep-or-revert
countdown runs).

How a device is disabled, per bus (typed requests only: a sysfs device path, on/off, options):
  usb            authorized = 0 / 1 (the kernel deconfigures the device, its drivers let go)
  pci            the driver's unbind file; enable = the slot written to /sys/bus/pci/drivers_probe
  serio          drvctl = none / rescan
  hid, platform, pnp, i2c, hdaudio
                 the driver's unbind file; enable = the recorded driver's bind file
A device with no driver bound has nothing to disable.

Persistence (a disabled device stays disabled after a restart): one udev rule per device in
/etc/udev/rules.d/61-nfua-devmgr-disabled.rules (USB: authorized=0 on add; the others: this helper's
--boot-apply on add / bind). Booting with the kernel parameter nfua_devmgr.safe (or nfua-devmgr.safe,
or the legacy safe-mode word) skips them all.
State: /var/lib/nfua-devmgr/disabled.json (world-readable), changes.log.

The old bus name, object path, interface and polkit action ids from before the rename are retired
(audit H-02, 2026-11-26): the helper owns and answers only io.github.nfuaos.DevMgr1 and asks polkit
only for the io.github.nfuaos.devmgr.* ids (install.py --retire-old-names removes the old bus files).
Still honoured: the old boot word (the user's recovery path), and the old state folder when there
is no new one yet: `--migrate` (run by install.py --helper) copies it to the new folder and rewrites
an old rules file under the new name.

Hard blocks (refused here as well as greyed in the window): the device that drives the screen, every
device that holds /, /boot, /home, /usr, /var or active swap, everything those are connected through,
PCI bridges / host bridges / the IOMMU, processors, memory and ACPI core devices.
Keyboard / mouse: the disable is kept only when the window confirms within the countdown
(KeepChange from the same caller); with no answer the helper enables the device again by itself.

Two gates before polkit: a change from an automation session is refused; polkit's
io.github.nfuaos.devmgr.change (auth_admin, every time) then asks for the password.

    nfua-devmgr-helper                     the D-Bus service (started by the system bus)
    nfua-devmgr-helper --boot-apply DEVPATH   udev: disable this device again (no-op when not listed)
    nfua-devmgr-helper --enable-all        install.py --undo: every listed device enabled, rules removed
    nfua-devmgr-helper --migrate           install.py --helper: the old state and rules under the new names
"""

import json
import os
import re
import sys
import threading
import time

VERSION = "1.0"
BUS_NAME = "io.github.nfuaos.DevMgr1"
OBJ = "/io/github/nfuaos/DevMgr1"
IFACE = "io.github.nfuaos.DevMgr1"
ERR = "io.github.nfuaos.DevMgr1.Error."
ACTION_READ = "io.github.nfuaos.devmgr.read"
ACTION_CHANGE = "io.github.nfuaos.devmgr.change"
LOCAL_HELPER = "/usr/local/libexec/nfua-devmgr/nfua-devmgr-helper"   # install.py --helper (this PC)
PACKAGED_HELPER = "/usr/libexec/nfua/nfua-devmgr-helper"           # the nfua-devmgr package (plan 3.3)


def own_path(path=None):
    """The helper path the udev rules run: the package's when this file IS the package's copy, else the
    user install's /usr/local copy (also for every import of the repo's or the package's service/ file)."""
    p = os.path.realpath(path or __file__)
    return PACKAGED_HELPER if p == PACKAGED_HELPER else LOCAL_HELPER


HELPER = own_path()
RULES = "/etc/udev/rules.d/61-nfua-devmgr-disabled.rules"
STATE_DIR = "/var/lib/nfua-devmgr"
SAFE_WORD = "nfua_devmgr.safe"
def _legacy_names():
    try:
        from nfua_common import apps as _apps, legacy as _legacy
    except ImportError:
        return "", ""
    prefix = (_legacy.old("name", "io.github.nfuaos") or [""])[0]
    app = (_apps.names("nfua-devmgr", "folder")[1:] or [""])[0]
    return prefix, app


def _load_automation():
    try:
        from nfua_common import automation
        return automation
    except (ImportError, OSError, ValueError, SyntaxError):
        here = os.path.dirname(os.path.realpath(__file__))
        if (os.path.isfile(os.path.join(here, "nfua_common", "__init__.py"))
                and os.path.isfile(os.path.join(here, "nfua_common", "automation.py"))):
            if here not in sys.path:
                sys.path.insert(0, here)
            try:
                from nfua_common import automation
                return automation
            except (ImportError, OSError, ValueError, SyntaxError):
                pass
        return None


_automation = _load_automation()

# The names before the rename. The old bus name and polkit ids are RETIRED (H-02): the helper
# never owns or answers them; they stay here only so install.py can find (--retire-old-names) and
# put back (--undo) the old files. The old boot word is the user's recovery path: still honoured
# while an old rules file or an old boot entry may use it; the old state folder is still read.
OLD_PREFIX, OLD_APP = _legacy_names()
OLD_BUS_NAME = (OLD_PREFIX + ".DevMgr1") if OLD_PREFIX else ""
OLD_HELPER = ("/usr/local/libexec/%s/%s-helper" % (OLD_APP, OLD_APP)) if OLD_APP else ""
OLD_RULES = ("/etc/udev/rules.d/61-%s-disabled.rules" % OLD_APP) if OLD_APP else ""
OLD_STATE_DIR = ("/var/lib/" + OLD_APP) if OLD_APP else ""
OLD_SAFE_WORD = (OLD_APP + ".safe") if OLD_APP else ""
SAFE_WORD_DASH = "nfua-devmgr.safe"      # the app's own spelling, accepted too (rebrand phase 4 wave 3)
SAFE_WORDS = tuple(w for w in (SAFE_WORD, SAFE_WORD_DASH, OLD_SAFE_WORD) if w)
NAMES = ((BUS_NAME, OBJ, IFACE, ERR),)    # bus name, path, interface, error: the new names only (H-02)
IDLE_SECONDS = 60
MAX_CALLS = 16          # calls worked on at once; one more is answered Busy at once (no thread per call)
MAX_DEPTH = _automation.MAX_DEPTH if _automation is not None else 128
REVERT_SECONDS = 15
MAX_REVERT = 120

XML = """
<node>
 <interface name="%s">
  <method name="GetState"><arg type="s" name="state" direction="out"/></method>
  <method name="SetDeviceEnabled"><arg type="s" name="devpath" direction="in"/><arg type="b" name="enabled" direction="in"/>
   <arg type="a{sv}" name="options" direction="in"/><arg type="s" name="token" direction="out"/></method>
  <method name="KeepChange"><arg type="s" name="token" direction="in"/></method>
  <method name="RevertNow"><arg type="s" name="token" direction="in"/></method>
  <method name="ApplyDriverSwitch"><arg type="s" name="to_family" direction="in"/>
   <arg type="a{sv}" name="options" direction="in"/><arg type="s" name="result" direction="out"/></method>
  <signal name="Changed"><arg type="s" name="what"/></signal>
 </interface>
</node>
"""

AGENT_WORDS = ("changes are refused from an automation session (process %s); "
               "open Device Manager from the Start menu or the Run box to enable or disable a device")
METHOD_ACTIONS = {"GetState": ACTION_READ, "SetDeviceEnabled": ACTION_CHANGE,
                  "KeepChange": None, "RevertNow": None,          # None: only the caller of the change
                  "ApplyDriverSwitch": ACTION_CHANGE}
BACKUP_DIR = "/var/backups/nfua-devmgr"
HYBRID_XCONF = "/etc/X11/xorg.conf.d/31-nfua-hybrid-gpu-sleep.conf"
HYBRID_XCONF_MARKER = "# nfua-hwsetup, hybrid GPU sleep"
HYBRID_XCONF_BACKUP = BACKUP_DIR + "/31-nfua-hybrid-gpu-sleep.conf"
POWER_LIMIT_UNIT = "gpu-power-limit.service"
POWER_LIMIT_PATH = "/etc/systemd/system/" + POWER_LIMIT_UNIT
POWER_LIMIT_WANTS = "/etc/systemd/system/multi-user.target.wants/" + POWER_LIMIT_UNIT
POWER_LIMIT_BACKUP = BACKUP_DIR + "/" + POWER_LIMIT_UNIT
POWER_LIMIT_STATE = BACKUP_DIR + "/gpu-power-limit.json"
WANTS_SYMLINK_RE = re.compile(r"^/etc/systemd/system/[A-Za-z0-9_.@-]+\.wants/gpu-power-limit\.service$")
IGPU_DRIVERS = ("i915", "xe", "amdgpu")
SYSTEM_MOUNTS = ("/", "/boot", "/boot/efi", "/home", "/usr", "/var")
GENERIC_BUSES = ("hid", "platform", "pnp", "i2c", "hdaudio")
CORE_BUSES = ("cpu", "memory", "node", "acpi", "machinecheck", "event_source", "clockevents", "clocksource",
              "container", "workqueue", "nvmem", "soc", "virtual", "msr", "cpuid")
DEVPATH_RE = re.compile(r"^/devices(/[A-Za-z0-9:._+@-]+)+$")
NO_DRIVER = "This device has no driver loaded, so there is nothing to disable."


class Invalid(Exception):
    """A request that is not allowed (D-Bus error ...Error.Invalid)."""


class Blocked(Exception):
    """A hard-blocked device (D-Bus error ...Error.Blocked)."""


class Failed(Exception):
    """The kernel refused (D-Bus error ...Error.Failed)."""


# --------------------------------------------------------------------------- where things are
class Paths:
    """Everything under one root: "/" for real, a stand-in folder for the tests."""

    def __init__(self, root="/", rules=None, state_dir=None):
        self.root = os.path.abspath(root)
        self.rules = rules or self.at(RULES)
        self.state_dir = state_dir or self.at(STATE_DIR)
        self.old_rules = self.at(OLD_RULES) if OLD_RULES else ""
        self.old_state_dir = self.at(OLD_STATE_DIR) if OLD_STATE_DIR else ""

    def at(self, p):
        return os.path.join(self.root, p.lstrip("/")) if self.root != "/" else p

    def sys(self, p=""):
        return self.at("/sys/" + p.lstrip("/"))

    @property
    def state_file(self):
        return os.path.join(self.state_dir, "disabled.json")

    @property
    def log_file(self):
        return os.path.join(self.state_dir, "changes.log")

    @property
    def old_state_file(self):
        return os.path.join(self.old_state_dir, "disabled.json") if self.old_state_dir else ""

    def readable_state_file(self):
        """The state to read: the new file, else (before --migrate) the old one."""
        if not os.path.exists(self.state_file) and self.old_state_file and os.path.exists(self.old_state_file):
            return self.old_state_file
        return self.state_file


def read(path, limit=65536):
    try:
        with open(path, "rb") as f:
            return f.read(limit).decode("utf-8", "replace").strip()
    except OSError:
        return None


def listdir(path):
    try:
        return sorted(os.listdir(path))
    except OSError:
        return []


def _atomic_write_bytes(path, data, mode=0o644, dir_mode=0o755):
    parent = os.path.dirname(path)
    os.makedirs(parent, mode=dir_mode, exist_ok=True)
    if dir_mode == 0o700:
        os.chmod(parent, 0o700)
    tmp = "%s.tmp-%d-%s" % (path, os.getpid(), os.urandom(4).hex())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write(path, text, mode=0o644, dir_mode=0o755):
    _atomic_write_bytes(path, text.encode("utf-8"), mode=mode, dir_mode=dir_mode)


def _copy_file(src, dst, mode=0o644, dir_mode=0o755):
    """Copy regular file SRC (without following symlinks) atomically with fsync to DST."""
    fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        with os.fdopen(fd, "rb") as f:
            data = f.read()
    except Exception:
        raise
    _atomic_write_bytes(dst, data, mode=mode, dir_mode=dir_mode)


def _move_file(src, dst, mode=0o644, dir_mode=0o755):
    """Move a regular file SRC to DST atomically across filesystems."""
    _copy_file(src, dst, mode=mode, dir_mode=dir_mode)
    os.unlink(src)


class KernelWriter:
    """The one place a sysfs file is written (tests put a stand-in kernel here)."""

    def write(self, path, value):
        try:
            with open(path, "w") as f:
                f.write(value)
        except OSError as e:
            raise Failed("%s: %s" % (path, e.strerror or e))


# --------------------------------------------------------------------------- the machine
class Machine:
    """What the decision needs, read from sysfs, /proc and the udev database (all world-readable,
    so the window reads the same facts the root helper re-checks)."""

    def __init__(self, paths=None):
        self.p = paths or Paths()

    # ---- sysfs basics
    def real(self, devpath):
        return os.path.realpath(self.p.sys(devpath))

    def rel(self, real):
        base = os.path.realpath(self.p.sys())
        if real == base or not real.startswith(base + os.sep):
            return None
        return real[len(base):]

    def norm(self, devpath):
        """A request's device path checked and made canonical ("/devices/..."), else Invalid."""
        if not isinstance(devpath, str):
            raise Invalid("a device path is text")
        d = devpath[4:] if devpath.startswith("/sys/") else devpath
        if not DEVPATH_RE.match(d) or "/../" in d + "/" or "/./" in d + "/" or len(d) > 1024:
            raise Invalid("not a device path under /sys/devices: %r" % devpath[:200])
        real = self.real(d)
        r = self.rel(real)
        if not r or not r.startswith("/devices/") or not os.path.isdir(real):
            raise Invalid("no such device: %s" % d)
        return r

    def attr(self, devpath, name):
        return read(os.path.join(self.p.sys(devpath), name))

    def link(self, devpath, name):
        try:
            return os.path.basename(os.readlink(os.path.join(self.p.sys(devpath), name)))
        except OSError:
            return ""

    def bus(self, devpath):
        return self.link(devpath, "subsystem")

    def driver(self, devpath):
        return self.link(devpath, "driver")

    def kernel(self, devpath):
        return os.path.basename(devpath)

    def class_devices(self, cls):
        """[(name, devpath of the class device itself)] for /sys/class/<cls>/*."""
        out = []
        base = self.p.sys("class/" + cls)
        for n in listdir(base):
            r = self.rel(os.path.realpath(os.path.join(base, n)))
            if r:
                out.append((n, r))
        return out

    def parent_device(self, devpath):
        """The device a class device belongs to (its 'device' link), else its folder's parent."""
        r = self.rel(os.path.realpath(os.path.join(self.p.sys(devpath), "device")))
        if r and r != devpath:
            return r
        up = os.path.dirname(devpath)
        return os.path.dirname(up) if os.path.basename(up) in ("drm", "sound", "net", "input", "block") else up

    # ---- facts
    def mounts(self):
        """[(mountpoint, 'maj:min', source)] from mountinfo."""
        out = []
        text = read(self.p.at("/proc/self/mountinfo"), 1 << 20) or ""
        for line in text.splitlines():
            f = line.split()
            if len(f) < 10 or "-" not in f:
                continue
            i = f.index("-")
            mp = f[4].replace("\\040", " ")
            out.append((mp, f[2], f[i + 2] if len(f) > i + 2 else ""))
        return out

    def mounts_full(self):
        """[(mountpoint, 'maj:min', source, fstype)]."""
        out = []
        text = read(self.p.at("/proc/self/mountinfo"), 1 << 20) or ""
        for line in text.splitlines():
            f = line.split()
            if len(f) < 10 or "-" not in f:
                continue
            i = f.index("-")
            out.append((f[4].replace("\\040", " "), f[2], f[i + 2] if len(f) > i + 2 else "",
                        f[i + 1] if len(f) > i + 1 else ""))
        return out

    def storage_mounts(self, devpath):
        """[{mp, src, block}]: data filesystems on disks connected through this device."""
        out = []
        for mp, mm, src, _fs in self.mounts_full():
            if mp in SYSTEM_MOUNTS:
                continue
            d = self.block_device(mm)
            if d and (d == devpath or d.startswith(devpath + "/")):
                out.append({"mp": mp, "src": src, "block": d})
        return out

    def net_mounts(self):
        """[{mp, src}]: network filesystems (they hang without the network)."""
        return [{"mp": mp, "src": src} for mp, _mm, src, fs in self.mounts_full()
                if fs in ("cifs", "smb3", "nfs", "nfs4", "sshfs", "fuse.sshfs")]

    def holders(self, mp):
        """['name (pid)'] of processes with a file or folder open under mp (root sees all)."""
        out = []
        pre = mp.rstrip("/") + "/"
        proc = self.p.at("/proc")
        for pid in listdir(proc):
            if not pid.isdigit():
                continue
            hit = False
            links = [os.path.join(proc, pid, "cwd"), os.path.join(proc, pid, "root")]
            links += [os.path.join(proc, pid, "fd", n) for n in listdir(os.path.join(proc, pid, "fd"))]
            for ln in links:
                try:
                    tgt = os.readlink(ln)
                except OSError:
                    continue
                if tgt == mp or tgt.startswith(pre):
                    hit = True
                    break
            if hit:
                name = read(os.path.join(proc, pid, "comm")) or "?"
                out.append("%s (%s)" % (name, pid))
        return out[:8]

    def block_device(self, majmin):
        r = self.rel(os.path.realpath(self.p.sys("dev/block/" + majmin)))
        return r if r and r.startswith("/devices/") and "/virtual/" not in r else None

    def swaps(self):
        """Device paths that carry active swap (a swap file counts as the device of its filesystem)."""
        out = []
        mounts = self.mounts()
        for line in (read(self.p.at("/proc/swaps")) or "").splitlines()[1:]:
            name = line.split()[0] if line.split() else ""
            if not name:
                continue
            if line.split()[1:2] == ["partition"]:
                for cls_name, d in self.class_devices("block"):
                    if "/dev/" + cls_name == name and "/virtual/" not in d:
                        out.append((d, name))
                continue
            best = None
            for mp, mm, _src in mounts:
                if name == mp or name.startswith(mp.rstrip("/") + "/"):
                    if best is None or len(mp) > len(best[0]):
                        best = (mp, mm)
            if best:
                d = self.block_device(best[1])
                if d:
                    out.append((d, name))
        return out

    def critical(self):
        """[(devpath, reason)]: devices whose loss instantly breaks the session."""
        out = []
        for mp, mm, src in self.mounts():
            if mp in SYSTEM_MOUNTS:
                d = self.block_device(mm)
                if d:
                    out.append((d, "it holds %s (%s)" % ("the system drive /" if mp == "/" else mp, src)))
        for d, name in self.swaps():
            out.append((d, "it holds the active swap %s" % name))
        seen = set()
        for name, d in self.class_devices("drm"):
            if "-" in name and self.attr(d, "status") == "connected":
                card = os.path.dirname(d)
                gpu = self.parent_device(card)
                if gpu not in seen:
                    seen.add(gpu)
                    out.append((gpu, "it drives the screen (the X display runs on it)"))
        for name in listdir(self.p.sys("bus/pci/devices")):
            d = self.rel(os.path.realpath(self.p.sys("bus/pci/devices/" + name)))
            if d and d not in seen and self.attr(d, "boot_vga") == "1" and self.driver(d):
                seen.add(d)
                out.append((d, "it drives the screen (the X display runs on it)"))
        return out

    def udev_props(self, key):
        out = {}
        for line in (read(self.p.at("/run/udev/data/" + key)) or "").splitlines():
            if line.startswith("E:") and "=" in line:
                k, v = line[2:].split("=", 1)
                out[k] = v
        return out

    def inputs(self):
        """[(devpath of the input node, 'keyboard'|'mouse', name)]."""
        out = []
        for name, d in self.class_devices("input"):
            if not name.startswith("input"):
                continue
            pr = self.udev_props("+input:" + name)
            nm = (self.attr(d, "name") or name).strip('"')
            if pr.get("ID_INPUT_KEYBOARD") == "1":
                out.append((d, "keyboard", nm))
            if pr.get("ID_INPUT_MOUSE") == "1" or pr.get("ID_INPUT_TOUCHPAD") == "1":
                out.append((d, "mouse", nm))
        return out

    def default_ifaces(self):
        out = set()
        for line in (read(self.p.at("/proc/net/route")) or "").splitlines()[1:]:
            f = line.split()
            if len(f) > 2 and f[1] == "00000000":
                out.add(f[0])
        return out

    def risks(self):
        """[(devpath of the thing, kind, text, red)]."""
        out = []
        for d, kind, name in self.inputs():
            out.append((d, "input", "the %s \"%s\" stops working" % (kind, name), True))
        default = self.default_ifaces()
        for name, d in self.class_devices("net"):
            if "/virtual/" in d:
                continue
            if name in default:
                nm = self.net_mounts()
                shares = (" The network shares %s hang until it is back." % ", ".join(m["mp"] for m in nm)) if nm else ""
                out.append((d, "net", "the network connection %s goes down: the internet, network shares and other "
                                      "computers on the network go offline.%s" % (name, shares), True))
            else:
                out.append((d, "net", "the network adapter %s goes away" % name, False))
        for name, d in self.class_devices("sound"):
            if name.startswith("card"):
                cid = self.attr(d, "id") or name
                out.append((d, "sound", "the sound card %s goes silent; programs playing on it lose it" % cid, True))
        for mp, mm, src in self.mounts():
            if mp in SYSTEM_MOUNTS:
                continue
            d = self.block_device(mm)
            if d:
                out.append((d, "storage", "the drive mounted at %s (%s) is unmounted first; if a program is "
                                          "using it, nothing is disabled and the program is named" % (mp, src), True))
        return out

    # ---- the decision
    def state(self):
        try:
            with open(self.p.readable_state_file()) as f:
                st = json.load(f)
            return st if isinstance(st, dict) and isinstance(st.get("disabled"), dict) else {"disabled": {}}
        except (OSError, ValueError):
            return {"disabled": {}}

    def method(self, devpath):
        bus = self.bus(devpath)
        if bus == "usb" and self.attr(devpath, "authorized") is not None:
            return "usb"
        if bus == "pci":
            return "pci"
        if bus == "serio":
            return "serio"
        if bus in GENERIC_BUSES:
            return "unbind"
        return None

    def assess(self, devpath, state=None):
        """What the window shows and the helper enforces for one device:
        {devpath, bus, method, driver, disabled, can, blocked, risks[{kind,text,red}], revert, typed}."""
        out = {"devpath": devpath, "bus": "", "method": None, "driver": "", "disabled": False, "can": False,
               "blocked": "", "risks": [], "revert": False, "typed": False, "net_mounts": [], "unmount": []}
        try:
            devpath = self.norm(devpath)
        except Invalid as e:
            out["blocked"] = str(e)
            return out
        out["devpath"] = devpath
        bus = out["bus"] = self.bus(devpath)
        out["driver"] = self.driver(devpath)
        st = state if state is not None else self.state()
        entry = st["disabled"].get(devpath)
        usb_off = bus == "usb" and self.attr(devpath, "authorized") == "0"
        out["disabled"] = bool(entry) or usb_off
        if out["disabled"]:
            out["method"] = (entry or {}).get("method") or self.method(devpath)
            out["can"] = out["method"] is not None
            if not out["can"]:
                out["blocked"] = "Device Manager cannot enable devices on the %s bus." % (bus or "unknown")
            return out
        if "/virtual/" in devpath:
            out["blocked"] = "This is a virtual device made by the kernel; there is no hardware to disable."
            return out
        if bus in CORE_BUSES or not bus:
            out["blocked"] = ("This is a core system device (%s): Linux cannot switch it off on its own."
                              % (bus or "no bus"))
            return out
        if bus == "pci":
            cls = (self.attr(devpath, "class") or "0x000000").lower()
            if cls.startswith("0x06") or cls.startswith("0x0806"):
                out["blocked"] = ("This is part of the computer's core (a PCI bridge or controller): the devices "
                                  "behind it depend on it.")
                return out
        for c, why in self.critical():
            if c == devpath:
                out["blocked"] = "This device cannot be disabled: %s." % why
                return out
            if c.startswith(devpath + "/"):
                out["blocked"] = ("This device cannot be disabled: a device connected through it is needed "
                                  "to keep this session running (%s)." % why)
                return out
        m = out["method"] = self.method(devpath)
        if m is None:
            out["blocked"] = "Device Manager cannot disable devices on the %s bus." % bus
            return out
        if m != "usb" and not out["driver"]:
            out["blocked"] = NO_DRIVER
            return out
        seen = set()
        for d, kind, text, red in self.risks():
            if (d == devpath or d.startswith(devpath + "/")) and text not in seen:
                seen.add(text)
                out["risks"].append({"kind": kind, "text": text, "red": red})
                if kind == "input":
                    out["revert"] = True
                if kind == "storage":
                    out["typed"] = True
                if kind == "net" and red:
                    out["net_mounts"] = self.net_mounts()
        out["unmount"] = self.storage_mounts(devpath)
        out["can"] = True
        return out

    # ---- identifying a device again (udev rule, boot-apply)
    def ids(self, devpath, method):
        if method == "usb":
            return {"idVendor": self.attr(devpath, "idVendor") or "", "idProduct": self.attr(devpath, "idProduct") or ""}
        if method == "pci":
            return {"vendor": self.attr(devpath, "vendor") or "", "device": self.attr(devpath, "device") or ""}
        return {}


# --------------------------------------------------------------------------- unmounting
def systemd_escape_path(path):
    """systemd-escape --path: '/mnt/share/My Files' -> 'mnt-share-My\\x20Files'."""
    p = path.strip("/") or "-"
    out = []
    for i, ch in enumerate(p):
        if ch == "/":
            out.append("-")
        elif ch.isascii() and (ch.isalnum() or ch in ":_" or (ch == "." and i > 0)):
            out.append(ch)
        else:
            out.extend("\\x%02x" % b for b in ch.encode())
    return "".join(out)


class Unmounter:
    """udisks for disk filesystems, systemd for network mount units (both over the system bus, as root)."""

    def _bus(self):
        from gi.repository import Gio
        return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

    def unmount_block(self, block_devpath, mp):
        from gi.repository import GLib
        obj = "/org/freedesktop/UDisks2/block_devices/" + re.sub(r"[^A-Za-z0-9_]", "_", os.path.basename(block_devpath))
        try:
            self._bus().call_sync("org.freedesktop.UDisks2", obj, "org.freedesktop.UDisks2.Filesystem", "Unmount",
                                  GLib.Variant("(a{sv})", ({},)), None, 0, 60000, None)
        except GLib.Error as e:
            raise Failed(e.message)

    def stop_mount(self, mp):
        from gi.repository import GLib
        unit = systemd_escape_path(mp) + ".mount"
        try:
            self._bus().call_sync("org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                                  "org.freedesktop.systemd1.Manager", "StopUnit", GLib.Variant("(ss)", (unit, "replace")),
                                  None, 0, 30000, None)
        except GLib.Error as e:
            raise Failed(e.message)
        for _ in range(100):                     # the job runs after the call returns
            if not any(m["mp"] == mp for m in Machine().net_mounts()):
                return
            time.sleep(0.1)
        raise Failed("%s did not unmount" % mp)


# --------------------------------------------------------------------------- changing
ID_RE = re.compile(r"^[0-9A-Za-z]{1,10}$")
KERNEL_RE = re.compile(r"^[A-Za-z0-9:._+@-]{1,128}$")
DRIVER_RE = re.compile(r"^[A-Za-z0-9_.+-]{1,64}$")


def rule_lines(disabled, helper=HELPER):
    """The udev rules file for the kept (not pending) entries."""
    subs = sorted({e["bus"] for e in disabled.values() if KERNEL_RE.match(e.get("bus", ""))})
    if not subs:
        return ""
    out = ["# nfua-devmgr: devices disabled in Device Manager (they stay disabled after a restart).",
           "# Written by the root helper; enable the device in Device Manager instead of editing this file.",
           "# Boot with the kernel parameter %s (or %s) to skip every rule below." % (SAFE_WORDS[0], " / ".join(SAFE_WORDS[1:]))]
    out += ['SUBSYSTEM=="%s", IMPORT{cmdline}="%s"' % ("|".join(subs), w) for w in SAFE_WORDS]
    for devpath in sorted(disabled):
        e = disabled[devpath]
        k, bus = e.get("kernel", ""), e.get("bus", "")
        if not KERNEL_RE.match(k) or not KERNEL_RE.match(bus):
            continue
        name = re.sub(r"[^\x20-\x7e]", "?", e.get("name") or k)[:120]
        out.append("# %s (%s), disabled %s" % (name, devpath, e.get("when", "")))
        ids = "".join(', ATTR{%s}=="%s"' % (a, v) for a, v in sorted(e.get("ids", {}).items()) if ID_RE.match(v.replace("0x", "")))
        safe = ", ".join('ENV{%s}!="1"' % w for w in SAFE_WORDS)
        if e.get("method") == "usb":
            out.append('ACTION=="add", SUBSYSTEM=="usb", KERNEL=="%s"%s, %s, ATTR{authorized}="0"' % (k, ids, safe))
        else:
            out.append('ACTION=="add|bind", SUBSYSTEM=="%s", KERNEL=="%s"%s, %s, RUN+="/usr/bin/python3 -I %s '
                       '--boot-apply %%p"' % (bus, k, ids, safe, helper))
    return "\n".join(out) + "\n"


class SystemdUnits:
    """Disable / enable / reload systemd units over the system bus as root."""

    def _bus(self):
        from gi.repository import Gio
        return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

    def unit_file_state(self, unit):
        from gi.repository import GLib
        try:
            r = self._bus().call_sync("org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                                      "org.freedesktop.systemd1.Manager", "GetUnitFileState",
                                      GLib.Variant("(s)", (unit,)), GLib.VariantType("(s)"),
                                      0, 30000, None)
            return r.unpack()[0]
        except GLib.Error:
            return None

    def disable(self, unit):
        from gi.repository import GLib
        try:
            self._bus().call_sync("org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                                      "org.freedesktop.systemd1.Manager", "DisableUnitFiles",
                                      GLib.Variant("(asb)", ([unit], False)),
                                      GLib.VariantType("(a(sss))"), 0, 30000, None)
        except GLib.Error as e:
            raise Failed(e.message)

    def enable(self, unit, wants=()):
        from gi.repository import GLib
        try:
            self._bus().call_sync("org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                                      "org.freedesktop.systemd1.Manager", "EnableUnitFiles",
                                      GLib.Variant("(asbb)", ([unit], False, False)),
                                      GLib.VariantType("(ba(sss))"), 0, 30000, None)
        except GLib.Error as e:
            raise Failed(e.message)

    def reload(self):
        from gi.repository import GLib
        try:
            self._bus().call_sync("org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                                      "org.freedesktop.systemd1.Manager", "Reload",
                                      None, None, 0, 30000, None)
        except GLib.Error as e:
            raise Failed(e.message)


class FakeSystemdUnits:
    """Stand-in unit management under a fake root: manages wants symlinks without touching D-Bus."""

    def __init__(self, paths):
        self.p = paths

    def unit_file_state(self, unit):
        sys_dir = self.p.at("/etc/systemd/system")
        for n in listdir(sys_dir):
            if n.endswith(".wants") and os.path.lexists(os.path.join(sys_dir, n, unit)):
                return "enabled"
        return "disabled"

    def disable(self, unit):
        sys_dir = self.p.at("/etc/systemd/system")
        for n in listdir(sys_dir):
            if n.endswith(".wants"):
                link = os.path.join(sys_dir, n, unit)
                if os.path.islink(link):
                    os.unlink(link)

    def enable(self, unit, wants=()):
        targets = [w for w in (wants or ()) if WANTS_SYMLINK_RE.match(w)] or [
            "/etc/systemd/system/multi-user.target.wants/" + unit
        ]
        for w in targets:
            link = self.p.at(w)
            os.makedirs(os.path.dirname(link), mode=0o755, exist_ok=True)
            if not os.path.lexists(link):
                os.symlink("/etc/systemd/system/" + unit, link)

    def reload(self):
        pass


def is_hybrid_dgpu(paths, devpath=None):
    """True when an integrated GPU (i915/xe/amdgpu) drives a display next to a discrete GPU."""
    drm = paths.sys("class/drm")
    sys_base = os.path.realpath(paths.sys())
    all_entries = listdir(drm)
    for name in all_entries:
        if not re.match(r"^card\d+$", name):
            continue
        dev_dir = os.path.join(drm, name, "device")
        real_dev = os.path.realpath(dev_dir)
        c_id = real_dev[len(sys_base):] if real_dev.startswith(sys_base + os.sep) else None
        if devpath and c_id and (c_id == devpath or devpath.startswith(c_id + "/")):
            continue
        try:
            drv = os.path.basename(os.readlink(os.path.join(dev_dir, "driver")))
        except OSError:
            drv = ""
            for line in (read(os.path.join(dev_dir, "uevent")) or "").splitlines():
                if line.startswith("DRIVER="):
                    drv = line.split("=", 1)[1].strip()
                    break
        if drv not in IGPU_DRIVERS:
            continue
        if read(os.path.join(dev_dir, "boot_vga")) == "1":
            return True
        prefix = name + "-"
        for conn in all_entries:
            if not conn.startswith(prefix):
                continue
            cd = os.path.join(drm, conn)
            if read(os.path.join(cd, "status")) == "connected" or read(os.path.join(cd, "enabled")) == "enabled":
                return True
    return False


class Devices:
    """Disable / enable with the state file and the udev rules kept in step."""

    def __init__(self, paths=None, kernel=None, helper=HELPER, clock=time.time, unmounter=None, systemd=None):
        self.p = paths or Paths()
        self.m = Machine(self.p)
        self.k = kernel or KernelWriter()
        if unmounter is None and self.p.root != "/":
            raise ValueError("a stand-in machine needs a stand-in unmounter (never the real udisks / systemd)")
        self.u = unmounter or Unmounter()
        self.systemd = systemd if systemd is not None else (
            SystemdUnits() if self.p.root == "/" else FakeSystemdUnits(self.p))
        self.helper = helper
        self.clock = clock
        self.lock = threading.RLock()
        self.pending = {}            # token -> {devpath, sender, deadline, timer}
        self.on_change = None        # fn(what) (the service sends Changed)

    def _save(self, st):
        atomic_write(self.p.state_file, json.dumps(st, indent=1, sort_keys=True) + "\n")
        kept = {d: e for d, e in st["disabled"].items() if not e.get("pending")}
        text = rule_lines(kept, self.helper)
        if text:
            atomic_write(self.p.rules, text)
        elif os.path.exists(self.p.rules):
            os.unlink(self.p.rules)
        if self.p.old_rules and self.p.old_rules != self.p.rules and os.path.exists(self.p.old_rules):   # its lines are in the new file now
            os.unlink(self.p.old_rules)

    def migrate(self):
        """The old state under the new names (install.py --helper; the service at its start):
        the old state file and log copied to the new folder when it has no state yet (the old
        folder stays until the clean-up), the rules written under the new name with the new
        helper and both boot words, the old rules file removed. Returns what it did."""
        with self.lock:
            p = self.p
            if os.path.exists(p.state_file) or not p.old_state_file or not os.path.exists(p.old_state_file):
                if p.old_rules and os.path.exists(p.old_rules):
                    self._save(self.m.state())
                    return "old rules file rewritten under the new name"
                return "nothing to move"
            st = self.m.state()
            old_log = os.path.join(p.old_state_dir, "changes.log")
            if os.path.exists(old_log) and not os.path.exists(p.log_file):
                with open(old_log, encoding="utf-8", errors="replace") as f:
                    atomic_write(p.log_file, f.read(), 0o644)
            self._save(st)
            return "state of %d device(s) moved to %s" % (len(st["disabled"]), p.state_dir)

    def driver_backups(self):
        hyb = self.p.at(HYBRID_XCONF_BACKUP)
        pl = self.p.at(POWER_LIMIT_BACKUP)
        return {
            "hybrid_xconf": os.path.isfile(hyb) and not os.path.islink(hyb),
            "power_limit": os.path.isfile(pl) and not os.path.islink(pl),
        }

    def state(self):
        with self.lock:
            st = self.m.state()
            pend = {tok: {"devpath": v["devpath"], "seconds_left": max(0, int(round(v["deadline"] - self.clock())))}
                    for tok, v in self.pending.items()}
            return {"version": VERSION, "disabled": st["disabled"], "pending": pend,
                    "rules": self.p.rules, "safe_word": SAFE_WORD, "safe_words": list(SAFE_WORDS),
                    "driver_backups": self.driver_backups()}

    def _sysbus(self, bus, *parts):
        return self.p.sys("bus/%s/%s" % (bus, "/".join(parts)))

    def _off(self, devpath, method, bus, driver):
        k = self.m.kernel(devpath)
        if method == "usb":
            self.k.write(os.path.join(self.p.sys(devpath), "authorized"), "0")
        elif method == "serio":
            self.k.write(os.path.join(self.p.sys(devpath), "drvctl"), "none")
        else:
            if not DRIVER_RE.match(driver or ""):
                raise Failed("no driver is bound to %s" % k)
            self.k.write(self._sysbus(bus, "drivers", driver, "unbind"), k)

    def _on(self, devpath, method, bus, driver):
        k = self.m.kernel(devpath)
        if method == "usb":
            self.k.write(os.path.join(self.p.sys(devpath), "authorized"), "1")
        elif method == "serio":
            self.k.write(os.path.join(self.p.sys(devpath), "drvctl"), "rescan")
        elif method == "pci":
            self.k.write(self._sysbus("pci", "drivers_probe"), k)
        else:
            if DRIVER_RE.match(driver or "") and os.path.exists(self._sysbus(bus, "drivers", driver, "bind")):
                self.k.write(self._sysbus(bus, "drivers", driver, "bind"), k)
            elif os.path.exists(self._sysbus(bus, "drivers_probe")):
                self.k.write(self._sysbus(bus, "drivers_probe"), k)
            else:
                raise Failed("the %s bus has no way to bind %s again" % (bus, k))

    def _unmount_first(self, a, unmount_network):
        """Sync, then unmount every data filesystem behind the device (and the network shares when asked).
        A busy one stops the disable, naming the program that holds it."""
        if a["unmount"]:
            os.sync()
        done = []
        for m in a["unmount"]:
            try:
                self.u.unmount_block(m["block"], m["mp"])
                done.append(m["mp"])
            except Failed as e:
                who = self.m.holders(m["mp"])
                raise Blocked("%s (%s) is in use%s, so the device was not disabled. Close it and try again.%s%s"
                              % (m["mp"], m["src"], (" by " + ", ".join(who)) if who else "",
                                 (" Already unmounted: %s." % ", ".join(done)) if done else "",
                                 "" if who else " (%s)" % e))
        if unmount_network:
            for m in a["net_mounts"]:
                try:
                    self.u.stop_mount(m["mp"])
                except Failed as e:
                    who = self.m.holders(m["mp"])
                    raise Blocked("The network share %s is in use%s, so the device was not disabled. (%s)"
                                  % (m["mp"], (" by " + ", ".join(who)) if who else "", e))

    def disable(self, devpath, name="", revert_after=0, sender="", unmount_network=False):
        """Returns a token when a keep-or-revert countdown runs, else ""."""
        with self.lock:
            st = self.m.state()
            devpath = self.m.norm(devpath)
            a = self.m.assess(devpath, st)
            if a["disabled"]:
                return ""
            if not a["can"]:
                raise Blocked(a["blocked"] or "this device cannot be disabled")
            if a["revert"]:
                revert_after = revert_after or REVERT_SECONDS
            revert_after = max(0, min(int(revert_after), MAX_REVERT))
            self._unmount_first(a, unmount_network)
            self._off(devpath, a["method"], a["bus"], a["driver"])
            entry = {"name": str(name)[:200], "bus": a["bus"], "method": a["method"], "driver": a["driver"],
                     "kernel": self.m.kernel(devpath), "ids": self.m.ids(devpath, a["method"]),
                     "when": time.strftime("%Y-%m-%d %H:%M", time.localtime(self.clock()))}
            token = ""
            if revert_after:
                token = "%x%s" % (int(self.clock() * 1000), os.urandom(6).hex())
                entry["pending"] = token
                t = threading.Timer(revert_after, self._expire, args=(token,))
                t.daemon = True
                self.pending[token] = {"devpath": devpath, "sender": sender, "timer": t,
                                       "deadline": self.clock() + revert_after}
                t.start()
            st["disabled"][devpath] = entry
            self._save(st)
            return token

    def enable(self, devpath):
        with self.lock:
            st = self.m.state()
            devpath = self.m.norm(devpath)
            entry = st["disabled"].get(devpath)
            a = self.m.assess(devpath, st)
            if not a["disabled"]:
                return
            method = (entry or {}).get("method") or a["method"]
            if not method:
                raise Blocked(a["blocked"] or "this device cannot be enabled here")
            self._on(devpath, method, (entry or {}).get("bus") or a["bus"], (entry or {}).get("driver", ""))
            st["disabled"].pop(devpath, None)
            for tok in [t for t, v in self.pending.items() if v["devpath"] == devpath]:
                self.pending.pop(tok)["timer"].cancel()
            self._save(st)

    def _pending(self, token, sender):
        v = self.pending.get(token)
        if not v:
            raise Invalid("no change is waiting for that answer (it may have been reverted already)")
        if v["sender"] and sender != v["sender"]:
            raise Invalid("only the window that made the change can keep or revert it")
        return v

    def keep(self, token, sender=""):
        with self.lock:
            v = self._pending(token, sender)
            v["timer"].cancel()
            self.pending.pop(token, None)
            st = self.m.state()
            e = st["disabled"].get(v["devpath"])
            if e:
                e.pop("pending", None)
            self._save(st)

    def revert(self, token, sender=""):
        with self.lock:
            v = self._pending(token, sender)
            self.enable(v["devpath"])

    def _expire(self, token):
        with self.lock:
            v = self.pending.get(token)
            if not v:
                return
            try:
                self.enable(v["devpath"])
                what = "Reverted"
            except Exception as e:                     # recorded; the countdown is over either way
                self.pending.pop(token, None)
                what = "RevertFailed: %s" % e
        if self.on_change:
            self.on_change(what)

    def enable_all(self):
        """Every listed device enabled again (install.py --undo). Returns [(devpath, 'ok' | error)]."""
        out = []
        with self.lock:
            for tok in list(self.pending):
                self.pending.pop(tok)["timer"].cancel()
            for devpath in sorted(self.m.state()["disabled"]):
                try:
                    self.enable(devpath)
                    out.append((devpath, "ok"))
                except Exception as e:
                    out.append((devpath, str(e)))
            st = self.m.state()
            st["disabled"] = {}
            self._save(st)
        return out

    def busy(self):
        return bool(self.pending)

    def boot_apply(self, devpath, cmdline=None):
        """udev at add / bind: disable a listed device again. Returns what it did."""
        cmd = cmdline if cmdline is not None else (read(self.p.at("/proc/cmdline")) or "")
        if set(SAFE_WORDS) & set(cmd.split()):
            return "safe mode: skipped"
        st = self.m.state()
        try:
            devpath = self.m.norm(devpath)
        except Invalid:
            return "not a device"
        e = st["disabled"].get(devpath)
        if not e or e.get("pending"):
            return "not listed"
        if e.get("method") == "usb":
            self._off(devpath, "usb", "usb", "")
            return "usb authorized=0"
        drv = self.m.driver(devpath)
        if e.get("method") == "serio":
            if drv:
                self._off(devpath, "serio", "serio", drv)
            return "serio drvctl=none"
        if not drv:
            return "no driver bound"
        self._off(devpath, e.get("method"), e.get("bus"), drv)
        return "unbound %s" % drv

    def _find_wants(self, unit):
        out = []
        sys_dir = self.p.at("/etc/systemd/system")
        for n in listdir(sys_dir):
            if n.endswith(".wants"):
                logical = "/etc/systemd/system/%s/%s" % (n, unit)
                if WANTS_SYMLINK_RE.match(logical) and os.path.lexists(self.p.at(logical)):
                    out.append(logical)
        return out

    def _preserve_broken_state(self, state_path):
        broken = state_path + ".broken"
        if os.path.lexists(broken):
            broken = "%s.broken-%d" % (state_path, int(self.clock()))
        try:
            os.replace(state_path, broken)
        except OSError:
            pass
        return broken

    def _read_power_limit_state(self, state_path):
        if not os.path.lexists(state_path):
            return {}
        try:
            fd = os.open(state_path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "r", encoding="utf-8") as f:
                loaded = json.load(f)
        except (OSError, ValueError) as e:
            broken = self._preserve_broken_state(state_path)
            raise Failed("corrupt backup state %s (preserved as %s: %s)" % (state_path, broken, e))
        if not isinstance(loaded, dict):
            broken = self._preserve_broken_state(state_path)
            raise Failed("corrupt backup state %s (preserved as %s: expected JSON object)" % (state_path, broken))
        if "enabled" in loaded and not isinstance(loaded["enabled"], bool):
            broken = self._preserve_broken_state(state_path)
            raise Failed("corrupt backup state %s (preserved as %s: invalid 'enabled' flag)" % (state_path, broken))
        if "wants" in loaded and (not isinstance(loaded["wants"], list)
                                  or not all(isinstance(w, str) for w in loaded["wants"])):
            broken = self._preserve_broken_state(state_path)
            raise Failed("corrupt backup state %s (preserved as %s: invalid 'wants' list)" % (state_path, broken))
        return loaded

    def apply_driver_switch(self, to_family, hybrid=None, devpath=None):
        """Manage hybrid-GPU Xorg config (AUD-20) and gpu-power-limit.service (AUD-52) on driver switch."""
        if to_family not in ("nvidia", "nouveau"):
            raise Invalid("to_family must be 'nvidia' or 'nouveau'")
        with self.lock:
            if devpath is not None:
                devpath = self.m.norm(devpath)
            if hybrid is None:
                hybrid = is_hybrid_dgpu(self.p, devpath)
            actions = []
            if to_family == "nvidia":
                if hybrid:
                    src = self.p.at(HYBRID_XCONF)
                    if os.path.isfile(src) and not os.path.islink(src):
                        text = read(src, 1 << 16) or ""
                        if HYBRID_XCONF_MARKER in text:
                            _move_file(src, self.p.at(HYBRID_XCONF_BACKUP), mode=0o600, dir_mode=0o700)
                            actions.append("backed up 31-nfua-hybrid-gpu-sleep.conf")
                pl_bak = self.p.at(POWER_LIMIT_BACKUP)
                pl_dst = self.p.at(POWER_LIMIT_PATH)
                if os.path.isfile(pl_bak) and not os.path.islink(pl_bak) and not os.path.lexists(pl_dst):
                    state_path = self.p.at(POWER_LIMIT_STATE)
                    st = self._read_power_limit_state(state_path)
                    wants = [w for w in st.get("wants", []) if WANTS_SYMLINK_RE.match(w)]
                    _copy_file(pl_bak, pl_dst, mode=0o644, dir_mode=0o755)
                    try:
                        self.systemd.reload()
                        if st.get("enabled"):
                            self.systemd.enable(POWER_LIMIT_UNIT, wants=wants)
                            for w in wants:
                                link = self.p.at(w)
                                if not os.path.lexists(link):
                                    os.makedirs(os.path.dirname(link), mode=0o755, exist_ok=True)
                                    os.symlink(POWER_LIMIT_PATH, link)
                            self.systemd.reload()
                    except Exception:
                        if st.get("enabled"):
                            try:
                                self.systemd.disable(POWER_LIMIT_UNIT)
                            except Exception:
                                pass
                            for w in wants:
                                link = self.p.at(w)
                                if os.path.islink(link):
                                    try:
                                        os.unlink(link)
                                    except OSError:
                                        pass
                        try:
                            if os.path.lexists(pl_dst):
                                os.unlink(pl_dst)
                        except OSError:
                            pass
                        try:
                            self.systemd.reload()
                        except Exception:
                            pass
                        raise
                    os.unlink(pl_bak)
                    if os.path.lexists(state_path):
                        os.unlink(state_path)
                    actions.append("restored gpu-power-limit.service")
            else:
                x_bak = self.p.at(HYBRID_XCONF_BACKUP)
                x_dst = self.p.at(HYBRID_XCONF)
                if os.path.isfile(x_bak) and not os.path.islink(x_bak) and not os.path.lexists(x_dst):
                    _move_file(x_bak, x_dst, mode=0o644, dir_mode=0o755)
                    actions.append("restored 31-nfua-hybrid-gpu-sleep.conf")
                pl_src = self.p.at(POWER_LIMIT_PATH)
                if os.path.isfile(pl_src) and not os.path.islink(pl_src):
                    wants = self._find_wants(POWER_LIMIT_UNIT)
                    was_enabled = bool(wants) or (
                        self.systemd.unit_file_state(POWER_LIMIT_UNIT) in ("enabled", "enabled-runtime")
                    )
                    pl_bak = self.p.at(POWER_LIMIT_BACKUP)
                    state_path = self.p.at(POWER_LIMIT_STATE)
                    had_bak = os.path.lexists(pl_bak)
                    _copy_file(pl_src, pl_bak, mode=0o600, dir_mode=0o700)
                    try:
                        atomic_write(state_path,
                                     json.dumps({"enabled": was_enabled, "wants": wants},
                                                indent=1, sort_keys=True) + "\n",
                                     mode=0o600, dir_mode=0o700)
                    except Exception:
                        if not had_bak and os.path.lexists(pl_bak):
                            try:
                                os.unlink(pl_bak)
                            except OSError:
                                pass
                        raise
                    try:
                        self.systemd.disable(POWER_LIMIT_UNIT)
                    except Failed:
                        if not wants:
                            raise
                    for w in wants:
                        link = self.p.at(w)
                        if os.path.islink(link):
                            os.unlink(link)
                    os.unlink(pl_src)
                    self.systemd.reload()
                    actions.append("disabled and backed up gpu-power-limit.service")
            return "; ".join(actions)


# --------------------------------------------------------------------------- caller checks
def agent_in_tree(pid, stop_pid=1, proc="/proc"):
    """The pid of the first process from `pid` up to (not including) `stop_pid` whose environment
    has an agent-session marker variable, or -1 when `pid` is invalid, a process cannot be read,
    a cycle or `ppid <= 0` is hit, or the chain is deeper than MAX_DEPTH (fail closed), else None."""
    mod = _automation if _automation is not None else _load_automation()
    if mod is None:
        return -1
    try:
        return mod.in_tree(pid, stop_pid=stop_pid, proc=proc, max_depth=MAX_DEPTH)
    except RuntimeError:
        return -1


class PolkitAuthority:
    def __init__(self, conn):
        self.conn = conn

    def check(self, sender, action, interactive):
        from gi.repository import Gio, GLib
        subject = ("system-bus-name", {"name": GLib.Variant("s", sender)})
        try:
            r = self.conn.call_sync("org.freedesktop.PolicyKit1", "/org/freedesktop/PolicyKit1/Authority",
                                    "org.freedesktop.PolicyKit1.Authority", "CheckAuthorization",
                                    GLib.Variant("((sa{sv})sa{ss}us)", (subject, action, {}, 1 if interactive else 0, "")),
                                    GLib.VariantType("((bba{ss}))"), Gio.DBusCallFlags.NONE, 600000, None)
        except GLib.Error as e:                        # e.g. the action is not registered: refused
            return "no", "polkit: %s" % e.message
        ok, _challenge, details = r.unpack()[0]
        if ok:
            return "yes", ""
        if details.get("polkit.dismissed"):
            return "dismissed", "the request was dismissed"
        return "no", "not authorized"


# --------------------------------------------------------------------------- D-Bus
class Service:
    def __init__(self, conn, devices, authority, stop_pid=1, idle=IDLE_SECONDS, on_idle=None):
        from gi.repository import Gio
        self.conn = conn
        self.dev = devices
        self.dev.on_change = self.changed
        self.authority = authority
        self.stop_pid = stop_pid
        self.idle = idle
        self.on_idle = on_idle
        self.busy = 0
        self.slots = threading.BoundedSemaphore(MAX_CALLS)
        self.last = time.monotonic()
        self.reg = []
        for _name, obj, iface, _err in NAMES:
            info = Gio.DBusNodeInfo.new_for_xml(XML % iface)
            self.reg.append(conn.register_object(obj, info.interfaces[0], self._call, None, None))

    def changed(self, what):
        from gi.repository import GLib

        def emit():
            for _name, obj, iface, _err in NAMES:
                self.conn.emit_signal(None, obj, iface, "Changed", GLib.Variant("(s)", (what,)))
            self.last = time.monotonic()
            return False
        GLib.idle_add(emit)

    def _caller(self, sender):
        from gi.repository import GLib
        r = self.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                "GetConnectionUnixProcessID", GLib.Variant("(s)", (sender,)),
                                GLib.VariantType("(u)"), 0, 5000, None)
        pid = r.unpack()[0]
        r = self.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                "GetConnectionUnixUser", GLib.Variant("(s)", (sender,)),
                                GLib.VariantType("(u)"), 0, 5000, None)
        return pid, r.unpack()[0]

    def log(self, uid, pid, method, args, result):
        line = "%s uid=%s pid=%s %s %s -> %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), uid, pid, method,
                                                    json.dumps(args, default=str)[:400], result)
        try:
            os.makedirs(self.dev.p.state_dir, mode=0o755, exist_ok=True)
            with open(self.dev.p.log_file, "a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            pass

    def _call(self, conn, sender, path, iface, method, params, invocation):
        self.last = time.monotonic()
        if not self.slots.acquire(blocking=False):   # audit H5: a flood of calls gets Busy, not a thread each
            invocation.return_dbus_error(ERR + "Busy", "the helper is busy (%d calls at once); try again" % MAX_CALLS)
            return
        self.busy += 1
        try:
            threading.Thread(target=self._slot, args=(sender, method, params.unpack(), invocation), daemon=True,
                             name="call-" + method).start()
        except Exception:
            self.slots.release()
            self.busy -= 1
            invocation.return_dbus_error(ERR + "Busy", "the helper could not start a worker; try again")

    def _slot(self, sender, method, args, invocation):
        try:
            self._work(sender, method, args, invocation)
        finally:
            self.slots.release()

    def _finish(self, invocation, value=None, error=None):
        from gi.repository import GLib

        def done():
            if error:
                invocation.return_dbus_error(ERR + error[0], error[1])
            else:
                invocation.return_value(value)
            self.busy -= 1
            self.last = time.monotonic()
            return False
        GLib.idle_add(done)

    def _work(self, sender, method, args, invocation):
        from gi.repository import GLib
        if method not in METHOD_ACTIONS:
            return self._finish(invocation, error=("Invalid", "unknown method %s" % method))
        action = METHOD_ACTIONS[method]
        uid = pid = "?"
        try:
            pid, uid = self._caller(sender)
            if action != ACTION_READ:
                who = agent_in_tree(pid, self.stop_pid)
                if who is not None:
                    self.log(uid, pid, method, args, "refused (automation session, pid %s)" % who)
                    return self._finish(invocation, error=("AutomationSession", AGENT_WORDS % who))
            if action is not None:
                verdict, why = self.authority.check(sender, action, action != ACTION_READ)
                if verdict != "yes":
                    if action != ACTION_READ:
                        self.log(uid, pid, method, args, verdict)
                    return self._finish(invocation, error=("Dismissed" if verdict == "dismissed" else
                                                           "NotAuthorized", why or "not authorized"))
            if method == "GetState":
                return self._finish(invocation, value=GLib.Variant("(s)", (json.dumps(self.dev.state()),)))
            if method == "SetDeviceEnabled":
                devpath, on, opts = args
                if not isinstance(opts, dict):
                    raise Invalid("options")
                unknown = set(opts) - {"name", "revert_after", "unmount_network"}
                if unknown:
                    raise Invalid("unknown options: %s" % ", ".join(sorted(unknown)))
                if on:
                    self.dev.enable(devpath)
                    token = ""
                else:
                    token = self.dev.disable(devpath, name=str(opts.get("name", "")),
                                             revert_after=int(opts.get("revert_after", 0) or 0), sender=sender,
                                             unmount_network=bool(opts.get("unmount_network", False)))
                self.log(uid, pid, method, args, "done%s" % (" (countdown %s)" % token if token else ""))
                self.changed("Enabled" if on else "Disabled")
                return self._finish(invocation, value=GLib.Variant("(s)", (token,)))
            if method == "KeepChange":
                self.dev.keep(args[0], sender)
                self.log(uid, pid, method, args, "kept")
                self.changed("Kept")
                return self._finish(invocation, value=None)
            if method == "RevertNow":
                self.dev.revert(args[0], sender)
                self.log(uid, pid, method, args, "reverted")
                self.changed("Reverted")
                return self._finish(invocation, value=None)
            if method == "ApplyDriverSwitch":
                to_family, opts = args
                if not isinstance(opts, dict):
                    raise Invalid("options")
                unknown = set(opts) - {"hybrid", "devpath"}
                if unknown:
                    raise Invalid("unknown options: %s" % ", ".join(sorted(unknown)))
                hybrid = opts.get("hybrid")
                if hybrid is not None and not isinstance(hybrid, bool):
                    raise Invalid("hybrid must be a boolean")
                devpath = opts.get("devpath")
                if devpath is not None and not isinstance(devpath, str):
                    raise Invalid("devpath must be a string")
                res = self.dev.apply_driver_switch(to_family, hybrid=hybrid, devpath=devpath)
                self.log(uid, pid, method, args, res or "no-op")
                self.changed("DriverFiles")
                return self._finish(invocation, value=GLib.Variant("(s)", (res,)))
        except Invalid as e:
            self.log(uid, pid, method, args, "invalid: %s" % e)
            return self._finish(invocation, error=("Invalid", str(e)))
        except Blocked as e:
            self.log(uid, pid, method, args, "blocked: %s" % e)
            return self._finish(invocation, error=("Blocked", str(e)))
        except Failed as e:
            self.log(uid, pid, method, args, "failed: %s" % e)
            self.changed("Failed")
            return self._finish(invocation, error=("Failed", str(e)))
        except Exception as e:                         # never leave a caller hanging
            self.log(uid, pid, method, args, "error: %r" % e)
            return self._finish(invocation, error=("Failed", "%s: %s" % (type(e).__name__, e)))

    def idle_check(self):
        if self.busy == 0 and not self.dev.busy() and time.monotonic() - self.last > self.idle:
            if self.on_idle:
                self.on_idle()
            return False
        return True


def own_names(conn, quit, acquired=None):
    """Own the bus name io.github.nfuaos.DevMgr1 and nothing else (H-02: owning a second, old name
    let two activations race, and the loser of the new name took a call down with it). Losing the
    name (or not getting it: another copy has it) ends this copy."""
    from gi.repository import Gio

    def got(_c, _n):
        if acquired:
            acquired()

    def lost(_c, _n):
        quit()
    return [Gio.bus_own_name_on_connection(conn, BUS_NAME, Gio.BusNameOwnerFlags.NONE, got, lost)]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if os.geteuid() != 0:
        print("nfua-devmgr-helper: runs as root, started by the system bus or udev", file=sys.stderr)
        return 2
    os.umask(0o022)
    if argv[:1] == ["--boot-apply"] and len(argv) == 2:
        try:
            print(Devices().boot_apply(argv[1]))
            return 0
        except Exception as e:
            print("nfua-devmgr-helper --boot-apply: %s" % e, file=sys.stderr)
            return 1
    if argv == ["--enable-all"]:
        for devpath, r in Devices().enable_all():
            print("%s: %s" % (devpath, r))
        return 0
    if argv == ["--migrate"]:
        print(Devices().migrate())
        return 0
    if argv:
        print("usage: nfua-devmgr-helper [--boot-apply DEVPATH | --enable-all | --migrate]", file=sys.stderr)
        return 2
    from gi.repository import Gio, GLib
    loop = GLib.MainLoop()
    conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    dev = Devices()
    try:
        dev.migrate()
    except Exception as e:                         # never keep the service from starting
        print("nfua-devmgr-helper: migrate: %s" % e, file=sys.stderr)
    svc = Service(conn, dev, PolkitAuthority(conn), on_idle=loop.quit)
    own_names(conn, loop.quit)
    GLib.timeout_add_seconds(10, svc.idle_check)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
