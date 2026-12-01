"""Hard-pixel text for apps that keep Qt's x2 scaling ("model A" in nfua_common.scale).

Qt at devicePixelRatio 2 draws the UI font with smoothed, doubled glyphs. These helpers draw text
1:1 in device pixels instead: the text is painted into an image at ratio 1 with a pixel-size,
fully hinted, non-antialiased font and the image is put back at the widget's ratio.

    from nfua_common.qt import crisp
    f = crisp.ui_font(9)                                    # the "ui" role's family, 9 pt
    crisp.draw_text(painter, rect, Qt.AlignmentFlag.AlignVCenter, "Text", "#ffffff", f)
    w = crisp.text_width("Text", f, widget)                 # logical px, as it will be drawn
    lines = crisp.wrap(text, f, dpr, width, max_lines=3)

Font smoothing (0.1.22): everything here follows `nfua_common.fonts.smoothing()`. "off" (the
default) = hard device pixels as described above; "on" = Qt's own smooth text (PreferAntialias,
vertical = slight hinting) drawn straight at the widget's ratio. The setting is read on every
call, so an app that repaints on `fonts.on_change` switches live.

Model: nfua-paint/ui.py `device_font` / `draw_text` / `text_width` (correct under any painter
translation, plain fallback when the painter is scaled or rotated or the ratio is 1),
nfua-actioncenter/crisp.py `wrap` / `elide` / `line_height` (same file in nfua-search).
"""

import math
import time

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen

from nfua_common import fonts as _fonts_setting

# The family when a call names none: nfua_common.fonts.family("ui") (0.2.41; until 0.2.40 the fixed
# name of one proprietary family). An app may still set `crisp.FAMILY = "..."` to pin its own.
WRAP_BUDGET = 0.03     # s: past this, text is broken by character count instead of measured
_fonts = {}


def default_family():
    """The family ui_font / px_font use when given none: `crisp.FAMILY` when an app set it, else
    the "ui" role (`fonts.family("ui")`), else "sans-serif"."""
    pinned = globals().get("FAMILY")
    if pinned:
        return pinned
    from nfua_common import theme
    return theme.ui_font_family()


def __getattr__(name):
    if name == "FAMILY":
        return default_family()
    raise AttributeError("module %r has no attribute %r" % (__name__, name))


def _strategy(f, smooth=None):
    smooth = _fonts_setting.is_smooth() if smooth is None else smooth
    if smooth:
        f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        f.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
    else:
        f.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
        f.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    return f


def ui_font(pt=9, bold=False, family=None):
    """The UI font by point size (logical): hinted and without antialiasing, or smooth while
    font smoothing is on (a font made before a switch keeps its look: make it again)."""
    f = QFont(family or default_family())
    f.setPointSizeF(pt)
    f.setBold(bold)
    return _strategy(f)


def px_font(px, bold=False, family=None):
    """The UI font by pixel size (logical px in model A, device px in model B)."""
    f = QFont(family or default_family())
    f.setPixelSize(max(4, int(round(px))))
    f.setBold(bold)
    _strategy(f)
    f.setKerning(False)
    return f


def device_font(font, dpr):
    """Pixel-size, fully hinted, non-antialiased copy of `font` for device pixels (smooth with
    slight hinting while font smoothing is on)."""
    smooth = _fonts_setting.is_smooth()
    key = (font.key(), dpr, smooth)
    f = _fonts.get(key)
    if f is None:
        f = QFont(font)
        px = font.pixelSize() * dpr if font.pixelSize() > 0 else font.pointSizeF() * 96.0 * dpr / 72.0
        f.setPixelSize(max(4, int(round(px))))
        _strategy(f, smooth)
        f.setKerning(False)
        if len(_fonts) > 500:
            _fonts.clear()
        _fonts[key] = f
    return f


def painter_dpr(painter):
    dev = painter.device()
    try:
        return dev.devicePixelRatioF() if dev is not None else 1.0
    except AttributeError:
        return 1.0


