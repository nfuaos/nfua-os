#!/usr/bin/env python3
"""The battery flyout (batflyout.py) on the hidden screen (tests/hidden.sh): a real click on the battery part
opens it; it shows the charge, the state and the time (no time until full from a controller that makes its
numbers up, H-37), the power mode slider over a stand-in power mode daemon (tests/fakeprofiles.py on a private
dbus-daemon at $NFUA_TASKBAR_PROFILES_BUS, both bus names), the brightness slider through a stand-in OSD
(tests/fakeosd.py, $NFUA_TASKBAR_OSD) only for a panel in a stand-in /sys/class/backlight, and the Battery
settings link (a stand-in settings program). A desktop stand-in (no panel, no daemon) hides both sliders.
Run through hidden.sh only; never :0, never the system bus, never the real OSD or /sys."""
import json
import os
import warnings
import shutil
import signal
import subprocess
import sys
import tempfile
import time

if not os.environ.get("NFUA_HIDDEN_DISPLAY"):
    print("run through tests/hidden.sh (private screen)")
    sys.exit(2)
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
ADDR = os.environ.get("NFUA_TASKBAR_PROFILES_BUS", "")
if not ADDR.startswith("unix:path=") or "/run/dbus/" in ADDR:
    print("NFUA_TASKBAR_PROFILES_BUS must be a private test bus (hidden.sh sets it)")
    sys.exit(2)
import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

import battery  # noqa: E402
import batflyout  # noqa: E402
import config  # noqa: E402
import look  # noqa: E402
from nfua_common.testing import mouse  # noqa: E402

warnings.simplefilter("ignore", DeprecationWarning)
count = fails = 0
procs = []


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)), flush=True)
    return ok


def put(root, name, **files):
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    for k, v in files.items():
        with open(os.path.join(d, k), "w") as f:
            f.write(str(v) + "\n")


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        while Gtk.events_pending():
            Gtk.main_iteration()
        time.sleep(0.01)


def until(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        pump(0.05)
        try:
            v = cond()
        except Exception:
            v = None
        if v:
            return v
    return cond()


def lines(path):
    try:
        with open(path) as f:
            return [l.strip() for l in f if l.strip()]
    except OSError:
        return []


def centre(rect):
    return rect[0] + rect[2] // 2, rect[1] + rect[3] // 2


class DummyBar:
    menus = 0

    def context_menu(self, *_a):
        DummyBar.menus += 1


W = tempfile.mkdtemp(prefix="battery-flyout-", dir=os.environ.get("W") or None)
SYS = os.path.join(W, "sys")
PS = os.path.join(SYS, "class", "power_supply")
BL = os.path.join(SYS, "class", "backlight")
OSD_DIR = os.path.join(W, "osd")
os.makedirs(OSD_DIR)
os.makedirs(BL)
os.environ["NFUA_TASKBAR_SYSFS"] = SYS
os.environ["NFUA_TASKBAR_POWER_SUPPLY"] = PS
os.environ["NFUA_TASKBAR_OSD"] = os.path.join(HERE, "fakeosd.py")
os.environ["FAKE_OSD_DIR"] = OSD_DIR
PLOG = os.path.join(W, "profiles.log")
SLOG = os.path.join(W, "settings.log")
OLOG = os.path.join(OSD_DIR, "osd.log")
settings_prog = os.path.join(W, "settings-standin")
with open(settings_prog, "w") as f:
    f.write('#!/bin/sh\necho "$@" >> "%s"\n' % SLOG)
os.chmod(settings_prog, 0o755)


def osd_answer(default, level):
    with open(os.path.join(OSD_DIR, "devices.json"), "w") as f:
        devs = [{"id": default, "name": "panel", "kind": "internal", "type": "raw", "level": level, "raw": level,
                 "max": 100}] if default else []
        json.dump({"devices": devs, "default": default, "level": level, "preferred": "auto"}, f)


def daemon(which, offered, active, refused=()):
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "fakeprofiles.py"), ADDR, which, PLOG,
                          ",".join(offered), active, ",".join(refused)])
    procs.append(p)
    want = "ready " + batflyout.DAEMONS[0 if which == "upower" else 1][0]
    seen = lines(PLOG).count(want)
    end = time.time() + 5
    while time.time() < end and lines(PLOG).count(want) <= seen:
        time.sleep(0.05)
    return p


