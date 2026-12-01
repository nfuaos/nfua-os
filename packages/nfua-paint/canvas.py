"""The picture area: zoom around the cursor, pan (Space+drag, middle drag, scroll bars),
fast drawing and routing of mouse/keyboard input to the active tool.

Zoom is in device pixels: 100 % = one picture pixel on one screen pixel (at 200 %
desktop scaling the picture looks exactly like the screen it was taken from).  The
rendered picture is kept in a device-size cache, so tool overlays (crop frame, shapes,
selections) repaint without redrawing the picture; edits re-render only their dirty
rectangle.  Zoomed out, the picture is drawn from halved copies (built once, patched on
edits) with bilinear filtering; zoomed in, pixels are drawn as sharp squares."""

import math
import time

from PyQt6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import QGridLayout, QScrollBar, QWidget

import ui
from document import blit

ZOOM_MIN, ZOOM_MAX = 1 / 64, 64.0
# Clean zoom steps only: 1/n below 100 %, whole numbers above, so pixels map evenly
# (every picture pixel covers the same number of screen pixels).  The wheel and
# Ctrl+plus/minus move one step per notch; 100 % is always one of them.
PRESETS = [1 / 64, 1 / 48, 1 / 32, 1 / 24, 1 / 16, 1 / 12, 1 / 8, 1 / 6, 1 / 5, 1 / 4, 1 / 3, 1 / 2, 1.0,
           2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0, 16.0, 20.0, 24.0, 32.0, 48.0, 64.0]


def snap_preset(z):
    """The clean step nearest to z (in log scale)."""
    return min(PRESETS, key=lambda p: abs(math.log(p) - math.log(max(1e-6, z))))


def preset_below(z):
    """Largest clean step <= z (the smallest step when z is below all of them)."""
    return max([p for p in PRESETS if p <= z * 1.0001] or [PRESETS[0]])
MARGIN = 24              # logical px of free space kept around the picture
WHEEL_BURST_MS = 40      # wheel events this close to a zoom step belong to the same notch


class PEvent:
    """A mouse event in picture coordinates (floats) and device pixels."""
    __slots__ = ("x", "y", "dx", "dy", "button", "buttons", "mods", "pos")

    def __init__(self, view, ev):
        d = view.dpr()
        p = ev.position()
        self.pos = p
        self.dx, self.dy = p.x() * d, p.y() * d
        self.x, self.y = view.to_img(self.dx, self.dy)
        self.button = ev.button() if hasattr(ev, "button") else Qt.MouseButton.NoButton
        self.buttons = ev.buttons()
        self.mods = ev.modifiers()

    @property
    def ix(self):
        return int(math.floor(self.x))

    @property
    def iy(self):
        return int(math.floor(self.y))

    def shift(self):
        return bool(self.mods & Qt.KeyboardModifier.ShiftModifier)

    def ctrl(self):
        return bool(self.mods & Qt.KeyboardModifier.ControlModifier)

    def alt(self):
        return bool(self.mods & Qt.KeyboardModifier.AltModifier)


