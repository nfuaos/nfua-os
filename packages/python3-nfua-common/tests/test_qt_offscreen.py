#!/usr/bin/python3
"""The PyQt6 modules on Qt's offscreen platform (no X server, no bus, throwaway HOME)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import json
import os
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DISPLAY"] = ":0"                      # what a Claude shell exports: setup() must undo it
os.environ["QT_QPA_PLATFORM"] = "xcb"
os.environ["QT_SCREEN_SCALE_FACTORS"] = "2"
os.environ["WINIT_X11_SCALE_FACTOR"] = "2"
from nfua_common.testing import offscreen
from nfua_common.testing.check import Checks

TMP = offscreen.setup(app="nfua-common")
t = Checks("qt offscreen")
t.ok(os.environ["QT_QPA_PLATFORM"] == "offscreen" and "DISPLAY" not in os.environ
     and "QT_SCREEN_SCALE_FACTORS" not in os.environ and "WINIT_X11_SCALE_FACTOR" not in os.environ
     and os.environ["QT_SCALE_FACTOR"] == "2"
     and not any(k.startswith("CLAUDE") for k in os.environ), "offscreen.setup() forces the platform and drops the session")
t.ok(os.environ["HOME"].startswith(TMP) and os.environ["XDG_RUNTIME_DIR"].startswith(TMP) and offscreen.is_offscreen(),
     "offscreen.setup() gives a throwaway HOME and runtime folder")

from PyQt6.QtCore import QEventLoop, QPoint, QRect, Qt, QTimer
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QPainter
from PyQt6.QtWidgets import QApplication, QMainWindow, QMenu, QPushButton, QWidget

from nfua_common import config, instance, theme
from nfua_common.qt import crisp, widgets
from nfua_common.qt import winstate as qws
from nfua_common.qt.config import ConfigWatcher
from nfua_common.qt.instance import QtLineServer

before = dict(os.environ)
with widgets.plain_platform_theme(drop_gl=True):
    inside = (os.environ.get("QT_QPA_PLATFORMTHEME"), os.environ.get("QT_XCB_GL_INTEGRATION"))
    app = QApplication(["test"])
t.eq(inside, ("generic", "none"), "plain_platform_theme sets the variables while the app is created")
t.eq(dict(os.environ), before, "and puts the environment back afterwards")
t.eq(QGuiApplication.platformName(), "offscreen", "Qt runs offscreen")


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_server():
    path = os.path.join(os.environ["XDG_RUNTIME_DIR"], "q.sock")
    seen = []

    def handler(line, pid):
        seen.append(line)
        if line == "QUIT":
            return "OK", lambda: seen.append("after")
        return "OK " + line

    srv = QtLineServer(path, handler, parent=app)
    t.ok(srv.listen(), "Qt server listens")
    got = []

    def client():
        for i in range(30):
            got.append(instance.ask(path, "N%d" % i))
        got.append(instance.ask(path, "QUIT"))

    th = threading.Thread(target=client)
    th.start()
    end = time.monotonic() + 10
    while th.is_alive() and time.monotonic() < end:
        spin(20)
    th.join(1)
    t.eq(got, ["OK N%d" % i for i in range(30)] + ["OK"], "31 requests answered on the Qt event loop")
    t.eq(seen[-1], "after", "after() ran")
    # a deferred reply on the Qt loop, without a nested event loop in the handler
    box = []
    laters = []
    srv.handler = lambda line, pid: (laters.append(instance.Later(limit=0.5 if line == "SLOW" else 3)) or laters[-1]) \
        if line in ("SNIP", "SLOW") else handler(line, pid)
    th = threading.Thread(target=lambda: box.append(instance.ask(path, "SNIP", timeout=5)))
    th.start()
    end = time.monotonic() + 3
    while not laters and time.monotonic() < end:
        spin(20)
    spin(150)
    t.ok(laters and not box, "QtLineServer: the client of a Later waits while the event loop runs on")
    QTimer.singleShot(100, lambda: laters[0].reply("ok painted"))
    end = time.monotonic() + 3
    while th.is_alive() and time.monotonic() < end:
        spin(20)
    th.join(1)
    t.eq(box, ["ok painted"], "...and gets the answer when the app calls reply()")
    box2 = []
    t0 = time.monotonic()
    th = threading.Thread(target=lambda: box2.append(instance.ask(path, "SLOW", timeout=5)))
    th.start()
    while th.is_alive() and time.monotonic() < t0 + 4:
        spin(20)
    th.join(1)
    t.ok(box2 == [""] and 0.4 < time.monotonic() - t0 < 1.0, "the time limit is exact on the Qt loop (timer, not the 1 s reaper)",
         (box2, time.monotonic() - t0))
    srv.handler = handler
    name = os.fsdecode(b"/tmp/pict\xe9 \xff.jpg")          # not valid UTF-8
    box = []
    th = threading.Thread(target=lambda: box.append(instance.ask(path, "OPEN\t" + name)))
    th.start()
    end = time.monotonic() + 5
    while th.is_alive() and time.monotonic() < end:
        spin(20)
    th.join(1)
    t.eq((seen[-1], box), ("OPEN\t" + name, ["OK OPEN\t" + name]),
         "QtLineServer: a file name that is not UTF-8 arrives and returns unchanged")
    t.eq(os.fsencode(seen[-1])[-11:], b"pict\xe9 \xff.jpg", "...the handler can open the very same file name")
    # 20 clients connecting at the same moment (the case QLocalServer lost)
    got2 = []
    ths = [threading.Thread(target=lambda i=i: got2.append(instance.ask(path, "P%d" % i))) for i in range(20)]
    [x.start() for x in ths]
    end = time.monotonic() + 10
    while any(x.is_alive() for x in ths) and time.monotonic() < end:
        spin(20)
    t.eq(sorted(got2), sorted("OK P%d" % i for i in range(20)), "20 clients at once all answered")
    srv.close()
    t.ok(not os.path.exists(path), "socket removed on close")


def test_crisp():
    f = crisp.ui_font(9)
    img = QImage(400, 80, QImage.Format.Format_RGB32)
    img.setDevicePixelRatio(2.0)
    img.fill(QColor("#202020"))
    p = QPainter(img)
    p.translate(5, 3)                               # the case the Notepad copy got wrong
    crisp.draw_text(p, QRect(4, 4, 180, 30), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    "Hard pixels AaBb 123", "#ffffff", f)
    p.end()
    t.eq(crisp.grey_levels(img), 2, "draw_text at ratio 2: exactly two grey levels (no smoothing)")
    cols = [x for x in range(img.width()) if any(img.pixelColor(x, y).red() > 200 for y in range(img.height()))]
    t.ok(cols and cols[0] >= 18 and cols[0] <= 24, "the painter's translation is honoured (text starts at 2*(5+4) px)", cols[:1])
    # plain Qt at ratio 2 for comparison: smoothed unless the font forbids it; ours must also be 2 levels at ratio 1
    img1 = QImage(300, 40, QImage.Format.Format_RGB32)
    img1.fill(QColor("#202020"))
    p = QPainter(img1)
    crisp.draw_text(p, QRect(2, 2, 290, 30), Qt.AlignmentFlag.AlignLeft, "Ratio one", "#ffffff", f)
    p.end()
    t.eq(crisp.grey_levels(img1), 2, "ratio 1 fallback is hard-pixel too")
    df = crisp.device_font(f, 2.0)
    t.eq(df.pixelSize(), 24, "9 pt at ratio 2 = 24 device px")
    t.ok(crisp.device_font(f, 2.0) is df, "device fonts are cached")
    w = crisp.text_width("Hello world", f, dpr=2.0)
    t.ok(20 < w < 120 and (w * 2) == int(w * 2), "text_width is in logical px on the device grid", w)
    t.ok(crisp.line_height(f, dpr=2.0) > 8, "line_height")
    e = crisp.elide("A rather long line of text that will not fit", f, 2.0, 80)
    t.ok(e.endswith("…") and crisp.text_width(e, f, dpr=2.0) <= 80, "elide fits the width", e)
    lines = crisp.wrap("one two three four five six seven eight nine ten eleven twelve", f, 2.0, 90, 3)
    t.ok(len(lines) == 3 and lines[-1].endswith("…") and all(crisp.text_width(l, f, dpr=2.0) <= 90 for l in lines),
         "wrap: at most max_lines, each fits, the cut one is elided", lines)
    t.eq(crisp.wrap("short", f, 2.0, 200, 3), ["short"], "wrap of a short text")
    t0 = time.perf_counter()
    crisp.wrap("x" * 4000, f, 2.0, 100, 4)
    t.ok(time.perf_counter() - t0 < 0.5, "wrap of one 4000-character word is bounded")
    pf = crisp.px_font(12, bold=True)
    t.ok(pf.pixelSize() == 12 and pf.bold(), "px_font")


def test_widgets():
    pal = widgets.dark_palette()
    from PyQt6.QtGui import QPalette
    t.eq(pal.color(QPalette.ColorRole.Window).name(), "#202020", "dark palette window")
    t.eq(pal.color(QPalette.ColorRole.Highlight).name(), "#0078d7", "dark palette accent")
    t.eq(pal.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text).name(), "#6d6d6d", "disabled text")
    app.setStyleSheet(theme.style_sheet())
    m = QMenu()
    m.addAction("One")
    m.addSeparator()
    m.addAction("Two")
    m.ensurePolished()
    b = QPushButton("OK")
    b.ensurePolished()
    t.ok(m.sizeHint().width() > 60 and b.sizeHint().width() >= 52, "the style sheet parses and applies",
         (m.sizeHint().width(), b.sizeHint().width()))
    app.setStyleSheet("")
    from PyQt6.QtGui import QIcon, QImage, QPixmap
    pm = QPixmap(40, 40)
    pm.fill(QColor("#0078d7"))
    data = widgets.png_bytes(QIcon(pm), 48)
    back = QImage.fromData(data)
    t.ok(data[:8] == b"\x89PNG\r\n\x1a\n" and (back.width(), back.height()) == (48, 48)
         and back.pixelColor(24, 24).name() == "#0078d7", "png_bytes(QIcon, 48) is a 48 px PNG of the icon")
    t.eq(QImage.fromData(widgets.png_bytes(pm)).width(), 40, "png_bytes(QPixmap) keeps its size")
    t.eq(QImage.fromData(widgets.png_bytes(pm.toImage(), 16)).width(), 16, "png_bytes(QImage, 16) scales")
    t.raises(ValueError, lambda: widgets.png_bytes(QIcon(pm)), "png_bytes of a QIcon without a size is refused")
    t.raises(ValueError, lambda: widgets.png_bytes(QPixmap()), "png_bytes of an empty pixmap is refused")
    t.ok(widgets.offscreen_gui_app() is app, "offscreen_gui_app() gives the running application")
    r = __import__("subprocess").run([sys.executable, "-c", "import os, sys; sys.path.insert(0, %r)\n"
        "os.environ['DISPLAY'] = ':0'; os.environ['QT_QPA_PLATFORM'] = 'xcb'\n"
        "from nfua_common.qt import widgets\na = widgets.offscreen_gui_app()\n"
        "print(a.platformName(), os.environ.get('DISPLAY'))" % ROOT], capture_output=True, text=True)
    t.eq(r.stdout.strip(), "offscreen None", "offscreen_gui_app() never opens the real screen", r.stderr[-200:])
    w = QMainWindow()
    w.showMinimized()
    spin(50)
    r = widgets.raise_window(w)
    spin(50)
    t.ok(w.isVisible() and not w.isMinimized() and r is False,
         "raise_window un-minimizes and shows; the X11 step is a quiet no-op offscreen", r)
    w.close()


def test_winstate():
    areas = qws.work_areas()
    t.ok(len(areas) >= 1 and areas[0][2] > 100, "work_areas()", areas)
    a = areas[0]
    w = QMainWindow()
    w.setMinimumSize(200, 150)
    t.ok(qws.restore(w, [a[0] + 50, a[1] + 40, 400, 300]), "restore applies a stored place")
    t.eq((w.x(), w.y(), w.width(), w.height()), (a[0] + 50, a[1] + 40, 400, 300), "place and size as stored")
    t.ok(qws.restore(w, [a[0] + 99000, a[1] - 5000, 400, 300]), "an off-screen place is taken")
    g = w.geometry()
    t.ok(a[0] <= g.x() and g.x() + g.width() <= a[0] + a[2] and a[1] <= g.y() and g.y() + g.height() <= a[1] + a[3],
         "but the window comes back fully inside the screen", (g.x(), g.y(), g.width(), g.height()), )
    qws.restore(w, [a[0], a[1], 20, 10])
    t.eq((w.width(), w.height()), (200, 150), "the window's minimum size is honoured")
    t.eq(qws.restore(w, "junk"), False, "junk is refused, the window is left alone")
    t.ok(qws.restore(w, None, default=(300, 200)), "default size when nothing is stored")
    qws.restore(w, {"x": a[0] + 10, "y": a[1] + 10, "w": 320, "h": 240, "max": True})
    t.ok(bool(w.windowState() & Qt.WindowState.WindowMaximized), "a stored maximized state is restored")
    w.setWindowState(Qt.WindowState.WindowNoState)
    w.resize(333, 222)
    w.move(a[0] + 30, a[1] + 30)
    s = qws.save(w)
    t.eq(s, {"x": a[0] + 30, "y": a[1] + 30, "w": 333, "h": 222, "max": False}, "save() gives the stored form")
    t.ok(json.dumps(s), "which is JSON")
    from nfua_common import winstate as ws
    t.eq(ws.to_list(s), [a[0] + 30, a[1] + 30, 333, 222], "to_list() gives the older list form")
    w2 = QMainWindow()
    qws.restore(w2, s)
    t.eq(qws.save(w2), s, "save -> restore -> save gives the same place (frame position both ways)")
    tr = qws.NormalTracker(w2, active=lambda: flag[0])
    flag = [True]
    w2.show(); spin(30)
    w2.move(a[0] + 60, a[1] + 50); w2.resize(350, 250); spin(30)
    t.eq(tr.rect, (a[0] + 60, a[1] + 50, 350, 250), "NormalTracker follows moves and resizes")
    flag[0] = False
    w2.resize(200, 150); spin(30)
    t.eq(tr.rect, (a[0] + 60, a[1] + 50, 350, 250), "but not while active() is False")
    t.eq(ws.to_list(qws.save(w2, tr)), [a[0] + 60, a[1] + 50, 350, 250], "save() then gives the tracked place")
    tr.set((1, 2, 300, 200))
    t.eq(tr.rect, (1, 2, 300, 200), "set() starts the tracker from a stored place")
    flag[0] = True
    tr.set((a[0] + 60, a[1] + 50, 350, 250))
    w2.showMinimized(); spin(50)
    t.eq(ws.to_list(qws.save(w2, tr)), [a[0] + 60, a[1] + 50, 350, 250],
         "save() of a minimized window gives the tracked normal place")
    w2.close()
    w.show()
    spin(30)
    w.move(a[0] + a[2] - 50, a[1] + a[3] - 50)
    spin(30)
    t.ok(qws.keep_on_screen(w), "keep_on_screen moves a window that hangs over the edge")
    f = w.frameGeometry()
    t.ok(f.x() + f.width() <= a[0] + a[2] and f.y() + f.height() <= a[1] + a[3], "back inside the work area")
    w.close()


def test_config_watcher():
    p = os.path.join(TMP, "cw", "config.json")
    cfg = config.Config(p, {"a": 1, "b": 2})
    calls = []
    watch = ConfigWatcher(cfg, on_change=lambda keys: calls.append(set(keys)), parent=app, delay_ms=60)
    cfg.set("a", 5)
    spin(300)
    t.eq(calls, [], "the app's own save does not count as an outside change")
    config.merge_write(p, {"b": 9})
    spin(400)
    t.eq(calls, [{"b"}], "an outside change is reported once, with the changed keys")
    t.eq(cfg.data, {"a": 5, "b": 9}, "and loaded")
    with open(p, "w") as f:
        f.write("{broken")
    spin(400)
    t.ok(len(calls) == 2 and cfg.error and cfg.data == {"a": 5, "b": 9}, "a broken file is reported, settings stay",
         (calls, cfg.error))
    os.unlink(p)
    spin(400)
    t.ok(cfg.data == {"a": 1, "b": 2} and calls[-1] == {"a", "b"}, "a deleted file = defaults", (cfg.data, calls))
    watch.deleteLater()
    # poll mode (for folders without change notification)
    cfg2 = config.Config(os.path.join(TMP, "cw2", "c.json"), {"a": 1})
    cfg2.set("a", 2)
    calls2 = []
    w2 = ConfigWatcher(cfg2, on_change=lambda k: calls2.append(set(k)), parent=app, delay_ms=30, poll_ms=50)
    time.sleep(0.02)
    with open(cfg2.path, "r+") as f:
        f.write('{"a": 33}')
        f.truncate()
    spin(400)
    t.eq((calls2, cfg2.data), ([{"a"}], {"a": 33}), "poll mode sees a rewrite too")
    w2.deleteLater()


def test_tray_without_tray():
    from nfua_common.qt.tray import TrayIcon
    from PyQt6.QtGui import QIcon, QPixmap
    pm = QPixmap(16, 16)
    pm.fill(QColor("#0078d7"))
    tr = TrayIcon(icon=lambda: QIcon(pm), tooltip="T", parent=app)
    t.ok(tr.tray is None and tr.builds == 0, "no tray host: no icon, no error")
    tr.set_visible(False)
    tr.refresh()
    tr.hide()
    t.ok(True, "tray calls are safe without an icon")


def test_us_numbers():
    from PyQt6.QtCore import QLocale
    from PyQt6.QtWidgets import QDoubleSpinBox
    old = QLocale()
    QLocale.setDefault(QLocale(QLocale.Language.Ukrainian, QLocale.Country.Ukraine))
    a, b = QDoubleSpinBox(), QDoubleSpinBox()
    for sb in (a, b):
        sb.setRange(0, 1e9)
        sb.setGroupSeparatorShown(True)
        sb.setDecimals(1)
    t.ok(widgets.us_numbers(b) is b, "us_numbers() returns the widget")
    a.setValue(1234.5); b.setValue(1234.5)
    t.ok("," in a.text() and "." not in a.text(), "(a spin box follows a Ukrainian locale: decimal comma)", a.text())
    t.eq(b.text(), "1,234.5", "us_numbers(): the spin box shows the US form")
    QLocale.setDefault(old)


def test_region():
    """fmt.on_change on the Qt loop and the spin-box helper, with a private region file."""
    from PyQt6.QtWidgets import QDoubleSpinBox
    from nfua_common import fmt
    t.eq(os.environ.get("NFUA_SHELL_REGION"), "en_US:en_US", "offscreen.setup() pins the region for tests")
    t.eq((fmt.num(1234.5), fmt.region()["pinned"]), ("1,234.5", True), "...so fmt gives en_US texts")
    os.environ["NFUA_SHELL_REGION"] = ""
    t.ok(fmt.region_file().startswith(TMP), "the region file is in the throwaway config folder", fmt.region_file())
    fmt.set_region(numbers="en_US", dates="en_US")
    sb = QDoubleSpinBox()
    sb.setRange(0, 1e9); sb.setGroupSeparatorShown(True); sb.setDecimals(1)
    widgets.region_numbers(sb)
    sb.setValue(1234.5)
    t.eq(sb.text(), "1,234.5", "region_numbers(): the spin box has the chosen format")
    calls = []

    def changed():
        calls.append(fmt.num(1234.5))
        widgets.region_numbers(sb)

    off = fmt.on_change(changed)
    fmt.on_change(changed)
    spin(150)
    t.eq(calls, [], "on_change() does not call back without a change")
    fmt.set_region(numbers="uk_UA")
    spin(500)
    t.eq(calls, ["1\u00a0234,5"], "on_change() calls back once after the file changed (Qt loop), registered twice or not")
    t.ok("," in sb.text() and "." not in sb.text(), "...and the spin box follows", sb.text())
    with open(fmt.region_file() + ".tmp", "w") as f:
        f.write('{"numbers": "en_GB"}')
    os.replace(fmt.region_file() + ".tmp", fmt.region_file())
    spin(500)
    t.eq(calls[1:], ["1,234.5"], "a file replaced by another program is noticed too")
    off()
    t.ok(fmt._watch["impl"] is None and fmt._watch["callbacks"] == [], "no callback left: no watcher left")
    fmt.set_region(numbers="uk_UA")
    spin(400)
    t.eq(len(calls), 2, "a removed callback is not called")
    os.environ["NFUA_SHELL_REGION"] = "en_US:en_US"


def test_accesskeys():
    """Synthetic keys, no screen: the state machine and what Qt's styles draw. Real keys under
    xfwm4 are in tests/hidden_accesskeys.py. Runs last: it replaces the application style."""
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QCheckBox, QProxyStyle, QTabBar
    from nfua_common.qt import accesskeys as ak
    t.eq((ak.plain("&File"), ak.plain("Fish && Chips"), ak.plain("E&xit")), ("File", "Fish & Chips", "Exit"), "plain()")
    show, hide = int(Qt.TextFlag.TextShowMnemonic), int(Qt.TextFlag.TextHideMnemonic)
    t.eq((ak.flags(show) & (show | hide), ak.flags(0x84) & ~(show | hide)), (hide, 0x84),
         "flags(): the mnemonic bit is 'hide' while not shown, other bits are kept")

    class Own(ak.Style):
        hints = 0

        def styleHint(self, hint, option=None, widget=None, returnData=None):
            Own.hints += 1
            return super().styleHint(hint, option, widget, returnData)

    w = ak.install(app, style=Own("Fusion"))
    app.setStyleSheet(theme.style_sheet(font="Arial"))
    win = QMainWindow()
    m = win.menuBar().addMenu("&File")
    m.addAction("&Open")
    win.menuBar().addMenu("&Edit")
    b = QPushButton("&Apply", win)
    b.setGeometry(10, 40, 120, 30)
    c = QCheckBox("&Check", win)
    c.setGeometry(10, 80, 120, 30)
    tb = QTabBar(win)
    tb.addTab("&General"); tb.addTab("&Driver")
    tb.setGeometry(10, 120, 200, 30)
    win.resize(300, 200)
    win.show(); spin(100)
    parts = (("menu bar", win.menuBar()), ("button", b), ("check box", c), ("tab bar", tb))
    plain = {n: x.grab().toImage() for n, x in parts}
    U = app.style().StyleHint.SH_UnderlineShortcut
    t.eq((app.style().styleHint(U, None, b), ak.shown()), (0, False), "not shown at start")
    t.ok(Own.hints > 0, "install(style=<own Style>) uses the app's own proxy style")
    QTest.keyPress(win, Qt.Key.Key_Alt); spin(50)
    t.eq((app.style().styleHint(U, None, b), ak.shown(), ak.flags(0) & (show | hide)), (1, True, show), "Alt down: shown")
    lined = {n: x.grab().toImage() for n, x in parts}
    t.eq([n for n, _x in parts if lined[n] == plain[n]], [], "every kind of widget draws its underline, with a style sheet set")
    QTest.keyRelease(win, Qt.Key.Key_Alt); spin(50)
    if win.menuBar().activeAction() is not None:
        t.ok(ak.shown(), "menu bar in keyboard mode: still shown")
        win.menuBar().setActiveAction(None)
        QTest.keyClick(win, Qt.Key.Key_Escape); spin(50)
    t.ok(not ak.shown() and b.grab().toImage() == plain["button"], "Alt up: hidden again, same pixels as before")
    QTest.keyPress(win, Qt.Key.Key_Alt)
    QTest.mouseClick(b, Qt.MouseButton.LeftButton); spin(50)
    t.ok(not ak.shown() and not w.alt_down, "a click hides them")
    QTest.keyRelease(win, Qt.Key.Key_Alt); spin(50)
    win.menuBar().setActiveAction(None); spin(50)
    ak.set_shown(True)
    m.popup(win.mapToGlobal(QPoint(0, 20))); spin(50)
    QTest.keyClick(m, Qt.Key.Key_Down); spin(50)
    t.ok(ak.shown(), "shown stays while a menu is open")
    m.close(); spin(80)
    t.ok(not ak.shown(), "the menu closes: hidden")
    mine = app._nfua_common_accesskey_style
    w2 = ak.install(app, style=False)
    t.ok(w2 is not w and app._nfua_common_accesskey_style is mine and isinstance(mine, QProxyStyle),
         "install(style=False) leaves the style alone")
    QTest.keyPress(win, Qt.Key.Key_Alt); spin(30)
    t.ok(ak.shown(), "a second install() replaces the watcher and still works")
    QTest.keyRelease(win, Qt.Key.Key_Alt); spin(50)
    win.menuBar().setActiveAction(None)
    ak.set_shown(False)
    win.close()


def test_embed_offscreen():
    """0.1.26: attach() refuses any platform but X11; the window is then not marked embedded."""
    from PyQt6.QtWidgets import QMainWindow
    from nfua_common import embed as cembed
    from nfua_common.qt import embed as qembed
    win = QMainWindow()
    try:
        qembed.attach(win, cembed.Spec(0x400010, 0x400007))
        t.ok(False, "attach on offscreen: RuntimeError")
    except RuntimeError as e:
        t.ok("X11 only" in str(e), "attach on offscreen: RuntimeError (the app shows its own window)", str(e))
    t.eq(qembed.is_embedded(win), False, "...and is_embedded() stays False (the app saves its place as usual)")
    t.eq(sys.stdout.fileno(), 1, "...and stdout was not taken over")
    win.close()


def test_assets_qt():
    """0.2.0: qt.assets draws a resolved slot: PNG (scaled, tinted), SVG, glyph, none."""
    from nfua_common import assets
    from nfua_common.qt import assets as qa
    folder = os.path.join(TMP, "slots")
    os.makedirs(os.path.join(folder, "icons"), exist_ok=True)
    img = QImage(48, 48, QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 0, 0, 255))
    img.save(os.path.join(folder, "icons", "red.png"))
    with open(os.path.join(folder, "icons", "dot.svg"), "w") as f:
        f.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><circle cx="8" cy="8" r="8" fill="currentColor"/></svg>')
    data = {"format": 1, "app": "qt", "slots": [
        {"id": "qt.red", "where": "test", "sizes": [16, 24], "current": "icons/red.png", "origin": "ours", "source": None, "fallback": None},
        {"id": "qt.tint", "where": "test", "sizes": [16], "current": "icons/red.png", "origin": "ours", "source": None, "fallback": None, "tint": True},
        {"id": "qt.svg", "where": "test", "sizes": [16], "current": "icons/dot.svg", "origin": "ours", "source": None, "fallback": None},
        {"id": "qt.none", "where": "test", "sizes": [16], "current": "icons/gone.png", "origin": "ours", "source": None, "fallback": None}]}
    m = assets.Manifest(data, os.path.join(folder, "slots.json"))
    pm = qa.pixmap(m.resolve("qt.red", 16), 16, ratio=2)
    t.eq((pm.width(), pm.height(), pm.devicePixelRatio(), pm.toImage().pixelColor(10, 10).name()), (32, 32, 2.0, "#ff0000"),
         "a PNG slot: scaled to size x ratio device pixels, ratio set")
    pm = qa.pixmap(m.resolve("qt.tint", 16), 16, colour="#00ff00")
    t.eq(pm.toImage().pixelColor(8, 8).name(), "#00ff00", "a tinted slot takes the colour")
    pm = qa.pixmap(m.resolve("qt.svg", 16), 16, ratio=2)
    t.ok(not pm.isNull() and (pm.width(), pm.devicePixelRatio()) == (32, 2.0), "an SVG slot is drawn at size x ratio",
         (pm.width(), pm.devicePixelRatio(), pm.isNull()))
    t.ok(qa.pixmap(m.resolve("qt.none", 16), 16).isNull(), "a slot that resolves to none: a null pixmap (the app keeps its drawing)")
    r = assets.Resolved("qt.g", "glyph", "current", family="DejaVu Sans", codepoint=0x41, size=24)
    pm = qa.pixmap(r, 24, colour="#ffffff")
    img = pm.toImage()
    lit = sum(1 for x in range(24) for y in range(24) if img.pixelColor(x, y).alpha() > 0)
    t.ok(lit > 10, "a glyph slot is drawn with its family in the colour (%d pixels)" % lit)
    tsvg = os.path.join(folder, "Set", "svg-tintable", "pin.svg")
    os.makedirs(os.path.dirname(tsvg), exist_ok=True)
    with open(tsvg, "w") as f:
        f.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><rect width="16" height="16" fill="currentColor"/></svg>')
    m3 = assets.Manifest({"format": 1, "app": "qt", "slots": [{"id": "qt.pin", "where": "test", "sizes": [16], "current": None,
                          "origin": "ours", "source": os.path.join(folder, "Set", "pin"), "fallback": None, "tint": True}]},
                         os.path.join(folder, "m3.json"))
    r = m3.resolve("qt.pin", 16)
    pm = qa.pixmap(r, 16, colour="#3366ff", ratio=2)
    t.eq((r.path, pm.width(), pm.devicePixelRatio(), pm.toImage().pixelColor(16, 16).name()), (tsvg, 32, 2.0, "#3366ff"),
         "a tinted currentColor SVG (svg-tintable/) is drawn in the look colour")
    pm = qa.pixmap(r, 16, colour="accent")
    t.eq(pm.toImage().pixelColor(8, 8).name(), theme.named()["accent"], "...a theme role name works as the colour")
    r = assets.resolve("symbol.back", 16)
    pm = qa.pixmap(r, 16, colour="#ffffff", ratio=2)
    img = pm.toImage()
    lit = sum(1 for x in range(32) for y in range(32) if img.pixelColor(x, y).alpha() > 0)
    t.ok(r.step == "fallback" and qa._loaded.get(r.font_file) and lit > 20,
         "symbol.back from the real Fluent font file (loaded for this process only): %d pixels drawn" % lit, qa._loaded)
    ic = qa.icon(m, "qt.red")
    t.eq(sorted(s.width() for s in ic.availableSizes()), [16, 24], "icon(): one pixmap per listed size")


def test_assets_user_qt():
    """0.2.4: assets.on_change on the Qt loop: once per write of the user's icon choices."""
    from nfua_common import assets
    uf = os.path.join(tempfile.mkdtemp(), "icons.json")
    os.environ[assets.USER_ENV] = uf
    try:
        calls = []
        off = assets.on_change(lambda: calls.append(dict(assets.user_choices())))
        assets.set_user_choice("x.one", "/nowhere/a")
        spin(600)
        t.eq([sorted(c) for c in calls], [["x.one"]], "on_change: called once after a write (Qt loop)")
        assets.write_user_choices({"x.one": None, "x.two": {"source": "/nowhere/b"}})
        spin(600)
        t.eq([sorted(c) for c in calls], [["x.one"], ["x.two"]], "...and once more after the next one")
        off()
        assets.set_user_choice("x.three", "/nowhere/c")
        spin(400)
        t.eq(len(calls), 2, "a removed callback is not called")
    finally:
        os.environ.pop(assets.USER_ENV, None)


