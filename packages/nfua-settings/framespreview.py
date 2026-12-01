"""Personalisation > Window frames: a small live picture of the frame with the values on the page
(applied or still waiting for Apply). Drawn here from the setting values only: cheap, no theme build."""
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QSizePolicy, QWidget

import store

DEFAULTS = {"title_height": 60, "border": 2, "border_color": "#4c4e51", "title_active": "#000000",
            "title_inactive": "#2a2a2a", "text_active": "#ffffff", "text_inactive": "#aaaaaa",
            "title_alignment": "left", "accent_border": False, "accent_color": "#0078d7",
            "button_style": "current", "corner_radius": 0, "close_hover": "#c42b1c", "button_layout": "O|HMC"}


class FramePreview(QWidget):
    """An inactive window behind an active one, at half the device pixels (= logical px at 200 %)."""

    def __init__(self, win, getter):
        super().__init__()
        self.getter = getter
        self.setMinimumHeight(170)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if win is not None and hasattr(win, "changed"):
            win.changed.connect(self._changed)        # a bound slot: dropped when this widget is deleted

    def _changed(self, *_a):
        self.update()

    def value(self, key):
        try:
            v = self.getter(key)()
        except (store.Missing, Exception):
            v = None
        return DEFAULTS[key] if v is None else v

    def values(self):
        return {k: self.value(k) for k in DEFAULTS}

    def paintEvent(self, _e):
        v = self.values()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self._window(p, QRectF(10, 10, 300, 120), v, active=False)
        self._window(p, QRectF(70, 40, 320, 120), v, active=True)
        p.end()

    def _window(self, p, r, v, active):
        title_h = max(14, int(v["title_height"]) // 2)
        border = max(1, int(v["border"]) // 2)
        radius = min(int(v["corner_radius"]), title_h)
        edge = QColor(v["accent_color"] if active and v["accent_border"] else v["border_color"])
        bar = QColor(v["title_active"] if active else v["title_inactive"])
        ink = QColor(v["text_active"] if active else v["text_inactive"])
        path = QPainterPath()
        path.addRoundedRect(r, radius, radius) if radius else path.addRect(r)
        bottom = QPainterPath()
        bottom.addRect(QRectF(r.left(), r.top() + title_h, r.width(), r.height() - title_h))
        path = path.united(bottom)                   # only the top corners are round
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(edge)
        p.drawPath(path)
        inner = r.adjusted(border, border, -border, -border)
        p.save()
        clip = QPainterPath()
        ir = max(0, radius - border)
        clip.addRoundedRect(inner, ir, ir) if ir else clip.addRect(inner)
        clip = clip.united(_rect_path(QRectF(inner.left(), inner.top() + title_h, inner.width(), inner.height() - title_h)))
        p.setClipPath(clip)
        p.fillRect(QRectF(inner.left(), inner.top(), inner.width(), title_h), bar)
        p.fillRect(QRectF(inner.left(), inner.top() + title_h, inner.width(), inner.height() - title_h),
                   QColor("#ffffff") if bar.lightness() > 128 else QColor("#1f1f1f"))
        bw = 46 * title_h / 30.0
        x = inner.right()
        for i, glyph in enumerate(("close", "max", "min")):
            b = QRectF(x - bw, inner.top(), bw, title_h)
            x -= bw
            if active and i == 0 and v["button_style"] == "current":
                p.fillRect(b, QColor(v["close_hover"]))            # the close button as under the pointer
            if v["button_style"] == "outline":
                p.setPen(QPen(ink, 1))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(b.adjusted(3, 3, -3, -3))
            lit = QColor(v["accent_color"]) if active and i == 0 and v["button_style"] == "flat" else ink
            p.setPen(QPen(lit, 1))
            c = b.center()
            s = title_h / 6.0
            if glyph == "close":
                p.drawLine(QPointF(c.x() - s, c.y() - s), QPointF(c.x() + s, c.y() + s))
                p.drawLine(QPointF(c.x() - s, c.y() + s), QPointF(c.x() + s, c.y() - s))
            elif glyph == "max":
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(QRectF(c.x() - s, c.y() - s, 2 * s, 2 * s))
            else:
                p.drawLine(QPointF(c.x() - s, c.y()), QPointF(c.x() + s, c.y()))
        p.setPen(ink)
        f = QFont(self.font())
        f.setPixelSize(max(9, int(title_h * 0.4)))
        p.setFont(f)
        text_r = QRectF(inner.left() + 8, inner.top(), x - inner.left() - 16, title_h)
        align = {"left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignHCenter,
                 "right": Qt.AlignmentFlag.AlignRight}.get(v["title_alignment"], Qt.AlignmentFlag.AlignLeft)
        p.drawText(text_r, align | Qt.AlignmentFlag.AlignVCenter, "Active window" if active else "Inactive window")
        p.restore()


def _rect_path(r):
    path = QPainterPath()
    path.addRect(r)
    return path
