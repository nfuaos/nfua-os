#!/usr/bin/env python3
"""Wave B1 item G7 on the hidden screen (tests/hidden.sh; never :0): a real taskbar with stand-ins, then
parts of it in this process on the same private screen.

  real taskbar   calendar flyout keeps its foot on the bar when a day with events is swapped for an empty
                 one; the network list of 40 networks scrolls inside a flyout that fits the screen (a short
                 list: no scroll bar, as before); a menu opened from a flyout (a quick tile's Go to Settings,
                 the drives list in the ^ overflow) gives the flyout its grab back when it closes; no
                 `nfua-explorer --letters` while no removable drive exists (stand-in udisks on a private
                 bus, stand-in Explorer); Esc after a live resize of the unlocked bar, a plain click on the
                 resize handle; RandR output off / on (the 0-monitor hot-plug) leaves a placed bar
  in process     Bar.geometry() with a pager / ^ visible but not mapped; the Action Center proxy let go
                 when its button is destroyed (also before the proxy is made); the animated glow timer and
                 the logo rules stopped on reload / shutdown; the mixer and the volume pop-up with no monitor

Last line: "N checks, M failed"."""
import json
import os
import signal
import subprocess
import sys
import time
import types

if not os.environ.get("NFUA_HIDDEN_DISPLAY") or os.environ.get("DISPLAY") != os.environ["NFUA_HIDDEN_DISPLAY"] \
        or os.environ["DISPLAY"] in (":0", ":0.0"):
    print("run through tests/hidden.sh (private screen)")
    sys.exit(2)
HERE = os.path.dirname(os.path.realpath(__file__))
PROG = os.path.dirname(HERE)
TASKBAR = os.path.join(PROG, "taskbar.py")
W = os.environ["W"]
UADDR = os.environ.get("NFUA_TASKBAR_UDISKS_BUS", "")
if not UADDR.startswith("unix:path=" + W):
    print("NFUA_TASKBAR_UDISKS_BUS must be this test's private bus (hidden.sh sets it)")
    sys.exit(2)
sys.path.insert(0, PROG)
from nfua_common.testing import keys as kb, mouse  # noqa: E402

count = fails = 0
procs = []


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:600]), flush=True)
    return ok


def sh(*argv, **kw):
    return subprocess.run(argv, capture_output=True, text=True, timeout=30, **kw)


def state():
    for _ in range(5):
        try:
            return json.loads(sh(sys.executable, TASKBAR, "--status").stdout)
        except ValueError:
            time.sleep(0.3)
    return {}


def wait(cond, timeout=6.0, step=0.1):
    end = time.time() + timeout
    v = None
    while time.time() < end:
        try:
            v = cond()
        except Exception:
            v = None
        if v:
            return v
        time.sleep(step)
    return v


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def probe():
    """(keyboard, pointer) grab status another program gets: 0 = free, 1 = held by someone."""
    out = sh(sys.executable, os.path.join(HERE, "grabprobe.py")).stdout.split()
    return (int(out[1]), int(out[3])) if len(out) == 4 else None


def centre(r):
    return r[0] + r[2] // 2, r[1] + r[3] // 2


def click(r, button=1):
    x, y = centre(r) if len(r) == 4 else r
    mouse.click(x, y, button=button)
    time.sleep(0.3)


def tap(name):
    kb.down(name)
    time.sleep(0.06)
    kb.up(name)
    time.sleep(0.3)


def flyout():
    return state().get("flyout") or {}


def log_errors():
    text = read(os.environ.get("NFUA_TASKBAR_LOG", os.path.join(W, "taskbar.log")))
    return [ln for ln in text.splitlines() if "Traceback" in ln or "unhandled error" in ln or "failed:" in ln]


CFG_DIR = os.environ["NFUA_TASKBAR_CONFIG_DIR"]
CFG_FILE = os.path.join(CFG_DIR, "config.json")


