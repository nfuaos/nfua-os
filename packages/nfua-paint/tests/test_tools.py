"""Tools, undo/redo, image operations, clipboard, files (every format, EXIF orientation,
atomic saves)."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (SANDBOX, F, D, QColor, QImage, Qt, QPointF, app, check, close, drag, fastops, filled,  # noqa: E402
                    key, logical, mouse, noise, paint_rect, pump, same, summary, window)

from PyQt6.QtCore import QMimeData, QRect  # noqa: E402
from PyQt6.QtGui import QGuiApplication  # noqa: E402

import ops  # noqa: E402

K = Qt.Key
M = Qt.KeyboardModifier


def diff_rect(a, b):
    """Bounding rect of differing pixels (via scanning rows of ARGB32)."""
    a = a.convertToFormat(F.Format_ARGB32)
    b = b.convertToFormat(F.Format_ARGB32)
    r = QRect()
    for y in range(a.height()):
        ra = a.constScanLine(y)
        rb = b.constScanLine(y)
        ra.setsize(a.width() * 4)
        rb.setsize(b.width() * 4)
        if bytes(ra) != bytes(rb):
            xs = [x for x in range(a.width()) if a.pixel(x, y) != b.pixel(x, y)]
            r = r.united(QRect(xs[0], y, xs[-1] - xs[0] + 1, 1))
    return r


def test_freehand():
    base = filled(400, 300, "#ffffff")
    w = window(base.copy())
    w.set_tool("pencil")
    w.opts("pencil")["size"] = 1
    drag(w, logical(w, 10.5, 10.5), logical(w, 100.5, 10.5))
    img = w.doc.image
    check("pencil draws 1 px line", img.pixelColor(50, 10) == QColor("#000000") and img.pixelColor(50, 11) == QColor("#ffffff")
          and img.pixelColor(50, 9) == QColor("#ffffff"))
    check("pencil one undo step", w.doc.undo_name() == "Pencil")
    w.undo()
    check("pencil undo exact", same(w.doc.image, base))
    w.redo()
    check("pencil redo", w.doc.image.pixelColor(50, 10) == QColor("#000000"))
    w.undo()
    # brush right button = colour 2
    w.set_color(2, QColor("#ff0000"))
    w.set_tool("brush")
    w.opts("brush")["size"] = 9
    drag(w, logical(w, 50, 100), logical(w, 150, 100), btn=Qt.MouseButton.RightButton)
    check("brush colour 2 with right button", w.doc.image.pixelColor(100, 100) == QColor("#ff0000"))
    w.undo()
    # highlighter never darkens where one stroke crosses itself
    w.set_color(1, QColor("#ffff00"))
    w.set_tool("highlighter")
    w.opts("highlighter")["size"] = 12
    a, b, c = logical(w, 50, 200), logical(w, 250, 200), logical(w, 150, 150)
    mouse(w, "press", a)
    for p in (b, c, logical(w, 150, 260)):
        for i in range(1, 9):
            mouse(w, "move", QPointF(a.x() + (p.x() - a.x()) * i / 8, a.y() + (p.y() - a.y()) * i / 8))
        a = p
    mouse(w, "release", a)
    img = w.doc.image
    cross, plain = img.pixelColor(150, 200), img.pixelColor(80, 200)
    check("highlighter uniform where it crosses itself", cross == plain, f"{cross.name()} {plain.name()}")
    check("highlighter multiplies (yellow on white)", plain == QColor("#ffff00"))
    # a second stroke over the first does darken (like a real marker)... on yellow, yellow stays yellow:
    w.undo()
    # eraser paints colour 2
    w.set_color(1, QColor("#000000"))
    w.set_color(2, QColor("#00ff00"))
    w.set_tool("eraser")
    drag(w, logical(w, 20, 20), logical(w, 60, 20))
    check("eraser paints white, not colour 2", w.doc.image.pixelColor(40, 20) == QColor("#ffffff"))
    w.undo()
    # eraser over a red area with colour 2 = maroon: pure white
    w.set_color(2, QColor("#800000"))
    w.set_color(1, QColor("#ff0000"))
    w.set_tool("brush")
    drag(w, logical(w, 20, 20), logical(w, 60, 20))
    check("red stroke is red", w.doc.image.pixelColor(40, 20) == QColor("#ff0000"))
    w.set_tool("eraser")
    drag(w, logical(w, 20, 20), logical(w, 60, 20))
    px = w.doc.image.pixelColor(40, 20)
    check("eraser over red with colour 2 maroon leaves pure white", px == QColor(255, 255, 255, 255), px.name())
    w.undo()
    w.undo()
    # the eraser with the RIGHT button also erases to white (colour 1 red, colour 2 maroon)
    w.set_tool("brush")
    drag(w, logical(w, 20, 20), logical(w, 60, 20))
    w.set_tool("eraser")
    drag(w, logical(w, 20, 20), logical(w, 60, 20), btn=Qt.MouseButton.RightButton)
    px = w.doc.image.pixelColor(40, 20)
    check("right-button eraser also leaves pure white", px == QColor(255, 255, 255, 255), px.name())
    w.undo()
    w.undo()
    # right button of a pencil still draws colour 2 (maroon)
    w.set_tool("pencil")
    drag(w, logical(w, 20, 30), logical(w, 60, 30), btn=Qt.MouseButton.RightButton)
    check("right-button drawing still uses colour 2", w.doc.image.pixelColor(40, 30) == QColor("#800000"),
          w.doc.image.pixelColor(40, 30).name())
    w.undo()
    w.set_color(2, QColor("#00ff00"))
    check("all undone", same(w.doc.image, base))
    close(w)


def test_shapes():
    base = filled(400, 300, "#ffffff")
    w = window(base.copy())
    w.set_color(1, QColor("#000000"))
    w.set_color(2, QColor("#ff0000"))
    w.set_tool("rect")
    o = w.opts("rect")
    o.update(size=1, mode="outline", smooth=False)
    drag(w, logical(w, 10.5, 10.5), logical(w, 50.5, 30.5))
    img = w.doc.image
    check("rect outline corners", img.pixelColor(10, 10) == QColor("#000000") and img.pixelColor(50, 30) == QColor("#000000")
          and img.pixelColor(30, 20) == QColor("#ffffff"))
    check("rect exact extent", diff_rect(img, base) == QRect(10, 10, 41, 21), str(diff_rect(img, base)))
    w.undo()
    o.update(mode="both")
    drag(w, logical(w, 10.5, 10.5), logical(w, 50.5, 30.5))
    check("rect outline + fill colour 2", w.doc.image.pixelColor(30, 20) == QColor("#ff0000"))
    w.undo()
    # Shift: square
    o.update(mode="fill")
    drag(w, logical(w, 100.5, 100.5), logical(w, 160.5, 130.5), mods=M.ShiftModifier)
    r = diff_rect(w.doc.image, base)
    check("shift makes a square", r.width() == r.height(), str(r))
    w.undo()
    # ellipse inside its box
    w.set_tool("ellipse")
    w.opts("ellipse").update(size=2, mode="outline", smooth=True)
    drag(w, logical(w, 100.5, 100.5), logical(w, 200.5, 150.5))
    r = diff_rect(w.doc.image, base)
    check("ellipse within its box", QRect(98, 98, 106, 56).contains(r), str(r))
    w.undo()
    # line with Shift snaps to 45 degrees
    w.set_tool("line")
    w.opts("line").update(size=1, smooth=False)
    drag(w, logical(w, 20.5, 200.5), logical(w, 120.5, 205.5), mods=M.ShiftModifier)
    r = diff_rect(w.doc.image, base)
    check("shift line horizontal", r.height() == 1 and r.width() >= 100, str(r))
    w.undo()
    # arrow draws a head at the end
    w.set_tool("arrow")
    w.opts("arrow").update(size=4, smooth=True)
    drag(w, logical(w, 20, 250), logical(w, 220, 250))
    img = w.doc.image
    check("arrow head wider than the stem", img.pixelColor(210, 254) != QColor("#ffffff")
          and img.pixelColor(100, 254) == QColor("#ffffff"))
    w.undo()
    # Esc during a drag drops the shape
    w.set_tool("rect")
    mouse(w, "press", logical(w, 10, 10))
    mouse(w, "move", logical(w, 50, 50))
    key(w, K.Key_Escape)
    mouse(w, "release", logical(w, 50, 50))
    check("esc cancels a shape", same(w.doc.image, base))
    close(w)


def test_fill_picker_text():
    base = filled(200, 100, "#ffffff")
    paint_rect(base, 50, 0, 2, 100, "#000000")           # a wall
    paint_rect(base, 10, 10, 5, 5, "#fafafa")            # near-white specks
    w = window(base.copy())
    w.set_color(1, QColor("#0000ff"))
    w.set_tool("fill")
    w.opts("fill")["tol"] = 0
    mouse(w, "press", logical(w, 5, 50))
    mouse(w, "release", logical(w, 5, 50))
    img = w.doc.image
    check("fill stops at the wall", img.pixelColor(49, 50) == QColor("#0000ff") and img.pixelColor(60, 50) == QColor("#ffffff"))
    check("tolerance 0 skips near-white", img.pixelColor(12, 12) == QColor("#fafafa"))
    w.undo()
    w.opts("fill")["tol"] = 5
    mouse(w, "press", logical(w, 5, 50))
    mouse(w, "release", logical(w, 5, 50))
    check("tolerance 5 % takes near-white", w.doc.image.pixelColor(12, 12) == QColor("#0000ff"))
    w.undo()
    # picker
    w.set_tool("brush")
    w.set_tool("picker")
    mouse(w, "press", logical(w, 51, 50))
    mouse(w, "release", logical(w, 51, 50))
    check("picker sets colour 1", w.color1 == QColor("#000000"))
    check("picker returns to previous tool", w._tool_name == "brush")
    w.set_tool("picker")
    mouse(w, "press", logical(w, 12, 12), btn=Qt.MouseButton.RightButton)
    check("picker right = colour 2", w.color2 == QColor("#fafafa"))
    # text
    w.set_color(1, QColor("#000000"))
    w.set_tool("text")
    w.opts("text").update(size=20, smooth=True, opaque=False)
    mouse(w, "press", logical(w, 100, 40))
    mouse(w, "release", logical(w, 100, 40))
    for ch in "Hi P":                    # P is a tool shortcut: must be typed, not switch tools
        key(w, getattr(K, "Key_" + ("Space" if ch == " " else ch.upper())), text=ch)
    t = w.tool("text")
    check("text typed (shortcut letters too)", t.text == "Hi P" and w._tool_name == "text", repr(t.text))
    key(w, K.Key_Backspace)
    key(w, K.Key_Return, M.ControlModifier)
    check("text placed", w.doc.undo_name() == "Text" and not same(w.doc.image, base))
    w.undo()
    mouse(w, "press", logical(w, 100, 40))
    key(w, K.Key_A, text="a")
    key(w, K.Key_Escape)
    check("esc drops text", same(w.doc.image, base) and not t.editing())
    close(w)


def test_selection_clipboard():
    base = noise(300, 200, seed=4)
    w = window(base.copy())
    w.set_color(2, QColor("#ffffff"))
    w.set_tool("select")
    drag(w, logical(w, 10, 10), logical(w, 60, 40))
    sel = w.tool("select")
    check("rect selection", sel.selection_rect() == QRect(10, 10, 50, 30), str(sel.selection_rect()))
    # move it
    drag(w, logical(w, 20, 20), logical(w, 120, 70))
    check("selection floats", sel.float is not None and sel.selection_rect() == QRect(110, 60, 50, 30))
    sel.stamp()
    img = w.doc.image
    check("moved pixels exact", img.copy(110, 60, 50, 30) == base.copy(10, 10, 50, 30))
    check("hole filled with colour 2", img.pixelColor(15, 15) == QColor("#ffffff"))
    check("one undo step for the move", w.doc.undo_name() == "Move selection")
    w.undo()
    check("move undone exactly", same(w.doc.image, base))
    # ctrl+drag copies
    sel.set_rect(QRect(10, 10, 50, 30))
    drag(w, logical(w, 20, 20), logical(w, 220, 120), mods=M.ControlModifier)
    sel.stamp()
    check("ctrl+drag leaves the original", w.doc.image.copy(10, 10, 50, 30) == base.copy(10, 10, 50, 30)
          and w.doc.image.copy(210, 110, 50, 30) == base.copy(10, 10, 50, 30))
    w.undo()
    # arrows nudge, Enter places
    sel.set_rect(QRect(10, 10, 50, 30))
    w.view.setFocus()
    key(w, K.Key_Right)
    key(w, K.Key_Down, M.ShiftModifier)
    check("arrows nudge the selection", sel.selection_rect() == QRect(11, 20, 50, 30))
    key(w, K.Key_Return)
    check("enter places", sel.float is None and w.doc.image.copy(11, 20, 50, 30) == base.copy(10, 10, 50, 30))
    w.undo()
    # Ctrl+Z while floating puts it back
    sel.set_rect(QRect(10, 10, 50, 30))
    key(w, K.Key_Left)
    w.undo()
    check("undo while floating restores", same(w.doc.image, base) and sel.float is None)
    # delete
    sel.set_rect(QRect(5, 5, 10, 10))
    w.delete()
    w.set_color(2, QColor("#800000"))
    sel.set_rect(QRect(5, 5, 10, 10))
    w.delete()
    check("delete clears to white even with colour 2 maroon", w.doc.image.pixelColor(9, 9) == QColor(255, 255, 255, 255))
    w.undo()
    w.set_color(2, QColor("#ffffff"))
    sel.set_rect(QRect(5, 5, 10, 10))
    w.delete()
    check("delete clears to white", w.doc.image.pixelColor(9, 9) == QColor("#ffffff") and w.doc.undo_name() == "Delete")
    w.undo()
    # copy / paste through the real clipboard
    sel.set_rect(QRect(30, 40, 64, 48))
    w.copy()
    got = QGuiApplication.clipboard().image()
    check("copy puts the selection on the clipboard", got.convertToFormat(F.Format_RGB32) == base.copy(30, 40, 64, 48))
    sel.clear()
    w.paste()
    check("paste floats a piece", sel.float is not None and sel.float.size() == got.size())
    drag(w, logical(w, sel.fpos.x() + 5, sel.fpos.y() + 5), logical(w, 205, 105))
    sel.stamp()
    r = sel.selection_rect()
    check("pasted pixels exact", w.doc.image.copy(r) == base.copy(30, 40, 64, 48), str(r))
    w.undo()
    check("paste undone", same(w.doc.image, base))
    # copy without a selection = whole picture
    sel.clear()
    w.copy()
    check("copy without selection = whole picture", QGuiApplication.clipboard().image().convertToFormat(F.Format_RGB32) == base)
    # free-form selection: only pixels inside the outline move
    w.set_tool("free")
    pts = [(50, 50), (150, 50), (100, 150)]
    mouse(w, "press", logical(w, *pts[0]))
    for p in pts[1:] + [pts[0]]:
        for i in range(1, 11):
            q0 = pts[pts.index(p) - 1]
            mouse(w, "move", logical(w, q0[0] + (p[0] - q0[0]) * i / 10, q0[1] + (p[1] - q0[1]) * i / 10))
    mouse(w, "release", logical(w, *pts[0]))
    check("free-form selection", sel.path is not None and sel.selection_rect().contains(QRect(55, 55, 90, 40)),
          str(sel.selection_rect()))
    piece = sel.pixels()
    check("free-form piece transparent outside", piece.pixelColor(2, piece.height() - 3).alpha() == 0
          and piece.pixelColor(piece.width() // 2, 10).alpha() == 255)
    sel.clear()
    # select all + crop to selection = no-op crop; select all then Ctrl+X
    w.select_all()
    check("select all", sel.selection_rect() == QRect(0, 0, 300, 200))
    sel.clear()
    close(w)


def test_paste_new_canvas():
    w = window(filled(800, 600, "#ffffff"))
    w.doc.untouched = True
    clip = noise(123, 77, seed=9)
    md = QMimeData()
    md.setImageData(clip)
    QGuiApplication.clipboard().setMimeData(md)
    w.paste()
    check("ctrl+v on a new canvas = new picture of that size", same(w.doc.image, clip))
    w.paste()
    check("second paste floats", w.tool("select").float is not None)
    w.tool("select").cancel()
    big = noise(1000, 900, seed=2)
    md = QMimeData()
    md.setImageData(big)
    QGuiApplication.clipboard().setMimeData(md)
    import ui
    orig = ui.ask
    ui.ask = lambda *a, **k: 0                      # "Yes"
    try:
        w.paste()
    finally:
        ui.ask = orig
    w.tool("select").stamp()
    check("bigger paste enlarges the canvas", w.doc.image.size() == big.size() and w.doc.image == big)
    close(w)


def test_ops():
    img = noise(97, 61, seed=8)
    check("rotate 4x identical", ops.rotate(ops.rotate(ops.rotate(ops.rotate(img, 90), 90), 90), 90) == img)
    check("rotate 90 size", ops.rotate(img, 90).size().width() == 61)
    r = ops.rotate(img, 90)
    check("rotate 90 exact pixel", r.pixel(60, 0) == img.pixel(0, 0))
    check("rotate 180 then 180", ops.rotate(ops.rotate(img, 180), 180) == img)
    check("flip twice", ops.flip(ops.flip(img, True), True) == img and ops.flip(ops.flip(img, False), False) == img)
    check("flip h exact", ops.flip(img, True).pixel(96, 0) == img.pixel(0, 0))
    check("resize", ops.resize(img, 194, 122).size().width() == 194)
    check("resize nearest x2 exact", ops.resize(img, 194, 122, smooth=False).pixel(3, 3) == img.pixel(1, 1))
    c = ops.canvas_size(img, 120, 80, 2, 2, QColor("#ff0000"))
    check("canvas size anchor bottom-right", c.copy(23, 19, 97, 61) == img and c.pixelColor(0, 0) == QColor("#ff0000"))
    c = ops.canvas_size(img, 50, 30, 1, 1, QColor("#ff0000"))
    check("canvas shrink centred", c == img.copy(23, 15, 50, 30))
    s = ops.skew(img, 20, 0, QColor("#ffffff"))
    check("skew grows the canvas", s.width() > img.width() and s.height() == img.height(), str(s.size()))
    check("invert twice", ops.invert(ops.invert(img)) == img)
    # through the window: undo/redo
    w = window(img.copy())
    w.rotate(90)
    w.flip(True)
    w.undo()
    w.undo()
    check("op undo exact", same(w.doc.image, img))
    w.redo()
    w.redo()
    check("op redo exact", same(w.doc.image, ops.flip(ops.rotate(img, 90), True)))
    # blur / pixelate only touch their rectangle
    from tools import apply_region_effect
    base = noise(200, 150, seed=6)
    w2 = window(base.copy())
    apply_region_effect(w2.doc, "blur", QRect(50, 40, 60, 30), 6)
    r = diff_rect(w2.doc.image, base)
    check("blur stays inside its rectangle", QRect(50, 40, 60, 30).contains(r) and r.width() > 50, str(r))
    w2.undo()
    apply_region_effect(w2.doc, "pixelate", QRect(48, 40, 64, 32), 8)
    img2 = w2.doc.image
    check("pixelate stays inside", QRect(48, 40, 64, 32).contains(diff_rect(img2, base)))
    check("pixelate makes blocks", img2.pixel(48, 40) == img2.pixel(55, 47) and img2.pixel(56, 40) == img2.pixel(63, 47))
    w2.undo()
    check("effects undone", same(w2.doc.image, base))
    # blur via the tool
    w2.set_tool("pixelate")
    drag(w2, logical(w2, 10, 10), logical(w2, 50, 50))
    check("pixelate tool", w2.doc.undo_name() == "Pixelate")
    close(w2)
    close(w)


def test_size_limits():
    """G14: Resize and Skew / Canvas size hold the new picture to MAX_SIDE a side and to
    max_pixels() (a share of the RAM); a typo like 100000 % was an out-of-memory kill before."""
    import dialogs
    from PyQt6.QtWidgets import QDialogButtonBox
    OK = QDialogButtonBox.StandardButton.Ok
    check("limit: 64 GB of RAM -> 256 MP", dialogs.max_pixels(4, 64 << 30) == dialogs.HARD_PIXELS)
    check("limit: 4 GB -> 128 MP at 8 bit, 64 MP at 16 bit",
          dialogs.max_pixels(4, 4 << 30) == 128 << 20 and dialogs.max_pixels(8, 4 << 30) == 64 << 20)
    d = dialogs.ResizeDialog(None, 3840, 2160, limit=dialogs.HARD_PIXELS)
    d.sw.setValue(100000)
    w, h = d.size_px()
    check("100000 % is clamped to the side limit", w <= dialogs.MAX_SIDE and h <= dialogs.MAX_SIDE, (w, h))
    check("and the percentage box tops out there", d.sw.maximum() == dialogs.MAX_SIDE * 100 // 3840, d.sw.maximum())
    d.sw.setValue(d.sw.maximum())          # 32767 x 18430 = 604 MP > 256 MP
    check("above the pixel limit OK is greyed and the reason shows",
          not d.buttons.button(OK).isEnabled() and "megapixels" in d.result_label.text(), d.result_label.text())
    d.accept()
    check("and accept() does not close it", d.result() != d.DialogCode.Accepted)
    d.sw.setValue(400)                     # 15360 x 8640 = 133 MP
    check("400 % of 4K fits: OK", d.buttons.button(OK).isEnabled() and d.refusal() is None, d.result_label.text())
    d.kh.setValue(80)                      # skew grows it: 15360 + 8640 * tan(80 deg) = 64 k px wide
    check("a skew that grows it past the limit greys OK too", not d.buttons.button(OK).isEnabled(), d.result_label.text())
    d.kh.setValue(0)
    d.px.setChecked(True)
    d.keep.setChecked(False)
    d.sw.setValue(10 ** 9)
    check("pixels: a side tops out at the limit", d.sw.value() == dialogs.MAX_SIDE, d.sw.value())
    d.sw.setValue(100)
    d.sh.setValue(100)
    check("shrinking is always allowed", d.buttons.button(OK).isEnabled())
    d.deleteLater()
    big = dialogs.ResizeDialog(None, 40000, 100, limit=dialogs.HARD_PIXELS)
    check("a picture already above the side limit opens at 100 % and may shrink",
          big.size_px() == (40000, 100) and big.refusal() is None and big.sw.maximum() >= 100)
    big.deleteLater()
    c = dialogs.CanvasDialog(None, 1000, 1000, False, limit=10 ** 6 * 4)
    c.sw.setValue(10 ** 9)
    check("Canvas size: a side tops out at the limit", c.sw.value() == dialogs.MAX_SIDE, c.sw.value())
    check("Canvas size above the pixel limit: OK greyed", not c.buttons.button(OK).isEnabled() and c.refusal(), c.refusal())
    c.sw.setValue(2000)
    check("Canvas size 2000 x 1000 within 4 MP: OK", c.buttons.button(OK).isEnabled())
    c.deleteLater()


def test_undo_budget():
    old = D.UNDO_BYTES
    D.UNDO_BYTES = 3 * 400 * 300 * 4
    try:
        doc = D.Document(noise(400, 300))
        for i in range(6):
            doc.apply(f"invert {i}", ops.invert)
        check("history trimmed to the budget", len(doc.undo_stack) <= 3 and doc.history_bytes() <= D.UNDO_BYTES)
        check("saved state lost -> modified", doc.modified)
        n = 0
        while doc.undo():
            n += 1
        check("undo stops at the oldest kept", n == len(doc.undo_stack))
    finally:
        D.UNDO_BYTES = old


# ------------------------------------------------------------------ files
def test_formats():
    img = noise(120, 80, seed=12)
    alpha = noise(120, 80, F.Format_ARGB32, seed=13)
    for fmt in ("png", "bmp", "tiff", "webp", "jpeg"):
        for name, src in (("opaque", img), ("alpha", alpha)):
            path = os.path.join(SANDBOX, f"fmt-{name}.{D.SAVE_FORMATS[fmt][0][0][1:]}")
            q = 100 if fmt == "webp" else 95
            n = D.save_image(src, path, fmt, q)
            back, bf = D.load_image(path)
            check(f"{fmt} {name} saved + detected", n > 0 and bf == fmt and back.size() == src.size(), f"{bf}")
            if fmt in ("png", "tiff") or (fmt == "bmp" and name == "opaque") or (fmt == "webp"):
                exp = src
                got = back.convertToFormat(src.format())
                if fmt == "webp" and name == "alpha":
                    got = back.convertToFormat(F.Format_ARGB32)
                    # lossless WebP may change the colour of fully transparent pixels: compare visible ones
                    exp = src.convertToFormat(F.Format_ARGB32_Premultiplied)
                    got = got.convertToFormat(F.Format_ARGB32_Premultiplied)
                check(f"{fmt} {name} exact", got == exp)
            elif fmt == "jpeg":
                g = back.convertToFormat(F.Format_RGB32)
                check(f"jpeg {name} opaque", not back.hasAlphaChannel())
                if name == "opaque":
                    flat = paint_rect(filled(64, 64, "#000000"), 0, 0, 32, 64, "#ffffff")
                    D.save_image(flat, path, "jpeg", 95)
                    b2, _f = D.load_image(path)
                    check("jpeg close", abs(b2.pixelColor(10, 10).red() - 255) <= 3 and b2.pixelColor(50, 10).red() <= 3)
                del g
    # jpeg alpha is flattened on white
    t = filled(10, 10, QColor(0, 0, 0, 0), F.Format_ARGB32)
    path = os.path.join(SANDBOX, "transparent.jpg")
    D.save_image(t, path, "jpeg", 95)
    check("jpeg transparent -> white", D.load_image(path)[0].pixelColor(5, 5).lightness() > 250)
    # GIF (first frame), AVIF / HEIC when Qt can
    from PIL import Image
    gpath = os.path.join(SANDBOX, "anim.gif")
    frames = [Image.new("RGB", (30, 20), c) for c in ((255, 0, 0), (0, 255, 0))]
    frames[0].save(gpath, save_all=True, append_images=frames[1:], duration=100, loop=0)
    g, gf = D.load_image(gpath)
    check("gif first frame", gf == "gif" and g.pixelColor(5, 5) == QColor("#ff0000"))
    from PyQt6.QtGui import QImageWriter
    for fmt in ("avif", "heic"):
        p = os.path.join(SANDBOX, "x." + fmt)
        wr = QImageWriter(p, fmt.encode())
        ok = wr.write(filled(40, 30, "#2060a0"))
        if ok:
            im, f2 = D.load_image(p)
            check(f"{fmt} opens", im.size().width() == 40 and abs(im.pixelColor(20, 15).blue() - 0xa0) < 12, f2)
        else:
            print(f"note: Qt cannot write {fmt} here ({wr.errorString()}), open not tested")
    # broken file
    bad = os.path.join(SANDBOX, "broken.png")
    with open(bad, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\nnot really")
    try:
        D.load_image(bad)
        check("broken file raises", False)
    except D.LoadError:
        check("broken file raises", True)


def test_exif():
    from PIL import Image
    # 40x20 picture, left half red; stored rotated so that orientation 6 (rotate 90 CW) shows it upright
    up = Image.new("RGB", (40, 20), (0, 0, 255))
    up.paste((255, 0, 0), (0, 0, 20, 20))
    stored = up.transpose(Image.Transpose.ROTATE_90)          # what a device would store (20x40)
    exif = Image.Exif()
    exif[0x0112] = 6
    path = os.path.join(SANDBOX, "exif6.jpg")
    stored.save(path, "JPEG", quality=95, exif=exif.tobytes())
    img, fmt = D.load_image(path)
    check("exif orientation applied (size)", img.width() == 40 and img.height() == 20, f"{img.width()}x{img.height()}")
    check("exif orientation applied (pixels)", img.pixelColor(5, 10).red() > 200 and img.pixelColor(35, 10).blue() > 200)
    # saving writes upright pixels with no orientation tag
    out = os.path.join(SANDBOX, "exif6-saved.jpg")
    D.save_image(img, out, "jpeg", 95)
    back = Image.open(out)
    check("saved upright, no orientation tag", back.size == (40, 20) and back.getexif().get(0x0112, 1) == 1)
    for o in (2, 3, 4, 5, 7, 8):
        exif[0x0112] = o
        p = os.path.join(SANDBOX, f"exif{o}.jpg")
        Image.new("RGB", (30, 10), (9, 9, 9)).save(p, "JPEG", exif=exif.tobytes())
        im, _f = D.load_image(p)
        exp = (10, 30) if o in (5, 6, 7, 8) else (30, 10)
        check(f"exif orientation {o}", (im.width(), im.height()) == exp)


def test_atomic_save():
    path = os.path.join(SANDBOX, "atomic.png")
    D.save_image(filled(10, 10, "#ff0000"), path, "png")
    os.chmod(path, 0o640)
    before = open(path, "rb").read()
    real_replace = os.replace

    def boom(a, b):
        raise OSError(28, "No space left on device (simulated)")
    os.replace = boom
    try:
        try:
            D.save_image(filled(10, 10, "#00ff00"), path, "png")
            check("failed save raises", False)
        except OSError:
            check("failed save raises", True)
    finally:
        os.replace = real_replace
    check("failed save keeps the original", open(path, "rb").read() == before)
    check("no temp files left", not [f for f in os.listdir(SANDBOX) if f.endswith(".paint-tmp")])
    D.save_image(filled(10, 10, "#00ff00"), path, "png")
    check("save keeps the mode", (os.stat(path).st_mode & 0o777) == 0o640)
    # through a symlink
    link = os.path.join(SANDBOX, "link.png")
    os.symlink(path, link)
    D.save_image(filled(10, 10, "#0000ff"), link, "png")
    check("save writes through symlinks", os.path.islink(link) and D.load_image(path)[0].pixelColor(1, 1) == QColor("#0000ff"))
    # read-only folder: error, nothing changed
    ro = os.path.join(SANDBOX, "ro")
    os.makedirs(ro)
    p2 = os.path.join(ro, "x.png")
    D.save_image(filled(4, 4, "#ffffff"), p2, "png")
    os.chmod(ro, 0o500)
    try:
        D.save_image(filled(4, 4, "#000000"), p2, "png")
        check("read-only folder refused", False)
    except OSError:
        check("read-only folder refused", True)
    finally:
        os.chmod(ro, 0o700)
    check("read-only folder file intact", D.load_image(p2)[0].pixelColor(1, 1) == QColor("#ffffff"))


def test_window_files():
    """Save keeps the format; Save on a GIF goes to Save as; unsaved-changes prompt."""
    src = os.path.join(SANDBOX, "keep.jpg")
    D.save_image(noise(64, 48, seed=3), src, "jpeg", 90)
    w = window()
    check("open", w.open_path(src, ask=False) and w.doc.fmt == "jpeg")
    w.rotate(90)
    check("title shows unsaved", w.windowTitle().startswith("*keep.jpg"))
    check("save keeps jpeg", w.save() and D.load_image(src)[1] == "jpeg" and D.load_image(src)[0].width() == 48)
    check("saved -> title clean", not w.windowTitle().startswith("*"))
    # unsaved prompt: answer Cancel -> close refused
    w.rotate(90)
    import ui
    orig = ui.ask
    asked = []
    ui.ask = lambda parent, title, text, buttons=("OK",), **k: asked.append((text, buttons)) or 2   # Cancel
    try:
        check("cancel keeps the picture", w.maybe_save() is False)
        check("prompt text and buttons", asked and asked[0][0] == "Do you want to save changes to keep.jpg?"
              and asked[0][1] == ("&Save", "Do&n't Save", "Cancel"), str(asked))
    finally:
        ui.ask = orig
    w.doc.mark_saved()
    # opening a gif then Save -> save as (no gif writer): simulate by checking the decision
    gif = os.path.join(SANDBOX, "anim.gif")
    w.open_path(gif, ask=False)
    called = []
    w.save_as = lambda: called.append(1) or False
    w.save()
    check("save on gif asks for a new name", called == [1])
    close(w)


def test_ask_dialog():
    """The message dialog: Enter = focused button, Tab moves, letters, Esc = last button."""
    import ui
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication, QDialog

    def run(keys):
        def press():
            dlg = [d for d in QApplication.topLevelWidgets() if isinstance(d, QDialog) and d.isVisible()][0]
            for k, text in keys:
                target = QApplication.focusWidget() or dlg
                from PyQt6.QtTest import QTest
                QTest.keyClick(target, k, Qt.KeyboardModifier.NoModifier)
        QTimer.singleShot(150, press)
        return ui.ask(None, "Paint", "Do you want to save changes to Untitled?", ("&Save", "Do&n't Save", "Cancel"))
    check("ask: Enter = Save (default)", run([(K.Key_Return, "")]) == 0)
    check("ask: Tab + Enter = Don't Save", run([(K.Key_Tab, ""), (K.Key_Return, "")]) == 1)
    check("ask: N = Don't Save", run([(K.Key_N, "n")]) == 1)
    check("ask: S = Save", run([(K.Key_S, "s")]) == 0)
    check("ask: Esc = Cancel", run([(K.Key_Escape, "")]) == 2)


def test_open_never_enlarges():
    """The automatic fit on open never goes above 100 %, also when the window manager
    maximizes the window after the first layout (xfwm4 does that); Ctrl+0 may enlarge."""
    w = window(noise(3000, 2000, seed=41), size=(1000, 700))
    v = w.view
    check("small window: picture fitted below 100 %", v.zoom < 1.0, v.zoom)
    w.resize(4400, 2800)
    pump(3)
    check("window maximized later: stays at 100 %, not enlarged", abs(v.zoom - 1.0) < 1e-9, v.zoom)
    w.resize(1000, 700)
    pump(3)
    check("window made small again: fits again", v.zoom < 1.0, v.zoom)
    w.resize(4400, 2800)
    pump(3)
    v.fit()
    check("Ctrl+0 (Fit to window) may enlarge", v.zoom >= 2.0, v.zoom)
    w.resize(4600, 3000)
    pump(3)
    check("after Ctrl+0 a bigger window keeps filling it", v.zoom >= 2.0, v.zoom)
    close(w)


def test_finish_key():
    """Ctrl+Enter: save (format kept) + copy picture and file URL + close; untitled
    pictures go to the screenshots folder; a pending crop is applied first."""
    import paint
    from PyQt6.QtGui import QKeyEvent
    from PyQt6.QtWidgets import QApplication
    paint.SHOT_DIR = os.path.join(SANDBOX, "shots")
    src = os.path.join(SANDBOX, "finish.png")
    img = noise(300, 200, seed=31)
    D.save_image(img, src, "png")
    w = window()
    w.open_path(src, ask=False)
    w.set_tool("crop")
    w.tool("crop").set_rect((10, 20, 110, 70))
    ok = w.finish(close=False)
    exp = img.copy(10, 20, 100, 50)
    check("finish: crop applied and saved in place", ok and same(D.load_image(src)[0], exp) and D.load_image(src)[1] == "png")
    md = QGuiApplication.clipboard().mimeData()
    check("finish: picture on the clipboard", same(QImage(md.imageData()).convertToFormat(F.Format_RGB32), exp))
    check("finish: file URL on the clipboard", [u.toLocalFile() for u in md.urls()] == [src], str(md.urls()))
    check("finish: title clean", not w.doc.modified)
    check("finish: toast shown", paint.Toast.current is not None and paint.Toast.current.isVisible()
          and "Saved and copied" in paint.Toast.current.text)
    # unchanged file: nothing rewritten, still copied
    mt = os.path.getmtime(src)
    time.sleep(0.02)
    w.finish(close=False)
    check("finish: unchanged picture is not rewritten", os.path.getmtime(src) == mt)
    # a JPEG keeps its format
    jp = os.path.join(SANDBOX, "finish.jpg")
    D.save_image(img, jp, "jpeg", 90)
    w.open_path(jp, ask=False)
    w.rotate(90)
    w.finish(close=False)
    check("finish: JPEG stays JPEG", D.load_image(jp)[1] == "jpeg" and D.load_image(jp)[0].width() == 200)
    # untitled (from the clipboard / new): saved as Paint_<time>.png in the screenshots folder
    w.set_document(D.Document(noise(64, 48, seed=5)))
    w.finish(close=False)
    p = w.doc.path or ""
    check("finish: untitled -> screenshots folder", p.startswith(paint.SHOT_DIR) and os.path.basename(p).startswith("Paint_")
          and same(D.load_image(p)[0], w.doc.image), p)
    w.set_document(D.Document(noise(64, 48, seed=6)))
    w.finish(close=False)
    check("finish: second untitled gets its own name", w.doc.path != p and os.path.exists(w.doc.path))
    # Ctrl+Enter while typing places the text only
    w.set_tool("text")
    mouse(w, "press", logical(w, 10, 10))
    mouse(w, "release", logical(w, 10, 10))
    w.tool("text").insert("Hi")
    ev = QKeyEvent(QKeyEvent.Type.ShortcutOverride, K.Key_Return, M.ControlModifier)
    QApplication.sendEvent(w.view, ev)
    check("finish: Ctrl+Enter while typing goes to the text tool", ev.isAccepted())
    key(w, K.Key_Return, M.ControlModifier)
    check("finish: text placed, nothing saved yet", not w.tool("text").editing() and w.doc.modified)
    # the real shortcut closes the window
    acts = [a for a in w.actions() if a.text().startswith("Save, copy and")]
    check("finish: action with Ctrl+Enter", acts and acts[0].shortcut().toString() == "Ctrl+Return")
    acts[0].trigger()
    pump(5)
    check("finish: window closed", not w.isVisible() and not w.doc.modified)
    w.deleteLater()
    pump(2)


def test_drop():
    from PyQt6.QtCore import QPoint, QUrl
    from PyQt6.QtGui import QDropEvent, QDragEnterEvent
    path = os.path.join(SANDBOX, "dropped.png")
    src = noise(40, 30, seed=21)
    D.save_image(src, path, "png")
    w = window()
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(path)])
    ev = QDragEnterEvent(QPoint(100, 100), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier)
    w.dragEnterEvent(ev)
    check("drag enter accepted", ev.isAccepted())
    w.dropEvent(QDropEvent(QPointF(100, 100), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier))
    pump(3)
    check("dropped file opens", w.doc.path == path and same(w.doc.image, src))
    close(w)


def test_zoom_and_layout():
    from canvas import PRESETS
    from common import wheel
    w = window(noise(3000, 2000, seed=2))
    v = w.view
    check("fit is a clean step", any(abs(v.zoom - p) < 1e-9 for p in PRESETS), str(v.zoom))
    pos = QPointF(v.width() / 2, v.height() / 2)
    seen = []
    clock = [100000]

    def notch(delta, burst=1, gap=120):
        """One wheel notch; burst = events per notch (imwheel sends 3)."""
        from PyQt6.QtGui import QWheelEvent
        from PyQt6.QtWidgets import QApplication
        from PyQt6.QtCore import QPoint
        clock[0] += gap
        for i in range(burst):
            v.clock = lambda i=i: clock[0] + i
            ev = QWheelEvent(pos, v.mapToGlobal(pos), QPoint(0, 0), QPoint(0, delta), Qt.MouseButton.NoButton,
                             M.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(v, ev)
    for _ in range(14):
        notch(120)
        seen.append(v.zoom)
    check("wheel stops on 100 %", any(abs(z - 1.0) < 1e-12 for z in seen), str(seen))
    check("every wheel step is 1/n or n", all(abs(z - round(z)) < 1e-9 or abs(1 / z - round(1 / z)) < 1e-9 for z in seen),
          str(seen))
    check("one step per notch", all(PRESETS.index(b) - PRESETS.index(a) == 1 for a, b in zip(seen, seen[1:])
                                    if a < PRESETS[-1]))
    z = v.zoom
    notch(60)
    check("half a notch waits", v.zoom == z)
    notch(-60)
    notch(-60, gap=10)
    notch(-60, gap=10)
    check("fine-step wheel adds up", PRESETS.index(v.zoom) == PRESETS.index(z) - 1, f"{z} {v.zoom}")
    z = v.zoom
    notch(-120, burst=3)
    check("imwheel burst (3 events) = one step", PRESETS.index(v.zoom) == PRESETS.index(z) - 1, f"{z} {v.zoom}")
    notch(-120, burst=3, gap=60)
    notch(-120, burst=3, gap=60)
    check("quick notches each count", PRESETS.index(v.zoom) == PRESETS.index(z) - 3, f"{z} {v.zoom}")
    notch(120, burst=3, gap=60)
    check("direction change counts", PRESETS.index(v.zoom) == PRESETS.index(z) - 2)
    # Shift+wheel changes the brush size (an imwheel burst counts once)
    w.set_tool("brush")
    w.opts("brush")["size"] = 10
    for i in range(3):
        v.clock = lambda i=i: 900000 + i
        wheel_ev = __import__("PyQt6.QtGui", fromlist=["QWheelEvent"]).QWheelEvent(
            pos, v.mapToGlobal(pos), __import__("PyQt6.QtCore", fromlist=["QPoint"]).QPoint(0, 0),
            __import__("PyQt6.QtCore", fromlist=["QPoint"]).QPoint(0, 120), Qt.MouseButton.NoButton,
            M.ShiftModifier, Qt.ScrollPhase.NoScrollPhase, False)
        from PyQt6.QtWidgets import QApplication as _QA
        _QA.sendEvent(v, wheel_ev)
    check("shift+wheel grows the brush once per notch", w.opts("brush")["size"] == 12, str(w.opts("brush")["size"]))
    check("top bar shows the new size", w.options.controls[("brush", "size")].value() == 12)
    # options box <-> top bar
    w.set_tool("brush")
    box = w.optbox
    rows = box._rows()
    target = [r for r in rows if r[2] == 14][0][3]
    from PyQt6.QtGui import QMouseEvent
    from PyQt6.QtWidgets import QApplication
    QApplication.sendEvent(box, QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(target.center()),
                                            QPointF(target.center()), Qt.MouseButton.LeftButton,
                                            Qt.MouseButton.LeftButton, M.NoModifier))
    check("options box sets brush size", w.opts("brush")["size"] == 14)
    check("top bar follows the box", w.options.controls[("brush", "size")].value() == 14)
    w.options.controls[("brush", "size")].setValue(8)
    check("box follows the top bar", w.opts("brush")["size"] == 8)
    w.set_tool("rect")
    r = [x for x in w.optbox._rows() if x[2] == "fill"][0][3]
    QApplication.sendEvent(w.optbox, QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(r.center()), QPointF(r.center()),
                                                 Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, M.NoModifier))
    check("options box sets fill style", w.opts("rect")["mode"] == "fill" and
          w.options.controls[("rect", "mode")].currentData() == "fill")
    # palette: left / right click, double-click edits the swatch
    cb = w.colorbox
    sr = cb._swatch_rect(16)
    QApplication.sendEvent(cb, QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(sr.center()), QPointF(sr.center()),
                                           Qt.MouseButton.RightButton, Qt.MouseButton.RightButton, M.NoModifier))
    check("right click palette = colour 2", w.color2 == QColor("#ff0000"))
    w._color_dialog = lambda init, title: QColor("#123456")
    w.edit_swatch(3)
    check("double-click edits a swatch", cb.palette_[3] == "#123456" and w.color1 == QColor("#123456")
          and w.s["palette"][3] == "#123456")
    w.default_colors()
    w.s.pop("palette", None)
    close(w)


def test_save_safety():
    """P0-09/P0-10/P0-11: multi-image save guard, auto-ext overwrite confirm, lossless WebP + symlinks."""
    from PIL import Image
    from PyQt6.QtGui import QImageReader
    import paint
    import ui
    from types import SimpleNamespace

    # 1. Multi-page TIFF: Cancel keeps file intact; Save As writes copy; Overwrite allowed explicitly
    mtiff = os.path.join(SANDBOX, "multi.tiff")
    p1 = Image.new("RGB", (24, 16), (255, 0, 0))
    p2 = Image.new("RGB", (24, 16), (0, 255, 0))
    p1.save(mtiff, save_all=True, append_images=[p2])
    w = window()
    check("multi-tiff opens with multi_image=True", w.open_path(mtiff, ask=False) and w.doc.multi_image)
    w.rotate(90)
    orig_ask = ui.ask
    asked = []
    try:
        ui.ask = lambda parent, title, text, buttons=("OK",), **k: asked.append((text, buttons)) or 2  # Cancel
        check("multi-tiff save cancel keeps file intact",
              w.save() is False and w.doc.modified and QImageReader(mtiff).imageCount() == 2)
        check("multi-tiff prompt offers Save As / Overwrite / Cancel",
              asked and asked[0][1] == ("Save &As...", "&Overwrite", "Cancel"))
        save_as_hits = []
        orig_save_as = w.save_as
        w.save_as = lambda: save_as_hits.append(1) or False
        ui.ask = lambda parent, title, text, buttons=("OK",), **k: 0  # Save As...
        check("multi-tiff default button routes to save_as", w.save() is False and save_as_hits == [1])
        w.save_as = orig_save_as
        ui.ask = lambda parent, title, text, buttons=("OK",), **k: 1  # Overwrite
        check("multi-tiff explicit overwrite succeeds",
              w.save() is True and not w.doc.modified and not w.doc.multi_image and QImageReader(mtiff).imageCount() == 1)
    finally:
        ui.ask = orig_ask

    # 2. Animated WebP: Ctrl+S blocked on Cancel and frames preserved
    awp = os.path.join(SANDBOX, "anim.webp")
    p1.save(awp, save_all=True, append_images=[p2], duration=100, loop=0)
    check("anim-webp opens with multi_image=True", w.open_path(awp, ask=False) and w.doc.multi_image)
    w.rotate(90)
    try:
        ui.ask = lambda parent, title, text, buttons=("OK",), **k: 2  # Cancel
        check("anim-webp save cancel preserves animation",
              w.save() is False and QImageReader(awp).imageCount() == 2)
    finally:
        ui.ask = orig_ask
    w.doc.mark_saved()

    # 3. Post-dialog extension-append overwrite confirmation
    existing = os.path.join(SANDBOX, "report.v2.png")
    D.save_image(filled(10, 10, "#112233"), existing, "png")
    orig_fd_ask = paint.filedialog.ask
    try:
        paint.filedialog.ask = lambda *a, **k: SimpleNamespace(
            cancelled=False, paths=[os.path.join(SANDBOX, "report.v2")], filter="PNG (*.png)"
        )
        asked.clear()
        ui.ask = lambda parent, title, text, buttons=("OK",), **k: asked.append(text) or 1  # Cancel
        p_out, f_out = w._file_dialog(True, "Save as", "x.png")
        check("auto-ext overwrite prompt shown and cancel aborts", p_out is None and f_out is None and len(asked) == 1)
        ui.ask = lambda parent, title, text, buttons=("OK",), **k: 0  # Replace
        p_out, f_out = w._file_dialog(True, "Save as", "x.png")
        check("auto-ext overwrite confirm returns target", p_out == existing and f_out == "png")
        paint.filedialog.ask = lambda *a, **k: SimpleNamespace(
            cancelled=False, paths=[os.path.join(SANDBOX, "brandnew.v2")], filter="PNG (*.png)"
        )
        asked.clear()
        p_out, f_out = w._file_dialog(True, "Save as", "x.png")
        check("auto-ext non-existing file skips overwrite prompt",
              p_out == os.path.join(SANDBOX, "brandnew.v2.png") and not asked)
    finally:
        paint.filedialog.ask = orig_fd_ask
        ui.ask = orig_ask

    # 4. Lossless WebP with large ICCP chunk preserved on Ctrl+S even when webp_quality is lossy
    lwp = os.path.join(SANDBOX, "lossless_iccp.webp")
    src_im = Image.new("RGB", (32, 20), (17, 99, 201))
    src_im.putpixel((3, 4), (240, 12, 88))
    src_im.save(lwp, "WEBP", lossless=True, icc_profile=b"\x00" * 520)
    w.s["webp_quality"] = 50
    check("lossless webp with ICCP detected as quality=100",
          w.open_path(lwp, ask=False) and w.doc.quality == 100 and not w.doc.multi_image)
    w.rotate(90)
    check("lossless webp Ctrl+S saves losslessly", w.save() is True and D.webp_is_lossless(lwp))
    back, _ = D.load_image(lwp)
    check("lossless webp pixel exact after Ctrl+S", back.pixelColor(15, 3) == QColor(240, 12, 88))

    # 5. Symlink target preserved when saving through MainWindow.save()
    real_target = os.path.join(SANDBOX, "sym_real.png")
    sym_link = os.path.join(SANDBOX, "sym_link.png")
    D.save_image(filled(12, 12, "#aa0000"), real_target, "png")
    os.symlink(real_target, sym_link)
    w.open_path(sym_link, ask=False)
    w.invert()
    check("window save through symlink preserves link and updates target",
          w.save() is True and os.path.islink(sym_link) and D.load_image(real_target)[0].pixelColor(2, 2) == QColor("#55ffff"))
    close(w)


def test_about_dialog():
    from dialogs import AboutDialog, PAINT_SHORTCUTS
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication, QDialog
    w = window()
    dlg = AboutDialog(w, w.app.icon)
    check("about: window title", dlg.windowTitle() == "About Paint", dlg.windowTitle())
    check("about: header title", dlg.title_label.text() == "Paint", dlg.title_label.text())
    check("about: features and shortcuts", len(dlg.features_list) >= 3 and len(dlg.keycap_labels) == len(PAINT_SHORTCUTS))
    dlg.restyle(dark=True)
    dlg.restyle(dark=False)
    dlg.ok_button.click()
    check("about: OK closes dialog", dlg.result() == QDialog.DialogCode.Accepted)
    seen = []

    def close_about():
        for d in QApplication.topLevelWidgets():
            if isinstance(d, AboutDialog) and d.isVisible():
                seen.append(d.windowTitle())
                d.accept()
    QTimer.singleShot(50, close_about)
    w.about()
    check("about: MainWindow.about() opens AboutDialog", seen == ["About Paint"], seen)
    close(w)


def main():
    t0 = time.perf_counter()
    test_about_dialog()
    test_zoom_and_layout()
    test_ask_dialog()
    test_open_never_enlarges()
    test_finish_key()
    test_drop()
    test_freehand()
    test_shapes()
    test_fill_picker_text()
    test_selection_clipboard()
    test_paste_new_canvas()
    test_ops()
    test_size_limits()
    test_undo_budget()
    test_formats()
    test_exif()
    test_atomic_save()
    test_window_files()
    test_save_safety()
    print(f"({time.perf_counter() - t0:.1f} s)")
    return summary("tools + files")


if __name__ == "__main__":
    from common import leave
    leave(main())
