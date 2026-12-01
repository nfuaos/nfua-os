"""Two monitors (audit H-24, 2026-11-26): the panel and the toasts go on the taskbar's monitor
(the geometry file's `monitor`), converted around THAT screen's origin; without a file the panel
opens on the pointer's screen and the toasts on the primary one.

Runs on the PRIVATE hidden X server only (nfua_hidden, :100 and up; refuses anything else). Two
RandR monitors are set on it with `xrandr --setmonitor` before Qt starts:
    LEFT   1920 x 1080 at 0,0
    RIGHT  3840 x 2160 at 1920,0   (primary)
Real xcb windows, real screens; stand-in geometry file (NFUA_TASKBAR_GEOMETRY_FILE).

    python3 tests/test_screens.py            (QT_SCALE_FACTOR=2 from the suite: both screens x2)
    python3 tests/test_screens.py mixed      (QT_SCREEN_SCALE_FACTORS RIGHT=2;LEFT=1)"""
import os
import re
import subprocess
import sys

DISPLAY = os.environ.get("DISPLAY", "")
m = re.fullmatch(r":(\d+)(\.\d+)?", DISPLAY)
if not m or int(m.group(1)) < 100:
    print("test_screens: refused: needs the private hidden screen (:100 and up), got %r" % DISPLAY)
    sys.exit(2)
MIXED = len(sys.argv) > 1 and sys.argv[1] == "mixed"

