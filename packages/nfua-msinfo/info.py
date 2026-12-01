"""What System Information shows: the category tree and, per category, its columns and rows.
Standard library only (no Qt): the window, `--export` and the tests use it alike.

Read-only: /proc, /sys, /etc, the udev database (through Device Manager's hw.py) and a few
read-only commands (xrandr --current, lsblk, systemctl list-units / list-unit-files, lpstat,
coredumpctl list, ip -o addr). No root, no writes, no network.

A stand-in machine: NFUA_MSINFO_ROOT=<dir> makes every path relative
to <dir>, and every command's output is read from <dir>/cmd/<name>.txt instead of running it.
Environment variables come from NFUA_MSINFO_ENV_FILE (KEY=VALUE lines) when set.
"""

import datetime
import json
import os
import pwd
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
HOME = pwd.getpwuid(os.getuid()).pw_dir
sys.path.insert(0, HERE)
import wire  # noqa: E402  (finds the library)
DEVMGR = wire.devmgr_dir() or ""
if DEVMGR not in sys.path:
    sys.path.append(DEVMGR)
import hw   # noqa: E402  (Device Manager's hardware model, same owner)
import nfua_common  # noqa: E402
nfua_common.require(1, "0.2.37")    # nfua_common.cpu (this file's own flag / level copies until Wave C)
from nfua_common import automation, cpu  # noqa: E402  (the processor's flags and x86-64 level)

NOT_AVAILABLE = "Not Available"
NEEDS_ROOT = "Hidden by the kernel (needs root)"

# ------------------------------------------------------------------ secrets
SECRET_NAME = re.compile(r"(TOKEN|SECRET|PASSW|PASSWD|COOKIE|CREDENTIAL|AUTH|PRIVATE|SESSION_?ID|"
                         r"API_?KEY|(^|_)KEY($|_)|SIGNATURE|BEARER|EMAIL|(^|_)UUID($|_)|"
                         r"(^|_)(TRACE|SPAN|REQUEST|INVOCATION)_?ID($|_)|^BAGGAGE$|^TRACEPARENT$|^TRACESTATE$)", re.I)
SECRET_VALUE = re.compile(r"^[A-Za-z0-9+/_=.-]{32,}$")
SECRET_HINT = re.compile(r"(token|secret|password|passwd|apikey|api_key|bearer|public_key|"
                         r"session_?id|trace_?id|org_?id)[=:]", re.I)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@(?:[A-Za-z0-9-]+\.)+(?!(?:service|socket|timer|target|mount|automount|"
                   r"device|path|scope|slice|swap)\b)[A-Za-z]{2,}\b")      # not systemd template units (getty@tty1.service)
# The AI session's own variables (the prefixes nfua_common.automation checks): never shown,
# not even the name, and the ids inside them are cut out of every page.
UUID = r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}"
UUID_RE = re.compile(UUID)
# A UUID inside a path (a folder or file name, or part of one) is a per-session id (scratch folders of
# assistants, per-run temp folders, crash paths). Device and mount paths keep theirs: a volume
# without a label is mounted under its UUID, and that is what the user needs to see there.
PATH_RE = re.compile(r"/[^\s'\"<>|,;]*")
PATH_UUID = re.compile(r"(?<![0-9A-Fa-f])" + UUID + r"(?![0-9A-Fa-f])")
DEVICE_PATHS = ("/dev/", "/media/", "/run/media/", "/mnt/", "/sys/", "/proc/", "/boot/", "/srv/")
HIDDEN = "(hidden: looks like a secret)"
HIDDEN_PART = "(hidden)"
EMBED_MIN = 6       # a hidden value at least this long is also cut out of every other value


def is_secret(name, value):
    if SECRET_NAME.search(name or ""):
        return True
    v = value or ""
    if SECRET_HINT.search(v) or "homeassistant/token" in v or EMAIL.search(v):
        return True
    return bool(SECRET_VALUE.match(v)) and "/" not in v


def hide_secrets(env):
    """{name: shown value}: secret-looking values hidden, and each hidden value (EMBED_MIN chars
    or more) also cut out wherever it sits inside another value, e.g. a session id that is part
    of another variable's path, so hiding a row never leaks the value through its neighbours."""
    hidden = {k for k, v in env.items() if is_secret(k, v)}
    parts = sorted({env[k] for k in hidden if len(env[k] or "") >= EMBED_MIN}, key=len, reverse=True)
    out = {}
    for k, v in env.items():
        if k in hidden:
            out[k] = HIDDEN
            continue
        v = v or ""
        for part in parts:
            if part in v:
                v = v.replace(part, HIDDEN_PART)
        out[k] = v
    return out


def session_var(name):
    return bool(name) and (automation.is_marker(name) or automation.is_marker(name.upper()))


def hidden_parts(env):
    """The strings cut out of EVERY page (and the export): each value hidden as a secret (EMBED_MIN
    chars or more) and each UUID inside the AI session's own variables, longest first."""
    parts = {v for k, v in env.items() if is_secret(k, v) and len(v or "") >= EMBED_MIN}
    for k, v in env.items():
        if session_var(k):
            parts.update(UUID_RE.findall(v or ""))
    return sorted(parts, key=len, reverse=True)


