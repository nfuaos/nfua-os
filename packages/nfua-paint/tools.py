"""Drawing tools: selection (rectangle / free-form), pencil, brush, highlighter, eraser,
line, arrow, rectangle, ellipse, text, fill, colour picker, blur and pixelate."""

import math

from PyQt6.QtCore import QLineF, QPoint, QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath,
                         QPen, QPolygonF)

import effects
import fastops
from document import blit
from toolbase import Tool, ants, ants_path, pill

F = QImage.Format


def pix_center(x, y):
    return QPointF(math.floor(x) + 0.5, math.floor(y) + 0.5)


def irect(r):
    """QRectF -> QRect covering it."""
    return QRect(int(math.floor(r.left())), int(math.floor(r.top())),
                 int(math.ceil(r.right())) - int(math.floor(r.left())),
                 int(math.ceil(r.bottom())) - int(math.floor(r.top())))


def constrain45(a, b):
    dx, dy = b.x() - a.x(), b.y() - a.y()
    ang = math.atan2(dy, dx)
    step = math.pi / 4
    ang = round(ang / step) * step
    ln = math.hypot(dx, dy)
    return QPointF(a.x() + round(math.cos(ang) * ln), a.y() + round(math.sin(ang) * ln))


def constrain_square(a, b):
    dx, dy = b.x() - a.x(), b.y() - a.y()
    s = max(abs(dx), abs(dy))
    return QPointF(a.x() + math.copysign(s, dx or 1), a.y() + math.copysign(s, dy or 1))


# =====================================================================================
# What "clearing" paints (eraser, Delete / Cut, the hole a moved selection leaves): always white,
# whatever colour 2 is (user decision 2026-11-17).  Colour 2 stays for right-button drawing and shapes.
CLEAR_COLOUR = QColor(255, 255, 255, 255)


