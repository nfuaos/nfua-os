"""What the classic System window shows, read live from the system. No Qt, read-only.

Every file is read through root() (tests set NFUA_SETTINGS_ROOT to a tree of stand-in files);
with that variable set NO program is run: the two command outputs are then read from
<root>/cmd/dmidecode-memory and <root>/cmd/xfce4-session-version.
"""
import os
import re
import statistics

import store
import wire  # noqa: F401  (finds nfua-common)
from nfua_common import fmt



def _os_name():
    """The edition: os-release's NAME when it is an NFUA OS edition (NFUA OS Pro, NFUA OS Esports ...), else the
    shell's name for the system (nfua_common.brand.OS_NAME)."""
    try:
        import wire  # noqa: F401  (finds the library)
        from nfua_common import brand
        base = brand.OS_NAME
    except Exception:
        base = "NFUA OS"
    m = re.search(r'^NAME="?([^"\n]+)"?$', read("/etc/os-release"), re.M)
    if m and m.group(1).strip().startswith(base):
        return m.group(1).strip()
    return base

def root(path):
    return os.environ.get("NFUA_SETTINGS_ROOT", "") + path


_cache = {}                 # per process: what sudo -n dmidecode said (the memory modules do not change)


def sandboxed():
    return bool(os.environ.get("NFUA_SETTINGS_ROOT"))


