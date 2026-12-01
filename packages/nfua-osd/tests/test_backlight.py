#!/usr/bin/env python3
"""Laptop backlight + DDC/CI with no screen: a fake /sys/class/backlight tree, a stand-in logind
on a private dbus-daemon started here, a stand-in DDC/CI monitor. The panel is off
(enabled=false) so nothing shows; never the real logind, sysfs or ddcutil."""

import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import common as c  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

import backlight  # noqa: E402

t = Checks("nfua-osd backlight")
SYS = os.environ["NFUA_OSD_SYSFS"]
BL = os.path.join(SYS, "class", "backlight")
LOG = os.path.join(c.WORK, "logind.log")
FAKES = os.path.join(c.HERE, "fakes")


def panel(name, kind, raw, mx):
    d = os.path.join(BL, name)
    os.makedirs(d, exist_ok=True)
    for f, v in (("type", kind), ("brightness", raw), ("max_brightness", mx)):
        with open(os.path.join(d, f), "w") as fh:
            fh.write("%s\n" % v)
    os.symlink("brightness", os.path.join(d, "actual_brightness"))   # the kernel's read-back


def raw(name):
    with open(os.path.join(BL, name, "brightness")) as f:
        return int(f.read())


def logind_calls():
    try:
        with open(LOG) as f:
            return f.read().splitlines()
    except OSError:
        return []


def bright(*a):
    return c.run("brightness", *a)


def get(*a):
    rc, out, err = c.run("--get-brightness", "--json", *a)
    return json.loads(out) if rc == 0 else {"rc": rc, "err": err}


c.run("--set", "enabled=false")

print("==", "a desktop: no panel (this PC)")
t.eq(backlight.panels(), [], "empty sysfs: no panel")
t.eq(get(), {"devices": [], "default": None, "level": None, "preferred": "auto"},
     "--get-brightness --json: nothing, default null")
t.eq(bright("60")[0], 0, "brightness 60 = show only, exit 0 (brightness-toggle's flow)")
t.eq(bright("up")[0], 1, "brightness up with no panel: refused, exit 1")
t.ok(not c.calls(), "ddcutil not called by plain brightness / up / --get-brightness")

print("==", "this PC's own brightness path, on its real /sys (read only)")
# Alt+Q / Alt+ScrollLock run brightness-toggle (ddcutil on the external monitor itself), which then
# calls `nfua-osd brightness N` only to SHOW N: with no laptop panel that call must stay show-only,
# 0 included (Alt+ScrollLock = brightness 0 on the monitor is deliberate). Nothing is written here:
# the call is made only when the real /sys has no backlight panel.
real_bl = sorted(os.listdir("/sys/class/backlight")) if os.path.isdir("/sys/class/backlight") else []
os.environ["NFUA_OSD_SYSFS"] = "/sys"
real_panels = backlight.panels()
t.eq([p["name"] for p in real_panels], real_bl, "real /sys: the panels are what /sys/class/backlight holds (%s)"
     % (real_bl or "none: a desktop"))
if not real_panels:
    import run as osdrun  # noqa: E402
    shown = []
    orig_show, orig_settings = osdrun.show, osdrun.wire.settings
    osdrun.show = lambda line: shown.append(line) or 0
    osdrun.wire.settings = lambda data=None: dict(orig_settings(data), enabled=True)
    set_level = backlight.set_level
    writes = []
    backlight.set_level = lambda dev, pct: writes.append((dev["id"], pct)) or (True, "test")
    try:
        rcs = [osdrun.brightness([v]) for v in ("0", "60", "100")]
    finally:
        osdrun.show, osdrun.wire.settings, backlight.set_level = orig_show, orig_settings, set_level
    t.eq((rcs, shown), ([0, 0, 0], ["brightness 0", "brightness 60", "brightness 100"]),
         "brightness 0 / 60 / 100 with no panel: shown exactly as asked (0 stays 0: no floor on this path)")
    t.eq(writes, [], "... and nothing set: the monitor stays brightness-toggle's (ddcutil), no panel write")
    t.ok(not c.calls(), "... no ddcutil call from nfua-osd")
