"""Enable / Disable device, the helper's logic on the fake machine with the stand-in kernel (no bus,
no screen): the verdict per device (hard blocks, risks, countdown, typed word), what is written to
sysfs per bus, the state file and the udev rules, boot-apply and the safe word, keep / revert,
refused requests, the Claude-session check, and Device Manager's Code 22 after a disable."""

import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT_DIR = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT_DIR)
sys.path.insert(0, os.path.join(ROOT_DIR, "service"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
import wire  # noqa: E402,F401  (finds the library)
from nfua_common.testing.check import Checks     # noqa: E402

import devservice as ds                          # noqa: E402
import fakekernel                                # noqa: E402
import fixture                                   # noqa: E402

t = Checks("disable")
W = os.environ.get("W") or tempfile.mkdtemp(prefix="nfua-dm-")
R = fixture.build(os.path.join(W, "root-disable"))
os.environ["NFUA_DEVMGR_ROOT"] = R
P = "/devices/pci0000:00"
GPU, HDA, USBC, SATA, NVME, NET, NODRV, BRIDGE = (P + "/0000:00:01.0/0000:01:00.0", P + "/0000:00:01.0/0000:01:00.1",
                                                 P + "/0000:00:02.0", P + "/0000:00:03.0", P + "/0000:00:04.0",
                                                 P + "/0000:00:05.0", P + "/0000:00:06.0", P + "/0000:00:01.0")
COMBO, GADGET, STICK = P + "/0000:00:02.0/usb1/1-1/1-1.1", P + "/0000:00:02.0/usb1/1-1/1-1.2", P + "/0000:00:02.0/usb1/1-2"
SERIO = "/devices/platform/i8042/serio0"
paths = ds.Paths(R)
m = ds.Machine(paths)
k = fakekernel.FakeKernel(R)
um = fakekernel.FakeUnmounter(R)
MOUNTINFO = open(os.path.join(R, "proc/self/mountinfo")).read()
dv = ds.Devices(paths, kernel=k, helper="/stand-in/helper", unmounter=um)
changes = []
dv.on_change = changes.append


def rules():
    try:
        return open(paths.rules).read()
    except OSError:
        return ""


def driver(d):
    return m.driver(d)


def s_verdicts():
    a = m.assess(GPU)
    t.ok(not a["can"] and "drives the screen" in a["blocked"], "GPU driving the display is hard-blocked", a["blocked"])
    a = m.assess(NVME)
    t.ok(not a["can"] and "needed to keep this session running" in a["blocked"] and "system drive /" in a["blocked"],
         "the NVMe holding / is hard-blocked (through its disk)", a["blocked"])
    t.ok(any("swap" in why for _d, why in m.critical()), "a swap file counts for its drive")
    a = m.assess(BRIDGE)
    t.ok(not a["can"] and "core" in a["blocked"], "the PCI bridge above the GPU is hard-blocked")
    t.ok(not m.assess(P + "/0000:00:00.0")["can"], "host bridge blocked")
    t.ok(not m.assess("/devices/system/cpu/cpu0")["can"], "a processor is blocked")
    t.ok("virtual" in m.assess("/devices/virtual/block/zram0")["blocked"], "virtual devices are not offered")
    a = m.assess(NODRV)
    t.eq(a["blocked"], ds.NO_DRIVER, "no driver: nothing to disable")
    a = m.assess(NET)
    t.ok(a["can"] and a["method"] == "pci", "network card: pci unbind")
    t.ok(any(r["red"] and "the internet, network shares and other computers" in r["text"] and "eth0" in r["text"]
         for r in a["risks"]), "network card with the default route: a red line in general words", a["risks"])
    t.ok(not a["revert"] and not a["typed"], "network card: no countdown, no typed word")
    a = m.assess(HDA)
    t.ok(a["can"] and any(r["kind"] == "sound" and r["red"] and "TestHDMI" in r["text"] for r in a["risks"]),
         "sound card: red line", a["risks"])
    a = m.assess(SATA)
    t.eq(a["unmount"], [{"mp": "/run/media/test/Data", "src": "/dev/sda",
                         "block": SATA + "/ata1/host0/target0:0:0/0:0:0:0/block/sda"}], "SATA: the mount to unmount first")
    t.eq(m.assess(NET)["net_mounts"], [{"mp": "/mnt/share/Photos", "src": "//nas.example/Photos"}],
         "network card: the share that would hang")
    t.ok("/mnt/share/Photos" in m.assess(NET)["risks"][0]["text"], "the red line names the share")
    try:
        ds.Devices(paths)
        t.ok(False, "a stand-in machine refuses the real unmounter")
    except ValueError:
        t.ok(True, "a stand-in machine refuses the real unmounter")
    t.ok(a["can"] and a["typed"] and any("/run/media/test/Data" in r["text"] for r in a["risks"]),
         "SATA controller with a mounted data disk: red line + typed word", a["risks"])
    a = m.assess(COMBO)
    t.ok(a["can"] and a["method"] == "usb" and a["revert"], "keyboard + mouse receiver: usb, countdown")
    t.eq(sorted(r["text"].split('"')[1] for r in a["risks"]),
         ["Acme Combo Receiver Keyboard", "Acme Combo Receiver Mouse"], "both input devices named")
    a = m.assess(USBC)
    t.ok(a["can"] and a["revert"], "the USB controller holding the receiver gets the countdown too")
    a = m.assess(GADGET)
    t.ok(a["can"] and a["method"] == "usb" and not a["risks"], "a USB device without driver: authorized works")
    a = m.assess(SERIO)
    t.ok(a["can"] and a["method"] == "serio" and a["revert"], "PS/2 keyboard: serio drvctl + countdown")
    for bad in ("/etc/passwd", "/devices/../etc", "/devices/pci0000:00/nope", "/devices/x\ny", "", "/sys/class/net"):
        t.ok(not m.assess(bad)["can"], "refused path %r" % bad)
    t.eq(m.assess("/sys" + NET)["devpath"], NET, "a /sys/... path is made canonical")


def s_usb():
    tok = dv.disable(GADGET, name="Mystery Gadget")
    t.eq(tok, "", "no countdown for a plain device")
    t.eq(m.attr(GADGET, "authorized"), "0", "USB: authorized = 0")
    st = json.load(open(paths.state_file))
    e = st["disabled"].get(GADGET, {})
    t.eq((e.get("method"), e.get("kernel"), e.get("ids")), ("usb", "1-1.2", {"idVendor": "3333", "idProduct": "4444"}),
         "state file entry")
    r = rules()
    t.ok(all('IMPORT{cmdline}="%s"' % w in r for w in ds.SAFE_WORDS), "rules import every boot word (nfua_devmgr.safe, nfua-devmgr.safe, the old one)")
    t.ok('ACTION=="add", SUBSYSTEM=="usb", KERNEL=="1-1.2", ATTR{idProduct}=="4444", ATTR{idVendor}=="3333", '
         'ENV{%s}!="1", ENV{%s}!="1", ENV{%s}!="1", ATTR{authorized}="0"' % ds.SAFE_WORDS in r, "USB rule line", r)
    t.ok(m.assess(GADGET)["disabled"] and m.assess(GADGET)["can"], "now shown as disabled, enable possible")
    t.eq(dv.disable(GADGET), "", "disabling twice does nothing")
    dv.enable(GADGET)
    t.eq(m.attr(GADGET, "authorized"), "1", "enable: authorized = 1")
    t.ok(not os.path.exists(paths.rules), "no disabled device left: the rules file is removed")
    t.ok(GADGET not in json.load(open(paths.state_file))["disabled"], "state entry removed")


def s_pci():
    n0 = len(k.writes())
    dv.disable(NET, name="Realtek Ethernet")
    w = k.writes()[n0:]
    t.eq(w, [{"path": "/sys/bus/pci/drivers/r8169/unbind", "value": "0000:00:05.0"}], "PCI: unbind written", w)
    t.eq(driver(NET), "", "the driver let go")
    r = rules()
    t.ok('ACTION=="add|bind", SUBSYSTEM=="pci", KERNEL=="0000:00:05.0", ATTR{device}=="0x8168", '
         'ATTR{vendor}=="0x10ec", ENV{%s}!="1", ENV{%s}!="1", ENV{%s}!="1", RUN+="/usr/bin/python3 -I /stand-in/helper '
         '--boot-apply %%p"' % ds.SAFE_WORDS in r, "PCI rule line", r)
    import hw
    sc = hw.Scan(hw.Source(R))
    d = [x for x in sc.devices.values() if x.devpath == NET]
    t.ok(d and d[0].problem and d[0].problem[0] == 22, "Device Manager shows Code 22", d and d[0].problem)
    # a restart: the driver binds again, udev runs boot-apply
    k._relink(m.p.sys(NET), "pci", "r8169")
    t.eq(dv.boot_apply(NET), "unbound r8169", "boot-apply unbinds again")
    t.eq(driver(NET), "", "after boot-apply the driver is gone")
    k._relink(m.p.sys(NET), "pci", "r8169")
    t.eq(dv.boot_apply(NET, cmdline="ro quiet " + ds.SAFE_WORD), "safe mode: skipped", "the boot word skips it")
    t.eq(driver(NET), "r8169", "safe mode left the driver bound")
    t.eq(dv.boot_apply(NET, cmdline="ro quiet " + ds.OLD_SAFE_WORD), "safe mode: skipped",
         "the old boot word too (the user's recovery path until phase 4)")
    t.eq(dv.boot_apply(NET, cmdline="ro quiet nfua-devmgr.safe"), "safe mode: skipped",
         "the app's own spelling nfua-devmgr.safe too (phase 4 wave 3)")
    k.write(m.p.sys("bus/pci/drivers/r8169/unbind"), "0000:00:05.0")
    t.eq(dv.boot_apply(HDA), "not listed", "boot-apply ignores devices not listed")
    dv.enable(NET)
    t.eq(k.writes()[-1], {"path": "/sys/bus/pci/drivers_probe", "value": "0000:00:05.0"}, "enable: drivers_probe")
    t.eq(driver(NET), "r8169", "driver bound again")
    t.ok(not os.path.exists(paths.rules), "rules gone again")


def s_serio_and_revert():
    tok = dv.disable(SERIO, name="PS/2 keyboard", revert_after=1)
    t.ok(tok, "keyboard: a countdown token")
    t.eq(driver(SERIO), "", "serio: drvctl none")
    t.ok("serio0" not in rules(), "pending: no udev rule yet (a restart now brings it back)")
    t.ok(json.load(open(paths.state_file))["disabled"][SERIO].get("pending") == tok, "pending in the state file")
    t.ok(dv.busy(), "the helper stays up while a countdown runs")
    end = time.time() + 4
    while time.time() < end and SERIO in m.state()["disabled"]:
        time.sleep(0.05)
    t.eq(driver(SERIO), "atkbd", "no answer: enabled again by itself (drvctl rescan)")
    t.eq(changes[-1:], ["Reverted"], "Changed: Reverted")
    t.ok(not dv.busy(), "countdown over")
    tok = dv.disable(COMBO, name="Acme Combo Receiver", revert_after=30, sender=":1.7")
    try:
        dv.keep(tok, ":1.99")
        t.ok(False, "another caller may not keep it")
    except ds.Invalid:
        t.ok(True, "another caller may not keep it")
    dv.keep(tok, ":1.7")
    t.ok('KERNEL=="1-1.1"' in rules() and not dv.busy(), "kept: rule written, countdown stopped")
    try:
        dv.keep(tok, ":1.7")
        t.ok(False, "a token works once")
    except ds.Invalid:
        t.ok(True, "a token works once")
    dv.enable(COMBO)
    tok = dv.disable(COMBO, revert_after=30, sender=":1.7")
    dv.revert(tok, ":1.7")
    t.eq(m.attr(COMBO, "authorized"), "1", "Revert now enables it at once")
    tok = dv.disable(COMBO, revert_after=0, sender=":1.7")
    t.ok(tok, "an input device always gets the countdown, even when none was asked")
    dv.revert(tok, ":1.7")


def s_refused():
    n0 = len(k.writes())
    for d, why in ((GPU, "screen"), (NVME, "session"), (BRIDGE, "core"), (NODRV, "no driver")):
        try:
            dv.disable(d)
            t.ok(False, "refused: %s" % why)
        except ds.Blocked as e:
            t.ok(True, "refused: %s (%s)" % (why, str(e)[:50]))
    for bad in ("/devices/../../etc", "/devices/pci0000:00/0000:00:05.0/../../..", 5):
        try:
            dv.disable(bad)
            t.ok(False, "invalid path refused %r" % (bad,))
        except (ds.Blocked, ds.Invalid):
            t.ok(True, "invalid path refused %r" % (bad,))
    t.eq(len(k.writes()), n0, "nothing written for a refused request")
    k.fail.add(m.p.sys("bus/pci/drivers/ahci/unbind"))
    try:
        dv.disable(SATA)
        t.ok(False, "a kernel refusal is reported")
    except ds.Failed:
        t.ok(SATA not in m.state()["disabled"], "a kernel refusal is reported, nothing recorded")
    k.fail.clear()
    txt = ds.rule_lines({"/devices/x": {"bus": "usb", "kernel": "1-1", "method": "usb", "name": "bad\nRUN+=\"x\"",
                                        "ids": {"idVendor": "12\"34"}}})
    t.ok("\nRUN+=" not in txt and '12"34' not in txt, "names and ids cannot break the rules file")


def s_unmount():
    mi = MOUNTINFO
    open(os.path.join(R, "proc/self/mountinfo"), "w").write(mi)
    json.dump(["/run/media/test/Data"], open(os.path.join(R, "busy.json"), "w"))
    os.makedirs(os.path.join(R, "proc/4242/fd"), exist_ok=True)
    open(os.path.join(R, "proc/4242/comm"), "w").write("qbittorrent\n")
    os.symlink("/run/media/test/Data/movie.mkv", os.path.join(R, "proc/4242/fd/7"))
    n0 = len(k.writes())
    try:
        dv.disable(SATA, name="SATA")
        t.ok(False, "busy disk: refused")
    except ds.Blocked as e:
        t.ok("in use by qbittorrent (4242)" in str(e), "busy disk: refused, naming the program", str(e))
    t.eq(len(k.writes()), n0, "busy: the controller was not touched")
    t.ok(SATA not in m.state()["disabled"], "busy: nothing recorded")
    os.unlink(os.path.join(R, "busy.json"))
    dv.disable(SATA, name="SATA")
    t.eq(um.calls[-1], ("udisks", "/run/media/test/Data"), "unmounted through udisks first")
    t.ok("/run/media/test/Data" not in open(os.path.join(R, "proc/self/mountinfo")).read(), "disk unmounted")
    t.eq(driver(SATA), "", "then the controller is disabled")
    dv.enable(SATA)
    n = len(um.calls)
    dv.disable(NET)
    t.eq(len(um.calls), n, "network card without the option: shares left alone")
    dv.enable(NET)
    dv.disable(NET, unmount_network=True)
    t.eq(um.calls[-1], ("systemd", "mnt-share-Photos.mount"), "with the option: the share's mount unit is stopped")
    dv.enable(NET)
    open(os.path.join(R, "proc/self/mountinfo"), "w").write(mi)
    t.eq(ds.systemd_escape_path("/mnt/share/My Files"), "mnt-share-My\\x20Files", "systemd unit name escaping")


def s_agent_gate():
    pr = os.path.join(W, "proc")
    for pid, ppid, env in ((300, 200, b"HOME=/h\0"), (200, 100, b"CLAUDECODE=1\0"), (100, 1, b""),
                           (301, 201, b"HOME=/h\0"), (201, 1, b"ANTIGRAVITY_AGENT=1\0"),
                           (302, 202, b"HOME=/h\0"), (202, 1, b"AGY_ACCOUNT=x\0"),
                           (400, 1, b"PATH=/bin\0")):
        os.makedirs("%s/%d" % (pr, pid), exist_ok=True)
        open("%s/%d/environ" % (pr, pid), "wb").write(env)
        open("%s/%d/stat" % (pr, pid), "wb").write(b"%d (x y) S %d 0" % (pid, ppid))
    t.eq(ds.agent_in_tree(300, proc=pr), 200, "a CLAUDE* parent is found")
    t.eq(ds.agent_in_tree(301, proc=pr), 201, "an ANTIGRAVITY_* parent is found")
    t.eq(ds.agent_in_tree(302, proc=pr), 202, "an AGY_* parent is found")
    t.eq(ds.agent_in_tree(400, proc=pr), None, "a plain process passes")
    t.eq(ds.agent_in_tree(999, proc=pr), -1, "an unreadable process fails closed")
    t.eq(ds.agent_in_tree(0, proc=pr), -1, "pid=0 fails closed")
    t.eq(ds.agent_in_tree(-5, proc=pr), -1, "pid=-5 fails closed")
    t.eq(ds.agent_in_tree(True, proc=pr), -1, "pid=True fails closed")
    for pid, ppid in ((600, 601), (601, 600), (602, 0), (603, -2)):
        os.makedirs("%s/%d" % (pr, pid), exist_ok=True)
        open("%s/%d/environ" % (pr, pid), "wb").write(b"PATH=/bin\0")
        open("%s/%d/stat" % (pr, pid), "wb").write(b"%d (x) S %d 0" % (pid, ppid))
    t.eq(ds.agent_in_tree(600, proc=pr), -1, "a parent cycle fails closed")
    t.eq(ds.agent_in_tree(602, proc=pr), -1, "ppid=0 fails closed")
    t.eq(ds.agent_in_tree(603, proc=pr), -1, "ppid=-2 fails closed")
    # audit H5: a chain deeper than ds.MAX_DEPTH fails closed (it used to pass as "no CLAUDE* found")
    deep = os.path.join(W, "proc-deep")
    top = 5000 + ds.MAX_DEPTH + 10
    for pid in range(5001, top + 1):
        os.makedirs("%s/%d" % (deep, pid), exist_ok=True)
        open("%s/%d/environ" % (deep, pid), "wb").write(b"PATH=/bin\0")
        open("%s/%d/stat" % (deep, pid), "wb").write(b"%d (sh) S %d 0" % (pid, pid - 1 if pid > 5001 else 1))
    t.eq(ds.agent_in_tree(top, proc=deep), -1, "a parent chain deeper than %d fails closed" % ds.MAX_DEPTH)
    t.eq(ds.agent_in_tree(5001 + ds.MAX_DEPTH - 1, proc=deep), None, "a chain of exactly %d plain processes passes"
         % ds.MAX_DEPTH)


for f in (s_verdicts, s_usb, s_pci, s_serio_and_revert, s_refused, s_unmount, s_agent_gate):
    t.section(f, "%s ran to the end" % f.__name__)

# the real machine, read-only: the hard-block list of this PC
real = ds.Machine(ds.Paths("/"))
crit = real.critical()
t.ok(any("system drive /" in why for _d, why in crit), "this PC: the drive holding / is found")
t.ok(any("drives the screen" in why for _d, why in crit) or not os.path.exists("/sys/class/drm"),
     "this PC: the GPU driving the screen is found")
sys.exit(t.finish())
