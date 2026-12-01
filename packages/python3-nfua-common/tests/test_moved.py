#!/usr/bin/python3
"""0.2.37: helpers moved into the library from the apps (Wave B), on stand-ins only (no display):
qt.qround / qt.snap_logical (Start menu, Search), cpu.flags / cpu.x86_level (System Information,
Programs and Features), elf.isa_needed (Programs and Features), hw.bluetooth_adapters + the
"no Bluetooth adapter" sentence (Settings), input.touchpads / xf_pointer_name / touchpad_present
and airplane.kernel_handles_key (the volume / brightness indicator), gpu.connectors / gpu.pci_parent
(the hardware setup). Fake system roots under the test's cache folder; nothing real is changed."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import math
import os
import shutil
import struct
import sys
import tempfile

from nfua_common import airplane, cpu, elf, gpu, hw, qt  # noqa: E402
from nfua_common import input as ninput  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("moved helpers")
BASE = os.path.join(os.environ.get("XDG_CACHE_HOME") or "/nonexistent", "moved-test")
os.makedirs(BASE, exist_ok=True)
TMP = tempfile.mkdtemp(prefix="mv-", dir=BASE)


def w(root, p, text=""):
    full = root + p
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write(text + ("\n" if text and not text.endswith("\n") else ""))
    return full


def link(root, p, target):
    full = root + p
    os.makedirs(os.path.dirname(full), exist_ok=True)
    os.symlink(root + target, full)


def use(root):
    if root:
        os.environ[hw.ENV_ROOT] = root
    else:
        os.environ.pop(hw.ENV_ROOT, None)


def fresh(name):
    r = os.path.join(TMP, name)
    os.makedirs(r)
    return r


# ---------------------------------------------------------------------------- qt.qround / qt.snap_logical
def _startmenu_pick(native, base, dpr, mode):
    """The Start menu's logical_origin.pick of 2026-11-26, word for word (the reference)."""
    def qround(x):
        return int(x + 0.5) if x >= 0 else -int(-x + 0.5)
    t_ = (native - base) / dpr
    cands = range(math.floor(t_) - 1, math.ceil(t_) + 2)
    px = {L: qround(L * dpr) for L in cands}
    want = native - base
    exact = [L for L in cands if px[L] == want]
    if exact:
        return min(exact, key=lambda L: abs(L - t_))
    if mode == 'le':
        return max(L for L in cands if px[L] <= want)
    if mode == 'ge':
        return min(L for L in cands if px[L] >= want)
    return min(cands, key=lambda L: (abs(px[L] - want), L))


def test_snap():
    t.eq([qt.qround(v) for v in (22.5, 22.49, 0.5, 0, -1.25, -1.5, -0.5, 3.0)], [23, 22, 1, 0, -1, -2, -1, 3],
         "qround: Qt's halves away from zero (Python's round(22.5) is 22)")
    # 150 %: screen px 0, 2, 3, 5, 6, ... are reachable; 1 and 4 are not
    t.eq([qt.snap_logical(n, 0, 1.5, "le") for n in range(7)], [0, 0, 1, 2, 2, 3, 4], "1.5 'le': never past the px")
    t.eq([qt.snap_logical(n, 0, 1.5, "ge") for n in range(7)], [0, 1, 1, 2, 3, 3, 4], "1.5 'ge': never before the px")
    t.eq([qt.snap_logical(n, 0, 1.5, "near") for n in range(7)], [0, 0, 1, 2, 2, 3, 4], "1.5 'near': a tie takes the smaller")
    t.eq([qt.snap_logical(n, 0, 2.0, "le") for n in (0, 2, 4, 2160)], [0, 1, 2, 1080], "a whole 2: plain division")
    t.eq(qt.snap_logical(3840 + 2052, 3840, 1.5, "le"), 1368, "a second monitor: relative to its corner")
    t.eq(qt.snap_logical(5, 0, 1.5), qt.snap_logical(5, 0, 1.5, "near"), "the mode defaults to 'near'")
    # the same answers as the Start menu's copy (and Search's, which is the same code) everywhere
    diff = []
    for dpr in (1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 3.0):
        for base in (0, 1920, 3840, -1280):
            for native in range(base - 40, base + 2200, 7):
                for mode in ("le", "ge", "near"):
                    a, b = qt.snap_logical(native, base, dpr, mode), _startmenu_pick(native, base, dpr, mode)
                    if a != b:
                        diff.append((dpr, base, native, mode, a, b))
    t.eq(diff[:5], [], "snap_logical = the Start menu's logical_origin on 8 scales x 4 corners x 3 modes")
    bad = []
    for dpr in (1.25, 1.5, 1.75, 2.5):
        for want in range(0, 600):
            le, ge = qt.snap_logical(want, 0, dpr, "le"), qt.snap_logical(want, 0, dpr, "ge")
            if not (qt.qround(le * dpr) <= want <= qt.qround(ge * dpr)):
                bad.append((dpr, want, le, ge))
    t.eq(bad[:5], [], "'le' lands at or before, 'ge' at or after the wanted px (every px to 600, 4 scales)")
    import subprocess
    r = subprocess.run([sys.executable, "-c", "import sys; from nfua_common import qt; qt.snap_logical(3, 0, 1.5, 'le'); "
                        "print('PyQt6' in sys.modules)"], capture_output=True, text=True, timeout=30)
    t.eq(r.stdout.strip(), "False", "importing nfua_common.qt for snap_logical loads no PyQt6", r.stderr[-300:])