def scrub_paths(text):
    """Cut per-session UUIDs out of the paths in TEXT (not device or mount paths)."""
    if "/" not in text or not UUID_RE.search(text):
        return text

    def fix(m):
        p = m.group(0)
        return p if p.startswith(DEVICE_PATHS) else PATH_UUID.sub(HIDDEN_PART, p)
    return PATH_RE.sub(fix, text)


def scrub(text, parts):
    """TEXT as any page shows it: hidden values and session ids cut out."""
    if not text:
        return text
    for part in parts:
        if part in text:
            text = text.replace(part, HIDDEN_PART)
    return scrub_paths(text)


# ------------------------------------------------------------------ the source
class Src:
    def __init__(self, root=None):
        root = root or os.environ.get("NFUA_MSINFO_ROOT") or "/"
        self.root = os.path.abspath(root)
        self.fake = self.root != "/"
        self._hw = None
        self._parts = None

    def parts(self):
        """hidden_parts() of this machine's environment, read once."""
        if self._parts is None:
            self._parts = hidden_parts(self.environ())
        return self._parts

    def path(self, p):
        return os.path.join(self.root, p.lstrip("/"))

    def read(self, p, limit=1 << 20):
        try:
            with open(self.path(p), "rb") as f:
                return f.read(limit).decode("utf-8", "replace")
        except OSError:
            return None

    def line(self, p):
        t = self.read(p, 4096)
        return t.strip() if t else ""

    def listdir(self, p):
        try:
            return sorted(os.listdir(self.path(p)))
        except OSError:
            return []

    def readlink(self, p):
        try:
            return os.readlink(self.path(p))
        except OSError:
            return ""

    def cmd(self, name, argv, timeout=10):
        """Output of a read-only command; on a stand-in machine <root>/cmd/<name>.txt."""
        if self.fake:
            return self.read("/cmd/%s.txt" % name) or ""
        try:
            r = subprocess.run(argv, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
                               env=dict(os.environ, LC_ALL="C", SYSTEMD_COLORS="0", SYSTEMD_PAGER=""))
            return r.stdout.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            return ""

    def environ(self):
        f = os.environ.get("NFUA_MSINFO_ENV_FILE")
        if f:
            out = {}
            try:
                for ln in open(f, encoding="utf-8"):
                    if "=" in ln:
                        k, v = ln.rstrip("\n").split("=", 1)
                        out[k] = v
            except OSError:
                pass
            return out
        return dict(os.environ)

    def hw(self):
        if self._hw is None:
            self._hw = hw.Scan(hw.Source(self.root))
        return self._hw


def kv(text, sep=":"):
    out = {}
    for ln in (text or "").splitlines():
        if sep in ln:
            k, v = ln.split(sep, 1)
            out.setdefault(k.strip(), v.strip())
    return out


def size_text(n_bytes):
    if n_bytes is None:
        return NOT_AVAILABLE
    n = float(n_bytes)
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%d %s" % (n, unit)) if unit == "bytes" else ("%.2f %s" % (n, unit))
        n /= 1024


# ------------------------------------------------------------------ System Summary
CHASSIS = {"3": "Desktop", "4": "Desktop", "6": "Desktop", "7": "Desktop", "8": "Mobile",
           "9": "Mobile", "10": "Mobile", "13": "Desktop", "14": "Mobile", "17": "Enterprise Server",
           "23": "Enterprise Server", "30": "Slate", "31": "Mobile", "35": "Desktop", "36": "Desktop"}


def os_release(s):
    return kv(s.read("/etc/os-release") or s.read("/usr/lib/os-release"), "=")


def unq(v):
    return (v or "").strip().strip('"')


def meminfo(s):
    out = {}
    for k, v in kv(s.read("/proc/meminfo")).items():
        try:
            out[k] = int(v.split()[0]) * 1024
        except (ValueError, IndexError):
            pass
    return out


def cpu_summary(s):
    info = s.read("/proc/cpuinfo") or ""
    first = kv(info.split("\n\n")[0])
    name = first.get("model name", NOT_AVAILABLE)
    online = s.line("/sys/devices/system/cpu/online")
    logical = 0
    for part in online.split(","):
        if "-" in part:
            a, b = part.split("-")
            logical += int(b) - int(a) + 1
        elif part.strip().isdigit():
            logical += 1
    cores = set()
    for blk in info.split("\n\n"):
        d = kv(blk)
        if "core id" in d:
            cores.add((d.get("physical id", "0"), d["core id"]))
    mhz = first.get("cpu MHz")
    try:
        mhz = int(round(float(mhz)))
    except (TypeError, ValueError):
        mhz = None
    mx = s.line("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq")
    if mx.isdigit():
        mhz = int(mx) // 1000
    flags = first.get("flags", "").split()
    return {"name": name, "mhz": mhz, "cores": len(cores) or logical or None, "logical": logical or None,
            "smt": s.line("/sys/devices/system/cpu/smt/control") or NOT_AVAILABLE,
            "virt": "vmx" in flags or "svm" in flags, "hypervisor": "hypervisor" in flags,
            "flags": cpu.parse_flags(info)}


# Instruction set extensions as /proc/cpuinfo names them -> as people know them (in this order).
CPU_FEATURES = (("mmx", "MMX"), ("sse", "SSE"), ("sse2", "SSE2"), ("pni", "SSE3"), ("ssse3", "SSSE3"),
                ("sse4_1", "SSE4.1"), ("sse4_2", "SSE4.2"), ("popcnt", "POPCNT"), ("aes", "AES-NI"),
                ("pclmulqdq", "CLMUL"), ("avx", "AVX"), ("f16c", "F16C"), ("fma", "FMA3"), ("bmi1", "BMI1"),
                ("bmi2", "BMI2"), ("movbe", "MOVBE"), ("avx2", "AVX2"), ("sha_ni", "SHA"),
                ("avx_vnni", "AVX-VNNI"), ("avx512f", "AVX-512"))
