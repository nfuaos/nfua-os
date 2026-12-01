#!/usr/bin/env python3
"""The app's symbols are the library's shared slots (nfua_common 0.2.13: the user's System UI Line set,
a Fluent stand-in for a gap), not glyphs of a bundled icon font: every old code point it uses has a
slot, each draws a picture in the asked colour, and no icon-font file is carried. Offscreen, no window."""
import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
try:
    import wire  # noqa: F401  (finds the library)
except ImportError:
    if os.environ.get("NFUA_COMMON"):
        sys.path.insert(0, os.environ["NFUA_COMMON"])
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QPainter  # noqa: E402

app = QGuiApplication([])
from nfua_common import assets, testing  # noqa: E402

PASS, FAIL = 0, []


def ok(cond, what):
    global PASS
    if cond:
        PASS += 1
        print("PASS", what)
    else:
        FAIL.append(what)
        print("FAIL", what)


def drawn(draw, code, size, colour="#ff0000"):
    """(painted pixels, all of them COLOUR) of draw(painter, code, cx, cy, size, colour) on a clear image."""
    img = QImage(64, 64, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    draw(p, code, 32, 32, size, colour)
    p.end()
    n = same = 0
    want = QColor(colour)
    for y in range(64):
        for x in range(64):
            c = img.pixelColor(x, y)
            if c.alpha() > 128:
                n += 1
                same += abs(c.red() - want.red()) + abs(c.green() - want.green()) + abs(c.blue() - want.blue()) < 60
    return n, same == n


# ---- what this app draws
import style as S  # noqa: E402

CODES = [0xE71C, 0xE897, 0xED25, 0xE7B3, 0xE8A1, 0xE8A0, 0xE89F]   # the old glyphs of its own former slots


def DRAW(p, code, cx, cy, size, colour):
    return S.draw_glyph(p, assets.slot_for_code(code), cx, cy, size, colour)


SLOTS = (S.G_FILTER, S.G_HELP, S.G_OPEN, S.G_EYE, S.G_PAGE, S.G_PANE_OPEN, S.G_PANE_CLOSE)
# ----

for code in CODES:
    slot = assets.slot_for_code(code)
    ok(slot is not None, "U+%04X has a shared slot (%s)" % (code, slot))
    n, tinted = drawn(DRAW, code, 16)
    ok(n > 6 and tinted, "U+%04X (%s) draws a picture in the asked colour (%d px)" % (code, slot, n))
ok(all(s and s.startswith("symbol.") for s in SLOTS), "every symbol is a shared slot: %s" % (SLOTS,))
FONTS = os.path.join(ROOT, "fonts")
carried = sorted(f for f in os.listdir(FONTS) if f.lower().endswith((".ttf", ".otf"))) if os.path.isdir(FONTS) else []
ok(not carried, "no icon-font file carried in fonts/: %s" % carried)
loaders = sorted(os.path.relpath(os.path.join(dp, f), ROOT) for dp, ds, fs in os.walk(ROOT)
                 if not os.path.relpath(dp, ROOT).split(os.sep)[0] in ("tests", ".git")
                 for f in fs if f.endswith(".py") and "addApplicationFont" in open(os.path.join(dp, f), errors="replace").read())
ok(not loaders, "no application font loaded for symbols: %s" % loaders)
print("symbols: %d passed, %d failed" % (PASS, len(FAIL)))
testing.qt_exit(1 if FAIL else 0, app=app)
