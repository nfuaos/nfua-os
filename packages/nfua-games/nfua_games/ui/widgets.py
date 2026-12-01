"""Small painted parts of the Esports look: chamfered card, Play button, segmented switch,
the navigation list, chips and the cover loader. Model B: every size is in device pixels."""
import os
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QImageReader, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import QAbstractButton, QFrame, QSizePolicy, QWidget

from . import look
from .look import C, qc


def slot_pixmap(slot, size, colour=None, scale=1.0):
    """A picture by slot name from the app's manifest (None when it cannot be drawn). SIZE is
    logical; the pixmap has SIZE x SCALE device pixels and ratio 1 (model B draws 1:1)."""
    from nfua_common import assets
    from nfua_common.qt import assets as qassets
    key = (slot, size, colour, scale, look.MODE["now"])
    if key in _pix:
        return _pix[key]
    try:
        if not _manifest:
            _manifest.append(assets.load(MANIFEST))
        r = _manifest[0].resolve(slot, size)
        pm = qassets.pixmap(r, size, colour=colour or C.get("text"), ratio=float(scale))
        if pm is not None and not pm.isNull():
            pm.setDevicePixelRatio(1.0)
    except Exception:
        pm = None
    if len(_pix) > 300:
        _pix.clear()
    _pix[key] = pm
    return pm


MANIFEST = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
                        "assets", "slots.json")
_manifest = []
_pix = {}


def chip(p, x, y, text, font, fg, bg, s, border=None):
    """A small chamfered label; returns its width (device px)."""
    fm = p.fontMetrics() if p.font() == font else None
    p.setFont(font)
    fm = p.fontMetrics()
    pad = max(3, int(round(5 * s)))
    h = fm.height() + max(2, int(round(2 * s)))
    w = fm.horizontalAdvance(text) + 2 * pad
    path = look.chamfer_path(QRectF(x, y, w, h), max(2, int(round(4 * s))), "tl,br")
    p.setPen(QPen(QColor(border)) if border else Qt.PenStyle.NoPen)
    p.setBrush(QColor(bg))
    p.drawPath(path)
    p.setPen(QColor(fg))
    p.drawText(QRect(int(x), int(y), int(w), int(h)), Qt.AlignmentFlag.AlignCenter, text)
    return w


class Card(QFrame):
    """A chamfered card with a thin gold line at the top (the folder set's lip)."""

    def __init__(self, lk, parent=None, gold=True):
        super().__init__(parent)
        self.lk = lk
        self.gold = gold
        self.setObjectName("card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, _e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0, 0, -1, -1)
        cut = self.lk.cut(12)
        path = look.chamfer_path(r, cut)
        g = QLinearGradient(0, 0, 0, r.height())
        g.setColorAt(0, qc("card_top"))
        g.setColorAt(1, qc("card"))
        p.setBrush(g)
        p.setPen(QPen(qc("card_border"), max(1, self.lk.px(1))))
        p.drawPath(path)
        if self.gold:
            pen = QPen(qc("gold_line"), max(1, self.lk.px(1)))
            p.setPen(pen)
            y = max(1, self.lk.px(1))
            p.drawLine(QPointF(cut + y, y), QPointF(r.right() - y, y))
        p.end()


class PlayButton(QAbstractButton):
    """The big gold Play button (chamfered); `mode` play / running / setup / off."""

    def __init__(self, lk, parent=None):
        super().__init__(parent)
        self.lk = lk
        self.mode = "play"
        self.setText("PLAY")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._hover = False

    def sizeHint(self):
        return QSize(self.lk.px(220), self.lk.px(52))

    def set_mode(self, mode, text):
        self.mode = mode
        self.setText(text)
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, _e):
        lk = self.lk
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0, 0, -1, -1)
        path = look.chamfer_path(r, lk.cut(14))
        on = self.isEnabled() and self.mode in ("play", "setup", "install")
        if self.mode == "running":
            fill, fg = qc("running"), QColor("#06140c")
        elif not on:
            fill, fg = qc("line"), qc("text_faint")
        else:
            g = QLinearGradient(0, 0, 0, r.height())
            g.setColorAt(0, qc("play_hover") if self._hover or self.isDown() else qc("play_top"))
            g.setColorAt(1, qc("play_bottom"))
            fill, fg = g, qc("gold_text")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawPath(path)
        if self.hasFocus():
            p.setPen(QPen(qc("accent"), max(2, lk.px(2))))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(look.chamfer_path(r.adjusted(lk.px(1), lk.px(1), -lk.px(1), -lk.px(1)), lk.cut(13)))
        p.setFont(lk.heading(17, 2.5))
        fm = p.fontMetrics()
        icon = slot_pixmap("games.play", 24, fg.name(), lk.s) if self.mode in ("play", "running") else None
        tw = fm.horizontalAdvance(self.text())
        iw = (icon.width() + lk.px(10)) if icon is not None and not icon.isNull() else 0
        x = int((r.width() - tw - iw) / 2)
        if iw:
            p.drawPixmap(x, int((r.height() - icon.height()) / 2), icon)
        p.setPen(fg)
        p.drawText(QRect(x + iw, 0, tw + 2, int(r.height())), Qt.AlignmentFlag.AlignVCenter, self.text())
        p.end()


