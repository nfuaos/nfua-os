"""Advanced sharing settings and a folder's Properties reopen at their last place and size
(nfua_common.qt.winstate.remember, keys "main" and "properties" in the sandbox's
~/.config/nfua/sharing/windows.json): the first open lies inside the work area; moved and
resized, closed and opened again each comes back at the same rectangle; a stored place off every
screen comes back inside the work area. Hidden screen with the sandbox of gui_test.py (private
smb.conf, stand-in tools, the service on a private bus)."""

import json
import os
import sys
import tempfile
import time

if any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for k in os.environ):          # the service's gate reads our environ
    os.execve(sys.executable, [sys.executable] + sys.argv,
              {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))})

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests"), os.path.join(HERE, "service")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

import fixture   # noqa: E402

W = tempfile.mkdtemp(prefix="nfsh-place-", dir=os.environ.get("W") or None)
HOME = os.environ["HOME"]
DOCS = os.path.join(HOME, "Documents")
os.makedirs(DOCS, exist_ok=True)
fixture.apply(fixture.setup(W))
BUS = fixture.Bus(W)
BUS.start_service(stop_pid=os.getppid())
BUS.start_firewall(allowed=False)
os.environ["NFUA_SHARING_BUS_ADDRESS"] = BUS.address
os.environ.setdefault("NFUA_SHARING_SCALE", "2")

import sharenames   # noqa: E402
sharenames.use_library()

from nfua_common import scale   # noqa: E402
scale.qt_scaling_off("nfua-sharing")

from PyQt6.QtCore import QEventLoop, QTimer   # noqa: E402
from PyQt6.QtGui import QGuiApplication   # noqa: E402

from nfua_common import config   # noqa: E402
from nfua_common.testing import qt_exit   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import app as appmod   # noqa: E402
import dialogs as D   # noqa: E402

t = Checks("place")
qapp, LOOK, CFG = appmod.build()
CTX = D.Ctx(LOOK)
PATH = config.path("nfua-sharing", sharenames.config_file("windows.json"))
# NFUA_SHARING_CONFIG (the fixture's settings file in the work folder) wins over windows.json in config.path
t.ok(PATH.startswith((HOME, os.environ["W"])) and not PATH.startswith(os.path.expanduser("~" + os.environ.get("USER", "")) + "/.config"),
     "the place file is in the sandbox (HOME or the work folder)", PATH)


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


def round_trip(label, key, open_fn):
    w = open_fn()
    w.show()
    t.ok(until(lambda: w.isVisible()), "%s opens" % label)
    spin(300)
    t.ok(inside(w), "%s, first open: inside the work area" % label, rect(w))
    w.resize(w.width() + 40, w.height() + 30)
    w.move(w.x() + 120, w.y() + 60)
    spin(300)
    want = rect(w)
    w.close()
    spin(300)
    t.eq(stored(key), want, "%s: closing saves the place and size" % label)
    w2 = open_fn()
    w2.show()
    spin(300)
    t.eq(rect(w2), want, "%s opened again: the same place and size" % label)
    w2.close()
    spin(300)
    put(key, want[2], want[3])
    w3 = open_fn()
    w3.show()
    spin(300)
    t.ok(inside(w3), "%s at a place off every screen comes back inside the work area" % label, rect(w3))
    w3.close()
    spin(300)


def s_advanced():
    round_trip("Advanced sharing settings", "main", lambda: appmod.open_window("advanced", CTX))


def s_properties():
    round_trip("Folder Properties", "properties", lambda: appmod.open_window("properties", CTX, DOCS))


def s_questions():
    w = appmod.open_window("stop", CTX, DOCS)
    t.ok(not hasattr(w, "saver"), "the small questions (Stop sharing) are not remembered")
    w.deleteLater()


try:
    for fn in (s_advanced, s_properties, s_questions):
        t.section(fn)
    spin(200)
finally:
    BUS.stop()                      # the private dbus-daemon and the service on it
qt_exit(t)
