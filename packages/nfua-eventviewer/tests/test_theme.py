#!/usr/bin/env python3
"""Dark / light mode (contract: nfua_common.theme): the light look, and a live change of
the theme FILE while the window is open.  Offscreen; never the real theme file.

    python3 tests/test_theme.py          (or via tests/all.sh)    SHOTS=<dir> saves dark.png / light.png
"""

import os as _os
import pwd as _pwd
import sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
import libpath  # noqa: E402,F401  (the shared library)
from nfua_common.testing import offscreen as _offscreen  # noqa: E402
_offscreen.setup(app="nfua-eventviewer")
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
TMP = tempfile.mkdtemp(prefix="evtv-theme-", dir=os.environ.get("TMPDIR"))
THEME = os.path.join(TMP, "shell", "theme.json")
os.makedirs(os.path.dirname(THEME))
os.environ["NFUA_SHELL_THEME"] = ""                # the FILE decides (a private one)
os.environ["NFUA_SHELL_THEME_FILE"] = THEME
os.environ["NFUA_SHELL_REGION_FILE"] = os.path.join(TMP, "region", "region.json")
os.environ["NFUA_EVENTVIEWER_CONFIG"] = os.path.join(TMP, "config.json")

from PyQt6.QtCore import QSize  # noqa: E402
from PyQt6.QtGui import QFont, QImage, QIcon  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventviewer as EV  # noqa: E402
import style as S  # noqa: E402
import watcher as WT  # noqa: E402
from nfua_common import theme  # noqa: E402

sys.stdout.reconfigure(line_buffering=True)
SHOTS = os.environ.get("SHOTS")
FAILS, CHECKS = [], 0


def check(cond, what):
    global CHECKS
    CHECKS += 1
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


def pump(sec=0.05):
    t = time.time()
    while time.time() - t < sec:
        QApplication.processEvents()
        time.sleep(0.005)


def wait(cond, timeout=20):
    t = time.time()
    while time.time() - t < timeout:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def write_theme(apps, shell):
    tmp = THEME + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"apps": apps, "shell": shell}, f)
    os.replace(tmp, THEME)