# ---------------------------------------------------------------------------- cpu / elf
ZEN3 = ("fpu vme de pse tsc msr pae mce cx8 apic sep mtrr pge mca cmov pat pse36 clflush mmx fxsr sse sse2 ht syscall "
        "nx mmxext fxsr_opt pdpe1gb rdtscp lm constant_tsc rep_good nopl nonstop_tsc cpuid extd_apicid aperfmperf "
        "pni pclmulqdq monitor ssse3 fma cx16 sse4_1 sse4_2 movbe popcnt aes xsave avx f16c rdrand lahf_lm cmp_legacy "
        "svm extapic cr8_legacy abm sse4a misalignsse 3dnowprefetch osvw ibs skinit wdt tce topoext perfctr_core "
        "bmi1 avx2 smep bmi2 erms invpcid cqm rdt_a rdseed adx smap clflushopt clwb sha_ni xsaveopt xsavec xgetbv1")
OLD = ("fpu vme de pse tsc msr pae mce cx8 apic sep mtrr pge mca cmov pat pse36 clflush mmx fxsr sse sse2 ht syscall nx lm "
       "pni ssse3 cx16 sse4_1 sse4_2 popcnt lahf_lm xsave avx")


def cpuinfo(*flag_lines):
    return "\n\n".join("processor\t: %d\nmodel name\t: Test CPU\nflags\t\t: %s\nvmx flags\t: ept" % (i, f)
                       for i, f in enumerate(flag_lines)) + "\n"


def test_cpu():
    r = fresh("cpu-desk")
    w(r, "/proc/cpuinfo", cpuinfo(ZEN3, ZEN3))
    f = cpu.flags(r)
    t.ok(f is not None and "avx2" in f and "avx512f" not in f, "flags(root): the fake cpuinfo's flags")
    t.eq(cpu.x86_level(f), 3, "a desktop of this PC's kind (AVX2, no AVX-512): x86-64-v3")
    t.eq((cpu.has(f, "avx2"), cpu.has(f, "avx512f"), cpu.has(None, "avx2")), (True, False, None), "has(): True / False / unknown")
    use(r)
    t.eq(cpu.flags(), f, "flags() with the default root follows $NFUA_SYSROOT (like every hw read)")
    use("")
    r2 = fresh("cpu-mixed")
    w(r2, "/proc/cpuinfo", cpuinfo(ZEN3, OLD))
    f2 = cpu.flags(r2)
    t.ok("avx" in f2 and "avx2" not in f2, "two processors: only the flags BOTH have")
    t.eq(cpu.x86_level(f2), 2, "...so x86-64-v2 (one of them lacks AVX2)")
    t.eq(cpu.x86_level(set(ZEN3.split()) | set(cpu.LEVELS[4])), 4, "AVX-512 F/BW/CD/DQ/VL: v4")
    t.eq(cpu.x86_level({"lm", "sse2"}), 0, "lm without the rest of the baseline: 0 (the psABI's baseline, Programs' rule)")
    t.eq((cpu.x86_level(None), cpu.x86_level(set())), (0, 0), "unknown / empty: 0")
    r3 = fresh("cpu-arm")
    w(r3, "/proc/cpuinfo", "processor\t: 0\nFeatures\t: fp asimd evtstrm aes\n\n")
    t.eq(cpu.flags(r3), None, "an ARM cpuinfo (Features, no flags): None = unknown")
    t.eq(cpu.flags(fresh("cpu-none")), None, "no cpuinfo: None")
    t.eq(cpu.level_flags(2)[:8], cpu.LEVELS[1], "level_flags(2) starts with the baseline")
    t.eq(cpu.parse_flags("flags : a b\n\nflags : b c\n"), {"b"}, "parse_flags of a text")


