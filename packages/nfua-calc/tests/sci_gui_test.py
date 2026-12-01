#!/usr/bin/env python3
"""Scientific mode in the window (run only through tests/all.sh: private Xvfb, sandbox HOME).
Mode menu and Alt+2, every key of the grid and the flyouts, 2nd labels, bracket counter,
DEG/RAD/GRAD (button and F3-F5), F-E, the classic keyboard shortcuts, memory and history,
region format, the mode hook, each mode's own size, and pictures in dark and light."""

import json
import os
import sys

D = os.environ.get("DISPLAY", "")
if D in ("", ":0", ":0.0") or not os.environ.get("W"):
    sys.exit("refusing: run through tests/all.sh (DISPLAY=%r)" % D)
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
os.environ["NFUA_CALC_SCALE"] = "2"

import app  # noqa: E402
import ui  # noqa: E402
import hooks  # noqa: E402
from nfua_common import testing, theme  # noqa: E402
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402

PASS, FAIL = 0, []
SHOTS = os.environ.get("NFUA_CALC_SHOTS") or os.environ["W"]
os.makedirs(SHOTS, exist_ok=True)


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
if os.path.exists(cfg):
    os.unlink(cfg)
w = app.MainWindow()
w.show()
QTest.qWait(250)
w.activateWindow()
sci = w.sci
M = Qt.KeyboardModifier


def key(code, mods=M.NoModifier):
    QTest.keyClick(w, code, mods)


def keys(seq):
    for ch in seq:
        QTest.keyClick(w, ch)


def disp():
    return sci.display.value_text


def expr():
    return sci.display.expr_text


# ---- mode menu and Alt+2
w.show_nav()
QTest.qWait(50)
names = [lab for kind, lab, _ in app.NAV_ITEMS if kind == "mode"]
eq(names[:2], ["Standard", "Scientific"], "mode menu: Standard, Scientific first")
idx = [i for i, it in enumerate(app.NAV_ITEMS) if it[1] == "Scientific"][0]
w.nav.clicked(idx, None)
eq(w.mode, "scientific", "menu opens Scientific")
eq(w.title.text, "Scientific", "title")
w.set_mode("standard")
key(Qt.Key.Key_2, M.AltModifier)
eq(w.mode, "scientific", "Alt+2")
ok(w.width() >= w.minimumWidth() and w.height() >= app.ui.px(app.SCI_MIN[1]), "grown to the Scientific minimum")

# ---- every key of the grid
grid = ["second", "pi", "e", "clr", "bs", "sqr", "recip", "abs", "exp", "mod", "sqrt", "lpar", "rpar", "fact",
        "div", "pow", "mul", "exp10", "sub", "log", "add", "ln", "neg", "point", "eq", "angle", "fe",
        "trig", "func", "mc", "mr", "mplus", "mminus", "ms", "mlist"] + list("0123456789")
for n in grid:
    ok(n in sci.buttons and sci.buttons[n].isVisible(), "key visible: %s" % n)


def run(seq):
    sci.act("clear")
    for n in seq.split():
        sci.act(n)
    QTest.qWait(1)


for seq, want, ex in [("2 add 3 mul 4 eq", "14", "2 + 3 × 4 ="), ("lpar 2 add 3 rpar mul 4 eq", "20", "(2 + 3) × 4 ="),
                      ("3 sqr", "9", "sqr(3)"), ("8 recip", "0.125", "1/(8)"), ("2 neg abs", "2", "abs(-2)"),
                      ("2 exp 3 eq", "2,000", "2.e+3 ="), ("7 mod 3 eq", "1", "7 Mod 3 ="), ("1 6 sqrt", "4", "√(16)"),
                      ("5 fact", "120", "fact(5)"), ("8 div 2 eq", "4", "8 ÷ 2 ="), ("2 pow 1 0 eq", "1,024", "2 ^ 10 ="),
                      ("3 exp10", "1,000", "10^(3)"), ("9 sub 1 eq", "8", "9 − 1 ="), ("1 0 0 log", "2", "log(100)"),
                      ("1 ln", "0", "ln(1)"), ("1 point 5 neg", "-1.5", ""), ("pi", "3.1415926535897932384626433832795", ""),
                      ("e", "2.7182818284590452353602874713527", "")]:
    run(seq)
    eq((disp(), expr()), (want, ex), "keys %s" % seq)

