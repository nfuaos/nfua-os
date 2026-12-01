"""Hard-pixel UI text at 200%: text is drawn 1:1 in device pixels with a hinted pixel-size font
(into a QImage with devicePixelRatio 1, then blitted), like the editor.  Qt's own 2x text scaling
places hard-pixel glyphs on a half-pixel grid and squeezes them ("Format" looks uneven).

Used by the app style (labels, buttons, check boxes, group boxes, menu bar), the popup menus
(NPMenu paints itself) and the status bar."""

import math

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QMenu, QStyle, QStyleOptionMenuItem

_font_cache = {}


def device_font(font, dpr):
    """Pixel-size, fully hinted, non-antialiased copy of ``font`` for device pixels."""
    key = (font.key(), dpr)
    f = _font_cache.get(key)
    if f is None:
        f = QFont(font)
        if font.pixelSize() > 0:
            px = font.pixelSize() * dpr
        else:
            px = font.pointSizeF() * 96.0 * dpr / 72.0
        f.setPixelSize(max(4, int(round(px))))
        f.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
        f.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        f.setKerning(False)
        _font_cache[key] = f
    return f


def _dpr(painter):
    dev = painter.device()
    try:
        return dev.devicePixelRatioF() if dev is not None else 1.0
    except AttributeError:
        return 1.0


