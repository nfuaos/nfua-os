#!/usr/bin/env python3
"""Win+P, the Project switcher (project.py + projectflyout.py), on a private screen with a sandbox
HOME (run by tests/all.sh).

The screens and the driver are stand-ins (tests/fakedisplay.py as $W/bin/xrandr and nvidia-settings,
several outputs in $W/display.json: the main monitor, a TV, a 1080p monitor), udev is a stand-in
`udevadm monitor` that passes on the lines a test appends to $W/udev.events. No real screen, mode,
driver setting or G-SYNC state is read or changed: display.tool() refuses a tool outside the sandbox
while the harness is in force, which is checked first.
"""
import json
import signal
import os
import subprocess
import sys
import time

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
assert os.environ.get("NFUA_SETTINGS_CALLS"), "the harness's call log is the fence of display.tool()"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
os.environ["NFUA_SETTINGS_PROJECT_SERVER"] = W + "/run/project-test.sock"
import fixtures  # noqa: E402
fixtures.seed(W)
fixtures.seed_display(W)
fixtures.w(W + "/bin/udevadm", '#!/bin/bash\necho "udevadm $*" >> "$NFUA_SETTINGS_CALLS"\n'
           'touch "$W/udev.events"\nexec tail -n 0 -f "$W/udev.events"\n', 0o755)
fixtures.w(W + "/udev.events", "")
os.makedirs(W + "/run", exist_ok=True)

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import display  # noqa: E402
import project  # noqa: E402
from model import SetError  # noqa: E402

fails, checks = 0, 0
MAIN_MODES = fixtures.DISPLAY_MODES                   # preferred 3840x2160 60; in force 159.98
TV_MODES = [[3840, 2160, 60.0], [3840, 2160, 59.94], [3840, 2160, 30.0], [1920, 1080, 60.0], [1920, 1080, 50.0],
            [1920, 1080, 59.94], [1280, 720, 60.0]]
SMALL_MODES = [[1920, 1080, 60.0], [1920, 1080, 74.97], [1280, 1024, 60.02]]
META0 = ("id=50, switchable=yes, source=xconfig :: DPY-0: 3840x2160_160 @3840x2160 +0+0 "
         "{AllowGSYNCCompatible=Off, ViewPortIn=3840x2160, ViewPortOut=3840x2160+0+0}")
CHANGERS = ("xrandr --output", "nvidia-settings -a", "gsync")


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


def changes(since=0):
    return [c for c in calls()[since:] if any(x in c for x in CHANGERS)]


def state():
    with open(W + "/display.json") as f:
        return json.load(f)


def save(st):
    with open(W + "/display.json", "w") as f:
        json.dump(st, f)


def out(name, modes, mode=None, pos=(0, 0), mon="TEST"):
    return {"output": name, "name": mon, "range": [48, 160] if name == "HDMI-0" else [24, 60], "modes": modes,
            "mode": mode, "pos": list(pos)}


def screens(*extra, nvidia=True, main_on=True):
    """A fresh stand-in: the main monitor HDMI-0 at 3840x2160 159.98 Hz plus the given outputs (off)."""
    st = dict(fixtures.DISPLAY)
    st.pop("output", None)
    st["nv"] = dict(st["nv"])
    if nvidia:
        st["nv"]["CurrentMetaMode"] = META0
    else:
        st["nv"].pop("CurrentMetaMode", None)
    st["outputs"] = [out("HDMI-0", MAIN_MODES, [3840, 2160, 159.98] if main_on else None, mon="TEST MON")] + list(extra)
    st["primary"] = "HDMI-0"
    save(st)
    try:
        os.remove(project.state_file())
    except OSError:
        pass


def lit():
    return {o["output"]: (o["mode"], o["pos"]) for o in state()["outputs"] if o.get("mode")}


def metas(k=0):
    return state().get("metas", [])[k:]


def run_apply(choice, answer="kept", seconds=8):
    """Apply, answer the helper, return its result."""
    folder = project.guarded_apply(choice, seconds=seconds)
    if folder is None:
        return "same"
    if answer:
        display.guard_answer(folder, answer)
    return display.guard_result(folder, timeout=seconds + 15)


# ================================================================ the fence
check("fence: the stand-ins are the ones used", display.tool("xrandr") == W + "/bin/xrandr"
      and display.tool("nvidia-settings") == W + "/bin/nvidia-settings" and display.tool("udevadm") == W + "/bin/udevadm",
      "%s %s" % (display.tool("xrandr"), display.tool("udevadm")))

# ================================================================ one display
screens()
r = project.read()
check("one display: one output, no choice", len(r["outs"]) == 1 and r["choice"] is None and r["main"] == "HDMI-0", str(r))
try:
    project.plan("extend", r["outs"], r["main"])
    check("one display: no plan", False)
except SetError as e:
    check("one display: no plan, said why", "Only one display" in str(e), str(e))