# ---- 2nd
sci.act("second")
ok(sci.buttons["second"].checked_bar, "2nd on")
eq([sci.buttons[n].text() for n in ("sqr", "sqrt", "pow", "exp10", "log", "ln")],
   ["x³", "∛x", "ʸ√x", "2ˣ", "logᵧx", "eˣ"], "2nd labels")
for seq, want in [("3 sqr", "27"), ("2 7 sqrt", "3"), ("2 7 pow 3 eq", "3"), ("1 0 exp10", "1,024"),
                  ("8 log 2 eq", "3"), ("1 ln", "2.7182818284590452353602874713527")]:
    sci.act("clear")
    sci.second = True
    for n in seq.split():
        sci.act(n)
    eq(disp(), want, "2nd %s" % seq)
ok(not sci.second, "2nd turns off after one use")
eq(sci.buttons["sqr"].text(), "x²", "labels back")

# ---- bracket counter, CE label
run("lpar lpar 1")
eq(sci.buttons["lpar"].text(), "(₂", "bracket counter on (")
eq(sci.buttons["clr"].text(), "CE", "C reads CE while typing")
sci.act("clear")
eq(sci.buttons["lpar"].text(), "(", "counter gone")

# ---- trig flyout: 2nd, hyp, all six functions
sci.calc.angle = "DEG"
sci.act("trig")
ok(sci.popup is not None and sci.popup.isVisible(), "Trigonometry flyout opens")
for b in ("sin", "cos", "tan", "sec", "csc", "cot", "trig_2nd", "trig_hyp"):
    ok(b in sci.buttons, "trig key %s" % b)
sci.popup.close()
QTest.qWait(10)
for fn, x, want in [("sin", "3 0", "0.5"), ("cos", "6 0", "0.5"), ("tan", "4 5", "1"), ("sec", "6 0", "2"),
                    ("csc", "3 0", "2"), ("cot", "4 5", "1")]:
    run(x)
    sci.act("trig")
    QTest.mouseClick(sci.buttons[fn], Qt.MouseButton.LeftButton)
    QTest.qWait(10)
    eq(disp(), want, "flyout %s(%s)" % (fn, x))
    eq(sci.popup, None, "flyout closed after %s" % fn)
run("0 point 5")
sci.act("trig")
sci.buttons["trig_2nd"].click()
QTest.qWait(10)
eq(sci.buttons["asin"].text(), "sin⁻¹", "2nd in the flyout")
sci.buttons["asin"].click()
eq(disp(), "30", "sin⁻¹(0.5)")
eq(expr(), "sin⁻¹₀(0.5)", "inverse text")
run("1")
sci.act("trig")
sci.buttons["trig_hyp"].click()
QTest.qWait(10)
eq(sci.buttons["asinh"].text(), "sinh⁻¹", "2nd + hyp")
sci.buttons["trig_2nd"].click()
QTest.qWait(10)
sci.buttons["sinh"].click()
eq(disp(), "1.1752011936438014568823818505956", "sinh(1)")
sci.trig_hyp = False

# ---- function flyout
for fn, x, want in [("abs", "2 neg", "2"), ("floor", "2 point 5 neg", "-3"), ("ceil", "2 point 5 neg", "-2"),
                    ("dms", "2 point 5", "2.3"), ("degrees", "2 point 3", "2.5")]:
    run(x)
    sci.act("func")
    sci.buttons["f_" + fn].click()
    QTest.qWait(5)
    eq(disp(), want, "Function %s" % fn)
run("")
sci.act("func")
sci.buttons["f_rand"].click()
v = sci.calc.value
ok(0 <= v < 1, "rand")

