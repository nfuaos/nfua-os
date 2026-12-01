"""The text area: a virtualised plain-text view for the Notepad clone.

Only visible rows are laid out (QTextLayout per line segment, cached), so files of any size and
lines of any length stay responsive.  Text is painted 1:1 in *device* pixels (into a QImage with
devicePixelRatio 1) with a pixel-sized font: at 200% scaling this keeps hard-pixel (non-antialiased)
glyphs evenly spaced, which Qt's own 2x text scaling does not.  All internal geometry is in device
pixels; only events and the final blit use Qt's logical pixels.

A line longer than SEG characters is shown as several rows (segments) even with Word Wrap off;
this only affects the display.  Segment breaks are content-defined (after a space or comma once a
segment has SEG_MIN characters), so typing inside a huge line changes one segment and the rest of
the line stays cached instead of every following segment shifting by a character.
"""

import collections
import math
import re
import time
import unicodedata

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QPainter,
                         QTextCharFormat, QTextLayout, QTextOption)
from PyQt6.QtWidgets import QAbstractScrollArea, QApplication

import textio as T
import syntax as SX

SEG = 4096                  # most characters per display segment of a long line
SEG_MIN = 2048              # a segment break may come after a delimiter from here on
SEG_DELIM = re.compile(r"[\s,;]")
SX.MAX_LINE = SEG           # colours only for lines that are one segment (state stays consistent)
BRACKETS = {"(": ")", "[": "]", "{": "}"}
CLOSERS = {")": "(", "]": "[", "}": "{"}
LAYOUT_CACHE = 600
ASTRAL_RE = re.compile("[\U00010000-\U0010ffff]")
WORD_RE = re.compile(r"\w+|[^\w\s]+|\s+")

# control characters and raw-byte escapes are shown as visible symbols of the same length
_DISP = {c: 0x2400 + c for c in range(0x20) if c != 9}
_DISP[0x7f] = 0x2421
_DISP[0x2028] = 0x21b5
_DISP[0x2029] = 0x00b6
_DISP[0x85] = 0x2424
for _c in range(T.ESC_LO, T.ESC_HI + 1):
    _DISP[_c] = 0xFFFD
DISPLAY_TABLE = str.maketrans(_DISP)
_NEEDS_DISP = re.compile("[\x00-\x08\x0a-\x1f\x7f\x85  \udc00-\udcff]")


def display_text(s):
    return s.translate(DISPLAY_TABLE) if _NEEDS_DISP.search(s) else s


def clean_for_clipboard(s):
    return T.ESC_RE.sub(lambda m: "�" * len(m.group()), s)


class Theme:
    def __init__(self, dark=False):
        self.dark = dark
        if dark:
            self.bg = QColor("#1e1e1e")
            self.fg = QColor("#ffffff")
            self.sel_bg = QColor("#0078d7")
            self.sel_fg = QColor("#ffffff")
            self.caret = QColor("#ffffff")
            self.dim = QColor("#9a9a9a")
            self.line_bg = QColor("#282828")
            self.guide = QColor("#404040")
            self.guide_active = QColor("#707070")
            self.gutter_bg = QColor("#1e1e1e")
            self.gutter_fg = QColor("#858585")
            self.gutter_cur = QColor("#c6c6c6")
            self.bracket = QColor("#888888")
            self.bracket_bg = QColor("#3a3d41")
            self.syntax = SX.DARK
        else:
            self.bg = QColor("#ffffff")
            self.fg = QColor("#000000")
            self.sel_bg = QColor("#0078d7")
            self.sel_fg = QColor("#ffffff")
            self.caret = QColor("#000000")
            self.dim = QColor("#6d6d6d")
            self.line_bg = QColor("#f3f3f3")
            self.guide = QColor("#d3d3d3")
            self.guide_active = QColor("#939393")
            self.gutter_bg = QColor("#ffffff")
            self.gutter_fg = QColor("#237893")
            self.gutter_cur = QColor("#0b216f")
            self.bracket = QColor("#b9b9b9")
            self.bracket_bg = QColor("#e8eef5")
            self.syntax = SX.LIGHT
        self._fmts = {}

    def fmt(self, kind):
        f = self._fmts.get(kind)
        if f is None:
            f = QTextCharFormat()
            f.setForeground(QColor(self.syntax.get(kind, "#000000")))
            self._fmts[kind] = f
        return f


class Seg:
    """Layout of one segment of a line."""
    __slots__ = ("layout", "rows", "astral", "text", "width", "state_out")

    def __init__(self, layout, rows, astral, text, width):
        self.layout, self.rows, self.astral, self.text, self.width = layout, rows, astral, text, width
        self.state_out = None

    def u16(self, col):
        """Code point index -> UTF-16 index within this segment."""
        if not self.astral:
            return col
        return col + len(ASTRAL_RE.findall(self.text, 0, col))

    def cp(self, pos):
        """UTF-16 index -> code point index."""
        if not self.astral:
            return pos
        n = 0
        col = 0
        for ch in self.text:
            if n >= pos:
                break
            n += 2 if ch >= "\U00010000" else 1
            col += 1
        return col


class Record:
    """One undo step: text replacement, many-line replacement or EOL conversion."""
    __slots__ = ("kind", "pos", "old", "new", "sel_before", "sel_after", "typing", "time")

    def __init__(self, kind, pos=None, old=None, new=None, sel_before=None, sel_after=None, typing=None):
        self.kind, self.pos, self.old, self.new = kind, pos, old, new
        self.sel_before, self.sel_after, self.typing = sel_before, sel_after, typing
        self.time = time.monotonic()


