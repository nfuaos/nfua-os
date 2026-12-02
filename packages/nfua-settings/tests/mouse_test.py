#!/usr/bin/env python3
"""Mouse settings on a private screen with a sandbox HOME (run by tests/all.sh): the back end
(mouse.py, xcursor.py) against stand-in tools (tests/fakemouse.py: xinput, xfconf-query, xsetroot,
xrdb, nfua-scroll ...) and two small cursor themes in the sandbox ~/.icons, the real guard script with
those stand-ins, the classic Mouse Properties window by real keys and a real pointer, the
Settings page, the command line. Nothing here can reach a real mouse setting: the back end
refuses every tool outside the sandbox. The screenshots show the real values, read only."""
import json
import os
import signal
import subprocess
import sys
import time

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
assert os.environ.get("NFUA_SETTINGS_CALLS", "").startswith(W + "/")
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"          # no system cursor themes in the lists
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
HOME = os.environ["HOME"]
CFG = os.environ.get("XDG_CONFIG_HOME") or HOME + "/.config"
import fixtures  # noqa: E402

fixtures.seed_mouse(W)
import mouse  # noqa: E402
from fakescroll import DEFAULT_RULES as HELPER_RULES  # noqa: E402  (the helper's own default, as it ships)
import store  # noqa: E402
import tidy  # noqa: E402
tidy.set_details(True)      # these checks read the "Saved." / "Stored in" lines (Show technical details on)
import xcursor  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def calls():
    try:
        with open(os.environ["NFUA_SETTINGS_CALLS"]) as f:
            return f.read().splitlines()
    except OSError:
        return []


def S():
    with open(W + "/mouse-state.json") as f:
        return json.load(f)


def prop(dev, name):
    return S()["xinput"][dev]["props"].get(name)


def xf(channel, p):
    rec = S()["xfconf"].get(channel, {}).get(p)
    return None if rec is None else (rec["v"] if len(rec["v"]) > 1 else rec["v"][0])


def text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def wait(cond, seconds=6.0):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


TRACKED = [HOME + "/.xsessionrc", CFG + "/gtk-3.0/settings.ini", CFG + "/gtk-4.0/settings.ini",
           HOME + "/.gtkrc-2.0", CFG + "/qt6ct/qt6ct.conf", HOME + "/.local/bin/mouse-flat-guard"]
BEFORE = {p: text(p) for p in TRACKED}
XF_BEFORE = json.dumps(S()["xfconf"], sort_keys=True)

# ---------------------------------------------------------------- cursor themes
names = xcursor.themes()
check("themes: only folders that really hold cursors, by their own names",
      names == [("Broken", "Broken"), ("TestTwo", "Second Scheme"), ("TestOne", "Test One Cursors")], str(names))
check("theme sizes come from the arrow's file", xcursor.sizes("TestOne") == [24, 32] and xcursor.sizes("TestTwo") == [48, 64])
check("inherited cursors are found", xcursor.find("TestTwo", ("help",)).endswith("/TestOne/cursors/help") and
      xcursor.chain("TestTwo") == ["TestTwo", "TestOne"])
roles = xcursor.roles("TestOne", 32)
check("15 roles in Windows' order", [r for r, _p, _i in roles][:3] == ["Normal Select", "Help Select", "Working In Background"]
      and len(roles) == 15 and roles[-1][0] == "Link Select")
check("a role's picture is read from the theme's file at the asked size",
      roles[0][2]["size"] == 32 and roles[0][2]["width"] == 32 and roles[0][2]["xhot"] == 1 and
      len(roles[0][2]["pixels"]) == 32 * 32 * 4 and roles[1][2]["pixels"][:4] == bytes((0xff, 0xff, 0x00, 0xff)))
check("a role the theme lacks has no picture", [r for r, p, _i in roles if p is None] == ["Handwriting", "Alternate Select"])
check("nearest size is taken", xcursor.load(xcursor.find("TestOne", ("default",)), 60)["size"] == 32 and
      xcursor.load(xcursor.find("TestOne", ("default",)), 10)["size"] == 24)
check("an animated cursor gives its first frame", xcursor.load(xcursor.find("TestOne", ("wait",)), 24)["width"] == 24)
check("garbage is not a picture", xcursor.load(HOME + "/.icons/Broken/cursors/default", 32) is None and
      xcursor.sizes("Broken") == [])
check("bad names find nothing", xcursor.theme_dirs("../x") == [] and xcursor.theme_dirs("") == [] and
      xcursor.find("NoSuchTheme", ("default",)) is None)

# ---------------------------------------------------------------- reading
st = mouse.read()
check("read: no errors", st["errors"] == [], str(st["errors"]))
check("read: the pointer devices, XTEST left out", [(d["id"], d["mouse"]) for d in st["devices"]] ==
      [("6", True), ("7", False), ("9", True)], str(st["devices"]))
check("read: speed 0, flat, notch 6 (the middle of 11)", st["speed"] == 0.0 and st["precision"] is False and st["notch"] == 6)
check("read: buttons, double-click, wheel, location", st["left_handed"] is False and st["double_click_ms"] == 400 and
      st["wheel_lines"] == 3 and st["wheel_ok"] == "" and st["find_cursor"] is False and st["find_cursor_ok"] == "")
check("read: the wheel from nfua-scroll --status (switch, modifier rule, per-app rules, state line)",
      st["wheel_on"] is True and st["wheel_once"] is True and st["wheel_rules"] == HELPER_RULES and
      "Helper running, driver patched" in st["wheel_state"], str({k: v for k, v in st.items() if k.startswith("wheel")}))
check("read: nothing of imwheel is asked any more", not any("imwheel" in c for c in calls()), str(calls()))
check("reading the rules writes nothing (the stored ones stay as they are)", not any("--set rules" in c for c in calls()))
_rx = mouse.WHEEL_DEFAULT_RULES[0].rpartition("=")[0]
_ere = {cls: subprocess.run(["grep", "-qiE", _rx], input=cls + "\n", text=True).returncode == 0
        for cls in ("win10explorer", "nfua-explorer", "Nfua-Explorer", "nfua-explorer-copy", "firefox")}