class Segmented(QWidget):
    """A row of chamfered choices (Leave / On / Off); `changed(value)` on a user's click."""
    changed = pyqtSignal(str)

    def __init__(self, lk, items, parent=None):
        super().__init__(parent)
        self.lk = lk
        self.items = list(items)            # [(value, text)]
        self.value = self.items[0][0]
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def _text_widths(self):
        from PyQt6.QtGui import QFontMetrics
        fm = QFontMetrics(self.lk.font(12, bold=True))
        return [fm.horizontalAdvance(t) + self.lk.px(24) for _v, t in self.items]

    def sizeHint(self):
        return QSize(sum(self._text_widths()), self.lk.px(30))

    def minimumSizeHint(self):
        return self.sizeHint()

    def set_items(self, items):
        """New texts (e.g. counts): the size follows them, nothing is ever cut."""
        self.items = list(items)
        self.updateGeometry()
        self.setMinimumWidth(self.sizeHint().width())
        self.update()

    def set_value(self, v):
        if v != self.value:
            self.value = v
            self.update()

    def _rects(self):
        """One part per choice, each as wide as its own text + padding; extra room is shared out
        evenly (a long text never gets the width of a short one)."""
        ws = self._text_widths()
        n = len(ws)
        extra = max(0.0, (self.width() - sum(ws)) / max(1, n))
        out, x = [], 0.0
        for w in ws:
            out.append(QRectF(x, 0, w + extra - 1, self.height() - 1))
            x += w + extra
        return out

    def mousePressEvent(self, e):
        if not self.isEnabled():
            return
        for (v, _t), r in zip(self.items, self._rects()):
            if r.contains(e.position()):
                if v != self.value:
                    self.value = v
                    self.update()
                    self.changed.emit(v)
                return

    def keyPressEvent(self, e):
        vals = [v for v, _t in self.items]
        i = vals.index(self.value) if self.value in vals else 0
        if e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            j = max(0, min(len(vals) - 1, i + (1 if e.key() == Qt.Key.Key_Right else -1)))
            if j != i:
                self.value = vals[j]
                self.update()
                self.changed.emit(self.value)
            return
        super().keyPressEvent(e)

    def paintEvent(self, _e):
        lk = self.lk
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0, 0, -1, -1)
        outer = look.chamfer_path(r, lk.cut(7))
        p.setPen(QPen(qc("field_border_focus") if self.hasFocus() else qc("field_border"), max(1, lk.px(1))))
        p.setBrush(qc("seg"))
        p.drawPath(outer)
        p.setFont(lk.font(12, bold=True))
        rects = self._rects()
        for k, ((v, t), rr) in enumerate(zip(self.items, rects)):
            on = v == self.value
            if on:
                corners = ",".join(c for c, keep in (("tl", k == 0), ("br", k == len(rects) - 1)) if keep) or "none"
                path = look.chamfer_path(rr.adjusted(lk.px(2), lk.px(2), -lk.px(2), -lk.px(2)), lk.cut(5), corners)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(qc("accent_text_bg") if self.isEnabled() else qc("line"))
                p.drawPath(path)
                p.setPen(qc("seg_on_text") if self.isEnabled() else qc("text_faint"))
            else:
                p.setPen(qc("text_dim") if self.isEnabled() else qc("text_faint"))
            p.drawText(rr.toRect(), Qt.AlignmentFlag.AlignCenter, t)
        p.end()