def test_accent_follow():
    """0.2.5: qt.mode.follow restyles when only the accent changed."""
    from nfua_common import theme
    from nfua_common.qt import mode as qmode
    tf = os.path.join(tempfile.mkdtemp(), "theme.json")
    os.environ["NFUA_SHELL_THEME_FILE"] = tf
    pin = os.environ.pop("NFUA_SHELL_THEME", None)
    try:
        got = []
        f = qmode.follow(QApplication.instance(), lambda c, m: got.append(c["accent"]), set_palette=False)
        theme.set_accent("#c42b1c")
        spin(700)
        t.eq(got, [theme.DEFAULT_ACCENT, "#c42b1c"], "follow(): restyled with the new accent, same mode", got)
        t.eq(qmode.palette("apps", "dark").highlight().color().name(), "#c42b1c", "palette(): Highlight is the accent")
        f()
        theme.set_accent(None)
    finally:
        os.environ.pop("NFUA_SHELL_THEME_FILE", None)
        if pin is not None:
            os.environ["NFUA_SHELL_THEME"] = pin


def test_spinbox_css():
    """0.2.6: spin / time boxes get visible stacked arrows in the text colour, dark and light
    (testing.spin_check: colours, contrast, size, clicks, hover, disabled)."""
    from PyQt6.QtWidgets import QSpinBox, QTimeEdit, QVBoxLayout
    from nfua_common import qt as nq
    from nfua_common.testing import spin_check
    shots = tempfile.mkdtemp(prefix="spin-", dir=os.environ.get("XDG_CACHE_HOME"))
    for mode in ("dark", "light"):
        c = theme.table_for(mode)
        sb, te = QSpinBox(), QTimeEdit()
        sb.setRange(0, 10)
        sb.setValue(5)
        te.setTime(te.time().fromString("12:00", "HH:mm"))        # 00:00 is the minimum: its down arrow is off
        old = "QWidget { background:%s; color:%s; } QAbstractSpinBox { background:%s; border:1px solid %s; }" % (
            c["window"], c["text"], c["field"], c["field_border"])
        new = old + nq.spinbox_css(mode)
        pages = []
        for w, tag in ((sb, "spin"),):                 # QTimeEdit: hover does not arrive offscreen; tests/hidden_spin.py
            page = QWidget()
            QVBoxLayout(page).addWidget(w)
            page.resize(300, 60)
            page.show()
            spin(100)
            pages.append(page)
            spin_check.check(t, w, page, c, 1, page.setStyleSheet, old, new, shots, "%s-%s" % (mode, tag), spin, "%s %s" % (mode, tag))
        for bg in ("button", "button_hover", "pressed"):
            k = theme.contrast(c["text"], c[bg])
            t.ok(k >= 3.0, "%s: arrow on %s %.1f >= 3:1" % (mode, bg, k))
        sb.setValue(0)
        spin(80)
        up, down = spin_check.rects(sb)
        img = sb.grab().toImage()

        def has(r, col):
            r = spin_check.device(img, r)
            return any(img.pixelColor(x, y).name() == col for y in range(r.top(), r.bottom() + 1) for x in range(r.left(), r.right() + 1))
        t.ok(has(up, c["text"]) and not has(down, c["text"]) and has(down, c["text_disabled"]),
             "%s: at the minimum the down arrow turns grey, the up arrow stays" % mode,
             img.devicePixelRatio())
        for page in pages:
            page.hide()
            page.deleteLater()
    one, two = nq.spinbox_css("dark"), nq.spinbox_css("dark", scale=2)
    t.ok("width:18px" in one and "width:12px; height:6px" in one and "width:24px; height:12px" in two,
         "scale=2 (model B): arrows twice the size (12 x 6 -> 24 x 12)")
    t.ok("width:28px; height:14px" in nq.spinbox_css("dark", font_px=27), "font_px: the arrow is never under the x-height")
    t.ok("QSpinBox { background:" in nq.spinbox_css("light", box=True) and "QSpinBox { background:" not in one,
         "box=True also styles the box itself; off by default")
    t.ok(theme.spinbox_qss() in theme.style_sheet(spinboxes=True) and "QSpinBox" not in theme.style_sheet()
         and "image:url(" not in theme.spinbox_qss(), "style_sheet(spinboxes=True) carries the button rules; off by default")
    t.eq(nq.spinbox_css(theme.table_for("light")), nq.spinbox_css("light"), "spinbox_css(table) = spinbox_css(mode name)")