def colours_of(img):
    return {img.pixel(x, y) for x in range(0, img.width(), max(1, img.width() // 40))
            for y in range(0, img.height(), max(1, img.height() // 40))}


def table_checks(mode):
    k = S.colours(mode)
    pairs = [("text", "bg"), ("text", "nav"), ("text", "panel"), ("text", "menu"), ("text", "chrome"),
             ("text", "sel"), ("text", "hover"), ("text", "sel_inactive"), ("text", "button"),
             ("text", "field"), ("dim", "panel"), ("dim", "filter_bar"), ("head_text", "bg"),
             ("section_text", "panel"), ("text", "menu_sel"), ("on_accent", "accent"),
             ("glyph", "bg"), ("glyph", "panel"), ("g_green", "panel"), ("g_blue", "panel"),
             ("g_log", "nav"), ("g_unit", "nav"), ("g_saved", "nav")]
    bad = [(a, b, round(theme.contrast(k[a], k[b]), 2)) for a, b in pairs if round(theme.contrast(k[a], k[b]), 1) < 4.5]
    if mode == "dark":     # the dark look is today's, unchanged by contract (white on #777777 = 4.48)
        print(f"info dark contrasts below 4.5 (kept as before): {bad}")
    else:
        check(not bad, f"{mode}: text and glyphs contrast >= 4.5 with their backgrounds {bad or ''}")


def main():
    app = QApplication(sys.argv[:1])
    EV.install_accesskeys(app)
    app.setFont(QFont(S.ui_family(), 9))
    QMessageBox.information = staticmethod(lambda *a, **k: None)

    check(set(S.T) and all(len(v) == 2 for v in S.T.values()), f"one paired table ({len(S.T)} roles)")
    check(S.STYLE == S.STYLE_TEMPLATE % dict(S.colours("dark"), ui_font="%(ui_font)s", **{x: f"%({x})s" for x in ("closed", "open")}),
          "dark style sheet is the template filled with the dark column")
    table_checks("dark")
    table_checks("light")
    check(theme.contrast(S.colours("light")["disabled"], S.colours("light")["panel"]) >= 4.5,
          "light: disabled text still readable on dialogs")

    # no file: dark (as before the switch)
    stop = EV.follow_mode(app)
    check(S.MODE == "dark" and theme.mode("apps") == "dark", "no theme file: dark")
    w = EV.EventViewer(EV.load_config(), "system")
    w.resize(1400, 850)
    w.show()
    check(wait(lambda: w.session and w.session.first_at and w.model.rowCount() > 5, 60), "System loaded")
    w.view.selectRow(3)
    pump(0.3)
    sel_before = w.current_row()
    dark = w.grab().toImage()
    bg_dark = dark.pixelColor(w.view.mapTo(w, w.view.rect().bottomRight()).x() - 30,
                              w.view.mapTo(w, w.view.rect().bottomRight()).y() - 30).name()
    if SHOTS:
        dark.save(os.path.join(SHOTS, "eventviewer-dark.png"))

    # change the FILE while the window is open
    write_theme("light", "dark")
    check(wait(lambda: S.MODE == "light", 5), "theme file -> light: the open window follows (no restart)")
    pump(0.4)
    light = w.grab().toImage()
    pt = w.view.mapTo(w, w.view.rect().bottomRight())
    bg_light = light.pixelColor(pt.x() - 30, pt.y() - 30).name()
    check(bg_dark == S.colours("dark")["bg"] and bg_light == S.colours("light")["bg"],
          f"event list background repainted ({bg_dark} -> {bg_light})")
    check(w.current_row() == sel_before and w.session is not None and w.model.rowCount() > 5,
          "state kept: same log, same selected row")
    check(len(colours_of(light)) > 8, f"light window is not one flat colour ({len(colours_of(light))} colours)")
    nav_pt = w.nav.mapTo(w, w.nav.rect().bottomLeft())
    check(light.pixelColor(nav_pt.x() + 5, nav_pt.y() - 5).name() == S.colours("light")["nav"],
          "navigation pane light")
    if SHOTS:
        light.save(os.path.join(SHOTS, "eventviewer-light.png"))

    # pictures: drawn icons and the PNGs redrawn in the mode's colours
    for name, ic in (("glyph", S.glyph_icon(S.G_FIND)), ("filter", S.filter_icon()), ("log", S.log_icon()),
                     ("root", S.root_icon())):
        img = ic.pixmap(QSize(16, 16)).toImage()
        check(len(colours_of(img)) > 2, f"light {name} icon is drawn (not one flat colour)")
    gimg = S.glyph_icon(S.G_FIND).pixmap(QSize(16, 16)).toImage().convertToFormat(QImage.Format.Format_ARGB32)
    darkest = min((gimg.pixelColor(x, y).lightness() for x in range(gimg.width()) for y in range(gimg.height())
                   if gimg.pixelColor(x, y).alpha() > 200), default=255)
    check(darkest < 60, f"light glyph drawn dark (lightness {darkest}) for the light background")
    imgs = S.branch_images(os.path.join(TMP, "img"), "light")
    ch = QImage(imgs["closed"])
    px = [ch.pixelColor(x, y) for x in range(ch.width()) for y in range(ch.height()) if ch.pixelColor(x, y).alpha() > 200]
    check(px and max(p.lightness() for p in px) < 140 and "light" in imgs["closed"],
          "light chevron PNG drawn dark, in its own folder")
    dimg = QImage(S.branch_images(os.path.join(TMP, "img"), "dark")["closed"])
    dpx = [dimg.pixelColor(x, y) for x in range(dimg.width()) for y in range(dimg.height()) if dimg.pixelColor(x, y).alpha() > 200]
    check(dpx and min(p.lightness() for p in dpx) > 140, "dark chevron PNG stays light grey")
    check(S.c("text") in app.styleSheet() and "#000000" in app.styleSheet(), "style sheet rebuilt with the light table")

    # back to dark
    write_theme("dark", "light")
    check(wait(lambda: S.MODE == "dark", 5), "theme file -> dark again: window follows")
    pump(0.3)
    import re
    got_qss = re.sub(r"/\* nfua-dialog-polish-start \*/.*?/\* nfua-dialog-polish-end \*/\r?\n?", "",
                     app.styleSheet(), flags=re.DOTALL)
    check(got_qss.strip() == S.style_sheet(S.branch_images(os.path.join(EV.CACHE, "img"), "dark"), "dark").strip(),
          "dark style sheet back, exactly the dark one")
    stop()
    w.close()

    # the tray menu follows "shell" (here light while apps is dark)
    app.setStyleSheet("")
    stop2 = WT.follow_shell_mode(app)
    check(S.colours("light")["menu"] in app.styleSheet(), "tray menu follows the shell mode (light)")
    write_theme("light", "dark")
    check(wait(lambda: S.colours("dark")["menu"] in app.styleSheet(), 5), "tray menu follows a shell change live (dark)")
    stop2()

    print(f"\n{CHECKS - len(FAILS)}/{CHECKS} checks passed")
    sys.stdout.flush()
    os._exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