def write_cfg(cfg):
    with open(CFG_FILE + ".tmp", "w") as f:
        json.dump(cfg, f)
    os.replace(CFG_FILE + ".tmp", CFG_FILE)


def stored():
    try:
        return json.loads(read(CFG_FILE))
    except ValueError:
        return {}


def nm_files(devices, wifi):
    for name, text in (("general", "connected:full:enabled:enabled\n"), ("devices", devices), ("wifi", wifi),
                       ("connections", "Wired connection 1:802-3-ethernet\n")):
        with open(os.path.join(W, "nm-" + name) + ".tmp", "w") as f:
            f.write(text)
        os.replace(os.path.join(W, "nm-" + name) + ".tmp", os.path.join(W, "nm-" + name))
    with open(os.path.join(W, "nm-events"), "a") as f:
        f.write("something changed\n")


WIRED = ("eth0:ethernet:connected:Wired connection 1:/org/freedesktop/NetworkManager/Devices/2\n"
         "lo:loopback:connected (externally):lo:/org/freedesktop/NetworkManager/Devices/1\n")
WLAN = "wlan0:wifi:disconnected::/org/freedesktop/NetworkManager/Devices/4\n"
MANY = "".join(":Network %02d:%d:WPA2:wlan0:/org/freedesktop/NetworkManager/AccessPoint/%d\n" % (i, 90 - i, i + 10)
               for i in range(40))


