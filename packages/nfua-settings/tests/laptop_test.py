#!/usr/bin/env python3
"""Laptop pages on a private screen with a sandbox HOME (run by tests/all.sh): Devices > Touchpad,
System > Battery, and the Display page's brightness slider on a laptop panel.

Stand-ins only: a touchpad in the stand-in xinput / xfconf (tests/fakemouse.py), udev's database and
/sys/class/power_supply under $W/root, powerprofilesctl and nfua-osd in $W/bin. The real input devices,
power profile and backlight are never changed; this PC's own answer (no touchpad, no battery) is read
from the real udev database and /sys only.
"""
import json
import os
import subprocess
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
import fixtures  # noqa: E402
fixtures.seed(W)
fixtures.seed_mouse(W)
R = W + "/laptoproot"

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


import battery  # noqa: E402
import touchpad  # noqa: E402
import mouse  # noqa: E402
os.environ.pop("NFUA_SETTINGS_ROOT", None)
check("this PC (real udev database, real /sys, read only): no touchpad, no battery: both pages left out",
      touchpad.present() is False and battery.present() is False)
import pages  # noqa: E402
reg = pages.registry()
check("... and not in the window", reg.find("touchpad") is None and reg.find("batterysaver") is None)

# ---------------------------------------------------------------- a stand-in laptop
os.environ["NFUA_SETTINGS_ROOT"] = R
fixtures.w(R + "/run/udev/data/c13:70", "E:ID_INPUT=1\nE:ID_INPUT_TOUCHPAD=1\n")
fixtures.w(R + "/run/udev/data/c13:71", "E:ID_INPUT=1\nE:ID_INPUT_MOUSE=1\n")
ps = R + "/sys/class/power_supply"
for k, v in {"type": "Battery", "status": "Discharging", "energy_now": "30000000", "energy_full": "60000000",
             "power_now": "10000000", "capacity": "50"}.items():
    fixtures.w(ps + "/BAT0/" + k, v + "\n")
for k, v in {"type": "Battery", "scope": "Device", "capacity": "80"}.items():
    fixtures.w(ps + "/hidpp_battery_0/" + k, v + "\n")              # a mouse's battery: not the computer's
fixtures.w(ps + "/AC/type", "Mains\n")
fixtures.w(ps + "/AC/online", "0\n")
st = json.load(open(W + "/mouse-state.json"))
st["xinput"]["12"] = {"name": "Test Synaptics TouchPad", "props": {
    "Device Enabled": "1", "libinput Tapping Enabled": "0", "libinput Tapping Button Mapping Enabled": "1, 0",
    "libinput Natural Scrolling Enabled": "0", "libinput Scrolling Pixel Distance": "15",
    "libinput Disable While Typing Enabled": "1", "libinput Send Events Modes Available": "1, 1",
    "libinput Send Events Mode Enabled": "0, 0", "libinput Accel Speed": "0.000000"}}
st["xinput"]["13"] = {"name": "Test Switched-off Keyboard", "props": {        # floats (off), no pointer property
    "Device Enabled": "0", "libinput Send Events Modes Available": "1, 0", "libinput Send Events Mode Enabled": "0, 0"}}
json.dump(st, open(W + "/mouse-state.json", "w"), indent=1)
fixtures.w(W + "/ppd", "balanced\n")
fixtures.w(W + "/bin/powerprofilesctl", '#!/bin/bash\necho "powerprofilesctl $*" >> "$NFUA_SETTINGS_CALLS"\n'
           'case "$1" in get) cat "$W/ppd";; set) echo "$2" > "$W/ppd";; *) exit 2;; esac\n', 0o755)
fixtures.w(W + "/panel", "40\n")
fixtures.w(W + "/bin/nfua-osd", '#!/bin/bash\necho "nfua-osd $*" >> "$NFUA_SETTINGS_CALLS"\n'
           'if [ "$1" = --get-brightness ]; then L=$(cat "$W/panel"); echo "{\\"devices\\": [{\\"id\\": \\"backlight:intel_backlight\\",'
           ' \\"kind\\": \\"internal\\", \\"type\\": \\"backlight\\", \\"level\\": $L}], \\"default\\": \\"backlight:intel_backlight\\",'
           ' \\"level\\": $L}"; exit 0; fi\n'
           'if [ "$1" = brightness ]; then echo "$2" > "$W/panel"; exit 0; fi\nexit 2\n', 0o755)

