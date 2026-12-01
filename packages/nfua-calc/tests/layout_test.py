#!/usr/bin/env python3
"""Resize and layout test (in process). Run only through tests/all.sh (shared harness nfua_common/testing/hidden.sh: private Xvfb, sandbox HOME).

Minimum size per mode / Programmer layout, no minimum-width lock after a mode switch while the
panel is docked, dock threshold and width, keys never clipped or overlapping at the minimum
size, long values wrapped instead of cut, automatic and forced Programmer layouts (and their
keys), the layout switch, saved layout, maximised state saved with the normal size, a grown
window kept on screen, the compact view, and the cost of one resize."""

import json
import os
import sys
import time

D = os.environ.get("DISPLAY", "")
if D in ("", ":0", ":0.0") or not os.environ.get("W"):
    sys.exit("refusing: run through tests/all.sh (shared hidden-screen harness) (DISPLAY=%r)" % D)

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
os.environ["NFUA_CALC_SCALE"] = "2"

import app  # noqa: E402
import ui  # noqa: E402
from nfua_common import testing  # noqa: E402
from PyQt6.QtCore import QRect, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402

PASS = 0
FAIL = []


def ok(cond, what):
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append(what)
        print("FAIL", what, flush=True)


def eq(got, want, what):
    ok(got == want, "%s: got %r, want %r" % (what, got, want))


qa = app.make_app(["nfua-calc"])
cfg = app.config_path()
ok(cfg.startswith(os.environ["W"]), "settings in the sandbox")
if os.path.exists(cfg):
    os.unlink(cfg)

w = app.MainWindow({})
w.show()
QTest.qWait(200)
std, prog, conv = w.std, w.prog, w.conv


def settle(ms=30):
    QTest.qWait(ms)


def size(wd, ht):
    w.resize(wd, ht)
    settle()


def visible_keys(root):
    return [b for b in root.findChildren(ui.KeyButton) if b.isVisible() and b.width() > 0]


def check_keys(label):
    """Every visible key: inside the window, at least 20x16 px, label fits, no overlaps."""
    keys = visible_keys(w)
    win = w.rect()
    rects = []
    bad = []
    for b in keys:
        r = QRect(b.mapTo(w, b.rect().topLeft()), b.size())
        if not win.contains(r):
            bad.append("%s outside %s" % (b.key_name, r))
        if b.width() < ui.px(10) or b.height() < ui.px(8):
            bad.append("%s too small %dx%d" % (b.key_name, b.width(), b.height()))
        t = b.text()
        if t:
            lines = t.count("\n") + 1
            sz = min(b.height() / lines, b.width() * 1.6) * b.ratio
            if b.maxpx:
                sz = min(sz, b.maxpx * ui.S)
            fs = ui.fit_size(b.fit_ref or t, b.width() - ui.px(8), sz, 7 * ui.S)
            if ui.text_width(t, fs) > b.width():
                bad.append("%s label cut" % b.key_name)
        rects.append((b, r))
    for i, (a, ra) in enumerate(rects):
        for b, rb in rects[i + 1:]:
            if ra.intersects(rb) and a.window() is b.window():
                bad.append("%s overlaps %s" % (a.key_name, b.key_name))
    ok(not bad, "%s: keys fit (%d keys) %s" % (label, len(keys), bad[:4]))


# ---------------------------------------------------------------- minimum sizes per mode
MINS = {"standard": (640, 1000), "programmer": (680, 1040), "converter": (640, 1000)}
for mode, (mw, mh) in MINS.items():
    w.set_mode(mode)
    settle()
    eq((w.minimumWidth(), w.minimumHeight()), (mw, mh), "minimum size %s" % mode)
    size(10, 10)
    eq((w.width(), w.height()), (mw, mh), "%s cannot go below its minimum" % mode)
    check_keys("%s at minimum" % mode)
    size(mw, mh + 400)
    check_keys("%s narrow and tall" % mode)
    size(mw + 600, mh)
    check_keys("%s wide and short" % mode)

