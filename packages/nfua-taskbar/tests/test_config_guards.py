#!/usr/bin/env python3
"""Settings and pure logic of Wave B1 item G7, with no display (run with DISPLAY unset; own HOME):

  start command   the Start button's default commands name no display of their own (the taskbar passes
                  its DISPLAY on); an old config.json with "env DISPLAY=:0.0 ..." is read as the bare command
  battery part    "battery" is a known part for `--set items` / the Notification Area Icons window; on a
                  machine with no battery the bar leaves it out even when "items" names it. Proved on THIS
                  machine's real /sys/class/power_supply (read only) and on stand-in folders
  move / resize   Esc after a live resize puts rows / width back, a plain click on the resize handle saves
                  and rebuilds nothing, a 0-monitor moment gives the whole screen (stand-in bar / display)

Last line: "N checks, M failed"."""
import json
import os
import sys
import tempfile

for k in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS"):
    os.environ.pop(k, None)
HOME = tempfile.mkdtemp(prefix="tb-config-guards-")
os.environ["HOME"] = HOME
os.environ["XDG_CONFIG_HOME"] = os.path.join(HOME, ".config")
os.environ["NFUA_TASKBAR_CONFIG_DIR"] = os.path.join(HOME, "tbcfg")
os.environ.pop("NFUA_TASKBAR_POWER_SUPPLY", None)
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:400]), flush=True)
    return ok


import config  # noqa: E402

# ---------------------------------------------------------------- the Start button's commands
st = config.DEFAULTS["start"]
check("default start.command names no display (runs on the taskbar's own)",
      "DISPLAY" not in st["command"] and st["command"].startswith("/usr/bin/python3 "), st["command"])
check("default start.drag_command names no display either, still the menu's --open-for-drag",
      "DISPLAY" not in st["drag_command"] and st["drag_command"].endswith(" --open-for-drag"), st["drag_command"])
old = {"start": {"command": "env DISPLAY=:0.0 /usr/bin/python3 /x/nfua-startmenu.py",
                 "drag_command": "env DISPLAY=:0 /usr/bin/python3 /x/nfua-startmenu.py --open-for-drag",
                 "tooltip": "Start"}}
check("an old config.json with the fixed display is read as the bare commands (written so on the next save)",
      config.migrate(old) is True and old["start"]["command"] == "/usr/bin/python3 /x/nfua-startmenu.py"
      and old["start"]["drag_command"] == "/usr/bin/python3 /x/nfua-startmenu.py --open-for-drag", old)
own = {"start": {"command": "env DISPLAY=:1 my-menu", "drag_command": "my-menu --drag"}}
check("a user's own command for another display is left as it is",
      config.migrate(own) is False and own["start"]["command"] == "env DISPLAY=:1 my-menu", own)
os.makedirs(os.environ["NFUA_TASKBAR_CONFIG_DIR"], exist_ok=True)
with open(config.CONFIG_FILE, "w") as f:
    json.dump({"start": {"command": "env DISPLAY=:0.0 true"}}, f)
c = config.Config(gtk_scale=2)
check("... and through Config.load(): the bar runs the bare command", c["start"]["command"] == "true" and c.error is None,
      (c["start"]["command"], c.error))
os.remove(config.CONFIG_FILE)

# ---------------------------------------------------------------- the battery part
import battery  # noqa: E402
import items  # noqa: E402
import settings  # noqa: E402

real = battery.batteries("/sys/class/power_supply")
d = config.DEFAULTS
check("this machine (read only, the real /sys/class/power_supply): no battery", real == [] and not battery.present(), real)
try:
    named = settings.check("items", json.dumps(d["items"] + ["battery"]), d)
    err = None
except Exception as e:                       # before: Bad("items: unknown part battery ...")
    named, err = None, "%s: %s" % (type(e).__name__, e)
