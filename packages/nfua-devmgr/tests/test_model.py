"""The hardware model on the stand-in machine (known values), then one read-only pass over the
real machine. No screen; nothing is written outside the scratch folder given in $W or /tmp."""

import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
import wire   # noqa: E402,F401  (finds the library)
from nfua_common.testing.check import Checks   # noqa: E402

import fixture   # noqa: E402
import hw        # noqa: E402

t = Checks("model")
work = tempfile.mkdtemp(prefix="devmgr-model-", dir=os.environ.get("W") or None)
root = fixture.build(os.path.join(work, "root"))
s = hw.Scan(hw.Source(root))
cats = s.categories()
names = {k: [d.name for d in v] for k, v in cats.items()}

t.eq(s.host, "test-pc", "host name from the stand-in")
t.ok(s.src.fake and s.src.root == root, "the stand-in root is used")
want = {"audioendpoint", "computer", "disk", "display", "firmware", "hid", "hdc", "keyboard",
        "mouse", "monitor", "net", "other", "ports", "printqueue", "processor", "softwaredevice",
        "media", "scsiadapter", "system", "usb"}
t.eq(set(cats), want, "exactly the expected categories (empty ones hidden)")
t.ok("battery" not in cats and "bluetooth" not in cats and "camera" not in cats,
     "no Batteries / Bluetooth / Cameras without such devices")
t.eq(names["processor"], ["Test CPU 3000 4-Core Processor"] * 3, "one entry per online logical CPU (cpu3 offline)")
t.eq(names["display"], ["TestVendor Test Graphics 9000"], "GPU named vendor + bracket model")
t.eq(sorted(names["monitor"]), ["Dell SECOND", "Goldstar TESTMON"], "two monitors named from EDID + pnp.ids")
t.eq(sorted(names["disk"]), ["FASTDISK NVME 1TB", "Stick Co USB Flash USB Device", "TESTDISK 500GB"], "disks")
t.eq(names["hdc"], ["AMD Test SATA Controller"], "SATA AHCI under IDE ATA/ATAPI controllers")
t.eq(names["scsiadapter"], ["Intel NVMe Datacenter SSD [Optane]"], "NVMe controller under Storage controllers")
t.eq(names["net"], ["Realtek RTL8111/8168 PCI Express Gigabit Ethernet Controller"], "network adapter")
t.eq(sorted(names["keyboard"]), ["Acme Combo Receiver Keyboard", "Standard PS/2 Keyboard"], "keyboards")
t.eq(names["mouse"], ["Acme Combo Receiver Mouse"], "mouse")
t.eq(names["hid"], ["Acme Combo Receiver (USB Input Device)"] * 2, "two HID interfaces, vendor not doubled")
t.eq(sorted(names["usb"]), ["AMD Test USB 3.1 XHCI Controller", "Generic USB Hub", "USB Composite Device",
                            "USB Mass Storage Device", "USB Root Hub"], "USB controllers")
t.eq(sorted(names["other"]), ["Fallback Vendor Fallback Widget", "Nobody Mystery Gadget"],
     "devices without a driver under Other devices (PCI name from pci.ids fallback)")
t.ok(all(d.problem and d.problem[0] == 28 for d in cats["other"]), "both carry Code 28")
t.eq(cats["other"][0].status_text, hw.PROBLEM_TEXT[28], "problem text with its code")
t.eq(names["ports"], ["Communications Port (ttyS0)"], "a real UART only (ttyS1 type 0 left out)")
t.eq(names["printqueue"], ["Office_Laser"], "print queue")
t.eq(names["softwaredevice"], ["zram0 compressed RAM disk"], "zram under Software devices")
t.eq(names["media"], ["TestVendor High Definition Audio"], "sound card")
t.eq(names["audioendpoint"], ["TESTMON (TestVendor High Definition Audio)"],
     "only the HDMI output with a monitor present (ELD)")