check("the default File Explorer rule (a POSIX extended expression, as nfua-scroll compiles it) matches the old and "
      "the new class, nothing else", _ere == {"win10explorer": True, "nfua-explorer": True, "Nfua-Explorer": True,
                                              "nfua-explorer-copy": False, "firefox": False}, str(_ere))
check("read: cursor theme and size", st["cursor_theme"] == "TestOne" and st["cursor_size"] == 32 and st["sizes"] == [24, 32])
check("read: the old guard is seen (no settings file support)", st["guard"]["installed"] and not st["guard"]["config"])
check("speed <-> 11 notches", [mouse.speed_to_notch(v) for v in (-1, -0.8, 0, 0.2, 1)] == [1, 2, 6, 7, 11] and
      [mouse.notch_to_speed(n) for n in (1, 6, 11)] == [-1.0, 0.0, 1.0])
check("device names as xfsettingsd writes them", mouse.xf_name("Other Mouse (2.4G)") == "Other_Mouse_24G" and
      mouse.xf_name("Test Gear HS Dongle") == "Test_Gear_HS_Dongle")
check("a read made no backup and changed nothing", mouse.backup_dir() is None and
      {p: text(p) for p in TRACKED} == BEFORE and json.dumps(S()["xfconf"], sort_keys=True) == XF_BEFORE)
check("xfconf is asked with LC_ALL=C (the session prints 0,5)", mouse.xf_get("pointers", "/Test_Gear_HS_Dongle/Properties/libinput_Accel_Speed") == "0.000000")

# ---------------------------------------------------------------- refusals before anything is touched
os.environ["NFUA_SETTINGS_MOUSE_READONLY"] = "1"
try:
    mouse.apply({"left_handed": True})
    check("read-only run refuses", False)
except mouse.MouseError as e:
    check("read-only run refuses", "read-only" in str(e))
del os.environ["NFUA_SETTINGS_MOUSE_READONLY"]
for bad, word in (({"cursor_theme": "NoSuch"}, "not installed"), ({"cursor_theme": "Broken"}, "no usable arrow"),
                  ({"cursor_theme": "IconsOnly"}, "not installed"), ({"wheel_lines": 0}, "1 to 10"), ({"wheel_lines": 11}, "1 to 10"),
                  ({"wheel_rules": ["firefox"]}, "NAME=LINES"), ({"wheel_rules": ["firefox=11"]}, "1 to 10"),
                  ({"double_click_ms": 50}, "200 to 900"), ({"nonsense": 1}, "unknown setting")):
    try:
        mouse.apply(bad)
        check("refused: %s" % bad, False)
    except mouse.MouseError as e:
        check("refused: %s" % bad, word in str(e), str(e))
check("a refused change left files, xfconf and devices alone", {p: text(p) for p in TRACKED} == BEFORE and
      json.dumps(S()["xfconf"], sort_keys=True) == XF_BEFORE and prop("6", "libinput Accel Speed") == "0.000000")
path = os.environ["PATH"]
os.environ["PATH"] = "/usr/bin:/bin"
try:
    mouse.xf_set("xsettings", "/Net/DoubleClickTime", "int", 500)
    check("a tool outside the sandbox is never run by a test", False)
except mouse.MouseError as e:
    check("a tool outside the sandbox is never run by a test", "never used" in str(e) or "not installed" in str(e), str(e))
bad_read = mouse.read()
check("read with the tools gone: errors, no exception", bad_read["errors"] and bad_read["devices"] == [])
os.environ["PATH"] = path

# ---------------------------------------------------------------- applying: buttons
old_guard = subprocess.Popen([HOME + "/.local/bin/mouse-flat-guard"], start_new_session=True)
check("the old guard runs", wait(lambda: mouse.guard_state()["pids"] == [old_guard.pid]), str(mouse.guard_state()))
n = len(calls())
mouse.apply({"left_handed": True})
check("left-handed: set on both mice now", prop("6", "libinput Left Handed Enabled") == "1" and
      prop("9", "libinput Left Handed Enabled") == "1" and "libinput Left Handed Enabled" not in S()["xinput"]["7"]["props"])
check("left-handed: saved for login and hotplug (xfconf pointers), also for the unplugged mouse",
      all(xf("pointers", "/%s/Properties/libinput_Left_Handed_Enabled" % d) == 1
          for d in ("Test_Gear_HS_Dongle", "Other_Mouse_24G", "Unplugged_Mouse")))
check("left-handed: the guard was not touched", text(HOME + "/.local/bin/mouse-flat-guard") == fixtures.OLD_GUARD and
      old_guard.poll() is None)
bdir = mouse.backup_dir()
check("first change made the one backup folder mouse-<date>", bdir is not None and
      os.path.basename(bdir) == "mouse-" + time.strftime("%Y-%m-%d") and bdir.startswith(HOME + "/.local/share/nfua/settings/backup/"))
man = json.load(open(bdir + "/manifest.json"))
check("backup: the xfconf values from before (not set = null)",
      man["xfconf"]["pointers /Unplugged_Mouse/Properties/libinput_Left_Handed_Enabled"] == {"kind": "int", "value": None})
check("read shows it", mouse.read()["left_handed"] is True)

# ---------------------------------------------------------------- applying: speed + precision (and the guard)
notes = mouse.apply({"speed": 0.4, "precision": True})
check("speed: no complaint", notes == [], str(notes))
check("speed: on both mice now, profile adaptive", prop("6", "libinput Accel Speed") == "0.400000" and
      prop("9", "libinput Accel Speed") == "0.400000" and prop("6", "libinput Accel Profile Enabled") == "1, 0, 0")
check("speed: saved in xfconf pointers for every known mouse",
      all(xf("pointers", "/%s/Properties/libinput_Accel_Speed" % d) == 0.4 and
          xf("pointers", "/%s/Properties/libinput_Accel_Profile_Enabled" % d) == [1, 0, 0]
          for d in ("Test_Gear_HS_Dongle", "Other_Mouse_24G", "Unplugged_Mouse")))