check('`--set items` with "battery" is accepted (it is a known part)', err is None and named == d["items"] + ["battery"], err or named)
check("... and the default list is still valid", settings.check("items", json.dumps(d["items"]), d) == d["items"])
plain = items.placed(d["items"], d)
check("this machine: the default bar is the same parts as before (no battery part)", "battery" not in plain, plain)
check('this machine: "battery" named in items changes nothing (the same parts, same order)',
      items.placed(d["items"] + ["battery"], d) == plain
      and items.placed(["start", "tasks", "tray", "battery", "network", "volume"], d) == items.placed(
          ["start", "tasks", "tray", "network", "volume"], d), items.placed(d["items"] + ["battery"], d))
merged = items.merged_items(plain + ["battery"], d["items"], d)
check("what the Notification Area Icons window would send back here (with battery) keeps the stored list's parts",
      items.placed(merged, d) == plain, merged)
with tempfile.TemporaryDirectory(prefix="tb-power-") as root:
    os.environ["NFUA_TASKBAR_POWER_SUPPLY"] = root
    check("stand-in desktop (an empty power_supply folder): battery left out", items.placed(d["items"] + ["battery"], d) == plain)
    bat = os.path.join(root, "BAT0")
    os.makedirs(bat)
    for k, v in (("type", "Battery"), ("status", "Discharging"), ("capacity", "60")):
        with open(os.path.join(bat, k), "w") as f:
            f.write(v + "\n")
    lap = items.placed(d["items"], d)
    check("stand-in laptop: the bar puts the battery in by itself, left of the network icon",
          "battery" in lap and lap.index("battery") == lap.index("network") - 1, lap)
    try:
        back = settings.check("items", json.dumps(lap), d)
    except Exception as e:                   # before: Bad("items: unknown part battery ...")
        back = "%s: %s" % (type(e).__name__, e)
    check("stand-in laptop: the list the bar shows (with battery) is accepted back by --set items", back == lap, back)
    check("stand-in laptop: battery named at another place stays there",
          items.placed(["start", "tasks", "battery", "tray", "network"], d)[:3] == ["start", "search", "taskview"]
          and "battery" in items.placed(["start", "tasks", "battery", "tray", "network"], d))
    off = dict(d, system_icons=dict(d["system_icons"], battery=False))
    check("stand-in laptop, battery system icon off: left out", "battery" not in items.placed(d["items"] + ["battery"], off))
    os.environ.pop("NFUA_TASKBAR_POWER_SUPPLY")

# ---------------------------------------------------------------- moving / resizing (stand-in bar)
import move  # noqa: E402
import widgets  # noqa: E402


class Cfg(dict):
    pass


class StandInBar:
    def __init__(self, edge="bottom", rows=1, width=80):
        self.cfg = Cfg(locked=False, edge=edge, rows=rows, vertical_width=width, height=40)
        self.calls = []

    def bar_edge(self):
        return self.cfg["edge"]

    def relocate(self, **kw):
        self.calls.append(("relocate", kw))
        for k in ("edge", "rows", "vertical_width"):
            if kw.get(k) is not None:
                self.cfg[k] = kw[k]

    def _set(self, key, value):
        self.calls.append(("set", key, value))
        self.cfg[key] = value

    def get_window(self):
        return None                     # (Mover._grab: no window, no grab)


class Ev:
    def __init__(self, x, y, button=1):
        self.x_root, self.y_root, self.button = x, y, button


def mover(bar):
    m = move.Mover.__new__(move.Mover)          # (no GTK signals: the logic only)
    m.bar, m.kind, m.start, m.from_edge, m.value, m.active, m.moves = bar, None, None, None, None, False, 0
    m._ungrab = lambda: None
    m._monitor = lambda: (0, 0, 1920, 1080)
    return m


bar = StandInBar()
m = mover(bar)
m.press(Ev(900, 1078), "resize")
m._finish(keep=True)                            # pressed on the handle, released without a motion
check("a plain click on the resize handle: nothing saved (before: rows = None was sent to --set)",
      not [c for c in bar.calls if c[0] == "set"] and bar.cfg["rows"] == 1, bar.calls)
check("... and nothing rebuilt", not [c for c in bar.calls if c[0] == "relocate" and not c[1].get("done")], bar.calls)

