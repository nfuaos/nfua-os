#!/usr/bin/env python3
"""Make the Uninstall a program icon again: the PNG files and the comparison sheet.

    python3 make_icons.py            icons/nfua-programs-<size>.png for every size and
                                     shots/icon-sheet.png (old and new side by side)
    python3 make_icons.py --check    exit 1 when the files in icons/ are not what the drawing gives

The drawing is appicon.py (one pixel grid per size). Nothing is shown on a screen: Qt runs
off screen. `install.py` installs the files of icons/ into the hicolor icon folders.
"""

import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                    # noqa: E402,F401
from nfua_common.qt import widgets             # noqa: E402

APP = wire.APP
OUT = os.path.join(HERE, "icons")
SHEET = os.path.join(HERE, "shots", "icon-sheet.png")
GROUNDS = (("on white", "#ffffff", "#202020"), ("on the taskbar (#101010)", "#101010", "#e0e0e0"),
           ("on the start menu (#555555)", "#555555", "#f0f0f0"))
ZOOM = 8
ZOOMED = (16, 22, 24, 32, 48)


def png(img):
    return widgets.png_bytes(img, img.width())


def files():
    import appicon
    return {s: png(appicon.image(s)) for s in appicon.SIZES}


def sheet():
    from PyQt6.QtCore import QRect, Qt
    from PyQt6.QtGui import QColor, QFont, QImage, QPainter
    import appicon
    import icons
    sizes = appicon.SIZES
    pad, gap, text_h = 24, 16, 22
    row1 = sum(sizes) + gap * (len(sizes) - 1)
    rowz = sum(s * ZOOM for s in ZOOMED) + gap * (len(ZOOMED) - 1)
    width = pad * 2 + max(row1 * 2 + 80, rowz)
    band_h = pad + text_h + (text_h + 256) + gap + 2 * (text_h + 48 * ZOOM + gap) + pad
    img = QImage(width, band_h * len(GROUNDS), QImage.Format.Format_RGB32)
    p = QPainter(img)
    from nfua_common import fonts
    f = QFont(fonts.family("ui"))
    f.setPixelSize(15)
    f.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
    p.setFont(f)
    drawings = (("old", lambda s: icons.image("app_old", s)), ("new", appicon.image))
    for b, (title, ground, ink) in enumerate(GROUNDS):
        top = b * band_h
        p.fillRect(QRect(0, top, width, band_h), QColor(ground))
        p.setPen(QColor(ink))
        y = top + pad
        p.drawText(pad, y + 15, "Uninstall a program icon, %s: every size at 1x; 16 to 48 also at %dx (nearest neighbour)" % (title, ZOOM))
        y += text_h
        for k, (name, draw) in enumerate(drawings):
            x = pad + k * (row1 + 80)
            p.drawText(x, y + 15, "%s, 1x: %s" % (name, " ".join(str(s) for s in sizes)))
            for s in sizes:
                p.drawImage(x, y + text_h + 256 - s, draw(s))
                x += s + gap
        y += text_h + 256 + gap
        for name, draw in drawings:
            p.drawText(pad, y + 15, "%s, %dx" % (name, ZOOM))
            x = pad
            for s in ZOOMED:
                big = draw(s).scaled(s * ZOOM, s * ZOOM, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
                p.drawImage(x, y + text_h + (48 - s) * ZOOM, big)
                x += s * ZOOM + gap
            y += text_h + 48 * ZOOM + gap
    p.end()
    os.makedirs(os.path.dirname(SHEET), exist_ok=True)
    img.save(SHEET)
    return SHEET


def main(args):
    _qa = widgets.offscreen_gui_app(APP + "-icons")
    made = files()
    if args[:1] == ["--check"]:
        bad = []
        for s, data in made.items():
            try:
                with open(os.path.join(OUT, "%s-%d.png" % (APP, s)), "rb") as f:
                    if f.read() != data:
                        bad.append(s)
            except OSError:
                bad.append(s)
        print("icons/ is up to date" if not bad else "icons/ differs from the drawing for: %s" % bad)
        return 1 if bad else 0
    os.makedirs(OUT, exist_ok=True)
    for s, data in made.items():
        with open(os.path.join(OUT, "%s-%d.png" % (APP, s)), "wb") as f:
            f.write(data)
    print("wrote %d files to %s" % (len(made), OUT))
    print("sheet: %s" % sheet())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