def stop(p):
    if p.poll() is None:
        p.send_signal(signal.SIGTERM)
        try:
            p.wait(3)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--address=" + ADDR])
procs.append(bus)
sock = ADDR[len("unix:path="):].split(",")[0]
end = time.time() + 5
while time.time() < end and not os.path.exists(sock):
    time.sleep(0.05)

try:
    look.Sheets(Gdk.Screen.get_default())        # the taskbar's own style sheets: the flyout as it looks
    cfg = dict(config.DEFAULTS["battery"]) if hasattr(config, "DEFAULTS") else {"padding_left": 6, "padding_right": 6, "poll": 30}
    check("defaults: the link opens Settings' battery page", cfg.get("settings") == "nfua-settings --page batterysaver", cfg)
    check("defaults: the slider talks to the OSD", cfg.get("osd") == "nfua-osd", cfg)
    cfg["settings"] = settings_prog + " --page batterysaver"

    # ---- a laptop: battery discharging, a panel, the newer daemon with three modes
    put(PS, "BAT0", type="Battery", status="Discharging", capacity=50, energy_now=29630000,
        energy_full=59260000, power_now=10000000)
    put(BL, "panel0", brightness=40, max_brightness=100, type="raw")
    osd_answer("backlight:panel0", 40)
    d1 = daemon("upower", ["power-saver", "balanced", "performance"], "balanced")
    bar = Gtk.Window()
    bar.set_decorated(False)
    cell = battery.Battery(DummyBar(), "battery", cfg)
    bar.add(cell)
    bar.show_all()
    geo = Gdk.Display.get_default().get_monitor(0).get_geometry()
    bar.move(geo.width - 200, geo.height - 60)
    pump(0.8)
    r = batflyout.screen_rect(cell)
    check("the battery part is on screen", r and r[2] > 0, r)
    mouse.click(*centre(r))
    st = until(lambda: (cell.state()["flyout"] or {}).get("mode", {}).get("shown")
               and cell.state()["flyout"]["brightness"]["shown"] and cell.state()["flyout"])
    check("a real click on the part opens the flyout", st, cell.state())
    st = st or {}
    check("the charge in big", st.get("percent") == "50%", st.get("percent"))
    check("the time left", st.get("status") == "2 h 58 min remaining", st.get("status"))
    check("M-73: live wattage shown while discharging", st.get("watts") == "Using 10.0 W", st.get("watts"))
    m = st.get("mode", {})
    check("power mode: the newer bus name", m.get("daemon") == "org.freedesktop.UPower.PowerProfiles", m)
    check("power mode: three stops in order", m.get("slider") == ["power-saver", "balanced", "performance"], m)
    check("power mode: balanced in the middle", m.get("value") == 1 and m.get("title") == "Power mode: Balanced", m)
    check("power mode: the ends named", m.get("ends") == ["Best battery life", "Best performance"], m)
    b = st.get("brightness", {})
    check("brightness: the OSD's panel and level", b.get("device") == "backlight:panel0" and b.get("value") == 40, b)
    check("the Battery settings link", st.get("link"), st)
    fr, br = st.get("rect"), batflyout.screen_rect(bar)
    check("the flyout sits above the bar, inside the screen",
          fr and br and fr[1] + fr[3] <= br[1] + 1 and fr[0] >= 0 and fr[0] + fr[2] <= geo.width * 2, (fr, br))
    check("opening reads, never writes", not [l for l in lines(PLOG) if l.startswith("set")]
          and all(l == "--get-brightness --json" for l in lines(OLOG)), (lines(PLOG), lines(OLOG)))
    pump(0.5)
    try:
        Gdk.pixbuf_get_from_window(cell.flyout.get_window(), 0, 0, *cell.flyout.get_window().get_geometry()[2:4]) \
            .savev(os.path.join(os.environ.get("W") or W, "battery-flyout.png"), "png", [], [])
    except Exception as e:
        print("(no picture: %s)" % e)

    # power mode: the slider goes to the right end -> the daemon switches once, after the slider rests
    f = cell.flyout
    f.mode_scale.set_value(2)
    pump(0.05)
    f.mode_scale.set_value(2)
    until(lambda: "set performance" in lines(PLOG))
    pump(0.3)
    check("slider moved: the daemon switched to performance, once",
          [l for l in lines(PLOG) if l.startswith("set")] == ["set performance"], lines(PLOG))
    m = cell.state()["flyout"]["mode"]
    check("title follows", m["title"] == "Power mode: Best performance" and m["active"] == "performance", m)
    # someone else switches (the Settings page, a key): the open flyout follows the daemon's signal
    other = Gio.DBusConnection.new_for_address_sync(ADDR, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                                                     | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    other.call_sync(batflyout.DAEMONS[0][0], batflyout.DAEMONS[0][1], batflyout.PROPS, "Set",
                    GLib.Variant("(ssv)", (batflyout.DAEMONS[0][0], "ActiveProfile", GLib.Variant("s", "power-saver"))),
                    None, Gio.DBusCallFlags.NONE, 3000, None)
    m = until(lambda: cell.state()["flyout"]["mode"]["value"] == 0 and cell.state()["flyout"]["mode"])
    check("a switch made elsewhere moves the slider", m and m["title"] == "Power mode: Best battery life",
          cell.state()["flyout"]["mode"])

    # brightness: three quick moves -> the OSD gets the newest level through its slider command
    before = len(lines(OLOG))
    for v in (60, 65, 70):
        f.light_scale.set_value(v)
        pump(0.02)
    until(lambda: any(l.startswith("brightness 70 ") for l in lines(OLOG)))
    pump(0.3)
    sent = [l for l in lines(OLOG)[before:] if l.startswith("brightness")]
    check("brightness: the newest level went to the OSD", sent and sent[-1] == "brightness 70 --device backlight:panel0 --no-show", sent)
    check("brightness: quick moves bunched (fewer calls than moves)", 0 < len(sent) < 3, sent)
    check("brightness: every call names the panel and shows no panel OSD",
          all(l.endswith("--device backlight:panel0 --no-show") for l in sent), sent)
    check("brightness: the number follows", f.light_number.get_text() == "70", f.light_number.get_text())

    # the floor (Real-Hardware Polish pass): the slider stops at 5 %, never asks the OSD for 0
    adj = f.light_scale.get_adjustment()
    check("brightness: the slider runs 5 .. 100", (adj.get_lower(), adj.get_upper()) == (5, 100),
          (adj.get_lower(), adj.get_upper()))
    before = len(lines(OLOG))
    f.light_scale.set_value(0)
    until(lambda: any(l.startswith("brightness 5 ") for l in lines(OLOG)[before:]))
    pump(0.3)
    sent = [l for l in lines(OLOG)[before:] if l.startswith("brightness")]
    check("brightness: pulled to the left end = 5 %, not 0", sent == ["brightness 5 --device backlight:panel0 --no-show"]
          and int(f.light_scale.get_value()) == 5 and f.light_number.get_text() == "5", (sent, f.light_scale.get_value()))
    before = len(lines(OLOG))
    f.light.set(0)
    until(lambda: len(lines(OLOG)) > before)
    pump(0.3)
    check("brightness: a 0 handed to the slider's sender goes out as 5",
          [l for l in lines(OLOG)[before:] if l.startswith("brightness")] == ["brightness 5 --device backlight:panel0 --no-show"],
          lines(OLOG)[before:])
    f.light_scale.set_value(70)
    until(lambda: any(l.startswith("brightness 70 ") for l in lines(OLOG)[before:]))
    pump(0.3)

    # the gate: with the real daemon / the real OSD a Claude session or a test harness only reads
    f.profiles.real = f.light.real = True
    n_set = len([l for l in lines(PLOG) if l.startswith("set")])
    n_osd = len(lines(OLOG))
    ok = f.profiles.set("performance")
    f.light.set(20)
    pump(0.4)
    check("gate: no switch of the real daemon from a test harness",
          not ok and f.profiles.last_set == "refused:performance"
          and len([l for l in lines(PLOG) if l.startswith("set")]) == n_set, (f.profiles.last_set, lines(PLOG)))
    check("gate: no brightness change through the real OSD from a test harness",
          f.light.sent[-1] == ("refused", 20) and len(lines(OLOG)) == n_osd, (f.light.sent, lines(OLOG)[n_osd:]))
    f.profiles.real = f.light.real = False

    # the link: a real click opens Settings' battery page and closes the flyout
    link = cell.state()["flyout"]["link"]
    mouse.click(*centre(link))
    until(lambda: lines(SLOG))
    check("Battery settings: the Settings page batterysaver", lines(SLOG) == ["--page batterysaver"], lines(SLOG))
    check("the flyout closed", until(lambda: cell.state()["flyout"] is None), cell.state()["flyout"])

    # a second click toggles: open, then closed again
    cell.clicked(type("Ev", (), {"button": 1})())
    until(lambda: cell.state()["flyout"])
    cell.clicked(type("Ev", (), {"button": 1})())
    pump(0.2)
    check("a click on the part while open closes it", cell.state()["flyout"] is None, cell.state()["flyout"])

    # ---- the older bus name, two modes only; the settings program gone; charging on a lying controller
    stop(d1)
    d2 = daemon("hadess", ["power-saver", "balanced"], "balanced")
    cfg["settings"] = os.path.join(W, "no-such-settings") + " --page batterysaver"
    shutil.rmtree(os.path.join(PS, "BAT0"))
    shutil.copytree(os.path.join(HERE, "fixtures", "power_supply-unreliable-ec", "BAT0"), os.path.join(PS, "BAT0"))
    cell.clicked(type("Ev", (), {"button": 1})())
    st = until(lambda: (cell.state()["flyout"] or {}).get("mode", {}).get("daemon") == "net.hadess.PowerProfiles"
               and cell.state()["flyout"])
    check("power mode: the older bus name", st, cell.state()["flyout"])
    st = st or cell.state()["flyout"] or {}
    m = st.get("mode", {})
    check("power mode: only the two modes it offers", m.get("slider") == ["power-saver", "balanced"]
          and m.get("ends") == ["Best battery life", "Balanced"] and m.get("value") == 1, m)
    check("lying controller: charging, no time until full", st.get("status") == "Charging" and st.get("percent") == "50%",
          (st.get("percent"), st.get("status")))
    check("M-73: live wattage shown while charging", st.get("watts") == "Charging 1.8 W", st.get("watts"))
    check("settings program missing: no link", st.get("link") is None, st.get("link"))
    n = len(lines(PLOG))
    f.mode_scale.set_value(0)
    until(lambda: "set power-saver" in lines(PLOG)[n:])
    check("older bus name: the switch works too", [l for l in lines(PLOG)[n:] if l.startswith("set")] == ["set power-saver"],
          lines(PLOG)[n:])
    cell.flyout.close()

    # ---- the daemon says no: a note, the slider back on the mode in force
    stop(d2)
    d2 = daemon("hadess", ["power-saver", "balanced", "performance"], "balanced", refused=["performance"])
    cell.clicked(type("Ev", (), {"button": 1})())
    until(lambda: (cell.state()["flyout"] or {}).get("mode", {}).get("slider") == ["power-saver", "balanced", "performance"])
    f.mode_scale.set_value(2)
    st = until(lambda: cell.state()["flyout"]["note"] and cell.state()["flyout"])
    check("refused by the daemon: a note says so", st and "not changed" in (st["note"] or ""), cell.state()["flyout"])
    m = until(lambda: cell.state()["flyout"]["mode"]["value"] == 1 and cell.state()["flyout"]["mode"])
    check("refused by the daemon: the slider back on Balanced", m and m["title"] == "Power mode: Balanced",
          cell.state()["flyout"]["mode"])
    cell.flyout.close()
    cell.clicked(type("Ev", (), {"button": 1})())
    pump(0.3)
    check("the note is gone on the next opening", cell.state()["flyout"]["note"] is None, cell.state()["flyout"]["note"])
    cell.flyout.close()

    # ---- the daemon goes away and comes back while the flyout is open: the slider follows
    cell.clicked(type("Ev", (), {"button": 1})())
    until(lambda: (cell.state()["flyout"] or {}).get("mode", {}).get("shown"))
    stop(d2)
    gone = until(lambda: not cell.state()["flyout"]["mode"]["shown"])
    check("daemon stopped while open: the slider goes", gone, cell.state()["flyout"]["mode"])
    d2 = daemon("hadess", ["power-saver", "balanced", "performance"], "performance")
    back = until(lambda: cell.state()["flyout"]["mode"]["value"] == 2 and cell.state()["flyout"]["mode"])
    check("daemon started while open: the slider comes back", back and back["shown"] and len(back["slider"]) == 3,
          cell.state()["flyout"]["mode"])
    cell.flyout.close()

    # ---- one mode only: nothing to choose, no slider
    stop(d2)
    d3 = daemon("upower", ["balanced"], "balanced")
    cell.clicked(type("Ev", (), {"button": 1})())
    st = until(lambda: (cell.state()["flyout"] or {}).get("mode", {}).get("offered") == ["balanced"] and cell.state()["flyout"])
    check("a daemon with one mode: no slider", st and not st["mode"]["shown"], cell.state()["flyout"])
    cell.flyout.close()

    # ---- no daemon, no panel (a desktop's stand-in, with the OSD still naming a panel): both sliders hidden
    stop(d3)
    shutil.rmtree(os.path.join(BL, "panel0"))
    put(PS, "BAT0", status="Discharging")
    n = len(lines(OLOG))
    cell.clicked(type("Ev", (), {"button": 1})())
    st = until(lambda: cell.state()["flyout"])
    pump(0.6)
    st = cell.state()["flyout"] or {}
    check("no daemon: no power mode slider", st.get("mode", {}).get("shown") is False and st["mode"]["daemon"] is None, st.get("mode"))
    check("no backlight panel: no brightness slider (even though the OSD names one)",
          st.get("brightness", {}).get("shown") is False, st.get("brightness"))
    check("no backlight panel: the OSD is not even asked", lines(OLOG)[n:] == [], lines(OLOG)[n:])
    cell.flyout.close()
    # a panel in /sys but the OSD has none to offer (its answer on a desktop: no devices): hidden too
    put(BL, "panel0", brightness=40, max_brightness=100, type="raw")
    osd_answer(None, None)
    n = len(lines(OLOG))
    cell.clicked(type("Ev", (), {"button": 1})())
    until(lambda: len(lines(OLOG)) > n)
    pump(0.3)
    st = cell.state()["flyout"] or {}
    check("the OSD names no panel: no brightness slider", st.get("brightness", {}).get("shown") is False, st.get("brightness"))
    cell.flyout.close()
    # no OSD program at all
    os.environ["NFUA_TASKBAR_OSD"] = os.path.join(W, "no-such-osd")
    osd_answer("backlight:panel0", 40)
    cell.clicked(type("Ev", (), {"button": 1})())
    pump(0.6)
    st = cell.state()["flyout"] or {}
    check("no OSD: no brightness slider", st.get("brightness", {}).get("shown") is False, st.get("brightness"))
    check("the charge still shows; on battery the lying controller's time left stays (H-37)",
          st.get("percent") == "50%" and st.get("status") == "9 h 32 min remaining", st)
    cell.flyout.close()
    for fn in ("power_now", "current_now", "voltage_now"):
        p = os.path.join(PS, "BAT0", fn)
        if os.path.exists(p):
            os.remove(p)
    cell.clicked(type("Ev", (), {"button": 1})())
    pump(0.4)
    st = cell.state()["flyout"] or {}
    check("M-73: wattage line hidden when unavailable", st.get("watts") is None, st.get("watts"))
    cell.flyout.close()

    # ---- destroyed with the part: no timers, no bus subscriptions left
    fl = cell.flyout
    bar.destroy()
    pump(0.2)
    check("the flyout goes with the part", cell.flyout is None and fl.profiles._subs == [] and not fl.light._timer,
          (cell.flyout, fl.profiles._subs))
finally:
    for p in reversed(procs):
        stop(p)
    shutil.rmtree(W, ignore_errors=True)

print("\n%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