def elf_file(path, bits=None, where="property", machine=62, klass=2):
    """A minimal 64-bit ELF: one PT_GNU_PROPERTY (or PT_NOTE) segment with the x86 ISA needed note."""
    note = b""
    if bits is not None:
        desc = struct.pack("<III", 0xC0008002, 4, bits) + b"\0" * 4
        note = struct.pack("<III", 4, len(desc), 5) + b"GNU\0" + desc
    phoff, phnum = 64, 1
    off = phoff + 56 * phnum
    ident = b"\x7fELF" + bytes([klass, 1, 1]) + b"\0" * 9
    head = struct.pack("<16sHHIQQQIHHHHHH", ident, 2, machine, 1, 0, phoff, 0, 0, 64, 56, phnum, 64, 0, 0)
    ptype = 0x6474E553 if where == "property" else 4
    ph = struct.pack("<IIQQQQQQ", ptype, 4, off, 0, 0, len(note), len(note), 8)
    with open(path, "wb") as f:
        f.write(head + ph + note)
    return path


def test_elf():
    d = fresh("elf")
    t.eq(elf.isa_needed(elf_file(os.path.join(d, "v3"), bits=0b100)), 3, "a file marked x86-64-v3: 3")
    t.eq(elf.isa_needed(elf_file(os.path.join(d, "v2n"), bits=0b10, where="note")), 2, "the marker in a PT_NOTE: 2")
    t.eq(elf.isa_needed(elf_file(os.path.join(d, "base"), bits=0b1)), 1, "baseline: 1")
    t.eq(elf.isa_needed(elf_file(os.path.join(d, "v4"), bits=0b1111)), 4, "several bits: the highest (4)")
    t.eq(elf.isa_needed(elf_file(os.path.join(d, "none"))), None, "no marker: None")
    t.eq(elf.isa_needed(elf_file(os.path.join(d, "arm"), bits=0b100, machine=183)), None, "not x86-64: None")
    t.eq(elf.isa_needed(elf_file(os.path.join(d, "x32"), bits=0b100, klass=1)), None, "32-bit: None")
    w(d, "/script", "#!/bin/sh\necho hi")
    t.eq(elf.isa_needed(d + "/script"), None, "a script: None")
    t.eq(elf.isa_needed(os.path.join(d, "missing")), None, "a missing file: None")
    p = elf_file(os.path.join(d, "v3"), bits=0b100)
    with open(p, "rb") as f:
        data = f.read()
    with open(p, "wb") as f:
        f.write(data[:100])
    t.eq(elf.isa_needed(p), None, "a cut file: None (no exception)")
    p = os.path.join(d, "later")
    elf_file(p, bits=0b10)
    t.eq(elf.isa_needed(p), 2, "answer kept per file...")
    os.utime(p, ns=(1, 1))
    elf_file(p, bits=0b100)
    os.utime(p, ns=(2, 2))
    t.eq(elf.isa_needed(p), 3, "...and read again when the file changed")
    real = elf.isa_needed("/bin/sh")
    t.ok(real in (None, 1, 2, 3, 4), "a real system program reads without error (read only)", real)