AVX512_PARTS = (("avx512f", "F"), ("avx512cd", "CD"), ("avx512bw", "BW"), ("avx512dq", "DQ"), ("avx512vl", "VL"),
                ("avx512ifma", "IFMA"), ("avx512vbmi", "VBMI"), ("avx512_vnni", "VNNI"), ("avx512_bf16", "BF16"),
                ("avx512_fp16", "FP16"))
# The ones programs most often need: said when MISSING, so a gap is plain to see
CPU_NEEDED = (("sse4_2", "SSE4.2"), ("avx", "AVX"), ("avx2", "AVX2"), ("fma", "FMA3"), ("avx512f", "AVX-512"))
def cpu_features(flags):
    """(present text, missing text, level text) for System Summary."""
    if flags is None:
        return NOT_AVAILABLE, NOT_AVAILABLE, NOT_AVAILABLE
    have = []
    for f, name in CPU_FEATURES:
        if f in flags:
            if f == "avx512f":
                name += " (%s)" % ", ".join(p for k, p in AVX512_PARTS if k in flags)
            have.append(name)
    missing = [name for f, name in CPU_NEEDED if f not in flags]
    lv = cpu.x86_level(flags)       # the psABI levels (0 = not even the x86-64 baseline: say nothing)
    if lv == 0:
        level = NOT_AVAILABLE
    else:
        level = "x86-64-v%d" % lv if lv > 1 else "x86-64 (baseline)"
        if lv < 3:
            level += ": programs built for x86-64-v3 (AVX2) or newer will not start"
    return ", ".join(have) or "None", ", ".join(missing) or "None", level


def secure_boot(s):
    d = "/sys/firmware/efi/efivars"
    for n in s.listdir(d):
        if n.startswith("SecureBoot-"):
            try:
                with open(s.path(d + "/" + n), "rb") as f:
                    b = f.read()
                return "On" if b and b[-1] == 1 else "Off"
            except OSError:
                return NOT_AVAILABLE
    return "Unsupported" if not s.listdir("/sys/firmware/efi") else NOT_AVAILABLE


def root_device(s):
    for ln in (s.read("/proc/mounts") or "").splitlines():
        p = ln.split()
        if len(p) > 2 and p[1] == "/":
            return p[0]
    return NOT_AVAILABLE


def timezone(s):
    tz = s.line("/etc/timezone")
    if tz:
        return tz
    link = s.readlink("/etc/localtime")
    return link.split("zoneinfo/", 1)[1] if "zoneinfo/" in link else NOT_AVAILABLE


def dmi(s, name):
    v = s.line("/sys/class/dmi/id/" + name)
    if not v or v.lower() in ("to be filled by o.e.m.", "default string", "system product name",
                              "system manufacturer", "not specified"):
        return NOT_AVAILABLE
    return v