check("speed: /Acceleration is never written (house rule)", not [p for p in S()["xfconf"]["pointers"] if "Acceleration" in p])
check("guard: told the values", text(CFG + "/mouse-flat-guard.conf").endswith("profile=1 0 0\nspeed=0.400000\n"))
check("guard: replaced by the one that reads the file, old copy in the backup",
      mouse.GUARD_MARK in text(HOME + "/.local/bin/mouse-flat-guard") and os.access(HOME + "/.local/bin/mouse-flat-guard", os.X_OK)
      and text(bdir + "/files/" + (HOME + "/.local/bin/mouse-flat-guard").strip("/").replace("/", "__")) == fixtures.OLD_GUARD)
check("guard: the old one was stopped, the new one runs", wait(lambda: old_guard.poll() is not None) and
      "old-guard stopped" in calls() and wait(lambda: len(mouse.guard_state()["pids"]) == 1 and
                                             mouse.guard_state()["pids"] != [old_guard.pid]), str(mouse.guard_state()))
new_pid = mouse.guard_state()["pids"][0]
pidfile = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "mouse-flat-guard.pid")
check("guard: wrote its pid file", wait(lambda: os.path.exists(pidfile) and text(pidfile).strip() == str(new_pid)))
time.sleep(1.2)                                   # the guard's first pass
check("guard: keeps the chosen values (does not put flat / 0 back)", prop("6", "libinput Accel Speed") == "0.400000" and
      prop("6", "libinput Accel Profile Enabled") == "1, 0, 0")
subprocess.run(["xinput", "set-prop", "6", "libinput Accel Speed", "0"])      # something else resets the mouse
subprocess.run(["xinput", "set-prop", "9", "libinput Accel Profile Enabled", "0", "1", "0"])
os.kill(new_pid, signal.SIGUSR1)                  # (a real device change wakes it the same way)
check("guard: puts the chosen values back after a change", wait(lambda: prop("6", "libinput Accel Speed") == "0.400000" and
                                                                 prop("9", "libinput Accel Profile Enabled") == "1, 0, 0"))
mouse.apply({"speed": -0.6})
check("second change: guard signalled, not restarted; precision kept",          # wait: the guard re-applies on its signal
      wait(lambda: mouse.guard_state()["pids"] == [new_pid] and prop("6", "libinput Accel Speed") == "-0.600000"
           and prop("6", "libinput Accel Profile Enabled") == "1, 0, 0"
           and "speed=-0.600000" in text(CFG + "/mouse-flat-guard.conf")),
      "%s %s %s" % (mouse.guard_state(), prop("6", "libinput Accel Speed"), prop("6", "libinput Accel Profile Enabled")))
time.sleep(1.2)
check("guard: still the new value after its pass", prop("9", "libinput Accel Speed") == "-0.600000")
w_conf = text(CFG + "/mouse-flat-guard.conf")
fixtures.w(CFG + "/mouse-flat-guard.conf", "profile=rm -rf\nspeed=9; reboot\n")
os.kill(new_pid, signal.SIGUSR1)
check("guard: a bad file means flat and 0, nothing else is run", wait(lambda: prop("6", "libinput Accel Speed") == "0.000000"
                                                                       and prop("6", "libinput Accel Profile Enabled") == "0, 1, 0"))
fixtures.w(CFG + "/mouse-flat-guard.conf", w_conf)
os.kill(new_pid, signal.SIGUSR1)
check("guard: back on the chosen values", wait(lambda: prop("6", "libinput Accel Speed") == "-0.600000"))
r = mouse.read()
check("read: speed -0.6 = notch 3, precision on", r["notch"] == 3 and r["precision"] is True and r["guard"]["config"])

# ---------------------------------------------------------------- applying: double-click, wheel, location
mouse.apply({"double_click_ms": 620})
check("double-click: xsettings and qt6ct", xf("xsettings", "/Net/DoubleClickTime") == 620 and
      text(CFG + "/qt6ct/qt6ct.conf") == BEFORE[CFG + "/qt6ct/qt6ct.conf"].replace("double_click_interval=400", "double_click_interval=620"))
n = len(calls())
notes = mouse.apply({"wheel_lines": 7})
check("wheel: lines through nfua-scroll's own setter, nothing else run", notes == [] and
      [c for c in calls()[n:] if not c.endswith("--status")] == ["nfua-scroll --set lines=7"] and
      mouse.read()["wheel_lines"] == 7, str(calls()[n:]))
mouse.apply({"wheel_on": False})
check("wheel: the switch off (--disable): plain wheel, said in the state line", "nfua-scroll --disable" in calls() and
      mouse.read()["wheel_on"] is False and "Wheel scaling is off" in mouse.read()["wheel_state"])
mouse.apply({"wheel_on": True, "wheel_once": False})
check("wheel: on again, once-per-notch with a modifier off", "nfua-scroll --enable" in calls() and
      "nfua-scroll --set modifier_once=false" in calls() and mouse.read()["wheel_on"] is True and mouse.read()["wheel_once"] is False)
mouse.apply({"wheel_rules": ["firefox=5", "mpv=leave"]})
check("wheel: the whole rule list in one --set (a JSON list)", 'nfua-scroll --set rules=["firefox=5", "mpv=leave"]' in calls() and
      mouse.read()["wheel_rules"] == ["firefox=5", "mpv=leave"], str(calls()[-3:]))
open(W + "/scroll.fail", "w").close()
try:
    mouse.apply({"wheel_lines": 4})
    check("wheel: a refused change is said in nfua-scroll's own words", False)
except mouse.MouseError as e:
    check("wheel: a refused change is said in nfua-scroll's own words", "Read-only file system" in str(e) and
          mouse.read()["wheel_lines"] == 7, str(e))
os.remove(W + "/scroll.fail")
mouse.apply({"wheel_lines": 4})                   # the value the window checks below start from
mouse.apply({"find_cursor": True})
check("pointer location on Ctrl: xfconf accessibility /FindCursor", xf("accessibility", "/FindCursor") is True and
      mouse.read()["find_cursor"] is True and xf("accessibility", "/StickyKeys") is False)