class SelectTool(Tool):
    """Rectangle and free-form selection with a floating (movable) piece of picture."""
    name = "select"
    label = "Select"

    def __init__(self, win):
        super().__init__(win)
        self.mode = "rect"                 # or "free"
        self.sel = None                    # QRect in picture px (bounding box)
        self.path = None                   # free-form outline (picture coords) or None
        self.float = None                  # floating pixels (QImage)
        self.fpos = QPoint()
        self.edit = None
        self.drag = None
        self.pts = []

    # -------------------------------------------------- state
    def has_selection(self):
        return self.sel is not None and not self.sel.isEmpty()

    def selection_rect(self):
        if self.float is not None:
            return QRect(self.fpos, self.float.size())
        return QRect(self.sel) if self.has_selection() else None

    def busy(self):
        return self.float is not None or self.drag is not None

    def clear(self):
        """Merge any floating piece and drop the selection."""
        self.stamp()
        self.sel = None
        self.path = None
        self.drag = None
        self.view.update()
        self.win.selection_changed()

    def deactivate(self):
        self.clear()

    def commit(self):
        self.stamp()

    def cancel(self):
        if self.float is not None:
            self.edit.cancel()
            self.edit = None
            self.float = None
            self.sel = None
            self.path = None
            self.view.update()
            self.win.selection_changed()
            return True
        if self.has_selection():
            self.sel = None
            self.path = None
            self.view.update()
            self.win.selection_changed()
            return True
        return False

    def undo(self):
        """Ctrl+Z while a piece floats puts it back (or drops a paste)."""
        if self.float is not None:
            return self.cancel()
        return False

    def set_rect(self, r):
        self.stamp()
        self.sel = QRect(r).intersected(self.doc.image.rect())
        self.path = None
        self.view.update()
        self.win.selection_changed()

    def select_all(self):
        self.set_rect(self.doc.image.rect())

    def mask(self, size_rect):
        """Alpha8 mask of the free-form outline over size_rect, or None for rectangles."""
        if self.path is None:
            return None
        m = QImage(size_rect.width(), size_rect.height(), F.Format_Alpha8)
        m.fill(0)
        p = QPainter(m)
        p.translate(-size_rect.x(), -size_rect.y())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 255))
        p.drawPath(self.path)
        p.end()
        return m

    def pixels(self):
        """The selected pixels (free-form: transparent outside the outline)."""
        if self.float is not None:
            return self.float.copy()
        if not self.has_selection():
            return None
        img = self.doc.image.copy(self.sel)
        m = self.mask(self.sel)
        if m is not None:
            img = img.convertToFormat(F.Format_ARGB32)
            p = QPainter(img)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            p.drawImage(0, 0, m)
            p.end()
        return img

    def lift(self, copy=False, name="Move selection"):
        """Turn the selection into a floating piece (clearing its place unless copying)."""
        if self.float is not None or not self.has_selection():
            return
        self.float = self.pixels()
        self.fpos = QPoint(self.sel.topLeft())
        self.edit = self.doc.begin(name)
        if not copy:
            self._fill_area(self.edit, CLEAR_COLOUR)
        self.view.update()

    def _fill_area(self, edit, color):
        edit.touch(self.sel)
        p = edit.painter(self.sel)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if self.path is None:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            p.fillRect(self.sel, color)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            p.drawPath(self.path)
        p.end()
        self.doc.notify(self.sel)

    def stamp(self):
        """Merge the floating piece into the picture (one undo step)."""
        if self.float is None:
            return
        r = QRect(self.fpos, self.float.size())
        self.edit.touch(r)
        p = self.edit.painter()
        p.drawImage(self.fpos, self.float)
        p.end()
        self.doc.notify(r)
        self.edit.commit()
        self.edit = None
        self.float = None
        self.sel = r.intersected(self.doc.image.rect())
        self.path = None
        self.view.update()
        self.win.selection_changed()

    def delete(self):
        if self.float is not None:
            # the place is already cleared (or it was a paste): just drop the piece
            self.float = None
            self.edit.commit()
            self.edit = None
        elif self.has_selection():
            e = self.doc.begin("Delete")
            self._fill_area(e, CLEAR_COLOUR)
            e.commit()
        else:
            return False
        self.sel = None
        self.path = None
        self.view.update()
        self.win.selection_changed()
        return True

    def paste(self, img, pos=None):
        self.clear()
        if pos is None:
            vis = self.view.visible_img_rect()
            pos = vis.topLeft() if not vis.isEmpty() else QPoint(0, 0)
        self.float = img
        self.fpos = QPoint(pos)
        self.edit = self.doc.begin("Paste")
        self.sel = QRect(self.fpos, img.size())
        self.path = None
        self.view.update()
        self.win.selection_changed()

    def transform_float(self, fn, name):
        """Rotate / flip / resize the selected piece."""
        if self.float is None:
            self.lift(name=name)
        if self.float is None:
            return False
        old = QRect(self.fpos, self.float.size())
        self.float = fn(self.float)
        self.fpos = QPoint(old.x() + (old.width() - self.float.width()) // 2,
                           old.y() + (old.height() - self.float.height()) // 2)
        self.sel = QRect(self.fpos, self.float.size())
        self.view.update()
        self.win.selection_changed()
        return True

    # -------------------------------------------------- mouse
    def _inside(self, pe):
        r = self.selection_rect()
        if r is None:
            return False
        if self.float is None and self.path is not None:
            return self.path.contains(QPointF(pe.x, pe.y))
        return r.contains(QPoint(pe.ix, pe.iy))

    def cursor(self, pe):
        if pe is not None and self.drag is None and self._inside(pe):
            return Qt.CursorShape.SizeAllCursor
        return Qt.CursorShape.CrossCursor

    def press(self, pe):
        if pe.button != Qt.MouseButton.LeftButton:
            return
        if self._inside(pe):
            if self.float is None:
                self.lift(copy=pe.ctrl())
            elif pe.ctrl():
                # Ctrl+drag a floating piece: leave a copy behind
                self.edit.touch(QRect(self.fpos, self.float.size()))
                p = self.edit.painter()
                p.drawImage(self.fpos, self.float)
                p.end()
                self.doc.notify(QRect(self.fpos, self.float.size()))
            self.drag = ("move", pe.x, pe.y, QPoint(self.fpos))
            return
        self.clear()
        if self.mode == "rect":
            self.drag = ("new", pe.x, pe.y)
            self.sel = None
        else:
            self.pts = [QPointF(pe.x, pe.y)]
            self.drag = ("free",)
        self.view.update()

    def move(self, pe):
        if self.drag is None:
            return
        img = self.doc.image
        kind = self.drag[0]
        if kind == "move":
            _k, sx, sy, start = self.drag
            self.fpos = QPoint(start.x() + int(round(pe.x - sx)), start.y() + int(round(pe.y - sy)))
            self.sel = QRect(self.fpos, self.float.size())
            self.view.update()
            self.win.selection_changed()
        elif kind == "new":
            _k, sx, sy = self.drag
            ax, ay = round(sx), round(sy)
            bx, by = round(pe.x), round(pe.y)
            if pe.shift():
                s = max(abs(bx - ax), abs(by - ay))
                bx = ax + (s if bx >= ax else -s)
                by = ay + (s if by >= ay else -s)
            r = QRect(QPoint(min(ax, bx), min(ay, by)), QPoint(max(ax, bx) - 1, max(ay, by) - 1))
            self.sel = r.intersected(img.rect())
            self.view.update()
            self.win.selection_changed()
        elif kind == "free":
            q = QPointF(max(0.0, min(img.width(), pe.x)), max(0.0, min(img.height(), pe.y)))
            if (q - self.pts[-1]).manhattanLength() * self.view.zoom >= 1.5:
                self.pts.append(q)
                self.view.update()

    def release(self, pe):
        if self.drag is None:
            return
        kind = self.drag[0]
        self.drag = None
        if kind == "free":
            if len(self.pts) >= 3:
                path = QPainterPath(self.pts[0])
                for q in self.pts[1:]:
                    path.lineTo(q)
                path.closeSubpath()
                r = irect(path.boundingRect()).intersected(self.doc.image.rect())
                if r.width() >= 1 and r.height() >= 1:
                    self.path = path
                    self.sel = r
            self.pts = []
        elif kind == "new" and self.sel is not None and self.sel.isEmpty():
            self.sel = None
        self.view.update()
        self.win.selection_changed()

    def key(self, ev):
        k = ev.key()
        arrows = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
        if k in arrows and self.has_selection() and not ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            step = 10 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            if self.float is None:
                self.lift()
            dx, dy = arrows[k]
            self.fpos += QPoint(dx * step, dy * step)
            self.sel = QRect(self.fpos, self.float.size())
            self.view.update()
            self.win.selection_changed()
            return True
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.float is not None:
            self.stamp()
            return True
        if k == Qt.Key.Key_Escape:
            if self.float is not None:
                self.stamp()
                self.clear()
                return True
            return self.cancel()
        return False

    # -------------------------------------------------- paint
    def paint(self, p):
        v = self.view
        if self.float is not None:
            p.save()
            self.image_transform(p)
            if v.zoom < 1:
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            p.drawImage(self.fpos, self.float)
            p.restore()
        if self.drag is not None and self.drag[0] == "free" and len(self.pts) > 1:
            path = QPainterPath(self.pts[0])
            for q in self.pts[1:]:
                path.lineTo(q)
            p.save()
            p.translate(v.ox, v.oy)
            ants_path(p, _scaled_path(path, v.zoom))
            p.restore()
            return
        r = self.selection_rect()
        if r is None:
            return
        if self.path is not None and self.float is None:
            p.save()
            p.translate(v.ox, v.oy)
            ants_path(p, _scaled_path(self.path, v.zoom))
            p.restore()
        R = self.dev_rect((r.left(), r.top(), r.right() + 1, r.bottom() + 1))
        ants(p, R.adjusted(-1, -1, 1, 1) if self.path is None else R)
        if self.drag is not None:
            pill(p, v, R, f"{r.width()} × {r.height()} px" if self.drag[0] == "new" else
                 f"X {r.x()}  Y {r.y()}")

    def image_reshaped(self):
        self.sel = None
        self.path = None
        self.float = None
        self.edit = None


def _scaled_path(path, z):
    out = QPainterPath()
    for i in range(path.elementCount()):
        e = path.elementAt(i)
        pt = QPointF(e.x * z, e.y * z)
        if e.isMoveTo():
            out.moveTo(pt)
        else:
            out.lineTo(pt)
    return out


# =====================================================================================
class FreehandTool(Tool):
    """Pencil, brush, highlighter and eraser.  The stroke is re-drawn as one path over
    the original pixels around each new segment, so it never darkens where it overlaps
    itself (highlighter) and joins are clean."""

    KINDS = {
        "pencil": ("Pencil", False, Qt.PenCapStyle.SquareCap),
        "brush": ("Brush", True, Qt.PenCapStyle.RoundCap),
        "highlighter": ("Highlighter", True, Qt.PenCapStyle.SquareCap),
        "eraser": ("Eraser", False, Qt.PenCapStyle.SquareCap),
    }

    def __init__(self, win, kind):
        super().__init__(win)
        self.name = kind
        self.label, self.aa, self.cap = self.KINDS[kind]
        self.edit = None
        self.pts = []
        self.color = QColor()

    def width(self):
        return max(1, int(self.win.opts(self.name)["size"]))

    def press(self, pe):
        if pe.button not in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
            return
        if self.edit is not None:
            self.release(None)               # the last stroke's release never came: finish it
        right = pe.button == Qt.MouseButton.RightButton
        if self.name == "eraser":
            self.color = CLEAR_COLOUR                # either button: the eraser always erases to white
        else:
            self.color = self.win.color2 if right else self.win.color1
        self.edit = self.doc.begin(self.label)
        self.pts = [self._pt(pe)]
        self._draw(self._bounds(self.pts[0], self.pts[0]))

    def _pt(self, pe):
        w = self.width()
        if not self.aa or self.name == "highlighter" and w % 2:
            if w % 2:
                return pix_center(pe.x, pe.y)
            return QPointF(round(pe.x), round(pe.y))
        return QPointF(pe.x, pe.y)

    def _bounds(self, a, b):
        m = self.width() / 2.0 * (1.5 if self.cap == Qt.PenCapStyle.SquareCap else 1.0) + 2
        r = QRectF(a, b).normalized().adjusted(-m, -m, m, m)
        return irect(r)

    def move(self, pe):
        if self.edit is None:
            return
        q = self._pt(pe)
        if q == self.pts[-1]:
            return
        if pe.shift() and len(self.pts) >= 1:
            a = self.pts[0]
            q = QPointF(q.x(), a.y()) if abs(q.x() - a.x()) >= abs(q.y() - a.y()) else QPointF(a.x(), q.y())
        a = self.pts[-1]
        self.pts.append(q)
        self._draw(self._bounds(a, q))

    def _pen(self):
        pen = QPen(self.color, self.width())
        pen.setCapStyle(self.cap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin if self.cap == Qt.PenCapStyle.RoundCap
                         else Qt.PenJoinStyle.MiterJoin)
        return pen

    def _draw(self, region):
        e = self.edit
        region = region.intersected(self.doc.image.rect())
        if region.isEmpty():
            return
        e.touch(region)
        e.restore(region)
        m = self.width() * 1.5 + 2
        hit = QRectF(region).adjusted(-m, -m, m, m)
        path = QPainterPath()
        pts = self.pts
        if len(pts) == 1:
            path = None
        else:
            last = None
            for i in range(1, len(pts)):
                a, b = pts[i - 1], pts[i]
                if not QRectF(a, b).normalized().adjusted(-1, -1, 1, 1).intersects(hit):
                    last = None
                    continue
                if last is None or last != a:
                    path.moveTo(a)
                path.lineTo(b)
                last = b
        p = e.painter(region)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, self.aa)
        if self.name == "highlighter":
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        w = self.width()
        if path is None or path.isEmpty():
            c = pts[0]
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self.color)
            if self.cap == Qt.PenCapStyle.RoundCap and w > 1:
                p.drawEllipse(c, w / 2.0, w / 2.0)
            else:
                p.drawRect(QRectF(c.x() - w / 2.0, c.y() - w / 2.0, w, w))
        else:
            p.setPen(self._pen())
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        p.end()
        self.doc.notify(region)

    def release(self, pe):
        if self.edit is None:
            return
        self.edit.commit()
        self.edit = None
        self.pts = []

    def deactivate(self):
        self.release(None)

    def commit(self):
        """Finish a stroke whose mouse release never arrived (focus loss, a popup ...),
        so it is in the undo history before anything else touches the picture."""
        self.release(None)

    def cancel(self):
        if self.edit is not None:
            self.edit.cancel()
            self.edit = None
            self.pts = []
            return True
        return False

    def busy(self):
        return self.edit is not None

    def paint(self, p):
        # brush outline under the pointer when the brush is bigger than a few screen px
        pos = self.view._last_pos
        if pos is None or self.edit is not None:
            return
        w = self.width() * self.view.zoom
        if w < 6:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for col, wd in ((QColor(0, 0, 0, 150), 3), (QColor(255, 255, 255, 220), 1)):
            p.setPen(QPen(col, wd))
            if self.cap == Qt.PenCapStyle.RoundCap:
                p.drawEllipse(QPointF(*pos), w / 2, w / 2)
            else:
                p.drawRect(QRectF(pos[0] - w / 2, pos[1] - w / 2, w, w))
        p.restore()

    def hover(self, pe):
        if self.width() * self.view.zoom >= 6:
            self.view.update()

    def leave(self):
        self.view._last_pos = None
        self.view.update()