def test_i18n_qt():
    """0.2.9: qt.i18n.install puts the app's catalog behind tr() / QCoreApplication.translate."""
    from PyQt6.QtCore import QCoreApplication
    from nfua_common import i18n
    from nfua_common.qt import i18n as qi18n
    base = tempfile.mkdtemp(prefix="i18nqt-", dir=os.environ.get("XDG_CACHE_HOME"))
    i18n.write_mo({(None, ""): "Content-Type: text/plain; charset=UTF-8\nPlural-Forms: nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);\n",
                   (None, "Alarms"): "Будильники", ("menu", "Open"): "Відкрити",
                   (None, "%n alarm(s)"): ("%n alarm(s)", ["%n будильник", "%n будильники", "%n будильників"])},
                  os.path.join(base, "locale", "uk", "LC_MESSAGES", "nfua-demo.mo"))
    app = QApplication.instance()
    d = i18n.Domain("nfua-demo", base=base, languages_=["uk"])
    got = qi18n.install(app, d)
    try:
        t.ok(len(got) >= 1 and all(x.parent() is app for x in got), "install(): translators on the app (Qt's own qtbase_uk too when found)", len(got))
        tr = QCoreApplication.translate
        t.eq((tr("MainWindow", "Alarms"), tr("menu", "Open"), tr("MainWindow", "Unknown text")),
             ("Будильники", "Відкрити", "Unknown text"), "translate(): the catalog, by context, then plain; Qt's text when absent")
        t.eq(tr("MainWindow", "%n alarm(s)", None, 5), "5 будильників", "...plurals through %n")
        btn = QPushButton(tr("MainWindow", "Alarms"))
        t.eq(btn.text(), "Будильники", "a widget built with it shows Ukrainian")
    finally:
        for x in got:
            app.removeTranslator(x)
    t.eq(QCoreApplication.translate("MainWindow", "Alarms"), "Alarms", "removed: English again")
    en = i18n.Domain("nfua-demo", base=base, languages_=[])
    t.eq(len(qi18n.install(app, en, qt_own=True)), 1, "English: only the (empty) gettext translator, no qtbase file")
    for x in app._nfua_translators:
        app.removeTranslator(x)


