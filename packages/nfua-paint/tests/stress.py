"""Random-action stress test (offscreen, seeded): thousands of mixed user actions on the real
window; every Python exception is recorded, invariants are checked as it goes:

* the picture is never null and has a paintable format;
* undoing everything and redoing everything gives back the same pixels;
* memory stays bounded (RSS reported).

    python3 tests/stress.py [steps] [seed]"""
import gc
import os
import random
import resource
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (SANDBOX, F, D, QColor, QImage, Qt, QPointF, app, check, close, fastops, key, logical, mouse,  # noqa: E402
                    noise, pump, summary, window)

from PyQt6.QtCore import QMimeData, QPoint, QRect  # noqa: E402
from PyQt6.QtGui import QGuiApplication, QWheelEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import cropmath as cm  # noqa: E402
import ui  # noqa: E402

ERRORS = []


def hook(kind, value, tb):
    ERRORS.append("".join(traceback.format_exception(kind, value, tb)))


sys.excepthook = hook
ui.ask = lambda *a, **k: 1                 # "Don't Save" / "No": never block on a dialog
K = Qt.Key
M = Qt.KeyboardModifier
MODS = [M.NoModifier, M.NoModifier, M.NoModifier, M.ShiftModifier, M.ControlModifier, M.AltModifier,
        M.ShiftModifier | M.AltModifier]
TOOLS = ["select", "free", "crop", "pencil", "brush", "highlighter", "eraser", "fill", "text", "picker", "line",
         "arrow", "rect", "ellipse", "blur", "pixelate"]
KEYS = [K.Key_Left, K.Key_Right, K.Key_Up, K.Key_Down, K.Key_Return, K.Key_Escape, K.Key_Tab, K.Key_Delete,
        K.Key_Backspace, K.Key_Space, K.Key_A, K.Key_Z, K.Key_Home, K.Key_End]


def rnd_point(w, r):
    img = w.doc.image
    x = r.uniform(-0.2, 1.2) * img.width()
    y = r.uniform(-0.2, 1.2) * img.height()
    p = logical(w, x, y)
    v = w.view
    return QPointF(max(0, min(v.width() - 1, p.x())), max(0, min(v.height() - 1, p.y())))


LAST = []


