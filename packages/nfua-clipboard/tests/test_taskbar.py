#!/usr/bin/env python3
"""Flyout placement beside the taskbar on every edge (contract notes/taskbar-geometry.md), offscreen.

    nfua_offscreen python3 tests/test_taskbar.py      (SHOTS=dir keeps one picture per edge)
A stand-in geometry file (NFUA_TASKBAR_GEOMETRY_FILE) is written for each edge; no file = old rule."""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
os.environ.setdefault("QT_SCALE_FACTOR", "1")
import wire                                                  # noqa: E402,F401
from nfua_common import testing                              # noqa: E402
from PyQt6.QtCore import QMimeData, QPoint, QRect            # noqa: E402
from PyQt6.QtWidgets import QApplication                     # noqa: E402

app = QApplication(sys.argv[:1])
import bargeo                                                # noqa: E402
import popup as P                                            # noqa: E402
import store                                                 # noqa: E402

TMP = tempfile.mkdtemp(prefix="nfuaclip-tb-", dir=os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"))
SHOTS = os.environ.get("SHOTS") or TMP
FILE = os.path.join(TMP, "geometry.json")
os.environ["NFUA_TASKBAR_GEOMETRY_FILE"] = FILE
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if not ok and detail != "" else ""), flush=True)


scr = app.primaryScreen()
S = scr.geometry()                       # logical
T = 46                                   # bar thickness, logical (scale 1 in the stand-in file)


def geo(edge):
    W, H = S.width(), S.height()
    if edge == "bottom":
        bar, wa, tray, way = [0, H - T, W, T], [0, 0, W, H - T], [W - 300, H - T, 120, T], "up"
    elif edge == "top":
        bar, wa, tray, way = [0, 0, W, T], [0, T, W, H - T], [W - 300, 0, 120, T], "down"
    elif edge == "left":
        bar, wa, tray, way = [0, 0, T, H], [T, 0, W - T, H], [0, H - 300, T, 120], "right"
    else:
        bar, wa, tray, way = [W - T, 0, T, H], [0, 0, W - T, H], [W - T, H - 300, T, 120], "left"
    return {"version": 1, "scale": 1, "monitor": [S.x(), S.y(), W, H], "edge": edge, "rect": bar,
            "shown_rect": bar, "workarea": wa, "popups_open": way, "parts": {"tray": tray}}


def write(g):
    with open(FILE, "w") as f:
        json.dump(g, f)


st = store.Store(os.path.join(TMP, "store")).load()
m = QMimeData()
m.setText("hello")
import capture                                               # noqa: E402
pop = P.Popup(st)


def opened(g, tray=None):
    if g is None:
        if os.path.exists(FILE):
            os.remove(FILE)
    else:
        write(g)
    pop.hide()
    pt = tray if tray is not None else (bargeo.tray_point(g) or QPoint(S.width() - 150, S.height()))
    pop.open_at(tray=pt)
    app.processEvents()
    return QRect(pop.pos(), pop.size())


for edge in ("bottom", "top", "left", "right"):
    g = geo(edge)
    r = opened(g)
    wa = QRect(*g["workarea"])
    check(f"{edge}: inside the work area", wa.contains(r), (r, wa))
    bar = QRect(*g["rect"])
    check(f"{edge}: does not cover the bar", not r.intersects(bar), (r, bar))
    flush = {"bottom": r.bottom() + 1 == wa.bottom() + 1, "top": r.top() == wa.top(),
             "left": r.left() == wa.left(), "right": r.right() == wa.right()}[edge]
    check(f"{edge}: flush against the bar", flush, r)
    pop.grab().save(os.path.join(SHOTS, f"flyout-{edge}.png"))
    # centre / mouse modes stay inside too
    pop.hide()
    pop.open_at(pos=QPoint(S.width() - 5, S.height() - 5))
    app.processEvents()
    check(f"{edge}: mouse placement inside the work area", wa.contains(QRect(pop.pos(), pop.size())))

# bar on a monitor that is not this one: no cut
g = geo("left")
g["monitor"] = [S.right() + 100, 0, 800, 600]
write(g)
check("bar on another monitor: Qt's area kept", bargeo.work_area(bargeo.geometry(), S, scr.availableGeometry()) == scr.availableGeometry())
# no file / broken file = the old rule
r0 = opened(None)
check("no file: bottom right, above the bar line (old rule)", r0.bottom() + 1 == scr.availableGeometry().bottom() + 1, r0)
open(FILE, "w").write("{broken")
check("broken file = no file", bargeo.geometry() is None)
pop.close()
shutil.rmtree(TMP, ignore_errors=True) if not os.environ.get("SHOTS") else None
bad = results.count(False)
print(f"\n{len(results) - bad}/{len(results)} passed", flush=True)
testing.qt_exit(1 if bad else 0)
