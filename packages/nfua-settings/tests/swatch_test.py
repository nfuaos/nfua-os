#!/usr/bin/env python3
"""Personalisation > Colours, the accent swatches (user bug 2026-11-20: picking a swatch in another row made that row
taller and moved the grid). In the real Settings window with its style sheet, in the mode and at the scale the
harness line pins (dark / light x 1x / 2x in tests/all.sh): one pick in every row; every swatch keeps its geometry to the pixel, the
frame shows only on the picked one, drawn inside its cell with the gap. Sandbox HOME / theme.json only."""
import os
import sys

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    os.environ.pop(k)                       # the desktop's own process: the gate lets the sandbox file through
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
import fixtures  # noqa: E402
fixtures.seed(W)
from PyQt6.QtCore import QPoint  # noqa: E402
from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
import accentpage  # noqa: E402
import app as appmod  # noqa: E402
import look  # noqa: E402
import pages  # noqa: E402
import settingsicons as si  # noqa: E402
import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


qapp = appmod.make_app()
win = appmod.SettingsWindow(pages.registry())
win.resize(1130, 900)
win.show()
QTest.qWaitForWindowExposed(win)
win.open_page("colours")
QTest.qWait(200)
aw = win.widget_for("colours.accent").control
dpr = win.devicePixelRatioF()
print("scale %.2f" % dpr)
if not si.accent_supported():
    print("note: the library has no accent: nothing to pick")
    sys.exit(0)


def geometry():
    return {c: (b.mapTo(win, QPoint(0, 0)), b.size()) for c, b in aw.swatches.items()}


def pixel(b, x, y):
    """The device pixel at logical (x, y) of swatch b as drawn in the window."""
    img = win.grab().toImage()
    o = b.mapTo(win, QPoint(0, 0))
    return QColor(img.pixel(int(round((o.x() + x) * dpr)), int(round((o.y() + y) * dpr)))).name()


S, F, G = accentpage.SWATCH, accentpage.FRAME, accentpage.GAP
names = list(aw.swatches)
picks = [names[r * accentpage.COLS + (r * 2) % accentpage.COLS] for r in range(len(names) // accentpage.COLS)]
mode = look.MODE[0]
check("the mode pinned by the harness line is the one drawn", mode == (os.environ.get("NFUA_SHELL_THEME") or "dark"), mode)
print("mode %s" % mode)
if True:
    before = geometry()
    check("%s: every swatch %dx%d" % (mode, S, S), all(sz.width() == S and sz.height() == S for _p, sz in before.values()),
          str({c: (sz.width(), sz.height()) for c, (_p, sz) in before.items() if (sz.width(), sz.height()) != (S, S)}))
    ys = sorted({p.y() for p, _sz in before.values()})
    row3_last = before[names[accentpage.COLS * 4 - 1]][0]
    blk_pos = before["#000000"][0]
    blk_grid = aw.grid.getItemPosition(aw.grid.indexOf(aw.swatches["#000000"]))[:2]
    check("%s: all 37 swatches sit in 4 rows (no dangling 5th row) and #000000 sits in right-hand column with gap" % mode,
          len(ys) == 4 and aw.grid.rowCount() == 4 and blk_grid == (3, accentpage.COLS + 1)
          and blk_pos.y() == row3_last.y() and blk_pos.x() >= row3_last.x() + S + 8,
          str((ys, aw.grid.rowCount(), blk_grid, row3_last, blk_pos)))
    blk_edge = pixel(aw.swatches["#000000"], 0, S // 2)
    blk_mid = pixel(aw.swatches["#000000"], S // 2, S // 2)
    check("%s: #000000 contrast border matches mode" % mode,
          blk_mid == "#000000" and (blk_edge != "#000000" if mode == "dark" else blk_edge == "#000000"),
          (blk_edge, blk_mid))
    ink = QColor(look.col("s_text")).name()
    for c in picks:
        aw.swatches[c].click()
        QTest.qWait(120)
        check("%s: picked %s is the accent" % (mode, c), si.accent() == c, si.accent())
        now = geometry()
        moved = [k for k in names if now[k] != before[k]]
        check("%s: after picking %s no swatch moved or changed size" % (mode, c), not moved, str(moved[:5]))
        cur = [k for k in names if aw.swatches[k].property("current")]
        check("%s: only %s is current" % (mode, c), cur == [c], str(cur))
        b = aw.swatches[c]
        check("%s: %s frame in the text colour at the cell's edge" % (mode, c),
              pixel(b, 0, 0) == ink and pixel(b, S - 1, S - 1) == ink and pixel(b, F - 1, S // 2) == ink,
              "%s %s" % (pixel(b, 0, 0), ink))
        gap = pixel(b, F + G - 1, S // 2)
        check("%s: %s gap shows the page, colour inside" % (mode, c), gap not in (ink, c) and pixel(b, S // 2, S // 2) == c
              and pixel(b, F + G, S // 2) == c, "gap %s centre %s" % (gap, pixel(b, S // 2, S // 2)))
        other = aw.swatches[names[(names.index(c) + 1) % len(names)]]
        oc = other.colour
        check("%s: a neighbour has no frame (its colour to the edge)" % mode,
              pixel(other, 0, 0) == oc and pixel(other, S // 2, S // 2) == oc, pixel(other, 0, 0))
    win.grab().save(os.path.join(ROOT, "shots", "colours-swatches-%s-%dx.png" % (mode, int(round(dpr)))))
aw.reset.click()
QTest.qWait(100)
check("Reset back to the default", si.accent() == si.DEFAULT_ACCENT)
# ---- G8: Custom colour… in the mode in force (its HTML box was white on white in dark), one dialog, gone with the page
import controls  # noqa: E402
from PyQt6.QtWidgets import QAbstractSpinBox, QLineEdit  # noqa: E402
mode = look.MODE[0]
aw.custom.click()
QTest.qWait(200)
d = aw.dialog
boxes = [e for e in d.findChildren(QLineEdit) if not isinstance(e.parentWidget(), QAbstractSpinBox) and e.isVisible()]
check("%s: the colour dialog has its HTML box" % mode, len(boxes) == 1, str(len(boxes)))
if boxes:
    img = boxes[0].grab().toImage()
    bg = img.pixelColor(img.width() - int(6 * dpr), img.height() // 2)
    txt = QColor(boxes[0].palette().text().color())
    check("%s: the HTML box wears the field colour %s (not the light palette's white under %s text)"
          % (mode, look.K["s_field"], look.K["s_text"]), bg.name() == QColor(look.K["s_field"]).name(), bg.name())
    inks = {img.pixelColor(x, y).name() for x in range(int(4 * dpr), img.width() // 2) for y in range(img.height())}
    check("%s: ... its text in the text colour on it" % mode, QColor(look.K["s_text"]).name() in inks
          and QColor(look.K["s_text"]).name() != bg.name(), "%s" % sorted(inks)[:6])
aw.custom.click()
QTest.qWait(100)
check("Custom colour… again: the same dialog, not a second one", aw.dialog is d)
d.reject()
win.open_page("background")
QTest.qWait(200)
check("leaving the page takes its colour dialog with it (no colour reaches a gone page)", not controls.alive(d))
win.close()
print("swatch: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
testing.qt_exit(1 if fails else 0, threads=appmod.page_workers())