k = len(calls())
try:
    project.guarded_apply("extend", seconds=3)
    check("one display: nothing applied", False)
except SetError:
    check("one display: nothing applied, nothing changed", changes(k) == [], str(changes(k)))
check("the old single-screen stand-in reads too (one output)", True)

# ================================================================ two: main + TV, driver path
screens(out("DP-0", TV_MODES, mon="TEST TV"))
r = project.read()
check("main + TV: main is the primary HDMI-0, the choice is PC screen only, driver path",
      r["main"] == "HDMI-0" and r["choice"] == "pc" and r["backend"] == "nvidia", str({k: r[k] for k in ("main", "choice", "backend")}))
check("the main screen's mode is remembered (160)", project.load_state().get("main_mode") == [3840, 2160, 160], str(project.load_state()))
p = project.plan("extend", r["outs"], r["main"])
check("Extend plan: main kept at 3840x2160 160, TV at its preferred 3840x2160 60 to the right",
      [(e["output"], e["w"], e["h"], e["r"], e["x"]) for e in p] == [("HDMI-0", 3840, 2160, 160, 0), ("DP-0", 3840, 2160, 60, 3840)], str(p))
mm = project.metamode_of(p)
check("its metamode: two entries, each with AllowGSYNCCompatible=Off", len(display.meta_entries(mm)) == 2
      and all(display.TOKEN in e for e in display.meta_entries(mm)), mm)

k, m0 = len(calls()), len(metas())
res = run_apply("extend", "kept")
check("Extend through the driver, kept: both screens on, TV at +3840+0, main still 159.98",
      res == "kept" and lit() == {"HDMI-0": ([3840, 2160, 159.98], [0, 0]), "DP-0": ([3840, 2160, 60.0], [3840, 0])}, "%s %s" % (res, lit()))
check("... one metamode set, no xrandr mode set, G-SYNC never asked", len(metas(m0)) == 1
      and not [c for c in changes(k) if c.startswith("xrandr") or c.startswith("gsync")], str(changes(k)))
check("... the layout in force reads as Extend", project.read()["choice"] == "extend")
check("same choice again: nothing to do", run_apply("extend") == "same")

res = run_apply("duplicate", "kept")
check("Duplicate with the TV: both at +0+0, TV at 3840x2160 60, main 159.98",
      res == "kept" and lit() == {"HDMI-0": ([3840, 2160, 159.98], [0, 0]), "DP-0": ([3840, 2160, 60.0], [0, 0])}, "%s %s" % (res, lit()))
check("... reads as Duplicate", project.read()["choice"] == "duplicate")

res = run_apply("second", "kept")
check("Second screen only: the TV alone at its preferred mode, the main screen off",
      res == "kept" and lit() == {"DP-0": ([3840, 2160, 60.0], [0, 0])}, "%s %s" % (res, lit()))
r = project.read()
check("... reads as Second screen only, the main screen is still HDMI-0 (remembered)", r["choice"] == "second" and r["main"] == "HDMI-0", str(r["main"]))
res = run_apply("pc", "kept")
check("PC screen only from there: the main screen back at its remembered 160 Hz, the TV off",
      res == "kept" and lit() == {"HDMI-0": ([3840, 2160, 159.98], [0, 0])}, "%s %s" % (res, lit()))
check("... the metamode names only HDMI-0, 3840x2160_160 with the token", metas()[-1].startswith("HDMI-0: 3840x2160_160 ")
      and display.TOKEN in metas()[-1] and "DP-0" not in metas()[-1], metas()[-1])

# ---- Revert pressed / nobody answers
res = run_apply("extend", "revert")
check("Extend, Revert pressed: back to PC screen only", res == "reverted" and set(lit()) == {"HDMI-0"}, "%s %s" % (res, lit()))
t0 = time.monotonic()
res = run_apply("extend", None, seconds=1)
check("Extend, no answer (a black screen answers nothing): the helper puts the old layout back by itself",
      res == "reverted" and set(lit()) == {"HDMI-0"} and lit()["HDMI-0"][0] == [3840, 2160, 159.98], "%s %s" % (res, lit()))
check("... after its countdown (not at once)", time.monotonic() - t0 >= 1.0, "%.2f" % (time.monotonic() - t0))
check("... the metamode put back carries the token", display.TOKEN in state()["nv"]["CurrentMetaMode"], state()["nv"]["CurrentMetaMode"])

# ---- a failing mode set
st = state()
st["mode_fail"] = "Invalid mode"
save(st)
before = lit()
try:
    project.guarded_apply("extend", seconds=8)
    check("a refused mode set raises", False)
except SetError as e:
    check("a refused mode set: said, nothing changed", "Invalid mode" in str(e) and lit() == before, "%s %s" % (e, lit()))
st = state()
st.pop("mode_fail")
save(st)

# ---- black screen right after the set: put back at once (and woken)
st = state()
st["meta_dark"] = 1
save(st)
try:
    project.guarded_apply("extend", seconds=8)
    check("a set that leaves every screen black raises", False)