def act(w, r, step):
    v = w.view
    a = r.random()
    LAST.append((step, round(a, 3), w._tool_name, w.doc.index, len(w.doc.undo_stack)))
    del LAST[:-12]
    if a < 0.10:
        w.set_tool(r.choice(TOOLS))
    elif a < 0.40:
        btn = r.choice([Qt.MouseButton.LeftButton] * 4 + [Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton])
        mods = r.choice(MODS)
        p = rnd_point(w, r)
        mouse(w, "press", p, btn, mods)
        for _ in range(r.randint(0, 12)):
            p = QPointF(p.x() + r.uniform(-60, 60), p.y() + r.uniform(-60, 60))
            mouse(w, "move", p, btn, mods)
        if r.random() < 0.95:              # sometimes the release never comes
            mouse(w, "release", p, btn, mods)
        if r.random() < 0.05:
            mouse(w, "double", p, btn, mods)
    elif a < 0.52:
        k = r.choice(KEYS)
        text = "a" if k == K.Key_A else (" " if k == K.Key_Space else "")
        key(w, k, r.choice(MODS), text)
    elif a < 0.58:
        pos = rnd_point(w, r)
        v.clock = lambda s=step: s * 100.0
        ev = QWheelEvent(pos, v.mapToGlobal(pos), QPoint(0, 0), QPoint(0, r.choice([120, -120, 40, -360])),
                         Qt.MouseButton.NoButton, r.choice(MODS), Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(v, ev)
    elif a < 0.68:
        for _ in range(r.randint(1, 6)):
            (w.undo if r.random() < 0.6 else w.redo)()
    elif a < 0.72:
        w.set_tool("crop")
        t = w.tool("crop")
        img = w.doc.image
        W, H = img.width(), img.height()
        x0, y0 = r.randrange(W), r.randrange(H)
        t.set_rect((x0, y0, r.randint(x0 + 1, W), r.randint(y0 + 1, H)))
        if r.random() < 0.3:
            t.set_aspect(r.choice([None, "orig", (16, 9), (1, 1), 2.35]), r.random() < 0.3)
        if r.random() < 0.2:
            t.auto_crop(r.choice([0, 8, 30]))
        if r.random() < 0.5:
            t.apply()
        else:
            t.cancel()
    elif a < 0.76:
        f = r.choice(["copy", "paste", "cut", "select_all", "deselect", "delete", "copy_whole", "crop_to_selection",
                      "auto_crop_now", "invert"])
        if f == "paste" and r.random() < 0.5:
            md = QMimeData()
            md.setImageData(noise(r.randint(1, 300), r.randint(1, 300), seed=step))
            QGuiApplication.clipboard().setMimeData(md)
        getattr(w, f)()
    elif a < 0.80:
        f = r.choice(["rot", "flip", "fx"])
        if f == "rot":
            w.rotate(r.choice([90, 180, 270]))
        elif f == "flip":
            w.flip(r.random() < 0.5)
        else:
            w.effect_selection(r.choice(["blur", "pixelate"]))
    elif a < 0.83:
        import ops
        img = w.doc.image
        if r.random() < 0.5:
            nw, nh = max(1, int(img.width() * r.uniform(0.3, 1.5))), max(1, int(img.height() * r.uniform(0.3, 1.5)))
            smooth = r.random() < 0.5
            w.doc.apply("Resize", lambda im, nw=nw, nh=nh, sm=smooth: ops.resize(im, nw, nh, sm))
        else:
            nw, nh = r.randint(1, 1200), r.randint(1, 900)
            ax, ay = r.randrange(3), r.randrange(3)
            w.doc.apply("Canvas size", lambda im: ops.canvas_size(im, nw, nh, ax, ay, QColor(0, 0, 0, 0)))
    elif a < 0.86:
        z = r.choice(["fit", "1", "in", "out", "set"])
        if z == "fit":
            v.fit()
        elif z == "1":
            v.set_zoom(1.0)
        elif z == "set":
            v.set_zoom(r.uniform(0.01, 64))
        else:
            v.zoom_step(1 if z == "in" else -1)
    elif a < 0.88:
        w.set_tool("text")
        p = rnd_point(w, r)
        mouse(w, "press", p)
        mouse(w, "release", p)
        w.tool("text").insert(r.choice(["Hello", "Привіт\nсвіт", "x" * 50, "", "\t tab"]))
        if r.random() < 0.5:
            w.tool("text").commit()
    elif a < 0.90:
        fmt = r.choice(["png", "jpeg", "webp", "bmp", "tiff"])
        path = os.path.join(SANDBOX, f"stress.{D.SAVE_FORMATS[fmt][0][0][1:]}")
        w.commit_tools()
        w._write(path, fmt, r.randint(1, 100))
        if r.random() < 0.5:
            w.open_path(path, ask=False)
    elif a < 0.91:
        if r.random() < 0.5:
            w.doc.mark_saved()
            w.new()
        else:
            img = noise(r.randint(1, 900), r.randint(1, 700), r.choice([F.Format_RGB32, F.Format_ARGB32, F.Format_RGBA64]),
                        seed=step)
            w.set_document(D.Document(img))
    elif a < 0.93:
        w.resize(r.randint(300, 2200), r.randint(250, 1400))
    elif a < 0.95:
        w.set_color(r.choice([1, 2]), QColor(r.randrange(256), r.randrange(256), r.randrange(256), r.choice([255, 255, 0, 128])))
        if r.random() < 0.3:
            w.swap_colors()
    elif a < 0.97:
        name = r.choice(TOOLS)
        o = w.opts(name)
        if "size" in o:
            o["size"] = r.choice([1, 2, 5, 13, 40, 200])
        if name in ("rect", "ellipse"):
            o["mode"] = r.choice(["outline", "fill", "both"])
        if name == "fill":
            o["tol"] = r.choice([0, 10, 100])
        w.options.sync(name)
    else:
        w.toggle_grid(r.random() < 0.5)
    pump(1)


def check_doc(w, label):
    img = w.doc.image
    ok = not img.isNull() and img.width() > 0 and img.height() > 0 and img.format() in (
        F.Format_RGB32, F.Format_ARGB32, F.Format_RGBX64, F.Format_RGBA64)
    if not ok:
        ERRORS.append(f"{label}: bad picture {img.size()} {img.format()}")
    return ok


def undo_redo_roundtrip(w, label):
    """Undo everything, redo everything: the pixels must come back exactly."""
    w.commit_tools()
    t = w.view.tool
    if t is not None and t.name == "crop":
        w.set_tool("brush")
    while w.doc.redo():                    # start from the newest state
        pass
    before = w.doc.image.copy()
    n = 0
    while w.doc.undo():
        n += 1
        check_doc(w, label + " undo")
    while w.doc.redo():
        check_doc(w, label + " redo")
    after = w.doc.image
    same = before.size() == after.size() and fastops.count_diff(before, after) == 0
    if not same:
        names = [c.name for c in w.doc.undo_stack]
        diff = "size " + str(before.size()) + " vs " + str(after.size()) if before.size() != after.size() else \
            f"{fastops.count_diff(before, after)} px differ"
        ERRORS.append(f"{label}: undo/redo round trip changed the picture ({n} steps, {diff}); history {names}; "
                      f"tool {w._tool_name}; last actions (step, kind, tool, index, len) {LAST}")
    return same


def main():
    steps = int(sys.argv[1]) if len(sys.argv) > 1 else 4000
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    r = random.Random(seed)
    w = window(noise(640, 420, seed=seed), size=(1400, 900))
    t0 = time.perf_counter()
    rss0 = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    for i in range(steps):
        try:
            act(w, r, i)
        except Exception:
            ERRORS.append(f"step {i}: " + traceback.format_exc())
        check_doc(w, f"step {i}")
        if i % 400 == 399:
            undo_redo_roundtrip(w, f"step {i}")
            gc.collect()
        if len(ERRORS) > 20:
            break
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    dt = time.perf_counter() - t0
    print(f"{steps} random actions (seed {seed}) in {dt:.1f} s, peak RSS {rss / 1024:.0f} MB "
          f"(+{(rss - rss0) / 1024:.0f}), undo history {w.doc.history_bytes() / 1e6:.0f} MB")
    for e in ERRORS[:8]:
        print("----\n" + e.strip())
    check(f"stress seed {seed}: no exceptions", not ERRORS, f"{len(ERRORS)} errors")
    w.doc.mark_saved()
    close(w)
    rc = summary("stress")
    sys.stdout.flush()
    os._exit(rc)


if __name__ == "__main__":
    main()