def read(path):
    try:
        with open(root(path), encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def command(name, cmd):
    """Output of a program; from the stand-in file when a test root is set."""
    if sandboxed():
        return read("/cmd/" + name)
    if not store.which(cmd[0]):
        return ""
    rc, out, _err = store.run_split(cmd, timeout=3)
    return out if rc == 0 else ""


# ------------------------------------------------------------------ processor
def cpu_model():
    m = re.search(r"^model name\s*:\s*(.+)$", read("/proc/cpuinfo"), re.M)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""


def cpu_ghz():
    """The clock in GHz: the highest speed the cores may run at (cpufreq), else, with no
    frequency driver (a clock fixed in the BIOS), the middle of the cores' current speeds."""
    for name in ("cpuinfo_max_freq", "scaling_max_freq"):
        t = read("/sys/devices/system/cpu/cpu0/cpufreq/" + name).strip()
        if t.isdigit() and int(t) > 0:
            return int(t) / 1e6
    mhz = [float(v) for v in re.findall(r"^cpu MHz\s*:\s*([\d.]+)", read("/proc/cpuinfo"), re.M)]
    mhz = [v for v in mhz if v > 0]
    return statistics.median(mhz) / 1000 if mhz else None


def processor():
    model, ghz = cpu_model(), cpu_ghz()
    if not model:
        return "Not available"
    return "%s   %s GHz" % (model, fmt.num(ghz, 2)) if ghz else model


# ------------------------------------------------------------------ memory
def usable_bytes():
    m = re.search(r"^MemTotal:\s*(\d+)\s*kB", read("/proc/meminfo"), re.M)
    return int(m.group(1)) * 1024 if m else None


def installed_bytes():
    """Sum of the memory modules (SMBIOS, through sudo -n dmidecode); None when not readable."""
    if sandboxed():                                   # a test's stand-in file, read every time
        text = command("dmidecode-memory", ["sudo"])
    elif "mem" in _cache:
        text = _cache["mem"]
    else:
        sudo, _why = store.sudo_for("dmidecode")
        text = _cache["mem"] = command("dmidecode-memory", [sudo, "-n", "dmidecode", "-t", "17"]) if sudo else ""
    total = 0
    for num, unit in re.findall(r"^\s*Size:\s*(\d+)\s*([kMGT])B\b", text, re.M):
        total += int(num) * {"k": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}[unit]
    return total or None


def gb(n):
    return "%s GB" % fmt.num(n / (1 << 30), 1)


def memory():
    inst, use = installed_bytes(), usable_bytes()
    if inst and use and inst > use:
        return "%s (%s usable)" % (gb(inst), gb(use))
    if use:
        return gb(use)
    return gb(inst) if inst else "Not available"


# ------------------------------------------------------------------ the rest
def system_type():
    arch = os.uname().machine
    if arch in ("x86_64", "amd64"):
        return "64-bit Operating System, x64-based processor"
    if arch in ("aarch64", "arm64"):
        return "64-bit Operating System, ARM-based processor"
    if arch in ("i386", "i486", "i586", "i686"):
        return "32-bit Operating System, x86-based processor"
    return "Operating System for %s" % arch


def graphics():
    """Every graphics card, comma separated: NVIDIA cards by the driver's own name, the others (AMD, Intel,
    a VM's adapter; the other GPU of a hybrid laptop) from lspci."""
    base = root("/proc/driver/nvidia/gpus")
    try:
        cards = sorted(os.listdir(base))
    except OSError:
        cards = []
    names = []
    for c in cards:
        m = re.search(r"^Model:\s*(.+)$", read("/proc/driver/nvidia/gpus/%s/information" % c), re.M)
        if m:
            names.append(m.group(1).strip())
    nvidia_named = len(names)
    for line in command("lspci-mm", ["lspci", "-mm"]).splitlines():
        f = re.findall(r'"([^"]*)"', line)
        if len(f) >= 3 and re.search(r"VGA|3D|Display", f[0]):
            if nvidia_named and re.search(r"nvidia", f[1], re.I):
                continue                                  # already named by the driver
            names.append(("%s %s" % (f[1], f[2])).strip())
    return ", ".join(names)


def pen_touch():
    names = re.findall(r'^N: Name="([^"]*)"', read("/proc/bus/input/devices"), re.M)
    hit = [n for n in names if re.search(r"touch\s?screen|stylus|\bpen\b|wacom|digitizer", n, re.I)]
    if hit:
        return "Pen or Touch Input is available (%s)" % hit[0]
    return "No Pen or Touch Input is available for this Display"


def hostname():
    return read("/etc/hostname").strip() or os.uname().nodename


def description():
    m = re.search(r'^PRETTY_HOSTNAME="?([^"\n]*)', read("/etc/machine-info"), re.M)
    return m.group(1).strip() if m else ""


def workgroup():
    """The SMB workgroup of smb.conf; SMB's own default name when none is set."""
    m = re.search(r"^\s*workgroup\s*=\s*(\S.*?)\s*$", read("/etc/samba/smb.conf"), re.M | re.I)
    return m.group(1) if m else "WORKGROUP"


def os_name():
    m = re.search(r'^PRETTY_NAME="?([^"\n]+)', read("/etc/os-release"), re.M)
    return m.group(1).strip() if m else "Linux"


def kernel():
    return read("/proc/sys/kernel/osrelease").strip() or os.uname().release


def desktop():
    """'Xfce 4.20' from xfce4-session --version ('xfce4-session 4.20.4 (Xfce 4.20)')."""
    out = command("xfce4-session-version", ["xfce4-session", "--version"])
    m = re.search(r"\((Xfce [\d.]+)\)", out)
    return m.group(1) if m else ""


def real_system():
    """'Ubuntu 26.04.1 LTS · Xfce 4.20 · Linux 7.0.0-43' (the kernel without its flavour: -generic, -lowlatency ...)."""
    k = re.sub(r"-[a-z][a-z0-9]*$", "", kernel())
    return " · ".join(p for p in (os_name(), desktop(), "Linux " + k if k else "") if p)


def machine_id():
    t = read("/etc/machine-id").strip()
    return t[:8] + "…" if len(t) >= 8 else ""


def installed_on():
    """Day the system was installed (the installer's log folder), as a short date; '' when unknown."""
    try:
        return fmt.date(os.stat(root("/var/log/installer")).st_mtime)
    except OSError:
        return ""


def specs_block():
    """Clean sharable OS/CPU/GPU/RAM/Display summary with zero usernames, hostnames, IPs, or serials (M-123 #4)."""
    lines = [
        "OS: %s" % (real_system() or _os_name()),
        "CPU: %s" % processor(),
        "GPU: %s" % (graphics() or "Not available"),
        "RAM: %s" % memory(),
    ]
    disp = []
    if not sandboxed():
        try:
            import display
            for o in display.outputs(current=True):
                cur = o.get("current")
                if cur:
                    rate = fmt.num(cur["rate"], 0 if abs(cur["rate"] - round(cur["rate"])) < 0.1 else 2)
                    disp.append("%dx%d @ %s Hz" % (cur["w"], cur["h"], rate))
        except Exception:
            pass
    lines.append("Display: %s" % (", ".join(disp) if disp else "Not available"))
    return "\n".join(lines)


def collect():
    name = hostname()
    return {
        "edition": _os_name(),
        "real": real_system(),
        "processor": processor(),
        "memory": memory(),
        "type": system_type(),
        "graphics": graphics(),
        "pen": pen_touch(),
        "name": name,
        "full_name": name,
        "description": description(),
        "workgroup": workgroup(),
        "machine_id": machine_id(),
        "installed": installed_on(),
    }


if __name__ == "__main__":
    for k, v in collect().items():
        print("%-12s %s" % (k, v))