def summary(s):
    osr = os_release(s)
    env = s.environ()
    cpu = cpu_summary(s)
    mem = meminfo(s)
    kernel = (s.line("/proc/sys/kernel/osrelease") or os.uname().release) if s.fake else os.uname().release
    arch = (s.line("/proc/sys/kernel/arch") or "x86_64") if s.fake else os.uname().machine
    host = s.line("/etc/hostname") if s.fake else os.uname().nodename.split(".")[0]
    desktop = env.get("XDG_CURRENT_DESKTOP") or NOT_AVAILABLE
    session = env.get("XDG_SESSION_TYPE", "")
    xv = s.cmd("xfce-version", ["xfce4-session", "--version"]).split("\n")[0]
    m = re.search(r"Xfce ([0-9.]+)", xv) or re.search(r"\(Xfce ([0-9.]+)\)", xv)
    if m and desktop.upper() == "XFCE":
        desktop = "Xfce %s" % m.group(1)
    if session:
        desktop += " on " + ("X11" if session == "x11" else session.capitalize())
    proc = cpu["name"]
    if cpu["mhz"]:
        proc += ", %d Mhz" % cpu["mhz"]
    if cpu["cores"]:
        proc += ", %d Core(s)" % cpu["cores"]
    if cpu["logical"]:
        proc += ", %d Logical Processor(s)" % cpu["logical"]
    total = mem.get("MemTotal")
    installed = None
    if total:
        gb = 1 << 30
        installed = "%d GB" % (2 * -(-total // (2 * gb)))      # modules come in whole even GB
    swaps = [ln.split()[0] for ln in (s.read("/proc/swaps") or "").splitlines()[1:] if ln.split()]
    try:
        user = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        user = str(os.getuid())
    bios_date = s.line("/sys/class/dmi/id/bios_date")
    feats, missing, level = cpu_features(cpu["flags"])
    rows = [
        ("OS Name", unq(osr.get("PRETTY_NAME")) or NOT_AVAILABLE),
        ("Version", "%s (kernel %s)" % (unq(osr.get("VERSION")) or unq(osr.get("VERSION_ID")), kernel)),
        ("Other OS Description", unq(osr.get("NAME")) + " GNU/Linux" if osr.get("NAME") else NOT_AVAILABLE),
        ("Desktop", desktop),
        ("OS Manufacturer", unq(osr.get("ID", "")).capitalize() or NOT_AVAILABLE),
        ("System Name", host or NOT_AVAILABLE),
        ("System Manufacturer", dmi(s, "sys_vendor")),
        ("System Model", dmi(s, "product_name")),
        ("System Type", "x64-based PC" if arch == "x86_64" else arch),
        ("System SKU", dmi(s, "product_sku")),
        ("Processor", proc),
        ("Processor Features", feats),
        ("Processor Features Missing", missing),
        ("x86-64 Level", level),
        ("Simultaneous multithreading", {"off": "Off", "on": "On", "forceoff": "Off (forced)",
                                         "notsupported": "Not available (off in firmware)"}.get(cpu["smt"], cpu["smt"])),
        ("BIOS Version/Date", "%s %s, %s" % (dmi(s, "bios_vendor"), dmi(s, "bios_version"),
                                             hw.dmi_date(bios_date) if bios_date else NOT_AVAILABLE)),
        ("BIOS Mode", "UEFI" if s.listdir("/sys/firmware/efi") else "Legacy"),
        ("BaseBoard Manufacturer", dmi(s, "board_vendor")),
        ("BaseBoard Product", dmi(s, "board_name")),
        ("BaseBoard Version", dmi(s, "board_version")),
        ("Platform Role", CHASSIS.get(s.line("/sys/class/dmi/id/chassis_type"), NOT_AVAILABLE)),
        ("Secure Boot State", secure_boot(s)),
        ("Boot Device", root_device(s)),
        ("Locale", env.get("LANG") or NOT_AVAILABLE),
        ("Time Zone", timezone(s)),
        ("User Name", user),
        ("Installed Physical Memory (RAM)", installed or NOT_AVAILABLE),
        ("Total Physical Memory", size_text(total)),
        ("Available Physical Memory", size_text(mem.get("MemAvailable"))),
        ("Total Virtual Memory", size_text((total or 0) + mem.get("SwapTotal", 0))),
        ("Available Virtual Memory", size_text(mem.get("MemAvailable", 0) + mem.get("SwapFree", 0))),
        ("Page File Space", size_text(mem.get("SwapTotal"))),
        ("Page File", ", ".join(swaps) or "None"),
        ("Kernel Command Line", (s.read("/proc/cmdline") or "").strip() or NOT_AVAILABLE),
        ("Virtualization Enabled in Firmware", "Yes" if cpu["virt"] else "No"),
        ("Hypervisor", "A hypervisor has been detected" if cpu["hypervisor"] else "None detected"),
    ]
    return rows


# ------------------------------------------------------------------ Hardware Resources
def interrupts(s):
    """[(irq number, [device names])] for the numbered lines of /proc/interrupts."""
    out = []
    lines = (s.read("/proc/interrupts") or "").splitlines()
    ncpu = len(lines[0].split()) if lines else 0
    for ln in lines[1:]:
        p = ln.split()
        if not p or not p[0].rstrip(":").isdigit():
            continue
        rest = p[1 + ncpu:]
        # chip, then "<hwirq>-edge" / "-level" / "-fasteoi" (one word), then the names
        cut = next((i for i, x in enumerate(rest) if re.search(r"(edge|level|fasteoi)$", x, re.I)), 1)
        names = " ".join(rest[cut + 1:])
        devs = [n.strip() for n in names.split(",") if n.strip()]
        out.append((int(p[0].rstrip(":")), devs))
    return out


def irqs(s):
    rows = []
    for n, devs in interrupts(s):
        for d in devs or ["(no name)"]:
            rows.append(("IRQ %d" % n, d, "OK"))
    return rows


def sharing(s):
    rows = []
    for n, devs in interrupts(s):
        if len(devs) > 1:
            rows.append(("IRQ %d" % n, " | ".join(devs)))
    return rows


def _ranges(text):
    out = []
    for ln in (text or "").splitlines():
        if ":" not in ln:
            continue
        rng, name = ln.split(":", 1)
        depth = (len(rng) - len(rng.lstrip())) // 2
        rng = rng.strip()
        out.append((rng, name.strip(), depth))
    return out


def ioports(s):
    r = _ranges(s.read("/proc/ioports"))
    zero = r and all(set(x[0].replace("-", "")) <= {"0"} for x in r)
    return [("0x" + a.upper().replace("-", "-0x") if not zero else NEEDS_ROOT, "  " * d + n, "OK")
            for a, n, d in r]


def iomem(s):
    r = _ranges(s.read("/proc/iomem"))
    zero = r and all(set(x[0].replace("-", "")) <= {"0"} for x in r)
    return [(("0x" + a.upper().replace("-", "-0x")) if not zero else NEEDS_ROOT, "  " * d + n, "OK")
            for a, n, d in r]


def dma(s):
    rows = []
    for ln in (s.read("/proc/dma") or "").splitlines():
        if ":" in ln:
            ch, name = ln.split(":", 1)
            rows.append(("Channel " + ch.strip(), name.strip(), "OK"))
    return rows


# ------------------------------------------------------------------ Components
def device_block(s, d, extra=()):
    rows = [("Name", d.name), ("Manufacturer", d.manufacturer or NOT_AVAILABLE),
            ("Status", "Error" if d.problem else "OK"), ("PNP Device ID", "/sys" + d.devpath if d.devpath else d.id)]
    if d.driver:
        rows.append(("Driver", d.driver))
    if d.module and d.module != d.driver:
        rows.append(("Kernel Module", d.module))
    rows += [(k, v) for k, v in d.resources]
    rows += list(extra)
    return rows


def blocks(s, devs, extra=None):
    rows = []
    for d in devs:
        if rows:
            rows.append(("", ""))
        rows += device_block(s, d, extra(d) if extra else ())
    return rows


def cat(s, *keys):
    c = s.hw().categories(False)
    out = []
    for k in keys:
        out += c.get(k, [])
    return out


def xrandr(s):
    """{output: (resolution, refresh)} of the connected outputs in use."""
    out = {}
    cur = None
    for ln in s.cmd("xrandr", ["xrandr", "--current"]).splitlines():
        m = re.match(r"^(\S+) connected", ln)
        if m:
            cur = m.group(1)
            continue
        if not ln.startswith(" "):
            cur = None
            continue
        if cur and "*" in ln:
            p = ln.split()
            rate = next((x for x in p[1:] if "*" in x), "").replace("*", "").replace("+", "")
            out[cur] = (p[0], rate)
    return out


def nvidia_version(s):
    m = re.search(r"Kernel Module(?: for [^ ]+)?\s+([0-9.]+)", s.read("/proc/driver/nvidia/version") or "")
    return m.group(1) if m else None


def display(s):
    modes = xrandr(s)

    def extra(d):
        rows = []
        v = nvidia_version(s) if d.driver == "nvidia" else None
        if not v and d.module:
            v = s.line("/sys/module/%s/version" % d.module)
        rows.append(("Driver Version", v or NOT_AVAILABLE))
        for o, (res, rate) in sorted(modes.items()):
            rows.append(("Resolution (%s)" % o, "%s x %s, %s Hz" % (res.split("x")[0], res.split("x")[1], rate)
                         if "x" in res else res))
        return rows
    return blocks(s, cat(s, "display"), extra)


def audio_codecs(s):
    rows = []
    for c in s.listdir("/proc/asound"):
        if not re.match(r"card\d+$", c):
            continue
        for f in s.listdir("/proc/asound/" + c):
            if f.startswith("codec#"):
                d = kv(s.read("/proc/asound/%s/%s" % (c, f), 4096))
                rows.append((d.get("Codec", NOT_AVAILABLE), d.get("Vendor Id", ""), c + " " + f, "OK"))
    return rows


def sound(s):
    rows = []
    cards = (s.read("/proc/asound/cards") or "").splitlines()
    for ln in cards:
        m = re.match(r"\s*(\d+) \[(\S+)\s*\]: (.*)", ln)
        if m:
            rows.append((m.group(3).strip(), "card%s (%s)" % (m.group(1), m.group(2)), "OK"))
    for ln in s.cmd("pactl-cards", ["pactl", "list", "cards", "short"], timeout=4).splitlines():
        p = ln.split("\t")
        if len(p) >= 2:
            rows.append((p[1], "PipeWire card %s" % p[0], "OK"))
    return rows


def addresses(s):
    out = {}
    for ln in s.cmd("ip-addr", ["ip", "-o", "addr", "show"]).splitlines():
        p = ln.split()
        if len(p) >= 4:
            out.setdefault(p[1].rstrip(":"), []).append(p[3])
    return out


def net_adapters(s):
    addrs = addresses(s)
    rows = []
    for n in s.listdir("/sys/class/net"):
        base = "/sys/class/net/%s/" % n
        if rows:
            rows.append(("", ""))
        rows += [("Name", n),
                 ("Adapter Type", "Loopback" if n == "lo" else ("Wireless" if s.listdir(base + "wireless")
                                                                   else "Ethernet 802.3")),
                 ("MAC Address", (s.line(base + "address") or NOT_AVAILABLE).upper()),
                 ("State", (s.line(base + "operstate") or NOT_AVAILABLE).capitalize())]
        sp = s.line(base + "speed")
        if sp.lstrip("-").isdigit() and int(sp) > 0:
            rows.append(("Speed", "%d Mbps" % int(sp)))
        drv = os.path.basename(s.readlink(base + "device/driver"))
        if drv:
            rows.append(("Driver", drv))
        for a in addrs.get(n, []):
            rows.append(("IP Address", a))
    return rows


def protocols(s):
    rows = []
    for ln in (s.read("/proc/net/protocols") or "").splitlines()[1:]:
        p = ln.split()
        if p:
            rows.append((p[0], p[2] if len(p) > 2 else ""))
    return rows


def lsblk(s):
    t = s.cmd("lsblk", ["lsblk", "-J", "-b", "-o", "NAME,TYPE,SIZE,FSTYPE,MOUNTPOINT,LABEL,MODEL,RM,RO"])
    try:
        return json.loads(t).get("blockdevices", [])
    except ValueError:
        return []


def _walk(devs):
    for d in devs:
        yield d
        for c in _walk(d.get("children") or []):
            yield c


def drives(s):
    rows = []
    for d in _walk(lsblk(s)):
        if not d.get("fstype") or d.get("fstype") == "swap" and not d.get("mountpoint"):
            continue
        if rows:
            rows.append(("", ""))
        rows += [("Drive", "/dev/" + d["name"]), ("Description", {"part": "Partition", "disk": "Disk", "crypt": "Encrypted volume", "lvm": "Logical volume", "rom": "CD-ROM"}.get(d.get("type"), (d.get("type") or "").capitalize())),
                 ("File System", d.get("fstype") or ""), ("Volume Name", d.get("label") or ""),
                 ("Size", size_text(d.get("size"))), ("Mounted At", d.get("mountpoint") or "(not mounted)")]
        mp = d.get("mountpoint")
        if mp and not s.fake:
            try:
                st = os.statvfs(mp)
                rows.append(("Free Space", size_text(st.f_bavail * st.f_frsize)))
            except OSError:
                pass
    return rows


def disks(s):
    rows = []
    for d in lsblk(s):
        if d.get("type") != "disk":
            continue
        if rows:
            rows.append(("", ""))
        parts = [c for c in d.get("children") or [] if c.get("type") == "part"]
        rows += [("Description", "Disk drive"), ("Model", (d.get("model") or NOT_AVAILABLE).strip()),
                 ("Name", "/dev/" + d["name"]), ("Media Type", "Removable media" if d.get("rm") in (True, "1", 1)
                                                  else "Fixed hard disk media"),
                 ("Partitions", str(len(parts))), ("Size", size_text(d.get("size"))),
                 ("SMART", "Needs root to read")]
    return rows


def problems(s):
    return [(d.name, "/sys" + d.devpath if d.devpath else d.id, d.problem[1])
            for d in sorted(s.hw().visible(False), key=lambda d: d.name.lower()) if d.problem]


def usb(s):
    return [(d.name, "/sys" + d.devpath if d.devpath else d.id)
            for d in cat(s, "usb", "usbdevice")]


def printing(s):
    return [(d.name, d.extra.get("Port", "") if isinstance(d.extra, dict) else "", "OK")
            for d in cat(s, "printqueue")]


# ------------------------------------------------------------------ Software Environment
def modules(s):
    rows = []
    for ln in (s.read("/proc/modules") or "").splitlines():
        p = ln.split()
        if len(p) >= 5:
            used = p[3].strip(",-") or ""
            rows.append((p[0], size_text(int(p[1])) if p[1].isdigit() else p[1],
                         {"Live": "Running", "Loading": "Starting", "Unloading": "Stopping"}.get(p[4], p[4]),
                         used.replace(",", ", "), "Kernel Driver", "OK"))
    rows.sort(key=lambda r: r[0])
    return rows


def environment(s):
    rows = []
    try:
        user = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        user = str(os.getuid())
    for k, v in sorted(hide_secrets(s.environ()).items()):
        if not session_var(k):         # the AI session's own variables: not even the name
            rows.append((k, v, "<%s>" % user))
    return rows


def print_jobs(s):
    rows = []
    for ln in s.cmd("lpstat-jobs", ["lpstat", "-o"]).splitlines():
        p = ln.split(None, 3)
        if len(p) >= 2:
            rows.append((p[0], p[1], p[2] if len(p) > 2 else "", p[3] if len(p) > 3 else ""))
    return rows


TCP_STATES = {"01": "Established", "02": "SYN sent", "03": "SYN received", "04": "FIN wait 1",
              "05": "FIN wait 2", "06": "Time wait", "07": "Close", "08": "Close wait",
              "09": "Last ACK", "0A": "Listening", "0B": "Closing"}


def _addr(hexa):
    ip, port = hexa.split(":")
    port = int(port, 16)
    if len(ip) == 8:
        b = bytes.fromhex(ip)[::-1]
        return "%s:%d" % (".".join(str(x) for x in b), port)
    words = [bytes.fromhex(ip[i:i + 8])[::-1].hex() for i in range(0, 32, 8)]
    h = "".join(words)
    groups = [h[i:i + 4].lstrip("0") or "0" for i in range(0, 32, 4)]
    txt = ":".join(groups)
    txt = re.sub(r"(^|:)0(:0)+(:|$)", "::", txt, count=1)
    return "[%s]:%d" % (txt, port)


def connections(s):
    rows = []
    counts = {}
    for proto in ("tcp", "tcp6", "udp", "udp6"):
        for ln in (s.read("/proc/net/" + proto) or "").splitlines()[1:]:
            p = ln.split()
            if len(p) < 4:
                continue
            st = TCP_STATES.get(p[3], p[3]) if proto.startswith("tcp") else ("Listening" if p[2].endswith(":0000") else "Connected")
            counts[(proto.upper(), st)] = counts.get((proto.upper(), st), 0) + 1
            if st == "Listening":
                rows.append((proto.upper(), _addr(p[1]), "", st))
    unix = max(0, len((s.read("/proc/net/unix") or "").splitlines()) - 1)
    summary_rows = [(pr, "%d connection(s)" % n, "", st) for (pr, st), n in sorted(counts.items())]
    summary_rows.append(("UNIX", "%d socket(s)" % unix, "", "All"))
    return summary_rows + [("", "", "", "")] + sorted(rows)


def processes(s):
    rows = []
    me = os.getuid()
    clk = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
    boot = None
    for ln in (s.read("/proc/stat") or "").splitlines():
        if ln.startswith("btime "):
            boot = int(ln.split()[1])
    for pid in s.listdir("/proc"):
        if not pid.isdigit():
            continue
        base = "/proc/%s/" % pid
        st = s.read(base + "stat", 4096)
        status = kv(s.read(base + "status", 8192))
        if not st or not status:
            continue
        try:
            rp = st.rindex(")")
            f = st[rp + 2:].split()
            nice = int(f[16])
            start = int(f[19]) / clk
        except (ValueError, IndexError):
            nice, start = 0, None
        uid = int((status.get("Uid", "0").split() or ["0"])[0])
        try:
            uname = pwd.getpwuid(uid).pw_name
        except KeyError:
            uname = str(uid)
        exe = s.readlink(base + "exe") if (uid == me or s.fake) else ""
        rss = status.get("VmRSS", "")
        started = ""
        if boot and start is not None:
            started = datetime.datetime.fromtimestamp(boot + start).strftime("%Y-%m-%d %H:%M:%S")
        rows.append((status.get("Name", "?"), exe or "(not readable)" if uid != me and not s.fake else exe,
                     pid, str(nice), rss, status.get("Threads", ""), uname, started))
    rows.sort(key=lambda r: (r[0].lower(), int(r[2])))
    return rows


def loaded_modules(s, pid=None):
    if pid is None:
        return []
    seen = []
    for ln in (s.read("/proc/%s/maps" % pid) or "").splitlines():
        p = ln.split(None, 5)
        if len(p) == 6 and p[5].startswith("/") and ".so" in p[5] and p[5] not in seen:
            seen.append(p[5])
    out = []
    for path in seen:
        try:
            sz = size_text(os.path.getsize(s.path(path)))
        except OSError:
            sz = NOT_AVAILABLE
        out.append((os.path.basename(path), path, sz))
    parts = s.parts()
    return [tuple(scrub(v, parts) for v in r) for r in out]


def _units(s, user):
    name = "units-user" if user else "units-system"
    argv = ["systemctl"] + (["--user"] if user else []) + ["list-units", "--type=service", "--all",
                                                            "--no-legend", "--plain", "--no-pager"]
    files = {}
    fname = "unitfiles-user" if user else "unitfiles-system"
    for ln in s.cmd(fname, ["systemctl"] + (["--user"] if user else []) +
                    ["list-unit-files", "--type=service", "--no-legend", "--plain", "--no-pager"]).splitlines():
        p = ln.split()
        if len(p) >= 2:
            files[p[0]] = p[1]
    rows = []
    for ln in s.cmd(name, argv).splitlines():
        p = ln.split(None, 4)
        if len(p) >= 4:
            rows.append((p[4] if len(p) > 4 else p[0], p[0], p[3].capitalize(), p[2].capitalize(),
                         files.get(p[0], "static").capitalize(), "User" if user else "System"))
    return rows


def services(s):
    rows = _units(s, False) + _units(s, True)
    rows.sort(key=lambda r: r[0].lower())
    return rows


def _desktop_files(s, d):
    out = []
    for n in s.listdir(d):
        if n.endswith(".desktop"):
            t = s.read(d + "/" + n, 65536) or ""
            sec = t.split("[Desktop Entry]", 1)[-1].split("\n[", 1)[0]
            out.append((n, kv(sec, "=")))
    return out


def program_groups(s):
    groups = {}
    for d in ("/usr/share/applications", HOME + "/.local/share/applications" if not s.fake
              else "/home/user/.local/share/applications"):
        for n, e in _desktop_files(s, d):
            if e.get("NoDisplay", "").lower() == "true" or e.get("Type", "Application") != "Application":
                continue
            c = [x for x in e.get("Categories", "").split(";") if x] or ["Other"]
            main = next((x for x in c if x in ("AudioVideo", "Development", "Education", "Game", "Graphics",
                                               "Network", "Office", "Science", "Settings", "System",
                                               "Utility")), c[0])
            groups.setdefault(main, []).append(e.get("Name", n))
    return [(g, "%d program(s)" % len(v), ", ".join(sorted(v)[:8]) + (" ..." if len(v) > 8 else ""))
            for g, v in sorted(groups.items())]


def startup(s):
    rows = []
    home = HOME if not s.fake else "/home/user"
    try:
        user = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        user = str(os.getuid())
    own = {}
    for n, e in _desktop_files(s, home + "/.config/autostart"):
        own[n] = e
    for d, who in (("/etc/xdg/autostart", "Public"), (home + "/.config/autostart", user)):
        for n, e in _desktop_files(s, d):
            if who == "Public" and n in own:
                continue                     # the user's own copy wins
            if e.get("Hidden", "").lower() == "true" or e.get("X-GNOME-Autostart-enabled", "").lower() == "false":
                continue
            only = e.get("OnlyShowIn", "")
            if only and "XFCE" not in only.upper():
                continue
            if "XFCE" in e.get("NotShowIn", "").upper():
                continue
            rows.append((e.get("Name", n), e.get("Exec", ""), who, d + "/" + n))
    for ln in s.cmd("unitfiles-user-enabled", ["systemctl", "--user", "list-unit-files", "--state=enabled",
                                                "--no-legend", "--plain", "--no-pager"]).splitlines():
        p = ln.split()
        if p and not p[0].endswith(".target") and not p[0].endswith(".socket"):
            rows.append((p[0], "systemd user unit", user, "systemctl --user"))
    rows.sort(key=lambda r: r[0].lower())
    return rows


def crashes(s):
    rows = []
    for ln in s.cmd("coredumpctl", ["coredumpctl", "list", "--no-pager", "--no-legend", "-r",
                                    "--since=-30d"], timeout=8).splitlines():
        p = ln.split()
        # Sun 2026-11-15 10:00:00 EET 1234 1000 1000 SIGSEGV present /usr/bin/x 1.2M
        if len(p) >= 10:
            rows.append(("%s %s" % (p[1], p[2]), "Application crash (%s)" % p[7], p[9], "PID %s, %s" % (p[4], p[8])))
    return rows[:200]


# ------------------------------------------------------------------ the tree
class Page:
    def __init__(self, name, columns=None, fn=None, note="", children=()):
        self.name = name
        self.columns = columns
        self.fn = fn
        self.note = note
        self.children = list(children)


IV = ("Item", "Value")
EVENT_NOTE = "Recent crashes (core dumps of the last 30 days); details in Event Viewer."


def tree():
    P = Page
    return [
        P("System Summary", IV, summary, children=[
            P("Hardware Resources", children=[
                P("Conflicts/Sharing", ("Resource", "Device"), sharing,
                  note="Interrupt lines shared by more than one device."),
                P("DMA", ("Resource", "Device", "Status"), dma),
                P("Forced Hardware", ("Device", "PNP Device ID"), lambda s: [],
                  note="Linux assigns resources itself: nothing is forced."),
                P("I/O", ("Resource", "Device", "Status"), ioports),
                P("IRQs", ("Resource", "Device", "Status"), irqs),
                P("Memory", ("Resource", "Device", "Status"), iomem,
                  note="The kernel shows memory addresses only to root."),
            ]),
            P("Components", children=[
                P("Multimedia", children=[
                    P("Audio Codecs", ("Codec", "Vendor ID", "Location", "Status"), audio_codecs),
                    P("Sound Device", ("Name", "Device", "Status"), sound),
                ]),
                P("Display", IV, display),
                P("Infrared", IV, lambda s: []),
                P("Input", children=[
                    P("Keyboard", IV, lambda s: blocks(s, cat(s, "keyboard"))),
                    P("Pointing Device", IV, lambda s: blocks(s, cat(s, "mouse"))),
                ]),
                P("Network", children=[
                    P("Adapter", IV, net_adapters),
                    P("Protocol", ("Name", "Sockets"), protocols),
                ]),
                P("Ports", children=[
                    P("Serial", IV, lambda s: blocks(s, cat(s, "ports"))),
                ]),
                P("Storage", children=[
                    P("Drives", IV, drives),
                    P("Disks", IV, disks),
                ]),
                P("Printing", ("Name", "Port Name", "Status"), printing),
                P("Problem Devices", ("Device", "PNP Device ID", "Error Code"), problems,
                  note="The devices Device Manager marks with a yellow sign."),
                P("USB", ("Device", "PNP Device ID"), usb),
            ]),
            P("Software Environment", children=[
                P("System Drivers", ("Name", "Size", "State", "Used By", "Type", "Status"), modules),
                P("Environment Variables", ("Variable", "Value", "User Name"), environment,
                  note="Values that look like secrets are hidden."),
                P("Print Jobs", ("Document", "Owner", "Size", "Submitted"), print_jobs),
                P("Network Connections", ("Protocol", "Local Address", "Remote Address", "State"), connections),
                P("Running Tasks", ("Name", "Path", "Process ID", "Priority", "Memory", "Threads",
                                    "User", "Start Time"), processes,
                  note="Right-click a task to see its loaded modules."),
                P("Loaded Modules", ("Name", "Path", "Size"), lambda s: [],
                  note="Choose a task in Running Tasks and use Show loaded modules."),
                P("Services", ("Display Name", "Name", "State", "Status", "Start Mode", "Service Type"), services),
                P("Program Groups", ("Group Name", "Count", "Programs"), program_groups),
                P("Startup Programs", ("Program", "Command", "User Name", "Location"), startup,
                  note="Change these in NFUA Startup."),
                P("Error Reporting", ("Time", "Type", "Program", "Details"), crashes, note=EVENT_NOTE),
            ]),
        ]),
    ]


def walk(pages, path=()):
    for p in pages:
        yield path + (p.name,), p
        for x in walk(p.children, path + (p.name,)):
            yield x


def find_page(name, pages=None):
    pages = pages or tree()
    low = (name or "").strip().lower()
    for path, p in walk(pages):
        if p.name.lower() == low or " > ".join(path).lower() == low:
            return path, p
    return None, None


def rows_of(s, page):
    if page.fn is None:
        return []
    try:
        parts = s.parts()
        return [tuple(scrub("" if v is None else str(v), parts) for v in r) for r in page.fn(s)]
    except Exception as e:                 # one broken reader never takes the window down
        return [("Error", scrub("Cannot read: %r" % e, s.parts()))]


def export_text(s, pages, start=None):
    """The classic File > Export layout: '[Category]', the column names, the rows, tab separated."""
    out = ["System Information report written at: %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
           "System Name: %s" % (s.line("/etc/hostname") if s.fake else os.uname().nodename), ""]
    for path, p in walk(pages):
        if start and path[:len(start)] != tuple(start):
            continue
        out.append("[%s]" % p.name)
        out.append("")
        if p.columns:
            rows = rows_of(s, p)
            out.append("\t".join(p.columns))
            out.append("")
            for r in rows:
                out.append("\t".join(r))
            if p.note:
                out.append("")
                out.append(p.note)
        out.append("")
    return "\n".join(out) + "\n"
