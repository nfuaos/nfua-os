"""Blur and pixelate for hiding personal data (Pillow's C blur when available)."""

import math

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QImage

F = QImage.Format


def _to_pil(img):
    from PIL import Image
    img = img.convertToFormat(F.Format_ARGB32)
    b = img.constBits()
    b.setsize(img.sizeInBytes())
    return Image.frombuffer("RGBA", (img.width(), img.height()), bytes(b), "raw", "BGRA", img.bytesPerLine(), 1)


def _from_pil(pim, fmt):
    data = pim.tobytes("raw", "BGRA")
    out = QImage(data, pim.width, pim.height, pim.width * 4, F.Format_ARGB32).copy()
    return out.convertToFormat(fmt) if fmt != F.Format_ARGB32 else out


def blurred(img, rect, radius):
    """The pixels of `rect` blurred (Gaussian, radius px), read with a margin around it so
    the edges are not darkened.  Returns a QImage of rect's size in img's format."""
    r = QRect(rect).intersected(img.rect())
    if r.isEmpty():
        return None
    m = int(math.ceil(radius * 3)) + 2
    src_r = r.adjusted(-m, -m, m, m).intersected(img.rect())
    src = img.copy(src_r)
    try:
        from PIL import ImageFilter
        pim = _to_pil(src).filter(ImageFilter.GaussianBlur(radius))
        out = _from_pil(pim, img.format())
    except ImportError:
        out = _qt_blur(src, radius)
    return out.copy(r.translated(-src_r.x(), -src_r.y()))


def _qt_blur(img, radius):
    """Fallback without Pillow: down- and up-scaling twice (smooth)."""
    k = max(1.0, radius / 1.5)
    w, h = img.width(), img.height()
    out = img
    for _ in range(2):
        small = out.scaled(max(1, int(w / k)), max(1, int(h / k)), Qt.AspectRatioMode.IgnoreAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
        out = small.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return out.convertToFormat(img.format())


def pixelated(img, rect, block):
    """The pixels of `rect` as blocks of block x block px (each the average colour),
    aligned to the picture grid so neighbouring areas line up."""
    r = QRect(rect).intersected(img.rect())
    if r.isEmpty():
        return None
    # a block larger than the picture is one block either way: clamp so sizes stay small
    b = max(2, min(int(block), max(img.width(), img.height(), 2)))
    gx0 = (r.left() // b) * b
    gy0 = (r.top() // b) * b
    gx1 = min(img.width(), ((r.right() + 1 + b - 1) // b) * b)
    gy1 = min(img.height(), ((r.bottom() + 1 + b - 1) // b) * b)
    src = img.copy(gx0, gy0, gx1 - gx0, gy1 - gy0)
    nw = max(1, math.ceil(src.width() / b))
    nh = max(1, math.ceil(src.height() / b))
    try:
        from PIL import Image
        pim = _to_pil(src)
        # pad to whole blocks with edge pixels so partial blocks average only real pixels
        small = pim.reduce(b) if src.width() % b == 0 and src.height() % b == 0 else \
            pim.resize((nw, nh), Image.Resampling.BOX, reducing_gap=None)
        small = _from_pil(small, F.Format_ARGB32)
    except ImportError:
        small = src.scaled(nw, nh, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    # blow each block up with Qt (Pillow's NEAREST resize returns NULL in this build:
    # "SystemError: resize returned NULL" whenever the size changes)
    out = small.scaled(nw * b, nh * b, Qt.AspectRatioMode.IgnoreAspectRatio,
                       Qt.TransformationMode.FastTransformation).copy(0, 0, src.width(), src.height())
    out = out.convertToFormat(img.format())
    return out.copy(r.translated(-gx0, -gy0))