# ---------------------------------------------------------------------------- hw.bluetooth_adapters
def bt_tree(kind):
    r = fresh("bt-" + kind)
    w(r, "/sys/bus/pci/devices/.keep")
    if kind == "pci-nodriver":                       # a combo card's Bluetooth half with no driver
        dev = "/sys/devices/pci0000:00/0000:00:1c.0/0000:03:00.1"
        w(r, dev + "/class", "0x0d1100")
        w(r, dev + "/vendor", "0x1234")
        w(r, dev + "/device", "0x5679")
        link(r, "/sys/bus/pci/devices/0000:03:00.1", dev)
    if kind in ("usb-notstarted", "usb-working"):
        udev = "/sys/devices/pci0000:00/0000:00:14.0/usb1/1-14"
        w(r, udev + "/idVendor", "1234")
        w(r, udev + "/idProduct", "abcd")
        for n, v in (("bInterfaceClass", "e0"), ("bInterfaceSubClass", "01"), ("bInterfaceProtocol", "01")):
            w(r, udev + "/1-14:1.0/" + n, v)
        w(r, "/sys/bus/usb/drivers/btusb/.keep")
        link(r, udev + "/1-14:1.0/driver", "/sys/bus/usb/drivers/btusb")
        link(r, "/sys/bus/usb/devices/1-14:1.0", udev + "/1-14:1.0")
        if kind == "usb-working":
            w(r, "/sys/devices/virtual/bt/hci0/name", "hci0")
            link(r, "/sys/class/bluetooth/hci0", "/sys/devices/virtual/bt/hci0")
            link(r, "/sys/devices/virtual/bt/hci0/device", udev + "/1-14:1.0")
            w(r, "/sys/devices/virtual/bt/hci0/rfkill1/soft", "1")
            w(r, "/sys/devices/virtual/bt/hci0/rfkill1/hard", "0")
            w(r, "/sys/devices/virtual/bt/hci0:12/name", "conn")
            link(r, "/sys/class/bluetooth/hci0:12", "/sys/devices/virtual/bt/hci0:12")
    if kind == "serial":                             # an adapter on a serial line: no bus function
        w(r, "/sys/devices/virtual/bt/hci1/name", "hci1")
        link(r, "/sys/class/bluetooth/hci1", "/sys/devices/virtual/bt/hci1")
    return r


def test_bluetooth():
    empty = {"working": [], "no_driver": [], "not_started": []}
    desk = bt_tree("desk")
    t.eq(hw.bluetooth_adapters(desk), empty, "this PC's shape (no Bluetooth at all): nothing")
    use(desk)
    t.eq(hw.tool("bluetoothctl").sentence.split("(")[-1], "this computer has no Bluetooth adapter).",
         "...and the tool sentence still says there is no adapter")
    nd = bt_tree("pci-nodriver")
    got = hw.bluetooth_adapters(nd)
    t.eq((got["working"], got["not_started"], [(a["bus"], a["id"], a["where"], a["driver"], a["hci"]) for a in got["no_driver"]]),
         ([], [], [("pci", "1234:5679", "0000:03:00.1", None, [])]), "a PCI Bluetooth function without a driver: no_driver")
    use(nd)
    s = hw.tool("bluetoothctl")
    t.ok(s.state == "unsupported" and "has no driver" in s.sentence and "no Bluetooth adapter" not in s.sentence,
         "hw.tool: an adapter without a driver is not 'no Bluetooth adapter' (hw.py before 0.2.37)", s.sentence)
    t.eq(hw.bluetooth_adapters(), got, "the default root follows $NFUA_SYSROOT")
    ns = bt_tree("usb-notstarted")
    got = hw.bluetooth_adapters(ns)
    t.eq([(a["bus"], a["id"], a["where"], a["driver"]) for a in got["not_started"]], [("usb", "1234:abcd", "1-14", "btusb")],
         "a USB adapter with a driver but no hci device: not_started")
    use(ns)
    t.ok("did not start" in hw.tool("bluetoothctl").sentence, "...the tool sentence says it did not start",
         hw.tool("bluetoothctl").sentence)
    wk = bt_tree("usb-working")
    got = hw.bluetooth_adapters(wk)
    t.eq([(a["bus"], a["hci"], a["blocked"]) for a in got["working"]], [("usb", ["hci0"], "soft")],
         "a working USB adapter: hci0, soft-blocked; the hci0:12 connection is not an adapter")
    use(wk)
    t.eq(hw.tool("bluetoothctl").state != "unsupported", True, "a working adapter: bluetoothctl not unsupported")
    se = bt_tree("serial")
    t.eq(hw.bluetooth_adapters(se)["working"], [{"bus": "", "id": "", "where": "", "driver": None, "hci": ["hci1"], "blocked": None}],
         "a serial adapter (hci without a bus function): working")
    use("")


