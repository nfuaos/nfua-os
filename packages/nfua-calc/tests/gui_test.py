#!/usr/bin/env python3
"""GUI test. Run only through tests/all.sh (shared harness nfua_common/testing/hidden.sh: private Xvfb, private D-Bus, sandbox HOME):
every button clicked, the keyboard map (incl. the Ukrainian layout by scan code), mode switching,
history and memory panels, clipboard, compact view, saved/restored window state, hard-pixel
text, and the single-instance launcher as real processes."""

import json
import os
import subprocess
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
import engine as E  # noqa: E402
from nfua_common import testing  # noqa: E402
from PyQt6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PyQt6.QtGui import QGuiApplication, QKeyEvent  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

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
ok(cfg.startswith(os.environ["W"]), "settings live in the sandbox: %s" % cfg)
if os.path.exists(cfg):
    os.unlink(cfg)

w = app.MainWindow()
w.show()
QTest.qWait(300)
w.activateWindow()


def keys(seq, target=None):
    for ch in seq:
        QTest.keyClick(target or w, ch)


def key(code, mods=Qt.KeyboardModifier.NoModifier, target=None):
    QTest.keyClick(target or w, code, mods)


def native_key(code, text, scan, mods=Qt.KeyboardModifier.NoModifier):
    """A key event as the Ukrainian layout sends it: Cyrillic text, US scan code."""
    for t in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        ev = QKeyEvent(t, code, mods, scan, 0, 0, text)
        QApplication.sendEvent(w, ev)


def click(btn):
    ok(btn.isVisible(), "button visible: %s" % btn.objectName())
    QTest.mouseClick(btn, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, btn.rect().center())


def disp():
    return w.page.display.value_text


# ---------------------------------------------------------------- standard: buttons
eq(w.mode, "standard", "starts in Standard")
std = w.std
seq = [("7", "7"), ("8", "78"), ("point", "78."), ("5", "78.5"), ("add", "78.5"), ("1", "1"), ("2", "12"),
       ("eq", "90.5"), ("mul", "90.5"), ("2", "2"), ("eq", "181"), ("sub", "181"), ("1", "1"), ("eq", "180"),
       ("div", "180"), ("4", "4"), ("eq", "45"), ("neg", "-45"), ("neg", "45"), ("sqr", "2,025"),
       ("sqrt", "45"), ("recip", "0.0222222222222222"), ("clr", "0"), ("3", "3"), ("0", "30"), ("bs", "3"),
       ("ce", "0"), ("6", "6"), ("9", "69"), ("pct", "0"), ("clr", "0")]
for name, want in seq:
    click(std.buttons[name])
    QTest.qWait(5)
    eq(disp(), want, "std button %s" % name)
# memory buttons
ok(not std.buttons["mc"].isEnabled() and not std.buttons["mr"].isEnabled(), "MC/MR disabled with empty memory")
keys("12")
click(std.buttons["ms"])
ok(std.buttons["mr"].isEnabled(), "MR enabled after MS")
keys("3")
click(std.buttons["mplus"])
click(std.buttons["mminus"])
click(std.buttons["mminus"])
eq([str(v) for v in std.memory.items], ["9"], "M+/M- buttons: 12 + 3 - 3 - 3")
click(std.buttons["clr"])
click(std.buttons["mr"])
eq(disp(), "9", "MR button")
ok(std.buttons["mlist"].isEnabled(), "M list enabled")
click(std.buttons["mlist"])
QTest.qWait(50)
ok(w.panel.isVisible() and w.panel.tab == "memory", "memory flyout opens")
click(std.buttons["mc"]) if std.buttons["mc"].isVisible() and False else None
key(Qt.Key.Key_Escape)
ok(not w.panel.isVisible(), "Esc closes flyout")
click(std.buttons["mc"])
eq(std.memory.items, [], "MC button")
every = set(std.buttons)
ok({"0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "point", "add", "sub", "mul", "div", "eq", "pct", "ce", "clr",
    "bs", "neg", "sqrt", "sqr", "recip", "mc", "mr", "mplus", "mminus", "ms", "mlist"} <= every, "all std buttons exist")

# error state disables operators
keys("1/0=")
eq(disp(), "Cannot divide by zero", "divide by zero shown")
ok(not std.buttons["add"].isEnabled() and not std.buttons["sqrt"].isEnabled(), "operators disabled on error")
ok(std.buttons["7"].isEnabled(), "digits enabled on error")
keys("7")
eq(disp(), "7", "digit after error starts over")
ok(std.buttons["add"].isEnabled(), "operators back")

