#!/usr/bin/env python3
"""Dark / light mode (contract notes/theme-mode.md), offscreen, throwaway files only.

    tests/test_theme.py

1. LIGHT pass (NFUA_SHELL_THEME=light from the start): text and glyph colours contrast >= 4.5 with the
   backgrounds they sit on, bars / backdrop / panels really are light, nothing is one flat colour, the
   picture itself is the same as in dark, the always-dark parts (full screen, bubbles) stay dark.
2. LIVE pass: no pin, a theme.json in a throwaway folder; a window that is open (info panel, filmstrip,
   zoomed in, a second picture) turns light and back when the FILE changes: same window object, same
   picture, same zoom, no restart.
3. `--status` carries the theme fields."""

import json
import os
import shutil
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _isolate  # noqa: E402  private bus / HOME first
ROOT = _isolate.ROOT
SANDBOX = os.path.join(_isolate.BOX, "sandbox-theme")
CORPUS = os.path.join(ROOT, "corpus")
shutil.rmtree(SANDBOX, ignore_errors=True)
os.makedirs(SANDBOX)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["NFUA_SHELL_THEME"] = "light"
os.environ.setdefault("QT_SCALE_FACTOR", "2")
for k in ("QT_SCREEN_SCALE_FACTORS", "DISPLAY", "SESSION_MANAGER"):
    os.environ.pop(k, None)
os.environ["XDG_DATA_HOME"] = os.path.join(SANDBOX, "xdg-data")
os.environ["XDG_CACHE_HOME"] = os.path.join(SANDBOX, "xdg-cache")
os.environ["XDG_CONFIG_HOME"] = os.path.join(SANDBOX, "xdg-config")
os.environ["NFUA_SHELL_REGION"] = "en_US:en_US"
os.environ["NFUA_PHOTOVIEWER_CONFIG"] = os.path.join(SANDBOX, "config.json")
os.environ["NFUA_PHOTOVIEWER_SERVER"] = os.path.join(SANDBOX, "viewer.sock")
os.environ["NFUA_PHOTOVIEWER_LOG"] = os.path.join(SANDBOX, "error.log")
THEME_FILE = os.path.join(SANDBOX, "theme.json")
sys.path.insert(0, os.path.dirname(HERE))

import wire  # noqa: E402,F401  (finds nfua_common)
from nfua_common import fonts  # noqa: E402
from PyQt6.QtGui import QFont, QImageReader
from PyQt6.QtWidgets import QApplication

import decode as D
import ui
import viewer as V
from nfua_common import theme
from nfua_common.qt import mode as qmode

app = QApplication(["theme-test"])
app.setStyle("Fusion")
app.setPalette(V.app_palette())
app.setFont(QFont(fonts.family("ui"), 9))
app.setStyleSheet(ui.STYLE)
QImageReader.setAllocationLimit(D.FULL_LIMIT // D.MB)
cfg = V.load_config()
cfg["geometry"] = [0, 0, 1200, 800]
cfg["resident"] = False
APP = V.App(app, cfg)


def pump(sec=0.05):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.003)


def wait(cond, timeout=10.0, what="condition"):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.003)
    raise AssertionError(f"timed out waiting for {what}")


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def shown(w):
    p = w.canvas.pic
    return p is not None and p.ok and p.path == w.path and not w.canvas.waiting


def window(name):
    w = APP.open(os.path.join(CORPUS, name))
    wait(lambda: shown(w), what=f"{name} shown")
    pump(0.3)
    return w