try:
    # ================================================================ stand-ins
    sock = UADDR[len("unix:path="):]
    bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--address=" + UADDR],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(bus)
    wait(lambda: os.path.exists(sock), 5)
    st_file, ulog = os.path.join(W, "udisks-state.json"), os.path.join(W, "udisks.log")
    for f in (ulog, os.path.join(W, "explorer-calls"), os.path.join(W, "nfua-network.log"), os.path.join(W, "nm-calls")):
        if os.path.exists(f):
            os.remove(f)

    def put(drives):
        with open(st_file + ".tmp", "w") as f:
            json.dump({"busy": False, "drives": drives}, f)
        os.replace(st_file + ".tmp", st_file)
    system_disk = {"id": "nvme0", "usb": False, "vendor": "", "model": "Internal",
                   "volumes": [{"dev": "/dev/fake0p2", "label": "ROOT", "system": True, "mount": "/"}]}
    put([system_disk])
    ud = subprocess.Popen([sys.executable, os.path.join(HERE, "fakeudisks.py"), UADDR, st_file, ulog],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(ud)
    check("stand-in udisks on the private bus (only this PC's kind of disk: the system disk, nothing removable)",
          wait(lambda: "ready" in read(ulog), 5), read(ulog))
    explorer = os.path.join(W, "fake-explorer")
    with open(explorer, "w") as f:
        f.write('#!/bin/sh\necho "$*" >> %s/explorer-calls\nif [ "$1" = --letters ]; then '
                'echo \'{"drives": [{"letter": "E", "dev": "/dev/sdz1"}]}\'; fi\n' % W)
    os.chmod(explorer, 0o755)
    nm_files(WIRED, "")
    from datetime import date, timedelta
    today = date.today()
    empty_day = today + timedelta(days=1) if (today + timedelta(days=1)).month == today.month else today - timedelta(days=1)
    with open(os.path.join(W, "busy.ics"), "w") as f:
        f.write("BEGIN:VCALENDAR\r\nX-WR-CALNAME:Test\r\n" + "".join(
            "BEGIN:VEVENT\r\nUID:%d\r\nDTSTART:%sT%02d0000\r\nDTEND:%sT%02d3000\r\nSUMMARY:Meeting %d\r\n"
            "LOCATION:Room %d\r\nEND:VEVENT\r\n" % (i, today.strftime("%Y%m%d"), 8 + i, today.strftime("%Y%m%d"), 8 + i, i, i)
            for i in range(6)) + "END:VCALENDAR\r\n")
    os.makedirs(CFG_DIR, exist_ok=True)
    with open(os.path.join(CFG_DIR, "calendars.json"), "w") as f:
        json.dump({"feeds": ["file://" + os.path.join(W, "busy.ics")]}, f)
    cfg = {"items": ["start", "tasks", "tray", "network", "volume", "clock", "actioncenter", "peek"],
           "start": {"command": "true", "drag_command": ""}, "actioncenter": {"command": "true"},
           "network": {"app": "nfua-network"}, "drives": {"explorer": explorer, "automount": False, "autoplay": "none"},
           "tray": {"shown": [], "new_icons": "overflow"}}
    write_cfg(cfg)

    tb = subprocess.Popen([sys.executable, TASKBAR], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(tb)
    check("taskbar up on the hidden screen", wait(lambda: state().get("rect"), 15))
    bar = state()["rect"]
    bar_top = bar[1]

    # ================================================================ drive letters only with a drive
    def dr():
        return (state().get("tray") or {}).get("drives") or {}
    wait(lambda: dr().get("letter_asks_skipped"), 6)
    for label in ("ROOT2", "ROOT3", "ROOT"):            # udisks sends PropertiesChanged now and then
        put([dict(system_disk, volumes=[dict(system_disk["volumes"][0], label=label)])])
        ud.send_signal(signal.SIGUSR1)
        time.sleep(0.6)
    d0 = dr()
    check("only the system disk (no removable drive): no Explorer started for drive letters on any udisks change",
          "--letters" not in read(os.path.join(W, "explorer-calls")) and d0.get("letter_asks") == 0
          and d0.get("letter_asks_skipped", 0) >= 3, (read(os.path.join(W, "explorer-calls")), d0))
    stick = {"id": "usb1", "vendor": "Stick", "model": "Test", "volumes": [{"dev": "/dev/sdz1", "label": "STICK",
                                                                            "mount": os.path.join(W, "mnt")}]}
    os.makedirs(os.path.join(W, "mnt"), exist_ok=True)
    put([system_disk, stick])
    ud.send_signal(signal.SIGUSR1)
    check("a USB stick plugged in: the letters are asked for (E:)",
          wait(lambda: "--letters" in read(os.path.join(W, "explorer-calls")) and dr().get("letters", {}).get("/dev/sdz1") == "E", 6),
          (read(os.path.join(W, "explorer-calls")), dr()))

    # ================================================================ a menu over the ^ overflow
    tr = wait(lambda: state()["tray"].get("chevron") and state()["tray"], 6) or {}
    check("the drive's icon is new, so it waits in the ^ overflow", bool(tr.get("chevron")), tr)
    if tr.get("chevron"):
        click(tr["chevron"])
        ok = wait(lambda: state()["tray"]["flyout"] and state()["tray"]["icons"].get("safely-remove"), 4)
        check("^ opens the overflow with the drive's icon, holding the keyboard and pointer", bool(ok) and probe() == (1, 1), probe())
        if ok:
            click(ok)
            check("a click on the drive's icon lists the drive (its menu has the grab now)",
                  wait(lambda: dr().get("menu"), 4) == ["Eject STICK (E:)"], dr())
            tap("Escape")
            check("Esc closes the menu; the overflow stays open",
                  wait(lambda: not dr().get("menu"), 3) is True and state()["tray"]["flyout"], (dr().get("menu"), state()["tray"]["flyout"]))
            check("... and holds the keyboard and pointer again (before: nobody had them, Esc / a click elsewhere did nothing)",
                  wait(lambda: probe() == (1, 1), 3), probe())
            tap("Escape")
            check("Esc now closes the overflow", wait(lambda: not state()["tray"]["flyout"], 3) and probe() == (0, 0), probe())
    put([system_disk])
    ud.send_signal(signal.SIGUSR1)
    wait(lambda: not dr().get("icon"), 5)

    # ================================================================ the network flyout
    def nw():
        return state().get("network") or {}

    def fly():
        return nw().get("flyout") or {}
    click(state()["parts"]["network"])
    f = wait(lambda: fly().get("rect") and fly(), 4) or {}
    short = f
    check("wired only (this PC): the flyout opens on the bar, the short list has no scroll bar and no height cap",
          f and f["rect"][1] + f["rect"][3] == bar_top and f.get("list") and not f["list"]["bar"] and f["list"]["max"] == -1,
          f.get("rect") and (f["rect"], f.get("list")))
    tap("Escape")
    wait(lambda: not fly().get("rect"), 3)
    nm_files(WIRED + WLAN, MANY)
    wait(lambda: nw().get("wifi_device"), 6)
    time.sleep(0.5)
    click(state()["parts"]["network"])
    f = wait(lambda: len(fly().get("rows") or []) >= 41 and fly(), 6) or {}
    screen_h = state()["geometry"]["monitor"][3] if state().get("geometry") else 2160
    check("40 networks: the flyout fits on the screen above the bar (before: far taller than the screen)",
          f and f["rect"][1] >= 0 and f["rect"][1] + f["rect"][3] == bar_top and f["rect"][3] <= bar_top,
          f.get("rect"))
    check("... its list scrolls (scroll bar shown, more rows than fit)",
          f and f.get("list") and f["list"]["bar"] and f["list"]["upper"] > f["list"]["page"], f.get("list"))
    tiles = f.get("tiles") or {}
    check("... the quick tiles and the link stay on the flyout under the list",
          tiles.get("wifi") and tiles["wifi"]["rect"] and tiles["wifi"]["rect"][1] + tiles["wifi"]["rect"][3] <= bar_top
          and bool(f.get("list")) and f["list"]["rect"][1] + f["list"]["rect"][3] <= tiles["wifi"]["rect"][1], (f.get("list"), tiles))
    if f and f.get("list"):
        mouse.scroll(-10, *centre(f["list"]["rect"]))          # down
        time.sleep(0.6)
        moved = wait(lambda: fly()["list"]["scroll"] > 0 and fly()["list"]["scroll"], 3)
        check("the wheel scrolls the list", bool(moved), fly().get("list"))
        time.sleep(5.8)                                   # the signal update (every 5 s) fills the list again
        later = fly().get("list") or {}
        check("... the list keeps its scroll position across the 5 s refill", moved and abs(later.get("scroll", 0) - moved) < 2,
              (moved, later))
    # a quick tile's right-click menu over the flyout
    t = (fly().get("tiles") or {}).get("wifi")
    if check("the Wi-Fi quick tile is there", bool(t and t.get("rect")), fly().get("tiles")):
        click(t["rect"], 3)
        time.sleep(0.6)
        check("right click on the tile: its Go to Settings menu holds the grab", probe() == (1, 1) and fly().get("rect"), probe())
        tap("Escape")
        time.sleep(0.4)
        check("Esc closes the menu: the flyout stays and holds the keyboard and pointer again",
              fly().get("rect") and wait(lambda: probe() == (1, 1), 3), (fly().get("rect"), probe()))
        tap("Escape")
        check("... so Esc closes the flyout", wait(lambda: not fly().get("rect"), 3) and probe() == (0, 0), probe())
    nm_files(WIRED, "")
    wait(lambda: not nw().get("wifi_device"), 6)
    click(state()["parts"]["network"])
    f = wait(lambda: fly().get("rect") and fly(), 4) or {}
    check("wired only again: the same flyout size as at first (nothing of the scroll list left)",
          f and short and f["rect"] == short["rect"] and bool(f.get("list")) and not f["list"]["bar"], (f.get("rect"), short.get("rect")))
    tap("Escape")
    wait(lambda: not fly().get("rect"), 3)

    # ================================================================ the calendar
    ck = wait(lambda: state()["clock"]["status"].startswith("Updated") and state()["clock"], 8)
    check("the calendar address is read (6 events today)", bool(ck), state().get("clock"))
    click(state()["parts"]["clock"])
    c = wait(lambda: state()["clock"]["flyout"] and state(), 4)
    f1 = (c or {}).get("flyout") or {}
    cal = (c or {}).get("clock", {}).get("calendar") or {}
    check("the calendar opens on the bar with today's 6 events",
          f1.get("rect") and f1["rect"][1] + f1["rect"][3] == bar_top and len(cal.get("events") or []) == 6,
          (f1.get("rect"), cal.get("events")))
    day = (cal.get("rects") or {}).get("days", {}).get(empty_day.isoformat())
    if check("the day without events is on the grid", bool(day), empty_day.isoformat()):
        click(day)
        c2 = wait(lambda: state()["clock"]["calendar"]["selected"] == empty_day.isoformat() and state(), 3) or {}
        time.sleep(0.4)
        f2 = state().get("flyout") or {}
        check("a day with no events: the calendar is shorter and still stands on the bar (before: it shrank "
              "towards its top and hung above the bar)", f2.get("rect") and f1.get("rect") and f2["rect"][3] < f1["rect"][3]
              and f2["rect"][1] + f2["rect"][3] == bar_top, (f1.get("rect"), f2.get("rect")))
        now = (state().get("clock") or {}).get("calendar") or {}           # (the grid moved down with the shorter flyout)
        click(now["rects"]["days"][today.isoformat()])
        time.sleep(0.6)
        f3 = state().get("flyout") or {}
        check("back to today: as tall as at first, on the bar", f3.get("rect") == f1.get("rect"), (f1.get("rect"), f3.get("rect")))
    tap("Escape")
    wait(lambda: not state()["clock"]["flyout"], 3)

    # ================================================================ moving / resizing while unlocked
    sh(sys.executable, TASKBAR, "--set", "locked", "false")
    wait(lambda: state().get("settings", {}).get("locked") is False or stored().get("locked") is False, 4)
    time.sleep(1.0)
    bar = state()["rect"]
    errs0 = len(log_errors())
    hx, hy = bar[0] + bar[2] // 3, bar[1] + 3          # on the resize handle (the bar's inner edge)
    mouse.move(hx, hy)
    time.sleep(0.2)
    mouse.click(hx, hy)
    time.sleep(0.8)
    check("a plain click on the resize handle: no rows saved, nothing logged as failed, bar as it was",
          "rows" not in stored() and len(log_errors()) == errs0 and state()["rect"] == bar, (stored().get("rows"), log_errors()[errs0:]))
    mouse.move(hx, hy)
    time.sleep(0.2)
    mouse.down()
    time.sleep(0.2)
    mouse.glide(hx, bar[1] + bar[3] - 2 * bar[3], steps=10)
    grown = wait(lambda: state()["rect"][3] == 2 * bar[3] and state()["rect"], 3)
    check("dragging the handle up a row: the bar is 2 rows high live", bool(grown), state()["rect"])
    tap("Escape")
    mouse.up()
    time.sleep(0.8)
    check("Esc: the bar is 1 row high again (before: it stayed 2 rows high until a reload)",
          wait(lambda: state()["rect"] == bar, 3), (state()["rect"], bar))
    check("... and nothing was saved", "rows" not in stored(), stored().get("rows"))
    sh(sys.executable, TASKBAR, "--set", "locked", "true")
    time.sleep(1.0)

    # ================================================================ RandR: the output off and on again
    errs0 = len(log_errors())
    r = sh("xrandr", "--output", "screen", "--off")
    time.sleep(1.5)
    alive1 = tb.poll() is None and state().get("running")
    sh("xrandr", "--output", "screen", "--auto")
    time.sleep(1.5)
    check("RandR output off (0 monitors for a moment) and back on: the taskbar keeps running, no error logged",
          alive1 and tb.poll() is None and len(log_errors()) == errs0, (r.stderr[-200:], log_errors()[errs0:]))
    check("... and stands on the screen's bottom edge again", wait(lambda: state()["rect"] == bar, 4), (state().get("rect"), bar))
    sh(sys.executable, TASKBAR, "--quit")
    wait(lambda: tb.poll() is not None, 8)
finally:
    for p in reversed(procs):
        if p.poll() is None:
            p.send_signal(signal.SIGTERM)
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()

# ==================================================================== in this process (same hidden screen)
import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        while Gtk.events_pending():
            Gtk.main_iteration()
        time.sleep(0.01)


import taskbar  # noqa: E402

# ---- Bar.geometry(): a pager / ^ that is visible but not on screen
win = Gtk.Window()
win.set_default_size(400, 40)
win.show_all()
pump()
pager = Gtk.Box()
pager.set_visible(True)                  # visible, never put in a window: not mapped, no place on screen
chevron = Gtk.Box()
chevron.set_visible(True)
fake = types.SimpleNamespace(
    get_display=lambda: Gdk.Display.get_default(), get_window=lambda: win.get_window(), get_mapped=lambda: True,
    _now_rect=[0, 2080, 3840, 80], _shown_rect=[0, 2080, 3840, 80], bar_edge=lambda: "bottom",
    autohide=types.SimpleNamespace(on=False, shown=True), parts={"tray": types.SimpleNamespace(chevron=chevron, get_mapped=lambda: False)},
    strip=types.SimpleNamespace(pager=pager), cfg={"height": 40, "style": "classic", "locked": True, "size": "normal"})
try:
    g, err = taskbar.Bar.geometry(fake), None
except Exception as e:                   # before: TypeError 'NoneType' object is not subscriptable
    g, err = None, "%s: %s" % (type(e).__name__, e)
check("Bar.geometry() with a pager and ^ visible but not mapped: no exception (the geometry file is written)",
      err is None and g is not None, err)
check("... and neither is listed (they have no place on screen)", g is not None and "pager" not in g["parts"]
      and "chevron" not in g["parts"], g and g["parts"])

# ---- the glow timer and the logo rules on reload / shutdown (stand-in bar, the real methods)
stops = []
ns = types.SimpleNamespace(parts={}, sheets=types.SimpleNamespace(set_generated=lambda css: None),
                           _generated_css=lambda: "", glow_spec=lambda: None)
if hasattr(taskbar.Bar, "_stop_glow"):     # (an older taskbar.py has none: the checks below then fail, they do not stop the run)
    ns._stop_glow = types.MethodType(taskbar.Bar._stop_glow, ns)
ns._apply_glow = types.MethodType(taskbar.Bar._apply_glow, ns)
ns._glow_anim = GLib.timeout_add(600, lambda: True)       # an animated glow running before the reload
anim = ns._glow_anim
for name in ("x", "strip", "outer", "cfg"):
    setattr(ns, name, None)
ns.x = types.SimpleNamespace(ungrab_all=lambda: None)
ns.cfg = types.SimpleNamespace(load=lambda: None, error=None)
for name in ("load_css", "_services", "place"):
    setattr(ns, name, lambda: None)
ns.build = lambda: setattr(ns, "outer", types.SimpleNamespace(show_all=lambda: None, destroy=lambda: None))
try:
    taskbar.Bar.reload(ns)
    err = None
except Exception as e:
    err = "%s: %s" % (type(e).__name__, e)
ctx = GLib.MainContext.default()
check("reload with the glow switched off (logo_effects false): the old glow timer is gone (before: it kept swapping)",
      err is None and ctx.find_source_by_id(anim) is None and not ns._glow_anim, err or (anim, ns._glow_anim))
if ctx.find_source_by_id(anim) is not None:
    GLib.source_remove(anim)
ns._glow_anim = GLib.timeout_add(600, lambda: True)
anim = ns._glow_anim
ns.logo_rules = types.SimpleNamespace(stop=lambda: stops.append("rules"))
ns.logo = types.SimpleNamespace(stop=lambda: stops.append("logo"))
ns.lockwatch = types.SimpleNamespace(close=lambda: None)
ns.drop_geometry = lambda: None
ns.edge = ns.compat = ns.strip = ns.outer = None
try:
    taskbar.Bar.shutdown(ns)
except Exception as e:
    print("shutdown:", e)
check("shutdown: the glow timer is removed and the logo rules are stopped (window signals, file watch, timer)",
      ctx.find_source_by_id(anim) is None and stops == ["logo", "rules"] and ns.logo_rules is None, (stops, anim))
if ctx.find_source_by_id(anim) is not None:
    GLib.source_remove(anim)

# ---- the Action Center button lets go of its D-Bus proxy
import items  # noqa: E402
import config  # noqa: E402
acfg = dict(config.DEFAULTS["actioncenter"], icon_size=20, padding_left=10, padding_right=10, command="true")
bar_stub = types.SimpleNamespace(context_menu=lambda *_a: None)
b = items.ActionCenter(bar_stub, "actioncenter", acfg)
box = Gtk.Window()
box.add(b)
box.show_all()
ok = wait(lambda: pump(0.1) or b.proxy is not None, 4)
check("the Action Center button gets its proxy (the service is not there: count 0)", bool(ok) and b.unseen() == 0)
proxy = b.proxy
from gi.repository import GObject  # noqa: E402
PCH = GObject.signal_lookup("g-properties-changed", Gio.DBusProxy)


def followed(p):
    """True while something still listens to the proxy's property changes (the button's update)."""
    return p is not None and GObject.signal_has_handler_pending(p, PCH, 0, True)


connected = followed(proxy)
box.destroy()
pump(0.2)
check("destroyed (the bar rebuilt): nothing listens to the proxy any more, the proxy dropped (before: kept, waking the old button)",
      connected and not followed(proxy) and b.proxy is None, (connected, followed(proxy), b.proxy))
b2 = items.ActionCenter(bar_stub, "actioncenter", acfg)
b2.destroy()                             # before the proxy came
pump(1.0)
check("destroyed before its proxy was made: no proxy is taken up afterwards", b2.proxy is None and not getattr(b2, "_proxy_sigs", None), b2.proxy)

# ---- the mixer's place and the volume pop-up with no monitor (stand-in display)
import mixer  # noqa: E402
import widgets  # noqa: E402


class NoMonitors:
    def get_primary_monitor(self):
        return None

    def get_n_monitors(self):
        return 0

    def get_monitor(self, _i):
        return None

    def get_default_screen(self):
        return Gdk.Screen.get_default()


real_default = Gdk.Display.get_default
try:
    Gdk.Display.get_default = staticmethod(lambda: NoMonitors())
    stub = types.SimpleNamespace(_bar=lambda: None)
    stub._screens = types.MethodType(mixer.Mixer._screens, stub)
    try:
        r, err = mixer.Mixer.target(stub), None
    except Exception as e:               # before: IndexError (no work area at all)
        r, err = None, "%s: %s" % (type(e).__name__, e)
    scr = Gdk.Screen.get_default()
    check("no monitor: the Volume Mixer's first place is the screen's bottom-right corner (no exception)",
          err is None and r == ("se", scr.get_width(), scr.get_height()), err or r)
finally:
    Gdk.Display.get_default = real_default
vol = types.SimpleNamespace(get_display=lambda: NoMonitors(), cfg={"osd_ms": 300})
osd = items.VolumeOsd(vol)
widgets.BAR["edge"] = "bottom"
try:
    osd.show_state(40, False)
    pump(0.2)
    err = None
except Exception as e:                   # before: AttributeError 'NoneType' ... 'get_geometry'
    err = "%s: %s" % (type(e).__name__, e)
check("no monitor: the volume pop-up still shows, at the screen's top-left corner", err is None and osd.get_position() == (12, 12),
      err or osd.get_position())
osd.destroy()

print("\n%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
