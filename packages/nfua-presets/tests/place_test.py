"""The "Start button & wheel" window reopens at its last place and size (nfua_common.qt.winstate.remember,
key "configurator" in the fake home's ~/.config/nfua/presets/windows.json): the first open lies inside the
work area; moved and resized, closed and opened again it comes back at the same rectangle; a stored place
off every screen comes back inside the work area. Hidden screen (run through nfua_hidden), stand-ins of
tests/standins.py, the window built by the app's own app.open_configurator."""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
from nfua_presets import wire  # noqa: E402,F401
from nfua_common import automation, testing  # noqa: E402
for k in [k for k in os.environ if automation.is_marker(k)]:
    del os.environ[k]
testing.require_harness()
import standins  # noqa: E402

SANDBOX = os.environ["HOME"]
TOP = os.path.join(SANDBOX, "presets-place")
os.makedirs(TOP, exist_ok=True)
os.environ.update(standins.make(TOP))

from PyQt6.QtGui import QGuiApplication  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
from nfua_common import config  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_presets import ID  # noqa: E402
from nfua_presets.ui import app as appmod  # noqa: E402

t = Checks("place")
qa = QApplication.instance() or QApplication(sys.argv[:1])
PATH = config.path("nfua/" + ID, "windows.json")
t.ok(PATH.startswith(SANDBOX + os.sep), "the place file is in the sandbox HOME", PATH)


def pump(n=40):
    for _ in range(n):
        qa.processEvents()
        time.sleep(0.01)


def rect(w):
    return (w.x(), w.y(), w.width(), w.height())


def inside(w):
    a = (w.screen() or QGuiApplication.primaryScreen()).availableGeometry()
    fr = w.frameGeometry()
    return a.contains(fr.topLeft()) and fr.right() <= a.right() + 1 and fr.bottom() <= a.bottom() + 1


def opened():
    w = appmod.open_configurator(on_apply=lambda p: None)
    w.quiet_close = True
    w.show()
    pump()
    return w


w = opened()
t.ok(inside(w), "first open: inside the work area", rect(w))
w.resize(w.width() + 40, w.height() + 10)
w.move(w.x() + 120, w.y() - 40)        # up: the window nearly fills a 1080 px screen
pump()
want = rect(w)
w.close()
pump()
saved = json.load(open(PATH)).get("configurator", {})
t.eq((saved.get("x"), saved.get("y"), saved.get("w"), saved.get("h")), want, "close saves the place and size")
w2 = opened()
t.eq(rect(w2), want, "opened again: the same place and size")
w2.close()
pump()
with open(PATH, "w") as fh:
    json.dump({"configurator": {"x": 20000, "y": 15000, "w": want[2], "h": want[3], "max": False}}, fh)
w3 = opened()
t.ok(inside(w3), "a place off every screen comes back inside the work area", rect(w3))
w3.close()
pump()
testing.qt_exit(t, app=qa)
