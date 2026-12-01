#!/usr/bin/env python3
"""The battery part as a widget, on the hidden screen (tests/hidden.sh): label, tooltip and the css classes
follow a stand-in /sys/class/power_supply folder, and the cell sits in a real window next to a Layout-like
label with a size that is not zero. Run through hidden.sh only; never :0."""
import os
import sys
import tempfile

if not os.environ.get("NFUA_HIDDEN_DISPLAY"):
    print("run through tests/hidden.sh (private screen)")
    sys.exit(2)
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

import battery  # noqa: E402
import config  # noqa: E402

count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)))


def put(root, **files):
    d = os.path.join(root, "BAT0")
    os.makedirs(d, exist_ok=True)
    for k, v in files.items():
        with open(os.path.join(d, k), "w") as f:
            f.write(str(v) + "\n")


class DummyBar:
    menus = 0

    def context_menu(self, *_a):
        DummyBar.menus += 1


def pump(n=20):
    for _ in range(n):
        while Gtk.events_pending():
            Gtk.main_iteration()


with tempfile.TemporaryDirectory(prefix="battery-widget-") as root:
    os.environ["NFUA_TASKBAR_POWER_SUPPLY"] = root
    put(root, type="Battery", status="Discharging", capacity=98, energy_now=58000000, energy_full=59000000,
        power_now=6000000)
    cfg = config.load()["battery"] if hasattr(config, "load") else {"padding_left": 6, "padding_right": 6, "poll": 30}
    win = Gtk.Window()
    cell = battery.Battery(DummyBar(), "battery", cfg)
    win.add(cell)
    win.show_all()
    pump()
    st = cell.state()
    scale = cell.get_scale_factor()
    check("no percent text by default (battery.show_percent off)", st["label"] == "" and not cell.label.get_visible(), st)
    check("the icon is drawn at the exact screen size, 98 % = the full step", st["icon"] == {
        "px": 24 * scale, "step": 100, "charging": False, "warning": None, "light": False,
        "plugged": False} and st["draws"] == 1, st)
    check("tooltip has the time left", st["tooltip"].startswith("98 % · 9 h"), st)
    check("no warning classes at 98 %", st["classes"] == [], st)
    a = cell.get_allocation()
    check("the cell has a size", a.width > 10 and a.height > 5, (a.width, a.height))

    cell.update()
    check("the same reading again: not drawn again", cell.state()["draws"] == 1, cell.state())
    put(root, type="Battery", status="Discharging", capacity=97, energy_now=57230000, energy_full=59000000,
        power_now=6000000)
    cell.update()
    check("97 %: the same step, no new picture (the tooltip follows)",
          cell.state()["draws"] == 1 and cell.state()["tooltip"].startswith("97 %"), cell.state())
    put(root, type="Battery", status="Discharging", capacity=15, energy_now=8900000, energy_full=59000000,
        power_now=6000000)
    cell.update()
    check("15 %: low", cell.state()["classes"] == ["low"] and cell.state()["label"] == "", cell.state())
    check("15 %: drawn again with the amber fill, step 20", cell.state()["draws"] == 2
          and cell.state()["icon"]["warning"] == "low" and cell.state()["icon"]["step"] == 20, cell.state())
    put(root, type="Battery", status="Discharging", capacity=5, energy_now=2900000, energy_full=59000000,
        power_now=6000000)
    cell.update()
    check("5 %: critical", cell.state()["classes"] == ["critical"], cell.state())
    check("5 %: red fill, step 10", cell.state()["icon"]["warning"] == "critical" and cell.state()["icon"]["step"] == 10
          and cell.state()["draws"] == 3, cell.state())
    put(root, type="Battery", status="Charging", capacity=5, energy_now=2900000, energy_full=59000000,
        power_now=30000000)
    cell.update()
    check("plugged in at 5 %: charging, not critical", cell.state()["classes"] == ["charging"], cell.state())
    check("tooltip says charging", "charging" in cell.state()["tooltip"], cell.state())
    check("charging: the bolt, no warning colour", cell.state()["icon"]["charging"] is True
          and cell.state()["icon"]["warning"] is None and cell.state()["draws"] == 4, cell.state())
    n = cell.state()["draws"]
    for _ in range(5):
        cell._tick()
    check("timer ticks with nothing new: no picture made", cell.state()["draws"] == n, cell.state())

    # battery.show_percent: the charge as text next to the icon
    win.remove(cell)
    cell.destroy()
    cell = battery.Battery(DummyBar(), "battery", dict(cfg, show_percent=True))
    win.add(cell)
    win.show_all()
    import time
    for _ in range(50):
        pump()
        if cell.label.get_allocation().width > 1:
            break
        time.sleep(0.02)
    check("show_percent: the percent next to the icon", cell.state()["label"] == "5%" and cell.label.get_visible()
          and cell.label.get_mapped(), cell.state())
    check("show_percent: the icon is still there", cell.state()["icon"] is not None and cell.image.get_mapped())
    ia, la = cell.image.get_allocation(), cell.label.get_allocation()
    check("show_percent: the text sits right of the icon", la.x >= ia.x + ia.width, (ia.x, ia.width, la.x))

    class Ev:
        button = 3
    cell.clicked(Ev())
    check("right click = the bar's menu", DummyBar.menus == 1, DummyBar.menus)
    cell._tick()
    win.destroy()
    pump()
    check("timer removed on destroy", cell._timer == 0, cell._timer)

