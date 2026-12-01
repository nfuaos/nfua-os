#!/usr/bin/python3
"""Contact sheet: crop the Computer Management window out of full-screen pictures.
    sheet.py OUT.png SCALE IN.png...   (window found as the bounding box of non-black pixels)"""
import sys
from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter

app = QGuiApplication(["sheet"])


def _ui_family():
    """The shell's ui font role (nfua_common.fonts, the library on $NFUA_COMMON), else Qt's sans."""
    import os
    sys.path.insert(0, os.environ.get("NFUA_COMMON", ""))
    try:
        from nfua_common import fonts
        return fonts.family("ui")
    except Exception:              # noqa: BLE001
        return "Sans Serif"


def bbox(im):
    w, h = im.width(), im.height()
    ys = [y for y in range(0, h, 4) if any(QColor(im.pixel(x, y)).value() > 8 for x in range(0, w, 16))]
    xs = [x for x in range(0, w, 4) if any(QColor(im.pixel(x, y)).value() > 8 for y in range(0, h, 16))]
    return QRect(min(xs), min(ys), max(xs) - min(xs) + 4, max(ys) - min(ys) + 4) if xs and ys else im.rect()


out, scale, files = sys.argv[1], float(sys.argv[2]), sys.argv[3:]
crops = []
for f in files:
    im = QImage(f)
    c = im.copy(bbox(im))
    crops.append((f.rsplit("/", 1)[-1][:-4], c.scaled(int(c.width() * scale), int(c.height() * scale),
                                                        Qt.AspectRatioMode.KeepAspectRatio,
                                                        Qt.TransformationMode.SmoothTransformation)))
cols = 2
cw = max(c.width() for _, c in crops)
ch = max(c.height() for _, c in crops) + 30
rows = (len(crops) + cols - 1) // cols
sheet = QImage(cw * cols + 10 * (cols + 1), ch * rows + 10 * (rows + 1), QImage.Format.Format_RGB32)
sheet.fill(QColor("#808080"))
p = QPainter(sheet)
p.setFont(QFont(_ui_family(), 14))
for i, (name, c) in enumerate(crops):
    x = 10 + (i % cols) * (cw + 10)
    y = 10 + (i // cols) * (ch + 10)
    p.drawText(x, y + 18, name)
    p.drawImage(x, y + 26, c)
p.end()
sheet.save(out)
print(out, sheet.width(), sheet.height())
