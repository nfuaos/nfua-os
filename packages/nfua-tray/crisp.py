"""Hard-pixel UI text at 200%: text is drawn 1:1 in device pixels with a hinted pixel-size font
(into a QImage with devicePixelRatio 1, then blitted), like the editor.  Qt's own 2x text scaling
places hard-pixel glyphs on a half-pixel grid and squeezes them ("Format" looks uneven).

Copied from nfua-notepad/crisp.py (device_font / draw_text / text_width / CrispLabel)."""

import math

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen, QPolygonF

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