t.ok("PCI Express Root Complex" in names["system"] and "ACPI Power Button" in names["system"]
     and "System CMOS/real time clock" in names["system"], "ACPI system devices with readable names")
t.ok("AMD Test Root Complex" in names["system"], "host bridge without driver is fine (none needed)")
t.ok(not any(d.problem for d in cats["system"]), "no problem flagged on driverless bridges")
t.ok("ACPI device XYZ0001" not in names["system"], "unknown ACPI id hidden by default")
t.ok("Motherboard resources" not in names["system"], "not-present ACPI device hidden by default")
hidden = s.categories(True)
hn = [d.name for d in hidden["system"]]
t.ok("ACPI device XYZ0001" in hn and "Motherboard resources" in hn, "Show hidden devices shows them")
mb = [d for d in hidden["system"] if d.name == "Motherboard resources"][0]
t.ok(mb.faded, "the not-present one is drawn faded")
t.ok(any(d.name == "Loopback adapter (lo)" for d in hidden["net"]), "virtual network adapters are hidden devices")
t.ok(s.counts()["devices"] < s.counts(True)["devices"], "counts grow with hidden devices")
c = s.counts()
t.eq((c["categories"], c["problems"]), (20, 2), "counts: 20 categories, 2 problems")
sf = hw.Scan(hw.Source(root), counts_only=True)
t.eq(sf.counts(), c, "counts_only scan matches full scan on stand-in machine")
t.eq(sf.counts(True), s.counts(True), "counts_only(hidden=True) matches full scan on stand-in machine")

# numbers and dates follow the shell-wide regional format (nfua_common.fmt, Region page);
# checked with the harness pin (en_US) and with a PRIVATE region file (never the real one)
import json as _json   # noqa: E402
import locale   # noqa: E402
from nfua_common import fmt   # noqa: E402
proc_locale = locale.setlocale(locale.LC_ALL)
from nfua_common import paths as _paths   # noqa: E402
real_file = _paths.shell_file("region.json")
real_sig = os.stat(real_file).st_mtime_ns if os.path.exists(real_file) else None


def region_scan(numbers=None, dates=None):
    """A scan with the given region: None = the harness pin (en_US:en_US); else a private file."""
    if numbers is None:
        os.environ["NFUA_SHELL_REGION"] = "en_US:en_US"
        os.environ.pop("NFUA_SHELL_REGION_FILE", None)
    else:
        p = os.path.join(work, "region-%s-%s.json" % (numbers, dates))
        with open(p, "w") as f:
            _json.dump({"numbers": numbers, "dates": dates}, f)
        os.environ["NFUA_SHELL_REGION"] = ""
        os.environ["NFUA_SHELL_REGION_FILE"] = p
    sc = hw.Scan(hw.Source(root))
    det = lambda name: dict(hw.details(sc, sc.find(name)))   # noqa: E731
    return sc, det


NB = "\xa0"
cases = [(None, None, "500.1 GB (500,107,862,016 bytes)", "4,000 MHz", '70 x 39 cm (31.5")', "01/02/2025", "11/15/2026 "),
         ("uk_UA", "uk_UA", "500,1 GB (500%s107%s862%s016 bytes)" % (NB, NB, NB), "4%s000 MHz" % NB,
          '70 x 39 cm (31,5")', "02.01.2025", "15.11.2026 "),
         ("en_US", "uk_UA", "500.1 GB (500,107,862,016 bytes)", "4,000 MHz", '70 x 39 cm (31.5")', "02.01.2025", "15.11.2026 ")]
