#!/usr/bin/python3
"""0.2.8: nfua_common.hw against fake system roots ($NFUA_SYSROOT): this PC's shape, an Intel
hybrid laptop, a VM, a container, a 128-CPU box; tools through a stand-in PATH; xrandr text.
No display, nothing of the real machine is read (the sysroot is checked)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import json
import os
import shutil
import subprocess
import sys
import tempfile

from nfua_common import hw  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("hw")
BASE = os.path.join(os.environ.get("XDG_CACHE_HOME") or "/nonexistent", "hw-test")
os.makedirs(BASE, exist_ok=True)
TMP = tempfile.mkdtemp(prefix="hw-", dir=BASE)


def w(root, p, text):
    full = root + p
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write(text + "\n")


def make_cpus(root, cores, smt=1, l3_per=None, hybrid=None):
    """cores x smt CPUs: CPU ids core-major (core k -> k*smt .. k*smt+smt-1); L3 groups of l3_per
    cores; hybrid = number of P cores (the rest E, no SMT on E)."""
    n, cpu, ids = 0, "/sys/devices/system/cpu", []
    groups = []
    for k in range(cores):
        s = smt if (hybrid is None or k < hybrid) else 1
        sib = list(range(n, n + s))
        groups.append(sib)
        n += s
    for k, sib in enumerate(groups):
        l3 = None
        if l3_per:
            g = k // l3_per
            l3 = [x for gg in groups[g * l3_per:(g + 1) * l3_per] for x in gg]
        for c in sib:
            ids.append(c)
            w(root, "%s/cpu%d/topology/thread_siblings_list" % (cpu, c), hw.cpu_text(sib))
            w(root, "%s/cpu%d/topology/physical_package_id" % (cpu, c), "0")
            w(root, "%s/cpu%d/cache/index2/level" % (cpu, c), "2")
            if l3:
                w(root, "%s/cpu%d/cache/index3/level" % (cpu, c), "3")
                w(root, "%s/cpu%d/cache/index3/shared_cpu_list" % (cpu, c), hw.cpu_text(l3))
    w(root, cpu + "/online", hw.cpu_text(ids))
    if hybrid is not None:
        p = [x for g in groups[:hybrid] for x in g]
        w(root, "/sys/devices/cpu_core/cpus", hw.cpu_text(p))
        w(root, "/sys/devices/cpu_atom/cpus", hw.cpu_text([x for g in groups[hybrid:] for x in g]))
    return groups


def profile(name):
    root = os.path.join(TMP, name)
    os.makedirs(root)
    return root


# ---- the profiles
desk = profile("desktop")                                # this PC's shape: 16 cores, SMT off, 2 CCDs, NVIDIA
make_cpus(desk, 16, 1, l3_per=8)
w(desk, "/sys/class/dmi/id/sys_vendor", "Micro-Star International Co., Ltd.")
w(desk, "/sys/class/dmi/id/chassis_type", "3")
w(desk, "/proc/cpuinfo", "processor\t: 0\nmodel name\t: AMD Ryzen 9 5950X 16-Core Processor\nflags\t\t: fpu sse2 avx2")
w(desk, "/sys/class/hwmon/hwmon0/name", "k10temp")
w(desk, "/sys/class/hwmon/hwmon0/temp1_input", "45000")
w(desk, "/sys/bus/pci/devices/0000:2b:00.0/class", "0x030000")
w(desk, "/sys/bus/pci/devices/0000:2b:00.0/vendor", "0x10de")
w(desk, "/sys/bus/pci/devices/0000:2b:00.0/device", "0x2782")
w(desk, "/sys/bus/pci/devices/0000:2b:00.0/boot_vga", "1")
w(desk, "/sys/class/power_supply/hidpp_battery_0/type", "Battery")
w(desk, "/sys/class/power_supply/hidpp_battery_0/scope", "Device")       # a wireless mouse

lap = profile("laptop")                                  # Intel hybrid: 6 P cores with SMT + 8 E cores, iGPU + NVIDIA
make_cpus(lap, 14, 2, l3_per=14, hybrid=6)
w(lap, "/sys/class/dmi/id/sys_vendor", "LENOVO")
w(lap, "/sys/class/dmi/id/chassis_type", "10")
w(lap, "/proc/cpuinfo", "model name\t: 12th Gen Intel(R) Core(TM) i7-12700H\nflags\t\t: fpu")
w(lap, "/sys/class/power_supply/BAT0/type", "Battery")
w(lap, "/sys/class/power_supply/BAT0/capacity", "81")
w(lap, "/sys/class/power_supply/BAT0/status", "Discharging")
w(lap, "/sys/class/power_supply/AC/type", "Mains")
w(lap, "/sys/class/power_supply/AC/online", "0")
w(lap, "/proc/acpi/button/lid/LID0/state", "state:      open")
w(lap, "/sys/class/backlight/intel_backlight/max_brightness", "19200")
w(lap, "/sys/class/backlight/intel_backlight/brightness", "9600")
w(lap, "/sys/class/backlight/intel_backlight/type", "raw")
w(lap, "/sys/class/bluetooth/hci0/name", "hci0")
for slot, vid in (("0000:00:02.0", "0x8086"), ("0000:01:00.0", "0x10de")):
    w(lap, "/sys/bus/pci/devices/%s/class" % slot, "0x030000")
    w(lap, "/sys/bus/pci/devices/%s/vendor" % slot, vid)

vm = profile("vm")                                       # QEMU / KVM, 2 vCPUs, virtio GPU, no sensors
make_cpus(vm, 2, 1, l3_per=2)
w(vm, "/sys/class/dmi/id/sys_vendor", "QEMU")
w(vm, "/sys/class/dmi/id/product_name", "Standard PC (Q35 + ICH9, 2009)")
w(vm, "/sys/class/dmi/id/chassis_type", "1")
w(vm, "/proc/cpuinfo", "model name\t: QEMU Virtual CPU\nflags\t\t: fpu hypervisor")
w(vm, "/sys/bus/pci/devices/0000:00:01.0/class", "0x030000")
w(vm, "/sys/bus/pci/devices/0000:00:01.0/vendor", "0x1af4")

box = profile("container")
make_cpus(box, 4, 2)
w(box, "/.dockerenv", "")

big = profile("big")                                     # 64 cores x SMT, 8 CCDs
make_cpus(big, 64, 2, l3_per=8)

hv = profile("hyperv")
make_cpus(hv, 1, 1)
w(hv, "/sys/class/dmi/id/product_name", "Virtual Machine")

# ---- tools: a stand-in PATH
binp = os.path.join(TMP, "bin")
os.makedirs(binp)
for n in ("ddcutil", "pactl", "nvidia-smi", "sensors", "bluetoothctl"):
    with open(os.path.join(binp, n), "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(os.path.join(binp, n), 0o755)
os.environ["PATH"] = binp


def use(root):
    os.environ[hw.ENV_ROOT] = root


def test_basics():
    t.eq(hw.cpu_list("0-3,8,10-11"), [0, 1, 2, 3, 8, 10, 11], "cpu_list: the kernel's list form")
    t.eq(hw.cpu_text([0, 1, 2, 3, 8, 10, 11]), "0-3,8,10-11", "cpu_text: back again")
    t.eq((hw.cpu_list(""), hw.cpu_list("x")), ([], []), "cpu_list: nothing / rubbish -> []")
    use(desk)
    t.eq(hw.path("/sys/class/backlight"), desk + "/sys/class/backlight", "path(): under $NFUA_SYSROOT")
    use("")
    t.eq(hw.path("/sys"), "/sys", "...and the real path without it")


def test_desktop():
    use(desk)
    m = hw.machine()
    t.eq((m["kind"], m["laptop"], m["battery"], m["lid"]), ("bare", False, False, False),
         "desktop: bare metal, not a laptop (a wireless mouse's battery does not count)")
    c = hw.cpu()
    t.eq((c["count"], len(c["cores"]), c["smt"], len(c["l3"]), c["p_cores"]), (16, 16, False, 2, []),
         "this PC's shape: 16 CPUs, 16 cores, SMT off, two L3 groups (CCDs)")
    t.eq(c["model"], "AMD Ryzen 9 5950X 16-Core Processor", "...the model name")
    t.eq([hw.cpu_text(x) for x in hw.cpu_split(2)], ["0-7", "8-15"], "cpu_split(2): one CCD each (Game Mode's 0-7 / 8-15)")
    t.eq((hw.backlights(), hw.batteries(), hw.on_ac()), ([], [], None), "no panel backlight, no battery, no mains supply")
    t.eq([(s["name"], s["temps"]) for s in hw.sensors()], [("k10temp", 1)], "sensors(): the hwmon chips")
    t.eq([(g["vendor"], g["boot_vga"]) for g in hw.gpus_pci()], [("nvidia", True)], "gpus_pci(): the NVIDIA card")
    t.eq((hw.tool("ddcutil").state, hw.tool("nvidia-smi").ok, hw.tool("sensors").ok), ("available", True, True),
         "tools that are on PATH and can work here: available")
    sm = hw.tool("smartctl")
    t.eq((sm.state, sm.package, sm.path), ("missing", "smartmontools", None), "a tool not on PATH: missing, with its package")
    t.eq(sm.sentence, 'Disk health (SMART) needs smartctl, which is not installed (package "smartmontools").', "...and a friendly sentence")
    t.eq(hw.tool("bluetoothctl").state, "unsupported", "bluetoothctl installed but no adapter: unsupported")
    t.eq(hw.tool("frobnicate").state, "missing", "an unknown tool name: missing (no crash)")


def test_laptop():
    use(lap)
    m = hw.machine()
    t.eq((m["kind"], m["laptop"], m["battery"], m["lid"], m["chassis"]), ("bare", True, True, True, 10), "laptop: battery, lid, notebook chassis")
    t.eq(hw.batteries(), [{"name": "BAT0", "capacity": 81, "status": "Discharging", "model": ""}], "batteries()")
    t.eq(hw.on_ac(), False, "on_ac(): on battery")
    t.eq([(b["name"], b["max"], b["now"]) for b in hw.backlights()], [("intel_backlight", 19200, 9600)], "backlights(): the panel")
    c = hw.cpu()
    t.eq((c["count"], len(c["cores"]), c["smt"], len(c["p_cores"]), len(c["e_cores"])), (20, 14, True, 12, 8),
         "Intel hybrid: 20 CPUs, 14 cores, SMT on the P cores, 12 P CPUs, 8 E CPUs")
    sp = hw.cpu_split(2)
    t.eq(sp, [c["p_cores"], c["e_cores"]], "cpu_split(2) on a hybrid with one L3: P cores / E cores")
    t.ok(all(set(core) <= set(sp[0]) or set(core) <= set(sp[1]) for core in c["cores"]), "...never cutting a core's siblings apart")
    t.eq(sorted(g["vendor"] for g in hw.gpus_pci()), ["intel", "nvidia"], "hybrid graphics: Intel + NVIDIA")
    t.eq(hw.tool("bluetoothctl").state, "available", "an adapter: bluetoothctl available")
    t.eq((hw.tool("ddcutil").state, hw.tool("sensors").state), ("available", "unsupported"),
         "no hwmon in this fake: sensors unsupported; ddcutil fine on bare metal")


def test_vm():
    use(vm)
    m = hw.machine()
    t.eq((m["kind"], m["virt"], m["laptop"]), ("vm", "qemu", False), "QEMU: a VM, not a laptop (from DMI)")
    t.eq(hw.cpu_split(2), [[0], [1]], "2 vCPUs: one each")
    for n, want in (("ddcutil", "unsupported"), ("nvidia-smi", "unsupported"), ("sensors", "unsupported"), ("pactl", "available")):
        t.eq(hw.tool(n).state, want, "VM: %s %s" % (n, want))
    t.ok("virtual machines" in hw.tool("ddcutil").sentence, "...with the reason in the sentence", hw.tool("ddcutil").sentence)
    t.eq([g["vendor"] for g in hw.gpus_pci()], ["virtio"], "virtio GPU")
    os.remove(vm + "/sys/class/dmi/id/sys_vendor")
    os.remove(vm + "/sys/class/dmi/id/product_name")
    t.eq(hw.machine()["kind"], "vm", "no DMI: the cpuinfo hypervisor flag still says VM")
    use(hv)
    t.eq(hw.virt(), ("vm", "hyperv"), "Hyper-V by its DMI product")


def test_container_big():
    use(box)
    t.eq(hw.virt(), ("container", "docker"), "/.dockerenv: a container")
    t.eq(hw.tool("smartctl").state, "unsupported", "no disk health inside a container")
    c = hw.cpu()
    t.eq((c["count"], len(c["cores"]), c["smt"], c["l3"]), (8, 4, True, [list(range(8))]), "no L3 data: one group of every CPU")
    t.eq(hw.cpu_split(2), [[0, 1, 2, 3], [4, 5, 6, 7]], "cpu_split by cores, siblings together")
    t.eq(hw.cpu_split(8), [[0, 1], [2, 3], [4, 5], [6, 7]], "more parts than cores: one list per core")
    use(big)
    c = hw.cpu()
    t.eq((c["count"], len(c["cores"]), len(c["l3"])), (128, 64, 8), "128 CPUs, 64 cores, 8 CCDs")
    sp = hw.cpu_split(2)
    t.eq((len(sp[0]), len(sp[1]), sp[0][:2], sp[1][0]), (64, 64, [0, 1], 64), "cpu_split(2): four CCDs each")
    t.eq(len(hw.cpu_split(3)), 3, "cpu_split(3) along CCDs")
    t.raises(ValueError, lambda: hw.cpu_split(0), "cpu_split(0): an error")
    empty = profile("empty")
    use(empty)
    t.eq((hw.cpu()["count"], hw.machine()["kind"], hw.sensors(), hw.backlights(), hw.gpus_pci()), (1, "bare", [], [], []),
         "an empty sysroot: one CPU, bare, nothing else, no crash")


XR = """Screen 0: minimum 8 x 8, current 6400 x 2160, maximum 32767 x 32767
HDMI-0 connected primary 3840x2160+0+0 (normal left inverted right x axis y axis) 698mm x 393mm
   3840x2160     60.00 +  160.00*  144.00   120.00
   2560x1440    144.00   120.00    59.95
