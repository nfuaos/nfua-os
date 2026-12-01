"""The Sound window and a device's Properties reopen at their last place and size
(nfua_common.qt.winstate.remember, keys "main" and "properties" in the sandbox's
~/.config/nfua/sound/windows.json): the first open lies inside the work area; moved and resized,
closed and opened again each comes back at the same rectangle; a stored place off every screen
comes back inside the work area. Hidden screen with the pactl stand-ins (as gui_test.py)."""

import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

W0 = os.environ["W"]
FAKE = os.path.join(W0, "fake-place")
BIN = subprocess.run([sys.executable, os.path.join(HERE, "tests", "fakepactl.py"), "install", FAKE],
                     stdout=subprocess.PIPE, check=True).stdout.decode().strip()
os.environ["W"] = FAKE
os.environ["NFUA_SOUND_SANDBOX"] = FAKE
os.environ["PATH"] = BIN + ":" + os.environ["PATH"]
os.environ["PULSE_SERVER"] = "unix:/nonexistent/nfua-sound-test"
os.environ["NFUA_SOUND_SERVER"] = os.path.join(W0, "sound-place.sock")
os.environ["NFUA_SOUND_RETRY_MS"] = "300"

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off("nfua-sound")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtGui import QGuiApplication   # noqa: E402

from nfua_common.testing.check import Checks   # noqa: E402
from nfua_common import config   # noqa: E402

import app   # noqa: E402

t = Checks("place")
ONB_OUT = "alsa_output.pci-0000_2d_00.4.analog-stereo"
PATH = config.path("nfua/sound", "windows.json")


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if cond():
                return True
        except Exception:
            pass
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


t.ok(PATH.startswith(os.environ["HOME"]), "the place file is in the sandbox HOME", PATH)
qa, dlg = app.build(2.0)
look, cfg = dlg.look, dlg.cfg


def s_main():
    dlg.show()
    spin(300)
    t.ok(inside(dlg), "first open: inside the work area", rect(dlg))
    dlg.resize(dlg.width() + 40, dlg.height() + 30)
    dlg.move(dlg.x() + 120, dlg.y() + 60)
    spin(300)
    want = rect(dlg)
    dlg.close()
    spin(200)
    t.eq(stored("main"), want, "close saves the place and size")
    d2 = app.open_dialog(look, cfg)
    d2.show()
    spin(300)
    t.eq(rect(d2), want, "opened again: the same place and size")
    d2.close()
    spin(200)
    put("main", want[2], want[3])
    d3 = app.open_dialog(look, cfg)
    d3.show()
    spin(300)
    t.ok(inside(d3), "a place off every screen comes back inside the work area", rect(d3))
    d3.close()
    spin(200)


def s_props():
    d = app.open_dialog(look, cfg)
    d.show()
    d.start()
    t.ok(until(lambda: d.snap is not None), "the devices are read")
    pd = d.open_props(ONB_OUT)
    t.ok(pd is not None and until(lambda: pd.isVisible()), "Properties opens")
    spin(300)
    t.ok(inside(pd), "Properties, first open: inside the work area", rect(pd))
    pd.resize(pd.width() + 40, pd.height() + 30)
    pd.move(pd.x() + 90, pd.y() + 50)
    spin(300)
    want = rect(pd)
    pd.reject()
    spin(300)
    t.eq(stored("properties"), want, "closing Properties saves its place and size")
    pd2 = d.open_props(ONB_OUT)
    spin(300)
    t.ok(pd2 is not pd, "a new Properties window")
    t.eq(rect(pd2), want, "Properties opened again: the same place and size")
    pd2.reject()
    spin(300)
    put("properties", want[2], want[3])
    pd3 = d.open_props(ONB_OUT)
    spin(300)
    t.ok(inside(pd3), "Properties at a place off every screen comes back inside the work area", rect(pd3))
    pd3.reject()
    spin(200)
    d.close()
    spin(200)


for fn in (s_main, s_props):
    t.section(fn)
rc = t.finish()
from nfua_common.qt import leave   # noqa: E402
leave.leave(rc)