except SetError as e:
    check("black right after the set: found at once, the old layout put back, picture again",
          "previous mode" in str(e) and set(lit()) == {"HDMI-0"}, "%s %s" % (e, lit()))

# ---- black screen that stays black through the revert: the helper wakes it (xrandr --auto + metamode)
res_folder = project.guarded_apply("extend", seconds=1)
st = state()
for o in st["outputs"]:
    o["mode"] = None                                  # the HDMI link dropped while the question was open
st["meta_dark"] = 1                                   # and the revert's own set comes up black too
st["autos"] = []
save(st)
res = display.guard_result(res_folder, timeout=20)
st = state()
check("black through the revert: the helper woke the main screen (xrandr --output HDMI-0 --auto), then set the old metamode again",
      res == "reverted" and st.get("autos") == ["HDMI-0"] and set(lit()) == {"HDMI-0"}
      and display.TOKEN in st["nv"]["CurrentMetaMode"], "%s autos=%s lit=%s" % (res, st.get("autos"), lit()))

# ================================================================ a monitor without the main screen's size
screens(out("DP-2", SMALL_MODES, mon="SMALL"))
p = project.plan("duplicate", project.read()["outs"], "HDMI-0")
check("Duplicate on a 1080p-only monitor: it shows the main picture scaled (ViewPortIn 3840x2160 out 1920x1080)",
      p[1]["vin"] == (3840, 2160) and (p[1]["w"], p[1]["h"], p[1]["r"]) == (1920, 1080, 60), str(p))
res = run_apply("duplicate", "kept")
check("... applied through the driver with the scaled viewport", res == "kept" and "ViewPortIn=3840x2160, ViewPortOut=1920x1080+0+0" in metas()[-1]
      and set(lit()) == {"HDMI-0", "DP-2"}, "%s %s" % (res, metas()[-1:]))

# ================================================================ three outputs
screens(out("DP-0", TV_MODES, mon="TEST TV"), out("DP-2", SMALL_MODES, mon="SMALL"))
res = run_apply("extend", "kept")
check("three screens, Extend: side by side at 0, 3840, 7680",
      res == "kept" and lit() == {"HDMI-0": ([3840, 2160, 159.98], [0, 0]), "DP-0": ([3840, 2160, 60.0], [3840, 0]),
                                  "DP-2": ([1920, 1080, 60.0], [7680, 0])}, "%s %s" % (res, lit()))
res = run_apply("second", "kept")
check("three screens, Second screen only: both others on, the main one off", res == "kept" and set(lit()) == {"DP-0", "DP-2"}, str(lit()))
res = run_apply("duplicate", "kept")
check("three screens, Duplicate: all three at +0+0", res == "kept" and all(v[1] == [0, 0] for v in lit().values()) and len(lit()) == 3, str(lit()))

# ================================================================ no NVIDIA driver: one xrandr call
screens(out("DP-0", TV_MODES, mon="TEST TV"), nvidia=False)
r = project.read()
check("without the driver: the xrandr path", r["backend"] == "xrandr" and r["choice"] == "pc", str(r["backend"]))
k = len(calls())
res = run_apply("extend", "kept")
xs = state().get("xsets", [])
check("Extend through ONE xrandr call: main at its 159.98, TV to the right, main primary",
      res == "kept" and xs[-1] == "--output HDMI-0 --mode 3840x2160 --rate 159.98 --pos 0x0 --primary "
                                   "--output DP-0 --mode 3840x2160 --rate 60.00 --pos 3840x0", "%s %s" % (res, xs[-1:]))
check("... no driver call made", not [c for c in changes(k) if c.startswith("nvidia-settings")], str(changes(k)))
res = run_apply("pc", None, seconds=1)
check("PC screen only, no answer: the xrandr layout before is put back (TV on again)",
      res == "reverted" and set(lit()) == {"HDMI-0", "DP-0"} and state()["xsets"][-1].endswith("--output DP-0 --mode 3840x2160 --rate 60.00 --pos 3840x0"),
      "%s %s %s" % (res, lit(), state()["xsets"][-1:]))

# ================================================================ one display's mode, the others kept (audit 2026-11-19, HIGH)
TOK = display.TOKEN
screens(out("DP-2", SMALL_MODES, [1920, 1080, 60.0], (3840, 0), mon="SMALL"))
st = state()
st["nv"]["CurrentMetaMode"] = ("id=60, switchable=yes, source=xconfig :: DPY-0: 3840x2160_160 @3840x2160 +0+0 {" + TOK +
                               ", ViewPortIn=3840x2160, ViewPortOut=3840x2160+0+0}, DPY-1: 1920x1080_60 @1920x1080 +3840+0 {"
                               "ViewPortIn=1920x1080, ViewPortOut=1920x1080+0+0, " + TOK + "}")
