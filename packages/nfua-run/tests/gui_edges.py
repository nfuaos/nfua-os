#!/usr/bin/env python3
"""The box at the taskbar's edge (contract notes/taskbar-geometry.md, Run box row) on the harness's
private hidden screen (never :0): a stand-in geometry file through NFUA_TASKBAR_GEOMETRY_FILE at all four
edges and with no file; the pure placement function with stand-in dicts; a picture of the screen per edge."""

import json
import os
import pwd
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from sandbox import Sandbox  # noqa: E402

assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "hidden screen only"
SHOTS = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".cache", "nfua-run-test", "shots")
sb = Sandbox()
for k, v in sb.env.items():
    if k not in ("PATH",):
        os.environ[k] = v
os.environ["PATH"] = sb.bin + ":" + os.environ.get("PATH", "/usr/bin:/bin")
GEO = os.path.join(sb.root, "taskbar", "geometry.json")
os.makedirs(os.path.dirname(GEO), exist_ok=True)
os.environ["NFUA_TASKBAR_GEOMETRY_FILE"] = GEO

from nfua_common import scale  # noqa: E402
scale.qt_scaling_off("nfua-run")

from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import app as runapp  # noqa: E402
import hooks  # noqa: E402
from nfua_common import config, testing  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("run edges")
BAR = 92


def pure():
    f = runapp.box_corner
    av = (0, 0, 3840, 2068)
    t.eq(f(None, av, 800, 350, 24), (24, 2068 - 24 - 350), "no file: bottom left of Qt's work area (today)")
    t.eq(f({"edge": "bottom", "workarea": [0, 0, 3840, 2068]}, (0, 0, 1, 1), 800, 350, 24),
         (24, 1694), "bottom bar: bottom left of the file's work area")
    t.eq(f({"edge": "top", "workarea": [0, 92, 3840, 2068]}, av, 800, 350, 24), (24, 116), "top bar: top left")
    t.eq(f({"edge": "left", "workarea": [104, 0, 3736, 2160]}, av, 800, 350, 24), (128, 24), "left bar: top left, right of the bar")
    t.eq(f({"edge": "right", "workarea": [0, 0, 3736, 2160]}, av, 800, 350, 24), (3736 - 24 - 800, 24),
         "right bar: top right, left of the bar")
    t.eq(f({"edge": "top", "workarea": [0, 184, 7680, 4136]}, av, 800, 350, 24, 2.0), (24, 116),
         "file in screen px, Qt in logical px: divided by the ratio")
    t.eq(f({"edge": "sideways", "workarea": "bad"}, av, 800, 350, 24), (24, 1694), "a bad file = today's place")
    t.eq(f({"edge": "left"}, (10, 20, 1000, 900), 800, 350, 24), (34, 44), "no workarea key: Qt's work area")


def edge_dict(edge, W, H):
    rect = {"bottom": [0, H - BAR, W, BAR], "top": [0, 0, W, BAR],
            "left": [0, 0, BAR, H], "right": [W - BAR, 0, BAR, H]}[edge]
    wa = {"bottom": [0, 0, W, H - BAR], "top": [0, BAR, W, H - BAR],
          "left": [BAR, 0, W - BAR, H], "right": [0, 0, W - BAR, H]}[edge]
    return {"version": 1, "pid": 1, "scale": 2, "monitor": [0, 0, W, H], "edge": edge, "rect": rect,
            "shown_rect": rect, "workarea": wa, "autohide": {"on": False, "shown": True}, "parts": {}}


def live():
    config.atomic_write(hooks.history_file(), {"items": ["notepad"]})
    os.makedirs(SHOTS, exist_ok=True)
    scr = QApplication.primaryScreen() if QApplication.instance() else None
    for edge in (None, "bottom", "top", "left", "right"):
        if edge is None:
            if os.path.exists(GEO):
                os.unlink(GEO)
        qapp, d = runapp.build("notepad")
        scr = QApplication.primaryScreen()
        g = scr.geometry()
        W, H = g.width(), g.height()
        if edge:
            with open(GEO + ".tmp", "w") as f:
                json.dump(edge_dict(edge, W, H), f)
            os.replace(GEO + ".tmp", GEO)
        d.ctx = sb.ctx()
        d.place()
        d.show()
        QTest.qWaitForWindowExposed(d)
        QTest.qWait(300)
        d.fix_place()
        QTest.qWait(300)
        fg = d.frameGeometry()
        m = d.look.px(12)
        if edge is None:
            a = scr.availableGeometry()
            t.ok(abs(fg.left() - (a.left() + m)) <= 2 and abs((a.bottom() - fg.bottom()) - m) <= 4,
                 "no file: bottom left of the work area as before", (fg, a))
        else:
            wx, wy, ww, wh = edge_dict(edge, W, H)["workarea"]
            want_x = wx + ww - m - fg.width() if edge == "right" else wx + m
            want_y = wy + wh - m - fg.height() if edge == "bottom" else wy + m
            t.ok(abs(fg.x() - want_x) <= 2 and abs(fg.y() - want_y) <= 4,
                 "%s bar: frame at the corner next to Start (%d, %d)" % (edge, want_x, want_y), fg)
            t.ok(fg.left() >= wx and fg.top() >= wy and fg.right() < wx + ww and fg.bottom() < wy + wh,
                 "%s bar: the box stays inside the work area" % edge, fg)
        path = os.path.join(SHOTS, "run-edge-%s.png" % (edge or "nofile"))
        t.ok(scr.grabWindow(0).scaled(W // 4, H // 4).save(path), "picture " + path)
        d.close()
        QTest.qWait(50)


for fn in (pure, live):
    t.section(fn)
t.eq(sb.ran(), [], "no stand-in program was started")
sb.cleanup()
testing.qt_exit(t)