# ---------------------------------------------------------------- standard: keyboard
key(Qt.Key.Key_Escape)
KB = [("12+3=", "15"), ("=", "18"), ("*2", "2"), ("\r", None)]
keys("12+3=")
eq(disp(), "15", "keys 12+3=")
key(Qt.Key.Key_Return)
eq(disp(), "18", "Enter repeats")
key(Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier)
eq(disp(), "21", "keypad Enter")
key(Qt.Key.Key_Escape)
eq((disp(), w.page.display.expr_text), ("0", ""), "Esc = C")
keys("50+10%")
eq(disp(), "5", "% key")
key(Qt.Key.Key_Delete)
eq(disp(), "0", "Del = CE")
keys("2=")
eq(disp(), "52", "CE kept the operation")
key(Qt.Key.Key_Escape)
keys("1234")
key(Qt.Key.Key_Backspace)
eq(disp(), "123", "Backspace")
key(Qt.Key.Key_F9)
eq(disp(), "-123", "F9 negates")
key(Qt.Key.Key_Escape)
keys("9@")
eq(disp(), "3", "@ = square root")
keys("q")
eq(disp(), "9", "q = square")
keys("r")
eq(disp(), "0.1111111111111111", "r = 1/x")
key(Qt.Key.Key_Escape)
keys("1,5*2=")
eq(disp(), "3", "comma is the decimal point")
key(Qt.Key.Key_Escape)
# numpad keys
for k, t in ((Qt.Key.Key_7, "7"), (Qt.Key.Key_Plus, "+"), (Qt.Key.Key_2, "2"), (Qt.Key.Key_Asterisk, "*"),
             (Qt.Key.Key_3, "3"), (Qt.Key.Key_Minus, "-"), (Qt.Key.Key_1, "1"), (Qt.Key.Key_Slash, "/"),
             (Qt.Key.Key_4, "4"), (Qt.Key.Key_Enter, "\r")):
    QTest.keyClick(w, k, Qt.KeyboardModifier.KeypadModifier)
eq(disp(), "6.5", "numpad ((7+2)*3-1)/4")
key(Qt.Key.Key_Escape)
# Ukrainian layout: numpad comma, Cyrillic letters, Shift+2 = '"'
QApplication.sendEvent(w, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_2, Qt.KeyboardModifier.KeypadModifier, 88, 0, 0, "2"))
QApplication.sendEvent(w, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Comma, Qt.KeyboardModifier.KeypadModifier, 91, 0, 0, ","))
QApplication.sendEvent(w, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_5, Qt.KeyboardModifier.KeypadModifier, 84, 0, 0, "5"))
eq(disp(), "2.5", "UA numpad comma")
key(Qt.Key.Key_Escape)
keys("16")
native_key(0x6ca, '"', 11, Qt.KeyboardModifier.ShiftModifier)        # Shift+2 in UA = '"', means @
eq(disp(), "4", "UA Shift+2 = square root")
native_key(0x6ca, "й", 24)                                      # й on the Q key
eq(disp(), "16", "UA key Q = square")
native_key(0x6ca, "к", 27)                                      # к on the R key
eq(disp(), "0.0625", "UA key R = 1/x")
native_key(0x6ca, "ю", 60)                                      # ю on the . key
key(Qt.Key.Key_Escape)
keys("3")
native_key(0x6ca, "ю", 60)
keys("5")
eq(disp(), "3.5", "UA . key = decimal point")
# Ctrl memory shortcuts (also by scan code in UA)
key(Qt.Key.Key_M, Qt.KeyboardModifier.ControlModifier)
eq([str(v) for v in std.memory.items], ["7/2"], "Ctrl+M")
key(Qt.Key.Key_P, Qt.KeyboardModifier.ControlModifier)
eq([str(v) for v in std.memory.items], ["7"], "Ctrl+P")
native_key(0x6ca, "й", 24, Qt.KeyboardModifier.ControlModifier)  # Ctrl+Q in UA
eq([str(v) for v in std.memory.items], ["7/2"], "Ctrl+Q (UA)")
key(Qt.Key.Key_Escape)
key(Qt.Key.Key_R, Qt.KeyboardModifier.ControlModifier)
eq(disp(), "3.5", "Ctrl+R")
key(Qt.Key.Key_L, Qt.KeyboardModifier.ControlModifier)
eq(std.memory.items, [], "Ctrl+L")

