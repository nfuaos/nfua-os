#!/usr/bin/env python3
"""Offscreen tests of the viewer window (no real screen, no real files touched).

    tests/test_viewer.py [--quick] [-k name]

Every file operation (delete, rotate, copy) runs on copies inside a throwaway sandbox
folder; the Recycle Bin is a private one (XDG_DATA_HOME points into the sandbox), and
the destructive entry points refuse any path outside the sandbox."""

import json
import os
import resource
import shutil
import struct
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _isolate  # noqa: E402  private bus / HOME first
ROOT = _isolate.ROOT
SANDBOX = os.path.join(_isolate.BOX, "sandbox")
CORPUS = os.path.join(ROOT, "corpus")
shutil.rmtree(SANDBOX, ignore_errors=True)
os.makedirs(SANDBOX)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_SCALE_FACTOR", "2")
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)   # XFCE sets a bare "2" that would stack on top (4x)
os.environ.pop("DISPLAY", None)
os.environ["XDG_DATA_HOME"] = os.path.join(SANDBOX, "xdg-data")          # private Recycle Bin
os.environ["XDG_CACHE_HOME"] = os.path.join(SANDBOX, "xdg-cache")        # private thumbnail cache
os.environ["NFUA_SHELL_REGION"] = "en_US:en_US"           # numbers and dates in a fixed form
os.environ.setdefault("NFUA_SHELL_THEME", "dark")      # the suite checks the dark look; test_theme.py does light
os.environ["NFUA_PHOTOVIEWER_CONFIG"] = os.path.join(SANDBOX, "config.json")
os.environ["NFUA_PHOTOVIEWER_SERVER"] = os.path.join(SANDBOX, "viewer.sock")
TRACE = os.path.join(SANDBOX, "trace.log")
os.environ["NFUA_PHOTOVIEWER_LOG"] = os.path.join(SANDBOX, "error.log")
os.environ["NFUA_PHOTOVIEWER_TRACE"] = TRACE
sys.path.insert(0, os.path.dirname(HERE))
# Paint is another program, found through the library by its command: a stand-in on PATH (never started for real:
# the suite's launch() records the command line instead)
_bin = os.path.join(SANDBOX, "bin")
os.makedirs(_bin)
with open(os.path.join(_bin, "nfua-paint"), "w") as _f:
    _f.write("#!/bin/sh\nexit 0\n")
os.chmod(os.path.join(_bin, "nfua-paint"), 0o755)
os.environ["PATH"] = _bin + os.pathsep + os.environ.get("PATH", "")

from PyQt6.QtCore import QPoint, QPointF, Qt, qInstallMessageHandler
from PyQt6.QtGui import QGuiApplication, QImageReader, QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox

import decode as D
import folder as FO
import meta
import store as S
import viewer as V

QUICK = "--quick" in sys.argv
ONLY = sys.argv[sys.argv.index("-k") + 1] if "-k" in sys.argv else None
FAILS, RESULTS = [], {}


# ---------------------------------------------------------------- fences
def inside(p):
    return os.path.realpath(p).startswith(os.path.realpath(SANDBOX) + os.sep)


def fence(fn, name, argi=0):
    def wrapped(*a, **k):
        path = a[argi]
        if not inside(path):
            raise RuntimeError(f"TEST FENCE: {name} on {path} outside the sandbox")
        return fn(*a, **k)
    return wrapped


meta.rotate_jpeg = fence(meta.rotate_jpeg, "rotate_jpeg")
meta.rotate_tiff = fence(meta.rotate_tiff, "rotate_tiff")
meta.replace_file = fence(meta.replace_file, "replace_file")
V.rewrite_turned = fence(V.rewrite_turned, "rewrite_turned")
_real_transfer = V.transfer_file


def guarded_transfer(src, dst, move):
    if not inside(src) or not inside(dst):
        raise RuntimeError(f"TEST FENCE: transfer {src} -> {dst} outside the sandbox")
    return _real_transfer(src, dst, move)


V.transfer_file = guarded_transfer
LAUNCHED = []                                   # programs the viewer would start (never started in tests)


V.launch = lambda cmd: LAUNCHED.append(cmd)
_real_run = V.subprocess.run


def guarded_run(cmd, *a, **k):
    if cmd[:2] == ["gio", "trash"] and cmd[2:3] != ["--list"]:
        for p in cmd[2:]:
            if p not in ("--", "--restore") and not p.startswith("trash:") and not inside(p):
                raise RuntimeError(f"TEST FENCE: gio trash {p} outside the sandbox")
    return _real_run(cmd, *a, **k)


V.subprocess.run = guarded_run
_real_delete = V.ViewerWindow.delete_current


def guarded_delete(self):
    if self.path and not inside(self.path):
        raise RuntimeError(f"TEST FENCE: delete {self.path} outside the sandbox")
    return _real_delete(self)


V.ViewerWindow.delete_current = guarded_delete

# no modal dialogs: answers come from here
ANSWER = {"lossy": "Rotate and save", "conflict": "Keep both"}
WARNINGS = []
QMessageBox.warning = staticmethod(lambda *a, **k: WARNINGS.append(a[2] if len(a) > 2 else ""))


def _box_exec(self):
    for want in (ANSWER.get("lossy"), ANSWER.get("conflict")):
        for b in self.buttons():
            if b.text().replace("&", "").startswith(want):
                b.click()
                return 0
    return 0


QMessageBox.exec = _box_exec
QMenu.exec = lambda self, *a, **k: None
from nfua_common.qt import filedialog as FD     # every file dialog answers Cancel (tests/filedialog_test.py: the portal)
FD.ask = lambda *a, **k: FD.Result(via="qt", cancelled=True)

# Explorer's sort settings come from a sandbox copy
EXPL = os.path.join(SANDBOX, "explorer-config.json")
FO.EXPLORER_CONFIG = EXPL


def explorer_cfg(**kw):
    json.dump(kw, open(EXPL, "w"))
    os.utime(EXPL, ns=(time.time_ns(), time.time_ns()))
    FO._cfg_cache[0] = None


explorer_cfg(sort=[0, 0], show_hidden=False)

# ---------------------------------------------------------------- harness
app = QApplication(["test"])
app.setStyle("Fusion")
app.setPalette(V.dark_palette())
app.setStyleSheet(V.ui.STYLE)
qInstallMessageHandler(D.qt_message)
QImageReader.setAllocationLimit(D.FULL_LIMIT // D.MB)
D.tune_malloc()
cfg = V.load_config()
cfg["geometry"] = [0, 0, 1200, 800]
cfg["resident"] = False
APP = V.App(app, cfg)


def pump(sec=0.05):
    end = time.time() + sec
    while True:
        app.processEvents()
        if time.time() >= end:
            break
        time.sleep(0.002)


def wait(cond, timeout=10.0, what="condition"):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.002)
    raise AssertionError(f"timed out waiting for {what}")


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def shown(w, name=None):
    p = w.canvas.pic
    return p is not None and (p.ok or p.error is not None) and p.path == w.path and \
        (name is None or os.path.basename(p.path) == name) and not w.canvas.waiting


def sandbox_copy(names, sub):
    d = os.path.join(SANDBOX, sub)
    os.makedirs(d, exist_ok=True)
    out = []
    for n in names:
        dst = os.path.join(d, os.path.basename(n))
        shutil.copy2(n if os.path.isabs(n) else os.path.join(CORPUS, n), dst)
        out.append(dst)
    return out


