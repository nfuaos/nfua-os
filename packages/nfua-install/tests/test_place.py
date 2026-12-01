"""The window reopens at its last place and size (nfua_common.qt.winstate.remember, key "main" in the
throwaway HOME's ~/.config/nfua/install/windows.json): the first open lies inside the work area;
moved and resized, closed and opened again it comes back at the same rectangle; a stored place off
every screen comes back inside the work area. Private hidden screen with a window manager
(nfua_hidden), the stand-in package world and the stand-in helper on a private bus (as test_ui.py);
nothing is installed. Run through tests/all.sh."""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
from nfua_common.testing import require_harness    # noqa: E402
require_harness()
from nfua_common import config, testing            # noqa: E402
from nfua_common.testing.check import Checks       # noqa: E402

import pwd                                         # noqa: E402
import busfix                                      # noqa: E402
import fixture                                     # noqa: E402

t = Checks("place")
W = tempfile.mkdtemp(prefix="nfua-install-place-")
fx = fixture.build(W)
fx.apply_env(NFUA_INSTALL_NO_MODAL="1")
bus = busfix.start(fx)
os.environ["NFUA_INSTALL_BUS_ADDRESS"] = bus.address

from PyQt6.QtGui import QGuiApplication             # noqa: E402
from nfua_install.ui import app as ui                # noqa: E402

qapp = ui.build()
PATH = config.path("nfua/install", "windows.json")
real_home = pwd.getpwuid(os.getuid()).pw_dir
t.ok(PATH.startswith(os.environ["HOME"] + os.sep) and os.environ["HOME"] != real_home,
     "the place file is in the throwaway HOME", PATH)
threads = []


def pump(sec=0.4):
    end = time.time() + sec
    while time.time() < end:
        qapp.processEvents()
        time.sleep(0.02)


def rect(w):
    return (w.x(), w.y(), w.width(), w.height())


def inside(w):
    a = (w.screen() or QGuiApplication.primaryScreen()).availableGeometry()
    fr = w.frameGeometry()
    return a.contains(fr.topLeft()) and fr.right() <= a.right() + 1 and fr.bottom() <= a.bottom() + 1


def open_win():
    app = ui.open_app(qapp, confirm=lambda dlg: False)
    threads.append(app)
    app.win.show()
    pump()
    return app.win


try:
    w = open_win()
    t.ok(inside(w), "first open: inside the work area", rect(w))
    w.resize(w.width() + 40, w.height() + 30)
    w.move(w.x() + 120, w.y() + 60)
    pump()
    want = rect(w)
    w.close()
    pump()
    saved = json.load(open(PATH)).get("main", {})
    t.eq((saved.get("x"), saved.get("y"), saved.get("w"), saved.get("h")), want, "close saves the place and size")
    w2 = open_win()
    t.eq(rect(w2), want, "opened again: the same place and size")
    w2.close()
    pump()
    with open(PATH, "w") as fh:
        json.dump({"main": {"x": 20000, "y": 15000, "w": want[2], "h": want[3], "max": False}}, fh)
    w3 = open_win()
    t.ok(inside(w3), "a place off every screen comes back inside the work area", rect(w3))
    w3.close()
    pump()
finally:
    bus.stop()
    fixture.remove(W)
testing.qt_exit(t, threads=[th for a in threads for th in a.threads])