def distinct(img):
    seen = set()
    for y in range(0, img.height(), max(1, img.height() // 40)):
        for x in range(0, img.width(), max(1, img.width() // 40)):
            seen.add(img.pixel(x, y))
    return len(seen)


def lum(c):
    out = []
    for v in (c.red(), c.green(), c.blue()):
        v /= 255.0
        out.append(v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
    return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]


TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


# ---------------------------------------------------------------- 1. light
@test
def light_start_and_contrast():
    check(ui.MODE[0] == "light" and theme.mode("apps") == "light", "starts light from the pin")
    H = ui.hexes("light")
    pairs = [("text", "bar"), ("text", "bg"), ("dim", "bar"), ("dim", "bg"), ("grey", "bar"), ("grey", "bg"),
             ("red", "bar"), ("text", "hover"), ("text", "press"), ("dim", "hover"),
             ("on_accent", "accent_lo"), ("panel_head", "panel"), ("panel_key", "panel"), ("link", "panel"),
             ("text", "panel"), ("text", "strip"), ("text", "btn"), ("text", "field"), ("text", "btn_hover"),
             ("text", "btn_press"), ("text", "hist_bg"), ]
    bad = []
    for a, b in (("empty", "bg"), ("accent", "bar"), ("sl_thumb", "bar")):       # decorative / non-text: 3:1
        if theme.contrast(H[a], H[b]) < 3.0:
            bad.append((a, b))
    for a, b in pairs:
        r = theme.contrast(H[a], H[b])
        floor = 4.5
        if r < floor:
            bad.append((a, b, round(r, 2)))
    check(not bad, f"contrast below the floor: {bad}")
    check(lum(ui.C_BAR) > 0.8 and lum(ui.C_BG) > 0.6, "bars and backdrop are light")
    check(lum(ui.C_FULL) < 0.01, "full-screen backdrop stays black")
    check(len(ui.STYLE) > 500 and "#f0f0f0" in ui.STYLE and "#2b2b2b" not in ui.STYLE, "style sheet is the light one")
    pal = V.app_palette()
    check(lum(pal.window().color()) > 0.8 and lum(pal.windowText().color()) < 0.05, "palette is light")


@test
def light_window_pictures():
    w = window("jpeg_exif_thumb_big.jpg")
    w.cfg["info_panel"] = w.cfg["filmstrip"] = False
    w.toggle_panel("info_panel")
    w.toggle_panel("filmstrip")
    pump(0.5)
    img = w.grab().toImage()
    check(distinct(img) > 6, "window picture is not one flat colour")
    top = img.pixelColor(img.width() // 2, 4)
    check(lum(top) > 0.7, f"top bar light: {top.name()}")
    cv = w.canvas.grab().toImage()
    edges = [cv.pixelColor(3, cv.height() // 2), cv.pixelColor(cv.width() - 4, cv.height() // 2),
             cv.pixelColor(cv.width() // 2, 3), cv.pixelColor(cv.width() // 2, cv.height() - 4)]
    check(any(abs(lum(c) - lum(ui.C_BG)) < 0.02 for c in edges), f"picture backdrop light: {[c.name() for c in edges]}")
    centre_light = cv.pixelColor(cv.width() // 2, cv.height() // 2).getRgb()
    check(w.info.isVisible() and w.strip.isVisible(), "panels shown")
    ip = w.info.grab().toImage()
    check(lum(ip.pixelColor(2, 2)) > 0.8, "info panel light")
    check(lum(w.strip.grab().toImage().pixelColor(2, 12)) > 0.7, "filmstrip light")
    texts = [(l.text(), l.styleSheet()) for l in w.info.body.findChildren(V.QLabel)]
    check(texts and all("#ffffff" not in s for _, s in texts), f"no white text left in the info panel: {texts[:3]}")
    # the picture is the same in dark; the backdrop is not
    ui.apply_mode("dark")
    try:
        w.restyle()
        pump(0.2)
        e2 = w.canvas.grab().toImage()
        centre_dark = e2.pixelColor(cv.width() // 2, cv.height() // 2).getRgb()
        dark_edges = [e2.pixelColor(3, cv.height() // 2), e2.pixelColor(cv.width() - 4, cv.height() // 2),
                      e2.pixelColor(cv.width() // 2, 3), e2.pixelColor(cv.width() // 2, cv.height() - 4)]
    finally:
        ui.apply_mode("light")
        w.restyle()
    check(centre_dark == centre_light, f"picture unchanged: {centre_dark} vs {centre_light}")
    check(any(lum(c) < 0.05 for c in dark_edges), "dark backdrop back")
    w.cfg["info_panel"] = w.cfg["filmstrip"] = True
    w.toggle_panel("info_panel")
    w.toggle_panel("filmstrip")
    w.close()
    pump(0.1)


@test
def light_message_and_overlays():
    w = window("jpeg_exif_thumb_big.jpg")
    w.open_path(os.path.join(CORPUS, "garbage.png"))
    wait(lambda: w.canvas.message is not None, what="message screen")
    pump(0.3)
    img = w.canvas.grab().toImage()
    check(distinct(img) > 4, "message screen has glyph and text")
    cs = {img.pixelColor(x, y).rgb() for x in range(0, img.width(), 7) for y in range(0, img.height(), 7)}
    check(any(lum(img.pixelColor(x, y)) < 0.25 for x in range(0, img.width(), 3)
              for y in range(img.height() // 3, img.height() * 2 // 3, 3)), "message text is dark on the light backdrop")
    w.canvas.dark = True                              # full screen: black backdrop, light text
    pump(0.2)
    img = w.canvas.grab().toImage()
    check(lum(img.pixelColor(3, 3)) < 0.01, "full-screen backdrop black in light mode")
    check(any(lum(img.pixelColor(x, y)) > 0.5 for x in range(0, img.width(), 3)
              for y in range(img.height() // 3, img.height() * 2 // 3, 3)), "message text readable on black")
    w.canvas.dark = False
    w.close()
    pump(0.1)


@test
def light_menu_and_dialog():
    from PyQt6.QtWidgets import QMenu, QPushButton, QDialog
    m = QMenu()
    m.addAction("Copy")
    m.addAction("Paste").setEnabled(False)
    m.adjustSize()
    img = m.grab().toImage()
    check(lum(img.pixelColor(img.width() // 2, 6)) > 0.8, "menu light")
    d = QDialog()
    b = QPushButton("OK", d)
    d.resize(200, 100)
    d.show()
    pump(0.1)
    check(lum(d.grab().toImage().pixelColor(150, 90)) > 0.8, "dialog light")
    d.close()


# ---------------------------------------------------------------- 2. live file
@test
def live_file_change():
    os.environ["NFUA_SHELL_THEME"] = ""
    os.environ["NFUA_SHELL_THEME_FILE"] = THEME_FILE
    json.dump({"apps": "dark", "shell": "dark"}, open(THEME_FILE, "w"))
    check(theme.mode("apps") == "dark", "file says dark")
    stop = qmode.follow(app, APP.restyle, which="apps", set_palette=False)
    try:
        check(ui.MODE[0] == "dark", "followed to dark at once")
        w = window("jpeg_gps.jpg")
        w.cfg["info_panel"] = w.cfg["filmstrip"] = False
        w.toggle_panel("info_panel")
        w.toggle_panel("filmstrip")
        w.canvas.set_zoom(1.0)
        wait(lambda: w.info.hist is not None, what="histogram")
        pump(0.4)
        dark_labels = {l.styleSheet() for l in w.info.body.findChildren(V.QLabel)}
        path, zoom = w.path, w.canvas.zoom
        pal_dark = app.palette().window().color().name()
        for want in ("light", "dark", "light"):
            tmp = THEME_FILE + ".tmp"
            json.dump({"apps": want, "shell": want}, open(tmp, "w"))
            os.replace(tmp, THEME_FILE)
            wait(lambda: ui.MODE[0] == want, timeout=6, what=f"window follows the file to {want}")
            pump(0.3)
            check(w in APP.windows and w.path == path and w.canvas.zoom == zoom,
                  f"same window, picture and zoom after {want}")
            check(w.info.isVisible() and w.strip.isVisible(), "panels still open")
            bar = w.grab().toImage().pixelColor(w.width() // 2, 4)
            check((lum(bar) > 0.7) == (want == "light"), f"bar colour follows {want}: {bar.name()}")
            check(app.styleSheet() == ui.STYLE and (lum(app.palette().window().color()) > 0.5) == (want == "light"),
                  "application style sheet and palette follow")
            labs = {l.styleSheet() for l in w.info.body.findChildren(V.QLabel)}
            check((labs == dark_labels) == (want == "dark"), f"info rows recoloured for {want}")
        check(pal_dark != app.palette().window().color().name(), "palette changed")
        w.close()
        pump(0.1)
    finally:
        stop()


@test
def status_fields():
    os.environ["NFUA_SHELL_THEME"] = "light"
    st = APP.state()
    check(st.get("theme") == "light" and st.get("theme_which") == "apps" and "theme_wanted" not in st,
          f"status fields: {st}")
    os.environ["NFUA_SHELL_THEME"] = "dark"
    check(APP.state().get("theme") == "dark", "status dark")


def main():
    only = sys.argv[sys.argv.index("-k") + 1] if "-k" in sys.argv else None
    ok = bad = 0
    for fn in TESTS:
        if only and only not in fn.__name__:
            continue
        t0 = time.time()
        try:
            fn()
            ok += 1
            print(f"ok    {fn.__name__:<30} {time.time() - t0:.1f} s", flush=True)
        except Exception:
            bad += 1
            print(f"FAIL  {fn.__name__}", flush=True)
            traceback.print_exc()
    print(f"{ok} passed, {bad} failed")
    sys.stdout.flush()
    os._exit(1 if bad else 0)


main()