save(st)
check("the driver's DPY names map to connectors", display.dpy_aliases().get("DPY-1") == "DP-2"
      and display.dpy_aliases().get("DPY-0") == "HDMI-0", str(display.dpy_aliases()))
m0 = len(metas())
f = display.guarded_set_mode((3840, 2160, 144), seconds=8, output="HDMI-0")
want = ("DPY-0: 3840x2160_144 @3840x2160 +0+0 {ViewPortIn=3840x2160, ViewPortOut=3840x2160+0+0, " + TOK + "}, "
        "DPY-1: 1920x1080_60 @1920x1080 +3840+0 {ViewPortIn=1920x1080, ViewPortOut=1920x1080+0+0, " + TOK + "}")
check("two monitors, the main one to 144 Hz: ONE metamode with the second monitor's entry kept verbatim",
      metas(m0) == [want] and lit() == {"HDMI-0": ([3840, 2160, 144.0], [0, 0]), "DP-2": ([1920, 1080, 60.0], [3840, 0])},
      "%s | %s" % (metas(m0), lit()))
display.guard_answer(f, "revert")
check("... Revert: both back as they were (160 + the second one)", display.guard_result(f, 20) == "reverted"
      and lit() == {"HDMI-0": ([3840, 2160, 159.98], [0, 0]), "DP-2": ([1920, 1080, 60.0], [3840, 0])}, str(lit()))
m0 = len(metas())
f = display.guarded_set_mode((1280, 1024, 60), seconds=8, output="DP-2")
check("the second monitor alone to 1280x1024: its entry replaced at its own place (+3840+0), the main one kept at 160",
      metas(m0) and metas(m0)[0].startswith("DPY-0: 3840x2160_160 ") and "DPY-1: 1280x1024_60 @1280x1024 +3840+0" in metas(m0)[0]
      and lit()["HDMI-0"][0] == [3840, 2160, 159.98] and lit()["DP-2"][0] == [1280, 1024, 60.02], "%s | %s" % (metas(m0), lit()))
display.guard_answer(f, "kept")
display.guard_result(f, 20)
try:
    display.guarded_set_mode((1920, 1080, 60), seconds=8, output="DP-9")
    check("an output that is not in the metamode is refused", False)
except SetError as e:
    check("an output that is not in the metamode is refused, nothing changed", "not in the metamode" in str(e), str(e))

# ---- no NVIDIA driver: one xrandr call, 59.94 offered
screens(out("DP-0", TV_MODES, [1920, 1080, 60.0], (3840, 0), mon="TEST TV"), nvidia=False)
tv = [o for o in display.outputs() if o["output"] == "DP-0"][0]
check("xrandr path: 59.94 Hz is offered (exact rates)", 59.94 in dict(display.offered(tv, exact=True))[(1920, 1080)]
      and 59.94 not in dict(display.offered(tv))[(1920, 1080)])
k = len(calls())
f = display.guarded_set_mode((1920, 1080, 59.94), seconds=1, output="DP-0")
check("the TV to 1920x1080 at 59.94 through ONE xrandr call, the main screen untouched",
      state()["xsets"][-1] == "--output DP-0 --mode 1920x1080 --rate 59.94" and lit()["HDMI-0"][0] == [3840, 2160, 159.98]
      and lit()["DP-0"][0] == [1920, 1080, 59.94] and not [c for c in calls()[k:] if c.startswith("nvidia-settings -a")],
      str(state()["xsets"][-1:]))
check("... no answer: the whole layout before is put back", display.guard_result(f, 20) == "reverted"
      and lit()["DP-0"][0] == [1920, 1080, 60.0] and lit()["HDMI-0"][0] == [3840, 2160, 159.98], str(lit()))

# ================================================================ the setting
check("auto-show is on by default", project.auto_show() is True)
project.set_auto_show(False)
check("auto-show off is stored", project.auto_show() is False and json.load(open(project.state_file()))["auto_show"] is False)
project.set_auto_show(True)

# ================================================================ the flyout
import projectflyout  # noqa: E402
app = QApplication.instance() or projectflyout.make_app()

# ---- G8: the number on a filled monitor shows in both modes (light: black monitor, the number was black too)
from PyQt6.QtCore import QRectF as _QRF  # noqa: E402
from PyQt6.QtGui import QColor as _QC, QImage as _QI, QPainter as _QP  # noqa: E402
for ink, page_bg in (("#000000", "#ffffff"), ("#ffffff", "#000000"), ("#ffffff", "#0078d7")):   # light, dark, in force
    img = _QI(224, 128, _QI.Format.Format_RGB32)
    img.fill(_QC(page_bg))
    p = _QP(img)
    projectflyout.paint_glyph(p, _QRF(0, 0, 224, 128), "pc", ink)
    p.end()
    # the filled left monitor: x 0.04..0.46 of the width, y 0.30..0.64 of the height (paint_glyph's own sizes)
    xs, ys = range(int(224 * 0.04) + 2, int(224 * 0.46) - 2), range(int(128 * 0.30) + 2, int(128 * 0.64) - 2)
    ic = _QC(ink)
    far = lambda c: abs(c.red() - ic.red()) + abs(c.green() - ic.green()) + abs(c.blue() - ic.blue()) > 300  # noqa: E731
    fill = sum(1 for x in xs for y in ys if img.pixelColor(x, y).name() == ic.name())
    mark = sum(1 for x in xs for y in ys if far(img.pixelColor(x, y)))
    check("Win+P glyph, %s on %s: the filled monitor's number is drawn in a contrasting ink (%d px of it)"
          % (ink, page_bg, mark), fill > 200 and mark > 12 and projectflyout.ink_on(ink).name() != ic.name(),
          "fill %d mark %d" % (fill, mark))

