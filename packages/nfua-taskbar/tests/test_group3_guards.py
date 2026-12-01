#!/usr/bin/env python3
"""Headless regression checks (run with DISPLAY unset; own throwaway HOME):

  AUD-13  broken config.json is never overwritten by internal/automatic save() calls (Tray,
          TaskStrip, Config); damaged calendars.json is set aside as calendars.json.broken
  M-79    tray.new_icons defaults to "bar" (new icons land on the bar), honoring explicit "overflow"
  M-86    windowless pin hover uses hover_hide_ms grace (not 1 ms); passing quickly over an
          adjacent running group does not switch the popup, pausing >= 180 ms switches cleanly
  M-87    xembed.Host.repark_all() moves docked holders to _park_spot() on bar resize / move

Last line: "N checks, M failed"."""
import json
import os
import shutil
import sys
import tempfile
import time

for k in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS"):
    os.environ.pop(k, None)
HOME = tempfile.mkdtemp(prefix="tb-group3-")
os.environ["HOME"] = HOME
os.environ["XDG_CONFIG_HOME"] = os.path.join(HOME, ".config")
os.environ["NFUA_TASKBAR_CONFIG_DIR"] = os.path.join(HOME, "tbcfg")
os.environ["XDG_CACHE_HOME"] = os.path.join(HOME, ".cache")
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:400]), flush=True)
    return ok


import gi  # noqa: E402
gi.require_version("GLib", "2.0")
from gi.repository import GLib  # noqa: E402

import cal  # noqa: E402
import config  # noqa: E402
import drives  # noqa: E402
import taskbar  # noqa: E402
import tasks  # noqa: E402
import tray  # noqa: E402
import xembed  # noqa: E402


def pump(seconds):
    ctx = GLib.MainContext.default()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        while ctx.pending():
            ctx.iteration(False)
        time.sleep(0.01)


# ---------------------------------------------------------------- AUD-13: broken config.json / calendars.json
os.makedirs(config.CONFIG_DIR, exist_ok=True)
broken_text = '{\n  "height": 46,\n  // user broken comment\n  "tasks": {\n'
with open(config.CONFIG_FILE, "w", encoding="utf-8") as f:
    f.write(broken_text)

c = config.Config(gtk_scale=2)
check("AUD-13: corrupt config.json sets c.error", bool(c.error), c.error)
check("AUD-13: Config.save() refuses when c.error is set", c.save() is False)
r1 = c.set_user("tray", "shown", ["alpha"])
r2 = c.set_many_user("tasks", {"pinned": ["nfua-explorer"]})
r3 = c.set_top("items", ["start", "tasks"])
check("AUD-13: broken config.json untouched and in-memory state does not diverge after set_user/set_many_user/set_top",
      r1 is False and r2 is False and r3 is False
      and open(config.CONFIG_FILE, encoding="utf-8").read() == broken_text
      and c["tray"]["shown"] == config.DEFAULTS["tray"]["shown"]
      and c["tasks"]["pinned"] == config.DEFAULTS["tasks"]["pinned"]
      and c["items"] == config.DEFAULTS["items"]
      and c.user == {})

class FakeIcon:
    def get_parent(self):
        return None

    def show_all(self):
        pass


def make_tray(cfg_obj, tray_cfg):
    tr = tray.Tray.__new__(tray.Tray)
    tr.bar = type("B", (), {"cfg": cfg_obj})()
    tr.cfg = dict(tray_cfg)
    tr.items = {}
    tr.renamed = []
    tr._dragging = None
    tr.icons = type("Box", (), {"get_children": lambda self: [], "remove": lambda *a: None, "pack_start": lambda *a: None})()
    tr.grid = type("Grid", (), {"get_children": lambda self: [], "remove": lambda *a: None, "attach": lambda *a: None})()
    tr.gap = object()
    tr.chevron = type("C", (), {"set_visible": lambda *a: None, "set_tooltip_text": lambda *a: None, "set_class": lambda *a: None})()
    tr.empty = type("E", (), {"set_visible": lambda *a: None, "set_no_show_all": lambda *a: None})()
    tr.flyout = type("F", (), {"get_visible": lambda self: False, "refit": lambda self: None})()
    return tr


# Stand-in Tray rebuild / _seed_from_xfce / _save / item_ready must not overwrite broken config.json
tr = make_tray(c, c["tray"])
tr._seed_from_xfce()
tr._save()
it = type("It", (), {"service": "s:1", "id": "clip-app", "ready": True, "icon": FakeIcon(),
                     "text": lambda self, _k: "Active"})()