for numbers, dates, cap, mhz, scr, ddate, logdate in cases:
    name = "region %s/%s" % (numbers or "pinned en_US", dates or "en_US")
    sl, det = region_scan(numbers, dates)
    if numbers:
        t.eq(fmt.region()["file"], os.path.join(work, "region-%s-%s.json" % (numbers, dates)), "%s: the private file is read" % name)
    t.eq(det("TESTDISK 500GB")["Capacity"], [cap], "%s: disk capacity" % name)
    t.eq(det("Test CPU")["Maximum frequency"], [mhz], "%s: CPU frequency" % name)
    t.eq(det("Goldstar TESTMON")["Screen size"], [scr], "%s: screen size" % name)
    t.eq(hw.driver_info(sl, sl.find("Test Graphics 9000"))["date"], ddate, "%s: driver date" % name)
    t.eq(sl.devices["firmware"].extra["Firmware date"], ddate, "%s: firmware date (DMI 01/02/2025)" % name)
    t.ok(hw.log_time("2026-11-15T10:00:01+0200").startswith(logdate), "%s: kernel log time" % name,
         hw.log_time("2026-11-15T10:00:01+0200"))
t.eq(sl.src.kernel_log("testgpu")[0][0], "2026-11-15T10:00:01+0200", "kernel log time kept as ISO in the model")
t.eq(locale.setlocale(locale.LC_ALL), proc_locale, "the process locale is never changed")
t.eq(os.stat(real_file).st_mtime_ns if os.path.exists(real_file) else None, real_sig, "the real region file is untouched")
region_scan()            # back to the pin for the rest

# details of the GPU
g = s.find("Test Graphics 9000")
t.ok(g is not None and g.devpath.endswith("0000:01:00.0"), "find by name")
t.eq(s.find("/sys/devices/pci0000:00/0000:00:01.0/0000:01:00.0").id, g.id, "find by sysfs path")
t.eq(s.find("/devices/pci0000:00/0000:00:01.0/0000:01:00.0/drm/card0").id, g.id,
     "find by a path below a device: the device above it")
t.eq(g.location, "PCI bus 1, device 0, function 0", "location in the familiar form")
t.eq(g.manufacturer, "TestVendor Corporation", "manufacturer")
t.eq(g.hwids[0], "PCI\\VEN_ABCD&DEV_0001&SUBSYS_ABCD1234&REV_A1", "hardware id in the familiar form")
t.ok("PCI\\CC_030000" in g.compatids, "compatible ids")
t.eq(g.resources, [("Memory Range", "00000000FB000000 - 00000000FBFFFFFF"),
                   ("Memory Range", "0000007800000000 - 0000007BFFFFFFFF"),
                   ("I/O Range", "F000 - F07F"), ("IRQ", "0x00000054 (84)")], "resources from sysfs")
det = dict(hw.details(s, g))
t.eq(det["Driver"], ["testgpu"], "details: driver")
t.eq(det["Kernel module"], ["testgpu"], "details: module")
t.ok(det["Modalias"][0].startswith("pci:v0000ABCDd00000001"), "details: modalias")
t.eq(det["Power data"], ["Current power state: D0", "Runtime status: active", "Power control: on"], "details: power")
t.eq(det["Status"], [hw.WORKING], "details: status")
t.ok(any("Goldstar TESTMON" in v for v in det["Children"]), "details: children")
t.ok(any(v.startswith("DRIVER=testgpu") for v in det["All udev properties"]), "details: all udev properties")
di = hw.driver_info(s, g)
t.eq((di["provider"], di["version"], di["signer"]), ("Test Graphics Inc.", "9.8.7", "Test Signing Key"),
     "driver: provider (out of tree: author), version, signer")
t.eq(di["date"], "01/02/2025", "driver date = the module file's date (en_US form)")
t.eq([f for f, _ in di["files"]], ["/lib/modules/6.99.0-test/updates/testgpu.ko",
                                    "/lib/modules/6.99.0-test/updates/testcore.ko"], "driver files incl. dependencies")