# ---------------------------------------------------------------- the lock: mode switch while docked
w.set_mode("standard")
size(1500, 1100)
ok(w.dock.isVisible(), "standard docks at 1500")
w.set_mode("programmer")
settle()
eq(w.minimumWidth(), 680, "programmer minimum while docked does not include the panel")
size(700, 1100)
eq(w.width(), 700, "window can be made narrow again after a docked mode switch")
ok(not w.dock.isVisible(), "no dock at 700")
size(1500, 1100)
w.set_mode("standard")
size(660, 1100)
eq(w.width(), 660, "and back in Standard")
w.set_mode("converter")
size(1500, 1100)
eq(w.minimumWidth(), 640, "converter minimum")
ok(not w.dock.isVisible(), "converter never docks")

# ---------------------------------------------------------------- dock threshold and width, every width
for mode in ("standard", "programmer"):
    w.set_mode(mode)
    ms = w.page.min_size()
    wrong = []
    for wd in range(ms.width(), 3841, 20):
        size(wd, 1300)
        d = w.dock.isVisible()
        want = wd >= 1200 and wd - w.dock_width() >= ms.width()
        if d != want:
            wrong.append((wd, "dock", d))
        if d and not (520 <= w.dock.width() <= 760):
            wrong.append((wd, "dock width", w.dock.width()))
        if w.width() != wd:
            wrong.append((wd, "window jumped to", w.width()))
        if w.page.width() < ms.width():
            wrong.append((wd, "page narrower than its minimum", w.page.width()))
        if mode == "programmer" and prog.cur_layout != prog.auto_layout(prog.width()):
            wrong.append((wd, "layout", prog.cur_layout))
    ok(not wrong, "%s: dock, size and layout right at every width %s" % (mode, wrong[:4]))

# ---------------------------------------------------------------- automatic Programmer layouts
w.set_mode("programmer")
for wd, want in ((680, "narrow"), (1100, "narrow"), (1120, "wide"), (1199, "wide"), (1500, "narrow"),
                 (1700, "wide"), (2680, "bits"), (3840, "bits")):
    size(wd, 1300)
    eq(prog.cur_layout, want, "auto layout at window width %d (page %d)" % (wd, prog.width()))
    narrow = want == "narrow"
    ok(all(b.isVisible() != narrow for b in prog.ops + prog.shifts), "bitwise/shift keys shown at %d" % wd)
    ok(prog.tool2.isVisible() == narrow, "flyout row only in narrow at %d" % wd)
    ok(prog.buttons["word"].isVisible() == narrow
       and all(prog.buttons["wsel_" + x].isVisible() != narrow for x in app.WORD_ORDER), "word choice at %d" % wd)
    ok(prog.bases.isVisible(), "base rows always visible at %d" % wd)
    if want == "bits":
        ok(prog.keypad.isVisible() and prog.bitpad.isVisible(), "number and bit keypads side by side")
        ok(prog.bitpad.x() > prog.keypad.x(), "bit keypad right of the number keys")
        ok(not prog.buttons["keypad_bits"].isVisible(), "no keypad switch when both show")
    check_keys("programmer %s at %d" % (want, wd))

# keys of the wide layout work
size(1150, 1300)
eq(prog.cur_layout, "wide", "wide for key test")
calc = prog.calc
prog.set_base("DEC")
prog.set_word("QWORD")
prog.act("clear")


def click(b):
    QTest.mouseClick(b, Qt.MouseButton.LeftButton)
    settle(5)


for d in "12":
    click(prog.buttons[d])