tr.items["s:1"] = it
tr.item_ready(it)
check("AUD-13: Tray._seed_from_xfce / _save / item_ready leave broken config.json intact",
      open(config.CONFIG_FILE, encoding="utf-8").read() == broken_text)

# Tray.apply and Bar.set_items must refuse cleanly up front when cfg.error is set
tray_cfg_before = dict(tr.cfg)
tr.apply({"shown": ["beta"], "order": ["beta"], "new_icons": "overflow"})
check("AUD-13: Tray.apply refuses cleanly without diverging state when cfg.error is set",
      tr.cfg == tray_cfg_before and c.user == {}
      and open(config.CONFIG_FILE, encoding="utf-8").read() == broken_text,
      (tr.cfg, c.user))

rebuilt = []
bar_guard = taskbar.Bar.__new__(taskbar.Bar)
bar_guard.cfg = c
bar_guard._rebuild = lambda now=True: rebuilt.append(now)
bar_guard.set_items(["start", "clock"])
check("AUD-13: Bar.set_items refuses cleanly without diverging state or rebuilding when cfg.error is set",
      not rebuilt and c["items"] == config.DEFAULTS["items"]
      and open(config.CONFIG_FILE, encoding="utf-8").read() == broken_text,
      (rebuilt, c["items"]))

# Stand-in TaskStrip save_pins / _migrate_ids / jump_pin must not overwrite broken config.json
st_obj = tasks.TaskStrip.__new__(tasks.TaskStrip)
st_obj.bar = type("B", (), {"cfg": c})()
st_obj.cfg = dict(c["tasks"])
st_obj.order = []
st_obj.missing_pins = ["nfua-explorer"]
st_obj.index = type("Idx", (), {"lookup": lambda *a, **kw: None})()
st_obj._migrate_ids()
st_obj.save_pins()
st_obj.jump_pin(type("G", (), {"pin_id": lambda self: "nfua-explorer", "key": "app:nfua-explorer"})(), "file:///x", True)
check("AUD-13: TaskStrip._migrate_ids / save_pins / jump_pin leave broken config.json intact",
      open(config.CONFIG_FILE, encoding="utf-8").read() == broken_text)

# Once fixed and reloaded, saving works again
with open(config.CONFIG_FILE, "w", encoding="utf-8") as f:
    json.dump({"height": 44}, f)
c.load()
check("AUD-13: fixed config.json reloads with error=None and save() works again",
      c.error is None and c["height"] == 44 and c.save() is True)

# Damaged calendars.json -> calendars.json.broken
broken_cal = "{ bad calendars json"
with open(cal.FEEDS_FILE, "w", encoding="utf-8") as f:
    f.write(broken_cal)
store = cal.Store()
store.refresh = lambda **kw: None
store.load()
broken_bak = cal.FEEDS_FILE + ".broken"
check("AUD-13: damaged calendars.json set aside as calendars.json.broken",
      os.path.isfile(broken_bak) and open(broken_bak, encoding="utf-8").read() == broken_cal
      and not os.path.exists(cal.FEEDS_FILE),
      (os.path.exists(broken_bak), os.path.exists(cal.FEEDS_FILE)))
store.set_urls(["https://example.com/cal.ics"])
check("AUD-13: set_urls writes valid calendars.json while preserving calendars.json.broken",
      open(broken_bak, encoding="utf-8").read() == broken_cal
      and json.load(open(cal.FEEDS_FILE, encoding="utf-8")) == {"feeds": ["https://example.com/cal.ics"]})

# Externally corrupted calendars.json AFTER load() -> set_urls must quarantine to .broken first
ext_broken = "{ externally broken after load"
with open(cal.FEEDS_FILE, "w", encoding="utf-8") as f:
    f.write(ext_broken)
store.set_urls(["https://example.com/cal2.ics"])
check("AUD-13: set_urls sets aside externally corrupted calendars.json as .broken instead of overwriting",
      open(broken_bak, encoding="utf-8").read() == ext_broken
      and json.load(open(cal.FEEDS_FILE, encoding="utf-8")) == {"feeds": ["https://example.com/cal2.ics"]})

# ---------------------------------------------------------------- M-79: tray.new_icons default = "bar"
if os.path.exists(config.CONFIG_FILE):
    os.remove(config.CONFIG_FILE)