n = s.find("Gigabit")
di = hw.driver_info(s, n)
t.eq(di["provider"], "The Linux kernel", "in-tree module: provider is the kernel")
t.eq(n.extra.get("MAC address"), "00:11:22:33:44:55", "network: MAC address")
hb = s.find("AMD Test Root Complex")
t.ok(hw.driver_info(s, hb)["none"], "driverless host bridge: no driver files")
comp = s.find("Composite")
t.eq(hw.driver_info(s, comp)["builtin"], True, "usb generic driver is built into the kernel")
mon = s.find("Goldstar TESTMON")
t.eq((mon.extra["Product code"], mon.extra["Serial number"], mon.extra["Manufactured"]),
     ("5B9A", "SN111", "week 12, 2022"), "monitor facts from EDID")
t.eq(mon.hwids, ["MONITOR\\GSM5B9A"], "monitor hardware id")
t.eq(mon.extra["Screen size"], '70 x 39 cm (31.5")', "monitor size from EDID")
gadget = s.find("Mystery Gadget")
t.eq(gadget.hwids, ["USB\\VID_3333&PID_4444&REV_0100", "USB\\VID_3333&PID_4444"], "USB ids")
t.eq(gadget.location, "Port 2 on USB hub 1-1", "USB location")

# by connection
t.eq(s.devices[g.conn_parent].name, "AMD Test GPP Bridge", "GPU hangs under its bridge")
t.eq(s.shown_parent(s.find("AMD Test GPP Bridge")), s.find("PCI Express Root Complex").id,
     "PCI root devices hang under the PCI Express Root Complex")
t.eq(s.shown_parent(s.find("PCI Express Root Complex")), s.find("ACPI-Compliant System").id,
     "root complex under the ACPI system (hidden ACPI bus skipped)")
kb = s.find("Acme Combo Receiver Keyboard")
chain = []
d = kb
while d and d.id != "computer":
    chain.append(d.name)
    d = s.devices.get(s.shown_parent(d))
t.eq(chain[:5], ["Acme Combo Receiver Keyboard", "Acme Combo Receiver (USB Input Device)",
                 "USB Composite Device", "Generic USB Hub", "USB Root Hub"], "USB hub chain by connection")
t.eq([k.name for k in s.children(s.find("Generic USB Hub").id)], ["Nobody Mystery Gadget", "USB Composite Device"],
     "hub children")
t.eq(s.shown_parent(s.find("Office_Laser")), "computer", "print queue under the computer")
res = s.resources_by_type()
t.ok(set(res) == {"IRQ", "Memory Range", "I/O Range"}, "resources by type")
t.eq(res["IRQ"][0][0], "0x00000028 (40)", "IRQs sorted by number")

# events from the kernel log
t.eq(hw.events_pattern(g), re.escape("0000:01:00.0"), "events pattern for a PCI device")
ev = s.src.kernel_log(hw.events_pattern(g))
t.eq(len(ev), 2, "two kernel log lines for the GPU")
t.eq(ev[1][1], "testgpu 0000:01:00.0: enabling device", "kernel log text")
t.eq(s.src.kernel_log(hw.events_pattern(s.find("Fallback Widget"))), [], "no lines: no Events tab")

# hot-plug at the model level
before = s.snapshot()
fixture.plug(root)
s2 = hw.Scan(hw.Source(root))
t.ok(s2.snapshot() != before, "plugging a stick changes the snapshot")
t.eq(sum(1 for d in s2.categories()["usb"] if d.name == "USB Mass Storage Device"), 2, "the new stick appears")
fixture.unplug(root)
s3 = hw.Scan(hw.Source(root))
t.eq(s3.snapshot(), before, "unplugging gives the old device set back")

# M-41: devices that need no driver are normal System / USB devices, not a false Code 28; a genuine
# missing driver stays under Other devices (second root: the main machine's counts stay)
xroot = fixture.extras(fixture.build(os.path.join(work, "root-m41")))
sx = hw.Scan(hw.Source(xroot))
xc = sx.categories()
xn = {k: [d.name for d in v] for k, v in xc.items()}
by = {d.name: d for v in xc.values() for d in v}
for nm in ("TestVendor Test Shared SRAM", "TestVendor Test Neural Processing Unit"):
    t.ok(nm in xn["system"] and by[nm].problem is None and by[nm].category == "system",
         "%s (no driver, none needed) under System devices, no problem" % nm, xn.get("other"))