# ---- angle units: button cycles, F3/F4/F5, saved, hook
sci.calc.angle = "DEG"
sci.act("angle")
eq((sci.calc.angle, sci.buttons["angle"].text()), ("RAD", "RAD"), "DEG -> RAD")
sci.act("angle")
eq(sci.calc.angle, "GRAD", "RAD -> GRAD")
sci.act("angle")
eq(sci.calc.angle, "DEG", "GRAD -> DEG")
key(Qt.Key.Key_F4)
eq(sci.calc.angle, "RAD", "F4 RAD")
key(Qt.Key.Key_F5)
eq(sci.calc.angle, "GRAD", "F5 GRAD")
key(Qt.Key.Key_F3)
eq(sci.calc.angle, "DEG", "F3 DEG")
for unit, x, want in [("DEG", "9 0", "1"), ("RAD", "1", "0.8414709848078965066525023216303"), ("GRAD", "1 0 0", "1")]:
    key({"DEG": Qt.Key.Key_F3, "RAD": Qt.Key.Key_F4, "GRAD": Qt.Key.Key_F5}[unit])
    run(x)
    key(Qt.Key.Key_S)
    eq(disp(), want, "s = sin in %s" % unit)
w.apply_setting("scientific.angle", "RAD")
eq(sci.calc.angle, "RAD", "--set scientific.angle")
eq(json.load(open(cfg))["scientific"]["angle"], "RAD", "angle saved")
key(Qt.Key.Key_F3)

# ---- F-E
run("1 2 3 4 5 eq")
sci.act("fe")
eq(disp(), "1.2345e+4", "F-E on")
sci.act("fe")
eq(disp(), "12,345", "F-E off")
key(Qt.Key.Key_V)
eq(disp(), "1.2345e+4", "v toggles F-E")
key(Qt.Key.Key_V)

# ---- keyboard (The classic Scientific keys)
for seq, mods, want in [
        ("3", [("q", M.NoModifier)], "9"), ("2", [("#", M.ShiftModifier)], "8"), ("1 6", [("@", M.ShiftModifier)], "4"),
        ("2", [("y", M.NoModifier), ("8", M.NoModifier), ("=", M.NoModifier)], "256"),
        ("2", [("^", M.ShiftModifier), ("3", M.NoModifier), ("\n", M.NoModifier)], "8"),
        ("5", [("!", M.ShiftModifier)], "120"), ("", [("p", M.NoModifier)], "3.1415926535897932384626433832795"),
        ("1 0 0 0", [("l", M.NoModifier)], "3"), ("1", [("n", M.NoModifier)], "0"),
        ("4", [("r", M.NoModifier)], "0.25"), ("7", [("%", M.ShiftModifier), ("4", M.NoModifier), ("=", M.NoModifier)], "3"),
        ("2", [("x", M.NoModifier), ("2", M.NoModifier), ("=", M.NoModifier)], "200"),
        ("0", [("o", M.NoModifier)], "1"), ("4 5", [("t", M.NoModifier)], "1"),
        ("1", [("s", M.ShiftModifier)], "90"), ("1", [("n", M.ShiftModifier)], "2.7182818284590452353602874713527"),
        ("2 7", [("y", M.ControlModifier), ("3", M.NoModifier), ("=", M.NoModifier)], "3"),
        ("2", [("g", M.ControlModifier)], "100"), ("6 4", [("b", M.ControlModifier)], "4"),
        ("0", [("s", M.ControlModifier)], "0"), ("1", [("t", M.ControlModifier | M.ShiftModifier)], "Invalid input"),
]:
    run(seq)
    for ch, m in mods:
        if ch == "\n":
            key(Qt.Key.Key_Return)
        else:
            QTest.keyClick(w, ch, m)
    eq(disp(), want, "keyboard %s %r" % (seq, [c for c, _ in mods]))
run("")
keys("(1+2)*3=")
eq(disp(), "9", "typed (1+2)*3=")
key(Qt.Key.Key_Escape)
keys("12")
key(Qt.Key.Key_Backspace)
eq(disp(), "1", "Backspace")
key(Qt.Key.Key_F9)
eq(disp(), "-1", "F9 ±")
key(Qt.Key.Key_Delete)
eq(disp(), "0", "Delete = CE")