# ---------------------------------------------------------------------------- input (touchpads)
XINPUT = r'''#!%(py)s
import sys, json
state = json.load(open(%(state)r))
if state.get("fail"):
    print("Unable to connect to X server", file=sys.stderr); sys.exit(1)
if sys.argv[1] == "list":
    print("⎡ Virtual core pointer                    \tid=2\t[master pointer  (3)]")
    print("⎜   ↳ Virtual core XTEST pointer              \tid=4\t[slave  pointer  (2)]")
    for d in state["devs"]:
        if d.get("floating"):
            print("∼ %%s\tid=%%s\t[floating slave]" %% (d["name"], d["id"]))
        else:
            print("⎜   ↳ %%s\tid=%%s\t[slave  pointer  (2)]" %% (d["name"], d["id"]))
    sys.exit(0)
if sys.argv[1] == "list-props":
    d = [d for d in state["devs"] if d["id"] == sys.argv[2]][0]
    print("Device '%%s':" %% d["name"])
    print("\tDevice Enabled (185):\t%%s" %% ("0" if d.get("floating") else "1"))
    if d.get("tap"):
        print("\tlibinput Tapping Enabled (320):\t0")
    sys.exit(0)
sys.exit(2)
'''


def fake_xinput(folder, devs, fail=False):
    import json
    os.makedirs(folder, exist_ok=True)
    st = os.path.join(folder, "state.json")
    with open(st, "w") as f:
        json.dump({"devs": devs, "fail": fail}, f)
    exe = os.path.join(folder, "xinput")
    with open(exe, "w", encoding="utf-8") as f:
        f.write(XINPUT % {"py": sys.executable, "state": st})
    os.chmod(exe, 0o755)
    return exe


def test_input():
    d = os.path.join(TMP, "xinput")
    exe = fake_xinput(d, [{"id": "11", "name": "Test Mouse", "tap": False},
                          {"id": "12", "name": "TPAD0001:00 1234:5678 Touchpad", "tap": True},
                          {"id": "13", "name": "Second Touchpad", "tap": True, "floating": True}])
    pads = ninput.touchpads(exe)
    t.eq(pads, [{"id": "12", "name": "TPAD0001:00 1234:5678 Touchpad", "enabled": True, "floating": False},
                {"id": "13", "name": "Second Touchpad", "enabled": False, "floating": True}],
         "touchpads(): the one on AND the switched-off (floating) one; no mouse, no XTEST")
    exe = fake_xinput(d, [{"id": "11", "name": "Test Mouse", "tap": False}])
    t.eq(ninput.touchpads(exe), [], "a desktop with a mouse only: []")
    exe = fake_xinput(d, [], fail=True)
    t.raises(ninput.Error, lambda: ninput.touchpads(exe), "xinput cannot list (no X server): input.Error")
    t.raises(ninput.Error, lambda: ninput.touchpads(os.path.join(d, "no-such-xinput")), "no xinput program: input.Error")
    t.eq(ninput.xf_pointer_name("TPAD0001:00 1234:5678 Touchpad"), "TPAD000100_12345678_Touchpad",
         "xf_pointer_name: letters and digits stay, a space is _, the rest dropped")
    t.eq(ninput.xf_pointer_name("Touch-pad ä 2"), "Touchpad__2", "...non-ASCII letters dropped too")
    u = fresh("udev")
    w(u, "/run/udev/data/c13:64", "E:ID_INPUT=1\nE:ID_INPUT_MOUSE=1")
    t.eq(ninput.touchpad_present(u + "/run/udev/data"), False, "udev: a mouse only -> no touchpad")
    w(u, "/run/udev/data/c13:70", "E:ID_INPUT=1\nE:ID_INPUT_TOUCHPAD=1")
    w(u, "/run/udev/data/n3", "E:ID_INPUT_TOUCHPAD=1")
    t.eq(ninput.touchpad_present(u + "/run/udev/data"), True, "udev: an input device with ID_INPUT_TOUCHPAD=1")
    use(u)
    t.eq(ninput.touchpad_present(), True, "the default udev folder follows $NFUA_SYSROOT")
    use(fresh("udev-none"))
    t.eq(ninput.touchpad_present(), False, "no udev database: False")
    use("")