check("stand-in laptop: touchpad and battery found", touchpad.present() and battery.present())
reg = pages.registry()
dev = [p.id for p in reg.categories[1].pages]
sysp = [p.id for p in reg.categories[0].pages]
check("Touchpad right after Mouse, Battery right after Power & sleep", dev[dev.index("mouse") + 1] == "touchpad"
      and sysp[sysp.index("powersleep") + 1] == "batterysaver", "%s | %s" % (dev, sysp))

from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QLabel  # noqa: E402
import app as appmod  # noqa: E402
qapp = appmod.make_app()
win = appmod.SettingsWindow(reg)
win.resize(1130, 1000)
win.show()
QTest.qWaitForWindowExposed(win)
win.open_page("touchpad")
Wf = win.widget_for


def props():
    return json.load(open(W + "/mouse-state.json"))["xinput"]["12"]["props"]


def xf(prop):
    v = json.load(open(W + "/mouse-state.json"))["xfconf"]["pointers"].get("/Test_Synaptics_TouchPad/Properties/" + prop.replace(" ", "_"))
    return v and v["v"]


check("touchpad read: on, tap off, two-finger = right, natural off, speed 8 of 9 (distance 15), off-while-typing on",
      Wf("touchpad.on").control.isChecked() and not Wf("touchpad.tap").control.isChecked()
      and Wf("touchpad.two-finger").control.isChecked() and not Wf("touchpad.natural").control.isChecked()
      and Wf("touchpad.scroll-speed").control.value() == 8 and Wf("touchpad.dwt").control.isChecked()
      and Wf("touchpad.with-mouse").control.isChecked())
win.grab().save(os.path.join(ROOT, "shots", "touchpad-dark.png"))
Wf("touchpad.tap").control.click()
QTest.qWait(300)
check("tap to click on → xinput + xfconf pointers", props()["libinput Tapping Enabled"] == "1" and xf("libinput Tapping Enabled") == [1])
Wf("touchpad.natural").control.click()
QTest.qWait(300)
check("natural scrolling on", props()["libinput Natural Scrolling Enabled"] == "1" and xf("libinput Natural Scrolling Enabled") == [1])
Wf("touchpad.two-finger").control.click()
QTest.qWait(300)
check("two-finger tap off → mapping lmr (0, 1)", props()["libinput Tapping Button Mapping Enabled"] == "0, 1"
      and xf("libinput Tapping Button Mapping Enabled") == [0, 1])
s = Wf("touchpad.scroll-speed").control
s.setValue(1)
QTest.qWait(800)
check("scroll speed slowest → distance 50", props()["libinput Scrolling Pixel Distance"] == "50", props()["libinput Scrolling Pixel Distance"])
Wf("touchpad.with-mouse").control.click()
QTest.qWait(300)
check("off when a mouse is connected → send events 0, 1", props()["libinput Send Events Mode Enabled"] == "0, 1")
Wf("touchpad.dwt").control.click()
QTest.qWait(300)
check("off while typing switched off", props()["libinput Disable While Typing Enabled"] == "0")
Wf("touchpad.on").control.click()
QTest.qWait(300)
check("touchpad off → Device Enabled 0", props()["Device Enabled"] == "0")
# H-27: X lists a switched-off device as "∼ … [floating slave]"; it must stay in Settings so it can be switched on again
listing = subprocess.run([W + "/bin/xinput", "list"], capture_output=True, text=True).stdout
check("stand-in xinput lists the switched-off touchpad as a floating slave, as X does",
      "∼ Test Synaptics TouchPad" in listing and "[floating slave]" in listing, listing)
pads = touchpad.touchpads()
check("the switched-off touchpad is still found (floating), and reads as off",
      [p["name"] for p in pads] == ["Test Synaptics TouchPad"] and pads[0]["floating"] and touchpad.enabled() is False, str(pads))
check("a floating keyboard is not taken for a pointer", "Test Switched-off Keyboard" in listing
      and all(d["name"] != "Test Switched-off Keyboard" for d in mouse.devices()))
win.open_page("batterysaver")
QTest.qWait(200)
win.open_page("touchpad")
QTest.qWait(300)
on = Wf("touchpad.on")
check("page re-opened: the touchpad row is there, off and changeable (not 'no touchpad is connected')",
      on is not None and on.control is not None and on.item.writable and not on.control.isChecked(),
      on and str(on.item.readonly))
