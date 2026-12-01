#!/usr/bin/env python3
"""The app's symbols are the library's shared slots (nfua_common 0.2.13: the user's System UI Line set,
a Fluent stand-in for a gap), not glyphs of a bundled icon font: every old code point it uses has a
slot, each draws a picture in the asked colour, and no icon-font file is carried. Offscreen, no window."""
import os
import pwd
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.environ.get('WIN10COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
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
import widgets as W  # noqa: E402
import copydialog as C  # noqa: E402

CODES = sorted({W.G_BACK, W.G_FWD, W.G_UP, W.G_DOWN, W.G_RIGHT, W.G_REFRESH, W.G_SEARCH, W.G_CANCEL,
                C.G_PAUSE, C.G_PLAY, C.G_CANCEL, C.G_CHEV_UP, C.G_CHEV_DOWN, C.G_CHECK, C.G_SKIP, C.G_BOTH})
DRAW = W.draw_glyph
# ----

for code in CODES:
    slot = assets.slot_for_code(code)
    ok(slot is not None, "U+%04X has a shared slot (%s)" % (code, slot))
    n, tinted = drawn(DRAW, code, 16)
    ok(n > 6 and tinted, "U+%04X (%s) draws a picture in the asked colour (%d px)" % (code, slot, n))

# the tab strip's close button is a cached picture: a new name, so no old icon-font render is reused
home = tempfile.mkdtemp(prefix="explorer-symbols-")
MOVED = ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME")
saved = {k: os.environ.get(k) for k in MOVED}
os.environ["HOME"] = home
for k, sub in (("XDG_CONFIG_HOME", ".config"), ("XDG_CACHE_HOME", ".cache"), ("XDG_DATA_HOME", ".local/share"),
               ("XDG_STATE_HOME", ".local/state")):
    os.environ[k] = os.path.join(home, sub)
try:
    png = W.glyph_png(W.G_CANCEL, 10, "#ff0000", "tab_close")
    ok(png.startswith(home + os.sep) and os.path.basename(png) == "tab_close-sym-ffff0000.png" and QImage(png).width() == 20,
       "glyph_png draws the symbol into its own -sym- file (%s)" % os.path.basename(png))
finally:
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    for dp, ds, fs in os.walk(home, topdown=False):
        for f in fs:
            os.unlink(os.path.join(dp, f))
        os.rmdir(dp)
FONTS = os.path.join(ROOT, "fonts")
carried = sorted(f for f in os.listdir(FONTS) if f.lower().endswith((".ttf", ".otf"))) if os.path.isdir(FONTS) else []
ok(not carried, "no icon-font file carried in fonts/: %s" % carried)
loaders = sorted(os.path.relpath(os.path.join(dp, f), ROOT) for dp, ds, fs in os.walk(ROOT)
                 if not os.path.relpath(dp, ROOT).split(os.sep)[0] in ("tests", ".git")
                 for f in fs if f.endswith(".py") and "addApplicationFont" in open(os.path.join(dp, f), errors="replace").read())
ok(not loaders, "no application font loaded for symbols: %s" % loaders)
print("symbols: %d passed, %d failed" % (PASS, len(FAIL)))
testing.qt_exit(1 if FAIL else 0)