DP-0 disconnected (normal left inverted right x axis y axis)
DP-2 connected 2560x1440+3840+0 (normal left inverted right x axis y axis) 597mm x 336mm
   2560x1440     59.95*+
   1920x1080     60.00
eDP-1 connected (normal left inverted right x axis y axis)
   1920x1080     60.02 +
"""


def test_displays():
    f = os.path.join(TMP, "xrandr.txt")
    with open(f, "w") as fh:
        fh.write(XR)
    os.environ[hw.ENV_XRANDR] = f
    try:
        d = hw.displays()
        t.eq([(o["name"], o["width"], o["height"], o["refresh"], o["primary"], o["on"]) for o in d],
             [("HDMI-0", 3840, 2160, 160.0, True, True), ("DP-2", 2560, 1440, 59.95, False, True), ("eDP-1", 0, 0, None, False, False)],
             "displays(): connected outputs, their mode, refresh, primary; a connected one without a mode is off")
        t.eq((d[0]["mm"], d[1]["x"], d[0]["modes"][0][2]), ((698, 393), 3840, [60.0, 160.0, 144.0, 120.0]), "...size, position, every rate")
        t.ok(all("scale" in o for o in d), "...each with the shell's scale")
        t.eq(hw.mixed_refresh(d), True, "mixed_refresh(): 160 and 60 Hz")
        t.eq(hw.mixed_refresh(d[:1]), False, "...one monitor: not mixed")
    finally:
        os.environ.pop(hw.ENV_XRANDR)
    os.environ["PATH"] = binp                      # no xrandr there
    t.eq(hw.displays(":123"), [], "no xrandr: [] (no crash)")
    t.eq(hw.parse_xrandr(""), [], "parse_xrandr(''): []")


def test_cli():
    use(lap)
    env = dict(os.environ, PYTHONPATH=os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    r = subprocess.run([sys.executable, "-m", "nfua_common.hw", "--json"], capture_output=True, text=True, env=env, timeout=30)
    try:
        s = json.loads(r.stdout)
    except ValueError:
        s = {}
    t.eq((s.get("machine", {}).get("laptop"), s.get("sysroot"), s.get("tools", {}).get("upower", {}).get("state")),
         (True, lap, "missing"), "python3 -m nfua_common.hw --json under a sysroot", r.stderr[-300:])
    r = subprocess.run([sys.executable, "-m", "nfua_common.hw"], capture_output=True, text=True, env=env, timeout=30)
    t.ok(r.returncode == 0 and "machine:  bare (none), laptop" in r.stdout and "tool:" in r.stdout, "...and as text", r.stdout[:300])
    from nfua_common import brand
    rep = brand.scan_paths(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), ["nfua_common/hw.py"])
    t.eq([(h["line"], h["term"]) for h in rep["hits"]], [], "hw.py holds no brand words")


for fn in (test_basics, test_desktop, test_laptop, test_vm, test_container_big, test_displays, test_cli):
    t.section(fn)
rc = t.finish()
if rc == 0 and os.path.realpath(TMP).startswith(os.path.realpath(BASE) + os.sep):
    shutil.rmtree(TMP, ignore_errors=True)
else:
    print("kept:", TMP)
sys.exit(rc)
