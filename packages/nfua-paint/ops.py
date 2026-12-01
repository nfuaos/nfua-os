"""Whole-picture operations (pure functions QImage -> QImage, used for undo/redo too)."""

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QTransform

F = QImage.Format


def rotate(img, degrees):
    """90 / 180 / 270 degrees clockwise: exact pixel moves."""
    d = degrees % 360
    if d == 0:
        return img.copy()
    return img.transformed(QTransform().rotate(d), Qt.TransformationMode.FastTransformation)


def flip(img, horizontal):
    try:
        return img.flipped(Qt.Orientation.Horizontal if horizontal else Qt.Orientation.Vertical)
    except AttributeError:
        return img.mirrored(horizontal, not horizontal)


def resize(img, w, h, smooth=True):
    w, h = max(1, int(w)), max(1, int(h))
    if (w, h) == (img.width(), img.height()):
        return img.copy()
    mode = Qt.TransformationMode.SmoothTransformation if smooth else Qt.TransformationMode.FastTransformation
    return img.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, mode)


def blank_like(img, w, h, fill):
    """A new picture of img's format, filled with `fill` (QColor; alpha 0 = transparent)."""
    fmt = img.format()
    if QColor(fill).alpha() < 255 and not img.hasAlphaChannel():
        fmt = F.Format_ARGB32
    out = QImage(max(1, w), max(1, h), fmt)
    out.fill(QColor(fill))
    return out


def canvas_size(img, w, h, ax, ay, fill):
    """New canvas w x h; the picture is placed by anchor (ax, ay) in 0, 1, 2 (left /
    centre / right, top / middle / bottom).  Pixels are copied exactly."""
    from document import blit
    out = blank_like(img, w, h, fill)
    x, y = canvas_offset(img, w, h, ax, ay)
    src = img if out.format() == img.format() else img.convertToFormat(out.format())
    blit(out, x, y, src)
    return out


def _half(d):
    """Centre offset; the odd pixel goes to the right / bottom when growing or shrinking."""
    return d // 2 if d >= 0 else -((-d) // 2)


def canvas_offset(img, w, h, ax, ay):
    x = (0, _half(w - img.width()), w - img.width())[ax]
    y = (0, _half(h - img.height()), h - img.height())[ay]
    return x, y


def skew(img, deg_h, deg_v, fill, smooth=True):
    """Skew horizontally / vertically by degrees (-89..89); the canvas grows to fit."""
    if not deg_h and not deg_v:
        return img.copy()
    sh = math.tan(math.radians(deg_h))
    sv = math.tan(math.radians(deg_v))
    t = QTransform(1, sv, sh, 1, 0, 0)          # x' = x + sh*y ; y' = sv*x + y
    r = t.mapRect(QRectF(0, 0, img.width(), img.height()))
    out = blank_like(img, int(math.ceil(r.width())), int(math.ceil(r.height())), fill)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, smooth)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, smooth)
    p.translate(-r.left(), -r.top())
    p.setTransform(t, True)
    p.drawImage(QPointF(0, 0), img)
    p.end()
    return out


def invert(img):
    out = img.copy()
    out.invertPixels()
    return out


def enlarge_to(img, w, h, fill):
    """Grow the canvas to at least w x h (top-left anchored)."""
    return canvas_size(img, max(w, img.width()), max(h, img.height()), 0, 0, fill)
