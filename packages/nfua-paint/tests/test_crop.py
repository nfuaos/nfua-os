"""Crop: maths, the interactive tool (real mouse / key events at 200 % scaling), aspect
lock, snapping, typed numbers, auto-crop tolerance, lossless output, undo/redo, zoom."""
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (SANDBOX, F, D, QColor, QImage, Qt, QPointF, app, check, close, drag, fastops, filled,  # noqa: E402
                    key, logical, mouse, noise, paint_rect, pump, same, summary, wheel, window)

import cropmath as cm  # noqa: E402
from croptool import autocrop_image, crop_image  # noqa: E402

K = Qt.Key
M = Qt.KeyboardModifier


# ------------------------------------------------------------------ maths
def test_math():
    W, H = 1000, 800
    r0 = (100, 100, 500, 400)
    # every handle, free
    exp = {"e": (100, 100, 600, 400), "w": (50, 100, 500, 400), "n": (100, 60, 500, 400), "s": (100, 100, 500, 460),
           "se": (100, 100, 600, 460), "nw": (50, 60, 500, 400), "ne": (100, 60, 600, 400), "sw": (50, 100, 500, 460)}
    pts = {"e": (600, 0), "w": (50, 0), "n": (0, 60), "s": (0, 460), "se": (600, 460), "nw": (50, 60),
           "ne": (600, 60), "sw": (50, 460)}
    for h, (px, py) in pts.items():
        r, _h, _s = cm.resize(r0, h, px, py, W, H)
        check(f"math free {h}", r == exp[h], f"{r} != {exp[h]}")
    # rounding to whole pixels
    r, _h, _s = cm.resize(r0, "e", 600.49, 0, W, H)
    check("math rounds down", r[2] == 600)
    r, _h, _s = cm.resize(r0, "e", 600.51, 0, W, H)
    check("math rounds up", r[2] == 601)
    # clamp to picture
    r, _h, _s = cm.resize(r0, "se", 5000, -5000, W, H)
    check("math clamp", r == (100, 0, 1000, 100) or r[2] == 1000, str(r))
    # flip across the opposite edge
    r, h2, _s = cm.resize(r0, "e", 40, 0, W, H)
    check("math flip", r == (40, 100, 100, 400) and h2 == "w", f"{r} {h2}")
    r, h2, _s = cm.resize(r0, "e", 100, 0, W, H)
    check("math min 1 px", r[2] - r[0] >= 1)
    # aspect, corner
    for aspect in (1.0, 4 / 3, 16 / 9, 9 / 16, 2.35):
        for h in ("se", "nw", "ne", "sw"):
            r, _h, _s = cm.resize(r0, h, 900 if "e" in h else 20, 700 if "s" in h else 30, W, H, aspect)
            w_, h_ = cm.size(r)
            ok = abs(w_ / h_ - aspect) <= max(1.0 / h_, aspect / w_) * 1.01 + 1e-9 and 0 <= r[0] < r[2] <= W and 0 <= r[1] < r[3] <= H
            check(f"math aspect {aspect:.3f} {h}", ok, f"{r} ratio {w_ / h_:.4f}")
            anchor = {"se": (r0[0], r0[1]), "nw": (r0[2], r0[3]), "ne": (r0[0], r0[3]), "sw": (r0[2], r0[1])}[h]
            corner = {"se": (r[0], r[1]), "nw": (r[2], r[3]), "ne": (r[0], r[3]), "sw": (r[2], r[1])}[h]
            check(f"math aspect anchor {h}", anchor == corner, f"{anchor} {corner}")
    # aspect, edge: other side follows centred
    r, _h, _s = cm.resize(r0, "e", 700, 0, W, H, 2.0)
    check("math aspect edge", cm.size(r) == (600, 300) and (r[1] + r[3]) / 2 == 250, str(r))
    # centre mode
    r, _h, _s = cm.resize(r0, "e", 550, 0, W, H, None, True)
    check("math centre", r == (50, 100, 550, 400), str(r))
    # snapping
    r, _h, s = cm.resize(r0, "e", 596, 0, W, H, xt=[600], tol=5)
    check("math snap in", r[2] == 600 and s[0] == 600)
    r, _h, s = cm.resize(r0, "e", 594, 0, W, H, xt=[600], tol=5)
    check("math snap out", r[2] == 594 and s[0] is None)
    r, s = cm.move(r0, 97, 0, W, H, xt=[600], tol=5)
    check("math move snap right edge", r == (200, 100, 600, 400) and s[0] == 600, f"{r} {s}")
    r, s = cm.move(r0, -97, 0, W, H, xt=[0], tol=5)
    check("math move snap left edge", r[0] == 0 and s[0] == 0)
    r, s = cm.move(r0, 5000, 5000, W, H)
    check("math move clamp", r == (600, 500, 1000, 800), str(r))
    # typed numbers
    check("math field w", cm.set_field(r0, "w", 300, W, H) == (100, 100, 400, 400))
    check("math field w aspect", cm.set_field(r0, "w", 320, W, H, 16 / 9) == (100, 100, 420, 280))
    check("math field w too big", cm.set_field(r0, "w", 5000, W, H) == (0, 100, 1000, 400))
    check("math field x clamp", cm.set_field(r0, "x", 900, W, H) == (600, 100, 1000, 400))
    check("math field y", cm.set_field(r0, "y", 7, W, H) == (100, 7, 500, 307))
    check("math field h aspect", cm.set_field(r0, "h", 90, W, H, 1.0) == (100, 100, 190, 190))
    # keyboard resize
    check("math key e", cm.key_resize(r0, "e", 10, W, H) == (100, 100, 510, 400))
    check("math key w", cm.key_resize(r0, "w", -10, W, H) == (90, 100, 500, 400))
    check("math key no flip", cm.key_resize(r0, "e", -1000, W, H) == (100, 100, 101, 400))
    check("math key n", cm.key_resize(r0, "n", 1, W, H) == (100, 101, 500, 400))
    # aspect fit, parse
    check("math fit 16:9", cm.fit_aspect((0, 0, 1920, 1200), 16 / 9, 1920, 1200) == (0, 60, 1920, 1140))
    check("math fit 1:1", cm.fit_aspect((0, 0, 1000, 800), 1.0, 1000, 800) == (100, 0, 900, 800))
    check("math parse", cm.parse_aspect("5:4") == 1.25 and cm.parse_aspect("21x9") == 21 / 9 and
          cm.parse_aspect("1.85") == 1.85 and cm.parse_aspect("abc") is None and cm.parse_aspect("0:3") is None)
    check("math thirds", cm.thirds((0, 0, 300, 90)) == ([100.0, 200.0], [30.0, 60.0]))
    # random invariants
    rnd = random.Random(7)
    bad = 0
    for _ in range(20000):
        W, H = rnd.randint(1, 3000), rnd.randint(1, 3000)
        x0, y0 = rnd.randint(0, W - 1), rnd.randint(0, H - 1)
        r = (x0, y0, rnd.randint(x0 + 1, W), rnd.randint(y0 + 1, H))
        aspect = rnd.choice([None, None, 1.0, 4 / 3, 16 / 9, 9 / 16, rnd.uniform(0.05, 20)])
        h = rnd.choice(["n", "s", "e", "w", "ne", "nw", "se", "sw"])
        px, py = rnd.uniform(-500, W + 500), rnd.uniform(-500, H + 500)
        nr, _h, _s = cm.resize(r, h, px, py, W, H, aspect, rnd.random() < 0.2,
                               [rnd.randint(0, W) for _ in range(5)], [rnd.randint(0, H) for _ in range(5)],
                               rnd.uniform(0, 20))
        if not (0 <= nr[0] < nr[2] <= W and 0 <= nr[1] < nr[3] <= H) or not all(isinstance(v, int) for v in nr):
            bad += 1
        mr, _s = cm.move(r, rnd.uniform(-W, W), rnd.uniform(-H, H), W, H, [0, W], [0, H], rnd.uniform(0, 10))
        if cm.size(mr) != cm.size(r) or not (0 <= mr[0] and mr[2] <= W and 0 <= mr[1] and mr[3] <= H):
            bad += 1
    check("math 20000 random drags stay valid", bad == 0, f"{bad} bad")