if on is not None and on.control is not None:
    on.control.click()
    QTest.qWait(300)
check("switched on again from Settings → Device Enabled 1, attached again", props()["Device Enabled"] == "1"
      and touchpad.touchpads() and not touchpad.touchpads()[0]["floating"] and on.control.isChecked())
check("the mice are untouched", all(d["props"].get("libinput Tapping Enabled") is None
                                    for i, d in json.load(open(W + "/mouse-state.json"))["xinput"].items() if i not in ("12", "13")))

# ---------------------------------------------------------------- battery
win.open_page("batterysaver")
lv = " ".join(l.text() for l in Wf("battery.level").findChildren(QLabel))
check("battery: 50 %, on battery, 3 h 0 min left (the mouse's battery left out)", "50 %   on battery   (3 h 0 min left)" in lv, lv)
us = " ".join(l.text() for l in Wf("battery.usage").findChildren(QLabel))
check("usage: power draw 10.0 W", "Power draw now: 10.0 W" in us, us)
sv = Wf("battery.saver")
check("battery saver off (balanced)", sv.control.isChecked() is False)
sv.control.click()
QTest.qWait(300)
check("battery saver on → power-saver", open(W + "/ppd").read().strip() == "power-saver" and sv.control.isChecked())
sv.control.click()
QTest.qWait(300)
check("off → the profile before it (balanced)", open(W + "/ppd").read().strip() == "balanced")
win.grab().save(os.path.join(ROOT, "shots", "battery-dark.png"))

# ---------------------------------------------------------------- G8: a Claude session only reads these pages
from model import SetError  # noqa: E402


def ncalls():
    return len(open(os.environ["NFUA_SETTINGS_CALLS"]).read().splitlines())


os.environ["CLAUDECODE"] = "1"
try:
    win.open_page("touchpad")
    QTest.qWait(200)
    rows = [Wf(k) for k in ("touchpad.on", "touchpad.tap", "touchpad.two-finger", "touchpad.natural",
                            "touchpad.scroll-speed", "touchpad.dwt", "touchpad.with-mouse")]
    check("touchpad from an automation session: every row shown with its value, locked with the reason",
          all(r is not None and r.control is not None and not r.item.writable and "automation session" in str(r.item.readonly)
              for r in rows) and Wf("touchpad.on").control.isChecked(), str([r and r.item.readonly for r in rows]))
    before, n = props(), ncalls()
    try:
        touchpad.set_tap(False)
        refused = False
    except SetError as e:
        refused = "automation session" in str(e)
    check("... a write asked anyway is refused before any tool runs", refused and props() == before and ncalls() == n)
    win.open_page("batterysaver")
    QTest.qWait(200)
    sv = Wf("battery.saver")
    check("Battery saver from an automation session: shown, locked with the reason", sv.control is not None
          and not sv.item.writable and "automation session" in str(sv.item.readonly) and Wf("battery.level") is not None)
    n = ncalls()
    try:
        battery.set_saver(True)
        refused = False
    except SetError as e:
        refused = "automation session" in str(e)
    check("... a switch asked anyway is refused, powerprofilesctl never run", refused and ncalls() == n
          and open(W + "/ppd").read().strip() == "balanced")
finally:
    os.environ.pop("CLAUDECODE", None)
check("back on the desktop: the rows are changeable again", touchpad.gate() is None and battery.gate() is None)

# ---------------------------------------------------------------- the brightness slider on a laptop panel
import brightness  # noqa: E402
check("laptop panel found through the OSD", brightness.panel() == {"id": "backlight:intel_backlight", "level": 40, "min": 5})
check("read 40 from the panel", brightness.read() == 40)
check("write 65: nfua-osd brightness 65 --device backlight:intel_backlight --no-show, read back",
      brightness.write(65, verify=True) and open(W + "/panel").read().strip() == "65"
      and any(c.startswith("nfua-osd brightness 65 --device backlight:intel_backlight --no-show")
              for c in open(os.environ["NFUA_SETTINGS_CALLS"]).read().splitlines()))
check("no DDC tool asked on a laptop", not [c for c in open(os.environ["NFUA_SETTINGS_CALLS"]).read().splitlines()
                                            if c.startswith(("ddcutil", "brightness-toggle"))])
win.close()
print("laptop: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
testing.qt_exit(1 if fails else 0, threads=appmod.page_workers())