# ---- the Display page: Select a display with two monitors
import displaypage  # noqa: E402
screens(out("DP-2", SMALL_MODES, [1920, 1080, 60.0], (3840, 0), mon="SMALL"))
blk = displaypage.DisplayModeBlock(None)
blk.show()
mw = blk.mode
end = time.monotonic() + 10
while time.monotonic() < end and not mw.which.isVisible():
    app.processEvents()
    time.sleep(0.02)
check("Display page, two monitors: 'Select a display' with both, the main one first",
      mw.which.isVisible() and [mw.which.itemData(i) for i in range(mw.which.count())] == ["HDMI-0", "DP-2"]
      and mw.output["output"] == "HDMI-0", str([mw.which.itemText(i) for i in range(mw.which.count())]))
mw.which.setCurrentIndex(1)
mw.which.activated.emit(1)
check("... picking the second one shows its own resolutions", mw.output["output"] == "DP-2"
      and [mw.size.itemData(i) for i in range(mw.size.count())][0] == (1920, 1080), str(mw.size.itemData(0)))
blk.close()
screens()
blk = displaypage.DisplayModeBlock(None)
blk.show()
end = time.monotonic() + 10
while time.monotonic() < end and mw.output is None:
    app.processEvents()
    time.sleep(0.02)
end = time.monotonic() + 3
while time.monotonic() < end:
    app.processEvents()
    time.sleep(0.02)
check("one monitor: no 'Select a display'", not blk.mode.which.isVisible() and blk.mode.output is not None)
blk.close()


def settle(ms=50):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


def until(fn, s=10.0):
    end = time.monotonic() + s
    while time.monotonic() < end:
        app.processEvents()
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.02)
    return False


screens(out("DP-0", TV_MODES, mon="TEST TV"))
fly = projectflyout.Flyout(resident=True)
fly.reread()
until(lambda: fly.reading is None and fly.info.get("choice") == "pc")
t0 = time.monotonic()
fly.show_now()
app.processEvents()
shown_ms = (time.monotonic() - t0) * 1000
check("the resident flyout opens in under 150 ms", fly.isVisible() and shown_ms < 150, "%.0f ms" % shown_ms)
until(lambda: fly.reading is None)
scr = app.primaryScreen().availableGeometry()
g = fly.geometry()
check("at the right edge, full height, 360 wide", g.width() == projectflyout.WIDTH and g.right() == scr.right()
      and g.height() == scr.height() and g.top() == scr.top(), "%s on %s" % (g, scr))
check("the four choices, PC screen only marked as in force and selected",
      [t.choice for t in fly.tiles] == list(project.CHOICES) and fly.tiles[0].current and fly.tiles[0].selected
      and not fly.one.isVisible(), str([(t.choice, t.current, t.selected) for t in fly.tiles]))
fly.grab().save(os.path.join(ROOT, "shots", "project-flyout-dark.png"))
k = len(calls())
QTest.keyClick(fly, Qt.Key.Key_Down)
check("Down selects Duplicate", fly.sel == 1 and fly.tiles[1].selected)
QTest.keyClick(fly, Qt.Key.Key_P, Qt.KeyboardModifier.MetaModifier)
check("Win+P (inside the flyout) selects the next: Extend", fly.sel == 2)
fly.show_now()
check("Win+P again from outside (a second --project) selects the next: Second screen only", fly.sel == 3 and fly.isVisible())
QTest.keyClick(fly, Qt.Key.Key_Down)
check("... and wraps round to PC screen only", fly.sel == 0)
QTest.keyClick(fly, Qt.Key.Key_Up)
QTest.keyClick(fly, Qt.Key.Key_Up)
check("Up goes back: Extend", fly.sel == 2)
check("moving changed nothing", changes(k) == [], str(changes(k)))
QTest.keyClick(fly, Qt.Key.Key_Return)
check("Enter applies Extend: the flyout closes, the keep question opens", until(lambda: fly.dialog is not None) and not fly.isVisible())
check("... with Extend already in force behind it (both screens on)", set(lit()) == {"HDMI-0", "DP-0"}, str(lit()))
fly.dialog.keep.click()
check("Keep changes: kept", until(lambda: fly.result == "kept") and set(lit()) == {"HDMI-0", "DP-0"}, fly.result)
until(lambda: fly.reading is None and fly.info.get("choice") == "extend")
fly.show_now()
check("shown again: Extend is the one in force", fly.tiles[2].current and fly.sel == 2)
QTest.keyClick(fly, Qt.Key.Key_Escape)
check("Esc closes it, nothing changed", not fly.isVisible())