# ------------------------------------------------------------------ the tool
def handle_point(w, rect, h):
    x0, y0, x1, y1 = rect
    x = {"w": x0, "e": x1}.get(h[-1] if h[-1] in "we" else "", (x0 + x1) / 2)
    y = {"n": y0, "s": y1}.get(h[0] if h[0] in "ns" else "", (y0 + y1) / 2)
    return logical(w, x, y)


def test_tool():
    img = noise(600, 400)
    w = window(img)
    v = w.view
    check("tool fits at 100 %", abs(v.zoom - 1.0) < 1e-9, str(v.zoom))
    w.set_tool("crop")
    t = w.tool("crop")
    check("tool starts with the whole picture", t.rect == (0, 0, 600, 400))
    t.snap_on = False
    # dragging inside the untouched (whole-picture) crop draws a new rectangle
    drag(w, logical(w, 100, 80), logical(w, 300, 200))
    check("drag inside whole picture draws a new crop", t.rect == (100, 80, 300, 200), str(t.rect))
    t.set_rect((0, 0, 600, 400))
    # drag the bottom-right corner
    start = t.rect
    drag(w, handle_point(w, start, "se"), logical(w, 450, 300))
    check("drag corner", t.rect == (0, 0, 450, 300), str(t.rect))
    check("handle cursor after drag", t.active == "se")
    # each edge
    drag(w, handle_point(w, t.rect, "w"), logical(w, 50, 150))
    check("drag left edge", t.rect == (50, 0, 450, 300), str(t.rect))
    drag(w, handle_point(w, t.rect, "n"), logical(w, 200, 40))
    check("drag top edge", t.rect == (50, 40, 450, 300), str(t.rect))
    # edge grabbed away from the middle bar
    drag(w, logical(w, 450, 100), logical(w, 470, 100))
    check("drag right edge anywhere along it", t.rect == (50, 40, 470, 300), str(t.rect))
    # move inside
    drag(w, logical(w, 200, 150), logical(w, 230, 170))
    check("move inside", t.rect == (80, 60, 500, 320), str(t.rect))
    # move stops at the picture edge
    drag(w, logical(w, 200, 150), logical(w, 900, 150))
    check("move clamped", t.rect == (180, 60, 600, 320), str(t.rect))
    # new rectangle outside
    drag(w, logical(w, 20, 350), logical(w, 120, 390))
    check("draw new rectangle", t.rect == (20, 350, 120, 390), str(t.rect))
    drag(w, logical(w, 300, 250), logical(w, 200, 200))
    check("draw new rectangle backwards", t.rect == (200, 200, 300, 250), str(t.rect))
    # a click outside without dragging keeps the rectangle
    mouse(w, "press", logical(w, 300, 100))
    mouse(w, "release", logical(w, 300, 100))
    check("click outside keeps rectangle", t.rect == (200, 200, 300, 250))
    # Shift keeps proportions
    t.set_rect((100, 100, 300, 200))
    drag(w, handle_point(w, t.rect, "se"), logical(w, 500, 210), mods=M.ShiftModifier)
    ww, hh = cm.size(t.rect)
    check("shift keeps 2:1", abs(ww / hh - 2.0) < 0.02 and t.rect[:2] == (100, 100), str(t.rect))
    # Alt resizes around the centre
    t.set_rect((100, 100, 300, 200))
    drag(w, handle_point(w, t.rect, "e"), logical(w, 320, 150), mods=M.AltModifier)
    check("alt from centre", t.rect == (80, 100, 320, 200), str(t.rect))
    # keyboard
    t.set_rect((100, 100, 300, 200))
    w.view.setFocus()
    key(w, K.Key_Right)
    check("arrow 1 px", t.rect == (101, 100, 301, 200))
    key(w, K.Key_Down, M.ShiftModifier)
    check("shift+arrow 10 px", t.rect == (101, 110, 301, 210))
    t.active = "se"
    key(w, K.Key_Right, M.AltModifier)
    check("alt+right grows right edge", t.rect == (101, 110, 302, 210), str(t.rect))
    key(w, K.Key_Up, M.AltModifier | M.ShiftModifier)
    check("alt+shift+up moves bottom edge 10", t.rect == (101, 110, 302, 200), str(t.rect))
    key(w, K.Key_Tab)
    check("tab picks next handle", t.active == "s")
    key(w, K.Key_Tab)
    key(w, K.Key_Tab)
    check("tab cycles", t.active == "w", t.active)
    key(w, K.Key_Left, M.AltModifier)
    check("alt+left with west handle grows left", t.rect == (100, 110, 302, 200), str(t.rect))
    # undo of rectangle changes inside the crop tool (Ctrl+Z goes through the window)
    before = t.rect
    t.set_rect((1, 2, 3, 4))
    w.undo()
    check("ctrl+z restores rectangle", t.rect == before, str(t.rect))
    w.redo()
    check("ctrl+y re-applies rectangle", t.rect == (1, 2, 3, 4))
    w.undo()
    # typed numbers via the option bar
    sp = w.options.crop
    check("fields show rect", (sp["w"].value(), sp["h"].value(), sp["x"].value(), sp["y"].value()) == (202, 90, 100, 110))
    sp["w"].setValue(250)
    check("typed width", t.rect == (100, 110, 350, 200), str(t.rect))
    sp["x"].setValue(20)
    sp["y"].setValue(30)
    sp["h"].setValue(100)
    check("typed x y h", t.rect == (20, 30, 270, 130), str(t.rect))
    # aspect presets
    combo = sp["aspect"]
    i = [combo.itemText(k) for k in range(combo.count())].index("1:1")
    combo.setCurrentIndex(i)
    w.crop_aspect_chosen(i)
    ww, hh = cm.size(t.rect)
    check("aspect 1:1 applied", ww == hh, str(t.rect))
    sp["w"].setValue(160)
    check("typed width keeps 1:1", cm.size(t.rect) == (160, 160), str(t.rect))
    i = [combo.itemText(k) for k in range(combo.count())].index("16:9")
    w.crop_aspect_chosen(i)
    ww, hh = cm.size(t.rect)
    check("aspect 16:9", abs(ww / hh - 16 / 9) < 0.02, str(t.rect))
    w.crop_swap()
    ww, hh = cm.size(t.rect)
    check("swap to 9:16", abs(ww / hh - 9 / 16) < 0.02, str(t.rect))
    drag(w, handle_point(w, t.rect, "se"), logical(w, 590, 390))
    ww, hh = cm.size(t.rect)
    check("drag keeps 9:16", abs(ww / hh - 9 / 16) < max(1 / hh, 1 / ww) + 0.01, str(t.rect))
    i = [combo.itemText(k) for k in range(combo.count())].index("Original")
    w.crop_swap()
    w.crop_aspect_chosen(i)
    ww, hh = cm.size(t.rect)
    check("aspect original 3:2", abs(ww / hh - 1.5) < 0.02, str(t.rect))
    w.opts("crop")["custom"] = "5:4"
    t.set_aspect(cm.parse_aspect("5:4"))
    ww, hh = cm.size(t.rect)
    check("custom aspect 5:4", abs(ww / hh - 1.25) < 0.02, str(t.rect))
    w.crop_aspect_chosen(0)
    check("free again", t.aspect() is None)
    # zoom while cropping: wheel around the cursor keeps the picture point under it
    t.set_rect((100, 100, 300, 200))
    pos = logical(w, 150, 120)
    for _ in range(10):
        before = v.to_img(pos.x() * v.dpr(), pos.y() * v.dpr())
        wheel(w, pos, 120)
        after = v.to_img(pos.x() * v.dpr(), pos.y() * v.dpr())
    check("wheel zoom in", v.zoom > 6.0, str(v.zoom))
    check("wheel keeps point under cursor", abs(before[0] - after[0]) < 0.6 and abs(before[1] - after[1]) < 0.6,
          f"{before} {after}")
    check("rect unchanged by zoom", t.rect == (100, 100, 300, 200))
    # pixel-accurate handles at high zoom
    v.set_zoom(32.0, v.to_dev(100, 100))
    drag(w, handle_point(w, t.rect, "nw"), logical(w, 102.6, 101.2))
    check("1 px accuracy at 3200 %", t.rect == (103, 101, 300, 200), str(t.rect))
    hx = v.dev_x(103)
    check("handles on exact pixel edges", hx == round(v.ox + 103 * 32))
    # Space+drag pans, the rectangle stays
    ox = v.ox
    key_press = K.Key_Space
    from common import QApplication, QKeyEvent
    QApplication.sendEvent(v, QKeyEvent(QKeyEvent.Type.KeyPress, key_press, M.NoModifier, " "))
    drag(w, logical(w, 120, 120), logical(w, 115, 120))
    QApplication.sendEvent(v, QKeyEvent(QKeyEvent.Type.KeyRelease, key_press, M.NoModifier, " "))
    check("space+drag pans", v.ox != ox and t.rect == (103, 101, 300, 200), f"{v.ox} {ox}")
    ox = v.ox
    drag(w, logical(w, 120, 120), logical(w, 110, 120), btn=Qt.MouseButton.MiddleButton)
    check("middle drag pans", v.ox != ox and t.rect == (103, 101, 300, 200))
    # Esc leaves without cropping
    key(w, K.Key_Escape)
    check("esc leaves crop", w._tool_name != "crop" and w.doc.image.size() == img.size())
    # Enter applies exactly
    w.set_tool("crop")
    t.set_rect((37, 21, 337, 221))
    key(w, K.Key_Return)
    check("enter crops", w.doc.image.size().width() == 300 and w.doc.image.size().height() == 200)
    check("crop is an exact pixel copy", same(w.doc.image, img.copy(37, 21, 300, 200)))
    check("format kept", w.doc.image.format() == img.format())
    w.undo()
    check("undo crop restores exactly", same(w.doc.image, img))
    w.redo()
    check("redo crop exact", same(w.doc.image, img.copy(37, 21, 300, 200)))
    w.undo()
    # double-click inside applies
    w.set_tool("crop")
    t.set_rect((10, 10, 110, 60))
    v.fit()
    mouse(w, "press", logical(w, 50, 30))
    mouse(w, "release", logical(w, 50, 30))
    mouse(w, "double", logical(w, 50, 30))
    pump()
    check("double-click crops", same(w.doc.image, img.copy(10, 10, 100, 50)))
    w.undo()
    # crop starts from a selection
    w.set_tool("select")
    w.tool("select").set_rect(__import__("PyQt6.QtCore", fromlist=["QRect"]).QRect(5, 6, 70, 80))
    w.set_tool("crop")
    check("crop from selection", t.rect == (5, 6, 75, 86), str(t.rect))
    key(w, K.Key_Escape)
    # Ctrl+Shift+X crops to the selection right away
    w.set_tool("select")
    from PyQt6.QtCore import QRect
    w.tool("select").set_rect(QRect(100, 50, 64, 32))
    w.crop_to_selection()
    check("crop to selection", same(w.doc.image, img.copy(100, 50, 64, 32)))
    w.undo()
    check("undo crop to selection", same(w.doc.image, img))
    close(w)


