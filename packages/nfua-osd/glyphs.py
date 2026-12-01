"""The panel's line glyphs, drawn with QPainter (no icon font and no
copied artwork).

    draw(painter, name, cx, cy, size, colour)

Names: speaker0..speaker3 (no wave .. three waves, picked by level), mute, sun,
prev, next, play, pause; airplane, airplane_off, touchpad, touchpad_off (the drawn stand-ins of
the icon slots osd.airplane-on / -off and osd.touchpad-on / -off until the user assigns pictures). `size` is the box in device pixels; strokes are about 1/12 of it."""

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen


def speaker_name(level, muted):
    if muted:
        return "mute"
    if level <= 0:
        return "speaker0"
    if level < 33:
        return "speaker1"
    if level < 67:
        return "speaker2"
    return "speaker3"


def draw(p, name, cx, cy, size, colour):
    fn = _GLYPHS.get(name)
    if fn is None:
        return False
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.translate(cx, cy)
    k = size / 24.0
    p.scale(k, k)                            # a 24 x 24 box centred on 0, 0
    pen = QPen(QColor(colour), 1.5)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    fn(p, QColor(colour))
    p.restore()
    return True


def _body(p):
    path = QPainterPath(QPointF(-10.5, -3.5))
    path.lineTo(-6, -3.5)
    path.lineTo(-0.5, -9)
    path.lineTo(-0.5, 9)
    path.lineTo(-6, 3.5)
    path.lineTo(-10.5, 3.5)
    path.closeSubpath()
    p.drawPath(path)


def _waves(p, n):
    for i in range(n):
        r = 3.5 + i * 3.5
        path = QPainterPath()
        box = QRectF(-0.5 - r + 1.5, -r, 2 * r, 2 * r)
        path.arcMoveTo(box, -50)
        path.arcTo(box, -50, 100)
        p.drawPath(path)


def _speaker(n):
    def fn(p, c):
        _body(p)
        _waves(p, n)
    return fn


def _mute(p, c):
    _body(p)
    p.drawLine(QPointF(3.5, -4), QPointF(11, 3.5))
    p.drawLine(QPointF(11, -4), QPointF(3.5, 3.5))


def _sun(p, c):
    p.drawEllipse(QPointF(0, 0), 4.75, 4.75)
    for i in range(8):
        a = i * math.pi / 4
        p.drawLine(QPointF(7.5 * math.cos(a), 7.5 * math.sin(a)),
                   QPointF(11 * math.cos(a), 11 * math.sin(a)))


def _fill(p, c):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(c))


def _tri(p, pts):
    path = QPainterPath(QPointF(*pts[0]))
    for x, y in pts[1:]:
        path.lineTo(x, y)
    path.closeSubpath()
    p.drawPath(path)


def _play(p, c):
    _fill(p, c)
    _tri(p, [(-5, -8), (8, 0), (-5, 8)])


def _pause(p, c):
    _fill(p, c)
    p.drawRect(QRectF(-6, -8, 4, 16))
    p.drawRect(QRectF(2, -8, 4, 16))


def _prev(p, c):
    _fill(p, c)
    p.drawRect(QRectF(-8, -7, 2.5, 14))
    _tri(p, [(7, -7), (-4.5, 0), (7, 7)])


def _next(p, c):
    _fill(p, c)
    p.drawRect(QRectF(5.5, -7, 2.5, 14))
    _tri(p, [(-7, -7), (4.5, 0), (-7, 7)])


def _airplane(p, c):
    """A plane seen from above, nose up (outline)."""
    right = [(1.4, -8.6), (1.4, -3.2), (10.5, 2.2), (10.5, 4.2), (1.4, 1.6), (1.4, 6.4),
             (4.6, 8.8), (4.6, 10.4), (0, 9.2)]
    path = QPainterPath(QPointF(0, -10.8))
    path.cubicTo(QPointF(0.9, -10.8), QPointF(1.4, -9.8), QPointF(*right[0]))
    for x, y in right[1:]:
        path.lineTo(x, y)
    for x, y in reversed(right[1:-1]):
        path.lineTo(-x, y)
    path.lineTo(-1.4, -8.6)
    path.cubicTo(QPointF(-1.4, -9.8), QPointF(-0.9, -10.8), QPointF(0, -10.8))
    path.closeSubpath()
    p.drawPath(path)


def _touchpad(p, c):
    """A touchpad: a rounded pad with its two buttons along the bottom."""
    path = QPainterPath()
    path.addRoundedRect(QRectF(-9.5, -8, 19, 16), 2, 2)
    p.drawPath(path)
    p.drawLine(QPointF(-9.5, 3.5), QPointF(9.5, 3.5))
    p.drawLine(QPointF(0, 3.5), QPointF(0, 8))


def _slashed(fn):
    def draw(p, c):
        fn(p, c)
        p.drawLine(QPointF(-11, -11), QPointF(11, 11))
    return draw


_GLYPHS = {"speaker0": _speaker(0), "speaker1": _speaker(1), "speaker2": _speaker(2),
           "speaker3": _speaker(3), "mute": _mute, "sun": _sun, "play": _play, "pause": _pause,
           "prev": _prev, "next": _next, "airplane": _airplane,
           "airplane_off": _slashed(_airplane), "touchpad": _touchpad,
           "touchpad_off": _slashed(_touchpad)}
NAMES = tuple(_GLYPHS)