# =====================================================================================
def shape_path(kind, a, b, width, mode):
    """(stroke QPainterPath or None, fill QPainterPath or None) for a shape."""
    if kind in ("line", "arrow"):
        line = QPainterPath(a)
        if kind == "line":
            line.lineTo(b)
            return line, None
        ln = QLineF(a, b)
        L = ln.length()
        if L < 0.5:
            return None, None
        head = max(8.0, width * 3.2)
        half = max(4.0, width * 1.9)
        if head > L * 0.9:
            k = L * 0.9 / head
            head, half = head * k, half * k
        ux, uy = (b.x() - a.x()) / L, (b.y() - a.y()) / L
        base = QPointF(b.x() - ux * head, b.y() - uy * head)
        stem_end = QPointF(b.x() - ux * head * 0.8, b.y() - uy * head * 0.8)
        line.lineTo(stem_end)
        tri = QPainterPath()
        tri.addPolygon(QPolygonF([b, QPointF(base.x() - uy * half, base.y() + ux * half),
                                  QPointF(base.x() + uy * half, base.y() - ux * half), b]))
        tri.closeSubpath()
        return line, tri
    r = QRectF(a, b).normalized()
    path = QPainterPath()
    if kind == "rect":
        path.addRect(r)
    else:
        path.addEllipse(r)
    return path, path