def test_view_keeps_place():
    """Cropping a zoomed-in picture keeps the kept pixels where they were on screen."""
    img = noise(5000, 4000, seed=3)
    w = window(img)
    v = w.view
    v.set_zoom(2.0)
    w.set_tool("crop")
    t = w.tool("crop")
    vis = v.visible_img_rect()
    r = (vis.left() - 100, vis.top() - 100, vis.right() + 100, vis.bottom() + 100)
    t.set_rect(r)
    cx, cy = (vis.left() + vis.right()) // 2, (vis.top() + vis.bottom()) // 2
    before = v.to_dev(cx, cy)
    t.apply()
    pump()
    after = v.to_dev(cx - r[0], cy - r[1])
    check("kept pixels stay in place", abs(before[0] - after[0]) < 1 and abs(before[1] - after[1]) < 1,
          f"{before} {after}")
    close(w)


def test_snap_tool():
    """Edges snap to content edges found in the picture (and Ctrl turns it off)."""
    img = filled(800, 600, "#ffffff")
    paint_rect(img, 200, 150, 400, 300, "#3060c0")       # a 'window' in the screenshot
    w = window(img)
    w.set_tool("crop")
    t = w.tool("crop")
    for _ in range(100):
        pump(1)
        if 200 in t.targets_x:
            break
        time.sleep(0.01)
    check("content edges found", {200, 600} <= set(t.targets_x) and {150, 450} <= set(t.targets_y),
          f"{t.targets_x} {t.targets_y}")
    t.snap_on = True
    drag(w, handle_point(w, t.rect, "w"), logical(w, 203, 300))
    check("left edge snaps to content", t.rect[0] == 200, str(t.rect))
    drag(w, handle_point(w, t.rect, "w"), logical(w, 197, 300), mods=M.ControlModifier)
    check("ctrl drags freely", t.rect[0] == 197, str(t.rect))
    drag(w, handle_point(w, t.rect, "s"), logical(w, 300, 595))
    check("bottom snaps to picture border", t.rect[3] == 600, str(t.rect))
    t.set_rect((10, 10, 110, 110))
    drag(w, logical(w, 50, 50), logical(w, 50 + 185, 50 + 136))
    check("moving snaps an edge", t.rect[0] == 200 or t.rect[2] == 200 or t.rect[1] == 150 or t.rect[3] == 150,
          str(t.rect))
    close(w)


