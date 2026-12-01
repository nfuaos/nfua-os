#!/usr/bin/env python3
"""The battery part (battery.py): readings from a stand-in /sys/class/power_supply, the tooltip text,
and where the bar puts the part. No display, no real battery: NFUA_TASKBAR_POWER_SUPPLY points at a
throwaway folder, never the real /sys."""
import os
import sys
import tempfile

for k in ("DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS"):
    os.environ.pop(k, None)
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import battery  # noqa: E402

count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)))


def put(root, name, **files):
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    for k, v in files.items():
        with open(os.path.join(d, k), "w") as f:
            f.write(str(v) + "\n")


with tempfile.TemporaryDirectory(prefix="battery-test-") as root:
    os.environ["NFUA_TASKBAR_POWER_SUPPLY"] = root
    check("empty folder: no battery", battery.read() is None and not battery.present())
    put(root, "ADP0", type="Mains", online=0)
    put(root, "hidpp_battery_0", type="Battery", scope="Device", capacity=55, status="Discharging")
    check("a mains adapter and a mouse cell are not the battery", not battery.present())

    # 59.26 Wh full, 29.63 Wh now (50 %), drawing 10 W: 2 h 58 min left
    put(root, "BAT0", type="Battery", status="Discharging", capacity=50, energy_now=29630000,
        energy_full=59260000, power_now=10000000)
    i = battery.read()
    check("discharging reading", i and i["percent"] == 50 and i["state"] == "discharging" and i["minutes"] == 178, i)
    check("discharging text", battery.describe(i) == "50 % · 2 h 58 min left", battery.describe(i))

    put(root, "BAT0", type="Battery", status="Charging", capacity=50, energy_now=29630000,
        energy_full=59260000, power_now=30000000)
    i = battery.read()
    check("charging reading", i["state"] == "charging" and i["minutes"] == 59 and i["plugged"], i)
    check("charging text", battery.describe(i) == "50 % · charging, 59 min until full", battery.describe(i))

    put(root, "ADP0", type="Mains", online=1)
    put(root, "BAT0", type="Battery", status="Full", capacity=100, energy_now=59260000, energy_full=59260000,
        power_now=0)
    i = battery.read()
    check("full text", battery.describe(i) == "100 % · fully charged" and i["plugged"] is True, i)

    put(root, "BAT0", type="Battery", status="Not charging", capacity=80, energy_now=47400000, energy_full=59260000,
        power_now=0)
    i = battery.read()
    check("charge limit held: plugged in, not charging",
          battery.describe(i) == "80 % · plugged in, not charging" and i["plugged"] is True,
          (battery.describe(i), i))

    # M-153: Mains online=1 / online=0 cross-check on info["plugged"]
    put(root, "ADP0", type="Mains", online=0)
    put(root, "BAT0", type="Battery", status="Full", capacity=100, energy_now=59260000, energy_full=59260000,
        power_now=0)
    check("M-153: Mains online=0 marks full battery as unplugged (plugged=False)",
          battery.mains_online() is False and battery.read()["plugged"] is False, battery.read())
    put(root, "ADP0", type="Mains", online=1)
    put(root, "BAT0", type="Battery", status="Discharging", capacity=80, energy_now=47400000, energy_full=59260000,
        power_now=0)
    check("M-153: Mains online=1 marks battery as plugged even before BAT status flips",
          battery.mains_online() is True and battery.read()["plugged"] is True, battery.read())
    put(root, "ADP0", type="Mains", online=0)

    # charge_* units (some batteries), no rate file: percentage without a time
    os.remove(os.path.join(root, "BAT0", "energy_now"))
    os.remove(os.path.join(root, "BAT0", "energy_full"))
    put(root, "BAT0", type="Battery", status="Discharging", capacity=42, charge_now=2100000, charge_full=5000000)
    i = battery.read()
    check("charge units, no rate", i["percent"] == 42 and i["minutes"] is None, i)
    check("no time left: still a sentence", battery.describe(i) == "42 % · on battery", battery.describe(i))

    # only the capacity file
    put(root, "BAT0", type="Battery", status="Discharging", capacity=17)
    os.remove(os.path.join(root, "BAT0", "charge_now"))
    os.remove(os.path.join(root, "BAT0", "charge_full"))
    check("capacity only", battery.read()["percent"] == 17, battery.read())

    # AUD-39: signed fuel gauges report negative current_now / power_now while discharging
    os.remove(os.path.join(root, "BAT0", "power_now"))
    put(root, "BAT0", type="Battery", status="Discharging", capacity=50, charge_now=3000000, charge_full=6000000,
        current_now=-1500000, voltage_now=12000000)
    i = battery.read()
    check("AUD-39: negative current_now computes positive minutes remaining",
          i and i["minutes"] == 120 and i["state"] == "discharging", i)
    w = battery.watts()
    check("M-73: watts from abs(current_now) * voltage_now when power_now absent",
          w is not None and abs(w - 18.0) < 1e-6, w)
    put(root, "BAT0", type="Battery", status="Discharging", capacity=50, energy_now=29630000, energy_full=59260000,
        power_now=-10000000)
    i = battery.read()
    w = battery.watts()
    check("AUD-39 + M-73: negative power_now computes positive minutes and watts",
          i and i["minutes"] == 178 and w is not None and abs(w - 10.0) < 1e-6, (i, w))
    os.remove(os.path.join(root, "BAT0", "power_now"))
    os.remove(os.path.join(root, "BAT0", "current_now"))
    os.remove(os.path.join(root, "BAT0", "voltage_now"))
    check("M-73: watts is None when power_now and current/voltage absent", battery.watts() is None, battery.watts())

    # where the bar puts it
    import items
    cfg = {"system_icons": {}}
    names = items.placed(["start", "tasks", "tray", "network", "volume", "clock"], cfg)
    check("left of the network icon", names.index("battery") == names.index("network") - 1, names)
    check("no network icon: left of the volume icon",
          (lambda n: n.index("battery") == n.index("volume") - 1)(items.placed(["start", "tasks", "volume"], cfg)))
    off = items.placed(["start", "network"], {"system_icons": {"battery": False}})
    check("system icon switched off: not placed", "battery" not in off, off)
    again = items.placed(items.placed(["start", "network"], cfg), cfg)
    check("placing twice adds it once", again.count("battery") == 1, again)
    check("the Notification Area window does not store it",
          "battery" not in items.merged_items(["start", "battery", "network"], ["start", "network"], cfg))
    import shutil
    shutil.rmtree(os.path.join(root, "BAT0"))
    check("desktop (no battery): the bar is as before",
          "battery" not in items.placed(["start", "network", "volume"], cfg))
    check("a part named battery is known", "battery" in items.BUILTIN and "battery" in items.SYSTEM_ICONS)

    # health from the design capacity (an honest controller)
    put(root, "BAT0", type="Battery", status="Charging", capacity=50, energy_now=25000000, energy_full=50000000,
        energy_full_design=62500000, cycle_count=212, power_now=25000000)
    i = battery.read()
    check("honest battery: health = full / design", i.get("health", "missing") == 80 and i.get("reliable"), i)
    check("honest battery: charging time kept", i["minutes"] == 60, i)
    put(root, "BAT0", energy_full=62500000, cycle_count=0)
    i = battery.read()
    check("cycle count 0 with full == design (energy pair): health unknown, no time until full",
          i.get("health", "missing") is None and not i.get("reliable") and i["minutes"] is None and i["percent"] == 40, i)
    check("its text: the percentage, charging, no time", battery.describe(i) == "40 % · charging", battery.describe(i))
    put(root, "BAT0", cycle_count=3)
    i = battery.read()
    check("a real cycle count with full == design: trusted", i.get("reliable") and i.get("health", "missing") == 100 and i["minutes"], i)
    os.remove(os.path.join(root, "BAT0", "cycle_count"))
    i = battery.read()
    check("no cycle_count file is not a count of 0", i.get("reliable") and i["minutes"] == 90, i)
    put(root, "BAT0", cycle_count=0, status="Discharging")
    i = battery.read()
    check("unreliable controller, discharging: the time left still shows", i["minutes"] == 60 and not i.get("reliable"), i)
    shutil.rmtree(os.path.join(root, "BAT0"))

