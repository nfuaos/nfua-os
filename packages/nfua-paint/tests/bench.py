"""Not a test: a benchmark (prints timings, asserts nothing); run by hand.

Speed on an 8K picture (7680 x 4320) in a 4K window at 200 % (1920 x 1080 logical).

Every interaction is timed from the event to the end of the synchronous repaint
(view.repaint()), i.e. the work done per frame.  Run offscreen (default) or on a private
X display (DISPLAY=:88 QT_SCREEN_SCALE_FACTORS=2 QT_QPA_PLATFORM=xcb)."""
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (SANDBOX, D, QColor, QImage, Qt, QPointF, app, close, fastops, logical, mouse, pump,  # noqa: E402
                    window)

from PyQt6.QtCore import QRect  # noqa: E402
from PyQt6.QtGui import QFont, QLinearGradient, QPainter  # noqa: E402


def make_8k():
    img = QImage(7680, 4320, QImage.Format.Format_RGB32)
    p = QPainter(img)
    g = QLinearGradient(0, 0, 7680, 4320)
    g.setColorAt(0, QColor("#1d3557"))
    g.setColorAt(1, QColor("#f1faee"))
    p.fillRect(img.rect(), g)
    p.fillRect(0, 0, 7680, 300, QColor("#000000"))
    p.fillRect(0, 4020, 7680, 300, QColor("#000000"))
    f = QFont("Arial")
    f.setPixelSize(40)
    p.setFont(f)
    for i in range(60):
        p.fillRect(200 + (i % 10) * 720, 500 + (i // 10) * 560, 600, 420, QColor.fromHsv((i * 37) % 360, 120, 230))
        p.drawText(230 + (i % 10) * 720, 560 + (i // 10) * 560, f"Panel {i}")
    p.end()
    return img


def stats(name, xs, unit="ms"):
    xs = sorted(xs)
    med = statistics.median(xs)
    p95 = xs[int(len(xs) * 0.95) - 1] if len(xs) > 1 else xs[0]
    print(f"{name:44s} median {med:7.2f} {unit}   95% {p95:7.2f}   max {xs[-1]:7.2f}   (n={len(xs)})")
    return med


def timed_moves(w, points, btn=Qt.MouseButton.LeftButton, mods=Qt.KeyboardModifier.NoModifier):
    v = w.view
    out = []
    mouse(w, "press", points[0], btn, mods)
    v.repaint()
    for pt in points[1:]:
        t0 = time.perf_counter()
        mouse(w, "move", pt, btn, mods)
        v.repaint()
        out.append((time.perf_counter() - t0) * 1000)
    mouse(w, "release", points[-1], btn, mods)
    v.repaint()
    return out


def line_pts(a, b, n):
    return [QPointF(a.x() + (b.x() - a.x()) * i / n, a.y() + (b.y() - a.y()) * i / n) for i in range(n + 1)]


def main():
    print(f"display: {os.environ['QT_QPA_PLATFORM']} {os.environ.get('DISPLAY', '')}  C helpers: {fastops.have_c()}")
    t0 = time.perf_counter()
    img = make_8k()
    path = os.path.join(SANDBOX, "8k.png")
    t0 = time.perf_counter()
    D.save_image(img, path, "png")
    print(f"{'save 8K PNG (atomic, fsync)':44s} {(time.perf_counter() - t0) * 1000:7.0f} ms  ({os.path.getsize(path) / 1e6:.1f} MB)")
    t0 = time.perf_counter()
    D.save_image(img, os.path.join(SANDBOX, "8k.jpg"), "jpeg", 92)
    print(f"{'save 8K JPEG q92':44s} {(time.perf_counter() - t0) * 1000:7.0f} ms")
    t0 = time.perf_counter()
    img2, _f = D.load_image(path)
    print(f"{'load 8K PNG':44s} {(time.perf_counter() - t0) * 1000:7.0f} ms")
    w = window(img2, path, size=(1920, 1080))
    v = w.view
    print(f"view {v.dev_size()} device px, dpr {v.dpr()}, fit zoom {v.zoom * 100:.1f} %")

    def full_render():
        v.invalidate()
        t = time.perf_counter()
        v.repaint()
        return (time.perf_counter() - t) * 1000
    v.pyr.reset(v.doc.image)
    t0 = time.perf_counter()
    v.pyr.level(2)
    print(f"{'build zoom-out copies (1/2, 1/4)':44s} {(time.perf_counter() - t0) * 1000:7.0f} ms (once per picture)")
    stats("full repaint at fit", [full_render() for _ in range(15)])
    v.set_zoom(1.0)
    stats("full repaint at 100 %", [full_render() for _ in range(15)])
    v.set_zoom(8.0)
    stats("full repaint at 800 %", [full_render() for _ in range(15)])
    v.fit()
    # wheel zoom steps
    from common import wheel
    c = QPointF(v.width() / 2, v.height() / 2)
    zs = []
    for i in range(16):
        t = time.perf_counter()
        wheel(w, c, 120 if i < 8 else -120)
        v.repaint()
        zs.append((time.perf_counter() - t) * 1000)
    stats("wheel zoom step (event + repaint)", zs)
    # pan
    v.set_zoom(1.0)
    a = QPointF(v.width() / 2, v.height() / 2)
    stats("pan frame at 100 % (middle drag)", timed_moves(w, line_pts(a, QPointF(a.x() - 300, a.y() - 200), 60),
                                                         Qt.MouseButton.MiddleButton))
    v.fit()
    # crop
    w.set_tool("crop")
    t = w.tool("crop")
    t0 = time.perf_counter()
    while t.edge_ms is None and time.perf_counter() - t0 < 20:
        pump(1)
        time.sleep(0.005)
    print(f"{'content edges for snapping (background)':44s} {t.edge_ms:7.0f} ms  ({len(t.targets_x)} x, {len(t.targets_y)} y targets)")
    t.set_rect((1000, 800, 6000, 3500))
    corner = logical(w, 6000, 3500)
    stats("crop: drag corner (snapping on)", timed_moves(w, line_pts(corner, QPointF(corner.x() - 250, corner.y() - 150), 120)))
    inside = logical(w, 3000, 2000)
    stats("crop: move rectangle", timed_moves(w, line_pts(inside, QPointF(inside.x() + 200, inside.y() + 100), 120)))
    v.set_zoom(1.0, v.to_dev(6000, 3500))
    t.set_rect((1000, 800, 6000, 3500))
    corner = logical(w, 6000, 3500)
    stats("crop: drag corner at 100 %", timed_moves(w, line_pts(corner, QPointF(corner.x() - 250, corner.y() - 150), 120)))
    v.fit()
    tt = time.perf_counter()
    tb = fastops.trim_bounds(v.doc.image, fastops.tol_to_channel(8))
    print(f"{'auto-crop bounds (8K)':44s} {(time.perf_counter() - tt) * 1000:7.1f} ms  -> {tb}")
    t.set_rect((100, 300, 7600, 4020))
    tt = time.perf_counter()
    t.apply()
    v.repaint()
    print(f"{'apply crop + repaint':44s} {(time.perf_counter() - tt) * 1000:7.0f} ms")
    tt = time.perf_counter()
    w.undo()
    v.repaint()
    print(f"{'undo crop + repaint':44s} {(time.perf_counter() - tt) * 1000:7.0f} ms")
    # brush
    w.set_tool("brush")
    w.opts("brush")["size"] = 12
    v.fit()
    a = logical(w, 1000, 1000)
    pts = []
    import math
    for i in range(400):
        pts.append(QPointF(a.x() + i * 2.2, a.y() + 80 * math.sin(i / 15)))
    stats("brush segment at fit (400-point stroke)", timed_moves(w, pts))
    v.set_zoom(1.0, v.to_dev(4000, 2000))
    a = logical(w, 3800, 2000)
    pts = [QPointF(a.x() + i * 1.5, a.y() + 60 * math.sin(i / 12)) for i in range(400)]
    stats("brush segment at 100 %", timed_moves(w, pts))
    w.set_tool("highlighter")
    stats("highlighter segment at 100 %", timed_moves(w, pts))
    v.fit()
    # fill the whole background
    from tools import fill_at
    tt = time.perf_counter()
    fill_at(w.doc, 10, 10, QColor("#ff0000"), 0)
    print(f"{'bucket fill 7680x300 bar':44s} {(time.perf_counter() - tt) * 1000:7.0f} ms")
    from document import blit  # noqa
    tt = time.perf_counter()
    m, bb = fastops.flood_mask(QImage(7680, 4320, QImage.Format.Format_RGB32), 5, 5, 0)
    print(f"{'flood mask over 33 MP (all one colour)':44s} {(time.perf_counter() - tt) * 1000:7.0f} ms")
    from tools import apply_region_effect
    tt = time.perf_counter()
    apply_region_effect(w.doc, "blur", QRect(1000, 1000, 1500, 400), 10)
    print(f"{'blur 1500x400 (radius 10)':44s} {(time.perf_counter() - tt) * 1000:7.0f} ms")
    tt = time.perf_counter()
    apply_region_effect(w.doc, "pixelate", QRect(1000, 1600, 1500, 400), 12)
    print(f"{'pixelate 1500x400':44s} {(time.perf_counter() - tt) * 1000:7.0f} ms")
    import resource
    print(f"{'peak RSS':44s} {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:7.0f} MB")
    close(w)


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # noqa: E402
import wire  # noqa: E402,F401  (puts the library on sys.path)
from nfua_common.testing import qt_exit  # noqa: E402


if __name__ == "__main__":
    main()
    qt_exit(0)