# ---- memory and history
run("5")
key(Qt.Key.Key_M, M.ControlModifier)
run("2")
key(Qt.Key.Key_P, M.ControlModifier)
key(Qt.Key.Key_R, M.ControlModifier)
eq(disp(), "7", "Ctrl+M, Ctrl+P, Ctrl+R")
key(Qt.Key.Key_L, M.ControlModifier)
eq(sci.memory.items, [], "Ctrl+L clears memory")
sci.history.clear()
run("3 add 4 eq")
eq([(h.expr, h.result) for h in sci.history.items], [("3 + 4 =", "7")], "history entry")
w.show_panel("history")
QTest.qWait(20)
ok(w.panel.isVisible() or w.dock.isVisible(), "history panel shows")
w.hide_panel()

# ---- copy / paste, region
run("1 div 4 eq")
key(Qt.Key.Key_C, M.ControlModifier)
from PyQt6.QtGui import QGuiApplication  # noqa: E402
eq(QGuiApplication.clipboard().text(), "0.25", "copy machine number")
os.environ["NFUA_SHELL_REGION"] = "uk_UA"
w.region_changed()
run("1 2 3 4 point 5")
eq(disp(), "1 234,5", "region: typing")
run("1 div 4 eq")
eq(disp(), "0,25", "region: result")
os.environ["NFUA_SHELL_REGION"] = "en_US"
w.region_changed()

# ---- each mode keeps its own size
w.set_mode("standard")
QTest.qWait(30)
w.resize(700, 1100)
QTest.qWait(30)
w.set_mode("scientific")
QTest.qWait(30)
w.resize(900, 1400)
QTest.qWait(30)
w.set_mode("standard")
QTest.qWait(30)
eq((w.width(), w.height()), (700, 1100), "Standard size back")
w.set_mode("scientific")
QTest.qWait(30)
eq((w.width(), w.height()), (900, 1400), "Scientific size back")
w.save()
st = json.load(open(cfg))
eq((st["mode"], st["sizes"]["scientific"], st["sizes"]["standard"]), ("scientific", [900, 1400], [700, 1100]),
   "sizes saved per mode")

# ---- the hook: --set mode scientific, --status
_t = hooks.KEYS["mode"].takes
ok("scientific" in (_t() if callable(_t) else _t), "hook mode takes scientific")
w.set_mode("standard")
w.apply_setting("mode", "scientific")
eq((w.mode, json.load(open(cfg))["mode"]), ("scientific", "scientific"), "--set mode scientific (running)")
eq(w.hook_settings()["mode"], "scientific", "--status mode")

# ---- pictures: dark, then light (all through restyle, the window keeps its state)
w.resize(700, 1240)
run("lpar 2 add 3")
QTest.qWait(80)
for mode in ("dark", "light"):
    app.restyle(None, mode)
    QTest.qWait(80)
    img = w.grab().toImage()
    path = os.path.join(SHOTS, "calc-scientific-%s.png" % mode)
    img.save(path)
    seen = set()
    for y in range(0, img.height(), 9):
        for x in range(0, img.width(), 9):
            seen.add(img.pixel(x, y) & 0xffffff)
    ok(len(seen) > 3, "%s picture not flat" % mode)
    bg = QColor(ui.colours(mode)["BG"]).rgb() & 0xffffff
    ok(bg in seen, "%s background drawn" % mode)
    eq(disp(), "3", "%s keeps the state" % mode)
    sci.act("trig")
    QTest.qWait(60)
    sci.popup.grab().save(os.path.join(SHOTS, "calc-scientific-trig-%s.png" % mode))
    sci.popup.close()
    QTest.qWait(20)
L = ui.colours("light")
for fg, bgr in (("TEXT", "NUM"), ("TEXT", "OP"), ("TEXT", "EQ"), ("TEXT", "BG"), ("DIM", "BG")):
    ok(theme.contrast(L[fg], L[bgr]) >= 4.5, "light %s on %s" % (fg, bgr))
app.restyle(None, "dark")

print("scientific gui: %d passed, %d failed" % (PASS, len(FAIL)))
testing.qt_exit(1 if FAIL else 0)
