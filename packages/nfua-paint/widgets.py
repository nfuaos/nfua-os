"""Bars of the Paint window: tool buttons, the colour bar, the status bar, zoom slider."""

import math

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QAbstractButton, QHBoxLayout, QWidget

import ui

# The 28 default colours (2 rows of 14); every swatch can be edited
# (double-click), the edited palette is kept in the settings.
PALETTE = ["#000000", "#808080", "#800000", "#808000", "#008000", "#008080", "#000080", "#800080",
           "#808040", "#004040", "#0080ff", "#004080", "#4000ff", "#804000",
           "#ffffff", "#c0c0c0", "#ff0000", "#ffff00", "#00ff00", "#00ffff", "#0000ff", "#ff00ff",
           "#ffff80", "#00ff80", "#80ffff", "#8080ff", "#ff0080", "#ff8040"]


class ToolButton(QAbstractButton):
    """Flat square button with one of our line icons (or a symbol slot of the library) and an optional
    drop-down arrow."""

    def __init__(self, icon, tip, parent=None, size=34, checkable=False, glyph=None, menu=None, text=None):
        super().__init__(parent)
        self.icon_name = icon
        self.glyph = glyph
        self.text_ = text
        self.menu_ = menu
        self.setToolTip(tip)
        self.setCheckable(checkable)
        w = size + (10 if menu is not None else 0)
        if text:
            w = int(ui.text_width(text, ui.ui_font(9)) + 16 + (size - 6 if (icon or glyph) else 0))
        self.setFixedSize(w, size)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._hover = False
        if menu is not None:
            self.clicked.connect(self._show_menu)

    def _show_menu(self):
        self.menu_.exec(self.mapToGlobal(self.rect().bottomLeft()))

    def enterEvent(self, ev):
        self._hover = True
        self.update()

    def leaveEvent(self, ev):
        self._hover = False
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        r = self.rect()
        if self.isDown():
            p.fillRect(r, ui.C_PRESS)
        elif self.isChecked():
            p.fillRect(r, ui.C_CHECKED)
            p.fillRect(QRect(r.x(), r.bottom() - 1, r.width(), 2), ui.C_ACCENT)
        elif self._hover and self.isEnabled():
            p.fillRect(r, ui.C_HOVER)
        col = ui.C_TEXT if self.isEnabled() else ui.C_DIS
        s = self.height()
        icon_box = QRectF(6, 6, s - 12, s - 12)
        if self.text_:
            x = 8
            if self.icon_name or self.glyph:
                icon_box = QRectF(6, 7, s - 14, s - 14)
                x = s - 4
            ui.draw_text(p, QRect(x, 0, self.width() - x - 4, s), Qt.AlignmentFlag.AlignVCenter, self.text_, col)
        if self.glyph:
            ui.draw_glyph(p, self.glyph, icon_box.center().x(), icon_box.center().y(), icon_box.height() * 0.85, col)
        elif self.icon_name:
            ui.draw_tool_icon(p, self.icon_name, icon_box, col, accent=getattr(self, "accent", None))
        if self.menu_ is not None:
            cx, cy = self.width() - 7, s / 2 + 1
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawPolygon(QPolygonF([QPointF(cx - 3, cy - 1.5), QPointF(cx + 3, cy - 1.5), QPointF(cx, cy + 2)]))
        p.end()