class Pyramid:
    """Halved copies of the picture for drawing it zoomed out."""

    def __init__(self):
        self.levels = []

    def reset(self, img):
        self.levels = [img]

    def level(self, k):
        while len(self.levels) <= k:
            prev = self.levels[-1]
            if prev.width() <= 1 and prev.height() <= 1:
                return prev
            self.levels.append(prev.scaled(max(1, prev.width() // 2), max(1, prev.height() // 2),
                                           Qt.AspectRatioMode.IgnoreAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))
        return self.levels[k]

    def update(self, rect):
        """Re-make the halved copies inside picture rect (pixels changed there)."""
        r = QRect(rect)
        for k in range(1, len(self.levels)):
            src, dst = self.levels[k - 1], self.levels[k]
            fx = dst.width() / src.width()
            fy = dst.height() / src.height()
            x0 = max(0, int(math.floor(r.left() * fx)) - 1)
            y0 = max(0, int(math.floor(r.top() * fy)) - 1)
            x1 = min(dst.width(), int(math.ceil((r.right() + 1) * fx)) + 1)
            y1 = min(dst.height(), int(math.ceil((r.bottom() + 1) * fy)) + 1)
            if x1 <= x0 or y1 <= y0:
                return
            sx0, sy0 = int(math.floor(x0 / fx)), int(math.floor(y0 / fy))
            sx1 = min(src.width(), int(math.ceil(x1 / fx)))
            sy1 = min(src.height(), int(math.ceil(y1 / fy)))
            part = src.copy(sx0, sy0, sx1 - sx0, sy1 - sy0).scaled(
                x1 - x0, y1 - y0, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            blit(dst, x0, y0, part)
            r = QRect(x0, y0, x1 - x0, y1 - y0)


def checker(size=8):
    img = QImage(size * 2, size * 2, QImage.Format.Format_RGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    p.fillRect(0, 0, size, size, QColor("#cccccc"))
    p.fillRect(size, size, size, size, QColor("#cccccc"))
    p.end()
    return img


class CanvasView(QWidget):
    zoomChanged = pyqtSignal(float)
    cursorMoved = pyqtSignal(object)        # (x, y) picture px or None
    viewChanged = pyqtSignal()

    def __init__(self, win, doc):
        super().__init__()
        self.win = win
        self.doc = None
        self.zoom = 1.0
        self.ox = 0.0                # device px of the picture's top-left corner
        self.oy = 0.0
        self.fit_mode = True
        self.fit_cap = None
        self.tool = None
        self.grid = False
        self.cache = None
        self.cache_dirty = QRect()    # device rect still to render
        self.pyr = Pyramid()
        self._checker = checker(8)
        self._pan = None             # (start device pos, ox, oy)
        self._space = False
        self._last_pos = None
        self.timing = []             # (what, ms) for benchmarks
        self.clock = lambda: time.monotonic() * 1000.0     # ms; tests replace it
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAcceptDrops(False)
        self.setMinimumSize(80, 60)
        self.set_document(doc)

    # ---------------------------------------------------------------- document
    def set_document(self, doc):
        if self.doc is not None:
            try:
                self.doc.changed.disconnect(self._doc_changed)
                self.doc.reshaped.disconnect(self._doc_reshaped)
            except TypeError:
                pass
        self.doc = doc
        doc.changed.connect(self._doc_changed)
        doc.reshaped.connect(self._doc_reshaped)
        self.pyr.reset(doc.image)
        self.fit_mode = True
        self.fit_or_actual()

    def _doc_changed(self, rect):
        if self.pyr.levels and self.pyr.levels[0] is not self.doc.image:
            self.pyr.reset(self.doc.image)
        elif len(self.pyr.levels) > 1:
            self.pyr.update(rect)
        self.invalidate_img_rect(rect)

    def _doc_reshaped(self, shift):
        self.pyr.reset(self.doc.image)
        if self.fit_mode:
            self.fit(self.fit_cap)
        else:
            if shift:                     # (x, y) of the new origin in old picture px
                self.ox += shift[0] * self.zoom
                self.oy += shift[1] * self.zoom
            self.clamp_offset()
            self.invalidate()
        if self.tool is not None:
            self.tool.image_reshaped()
        self.viewChanged.emit()

    # ---------------------------------------------------------------- geometry
    def dpr(self):
        return self.devicePixelRatioF() or 1.0

    def dev_size(self):
        d = self.dpr()
        return int(round(self.width() * d)), int(round(self.height() * d))

    def to_img(self, dx, dy):
        return (dx - self.ox) / self.zoom, (dy - self.oy) / self.zoom

    def to_dev(self, ix, iy):
        return self.ox + ix * self.zoom, self.oy + iy * self.zoom

    def dev_x(self, ix):
        """Device x of picture boundary ix, rounded the way the picture is drawn."""
        return int(round(self.ox + ix * self.zoom))

    def dev_y(self, iy):
        return int(round(self.oy + iy * self.zoom))

    def img_dev_rect(self):
        img = self.doc.image
        return QRectF(self.ox, self.oy, img.width() * self.zoom, img.height() * self.zoom)

    def visible_img_rect(self):
        """Picture pixels currently on screen (QRect, clipped to the picture)."""
        w, h = self.dev_size()
        x0, y0 = self.to_img(0, 0)
        x1, y1 = self.to_img(w, h)
        r = QRect(int(math.floor(x0)), int(math.floor(y0)),
                  int(math.ceil(x1)) - int(math.floor(x0)), int(math.ceil(y1)) - int(math.floor(y0)))
        return r.intersected(self.doc.image.rect())

    def fit_zoom(self):
        w, h = self.dev_size()
        m = 2 * MARGIN * self.dpr()
        img = self.doc.image
        return max(ZOOM_MIN, min((w - m) / max(1, img.width()), (h - m) / max(1, img.height())))

    def fit_or_actual(self):
        """On open: fit to the window, but never larger than 100 % (a screenshot opens at
        its real size).  Stays in this mode while the window settles: the window manager
        maximizes the window after the first layout (seen under xfwm4: a 1200 px picture
        ended up at 200 %)."""
        self.fit(cap=1.0)

    def _fit_target(self):
        z = preset_below(self.fit_zoom())
        return min(z, self.fit_cap) if self.fit_cap else z

    def fit(self, cap=None):
        """Largest clean zoom step at which the whole picture fits (Ctrl+0 may enlarge;
        the automatic fit on open is capped at 100 %)."""
        self.fit_mode = True
        self.fit_cap = cap or None
        self._apply_zoom(self._fit_target(), None)
        self.center()

    def center(self):
        w, h = self.dev_size()
        img = self.doc.image
        self.ox = round((w - img.width() * self.zoom) / 2)
        self.oy = round((h - img.height() * self.zoom) / 2)
        self.clamp_offset()
        self.invalidate()

    def clamp_offset(self):
        w, h = self.dev_size()
        m = MARGIN * self.dpr()
        img = self.doc.image
        iw, ih = img.width() * self.zoom, img.height() * self.zoom
        if iw + 2 * m <= w:
            self.ox = round((w - iw) / 2)
        else:
            self.ox = round(min(m, max(w - m - iw, self.ox)))
        if ih + 2 * m <= h:
            self.oy = round((h - ih) / 2)
        else:
            self.oy = round(min(m, max(h - m - ih, self.oy)))

    def set_zoom(self, z, anchor=None):
        """Zoom to z keeping device point `anchor` (default: view centre) still."""
        self.fit_mode = False
        self._apply_zoom(z, anchor)

    def _apply_zoom(self, z, anchor):
        z = max(ZOOM_MIN, min(ZOOM_MAX, z))
        w, h = self.dev_size()
        if anchor is None:
            anchor = (w / 2.0, h / 2.0)
        ax, ay = anchor
        ix, iy = self.to_img(ax, ay)
        self.zoom = z
        self.ox = ax - ix * z
        self.oy = ay - iy * z
        self.clamp_offset()
        self.invalidate()
        self.zoomChanged.emit(self.zoom)
        self.viewChanged.emit()

    def zoom_step(self, direction, anchor=None):
        z = self.zoom
        if direction > 0:
            nz = next((p for p in PRESETS if p > z * 1.001), ZOOM_MAX)
        else:
            nz = next((p for p in reversed(PRESETS) if p < z / 1.001), ZOOM_MIN)
        self.set_zoom(nz, anchor)

    def pan_by(self, dx, dy):
        if not dx and not dy:
            return
        self.ox += dx
        self.oy += dy
        old = (self.ox, self.oy)
        self.clamp_offset()
        self.invalidate()
        self.viewChanged.emit()
        return old != (self.ox, self.oy)

    def scroll_to_img(self, ix, iy):
        """Make picture point visible (used by keyboard nudges)."""
        w, h = self.dev_size()
        m = MARGIN * self.dpr()
        dx, dy = self.to_dev(ix, iy)
        sx = (m - dx) if dx < m else ((w - m - dx) if dx > w - m else 0)
        sy = (m - dy) if dy < m else ((h - m - dy) if dy > h - m else 0)
        if sx or sy:
            self.pan_by(sx, sy)

    # ---------------------------------------------------------------- rendering
    def invalidate(self):
        self.cache_dirty = QRect(0, 0, *self.dev_size())
        self.update()

    def invalidate_img_rect(self, rect):
        if rect.isNull() or rect.isEmpty():
            self.invalidate()
            return
        x0 = int(math.floor(self.ox + rect.left() * self.zoom)) - 2
        y0 = int(math.floor(self.oy + rect.top() * self.zoom)) - 2
        x1 = int(math.ceil(self.ox + (rect.right() + 1) * self.zoom)) + 2
        y1 = int(math.ceil(self.oy + (rect.bottom() + 1) * self.zoom)) + 2
        r = QRect(x0, y0, x1 - x0, y1 - y0).intersected(QRect(0, 0, *self.dev_size()))
        if r.isEmpty():
            return
        self.cache_dirty = self.cache_dirty.united(r)
        d = self.dpr()
        self.update(QRect(int(r.x() / d) - 1, int(r.y() / d) - 1, int(r.width() / d) + 3, int(r.height() / d) + 3))

    def update_dev(self, r):
        """Repaint a device rect of overlay (cache untouched)."""
        d = self.dpr()
        rr = QRectF(r)
        self.update(QRect(int(rr.x() / d) - 2, int(rr.y() / d) - 2, int(rr.width() / d) + 5, int(rr.height() / d) + 5))

    def render_cache(self):
        w, h = self.dev_size()
        if self.cache is None or self.cache.width() != w or self.cache.height() != h:
            self.cache = QImage(max(1, w), max(1, h), QImage.Format.Format_RGB32)
            self.cache_dirty = QRect(0, 0, w, h)
        r = self.cache_dirty.intersected(QRect(0, 0, w, h))
        self.cache_dirty = QRect()
        if r.isEmpty():
            return
        t0 = time.perf_counter()
        p = QPainter(self.cache)
        p.setClipRect(r)
        p.fillRect(r, ui.C_BG)
        img = self.doc.image
        z = self.zoom
        ir = self.img_dev_rect()
        vis = QRectF(r).intersected(ir)
        if not vis.isEmpty():
            # shadow-ish frame
            if img.hasAlphaChannel():
                p.save()
                p.setClipRect(vis.toAlignedRect().intersected(r))
                p.setBrushOrigin(QPoint(int(self.ox), int(self.oy)))
                p.fillRect(vis, self._checker_brush())
                p.restore()
            sx0 = max(0, int(math.floor((vis.left() - self.ox) / z)))
            sy0 = max(0, int(math.floor((vis.top() - self.oy) / z)))
            sx1 = min(img.width(), int(math.ceil((vis.right() - self.ox) / z)) + 1)
            sy1 = min(img.height(), int(math.ceil((vis.bottom() - self.oy) / z)) + 1)
            target = QRectF(self.ox + sx0 * z, self.oy + sy0 * z, (sx1 - sx0) * z, (sy1 - sy0) * z)
            if z >= 1.0 or z * max(img.width(), img.height()) < 4:
                p.drawImage(target, img, QRectF(sx0, sy0, sx1 - sx0, sy1 - sy0))
            else:
                k = max(0, int(math.floor(math.log2(1.0 / z) + 1e-9)))
                lvl = self.pyr.level(k)
                fx = lvl.width() / img.width()
                fy = lvl.height() / img.height()
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                p.drawImage(target, lvl, QRectF(sx0 * fx, sy0 * fy, (sx1 - sx0) * fx, (sy1 - sy0) * fy))
            if self.grid and z >= 6:
                self._draw_grid(p, vis, sx0, sy0, sx1, sy1)
        p.end()
        self.timing.append(("render", (time.perf_counter() - t0) * 1000, r.width() * r.height()))
        if len(self.timing) > 500:
            del self.timing[:250]

    def _checker_brush(self):
        from PyQt6.QtGui import QBrush
        return QBrush(self._checker)

    def _draw_grid(self, p, vis, sx0, sy0, sx1, sy1):
        p.save()
        c = QColor(128, 128, 128, 110)
        z = self.zoom
        top, bot = int(vis.top()), int(vis.bottom()) + 1
        left, right = int(vis.left()), int(vis.right()) + 1
        for ix in range(sx0, sx1 + 1):
            x = self.dev_x(ix)
            p.fillRect(x, top, 1, bot - top, c)
        for iy in range(sy0, sy1 + 1):
            y = self.dev_y(iy)
            p.fillRect(left, y, right - left, 1, c)
        p.restore()
        del z

    def paintEvent(self, ev):
        t0 = time.perf_counter()
        self.render_cache()
        p = QPainter(self)
        d = self.dpr()
        p.drawImage(QRectF(0, 0, self.cache.width() / d, self.cache.height() / d), self.cache)
        if self.tool is not None:
            p.save()
            p.scale(1.0 / d, 1.0 / d)
            self.tool.paint(p)
            p.restore()
        p.end()
        self.timing.append(("paint", (time.perf_counter() - t0) * 1000, 0))

    def resizeEvent(self, ev):
        if self.fit_mode:
            self._apply_zoom(self._fit_target(), None)
            self.center()
        else:
            self.clamp_offset()
            self.invalidate()
        self.viewChanged.emit()

    # ---------------------------------------------------------------- input
    def set_tool(self, tool):
        if self.tool is tool:
            return
        if self.tool is not None:
            self.tool.deactivate()
        self.tool = tool
        if tool is not None:
            tool.activate()
        self._update_cursor()
        self.update()

    def _update_cursor(self, pe=None):
        if self._pan is not None:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif self._space:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif self.tool is not None:
            c = self.tool.cursor(pe)
            self.setCursor(c if c is not None else Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, ev):
        self.setFocus()
        b = ev.button()
        if b == Qt.MouseButton.MiddleButton or (b == Qt.MouseButton.LeftButton and self._space):
            d = self.dpr()
            self._pan = (ev.position().x() * d, ev.position().y() * d, self.ox, self.oy)
            self._update_cursor()
            return
        if b in (Qt.MouseButton.BackButton, Qt.MouseButton.ForwardButton):
            return
        if self.tool is not None:
            self.tool.press(PEvent(self, ev))

    def mouseMoveEvent(self, ev):
        pe = PEvent(self, ev)
        self._last_pos = (pe.dx, pe.dy)
        if self._pan is not None:
            sx, sy, ox, oy = self._pan
            self.ox = ox + (pe.dx - sx)
            self.oy = oy + (pe.dy - sy)
            self.clamp_offset()
            self.invalidate()
            self.viewChanged.emit()
            return
        img = self.doc.image
        inside = 0 <= pe.x < img.width() and 0 <= pe.y < img.height()
        self.cursorMoved.emit((pe.ix, pe.iy) if inside else None)
        if self.tool is not None:
            if ev.buttons() & (Qt.MouseButton.LeftButton | Qt.MouseButton.RightButton):
                self.tool.move(pe)
            else:
                self.tool.hover(pe)
            self._update_cursor(pe)

    def mouseReleaseEvent(self, ev):
        if self._pan is not None and ev.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.LeftButton):
            self._pan = None
            self._update_cursor()
            return
        if self.tool is not None:
            self.tool.release(PEvent(self, ev))
            self._update_cursor(PEvent(self, ev))

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and self.tool is not None and not self._space:
            self.tool.double_click(PEvent(self, ev))

    def leaveEvent(self, ev):
        self.cursorMoved.emit(None)
        if self.tool is not None:
            self.tool.leave()

    def wheelEvent(self, ev):
        d = self.dpr()
        dy = ev.angleDelta().y()
        dx = ev.angleDelta().x()
        mods = ev.modifiers()
        if mods & Qt.KeyboardModifier.ShiftModifier and self.tool is not None and \
                self.tool.wheel_size(dy or dx):
            return
        if mods & Qt.KeyboardModifier.ShiftModifier or dx and not dy:
            self.pan_by((dy or dx) / 120.0 * 120 * d, 0)
            return
        if mods & Qt.KeyboardModifier.ControlModifier:
            self.pan_by(0, dy / 120.0 * 120 * d)
            return
        if not dy:
            return
        # one clean zoom step per notch (fine-step wheels add up to 120 first).  imwheel
        # (~/.imwheelrc: 3 scroll events per notch) sends a burst of events within a few
        # ms: everything closer than WHEEL_BURST_MS to the last step counts as that notch.
        t = self.clock()
        if (t - getattr(self, "_wheel_t", -10 ** 9)) < WHEEL_BURST_MS and \
                (dy > 0) == (getattr(self, "_wheel_dir", 0) > 0):
            self._wheel_acc = 0
            return
        self._wheel_acc = getattr(self, "_wheel_acc", 0) + dy
        steps = int(self._wheel_acc / 120)
        if not steps:
            return
        self._wheel_acc = 0
        steps = 1 if steps > 0 else -1          # never more than one step per notch
        self._wheel_t = t
        self._wheel_dir = steps
        pos = ev.position()
        anchor = (pos.x() * d, pos.y() * d)
        for _ in range(abs(steps)):
            self.zoom_step(1 if steps > 0 else -1, anchor)
        if self.tool is not None and self._last_pos:
            self.tool.view_changed()

    def event(self, ev):
        if ev.type() == QEvent.Type.ShortcutOverride and self.tool is not None and self.tool.wants_key(ev):
            ev.accept()
            return True
        return super().event(ev)

    def focusNextPrevChild(self, nxt):
        if self.tool is not None and self.tool.name == "crop":
            return False                   # Tab picks the crop handle
        return super().focusNextPrevChild(nxt)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Space and not ev.isAutoRepeat() and not (self.tool and self.tool.wants_space()):
            self._space = True
            self._update_cursor()
            return
        if self.tool is not None and self.tool.key(ev):
            return
        super().keyPressEvent(ev)

    def keyReleaseEvent(self, ev):
        if ev.key() == Qt.Key.Key_Space and not ev.isAutoRepeat():
            self._space = False
            self._update_cursor()
            return
        if self.tool is not None and self.tool.key_release(ev):
            return
        super().keyReleaseEvent(ev)

    def focusOutEvent(self, ev):
        self._space = False
        self._pan = None
        if self.tool is not None and self.tool.name in ("pencil", "brush", "highlighter", "eraser"):
            self.tool.commit()               # a stroke cut off by a popup / window switch
        super().focusOutEvent(ev)


class CanvasArea(QWidget):
    """The view plus Explorer-style scroll bars kept in step with it."""

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.hbar = QScrollBar(Qt.Orientation.Horizontal)
        self.vbar = QScrollBar(Qt.Orientation.Vertical)
        lay = QGridLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(view, 0, 0)
        lay.addWidget(self.vbar, 0, 1)
        lay.addWidget(self.hbar, 1, 0)
        self._sync = False
        view.viewChanged.connect(self.sync)
        view.zoomChanged.connect(lambda _z: self.sync())
        self.hbar.valueChanged.connect(self._hmoved)
        self.vbar.valueChanged.connect(self._vmoved)
        self.sync()

    def sync(self):
        v = self.view
        d = v.dpr()
        w, h = v.dev_size()
        m = MARGIN * d
        img = v.doc.image
        iw, ih = img.width() * v.zoom, img.height() * v.zoom
        self._sync = True
        for bar, view_len, img_len, off in ((self.hbar, w, iw, v.ox), (self.vbar, h, ih, v.oy)):
            total = img_len + 2 * m
            if total <= view_len:
                bar.setRange(0, 0)
                bar.setVisible(False)
            else:
                bar.setVisible(True)
                bar.setRange(0, int(math.ceil((total - view_len) / d)))
                bar.setPageStep(max(1, int(view_len / d)))
                bar.setSingleStep(40)
                bar.setValue(int(round((m - off) / d)))
        self._sync = False

    def _hmoved(self, val):
        if self._sync:
            return
        v = self.view
        d = v.dpr()
        v.ox = MARGIN * d - val * d
        v.clamp_offset()
        v.invalidate()
        v.fit_mode = False

    def _vmoved(self, val):
        if self._sync:
            return
        v = self.view
        d = v.dpr()
        v.oy = MARGIN * d - val * d
        v.clamp_offset()
        v.invalidate()
        v.fit_mode = False
