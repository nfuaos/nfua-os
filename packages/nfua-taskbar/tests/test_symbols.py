#!/usr/bin/env python3
"""The jump list's close / pin / unpin pictures (icons/*.png, their black twins in icons/light) are the
library's shared slots (symbol.cancel / symbol.pin / symbol.unpin: the user's System UI Line set, a
Fluent stand-in for a gap), as tools_make_icons.py renders them: each one's ink has the shape of a fresh
render of its slot (a later library version may move an edge by a pixel), it is the bar's white, and the
light twin is the same picture in black. No display: Qt offscreen, reads only the project's files."""
import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
for k in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER", "QT_SCALE_FACTOR"):
    os.environ.pop(k, None)
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON") or os.path.join(os.path.dirname(ROOT), "nfua-common")
sys.path.insert(0, LIB)
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402

app = QGuiApplication([])
from nfua_common.qt import assets as qassets  # noqa: E402
from nfua_common.testing import qt_exit  # noqa: E402

count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)))


def render(slot):
    im = QImage(32, 32, QImage.Format.Format_ARGB32)
    im.fill(Qt.GlobalColor.transparent)
    im.setDevicePixelRatio(2.0)
    p = QPainter(im)
    qassets.draw_slot(p, slot, 8, 8, 16, "#fcfcfc", 2.0)
    p.end()
    im.setDevicePixelRatio(1.0)
    return im


def ink(im):
    return {(x, y) for y in range(im.height()) for x in range(im.width()) if im.pixelColor(x, y).alpha() > 96}


for name, slot in (("close.png", "symbol.cancel"), ("pin.png", "symbol.pin"), ("unpin.png", "symbol.unpin")):
    im = QImage(os.path.join(ROOT, "icons", name)).convertToFormat(QImage.Format.Format_ARGB32)
    check("%s: 32 x 32" % name, (im.width(), im.height()) == (32, 32), (im.width(), im.height()))
    a, b = ink(im), ink(render(slot))
    iou = len(a & b) / float(len(a | b) or 1)
    check("%s: the shape of %s (ink overlap %.2f)" % (name, slot, iou), len(a) > 20 and iou >= 0.8, (len(a), len(b)))
    white = all(min(im.pixelColor(x, y).red(), im.pixelColor(x, y).green(), im.pixelColor(x, y).blue()) >= 240
                for x, y in a)
    check("%s: drawn in the bar's white" % name, white)
    tw = QImage(os.path.join(ROOT, "icons", "light", name)).convertToFormat(QImage.Format.Format_ARGB32)
    same = (tw.width(), tw.height()) == (32, 32) and all(
        tw.pixelColor(x, y).alpha() == im.pixelColor(x, y).alpha()
        and (tw.pixelColor(x, y).alpha() == 0 or abs(tw.pixelColor(x, y).red() - (255 - im.pixelColor(x, y).red())) <= 1)
        for y in range(32) for x in range(32))
    check("light/%s: the same picture in black (tools_make_light_icons.py)" % name, same)

print("%d passed, %d failed" % (count - fails, fails))
qt_exit(1 if fails else 0)