# a sysfs fixture: a laptop whose controller makes the numbers up (charge_* pair, cycle count 0)
FIX = os.path.join(HERE, "fixtures", "power_supply-unreliable-ec")
os.environ["NFUA_TASKBAR_POWER_SUPPLY"] = FIX
i = battery.read()
check("fixture: one battery, the adapter left out", battery.batteries() == [os.path.join(FIX, "BAT0")], battery.batteries())
check("fixture: the controller is not trusted", getattr(battery, "unreliable", lambda d: False)(os.path.join(FIX, "BAT0")) and not i.get("reliable"), i)
check("fixture charging: the percentage shows", i["percent"] == 50 and i["state"] == "charging", i)
check("fixture charging: no time until full (the raw rate would say 9 h 28 min)", i["minutes"] is None, i)
check("fixture: health unknown", i.get("health", "missing") is None, i)
check("fixture text", battery.describe(i) == "50 % · charging", battery.describe(i))
with tempfile.TemporaryDirectory(prefix="battery-fixture-") as copy:
    shutil.copytree(FIX, os.path.join(copy, "ps"))
    os.environ["NFUA_TASKBAR_POWER_SUPPLY"] = os.path.join(copy, "ps")
    put(os.path.join(copy, "ps"), "BAT0", charge_full=2500000)
    i = battery.read()
    check("fixture copy with a worn battery (full below design): trusted again, health 88 %",
          i.get("reliable") and i.get("health", "missing") == 88 and i["minutes"] == 428, i)

