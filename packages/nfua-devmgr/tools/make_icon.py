#!/usr/bin/env python3
"""Re-make the Device Manager icon: the comparison sheet shots/icon-sheet.png (old and new,
every size at 1x, the small ones also at 8x nearest-neighbour, on white, on the taskbar's
#101010 and on the start menu's #555555). Off screen only. The PNGs themselves are written by
install.py (from appicon.image), so the installed icon always matches this script.

    python3 tools/make_icon.py [OUT.png]
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
import wire  # noqa: E402,F401  (finds the library)
from nfua_common.qt import widgets   # noqa: E402

_qa = widgets.offscreen_gui_app("nfua-devmgr-icon")
from PyQt6.QtCore import QRect, Qt   # noqa: E402
from PyQt6.QtGui import QColor, QFont, QImage, QPainter   # noqa: E402

import appicon   # noqa: E402
import icons   # noqa: E402

SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
BACKS = (("white", "#ffffff", "#000000"), ("taskbar #101010", "#101010", "#ffffff"),
         ("start menu #555555", "#555555", "#ffffff"))
ZOOM = 8


def sheet(out):
    gap = 16
    row1 = sum(SIZES) + gap * (len(SIZES) + 1)
    row2 = sum(s * ZOOM for s in appicon.SMALL) + gap * (len(appicon.SMALL) + 1)
    width = max(row1, row2) + 220
    band = 30 + 256 + gap + 48 * ZOOM + gap
    height = len(BACKS) * 2 * band + 20
    img = QImage(width, height, QImage.Format.Format_ARGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    f = QFont("Arial")
    f.setPixelSize(16)
    p.setFont(f)
    y = 10
    for bname, bg, fg in BACKS:
        for label, key in (("old", "devmgr_v1"), ("new", "devmgr")):
            p.fillRect(QRect(0, y, width, band - 4), QColor(bg))
            p.setPen(QColor(fg))
            p.drawText(10, y + 22, "%s on %s  (1x: %s;  8x: %s)" % (
                label, bname, " ".join(map(str, SIZES)), " ".join(map(str, appicon.SMALL))))
            x = 220
            for s in SIZES:
                p.drawImage(x, y + 30 + 256 - s, icons.image(key, s))
                x += s + gap
            x = 220
            yy = y + 30 + 256 + gap
            for s in appicon.SMALL:
                big = icons.image(key, s).scaled(s * ZOOM, s * ZOOM, Qt.AspectRatioMode.IgnoreAspectRatio,
                                                 Qt.TransformationMode.FastTransformation)
                p.drawImage(x, yy + 48 * ZOOM - s * ZOOM, big)
                x += s * ZOOM + gap
            y += band
    p.end()
    os.makedirs(os.path.dirname(out), exist_ok=True)
    img.save(out)
    return out


if __name__ == "__main__":
    print(sheet(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "shots", "icon-sheet.png")))
