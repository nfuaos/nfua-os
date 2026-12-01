#!/usr/bin/env python3
"""Dark / light mode test (key "apps", the shell theme-mode contract). Run only through tests/all.sh.

Pass 1 (NFUA_SHELL_THEME=light at start): every mode and every Programmer layout drawn light
(background = the light table, picture not one flat colour), text roles contrast >= 4.5 with
their backgrounds, menus' style sheet light, --status fields. Pass 2: the pin is dropped, a
theme.json in the sandbox is written while the window is open: the window turns light / dark
again at once and keeps its number. Screenshots in $NFUA_CALC_SHOTS (or the work folder)."""

import json
import os
import sys
import time

D = os.environ.get("DISPLAY", "")
if D in ("", ":0", ":0.0") or not os.environ.get("W"):
    sys.exit("refusing: run through tests/all.sh (DISPLAY=%r)" % D)
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
os.environ["NFUA_CALC_SCALE"] = "2"
os.environ["NFUA_SHELL_THEME"] = "light"

import app  # noqa: E402
import ui  # noqa: E402
from nfua_common import testing, theme  # noqa: E402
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


def colours_of(img, step=7):
    seen = set()
    for y in range(0, img.height(), step):
        for x in range(0, img.width(), step):
            seen.add(img.pixel(x, y) & 0xffffff)
            if len(seen) > 6:
                return seen
    return seen


def shot(name):
    QTest.qWait(80)
    img = w.grab().toImage()
    img.save(os.path.join(SHOTS, "calc-%s.png" % name))
    return img


qa = app.make_app(["nfua-calc"])
ok(ui.MODE == "light", "light at start")
w = app.MainWindow({})
w.resize(1600, 1400)
w.show()
QTest.qWait(250)

# contrast of every text role on every background it is drawn on
L = ui.colours("light")
for fg in ("TEXT", "DIM"):
    for bg in ("BG", "NUM", "NUM_HOVER", "OP", "OP_HOVER", "PANEL", "PANEL_HOVER", "NAV", "MENU", "EQ", "EQ_HOVER",
               "FLAT_HOVER"):
        if fg == "DIM" and bg.startswith(("EQ", "NUM", "OP")):
            continue
        c = theme.contrast(L[fg], L[bg])
        ok(c >= 4.5, "light %s on %s contrast %.2f" % (fg, bg, c))
ok(theme.contrast(L["ACCENT_LIGHT"], L["BG"]) >= 4.5, "light accent text contrast")
for k, (d, _l) in ui.COLOURS.items():
    ok(ui.colours("dark")[k] == d, "dark table %s" % k)
ok("background:%s" % L["MENU"] in qa.styleSheet(), "menu style sheet light")

bgc = QColor(L["BG"]).rgb() & 0xffffff
pages = [("standard", None), ("converter", None)] + [("programmer", lay) for lay in ("narrow", "wide", "bits")]
for mode, lay in pages:
    w.set_mode(mode)
    if lay:
        w.apply_setting("programmer.layout", lay)
    img = shot("light-%s%s" % (mode, "-" + lay if lay else ""))
    seen = colours_of(img)
    ok(len(seen) > 3, "light %s %s not flat (%d colours)" % (mode, lay or "", len(seen)))
    ok(bgc in seen, "light %s %s uses the light background" % (mode, lay or ""))
    ok(not any(c in seen for c in (0x060606, 0x131313)), "light %s %s has no dark keys left" % (mode, lay or ""))
w.apply_setting("programmer.layout", "auto")
w.set_mode("standard")
w.show_panel("history") if not w.docked() else None
shot("light-standard-panel")

st = theme.status_fields("apps", has_light=True)
ok(st == {"theme": "light", "theme_which": "apps"}, "status fields %r" % st)

# pass 2: the file, live
tf = os.path.join(os.environ["W"], "theme-test.json")
os.environ["NFUA_SHELL_THEME_FILE"] = tf
os.environ["NFUA_SHELL_THEME"] = ""
with open(tf, "w") as f:
    json.dump({"apps": "dark", "shell": "dark"}, f)
from nfua_common.qt import mode as qmode  # noqa: E402
qmode.follow(qa, app.restyle, which="apps")
QTest.qWait(50)
ok(ui.MODE == "dark", "file dark -> dark")
w.std.calc.run("1234")
w.std.refresh()
before = w.std.display.value_text
shot("dark-standard")


def wait_mode(m):
    for _ in range(60):
        qa.processEvents()
        if ui.MODE == m:
            return True
        time.sleep(0.05)
    return False


time.sleep(1.1)
with open(tf, "w") as f:
    json.dump({"apps": "light", "shell": "dark"}, f)
ok(wait_mode("light"), "file light -> window light, live")
img = shot("live-light")
ok((QColor(L["BG"]).rgb() & 0xffffff) in colours_of(img), "live: light background drawn")
ok(w.std.display.value_text == before and before != "0", "live: number kept (%r)" % before)
time.sleep(1.1)
with open(tf, "w") as f:
    json.dump({"apps": "dark", "shell": "light"}, f)
ok(wait_mode("dark"), "file dark again -> dark (shell key ignored)")
ok(0x1f1f1f in colours_of(shot("live-dark")), "live: dark background back")

print("theme: %d passed, %d failed" % (PASS, len(FAIL)))
testing.qt_exit(1 if FAIL else 0)
