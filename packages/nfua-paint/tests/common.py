"""Shared test setup: offscreen Qt at 200 % scaling, a sandbox under ~/.cache, helpers to
drive the window with real mouse / key events."""
import os
import random
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
# Never the real desktop: offscreen unless a private display is named in PAINT_TEST_DISPLAY
# (the session's environment exports QT_QPA_PLATFORM=xcb and DISPLAY=:0).
_disp = os.environ.get("PAINT_TEST_DISPLAY", "")
if _disp and _disp not in (":0", ":0.0"):
    os.environ["DISPLAY"] = _disp
    os.environ["QT_QPA_PLATFORM"] = "xcb"
    os.environ["QT_SCREEN_SCALE_FACTORS"] = "2"
    os.environ.pop("QT_SCALE_FACTOR", None)
else:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ.pop("DISPLAY", None)
    os.environ.pop("WAYLAND_DISPLAY", None)
    os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
    os.environ["QT_SCALE_FACTOR"] = "2"
_RUNS = os.path.expanduser("~/.cache/nfua-paint-test/run")
os.makedirs(_RUNS, exist_ok=True)
for _d in os.listdir(_RUNS):                 # leftovers of finished runs (one folder per process)
    if not (_d.isdigit() and os.path.exists(f"/proc/{_d}")):
        shutil.rmtree(os.path.join(_RUNS, _d), ignore_errors=True)
SANDBOX = os.path.join(_RUNS, str(os.getpid()))
os.makedirs(SANDBOX, exist_ok=True)
os.environ["NFUA_PAINT_CONFIG"] = os.path.join(SANDBOX, "config.json")

from PyQt6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QKeyEvent, QMouseEvent, QPainter, QWheelEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication(["paint-test"])

import document as D  # noqa: E402
import fastops  # noqa: E402
import paint  # noqa: E402

PA = paint.PaintApp(app)
F = QImage.Format

RESULTS = {"pass": 0, "fail": 0, "failed": []}


def check(name, cond, info=""):
    if cond:
        RESULTS["pass"] += 1
    else:
        RESULTS["fail"] += 1
        RESULTS["failed"].append(name)
        print(f"FAIL  {name}  {info}")
    return cond


def summary(title):
    print(f"{title}: {RESULTS['pass']} passed, {RESULTS['fail']} failed")
    return 1 if RESULTS["fail"] else 0


def noise(w, h, fmt=F.Format_RGB32, seed=1):
    """Every pixel different: catches any resampling or off-by-one."""
    rnd = random.Random(seed)
    img = QImage(w, h, F.Format_ARGB32)
    b = img.bits()
    b.setsize(img.sizeInBytes())
    data = bytearray(rnd.randbytes(img.sizeInBytes()))
    if fmt == F.Format_RGB32:
        data[3::4] = b"\xff" * (len(data) // 4)
    b[:] = bytes(data)
    if fmt == F.Format_RGB32:
        return img.convertToFormat(F.Format_RGB32)
    return img.convertToFormat(fmt) if fmt != F.Format_ARGB32 else img


def same(a, b):
    return a.size() == b.size() and fastops.count_diff(a, b) == 0


def window(img=None, path=None, size=(1600, 1000)):
    if img is None:
        img = noise(400, 300)
    doc = D.Document(img, path, "png" if path else None)
    w = paint.MainWindow(PA, doc)
    w.resize(*size)
    w.show()
    for _ in range(3):
        app.processEvents()
    return w


def pump(n=3):
    for _ in range(n):
        app.processEvents()


def logical(w, ix, iy):
    """Logical widget point of picture point (ix, iy)."""
    v = w.view
    d = v.dpr()
    x, y = v.to_dev(ix, iy)
    return QPointF(x / d, y / d)


def mouse(w, kind, pos, btn=Qt.MouseButton.LeftButton, mods=Qt.KeyboardModifier.NoModifier):
    v = w.view
    types = {"press": QMouseEvent.Type.MouseButtonPress, "move": QMouseEvent.Type.MouseMove,
             "release": QMouseEvent.Type.MouseButtonRelease, "double": QMouseEvent.Type.MouseButtonDblClick}
    buttons = btn if kind in ("press", "move", "double") else Qt.MouseButton.NoButton
    ev = QMouseEvent(types[kind], QPointF(pos), v.mapToGlobal(QPointF(pos)),
                     btn if kind != "move" else Qt.MouseButton.NoButton, buttons, mods)
    QApplication.sendEvent(v, ev)


def drag(w, a, b, steps=6, btn=Qt.MouseButton.LeftButton, mods=Qt.KeyboardModifier.NoModifier):
    """Drag from logical point a to b."""
    mouse(w, "press", a, btn, mods)
    for i in range(1, steps + 1):
        t = i / steps
        mouse(w, "move", QPointF(a.x() + (b.x() - a.x()) * t, a.y() + (b.y() - a.y()) * t), btn, mods)
    mouse(w, "release", b, btn, mods)
    pump(1)


def key(w, k, mods=Qt.KeyboardModifier.NoModifier, text=""):
    v = w.view
    QApplication.sendEvent(v, QKeyEvent(QKeyEvent.Type.KeyPress, k, mods, text))
    QApplication.sendEvent(v, QKeyEvent(QKeyEvent.Type.KeyRelease, k, mods, text))


_wheel_clock = [0.0]


def wheel(w, pos, delta, mods=Qt.KeyboardModifier.NoModifier):
    """One separate wheel notch (the view's clock moves on 200 ms, so it is never taken
    for part of an imwheel burst)."""
    v = w.view
    _wheel_clock[0] += 200
    v.clock = lambda: _wheel_clock[0]
    ev = QWheelEvent(QPointF(pos), v.mapToGlobal(QPointF(pos)), QPoint(0, 0), QPoint(0, delta),
                     Qt.MouseButton.NoButton, mods, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(v, ev)


def close(w):
    w.doc.mark_saved()
    w.close()
    w.deleteLater()
    pump(2)


def filled(w, h, color, fmt=F.Format_RGB32):
    img = QImage(w, h, fmt)
    img.fill(QColor(color))
    return img


def paint_rect(img, x, y, w, h, color):
    p = QPainter(img)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
    p.fillRect(x, y, w, h, QColor(color))
    p.end()
    return img


def leave(rc):
    """End the test process without Python's teardown: PyQt destroying Qt objects in arbitrary
    order at interpreter exit segfaults now and then (sip_api_get_address from Py_Exit; the app
    itself leaves through os._exit for the same reason)."""
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc or 0)