# ---------------------------------------------------------------- applying: cursor scheme
# a stand-in nfua-shell: --units --json lists residents (some running), --restart is only recorded
import json as _json  # noqa: E402
_units = [{"app": a, "state": st} for a, st in (("explorer", "active"), ("startmenu", "active"), ("taskmgr", "active"),
                                                ("actioncenter", "active"), ("alttab", "inactive"), ("snip", "active"),
                                                ("sticky", "active"), ("power", "active"), ("settings", "active"))]
with open(W + "/units.json", "w") as f:
    _json.dump(_units, f)
with open(W + "/bin/nfua-shell", "w") as f:
    f.write('#!/bin/sh\necho "nfua-shell $*" >> "$NFUA_SETTINGS_CALLS"\n'
            '[ "$1" = "--units" ] && cat "$W/units.json"\nexit 0\n')
os.chmod(W + "/bin/nfua-shell", 0o755)
n = len(calls())
notes = mouse.apply({"cursor_theme": "TestTwo", "cursor_size": 48})
time.sleep(0.5)
rs = [c for c in calls()[n:] if c.startswith("nfua-shell --restart")]
check("pointer changed: the running shell menus / flyouts restart through nfua-shell (not Explorer, Task Manager, "
      "Sticky Notes, the power handler, nor one that is not running)",
      rs == ["nfua-shell --restart startmenu actioncenter snip settings"], str(rs))
check("... and the page says the open programs need a restart", any(mouse.OPEN_NOTE in x for x in notes), str(notes))
notes = [x for x in notes if mouse.OPEN_NOTE not in x]
import store as _store  # noqa: E402
_last = open(_store.LOG_FILE()).read().splitlines()[-1]
check("the change log names the real previous cursor theme (not None)", "mouse cursor_theme+cursor_size\t{'cursor_theme': 'TestOne'" in _last
      and "'TestTwo'" in _last, _last)
check("cursor: no complaint", notes == [], str(notes))
check("cursor: xsettings (GTK and Qt programs follow at once)", xf("xsettings", "/Gtk/CursorThemeName") == "TestTwo" and
      xf("xsettings", "/Gtk/CursorThemeSize") == 48)
check("cursor: next login (~/.xsessionrc), nothing else in the file changed",
      text(HOME + "/.xsessionrc") == BEFORE[HOME + "/.xsessionrc"].replace("XCURSOR_THEME=TestOne XCURSOR_SIZE=32", "XCURSOR_THEME=TestTwo XCURSOR_SIZE=48"))
check("cursor: the GTK files", "gtk-cursor-theme-name=TestTwo\ngtk-cursor-theme-size=48\n" in text(CFG + "/gtk-3.0/settings.ini") and
      "gtk-theme-name=Greybird" in text(CFG + "/gtk-3.0/settings.ini") and
      text(HOME + "/.gtkrc-2.0") == 'gtk-cursor-theme-size=48\ngtk-cursor-theme-name="TestTwo"\ngtk-font-name="Arial 10"\n' and
      "gtk-cursor-theme-name=TestTwo" in text(CFG + "/gtk-4.0/settings.ini"))
check("cursor: the Xcursor default theme for programs started later", "Inherits=TestTwo" in text(HOME + "/.icons/default/index.theme"))
check("cursor: X resources merged, root window's cursor set with the new theme",
      "Xcursor.theme: TestTwo\nXcursor.size: 48\n" in text(W + "/xrdb.txt") and
      "xsetroot -cursor_name left_ptr [XCURSOR_THEME=TestTwo XCURSOR_SIZE=48]" in calls()[n:] and
      "dbus-update-activation-environment --systemd XCURSOR_THEME=TestTwo XCURSOR_SIZE=48" in calls()[n:], str(calls()[n:]))
check("cursor: the default theme is not listed as a scheme", "default" not in [x for x, _ in xcursor.themes()])
man = json.load(open(bdir + "/manifest.json"))
check("backup: one folder, every touched file once (absent = null)", mouse.backup_dir() == bdir and
      man["files"][HOME + "/.icons/default/index.theme"] is None and man["files"][CFG + "/mouse-flat-guard.conf"] is None and
      all(man["files"].get(p) for p in TRACKED) and
      man.get("scroll") == {"enabled": True, "lines": 3, "modifier_once": True, "rules": HELPER_RULES},
      str(man.get("scroll")))
open(W + "/xinput.fail", "w").close()
try:
    mouse.apply({"left_handed": False, "double_click_ms": 500})
    check("a failing part is named, the rest is applied", False)
except mouse.MouseError as e:
    check("a failing part is named, the rest is applied", "Left Handed" in str(e) and xf("xsettings", "/Net/DoubleClickTime") == 500, str(e))
os.remove(W + "/xinput.fail")

# ---------------------------------------------------------------- the window
from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QStyle  # noqa: E402
import mouseprops  # noqa: E402
import wire  # noqa: E402
from nfua_common.qt import widgets  # noqa: E402
from nfua_common.testing import keys  # noqa: E402
from nfua_common.testing import mouse as tmouse  # noqa: E402

qapp = mouseprops.make_app()
started = []
mouseprops.start = lambda cmd: started.append(list(cmd)) or True


def pump(ms=80):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.01)