bar = StandInBar()
m = mover(bar)
m.press(Ev(900, 1078), "resize")
m._motion(None, Ev(900, 1080 - 2 * 40))          # two rows high, live
check("a live resize to 2 rows rebuilds the bar at 2 rows (not saved yet)",
      bar.cfg["rows"] == 2 and not [c for c in bar.calls if c[0] == "set"], bar.calls)
m._key(None, type("K", (), {"keyval": move.Gdk.KEY_Escape})())
check("Esc after the resize: rows back to 1 (before: the edge only, the bar stayed 2 rows high)",
      bar.cfg["rows"] == 1 and bar.calls[-1][0] == "relocate" and bar.calls[-1][1].get("restore")
      and bar.calls[-1][1].get("rows") == 1, bar.calls[-1:])
check("... and nothing saved", not [c for c in bar.calls if c[0] == "set"], bar.calls)

bar = StandInBar(edge="left", width=80)
m = mover(bar)
m.press(Ev(78, 500), "resize")
m._motion(None, Ev(300, 500))
check("a left bar resized live to 300 px wide", bar.cfg["vertical_width"] == 300, bar.cfg)
m._key(None, type("K", (), {"keyval": move.Gdk.KEY_Escape})())
check("Esc: vertical_width back to 80, still on the left", bar.cfg["vertical_width"] == 80 and bar.cfg["edge"] == "left", bar.cfg)

bar = StandInBar()
m = mover(bar)
m.press(Ev(900, 1078), "resize")
m._motion(None, Ev(900, 1080 - 2 * 40))
m._release(None, Ev(900, 1080 - 2 * 40))
check("a resize released at 2 rows is saved once (rows 2)", [c for c in bar.calls if c[0] == "set"] == [("set", "rows", 2)], bar.calls)

bar = StandInBar()
m = mover(bar)
m.press(Ev(900, 1075), "move")
m._motion(None, Ev(900, 20))                     # to the top ...
m._motion(None, Ev(900, 1075))                   # ... and back
m._release(None, Ev(900, 1075))
check("a move that came back to its edge: nothing saved, the bar rebuilt where it was (work area set again)",
      not [c for c in bar.calls if c[0] == "set"] and bar.calls[-1][0] == "relocate" and bar.calls[-1][1].get("restore")
      and bar.cfg["edge"] == "bottom", bar.calls)
bar = StandInBar()
m = mover(bar)
m.press(Ev(900, 1075), "move")
m._release(None, Ev(900, 1075))
check("a plain click on an empty spot of an unlocked bar: nothing at all", bar.calls == [], bar.calls)


# ---- no monitor for a moment (a hot-plug): stand-in displays
class Screen:
    def get_width(self):
        return 3840

    def get_height(self):
        return 2160


class NoMonitors:
    def get_primary_monitor(self):
        return None

    def get_n_monitors(self):
        return 0

    def get_monitor(self, _i):
        return None

    def get_default_screen(self):
        return Screen()

    def get_monitor_at_window(self, _w):
        return None


try:
    g, err = widgets.monitor_geometry(NoMonitors()), None
except Exception as e:
    g, err = None, "%s: %s" % (type(e).__name__, e)
check("no monitor (mid hot-plug): monitor_geometry gives the whole screen, no exception", err is None and g == (0, 0, 3840, 2160), err or g)
m = move.Mover.__new__(move.Mover)
m.bar = type("B", (), {"get_display": lambda self: NoMonitors()})()
try:
    g, err = m._monitor(), None
except Exception as e:                          # before: AttributeError 'NoneType' ... 'get_geometry'
    g, err = None, "%s: %s" % (type(e).__name__, e)
check("no monitor: moving the bar asks for the monitor without an exception (the whole screen)",
      err is None and g == (0, 0, 3840, 2160), err or g)
w = type("W", (), {"get_display": lambda self: NoMonitors(), "get_window": lambda self: object()})()
try:
    g, err = widgets.monitor_rect(w), None
except Exception as e:
    g, err = None, "%s: %s" % (type(e).__name__, e)
check("no monitor: a pop-up's monitor_rect gives the whole screen", err is None and g == (0, 0, 3840, 2160), err or g)

import shutil  # noqa: E402
shutil.rmtree(HOME, ignore_errors=True)
print("\n%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
