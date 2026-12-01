"""The taskbar on any screen edge (contract <notes>/taskbar-geometry.md, section 3): the panel
down the right of the work area at full work-area height, toasts in the work area's corner nearest
the clock.  A stand-in geometry file (NFUA_TASKBAR_GEOMETRY_FILE) at all four edges, plus no file
(= the old placement, unchanged) and a broken file.  Pictures: shots/edge-<edge>.png (the screen
drawn small: bar, panel, a toast).

    python3 tests/test_edges.py"""
import common
from common import check
from nfua_common import testing
import json
import os
import sys
import time

GEO = os.path.join(common.TMP, "geometry.json")
os.environ["NFUA_TASKBAR_GEOMETRY_FILE"] = GEO

from PyQt6.QtCore import QRect, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QPainter, QPixmap  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
import actioncenter  # noqa: E402
import panel as P  # noqa: E402
import taskbar_geom as G  # noqa: E402
import toasts as TS  # noqa: E402

SHOTS = os.path.join(common.ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)
MON = (1920, 1080)          # screen px of the stand-in monitor; set from the test screen below
T = 92                      # bar thickness in screen px


def stand_in(edge):
    W, H = MON
    rect = {"bottom": [0, H - T, W, T], "top": [0, 0, W, T], "left": [0, 0, T, H], "right": [W - T, 0, T, H]}[edge]
    wa = {"bottom": [0, 0, W, H - T], "top": [0, T, W, H - T], "left": [T, 0, W - T, H], "right": [0, 0, W - T, H]}[edge]
    return {"version": 1, "pid": 1, "scale": 2, "monitor": [0, 0, W, H], "edge": edge, "style": "win10",
            "rect": rect, "shown_rect": rect, "workarea": wa, "autohide": {"on": False, "shown": True},
            "popups_open": {"bottom": "up", "top": "down", "left": "right", "right": "left"}[edge],
            "parts": {"clock": rect}, "future_key": {"kept": True}}


def write(g):
    tmp = GEO + ".tmp"
    with open(tmp, "w") as f:
        json.dump(g, f) if not isinstance(g, str) else f.write(g)
    os.replace(tmp, GEO)