class NavList(QWidget):
    """The views on the left: icon, title, count; the chosen one with an accent bar."""
    chosen = pyqtSignal(str)

    def __init__(self, lk, items, parent=None):
        super().__init__(parent)
        self.lk = lk
        self.items = list(items)            # [(view, title)]
        self.counts = {}
        self.current = self.items[0][0]
        self.hover = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def row_h(self):
        return self.lk.px(40)

    def sizeHint(self):
        return QSize(self.lk.px(220), self.row_h() * len(self.items))

    def minimumSizeHint(self):
        return self.sizeHint()

    def set_current(self, view):
        self.current = view
        self.update()

    def _at(self, y):
        i = int(y // self.row_h())
        return self.items[i][0] if 0 <= i < len(self.items) else None

    def mouseMoveEvent(self, e):
        h = self._at(e.position().y())
        if h != self.hover:
            self.hover = h
            self.update()

    def leaveEvent(self, e):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        v = self._at(e.position().y())
        if v:
            self.current = v
            self.update()
            self.chosen.emit(v)

    def keyPressEvent(self, e):
        vals = [v for v, _t in self.items]
        i = vals.index(self.current)
        if e.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            j = max(0, min(len(vals) - 1, i + (1 if e.key() == Qt.Key.Key_Down else -1)))
            self.current = vals[j]
            self.update()
            self.chosen.emit(self.current)
            return
        super().keyPressEvent(e)

    def paintEvent(self, _e):
        lk = self.lk
        p = QPainter(self)
        h = self.row_h()
        for i, (v, title) in enumerate(self.items):
            r = QRect(0, i * h, self.width(), h)
            on = v == self.current
            if on or v == self.hover:
                path = look.chamfer_path(QRectF(r).adjusted(lk.px(8), lk.px(3), -lk.px(8), -lk.px(3)), lk.cut(7))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(qc("accent", 0.22 if on else 0.0) if on else qc("nav_hover"))
                p.drawPath(path)
                if on:
                    p.setBrush(qc("accent"))
                    p.drawRect(QRect(lk.px(8), r.top() + lk.px(8), lk.px(3), h - lk.px(16)))
            icon = slot_pixmap("games.nav." + v, 20, C["glow"] if on else C["text_dim"], lk.s)
            x = lk.px(22)
            if icon is not None and not icon.isNull():
                p.drawPixmap(x, r.top() + (h - icon.height()) // 2, icon)
            x += lk.px(32)
            p.setFont(lk.font(13, bold=on))
            p.setPen(qc("text") if on else qc("text_dim"))
            p.drawText(QRect(x, r.top(), self.width() - x - lk.px(50), h), Qt.AlignmentFlag.AlignVCenter, title)
            n = self.counts.get(v)
            if n is not None:
                p.setFont(lk.font(11, bold=True))
                p.setPen(qc("gold") if on else qc("text_faint"))
                p.drawText(QRect(0, r.top(), self.width() - lk.px(20), h),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, str(n))
        if self.hasFocus():
            i = [v for v, _t in self.items].index(self.current)
            p.setPen(QPen(qc("field_border_focus"), max(1, lk.px(1)), Qt.PenStyle.DotLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRect(lk.px(6), i * h + lk.px(2), self.width() - lk.px(13), h - lk.px(5)))
        p.end()


DEFAULT_CACHE_BYTES = 48 * 1024 * 1024


class CoverLoader(QObject):
    """Decodes cover pictures off the GUI thread at the size they are drawn; `loaded(key, image)`."""
    loaded = pyqtSignal(str, QImage)

    def __init__(self, parent=None, workers=2, max_bytes=DEFAULT_CACHE_BYTES):
        super().__init__(parent)
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="nfua-games-cover")
        self.cache = OrderedDict()
        self.cache_bytes = 0
        self.max_bytes = max(0, int(max_bytes))
        self.pending = set()
        self.lock = threading.Lock()
        self.sync = False             # tests: decode in the caller's thread

    @staticmethod
    def key(path, w, h, mode):
        return "%s|%d|%d|%s" % (path, w, h, mode)

    def _evict_locked(self):
        while self.cache and self.cache_bytes > self.max_bytes:
            _k, old = self.cache.popitem(last=False)
            self.cache_bytes = max(0, self.cache_bytes - old.sizeInBytes())

    def _put_locked(self, k, img):
        nbytes = img.sizeInBytes()
        old = self.cache.pop(k, None)
        if old is not None:
            self.cache_bytes = max(0, self.cache_bytes - old.sizeInBytes())
        if nbytes <= self.max_bytes:
            self.cache[k] = img
            self.cache_bytes += nbytes
            self._evict_locked()

    def clear(self):
        with self.lock:
            self.cache.clear()
            self.cache_bytes = 0

    def get(self, path, w, h, mode="crop"):
        """The decoded image when ready, else None (asked for; `loaded` follows)."""
        k = self.key(path, w, h, mode)
        with self.lock:
            img = self.cache.get(k)
            if img is not None:
                self.cache.move_to_end(k)
                return img
            if k in self.pending:
                return None
            self.pending.add(k)
        if self.sync:
            return self._work(k, path, w, h, mode)
        self.pool.submit(self._work, k, path, w, h, mode)
        return None

    def _work(self, k, path, w, h, mode):
        img = decode(path, w, h, mode)
        with self.lock:
            self._put_locked(k, img)
            self.pending.discard(k)
        self.loaded.emit(k, img)
        return img

    def shutdown(self):
        self.pool.shutdown(wait=False, cancel_futures=True)


def decode(path, w, h, mode="crop"):
    """QImage of PATH filling w x h (crop: cover the box and cut the overflow; fit: inside)."""
    rd = QImageReader(path)
    rd.setAutoTransform(True)
    sz = rd.size()
    if sz.isValid() and sz.width() > 0 and sz.height() > 0 and w > 0 and h > 0:
        fx, fy = w / sz.width(), h / sz.height()
        f = max(fx, fy) if mode == "crop" else min(fx, fy)
        if f < 1:
            rd.setScaledSize(QSize(max(1, int(sz.width() * f + 0.5)), max(1, int(sz.height() * f + 0.5))))
    img = rd.read()
    if img.isNull():
        return QImage()
    if mode == "crop":
        img = img.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        x = max(0, (img.width() - w) // 2)
        y = max(0, (img.height() - h) // 2) if img.height() > h * 1.0 else 0
        img = img.copy(x, y, w, h)
    else:
        img = img.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


def initials(name):
    words = [w for w in "".join(c if c.isalnum() or c.isspace() else " " for c in name).split() if w]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()