c_fresh = config.Config(gtk_scale=2)
check('M-79: DEFAULTS["tray"]["new_icons"] is "bar"',
      config.DEFAULTS["tray"]["new_icons"] == "bar" and c_fresh["tray"]["new_icons"] == "bar",
      c_fresh["tray"]["new_icons"])

tr2 = make_tray(c_fresh, dict(c_fresh["tray"], shown=[], order=[]))
new_it = type("It", (), {"service": "s:new", "id": "nfua-clipboard", "ready": True, "icon": FakeIcon(),
                         "text": lambda self, _k: "Active"})()
tr2.items["s:new"] = new_it
tr2.item_ready(new_it)
check("M-79: new tray icon lands on the bar (shown) by default",
      "nfua-clipboard" in tr2.cfg["shown"] and "nfua-clipboard" in tr2.cfg["order"], tr2.cfg)

with open(config.CONFIG_FILE, "w", encoding="utf-8") as f:
    json.dump({"tray": {"new_icons": "overflow", "shown": [], "order": []}}, f)
c_ov = config.Config(gtk_scale=2)
check('M-79: explicit "new_icons": "overflow" is honored', c_ov["tray"]["new_icons"] == "overflow", c_ov["tray"])
tr3 = make_tray(c_ov, c_ov["tray"])
tr3.items = {new_it.service: new_it}
tr3.item_ready(new_it)
check('M-79: with explicit "overflow", new icon goes to order only (not shown)',
      "nfua-clipboard" in tr3.cfg["order"] and "nfua-clipboard" not in tr3.cfg["shown"], tr3.cfg)

# ---------------------------------------------------------------- M-86: hover-intent & windowless pin grace
class FakeWindowList:
    def __init__(self, strip):
        self.strip = strip
        self.visible = False
        self.group = None
        self.button = None
        self.sticky = False
        self._hide_timer = 0
        self.shows = []

    def get_visible(self):
        return self.visible

    def stay(self):
        if self._hide_timer:
            GLib.source_remove(self._hide_timer)
            self._hide_timer = 0
        self.strip._cancel_switch()

    def leave_soon(self, ms=None):
        self.stay()
        if not self.visible:
            return
        if ms is None:
            ms = self.strip.cfg["hover_hide_ms"]
        self._hide_timer = GLib.timeout_add(max(1, ms), self._timeout)

    def _timeout(self):
        self._hide_timer = 0
        self.visible = False
        self.group = self.button = None
        return False

    def show_for(self, group, button, sticky=False, spring=False):
        self.stay()
        self.group, self.button, self.sticky = group, button, sticky
        self.visible = True
        self.shows.append(group.key)


class FakeBtn:
    def __init__(self, group, mapped=True):
        self.group = group
        self._mapped = mapped

    def get_mapped(self):
        return self._mapped


strip = tasks.TaskStrip.__new__(tasks.TaskStrip)
strip.cfg = {"hover_list": True, "hover_delay_ms": 40, "hover_hide_ms": 220}
strip._drag = None
strip._hover_timer = 0
strip._switch_timer = 0
strip.list = FakeWindowList(strip)
tasks.Flyout.current = None

grp_a = type("G", (), {"key": "app:a", "windows": [object()]})()
grp_pin = type("G", (), {"key": "app:pin", "windows": []})()
grp_b = type("G", (), {"key": "app:b", "windows": [object()]})()
btn_a, btn_pin, btn_b = FakeBtn(grp_a), FakeBtn(grp_pin), FakeBtn(grp_b)
strip.order = [grp_a, grp_pin, grp_b]

# Open list for A
strip.list.show_for(grp_a, btn_a)
# 1. Diagonal move over windowless pin P toward the popup -> must NOT close in 1 ms
strip.button_hover(btn_a, False)
strip.button_hover(btn_pin, True)
pump(0.06)
strip.button_hover(btn_pin, False)
check("M-86: moving diagonally over a windowless pin does not close popup prematurely",
      strip.list.get_visible() and strip.list.group is grp_a)
# Pointer enters popup -> cancels hide timer, stays open past hover_hide_ms
strip.list.stay()
pump(0.28)
check("M-86: entering the popup after crossing windowless pin keeps it open",
      strip.list.get_visible() and strip.list.group is grp_a)

# Pausing on windowless pin closes after hover_hide_ms
strip.button_hover(btn_pin, True)
pump(0.08)
still_before = strip.list.get_visible()
pump(0.22)
check("M-86: pausing on windowless pin closes popup after hover_hide_ms",
      still_before and not strip.list.get_visible(), (still_before, strip.list.get_visible()))