def draw_text(painter, rect, flags, text, color, font=None):
    """Draw ``text`` in logical ``rect`` with Qt alignment ``flags`` in hard pixels."""
    if not text:
        return
    d = _dpr(painter)
    font = font or painter.font()
    t = painter.worldTransform()
    if d <= 1.0 or not t.isTranslating() and not t.isIdentity() or t.m11() != 1 or t.m22() != 1:
        painter.save()
        painter.setPen(QPen(color))
        painter.setFont(font)
        painter.drawText(QRectF(rect), int(flags), text)
        painter.restore()
        return
    r = QRectF(rect)
    dev_rect = QRect(int(math.floor(r.x() * d)), int(math.floor(r.y() * d)),
                     max(1, int(math.ceil(r.width() * d))), max(1, int(math.ceil(r.height() * d))))
    df = device_font(font, d)
    fm = QFontMetrics(df)
    need = fm.boundingRect(QRect(0, 0, dev_rect.width(), dev_rect.height()), int(flags), text)
    area = need.united(QRect(0, 0, dev_rect.width(), dev_rect.height())).adjusted(-2, -2, 2, 2)
    img = QImage(area.width(), area.height(), QImage.Format.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(1.0)
    img.fill(0)
    p = QPainter(img)
    p.setFont(df)
    p.setPen(QPen(color))
    p.translate(-area.x(), -area.y())
    p.drawText(QRect(0, 0, dev_rect.width(), dev_rect.height()), int(flags), text)
    p.end()
    img.setDevicePixelRatio(d)
    painter.drawImage(QPointF((dev_rect.x() + area.x()) / d, (dev_rect.y() + area.y()) / d), img)


def text_width(text, font, widget):
    d = widget.devicePixelRatioF() if widget is not None else 1.0
    return QFontMetrics(device_font(font, d)).horizontalAdvance(text) / d


class NPMenu(QMenu):
    """QMenu that paints itself: classic flat menu look with hard-pixel text."""
    COLORS = {
        False: dict(bg="#f2f2f2", border="#8c8c8c", text="#000000", dis="#6d6d6d", sel="#91c9f7",
                    sel_dis="#e6e6e6", sep="#d7d7d7"),
        True: dict(bg="#2b2b2b", border="#a0a0a0", text="#ffffff", dis="#6d6d6d", sel="#414141",
                   sel_dis="#353535", sep="#808080"),
    }
    dark = False

    def __init__(self, title="", parent=None):
        super().__init__(title, parent)

    def submenu(self, title):
        m = NPMenu(title, self)
        self.addMenu(m)
        return m

    def sizeHint(self):
        s = super().sizeHint()
        # room for the label column, the shortcut column and the submenu arrow in hard-pixel text
        widest_sc = 0
        arrow = 0
        for a in self.actions():
            if a.isSeparator() or not a.isVisible():
                continue
            sc = a.text().partition("\t")[2] or a.shortcut().toString(a.shortcut().SequenceFormat.NativeText)
            if sc:
                widest_sc = max(widest_sc, text_width(sc, self.font(), self))
            if a.menu() is not None:
                arrow = 20
        want = int(math.ceil(self._shortcut_x(self.font()) + widest_sc + 24 + arrow))
        if not widest_sc:
            want -= 32
        if want > s.width():
            s.setWidth(want)
        return s

    def paintEvent(self, ev):
        from notepad import NPStyle
        c = {k: QColor(v) for k, v in self.COLORS[NPMenu.dark].items()}
        p = QPainter(self)
        p.fillRect(self.rect(), c["bg"])
        p.setPen(c["border"])
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        font = self.font()
        show_mn = NPStyle.mnemonics
        active = self.activeAction()
        for a in self.actions():
            if not a.isVisible():
                continue
            r = self.actionGeometry(a)
            if not r.intersects(ev.rect()):
                continue
            if a.isSeparator():
                y = r.center().y()
                p.fillRect(QRect(28, y, self.width() - 30, 1), c["sep"])
                continue
            enabled = a.isEnabled()
            if a is active:
                p.fillRect(r.adjusted(2 if r.left() < 2 else 0, 0, -2 if r.right() > self.width() - 3 else 0, 0),
                           c["sel"] if enabled else c["sel_dis"])
            col = c["text"] if enabled else c["dis"]
            if a.isCheckable() and a.isChecked():
                self._check(p, QRect(r.x() + 8, r.y(), 16, r.height()), col)
            label, _, sc = a.text().partition("\t")
            if not sc and not a.shortcut().isEmpty():
                sc = a.shortcut().toString(a.shortcut().SequenceFormat.NativeText)
            flags = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft | \
                (Qt.TextFlag.TextShowMnemonic if show_mn else Qt.TextFlag.TextHideMnemonic)
            draw_text(p, QRect(r.x() + 30, r.y(), r.width() - 30, r.height()), flags, label, col, font)
            if sc:
                x = self._shortcut_x(font)          # one left-aligned column
                draw_text(p, QRect(x, r.y(), r.right() - x, r.height()),
                          Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, sc, col, font)
            if a.menu() is not None:
                self._arrow(p, r.right() - 12, r.center().y(), col)
        p.end()

    def _shortcut_x(self, font):
        best = 0
        for a in self.actions():
            if a.isSeparator():
                continue
            label = a.text().partition("\t")[0].replace("&", "")
            best = max(best, text_width(label, font, self))
        return int(30 + best + 32)

    @staticmethod
    def _check(p, r, col):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        pen = QPen(col, 1.5)
        p.setPen(pen)
        cx, cy = r.center().x(), r.center().y()
        p.drawPolyline(QPolygonF([QPointF(cx - 4, cy), QPointF(cx - 1.5, cy + 3), QPointF(cx + 4, cy - 3.5)]))
        p.restore()

    @staticmethod
    def _arrow(p, x, y, col):
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPolygon(QPolygonF([QPointF(x - 2, y - 4), QPointF(x + 2, y), QPointF(x - 2, y + 4)]))
        p.restore()


from PyQt6.QtCore import QSize
from PyQt6.QtWidgets import QLabel


class CrispLabel(QLabel):
    """QLabel for (word-wrapped) plain text drawn in hard pixels.  A word-wrapped QLabel paints
    through Qt's rich-text engine, which never reaches the style, so it would stay squeezed."""

    def _flags(self):
        f = int(self.alignment())
        if self.wordWrap():
            f |= int(Qt.TextFlag.TextWordWrap)
        return f

    def _dev(self):
        d = self.devicePixelRatioF() or 1.0
        return d, QFontMetrics(device_font(self.font(), d))

    def _text_size(self, width):
        d, fm = self._dev()
        w = int(width * d) if width > 0 else 100000
        r = fm.boundingRect(QRect(0, 0, w, 1000000), self._flags(), self.text())
        return math.ceil(r.width() / d), math.ceil(r.height() / d)

    def hasHeightForWidth(self):
        return self.wordWrap()

    def heightForWidth(self, w):
        m = self.contentsMargins()
        return self._text_size(w - m.left() - m.right())[1] + m.top() + m.bottom() + 1

    def sizeHint(self):
        m = self.contentsMargins()
        w, h = self._text_size(0)
        if self.wordWrap():
            w = min(w, 520)
            h = self._text_size(w)[1]
        return QSize(w + m.left() + m.right() + 2, h + m.top() + m.bottom() + 1)

    def minimumSizeHint(self):
        if self.wordWrap():
            s = self.sizeHint()
            return QSize(min(s.width(), 200), self.heightForWidth(min(s.width(), 200)))
        return self.sizeHint()

    def paintEvent(self, ev):
        p = QPainter(self)
        color = self.palette().color(self.foregroundRole())
        draw_text(p, self.contentsRect(), self._flags(), self.text(), color, self.font())
        p.end()
