#!/usr/bin/env python3
"""Settings' symbols are the library's shared slots (nfua_common 0.2.13: the user's System UI Line set,
a Fluent stand-in for a gap), not glyphs of a bundled icon font:
  - every code point the app draws as a sign (toolbars, Control Panel bar, Sound / Network / Update /
    Sign-in / Accounts, list grip, quick-action tiles, the pages without a picture) has a slot, draws in
    the asked colour, and controls.glyph_pixmap gives its measured ink inside the cell;
  - every page / category code without a slot is only the fallback behind the user's own Settings
    Line / Sharp picture, which exists in both looks;
  - no icon-font file is carried and no application font is loaded.
Offscreen, no window, reads only the app's own files."""
import glob
import os
import re
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401  (finds the library)
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
from nfua_common import assets, testing  # noqa: E402
import controls  # noqa: E402
import iconlook  # noqa: E402
import pages  # noqa: E402

PASS, FAIL = 0, []


def ok(cond, what):
    global PASS
    if cond:
        PASS += 1
        print("PASS", what)
    else:
        FAIL.append(what)
        print("FAIL", what)


def drawn(code, size, colour="#ff0000"):
    """(painted pixels, all of them COLOUR) of controls.draw_symbol on a clear image."""
    img = QImage(64, 64, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    controls.draw_symbol(p, code, 32, 32, size, colour)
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


def has_picture(name):
    return bool(name) and all(os.path.isfile(os.path.join(ROOT, "settingsicons", st, name + ".svg"))
                              for st, _ in iconlook.STYLES)


# the page list: a page / category with the user's picture in both looks may have a code without a slot
reg = pages.registry()
pictured, entries = set(), []
for cat in reg.categories:
    entries.append(("category", cat.id, cat.icon, iconlook.CATEGORY.get(cat.id)))
    for pg in cat.pages:
        entries.append(("page", pg.id, pg.icon, iconlook.PAGE.get(pg.id)))
for kind, ident, code, pic in entries:
    slot = assets.slot_for_code(code) if code else None
    if has_picture(pic):
        pictured.add(code)
    ok(has_picture(pic) or slot, "%s %s: the user's picture (%s) or a shared slot (%s)" % (kind, ident, pic, slot))
ok(has_picture(iconlook.UI["home"]) and has_picture(iconlook.UI["back"]), "Home and Back rows have their pictures")
APP = open(os.path.join(ROOT, "app.py")).read()
for code, pic in re.findall(r'Row\(0x([0-9A-Fa-f]{4}), "[^"]*", \d+, icon="([^"]+)"', APP):     # the left pane's Home row
    ok(has_picture(pic), "row U+%s: the user's picture %s" % (code.upper(), pic))
    pictured.add(int(code, 16))

# every other code point in the app's own files is drawn as a sign
codes = set()
for f in glob.glob(os.path.join(ROOT, "*.py")) + glob.glob(os.path.join(ROOT, "pages", "*.py")):
    codes |= {int(m, 16) for m in re.findall(r"\b0x([EeFf][0-9A-Fa-f]{3})\b", open(f, errors="replace").read())}
signs = sorted(c for c in codes if c not in pictured or assets.slot_for_code(c))
ok(len(signs) >= 40, "%d code points drawn as signs" % len(signs))
for code in signs:
    slot = assets.slot_for_code(code)
    ok(slot is not None, "U+%04X has a shared slot (%s)" % (code, slot))
    n, tinted = drawn(code, 16)
    ok(n > 6 and tinted, "U+%04X (%s) draws a picture in the asked colour (%d px)" % (code, slot, n))
    for dpr in (1.0, 2.0):
        pm = controls.glyph_pixmap(code, 16, "#ffffff", dpr, (18, 18))
        ok(pm is not None and 0 < pm.width() <= 18 * dpr - 2 and 0 < pm.height() <= 18 * dpr - 2,
           "U+%04X glyph_pixmap at %gx: measured ink inside the 18 px cell (%s)"
           % (code, dpr, pm and (pm.width(), pm.height())))
ok(controls.glyph_pixmap(0xE770, 16, "#ffffff", 1.0, (18, 18)) is None,
   "a code without a slot gives no pixmap (the user's picture is drawn instead)")

FONTS = os.path.join(ROOT, "fonts")
carried = sorted(f for f in os.listdir(FONTS) if f.lower().endswith((".ttf", ".otf"))) if os.path.isdir(FONTS) else []
ok(not carried, "no icon-font file carried in fonts/: %s" % carried)
loaders = sorted(os.path.relpath(os.path.join(dp, f), ROOT) for dp, ds, fs in os.walk(ROOT)
                 if not os.path.relpath(dp, ROOT).split(os.sep)[0] in ("tests", ".git")
                 for f in fs if f.endswith(".py") and "addApplicationFont" in open(os.path.join(dp, f), errors="replace").read())
ok(not loaders, "no application font loaded for symbols: %s" % loaders)
print("symbols: %d passed, %d failed" % (PASS, len(FAIL)))
testing.qt_exit(1 if FAIL else 0)