# ------------------------------------------------------------------ auto-crop
def test_autocrop():
    # exact black bars
    img = filled(400, 300, "#000000")
    paint_rect(img, 0, 40, 400, 220, "#808080")
    paint_rect(img, 100, 100, 50, 50, "#ff0000")
    check("trim black bars", fastops.trim_bounds(img, 0) == (0, 40, 400, 260))
    # near-uniform border (noise up to 10 per channel) and different colours per side
    img = filled(300, 200, "#ffffff")
    rnd = random.Random(5)
    for y in range(200):
        for x in range(300):
            if y < 20 or (x < 15 and y < 180):
                c = rnd.randint(0, 10)
                img.setPixelColor(x, y, QColor(c, c, c))          # dark noisy top / left
            elif y >= 180:
                img.setPixelColor(x, y, QColor(250, 250, 250))    # light bottom bar
    paint_rect(img, 15, 20, 285, 160, "#4080ff")
    check("tolerance 0 keeps noisy border", fastops.trim_bounds(img, 0)[:2] == (0, 0), str(fastops.trim_bounds(img, 0)))
    tb = fastops.trim_bounds(img, fastops.tol_to_channel(5))
    check("tolerance 5 % trims noise, per-side colours", tb == (15, 20, 300, 180), str(tb))
    check("tol percent -> channel", fastops.tol_to_channel(5) == 13 and fastops.tol_to_channel(100) == 255)
    # uniform picture: nothing to trim
    check("uniform picture", fastops.trim_bounds(filled(50, 50, "#123456"), 10) is None)
    # 1-px content at the edge is kept
    img = filled(100, 100, "#000000")
    img.setPixelColor(99, 50, QColor("#ffffff"))
    check("single pixel content kept", fastops.trim_bounds(img, 0) == (99, 50, 100, 51))
    # alpha: transparent border
    img = filled(80, 60, QColor(0, 0, 0, 0), F.Format_ARGB32)
    paint_rect(img, 10, 5, 30, 20, QColor(255, 0, 0, 128))
    check("transparent border", fastops.trim_bounds(img, 0) == (10, 5, 40, 25))
    # 64-bit pictures
    img16 = filled(60, 40, "#000000").convertToFormat(F.Format_RGBX64)
    paint_rect(img16, 5, 6, 10, 10, "#ffffff")
    check("trim 16-bit picture", fastops.trim_bounds(img16, 0) == (5, 6, 15, 16))
    # the action: undoable, exact
    img = noise(200, 150)
    big = filled(260, 190, "#000000")
    from document import blit
    blit(big, 30, 20, img)
    doc = D.Document(big)
    tb = autocrop_image(doc, 0)
    check("auto-crop action", tb == (30, 20, 230, 170) and same(doc.image, img), str(tb))
    doc.undo()
    check("auto-crop undo", same(doc.image, big))
    check("auto-crop nothing to do", autocrop_image(D.Document(noise(50, 50)), 0) is None)
    # Python fallback gives the same answers
    lib = fastops._lib
    fastops._lib = False
    try:
        check("python fallback trim", fastops.trim_bounds(big, 0) == (30, 20, 230, 170))
        m, bb = fastops.flood_mask(filled(20, 20, "#ffffff"), 3, 3, 0)
        check("python fallback flood", bb == (0, 0, 20, 20))
    finally:
        fastops._lib = lib
    check("C helper in use", fastops.have_c())