def corners(img):
    w, h = img.width(), img.height()
    pts = [(w // 8, h // 8), (w * 7 // 8, h // 8), (w // 8, h * 7 // 8), (w * 7 // 8, h * 7 // 8)]
    return [img.pixelColor(x, y).getRgb()[:3] for x, y in pts]


def near(c, want, tol=40):
    return all(abs(a - b) <= tol for a, b in zip(c, want))


RED, GREEN, BLUE, WHITE = (230, 30, 30), (30, 200, 40), (30, 60, 230), (245, 245, 245)
QUAD = [RED, GREEN, BLUE, WHITE]
QUAD_CW = [BLUE, RED, WHITE, GREEN]
QUAD_CCW = [GREEN, WHITE, RED, BLUE]


def window(path):
    w = APP.open(path)
    wait(lambda: shown(w), what=f"{path} shown")
    if w.listing is not None:
        wait(lambda: w.listing is None, what="folder listed")
    return w


def close(w):
    w.close()
    pump(0.05)


TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


# ---------------------------------------------------------------- tests
@test
def sort_order():
    d = os.path.join(SANDBOX, "sort")
    shutil.copytree(os.path.join(ROOT, "sort"), d)
    explorer_cfg(sort=[0, 0], show_hidden=False)
    names = [os.path.basename(p) for p in FO.list_images(d)]
    check(names == ["a picture.gif", "b.webp", "img1.jpg", "img2.jpg", "Img3.png", "img10.jpg", "z.bmp", "фото.jpg"],
          f"name order {names}")
    explorer_cfg(sort=[0, 0], show_hidden=False, folders={d: {"sort": [0, 1]}})
    names = [os.path.basename(p) for p in FO.list_images(d)]
    check(names[0] == "фото.jpg" and names[-1] == "a picture.gif", f"descending per folder {names}")
    explorer_cfg(sort=[3, 0], show_hidden=True)
    paths = FO.list_images(d)
    sizes = [os.path.getsize(p) for p in paths]
    check(sizes == sorted(sizes), "size order")
    check(any(os.path.basename(p) == ".hidden.jpg" for p in paths), "hidden shown when Explorer shows them")
    explorer_cfg(sort=[0, 0], show_hidden=False)
    w = window(os.path.join(d, "img2.jpg"))
    check(len(w.items) == 8 and w.index == 3, f"window list {len(w.items)} index {w.index}")
    seq = []
    for _ in range(9):
        w.navigate(1)
        wait(lambda: shown(w))
        seq.append(os.path.basename(w.path))
    check(seq[:5] == ["Img3.png", "img10.jpg", "z.bmp", "фото.jpg", "a picture.gif"], f"next order {seq}")
    QTest.keyClick(w, Qt.Key.Key_End)
    wait(lambda: shown(w, "фото.jpg"))
    QTest.keyClick(w, Qt.Key.Key_Home)
    wait(lambda: shown(w, "a picture.gif"))
    QTest.keyClick(w, Qt.Key.Key_PageUp)                  # wraps to the last
    wait(lambda: shown(w, "фото.jpg"))
    QTest.keyClick(w, Qt.Key.Key_Right)
    wait(lambda: shown(w, "a picture.gif"))
    QTest.keyClick(w, Qt.Key.Key_Left)
    wait(lambda: shown(w, "фото.jpg"))
    # a new file appears in the folder: the next flip sees it
    shutil.copy2(os.path.join(d, "img1.jpg"), os.path.join(d, "img1b.jpg"))
    os.utime(d)
    w.go_to(2)
    wait(lambda: shown(w, "img1.jpg"))
    w.navigate(1)
    wait(lambda: w.listing is None)
    wait(lambda: shown(w))
    check("img1b.jpg" in [os.path.basename(p) for p in w.items], "new file not listed after folder change")
    close(w)


@test
def open_variants():
    w = APP.open(os.path.join(ROOT, "sort"))                # a folder: its first picture
    wait(lambda: shown(w))
    check(os.path.basename(w.path) == "a picture.gif", f"folder opened at {w.path}")
    w.open_path(os.path.join(CORPUS, "text_named.jpg"))
    wait(lambda: shown(w))
    check(w.canvas.message is not None and "damaged" in w.canvas.message[0], f"text file message {w.canvas.message}")
    w.open_path(os.path.join(SANDBOX, "nope", "missing.jpg"))
    wait(lambda: shown(w))
    check(w.canvas.message is not None and "moved or deleted" in w.canvas.message[0], f"missing {w.canvas.message}")
    locked = sandbox_copy(["jpeg_basic.jpg"], "locked")[0]
    os.chmod(locked, 0)
    w.open_path(locked)
    wait(lambda: shown(w))
    check(w.canvas.message is not None and "permission" in w.canvas.message[0], f"unreadable {w.canvas.message}")
    os.chmod(locked, 0o644)
    w.open_path(os.path.join(ROOT, "huge", "bomb_png_60000x60000.png"))
    wait(lambda: shown(w))
    check(w.canvas.message is not None and "too large" in w.canvas.message[0], f"bomb {w.canvas.message}")
    w.open_path(os.path.join(CORPUS, "no_extension"))
    wait(lambda: shown(w))
    check(w.canvas.pic_ok() and w.canvas.pic.width == 300, "file without extension")
    empty = os.path.join(SANDBOX, "emptydir")
    os.makedirs(empty, exist_ok=True)
    w.open_path(empty)
    pump(0.1)
    check(w.canvas.message is not None and "no pictures" in w.canvas.message[0], "empty folder message")
    close(w)


@test
def zoom_and_pan():
    w = window(os.path.join(CORPUS, "jpeg_exif_thumb_big.jpg"))
    c = w.canvas
    c.smooth_zoom = False                   # this test checks states right after each step
    vw, vh = c.box()
    fit = c.fit_scale()
    check(abs(fit - min(vw / 2400, vh / 1600)) < 1e-9, "fit scale")
    pv = c.pic.preview
    check((pv.width(), pv.height()) == D.fit_size(2400, 1600, vw, vh), "preview made for the window")
    # wheel zoom keeps the picture point under the cursor still
    d = c.dpr()
    pos = QPointF(c.width() * 0.3, c.height() * 0.4)
    x0, y0, z0 = c.origin()
    px, py = (pos.x() * d - x0) / z0, (pos.y() * d - y0) / z0
    ev = QWheelEvent(pos, c.mapToGlobal(pos), QPoint(0, 0), QPoint(0, 360), Qt.MouseButton.NoButton,
                     Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(c, ev)
    x1, y1, z1 = c.origin()
    check(abs(z1 - 1.0) < 1e-6, f"wheel zoom stops at 100 % first: {z1}")
    qx, qy = (pos.x() * d - x1) / z1, (pos.y() * d - y1) / z1
    check(abs(qy - py) < 1.5, f"anchor moved {px:.1f},{py:.1f} -> {qx:.1f},{qy:.1f}")   # x: as wide as the window, centred
    wait(lambda: c.pic.full is not None, what="full picture for zoom")
    QTest.keyClick(w, Qt.Key.Key_1, Qt.KeyboardModifier.ControlModifier)
    check(abs(c.eff_zoom() - 1.0) < 1e-9 and not c.is_fit(), "Ctrl+1 actual size")
    img, s = c._source(1.0)
    check(img is c.pic.full and s == 1.0, "drawn from the full picture at 100 %")
    # arrows pan while the picture is larger than the window
    c.set_zoom(1.5)
    cx = c.cx
    QTest.keyClick(w, Qt.Key.Key_Right)
    check(c.cx > cx and os.path.basename(w.path) == "jpeg_exif_thumb_big.jpg", "Right pans when zoomed")
    for _ in range(40):
        QTest.keyClick(w, Qt.Key.Key_Right)
    check(abs(c.cx - (2400 - vw / 3)) < 1, f"pan stops at the edge {c.cx}")
    check(os.path.basename(w.path) == "jpeg_exif_thumb_big.jpg", "arrows at the edge must not flip pictures")
    # dragging pans
    c.cy = c.pic.height / 2
    cy = c.cy
    QTest.mousePress(c, Qt.MouseButton.LeftButton, pos=QPoint(400, 300))
    QTest.mouseMove(c, QPoint(400, 200))
    QTest.mouseRelease(c, Qt.MouseButton.LeftButton, pos=QPoint(400, 200))
    check(c.cy > cy, "drag up moves the view down")
    QTest.keyClick(w, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
    check(c.is_fit(), "Ctrl+0 fit")
    c.set_zoom(1000)
    check(c.eff_zoom() == c.max_zoom(), "max zoom clamp")
    c.set_zoom(0.0001)
    check(c.is_fit(), "zooming below fit snaps to fit")
    # the zoom slider
    w.show_zoom_popup()
    w._zoom_slider(1.0)
    check(abs(c.eff_zoom() - c.max_zoom()) < 1e-6, "slider top = max zoom")
    w._zoom_slider(0.0)
    check(c.is_fit(), "slider bottom = fit")
    w.zoom_popup.close()
    # the bar's toggle
    check(w.bottom.actual.code == V.ui.G_ACTUAL, "bar shows Actual size in fit")
    w.toggle_actual()
    check(w.bottom.actual.code == V.ui.G_FIT, "bar shows Fit after zooming")
    close(w)


@test
def smooth_zoom():
    w = window(os.path.join(ROOT, "huge", "huge_jpeg_12000x9000.jpg"))
    c = w.canvas
    d = c.dpr()
    fit = c.fit_scale()
    pos = QPointF(c.width() * 0.7, c.height() * 0.3)
    x0, y0, z0 = c.origin()
    px, py = (pos.x() * d - x0) / z0, (pos.y() * d - y0) / z0

    def wheel(notches, p=pos):
        ev = QWheelEvent(p, c.mapToGlobal(p), QPoint(0, 0), QPoint(0, 120 * notches), Qt.MouseButton.NoButton,
                         Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(c, ev)
    # frame times while gliding (paint of a 108 MP picture at 200 % desktop scale)
    times = []
    orig = c._paint

    def timed(p):
        t = time.perf_counter()
        orig(p)
        times.append((time.perf_counter() - t) * 1000)
    c._paint = timed
    wheel(2)
    check(c.zooming(), "wheel zoom is animated")
    wait(lambda: not c.zooming(), what="glide ends")
    z = c.eff_zoom()
    check(abs(z - fit * 1.25 ** 2) < 1e-6, f"two notches = 1.25^2 x fit, got {z / fit}")
    x1, y1, z1 = c.origin()
    qx, qy = (pos.x() * d - x1) / z1, (pos.y() * d - y1) / z1
    check(abs(qx - px) < 2 / z1 + 1 and abs(qy - py) < 2 / z1 + 1, "point under the cursor stays put")
    seen = []
    for _ in range(14):                      # continuous scrolling, 25 ms between notches
        wheel(1)
        pump(0.025)
        seen.append(c.z_to)
    check(seen.count(1.0) >= 4, f"zooming in rests at 100 % for a moment: {[round(s, 2) for s in seen]}")
    wait(lambda: not c.zooming())
    pump(0.35)
    wheel(1)
    wait(lambda: not c.zooming())
    check(c.eff_zoom() > 1.0, "after the pause the next notch goes past 100 %")
    c._paint = orig
    times.sort()
    RESULTS["zoom glide on 108 MP: frame paint median / max (ms)"] = (round(times[len(times) // 2], 1), round(times[-1], 1))
    # mini map: shown while zoomed, a click there moves the view
    c.show_nav()
    r = c.nav_rect()
    check(r is not None, "mini map shown while zoomed in")
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=QPoint(r.x() + 2, r.y() + 2))
    check(c.cx < c.pic.width * 0.2 and c.cy < c.pic.height * 0.2, f"mini map click moves the view ({c.cx:.0f},{c.cy:.0f})")
    # flick: a fast drag keeps gliding after release
    c.cx, c.cy = c.pic.width / 2, c.pic.height / 2
    QTest.mousePress(c, Qt.MouseButton.LeftButton, pos=QPoint(600, 400))
    for i in range(1, 6):
        QTest.mouseMove(c, QPoint(600 - i * 40, 400))
        time.sleep(0.008)
    QTest.mouseRelease(c, Qt.MouseButton.LeftButton, pos=QPoint(400, 400))
    cx = c.cx
    check(c.flick_timer.isActive(), "flick goes on after release")
    pump(0.3)
    check(c.cx > cx, "flick keeps moving the view")
    # Z and middle click: fit <-> 100 %
    QTest.keyClick(w, Qt.Key.Key_Z)
    wait(lambda: not c.zooming())
    check(c.is_fit(), "Z from 100 %+ goes to fit")
    QTest.mouseClick(c, Qt.MouseButton.MiddleButton, pos=QPoint(300, 300))
    wait(lambda: not c.zooming())
    check(abs(c.eff_zoom() - 1.0) < 1e-9, "middle click: actual size")
    check(w.bottom.percent.text() == "100%", f"bar shows {w.bottom.percent.text()}")
    # pinch
    from PyQt6.QtGui import QNativeGestureEvent, QPointingDevice
    ev = QNativeGestureEvent(Qt.NativeGestureType.ZoomNativeGesture, QPointingDevice.primaryPointingDevice(), 2,
                             QPointF(300, 300), QPointF(300, 300), c.mapToGlobal(QPointF(300, 300)), 0.5,
                             QPointF(0, 0))
    QApplication.sendEvent(c, ev)
    check(abs(c.eff_zoom() - 1.5) < 1e-6, f"pinch zoom {c.eff_zoom()}")
    # keep zoom when flipping
    c.keep_zoom = True
    c.set_zoom(1.0)
    c.cx, c.cy = c.pic.width * 0.4, c.pic.height * 0.45
    fx = 0.4
    w.open_path(os.path.join(ROOT, "flip", "base_04.jpg"))
    wait(lambda: shown(w, "base_04.jpg"))
    check(abs(c.eff_zoom() - 1.0) < 1e-9 and abs(c.cx / c.pic.width - fx) < 0.01 and abs(c.cy / c.pic.height - 0.45) < 0.01,
          f"keep zoom between pictures: zoom {c.eff_zoom()} fx {c.cx / c.pic.width:.3f} want {fx:.3f} kept {getattr(c, 'kept', None)}")
    c.keep_zoom = False
    w.navigate(1)
    wait(lambda: shown(w))
    check(c.is_fit(), "without keep zoom a new picture fits the window")
    close(w)
    APP.store.clear()


@test
def info_panel():
    w = window(os.path.join(CORPUS, "jpeg_gps.jpg"))
    check(not w.info.isVisible(), "info panel hidden at first")
    box0 = w.canvas.box()
    QTest.keyClick(w, Qt.Key.Key_I)
    check(w.info.isVisible() and w.cfg["info_panel"], "I shows the info panel")
    wait(lambda: w.info.hist is not None and w.info.camera, what="histogram and EXIF")
    texts = [l.text() for l in w.info.body.findChildren(V.QLabel)]
    check(any("50.45000° N" in s for s in texts) and any("openstreetmap.org/?mlat=50.450000" in s for s in texts),
          f"GPS rows / map link: {texts}")
    check(any("TestMake X100" in s for s in texts), "camera row")
    from nfua_common import fmt
    st = os.stat(os.path.join(CORPUS, "jpeg_gps.jpg"))
    check(fmt.datetime(st.st_mtime) in texts and fmt.size(st.st_size) in texts,
          f"size and date in the shell's regional format (nfua_common.fmt): {texts}")
    check(sum(w.info.hist[0]) > 1000, "histogram counted")
    pump(0.3)
    check(w.canvas.box()[0] < box0[0], "picture area narrower beside the panel")
    w.open_path(os.path.join(CORPUS, "jpeg_exif_thumb_big.jpg"))
    wait(lambda: shown(w) and APP.store.fits(w.canvas.pic, w.canvas.box()), what="picture fitted to the narrower area")
    w.navigate(1)
    wait(lambda: shown(w))
    wait(lambda: w.info.path == w.path, what="panel follows the shown picture")
    QTest.keyClick(w, Qt.Key.Key_I)
    check(not w.info.isVisible() and not w.cfg["info_panel"], "I hides it again")
    close(w)


@test
def filmstrip():
    explorer_cfg(sort=[0, 0], show_hidden=False)
    w = window(os.path.join(CORPUS, "jpeg_basic.jpg"))
    QTest.keyClick(w, Qt.Key.Key_F)
    check(w.strip.isVisible(), "F shows the filmstrip")
    s = w.strip
    wait(lambda: s.thumbs.get(w.path), timeout=15, what="thumbnail of the shown picture")
    first, last = s._visible_range()
    wait(lambda: all(s.thumbs.get(s.items[i]) is not None for i in range(first, last + 1)), timeout=30,
         what="thumbnails of the visible strip")
    made = [i for i in range(first, last + 1) if s.thumbs.get(s.items[i])]
    check(len(made) >= (last - first + 1) * 0.7, f"thumbnails made {len(made)} of {last - first + 1}")
    from PyQt6.QtGui import QImageReader as R
    import hashlib
    cache = os.path.join(os.environ["XDG_CACHE_HOME"], "thumbnails", "large",
                         hashlib.md5(V.panels.thumb_uri(w.path).encode()).hexdigest() + ".png")
    check(os.path.exists(cache) and R(cache).read().text("Thumb::URI") == V.panels.thumb_uri(w.path),
          "freedesktop thumbnail written")
    check(os.stat(cache).st_mode & 0o777 == 0o600, "thumbnail file private")
    # click the next item
    x = s.width() / 2 + s.ITEM_W
    target = s.items[w.index + 1]
    s.offset = s.target
    QTest.mouseClick(s, Qt.MouseButton.LeftButton, pos=QPoint(int(x), s.height() // 2))
    wait(lambda: shown(w, os.path.basename(target)))
    check(abs(s.target + (w.index * s.ITEM_W + s.ITEM_W / 2)) < 1e-6, "strip follows the shown picture")
    # thumbnail cache is reused: a fresh Thumbs object reads the file instead of decoding
    t0 = time.perf_counter()
    img = V.panels.make_thumb(w.items[0])
    RESULTS["thumbnail from the shared cache (ms)"] = round((time.perf_counter() - t0) * 1000, 1)
    check(img is not None, "cached thumbnail read")
    QTest.keyClick(w, Qt.Key.Key_F)
    check(not w.strip.isVisible(), "F hides the filmstrip")
    close(w)


@test
def move_and_copy():
    files = sandbox_copy(["jpeg_basic.jpg", "png_rgb.png", "webp_lossy.webp"], "mv")
    dest = os.path.join(SANDBOX, "mv-dest")
    os.makedirs(dest, exist_ok=True)
    explorer_cfg(sort=[0, 0], show_hidden=False)
    w = window(files[0])
    w.transfer(dest, True)
    wait(lambda: os.path.exists(os.path.join(dest, "jpeg_basic.jpg")) and shown(w, "png_rgb.png"),
         what="moved and the next one shown")
    check(not os.path.exists(files[0]) and len(w.items) == 2, "source gone, list shorter")
    check(w._targets()[0] == dest, "target remembered")
    QTest.keyClick(w, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    wait(lambda: os.path.exists(files[0]) and shown(w, "jpeg_basic.jpg"), what="move undone")
    check(not os.path.exists(os.path.join(dest, "jpeg_basic.jpg")), "undo moved it back")
    # copy, then a copy onto a name that is taken: keep both
    # the file appears while the worker thread still runs; the undo record is pushed when the viewer's own
    # thread has seen it finish, and Ctrl+Z before that would undo the previous operation (flaky under load)
    def recorded(name):
        return lambda: bool(w.undo_stack) and w.undo_stack[-1].get("dst") == os.path.join(dest, name)
    w.transfer(dest, False)
    wait(recorded("jpeg_basic.jpg"), what="first copy recorded")
    check(os.path.exists(files[0]), "copy keeps the original")
    w.transfer(dest, False)
    wait(recorded("jpeg_basic (2).jpg"), what="keep both")
    QTest.keyClick(w, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    wait(lambda: not os.path.exists(os.path.join(dest, "jpeg_basic (2).jpg")), what="copy undone")
    # replace sends the old one to the Recycle Bin
    ANSWER["conflict"] = "Replace"
    w.transfer(dest, True)
    wait(lambda: not os.path.exists(files[0]), what="moved over an existing file")
    trash = os.path.join(os.environ["XDG_DATA_HOME"], "Trash", "files")
    check(any(n.startswith("jpeg_basic") for n in os.listdir(trash)), "replaced file kept in the Recycle Bin")
    ANSWER["conflict"] = "Keep both"
    # the M menu lists remembered folders
    seen = []
    V.QMenu.exec = lambda self, *a, **k: seen.extend(a.text() for a in self.actions())
    w.transfer_menu(True)
    V.QMenu.exec = lambda self, *a, **k: None
    check(any("mv-dest" in s for s in seen), f"move menu {seen}")
    check(not WARNINGS, f"warnings {WARNINGS}")
    close(w)


@test
def video_clips():
    d = os.path.join(SANDBOX, "vid")
    os.makedirs(d, exist_ok=True)
    for n in ("jpeg_basic.jpg", "video_clip.mp4", "png_rgb.png"):
        shutil.copy2(os.path.join(CORPUS, n), d)
    explorer_cfg(sort=[0, 0], show_hidden=False)
    w = window(os.path.join(d, "jpeg_basic.jpg"))
    check(len(w.items) == 3, f"video listed with the pictures: {w.items}")
    w.navigate(1)
    wait(lambda: shown(w))
    if os.path.basename(w.path) != "video_clip.mp4":
        w.navigate(1)
        wait(lambda: shown(w, "video_clip.mp4"))
    c = w.canvas
    check(c.pic.video and c.pic.duration > 0.5 and (c.pic.width, c.pic.height) == (400, 300), "poster frame")
    r = c.play_rect()
    check(r is not None, "play button")
    LAUNCHED.clear()
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=r.center().toPoint())
    check(LAUNCHED and LAUNCHED[-1][0] == "xdg-open" and LAUNCHED[-1][1].endswith("video_clip.mp4"),
          f"click on play opens the video player {LAUNCHED}")
    QTest.keyClick(w, Qt.Key.Key_Return)
    check(len(LAUNCHED) == 2, "Enter plays too")
    w.toggle_videos()
    wait(lambda: w.listing is None)
    check(len(w.items) == 2 or "video_clip.mp4" in w.path, f"videos hidden from the list: {w.items}")
    w.toggle_videos()
    close(w)


@test
def edit_in_paint():
    f = sandbox_copy(["jpeg_basic.jpg", "video_clip.mp4"], "paint")
    w = window(f[0])
    check(w.can_paint(), "Paint available for a picture")
    check(w.bottom.edit.isEnabled(), "Paint button enabled")
    LAUNCHED.clear()
    w.bottom.edit.click()
    check(LAUNCHED and LAUNCHED[-1][-1] == f[0], f"Paint button starts Paint: {LAUNCHED}")
    names = [n.lower() for n, _ in APP.apps_for(f[0])]
    check(not any(h in n for n in names for h in ("gwenview", "kolourpaint", "ristretto")), f"Open with still lists {names}")
    LAUNCHED.clear()
    QTest.keyClick(w, Qt.Key.Key_E)
    check(LAUNCHED and LAUNCHED[-1][-1] == f[0] and "paint" in " ".join(LAUNCHED[-1][:-1]),
          f"E starts Paint on the file: {LAUNCHED}")
    # Paint saved a cropped version: the viewer shows it when it is active again
    from PIL import Image
    Image.open(f[0]).crop((0, 0, 150, 100)).save(f[0], quality=92)
    os.utime(f[0], ns=(time.time_ns(), time.time_ns() + 1_000_000_000))
    w.reload_if_changed()
    wait(lambda: shown(w) and (w.canvas.pic.width, w.canvas.pic.height) == (150, 100), what="edited picture shown")
    w.open_path(f[1])
    wait(lambda: shown(w, "video_clip.mp4"))
    check(not w.can_paint() and not w.bottom.edit.isEnabled(), "no Paint for video clips")
    LAUNCHED.clear()
    QTest.keyClick(w, Qt.Key.Key_E)
    check(not LAUNCHED, "E does nothing on a video")
    close(w)


@test
def late_results_after_close():
    """Background work finishing after its window closed must not touch the window
    (it raised 'wrapped C/C++ object has been deleted' before 2026-11-11)."""
    import threading
    caught = []
    old_hook, old_thook = sys.excepthook, threading.excepthook
    sys.excepthook = lambda *a: caught.append(a[1])
    threading.excepthook = lambda a: caught.append(a.exc_value)
    try:
        files = sandbox_copy(["jpeg_basic.jpg", "png_rgb.png", "webp_lossy.webp"], "late")
        dest = os.path.join(SANDBOX, "late-dest")
        os.makedirs(dest, exist_ok=True)
        slow = V.transfer_file

        def slow_transfer(src, dst, move):
            time.sleep(0.3)
            return slow(src, dst, move)
        V.transfer_file = slow_transfer
        w = window(files[0])
        w.toggle_panel("info_panel")          # its EXIF / histogram threads report back later too
        w.transfer(dest, True)
        w.relist()
        w.close()
        pump(0.8)
        V.transfer_file = slow
        w.cfg["info_panel"] = False
        check(os.path.exists(os.path.join(dest, "jpeg_basic.jpg")), "the move itself finished")
        check(not caught, f"late results raised: {caught}")
    finally:
        sys.excepthook, threading.excepthook = old_hook, old_thook


@test
def no_file_handle_leak():
    """Pillow's retry for truncated files used to leave the first handle open."""
    def fds():
        return len(os.listdir("/proc/self/fd"))
    D.decode(os.path.join(CORPUS, "png_truncated.png"), (800, 600))
    import gc
    gc.collect()
    n0 = fds()
    for _ in range(30):
        D.decode(os.path.join(CORPUS, "png_truncated.png"), (800, 600))
    gc.disable()                                 # no collector help: handles must be closed explicitly
    try:
        n1 = fds()
    finally:
        gc.enable()
    check(n1 - n0 < 3, f"open file handles grew {n0} -> {n1}")


@test
def rotation():
    files = sandbox_copy(["jpeg_basic.jpg", "jpeg_exif_orient_6.jpg", "tiff_rgb.tif", "tiff_orient_6.tif",
                          "png_rgb.png", "webp_lossy.webp", "psd_raw.psd", "gif_anim.gif", "bmp_24.bmp"], "rot")
    # a JPEG with EXIF but without an orientation tag
    from PIL import Image
    ex = Image.Exif()
    ex[0x010F] = "TestMake"
    p = os.path.join(SANDBOX, "rot", "jpeg_exif_no_orient.jpg")
    Image.open(os.path.join(CORPUS, "jpeg_basic.jpg")).save(p, quality=92, exif=ex.tobytes())
    files.append(p)
    os.setxattr(files[0], "user.xdg.tags", b"keep")

    def scan_data(path):
        data = open(path, "rb").read()
        sos = [s for s in meta.jpeg_segments(data) if s[0] == 0xDA][0]
        return data[sos[1]:]

    w = None
    for f in files:
        name = os.path.basename(f)
        before = scan_data(f) if f.endswith(".jpg") else None
        if w is None:
            w = window(f)
        else:
            w.open_path(f)
            wait(lambda: shown(w, name))
        pic = w.canvas.pic
        dims = (pic.width, pic.height)
        kind = V.rotation_kind(pic)
        w.rotate(1)
        wait(lambda: not w.rotating, what="rotation saved")
        wait(lambda: shown(w))
        disp = w.canvas.pic
        if name in ("gif_anim.gif", "psd_raw.psd"):
            check(kind == "view", f"{name}: should be view-only, got {kind}")
            check((disp.width, disp.height) == (dims[1], dims[0]), f"{name}: view not turned")
            check(D.decode(f, (4000, 4000)).width == dims[0], f"{name}: file must stay unchanged")
            continue
        fresh = D.decode(f, (4000, 4000), full=True)
        check(fresh.ok and (fresh.width, fresh.height) == (200, 300), f"{name}: saved size {fresh.width}x{fresh.height}")
        got = corners(fresh.full)
        tol = 60 if "webp" in name else 40
        check(all(near(g, e, tol) for g, e in zip(got, QUAD_CW)), f"{name}: turned colours {got}")
        check((disp.width, disp.height) == (200, 300), f"{name}: window shows {disp.width}x{disp.height}")
        if before is not None:
            check(scan_data(f) == before, f"{name}: JPEG image data changed (not lossless)")
        # and back
        w.rotate(-1)
        wait(lambda: not w.rotating)
        fresh = D.decode(f, (4000, 4000), full=True)
        check((fresh.width, fresh.height) == (300, 200), f"{name}: turning back")
        if kind != "lossy":
            check(all(near(g, e, tol) for g, e in zip(corners(fresh.full), QUAD)), f"{name}: colours after turning back")
    check(os.getxattr(files[0], "user.xdg.tags") == b"keep", "tags (xattrs) lost by rotation")
    # orientation tag values
    check(meta.exif_orientation(files[0]) == 1, "jpeg orientation back to 1")
    w.open_path(files[0])
    wait(lambda: shown(w, "jpeg_basic.jpg"))
    for _ in range(3):
        w.rotate(-1)
    check(meta.exif_orientation(files[0]) == 6, f"3x ccw = 6, got {meta.exif_orientation(files[0])}")
    # lossy answer "only show it turned" leaves the file alone
    ANSWER["lossy"] = "Only show it turned"
    wp = files[5]
    w.open_path(wp)
    wait(lambda: shown(w, "webp_lossy.webp"))
    st = os.stat(wp).st_mtime_ns
    w.rotate(1)
    pump(0.2)
    check(os.stat(wp).st_mtime_ns == st and w.canvas.pic.width == 200, "view-only answer")
    ANSWER["lossy"] = "Rotate and save"
    close(w)


@test
def delete_and_undo():
    files = sandbox_copy(["jpeg_basic.jpg", "png_rgb.png", "webp_lossy.webp"], "del")
    explorer_cfg(sort=[0, 0], show_hidden=False)
    w = window(files[0])
    check(len(w.items) == 3, "three pictures")
    QTest.keyClick(w, Qt.Key.Key_Delete)
    wait(lambda: shown(w, "png_rgb.png"))
    check(not os.path.exists(files[0]), "deleted file still there")
    trash = os.path.join(os.environ["XDG_DATA_HOME"], "Trash", "files", "jpeg_basic.jpg")
    check(os.path.exists(trash), "not in the (sandbox) Recycle Bin")
    check(len(w.items) == 2, f"items after delete {len(w.items)}")
    QTest.keyClick(w, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    wait(lambda: os.path.exists(files[0]), what="undo delete")
    wait(lambda: shown(w, "jpeg_basic.jpg"))
    wait(lambda: w.listing is None and len(w.items) == 3, what="relisted after undo")
    # deleting the last picture shows the previous one, then the empty message
    w.go_to(2)
    wait(lambda: shown(w, "webp_lossy.webp"))
    w.delete_current()
    wait(lambda: shown(w, "png_rgb.png"))
    w.delete_current()
    wait(lambda: shown(w, "jpeg_basic.jpg"))
    w.delete_current()
    pump(0.1)
    check(w.path is None and w.canvas.message is not None and "no more" in w.canvas.message[0], "empty after deleting all")
    check(not WARNINGS, f"warnings {WARNINGS}")
    close(w)


@test
def clipboard():
    w = window(os.path.join(CORPUS, "png_rgba.png"))
    QTest.keyClick(w, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    md = QGuiApplication.clipboard().mimeData()
    check(md is not None and md.hasUrls() and md.urls()[0].toLocalFile() == w.path, "file URL on the clipboard")
    check(md.hasImage(), "picture on the clipboard")
    img = md.imageData()
    check(img is not None and not img.isNull() and img.width() == 300, f"clipboard picture {img}")
    check(bytes(md.data("x-special/gnome-copied-files")).startswith(b"copy\nfile://"), "gnome copied-files")
    close(w)


@test
def fullscreen_and_slideshow():
    explorer_cfg(sort=[0, 0], show_hidden=False)
    w = window(os.path.join(ROOT, "sort", "img1.jpg"))
    QTest.mouseDClick(w.canvas, Qt.MouseButton.LeftButton, pos=QPoint(200, 200))
    check(w.is_full and not w.bottom.isVisible() and w.canvas.dark, "double-click: full screen")
    QTest.keyClick(w, Qt.Key.Key_Escape)
    check(not w.is_full and w.bottom.isVisible(), "Esc leaves full screen")
    QTest.keyClick(w, Qt.Key.Key_F11)
    check(w.is_full, "F11 full screen")
    QTest.keyClick(w, Qt.Key.Key_F11)
    check(not w.is_full, "F11 again")
    # the window manager switches full screen itself (XFCE's Alt+F11, KWin's window menu)
    w.setWindowState(Qt.WindowState.WindowFullScreen)
    pump(0.1)
    check(w.is_full and not w.bottom.isVisible() and w.canvas.dark, "follows full screen made by the window manager")
    QTest.keyClick(w, Qt.Key.Key_Escape)
    pump(0.1)
    check(not w.is_full and w.bottom.isVisible() and not (w.windowState() & Qt.WindowState.WindowFullScreen),
          "Esc leaves a window-manager full screen")
    w.setWindowState(Qt.WindowState.WindowFullScreen)
    pump(0.1)
    w.setWindowState(Qt.WindowState.WindowNoState)
    pump(0.1)
    check(not w.is_full and w.bottom.isVisible() and not w.canvas.dark, "follows the window manager leaving full screen")
    w.start_slideshow()
    w.setWindowState(Qt.WindowState.WindowNoState)
    pump(0.1)
    check(not w.slideshow and not w.is_full, "slide show stops when the window manager leaves full screen")
    w.cfg["slideshow_speed"] = 250
    start = w.index
    QTest.keyClick(w, Qt.Key.Key_F5)
    check(w.slideshow and w.is_full, "F5 slide show")
    pump(1.2)
    moved = (w.index - start) % len(w.items)
    check(moved >= 3, f"slide show advanced {moved}")
    QTest.keyClick(w, Qt.Key.Key_Space)
    i = w.index
    pump(0.6)
    check(w.index == i and w.slide_paused, "Space pauses")
    QTest.keyClick(w, Qt.Key.Key_Escape)
    check(not w.slideshow and not w.is_full, "Esc ends the slide show")
    w.cfg["slideshow_speed"] = 4000
    close(w)


@test
def overlay_bar_light():
    """The full-screen overlay bar is dark in both modes: in light mode its glyphs stay light
    (they were drawn in the light mode's black on the #202020 bar, invisible)."""
    import ui
    explorer_cfg(sort=[0, 0], show_hidden=False)
    w = window(os.path.join(ROOT, "sort", "img1.jpg"))

    def glyph_light(mode):
        ui.apply_mode(mode)
        w.restyle()
        o = w.overlay
        o.place()
        o.show()
        o.raise_()
        pump(0.1)
        img = o.grab().toImage()
        out = {}
        for name in ("prev", "next", "exit"):
            r = getattr(o, name).geometry()
            d = img.devicePixelRatio()
            lum = [img.pixelColor(int(x * d), int(y * d)).lightness()
                   for y in range(r.top() + 2, r.bottom() - 1) for x in range(r.left() + 2, r.right() - 1)]
            out[name] = max(lum)
        o.hide()
        return out
    try:
        light = glyph_light("light")
        check(all(v >= 200 for v in light.values()), f"light mode: overlay glyphs stay light on the dark bar {light}")
        dark = glyph_light("dark")
        check(all(v >= 200 for v in dark.values()), f"dark mode: overlay glyphs light {dark}")
    finally:
        ui.apply_mode("dark")
        w.restyle()
    close(w)


@test
def names_with_ampersand():
    """A name put into a menu entry keeps its '&' (doubled), it never becomes an access key."""
    w = window(os.path.join(ROOT, "sort", "img1.jpg"))
    d = os.path.join(SANDBOX, "R&D pictures")
    os.makedirs(d, exist_ok=True)
    old = w.cfg.get("targets")
    w._set_cfg("targets", [d])
    m = V.QMenu(w)
    w._fill_transfer(m, False)
    texts = [a.text() for a in m.actions()]
    check(any("R&&D pictures" in t and t.startswith("&1") for t in texts), f"folder entry {texts}")
    real_apps = APP.apps_for
    APP.apps_for = lambda path: [("Draw & Paint", "/nonexistent/draw.desktop")]
    try:
        m2 = V.QMenu(w)
        w._fill_open_with(m2)
        t2 = [a.text() for a in m2.actions()]
        check("Draw && Paint" in t2, f"open with {t2}")
    finally:
        APP.apps_for = real_apps
    w.undo_stack.append({"kind": "delete", "path": os.path.join(SANDBOX, "a&b.jpg")})
    check(w._undo_text() == "Undo delete of a&&b.jpg", w._undo_text())
    w.undo_stack.pop()
    w._set_cfg("targets", old or [])
    close(w)


@test
def small_screen():
    """1366 x 768 at 100 % (tests/fit_small.py, its own process: the screen is fixed when Qt starts)."""
    import subprocess
    r = subprocess.run([sys.executable, os.path.join(HERE, "fit_small.py")], capture_output=True, text=True, timeout=120,
                       env={k: v for k, v in os.environ.items() if k not in ("QT_QPA_PLATFORM",)})
    bad = [l for l in r.stdout.splitlines() if l.startswith("FAIL")]
    good = [l for l in r.stdout.splitlines() if l.startswith("ok  ")]
    check(r.returncode == 0 and not bad and len(good) >= 5, f"fit_small: {bad or r.stdout[-400:] + r.stderr[-400:]}")


@test
def animation():
    for name, n in (("gif_anim.gif", 20), ("webp_anim.webp", 20), ("apng_anim.png", 12), ("avif_anim.avif", 20),
                    ("jxl_anim.jxl", 20)):
        w = window(os.path.join(CORPUS, name))
        c = w.canvas
        wait(lambda: c.anim is not None and c.anim.current is not None, what=f"{name} playing")
        wait(lambda: c.anim.complete, timeout=10, what=f"{name} one full loop")
        check(len(c.anim.frames) == n, f"{name}: {len(c.anim.frames)} frames kept, want {n}")
        a = c.anim.current
        pump(0.15)
        check(c.anim.current is not a, f"{name}: frames not advancing")
        QTest.keyClick(w, Qt.Key.Key_Space)
        a = c.anim.current
        pump(0.3)
        check(c.anim.current is a, f"{name}: Space did not pause")
        QTest.keyClick(w, Qt.Key.Key_Space)
        close(w)


@test
def huge_pictures():
    hp = os.path.join(ROOT, "huge", "huge_jpeg_12000x9000.jpg")
    t = time.perf_counter()
    w = window(hp)
    first = (time.perf_counter() - t) * 1000
    c = w.canvas
    check(c.pic.width == 12000 and c.pic.full is None, "huge JPEG preview without the full decode")
    RESULTS["huge jpeg 108 MP: window + first picture (ms)"] = round(first)
    t = time.perf_counter()
    c.actual_size()
    wait(lambda: c.pic.full is not None, timeout=20, what="full 108 MP decode")
    RESULTS["huge jpeg 108 MP: full decode on zoom (ms)"] = round((time.perf_counter() - t) * 1000)
    c.set_zoom(0.3)
    wait(lambda: c.pic.mips, what="reduced copies for zoomed-out views")
    img, s = c._source(c.eff_zoom())
    check(s >= c.eff_zoom() and s < c.eff_zoom() * 2.2, f"zoomed-out source scale {s}")
    # region mode: pretend the JPEG is above the full-decode limit
    old = D.REGION_JPEG
    D.REGION_JPEG = 100 * D.MB
    APP.store.forget(hp)
    w.open_path(os.path.join(CORPUS, "jpeg_basic.jpg"))
    wait(lambda: shown(w, "jpeg_basic.jpg"))
    w.open_path(hp)
    wait(lambda: shown(w, os.path.basename(hp)))
    check(c.pic.region_mode, "region mode for an over-limit JPEG")
    t = time.perf_counter()
    c.set_zoom(1.0)
    wait(lambda: c.region is not None and abs(c.region[1] - 1.0) < 1e-9, timeout=20, what="region at 100 %")
    RESULTS["huge jpeg: visible piece decoded at 100 % (ms)"] = round((time.perf_counter() - t) * 1000)
    reg = c.region[3]
    vw, vh = c.box()
    check(reg.width() >= vw and reg.height() >= vh, f"region covers the view {reg.width()}x{reg.height()}")
    # the piece must show the picture's pixels at that spot
    x0, y0, z = c.origin()
    full = QImageReader(hp)
    from PyQt6.QtCore import QRect
    rr = c.region[2]
    full.setClipRect(QRect(rr.x(), rr.y(), 64, 64))
    ref = full.read()
    got = reg.copy(0, 0, 64, 64)
    check(near(ref.pixelColor(10, 10).getRgb(), got.pixelColor(10, 10).getRgb(), 12), "region pixels match the file")
    D.REGION_JPEG = old
    APP.store.forget(hp)
    for name in ("huge_png_16000x10000.png", "huge_tiff_20000x14000.tif"):
        t = time.perf_counter()
        w.open_path(os.path.join(ROOT, "huge", name))
        wait(lambda: shown(w, name), timeout=30)
        RESULTS[f"{name}: first picture (ms)"] = round((time.perf_counter() - t) * 1000)
        check(c.pic.ok and c.pic.width >= 16000, f"{name} shown")
    close(w)
    APP.store.clear()


@test
def raw_files():
    w = window(os.path.join(CORPUS, "raw_small_preview.dng"))
    c = w.canvas
    wait(lambda: not c.pic.interim and c.pic.via == "libraw", timeout=20, what="RAW decoded after its small preview")
    check((c.pic.width, c.pic.height) == (1200, 800), "RAW size")
    w.open_path(os.path.join(CORPUS, "raw_orient_6.dng"))
    wait(lambda: shown(w, "raw_orient_6.dng"))
    check((c.pic.width, c.pic.height) == (1200, 800), "RAW turned by the camera orientation")
    close(w)


@test
def recent_history():
    """M-141: opening and saving pictures records into isolated XDG_DATA_HOME/recently-used.xbel."""
    from nfua_common import recent
    real_xbel = os.path.join(_isolate.REAL_HOME, ".local", "share", "recently-used.xbel")
    real_before = open(real_xbel, "rb").read() if os.path.exists(real_xbel) else None
    sb_xbel = recent.default_path()
    check(os.path.realpath(sb_xbel).startswith(os.path.realpath(os.environ["XDG_DATA_HOME"]) + os.sep),
          f"sandbox xbel path {sb_xbel}")
    if os.path.exists(sb_xbel):
        os.unlink(sb_xbel)
    d = os.path.join(SANDBOX, "recent_test")
    os.makedirs(d, exist_ok=True)
    src = os.path.join(d, "pic.jpg")
    dst = os.path.join(d, "pic_copy.jpg")
    shutil.copy2(os.path.join(CORPUS, "jpeg_basic.jpg"), src)
    w = window(src)
    items_open = recent.read(limit=10)
    check(any(it["path"] == os.path.realpath(src) and any(a["name"] == "nfua-photoviewer" for a in it["apps"])
              for it in items_open), f"open recorded: {items_open}")
    orig_save = V.filedialog.save
    V.filedialog.save = lambda *a, **k: dst
    try:
        w.make_copy()
    finally:
        V.filedialog.save = orig_save
    check(os.path.isfile(dst), "make_copy wrote destination")
    items_copy = recent.read(limit=10)
    check(any(it["path"] == os.path.realpath(dst) and any(a["name"] == "nfua-photoviewer" for a in it["apps"])
              for it in items_copy), f"make_copy recorded: {items_copy}")
    w.rotate(1)
    items_rot = recent.read(limit=10)
    src_entry = next((it for it in items_rot if it["path"] == os.path.realpath(src)), None)
    check(src_entry is not None and any(a["name"] == "nfua-photoviewer" and a["count"] >= 2 for a in src_entry["apps"]),
          f"rotate save bumped recent count: {src_entry}")
    real_after = open(real_xbel, "rb").read() if os.path.exists(real_xbel) else None
    check(real_before == real_after, "real home recently-used.xbel untouched")
    close(w)


@test
def rotation_safety():
    """P0-11 & P1-07: 32-bit RGBA BMP rotate, ICCP lossless WebP, symlinks, >4 GiB TIFF, static GIF, trash symlink undo."""
    import struct
    from PIL import Image
    from PyQt6.QtGui import QImage, QImageReader, QColor

    d = os.path.join(SANDBOX, "rot_safety")
    os.makedirs(d, exist_ok=True)

    # 1. 32-bit RGBA BMP rotate preserves alpha
    bmp_p = os.path.join(d, "alpha32.bmp")
    img32 = QImage(4, 2, QImage.Format.Format_ARGB32)
    img32.fill(QColor(10, 20, 30, 128))
    img32.setPixelColor(0, 0, QColor(255, 0, 0, 0))
    img32.setPixelColor(3, 1, QColor(0, 255, 0, 200))
    V._write_rgba_bmp(bmp_p, img32)
    w = window(bmp_p)
    w.rotate(1)
    wait(lambda: not w.rotating, what="bmp32 rotation")
    wait(lambda: shown(w))
    back = QImageReader(bmp_p).read()
    check(back.hasAlphaChannel() and (back.width(), back.height()) == (2, 4),
          f"32-bit RGBA BMP alpha lost: hasAlpha={back.hasAlphaChannel()} size={back.width()}x{back.height()}")
    # (0,0) rotated 90 CW moves to (1,0); (3,1) moves to (0,3)
    c_tl = back.pixelColor(1, 0).getRgb()
    c_br = back.pixelColor(0, 3).getRgb()
    check(c_tl == (255, 0, 0, 0), f"32-bit BMP alpha(0) mismatch: {c_tl}")
    check(c_br == (0, 255, 0, 200), f"32-bit BMP semi-alpha mismatch: {c_br}")

    # 2. Lossless WebP with large ICCP chunk is classified lossless (rotates without lossy prompt)
    lwp = os.path.join(d, "iccp_lossless.webp")
    im = Image.new("RGB", (24, 16), (20, 80, 160))
    im.putpixel((2, 3), (250, 10, 40))
    im.save(lwp, "WEBP", lossless=True, icc_profile=b"\x00" * 520)
    w.open_path(lwp)
    wait(lambda: shown(w, "iccp_lossless.webp"))
    check(V.rotation_kind(w.canvas.pic) == "lossless", f"ICCP lossless webp classified as {V.rotation_kind(w.canvas.pic)}")
    ANSWER["lossy"] = "Cancel"
    try:
        w.rotate(1)
        wait(lambda: not w.rotating, what="iccp webp rotation")
        wait(lambda: shown(w))
    finally:
        ANSWER["lossy"] = "Rotate and save"
    check(V._webp_lossless(lwp) and w.canvas.pic.width == 16, "ICCP lossless webp rotated losslessly")

    # 3. Symlink targets updated in place without replacing symlinks (JPEG, PNG, TIFF)
    base_rgb = Image.new("RGB", (300, 200), (40, 120, 200))
    for name, fmt_pil in (("jpeg_basic.jpg", "JPEG"), ("png_rgb.png", "PNG"), ("tiff_rgb.tif", "TIFF")):
        real_f = os.path.join(d, "real_" + name)
        link_f = os.path.join(d, "link_" + name)
        base_rgb.save(real_f, fmt_pil)
        os.symlink(real_f, link_f)
        w.open_path(link_f)
        wait(lambda: shown(w, "link_" + name))
        w.rotate(1)
        wait(lambda: not w.rotating, what=f"symlink rotation {name}")
        wait(lambda: shown(w))
        check(os.path.islink(link_f), f"{name}: symlink was replaced instead of written through")
        fresh = D.decode(real_f, (4000, 4000), full=True)
        check(fresh.ok and (fresh.width, fresh.height) == (200, 300), f"{name}: symlink target not rotated")

    # 4. >4 GiB TIFF (near 4 GiB without Orientation tag, and >= 4 GiB) refused before any write
    big_tif = os.path.join(d, "near4g.tif")
    # Header II*\0 + ifd0=8; IFD with 2 entries: ImageWidth(256)=10, ImageLength(257)=10
    ifd = (struct.pack("<H", 2)
           + struct.pack("<HHII", 256, 3, 1, 10)
           + struct.pack("<HHII", 257, 3, 1, 10)
           + struct.pack("<I", 0))
    hdr = b"II*\x00" + struct.pack("<I", 8) + ifd
    near_4g = 0x100000000 - 10
    with open(big_tif, "wb") as f:
        f.write(hdr)
        f.truncate(near_4g)
    try:
        raised = False
        try:
            meta.rotate_tiff(big_tif, 1)
        except meta.RotateError:
            raised = True
        check(raised and os.path.getsize(big_tif) == near_4g,
              f"near-4GiB TIFF should raise RotateError without modifying file (size={os.path.getsize(big_tif)})")
        over_4g = 0x100000008
        with open(big_tif, "r+b") as f:
            f.truncate(over_4g)
        raised2 = False
        try:
            meta.rotate_tiff(big_tif, 1)
        except meta.RotateError:
            raised2 = True
        check(raised2 and os.path.getsize(big_tif) == over_4g, "over-4GiB TIFF should raise RotateError")
    finally:
        if os.path.exists(big_tif):
            os.remove(big_tif)

    # 5. Static GIF rotate is view-only (never calls QImageWriter("gif")), animated GIF too
    sgif = os.path.join(d, "static.gif")
    Image.new("RGB", (30, 20), (10, 200, 30)).save(sgif, "GIF")
    w.open_path(sgif)
    wait(lambda: shown(w, "static.gif"))
    check(V.rotation_kind(w.canvas.pic) == "view", f"static gif rotation_kind={V.rotation_kind(w.canvas.pic)}")
    mt = os.stat(sgif).st_mtime_ns
    w.rotate(1)
    wait(lambda: not w.rotating)
    check(w.canvas.pic.width == 20 and os.stat(sgif).st_mtime_ns == mt, "static gif turned on screen only")
    gif_blocked = False
    try:
        V.rewrite_turned(sgif, "gif", 1, True)
    except OSError:
        gif_blocked = True
    check(gif_blocked, "rewrite_turned refuses gif")

    # 6. Symlinked-folder Undo Delete
    real_dir = os.path.join(d, "real_photos")
    link_dir = os.path.join(d, "link_photos")
    os.makedirs(real_dir, exist_ok=True)
    os.symlink(real_dir, link_dir)
    base_rgb.save(os.path.join(real_dir, "pic.png"), "PNG")
    sym_pic = os.path.join(link_dir, "pic.png")
    w.open_path(sym_pic)
    wait(lambda: shown(w, "pic.png"))
    w.delete_current()
    wait(lambda: not os.path.lexists(sym_pic), what="symlink-folder delete")
    w.undo_last()
    wait(lambda: os.path.lexists(sym_pic), what="symlink-folder undo delete")
    check(os.path.exists(os.path.join(real_dir, "pic.png")), "undo delete restored file into symlinked folder")
    close(w)


@test
def flip_thousands():
    if QUICK:
        return
    d = os.path.join(ROOT, "flip")
    explorer_cfg(sort=[0, 0], show_hidden=False)
    w = window(os.path.join(d, "base_00.jpg"))
    APP.store.decodes = 0
    n = len(w.items)
    rss = []
    times = []
    t_all = time.perf_counter()
    for i in range(n):
        t = time.perf_counter()
        w.navigate(1)
        wait(lambda: shown(w), timeout=15)
        times.append((time.perf_counter() - t) * 1000)
        if i % 250 == 0:
            rss.append(_rss_mb())
    total = time.perf_counter() - t_all
    rss.append(_rss_mb())
    times.sort()
    RESULTS["flip 2000 files: total (s)"] = round(total, 1)
    RESULTS["flip: median / 95th percentile (ms)"] = (round(times[len(times) // 2], 1), round(times[int(len(times) * .95)], 1))
    RESULTS["flip: RSS every 250 flips (MB)"] = rss
    RESULTS["flip: cache size (MB)"] = round(APP.store.total_bytes() / D.MB)
    pump(0.2)                               # the trim runs 50 ms after the last change
    check(APP.store.total_bytes() <= S.CACHE_BUDGET, f"cache over budget: {APP.store.total_bytes() / D.MB:.0f} MB")
    check(max(rss[2:]) - min(rss[2:]) < 200, f"memory keeps growing {rss}")
    close(w)
    APP.store.clear()


def _rss_mb():
    with open("/proc/self/statm") as f:
        return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") // (1 << 20)


# ---------------------------------------------------------------- run
if __name__ == "__main__":
    t0 = time.time()
    for fn in TESTS:
        if ONLY and ONLY not in fn.__name__:
            continue
        t = time.time()
        try:
            fn()
            print(f"ok    {fn.__name__:24s} {time.time() - t:6.1f} s", flush=True)
        except Exception as e:
            FAILS.append(fn.__name__)
            print(f"FAIL  {fn.__name__:24s} {e}", flush=True)
            traceback.print_exc()
            for w in list(APP.windows):
                w.close()
            pump(0.1)
    for k, v in RESULTS.items():
        print(f"  {k}: {v}")
    print(f"{len(TESTS) - len(FAILS) if not ONLY else '-'} passed, {len(FAILS)} failed, {time.time() - t0:.1f} s")
    APP.store.pool.stop()
    sys.stdout.flush()
    os._exit(1 if FAILS else 0)
