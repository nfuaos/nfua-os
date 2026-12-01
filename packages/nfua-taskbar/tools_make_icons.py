#!/usr/bin/env python3
"""Draws the small white glyphs in icons/ (screen px, shown at half size at 200 %):
chevron-up (tray overflow), check (a ticked menu row), grip (the
dotted handle of an unlocked taskbar); pin, unpin, close (jump list) are the library's shared slots
(symbol.pin / symbol.unpin / symbol.cancel: the user's System UI Line set, a Fluent stand-in for a
gap), rendered through nfua_common offscreen. Re-run after changing a shape, then
tools_make_light_icons.py for the black twins."""
import os
import sys
from PIL import Image, ImageDraw
HERE = os.path.dirname(os.path.realpath(__file__))
SS = 8                                   # supersampling for smooth diagonals
WHITE = (252, 252, 252, 255)


def canvas(w, h):
    im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def done(im, name, w, h):
    im.resize((w, h), Image.LANCZOS).save(os.path.join(HERE, "icons", name))


def line(d, pts, width=2):
    d.line([(x * SS, y * SS) for x, y in pts], fill=WHITE, width=int(width * SS), joint="curve")


# chevron: Windows 10's tray arrow at 200 %, measured on a real Windows 10 screen (the user's
# the user's reference screenshot): 26 x 14 px, about 2.5 px stroke; on a 28 x 16 picture
im, d = canvas(28, 16)
line(d, [(1.6, 14.2), (14, 1.8), (26.4, 14.2)], 2.5)
done(im, "chevron-up.png", 28, 16)
up = Image.open(os.path.join(HERE, "icons", "chevron-up.png"))       # the ^ of a bar on another edge points
up.transpose(Image.Transpose.FLIP_TOP_BOTTOM).save(os.path.join(HERE, "icons", "chevron-down.png"))   # where
up.transpose(Image.Transpose.ROTATE_270).save(os.path.join(HERE, "icons", "chevron-right.png"))       # its flyout
up.transpose(Image.Transpose.ROTATE_90).save(os.path.join(HERE, "icons", "chevron-left.png"))         # opens

# close, pin, unpin (jump list): the library's shared slots, 16 px on 32 x 32 (2 device px per px)
SLOT_ICONS = (("close.png", "symbol.cancel"), ("pin.png", "symbol.pin"), ("unpin.png", "symbol.unpin"))


def slot_image(slot, colour="#fcfcfc"):
    """SLOT drawn by nfua_common (qt.assets.draw_slot) as a 32 x 32 QImage: 16 logical px at 2x."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    for k in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER", "QT_SCALE_FACTOR"):
        os.environ.pop(k, None)
    lib = (os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON")
           or os.path.join(os.path.dirname(HERE), "nfua-common"))
    if lib not in sys.path:
        sys.path.insert(0, lib)
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QGuiApplication, QImage, QPainter
    from nfua_common.qt import assets as qassets
    if QGuiApplication.instance() is None:
        slot_image.app = QGuiApplication([])
    im = QImage(32, 32, QImage.Format.Format_ARGB32)
    im.fill(Qt.GlobalColor.transparent)
    im.setDevicePixelRatio(2.0)
    p = QPainter(im)
    qassets.draw_slot(p, slot, 8, 8, 16, colour, 2.0)
    p.end()
    im.setDevicePixelRatio(1.0)
    return im


if __name__ == "__main__":
    for name, slot in SLOT_ICONS:
        slot_image(slot).save(os.path.join(HERE, "icons", name))

# (the Task View glyph is drawn by taskview_icon.py at the exact device size)

# check: 32 x 32 with a 16 px tick (a ticked row of a menu)
im, d = canvas(32, 32)
line(d, [(8, 16), (13, 21), (24, 10)])
done(im, "check.png", 32, 32)
# grip: Windows 10's dotted handle while the taskbar is unlocked: two columns of 2 x 2 px dots,
# 6 px apart, on 16 x 40 (8 x 20 at 200 %), whole pixels
im = Image.new("RGBA", (16, 40), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
for row in range(0, 40, 6):
    for col in (4, 10):
        d.rectangle((col, row + 1, col + 1, row + 2), fill=(200, 200, 200, 255))
im.save(os.path.join(HERE, "icons", "grip.png"))
im.transpose(Image.Transpose.ROTATE_90).save(os.path.join(HERE, "icons", "grip-h.png"))   # for a bar on a side
print("icons written")
