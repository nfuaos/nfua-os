"""The live graphs on the right of every tab: a title line (name, current value), a black or
white plot with grid lines, one or two series, and a bottom line ("60 Seconds", the low value).

A graph keeps no copy of the data: it reads its series from the sampler's history deques at
paint time, so a refresh is one `update()` per visible graph."""
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import QSizePolicy, QWidget

from nfua_common.qt import crisp

from . import look

SPAN = 60
NICE = (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8)


def nice_max(v, floor=1.0):
    """The next 'nice' top of an auto-scaled graph (1, 1.2, 1.5, 2 ... x 10^n)."""
    v = max(v, floor)
    p = 1.0
    while p * 10 <= v:
        p *= 10
    while p > v:
        p /= 10
    for n in NICE + (10,):
        if n * p >= v:
            return n * p
    return 10 * p


class Graph(QWidget):
    """series: list of (history deque getter, colour key, fill?) ; scale: 'pct' or 'auto'.
    top_text(top) / value_text() give the title-line texts."""

    def __init__(self, title, series, lk, scale="pct", fmt_top=None, value_text=None, size="medium",
                 floor=1.0):
        super().__init__()
        self.title = title
        self.series = series
        self.lk = lk
        self.scale = scale
        self.fmt_top = fmt_top or (lambda top: "100%")
        self.value_text = value_text
        self.floor = floor
        self.top = 100.0
        self.size_name = size
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.set_size(size)
        self.paints = 0

    def set_size(self, name):
        self.size_name = name
        h = {"large": 150, "medium": 100, "small": 64}.get(name, 100)
        self.setFixedHeight(self.lk.px(h + 34))
        self.update()

    def values(self, getter):
        h = getter()
        if not h:
            return []
        return list(h)[-SPAN:]

    def _background(self, plot, lh):
        """Plot background, grid, frame and the bottom line: drawn once per size and mode."""
        c = look.C
        key = (self.width(), self.height(), look.MODE["now"])
        if getattr(self, "_bg_key", None) == key:
            return self._bg
        px = self.lk.px
        pm = QPixmap(self.size())
        pm.fill(QColor(c["window"]))
        p = QPainter(pm)
        f = self.lk.font(11)
        w, h = self.width(), self.height()
        p.fillRect(plot, QColor(c["graph_bg"]))
        p.setPen(QPen(QColor(c["graph_grid"]), max(1, px(1) // 2)))
        for i in range(1, 10):
            y = int(plot.top() + plot.height() * i / 10.0)
            p.drawLine(int(plot.left()), y, int(plot.right()), y)
        for i in range(1, 6):
            x = int(plot.left() + plot.width() * i / 6.0)
            p.drawLine(x, int(plot.top()), x, int(plot.bottom()))
        p.setPen(QPen(QColor(c["graph_frame"]), max(1, px(1) // 2)))
        p.drawRect(plot)
        crisp.draw_text(p, QRectF(px(2), h - lh, w / 2, lh), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        "60 Seconds", QColor(c["graph_text"]), f)
        crisp.draw_text(p, QRectF(0, h - lh, w - px(2), lh), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                        "0", QColor(c["graph_text"]), f)
        p.end()
        self._bg_key, self._bg = key, pm
        return pm

    def paintEvent(self, _ev):
        self.paints += 1
        c = look.C
        px = self.lk.px
        f = self.lk.font(11)
        lh = px(16)
        w, h = self.width(), self.height()
        plot = QRectF(px(1), lh + px(1), w - px(2), h - 2 * lh - px(2))
        bg = self._background(plot, lh)
        p = QPainter(self)
        p.drawPixmap(0, 0, bg)
        data = [self.values(g) for g, _c, _f in self.series]
        if self.scale == "auto":
            peak = max([max(d) if d else 0 for d in data] + [0])
            self.top = nice_max(peak * 1.05, self.floor)
        else:
            self.top = 100.0
        right = self.fmt_top(self.top)
        title = self.title
        if self.value_text:
            title = "%s   %s" % (title, self.value_text())
        tw = max(0, w - crisp.text_width(right, f, self) - px(10))
        crisp.draw_text(p, QRectF(px(2), 0, tw, lh), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        crisp.elide(title, f, 1.0, tw), QColor(c["graph_text"]), f)
        crisp.draw_text(p, QRectF(0, 0, w - px(2), lh), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                        right, QColor(c["graph_text"]), f)
        inner = plot.adjusted(1, 1, -1, -1)
        p.setClipRect(inner)
        step = inner.width() / float(SPAN - 1)
        for (getter, ckey, fill), vals in zip(self.series, data):
            if len(vals) < 2:
                continue
            col = QColor(c[ckey])
            x0 = inner.right() - step * (len(vals) - 1)
            pts = [QPointF(x0 + step * i, inner.bottom() - inner.height() *
                           max(0.0, min(1.0, v / self.top if self.top else 0))) for i, v in enumerate(vals)]
            if fill:
                fc = QColor(col)
                fc.setAlpha(60)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(fc)
                p.drawPolygon(QPolygonF(pts + [QPointF(inner.right(), inner.bottom()),
                                               QPointF(x0, inner.bottom())]))
                p.setBrush(Qt.BrushStyle.NoBrush)
            pen = QPen(col)
            pen.setWidth(max(1, int(round(self.lk.s))))
            p.setPen(pen)
            p.drawPolyline(QPolygonF(pts))
        p.end()
