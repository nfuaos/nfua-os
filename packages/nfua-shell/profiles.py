"""Hardware profiles for `nfua-shell --test <app> --profile vm|laptop|small|intel|amd|all`.

A profile run gives every suite of the run:
  * NFUA_SYSROOT   a fake /sys + /proc tree of that kind of machine (nfua_common.hw reads through it;
                   an app that does not use it yet simply ignores it);
  * PATH           the sudo shim, then a stand-in tool folder: a link to every program of the caller's
                   PATH except the optional tools that machine lacks (vm: no nvidia-smi, ddcutil, smartctl,
                   sensors, mangohud ...); NFUA_TEST_TOOLS names that folder, NFUA_TEST_NO_TOOLS the
                   missing names (for test helpers that build their own PATH, like nfua_common's hidden);
  * small only     NFUA_TEST_SCREEN=WxH and NFUA_TEST_SCALE=1 (QT_SCREEN_SCALE_FACTORS / GDK_SCALE = 1),
                   and an `Xvfb` wrapper in the tool folder that starts any Xvfb found through PATH at that
                   size.  Helpers that start Xvfb by a fixed PATH (nfua_common.testing.hidden up to 0.2.x)
                   keep their own size until they read NFUA_TEST_SCREEN: the report says so per suite.

Generic checks (report only, they never change a suite's verdict):
  * a Python traceback anywhere in the suite's output;
  * on every private X screen the suite starts (its Xvfb, seen in the suite's process tree): any viewable
    window bigger than the screen, or reaching outside it (clipped), read with xwininfo once a second;
  * widgets outside their window, from NFUA_TEST_GEOMETRY_LOG (JSON lines {"window", "widget", "rect",
    "parent"} written by the library's Qt hook, when it has one).
"""
import json
import os
import re
import subprocess
import threading
import time

PROFILES = ("vm", "laptop", "small", "intel", "amd")
SMALL_SCREENS = ("1366x768", "1280x800")

# optional tools each kind of machine does not have (the brief: vm lacks all of them)
MISSING = {
    "vm": ("nvidia-smi", "nvidia-settings", "ddcutil", "smartctl", "sensors", "mangohud", "nvme", "hddtemp"),
    "laptop": ("ddcutil", "mangohud", "nvidia-settings"),
    "small": ("ddcutil", "mangohud", "nvidia-smi", "nvidia-settings"),
    "intel": ("nvidia-smi", "nvidia-settings"),
    "amd": ("nvidia-smi", "nvidia-settings"),
}

# (vendor, model name, physical cores, threads, has battery, backlight name, DMI vendor, DMI product, mem kB, virt)
MACHINES = {
    "vm": ("AuthenticAMD", "QEMU Virtual CPU version 2.5+", 4, 4, False, None, "QEMU",
           "Standard PC (Q35 + ICH9, 2009)", 4 * 1024 * 1024, True),
    "laptop": ("GenuineIntel", "12th Gen Intel(R) Core(TM) i7-1260P", 12, 16, True, "intel_backlight", "LENOVO",
               "ThinkPad T14 Gen 3", 16 * 1024 * 1024, False),
    "small": ("GenuineIntel", "Intel(R) Celeron(R) N4020 CPU @ 1.10GHz", 2, 2, True, "intel_backlight", "HP",
              "HP Laptop 14s-dq0xxx", 4 * 1024 * 1024, False),
    "intel": ("GenuineIntel", "13th Gen Intel(R) Core(TM) i5-13600K", 14, 20, False, None, "Micro-Star International Co., Ltd.",
              "MS-7D25", 32 * 1024 * 1024, False),
    "amd": ("AuthenticAMD", "AMD Ryzen 7 7700X 8-Core Processor", 8, 16, False, None, "ASUS",
            "System Product Name", 32 * 1024 * 1024, False),
}