def test_admin_shield_qt():
    """0.2.11: qt.assets.admin_shield_icon(): the exact hand-made PNG per device size, never rescaled."""
    from PyQt6.QtCore import QSize
    from PyQt6.QtGui import QIcon, QImage
    from nfua_common import assets
    from nfua_common.qt import assets as qa
    ic = qa.admin_shield_icon()
    t.ok(not ic.isNull() and {s.width() for s in ic.availableSizes()} >= {16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256},
         "the icon holds every listed size", sorted(s.width() for s in ic.availableSizes()))
    for z in (16, 24, 32, 48):
        got = ic.pixmap(QSize(z, z), 1.0).toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        want = QImage(assets.shared().resolve("symbol.admin-shield", z).path).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        t.ok(got.size() == want.size() and got == want, "%d px: pixel for pixel the shipped file" % z)
    got = ic.pixmap(QSize(16, 16), 2.0).toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    want = QImage(assets.shared().resolve("symbol.admin-shield", 32).path).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    t.ok(got == want, "16 logical px at 200 %: the 32 px file, not a scaled 16")
    t.ok(not ic.pixmap(QSize(512, 512)).isNull(), "512 px: still a picture (buttons never ask so much; resolve() gives the SVG there)")


def test_draw_slot_0213():
    """0.2.13: draw_slot / slot_icon, the drop-in for an app's own symbol-font glyph drawing."""
    from PyQt6.QtCore import QSize
    from PyQt6.QtGui import QIcon
    from nfua_common import assets
    from nfua_common.qt import assets as qa

    def paint(slot, size, ratio, colour="#ffffff", cx=16, cy=16):
        img = QImage(int(32 * ratio), int(32 * ratio), QImage.Format.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(ratio)
        img.fill(0)
        p = QPainter(img)
        ok = qa.draw_slot(p, slot, cx, cy, size, colour)
        p.end()
        return ok, img

    def alphas(img):
        return [img.pixelColor(x, y).alpha() for y in range(img.height()) for x in range(img.width())]

    for size, ratio in ((7.5, 2.0), (8, 2.0), (8, 1.25), (8, 1.0), (9, 1.5)):
        ok, img = paint("symbol.chevron-down", size, ratio)
        a = alphas(img)
        t.ok(ok and max(a) >= 230 and sum(v > 100 for v in a) >= 4,
             "a %s px chevron at %d %%: a visible line (strongest pixel %d)" % (size, ratio * 100, max(a)))
    ok, img = paint("symbol.refresh", 16, 2.0, "#3366ff")
    lit = [img.pixelColor(x, y) for y in range(64) for x in range(64) if img.pixelColor(x, y).alpha() == 255]
    t.ok(ok and lit and all(c.name() == "#3366ff" for c in lit), "drawn in the colour asked (%d full pixels)" % len(lit))
    ok, img = paint("symbol.refresh", 16, 1.0, QColor(255, 255, 255, 128))
    t.ok(ok and 100 <= max(alphas(img)) <= 140, "a QColor's alpha is kept (half: %d)" % max(alphas(img)))
    ok, img = paint("symbol.chevron-down", 16, 2.0, cx=16, cy=16)
    xs = [i % 64 for i, v in enumerate(alphas(img)) if v > 100]
    t.ok(ok and abs((min(xs) + max(xs)) / 2 - 32) <= 1.5, "centred on (cx, cy) like the font glyph")
    ok, img = paint("symbol.back", 16, 2.0)
    t.ok(ok and max(alphas(img)) > 200, "a slot without a picture yet draws its Fluent stand-in")
    mp = os.path.join(TMP, "m-0213.json")
    with open(mp, "w") as f:
        json.dump({"format": 1, "app": "z", "slots": [{"id": "z.none", "where": "x", "sizes": [16], "current": None,
                   "origin": "ours", "source": None, "fallback": None, "tint": True}]}, f)
    m = assets.load(mp)
    img = QImage(16, 16, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    t.eq(qa.draw_slot(p, "z.none", 8, 8, 16, "#ffffff", manifest=m), False, "nothing to draw: False (the caller keeps its own)")
    p.end()
    ic = qa.slot_icon("symbol.copy", 16, "#ffffff", "#808080")
    n = ic.pixmap(QSize(16, 16), QIcon.Mode.Normal).toImage()
    dis = ic.pixmap(QSize(16, 16), QIcon.Mode.Disabled).toImage()
    cn = {n.pixelColor(x, y).name() for y in range(16) for x in range(16) if n.pixelColor(x, y).alpha() == 255}
    cd = {dis.pixelColor(x, y).name() for y in range(16) for x in range(16) if dis.pixelColor(x, y).alpha() == 255}
    t.ok(cn == {"#ffffff"} and cd == {"#808080"}, "slot_icon: Normal in the colour, Disabled in the disabled colour", (cn, cd))
    t.ok(not ic.pixmap(QSize(16, 16), 2.0).isNull() and ic.pixmap(QSize(16, 16), 2.0).width() == 32, "...with a 200 % pixmap")
    svg = open(assets.shared().resolve("symbol.warning", 48).path, "rb").read()
    t.eq(qa.min_stroke(svg, 96), svg, "48 px at 200 %: the drawing exactly as the user made it")
    t.ok(qa.min_stroke(svg, 16) != svg, "16 device px: strokes widened to MIN_STROKE_PX")
    k1 = len(qa._slot_cache)
    qa.slot_pixmap("symbol.copy", 16, "#ffffff", 1.0)
    qa.slot_pixmap("symbol.copy", 16, "#ffffff", 1.0)
    t.eq(len(qa._slot_cache), k1, "cached per slot / device size / colour")


def test_snap_0214():
    """0.2.14 ("snap them crisp"): straight strokes on whole device pixels below 24 device px."""
    from nfua_common import assets
    from nfua_common.qt import assets as qa

    def alpha_grid(slot, dev):
        pm = qa.slot_pixmap(slot, dev, "#ffffff", 1.0)
        img = pm.toImage()
        return [[img.pixelColor(x, y).alpha() for x in range(img.width())] for y in range(img.height())]

    def partial(values):            # Qt's rasteriser gives 254 (not 255) on some exactly aligned edges:
        return [v for v in values if 8 < v < 247]       # within 3 % of on / off counts as whole

    for dev in range(15, 21):
        g = alpha_grid("symbol.grip", dev)
        col = [row[dev // 2] for row in g]
        t.ok(sum(v >= 247 for v in col) >= 3 and not partial(col), "grip at %d device px: the three lines cover whole pixels %s" % (dev, col))
        g = alpha_grid("symbol.forward", dev)
        col = [row[int(dev * 0.3)] for row in g]
        t.ok(sum(v >= 247 for v in col) >= 1 and not partial(col), "forward stem at %d device px: no grey across the line %s" % (dev, col))
        g = alpha_grid("symbol.up", dev)
        row = g[int(dev * 0.7)]
        t.ok(sum(v >= 247 for v in row) >= 1 and not partial(row), "up stem at %d device px: no grey across the line %s" % (dev, row))
    d = open(assets.shared().resolve("symbol.grip", 24).path, "rb").read()
    t.eq(assets.snap_svg(d, 24), d, "24 device px and up: the drawing exactly as the set is made")
    t.ok(assets.snap_svg(d, 16) != d, "below 24: snapped")
    fw = assets.snap_svg(open(assets.shared().resolve("symbol.forward", 16).path, "rb").read(), 18).decode()
    import re as _re
    ys = [float(v) for v in _re.findall(r'points="[^"]*"', fw)[0][8:-1].replace(",", " ").split()[1::2]]
    stem = float(_re.findall(r'y1="([0-9.]+)"', fw)[0])
    t.ok(abs((ys[0] + ys[2]) / 2 - stem) < 1e-3 and abs(ys[1] - stem) < 1e-3, "the arrow head moves with its stem (still symmetric)", fw)
    t.eq(assets.snap_svg(b"<svg><g/></svg>", 16), b"<svg><g/></svg>", "anything not understood: unchanged")
    cd = alpha_grid("symbol.chevron-down", 16)
    t.ok(max(max(r) for r in cd) >= 230, "diagonals keep the 0.2.13 widening (chevron solid)")


def test_svgpaint_0218():
    """0.2.18: slot SVGs are painted without Qt's image-plugin loader (Photo Viewer's freeze)."""
    import glob
    from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QSize
    from PyQt6.QtGui import QImageReader
    from nfua_common import assets
    from nfua_common.qt import assets as qa, svgpaint
    files = sorted(glob.glob(os.path.join(os.path.dirname(assets.__file__), "data", "ui-line", "*.svg")))
    worst = 0
    for f in files:
        data = open(f, "rb").read().replace(b"currentColor", b"#ffffff")
        for z in (16, 32):
            mine = svgpaint.render(data, z)
            buf = QBuffer()
            buf.setData(QByteArray(data))
            buf.open(QIODevice.OpenModeFlag.ReadOnly)
            r = QImageReader(buf, b"svg")
            r.setScaledSize(QSize(z, z))
            ref = r.read().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            if mine is None:
                worst = 999
                continue
            for y in range(z):
                for x in range(z):
                    a, b = mine.pixelColor(x, y), ref.pixelColor(x, y)
                    worst = max(worst, abs(a.alpha() - b.alpha()), abs(a.red() - b.red()))
    t.ok(len(files) == 57 and worst <= 8, "svgpaint draws all 57 set icons like Qt's svg reader (worst pixel %d / 255)" % worst)
    for f in sorted(glob.glob(os.path.join(os.path.dirname(assets.__file__), "data", "tray-net", "*.svg"))):
        t.ok(svgpaint.render(open(f, "rb").read().replace(b"currentColor", b"#ffffff"), 16) is not None,
             "0.2.19: svgpaint draws the Tray-Net %s too" % os.path.basename(f))
    t.eq(svgpaint.render(b'<svg viewBox="0 0 8 8"><linearGradient id="g"/></svg>', 8), None, "a gradient: None (the caller falls back)")
    t.eq(svgpaint.render(b"not svg", 8), None, "not an SVG: None")
    seen = []
    real = qa.QImageReader

    class Watch(real):
        def __init__(self, *a):
            seen.append(a)
            super().__init__(*a)

    qa.QImageReader = Watch
    try:
        qa._slot_cache.clear()
        qa._file_cache.clear()
        for s in assets.shared().order:
            if assets.shared().slots[s]["current"] and assets.shared().slots[s]["current"].startswith(("ui-line/", "tray-net/")):
                qa.slot_pixmap(s, 9, "#ffffff", 2.0)
                qa.pixmap(assets.resolve(s, 16), 16, colour="#ffffff", ratio=1.25)
    finally:
        qa.QImageReader = real
    t.eq(seen, [], "no QImageReader on the GUI thread for a set icon (draw_slot, slot_pixmap, pixmap)")
    r = assets.resolve("symbol.copy", 16)
    a1 = qa.pixmap(r, 16, colour="#ffffff", ratio=2.0)
    a2 = qa.pixmap(r, 16, colour="#ffffff", ratio=2.0)
    a2.setDevicePixelRatio(1.0)
    t.ok(qa.pixmap(r, 16, colour="#ffffff", ratio=2.0).devicePixelRatio() == 2.0 and a1.cacheKey() != 0,
         "pixmap() is cached and hands out copies (a caller's change does not reach the cache)")


def test_remember_0222():
    """0.2.22: qws.remember: open at the last place, save on close, keys apart, off-screen fixed,
    the first open centred on the screen under the pointer."""
    from nfua_common import config
    from nfua_common.qt import winstate as qws2
    app_id = "nfua-remember-test"
    p = config.path(app_id, "windows.json")
    if os.path.exists(p):
        os.remove(p)
    area = qws2.pointer_area()
    w1 = QWidget()
    w1.setMinimumSize(120, 90)
    qws2.remember(w1, app_id, "main", default=(400, 300))
    t.eq((w1.width(), w1.height()), (400, 300), "first open: the default size")
    t.ok(abs(w1.x() - (area[0] + (area[2] - 400) // 2)) <= 1 and abs(w1.y() - (area[1] + (area[3] - 300) // 2)) <= 1,
         "...centred on the screen under the pointer", (w1.x(), w1.y(), area))
    w1.show()
    QApplication.processEvents()
    w1.move(area[0] + 30, area[1] + 40)
    w1.resize(310, 220)
    QApplication.processEvents()
    w1.close()
    QApplication.processEvents()
    t.eq(config.read(p).get("main", {}).get("w") if isinstance(config.read(p).get("main"), dict) else None, 310,
         "closing saves the place under its key", config.read(p))
    w2 = QWidget()
    qws2.remember(w2, app_id, "main", default=(400, 300))
    t.eq((w2.x(), w2.y(), w2.width(), w2.height()), (area[0] + 30, area[1] + 40, 310, 220), "re-created: the same place and size")
    d = QWidget()
    saver = qws2.remember(d, app_id, "find-dialog", default=(200, 150))
    d.show()
    QApplication.processEvents()
    d.move(area[0] + 5, area[1] + 6)
    QApplication.processEvents()
    saver()
    data = config.read(p)
    t.ok(data.get("main", {}).get("w") == 310 and data.get("find-dialog", {}).get("x") == area[0] + 5,
         "two windows, two keys: each keeps its own (saver() saves on demand)", data)
    d.close()
    config.merge_write(p, {"main": {"x": 50000, "y": 50000, "w": 300, "h": 200, "max": False}})
    w3 = QWidget()
    qws2.remember(w3, app_id, "main", default=(400, 300))
    t.ok(area[0] <= w3.x() and w3.x() + w3.width() <= area[0] + area[2] and area[1] <= w3.y()
         and w3.y() + w3.height() <= area[1] + area[3], "a stored place off every screen comes back inside the work area",
         (w3.x(), w3.y(), w3.width(), w3.height(), area))
    for w in (w1, w2, w3, d):
        w.deleteLater()


def test_remember_exit_0229():
    """0.2.29: at interpreter exit (before PyQt's clean-up) the module's filters come off and the
    remembered windows are deleted while Python is whole (Phone Link's place test segfaulted at exit)."""
    from PyQt6 import sip
    from nfua_common.qt import winstate as qws3
    import atexit as _atexit
    w = QWidget()
    saver = qws3.remember(w, "nfua-exit-0229", "main", default=(200, 150))
    other = QWidget()
    tracker = qws3.NormalTracker(other)
    t.ok(saver in qws3._filters and tracker in qws3._filters, "remember() and NormalTracker register their filters")
    t.ok(_atexit.unregister is not None, "the exit hook is an atexit function")
    qws3._uninstall_all()
    t.ok(sip.isdeleted(w), "a remembered window is deleted by the exit hook")
    t.ok(not sip.isdeleted(other), "other windows are left to their owner (only the filter comes off)")
    t.eq(len(qws3._filters), 0, "no filter left registered")
    other.deleteLater()
    QApplication.processEvents()


CRISP_DPR = r"""
import json, os, sys
sys.path.insert(0, %r)
from nfua_common.qt import crisp
out = {"no_app": crisp._ratio(None, None)}
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv[:1])
f = crisp.ui_font(9)
out["screen"] = app.primaryScreen().devicePixelRatio()
out["ratio"] = crisp._ratio(None, None)
out["width"] = crisp.text_width("Hello world 26.11.2026", f)
out["width_screen"] = crisp.text_width("Hello world 26.11.2026", f, dpr=out["screen"])
out["width_2"] = crisp.text_width("Hello world 26.11.2026", f, dpr=2.0)
print(json.dumps(out), flush=True)
"""


def test_crisp_0241():
    """0.2.41: no fixed family and no fixed ratio 2 in the library's text helpers."""
    import subprocess
    from nfua_common import fonts
    from nfua_common import theme as th
    xs = os.path.join(os.environ["XDG_CONFIG_HOME"], "xfce4", "xfconf", "xfce-perchannel-xml", "xsettings.xml")
    os.makedirs(os.path.dirname(xs), exist_ok=True)
    os.environ.pop(fonts.ENV_ROLES_FILE, None)
    with open(xs, "w") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<channel name="xsettings" version="1.0">\n'
                ' <property name="Gtk" type="empty">\n  <property name="FontName" type="string" value="Liberation Serif 10"/>\n'
                ' </property>\n</channel>\n')
    try:
        t.eq((th.FONT, crisp.FAMILY, crisp.ui_font(9).family(), crisp.px_font(12).family()), ("Liberation Serif",) * 4,
             "theme.FONT, crisp.FAMILY, ui_font(), px_font(): the ui role's family (the desktop's font here; until 0.2.40 one fixed name)")
        from nfua_common.theme import FONT
        t.eq(FONT, "Liberation Serif", "from nfua_common.theme import FONT works too")
        crisp.FAMILY = "Liberation Mono"
        t.eq((crisp.ui_font(9).family(), crisp.ui_font(9, family="Liberation Sans").family()), ("Liberation Mono", "Liberation Sans"),
             "an app may still pin crisp.FAMILY; family= still wins")
        del crisp.FAMILY
    finally:
        os.remove(xs)
    t.eq(th.FONT, fonts.family("ui"), "the desktop's font gone: the role's next answer (seen at once, the cache follows the file)")
    t.eq(crisp.default_family(), fonts.family("ui"), "crisp.default_family() = fonts.family('ui')")
    script = os.path.join(TMP, "crisp_dpr.py")
    with open(script, "w") as f:
        f.write(CRISP_DPR % ROOT)
    for factor in ("1", "1.5"):
        env = dict(os.environ, QT_SCALE_FACTOR=factor)
        r = subprocess.run([sys.executable, script], env=env, capture_output=True, text=True, timeout=60)
        try:
            got = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            got = {"err": r.stderr[-300:]}
        t.eq((got.get("no_app"), got.get("ratio")), (1.0, float(factor)),
             "screen at %s: _ratio() without widget or dpr = the screen's ratio, 1.0 without an application (until 0.2.40: 2.0)" % factor, got)
        t.ok(got.get("width") == got.get("width_screen") and (factor == "2" or got.get("width") != got.get("width_2")),
             "...so text_width() without a widget measures for that screen, not for 200 %", got)


def test_remember_settings_file_0241():
    """0.2.41: with $<APP>_CONFIG set, remember() keeps its places beside that file, never in it,
    and never replaces a broken settings file."""
    from nfua_common import config as cfgmod
    from nfua_common.qt import winstate as qws4
    sf = os.path.join(TMP, "set41", "app.json")
    os.makedirs(os.path.dirname(sf))
    with open(sf, "w") as f:
        f.write("{broken settings")
    os.environ["NFUA_REMEMBER_SET_CONFIG"] = sf
    try:
        w = QWidget()
        saver = qws4.remember(w, "nfua-remember-set", "main", default=(240, 160))
        w.show()
        QApplication.processEvents()
        saver()
        t.eq(open(sf).read(), "{broken settings", "the settings file the variable names is left as it was (until 0.2.40: replaced by the places)")
        side = os.path.join(TMP, "set41", "app.windows.json")
        t.ok(os.path.isfile(side) and "main" in cfgmod.read(side), "the places live in app.windows.json beside it", side)
        w.close()
        w.deleteLater()
        QApplication.processEvents()
    finally:
        os.environ.pop("NFUA_REMEMBER_SET_CONFIG", None)


def test_clipcheck_and_budget_0244():
    """0.2.44 (M-68): clipcheck catches clipped buttons/inputs under Liberation Sans and passes fixed ones; budget helpers."""
    from PyQt6.QtWidgets import QHBoxLayout
    from nfua_common.testing import budget, clipcheck

    def make_clipped(_scale):
        d = QWidget()
        lay = QHBoxLayout(d)
        b = QPushButton("Get more pointers...", d)
        b.setFixedWidth(40)
        lay.addWidget(b)
        d.resize(200, 60)
        return d

    def make_clean(_scale):
        d = QWidget()
        lay = QHBoxLayout(d)
        b = QPushButton("Get more pointers...", d)
        lay.addWidget(b)
        d.adjustSize()
        return d

    clipped_w = make_clipped(1.0)
    clipped_w.show()
    QApplication.processEvents()
    bad = clipcheck.find_clipped(clipped_w)
    t.ok(len(bad) == 1 and "Get more pointers" in bad[0], "find_clipped catches a clipped QPushButton", bad)
    clipped_w.close()
    clipped_w.deleteLater()
    QApplication.processEvents()

    clipcheck.check_no_clipping(t, make_clean, scales=(1.0, 1.5), label="clean-dialog")

    # budget helper reads current process threads & enforces display safety
    sw = budget.thread_switches(os.getpid())
    t.ok(len(sw) >= 1, "thread_switches reads /proc/self/task/*/status", len(sw))
    res = budget.measure_idle_wakeups(os.getpid(), duration=0.05, max_delta=100000)
    t.ok("total" in res and "ok" in res, "measure_idle_wakeups returns delta summary", res)
    for disp in ("", ":0", ":0.0", ":0.1", "unix:0", "localhost:0", ":1", ":99"):
        t.raises(ValueError, lambda d=disp: budget.x11_window_tree(d),
                 "x11_window_tree refuses non-hidden display %r" % disp)
    d = budget.switch_deltas({("10", "old"): (2, 1)}, {("10", "renamed"): (5, 2)})
    t.eq(d["total"], 4, "switch_deltas tracks threads by tid across comm renames", d)


def test_qt_crash_0245():
    """0.2.45 (AUD-04): qt.crash.install logs unhandled exceptions without qFatal() abort and handles worker threads."""
    import io
    import tempfile
    import threading
    from PyQt6.QtCore import QTimer
    from nfua_common import qt as qtmod
    from nfua_common.qt import crash

    d = tempfile.mkdtemp(prefix="crash0245-")
    cap_err = io.StringIO()
    saved_err = sys.stderr
    try:
        sys.stderr = cap_err
        logp = qtmod.install_crash_hook(QApplication.instance(), name="nfua-crtest", log_dir=d)
        qtmod.install_crash_hook(QApplication.instance(), name="nfua-crtest", log_dir=d)  # idempotent
        t.ok(logp.endswith("crash.log"), "install_crash_hook returns crash.log path", logp)

        def boom_slot():
            raise RuntimeError("simulated slot boom")

        QTimer.singleShot(0, boom_slot)
        spin(60)
        text = open(logp, encoding="utf-8").read() if os.path.isfile(logp) else ""
        t.ok("RuntimeError: simulated slot boom" in text and "simulated slot boom" in cap_err.getvalue(),
             "slot exception logged instead of SIGABRT", text[-300:])

        def boom_thread():
            raise ValueError("simulated worker boom")

        th = threading.Thread(target=boom_thread, name="worker-0245")
        th.start()
        th.join(5)
        text2 = open(logp, encoding="utf-8").read() if os.path.isfile(logp) else ""
        t.ok("ValueError: simulated worker boom" in text2 and "thread=worker-0245" in text2,
             "worker thread exception logged cleanly", text2[-300:])

        # KeyboardInterrupt passes through to previous hook instead of being swallowed
        passed = []
        crash._state["prev_sys"] = lambda et, v, tb: passed.append(et)
        sys.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)
        t.eq(passed, [KeyboardInterrupt], "KeyboardInterrupt passes through excepthook")

        # Detached resident (sys.stderr is None) still logs to crash.log cleanly
        sys.stderr = None
        QTimer.singleShot(0, lambda: (_ for _ in ()).throw(KeyError("stderr_none_ok")))
        spin(60)
        text3 = open(logp, encoding="utf-8").read() if os.path.isfile(logp) else ""
        t.ok("stderr_none_ok" in text3, "crash hook writes crash.log even when sys.stderr is None", text3[-200:])
    finally:
        sys.stderr = saved_err
        import shutil
        shutil.rmtree(d, ignore_errors=True)


def test_dialog_polish_0246():
    """0.2.46 (M-111): NfuaDialogStyle, dialog_qss, and apply_dialog_polish across mode/crash hooks."""
    from PyQt6 import sip
    from PyQt6.QtCore import QSize
    from PyQt6.QtWidgets import QMessageBox, QProxyStyle, QStyle
    from nfua_common import scale as _scale
    from nfua_common.qt import accesskeys as ak, crash, dialogs, mode as qmode

    # Custom app style + custom QSS must survive apply_dialog_polish AND accesskeys.install(app) without C++ deletion
    class AppStyle(QProxyStyle):
        def styleHint(self, hint, option=None, widget=None, returnData=None):
            if hint == QStyle.StyleHint.SH_DrawMenuBarSeparator:
                return 88
            return super().styleHint(hint, option, widget, returnData)

    custom = AppStyle("Fusion")
    app.setStyle(custom)
    custom_qss = "\nQToolBar { border: 0px; }\nQMessageBox QPushButton { min-width: 99px; }\n/* slash \\1 */\n"
    app.setStyleSheet(custom_qss)
    ds1 = dialogs.apply_dialog_polish(app, dark=True)
    ds2 = dialogs.apply_dialog_polish(app, dark=False)
    t.ok(isinstance(ds1, dialogs.NfuaDialogStyle) and ds1 is ds2 and ds2.dark is False,
         "apply_dialog_polish is idempotent and updates mode without double-wrapping")
    t.eq(app.style().styleHint(QStyle.StyleHint.SH_DrawMenuBarSeparator), 88,
         "custom app QProxyStyle hint is preserved underneath NfuaDialogStyle")
    t.eq(app.style().styleHint(QStyle.StyleHint.SH_DialogButtonBox_ButtonsHaveIcons), 0,
         "SH_DialogButtonBox_ButtonsHaveIcons is 0")
    t.eq(app.style().styleHint(QStyle.StyleHint.SH_UnderlineShortcut), 0,
         "SH_UnderlineShortcut is 0 when Alt is not held")

    # dialog_qss must be PREPENDED before app QSS so app-specific QMessageBox rules override dialog_qss
    qss = app.styleSheet()
    t.ok(custom_qss in qss and qss.count(dialogs._QSS_START) == 1 and "#f0f0f0" in qss
         and qss.index(dialogs._QSS_END) < qss.index("QMessageBox QPushButton { min-width: 99px; }")
         and "/* slash \\1 */" in qss,
         "dialog_qss prepended before app QSS, backslashes & surrounding newlines preserved")

    # Marker sanitization: broken unclosed _QSS_START and duplicate blocks are cleaned up
    broken = (dialogs._QSS_START + "\n" + dialogs._QSS_START + "\nQBad { color: red; }\n"
              + dialogs._QSS_END + "\nQToolBar { border: 0px; }\n")
    app.setStyleSheet(broken)
    dialogs.apply_dialog_polish(app, dark=True)
    qss2 = app.styleSheet()
    t.ok(qss2.count(dialogs._QSS_START) == 1 and qss2.count(dialogs._QSS_END) == 1
         and "#202020" in qss2 and qss2.endswith("QToolBar { border: 0px; }\n"),
         "broken/duplicate markers cleaned and dark QSS prepended cleanly")

    # Vector icons scale crisply across 1x / 1.5x / 2x DPR
    for sp in (QStyle.StandardPixmap.SP_MessageBoxQuestion, QStyle.StandardPixmap.SP_MessageBoxInformation,
               QStyle.StandardPixmap.SP_MessageBoxWarning, QStyle.StandardPixmap.SP_MessageBoxCritical):
        ic = app.style().standardIcon(sp)
        pm1 = ic.pixmap(QSize(36, 36), 1.0)
        pm15 = ic.pixmap(QSize(36, 36), 1.5)
        pm2 = ic.pixmap(QSize(36, 36), 2.0)
        t.ok(not ic.isNull() and pm1.width() == 36 and pm15.width() == 54 and pm2.width() == 72,
             "vector %s scales crisply across 1x/1.5x/2x" % sp.name, (pm1.width(), pm15.width(), pm2.width()))

    # QMessageBox has no button icons and generous margins
    mb = QMessageBox(QMessageBox.Icon.Question, "Confirm", "Proceed?",
                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    mb.ensurePolished()
    t.ok(mb.button(QMessageBox.StandardButton.Yes).icon().isNull()
         and mb.button(QMessageBox.StandardButton.No).icon().isNull(),
         "QMessageBox Yes/No buttons have no stock icons")
    t.ok(mb.layout().getContentsMargins()[0] >= 20,
         "QMessageBox layout has generous padding", mb.layout().getContentsMargins())

    # accesskeys.install AFTER apply_dialog_polish preserves BOTH NfuaDialogStyle AND custom AppStyle without C++ deletion!
    ak.install(app)
    t.ok(not sip.isdeleted(custom) and not sip.isdeleted(ds1),
         "accesskeys.install preserves custom AppStyle and NfuaDialogStyle without C++ deletion")
    t.eq(app.style().styleHint(QStyle.StyleHint.SH_DrawMenuBarSeparator), 88,
         "custom AppStyle SH_DrawMenuBarSeparator hint survives accesskeys.install(app)")
    t.eq(app.style().styleHint(QStyle.StyleHint.SH_DialogButtonBox_ButtonsHaveIcons), 0,
         "SH_DialogButtonBox_ButtonsHaveIcons remains 0 after accesskeys.install(app)")
    ak.set_shown(True)
    t.eq(app.style().styleHint(QStyle.StyleHint.SH_UnderlineShortcut), 1,
         "accesskeys.shown()=True still shows underlines through NfuaDialogStyle")
    ak.set_shown(False)

    # Model B _detect_scale reads scale.original_env()
    saved_env = dict(os.environ)
    try:
        os.environ["QT_SCREEN_SCALE_FACTORS"] = "1.5;1.5"
        _scale.qt_scaling_off(app="nfua-dlgtest")
        t.eq(dialogs._detect_scale(), 1.5, "Model B _detect_scale inspects scale.original_env()")
    finally:
        os.environ.clear()
        os.environ.update(saved_env)

    # crash.install and qt.mode.follow auto-hook apply_dialog_polish
    d = tempfile.mkdtemp(prefix="dlg0246-")
    tf = os.path.join(d, "theme.json")
    os.environ["NFUA_SHELL_THEME_FILE"] = tf
    pin = os.environ.pop("NFUA_SHELL_THEME", None)
    try:
        app.setStyleSheet("")
        app.setStyle("Fusion")
        app._nfua_dialog_polish_applied = False
        crash.install(app, name="nfua-dlgtest", log_dir=d)
        t.ok(dialogs._QSS_START in app.styleSheet(), "crash.install auto-hooks apply_dialog_polish")
        # Widget fallback when app replaces styleSheet after crash.install, then mode switch clears it
        app.setStyleSheet("QWidget { color: #eee; }")
        mb2 = QMessageBox(QMessageBox.Icon.Information, "Info", "Body", QMessageBox.StandardButton.Ok)
        mb2.ensurePolished()
        t.ok(dialogs._QSS_START in mb2.styleSheet() and mb2.styleSheet().index(dialogs._QSS_END) >= 0,
             "widget fallback polishes QMessageBox when app replaced styleSheet")
        f = qmode.follow(app, lambda c, m: app.setStyleSheet(theme.style_sheet(light=(m == "light"))), set_palette=False)
        t.ok(dialogs._QSS_START in app.styleSheet() and "#202020" in app.styleSheet()
             and dialogs._QSS_START not in mb2.styleSheet(),
             "qt.mode.follow auto-hooks dark dialog_qss and clears stale widget-level QSS")
        theme.set_mode(apps="light")
        spin(700)
        t.ok("#f0f0f0" in app.styleSheet(), "qt.mode.follow updates dialog_qss when switching to light")
        f()
    finally:
        os.environ.pop("NFUA_SHELL_THEME_FILE", None)
        if pin is not None:
            os.environ["NFUA_SHELL_THEME"] = pin
        import shutil
        shutil.rmtree(d, ignore_errors=True)


def test_lockwatch_qt_bridge_0251():
    """0.2.51: LockWatch delivers signals into a running QEventLoop via pyqtSignal without a GLib mainloop."""
    import subprocess
    import tempfile
    from PyQt6.QtCore import QEventLoop, QObject, QTimer, pyqtSignal
    from nfua_common import lockwatch

    class Bridge(QObject):
        locked = pyqtSignal(str)

    d = tempfile.mkdtemp(prefix="nfua-qt-lw-")
    sock_dir = os.path.join(d, "dbus")
    os.makedirs(sock_dir, mode=0o700)
    bus = subprocess.Popen(
        ["dbus-daemon", "--session", "--nofork", "--nopidfile", "--print-address=1", "--address=unix:tmpdir=" + sock_dir],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
    )
    watch = None
    try:
        sess_addr = bus.stdout.readline().strip()
        t.ok(bool(sess_addr), "private dbus-daemon started for Qt bridge test")
        app = QApplication.instance() or QApplication(sys.argv)
        loop = QEventLoop()
        bridge = Bridge()
        got = []
        bridge.locked.connect(lambda why: (got.append(why), loop.quit()))

        watch = lockwatch.LockWatch(
            on_lock=bridge.locked.emit,
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "DBUS_SESSION_BUS_ADDRESS": sess_addr, "NFUA_HARNESS": "offscreen"},
        )
        t.ok(watch.wait_ready(timeout=3.0), "LockWatch ready inside Qt offscreen app")
        QTimer.singleShot(2500, loop.quit)
        subprocess.run(
            ["gdbus", "emit", "--session", "--object-path", "/io/github/nfuaos/LockScreen",
             "--signal", "io.github.nfuaos.LockScreen.Locking"],
            env=dict(os.environ, DBUS_SESSION_BUS_ADDRESS=sess_addr),
            check=True, capture_output=True, timeout=3,
        )
        loop.exec()
        t.eq(got, ["lock screen"], "Qt QEventLoop received LockWatch callback via pyqtSignal")
    finally:
        if watch is not None:
            watch.close()
        bus.terminate()
        try:
            bus.wait(timeout=2)
        except Exception:
            bus.kill()
        import shutil
        shutil.rmtree(d, ignore_errors=True)


def test_about_dialog_0252():
    """0.2.52: nfua_common.qt.about (build_about_html, AboutDialog, show_about) & import safety."""
    import subprocess
    from PyQt6.QtGui import QIcon, QPixmap
    from PyQt6.QtWidgets import QDialog, QFrame, QGridLayout, QScrollArea
    from nfua_common import qt as nqt
    from nfua_common.qt import about

    # 1. Module import safety before QApplication exists + lazy qt.__init__ wrapper
    r1 = subprocess.run(
        [sys.executable, "-c", "import sys; sys.path.insert(0, %r); from nfua_common import qt; print('PyQt6' in sys.modules)" % ROOT],
        capture_output=True, text=True, timeout=30,
        env={k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")},
    )
    t.eq(r1.returncode, 0, "importing nfua_common.qt succeeds without display", r1.stderr[-200:])
    t.eq(r1.stdout.strip(), "False", "importing nfua_common.qt does not eagerly import PyQt6")

    r2 = subprocess.run(
        [sys.executable, "-c",
         "import sys; sys.path.insert(0, %r); from nfua_common.qt import about; "
         "html = about.build_about_html('App <One>', 'Line & Two', shortcuts=[('Ctrl+<', 'Zoom')], dark=True); "
         "print('App &lt;One&gt;' in html and 'Ctrl+&lt;' in html and '#202020' in html)" % ROOT],
        capture_output=True, text=True, timeout=30,
        env=dict({k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}, QT_QPA_PLATFORM="offscreen"),
    )
    t.eq((r2.returncode, r2.stdout.strip()), (0, "True"),
         "nfua_common.qt.about imports and build_about_html works before QApplication exists", r2.stderr[-200:])

    # 2. build_about_html dark/light & optional sections
    h_dark = about.build_about_html(
        "Viewer", "Fast image viewer.",
        shortcuts=(("Ctrl+O", "Open file"), ("F11", "Fullscreen")),
        features=("Hardware raster zoom", "EXIF rotation"),
        version="NFUA OS 1.0", extra="Read-only note", dark=True,
    )
    t.ok("#202020" in h_dark and "#2b2b2b" in h_dark and "Keyboard Shortcuts" in h_dark
         and "Hardware raster zoom" in h_dark and "NFUA OS 1.0" in h_dark and "Read-only note" in h_dark,
         "build_about_html dark includes all sections and dark palette")
    h_light = about.build_about_html("Viewer", "Fast image viewer.", shortcuts=(), features=(), dark=False)
    t.ok("#f0f0f0" in h_light and "Keyboard Shortcuts" not in h_light and "<ul" not in h_light,
         "build_about_html light omits empty shortcuts and features")

    # 3. Minimal AboutDialog (no icon, no shortcuts, no features, no version, no extra)
    parent = QWidget()
    d_min = about.AboutDialog(parent, "Utility", "Simple helper tool.", dark=True, scale=1.0)
    t.eq(d_min.windowTitle(), "About Utility", "windowTitle prefixed with About")
    t.ok(d_min.icon_label is None and d_min.version_label is None and d_min.features_widget is None
         and d_min.shortcuts_container is None and d_min.shortcuts_scroll is None and d_min.extra_label is None,
         "optional elements omitted when empty")
    t.ok(isinstance(d_min.divider, QFrame) and d_min.divider.frameShape() == QFrame.Shape.HLine,
         "subtle 1 px HLine divider present")
    t.ok(d_min.ok_button is not None and d_min.ok_button.isDefault() and d_min.ok_button.text() == "OK",
         "default OK button present")
    t.ok(d_min.minimumWidth() >= 460 and d_min.layout().getContentsMargins()[0] >= 20,
         "minimum width and outer padding match specification", (d_min.minimumWidth(), d_min.layout().getContentsMargins()))
    d_min.accept()
    t.eq(d_min.result(), QDialog.DialogCode.Accepted, "OK accept() sets Accepted result")
    d_min.deleteLater()

    # 4. Icon (QIcon and QPixmap), features, and <= 10 shortcuts (no scroll area)
    pm = QPixmap(64, 64)
    pm.fill(QColor("#0078d7"))
    ic = QIcon(pm)
    sc_short = [("Ctrl+N", "New window"), ("Ctrl+W", "Close"), ("F1", "Help"), ("Esc", "Dismiss"), ("Ctrl+Q", "Quit")]
    feats = ["Crisp fonts", "Theme aware", "Low memory"]
    d_full = about.AboutDialog(
        parent, "Editor", "Clean plain-text editor.",
        shortcuts=sc_short, features=feats, version="0.2.52",
        icon=ic, extra="Runtime: local user mode", dark=False, scale=1.0,
    )
    t.ok(d_full.icon_label is not None and d_full.icon_label.width() == 48 and d_full.icon_label.height() == 48
         and not d_full.icon_label.pixmap().isNull(),
         "QIcon renders cleanly into 48x48 icon_label")
    t.ok(d_full.version_label is not None and d_full.version_label.text() == "0.2.52",
         "version pill displays version string")
    t.ok(d_full.features_widget is not None and len(feats) == 3, "features bullet widget created")
    t.ok(isinstance(d_full.shortcuts_grid, QGridLayout) and d_full.shortcuts_grid.rowCount() == 5
         and d_full.shortcuts_grid.columnCount() == 2 and d_full.shortcuts_scroll is None,
         "<= 10 shortcuts use 2-column QGridLayout directly with no QScrollArea")
    t.eq(len(d_full.keycap_labels), 5, "5 keycap QLabels created")
    t.ok(d_full.extra_label is not None and "Runtime: local user mode" in d_full.extra_label.text(),
         "extra footer label created")
    t.ok("#f0f0f0" in d_full.styleSheet() and "QLabel#nfuaAboutKeycap" in d_full.styleSheet()
         and "#ffffff" in d_full.styleSheet() and "#adadad" in d_full.styleSheet(),
         "light mode applies light background and crisp keycap pill styling")
    d_full.deleteLater()

    # QPixmap directly + null icon omitted
    d_pm = about.AboutDialog(parent, "Paint", "Pixel canvas.", icon=pm, dark=True, scale=1.5)
    t.ok(d_pm.icon_label is not None and d_pm.icon_label.width() == 72 and d_pm.minimumWidth() == 720,
         "QPixmap icon and scale=1.5 scale icon and width cleanly", (d_pm.icon_label.width() if d_pm.icon_label else 0, d_pm.minimumWidth()))
    d_null = about.AboutDialog(parent, "NullIcon", "No icon.", icon=QIcon(), dark=True)
    t.ok(d_null.icon_label is None, "null QIcon omits icon_label")
    d_pm.deleteLater()
    d_null.deleteLater()

    # 5. > 10 shortcuts uses QScrollArea and stays bounded for 768p screens
    sc_long = [("Ctrl+%d" % i, "Action number %d with descriptive label" % i) for i in range(1, 17)]
    d_long = about.AboutDialog(
        parent, "Shell Tool", "Many shortcuts test.",
        shortcuts=sc_long, features=["Item A", "Item B", "Item C"], version="NFUA OS", extra="Footer line", dark=True, scale=1.0,
    )
    t.ok(isinstance(d_long.shortcuts_scroll, QScrollArea) and d_long.shortcuts_grid.rowCount() == 16,
         "> 10 shortcuts placed inside QScrollArea")
    d_long.adjustSize()
    sh = d_long.sizeHint()
    t.ok(sh.height() <= 700, "long-shortcut dialog stays comfortably within 768p screen height", (sh.width(), sh.height()))
    d_long.deleteLater()

    # 6. Live dark/light mode following via theme.set_mode + clean unwatch on done()
    d_dir = tempfile.mkdtemp(prefix="about0252-")
    tf = os.path.join(d_dir, "theme.json")
    os.environ["NFUA_SHELL_THEME_FILE"] = tf
    pin = os.environ.pop("NFUA_SHELL_THEME", None)
    try:
        theme.set_mode(apps="dark")
        d_live = about.AboutDialog(parent, "LiveMode", "Follows shell theme.", shortcuts=[("F5", "Refresh")])
        t.ok(d_live.dark is True and "#202020" in d_live.styleSheet(), "live dialog starts in dark mode")
        theme.set_mode(apps="light")
        spin(700)
        t.ok(d_live.dark is False and "#f0f0f0" in d_live.styleSheet(),
             "live dialog restyles automatically when shell apps mode switches to light")
        d_live.done(QDialog.DialogCode.Accepted)
        t.ok(d_live._theme_off is None, "done() unsubscribes from theme.on_change")
        d_live.deleteLater()
    finally:
        os.environ.pop("NFUA_SHELL_THEME_FILE", None)
        if pin is not None:
            os.environ["NFUA_SHELL_THEME"] = pin
        import shutil
        shutil.rmtree(d_dir, ignore_errors=True)

    # 7. show_about modal execution (both about.show_about and nfua_common.qt.show_about)
    seen = []

    def _click_modal():
        w = QApplication.activeModalWidget()
        if isinstance(w, about.AboutDialog):
            seen.append((w.windowTitle(), w.version_text, len(w.shortcuts_list)))
            w.ok_button.click()

    QTimer.singleShot(20, _click_modal)
    rc1 = about.show_about(parent, "Monitor", "System monitor.", shortcuts=[("Esc", "Close")], version="1.2", dark=True)
    QTimer.singleShot(20, _click_modal)
    rc2 = nqt.show_about(parent, "Monitor", "System monitor.", shortcuts=[("Esc", "Close"), ("F5", "Reload")], version="1.2", dark=False)
    t.eq((rc1, rc2, seen),
         (int(QDialog.DialogCode.Accepted), int(QDialog.DialogCode.Accepted),
          [("About Monitor", "1.2", 1), ("About Monitor", "1.2", 2)]),
         "show_about and nfua_common.qt.show_about execute modally and accept on OK")
    parent.deleteLater()


for fn in (test_server, test_crisp, test_widgets, test_winstate, test_config_watcher, test_tray_without_tray,
           test_us_numbers, test_region, test_accesskeys, test_embed_offscreen, test_assets_qt, test_assets_user_qt, test_accent_follow,
           test_spinbox_css, test_i18n_qt, test_admin_shield_qt, test_draw_slot_0213, test_snap_0214, test_svgpaint_0218, test_remember_0222, test_remember_exit_0229,
           test_crisp_0241, test_remember_settings_file_0241, test_clipcheck_and_budget_0244, test_qt_crash_0245, test_dialog_polish_0246, test_lockwatch_qt_bridge_0251,
           test_about_dialog_0252):
    t.section(fn)
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