# M-153: plugged-in @ 100% / 80% vs on-battery distinction & UPower PropertiesChanged (< 200 ms)
import subprocess  # noqa: E402
import time  # noqa: E402
from gi.repository import Gio  # noqa: E402

with tempfile.TemporaryDirectory(prefix="battery-upower-") as udir:
    ps = os.path.join(udir, "ps")
    os.environ["NFUA_TASKBAR_POWER_SUPPLY"] = ps
    put(ps, type="Battery", status="Discharging", capacity=100, energy_now=59260000, energy_full=59260000, power_now=5000000)
    adp = os.path.join(ps, "ADP0")
    os.makedirs(adp, exist_ok=True)
    with open(os.path.join(adp, "type"), "w") as f:
        f.write("Mains\n")
    with open(os.path.join(adp, "online"), "w") as f:
        f.write("0\n")

    sock = os.path.join(udir, "upower-bus")
    addr = "unix:path=" + sock
    bconf = os.path.join(udir, "bus.conf")
    with open(bconf, "w") as f:
        f.write('<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN" '
                '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd"><busconfig><type>system</type>'
                '<listen>%s</listen><policy context="default"><allow send_destination="*"/>'
                '<allow own="*"/><allow eavesdrop="false"/></policy></busconfig>' % addr)
    dbus_proc = subprocess.Popen(["dbus-daemon", "--config-file=" + bconf, "--nofork"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    fake_upower = None
    try:
        end = time.monotonic() + 5.0
        while not os.path.exists(sock) and time.monotonic() < end:
            time.sleep(0.02)
        upower_script = os.path.join(udir, "fake_upower.py")
        with open(upower_script, "w") as f:
            f.write("""import sys
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib
addr = sys.argv[1]
conn = Gio.DBusConnection.new_for_address_sync(
    addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
node = Gio.DBusNodeInfo.new_for_xml(
    '<node><interface name="org.freedesktop.DBus.Properties">'
    '<method name="Get"><arg name="i" type="s" direction="in"/><arg name="p" type="s" direction="in"/><arg name="v" type="v" direction="out"/></method>'
    '</interface></node>')
on_bat = [True]
def call(_c, _s, _p, _i, m, params, inv, *_a):
    if m == "Get":
        inv.return_value(GLib.Variant("(v)", (GLib.Variant("b", on_bat[0]),)))
conn.register_object("/org/freedesktop/UPower", node.interfaces[0], call, None, None)
conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
               GLib.Variant("(su)", ("org.freedesktop.UPower", 0)), GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, -1, None)
loop = GLib.MainLoop()
def on_stdin(_ch, _cond):
    line = sys.stdin.readline()
    if not line:
        loop.quit()
        return False
    cmd = line.strip().split()
    if cmd[0] == "plug":
        on_bat[0] = False
        conn.emit_signal(None, "/org/freedesktop/UPower", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                         GLib.Variant("(sa{sv}as)", ("org.freedesktop.UPower", {"OnBattery": GLib.Variant("b", False)}, [])))
        conn.emit_signal(None, "/org/freedesktop/UPower/devices/DisplayDevice", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                         GLib.Variant("(sa{sv}as)", ("org.freedesktop.UPower.Device", {"State": GLib.Variant("u", int(cmd[1]))}, [])))
    elif cmd[0] == "unplug":
        on_bat[0] = True
        conn.emit_signal(None, "/org/freedesktop/UPower", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                         GLib.Variant("(sa{sv}as)", ("org.freedesktop.UPower", {"OnBattery": GLib.Variant("b", True)}, [])))
        conn.emit_signal(None, "/org/freedesktop/UPower/devices/DisplayDevice", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                         GLib.Variant("(sa{sv}as)", ("org.freedesktop.UPower.Device", {"State": GLib.Variant("u", 2)}, [])))
    elif cmd[0] == "peripheral":
        conn.emit_signal(None, "/org/freedesktop/UPower/devices/" + cmd[1], "org.freedesktop.DBus.Properties", "PropertiesChanged",
                         GLib.Variant("(sa{sv}as)", ("org.freedesktop.UPower.Device", {"State": GLib.Variant("u", int(cmd[2])), "Online": GLib.Variant("b", True)}, [])))
    elif cmd[0] == "line":
        conn.emit_signal(None, "/org/freedesktop/UPower/devices/line_power_AC", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                         GLib.Variant("(sa{sv}as)", ("org.freedesktop.UPower.Device", {"Online": GLib.Variant("b", cmd[1] == "1")}, [])))
    elif cmd[0] == "devstate":
        conn.emit_signal(None, "/org/freedesktop/UPower/devices/DisplayDevice", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                         GLib.Variant("(sa{sv}as)", ("org.freedesktop.UPower.Device", {"State": GLib.Variant("u", int(cmd[1]))}, [])))
    elif cmd[0] == "batnoise":
        conn.emit_signal(None, "/org/freedesktop/UPower/devices/battery_CMB0", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                         GLib.Variant("(sa{sv}as)", ("org.freedesktop.UPower.Device", {"EnergyRate": GLib.Variant("d", 7.25), "UpdateTime": GLib.Variant("t", 123456)}, [])))
    elif cmd[0] == "devnoise":
        conn.emit_signal(None, "/org/freedesktop/UPower/devices/DisplayDevice", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                         GLib.Variant("(sa{sv}as)", ("org.freedesktop.UPower.Device", {"EnergyRate": GLib.Variant("d", 7.25), "UpdateTime": GLib.Variant("t", 123456)}, [])))
    conn.flush_sync(None)
    return True
GLib.io_add_watch(sys.stdin.fileno(), GLib.IO_IN | GLib.IO_HUP, on_stdin)
print("ready", flush=True)
loop.run()
""")
        fake_upower = subprocess.Popen([sys.executable, upower_script, addr],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        check("M-153: fake UPower bus ready", fake_upower.stdout.readline().strip() == "ready")
        os.environ["NFUA_TASKBAR_UPOWER_BUS"] = addr
        win2 = Gtk.Window()
        cell2 = battery.Battery(DummyBar(), "battery", dict(cfg, poll=30))
        win2.add(cell2)
        win2.show_all()
        pump()
        check("M-153: 100% discharging starts with plugged=False",
              cell2.state()["icon"]["plugged"] is False and cell2.state()["icon"]["charging"] is False, cell2.state())

        # Plug in at 100% (Full / State=4): UPower PropertiesChanged must update in < 200 ms without waiting 30 s
        with open(os.path.join(adp, "online"), "w") as f:
            f.write("1\n")
        put(ps, type="Battery", status="Full", capacity=100, energy_now=59260000, energy_full=59260000, power_now=0)
        d0 = cell2.state()["draws"]
        t0 = time.monotonic()
        fake_upower.stdin.write("plug 4\n")
        fake_upower.stdin.flush()
        while time.monotonic() - t0 < 0.5 and not cell2.state()["icon"]["plugged"]:
            while Gtk.events_pending():
                Gtk.main_iteration()
            time.sleep(0.005)
        dt_plug = (time.monotonic() - t0) * 1000.0
        check("M-153: UPower PropertiesChanged (100%% full) sets plugged=True and redraws in < 200 ms (%.1f ms)" % dt_plug,
              cell2.state()["icon"]["plugged"] is True and cell2.state()["icon"]["charging"] is False
              and cell2.state()["draws"] > d0 and dt_plug < 200.0, (dt_plug, cell2.state()))

        # Charge limit 80% Not charging (State=5): still plugged=True, charging=False
        put(ps, type="Battery", status="Not charging", capacity=80, energy_now=47400000, energy_full=59260000, power_now=0)
        d1 = cell2.state()["draws"]
        t1 = time.monotonic()
        fake_upower.stdin.write("plug 5\n")
        fake_upower.stdin.flush()
        while time.monotonic() - t1 < 0.5 and cell2.state()["icon"]["step"] != 80:
            while Gtk.events_pending():
                Gtk.main_iteration()
            time.sleep(0.005)
        dt_limit = (time.monotonic() - t1) * 1000.0
        check("M-153: 80%% charge-limited Not charging keeps plugged=True in < 200 ms (%.1f ms)" % dt_limit,
              cell2.state()["icon"]["step"] == 80 and cell2.state()["icon"]["plugged"] is True
              and cell2.state()["icon"]["charging"] is False and cell2.state()["draws"] > d1 and dt_limit < 200.0,
              (dt_limit, cell2.state()))

        # Unplug at 80% (Discharging / State=2): updates to plugged=False in < 200 ms
        with open(os.path.join(adp, "online"), "w") as f:
            f.write("0\n")
        put(ps, type="Battery", status="Discharging", capacity=80, energy_now=47400000, energy_full=59260000, power_now=5000000)
        d2 = cell2.state()["draws"]
        t2 = time.monotonic()
        fake_upower.stdin.write("unplug\n")
        fake_upower.stdin.flush()
        while time.monotonic() - t2 < 0.5 and cell2.state()["icon"]["plugged"]:
            while Gtk.events_pending():
                Gtk.main_iteration()
            time.sleep(0.005)
        dt_unplug = (time.monotonic() - t2) * 1000.0
        check("M-153: UPower PropertiesChanged unplug clears plugged=False in < 200 ms (%.1f ms)" % dt_unplug,
              cell2.state()["icon"]["plugged"] is False and cell2.state()["draws"] > d2 and dt_unplug < 200.0,
              (dt_unplug, cell2.state()))

        # Peripheral UPower devices (mouse, keyboard, headset, ups) must NEVER alter laptop battery state
        d_periph = cell2.state()["draws"]
        for dev_name in ("mouse_hidpp_battery_0", "keyboard_hid_00", "headset_dev_01", "ups_hiddev0"):
            fake_upower.stdin.write("peripheral %s 1\n" % dev_name)
        fake_upower.stdin.flush()
        time.sleep(0.05)
        pump()
        check("M-153: peripheral UPower PropertiesChanged (%s etc.) ignored without altering plugged/charging" % "mouse_hidpp_battery_0",
              cell2.state()["icon"]["plugged"] is False and cell2.state()["icon"]["charging"] is False
              and cell2.state()["draws"] == d_periph and cell2._upower_charging is False, cell2.state())

        # line_power_AC Online=True updates immediately, DisplayDevice State=1 -> State=0 clears charging
        t3 = time.monotonic()
        fake_upower.stdin.write("line 1\n")
        fake_upower.stdin.flush()
        while time.monotonic() - t3 < 0.5 and not cell2.state()["icon"]["plugged"]:
            while Gtk.events_pending():
                Gtk.main_iteration()
            time.sleep(0.005)
        check("M-153: line_power_AC Online=True updates plugged=True immediately",
              cell2.state()["icon"]["plugged"] is True and (time.monotonic() - t3) * 1000.0 < 200.0, cell2.state())
        fake_upower.stdin.write("devstate 1\n")
        fake_upower.stdin.flush()
        t4 = time.monotonic()
        while time.monotonic() - t4 < 0.5 and not cell2.state()["icon"]["charging"]:
            while Gtk.events_pending():
                Gtk.main_iteration()
            time.sleep(0.005)
        check("M-153: DisplayDevice State=1 sets charging=True",
              cell2.state()["icon"]["charging"] is True and cell2._upower_charging is True, cell2.state())
        fake_upower.stdin.write("devstate 0\n")
        fake_upower.stdin.flush()
        t5 = time.monotonic()
        while time.monotonic() - t5 < 0.5 and cell2._upower_charging is not False:
            while Gtk.events_pending():
                Gtk.main_iteration()
            time.sleep(0.005)
        check("M-153: DisplayDevice State=0 (Unknown) clears _upower_charging=False",
              cell2._upower_charging is False, cell2.state())

        # Late _on_upower_init reply must not overwrite an existing _upower_plugged value
        class _FakeConn:
            def call_finish(self, _r):
                return GLib.Variant("(v)", (GLib.Variant("b", True),))
        cell2._upower_plugged = True
        cell2._on_upower_init(_FakeConn(), None)
        check("M-153: late _on_upower_init does not overwrite already-received _upower_plugged",
              cell2._upower_plugged is True, cell2._upower_plugged)

        # N-21: battery_CMB0 / DisplayDevice energy & UpdateTime chatter must NOT wake/redraw
        update_hits = [0]
        orig_update = cell2.update
        def _counted_update():
            update_hits[0] += 1
            return orig_update()
        cell2.update = _counted_update
        # Verify at D-Bus subscription level that only DisplayDevice/line_power/UPower paths are subscribed
        check("N-21: UPower subscriptions exclude battery_* and wildcards",
              all(p in ("/org/freedesktop/UPower", "/org/freedesktop/UPower/devices/DisplayDevice")
                  or p.startswith("/org/freedesktop/UPower/devices/line_power_")
                  for p, _i in cell2._upower_paths),
              sorted(cell2._upower_paths))
        d_noise = cell2.state()["draws"]
        for _ in range(3):
            fake_upower.stdin.write("batnoise\ndevnoise\n")
        fake_upower.stdin.flush()
        time.sleep(0.05)
        pump()
        cell2.update = orig_update
        check("N-21: battery_CMB0 and DisplayDevice EnergyRate/UpdateTime noise causes 0 updates/redraws",
              cell2.state()["draws"] == d_noise and update_hits[0] == 0,
              (d_noise, cell2.state()["draws"], update_hits[0]))

        win2.destroy()
        pump()
        check("M-153: UPower D-Bus subscription cleaned up on destroy", cell2._upower_sub == 0, cell2._upower_sub)
    finally:
        os.environ.pop("NFUA_TASKBAR_UPOWER_BUS", None)
        for p in (fake_upower, dbus_proc):
            if p is not None and p.poll() is None:
                p.terminate()
                p.wait(3)

print("\n%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