click(prog.buttons["AND"])
ok(prog.buttons["AND"] in prog.ops, "AND is the permanent key")
click(prog.buttons["1"])
click(prog.buttons["0"])
click(prog.buttons["eq"])
eq(prog.display.value_text, "8", "12 AND 10 with the wide keys")
click(prog.buttons["NOT"])
eq(prog.display.value_text, "-9", "NOT key")
click(prog.buttons["shift_rotate"])
eq((calc.shift_mode, prog.buttons["lsh"].text()), ("rotate", "RoL"), "shift mode key")
ok(prog.buttons["shift_rotate"].checked_bar and not prog.buttons["shift_logical"].checked_bar, "shift mode marked")
click(prog.buttons["shift_arithmetic"])
click(prog.buttons["wsel_BYTE"])
eq(calc.word, "BYTE", "word key BYTE")
ok(prog.buttons["wsel_BYTE"].checked_bar and not prog.buttons["wsel_QWORD"].checked_bar, "word marked")
click(prog.buttons["wsel_QWORD"])
# narrow flyout then back to wide: permanent keys restored
size(700, 1300)
click(prog.buttons["bitwise"])
settle(40)
ok(prog.popup is not None and prog.buttons["AND"] not in prog.ops, "flyout key while open")
click(prog.buttons["XOR"])
settle(60)
ok(all(prog.buttons[n] is k for n, k in zip(app.BITWISE, prog.ops)), "permanent keys back after the flyout")
click(prog.buttons["bitshift"])
settle(40)
click(prog.buttons["shift_logical"])
settle(60)
ok(all(prog.buttons[b.key_name] is b for b in prog.shifts), "permanent shift keys back")
eq(calc.shift_mode, "logical", "flyout sets the mode")
prog.set_shift("arithmetic")
prog.act("clear")

# ---------------------------------------------------------------- forced layouts + switch in the header
size(700, 1100)
w.move(0, 0)
ok(w.layout_btn.isVisible(), "layout switch in the Programmer header")
click(w.layout_btn)
settle(40)
ok(prog.popup is not None and "layout_bits" in prog.buttons, "layout popup")
click(prog.buttons["layout_bits"])
settle(60)
eq((prog.layout_pref, prog.cur_layout), ("bits", "bits"), "forced: wide with bit keypad")
eq(w.minimumWidth(), 1920, "its minimum width")
ok(w.width() >= 1920, "window grew to fit it")
check_keys("forced bits at its minimum")
prog.set_layout_pref("wide")
settle()
eq((w.minimumWidth(), prog.cur_layout), (1120, "wide"), "forced wide")
size(3000, 1300)
eq(prog.cur_layout, "wide", "forced wide stays wide when the window is wider")
prog.set_layout_pref("narrow")
settle()
eq((prog.cur_layout, w.minimumWidth()), ("narrow", 680), "forced narrow at 3000")
check_keys("forced narrow, very wide")
w.set_mode("standard")
ok(not w.layout_btn.isVisible(), "no layout switch in Standard")
w.set_mode("programmer")
prog.set_layout_pref("auto")
settle()
eq(prog.cur_layout, prog.auto_layout(prog.width()), "back to automatic")

# ---------------------------------------------------------------- long values never cut
size(680, 1040)
prog.set_word("QWORD")
prog.set_base("BIN")
calc.set_value(-1)
prog.refresh()
settle()
eq(prog.bases.bin_lines, 2, "64-bit BIN row wraps in a narrow window")
bad = []
for i, (b, sz, txt) in enumerate(prog.bases.texts()):
    vr = prog.bases.value_rect(prog.bases.row_rect(i))
    if ui.text_width(txt, sz) > vr.width():
        bad.append(b)
    if (txt.count("\n") + 1) * sz > vr.height() * 1.05:
        bad.append(b + " height")
ok(not bad, "base rows fit %s" % bad)
sz, txt = prog.display.value_layout()
dw = prog.display.width() - ui.px(24)
ok(ui.text_width(txt, sz) <= dw, "64-bit BIN in the display fits (%d px font, %d lines)" % (sz, txt.count("\n") + 1))
check_keys("programmer with wrapped BIN")
size(2400, 1300)
eq(prog.bases.bin_lines, 1, "BIN on one line when wide")
calc.set_value(0)
prog.set_base("DEC")
w.set_mode("standard")
size(640, 1000)
for k in "9999999999999999":
    std.act(k)