def draw_shape(p, kind, a, b, width, c1, c2, mode, aa):
    """Draw a shape with painter p (picture coords).  mode: outline / fill / both."""
    stroke, fill = shape_path(kind, a, b, width, mode)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, aa)
    if kind == "arrow":
        if stroke is None:
            return
        pen = QPen(c1, width)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(stroke)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c1)
        p.drawPath(fill)
        return
    if kind == "line":
        pen = QPen(c1, width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap if aa else Qt.PenCapStyle.SquareCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(stroke)
        return
    if mode == "fill":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c1)
        p.drawPath(fill)
        return
    pen = QPen(c1, width)
    pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    p.setPen(pen)
    p.setBrush(QBrush(c2) if mode == "both" else Qt.BrushStyle.NoBrush)
    p.drawPath(stroke)


class ShapeTool(Tool):
    LABELS = {"line": "Line", "arrow": "Arrow", "rect": "Rectangle", "ellipse": "Ellipse"}

    def __init__(self, win, kind):
        super().__init__(win)
        self.name = kind
        self.label = self.LABELS[kind]
        self.a = None
        self.g = None
        self.c1 = self.c2 = None

    def _point(self, pe):
        return pix_center(pe.x, pe.y)

    def press(self, pe):
        if pe.button not in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton) or self.a is not None:
            return
        right = pe.button == Qt.MouseButton.RightButton
        self.c1 = self.win.color2 if right else self.win.color1
        self.c2 = self.win.color1 if right else self.win.color2
        self.a = self._point(pe)
        self.g = (self.a, self.a)
        self.view.update()

    def _end(self, pe):
        b = self._point(pe)
        a = self.a
        if pe.shift():
            b = constrain45(a, b) if self.name in ("line", "arrow") else constrain_square(a, b)
        if pe.alt() and self.name in ("rect", "ellipse"):
            a = QPointF(2 * a.x() - b.x(), 2 * a.y() - b.y())
        return a, b

    def move(self, pe):
        if self.a is None:
            return
        self.g = self._end(pe)
        self.view.update()

    def geometry(self):
        return self.g if self.a is not None else None

    def release(self, pe):
        if self.a is None:
            return
        g = self.geometry()
        self.a = self.g = None
        self.view.update()
        if g is None:
            return
        a, b = g
        if (b - a).manhattanLength() < 1:
            return
        o = self.win.opts(self.name)
        width = max(1, int(o["size"]))
        stroke, fill = shape_path(self.name, a, b, width, o.get("mode", "outline"))
        if stroke is None:
            return
        m = width * 2 + 3
        r = irect((stroke.boundingRect()).adjusted(-m, -m, m, m))
        e = self.doc.begin(self.label)
        e.touch(r)
        p = e.painter(r)
        draw_shape(p, self.name, a, b, width, self.c1, self.c2, o.get("mode", "outline"), bool(o.get("smooth", True)))
        p.end()
        self.doc.notify(r)
        e.commit()

    def cancel(self):
        if self.a is not None:
            self.a = self.g = None
            self.view.update()
            return True
        return False

    def busy(self):
        return self.a is not None

    def key(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            return self.cancel()
        return False

    def paint(self, p):
        g = self.geometry()
        if g is None:
            return
        a, b = g
        o = self.win.opts(self.name)
        p.save()
        self.image_transform(p)
        draw_shape(p, self.name, a, b, max(1, int(o["size"])), self.c1, self.c2, o.get("mode", "outline"), True)
        p.restore()
        v = self.view
        if self.name in ("rect", "ellipse"):
            r = QRectF(a, b).normalized()
            w, h = int(round(r.width())) + 1, int(round(r.height())) + 1
            txt = f"{w} × {h} px"
        else:
            ln = QLineF(a, b)
            ang = -ln.angle() % 360
            txt = f"{ln.length():.0f} px  {(-ang) % 360:.0f}°"
        R = self.dev_rect((int(min(a.x(), b.x())), int(min(a.y(), b.y())),
                           int(max(a.x(), b.x())) + 1, int(max(a.y(), b.y())) + 1))
        pill(p, v, R, txt)


# =====================================================================================
class TextTool(Tool):
    """Click to place a text box, type (Enter = new line), drag the box to move it, click
    outside or change tools to put it into the picture, Esc to drop it."""
    name = "text"
    label = "Text"

    def __init__(self, win):
        super().__init__(win)
        self.pos = None
        self.text = ""
        self.caret = 0
        self.drag = None
        self.color = None

    def font(self):
        o = self.win.opts("text")
        import ui
        f = QFont(ui.family())
        f.setPixelSize(max(4, int(o["size"])))
        f.setBold(bool(o.get("bold")))
        f.setItalic(bool(o.get("italic")))
        if not o.get("smooth", True):
            f.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
            f.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        return f

    def editing(self):
        return self.pos is not None

    def busy(self):
        return self.editing()

    def wants_space(self):
        return self.editing()

    def wants_key(self, ev):
        if not self.editing():
            return False
        if ev.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            # Ctrl+Enter places the text (not yet the window's "save, copy and close")
            plain_ctrl = not ev.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.AltModifier)
            return ev.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Backspace, Qt.Key.Key_Delete) or \
                (plain_ctrl and ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter))
        return True

    def box(self):
        """QRectF of the text box in picture coords."""
        fm = QFontMetricsF(self.font())
        lines = self.text.split("\n")
        w = max([fm.horizontalAdvance(ln) for ln in lines] + [fm.averageCharWidth() * 2])
        h = fm.lineSpacing() * len(lines)
        pad = max(2.0, fm.height() * 0.15)
        return QRectF(self.pos.x(), self.pos.y(), w + pad, h)

    def render(self, p, preview=False):
        o = self.win.opts("text")
        font = self.font()
        fm = QFontMetricsF(font)
        r = self.box()
        if o.get("opaque"):
            p.fillRect(r, self.win.color2)
        lines = self.text.split("\n")
        smooth = bool(o.get("smooth", True))
        y = r.top() + fm.ascent()
        for ln in lines:
            if ln:
                if smooth:
                    path = QPainterPath()
                    path.addText(QPointF(r.left(), y), font, ln)
                    p.save()
                    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    p.fillPath(path, self.color)
                    p.restore()
                else:
                    p.save()
                    p.setFont(font)
                    p.setPen(self.color)
                    p.drawText(QPointF(r.left(), y), ln)
                    p.restore()
            y += fm.lineSpacing()

    def press(self, pe):
        if pe.button != Qt.MouseButton.LeftButton:
            return
        if self.editing():
            if self.box().adjusted(-4, -4, 4, 4).contains(QPointF(pe.x, pe.y)):
                self.drag = (pe.x, pe.y, QPointF(self.pos))
                self._set_caret_from(pe)
                return
            self.commit()
            return
        self.color = QColor(self.win.color1)
        fm = QFontMetricsF(self.font())
        self.pos = QPointF(math.floor(pe.x), math.floor(pe.y - fm.ascent() * 0.5))
        self.text = ""
        self.caret = 0
        self.view.update()
        self.win.status_note("Type the text. Click outside the box or press Ctrl+Enter to place it, Esc to drop it.")

    def _set_caret_from(self, pe):
        fm = QFontMetricsF(self.font())
        lines = self.text.split("\n")
        row = max(0, min(len(lines) - 1, int((pe.y - self.pos.y()) // fm.lineSpacing())))
        x = pe.x - self.pos.x()
        col = 0
        for i in range(len(lines[row]) + 1):
            if fm.horizontalAdvance(lines[row][:i]) - x > fm.averageCharWidth() / 2:
                break
            col = i
        self.caret = sum(len(ln) + 1 for ln in lines[:row]) + col
        self.view.update()

    def move(self, pe):
        if self.drag is not None:
            sx, sy, start = self.drag
            self.pos = QPointF(start.x() + round(pe.x - sx), start.y() + round(pe.y - sy))
            self.view.update()

    def release(self, pe):
        self.drag = None

    def cursor(self, pe):
        if pe is not None and self.editing() and self.box().adjusted(-4, -4, 4, 4).contains(QPointF(pe.x, pe.y)):
            return Qt.CursorShape.SizeAllCursor
        return Qt.CursorShape.IBeamCursor

    def insert(self, s):
        if not self.editing():
            return
        s = s.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
        self.text = self.text[:self.caret] + s + self.text[self.caret:]
        self.caret += len(s)
        self.view.update()

    def key(self, ev):
        if not self.editing():
            return False
        k = ev.key()
        mods = ev.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        if k == Qt.Key.Key_Escape:
            self.cancel()
            return True
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if ctrl:
                self.commit()
            else:
                self.insert("\n")
            return True
        if k == Qt.Key.Key_Backspace:
            if self.caret > 0:
                n = 1
                if ctrl:
                    i = self.caret
                    while i > 0 and self.text[i - 1] == " ":
                        i -= 1
                    while i > 0 and self.text[i - 1] not in " \n":
                        i -= 1
                    n = max(1, self.caret - i)
                self.text = self.text[:self.caret - n] + self.text[self.caret:]
                self.caret -= n
            self.view.update()
            return True
        if k == Qt.Key.Key_Delete:
            self.text = self.text[:self.caret] + self.text[self.caret + 1:]
            self.view.update()
            return True
        if k == Qt.Key.Key_Left:
            self.caret = max(0, self.caret - 1)
            self.view.update()
            return True
        if k == Qt.Key.Key_Right:
            self.caret = min(len(self.text), self.caret + 1)
            self.view.update()
            return True
        if k in (Qt.Key.Key_Home, Qt.Key.Key_End):
            start = self.text.rfind("\n", 0, self.caret) + 1
            end = self.text.find("\n", self.caret)
            self.caret = start if k == Qt.Key.Key_Home else (len(self.text) if end < 0 else end)
            self.view.update()
            return True
        if k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            lines = self.text.split("\n")
            before = self.text[:self.caret]
            row = before.count("\n")
            col = len(before) - (before.rfind("\n") + 1)
            row2 = row - 1 if k == Qt.Key.Key_Up else row + 1
            if 0 <= row2 < len(lines):
                col = min(col, len(lines[row2]))
                self.caret = sum(len(ln) + 1 for ln in lines[:row2]) + col
                self.view.update()
            return True
        t = ev.text()
        if t and t.isprintable() and not ctrl:
            self.insert(t)
            return True
        return True                      # swallow everything else while typing

    def commit(self):
        if not self.editing():
            return
        if self.text.strip():
            r = irect(self.box()).adjusted(-2, -2, 4, 4)
            e = self.doc.begin("Text")
            e.touch(r)
            p = e.painter(r)
            self.render(p)
            p.end()
            self.doc.notify(r)
            e.commit()
        self.pos = None
        self.text = ""
        self.view.update()
        self.win.status_note("")

    def cancel(self):
        if self.editing():
            self.pos = None
            self.text = ""
            self.view.update()
            self.win.status_note("")
            return True
        return False

    def paint(self, p):
        if not self.editing():
            return
        if self.color is None:
            self.color = QColor(self.win.color1)
        p.save()
        self.image_transform(p)
        self.render(p, True)
        p.restore()
        r = self.box()
        v = self.view
        R = QRectF(v.ox + r.left() * v.zoom, v.oy + r.top() * v.zoom, r.width() * v.zoom, r.height() * v.zoom)
        ants(p, R.toAlignedRect().adjusted(-3, -3, 3, 3))
        # caret
        fm = QFontMetricsF(self.font())
        before = self.text[:self.caret]
        row = before.count("\n")
        col_text = before[before.rfind("\n") + 1:]
        cx = r.left() + fm.horizontalAdvance(col_text)
        cy = r.top() + row * fm.lineSpacing()
        X = int(round(v.ox + cx * v.zoom))
        Y = int(round(v.oy + cy * v.zoom))
        p.fillRect(X, Y, max(1, int(v.dpr())), max(2, int(round(fm.lineSpacing() * v.zoom))), QColor(self.color))
        p.fillRect(X + max(1, int(v.dpr())), Y, 1, max(2, int(round(fm.lineSpacing() * v.zoom))),
                   QColor(255, 255, 255) if QColor(self.color).lightness() < 128 else QColor(0, 0, 0))

    def image_reshaped(self):
        self.pos = None
        self.text = ""

    def options_changed(self):
        self.view.update()


# =====================================================================================
class FillTool(Tool):
    name = "fill"
    label = "Fill"

    def press(self, pe):
        if pe.button not in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
            return
        img = self.doc.image
        x, y = pe.ix, pe.iy
        if not (0 <= x < img.width() and 0 <= y < img.height()):
            return
        color = self.win.color2 if pe.button == Qt.MouseButton.RightButton else self.win.color1
        fill_at(self.doc, x, y, color, fastops.tol_to_channel(self.win.opts("fill")["tol"]))


def fill_at(doc, x, y, color, tol):
    """Bucket fill: every connected pixel within tol of the clicked one becomes color."""
    img = doc.image
    mask, bbox = fastops.flood_mask(img, x, y, tol)
    if mask is None:
        return False
    x0, y0, x1, y1 = bbox
    r = QRect(x0, y0, x1 - x0, y1 - y0)
    tmp = QImage(r.width(), r.height(), F.Format_ARGB32_Premultiplied)
    tmp.fill(QColor(color))
    p = QPainter(tmp)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    p.drawImage(0, 0, mask)
    p.end()
    e = doc.begin("Fill")
    e.touch(r)
    p = e.painter(r)
    if QColor(color).alpha() < 255:
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
    p.drawImage(r.topLeft(), tmp)
    p.end()
    doc.notify(r)
    return e.commit()


# =====================================================================================
class PickerTool(Tool):
    name = "picker"
    label = "Colour picker"

    def press(self, pe):
        img = self.doc.image
        if not (0 <= pe.x < img.width() and 0 <= pe.y < img.height()):
            return
        c = img.pixelColor(pe.ix, pe.iy)
        if pe.button == Qt.MouseButton.RightButton:
            self.win.set_color(2, c)
        elif pe.button == Qt.MouseButton.LeftButton:
            self.win.set_color(1, c)
        else:
            return
        self.win.back_to_previous_tool()

    def hover(self, pe):
        img = self.doc.image
        if 0 <= pe.x < img.width() and 0 <= pe.y < img.height():
            c = img.pixelColor(pe.ix, pe.iy)
            self.win.status_note(f"Colour under the pointer: {c.name().upper()}  (R {c.red()}, G {c.green()}, B {c.blue()}"
                                 + (f", A {c.alpha()})" if img.hasAlphaChannel() else ")"))


# =====================================================================================
class RegionTool(Tool):
    """Drag a rectangle to blur or pixelate it (hide names, e-mail addresses, faces ...)."""

    def __init__(self, win, kind):
        super().__init__(win)
        self.name = kind
        self.label = "Blur" if kind == "blur" else "Pixelate"
        self.start = None
        self.cur = None

    def press(self, pe):
        if pe.button != Qt.MouseButton.LeftButton:
            return
        self.start = (round(pe.x), round(pe.y))
        self.cur = self.start

    def move(self, pe):
        if self.start is None:
            return
        self.cur = (round(pe.x), round(pe.y))
        self.view.update()

    def rect(self):
        if self.start is None or self.cur is None:
            return None
        (ax, ay), (bx, by) = self.start, self.cur
        r = QRect(QPoint(min(ax, bx), min(ay, by)), QPoint(max(ax, bx) - 1, max(ay, by) - 1))
        return r.intersected(self.doc.image.rect())

    def release(self, pe):
        r = self.rect()
        self.start = self.cur = None
        self.view.update()
        if r is None or r.width() < 2 or r.height() < 2:
            return
        apply_region_effect(self.doc, self.name, r, int(self.win.opts(self.name)["size"]))

    def cancel(self):
        if self.start is not None:
            self.start = self.cur = None
            self.view.update()
            return True
        return False

    def key(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            return self.cancel()
        return False

    def paint(self, p):
        r = self.rect()
        if r is None or r.isEmpty():
            return
        R = self.dev_rect((r.left(), r.top(), r.right() + 1, r.bottom() + 1))
        p.fillRect(R, QColor(0, 120, 215, 50))
        ants(p, R)
        pill(p, self.view, R, f"{r.width()} × {r.height()} px")


def apply_region_effect(doc, kind, r, strength):
    img = doc.image
    out = effects.blurred(img, r, max(1, strength)) if kind == "blur" else effects.pixelated(img, r, max(2, strength))
    if out is None:
        return False
    e = doc.begin("Blur" if kind == "blur" else "Pixelate")
    e.touch(r)
    blit(doc.image, r.x(), r.y(), out)
    doc.notify(r)
    return e.commit()
