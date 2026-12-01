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
import popup as P  # noqa: E402

CODES = [P.G_MORE, P.G_PIN, P.G_SEARCH, P.G_FILE, P.G_FOLDER]
DRAW = P.draw_glyph
# ----

for code in CODES:
    slot = assets.slot_for_code(code)
    ok(slot is not None, "U+%04X has a shared slot (%s)" % (code, slot))
    n, tinted = drawn(DRAW, code, 16)
    ok(n > 6 and tinted, "U+%04X (%s) draws a picture in the asked colour (%d px)" % (code, slot, n))
# the tray icon is the shared slot symbol.clipboard at every tray size, and icons/tray-*.png are its renders
import trayicon  # noqa: E402
from nfua_common.qt import assets as qassets  # noqa: E402


def ink_of(img):
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    return {(x, y) for y in range(img.height()) for x in range(img.width()) if img.pixelColor(x, y).alpha() > 96}


def _solid_runs(alphas):
    runs, cur = [], 0
    for a in alphas:
        if a == 255:
            cur += 1
        elif cur:
            runs.append(cur)
            cur = 0
    if cur:
        runs.append(cur)
    return runs


ok(trayicon.SLOT == "symbol.clipboard", "the tray icon's slot is symbol.clipboard (%s)" % trayicon.SLOT)
ok(trayicon.stroke_width(16) == 1 and trayicon.stroke_width(32) == 2,
   "1.0 px logical stroke: 1 px @ 100%% (16), 2 px @ 200%% (32) -> (%d, %d)"
   % (trayicon.stroke_width(16), trayicon.stroke_width(32)))