def click(widget):
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(8, widget.height() // 2))
    pump()


def device_point(widget, x=None, y=None):
    p = widget.mapToGlobal(QPoint(widget.width() // 2 if x is None else x, widget.height() // 2 if y is None else y))
    r = widget.devicePixelRatioF()
    return int(p.x() * r), int(p.y() * r)


def front(win):
    win.show()
    pump(250)
    widgets.raise_window(win)
    win.activateWindow()
    pump(250)
    keys.target(int(win.winId()))


win = mouseprops.MouseWindow()
front(win)
check("title and own icon", win.windowTitle() == "Mouse Properties" and not win.windowIcon().isNull())
check("five tabs as in Windows", [win.tabs.tabText(i) for i in range(win.tabs.count())] ==
      ["Buttons", "Pointers", "Pointer Options", "Wheel", "Hardware"])
check("OK / Cancel / Apply, Apply greyed until something changes", (win.ok.text(), win.cancel.text(), win.apply_btn.text()) ==
      ("OK", "Cancel", "&Apply") and not win.apply_btn.isEnabled() and win.ok.isDefault())
check("shows the real values", win.swap.isChecked() is True and win.speed.value() == 3 and win.precision.isChecked() and
      win.dclick_ms() == 500 and win.lines.value() == 4 and win.find.isChecked() and
      win.scheme.currentData() == "TestTwo" and win.size.currentData() == 48, "%s %s %s" % (win.speed.value(), win.dclick_ms(), win.lines.value()))
check("speed slider has Windows' 11 notches", (win.speed.minimum(), win.speed.maximum()) == (1, 11))
for wdg, why in ((win.snap, "default button"), (win.trails, "trails"), (win.hide_typing, "typing"),
                 (win.screen_radio, "one screen"), (win.chars, "each program")):
    check("no counterpart -> disabled with the reason: %s" % why, not wdg.isEnabled() and why in wdg.toolTip(), wdg.toolTip())
check("ClickLock and pointer shadow are not drawn", not [c for c in win.findChildren(mouseprops.QCheckBox)
                                                         if "ClickLock" in c.text() or "shadow" in c.text().lower()])

# access keys: underlined only while Alt is held; the window works by keyboard alone
hint = lambda: qapp.style().styleHint(QStyle.StyleHint.SH_UnderlineShortcut)      # noqa: E731
check("access keys are not underlined", hint() == 0)
keys.hold("alt")
pump(150)
check("... until Alt is held", hint() == 1)
keys.release("alt")
pump(150)
check("... and hidden again", hint() == 0)
keys.press("alt+s")
pump(200)
check("Alt+S switches the buttons box (not applied yet)", win.swap.isChecked() is False and win.apply_btn.isEnabled() and
      win.pending == {"left_handed": False} and prop("6", "libinput Left Handed Enabled") == "1")
keys.press("alt+s")
pump(200)
check("back on the real value: nothing pending, Apply greyed again", win.pending == {} and not win.apply_btn.isEnabled())
win.tabs.tabBar().setFocus()
pump()
keys.press("Right")
keys.press("Right")
pump(200)
check("arrow keys walk the tabs", win.tabs.currentIndex() == 2)
keys.press("alt+c")
pump(150)
check("Alt+C goes to the speed slider", win.focusWidget() is win.speed)
keys.press("Right")
keys.press("Right")
pump(200)
check("arrow keys move it; the mouse is not touched before Apply", win.speed.value() == 5 and
      abs(win.pending.get("speed", 9) - (-0.2)) < 1e-6 and prop("6", "libinput Accel Speed") == "-0.600000")
keys.press("alt+e")
pump(150)
check("Alt+E: Enhance pointer precision off", win.precision.isChecked() is False and win.pending.get("precision") is False)
keys.press("alt+a")
pump(400)
check("Alt+A = Apply: applied, window stays", win.isVisible() and win.pending == {} and not win.apply_btn.isEnabled() and
      prop("6", "libinput Accel Speed") == "-0.200000" and prop("9", "libinput Accel Profile Enabled") == "0, 1, 0" and
      "profile=0 1 0\nspeed=-0.200000" in text(CFG + "/mouse-flat-guard.conf"), win.message.text())
check("the flat state is said plainly", "flat" in win.speed_text.text() and "-0.2" in win.speed_text.text(), win.speed_text.text())

# Cancel drops what was not applied, keeps what Apply did
win.tabs.setCurrentIndex(3)
pump()
win.lines.setFocus()
keys.press("Up")
keys.press("Up")
pump(150)
check("wheel box by keys", win.lines.value() == 6 and win.pending == {"wheel_lines": 6})
keys.press("Escape")
pump(300)
check("Esc = Cancel: closed, the unapplied change is dropped, the applied one stays", not win.isVisible() and
      mouse.read()["wheel_lines"] == 4 and prop("6", "libinput Accel Speed") == "-0.200000")

# OK applies and closes; pointers tab
win = mouseprops.MouseWindow("pointers")
front(win)
check("--tab pointers opens that tab", win.tabs.currentIndex() == 1)
check("Scheme lists the installed cursor themes by name", [win.scheme.itemText(i) for i in range(win.scheme.count())] ==
      ["Broken", "Second Scheme (TestTwo)", "Test One Cursors (TestOne)"])
check("Customize lists Windows' 15 roles", win.roles.count() == 15 and win.roles.item(0).text() == "Normal Select" and
      win.roles.item(6).text() == "Handwriting")
pm = win.roles.item(0).data(Qt.ItemDataRole.UserRole)
check("each role shows the theme's real picture at the chosen size", pm is not None and pm.width() == 48 and
      pm.toImage().pixelColor(5, 5).name() == "#0000ff" and
      win.roles.item(1).data(Qt.ItemDataRole.UserRole).toImage().pixelColor(5, 5).name() == "#00ffff", pm and pm.width())
check("the preview box shows the selected role", win.preview.pm is not None and win.preview.pm.cacheKey() == pm.cacheKey())
win.roles.setCurrentRow(13)
pump()
check("a role this scheme lacks has no picture and says so", win.roles.item(13).data(Qt.ItemDataRole.UserRole) is None
      and win.preview.pm is None)
check("pointer sizes are the theme's own", [win.size.itemData(i) for i in range(win.size.count())] == [48, 64])
win.scheme.setFocus()
i = win.scheme.findData("TestOne")
win.scheme.setCurrentIndex(i)
win.scheme.activated.emit(i)
pump(150)
check("choosing a scheme: pictures and sizes follow, nothing applied yet",
      win.pending == {"cursor_theme": "TestOne", "cursor_size": 32} and
      [win.size.itemData(k) for k in range(win.size.count())] == [24, 32] and
      win.roles.item(0).data(Qt.ItemDataRole.UserRole).toImage().pixelColor(5, 5).name() == "#ffffff" and
      xf("xsettings", "/Gtk/CursorThemeName") == "TestTwo", str(win.pending))
k = win.size.findData(24)
win.size.setCurrentIndex(k)
win.size.activated.emit(k)
pump(150)
check("pointer size choice redraws the list", win.pending["cursor_size"] == 24 and
      win.roles.item(0).data(Qt.ItemDataRole.UserRole).width() == 24)
n = len(calls())
win.tabs.setFocus()
keys.press("Return")
pump(500)
check("Enter = OK: applied and closed", not win.isVisible() and xf("xsettings", "/Gtk/CursorThemeName") == "TestOne" and
      xf("xsettings", "/Gtk/CursorThemeSize") == 24 and "XCURSOR_THEME=TestOne XCURSOR_SIZE=24" in text(HOME + "/.xsessionrc")
      and "xsetroot -cursor_name left_ptr [XCURSOR_THEME=TestOne XCURSOR_SIZE=24]" in calls()[n:])

# a theme that cannot draw an arrow: refused, the window says so and stays
win = mouseprops.MouseWindow("pointers")
front(win)
i = win.scheme.findData("Broken")
win.scheme.setCurrentIndex(i)
win.scheme.activated.emit(i)
pump(100)
click(win.ok)
pump(300)
check("a broken scheme is refused: said in the window, window stays, the cursor is unchanged", win.isVisible() and
      "no usable arrow" in win.message.text() and win.message.objectName() == "err" and
      xf("xsettings", "/Gtk/CursorThemeName") == "TestOne" and win.scheme.currentData() == "TestOne", win.message.text())

# double-click test folder, by a real pointer, at the CHOSEN speed
win.tabs.setCurrentIndex(0)
pump(200)
widgets.raise_window(win)
pump(200)
win.dclick.setValue((mouse.DCLICK_MAX - 900) // 10)          # slowest: 900 ms
pump()
x, y = device_point(win.folder)
tmouse.click(x, y)
time.sleep(0.25)
tmouse.click(x, y)
pump(250)
check("test folder: two clicks 0.25 s apart open it at the slow setting (900 ms)", win.folder.open is True and
      win.dclick_ms() == 900, "%s %s" % (win.folder.open, win.folder.toggles))
win.dclick.setValue((mouse.DCLICK_MAX - 200) // 10)          # fastest: 200 ms
pump(1000)
tmouse.click(x, y)
time.sleep(0.45)
tmouse.click(x, y)
pump(250)
check("... and do nothing at the fast setting (200 ms)", win.folder.open is True and win.folder.toggles == 1 and
      win.dclick_ms() == 200, "%s %s" % (win.folder.toggles, win.folder.trace))
pump(1000)
tmouse.click(x, y, count=2)
pump(250)
check("... where a quick double-click closes it", win.folder.open is False and win.folder.toggles == 2, str(win.folder.toggles))
check("the test changed no setting", xf("xsettings", "/Net/DoubleClickTime") == 500 and win.pending == {"double_click_ms": 200})

# hardware tab
win.tabs.setCurrentIndex(4)
pump(150)
check("Hardware lists the pointer devices", [win.devices.topLevelItem(i).text(0) for i in range(win.devices.topLevelItemCount())]
      == ["Test Gear HS Dongle", "Test Gear HS Dongle Keyboard", "Other Mouse (2.4G)"] and
      win.dev_status.text() == "This device is working properly." and win.dev_node.text() == "/dev/input/event3")
check("Properties is greyed without Device Manager", not win.dev_props.isEnabled() and "not installed" in win.dev_props.toolTip())
dm = HOME + "/.local/bin/nfua-devmgr"
fixtures.w(dm, "#!/bin/sh\nexit 0\n", 0o755)
win.reload()
pump(100)
click(win.dev_props)
check("Properties -> nfua-devmgr --device <name>", win.dev_props.isEnabled() and started == [[dm, "--device", "Test Gear HS Dongle"]], str(started))
click(win.cancel)
pump(200)
check("Cancel closes; the slider's unapplied value is dropped", not win.isVisible() and xf("xsettings", "/Net/DoubleClickTime") == 500)

# no mouse connected, tools missing
st_keep = text(W + "/mouse-state.json")
d = json.loads(st_keep)
d["xinput"] = {"7": d["xinput"]["7"]}
fixtures.w(W + "/mouse-state.json", json.dumps(d))
win = mouseprops.MouseWindow("options")
check("no mouse connected: said, the saved values are shown, nothing crashes", "No mouse is connected" in win.speed_text.text() and
      win.speed.value() == 5 and win.devices.topLevelItemCount() == 1, win.speed_text.text())
fixtures.w(W + "/mouse-state.json", st_keep)
win = mouseprops.MouseWindow("wheel")
check("Wheel tab: lines 1 to 10, the modifier check box, no imwheel wording anywhere",
      (win.lines.minimum(), win.lines.maximum()) == (1, 10) and win.lines.isEnabled() and win.once.isEnabled() and
      "nfua-scroll" not in win.wheel_text.text() and "rules per program" in win.wheel_text.text() and "imwheel" not in (win.wheel_text.text() + win.screen_radio.toolTip() +
                                                                     win.chars.toolTip()).lower(), win.wheel_text.text())
check("Wheel tab: 'One screen' and 'Tilt' stay greyed with a plain reason", not win.screen_radio.isEnabled() and
      not win.chars.isEnabled() and "one screen" in win.screen_radio.toolTip() and "Tilting" in win.chars.toolTip())
win.close()
sstate = json.load(open(W + "/scroll-state.json"))
fixtures.w(W + "/scroll-state.json", json.dumps(dict(sstate, driver="without the property")))
win = mouseprops.MouseWindow("wheel")
check("driver without the wheel-factor property: the wheel box is greyed, said plainly", not win.lines.isEnabled() and
      not win.once.isEnabled() and "wheel-factor property" in win.lines.toolTip() and "wheel-factor" in win.wheel_text.text())
win.close()
fixtures.w(W + "/scroll-state.json", json.dumps(sstate))
os.rename(W + "/bin/nfua-scroll", W + "/bin/nfua-scroll.off")
win = mouseprops.MouseWindow("wheel")
check("nfua-scroll not installed: greyed with the reason", not win.lines.isEnabled() and "not installed" in win.lines.toolTip())
win.close()
os.rename(W + "/bin/nfua-scroll.off", W + "/bin/nfua-scroll")

# ---------------------------------------------------------------- screenshots of every tab, real values (read only)
os.environ["NFUA_SETTINGS_MOUSE_READONLY"] = "1"
real_home = os.path.expanduser("~" + __import__("pwd").getpwuid(os.getuid()).pw_name)
live = None
try:
    env = {k: v for k, v in os.environ.items() if k not in ("NFUA_SETTINGS_CALLS", "NFUA_SETTINGS_ROOT", "XDG_CONFIG_HOME",
                                                            "XDG_DATA_HOME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")}
    env.update(HOME=real_home, DISPLAY=":0", PATH=real_home + "/.local/bin:/usr/bin:/bin",   # nfua-scroll: --status only XDG_RUNTIME_DIR="/run/user/%d" % os.getuid(),
               DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/%d/bus" % os.getuid())
    out = subprocess.run([sys.executable, os.path.join(ROOT, "mouse.py")], env=env, capture_output=True, text=True, timeout=30)
    live = json.loads(out.stdout)
except (ValueError, OSError, subprocess.SubprocessError) as e:
    print("live read failed:", e)
check("live (read only): the real mouse, wheel and cursor values are found", bool(live) and live["errors"] == [] and
      any(d["mouse"] for d in live["devices"]) and live["cursor_theme"] and live["wheel_ok"] == "" and
      1 <= live["notch"] <= 11, str(live)[:300])
if live:
    real_dirs = [real_home + "/.local/share/icons", real_home + "/.icons", "/usr/share/icons", "/usr/share/pixmaps"]
    keep_dirs, keep_read = xcursor.dirs, mouse.read
    xcursor.dirs = lambda: real_dirs
    live["themes"] = xcursor.themes()
    mouse.read = lambda: live
    shot = mouseprops.MouseWindow()
    shot.show()
    pump(300)
    os.makedirs(os.path.join(ROOT, "shots"), exist_ok=True)
    for i, name in enumerate(mouseprops.TABS):
        shot.tabs.setCurrentIndex(i)
        pump(200)
        check("screenshot mouse-%s.png" % name, shot.grab().save(os.path.join(ROOT, "shots", "mouse-%s.png" % name)))
    check("live window: 15 roles drawn from the real theme", sum(
        1 for i in range(15) if shot.roles.item(i).data(Qt.ItemDataRole.UserRole) is not None) >= 12)
    shot.close()
    xcursor.dirs, mouse.read = keep_dirs, keep_read
    print("live mouse: speed %+.1f (notch %d), %s, wheel %s, double-click %s ms, cursor %s %s, %d schemes" % (
        live["speed"], live["notch"], "adaptive" if live["precision"] else "flat", live["wheel_lines"],
        live["double_click_ms"], live["cursor_theme"], live["cursor_size"], len(live["themes"])))
del os.environ["NFUA_SETTINGS_MOUSE_READONLY"]

# ---------------------------------------------------------------- the Settings page (Devices > Mouse)
import pages  # noqa: E402
reg = pages.registry()
check("page mouse under Devices, with Windows' deep links", reg.find("mouse").id == "mouse" and
      reg.find("ms-settings:mousetouchpad").id == "mouse" and reg.find("mouse").category.id == "devices")
import mousepage  # noqa: E402
spawned, real_spawn = [], store.spawn
store.spawn = lambda cmd: spawned.append(list(cmd)) or True
page = mousepage.MouseWidget(None)
page.setStyleSheet(__import__("app").STYLE + "MouseWidget { background:#000000; }")
page.resize(700, 700)
page.show()
pump(200)
check("page shows the same real values as the classic window", page.primary.currentText() == "Right" and
      page.speed.value() == 5 and page.lines.value() == 4 and page.lines_value.text() == "4" and
      "flat" in page.speed_text.text())
page.primary.setCurrentIndex(0)
page.primary.activated.emit(0)
pump(200)
check("primary button Left: applied at once", prop("6", "libinput Left Handed Enabled") == "0" and
      xf("pointers", "/Test_Gear_HS_Dongle/Properties/libinput_Left_Handed_Enabled") == 0 and page.message.text() == "Saved.", page.message.text())
page.speed.setFocus()
page.speed.setValue(8)
pump(300)
check("cursor speed: applied at once, same back end", prop("9", "libinput Accel Speed") == "0.400000" and
      "Step 8 of 11" in page.speed_text.text(), page.speed_text.text())
page.lines.setValue(5)
pump(300)
check("wheel lines: applied at once", mouse.read()["wheel_lines"] == 5 and page.lines_value.text() == "5")
check("'One screen at a time' cannot be chosen", not page.mode.model().item(1).isEnabled())
mouse.apply({"wheel_lines": 9})                   # as if changed in the classic window
page.refresh()
pump(100)
check("the page follows a change made elsewhere", page.lines.value() == 9)
check("page: the slider goes 1 to 10, no imwheel wording", (page.lines.minimum(), page.lines.maximum()) == (1, 10) and
      "imwheel" not in (page.wheel_text.text() + page.mode.itemData(1, Qt.ItemDataRole.ToolTipRole)).lower())
page.scale.click()
pump(150)
check("page: the switch turns wheel scaling off (--disable), said in the state line", mouse.read()["wheel_on"] is False and
      page.scale_text.text() == "Off" and "Wheel scaling is off" in page.wheel_text.text(), page.wheel_text.text())
page.scale.click()
pump(150)
check("page: and on again (--enable)", mouse.read()["wheel_on"] is True and page.scale_text.text() == "On")
was = mouse.read()["wheel_once"]
page.once.click()
pump(150)
check("page: the modifier check box", mouse.read()["wheel_once"] is (not was) and page.once.isChecked() is (not was))
click(page.rules_link)
pump(200)
import listedit  # noqa: E402
ed = page._dialog.findChild(listedit.ListEditor)
check("page: 'Wheel speed per app…' opens the rules in a list editor", page._dialog.isVisible() and ed is not None and
      [ed.spec.label(v) for v, _on in ed.rows()] == ["firefox   →   5 lines per notch", "mpv   →   left alone (the program decides)"],
      str(ed and [ed.spec.label(v) for v, _on in ed.rows()]))
ed.entry.setText("code=7")
ed.add_typed()
pump(150)
check("rules: a typed rule is added and written through nfua-scroll", "code=7" in mouse.read()["wheel_rules"] and
      any(c.startswith("nfua-scroll --set rules=") and "code=7" in c for c in calls()), str(mouse.read()["wheel_rules"]))
ed.entry.setText("code=99")
ed.add_typed()
pump(150)
check("rules: a bad rule is refused with the reason, nothing written", "code=99" not in mouse.read()["wheel_rules"] and
      "1 to 10" in ed.msg.text(), ed.msg.text())
page._dialog.accept()
pump(100)
run_py = os.path.join(ROOT, "run.py")
click(page.more_link)
click(page.size_link)
check("links: Additional mouse options -> --mouse, cursor size -> --mouse --tab pointers",
      spawned == [["/usr/bin/python3", run_py, "--mouse"], ["/usr/bin/python3", run_py, "--mouse", "--tab", "pointers"]], str(spawned))
page.grab().save(os.path.join(ROOT, "shots", "page-mouse.png"))
page.timer.stop()
page.close()
store.spawn = real_spawn

# ---------------------------------------------------------------- undo: everything back
guard_now = mouse.guard_state()["pids"]
n_restore = len(calls())
lines = mouse.restore()
check("restore: every file is byte for byte as before", {p: text(p) for p in TRACKED} == BEFORE,
      str([p for p in TRACKED if text(p) != BEFORE[p]]))
check("restore: files that did not exist are gone again", not os.path.exists(HOME + "/.icons/default/index.theme") and
      not os.path.exists(CFG + "/mouse-flat-guard.conf"))
check("restore: every xfconf value as before (new ones removed)", json.dumps(S()["xfconf"], sort_keys=True) == XF_BEFORE,
      json.dumps(S()["xfconf"], sort_keys=True))
check("restore: applied now: speed 0 flat, right-handed", prop("6", "libinput Accel Speed") == "0.000000" and
      prop("6", "libinput Accel Profile Enabled") == "0, 1, 0" and prop("9", "libinput Left Handed Enabled") == "0")
check("restore: the old guard runs again, the new one is gone", wait(lambda: len(mouse.guard_state()["pids"]) == 1 and
                                                                     mouse.guard_state()["pids"] != guard_now), str(mouse.guard_state()))
check("restore: nfua-scroll's settings put back through its setter", mouse.read()["wheel_lines"] == 3 and
      mouse.read()["wheel_on"] is True and mouse.read()["wheel_once"] is True and
      mouse.read()["wheel_rules"] == HELPER_RULES and any(l.startswith("wheel     nfua-scroll: 3 lines") for l in lines),
      str(lines))
check("restore: root cursor set back",
      "xsetroot -cursor_name left_ptr [XCURSOR_THEME=TestOne XCURSOR_SIZE=32]" in calls()[n_restore:])
check("restore: the backup is retired, the next change starts a new one", mouse.backup_dir() is None and
      any(".restored-" in x for x in os.listdir(os.path.dirname(bdir))) and "Done." in lines[-1])
check("restore twice: nothing to do, said so", "no mouse backup" in mouse.restore()[0])
for pid in mouse.guard_state()["pids"]:
    os.kill(pid, signal.SIGTERM)
check("no guard process left behind", wait(lambda: mouse.guard_state()["pids"] == []))

# ---------------------------------------------------------------- the command line (own single instance)
run = [sys.executable, run_py]
sock = wire.MOUSE_SOCK
assert sock.startswith(W + "/"), sock


def windows():
    return subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "^Mouse Properties$"], capture_output=True, text=True).stdout.split()


def status():
    return json.loads(subprocess.run(run + ["--mouse", "--status"], capture_output=True, text=True, timeout=10).stdout or "{}")


check("--mouse --status when not running", status().get("running") is False)
first = subprocess.Popen(run + ["--mouse", "--tab", "wheel"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
for _ in range(100):
    if os.path.exists(sock) and windows():
        break
    time.sleep(0.1)
time.sleep(0.4)
check("--mouse opens one window named Mouse Properties", len(windows()) == 1 and first.poll() is None, str(windows()))
cls = subprocess.run(["xprop", "-id", windows()[0], "WM_CLASS"], capture_output=True, text=True).stdout if windows() else ""
check("its window class is nfua-settings-mouse (own taskbar button)", "nfua-settings-mouse" in cls.lower(), cls)
st = status()
check("--status: running, on the asked tab", st.get("running") is True and st.get("pid") == first.pid and st.get("tab") == "wheel", str(st))
r = subprocess.run(run + ["--mouse", "--tab", "pointers"], capture_output=True, text=True, timeout=10)
time.sleep(0.3)
check("a second call hands over, switches the tab and exits", r.returncode == 0 and first.poll() is None and
      len(windows()) == 1 and status().get("tab") == "pointers", "%s %s" % (r.returncode, r.stderr))
r = subprocess.run(run + ["--mouse", "--tab"], capture_output=True, text=True, timeout=10)
check("--tab without a name is a usage error", r.returncode == 2 and "--tab needs a name" in r.stderr)
subprocess.run(run + ["--mouse", "--quit"], timeout=10)
try:
    first.wait(5)
except subprocess.TimeoutExpired:
    first.kill()
check("--mouse --quit ends it", first.returncode == 0 and not windows(), str(first.returncode))
mouse.apply({"double_click_ms": 300})
r = subprocess.run(run + ["--mouse-restore"], capture_output=True, text=True, timeout=30)
check("nfua-settings --mouse-restore puts it back and says what it did", r.returncode == 0 and "xfconf    xsettings /Net/DoubleClickTime = 400" in r.stdout
      and xf("xsettings", "/Net/DoubleClickTime") == 400 and "Done." in r.stdout, r.stdout + r.stderr)

for pid in mouse.guard_state()["pids"]:           # the sandbox's own guard, by pid (never by name)
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass
keys.close()
for w_ in QApplication.topLevelWidgets():         # orderly end: Qt objects go before the interpreter does
    w_.close()
    w_.deleteLater()
win = shot = page = pm = None
pump(200)
print("mouse: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
# end as the app itself ends (no interpreter teardown with Qt alive: it could crash after ALL OK)
from nfua_common.qt import leave as _leave  # noqa: E402
_leave.leave(1 if fails else 0, threads=__import__("app").page_workers())
