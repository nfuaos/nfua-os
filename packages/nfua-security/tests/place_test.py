"""The Security window reopens at its last place and size (nfua_common.qt.winstate.remember, key "main" in the
fake home's ~/.config/nfua/security/windows.json), built by the app's own build(): the first open lies inside
the work area; moved and resized, closed and opened again it comes back at the same rectangle; a stored place
off every screen comes back inside the work area. Private hidden screen (run through nfua_hidden), the fake
machine of tests/standins.py.     place_test.py"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

from nfua_security import wire   # noqa: E402,F401
from nfua_common import automation, scale, testing   # noqa: E402

testing.require_harness()
for k in automation.keys():
    del os.environ[k]
import standins   # noqa: E402

WORK = tempfile.mkdtemp(prefix="nfua-security-place-", dir=os.environ.get("W") or None)
env = standins.World(WORK).env("mixed")
env["PATH"] = env["PATH"] + ":/usr/bin:/bin"
for k in ("PATH", "NFUA_SYSROOT", "SEC_FAKE", "HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME",
          "XDG_STATE_HOME"):
    os.environ[k] = env[k]
os.environ.update(NFUA_SECURITY_TEST="1", NFUA_SECURITY_OPENED=os.path.join(WORK, "opened.jsonl"))
scale.qt_scaling_off("nfua-security")

from PyQt6.QtGui import QGuiApplication   # noqa: E402
from nfua_common import config   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
from nfua_security import CFG_APP   # noqa: E402
from nfua_security.ui import app as appmod   # noqa: E402

t = Checks("place")
PATH = config.path("nfua/" + CFG_APP, "windows.json")
t.ok(PATH.startswith(os.environ["HOME"] + os.sep) and os.path.realpath(PATH).startswith(
    os.path.realpath(WORK) + os.sep), "the place file is in the test's fake home", PATH)
qa = None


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
    global qa
    qa, w = appmod.build(scale_factor=2)
    w.show()
    pump()
    return w


w = opened()
t.ok(inside(w), "first open: inside the work area", rect(w))
w.resize(w.width() + 80, w.height() + 60)
w.move(w.x() + 240, w.y() + 120)
pump()
want = rect(w)
w.close()
pump()
saved = json.load(open(PATH)).get("main", {})
t.eq((saved.get("x"), saved.get("y"), saved.get("w"), saved.get("h")), want, "close saves the place and size")
w2 = opened()
t.eq(rect(w2), want, "opened again: the same place and size")
w2.close()
pump()
with open(PATH, "w") as fh:
    json.dump({"main": {"x": 40000, "y": 30000, "w": want[2], "h": want[3], "max": False}}, fh)
w3 = opened()
t.ok(inside(w3), "a place off every screen comes back inside the work area", rect(w3))
w3.close()
pump()
testing.qt_exit(t)
