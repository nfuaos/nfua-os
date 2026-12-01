"""Screenshots of the UI in its main states (grab() of the window, so nothing outside the
process is captured).  Run on a private display:

    HIDDEN_DISPLAY=:88 hidden-screen
    DISPLAY=:88 QT_SCREEN_SCALE_FACTORS=2 python3 tests/visual.py OUTDIR

or offscreen with QT_QPA_PLATFORM=offscreen QT_SCALE_FACTOR=2."""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if os.environ.get("DISPLAY", ":0") in (":0", ":0.0") and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
    sys.exit("refusing to run on the real desktop :0 - set DISPLAY to a private Xvfb (e.g. :88)")
sys.path.insert(0, os.path.dirname(HERE))
SANDBOX = os.path.expanduser("~/.cache/nfua-paint-test")
os.makedirs(SANDBOX, exist_ok=True)
os.environ.setdefault("NFUA_PAINT_CONFIG", os.path.join(SANDBOX, "visual-config.json"))
try:
    os.unlink(os.environ["NFUA_PAINT_CONFIG"])
except OSError:
    pass

from PyQt6.QtCore import QPoint, QPointF, QRect, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QMouseEvent, QKeyEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import document as D  # noqa: E402
import paint  # noqa: E402


def logical(w, v, ix, iy):
    d = v.dpr()
    x, y = v.to_dev(ix, iy)
    return QPointF(x / d, y / d)


def fake_screenshot(w=1600, h=1000):
    """Something like a window screenshot with black bars."""
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor("#000000"))
    p = QPainter(img)
    p.fillRect(80, 60, w - 160, h - 120, QColor("#f3f3f3"))
    p.fillRect(80, 60, w - 160, 44, QColor("#2b2b2b"))
    p.fillRect(80, 104, 260, h - 164, QColor("#e5e5e5"))
    p.setPen(QColor("#202020"))
    f = QFont("Arial")
    f.setPixelSize(22)
    p.setFont(f)
    for i in range(14):
        p.drawText(380, 160 + i * 52, f"Line {i + 1}: The quick brown fox jumps over the lazy dog  user@example.com")
    p.fillRect(380, 900, 300, 60, QColor("#0078d7"))
    p.end()
    return img


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(SANDBOX, "shots")
    os.makedirs(out, exist_ok=True)
    app = QApplication(["paint"])
    pa = paint.PaintApp(app)
    pa.settings["maximized"] = False
    doc = D.Document(fake_screenshot(), os.path.join(SANDBOX, "shot.png"), "png")
    w = paint.MainWindow(pa, doc)
    w.resize(1500, 950)
    w.show()
    for _ in range(5):
        app.processEvents()
        time.sleep(0.05)

    def shot(name):
        for _ in range(3):
            app.processEvents()
        w.grab().save(os.path.join(out, name + ".png"))
        print("saved", name, w.view.devicePixelRatioF())

    shot("01-open")
    w.set_tool("crop")
    time.sleep(0.3)
    app.processEvents()
    t = w.tool("crop")
    t.set_rect((200, 150, 1300, 800))
    shot("02-crop")
    # simulate a drag on the right edge to show thirds + label
    v = w.view
    d = v.dpr()
    X = v.dev_x(1300) / d
    Y = v.dev_y(475) / d

    def mouse(kind, x, y, btn=Qt.MouseButton.LeftButton, mods=Qt.KeyboardModifier.NoModifier):
        ev = QMouseEvent(kind, QPointF(x, y), v.mapToGlobal(QPointF(x, y)), btn,
                         btn if kind != QMouseEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton, mods)
        QApplication.sendEvent(v, ev)
    mouse(QMouseEvent.Type.MouseButtonPress, X, Y)
    mouse(QMouseEvent.Type.MouseMove, X + 40, Y + 3)
    shot("03-crop-drag")
    mouse(QMouseEvent.Type.MouseButtonRelease, X + 40, Y + 3)
    w.crop_auto()
    shot("04-autocrop")
    v.set_zoom(16.0, (v.dev_x(t.rect[0]), v.dev_y(t.rect[1])))
    shot("05-crop-zoom1600")
    t.apply()
    shot("06-cropped")
    w.set_tool("rect")
    shot("07-rect-tool")
    w.set_tool("text")
    shot("08-text-tool")
    w.set_tool("select")
    w.tool("select").set_rect(QRect(300, 100, 400, 200))
    shot("09-selection")
    w.tool("select").clear()
    # text being typed + shapes
    v.fit()
    w.set_color(1, QColor("#e81123"))
    w.set_tool("rect")
    w.opts("rect").update(size=4, mode="outline")
    a, b = logical(w, v, 120, 80), logical(w, v, 560, 300)
    mouse(QMouseEvent.Type.MouseButtonPress, a.x(), a.y())
    mouse(QMouseEvent.Type.MouseMove, b.x(), b.y())
    mouse(QMouseEvent.Type.MouseButtonRelease, b.x(), b.y())
    w.set_tool("arrow")
    a, b = logical(w, v, 700, 500), logical(w, v, 570, 320)
    mouse(QMouseEvent.Type.MouseButtonPress, a.x(), a.y())
    mouse(QMouseEvent.Type.MouseMove, b.x(), b.y())
    mouse(QMouseEvent.Type.MouseButtonRelease, b.x(), b.y())
    w.set_tool("highlighter")
    a, b = logical(w, v, 160, 360), logical(w, v, 700, 360)
    w.set_color(1, QColor("#ffff00"))
    mouse(QMouseEvent.Type.MouseButtonPress, a.x(), a.y())
    for i in range(1, 20):
        mouse(QMouseEvent.Type.MouseMove, a.x() + (b.x() - a.x()) * i / 19, a.y())
    mouse(QMouseEvent.Type.MouseButtonRelease, b.x(), b.y())
    w.set_tool("pixelate")
    a, b = logical(w, v, 600, 620), logical(w, v, 1000, 660)
    mouse(QMouseEvent.Type.MouseButtonPress, a.x(), a.y())
    mouse(QMouseEvent.Type.MouseMove, b.x(), b.y())
    mouse(QMouseEvent.Type.MouseButtonRelease, b.x(), b.y())
    w.set_color(1, QColor("#000000"))
    w.set_tool("text")
    a = logical(w, v, 760, 120)
    mouse(QMouseEvent.Type.MouseButtonPress, a.x(), a.y())
    mouse(QMouseEvent.Type.MouseButtonRelease, a.x(), a.y())
    w.tool("text").insert("Hello from Paint\nsecond line")
    shot("10-markup")
    # menus and dialogs
    for i, m in enumerate(w.menuBar().actions()[:3]):
        menu = m.menu()
        menu.popup(w.mapToGlobal(QPoint(10, 30)))
        for _ in range(3):
            app.processEvents()
        menu.grab().save(os.path.join(out, f"11-menu-{i}.png"))
        menu.hide()
    from dialogs import ResizeDialog, ShortcutsDialog, CanvasDialog, QualityDialog
    for name, dlg in (("12-resize", ResizeDialog(w, 1440, 900)), ("13-shortcuts", ShortcutsDialog(w)),
                      ("14-canvas", CanvasDialog(w, 1440, 900, False)), ("15-quality", QualityDialog(w, "JPEG", 92))):
        dlg.show()
        for _ in range(3):
            app.processEvents()
        dlg.grab().save(os.path.join(out, name + ".png"))
        dlg.hide()
    app.quit()


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # noqa: E402
import wire  # noqa: E402,F401  (puts the library on sys.path)
from nfua_common.testing import qt_exit  # noqa: E402


if __name__ == "__main__":
    main()
    qt_exit(0)