else:
    print("info: this machine has a laptop panel; the desktop path is checked on the stand-in only")
os.environ["NFUA_OSD_SYSFS"] = SYS

print("==", "picking the panel")
panel("acpi_video0", "firmware", 5, 10)
panel("intel_backlight", "raw", 48000, 96000)
panel("nv_backlight", "platform", 50, 100)
panel("broken", "raw", "x", 0)
t.eq([p["id"] for p in backlight.panels()],
     ["backlight:acpi_video0", "backlight:nv_backlight", "backlight:intel_backlight"],
     "firmware > platform > raw, broken entries skipped")
os.remove(os.path.join(BL, "acpi_video0", "type"))
t.eq(backlight.panels()[-1]["type"], "raw", "no type file = raw")
import shutil  # noqa: E402
shutil.rmtree(os.path.join(BL, "acpi_video0"))
shutil.rmtree(os.path.join(BL, "nv_backlight"))
shutil.rmtree(os.path.join(BL, "broken"))
t.eq([backlight.to_raw(p, 96000, "raw") for p in (0, 1, 4, 5, 6, 50, 100)], [4800, 4800, 4800, 4800, 5760, 48000, 96000],
     "percent -> raw: never below 5 % of max (raw 4800 of 96000), 0 included")
t.ok(backlight.to_raw(0, 96000, "raw") != 1 and backlight.to_raw(0, 4882, "raw") != 1,
     "live cases: 0 % no longer writes raw 1 of 96000 / of 4882 (a black panel)")
t.eq([backlight.to_raw(p, 4882, "raw") for p in (0, 5, 100)], [245, 245, 4882],
     "max 4882: the floor is 245 (5 % rounded up: 244 would be 4.998 %)")
t.ok(all(backlight.to_raw(p, mx, k) * 100 >= 5 * mx for mx in (1, 7, 10, 255, 937, 4882, 19393, 96000, 120000)
         for p in range(0, 101) for k in ("raw", "platform", "firmware")),
     "every max, every type, every percent: at least 5 % of max")
t.ok(all(backlight.to_raw(p, mx, "raw") <= mx for mx in (1, 7, 10, 4882, 96000) for p in range(0, 101)),
     "... and never above max")
t.eq([backlight.to_raw(p, 10, "firmware") for p in (0, 1, 100)], [1, 1, 10],
     "firmware too: 0 % keeps raw 1 of 10 (the floor of a small max)")
t.eq([backlight.floor_raw(m) for m in (1, 10, 100, 4882, 96000)], [1, 1, 5, 245, 4800], "floor_raw")
t.eq(backlight.to_percent(48000, 96000), 50, "raw -> percent")

print("==", "no logind: refused, nothing written")
os.chmod(os.path.join(BL, "intel_backlight", "brightness"), 0o444)
rc, out, err = bright("30")
t.eq((rc, raw("intel_backlight")), (1, 48000), "logind unreachable + read-only file: exit 1, unchanged")
t.ok("logind" in err, "the error names logind")
os.chmod(os.path.join(BL, "intel_backlight", "brightness"), 0o644)

print("==", "stand-in logind on a private bus")
conf = os.path.join(c.WORK, "bus.conf")
with open(conf, "w") as f:
    f.write('<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN" '
            '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd"><busconfig><type>session</type>'
            '<listen>unix:path=%s/bus</listen><policy context="default"><allow send_destination="*"/>'
            '<allow own="*"/><allow eavesdrop="false"/></policy></busconfig>' % c.WORK)
daemon = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--print-address"],
                          stdout=subprocess.PIPE, text=True)
addr = daemon.stdout.readline().strip()
t.ok(addr.startswith("unix:") and c.WORK in addr, "private dbus-daemon in the work folder")
os.environ["NFUA_OSD_LOGIND_BUS"] = addr
fake = subprocess.Popen([sys.executable, os.path.join(FAKES, "fake_logind.py"), addr, SYS, LOG],
                        stdout=subprocess.PIPE, text=True)