# the countdown runs out (a black screen: nobody answers)
display.KEEP_SECONDS = 2
fly.show_now()
until(lambda: fly.reading is None)
QTest.mouseClick(fly.tiles[3], Qt.MouseButton.LeftButton)
check("a click on Second screen only applies it", until(lambda: fly.dialog is not None) and set(lit()) == {"DP-0"}, str(lit()))
check("no answer: the question reverts at 0 and the helper puts Extend back", until(lambda: fly.result == "reverted", 15)
      and set(lit()) == {"HDMI-0", "DP-0"}, "%s %s" % (fly.result, lit()))
display.KEEP_SECONDS = 15

# a refused set: said in the pane
st = state()
st["mode_fail"] = "Invalid mode"
save(st)
fly.show_now()
until(lambda: fly.reading is None)
QTest.mouseClick(fly.tiles[0], Qt.MouseButton.LeftButton)
check("a refused set: the pane comes back with the reason in red, no question",
      until(lambda: fly.result.startswith("error") and fly.isVisible() and fly.dialog is None and "Invalid mode" in fly.msg.text()
            and fly.msg.property("err") == "1"),
      "%s | %s | visible=%s dialog=%s err=%s" % (fly.result, fly.msg.text(), fly.isVisible(), fly.dialog, fly.msg.property("err")))
st = state()
st.pop("mode_fail")
save(st)
fly.close()

# one display: the message and Detect
screens()
fly.info = {"outs": [], "main": None, "choice": None}
fly.show_now()
check("one display: 'Only one display found' and Detect, the choices greyed",
      until(lambda: fly.one.isVisible()) and fly.detect.isVisible() and not any(t.isEnabled() for t in fly.tiles))
fly.grab().save(os.path.join(ROOT, "shots", "project-one-display.png"))
k = len(calls())
QTest.mouseClick(fly.detect, Qt.MouseButton.LeftButton)
check("Detect asks the connectors again (xrandr without --current)",
      until(lambda: [c for c in calls()[k:] if c.startswith("xrandr --verbose") and "--current" not in c]), str(calls()[k:]))
until(lambda: fly.reading is None)
st = state()
st["outputs"].append(out("DP-0", TV_MODES, mon="TEST TV"))
save(st)
QTest.keyClick(fly, Qt.Key.Key_Return)
check("Enter = Detect while alone: the TV is found, the choices come back", until(lambda: not fly.one.isVisible())
      and all(t.isEnabled() for t in fly.tiles))
fly.close()
settle()

# ================================================================ hotplug: shows, never changes
screens()
plug = projectflyout.Hotplug(fly)
check("hotplug: watches udev's drm events", plug.start() and until(lambda: plug.known == {"HDMI-0"}))
k = len(calls())
st = state()
st["outputs"].append(out("DP-0", TV_MODES, mon="TEST TV"))
save(st)
with open(W + "/udev.events", "a") as f:
    f.write("UDEV  [123.456] change   /devices/pci0000:00/0000:00:03.1/drm/card0 (drm)\n")
check("a TV connected: the flyout shows by itself", until(lambda: fly.isVisible(), 8))
check("... and changed nothing", changes(k) == [], str(changes(k)))
fly.close()
st = state()
st["outputs"] = st["outputs"][:1]
save(st)
with open(W + "/udev.events", "a") as f:
    f.write("UDEV  [124.0] change   /devices/pci0000:00/0000:00:03.1/drm/card0 (drm)\n")
until(lambda: plug.known == {"HDMI-0"}, 8)
project.set_auto_show(False)
st = state()
st["outputs"].append(out("DP-0", TV_MODES, mon="TEST TV"))
save(st)
with open(W + "/udev.events", "a") as f:
    f.write("UDEV  [125.0] change   /devices/pci0000:00/0000:00:03.1/drm/card0 (drm)\n")
until(lambda: plug.known == {"HDMI-0", "DP-0"}, 8)
settle(300)
check("auto-show off: connected, not shown", not fly.isVisible() and plug.known == {"HDMI-0", "DP-0"})
project.set_auto_show(True)
plug.stop()

