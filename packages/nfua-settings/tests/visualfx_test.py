#!/usr/bin/env python3
"""Personalisation > Visual effects on a private screen with a sandbox HOME (run by tests/all.sh).

xfwm4's keys live in the stand-in xfconf-query (tests/fakedisplay.py, $W/display.json): the real
xfconf, compositor and window manager are never read or changed here (display.tool() refuses a
tool outside the sandbox under the harness, checked first; the private D-Bus has no real xfconfd).
"""
import json
import os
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
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
import fixtures  # noqa: E402
fixtures.seed(W)
st = json.loads(json.dumps(fixtures.DISPLAY))
st["xfconf"].update({"xfwm4 /general/move_opacity": "100", "xfwm4 /general/resize_opacity": "100",
                     "xfwm4 /general/inactive_opacity": "100", "xfwm4 /general/frame_opacity": "100",
                     "xfwm4 /general/box_move": "false", "xfwm4 /general/box_resize": "false"})
fixtures.seed_display(W, st)
from PyQt6.QtTest import QTest  # noqa: E402
import app as appmod  # noqa: E402
import display  # noqa: E402
import pages  # noqa: E402
import visualfx  # noqa: E402
from model import SetError  # noqa: E402
import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def xf():
    with open(W + "/display.json") as f:
        return json.load(f)["xfconf"]


def calls():
    try:
        return open(os.environ["NFUA_SETTINGS_CALLS"]).read().splitlines()
    except OSError:
        return []


check("fence: the stand-in xfconf-query is the one used", display.tool("xfconf-query") == W + "/bin/xfconf-query",
      str(display.tool("xfconf-query")))
qapp = appmod.make_app()
reg = pages.registry()
win = appmod.SettingsWindow(reg)
win.resize(1130, 900)
win.show()
QTest.qWaitForWindowExposed(win)
for name in ("visual-effects", "visualeffects", "performance-options", "ms-settings:easeofaccess-visualeffects"):
    check("page name %s" % name, reg.find(name) is not None and reg.find(name).id == "visual-effects")
k0 = len(calls())
win.open_page("visual-effects")
QTest.qWait(200)
W_ = win.widget_for
check("opening the page changes nothing", not [c for c in calls()[k0:] if " -s " in " %s " % c], str(calls()[k0:]))
from PyQt6.QtWidgets import QLabel  # noqa: E402
check("M-196 casual compositor switch and F12 note hidden on visual-effects",
      W_("vfx.compositor") is None and W_("vfx.compositor-note") is None)
check("M-176 no F12 copy anywhere on visual-effects",
      not any("F12" in l.text() for l in win.page_scroll.widget().findChildren(QLabel)))
sl = {w: W_("vfx." + w) for w in ("move", "resize", "inactive", "frame")}
check("four transparency sliders at 0 % (opacity 100)", all(v and v.control.objectName() == "numslider" and v.control.value() == 0
                                                          and v.control.maximum() == 80 for v in sl.values()))
import look  # noqa: E402
check("... each in the Settings slider look (accent handle, thin groove; Wave B2), both modes",
      all("QSlider::handle:horizontal" in v.control.styleSheet() and look.K["s_accent"] in v.control.styleSheet()
          for v in sl.values()), sl["move"].control.styleSheet()[:120])
check("show contents while dragging / resizing: on (box_move / box_resize false)",
      W_("vfx.drag").control.isChecked() and W_("vfx.resize-contents").control.isChecked())
g = W_("vfx.glass")
gn = W_("vfx.glass-note").findChild(QLabel) if W_("vfx.glass-note") else None
check("compositor off: transparency and glass hidden, one line says why",
      not sl["move"].isVisibleTo(win) and not g.isVisibleTo(win) and gn is not None and gn.isVisibleTo(win)
      and "while the compositor is on" in gn.text())
win.grab().save(os.path.join(ROOT, "shots", "visual-effects-dark.png"))

# enabling compositor via backend helper exposes transparency and glass controls
display.compositor_set(True)
check("compositor on via backend → use_compositing true", xf()["xfwm4 /general/use_compositing"] == "true")
win.refresh()
QTest.qWait(150)
sl = {w: W_("vfx." + w) for w in ("move", "resize", "inactive", "frame")}
g = W_("vfx.glass")
check("... transparency and glass show on refresh, the line hides", sl["move"].isVisibleTo(win) and g.isVisibleTo(win)
      and g.control.isEnabled() and not g.control.isChecked() and not W_("vfx.glass-note").isVisibleTo(win))
s = sl["move"].control
s.setValue(30)
for _ in range(40):
    QTest.qWait(50)
    if xf().get("xfwm4 /general/move_opacity") == "70":
        break
check("moving windows 30 % transparent → move_opacity 70 (one write after the keys stop)",
      xf()["xfwm4 /general/move_opacity"] == "70"
      and len([c for c in calls() if "-p /general/move_opacity" in c and " -s " in c]) == 1, str(xf()))
sl["inactive"].control.setValue(15)
QTest.qWait(800)
check("inactive windows 15 % → inactive_opacity 85", xf()["xfwm4 /general/inactive_opacity"] == "85")
W_("vfx.drag").control.click()
QTest.qWait(400)
check("contents while dragging off → box_move true (outline)", xf()["xfwm4 /general/box_move"] == "true")
# glass frames: frame_opacity 85 / 100, in step with the frames slider
g.control.click()
QTest.qWait(400)
check("Glass on → frame_opacity 85, the frames slider follows (15 %)", xf()["xfwm4 /general/frame_opacity"] == "85"
      and sl["frame"].control.value() == 15 and "15" in sl["frame"].slider_value.text(), str(sl["frame"].control.value()))
sl["frame"].control.setValue(0)
QTest.qWait(800)
check("frames slider to 0 % → frame_opacity 100, the glass switch follows (off)", xf()["xfwm4 /general/frame_opacity"] == "100"
      and not g.control.isChecked())
sl["frame"].control.setValue(40)
QTest.qWait(800)
check("frames slider to 40 % → glass shows on, its own value kept (60)", xf()["xfwm4 /general/frame_opacity"] == "60"
      and g.control.isChecked())
visualfx.set_glass(True)
check("glass on while already see-through: the slider's value stays", xf()["xfwm4 /general/frame_opacity"] == "60")
g.control.click()
QTest.qWait(400)
check("Glass off → solid (100), slider back to 0", xf()["xfwm4 /general/frame_opacity"] == "100" and sl["frame"].control.value() == 0)
try:
    visualfx.set_transparency("frame", 95)
    check("95 % refused (a window could vanish)", False)
except SetError as e:
    check("95 % refused (a window could vanish)", "0 to 80" in str(e))
check("frames untouched by the refusal", xf()["xfwm4 /general/frame_opacity"] == "100")
check("every write went to xfwm4's own keys through the stand-in",
      all(c.startswith("xfconf-query -c xfwm4 -p /general/") for c in calls() if c.startswith("xfconf-query") and " -s " in c))
check("G-SYNC / driver never asked", not [c for c in calls() if c.startswith(("gsync", "nvidia-settings -a"))])
win.close()
print("visualfx: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
testing.qt_exit(1 if fails else 0, threads=appmod.page_workers())