def draw_text(painter, rect, flags, text, color, font=None):
    """Draw `text` in logical `rect` with Qt alignment `flags` in hard device pixels."""
    if not text:
        return
    d = painter_dpr(painter)
    font = font or painter.font()
    t = painter.worldTransform()
    if _fonts_setting.is_smooth():
        painter.save()
        painter.setPen(QPen(QColor(color)))
        painter.setFont(_strategy(QFont(font), True))
        painter.drawText(QRectF(rect), int(flags), text)
        painter.restore()
        return
    if d <= 1.0 or t.m11() != 1 or t.m22() != 1 or t.m12() != 0 or t.m21() != 0:
        painter.save()
        painter.setPen(QPen(QColor(color)))
        painter.setFont(font)
        painter.drawText(QRectF(rect), int(flags), text)
        painter.restore()
        return
    r = QRectF(rect)
    ox, oy = t.dx(), t.dy()
    dev_rect = QRect(int(math.floor((r.x() + ox) * d)), int(math.floor((r.y() + oy) * d)),
                     max(1, int(math.ceil(r.width() * d))), max(1, int(math.ceil(r.height() * d))))
    df = device_font(font, d)
    fm = QFontMetrics(df)
    need = fm.boundingRect(QRect(0, 0, dev_rect.width(), dev_rect.height()), int(flags), text)
    area = need.united(QRect(0, 0, dev_rect.width(), dev_rect.height())).adjusted(-2, -2, 2, 2)
    img = QImage(area.width(), area.height(), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    p.setFont(df)
    p.setPen(QPen(QColor(color)))
    p.translate(-area.x(), -area.y())
    p.drawText(QRect(0, 0, dev_rect.width(), dev_rect.height()), int(flags), text)
    p.end()
    img.setDevicePixelRatio(d)
    painter.save()
    painter.resetTransform()
    painter.drawImage(QPointF((dev_rect.x() + area.x()) / d, (dev_rect.y() + area.y()) / d), img)
    painter.restore()


def screen_dpr():
    """The device pixel ratio of the active screen (the screen of the window with the focus, else
    the primary screen), 1.0 without an application or a screen (0.2.41)."""
    try:
        from PyQt6.QtGui import QGuiApplication
        if QGuiApplication.instance() is None:
            return 1.0
        w = QGuiApplication.focusWindow()
        s = (w.screen() if w is not None else None) or QGuiApplication.primaryScreen()
        return float(s.devicePixelRatio()) if s is not None else 1.0
    except (ImportError, RuntimeError, AttributeError):
        return 1.0


def _ratio(widget, dpr):
    """DPR when given, else the widget's own ratio, else the active screen's (0.2.41; until 0.2.40 a
    fixed 2.0, so a call without a widget measured for a 200 % screen on every screen)."""
    if dpr:
        return dpr
    if widget is not None:
        try:
            return widget.devicePixelRatioF() or 1.0
        except (AttributeError, RuntimeError):
            pass
    return screen_dpr()


def metrics(font, dpr):
    return QFontMetrics(device_font(font, dpr))


def text_width(text, font, widget=None, dpr=None):
    """Advance of `text` in logical pixels, as draw_text will draw it."""
    d = _ratio(widget, dpr)
    return metrics(font, d).horizontalAdvance(text) / d


def line_height(font, widget=None, dpr=None):
    d = _ratio(widget, dpr)
    return metrics(font, d).height() / d


def elide(text, font, dpr, width):
    """`text` cut with an ellipsis to fit `width` logical px."""
    return metrics(font, dpr).elidedText(text, Qt.TextElideMode.ElideRight, max(0, int(width * dpr)))


def wrap(text, font, dpr, width, max_lines):
    """Word-wrapped lines of `text` that fit `width` logical px; the last one elided when cut.

    Bounded time: a single string is never measured whole when it is far longer than a line,
    long words are split by binary search, and after WRAP_BUDGET (strings Qt shapes slowly,
    e.g. thousands of emoji sequences) the rest is cut by character count."""
    fm = metrics(font, dpr)
    wd = max(1, int(width * dpr))
    avg = max(1, fm.averageCharWidth())
    cap = max(16, int(wd / avg * 3))          # no line holds more characters than this
    per_line = max(4, int(wd / avg))          # estimate used once the budget is spent
    deadline = time.perf_counter() + WRAP_BUDGET
    lines = []
    paras = text[:4000].replace("\r\n", "\n").replace("\r", "\n").split("\n")

    def fits(s):
        return len(s) <= cap and fm.horizontalAdvance(s) <= wd

    for para in paras:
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
            last = last[:max(1, per_line - 1)] + "…"
        else:
            last = last + " " + lines[max_lines][:cap]
            if fm.horizontalAdvance(last) <= wd:
                last += " …"
            last = fm.elidedText(last, Qt.TextElideMode.ElideRight, wd)
        lines = lines[:max_lines - 1] + [last]
    return lines


def grey_levels(image):
    """How many distinct grey values an image has: 2 for hard-pixel text on a flat background.
    For tests ("is this text really unsmoothed?")."""
    img = image.convertToFormat(QImage.Format.Format_Grayscale8)
    seen = set()
    for y in range(img.height()):
        seen.update(bytes(img.constScanLine(y).asarray(img.bytesPerLine()))[:img.width()])
    return len(seen)
