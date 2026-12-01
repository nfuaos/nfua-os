"""System Properties and a sub-dialog opened on its own (--env) reopen at their last place and
size (nfua_common.qt.winstate.remember, keys "main" and "env" in the sandbox's
~/.config/nfua/sysprop/windows.json): the first open lies inside the work area; moved (and the
resizable one resized), closed and opened again each comes back at the same rectangle; a stored
place off every screen comes back inside the work area. Hidden screen with the stand-ins of
guienv.py (as gui_test.py)."""

import json
import os
import sys
import time

import guienv

from nfua_common import scale
scale.qt_scaling_off("nfua-sysprop")
from PyQt6.QtCore import QEventLoop, QTimer                            # noqa: E402
from PyQt6.QtGui import QGuiApplication                                # noqa: E402
from PyQt6.QtWidgets import QApplication                               # noqa: E402

from nfua_common import config                                         # noqa: E402
from nfua_common.testing.check import Checks                          # noqa: E402

import app as appmod                                                   # noqa: E402

t = Checks("place")
PATH = config.path("nfua/sysprop", "windows.json")
t.ok(PATH.startswith(os.environ["HOME"]), "the place file is in the sandbox HOME", PATH)


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return bool(cond())


def rect(w):
    return (w.x(), w.y(), w.width(), w.height())


def inside(w):
    a = (w.screen() or QGuiApplication.primaryScreen()).availableGeometry()
    fr = w.frameGeometry()
    return a.contains(fr.topLeft()) and fr.right() <= a.right() + 1 and fr.bottom() <= a.bottom() + 1


def stored(key):
    s = json.load(open(PATH)).get(key, {})
    return (s.get("x"), s.get("y"), s.get("w"), s.get("h"))


def put(key, w, h):
    data = json.load(open(PATH)) if os.path.exists(PATH) else {}
    data[key] = {"x": 20000, "y": 15000, "w": w, "h": h, "max": False}
    with open(PATH, "w") as fh:
        json.dump(data, fh)


qa, A = appmod.build(scale_factor=2.0)


def round_trip(label, key, open_fn, resize):
    w = open_fn()
    t.ok(until(lambda: w.isVisible()), "%s opens" % label)
    spin(300)
    t.ok(inside(w), "%s, first open: inside the work area" % label, rect(w))
    if resize:
        w.resize(w.width() + 40, w.height() + 30)
    w.move(w.x() + 120, w.y() + 60)
    spin(300)
    want = rect(w)
    w.reject()
    spin(300)
    t.eq(stored(key), want, "%s: closing saves the place and size" % label)
    w2 = open_fn()
    spin(300)
    t.ok(w2 is not w, "%s: a new window" % label)
    t.eq(rect(w2), want, "%s opened again: the same place and size" % label)
    w2.reject()
    spin(300)
    put(key, want[2], want[3])
    w3 = open_fn()
    spin(300)
    t.ok(inside(w3), "%s at a place off every screen comes back inside the work area" % label, rect(w3))
    w3.reject()
    spin(300)


def s_main():
    round_trip("System Properties", "main", lambda: A.open_props("name"), resize=False)   # a fixed size


def s_env():
    round_trip("Environment Variables on its own", "env", lambda: A.open_dialog("env"), resize=True)


for fn in (s_main, s_env):
    t.section(fn)
for w in QApplication.topLevelWidgets():
    w.close()
spin(200)
guienv.finish(t)
rc = t.finish()
sys.stdout.flush()
os._exit(rc)