def spin(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


# ---------------------------------------------------------------- pure functions
AV = (0, 0, 1000, 700)
check(G.panel_rect(None, AV, 396, 2) == (604, 0, 396, 700), "no file: right edge of the available geometry")
old = []
y = 700 - TS.MARGIN
for h in reversed([80, 120]):
    y -= h
    old.insert(0, (1000 - TS.MARGIN - TS.WIDTH, y))
    y -= TS.GAP
check(G.toast_spots(None, AV, 2, [80, 120], TS.WIDTH, TS.MARGIN, TS.GAP) == old, "no file: toasts exactly as before", old)
for e, want in (("bottom", "br"), ("right", "br"), ("top", "tr"), ("left", "bl")):
    check(G.toast_corner(stand_in(e)) == want, f"{e} bar: toasts {want}")
check(G.workarea(stand_in("left"), 2) == (46, 0, 914, 540), "screen px -> logical px (scale 2)")
for bad in ({"version": 2, "edge": "left", "workarea": [0, 0, 1, 1]}, {"version": 1, "edge": "middle", "workarea": [0, 0, 9, 9]},
            {"version": 1, "edge": "top"}, {"version": 1, "edge": "top", "workarea": [0, 0, 0, 5]}, [], "x"):
    check(not G.valid(bad), "refused: " + json.dumps(bad)[:60])

# ---------------------------------------------------------------- the daemon, stand-in file
d = actioncenter.Daemon(app)
p = d.panel
scr = QApplication.primaryScreen()
dpr = scr.devicePixelRatio()
MON = (round(960 * dpr), round(540 * dpr))   # 960 x 540 logical, whatever the test screen's size
T = round(46 * dpr)
L = lambda v: round(v / dpr)  # noqa: E731  screen px -> logical
check(dpr >= 1 and MON[0] > 0, "test screen", (dpr, MON))
av = scr.availableGeometry()


def toast():
    d.toasts.notify({"uid": 900 + int(time.time() * 1000) % 1000, "key": "test.app", "app": "Test",
                     "summary": "A toast", "body": "Placed by the taskbar's edge.", "actions": [],
                     "urgency": 1, "image": "", "image_icon": "", "icon": "dialog-information"})
    spin(0.2)
    return d.toasts.shown[-1]


def close_toasts():
    for t in list(d.toasts.shown):
        d.toasts.remove(t.entry["uid"])
    spin(0.1)


# no file: old placement
if os.path.exists(GEO):
    os.remove(GEO)
p.open()
spin(0.2)
check(p.bar is None and (p.x(), p.y(), p.height()) == (av.right() + 1 - P.WIDTH, av.top(), av.height()),
      "no file: panel at the right of the available geometry, full height", (p.geometry(), av))
p.close()
t = toast()
check(t.x() + TS.WIDTH + TS.MARGIN == av.right() + 1 and t.y() + t.height() + TS.MARGIN == av.bottom() + 1,
      "no file: toast bottom right as before", (t.geometry(), av))
close_toasts()
write("{not json")
p.open()
spin(0.1)
check(p.bar is None and p.x() == av.right() + 1 - P.WIDTH, "broken file: old placement, no crash")
p.close()

for edge in ("bottom", "top", "left", "right"):
    g = stand_in(edge)
    write(g)
    wx, wy, ww, wh = (L(v) for v in g["workarea"])
    p.open()
    p.resize(P.WIDTH, p.height())
    spin(0.2)
    check(p.bar and p.bar["edge"] == edge and p.bar.get("future_key") == {"kept": True}, f"{edge}: file read", p.bar)
    check((p.x() + p.width(), p.y(), p.height()) == (wx + ww, wy, wh),
          f"{edge}: panel down the right of the work area, full work-area height", (p.geometry(), (wx, wy, ww, wh)))
    t = toast()
    corner = G.toast_corner(g)
    tr = t.geometry()
    want_x = wx + TS.MARGIN if corner == "bl" else wx + ww - TS.MARGIN - TS.WIDTH
    want_y = wy + TS.MARGIN if corner == "tr" else wy + wh - TS.MARGIN - tr.height()
    check((tr.x(), tr.y()) == (want_x, want_y), f"{edge}: toast in the work area's {corner} corner",
          (tr, (want_x, want_y)))
    bx, by, bw, bh = (L(v) for v in g["rect"])
    check(not QRect(bx, by, bw, bh).intersects(p.geometry()) and not QRect(bx, by, bw, bh).intersects(tr),
          f"{edge}: nothing over the bar", ((bx, by, bw, bh), p.geometry(), tr))
    # picture: the screen at half size
    pic = QPixmap(MON[0], MON[1])
    pic.setDevicePixelRatio(dpr)
    pic.fill(QColor("#2b4f6e"))
    qp = QPainter(pic)
    qp.fillRect(QRect(bx, by, bw, bh), QColor("#101010"))
    qp.fillRect(QRect(bx + (bw - 23 if edge in ("bottom", "top") else 0), by + (bh - 23 if edge in ("left", "right") else 0),
                      23 if edge in ("bottom", "top") else bw, 23 if edge in ("left", "right") else bh), QColor("#3a3a3a"))
    qp.drawPixmap(p.pos(), p.grab())
    qp.drawPixmap(tr.topLeft(), t.grab())
    qp.end()
    pic.toImage().scaledToWidth(960, Qt.TransformationMode.SmoothTransformation).save(os.path.join(SHOTS, f"edge-{edge}.png"))
    p.close()
    close_toasts()

# the bar moves while the panel and a toast are shown: follow it (the library's watch calls this)
write(stand_in("bottom"))
p.open()
spin(0.1)
t = toast()
y0 = t.y()
n0 = d.bar_changes
write(stand_in("top"))
if d._bar_watch is not None:            # the library's watch (nfua_common.taskbar): live
    spin(1.0)
    check(d.bar_changes > n0, "the library's watch reported the move by itself", (n0, d.bar_changes))
else:                                   # older library: what its watch would call
    d._bar_changed(G.geometry())
    spin(0.1)
check(p.y() == L(T) and p.height() == L(MON[1] - T) and t.y() == L(T) + TS.MARGIN and t.y() != y0,
      "bar moved to the top while open: panel and toast follow", (p.geometry(), t.geometry()))
check(d.stats()["bar_edge"] == "top" and d.stats()["bar_changes"] >= 1, "stats show the bar")
p.close()
close_toasts()
os.remove(GEO)
p.open()
spin(0.1)
check(p.bar is None and p.x() == av.right() + 1 - P.WIDTH and p.height() == av.height(), "file removed (taskbar quit): old placement")
p.close()
testing.qt_exit(common.done("edges"))
