"""Compositor and Ventilation tiles draw the user's System UI Line pictures (library slots
symbol.tile-compositor / symbol.tile-ventilation, tinted with the tile's text colour); the other
tiles keep their drawn icons; a slot that does not resolve (or resolves only to the library's
Fluent stand-in) falls back to the drawn icon.

    python3 tests/test_tile_slots.py dark|light    # shots/tile-slots-<mode>.png (before / after)

Stub backends only (NFUA_AC_STUB)."""
import os
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)    # exactly 200 %: QT_SCALE_FACTOR=2 alone (common)
os.environ["QT_SCALE_FACTOR"] = "2"
import common
from common import check
from nfua_common import testing
import json
import os
import sys

MODE = sys.argv[1] if len(sys.argv) > 1 else "dark"
STUB = os.environ["NFUA_AC_STUB"]
json.dump({"v": 3, "tiles": ["compositor", "ventilation", "settings", "network", "dnd", "mic", "screen_off", "clipboard"]},
          open(os.environ["NFUA_AC_CONFIG"], "w"))
open(os.path.join(STUB, "network"), "w").write("Wired")

from PyQt6.QtCore import QRect  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
import actioncenter  # noqa: E402
import icons  # noqa: E402
import panel as P  # noqa: E402

d = actioncenter.Daemon(app)
p = d.panel
p.open()
p.resize(396, 1040)
p.relayout()
dpr = p.devicePixelRatioF()
check(dpr == 2.0, "200 % (QT_SCALE_FACTOR=2)", dpr)


def tile_rect(tid):
    return next(r for t, r in p._tile_rects() if t is not None and t.id == tid)


def set_on(tid, on):
    t = d.all_tiles[tid]
    p.tile_states[tid] = t.state(on)
    p.hover = None


def grab_tiles(on):
    for tid in ("compositor", "ventilation", "network"):
        set_on(tid, on)
    img = p.grab().toImage()
    out = {}
    for tid in ("compositor", "ventilation", "settings"):
        r = tile_rect(tid)
        out[tid] = img.copy(int(r.x() * dpr), int(r.y() * dpr), int(r.width() * dpr), int(r.height() * dpr))
    return out


def icon_box(img):
    """The 18 px icon box (centre r.x()+20, r.y()+19) of a tile crop, in device pixels."""
    return img.copy(int(11 * dpr), int(10 * dpr), int(18 * dpr), int(18 * dpr))


def colours(img):
    return {img.pixelColor(x, y).name() for x in range(img.width()) for y in range(img.height())}


# ---------------------------------------------------------------- before: the drawn icons
saved = dict(icons.TILE_SLOTS)
icons.TILE_SLOTS.clear()
before = {on: grab_tiles(on) for on in (False, True)}
icons.TILE_SLOTS.update(saved)

# ---------------------------------------------------------------- after: the slots
from nfua_common import assets  # noqa: E402
for sid in saved.values():
    r = assets.resolve(sid, 24)
    check(r.kind == "file" and r.step in icons.OWN_STEPS and r.tint, f"{sid}: our own picture, tinted", r)
icons.counts.update(slot=0, drawn=0)
after = {on: grab_tiles(on) for on in (False, True)}
check(icons.counts["slot"] >= 4, "compositor + ventilation drawn from the slots (on and off)", icons.counts)
for on in (False, True):
    for tid in ("compositor", "ventilation"):
        check(before[on][tid] != after[on][tid], f"{tid} {'on' if on else 'off'}: the picture changed")
        fg = (P.C_ON_ACCENT if on else P.C_TEXT).name()
        cs = colours(icon_box(after[on][tid]))
        check(fg in cs, f"{tid} {'on' if on else 'off'}: tinted with the tile's text colour {fg}", sorted(cs)[:6])
    check(before[on]["settings"] == after[on]["settings"], f"other tiles unchanged ({'on' if on else 'off'})")

# ---------------------------------------------------------------- fallbacks
from nfua_common.qt import assets as qassets  # noqa: E402
real = qassets.draw_slot
qassets.draw_slot = lambda *a, **k: False          # the slot draws nothing
try:
    fb = grab_tiles(False)
finally:
    qassets.draw_slot = real
check(fb["compositor"] == before[False]["compositor"] and fb["ventilation"] == before[False]["ventilation"],
      "a slot that draws nothing: the drawn icon")
icons._ok.clear()
real_resolve = assets.resolve
assets.resolve = lambda sid, size=None, tint=None, manifest=None: assets.Resolved(sid, "glyph", "fallback", tint=True, size=size)
try:
    fb2 = grab_tiles(False)
finally:
    assets.resolve = real_resolve
    icons._ok.clear()
check(fb2["compositor"] == before[False]["compositor"], "only the library's Fluent stand-in: the drawn icon, not the stand-in")

# ---------------------------------------------------------------- the before / after picture
SHOTS = os.path.join(common.ROOT, "shots")
os.makedirs(SHOTS, exist_ok=True)
w, h = before[False]["compositor"].width(), before[False]["compositor"].height()
pad = 16
sheet = QImage(4 * (w + pad) + pad, 2 * (h + pad) + pad, QImage.Format.Format_ARGB32)
sheet.fill(P.C_BG)
qp = QPainter(sheet)
for row, src in enumerate((before, after)):
    col = 0
    for tid in ("compositor", "ventilation"):
        for on in (False, True):
            qp.drawImage(pad + col * (w + pad), pad + row * (h + pad), src[on][tid])
            col += 1
qp.end()
path = os.path.join(SHOTS, f"tile-slots-{MODE}.png")
sheet.save(path)
check(os.path.getsize(path) > 0, "picture written: top row before (drawn), bottom row after (slots); off, on per tile")
p.close()
testing.qt_exit(common.done(f"tile slots {MODE}"))