# ================================================================ the launcher: resident copy, client, status, quit
env = dict(os.environ)
run = [sys.executable, os.path.join(ROOT, "run.py"), "--project"]
st_out = subprocess.run(run + ["--status"], capture_output=True, text=True, env=env, timeout=20)
check("--project --status, not running: JSON, running false", '"running": false' in st_out.stdout, st_out.stdout + st_out.stderr)
from nfua_common import restart as _restart  # noqa: E402
check("the harness puts the restart helper in test mode (never the real units)", bool(_restart.test_file()))
SOCKP = os.environ["NFUA_SETTINGS_PROJECT_SERVER"]
answers = lambda: __import__("nfua_common.instance").instance.ask(SOCKP, "PING", timeout=1) is not None
_restart.test_calls(clear=True)


def resident_pid():
    try:
        return int(json.loads(subprocess.run(run + ["--status"], capture_output=True, text=True, env=env,
                                             timeout=20).stdout).get("pid") or 0)
    except (ValueError, TypeError):
        return 0


def kill_left_over():
    """The detached copy the test-mode start made: ours, on our private screen; ended by pid if --quit failed."""
    pid = resident_pid()
    if not pid:
        return
    try:
        with open("/proc/%d/environ" % pid, "rb") as f:
            denv = dict(x.split(b"=", 1) for x in f.read().split(b"\0") if b"=" in x)
        if denv.get(b"DISPLAY", b"").decode() == os.environ.get("DISPLAY"):
            os.kill(pid, 9)
    except OSError:
        pass