# the battery flyout's texts and its brightness gate (batflyout.py; the flyout itself: test_battery_flyout.py)
import batflyout  # noqa: E402
os.environ["NFUA_TASKBAR_POWER_SUPPLY"] = FIX
check("flyout line, lying controller charging: no time until full", batflyout.status_line(battery.read()) == "Charging",
      batflyout.status_line(battery.read()))
for info, want in (({"state": "discharging", "minutes": 178}, "2 h 58 min remaining"),
                   ({"state": "discharging", "minutes": None}, "On battery"),
                   ({"state": "charging", "minutes": 59}, "Charging · 59 min until full"),
                   ({"state": "full", "minutes": None}, "Fully charged"),
                   ({"state": "idle", "minutes": None}, "Plugged in, not charging")):
    check("flyout line: %s" % want, batflyout.status_line(dict(info, percent=50)) == want, batflyout.status_line(dict(info, percent=50)))
for info, w, want in (({"state": "discharging"}, 12.46, "Using 12.5 W"),
                      ({"state": "charging"}, 18.0, "Charging 18.0 W"),
                      ({"state": "full"}, 5.0, ""),
                      ({"state": "idle"}, 5.0, ""),
                      ({"state": "discharging"}, None, ""),
                      ({"state": "discharging"}, 0.0, "")):
    got = batflyout.watts_line(dict(info, percent=50), w)
    check("M-73 watts_line (%s, %r) -> %r" % (info["state"], w, want), got == want, got)
with tempfile.TemporaryDirectory(prefix="battery-sys-") as fake:
    os.makedirs(os.path.join(fake, "class", "backlight"))
    check("stand-in desktop (empty class/backlight): no brightness slider", not batflyout.panel_present(fake))
    os.makedirs(os.path.join(fake, "class", "backlight", "panel0"))
    check("stand-in laptop (a panel): the brightness slider may show", batflyout.panel_present(fake))
    check("no class/backlight folder at all: no slider", not batflyout.panel_present(os.path.join(fake, "none")))

# this machine's real state, read only: without a battery the bar has no battery part, so there is no
# flyout to open, and without a backlight panel there would be no brightness slider either
REAL_PS = "/sys/class/power_supply"
os.environ["NFUA_TASKBAR_POWER_SUPPLY"] = REAL_PS
if not battery.batteries(REAL_PS):
    check("this machine (no battery): no battery part, so no flyout",
          not battery.present() and "battery" not in items.placed(["start", "tasks", "tray", "network", "volume"], {"system_icons": {}}))
else:
    print("(this machine has a battery: the no-battery check is for desktops)")
if not batflyout.panel_present("/sys"):
    check("this machine (no backlight panel): the brightness slider would stay hidden", not batflyout.panel_present("/sys"))
else:
    print("(this machine has a backlight panel)")

print("\n%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
