"""Hard-pixel text at 200 %: text is rendered 1:1 in device pixels with a fully hinted,
non-antialiased pixel-size font (the shell's "ui" role) into a small QImage (devicePixelRatio 1) and blitted.
Qt's own 2x text scaling puts hard-pixel glyphs on a half-pixel grid and squeezes them.

Same approach as the Notepad's crisp.py (nfua-notepad), plus a small cache of rendered strings so
repainting the panel (hover, scrolling) does not lay out text again."""

import math
import time
from collections import OrderedDict

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen

_fonts = {}
_cache = OrderedDict()
_cache_bytes = 0
CACHE_MAX = 600
CACHE_MAX_BYTES = 8 * 1024 * 1024


_family = []


def family():
    """The shell's UI font family (nfua_common.fonts role "ui"), read once; "" = Qt's default."""
    if not _family:
        try:
            from nfua_common import fonts
            _family.append(fonts.family("ui") or "")
        except Exception:               # an old library or no role file: Qt's default font
            _family.append("")
    return _family[0]


def font(px, bold=False):
    """The UI font at `px` logical pixels."""
    f = QFont(family()) if family() else QFont()
    f.setPixelSize(px)
    if bold:
        f.setBold(True)
    return f


def device_font(f, dpr):
    key = (f.key(), dpr)
    d = _fonts.get(key)
    if d is None:
        d = QFont(f)
        px = f.pixelSize() if f.pixelSize() > 0 else f.pointSizeF() * 96 / 72
        d.setPixelSize(max(4, int(round(px * dpr))))
        d.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
        d.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        d.setKerning(False)
        _fonts[key] = d
    return d


def metrics(f, dpr):
    return QFontMetrics(device_font(f, dpr))


def width(text, f, dpr):
    """Advance of `text` in logical pixels (as it will be drawn)."""
    return metrics(f, dpr).horizontalAdvance(text) / dpr


def line_height(f, dpr):
    return metrics(f, dpr).height() / dpr


def elide(text, f, dpr, w):
    fm = metrics(f, dpr)
    return fm.elidedText(text, Qt.TextElideMode.ElideRight, max(0, int(w * dpr)))


WRAP_BUDGET = 0.03     # s: past this, text is broken by character count instead of measured


def wrap(text, f, dpr, w, max_lines):
    """Word-wrapped lines of `text` that fit `w` logical px; the last one elided when cut.

    Bounded time: a single string is never measured whole when it is far longer than a line,
    long words are split by binary search, and after WRAP_BUDGET (strings Qt shapes slowly,
    e.g. thousands of emoji sequences) the rest is cut by character count."""
    fm = metrics(f, dpr)
    wd = max(1, int(w * dpr))
    avg = max(1, fm.averageCharWidth())
    cap = max(16, int(wd / avg * 3))          # no line holds more characters than this
    per_line = max(4, int(wd / avg))          # estimate used once the budget is spent
    deadline = time.perf_counter() + WRAP_BUDGET
    lines = []
    paras = text[:4000].replace("\r\n", "\n").replace("\r", "\n").split("\n")

    def fits(s):
        return len(s) <= cap and fm.horizontalAdvance(s) <= wd

    for pi, para in enumerate(paras):
        cur = ""
        words = para.split()
        for wi, word in enumerate(words):
            if time.perf_counter() > deadline:
                rest = " ".join(([cur] if cur else []) + words[wi:])
                while rest and len(lines) <= max_lines:
                    lines.append(rest[:per_line])
                    rest = rest[per_line:].lstrip()
                cur = ""
                break
            while True:
                cand = word if not cur else cur + " " + word
                if fits(cand):
                    cur = cand
                    break
                if cur:
                    lines.append(cur)
                    cur = ""
                    continue
                lo, hi = 1, min(len(word), cap)   # one word wider than the line
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if fm.horizontalAdvance(word[:mid]) <= wd:
                        lo = mid
                    else:
                        hi = mid - 1
                lines.append(word[:lo])
                word = word[lo:]
                if not word:
                    break
                if len(lines) > max_lines or time.perf_counter() > deadline:
                    cur = word
                    break
            if len(lines) > max_lines:
                break
        if cur:
            lines.append(cur[:cap])
        if len(lines) > max_lines:
            break
    if len(lines) > max_lines:
        last = lines[max_lines - 1]
        if time.perf_counter() > deadline:
            last = last[:max(1, per_line - 1)] + "\u2026"
        else:
            last = last + " " + lines[max_lines][:cap]
            if fm.horizontalAdvance(last) <= wd:
                last += " \u2026"
            last = fm.elidedText(last, Qt.TextElideMode.ElideRight, wd)
        lines = lines[:max_lines - 1] + [last]
    return lines


def _render(text, f, color, dpr, w, h, flags):
    global _cache_bytes
    key = (text, f.key(), color.rgba(), dpr, w, h, flags)
    hit = _cache.get(key)
    if hit is not None:
        _cache.move_to_end(key)
        return hit[0]
    df = device_font(f, dpr)
    img = QImage(max(1, w), max(1, h), QImage.Format.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(1.0)
    img.fill(0)
    p = QPainter(img)
    p.setFont(df)
    p.setPen(QPen(color))
    p.drawText(QRect(0, 0, w, h), flags, text)
    p.end()
    img.setDevicePixelRatio(dpr)
    nb = img.sizeInBytes()
    _cache[key] = (img, nb)
    _cache_bytes += nb
    while len(_cache) > 1 and (_cache_bytes > CACHE_MAX_BYTES or len(_cache) > CACHE_MAX):
        _, (_, old_b) = _cache.popitem(last=False)
        _cache_bytes -= old_b
    return img


def draw(painter, rect, text, color, f, flags=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter):
    """Draw `text` inside logical `rect` in hard device pixels (no wrapping: one line)."""
    if not text:
        return
    dev = painter.device()
    dpr = dev.devicePixelRatioF() if dev is not None else 1.0
    t = painter.worldTransform()
    flags = int(flags) | int(Qt.TextFlag.TextSingleLine)
    r = QRectF(rect)
    x0 = r.x() + t.dx()
    y0 = r.y() + t.dy()
    dx = int(math.floor(x0 * dpr))
    dy = int(math.floor(y0 * dpr))
    w = max(1, int(math.ceil(r.width() * dpr)))
    h = max(1, int(math.ceil(r.height() * dpr)))
    img = _render(text, f, QColor(color), dpr, w, h, flags)
    painter.save()
    painter.resetTransform()
    painter.drawImage(QPointF(dx / dpr, dy / dpr), img)
    painter.restore()


def cache_bytes():
    return _cache_bytes


def clear_cache():
    global _cache_bytes
    _cache.clear()
    _cache_bytes = 0