t.ok("Dock Works USB Billboard Device" in xn.get("usbdevice", []) and by["Dock Works USB Billboard Device"].problem is None,
     "the Billboard function (USB class 0x11) under Universal Serial Bus devices, no problem", xn.get("other"))
t.eq(by["Dock Works USB Billboard Device"].icon, "usbdev", "the Billboard function gets the USB device icon")
t.ok(by["Dock Works USB Billboard Device"].extra.get("Driver note", "").startswith("No driver files are required"),
     "the Billboard function says no driver is needed")
t.eq(sorted(xn["other"]), ["Fallback Vendor Fallback Widget", "Nobody Mystery Gadget", "TestVendor Test SMBus Controller"],
     "genuine missing drivers (SMBus, vendor class, unknown USB gadget) stay under Other devices")
t.ok(all(d.problem and d.problem[0] == 28 for d in xc["other"]), "... with Code 28")
t.eq(sx.counts()["problems"], s.counts()["problems"] + 1, "--status problems: only the SMBus controller is new")
t.eq(hw.Scan(hw.Source(xroot), counts_only=True).counts(), sx.counts(),
     "counts_only scan matches full scan on M-41 machine")

# read-only: no code path opens a file for writing outside the app's own state / tests
for fn in ("hw.py", "props.py", "icons.py"):
    src = open(os.path.join(HERE, fn)).read()
    bad = re.findall(r"open\([^)]*,\s*[\"'](?:w|a|r\+|wb|ab)", src) + re.findall(r"\.write_text|os\.remove|unlink\(", src)
    t.eq(bad, [], "%s never writes a file" % fn)
src = open(os.path.join(HERE, "hw.py")).read()
for word in ("sudo", "pkexec", "modprobe", "insmod", "rmmod", "/unbind", "/bind\"", "rescan\"", "remove\""):
    t.ok(word not in src, "hw.py has no %s" % word)
t.ok(not re.search(r"subprocess\.\w+\(\[\"(?!udevadm\"|modinfo\"|lpstat\"|journalctl\")", src),
     "hw.py only runs udevadm, modinfo, lpstat, journalctl")

# the real machine, read-only: every category the brief expects for this PC has a device
real = hw.Scan(hw.Source("/"))
rc = real.categories()
expect = ["audioendpoint", "computer", "disk", "display", "firmware", "hid", "hdc", "keyboard",
          "mouse", "monitor", "net", "processor", "media", "scsiadapter", "system", "usb"]
for k in expect:
    t.ok(len(rc.get(k, [])) >= 1, "real machine: %s has a device" % hw.CATEGORIES[k])
t.ok(len(rc.get("processor", [])) == os.cpu_count(), "real machine: one processor per logical CPU (%d)" % os.cpu_count())
t.ok(real.elapsed < 5, "real scan in %.2f s" % real.elapsed)
for d in real.visible(True):
    try:
        hw.details(real, d)
    except Exception as e:
        t.ok(False, "details of %s: %r" % (d.name, e))
        break
else:
    t.ok(True, "details of every real device read without error (%d)" % len(real.devices))
import re as _re   # noqa: E402
commas = [(d.name, k, v) for d in real.visible() for k, vals in hw.details(real, d)
          if k in ("Capacity", "Maximum frequency", "Screen size", "USB speed", "Link speed")
          for v in vals if _re.search(r"\d,\d{1,2}(?!\d)", v)]
t.eq(commas, [], "real machine, numbers en_US: no decimal comma in sizes and speeds")
print("real machine:", real.counts())
real_fast = hw.Scan(hw.Source("/"), counts_only=True)
t.eq(real_fast.counts(), real.counts(), "real machine: counts_only matches full scan")
t.eq(real_fast.counts(True), real.counts(True), "real machine: counts_only(hidden=True) matches full scan")
sys.exit(t.finish())