for args in (["--setmonitor", "LEFT", "1920/300x1080/170+0+0", "screen"],
             ["--setmonitor", "*RIGHT", "3840/600x2160/340+1920+0", "none"]):
    subprocess.run(["xrandr"] + args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

import common  # noqa: E402  (private folders; it sets offscreen: put the hidden screen back)
from common import check  # noqa: E402
from nfua_common import testing  # noqa: E402
os.environ["QT_QPA_PLATFORM"] = "xcb"
os.environ["DISPLAY"] = DISPLAY
if MIXED:
    os.environ.pop("QT_SCALE_FACTOR", None)
    os.environ["QT_SCREEN_SCALE_FACTORS"] = "RIGHT=2;LEFT=1"
import json  # noqa: E402
import time  # noqa: E402

GEO = os.path.join(common.TMP, "geometry.json")
os.environ["NFUA_TASKBAR_GEOMETRY_FILE"] = GEO

from PyQt6.QtCore import QPoint  # noqa: E402
from PyQt6.QtGui import QCursor  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
import actioncenter  # noqa: E402
import panel as P  # noqa: E402
import taskbar_geom as G  # noqa: E402
import toasts as TS  # noqa: E402

S = {s.name(): s for s in app.screens()}
check(set(S) == {"LEFT", "RIGHT"} and app.primaryScreen().name() == "RIGHT", "two screens, RIGHT primary",
      {n: (s.geometry().getRect(), s.devicePixelRatio()) for n, s in S.items()})
if set(S) != {"LEFT", "RIGHT"}:
    testing.qt_exit(common.done("screens"))
L, R = S["LEFT"], S["RIGHT"]
if MIXED:
    check((R.devicePixelRatio(), L.devicePixelRatio()) == (2.0, 1.0), "mixed: RIGHT x2, LEFT x1")
T = 92                                        # bar thickness, screen px
NATIVE = {"LEFT": (0, 0, 1920, 1080), "RIGHT": (1920, 0, 3840, 2160)}


def bar_file(name, edge="bottom"):
    x, y, w, h = NATIVE[name]
    rect = {"bottom": [x, y + h - T, w, T], "top": [x, y, w, T]}[edge]
    wa = {"bottom": [x, y, w, h - T], "top": [x, y + T, w, h - T]}[edge]
    g = {"version": 1, "pid": os.getpid(), "scale": 2, "monitor": [x, y, w, h], "edge": edge,
         "rect": rect, "shown_rect": rect, "workarea": wa, "autohide": {"on": False, "shown": True},
         "popups_open": "up" if edge == "bottom" else "down", "parts": {"clock": rect}}
    with open(GEO + ".tmp", "w") as f:
        json.dump(g, f)
    os.replace(GEO + ".tmp", GEO)
    return g


def spin(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def on(widget):
    """Name of the screen that holds the widget's centre (by its real place) and Qt's own."""
    c = widget.geometry().center()
    s = app.screenAt(c)
    return (s.name() if s else None), widget.screen().name()


def expect_panel(scr, edge="bottom"):
    """Where the panel must be on SCR: right edge of the screen, full work-area height (the bar
    takes T screen px), from the screen's own logical geometry: independent of the conversion."""
    g, d = scr.geometry(), scr.devicePixelRatio()
    h = round((NATIVE[scr.name()][3] - T) / d)
    top = g.y() + (round(T / d) if edge == "top" else 0)
    return (g.x() + g.width() - P.WIDTH, top, P.WIDTH, h)


d = actioncenter.Daemon(app)
p = d.panel
n = [0]


def toast():
    n[0] += 1
    d.toasts.notify({"uid": 700 + n[0], "key": "test.app", "app": "Test", "summary": "A toast",
                     "body": "On the taskbar's monitor.", "actions": [], "urgency": 1, "image": "",
                     "image_icon": "", "icon": "dialog-information"})
    spin(0.3)
    return d.toasts.shown[-1]


def close_toasts():
    for t in list(d.toasts.shown):
        d.toasts.remove(t.entry["uid"])
    spin(0.1)


# ---------------------------------------------------------------- pure: screen_for / origin
g = bar_file("RIGHT")
check(hasattr(G, "screen_for"), "taskbar_geom.screen_for exists")
if hasattr(G, "screen_for"):
    check(G.screen_for(g, app.screens()) is R, "screen_for: the file's monitor = RIGHT")
    check(G.screen_for(bar_file("LEFT"), app.screens()) is L, "screen_for: the file's monitor = LEFT")
    check(G.screen_for(None, app.screens()) is None, "screen_for: no file = None")
    check(G.workarea({"workarea": [1920, 0, 3840, 2068]}, 2, (1920, 0)) == (1920, 0, 1920, 1034),
          "workarea around the screen's origin (1920 stays 1920 at x2)")
check(G.workarea({"workarea": [92, 0, 1828, 1080]}, 2) == (46, 0, 914, 540), "origin 0,0: as before")

# ---------------------------------------------------------------- taskbar on the primary (RIGHT)
for edge in ("bottom", "top"):
    bar_file("RIGHT", edge)
    QCursor.setPos(QPoint(100, 100))          # the pointer on LEFT: the taskbar's monitor still wins
    spin(0.1)
    p.open()
    spin(0.3)
    got = p.geometry().getRect()
    check(got == expect_panel(R, edge), "bar on RIGHT (%s): panel down RIGHT's right edge, full work-area height"
          % edge, (got, expect_panel(R, edge)))
    check(on(p) == ("RIGHT", "RIGHT"), "bar on RIGHT (%s), pointer on LEFT: panel on RIGHT" % edge, on(p))
    p.close()
    spin(0.1)
    t = toast()
    tg, rg = t.geometry(), R.geometry()
    check(t.width() == TS.WIDTH, "toast %d logical px wide on RIGHT" % TS.WIDTH, tg.getRect())
    check(on(t)[0] == "RIGHT" and tg.right() + 1 + TS.MARGIN == rg.right() + 1,
          "bar on RIGHT (%s): toast at RIGHT's right edge" % edge, (tg.getRect(), rg.getRect()))
    if edge == "bottom":
        check(tg.bottom() + 1 + TS.MARGIN == rg.y() + round((2160 - T) / R.devicePixelRatio()),
              "bar on RIGHT: toast just above the bar", tg.getRect())
    else:
        check(tg.y() == rg.y() + round(T / R.devicePixelRatio()) + TS.MARGIN, "top bar on RIGHT: toast below it", tg.getRect())
    close_toasts()

# ---------------------------------------------------------------- taskbar on LEFT (not primary)
bar_file("LEFT")
QCursor.setPos(QPoint(1920 + 500, 500))       # pointer on RIGHT
spin(0.1)
p.open()
spin(0.3)
check(p.geometry().getRect() == expect_panel(L) and on(p) == ("LEFT", "LEFT"),
      "bar on LEFT, pointer on RIGHT: panel on LEFT", (p.geometry().getRect(), expect_panel(L), on(p)))
p.close()
t = toast()
check(on(t)[0] == "LEFT" and t.width() == TS.WIDTH and t.geometry().right() + 1 + TS.MARGIN == L.geometry().right() + 1,
      "bar on LEFT: toast on LEFT", t.geometry().getRect())
close_toasts()

# ---------------------------------------------------------------- the bar moves to the other monitor
bar_file("RIGHT")
p.open()
spin(0.2)
t = toast()
check(p.isVisible() and on(t)[0] == "RIGHT", "bar on RIGHT: panel open, toast on RIGHT")
bar_file("LEFT")
d._bar_changed(G.geometry())             # what the library's watch calls
spin(0.3)
check(not p.isVisible(), "bar moved to LEFT while open: the panel closes (reopens there)")
check(t.isVisible() and on(t)[0] == "LEFT" and t.width() == TS.WIDTH
      and t.geometry().right() + 1 + TS.MARGIN == L.geometry().right() + 1,
      "bar moved to LEFT: the shown toast moves to LEFT at its own size", (t.geometry().getRect(), on(t)))
p.open()
spin(0.3)
check(p.geometry().getRect() == expect_panel(L) and on(p)[0] == "LEFT", "reopened: on LEFT", p.geometry().getRect())
p.close()
close_toasts()

# ---------------------------------------------------------------- no taskbar file
os.remove(GEO)
for name, scr, pos in (("LEFT", L, QPoint(300, 300)), ("RIGHT", R, QPoint(1920 + 900, 900))):
    QCursor.setPos(pos)
    spin(0.1)
    p.open()
    spin(0.3)
    av = scr.availableGeometry()
    check(on(p)[0] == name and p.geometry().getRect() == (av.right() + 1 - P.WIDTH, av.y(), P.WIDTH, av.height()),
          "no file, pointer on %s: panel at %s's right edge" % (name, name), (p.geometry().getRect(), av.getRect()))
    p.close()
    spin(0.1)
QCursor.setPos(QPoint(300, 300))
t = toast()
check(on(t)[0] == "RIGHT", "no file: toasts on the primary screen (where the notification area is)", t.geometry().getRect())
close_toasts()
testing.qt_exit(common.done("screens-mixed" if MIXED else "screens"))