# ------------------------------------------------------------------ lossless
def test_lossless():
    for fmt, name in ((F.Format_RGB32, "rgb32"), (F.Format_ARGB32, "argb32"), (F.Format_RGBA64, "rgba64"),
                      (F.Format_RGBX64, "rgbx64")):
        img = noise(321, 207, fmt, seed=11)
        doc = D.Document(img)
        crop_image(doc, (13, 7, 300, 199))
        exp = img.copy(13, 7, 287, 192)
        check(f"crop exact {name}", doc.image == exp and doc.image.format() == fmt)
        path = os.path.join(SANDBOX, f"lossless-{name}.png")
        D.save_image(doc.image, path, "png")
        back, _f = D.load_image(path)
        if fmt in (F.Format_RGBA64, F.Format_RGBX64):
            check(f"16-bit kept {name}", back.depth() == 64, str(back.format()))
            check(f"png round trip {name}", back.convertToFormat(fmt) == exp)
        else:
            check(f"png round trip {name}", back.convertToFormat(fmt) == exp)
    # semi-transparent pixels survive exactly (no premultiply round trip)
    img = QImage(64, 64, F.Format_ARGB32)
    for y in range(64):
        for x in range(64):
            img.setPixel(x, y, (((x * 4) & 255) << 24) | (((y * 37) & 255) << 16) | (((x * 91) & 255) << 8) | ((x + y) & 255))
    doc = D.Document(img)
    crop_image(doc, (1, 1, 63, 63))
    check("alpha pixels exact", doc.image == img.copy(1, 1, 62, 62))
    doc.undo()
    check("alpha undo exact", doc.image == img)


def main():
    t0 = time.perf_counter()
    test_math()
    test_tool()
    test_view_keeps_place()
    test_snap_tool()
    test_autocrop()
    test_lossless()
    print(f"({time.perf_counter() - t0:.1f} s)")
    return summary("crop")


if __name__ == "__main__":
    from common import leave
    leave(main())