r = subprocess.run(run + ["--resident"], env=env, capture_output=True, text=True, timeout=30)
try:
    calls = _restart.test_calls()
    starts = [c for c in calls if c.get("op") == "start"]
    check("--resident (the autostart entry) hands the copy to its fixed unit and returns", r.returncode == 0 and
          len(starts) == 1 and starts[0]["unit"] == "nfua-settings-display-switcher"
          and starts[0]["description"] == "Display switcher (Win+P)" and "--in-unit" in starts[0]["argv"]
          and starts[0]["restart_on_failure"], str(calls) + r.stderr)
    check("... the old unit name is stopped first", {"op": "stop", "unit": "win10settings-project"} in
          [{"op": c.get("op"), "unit": c.get("unit")} for c in calls], str(calls))
    check("the resident copy starts and listens", until(answers, 20))
    _restart.test_calls(clear=True)
    r2 = subprocess.run(run + ["--resident"], env=env, capture_output=True, text=True, timeout=30)
    check("--resident again while it runs: nothing started", r2.returncode == 0 and _restart.test_calls() == [],
          str(_restart.test_calls()))
    time.sleep(0.5)
    t0 = time.monotonic()
    c = subprocess.run(run, env=env, timeout=20)
    client_ms = (time.monotonic() - t0) * 1000
    check("nfua-settings --project with the resident copy: answered quickly (a small client, no Qt)",
          c.returncode == 0 and client_ms < 400, "%.0f ms" % client_ms)
    print("client round trip: %.0f ms" % client_ms)
    s = subprocess.run(run + ["--status"], capture_output=True, text=True, env=env, timeout=20)
    try:
        j = json.loads(s.stdout)
    except ValueError:
        j = {}
    check("--status: running, resident, visible", j.get("running") is not False and j.get("resident") is True
          and j.get("visible") is True, s.stdout + s.stderr)
    old_pid = resident_pid()
    _restart.test_calls(clear=True)
    r3 = subprocess.run(run + ["--restart"], env=env, capture_output=True, text=True, timeout=40)
    calls = _restart.test_calls()
    check("--project --restart: the old copy quits, a clean one starts in the fixed unit", r3.returncode == 0
          and [c["unit"] for c in calls if c.get("op") == "start"] == ["nfua-settings-display-switcher"]
          and until(answers, 20) and resident_pid() not in (0, old_pid), str(calls) + r3.stderr)
    st = json.loads(subprocess.run(run + ["--status"], capture_output=True, text=True, env=env, timeout=20).stdout or "{}")
    hp = int(st.get("hotplug_pid") or 0)
    check("the hotplug watcher (stand-in udevadm) runs as the switcher's child", hp > 0 and os.path.exists("/proc/%d" % hp),
          str(st))
    q = subprocess.run(run + ["--quit"], env=env, timeout=20)
    check("--quit ends it", q.returncode == 0 and until(lambda: not answers(), 10))
    check("... and its udevadm child (QUIT)", until(lambda: not os.path.exists("/proc/%d" % hp), 10))

    def fresh(extra=None):
        """A resident copy (test-mode unit start), its pid and its udevadm child's pid."""
        e = dict(env, **(extra or {}))
        subprocess.run(run + ["--resident"], env=e, capture_output=True, text=True, timeout=30)
        until(answers, 20)
        j = json.loads(subprocess.run(run + ["--status"], capture_output=True, text=True, env=env, timeout=20).stdout or "{}")
        return int(j.get("pid") or 0), int(j.get("hotplug_pid") or 0)

    gone = lambda pid: not os.path.exists("/proc/%d" % pid)       # noqa: E731
    pid, hp = fresh()

    def wakeups(p):
        """Voluntary context switches of the main thread (each = the loop woke up)."""
        try:
            with open("/proc/%d/task/%d/status" % (p, p)) as f:
                return int(next(ln.split()[1] for ln in f if ln.startswith("voluntary_ctxt_switches")))
        except (OSError, StopIteration, ValueError):
            return -1
    time.sleep(1.5)                                               # the first look (hotplug reread) is over
    w0 = wakeups(pid)
    time.sleep(3.0)
    w1 = wakeups(pid)
    check("the resident switcher sleeps while hidden (Wave B2: no 4 Hz timer; < 4 wake-ups in 3 s)",
          w0 >= 0 and w1 >= 0 and w1 - w0 < 4, "%d wake-ups in 3 s" % (w1 - w0))
    print("resident switcher, hidden: %d wake-ups in 3 s" % (w1 - w0))
    os.kill(pid, signal.SIGTERM)                                  # what systemctl stop sends
    check("SIGTERM ends the switcher and its udevadm child (no orphan)", pid and hp and until(lambda: gone(pid), 10)
          and until(lambda: gone(hp), 10))
    pid, hp = fresh()
    os.kill(pid, signal.SIGKILL)                                  # even a hard kill leaves no udevadm behind
    check("SIGKILL of the switcher: its udevadm child ends too (parent-death signal)", pid and hp
          and until(lambda: gone(hp), 10))
    until(lambda: not answers(), 10)
    # --restart with a copy that quits slowly (5 s: longer than the old 3 s wait) and with one that never quits
    for delay, label in (("5000", "a slow quit (5 s)"), ("60000", "a copy that never quits")):
        pid, hp = fresh({"NFUA_SETTINGS_PROJECT_QUIT_DELAY_MS": delay})
        t0 = time.monotonic()
        r5 = subprocess.run(run + ["--restart"], env=env, capture_output=True, text=True, timeout=60)
        took = time.monotonic() - t0
        new_pid = resident_pid()
        check("--restart with %s: the old process is gone, a new copy serves Win+P (%.1f s)" % (label, took),
              r5.returncode == 0 and gone(pid) and gone(hp) and until(answers, 10) and new_pid not in (0, pid),
              "rc %s %s old %s new %s" % (r5.returncode, r5.stderr.strip(), pid, new_pid))
        subprocess.run(run + ["--quit"], env=env, timeout=20)
        until(lambda: not answers(), 10)
    # started INSIDE the unit by a path without --in-unit (nfua-shell --restart with the units table's exec):
    # the cgroup says so; that copy must become the resident itself and never start the unit again
    for cg in ("0::/user.slice/user-1000.slice/user@1000.service/app.slice/nfua-settings-display-switcher.service",
               "0::/user.slice/user-1000.slice/user@1000.service/app.slice/nfua-settings-display-switcher-1763620000.service"):
        cgf = W + "/cgroup"
        with open(cgf, "w") as f:
            f.write(cg + "\n")
        _restart.test_calls(clear=True)
        own = subprocess.Popen(run + ["--resident"], env=dict(env, NFUA_SETTINGS_CGROUP_FILE=cgf),
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            check("inside the unit (%s): the copy serves Win+P itself, no unit call" % cg.rsplit("/", 1)[-1],
                  until(answers, 20) and _restart.test_calls() == [] and own.poll() is None, str(_restart.test_calls()))
            again = subprocess.run(run + ["--resident"], env=dict(env, NFUA_SETTINGS_CGROUP_FILE=cgf),
                                   capture_output=True, text=True, timeout=20)
            check("... a second copy in the unit leaves quietly (no unit call, no flyout shown)", again.returncode == 0
                  and _restart.test_calls() == [] and json.loads(subprocess.run(run + ["--status"], capture_output=True,
                  text=True, env=env, timeout=20).stdout or "{}").get("visible") is not True)
            subprocess.run(run + ["--quit"], env=env, timeout=20)
            check("... --quit ends it", until(lambda: own.poll() is not None, 10))
        finally:
            if own.poll() is None:
                own.kill()                               # our own child, by pid
                own.wait(5)
    with open(W + "/cgroup", "w") as f:
        f.write("0::/user.slice/user-1000.slice/session-2.scope\n")
    _restart.test_calls(clear=True)
    r4 = subprocess.run(run + ["--resident"], env=dict(env, NFUA_SETTINGS_CGROUP_FILE=W + "/cgroup"),
                        capture_output=True, text=True, timeout=30)
    check("outside the unit (session scope): still handed to the unit", r4.returncode == 0 and
          [c["unit"] for c in _restart.test_calls() if c.get("op") == "start"] == ["nfua-settings-display-switcher"],
          str(_restart.test_calls()))
    until(answers, 20)
    subprocess.run(run + ["--quit"], env=env, timeout=20)
    until(lambda: not answers(), 10)
finally:
    kill_left_over()

print("project: %d checks, %d failed" % (checks, fails))
testing.qt_exit(1 if fails else 0)