import math  # noqa: E402
for size in trayicon.SIZES:
    pm = trayicon.tray_pixmap(size, "#ff0000").toImage()
    a = ink_of(pm)
    tinted = all(abs(pm.pixelColor(x, y).red() - 255) < 60 and pm.pixelColor(x, y).green() < 60
                 and pm.pixelColor(x, y).blue() < 60 for x, y in a)
    ok(len(a) > 6 and tinted, "tray icon %d px: harmonized monochrome icon in asked colour (%d px)" % (size, len(a)))
    png = QImage(os.path.join(ROOT, "icons", "tray-%d.png" % size))
    c, d = ink_of(png), ink_of(trayicon.tray_pixmap(size).toImage())
    iou = len(c & d) / float(len(c | d) or 1)
    ok(iou >= 0.8, "icons/tray-%d.png is a render of it (ink overlap %.2f)" % (size, iou))

    # M-124 visual stroke regression: crisp integer-snapped H/V walls at exact 1.0 px logical thickness
    bi = trayicon._builtin_tray_pixmap(size, "#ffffff").toImage().convertToFormat(QImage.Format.Format_ARGB32)
    t = trayicon.stroke_width(size)
    sc = size / 16.0
    h = int(math.floor(14.0 * sc + 0.5))
    cy = (size - h) // 2
    ch = max(3 * t, int(math.floor(3.0 * sc + 0.5)))
    bw = int(math.floor(10.0 * sc + 0.5))
    if (size - bw) % 2:
        bw += 1 if bw <= 10.0 * sc else -1
    bx = (size - bw) // 2
    cw = max(3 * t, int(math.floor(4.0 * sc + 0.5)))
    if (size - cw) % 2:
        cw += 1 if cw <= 4.0 * sc else -1
    cx = (size - cw) // 2
    by = cy + t
    gx0, gx1 = cx - t, cx + cw + t
    R = min((gx0 - bx) - max(1, t // 2), max(t, int(math.floor(1.2 * sc + 0.5))))
    ly1 = int(math.floor(7.0 * sc + 0.5))
    clear_y = (cy + ch + ly1) // 2

    row_a = [bi.pixelColor(x, clear_y).alpha() for x in range(size)]
    col_a = [bi.pixelColor(size // 2, y).alpha() for y in range(size)]
    center_ok = all(v in (0, 255) for v in col_a) and _solid_runs(col_a) == [t, t, t, t, t]
    clip_top_ok = all(
        all(bi.pixelColor(x, y).alpha() in (0, 255) for x in range(size))
        and _solid_runs([bi.pixelColor(x, y).alpha() for x in range(size)]) == [cw]
        for y in range(cy, cy + t)
    )
    clip_side_ok = all(
        all(bi.pixelColor(x, y).alpha() in (0, 255) for x in range(cx - t, cx + cw + t))
        and _solid_runs([bi.pixelColor(x, y).alpha() for x in range(cx, cx + cw)]) == [t, t]
        for y in range(cy + t, cy + ch - t)
    )
    clip_bot_ok = all(
        bi.pixelColor(x, y).alpha() == 255
        for y in range(cy + ch - t, cy + ch) for x in range(cx, cx + cw)
    )
    body_top_ok = (
        gx0 > bx + R and bx + bw - R > gx1
        and all(bi.pixelColor(x, y).alpha() == 255
                for y in range(by, by + t)
                for x in list(range(bx + R, gx0)) + list(range(gx1, bx + bw - R)))
    )
    sides_ok = all(v in (0, 255) for v in row_a) and _solid_runs(row_a) == [t, t]
    has_corner_aa = any(0 < bi.pixelColor(x, y).alpha() < 255 for y in range(size) for x in range(size))
    ok(center_ok and clip_top_ok and clip_side_ok and clip_bot_ok and body_top_ok and sides_ok and has_corner_aa,
       "tray icon %d px: crisp %d px H/V walls (center=%s clip=%s/%s/%s top=%s sides=%s) with AA on corners"
       % (size, t, center_ok, clip_top_ok, clip_side_ok, clip_bot_ok, body_top_ok, sides_ok))

# Verify 1x (16 px) and 2x (32 px) centered optical height (14 px @ 1x, 28 px @ 2x)
for size, want_h in ((16, 14), (32, 28)):
    bi = trayicon._builtin_tray_pixmap(size, "#ffffff").toImage().convertToFormat(QImage.Format.Format_ARGB32)
    ys = [y for y in range(size) if any(bi.pixelColor(x, y).alpha() > 0 for x in range(size))]
    got_h = (ys[-1] - ys[0] + 1) if ys else 0
    ok(got_h == want_h and ys[0] == (size - want_h) // 2,
       "tray icon %d px: optical height %d px centered (ys=%d..%d)" % (size, want_h, ys[0], ys[-1]))

# nfua_common.assets user override is preserved
import tempfile
with tempfile.TemporaryDirectory(prefix="nfua-clip-override.") as td:
    svg = os.path.join(td, "custom.svg")
    with open(svg, "w") as f:
        f.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6" fill="currentColor"/></svg>')
    ic_json = os.path.join(td, "icons.json")
    import json
    with open(ic_json, "w") as f:
        json.dump({"format": assets.USER_FORMAT, "slots": {"symbol.clipboard": {"source": svg, "tint": True}}}, f)
    old_env = os.environ.get("NFUA_ICONS_FILE")
    os.environ["NFUA_ICONS_FILE"] = ic_json
    try:
        ref = QImage(16, 16, QImage.Format.Format_ARGB32_Premultiplied)
        ref.fill(Qt.GlobalColor.transparent)
        p = QPainter(ref)
        qassets.draw_slot(p, "symbol.clipboard", 8, 8, 16, "#ff0000", 1.0)
        p.end()
        got = trayicon.tray_pixmap(16, "#ff0000").toImage()
        ok(ink_of(got) == ink_of(ref), "nfua_common.assets override is preserved for symbol.clipboard")
    finally:
        if old_env is None:
            os.environ.pop("NFUA_ICONS_FILE", None)
        else:
            os.environ["NFUA_ICONS_FILE"] = old_env
FONTS = os.path.join(ROOT, "fonts")
carried = sorted(f for f in os.listdir(FONTS) if f.lower().endswith((".ttf", ".otf"))) if os.path.isdir(FONTS) else []
ok(not carried, "no icon-font file carried in fonts/: %s" % carried)
loaders = sorted(os.path.relpath(os.path.join(dp, f), ROOT) for dp, ds, fs in os.walk(ROOT)
                 if not os.path.relpath(dp, ROOT).split(os.sep)[0] in ("tests", ".git")
                 for f in fs if f.endswith(".py") and "addApplicationFont" in open(os.path.join(dp, f), errors="replace").read())
ok(not loaders, "no application font loaded for symbols: %s" % loaders)
print("symbols: %d passed, %d failed" % (PASS, len(FAIL)))
testing.qt_exit(1 if FAIL else 0)