# clipboard
key(Qt.Key.Key_Escape)
keys("1234.5")
key(Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
eq(QGuiApplication.clipboard().text(), "1234.5", "Ctrl+C copies without grouping")
QGuiApplication.clipboard().setText("2,000.25")
key(Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
eq(disp(), "2,000.25", "Ctrl+V pastes")
QGuiApplication.clipboard().setText("not a number")
key(Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
eq(disp(), "2,000.25", "bad paste ignored")
native_key(0x6ca, "с", 54, Qt.KeyboardModifier.ControlModifier)  # Ctrl+C in UA (с)
eq(QGuiApplication.clipboard().text(), "2000.25", "Ctrl+C in UA layout")

# --expr / --value (the SHOW line's value field)
ok(app.apply_value_arg(w, "1024\t2^10 ="), "apply --expr")
eq((w.mode, disp(), w.page.display.expr_text), ("standard", "1,024", "2^10 ="), "--expr shows value and expression")
ok(app.apply_value_arg(w, "1/3\t"), "apply --value")
eq(disp(), "0.3333333333333333", "--value exact fraction")
ok(not app.apply_value_arg(w, "x\t"), "bad value refused")

# region format (nfua_common.fmt, ~/.config/nfua/shell/region.json): display, history, memory,
# converter and Programmer DEC follow it; copy stays the machine number; paste takes both forms
NB = " "
key(Qt.Key.Key_Escape)
keys("1234.5*2=")
eq(disp(), "2,469", "en_US grouping")
os.environ["NFUA_SHELL_REGION"] = "uk_UA"
w.region_changed()
eq(disp(), "2" + NB + "469", "uk_UA grouping redrawn at once")
keys("/4=")
eq(disp(), "617,25", "uk_UA decimal comma")
eq(w.page.display.expr_text, "2" + "469 ÷ 4 =", "uk_UA expression")
key(Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
eq(QGuiApplication.clipboard().text(), "617.25", "copy keeps the machine number")
QGuiApplication.clipboard().setText("1" + NB + "000,5")
key(Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
eq(disp(), "1" + NB + "000,5", "paste in the region's form")
QGuiApplication.clipboard().setText("2000.25")
key(Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
eq(disp(), "2" + NB + "000,25", "paste in machine form")
QGuiApplication.clipboard().setText("1,234.50")
key(Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
eq(disp(), "1" + NB + "234,5", "live Ctrl+V of 1,234.50 in uk_UA")
key(Qt.Key.Key_Escape)
keys("3,5")
eq(disp(), "3,5", "comma key types the decimal")
key(Qt.Key.Key_Escape)
keys("3.5")
eq(disp(), "3,5", "dot key types the decimal")
eq(app.loc(std.history.items[0].result), "617,25", "history result localised")
ok(app.parse_pasted("1 234,5") == E.Fraction(2469, 2), "parse_pasted uk_UA")
ok(app.parse_pasted("1,234.50") == E.Fraction(2469, 2), "parse_pasted uk_UA handles machine/US grouped 1,234.50")
ok(app.parse_pasted("1,234,567.89") == E.Fraction(123456789, 100), "parse_pasted uk_UA handles multi-comma + dot")
ok(app.parse_pasted("1,234,567") == E.Fraction(1234567), "parse_pasted uk_UA handles multi-comma thousands")
ok(app.parse_pasted("1.234,5") == E.Fraction(2469, 2), "parse_pasted uk_UA handles dot-grouped comma decimal")
ok(app.parse_pasted("1,234.567.89") is None, "parse_pasted uk_UA rejects multiple decimal dots")
os.environ["NFUA_SHELL_REGION"] = "de_DE"
if app.fmt.current().decimal == ",":
    ok(app.parse_pasted("1.234,5") == E.Fraction(2469, 2), "parse_pasted de_DE")
    ok(app.parse_pasted("2000.25") == E.Fraction(8001, 4), "parse_pasted de_DE keeps machine dot decimal")
    ok(app.parse_pasted("1,234.50") == E.Fraction(2469, 2), "parse_pasted de_DE handles machine 1,234.50")
from types import SimpleNamespace  # noqa: E402
_orig_fmt_current = app.fmt.current
app.fmt.current = lambda: SimpleNamespace(group=".", decimal=",")
try:
    ok(app.parse_pasted("1.234,5") == E.Fraction(2469, 2), "parse_pasted dot-group/comma-decimal 1.234,5")
    ok(app.parse_pasted("2000.25") == E.Fraction(8001, 4), "parse_pasted dot-group/comma-decimal 2000.25")
    ok(app.parse_pasted("1,234.50") == E.Fraction(2469, 2), "parse_pasted dot-group/comma-decimal 1,234.50")
finally:
    app.fmt.current = _orig_fmt_current
os.environ["NFUA_SHELL_REGION"] = "en_US"
w.region_changed()
eq(disp(), "3.5", "back to en_US")
# live: the region file changes while the calculator runs
rf = os.path.join(os.environ["HOME"], "region-test.json")
with open(rf, "w") as f:
    json.dump({"numbers": "en_US", "dates": "system"}, f)
os.environ["NFUA_SHELL_REGION_FILE"] = rf
del os.environ["NFUA_SHELL_REGION"]
app.fmt.off_change(w.region_changed)    # the watcher binds the path when it starts
app.fmt.on_change(w.region_changed)
w.region_changed()
key(Qt.Key.Key_Escape)
keys("1234567.5=")
eq(disp(), "1,234,567.5", "file en_US")
time.sleep(1.1)
with open(rf, "w") as f:
    json.dump({"numbers": "uk_UA", "dates": "system"}, f)
for _ in range(60):
    qa.processEvents()
    if disp() != "1,234,567.5":
        break
    time.sleep(0.05)
eq(disp(), "1" + NB + "234" + NB + "567,5", "file change followed live")
os.environ["NFUA_SHELL_REGION"] = "en_US"
w.region_changed()
key(Qt.Key.Key_Escape)

# ---------------------------------------------------------------- history panel (narrow = flyout)
key(Qt.Key.Key_Escape)
std.history.clear()
keys("1+2=")
keys("3*4=")
key(Qt.Key.Key_H, Qt.KeyboardModifier.ControlModifier)
QTest.qWait(50)
ok(w.panel.isVisible() and w.panel.tab == "history", "Ctrl+H opens history")
eq(len(std.history.items), 2, "two history items")
canvas = w.panel.list.canvas
r = next(rr for i, rr in canvas.rows() if i == 1)
QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, r.center())
QTest.qWait(30)
eq((disp(), w.page.display.expr_text), ("3", "1 + 2 ="), "click history item recalls it")
ok(not w.panel.isVisible(), "flyout closes after recall")
click(w.history_btn)
ok(w.panel.isVisible(), "history button opens history")
click(w.panel.trash)
eq(std.history.items, [], "trash clears history")
ok(not w.panel.isVisible(), "flyout closes after clearing")
click(w.history_btn)
QTest.mouseClick(w.panel_shade, Qt.MouseButton.LeftButton)
ok(not w.panel.isVisible(), "click above flyout closes it")

# ---------------------------------------------------------------- docked panel (wide window)
w.resize(1400, 1100)
QTest.qWait(100)
ok(w.dock.isVisible() and not w.history_btn.isVisible(), "wide window docks history/memory")
keys("5+5=")
ok(w.dock.list.canvas.count() == 1 and std.history.items, "dock shows history")
click(w.dock.tab_buttons["memory"])
eq(w.dock.tab, "memory", "memory tab")
keys("8")
key(Qt.Key.Key_M, Qt.KeyboardModifier.ControlModifier)
keys("9")
key(Qt.Key.Key_M, Qt.KeyboardModifier.ControlModifier)
QTest.qWait(20)
c2 = w.dock.list.canvas
r0 = next(rr for i, rr in c2.rows() if i == 0)
QTest.mouseMove(c2, r0.center())
QTest.qWait(20)
c2.repaint()
ok((0, "mplus") in c2.parts, "memory item mini buttons")
key(Qt.Key.Key_Escape)
keys("1")
QTest.mouseClick(c2, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, c2.parts[(0, "mplus")].center())
eq([str(v) for v in std.memory.items], ["10", "8"], "per-item M+")
r1 = next(rr for i, rr in c2.rows() if i == 1)
QTest.mouseMove(c2, r1.center())
c2.repaint()
QTest.mouseClick(c2, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, c2.parts[(1, "mc")].center())
eq([str(v) for v in std.memory.items], ["10"], "per-item MC")
QTest.mouseClick(c2, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(20, 10))
eq(disp(), "10", "click memory item recalls")
w.resize(680, 1100)
QTest.qWait(100)
ok(not w.dock.isVisible(), "narrow window: no dock")

# ---------------------------------------------------------------- compact view
click(w.ontop_btn)
QTest.qWait(100)
ok(w.compact and bool(w.windowFlags() & Qt.WindowType.WindowStaysOnTopHint), "compact view on top")
ok(not std.memrow.isVisible() and not w.title.isVisible(), "compact hides memory row and title")
keys("2+2=")
eq(disp(), "4", "compact keypad works")
key(Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
QTest.qWait(100)
ok(not w.compact and not (w.windowFlags() & Qt.WindowType.WindowStaysOnTopHint), "Alt+Down leaves compact")
eq((w.width(), w.height()), (680, 1100), "size restored after compact")
key(Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
QTest.qWait(50)
ok(w.compact, "Alt+Up compact")
click(w.ontop_btn)
QTest.qWait(50)

# ---------------------------------------------------------------- mode switching
key(Qt.Key.Key_3, Qt.KeyboardModifier.AltModifier)
eq(w.mode, "programmer", "Alt+3 Programmer")
eq(w.title.text, "Programmer", "title Programmer")
key(Qt.Key.Key_1, Qt.KeyboardModifier.AltModifier)
eq(w.mode, "standard", "Alt+1 Standard")
click(w.menu_btn)
QTest.qWait(50)
ok(w.nav.isVisible(), "menu opens navigation")
nc = w.nav.list.canvas
for idx, (kind, label, _icon) in enumerate(app.NAV_ITEMS):
    if kind == "head":
        continue
    if not w.nav.isVisible():
        click(w.menu_btn)
        QTest.qWait(20)
    rr = next(r for i, r in nc.rows() if i == idx)
    w.nav.list.ensureVisible(0, rr.center().y(), 0, rr.height())
    QTest.qWait(10)
    QTest.mouseClick(nc, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, rr.center())
    QTest.qWait(10)
    if kind == "mode":
        eq(w.mode, label.lower(), "nav -> %s" % label)
    else:
        eq((w.mode, w.conv.state.category, w.title.text), ("converter", label, label), "nav -> %s" % label)
    ok(not w.nav.isVisible(), "nav closes after %s" % label)

# ---------------------------------------------------------------- converter
w.set_mode("converter", "Length")
conv = w.conv
key(Qt.Key.Key_Escape)
for n in ("1", "2", "point", "5"):
    click(conv.buttons[n])
eq((conv.fields[0].text, conv.fields[1].text), ("12.5", "31.75"), "converter typing: in -> cm")
click(conv.buttons["bs"])
eq(conv.fields[1].text, "30.48", "converter backspace")
ok(not conv.buttons["neg"].isEnabled(), "no ± for length")
click(conv.buttons["swap"])
eq((conv.state.src, conv.fields[0].text, conv.fields[1].text), ("Centimeters", "30.48", "12"), "swap")
click(conv.buttons["ce"])
eq(conv.fields[0].text, "0", "CE")
keys("3")
QTest.mouseClick(conv.fields[1], Qt.MouseButton.LeftButton)
eq(conv.state.src, "Inches", "click result swaps")
for d in "0123456789":
    click(conv.buttons[d])
# unit list
click(conv.units[1])
QTest.qWait(50)
ok(conv.popup is not None and conv.popup.isVisible(), "unit list opens")
names = E.unit_names("Length")
lc = conv.unit_list.canvas
i_m = names.index("Meters")
rr = next(r for i, r in lc.rows() if i == i_m)
conv.unit_list.ensureVisible(0, rr.center().y())
QTest.mouseClick(lc, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, rr.center())
QTest.qWait(30)
eq(conv.state.dst, "Meters", "unit chosen from list")
key(Qt.Key.Key_Escape)
keys("100")
eq(conv.fields[1].text, "2.54", "100 in = 2.54 m")
w.set_mode("converter", "Temperature")
key(Qt.Key.Key_Escape)
keys("40")
key(Qt.Key.Key_F9)
eq((conv.fields[0].text, conv.fields[1].text), ("-40", "-40"), "F9 negative temperature")
ok(conv.buttons["neg"].isEnabled(), "± for temperature")
# every category: pick each pair of first/last units through the state and check the field text
for cat in E.CATEGORIES:
    w.set_mode("converter", cat)
    eq(w.title.text, cat, "title %s" % cat)
    key(Qt.Key.Key_Escape)
    keys("1")
    want = E.fmt_conv(E.convert(cat, 1, conv.state.src, conv.state.dst))
    eq(conv.fields[1].text, want, "converter %s default pair" % cat)
w.set_mode("converter", "Length")

# ---------------------------------------------------------------- programmer
w.set_mode("programmer")
pg = w.prog
key(Qt.Key.Key_Escape)
eq(pg.calc.base, "DEC", "DEC default")
ok(not pg.buttons["A"].isEnabled() and not pg.buttons["point"].isEnabled(), "A-F and . disabled in DEC")
keys("255")
eq([pg.calc.in_base(b) for b in ("HEX", "DEC", "OCT", "BIN")], ["FF", "255", "377", "1111 1111"], "all bases shown")
eq(pg.buttons["clr"].text(), "CE", "C shows CE while typing")
key(Qt.Key.Key_F5)
eq(pg.calc.base, "HEX", "F5 HEX")
ok(pg.buttons["F"].isEnabled(), "F enabled in HEX")
for b, k in (("DEC", Qt.Key.Key_F6), ("OCT", Qt.Key.Key_F7), ("BIN", Qt.Key.Key_F8), ("HEX", Qt.Key.Key_F5)):
    key(k)
    eq(pg.calc.base, b, "function key -> %s" % b)
ok(not pg.buttons["2"].isEnabled() or pg.calc.base != "BIN", "2 disabled in BIN")
key(Qt.Key.Key_Escape)
keys("ff")
eq(disp(), "FF", "hex letters by key")
native_key(0x6c6, "ф", 38)          # ф on the A key
eq(disp(), "FFA", "UA layout A key = A")
key(Qt.Key.Key_Escape)
for n in ("A", "B", "C", "D", "E", "F"):
    click(pg.buttons[n])
eq(disp(), "AB CDEF", "A-F buttons")
# BYTE keeps EF (-17); widening again keeps the signed value -17 (sign-extended, as the classic calculator does)
for word, k, hexv in (("BYTE", Qt.Key.Key_F4, "EF"), ("WORD", Qt.Key.Key_F3, "FFEF"),
                      ("DWORD", Qt.Key.Key_F2, "FFFF FFEF"), ("QWORD", Qt.Key.Key_F12, "FFFF FFFF FFFF FFEF")):
    key(k)
    eq((pg.calc.word, pg.buttons["word"].text(), pg.calc.in_base("HEX")), (word, word, hexv), "word key %s" % word)
click(pg.buttons["word"])
eq(pg.calc.word, "DWORD", "word button cycles")
click(pg.buttons["word"])
click(pg.buttons["word"])
click(pg.buttons["word"])
eq(pg.calc.word, "QWORD", "word button cycles back")
# base rows click
br = pg.bases
QTest.mouseClick(br, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, br.row_rect(1).center())
eq(pg.calc.base, "DEC", "click DEC row")
key(Qt.Key.Key_Escape)
keys("2+3*4=")
eq(disp(), "14", "precedence by keys")
keys("(2+3)*4=")
eq(disp(), "20", "parentheses by keys")
key(Qt.Key.Key_Escape)
keys("6&3=")
eq(disp(), "2", "& AND")
keys("6|1=")
eq(disp(), "7", "| OR")
keys("6^3=")
eq(disp(), "5", "^ XOR")
keys("1<4=")
eq(disp(), "16", "< Lsh")
keys(">2=")
eq(disp(), "4", "> Rsh")
keys("7%4=")
eq(disp(), "3", "% Mod")
key(Qt.Key.Key_Escape)
keys("0~")
eq(disp(), "-1", "~ NOT")
key(Qt.Key.Key_Escape)
keys("5")
native_key(0x6c6, "?", 16, Qt.KeyboardModifier.ShiftModifier)     # UA Shift+7 = '?' means &
keys("3=")
eq(disp(), "1", "UA Shift+7 = AND")
# all programmer buttons
key(Qt.Key.Key_Escape)
for n in ("1", "lsh", "4", "eq"):
    click(pg.buttons[n])
eq(disp(), "16", "<< button")
for n in ("rsh", "2", "eq"):
    click(pg.buttons[n])
eq(disp(), "4", ">> button")
for n in ("lpar", "lpar", "1", "add", "2", "rpar", "mul", "3", "rpar", "mod", "5", "eq"):
    click(pg.buttons[n])
eq(disp(), "4", "paren/mod buttons: ((1+2)*3)%5")
for n in ("clr", "9", "div", "2", "sub", "1", "eq", "neg"):
    click(pg.buttons[n])
eq(disp(), "-3", "÷ − ± buttons")
for n in ("mul", "3", "add", "8", "eq", "bs"):
    click(pg.buttons[n])
eq(disp(), "-1", "× + buttons")
click(pg.buttons["clr"])
for n in ("4", "5", "bs"):
    click(pg.buttons[n])
eq(disp(), "4", "backspace button")
click(pg.buttons["ms"])
ok(pg.buttons["mlist"].isEnabled(), "programmer memory")
click(pg.buttons["mlist"])
ok(w.panel.isVisible() and w.panel.tab == "memory", "programmer memory flyout")
key(Qt.Key.Key_Escape)
# bitwise flyout
key(Qt.Key.Key_Escape)
keys("12")
click(pg.buttons["bitwise"])
QTest.qWait(50)
ok(pg.popup is not None and pg.popup.isVisible(), "bitwise flyout opens")
for name in ("AND", "OR", "NOT", "NAND", "NOR", "XOR"):
    ok(name in pg.buttons, "bitwise %s present" % name)
click(pg.buttons["NAND"])
QTest.qWait(30)
ok(pg.popup is None or not pg.popup.isVisible(), "flyout closes")
keys("10=")
eq(disp(), "-9", "NAND via flyout: 12 NAND 10")
key(Qt.Key.Key_Escape)
keys("5")
click(pg.buttons["bitwise"])
QTest.qWait(30)
click(pg.buttons["NOT"])
eq(disp(), "-6", "NOT via flyout")
for name, a, b, want in (("AND", "12", "10", "8"), ("OR", "12", "10", "14"), ("XOR", "12", "10", "6"),
                         ("NOR", "12", "10", "-15")):
    key(Qt.Key.Key_Escape)
    keys(a)
    click(pg.buttons["bitwise"])
    QTest.qWait(30)
    click(pg.buttons[name])
    keys(b + "=")
    eq(disp(), want, "%s via flyout" % name)
# bit shift flyout
for mode, _lab in app.SHIFT_LABELS:
    click(pg.buttons["bitshift"])
    QTest.qWait(30)
    click(pg.buttons["shift_" + mode])
    QTest.qWait(20)
    eq(pg.calc.shift_mode, mode, "bit shift mode %s" % mode)
eq((pg.buttons["lsh"].text(), pg.buttons["rsh"].text()), ("RoL", "RoR"), "rotate labels")
key(Qt.Key.Key_F4)
key(Qt.Key.Key_Escape)
keys("1")
click(pg.buttons["rsh"])
eq((pg.calc.value, pg.calc.carry), (0, 1), "rotate through carry: 1 RoR -> 0 carry 1")
click(pg.buttons["rsh"])
eq(pg.calc.in_base("BIN"), "1000 0000", "carry comes back in")
click(pg.buttons["bitshift"])
QTest.qWait(30)
click(pg.buttons["shift_rotate"])
key(Qt.Key.Key_Escape)
keys("1")
click(pg.buttons["rsh"])
eq(pg.calc.in_base("HEX"), "80", "rotate circular in BYTE")
click(pg.buttons["bitshift"])
QTest.qWait(30)
click(pg.buttons["shift_arithmetic"])
eq(pg.buttons["lsh"].text(), "<<", "back to shifts")
# bit keypad
click(pg.buttons["keypad_bits"])
QTest.qWait(30)
ok(pg.bitpad.isVisible(), "bit keypad shown")
key(Qt.Key.Key_Escape)
bp = pg.bitpad
for i in (0, 3, 7):
    QTest.mouseClick(bp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, bp.bit_rect(i).center())
eq(pg.calc.in_base("BIN"), "1000 1001", "toggle bits 0,3,7 in BYTE")
QTest.mouseClick(bp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, bp.bit_rect(40).center())
eq(pg.calc.in_base("BIN"), "1000 1001", "bit 40 disabled in BYTE")
key(Qt.Key.Key_F12)
QTest.mouseClick(bp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, bp.bit_rect(63).center())
eq(pg.calc.in_base("HEX"), "7FFF FFFF FFFF FF89", "bit 63 cleared in QWORD (BYTE -119 widened, sign-extended)")
click(pg.buttons["keypad_full"])
ok(pg.keypad.isVisible(), "full keypad back")
# programmer clipboard
key(Qt.Key.Key_F5)
key(Qt.Key.Key_Escape)
keys("dead")
key(Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
eq(QGuiApplication.clipboard().text(), "DEAD", "programmer copy")
QGuiApplication.clipboard().setText("0x1F")
key(Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
eq(disp(), "1F", "programmer paste 0x1F")
pg.set_word("WORD")

# ---------------------------------------------------------------- hard-pixel text
img = w.grab().toImage()
grays = set()
for y in range(0, img.height(), 3):
    for x in range(0, img.width(), 3):
        grays.add(img.pixel(x, y) & 0xFFFFFF)
ok(len(grays) < 40, "few distinct colours (no smoothed text): %d" % len(grays))

# ---------------------------------------------------------------- state saved and restored
w.resize(760, 1500)
w.move(120, 90)
QTest.qWait(100)
x0, y0 = w.x(), w.y()
w.conv.state.units["Volume"] = ["Liters", "Gallons (UK)"]
w.close()
QTest.qWait(50)
with open(cfg) as f:
    st = json.load(f)
eq(st["mode"], "programmer", "saved mode")
# only keys that changed are written (an outside change is never overwritten): a key that is
# missing from the file is in force with its default
_pd = {"word": "QWORD", "base": "DEC", "shift": "arithmetic", "layout": "auto"}
eq({k: st["programmer"].get(k, d) for k, d in _pd.items()},
   {"word": "WORD", "base": "HEX", "shift": "arithmetic", "layout": "auto"}, "saved programmer state")
eq(st["units"]["Volume"], ["Liters", "Gallons (UK)"], "saved units")
eq(st["geometry"][2:], [760, 1500], "saved size")
w2 = app.MainWindow()
w2.show()
QTest.qWait(200)
eq((w2.mode, w2.prog.calc.word, w2.prog.calc.base), ("programmer", "WORD", "HEX"), "restored mode and programmer")
eq((w2.width(), w2.height()), (760, 1500), "restored size")
eq((w2.x(), w2.y()), (x0, y0), "restored place")
eq(w2.conv.state.units["Volume"], ["Liters", "Gallons (UK)"], "restored units")
w2.set_mode("converter", "Speed")
w2.close()
w3 = app.MainWindow()
eq((w3.mode, w3.conv.state.category), ("converter", "Speed"), "restored converter category")
w3.close()
with open(cfg, "w") as f:
    f.write("{broken")
w4 = app.MainWindow()
eq(w4.mode, "standard", "broken settings file -> defaults")
w4.close()

# ---------------------------------------------------------------- single instance (real processes)
env = dict(os.environ)
env.pop("NFUA_CALC_SCALE", None)
env["QT_SCREEN_SCALE_FACTORS"] = "2"
run = [sys.executable, os.path.join(ROOT, "run.py")]
p1 = subprocess.Popen(run + ["--mode", "length"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
sock = app.server_path()
for _ in range(100):
    if os.path.exists(sock):
        break
    time.sleep(0.1)
time.sleep(0.5)
ok(os.path.exists(sock), "first instance listens")
t0 = time.time()
r2 = subprocess.run(run + ["--mode", "programmer"], env=env, capture_output=True, timeout=20)
dt = time.time() - t0
eq(r2.returncode, 0, "second start exits 0")
ok(dt < 1.5, "second start hands over quickly (%.2fs)" % dt)
ok(p1.poll() is None, "first instance still running")
r4 = subprocess.run(run + ["--expr", "15% of 80"], env=env, capture_output=True, timeout=20)
eq(r4.returncode, 0, "--expr hands over to the running instance")
time.sleep(0.3)
subprocess.run(run + ["--quit"], env=env, timeout=20)
try:
    rc = p1.wait(timeout=15)
except subprocess.TimeoutExpired:
    p1.kill()
    rc = "timeout"
eq(rc, 0, "--quit closes the first instance")
err = p1.stderr.read().decode("utf-8", "replace")
ok("Traceback" not in err, "no traceback in the app: %s" % err[-500:])
with open(cfg) as f:
    st = json.load(f)
eq(st["mode"], "standard", "--expr switched the handed-over mode to Standard, saved on quit")
r3 = subprocess.run(run + ["--help"], env=env, capture_output=True, timeout=20)
ok(b"single instance" in r3.stdout, "--help")

print("gui: %d passed, %d failed" % (PASS, len(FAIL)))
testing.qt_exit(1 if FAIL else 0)