t.eq(fake.stdout.readline().strip(), "ready", "stand-in logind up")
try:
    rc, out, err = bright("30")
    t.eq((rc, raw("intel_backlight")), (0, 28800), "brightness 30 -> raw 28800 through logind")
    t.eq(logind_calls()[-1], "SetBrightness /org/freedesktop/login1/session/auto backlight intel_backlight 28800",
         "Session.SetBrightness on the session 'auto' (no XDG_SESSION_ID)")
    os.environ["XDG_SESSION_ID"] = "1"
    bright("40")
    t.eq(logind_calls()[-1].split()[1], "/org/freedesktop/login1/session/_31",
         "with XDG_SESSION_ID: the session from Manager.GetSession")
    del os.environ["XDG_SESSION_ID"]
    t.eq(get()["level"], 40, "--get-brightness reads 40 back")
    c.run("--set", "brightness_step=10")
    t.eq((bright("up")[0], get()["level"]), (0, 50), "up: 40 -> 50")
    t.eq((bright("down")[0], get()["level"]), (0, 40), "down: 50 -> 40")
    bright("100")
    n = len(logind_calls())
    t.eq((bright("up")[0], len(logind_calls())), (0, n), "up at 100: no write")
    bright("3")
    t.eq(raw("intel_backlight"), 4800, "brightness 3 on a laptop panel: 5 % (raw 4800 of 96000)")
    n = len(logind_calls())
    t.eq((bright("down")[0], raw("intel_backlight"), len(logind_calls())), (0, 4800, n),
         "down at the floor: stays at 5 %, no write (was raw 1 = black)")
    t.eq((bright("0")[0], raw("intel_backlight")), (0, 4800), "brightness 0 on a laptop panel: 5 %, never raw 1")
    t.eq(get()["devices"][0].get("min"), 5, "--get-brightness --json names the panel's lowest level (min 5)")
    panel("tiny_backlight", "raw", 2441, 4882)
    t.eq((bright("0", "--device", "backlight:tiny_backlight", "--no-show")[0], raw("tiny_backlight")), (0, 245),
         "max 4882: brightness 0 -> raw 245 (was 1)")
    shutil.rmtree(os.path.join(BL, "tiny_backlight"))
    t.eq(bright("200")[0], 2, "brightness 200: exit 2")
    t.eq(bright("50", "--device")[0], 2, "--device with no id: exit 2")
    t.eq(bright("50", "--device", "backlight:nope")[0], 1, "unknown device: exit 1")
    t.eq(bright("50", "--no-show")[0], 0, "--no-show sets only")
    t.eq(raw("intel_backlight"), 48000, "... to 50")
    open(os.path.join(SYS, "refuse"), "w").close()
    os.chmod(os.path.join(BL, "intel_backlight", "brightness"), 0o444)
    t.eq((bright("20")[0], raw("intel_backlight")), (1, 48000), "polkit says no + read-only: exit 1, unchanged")
    os.chmod(os.path.join(BL, "intel_backlight", "brightness"), 0o644)
    t.eq((bright("20")[0], raw("intel_backlight")), (0, 19200), "logind refused, writable file (udev rule): sysfs write")
    os.remove(os.path.join(SYS, "refuse"))

    print("==", "laptop + external monitor")
    os.environ["NFUA_OSD_DDCUTIL"] = os.path.join(FAKES, "ddcutil")
    d = get("--ddc")
    t.eq([(x["id"], x["kind"], x["level"]) for x in d["devices"]],
         [("backlight:intel_backlight", "internal", 20), ("ddc:5", "external", 60)],
         "--ddc: the panel first, then the DDC/CI monitor")
    t.eq(d["default"], "backlight:intel_backlight", "default = the internal panel")
    t.eq((bright("35", "--device", "ddc:5", "--no-show")[0], get("--ddc")["devices"][1]["level"]),
         (0, 35), "--device ddc:5 sets the monitor over DDC/CI")
    t.eq(raw("intel_backlight"), 19200, "... the panel untouched")
    t.eq((bright("0", "--device", "ddc:5", "--no-show")[0], get("--ddc")["devices"][1]["level"]),
         (0, 0), "a DDC/CI monitor has no floor: brightness 0 = 0 (as Alt+ScrollLock's brightness-toggle 0)")
    bright("35", "--device", "ddc:5", "--no-show")
    t.eq(c.run("--set", "brightness_device=ddc:5")[0], 0, "pick the monitor")
    t.eq((bright("up")[0], get("--ddc")["devices"][1]["level"]), (0, 40), "up now steps the monitor 35 -> 40")
    t.eq(get()["default"], "ddc:5", "--get-brightness default follows the setting")
    c.run("--set", "brightness_device=backlight:gone")
    t.eq((bright("70")[0], raw("intel_backlight")), (0, 67200), "a picked device that is gone: the panel")
    c.run("--set", "brightness_device=auto")
    rc, out, err = c.run("--get-brightness")
    t.ok(rc == 0 and out.startswith("*backlight:intel_backlight"), "text form marks the default")
    t.ok(all(l.startswith("ddcutil") for l in c.calls()), "only the stand-in ddcutil logged")

    print("==", "DDC/CI monitor whose VCP 10 max is not 100")
    ddc_file, ddc_max = os.path.join(c.STUB, "ddc"), os.path.join(c.STUB, "ddc_max")

    def ddc_raw():
        with open(ddc_file) as f:
            return int(f.read())

    def ddc_put(v, mx):
        with open(ddc_file, "w") as f:
            f.write("%d\n" % v)
        with open(ddc_max, "w") as f:
            f.write("%d\n" % mx)

    # this PC's kind (max 100: brightness-toggle writes 0..100 raw): the value written IS the percent
    ddc_put(60, 100)
    for pct in (0, 35, 60, 100):
        rc = bright(str(pct), "--device", "ddc:5", "--no-show")[0]
        t.eq((rc, ddc_raw()), (0, pct), "max 100: brightness %d writes raw %d (unchanged)" % (pct, pct))
    for mx, cases in ((50, ((35, 18), (100, 50), (60, 30), (0, 0))),
                      (255, ((35, 89), (100, 255), (5, 13))),
                      (1000, ((35, 350), (100, 1000), (1, 10)))):
        ddc_put(mx // 2, mx)
        t.eq(get("--ddc")["devices"][1]["level"], 50, "max %d: raw %d reads as 50 %%" % (mx, mx // 2))
        for pct, want in cases:
            rc = bright(str(pct), "--device", "ddc:5", "--no-show")[0]
            t.eq((rc, ddc_raw()), (0, want), "max %d: brightness %d writes raw %d" % (mx, pct, want))
        d = get("--ddc")["devices"][1]
        t.eq((d["level"], d["max"]), (round(cases[-1][1] * 100 / mx), mx),
             "max %d: reads back as the percent it was set to, max reported" % mx)
    ddc_put(25, 50)
    c.run("--set", "brightness_device=ddc:5")
    t.eq((bright("up")[0], ddc_raw(), get("--ddc")["devices"][1]["level"]), (0, 30, 60),
         "max 50: up steps 50 -> 60 %: raw 25 -> 30")
    c.run("--set", "brightness_device=auto")
    n = len(c.calls())
    backlight.ddc_set(5, 40)                            # no max from a read before: it reads one
    t.eq((ddc_raw(), [l.split()[-2:] for l in c.calls()[n:]]), (20, [["getvcp", "10"], ["10", "20"]]),
         "ddc_set without a known max reads it first (getvcp), then writes the scaled raw 20")
    os.remove(ddc_max)
finally:
    fake.kill()
    daemon.kill()
    fake.wait()
    daemon.wait()

sys.exit(t.finish())