class Separator(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(9, 30)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(4, 3, 1, self.height() - 6, ui.C_BORDER)
        p.end()


class ColorBox(QWidget):
    """The colour box along the bottom, colour 1 over colour 2 on the left
    (click to edit; X swaps), then the 2 x 14 palette (left click = colour 1, right click =
    colour 2, double-click = edit that swatch)."""
    pick = pyqtSignal(int, QColor)           # slot 1/2, colour
    edit = pyqtSignal(int)                   # colour dialog for colour 1/2
    edit_swatch = pyqtSignal(int)            # colour dialog for palette swatch i

    SW = 16
    GAP = 2
    COLS = 14
    X0 = 52

    def __init__(self, win, palette):
        super().__init__()
        self.win = win
        self.palette_ = list(palette)
        self._hover = None
        self.setMouseTracking(True)
        self.setFixedSize(self.X0 + self.COLS * (self.SW + self.GAP), 2 * (self.SW + self.GAP) + 4)

    def sizeHint(self):
        return self.size()

    def _c1(self):
        return QRect(4, 2, 24, 24)

    def _c2(self):
        return QRect(18, 12, 24, 24)

    def _swatch_rect(self, i):
        row, col = divmod(i, self.COLS)
        return QRect(self.X0 + col * (self.SW + self.GAP), 2 + row * (self.SW + self.GAP), self.SW, self.SW)

    def _hit(self, pos):
        p = pos.toPoint()
        if self._c1().contains(p):
            return ("c", 1)
        if self._c2().contains(p):
            return ("c", 2)
        for i in range(len(self.palette_)):
            if self._swatch_rect(i).adjusted(-1, -1, 1, 1).contains(p):
                return ("p", i)
        return None

    def paintEvent(self, ev):
        p = QPainter(self)
        self._draw_color(p, self._c2(), self.win.color2, self._hover == ("c", 2))
        self._draw_color(p, self._c1(), self.win.color1, self._hover == ("c", 1))
        for i, hexc in enumerate(self.palette_):
            self._draw_color(p, self._swatch_rect(i), QColor(hexc), self._hover == ("p", i))
        p.end()

    def _draw_color(self, p, r, c, hover=False):
        if c.alpha() < 255:
            p.fillRect(r, QColor("#ffffff"))
            h = r.height() // 2
            p.fillRect(QRect(r.x(), r.y(), r.width() // 2, h), QColor("#cccccc"))
            p.fillRect(QRect(r.x() + r.width() // 2, r.y() + h, r.width() - r.width() // 2, r.height() - h),
                       QColor("#cccccc"))
        p.fillRect(r, c)
        p.setPen(ui.C_SWATCH_HOVER if hover else ui.C_SWATCH_EDGE)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r.adjusted(0, 0, -1, -1))

    def mouseMoveEvent(self, ev):
        h = self._hit(ev.position())
        if h != self._hover:
            self._hover = h
            self.update()
            if h and h[0] == "p":
                self.setToolTip(QColor(self.palette_[h[1]]).name().upper() +
                                "  (left: colour 1, right: colour 2, double-click: edit)")
            elif h:
                self.setToolTip(f"Colour {h[1]} \u2013 click to edit (X swaps, D black and white)")
            else:
                self.setToolTip("")

    def leaveEvent(self, ev):
        self._hover = None
        self.update()

    def mousePressEvent(self, ev):
        h = self._hit(ev.position())
        if h is None:
            return
        if h[0] == "c":
            self.edit.emit(h[1])
            return
        self.pick.emit(2 if ev.button() == Qt.MouseButton.RightButton else 1, QColor(self.palette_[h[1]]))

    def mouseDoubleClickEvent(self, ev):
        h = self._hit(ev.position())
        if h is not None and h[0] == "p" and ev.button() == Qt.MouseButton.LeftButton:
            self.edit_swatch.emit(h[1])


# choices the small options box under the tools offers; the option bar at
# the top has the exact numbers
BOX_CHOICES = {
    "pencil": ("size", [1, 2, 3, 5]),
    "brush": ("size", [2, 4, 8, 14, 22]),
    "highlighter": ("size", [8, 14, 20, 30]),
    "eraser": ("size", [4, 8, 16, 28]),
    "line": ("size", [1, 2, 3, 5, 8]),
    "arrow": ("size", [2, 3, 5, 8]),
    "rect": ("size", [1, 2, 3, 5]),
    "ellipse": ("size", [1, 2, 3, 5]),
    "text": ("size", [16, 24, 32, 48, 72]),
    "fill": ("tol", [0, 5, 10, 25, 50]),
    "blur": ("size", [4, 8, 12, 20]),
    "pixelate": ("size", [6, 10, 16, 24]),
}


class OptionsBox(QWidget):
    """Small framed box under the tools: line widths, shape fill style, text sizes ..."""
    changed = pyqtSignal(str)                # tool name

    ROW = 16

    def __init__(self, win, width):
        super().__init__()
        self.win = win
        self.tool = None
        self.setFixedSize(width, 150)
        self.setMouseTracking(True)

    def set_tool(self, name):
        self.tool = name
        self.update()

    def _rows(self):
        """[(kind, key, value, QRect)]"""
        out = []
        y = 4
        if self.tool in ("rect", "ellipse"):
            for m in ("outline", "both", "fill"):
                out.append(("mode", "mode", m, QRect(4, y, self.width() - 8, 20)))
                y += 22
            y += 4
        spec = BOX_CHOICES.get(self.tool)
        if spec:
            key, values = spec
            for v in values:
                out.append(("size" if key == "size" and self.tool not in ("text", "blur", "pixelate") else "label",
                            key, v, QRect(4, y, self.width() - 8, self.ROW)))
                y += self.ROW + 2
        return out

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), ui.C_DEEP)
        p.setPen(ui.C_BORDER)
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if self.tool is None:
            p.end()
            return
        o = self.win.opts(self.tool)
        for kind, key, val, r in self._rows():
            sel = o.get(key) == val
            if sel:
                p.fillRect(r, ui.C_ACCENT)
            fg = ui.C_TEXT
            if kind == "size":
                t = max(1.0, min(12.0, val / 2.0))
                p.fillRect(QRectF(r.x() + 6, r.center().y() + 0.5 - t / 2, r.width() - 12, t), fg)
            elif kind == "mode":
                box = QRectF(r.x() + 10, r.y() + 3, r.width() - 20, r.height() - 6)
                p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                if val in ("both", "fill"):
                    p.fillRect(box, ui.C_FILLBOX)
                if val in ("outline", "both"):
                    p.setPen(QPen(fg, 2))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRect(box.adjusted(1, 1, -1, -1))
            else:
                unit = " %" if key == "tol" else " px"
                ui.draw_text(p, r, Qt.AlignmentFlag.AlignCenter, f"{val}{unit}", fg, ui.ui_font(8))
        p.end()

    def mousePressEvent(self, ev):
        if self.tool is None:
            return
        for _kind, key, val, r in self._rows():
            if r.contains(ev.position().toPoint()):
                self.win.opts(self.tool)[key] = val
                self.update()
                self.changed.emit(self.tool)
                return

    def mouseMoveEvent(self, ev):
        tips = {"outline": "Outline (colour 1)", "both": "Outline + fill (colour 2)", "fill": "Filled (colour 1)"}
        for _kind, key, val, r in self._rows():
            if r.contains(ev.position().toPoint()):
                self.setToolTip(tips.get(val, f"{val}{' %' if key == 'tol' else ' px'}") if isinstance(val, str) or
                                True else "")
                return
        self.setToolTip("")


class ZoomSlider(QWidget):
    """Log-scale zoom slider (1 % .. 6400 %) with 100 % in the middle-ish."""
    zoomed = pyqtSignal(float)
    LO, HI = math.log(0.01), math.log(64.0)

    def __init__(self):
        super().__init__()
        self.setFixedSize(120, 20)
        self.z = 1.0
        self._drag = False

    def set_zoom(self, z):
        self.z = z
        self.update()

    def _x(self, z):
        t = (math.log(max(0.01, min(64.0, z))) - self.LO) / (self.HI - self.LO)
        return 6 + t * (self.width() - 12)

    def _z(self, x):
        t = max(0.0, min(1.0, (x - 6) / (self.width() - 12)))
        z = math.exp(self.LO + t * (self.HI - self.LO))
        if abs(math.log(z)) < 0.06:
            z = 1.0
        return z

    def paintEvent(self, ev):
        p = QPainter(self)
        y = self.height() // 2
        p.fillRect(6, y, self.width() - 12, 1, ui.C_GREY)
        x1 = int(self._x(1.0))
        p.fillRect(x1, y - 3, 1, 7, ui.C_GREY)
        x = int(round(self._x(self.z)))
        p.fillRect(x - 3, y - 7, 6, 14, ui.C_DIM if not self._drag else ui.C_TEXT)
        p.end()

    def mousePressEvent(self, ev):
        self._drag = True
        self.zoomed.emit(self._z(ev.position().x()))

    def mouseMoveEvent(self, ev):
        if self._drag:
            self.zoomed.emit(self._z(ev.position().x()))

    def mouseReleaseEvent(self, ev):
        self._drag = False
        self.update()


class StatusBar(QWidget):
    """Pointer position, selection / crop size, picture size, file size, zoom."""
    zoom_menu = pyqtSignal()

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setFixedHeight(26)
        self.pos_text = ""
        self.sel_text = ""
        self.size_text = ""
        self.file_text = ""
        self.note = ""
        self.zoom_text = "100%"
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(2)
        lay.addStretch(1)
        self.minus = ToolButton(None, "Zoom out (Ctrl+minus)", size=22, glyph=ui.G_ZOOM_OUT)
        self.plus = ToolButton(None, "Zoom in (Ctrl+plus)", size=22, glyph=ui.G_ZOOM_IN)
        self.slider = ZoomSlider()
        self._zoom_label_w = 52
        lay.addSpacing(self._zoom_label_w)
        lay.addWidget(self.minus)
        lay.addWidget(self.slider)
        lay.addWidget(self.plus)

    def set(self, **kw):
        changed = False
        for k, v in kw.items():
            if getattr(self, k) != v:
                setattr(self, k, v)
                changed = True
        if changed:
            self.update()

    def _cells(self):
        return [(QRect(8, 0, 150, self.height()), self.pos_text, "pos"),
                (QRect(166, 0, 190, self.height()), self.sel_text, "sel"),
                (QRect(364, 0, 170, self.height()), self.size_text, "size"),
                (QRect(542, 0, 110, self.height()), self.file_text, "file")]

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), ui.C_TITLE)
        p.fillRect(0, 0, self.width(), 1, ui.C_LINE)
        f = ui.ui_font(9)
        flags = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        cells = self._cells()
        right_edge = self.minus.x() - self._zoom_label_w - 8
        for r, text, key in cells:
            if r.right() > right_edge:
                break
            if text:
                self._icon(p, key, r)
                ui.draw_text(p, r.adjusted(22, 0, 0, 0), flags, text, ui.C_DIM, f)
            p.fillRect(r.right() + 4, 5, 1, self.height() - 10, ui.C_LINE)
        last = cells[-1][0].right() + 14
        if self.note and right_edge - last > 60:
            ui.draw_text(p, QRect(last, 0, right_edge - last, self.height()), flags,
                         _elide(self.note, f, right_edge - last), ui.C_DIM, f)
        zr = QRect(self.minus.x() - self._zoom_label_w - 4, 0, self._zoom_label_w, self.height())
        ui.draw_text(p, zr, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self.zoom_text, ui.C_TEXT, f)
        p.end()

    def _icon(self, p, key, r):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(ui.C_GREY, 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy = r.x() + 8, r.center().y() + 0.5
        if key == "pos":
            p.drawLine(QPointF(cx - 6, cy), QPointF(cx + 6, cy))
            p.drawLine(QPointF(cx, cy - 6), QPointF(cx, cy + 6))
        elif key == "sel":
            pen = QPen(ui.C_GREY, 1.2)
            pen.setDashPattern([2, 1.5])
            p.setPen(pen)
            p.drawRect(QRectF(cx - 6, cy - 5, 12, 10))
        elif key == "size":
            p.drawRect(QRectF(cx - 6, cy - 5, 12, 10))
            p.drawLine(QPointF(cx - 3, cy + 2), QPointF(cx + 3, cy - 2))
        else:
            p.drawPolyline(QPolygonF([QPointF(cx - 4, cy - 6), QPointF(cx + 2, cy - 6), QPointF(cx + 5, cy - 3),
                                      QPointF(cx + 5, cy + 6), QPointF(cx - 4, cy + 6), QPointF(cx - 4, cy - 6)]))
        p.restore()

    def mousePressEvent(self, ev):
        zr = QRect(self.minus.x() - self._zoom_label_w - 4, 0, self._zoom_label_w + 4, self.height())
        if zr.contains(ev.position().toPoint()):
            self.zoom_menu.emit()


def _elide(text, font, width):
    out = text
    while out and ui.text_width(out, font) > width:
        out = out[:-2]
    return out + ("…" if out != text else "")


class Bar(QWidget):
    """Plain dark strip."""

    def __init__(self, color=None, line_bottom=True):
        super().__init__()
        self.role = color if isinstance(color, str) else "C_TITLE"     # name of a ui.C_* colour
        self.line_bottom = line_bottom

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), getattr(ui, self.role))
        if self.line_bottom:
            p.fillRect(0, self.height() - 1, self.width(), 1, ui.C_LINE)
        p.end()