def variants(name):
    """--profile NAME -> [{"profile", "screen" or None, "label"}]; `all` = every profile once, in order."""
    names = PROFILES if name == "all" else (name,)
    out = []
    for p in names:
        if p not in PROFILES:
            raise SystemExit("--profile: one of %s or all (not %r)" % ("|".join(PROFILES), p))
        if p == "small":
            out += [{"profile": p, "screen": s, "label": "small@" + s} for s in SMALL_SCREENS]
        else:
            out.append({"profile": p, "screen": None, "label": p})
    return out


def _write(root, rel, text):
    path = os.path.join(root, rel.lstrip("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def build_sysroot(root, profile):
    """Write the fake /sys + /proc tree of `profile` under `root` (rebuilt each run)."""
    vendor, model, cores, threads, battery, backlight, dmi_v, dmi_p, mem, virt = MACHINES[profile]
    smt = threads // cores if threads % cores == 0 else 1
    # Intel hybrid (threads != multiple of cores): P cores with 2 threads first, then E cores with 1
    p_cores = threads - cores if threads % cores else 0
    cpus, core = [], 0
    if p_cores:
        for c in range(p_cores):
            cpus += [(c * 2, c, "P"), (c * 2 + 1, c, "P")]
        for c in range(cores - p_cores):
            cpus.append((p_cores * 2 + c, p_cores + c, "E"))
    else:
        for t in range(smt):
            cpus += [(t * cores + c, c, "") for c in range(cores)]
    cpus.sort()
    flags = "fpu vme de pse tsc msr pae mce cx8 apic sep mtrr pge cmov sse sse2 ht syscall nx lm" + \
        (" hypervisor" if virt else "")
    info = []
    for n, c, kind in cpus:
        info.append("processor\t: %d\nvendor_id\t: %s\nmodel name\t: %s\nphysical id\t: 0\nsiblings\t: %d\n"
                    "core id\t\t: %d\ncpu cores\t: %d\ncpu MHz\t\t: 2400.000\nflags\t\t: %s\n" % (
                        n, vendor, model, threads, c, cores, flags))
        sib = ",".join(str(m) for m, cc, _k in cpus if cc == c)
        base = "sys/devices/system/cpu/cpu%d" % n
        _write(root, base + "/topology/core_id", "%d\n" % c)
        _write(root, base + "/topology/physical_package_id", "0\n")
        _write(root, base + "/topology/thread_siblings_list", sib + "\n")
        _write(root, base + "/topology/core_cpus_list", sib + "\n")
        _write(root, base + "/online", "1\n")
        _write(root, base + "/cache/index3/shared_cpu_list", "0-%d\n" % (threads - 1))
        if kind:
            _write(root, base + "/cpu_capacity", "1024\n" if kind == "P" else "640\n")
    _write(root, "proc/cpuinfo", "\n".join(info))
    rng = "0-%d\n" % (threads - 1)
    for f in ("online", "present", "possible"):
        _write(root, "sys/devices/system/cpu/" + f, rng)
    _write(root, "sys/devices/system/cpu/smt/active", "1\n" if smt > 1 or p_cores else "0\n")
    _write(root, "sys/devices/system/cpu/smt/control", "on\n" if smt > 1 or p_cores else "notsupported\n")
    _write(root, "proc/meminfo", "MemTotal:       %d kB\nMemFree:        %d kB\nMemAvailable:   %d kB\n"
           "SwapTotal:      0 kB\nSwapFree:       0 kB\n" % (mem, mem // 2, mem * 3 // 4))
    _write(root, "sys/class/dmi/id/sys_vendor", dmi_v + "\n")
    _write(root, "sys/class/dmi/id/product_name", dmi_p + "\n")
    _write(root, "sys/class/dmi/id/chassis_type", ("1" if virt else "10" if battery else "3") + "\n")
    _write(root, "sys/class/power_supply/AC/type", "Mains\n") if battery else None
    if battery:
        _write(root, "sys/class/power_supply/AC/online", "1\n")
        b = "sys/class/power_supply/BAT0/"
        for k, v in (("type", "Battery"), ("status", "Discharging"), ("capacity", "57"), ("present", "1"),
                     ("energy_full", "50000000"), ("energy_now", "28500000"), ("power_now", "7000000")):
            _write(root, b + k, v + "\n")
        _write(root, "proc/acpi/button/lid/LID0/state", "state:      open\n")
    else:
        os.makedirs(os.path.join(root, "sys/class/power_supply"), exist_ok=True)
    if backlight:
        _write(root, "sys/class/backlight/%s/max_brightness" % backlight, "19200\n")
        _write(root, "sys/class/backlight/%s/brightness" % backlight, "9600\n")
        _write(root, "sys/class/backlight/%s/type" % backlight, "raw\n")
    else:
        os.makedirs(os.path.join(root, "sys/class/backlight"), exist_ok=True)
    if virt:
        os.makedirs(os.path.join(root, "sys/class/hwmon"), exist_ok=True)       # no sensors at all
        _write(root, "sys/hypervisor/type", "kvm\n")
    else:
        hw = "sys/class/hwmon/hwmon0/"
        _write(root, hw + "name", ("k10temp" if vendor == "AuthenticAMD" else "coretemp") + "\n")
        _write(root, hw + "temp1_input", "45000\n")
        _write(root, hw + "temp1_label", ("Tctl" if vendor == "AuthenticAMD" else "Package id 0") + "\n")
    _write(root, "PROFILE", json.dumps({"profile": profile, "vendor": vendor, "model": model, "cores": cores,
                                        "threads": threads, "battery": battery, "backlight": backlight,
                                        "virtual": virt}) + "\n")
    return root


XVFB_WRAPPER = """#!/bin/sh
# nfua-shell --profile stand-in: Xvfb at the profile's screen size (any -screen N WxHxD is rewritten)
size=%s
n=$#; i=0; want=0
for a in "$@"; do
  i=$((i+1))
  if [ "$want" = 2 ]; then
    depth=${a##*x}; case "$a" in *x*x*) a="${size}x${depth}";; *) a="$size";; esac; want=0
  elif [ "$want" = 1 ]; then want=2
  elif [ "$a" = "-screen" ]; then want=1
  fi
  set -- "$@" "$a"
done
shift "$n"
exec %s "$@"
"""


def build_tools(folder, path, missing, screen=None, skip=()):
    """A stand-in tool folder: a link per program found on `path` (first one wins) except `missing`;
    with `screen` an Xvfb wrapper at that size.  Returns the folder."""
    os.makedirs(folder)
    seen = set(missing)
    real_xvfb = None
    for d in path.split(":"):
        if not d or d in skip or not os.path.isdir(d):
            continue
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            if n in seen or "/" in n:
                continue
            p = os.path.join(d, n)
            if not os.access(p, os.X_OK) or os.path.isdir(p):
                continue
            seen.add(n)
            if n == "Xvfb" and screen:
                real_xvfb = p
                continue
            os.symlink(p, os.path.join(folder, n))
    if screen:
        with open(os.path.join(folder, "Xvfb"), "w") as f:
            f.write(XVFB_WRAPPER % (screen, real_xvfb or "/usr/bin/Xvfb"))
        os.chmod(os.path.join(folder, "Xvfb"), 0o755)
    return folder


def prepare(variant, base, path, skip=()):
    """Build the variant's sysroot + tool folder under `base`; returns the env additions."""
    root = os.path.join(base, variant["label"])
    sysroot = build_sysroot(os.path.join(root, "sysroot"), variant["profile"])
    missing = MISSING[variant["profile"]]
    tools = build_tools(os.path.join(root, "bin"), path, missing, variant["screen"], skip)
    env = {"NFUA_TEST_PROFILE": variant["label"], "NFUA_SYSROOT": sysroot, "NFUA_TEST_TOOLS": tools,
           "NFUA_TEST_NO_TOOLS": ",".join(missing), "PATH": tools}
    if variant["screen"]:
        env.update(NFUA_TEST_SCREEN=variant["screen"], NFUA_TEST_SCALE="1", QT_SCREEN_SCALE_FACTORS="1",
                   GDK_SCALE="1")
    return env


def suite_env(env, variant, log_dir, suite_label):
    """The suite's environment with the profile's additions (geometry log per suite)."""
    env = dict(env)
    env.update(variant["env"])
    env["NFUA_TEST_GEOMETRY_LOG"] = os.path.join(log_dir, "%s.geometry.jsonl" % suite_label.replace(":", "-"))
    return env


# ---------------------------------------------------------------- generic checks
EXC_LINE = re.compile(r"^(\w+\.)*[A-Z]\w*(Error|Exception|Exit|Interrupt|Warning|Iteration)(: .*)?$")
TRACEBACK = re.compile(r"Traceback \(most recent call last\):")
WIN_LINE = re.compile(r'^\s*(0x[0-9a-f]+) (".*?"|\(has no name\)):?.*?\s(\d+)x(\d+)[+-]-?\d+[+-]-?\d+\s+([+-]-?\d+)([+-]-?\d+)\s*$')
SCREEN_ARG = re.compile(r"^(\d+)x(\d+)")


def tracebacks(text):
    """[(line no, the exception line)] of every Python traceback in `text`."""
    lines = text.splitlines()
    out = []
    for i, l in enumerate(lines):
        if TRACEBACK.search(l):
            last = next((m.strip() for m in lines[i + 1:i + 60] if EXC_LINE.match(m)), "")
            out.append((i + 1, last[:140]))
    return out


def xvfb_screen(pid):
    """(display, w, h) of an Xvfb pid from its command line, or None."""
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            argv = f.read().decode(errors="replace").split("\0")
    except OSError:
        return None
    disp = next((a for a in argv[1:] if a.startswith(":") and a[1:].isdigit()), None)
    w = h = None
    if "-screen" in argv:
        i = argv.index("-screen")
        m = SCREEN_ARG.match(argv[i + 2]) if i + 2 < len(argv) else None
        if m:
            w, h = int(m.group(1)), int(m.group(2))
    if disp is None:
        return None
    return disp, w or 1280, h or 1024          # Xvfb's own default screen is 1280x1024


def _x_env(display):
    return {"PATH": "/usr/bin:/bin", "DISPLAY": display, "HOME": os.environ.get("HOME", "/")}


def coord(text):
    """xwininfo's "+10", "-50" and "+-1" (a negative offset written after a plus) -> int."""
    return int(text[1:]) if text.startswith("+") else int(text)


def viewable(display, wid):
    try:
        out = subprocess.run(["xwininfo", "-id", wid], env=_x_env(display), capture_output=True, text=True,
                             timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "IsViewable" in out


def screen_findings(display, sw, sh):
    """[(wid, name, w, h, x, y, what)] of viewable windows bigger than the screen or reaching outside it."""
    try:
        out = subprocess.run(["xwininfo", "-root", "-tree"], env=_x_env(display), capture_output=True, text=True,
                             timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    found = []
    for line in out.splitlines():
        m = WIN_LINE.match(line)
        if not m:
            continue
        wid, name = m.group(1), m.group(2)
        w, h, x, y = int(m.group(3)), int(m.group(4)), coord(m.group(5)), coord(m.group(6))
        if w <= 1 or h <= 1 or name == "(has no name)":
            continue
        what = None
        if w > sw or h > sh:
            what = "bigger than the screen"
        elif x + w <= 0 or y + h <= 0 or x >= sw or y >= sh:
            continue                 # wholly off-screen = parked on purpose (xfwm4's helper at -2000-2000)
        elif x < 0 or y < 0 or x + w > sw or y + h > sh:
            what = "reaches outside the screen (clipped)"
        if what and viewable(display, wid):
            found.append((wid, name.strip('"'), w, h, x, y, what))
    return found


class Watcher:
    """Polls the private X screens of one suite (its Xvfb pids) once a second for window geometry."""

    def __init__(self, want_screen=None):
        self.want = want_screen
        self.screens = {}            # pid -> (display, w, h)
        self.found = {}              # (display, wid, what) -> finding
        self.last = 0.0
        self.lock = threading.Lock()

    def poll(self, xvfb_pids):
        try:
            self._poll(xvfb_pids)
        except Exception as e:                  # report only: the watcher never breaks a suite
            self.errors = getattr(self, "errors", []) + ["watcher: %s: %s" % (type(e).__name__, e)]

    def _poll(self, xvfb_pids):
        if time.time() - self.last < 1.0:
            return
        self.last = time.time()
        for pid in xvfb_pids:
            if pid not in self.screens:
                s = xvfb_screen(pid)
                if s:
                    self.screens[pid] = s
            s = self.screens.get(pid)
            if not s:
                continue
            for wid, name, w, h, x, y, what in screen_findings(*s):
                key = (s[0], wid, what)
                if key not in self.found:
                    self.found[key] = {"screen": "%dx%d" % (s[1], s[2]), "window": name, "size": "%dx%d" % (w, h),
                                       "at": "%+d%+d" % (x, y), "what": what}

    def report(self, text, geometry_log=None):
        """The profile part of a suite result."""
        tb = tracebacks(text)
        geo = []
        if geometry_log and os.path.exists(geometry_log):
            with open(geometry_log, errors="replace") as f:
                for l in f:
                    try:
                        geo.append(json.loads(l))
                    except ValueError:
                        pass
        sizes = sorted({"%dx%d" % (w, h) for _d, w, h in self.screens.values()})
        applied = None
        if self.want:
            applied = bool(sizes) and all(s == self.want for s in sizes)
        problems = ["traceback at log line %d: %s" % (n, last or "?") for n, last in tb]
        problems += ["window %r %s at %s: %s (screen %s)" % (f["window"], f["size"], f["at"], f["what"], f["screen"])
                     for f in self.found.values()]
        problems += getattr(self, "errors", [])[:3]
        problems += ["widget %s of %r outside its window: %s" % (g.get("widget", "?"), g.get("window", "?"),
                                                                 g.get("rect", "?")) for g in geo]
        return {"screens": sizes, "want": self.want, "applied": applied, "problems": problems,
                "x_checked": bool(self.screens)}


def print_report(rows, say=print):
    """rows: [(variant label, result)] -> the per-app, per-profile report (report only)."""
    say("\nPROFILE REPORT (report only: it never changes a suite's verdict or the exit code)")
    width = max([len("%s:%s" % (r["app"], r["suite"])) for _l, r in rows] + [10])
    bad = 0
    for label, r in rows:
        p = r.get("profile") or {}
        probs = p.get("problems", [])
        bad += bool(probs) or not r["ok"]
        if not p.get("x_checked"):
            scr = "no X screen seen"
        else:
            scr = "screen " + ",".join(p.get("screens") or [])
            if p.get("want") and not p.get("applied"):
                scr += " (NOT the profile's %s: its X helper does not read NFUA_TEST_SCREEN yet)" % p["want"]
        verdict = "suite FAIL" if not r["ok"] else ("FINDINGS" if probs else "clean")
        say("%-14s %-*s  %-10s  %s" % (label, width, "%s:%s" % (r["app"], r["suite"]), verdict, scr))
        for pr in probs[:12]:
            say("    - " + pr)
        if len(probs) > 12:
            say("    - … %d more" % (len(probs) - 12))
        if not r["ok"]:
            say("    log: %s" % r["log"])
    say("%d of %d app/profile runs with a failed suite or findings" % (bad, len(rows)))