# 2. Diagonal move quickly (< 180 ms) over adjacent running group B into popup -> does NOT switch
strip.list.shows.clear()
strip.list.show_for(grp_a, btn_a)
strip.button_hover(btn_a, False)
strip.button_hover(btn_b, True)
pump(0.06)
strip.button_hover(btn_b, False)
strip.list.stay()
pump(0.22)
check("M-86: fast diagonal pass over adjacent running group B stays on A",
      strip.list.get_visible() and strip.list.group is grp_a and strip.list.shows == ["app:a"],
      (strip.list.group and strip.list.group.key, strip.list.shows))

# 3. Pausing on adjacent running group B >= 180 ms switches cleanly to B
strip.button_hover(btn_b, True)
pump(0.08)
before_switch = strip.list.group
pump(0.16)
check("M-86: pausing on adjacent running group B switches cleanly after ~180 ms",
      before_switch is grp_a and strip.list.get_visible() and strip.list.group is grp_b,
      (before_switch and before_switch.key, strip.list.group and strip.list.group.key))

# 4. _regroup() dropping group B during the 180 ms wait does not switch to stale group
strip.list.shows.clear()
strip.list.show_for(grp_a, btn_a)
strip.button_hover(btn_a, False)
strip.button_hover(btn_b, True)
pump(0.06)
strip.order.remove(grp_b)
pump(0.18)
check("M-86: _regroup dropping target group during 180 ms wait prevents stale switch",
      strip.list.group is not grp_b and strip.list.shows == ["app:a"],
      (strip.list.group and strip.list.group.key, strip.list.shows))
strip.order.append(grp_b)
strip._cancel_hover()

# ---------------------------------------------------------------- M-87: xembed.repark_all + Bar configure/screen hooks
moves, lowers, flushes = [], [], []
orig_move, orig_lower, orig_flush = xembed._x.XMoveWindow, xembed._x.XLowerWindow, xembed._x.XFlush
xembed._x.XMoveWindow = lambda d, w, x, y: moves.append((w, x, y))
xembed._x.XLowerWindow = lambda d, w: lowers.append(w)
xembed._x.XFlush = lambda d: flushes.append(1)
try:
    host = xembed.Host()
    host.d = object()
    spot = [100, 200]
    host._park_spot = lambda: tuple(spot)
    host.docks[11] = xembed.Docked(11, 1001, "ic1", "Icon 1")
    host.docks[22] = xembed.Docked(22, 1002, "ic2", "Icon 2")

    bar_obj = taskbar.Bar.__new__(taskbar.Bar)
    bar_obj._repark_soon = 0
    bar_obj.parts = {"tray": type("T", (), {"xembed": host})()}
    # Simulate resize / move -> configure-event
    spot[:] = [300, 400]
    ret = bar_obj._configured(bar_obj, None)
    check("M-87: Bar._configured schedules debounced repark and returns False", ret is False and bool(bar_obj._repark_soon))
    pump(0.05)
    check("M-87: repark_all moves all docked holders to new _park_spot, lowers, and flushes",
          moves == [(1001, 300, 400), (1002, 300, 400)] and lowers == [1001, 1002] and len(flushes) == 1,
          (moves, lowers, flushes))
    moves.clear()
    lowers.clear()
    flushes.clear()
    spot[:] = [500, 600]
    bar_obj.repark_xembed_soon()
    bar_obj.repark_xembed_soon()
    pump(0.05)
    check("M-87: repeated repark_xembed_soon calls coalesce to one repark_all",
          moves == [(1001, 500, 600), (1002, 500, 600)] and len(flushes) == 1, (moves, flushes))
finally:
    xembed._x.XMoveWindow, xembed._x.XLowerWindow, xembed._x.XFlush = orig_move, orig_lower, orig_flush

# ---------------------------------------------------------------- M-87: Bar.shutdown disconnects screen handlers
class FakeScreen:
    def __init__(self):
        self.connected = {101, 102}
        self.disconnected = []

    def handler_is_connected(self, hid):
        return hid in self.connected

    def disconnect(self, hid):
        self.connected.discard(hid)
        self.disconnected.append(hid)


