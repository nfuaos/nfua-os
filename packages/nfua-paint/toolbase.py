"""Base class for tools and overlay drawing helpers (overlays are painted in device px)."""

from PyQt6.QtCore import QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen

import ui


class Tool:
    name = ""
    label = ""
    cursor_shape = Qt.CursorShape.CrossCursor

    def __init__(self, win):
        self.win = win

    @property
    def view(self):
        return self.win.view

    @property
    def doc(self):
        return self.win.doc

    def dpr(self):
        return self.view.dpr()

    # lifecycle
    def activate(self):
        pass

    def deactivate(self):
        self.commit()

    def commit(self):
        """Finish pending work (text being typed, a floating selection ...)."""

    def cancel(self):
        """Drop pending work; True when there was any."""
        return False

    def busy(self):
        return False

    def undo(self):
        """Tool-level undo (crop rectangle steps, floating selection); True when handled."""
        return False

    def redo(self):
        return False

    # input
    def press(self, pe):
        pass

    def move(self, pe):
        pass

    def release(self, pe):
        pass

    def double_click(self, pe):
        pass

    def hover(self, pe):
        pass

    def leave(self):
        pass

    def key(self, ev):
        return False

    def key_release(self, ev):
        return False

    def wants_key(self, ev):
        """True to receive a key that would otherwise trigger a menu shortcut."""
        return False

    def wheel_size(self, delta):
        """Shift+wheel: change the tool's size; True when the tool has one."""
        name = "text" if self.name == "text" else self.name
        if name not in ("pencil", "brush", "highlighter", "eraser", "line", "arrow", "rect", "ellipse",
                        "text", "blur", "pixelate"):
            return False
        now = self.view.clock()
        if now - getattr(self, "_size_t", -1e9) < 40:      # imwheel burst = one notch
            return True
        self._size_t = now
        o = self.win.opts(name)
        v = int(o.get("size", 3))
        step = max(1, round(v * 0.15))
        v = max(1, min(500, v + (step if delta > 0 else -step)))
        o["size"] = v
        self.win.options.sync(name)
        self.win.optbox.update()
        self.win.status_note(f"{self.label} size: {v} px")
        self.view.update()
        return True

    def wants_space(self):
        return False

    def cursor(self, pe):
        return self.cursor_shape

    def paint(self, p):
        pass

    def image_reshaped(self):
        pass

    def view_changed(self):
        pass

    # helpers
    def dev_rect(self, r):
        """Device QRect of picture edges (x0, y0, x1, y1), rounded like the picture."""
        v = self.view
        x0, y0, x1, y1 = r
        X0, Y0, X1, Y1 = v.dev_x(x0), v.dev_y(y0), v.dev_x(x1), v.dev_y(y1)
        return QRect(X0, Y0, X1 - X0, Y1 - Y0)

    def image_transform(self, p):
        """Make painter `p` (in device px) draw in picture coordinates."""
        v = self.view
        p.translate(v.ox, v.oy)
        p.scale(v.zoom, v.zoom)


def ants(p, rect, phase=0):
    """Selection outline: white/black dashes, 1 device px, exactly on pixel edges."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    r = QRectF(rect).adjusted(0, 0, -1, -1)
    p.setPen(QPen(QColor("#ffffff"), 1))
    p.drawRect(r)
    pen = QPen(QColor("#000000"), 1)
    pen.setDashPattern([4, 4])
    pen.setDashOffset(phase)
    p.setPen(pen)
    p.drawRect(r)
    p.restore()


def ants_path(p, path, phase=0):
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    p.setPen(QPen(QColor("#ffffff"), 1))
    p.drawPath(path)
    pen = QPen(QColor("#000000"), 1)
    pen.setDashPattern([4, 4])
    pen.setDashOffset(phase)
    p.setPen(pen)
    p.drawPath(path)
    p.restore()


def pill(p, view, dev_rect_anchor, text, below=True, inside_rect=None):
    """A dark rounded label with crisp text near a device rectangle (centred under it,
    or inside its bottom when there is no room)."""
    d = view.dpr()
    font = ui.ui_font(9)
    tw = ui.text_width(text, font, dpr=d)
    w = int(tw + 16)
    h = 20
    a = dev_rect_anchor
    cx = (a.left() + a.right() + 1) / 2.0 / d
    vw, vh = view.width(), view.height()
    x = max(2, min(vw - w - 2, cx - w / 2.0))
    y = (a.bottom() + 1) / d + 8 if below else a.top() / d - h - 8
    if y + h > vh - 2:
        y = (a.bottom() + 1) / d - h - 8
    if y < 2:
        y = 2
    p.save()
    p.resetTransform()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(20, 20, 20, 215))
    box = QRectF(round(x), round(y), w, h)
    p.drawRoundedRect(box, 3, 3)
    ui.draw_text(p, box.toRect(), Qt.AlignmentFlag.AlignCenter, text, QColor("#ffffff"), font)
    p.restore()