# ---------------------------------------------------------------------------- airplane key, gpu
def test_airplane_key():
    r = fresh("handlers")
    w(r, "/proc/bus/input/handlers", "N: Number=0 Name=kbd\nN: Number=1 Name=sysrq (filter)\nN: Number=2 Name=rfkill\n"
                                     "N: Number=3 Name=evdev Minor=64\n")
    t.eq(airplane.kernel_handles_key(r + "/proc/bus/input/handlers"), True, "Name=rfkill listed: the kernel toggles the radios")
    w(r, "/proc/bus/input/handlers", "N: Number=0 Name=kbd\nN: Number=1 Name=rfkill_x\nN: Number=3 Name=evdev Minor=64\n")
    t.eq(airplane.kernel_handles_key(r + "/proc/bus/input/handlers"), False, "no rfkill handler (rfkill_x is another): False")
    t.eq(airplane.kernel_handles_key(r + "/nope"), False, "no file: False")
    w(r, "/proc/bus/input/handlers", "N: Number=2 Name=rfkill\n")
    use(r)
    t.eq(airplane.kernel_handles_key(), True, "the default file follows $NFUA_SYSROOT")
    use("")


def test_gpu_parts():
    r = fresh("gpu")
    for n in ("card1", "card1-eDP-1", "card1-HDMI-A-1", "card10-DP-1", "card2-DP-3", "renderD128", "version"):
        os.makedirs(r + "/sys/class/drm/" + n)
    env = {"NFUA_SYSROOT": r}
    t.eq(gpu.connectors(env, "card1"), [("HDMI-A-1", "HDMI-A"), ("eDP-1", "eDP")],
         "connectors: card1's from the folder listing (card10's are not card1's)")
    t.eq(gpu.connectors(env, {"card": "card2"}), [("DP-3", "DP")], "a cards() entry works as well")
    t.eq((gpu.connectors(env, "card7"), gpu.connectors({"NFUA_SYSROOT": r + "/none"}, "card1")), ([], []),
         "no such card / no drm folder: []")
    bridge = "/sys/devices/pci0000:00/0000:00:01.1"
    for k, v in (("class", "0x060400"), ("vendor", "0x1022"), ("device", "0x1483"), ("power/control", "on"),
                 ("power/runtime_status", "active")):
        w(r, bridge + "/" + k, v)
    w(r, bridge + "/0000:01:00.0/class", "0x030000")
    link(r, "/sys/bus/pci/devices/0000:01:00.0", bridge + "/0000:01:00.0")
    w(r, "/sys/devices/pci0000:00/0000:00:02.0/class", "0x030000")
    link(r, "/sys/bus/pci/devices/0000:00:02.0", "/sys/devices/pci0000:00/0000:00:02.0")
    t.eq(gpu.pci_parent(env, "0000:01:00.0"),
         {"slot": "0000:00:01.1", "class": "0x060400", "bridge": True, "vendor_id": "0x1022", "device_id": "0x1483",
          "power_control": "on", "runtime_status": "active", "path": "/sys/bus/pci/devices/0000:00:01.1"},
         "pci_parent: the bridge above a card, its power files")
    t.eq(gpu.pci_parent(env, "0000:00:02.0"), None, "a card on the root bus: None")
    t.eq((gpu.pci_parent(env, "0000:09:00.0"), gpu.pci_parent(env, "")), (None, None), "unknown slot / none: None")


for fn in (test_snap, test_cpu, test_elf, test_bluetooth, test_input, test_airplane_key, test_gpu_parts):
    t.section(fn)
use("")
rc = t.finish()
if rc == 0 and os.path.realpath(TMP).startswith(os.path.realpath(BASE) + os.sep):
    shutil.rmtree(TMP, ignore_errors=True)
else:
    print("kept:", TMP)
from nfua_common import testing  # noqa: E402
testing.qt_exit(rc)
