"""The main window reopens at its last place and size (nfua_common.qt.winstate.remember, key "main" in
the fake HOME's ~/.config/nfua-cleanup/windows.json): the first open lies inside the work area; moved
and resized, closed and opened again it comes back at the same rectangle; a stored place off every
screen comes back inside the work area. Hidden screen (nfua_hidden, a real window manager) on the fake
world of tests/fixture.py; the window is built by ui.open_window after a scan of the fake drive."""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import require_harness    # noqa: E402
require_harness()
from nfua_common import testing                    # noqa: E402
from nfua_common.testing.check import Checks       # noqa: E402

import fixture                                     # noqa: E402

t = Checks("place")
W = tempfile.mkdtemp(prefix="nfua-cleanup-place-")
fx = fixture.build(W)
for k, v in fx.env(NFUA_CLEANUP_NO_MODAL="1", NFUA_CLEANUP_BUS_ADDRESS="unix:path=%s/no-bus" % W).items():
    os.environ[k] = v
for k in [k for k in os.environ if k.startswith("XDG_CACHE") or k in ("XDG_DATA_HOME", "XDG_STATE_HOME")]:
    del os.environ[k]

from PyQt6.QtGui import QGuiApplication              # noqa: E402
from nfua_common import config                       # noqa: E402
from nfua_cleanup import base                        # noqa: E402
from nfua_cleanup.ui import app as ui                # noqa: E402

qapp = ui.build()
app = ui.App(qapp, base.Ctx.for_user(), confirm=lambda dlg: False, launch=lambda argv: None)
PATH = config.path("nfua-cleanup", "windows.json")
t.ok(PATH.startswith((fx.home + os.sep, os.environ["W"] + os.sep)), "the place file is in a sandbox HOME", PATH)


def spin(sec, cond=lambda: False):
    end = time.time() + sec
    while time.time() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    qapp.processEvents()
    return cond()


def rect(w):
    return (w.x(), w.y(), w.width(), w.height())


def inside(w):
    a = (w.screen() or QGuiApplication.primaryScreen()).availableGeometry()
    fr = w.frameGeometry()
    return a.contains(fr.topLeft()) and fr.right() <= a.right() + 1 and fr.bottom() <= a.bottom() + 1


d = app.pick_drive()
reports = []
app.start_scan(d, then=reports.append)
t.ok(spin(30, lambda: bool(reports)), "the scan of the fake drive ends")
rep = reports[0]

w = ui.open_window(app, rep)
w.show()
spin(0.5)
t.ok(inside(w), "first open: inside the work area", rect(w))
w.resize(w.width() + 40, w.height() + 30)
w.move(w.x() + 60, w.y() + 40)
spin(0.5)
want = rect(w)
w.close()
spin(0.3)
saved = json.load(open(PATH)).get("main", {})
t.eq((saved.get("x"), saved.get("y"), saved.get("w"), saved.get("h")), want, "close saves the place and size")
w2 = ui.open_window(app, rep)
w2.show()
spin(0.5)
t.eq(rect(w2), want, "opened again: the same place and size")
w2.close()
spin(0.3)
with open(PATH, "w") as fh:
    json.dump({"main": {"x": 20000, "y": 15000, "w": want[2], "h": want[3], "max": False}}, fh)
w3 = ui.open_window(app, rep)
w3.show()
spin(0.5)
t.ok(inside(w3), "a place off every screen comes back inside the work area", rect(w3))
w3.close()
spin(0.3)
testing.qt_exit(t, threads=app.threads)