std.act("mul")
std.act("eq")
sz, txt = std.display.value_layout()
ok(ui.text_width(txt, sz) <= std.display.width() - ui.px(24), "big standard value fits at minimum width: %s" % txt)
std.act("clr")

# ---------------------------------------------------------------- fonts follow the window
size(640, 1000)
small_v = std.display.value_size()
small_k = std.buttons["7"].height()
size(1800, 2000)
ok(std.display.value_size() > small_v * 1.4, "display value grows (%d -> %d)" % (small_v, std.display.value_size()))
ok(std.buttons["7"].height() > small_k * 1.5, "keys grow")

# ---------------------------------------------------------------- maximised: normal size saved
w.showNormal()
settle(150)
size(800, 1200)
w.move(100, 100)
for _ in range(50):
    settle(20)
    if w.normal_rect == (100, 100, 800, 1200):
        break
eq(w.normal_rect, (100, 100, 800, 1200), "normal geometry recorded")
settle(400)
w.showMaximized()
settle(150)
st = w.collect_state()
eq(st["geometry"][2:], [800, 1200], "maximised window saves its normal size")
eq(st["maximized"], True, "and the maximised flag")
w.showNormal()
settle(100)
eq(w.collect_state()["maximized"], False, "not maximised after restore")
w2 = app.MainWindow(st)
ok(w2.start_maximized, "next start opens maximised")
w2.show_initial()
settle(150)
ok(w2.isMaximized(), "shown maximised")
w2.close()

# ---------------------------------------------------------------- a grown window stays on screen
w.set_mode("standard")
size(640, 1000)
w.move(200, 2160 - 1010)
settle(60)
w.mode_sizes.pop("programmer", None)       # first visit: no remembered Programmer size
w.set_mode("programmer")
settle(80)
f = w.frameGeometry()
ok(f.bottom() < 2160, "programmer grew the window but kept it on screen (bottom %d)" % f.bottom())
eq(w.height(), 1040, "grown to the programmer minimum")

# ---------------------------------------------------------------- compact view
w.set_mode("standard")
size(800, 1200)
w.move(300, 300)
settle()
w.set_compact(True)
settle(80)
eq((w.minimumWidth(), w.minimumHeight()), (480, 640), "compact minimum")
for cw, ch in ((480, 640), (644, 788), (1000, 1400), (480, 1400), (1000, 640)):
    size(cw, ch)
    check_keys("compact %dx%d" % (cw, ch))
    ok(not w.dock.isVisible(), "no dock in compact view")
w.set_compact(False)
settle(80)
eq((w.width(), w.height()), (800, 1200), "size back after compact")
eq(w.minimumWidth(), 640, "minimum back after compact")

# ---------------------------------------------------------------- cost of one resize step
for mode in ("standard", "programmer"):
    w.set_mode(mode)
    size(1300, 1400)
    t0 = time.perf_counter()
    n = 60
    for i in range(n):
        w.resize(1300 + (i % 30) * 4, 1400 + (i % 30) * 3)
        qa.processEvents()
    ms = (time.perf_counter() - t0) / n * 1000
    print("resize + repaint, %s: %.1f ms" % (mode, ms))
    ok(ms < 12, "%s resize step %.1f ms" % (mode, ms))

# ---------------------------------------------------------------- layout saved and restored
w.set_mode("programmer")
prog.set_layout_pref("wide")
w.close()
settle(50)
with open(cfg) as fh:
    st = json.load(fh)
eq(st["programmer"]["layout"], "wide", "layout saved")
w3 = app.MainWindow()
w3.show()
settle(100)
eq((w3.prog.layout_pref, w3.prog.cur_layout, w3.minimumWidth()), ("wide", "wide", 1120), "layout restored")
w3.close()

print("layout: %d passed, %d failed" % (PASS, len(FAIL)))
testing.qt_exit(1 if FAIL else 0)