fake_screen = FakeScreen()
bar_sd = taskbar.Bar.__new__(taskbar.Bar)
bar_sd.drop_geometry = lambda: None
bar_sd._repark_soon = 0
bar_sd.strip = None
bar_sd.outer = None
bar_sd.x = type("X", (), {"ungrab_all": lambda self: None})()
bar_sd.lockwatch = type("LW", (), {"close": lambda self: None})()
bar_sd.edge = None
bar_sd.compat = None
bar_sd.logo = type("L", (), {"stop": lambda self: None})()
bar_sd._stop_glow = lambda: None
bar_sd.logo_rules = None
bar_sd._screen = fake_screen
bar_sd._screen_handlers = [101, 102]
bar_sd.shutdown()
check("M-87: Bar.shutdown disconnects screen monitors-changed / size-changed handlers",
      fake_screen.disconnected == [101, 102] and not fake_screen.connected and bar_sd._screen_handlers == [],
      (fake_screen.disconnected, bar_sd._screen_handlers))

# ---------------------------------------------------------------- M-81: AutoPlay button labels
dr = drives.Drives.__new__(drives.Drives)
dr.cfg = {"autoplay": "ask"}
dr.letters = {"/dev/sdz1": "E"}
dr.message = lambda summary, body, actions=(), kind=None, data=None, app="": setattr(
    dr, "_captured", (summary, body, actions, kind, data, app))
dr.autoplay({"name": "Flash"}, {"dev": "/dev/sdz1", "label": "KINGSTON", "mounts": ["/media/test/KINGSTON"]}, "/media/test/KINGSTON")
check("M-81: AutoPlay notification uses compact 3-button action labels",
      dr._captured[2] == ("open", "Open folder", "always", "Always open", "none", "Do nothing")
      and dr._captured[0] == "KINGSTON (E:)",
      dr._captured)

# ---------------------------------------------------------------- M-43: Layout.switch_shortcut & ctrl-shift-layout /proc fallback
import items as _items
proc_dir = tempfile.mkdtemp(prefix="nfua-tb-proc-")
try:
    p_other = os.path.join(proc_dir, "101")
    os.makedirs(p_other)
    with open(os.path.join(p_other, "comm"), "w") as f:
        f.write("ctrl-shift-layout\n")
    with open(os.path.join(p_other, "environ"), "wb") as f:
        f.write(b"DISPLAY=:999\0")

    lay = _items.Layout.__new__(_items.Layout)
    lay.bar = type("B", (), {"x": type("X", (), {"root": 0, "get_text": lambda *_a: "evdev\npc105\nus,ua\n\n"})()})()

    old_proc = os.environ.get("NFUA_TASKBAR_PROC")
    old_disp = os.environ.get("DISPLAY")
    old_opts = os.environ.pop("NFUA_TASKBAR_XKB_OPTIONS", None)
    os.environ["NFUA_TASKBAR_PROC"] = proc_dir
    os.environ["DISPLAY"] = ":100"
    try:
        check("M-43: ctrl-shift-layout on another DISPLAY is ignored", lay.switch_shortcut() is None, lay.switch_shortcut())
        p_same = os.path.join(proc_dir, "102")
        os.makedirs(p_same)
        with open(os.path.join(p_same, "comm"), "w") as f:
            f.write("ctrl-shift-layout\n")
        with open(os.path.join(p_same, "environ"), "wb") as f:
            f.write(b"DISPLAY=:100.0\0")
        check("M-43: ctrl-shift-layout on same DISPLAY reports Ctrl+Shift",
              lay.switch_shortcut() == "Ctrl+Shift", lay.switch_shortcut())
        lay.bar.x.get_text = lambda *_a: "evdev\npc105\nus,ua\n\ngrp:alt_shift_toggle"
        check("M-43: XKB grp:* option overrides ctrl-shift-layout fallback",
              lay.switch_shortcut() == "Alt+Shift", lay.switch_shortcut())
    finally:
        if old_proc is None:
            os.environ.pop("NFUA_TASKBAR_PROC", None)
        else:
            os.environ["NFUA_TASKBAR_PROC"] = old_proc
        if old_disp is None:
            os.environ.pop("DISPLAY", None)
        else:
            os.environ["DISPLAY"] = old_disp
        if old_opts is not None:
            os.environ["NFUA_TASKBAR_XKB_OPTIONS"] = old_opts
finally:
    shutil.rmtree(proc_dir, ignore_errors=True)

shutil.rmtree(HOME, ignore_errors=True)
print("\n%d checks, %d failed" % (count, fails), flush=True)
sys.exit(1 if fails else 0)
