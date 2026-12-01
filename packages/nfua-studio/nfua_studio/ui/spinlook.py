"""Clear up / down buttons for number and time boxes (QSpinBox, QDoubleSpinBox, QTimeEdit,
QDateEdit): two stacked buttons with their own border and background in the theme's button
colours, a solid arrow in the text colour, hover / pressed states, a dimmed arrow when the box
is disabled or the value is at its end. Without these rules a style sheet that styles the box
leaves Qt's fallback: two faint lines, nearly invisible at 200 %.

Kept small and local on purpose (the same file lives in several apps) so a shared library
version can replace it later. The arrows are drawn here as pixel-exact triangles into the
app's cache folder (no picked icon files); a style sheet names them through `url(...)`.

    css = spinlook.spin_css(colours, scale=2, font_px=24, folder=paths.cache_dir("clock", "arrows"))

`scale` is the factor every logical size is multiplied by (model B: the session scale, Qt's
own scaling off; model A: pass 1 and the @2x twins are used by Qt).
"""

import os

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QImage

VERSION = 1                                    # part of the file name: a changed drawing gets new files
BOXES = ("QSpinBox", "QDoubleSpinBox", "QTimeEdit", "QDateEdit", "QDateTimeEdit")


def arrow_image(direction, half, colour, ratio=1):
    """A solid triangle pointing `direction` ("up" / "down"): `half` rows high, 2 * half
    pixels wide (times `ratio`), each row one pixel narrower on each side: hard edges, no blur."""
    h = max(2, int(round(half * ratio)))
    w = 2 * h
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    col = QColor(colour)
    for row in range(h):
        k = row if direction == "up" else h - 1 - row      # k = 0 is the tip (2 px wide)
        for x in range(h - 1 - k, h + 1 + k):
            img.setPixelColor(x, row, col)
    return img


def _file(direction, half, colour, base):
    stem = os.path.join(base, "spin-%s-%s-%d-v%d" % (direction, str(colour).lstrip("#").lower(),
                                                     int(half), VERSION))
    for ratio, suffix in ((1, ""), (2, "@2x")):
        path = stem + suffix + ".png"
        if not os.path.exists(path):
            tmp = "%s.%d.tmp" % (path, os.getpid())
            if not arrow_image(direction, half, colour, ratio).save(tmp, "PNG"):
                raise OSError("spinlook: could not write %s" % tmp)
            os.replace(tmp, path)
    return stem + ".png"


def arrow_files(half, colour, folder):
    """{"up": path, "down": path} of arrows `half` px high in `colour` (drawn when missing)."""
    os.makedirs(folder, exist_ok=True)
    return {d: _file(d, half, colour, folder) for d in ("up", "down")}


def sizes(scale=1.0, font_px=None):
    """The pixel sizes the rules use: button width, arrow height (never under the x-height of
    the text: ~0.52 of the font's pixel size), border."""
    s = float(scale or 1.0)
    font_px = font_px or 12 * s
    half = max(int(round(6 * s)), int(round(font_px * 0.52)))
    return {"button": max(int(round(18 * s)), 2 * half + int(round(6 * s))), "half": half,
            "border": max(1, int(round(s))), "min_height": 2 * half + int(round(10 * s))}


def spin_css(c, scale=1.0, font_px=None, folder=None, boxes=BOXES):
    """The style-sheet rules for the buttons of every box type in `boxes`. `c` is the colour
    table (theme.DARK / LIGHT plus app overrides): button, button_hover, button_border,
    button_border_hover, pressed, text, text_disabled, button_border_disabled."""
    z = sizes(scale, font_px)
    folder = folder or os.path.join(os.path.expanduser("~/.cache"), "nfua", "spin-arrows")
    on = arrow_files(z["half"], c["text"], folder)
    off = arrow_files(z["half"], c["text_disabled"], folder)
    d = dict(c, w=z["button"], b=z["border"], aw=2 * z["half"], ah=z["half"], mh=z["min_height"],
             up=on["up"], down=on["down"], up_off=off["up"], down_off=off["down"])
    out = []
    for box in boxes:
        d["x"] = box
        out.append("""
%(x)s { padding-right:%(w)dpx; min-height:%(mh)dpx; }
%(x)s::up-button, %(x)s::down-button { subcontrol-origin:padding; width:%(w)dpx;
    background:%(button)s; border:none; border-left:%(b)dpx solid %(button_border)s; }
%(x)s::up-button { subcontrol-position:top right; border-bottom:%(b)dpx solid %(button_border)s; }
%(x)s::down-button { subcontrol-position:bottom right; }
%(x)s::up-button:hover, %(x)s::down-button:hover { background:%(button_hover)s; }
%(x)s::up-button:pressed, %(x)s::down-button:pressed { background:%(pressed)s; }
%(x)s::up-button:disabled, %(x)s::down-button:disabled { border-color:%(button_border_disabled)s; }
%(x)s::up-arrow { image:url(%(up)s); width:%(aw)dpx; height:%(ah)dpx; }
%(x)s::down-arrow { image:url(%(down)s); width:%(aw)dpx; height:%(ah)dpx; }
%(x)s::up-arrow:disabled, %(x)s::up-arrow:off { image:url(%(up_off)s); }
%(x)s::down-arrow:disabled, %(x)s::down-arrow:off { image:url(%(down_off)s); }
""" % d)
    return "".join(out)