class TextView(QAbstractScrollArea):
    cursorChanged = pyqtSignal()
    textEdited = pyqtSignal()                # any change of the text or its line endings
    modifiedChanged = pyqtSignal(bool)
    zoomRequested = pyqtSignal(int)          # +1 / -1 from Ctrl+wheel
    contextMenuWanted = pyqtSignal(QPoint)
    filesDropped = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAcceptDrops(True)
        self.theme = Theme(False)
        self.buf = T.Buffer()
        self.read_only = False
        self.overlay = ""                    # message drawn instead of the text (loading…)
        self.cur = (0, 0)
        self.anc = (0, 0)
        self.want_x = None
        self.top = (0, 0, 0)                 # first visible row: (line, segment, row in segment)
        self.hx = 0                          # horizontal scroll, device px
        self.wrap = False
        self.family = QFont().family()       # the application font (the ui role); the window sets its own
        self.style_name = ""
        self.weight = QFont.Weight.Normal
        self.italic = False
        self.pt = 11.0
        self.zoom = 100
        self.margin_l = 0
        self._mdev = QImage(1, 1, QImage.Format.Format_RGB32)
        self._cache = collections.OrderedDict()
        self._bounds_cache = {}
        self.super = False                   # Super User Mode: colours, guides, line numbers
        self.lang = SX.PLAIN
        self.hl = None
        self.unit = 4
        self.gutter_w = 0
        self._gutter_digits = 0
        self._bracket_key = None
        self._bracket = None
        self._rows_gen = 0
        self._row_prefix = None
        self._row_prefix_key = None
        self._max_w = 0
        self._est_max_chars = 0
        self.undo_stack = []
        self.undo_idx = 0
        self.clean_idx = 0
        self._was_modified = False
        self._caret_on = True
        self._blink = QTimer(self)
        self._blink.timeout.connect(self._toggle_caret)
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setInterval(40)
        self._scroll_timer.timeout.connect(self._auto_scroll)
        self._drag_pos = None
        self._dragging = False
        self._word_drag = None
        self._last_click = (0.0, None)
        self._sb_timer = QTimer(self)
        self._sb_timer.setSingleShot(True)
        self._sb_timer.setInterval(0)
        self._sb_timer.timeout.connect(self._update_scrollbars)
        self.verticalScrollBar().valueChanged.connect(self._vscroll)
        self.horizontalScrollBar().valueChanged.connect(self._hscroll)
        self.verticalScrollBar().setSingleStep(1)
        self._sb_updating = False
        self.apply_font()

    # ================================================================== font & metrics
    def dpr(self):
        return self.viewport().devicePixelRatioF() or 1.0

    def font_px(self):
        return max(4, int(round(self.pt * self.zoom / 100.0 * 96.0 * self.dpr() / 72.0)))

    def apply_font(self):
        f = QFont(self.family)
        if self.style_name:
            f.setStyleName(self.style_name)
        else:
            f.setWeight(self.weight)
            f.setItalic(self.italic)
        f.setPixelSize(self.font_px())
        f.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        f.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
        f.setKerning(False)
        self.font_ = f
        fm = QFontMetricsF(f, self._mdev)
        self.fm = fm
        self.row_h = max(1, int(math.ceil(fm.height())))
        self.ascent = fm.ascent()
        self.aw = max(1.0, fm.horizontalAdvance("x"))
        self.space_w = max(1.0, fm.horizontalAdvance(" "))
        self.base_margin = max(2, int(round(2 * self.dpr())))
        self.caret_w = max(1, int(round(self.dpr())))
        self._gutter_digits = 0
        self._update_margin(invalidate=False)
        self._invalidate_layout()

    # ================================================================== Super User Mode
    def set_super(self, on, lang=None):
        self.super = bool(on)
        if lang is not None:
            self.lang = lang
        self.hl = SX.Highlighter(self.buf, self.lang) if self.super else None
        self.unit = SX.indent_unit(self.buf) if self.super else 4
        self._gutter_digits = 0
        self._update_margin(invalidate=False)
        self._invalidate_layout()

    def set_language(self, lang):
        self.lang = lang
        if self.hl is not None:
            self.hl.set_lang(lang)
        self._cache.clear()
        self.viewport().update()

    def _update_margin(self, invalidate=True):
        """Line-number gutter width follows the number of digits of the line count."""
        if self.super:
            digits = max(3, len(str(len(self.buf))))
            if digits == self._gutter_digits:
                return False
            self._gutter_digits = digits
            dw = QFontMetricsF(self.font_, self._mdev).horizontalAdvance("0")
            pad = int(round(10 * self.dpr()))
            self.gutter_w = int(math.ceil(dw * digits)) + 2 * pad
        else:
            self.gutter_w = 0
        new = self.base_margin + self.gutter_w + (int(round(4 * self.dpr())) if self.super else 0)
        changed = new != self.margin_l
        self.margin_l = new
        if changed and invalidate:
            self._invalidate_layout()
        return changed

    def set_font(self, family, pt, style_name="", weight=QFont.Weight.Normal, italic=False):
        self.family, self.pt, self.style_name, self.weight, self.italic = family, pt, style_name, weight, italic
        self.apply_font()

    def set_zoom(self, z):
        z = max(10, min(500, int(z)))
        if z != self.zoom:
            self.zoom = z
            self.apply_font()
            self.ensure_visible()

    def set_wrap(self, on):
        if on != self.wrap:
            line = self.top[0]
            self.wrap = on
            self.hx = 0
            self.top = (line, 0, 0)
            self._invalidate_layout()
            self.ensure_visible()

    def set_theme(self, theme):
        self.theme = theme
        self._cache.clear()
        self.viewport().update()

    def _invalidate_layout(self):
        self._cache.clear()
        self._rows_gen += 1
        self._row_prefix = None
        self._max_w = 0
        self._schedule_sb()
        self.viewport().update()

    def showEvent(self, ev):
        super().showEvent(ev)
        # the device pixel ratio is known for sure only once we are on screen
        self.apply_font()

    # ================================================================== geometry helpers
    def vp_w(self):
        return max(1, int(round(self.viewport().width() * self.dpr())))

    def vp_h(self):
        return max(1, int(round(self.viewport().height() * self.dpr())))

    def wrap_w(self):
        return max(int(self.aw * 4), self.vp_w() - self.margin_l - self.caret_w - 2)

    def visible_rows(self):
        return max(1, self.vp_h() // self.row_h)

    def bounds(self, s):
        """Start column of every display segment of line string s."""
        n = len(s)
        if n <= SEG:
            return (0,)
        key = (id(s), n)
        b = self._bounds_cache.get(key)
        if b is not None:
            return b
        out = [0]
        p = 0
        search = SEG_DELIM.search
        while n - p > SEG:
            m = search(s, p + SEG_MIN, p + SEG)
            p = m.end() if m is not None else p + SEG
            out.append(p)
        b = tuple(out)
        # any bounds list valid for this length is consistent, so a reused id() can't break anything
        if len(self._bounds_cache) > 16:
            self._bounds_cache.pop(next(iter(self._bounds_cache)))
        self._bounds_cache[key] = b
        return b

    def nsegs(self, s):
        return len(self.bounds(s))

    def seg_start(self, s, k):
        return self.bounds(s)[k] if len(s) > SEG else 0

    def seg_of(self, s, col):
        if len(s) <= SEG:
            return 0
        b = self.bounds(s)
        if col >= len(s):
            return len(b) - 1
        import bisect
        return bisect.bisect_right(b, col) - 1

    def seg(self, line, k, state=False):
        """Seg layout for segment k of line (a line index or the string itself).  With ``state``
        (Super User Mode, painting only) the layout carries syntax colours for that start state."""
        s = self.buf.line(line) if isinstance(line, int) else line
        if len(s) > SEG:
            b = self.bounds(s)
            text = s[b[k]:b[k + 1]] if k + 1 < len(b) else s[b[k]:]
        else:
            text = s
        coloured = state is not False and self.lang is not SX.PLAIN and len(s) <= SEG
        key = (text, state, self.lang.name) if coloured else text
        hit = self._cache.get(key)
        if hit is not None:
            self._cache.move_to_end(key)
            return hit
        disp = display_text(text)
        lay = QTextLayout(disp, self.font_, self._mdev)
        state_out = state if state is not False else None
        if coloured:
            spans, state_out = self.lang.tokenize(text, state)
            astral = bool(ASTRAL_RE.search(text))
            th = self.theme
            ranges = []
            for a, b, kind in spans:
                if b <= a:
                    continue
                fr = QTextLayout.FormatRange()
                if astral:
                    ua = a + len(ASTRAL_RE.findall(text, 0, a))
                    ub = b + len(ASTRAL_RE.findall(text, 0, b))
                else:
                    ua, ub = a, b
                fr.start = ua
                fr.length = ub - ua
                fr.format = th.fmt(kind)
                ranges.append(fr)
            lay.setFormats(ranges)
        opt = QTextOption()
        opt.setTabStopDistance(self.space_w * 8)
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere if self.wrap
                        else QTextOption.WrapMode.NoWrap)
        lay.setTextOption(opt)
        lay.setCacheEnabled(True)
        lay.beginLayout()
        n = 0
        width = 0.0
        ww = self.wrap_w()
        while True:
            ln = lay.createLine()
            if not ln.isValid():
                break
            if self.wrap:
                ln.setLineWidth(ww)
            else:
                ln.setLineWidth(16777215)
            ln.setPosition(QPointF(0, n * self.row_h))
            width = max(width, ln.naturalTextWidth())
            n += 1
        lay.endLayout()
        sg = Seg(lay, max(1, n), bool(ASTRAL_RE.search(text)), text, width)
        sg.state_out = state_out
        self._cache[key] = sg
        if len(self._cache) > LAYOUT_CACHE:
            self._cache.popitem(last=False)
        if width > self._max_w and not self.wrap:
            self._max_w = width
            self._schedule_sb()
        return sg

    # ---- row navigation ----------------------------------------------------------------------
    def seg_rows(self, line, k):
        """Rows of a segment; without word wrap that is always 1 (no layout needed)."""
        if not self.wrap:
            return 1
        return self.seg(line, k).rows

    def next_row(self, pos):
        l, k, r = pos
        if r + 1 < self.seg_rows(l, k):
            return (l, k, r + 1)
        s = self.buf.line(l)
        if k + 1 < self.nsegs(s):
            return (l, k + 1, 0)
        if l + 1 < len(self.buf):
            return (l + 1, 0, 0)
        return None

    def prev_row(self, pos):
        l, k, r = pos
        if r > 0:
            return (l, k, r - 1)
        if k > 0:
            return (l, k - 1, self.seg_rows(l, k - 1) - 1)
        if l > 0:
            s = self.buf.line(l - 1)
            kk = self.nsegs(s) - 1
            return (l - 1, kk, self.seg_rows(s, kk) - 1)
        return None

    def advance(self, pos, n):
        """Move n rows down (n<0: up). Returns (pos, moved)."""
        moved = 0
        if n > 0:
            while moved < n:
                l, k, r = pos
                rows = self.seg_rows(l, k)
                step = min(n - moved, rows - 1 - r)
                if step > 0:
                    pos = (l, k, r + step)
                    moved += step
                    continue
                nx = self.next_row(pos)
                if nx is None:
                    break
                pos = nx
                moved += 1
        else:
            while moved < -n:
                l, k, r = pos
                step = min(-n - moved, r)
                if step > 0:
                    pos = (l, k, r - step)
                    moved += step
                    continue
                pv = self.prev_row(pos)
                if pv is None:
                    break
                pos = pv
                moved += 1
        return pos, moved

    def last_row(self):
        l = len(self.buf) - 1
        s = self.buf.line(l)
        k = self.nsegs(s) - 1
        return (l, k, self.seg_rows(s, k) - 1)

    def max_top(self):
        pos, _ = self.advance(self.last_row(), -(self.visible_rows() - 1))
        return pos

    def clamp_top(self):
        l, k, r = self.top
        n = len(self.buf)
        if l >= n:
            self.top = self.max_top()
            return
        s = self.buf.line(l)
        if k >= self.nsegs(s):
            k = self.nsegs(s) - 1
            r = 0
        rows = self.seg_rows(s, k)
        if r >= rows:
            r = rows - 1
        self.top = (l, k, r)
        if l < n - self.visible_rows() - 1:
            return          # every line is at least one row: the bottom can't be reached
        mt = self.max_top()
        if self.top > mt:
            self.top = mt

    def row_of(self, pos):
        """(line, seg, row) holding a cursor position."""
        l, c = pos
        s = self.buf.line(l)
        k = self.seg_of(s, c)
        sg = self.seg(s, k)
        u = sg.u16(c - self.seg_start(s, k))
        ln = sg.layout.lineForTextPosition(u)
        r = ln.lineNumber() if ln.isValid() else sg.rows - 1
        return (l, k, r), sg, ln, u

    def rows_between(self, a, b, limit):
        """Rows from a down to b (a <= b), stops counting at limit."""
        n = 0
        pos = a
        while pos is not None and pos < b and n < limit:
            pos2, moved = self.advance(pos, 1)
            if moved == 0:
                break
            pos = pos2
            n += 1
        return n

    # ---- estimates for the scroll bar ----------------------------------------------------------
    def _cpr(self):
        return max(1, int(self.wrap_w() // self.aw))

    def _chunk_rows(self, c):
        if c.rows_gen == self._rows_gen:
            return c.rows
        if self.wrap:
            cpr = self._cpr()
            extra = sum((L - 1) // cpr for L in map(len, c.lines) if L > cpr)
        else:
            extra = sum((L - 1) // SEG for L in map(len, c.lines) if L > SEG)
        c.rows = len(c.lines) + extra
        c.rows_gen = self._rows_gen
        return c.rows

    def _line_rows_est(self, L):
        if self.wrap:
            cpr = self._cpr()
            return 1 + (L - 1) // cpr if L > cpr else 1
        return 1 + (L - 1) // SEG if L > SEG else 1

    def _prefix(self):
        key = (self.buf.version, self._rows_gen, len(self.buf.chunks))
        if self._row_prefix_key != key or self._row_prefix is None:
            acc = [0]
            t = 0
            for c in self.buf.chunks:
                t += self._chunk_rows(c)
                acc.append(t)
            self._row_prefix = acc
            self._row_prefix_key = key
        return self._row_prefix

    def est_index(self, pos):
        l, k, r = pos
        ci, o = self.buf.locate(l)
        acc = self._prefix()
        c = self.buf.chunks[ci]
        before = acc[ci] + sum(self._line_rows_est(len(s)) for s in c.lines[:o])
        if self.wrap:
            per = max(1, -(-SEG // self._cpr()))
            within = k * per + r
        else:
            within = k
        return before + min(within, self._line_rows_est(len(c.lines[o])) - 1)

    def from_index(self, v):
        acc = self._prefix()
        total = acc[-1]
        v = max(0, min(v, total - 1))
        import bisect
        ci = bisect.bisect_right(acc, v) - 1
        ci = min(ci, len(self.buf.chunks) - 1)
        rem = v - acc[ci]
        c = self.buf.chunks[ci]
        st = self.buf.starts()[ci]
        for o, s in enumerate(c.lines):
            rr = self._line_rows_est(len(s))
            if rem < rr:
                l = st + o
                if self.wrap:
                    per = max(1, -(-SEG // self._cpr()))
                    k = min(rem // per, self.nsegs(s) - 1)
                    r = rem - k * per
                    rows = self.seg_rows(s, k)
                    return (l, k, min(r, rows - 1))
                return (l, min(rem, self.nsegs(s) - 1), 0)
            rem -= rr
        return (st + len(c.lines) - 1, 0, 0)

    def _schedule_sb(self):
        if not self._sb_timer.isActive():
            self._sb_timer.start()

    def _update_scrollbars(self):
        self._sb_updating = True
        try:
            vs = self.verticalScrollBar()
            acc = self._prefix()
            total = acc[-1]
            page = self.visible_rows()
            vs.setPageStep(page)
            vs.setRange(0, max(0, total - page))
            vs.setValue(self.est_index(self.top) if self.top != (0, 0, 0) else 0)
            if self.top == self.max_top() and total > page:
                vs.setValue(vs.maximum())
            hs = self.horizontalScrollBar()
            if self.wrap:
                hs.setRange(0, 0)
            else:
                est = min(self._est_max_chars, SEG) * self.aw
                content = max(self._max_w, est) + self.margin_l + self.caret_w + self.aw
                hs.setPageStep(self.vp_w())
                hs.setSingleStep(int(self.aw * 3))
                hs.setRange(0, max(0, int(content - self.vp_w())))
                hs.setValue(int(self.hx))
        finally:
            self._sb_updating = False

    def _vscroll(self, v):
        if self._sb_updating:
            return
        vs = self.verticalScrollBar()
        if v >= vs.maximum() and vs.maximum() > 0:
            self.top = self.max_top()
        elif v <= 0:
            self.top = (0, 0, 0)
        else:
            self.top = self.from_index(v)
            self.clamp_top()
        self.viewport().update()

    def _hscroll(self, v):
        if self._sb_updating:
            return
        self.hx = v
        self.viewport().update()

    def scroll_rows(self, n):
        if n == 0:
            return
        pos, _ = self.advance(self.top, n)
        mt = self.max_top()
        self.top = min(pos, mt) if n > 0 else pos
        self._schedule_sb()
        self.viewport().update()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.wrap:
            self._cache.clear()
            self._rows_gen += 1
            self._row_prefix = None
            self.clamp_top()
        self._schedule_sb()

    # ================================================================== painting
    def paintEvent(self, ev):
        vp = self.viewport()
        dpr = self.dpr()
        r = ev.rect()
        dx0 = int(math.floor(r.x() * dpr))
        dy0 = int(math.floor(r.y() * dpr))
        dx1 = int(math.ceil((r.x() + r.width()) * dpr))
        dy1 = int(math.ceil((r.y() + r.height()) * dpr))
        img = QImage(max(1, dx1 - dx0), max(1, dy1 - dy0), QImage.Format.Format_RGB32)
        img.setDevicePixelRatio(1)
        th = self.theme
        img.fill(th.bg)
        p = QPainter(img)
        p.translate(-dx0, -dy0)
        if self.overlay:
            self._paint_overlay(p)
        else:
            self._paint_text(p, dy0, dy1)
        p.end()
        img.setDevicePixelRatio(dpr)
        q = QPainter(vp)
        q.drawImage(QPointF(dx0 / dpr, dy0 / dpr), img)
        q.end()

    def _paint_overlay(self, p):
        p.setPen(self.theme.dim)
        f = QFont(self.font_)
        p.setFont(f)
        p.drawText(QRectF(0, 0, self.vp_w(), self.vp_h()), Qt.AlignmentFlag.AlignCenter, self.overlay)

    def _sel_range(self):
        a, b = self.anc, self.cur
        return (a, b) if a <= b else (b, a)

    def _paint_text(self, p, y0, y1):
        th = self.theme
        p.setPen(th.fg)
        s0, s1 = self._sel_range()
        has_sel = s0 != s1
        fmt = QTextCharFormat()
        fmt.setBackground(th.sel_bg)
        fmt.setForeground(th.sel_fg)
        sup = self.super
        if sup and self._update_margin():
            return self.viewport().update()
        x = self.margin_l - (0 if self.wrap else self.hx)
        y = 0
        H = self.vp_h()
        W = self.vp_w()
        pos = self.top
        l, k, r = pos
        n = len(self.buf)
        cur_l, cur_c = self.cur
        show_caret = self._caret_on and self.hasFocus() and not self.read_only
        # Super User Mode state for the first visible line
        coloured = sup and self.lang is not SX.PLAIN
        state = self.hl.state_at(l) if coloured and self.hl is not None else False
        numbers = []                     # (line, y) of rows that start a line
        brackets = self._find_brackets() if sup else None
        prev_indent = self._indent_before(l) if sup else 0
        guide_px = max(1, int(round(self.dpr() / 2)))
        while l < n and y < H:
            s = self.buf.line(l)
            ns = self.nsegs(s)
            if sup:
                ind, nonblank = SX.indent_cols(s)
                if not nonblank:
                    ind = min(prev_indent, self._indent_after(l))
                else:
                    prev_indent = ind
            line_state = state
            while k < ns and y < H:
                sg = self.seg(s, k, state if coloured and len(s) <= SEG else False)
                top_y = y - r * self.row_h
                seg_h_end = top_y + sg.rows * self.row_h
                if k == 0 and r == 0:
                    numbers.append((l, top_y))
                if seg_h_end > y0 and y < y1:
                    if sup and l == cur_l and not has_sel:
                        p.fillRect(QRectF(0, max(top_y, y), W, seg_h_end - max(top_y, y)), th.line_bg)
                    if sup and ind >= self.unit and k == 0:
                        lvl_x = self.space_w * self.unit
                        j = 0
                        while j * self.unit < ind:
                            gx = int(x + j * lvl_x)
                            if gx >= self.margin_l:
                                p.fillRect(QRectF(gx, max(top_y, y), guide_px, seg_h_end - max(top_y, y)),
                                           th.guide)
                            j += 1
                    sels = []
                    seg_start = self.seg_start(s, k)
                    seg_end = seg_start + len(sg.text)
                    if has_sel and s0[0] <= l <= s1[0]:
                        a = s0[1] if l == s0[0] else 0
                        b = s1[1] if l == s1[0] else len(s) + 1     # +1 = the line break
                        a2, b2 = max(a, seg_start), min(b, seg_end)
                        if b2 > a2 and a2 < seg_end:
                            fr = QTextLayout.FormatRange()
                            fr.start = sg.u16(a2 - seg_start)
                            fr.length = sg.u16(b2 - seg_start) - fr.start
                            fr.format = fmt
                            sels.append(fr)
                        if b > len(s) and seg_end == len(s):
                            # selected line break: a small block after the text
                            last = sg.layout.lineAt(sg.rows - 1)
                            ex = x + last.naturalTextWidth()
                            p.fillRect(QRectF(ex, top_y + (sg.rows - 1) * self.row_h,
                                              self.space_w, self.row_h), th.sel_bg)
                    if brackets:
                        for bl, bc in brackets:
                            if bl == l and seg_start <= bc < seg_end:
                                self._box(p, sg, bc - seg_start, x, top_y, th)
                    clip = QRectF(0, max(y, y0) - 0, W, min(H, y1) - max(y, y0))
                    sg.layout.draw(p, QPointF(x, top_y), sels, clip)
                    if show_caret and l == cur_l and self.seg_of(s, cur_c) == k:
                        u = sg.u16(cur_c - seg_start)
                        ln = sg.layout.lineForTextPosition(u)
                        if ln.isValid():
                            cx = ln.cursorToX(u)[0]
                            cy = top_y + ln.lineNumber() * self.row_h
                            if cy >= y - self.row_h:
                                p.fillRect(QRectF(int(x + cx), cy, self.caret_w, self.row_h), th.caret)
                y = seg_h_end
                r = 0
                k += 1
            if coloured:
                state = sg.state_out if len(s) <= SEG else line_state
            k = 0
            l += 1
        if sup:
            self._paint_gutter(p, numbers, H, th)

    def _paint_gutter(self, p, numbers, H, th):
        g = self.gutter_w
        p.fillRect(QRectF(0, 0, g + int(round(2 * self.dpr())), H), th.gutter_bg)
        p.setFont(self.font_)
        pad = int(round(10 * self.dpr()))
        cur = self.cur[0]
        for line, yy in numbers:
            p.setPen(th.gutter_cur if line == cur else th.gutter_fg)
            p.drawText(QRectF(0, yy, g - pad, self.row_h),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), str(line + 1))

    def _box(self, p, sg, col, x, top_y, th):
        """Outline one bracket character (bracket matching)."""
        u = sg.u16(col)
        ln = sg.layout.lineForTextPosition(u)
        if not ln.isValid():
            return
        x0 = ln.cursorToX(u)[0]
        x1 = ln.cursorToX(u + 1)[0]
        yy = top_y + ln.lineNumber() * self.row_h
        rect = QRectF(int(x + min(x0, x1)), yy, max(2, int(abs(x1 - x0))), self.row_h - 1)
        p.fillRect(rect, th.bracket_bg)
        p.save()
        p.setPen(th.bracket)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(rect)
        p.restore()

    def _indent_before(self, l):
        for i in range(l - 1, max(-1, l - 200), -1):
            c, nonblank = SX.indent_cols(self.buf.line(i))
            if nonblank:
                return c
        return 0

    def _indent_after(self, l):
        n = len(self.buf)
        for i in range(l + 1, min(n, l + 200)):
            c, nonblank = SX.indent_cols(self.buf.line(i))
            if nonblank:
                return c
        return 0

    def _find_brackets(self):
        """Positions of the bracket at/before the caret and its partner, or None."""
        key = (self.buf.version, self.cur, id(self.buf))
        if key == self._bracket_key:
            return self._bracket
        self._bracket_key = key
        self._bracket = None
        l, c = self.cur
        s = self.buf.line(l)
        if len(s) > SEG:
            return None
        for col in (c, c - 1):
            if 0 <= col < len(s) and (s[col] in BRACKETS or s[col] in CLOSERS):
                other = self._match(l, col, s[col])
                if other is not None:
                    self._bracket = ((l, col), other)
                return self._bracket
        return None

    def _match(self, l, col, ch):
        if ch in BRACKETS:
            want, step, opener = BRACKETS[ch], 1, ch
        else:
            want, step, opener = CLOSERS[ch], -1, ch
        depth = 0
        budget = 200000
        n = len(self.buf)
        line, i = l, col
        s = self.buf.line(line)
        while budget > 0:
            i += step
            while i < 0 or i >= len(s):
                line += step
                if line < 0 or line >= n or abs(line - l) > 5000:
                    return None
                s = self.buf.line(line)
                if len(s) > SEG:
                    return None
                i = 0 if step > 0 else len(s) - 1
                if not s:
                    continue
            budget -= 1
            c = s[i]
            if c == opener:
                depth += 1
            elif c == want:
                if depth == 0:
                    return (line, i)
                depth -= 1
        return None

    # ================================================================== caret
    def _toggle_caret(self):
        self._caret_on = not self._caret_on
        self._update_caret_rect()

    def _update_caret_rect(self):
        rc = self.caret_rect()
        if rc is not None:
            d = self.dpr()
            self.viewport().update(QRect(int(rc.x() / d) - 2, int(rc.y() / d) - 1,
                                         int(rc.width() / d) + 5, int(rc.height() / d) + 3))

    def restart_blink(self):
        self._caret_on = True
        t = QApplication.cursorFlashTime()
        if t > 0:
            self._blink.start(t // 2)
        else:
            self._blink.stop()

    def focusInEvent(self, ev):
        super().focusInEvent(ev)
        self.restart_blink()
        self.viewport().update()

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        self._blink.stop()
        self.viewport().update()

    def caret_rect(self):
        """Caret rectangle in device px relative to the viewport, or None when off screen."""
        (l, k, r), sg, ln, u = self.row_of(self.cur)
        if (l, k, r) < self.top:
            return None
        n = self.rows_between(self.top, (l, k, r), self.visible_rows() + 1)
        if n > self.visible_rows():
            return None
        cx = ln.cursorToX(u)[0] if ln.isValid() else 0
        x = self.margin_l - (0 if self.wrap else self.hx) + cx
        return QRectF(x, n * self.row_h, self.caret_w, self.row_h)

    # ================================================================== cursor & selection
    def set_cursor(self, pos, keep_anchor=False, keep_x=False):
        pos = self.clamp_pos(pos)
        self.cur = pos
        if not keep_anchor:
            self.anc = pos
        if not keep_x:
            self.want_x = None
        self.ensure_visible()
        self.restart_blink()
        self.viewport().update()
        self.cursorChanged.emit()

    def clamp_pos(self, pos):
        l, c = pos
        n = len(self.buf)
        l = max(0, min(l, n - 1))
        return (l, max(0, min(c, len(self.buf.line(l)))))

    def has_selection(self):
        return self.cur != self.anc

    def selection(self):
        return self._sel_range()

    def selected_text(self, eol="\n"):
        a, b = self._sel_range()
        if a == b:
            return ""
        if a[0] == b[0]:
            return self.buf.line(a[0])[a[1]:b[1]]
        mid = self.buf.join_lines(a[0] + 1, b[0], trailing=True, eol=eol)
        return self.buf.line(a[0])[a[1]:] + eol + mid + self.buf.line(b[0])[:b[1]]

    def select(self, a, b):
        self.anc = self.clamp_pos(a)
        self.set_cursor(b, keep_anchor=True)

    def select_all(self):
        last = len(self.buf) - 1
        self.anc = (0, 0)
        self.cur = (last, len(self.buf.line(last)))
        self.viewport().update()
        self.cursorChanged.emit()

    def ensure_visible(self):
        if self.vp_h() <= 1:
            return
        rowpos, sg, ln, u = self.row_of(self.cur)
        vis = self.visible_rows()
        if rowpos < self.top:
            self.top = rowpos
        else:
            n = self.rows_between(self.top, rowpos, vis + 1)
            if n >= vis:
                self.top, _ = self.advance(rowpos, -(vis - 1))
        if not self.wrap and ln.isValid():
            cx = ln.cursorToX(u)[0] + self.margin_l
            w = self.vp_w()
            if cx - self.hx < self.margin_l:
                self.hx = max(0, int(cx - w // 3))
            elif cx - self.hx > w - self.caret_w - 2:
                self.hx = int(cx - w + w // 3)
            self.hx = max(0, self.hx)
            if cx < w - self.caret_w - 2:
                self.hx = 0
        self._schedule_sb()

    def pos_at(self, dx, dy):
        """Cursor position for a point in device px within the viewport."""
        row = int(dy // self.row_h) if dy >= 0 else -1
        if row < 0:
            pos, _ = self.advance(self.top, -1) if dy < 0 else (self.top, 0)
        else:
            pos, moved = self.advance(self.top, row)
        l, k, r = pos
        s = self.buf.line(l)
        sg = self.seg(s, k)
        ln = sg.layout.lineAt(r)
        x = dx - self.margin_l + (0 if self.wrap else self.hx)
        u = ln.xToCursor(x, ln.CursorPosition.CursorBetweenCharacters)
        col = self.seg_start(s, k) + sg.cp(u)
        # a click past the end of a wrapped row lands before the next row's first char
        return (l, min(col, len(s)))

    def _x_of(self, pos):
        rowpos, sg, ln, u = self.row_of(pos)
        return ln.cursorToX(u)[0] if ln.isValid() else 0

    def _pos_in_row(self, rowpos, x):
        l, k, r = rowpos
        s = self.buf.line(l)
        sg = self.seg(s, k)
        ln = sg.layout.lineAt(r)
        u = ln.xToCursor(x, ln.CursorPosition.CursorBetweenCharacters)
        base = self.seg_start(s, k)
        col = base + sg.cp(u)
        # stay on this visual row (the end of a wrapped row equals the next row's start)
        if self.wrap and r < sg.rows - 1:
            end_u = ln.textStart() + ln.textLength()
            if u >= end_u:
                col = base + sg.cp(end_u) - 1
                col = max(col, base + sg.cp(ln.textStart()))
        return (l, min(col, len(s)))

    def move_vert(self, n, keep_anchor):
        if self.want_x is None:
            self.want_x = self._x_of(self.cur)
        rowpos = self.row_of(self.cur)[0]
        x = self.want_x
        for extra in range(3):
            target, moved = self.advance(rowpos, n + (extra if n > 0 else -extra))
            if moved == 0:
                if n < 0:
                    self.set_cursor((0, 0), keep_anchor)
                else:
                    self.set_cursor(self.doc_end(), keep_anchor)
                return
            pos = self._pos_in_row(target, x)
            # never get stuck: a row boundary that maps back onto the same position tries one row further
            if pos != self.cur:
                break
        self.set_cursor(pos, keep_anchor, keep_x=True)

    def row_start_end(self, pos):
        rowpos, sg, ln, u = self.row_of(pos)
        l, k, r = rowpos
        base = self.seg_start(self.buf.line(l), k)
        start = base + sg.cp(ln.textStart())
        end = base + sg.cp(ln.textStart() + ln.textLength())
        s = self.buf.line(l)
        if self.wrap and r < sg.rows - 1:
            # the end of a wrapped row is the next row's start: stay before its last character
            end = max(start, end - 1)
        return (l, start), (l, min(end, len(s)))

    # ---- word helpers ---------------------------------------------------------------------------
    @staticmethod
    def _cls(ch):
        if ch.isalnum() or ch == "_":
            return 1
        if ch.isspace():
            return 0
        return 2

    def word_right(self, pos):
        l, c = pos
        s = self.buf.line(l)
        if c >= len(s):
            return (l + 1, 0) if l + 1 < len(self.buf) else pos
        cls = self._cls(s[c])
        while c < len(s) and cls and self._cls(s[c]) == cls:
            c += 1
        while c < len(s) and s[c].isspace():
            c += 1
        return (l, c)

    def word_left(self, pos):
        l, c = pos
        s = self.buf.line(l)
        if c == 0:
            return (l - 1, len(self.buf.line(l - 1))) if l > 0 else pos
        while c > 0 and s[c - 1].isspace():
            c -= 1
        if c == 0:
            return (l, 0)
        cls = self._cls(s[c - 1])
        while c > 0 and self._cls(s[c - 1]) == cls:
            c -= 1
        return (l, c)

    def word_at(self, pos):
        l, c = pos
        s = self.buf.line(l)
        if not s:
            return pos, pos
        i = min(c, len(s) - 1)
        if c > 0 and (c >= len(s) or (self._cls(s[c]) == 0 and self._cls(s[c - 1]) != 0)):
            i = c - 1
        cls = self._cls(s[i])
        a = i
        while a > 0 and self._cls(s[a - 1]) == cls:
            a -= 1
        b = i + 1
        while b < len(s) and self._cls(s[b]) == cls:
            b += 1
        if cls == 1:     # the spaces after a word are taken too
            while b < len(s) and s[b] == " ":
                b += 1
        return (l, a), (l, b)

    def char_left(self, pos):
        l, c = pos
        if c == 0:
            return (l - 1, len(self.buf.line(l - 1))) if l > 0 else pos
        s = self.buf.line(l)
        c -= 1
        while c > 0 and unicodedata.combining(s[c]):
            c -= 1
        return (l, c)

    def char_right(self, pos):
        l, c = pos
        s = self.buf.line(l)
        if c >= len(s):
            return (l + 1, 0) if l + 1 < len(self.buf) else pos
        c += 1
        while c < len(s) and unicodedata.combining(s[c]):
            c += 1
        return (l, c)

    def doc_end(self):
        last = len(self.buf) - 1
        return (last, len(self.buf.line(last)))

    # ================================================================== editing
    def replace_range(self, a, b, text, typing=None, keep_eols=False):
        """Replace [a, b) with text as one undoable step; returns the end position."""
        if self.read_only:
            return None
        if not keep_eols:
            text = T.normalise_newlines(text, self.buf.default_eol)
        old = self.buf.text(a, b)
        if not old and not text:
            return a
        sel_before = (self.anc, self.cur)
        # an edit inside one short line that keeps its row count only needs that line repainted
        partial = None
        if a[0] == b[0] and "\n" not in text and "\r" not in text and \
                len(self.buf.line(a[0])) + len(text) <= SEG and self.anc[0] == self.cur[0] == a[0]:
            partial = (a[0], self.seg_rows(a[0], 0), self.top, self.hx, self._state_after(a[0]))
        end = self.buf.replace(a, b, text, keep_eols=True)
        rec = Record("text", a, old, text, sel_before, (end, end), typing)
        self._push(rec)
        self._after_edit(end, text, partial)
        return end

    def _after_edit(self, end, text, partial=None):
        self.anc = self.cur = end
        self.want_x = None
        if len(text) > self._est_max_chars:
            self._est_max_chars = max(self._est_max_chars, max(map(len, text.split("\n")), default=0))
        self.clamp_top()
        self.ensure_visible()
        self.restart_blink()
        if partial is not None and not self._update_line(*partial):
            partial = None
        if partial is None:
            self.viewport().update()
        self.cursorChanged.emit()
        self._emit_modified()
        self.textEdited.emit()

    def _state_after(self, l):
        """Highlighter state at the end of line l (None outside Super User Mode)."""
        if not (self.super and self.hl is not None and self.lang is not SX.PLAIN):
            return None
        s = self.buf.line(l)
        st = self.hl.state_at(l)
        return self.lang.tokenize(s, st)[1] if len(s) <= SEG else st

    def _update_line(self, l, rows_before, top_before, hx_before, state_before=None):
        """Repaint just line l if nothing else on screen can have moved. False = do a full update."""
        if self.top != top_before or self.hx != hx_before or len(self.buf.line(l)) > SEG:
            return False
        if self._state_after(l) != state_before:
            return False          # an opened/closed comment or string recolours the lines below
        rows = self.seg_rows(l, 0)
        if rows != rows_before:
            return False
        if (l, 0, 0) < self.top:
            return False
        n = self.rows_between(self.top, (l, 0, 0), self.visible_rows() + 1)
        if n > self.visible_rows():
            return True                      # off screen
        d = self.dpr()
        y = int(n * self.row_h / d)
        h = int(math.ceil(rows * self.row_h / d)) + 1
        self.viewport().update(QRect(0, max(0, y - 1), self.viewport().width(), h + 1))
        return True

    def _push(self, rec):
        del self.undo_stack[self.undo_idx:]
        if self.clean_idx > len(self.undo_stack):
            self.clean_idx = -1            # the saved state can no longer be reached
        prev = self.undo_stack[-1] if self.undo_stack else None
        if (prev is not None and rec.typing and prev.typing == rec.typing and prev.kind == "text"
                and self.undo_idx != self.clean_idx and rec.time - prev.time < 3.0):
            if rec.typing == "type" and not prev.old and not rec.old and \
                    T.text_end(prev.pos, prev.new) == rec.pos and "\n" not in rec.new and \
                    not (rec.new.isspace() and not prev.new[-1:].isspace()):
                prev.new += rec.new
                prev.sel_after = rec.sel_after
                prev.time = rec.time
                return
            if rec.typing == "back" and not rec.new and not prev.new and \
                    T.text_end(rec.pos, rec.old) == prev.pos:
                prev.old = rec.old + prev.old
                prev.pos = rec.pos
                prev.sel_after = rec.sel_after
                prev.time = rec.time
                return
            if rec.typing == "del" and not rec.new and not prev.new and rec.pos == prev.pos:
                prev.old = prev.old + rec.old
                prev.sel_after = rec.sel_after
                prev.time = rec.time
                return
        self.undo_stack.append(rec)
        self.undo_idx = len(self.undo_stack)

    def break_typing(self):
        if self.undo_stack:
            self.undo_stack[-1].typing = None

    def can_undo(self):
        return self.undo_idx > 0 and not self.read_only

    def can_redo(self):
        return self.undo_idx < len(self.undo_stack) and not self.read_only

    def undo(self):
        if not self.can_undo():
            return
        self.undo_idx -= 1
        rec = self.undo_stack[self.undo_idx]
        self._apply(rec, backward=True)

    def redo(self):
        if not self.can_redo():
            return
        rec = self.undo_stack[self.undo_idx]
        self.undo_idx += 1
        self._apply(rec, backward=False)

    def _apply(self, rec, backward):
        if rec.kind == "text":
            if backward:
                end = T.text_end(rec.pos, rec.new)
                self.buf.replace(rec.pos, end, rec.old, keep_eols=True)
                self.anc, self.cur = rec.sel_before
            else:
                end = T.text_end(rec.pos, rec.old)
                self.buf.replace(rec.pos, end, rec.new, keep_eols=True)
                self.anc, self.cur = rec.sel_after
        elif rec.kind == "lines":
            self.buf.replace_lines(rec.new, use_new=not backward)
            self.anc, self.cur = rec.sel_before if backward else rec.sel_after
        elif rec.kind == "eol":
            if backward:
                self.buf.restore_eols(rec.old)
            else:
                self.buf.set_default_eol(rec.new)
            self.anc, self.cur = rec.sel_before
        self.anc = self.clamp_pos(self.anc)
        self.cur = self.clamp_pos(self.cur)
        self.break_typing()
        self.want_x = None
        self._row_prefix = None
        self.clamp_top()
        self.ensure_visible()
        self.viewport().update()
        self.cursorChanged.emit()
        self._emit_modified()
        self.textEdited.emit()

    def is_modified(self):
        return self.undo_idx != self.clean_idx

    def set_clean(self):
        self.clean_idx = self.undo_idx
        self.break_typing()
        self._emit_modified()

    def _emit_modified(self):
        m = self.is_modified()
        if m != self._was_modified:
            self._was_modified = m
            self.modifiedChanged.emit(m)

    def set_buffer(self, buf, max_chars=None, lang=None):
        self.buf = buf
        if lang is not None:
            self.lang = lang
        if self.super:
            self.hl = SX.Highlighter(buf, self.lang)
            self.unit = SX.indent_unit(buf)
            self._gutter_digits = 0
            self._update_margin(invalidate=False)
        self.undo_stack = []
        self.undo_idx = self.clean_idx = 0
        self.cur = self.anc = (0, 0)
        self.top = (0, 0, 0)
        self.hx = 0
        self.want_x = None
        self._est_max_chars = max_chars if max_chars is not None else \
            max((max(map(len, c.lines), default=0) for c in buf.chunks), default=0)
        self._invalidate_layout()
        self._was_modified = False
        self.modifiedChanged.emit(False)
        self.cursorChanged.emit()

    def insert_text(self, text, typing=None):
        a, b = self._sel_range()
        self.replace_range(a, b, text, typing=typing)

    def delete_selection(self):
        a, b = self._sel_range()
        if a != b:
            self.replace_range(a, b, "")

    def convert_eol(self, eol):
        if self.read_only or (eol == self.buf.default_eol and not self.buf.has_mixed_eols()):
            return
        info = self.buf.set_default_eol(eol)
        rec = Record("eol", old=info, new=eol, sel_before=(self.anc, self.cur))
        self._push(rec)
        self.viewport().update()
        self._emit_modified()
        self.cursorChanged.emit()
        self.textEdited.emit()

    # ================================================================== find / replace
    @staticmethod
    def make_rx(what, match_case):
        return re.compile(re.escape(what), 0 if match_case else re.IGNORECASE)

    class _Matcher:
        """Literal search in a chunk's text; case-insensitive via str.lower() (fast) unless lowering
        changes the text's length (rare letters like 'İ'), then via a regex."""

        def __init__(self, what, match_case):
            self.what = what
            self.case = match_case
            self.low = what.lower()
            self.rx = TextView.make_rx(what, match_case)
            self.n = len(what)

        def _prep(self, text):
            if self.case:
                return text, self.what
            low = text.lower()
            if len(low) != len(text) or len(self.low) != self.n:
                return None, None
            return low, self.low

        WIN = 1 << 20

        def _search1(self, text, start, end):
            t, w = self._prep(text[start:end])
            if t is None:
                m = self.rx.search(text, start, end)
                return (m.start(), m.end()) if m else None
            i = t.find(w)
            return (start + i, start + i + self.n) if i >= 0 else None

        def _rsearch1(self, text, start, end):
            t, w = self._prep(text[start:end])
            if t is None:
                last = None
                for m in self.rx.finditer(text, start, end):
                    last = m
                return (last.start(), last.end()) if last else None
            i = t.rfind(w)
            return (start + i, start + i + self.n) if i >= 0 else None

        def search(self, text, start):
            """First match at or after start (in windows, so a hit near the start of a huge text
            doesn't lower-case all of it)."""
            if self.case:
                i = text.find(self.what, start)
                return (i, i + self.n) if i >= 0 else None
            n = len(text)
            p = start
            while p < n:
                hit = self._search1(text, p, min(n, p + self.WIN + self.n - 1))
                if hit is not None:
                    return hit
                p += self.WIN
            return None

        def rsearch(self, text, end):
            """Last match ending at or before end."""
            if self.case:
                i = text.rfind(self.what, 0, end)
                return (i, i + self.n) if i >= 0 else None
            q = end
            while q > 0:
                hit = self._rsearch1(text, max(0, q - self.WIN - self.n + 1), q)
                if hit is not None:
                    return hit
                q -= self.WIN
            return None

    def find(self, what, match_case=False, forward=True, wrap=False, start=None):
        """Next match as (a, b) positions, or None.  Searches from the selection (or ``start``)."""
        what = what.replace("\r", "").replace("\n", "")
        if not what:
            return None
        mt = self._Matcher(what, match_case)
        s0, s1 = self._sel_range()
        if start is None:
            start = s1 if forward else s0
        hit = self._search(mt, start, forward)
        if hit is None and wrap:
            hit = self._search(mt, (0, 0) if forward else self.doc_end(), forward)
        return hit

    def _search(self, mt, start, forward):
        import itertools
        buf = self.buf
        sl, sc = start
        ci, o = buf.locate(sl)
        nchunks = len(buf.chunks)
        first = True
        while 0 <= ci < nchunks:
            c = buf.chunks[ci]
            text = "\n".join(c.lines)
            offs = None
            if first:
                offs = [0] + list(itertools.accumulate(len(s) + 1 for s in c.lines))
                lim = offs[o] + sc
            if forward:
                hit = mt.search(text, lim if first else 0)
                if hit is not None:
                    return self._chunk_match(ci, c, hit, offs)
                ci += 1
            else:
                hit = mt.rsearch(text, lim if first else len(text))
                if hit is not None:
                    return self._chunk_match(ci, c, hit, offs)
                ci -= 1
            first = False
        return None

    def _chunk_match(self, ci, c, hit, offs):
        import bisect
        import itertools
        if offs is None:
            offs = [0] + list(itertools.accumulate(len(s) + 1 for s in c.lines))
        base = self.buf.starts()[ci]
        o = bisect.bisect_right(offs, hit[0]) - 1
        return (base + o, hit[0] - offs[o]), (base + o, hit[1] - offs[o])

    def count_matches(self, what, match_case=False):
        rx = self.make_rx(what, match_case)
        return sum(len(rx.findall("\n".join(c.lines))) for c in self.buf.chunks)

    def replace_all(self, what, repl, match_case=False):
        """Replace every match in one undo step; returns the number of replacements."""
        if self.read_only:
            return 0
        what = what.replace("\r", "").replace("\n", "")
        repl = repl.replace("\r", "").replace("\n", "")
        if not what:
            return 0
        rx = self.make_rx(what, match_case)
        changes = []
        total = 0
        st = self.buf.starts()
        fn = lambda m: repl
        for ci, c in enumerate(self.buf.chunks):
            text = "\n".join(c.lines)
            if rx.search(text) is None:
                continue
            new, n = rx.subn(fn, text)
            total += n
            base = st[ci]
            for o, (old_l, new_l) in enumerate(zip(c.lines, new.split("\n"))):
                if old_l != new_l:
                    changes.append((base + o, old_l, new_l))
        if not changes:
            return 0
        sel_before = (self.anc, self.cur)
        self.buf.replace_lines(changes)
        self.anc = self.clamp_pos(self.anc)
        self.cur = self.clamp_pos(self.cur)
        rec = Record("lines", new=changes, sel_before=sel_before, sel_after=(self.anc, self.cur))
        self._push(rec)
        self._row_prefix = None
        self.clamp_top()
        self.ensure_visible()
        self.viewport().update()
        self.cursorChanged.emit()
        self._emit_modified()
        self.textEdited.emit()
        return total

    # ================================================================== input
    def keyPressEvent(self, ev):
        k = ev.key()
        mods = ev.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        K = Qt.Key
        if k in (K.Key_Left, K.Key_Right):
            if self.has_selection() and not shift:
                a, b = self._sel_range()
                self.set_cursor(a if k == K.Key_Left else b)
            elif ctrl:
                self.set_cursor(self.word_left(self.cur) if k == K.Key_Left else self.word_right(self.cur), shift)
            else:
                self.set_cursor(self.char_left(self.cur) if k == K.Key_Left else self.char_right(self.cur), shift)
            self.break_typing()
            return
        if k in (K.Key_Up, K.Key_Down):
            if ctrl:
                self.scroll_rows(-1 if k == K.Key_Up else 1)
                return
            self.move_vert(-1 if k == K.Key_Up else 1, shift)
            self.break_typing()
            return
        if k in (K.Key_PageUp, K.Key_PageDown):
            n = max(1, self.visible_rows() - 1) * (-1 if k == K.Key_PageUp else 1)
            if self.want_x is None:
                self.want_x = self._x_of(self.cur)
            crow = self.rows_between(self.top, self.row_of(self.cur)[0], self.visible_rows() + 1)
            self.scroll_rows(n)
            target, _ = self.advance(self.top, min(crow, self.visible_rows() - 1))
            rowpos = self.row_of(self.cur)[0]
            tgt, moved = self.advance(rowpos, n)
            if moved == 0:
                self.set_cursor((0, 0) if n < 0 else self.doc_end(), shift)
            else:
                self.set_cursor(self._pos_in_row(tgt, self.want_x), shift, keep_x=True)
            self.break_typing()
            return
        if k == K.Key_Home:
            if ctrl:
                self.set_cursor((0, 0), shift)
            else:
                self.set_cursor(self.row_start_end(self.cur)[0], shift)
            self.break_typing()
            return
        if k == K.Key_End:
            if ctrl:
                self.set_cursor(self.doc_end(), shift)
            else:
                self.set_cursor(self.row_start_end(self.cur)[1], shift)
            self.break_typing()
            return
        if self.read_only:
            ev.ignore()
            return
        if k == K.Key_Backspace:
            if self.has_selection():
                self.delete_selection()
            elif ctrl:
                a = self.word_left(self.cur)
                self.replace_range(a, self.cur, "")
            elif self.cur != (0, 0):
                a = self.char_left(self.cur) if self.cur[1] == 0 else (self.cur[0], self.cur[1] - 1)
                self.replace_range(a, self.cur, "", typing="back")
            return
        if k == K.Key_Delete:
            if shift and not ctrl:
                ev.ignore()      # Shift+Del = Cut (window action)
                return
            if self.has_selection():
                self.delete_selection()
            elif ctrl:
                self.replace_range(self.cur, self.word_right(self.cur), "")
            else:
                b = self.char_right(self.cur)
                if b != self.cur:
                    self.replace_range(self.cur, b, "", typing="del")
            return
        if k in (K.Key_Return, K.Key_Enter):
            self.insert_text("\n", typing="enter")
            return
        if k == K.Key_Tab and not ctrl and not alt:
            self.insert_text("\t", typing="type")
            return
        t = ev.text()
        if t and t.isprintable() and (not ctrl or alt) and k != K.Key_Escape:
            self.insert_text(t, typing="type")
            return
        if t == "\t":
            self.insert_text("\t", typing="type")
            return
        super().keyPressEvent(ev)

    def event(self, ev):
        # Tab must reach keyPressEvent instead of moving the focus
        from PyQt6.QtCore import QEvent
        if ev.type() == QEvent.Type.KeyPress and ev.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            self.keyPressEvent(ev)
            return True
        return super().event(ev)

    def inputMethodEvent(self, ev):
        t = ev.commitString()
        if t and not self.read_only:
            self.insert_text(t, typing="type")
        ev.accept()

    def inputMethodQuery(self, q):
        if q == Qt.InputMethodQuery.ImCursorRectangle:
            rc = self.caret_rect()
            if rc is not None:
                d = self.dpr()
                return QRectF(rc.x() / d, rc.y() / d, rc.width() / d, rc.height() / d).toRect()
            return QRect()
        if q == Qt.InputMethodQuery.ImEnabled:
            return True
        return super().inputMethodQuery(q)

    # ---- mouse -------------------------------------------------------------------------------
    def _dev(self, pt):
        d = self.dpr()
        return pt.x() * d, pt.y() * d

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            dx, dy = self._dev(ev.position())
            pos = self.pos_at(dx, dy)
            shift = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            now = time.monotonic()
            self.break_typing()
            self._word_drag = None
            self.set_cursor(pos, shift)
            self._dragging = True
            self._drag_pos = ev.position()
        elif ev.button() == Qt.MouseButton.RightButton:
            dx, dy = self._dev(ev.position())
            pos = self.pos_at(dx, dy)
            a, b = self._sel_range()
            if not (a <= pos <= b) or a == b:
                self.set_cursor(pos)
        super().mousePressEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            dx, dy = self._dev(ev.position())
            pos = self.pos_at(dx, dy)
            a, b = self.word_at(pos)
            self._word_drag = (a, b)
            self.anc = a
            self.set_cursor(b, keep_anchor=True)
            self._dragging = True

    def mouseMoveEvent(self, ev):
        if self._dragging and ev.buttons() & Qt.MouseButton.LeftButton:
            self._drag_pos = ev.position()
            self._drag_to(ev.position())
            vh = self.viewport().height()
            vw = self.viewport().width()
            y, x = ev.position().y(), ev.position().x()
            if y < 0 or y > vh or (not self.wrap and (x < 0 or x > vw)):
                if not self._scroll_timer.isActive():
                    self._scroll_timer.start()
            else:
                self._scroll_timer.stop()

    def _drag_to(self, pt):
        dx, dy = self._dev(pt)
        dy = max(-1, min(dy, self.vp_h() - 1))
        pos = self.pos_at(dx, dy)
        if self._word_drag:
            a, b = self._word_drag
            wa, wb = self.word_at(pos)
            if pos < a:
                self.anc = b
                self.set_cursor(wa, keep_anchor=True)
            else:
                self.anc = a
                self.set_cursor(max(wb, b), keep_anchor=True)
            return
        self.set_cursor(pos, keep_anchor=True)

    def _auto_scroll(self):
        if not self._dragging or self._drag_pos is None:
            self._scroll_timer.stop()
            return
        y = self._drag_pos.y()
        vh = self.viewport().height()
        if y < 0:
            self.scroll_rows(-max(1, int(-y // 10) + 1))
        elif y > vh:
            self.scroll_rows(max(1, int((y - vh) // 10) + 1))
        x = self._drag_pos.x()
        if not self.wrap:
            if x < 0:
                self.hx = max(0, self.hx - int(self.aw * 4))
            elif x > self.viewport().width():
                self.hx += int(self.aw * 4)
        self._drag_to(self._drag_pos)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._scroll_timer.stop()
        super().mouseReleaseEvent(ev)

    def wheelEvent(self, ev):
        d = ev.angleDelta()
        mods = ev.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            if d.y():
                self.zoomRequested.emit(1 if d.y() > 0 else -1)
            ev.accept()
            return
        dy, dx = d.y(), d.x()
        if mods & Qt.KeyboardModifier.ShiftModifier and not dx:
            dx, dy = dy, 0
        if dy:
            lines = QApplication.wheelScrollLines()
            self._wheel_acc = getattr(self, "_wheel_acc", 0) + dy
            steps = int(self._wheel_acc / 120 * lines)
            if steps:
                self._wheel_acc -= steps * 120 / lines
                self.scroll_rows(-steps)
        if dx and not self.wrap:
            hs = self.horizontalScrollBar()
            hs.setValue(hs.value() - int(dx / 120 * self.aw * 6))
        ev.accept()

    def contextMenuEvent(self, ev):
        self.contextMenuWanted.emit(ev.globalPos())

    # ---- file drops --------------------------------------------------------------------------
    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dragMoveEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        urls = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
        if urls:
            ev.acceptProposedAction()
            self.filesDropped.emit(urls)

    # ================================================================== status helpers
    def line_col(self):
        l, c = self.cur
        return l + 1, c + 1
