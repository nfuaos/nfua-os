"""The picture area: draws the picture fitted or zoomed, pans, plays animations, and
shows the loading spinner and error messages.

All geometry is in device pixels: at 100 % one picture pixel is one screen pixel,
whatever the desktop scale."""

import queue
import threading
import time

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QFont, QFontMetrics, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QWidget

import decode as D
import ui

ANIM_CACHE = 256 * D.MB


class Animator:
    """Plays an animated picture: a thread decodes frames ahead, the GUI shows them on time.
    Short animations are kept in memory after the first round, long ones keep streaming."""

    def __init__(self, pic, box, on_frame):
        self.pic, self.box, self.on_frame = pic, box, on_frame
        self.q = queue.Queue(maxsize=6)
        self.stop_ev = threading.Event()
        self.frames, self.bytes, self.keep = [], 0, True
        self.complete = False
        self.i = 0
        self.current = None
        self.paused = False
        self.timer = QTimer(singleShot=True)
        self.timer.timeout.connect(self._tick)
        self.thread = threading.Thread(target=self._produce, daemon=True, name="anim")
        self.thread.start()
        self.timer.start(0)

    def _produce(self):
        src = D.FrameSource(self.pic.path, self.pic.fmt, self.pic.via, self.box)
        got_any = False
        try:
            while not self.stop_ev.is_set():
                try:
                    item = src.next()
                except Exception:
                    item = None
                if item is None:
                    if not got_any:
                        self._put(("end", None))
                        return
                    self._put(("loop", None))
                    src.close()
                    src = D.FrameSource(self.pic.path, self.pic.fmt, self.pic.via, self.box)
                    got_any = False
                    continue
                got_any = True
                self._put(("frame", item))
                if item[2]:
                    self._put(("loop", None))
                    src.close()
                    src = D.FrameSource(self.pic.path, self.pic.fmt, self.pic.via, self.box)
                    got_any = False
        finally:
            src.close()

    def _put(self, item):
        while not self.stop_ev.is_set():
            try:
                self.q.put(item, timeout=0.2)
                return
            except queue.Full:
                pass

    def _tick(self):
        if self.paused:
            return
        if self.complete:
            img, delay = self.frames[self.i % len(self.frames)]
            self.i += 1
            self._show(img, delay)
            return
        try:
            kind, item = self.q.get_nowait()
        except queue.Empty:
            self.timer.start(8)                 # the decoder is behind
            return
        if kind == "end":
            return
        if kind == "loop":
            if self.keep and len(self.frames) > 1:
                self.complete = True             # everything in memory: loop from there
                self.stop_ev.set()
                self.i = 0
                self._drain()
            self.timer.start(0)
            return
        img, delay, last = item
        if self.keep:
            self.frames.append((img, delay))
            self.bytes += img.sizeInBytes()
            if self.bytes > ANIM_CACHE:
                self.keep = False
                self.frames = []
        self._show(img, delay)

    def _show(self, img, delay):
        self.current = img
        self.on_frame()
        self.timer.start(max(10, delay))

    def _drain(self):
        try:
            while True:
                self.q.get_nowait()
        except queue.Empty:
            pass

    def set_paused(self, paused):
        self.paused = paused
        if paused:
            self.timer.stop()
        else:
            self.timer.start(0)

    def stop(self):
        self.stop_ev.set()
        self.timer.stop()
        self._drain()
        self.frames = []
        self.current = None


class Canvas(QWidget):
    double_clicked = pyqtSignal()
    context_menu = pyqtSignal(object)        # global QPoint
    back_button = pyqtSignal()
    forward_button = pyqtSignal()
    zoom_changed = pyqtSignal()
    need = pyqtSignal()                      # wants a sharper source (full image / region)
    activity = pyqtSignal()                  # mouse moved (full screen cursor hiding)
    wheel_nav = pyqtSignal(int)              # slide show: wheel flips pictures
    drag_out = pyqtSignal()                  # the picture is dragged out of the window (as a file)
    play_clicked = pyqtSignal()              # the play button of a video clip
    resized = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.pic = None
        self.path = None
        self.zoom = None                     # None: fit to the window
        self.cx = self.cy = 0.0              # picture point at the centre (when zoomed)
        self.message = None                  # (title, detail) instead of a picture
        self.waiting = False                 # a picture is on its way
        self.wait_started = 0.0
        self.k = ui.C
        self.dark = False                    # black background (full screen)
        self.slideshow = False
        self.drag = None
        self.press_pos = None
        self.anim = None
        self.anim_paused = False
        self.region = None                   # (path, scale, QRect, QImage) for vector / huge
        self.region_token = 0
        self.checker = None
        self.checker_dpr = 0
        self.transparency = "checker"        # checker | dark | light
        self.toast_text = ""
        self.toast_until = 0.0
        self.fade_from = None
        self.fade_t = 1.0
        self.spin_angle = 0
        self.spin_timer = QTimer(self, interval=33, timeout=self._spin)
        self.toast_timer = QTimer(self, singleShot=True, timeout=self.update)
        self.need_timer = QTimer(self, singleShot=True, interval=90, timeout=self.need.emit)
        self.fade_anim = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=380)
        self.fade_anim.valueChanged.connect(self._fade_step)
        self.on_painted = None               # callback(pic) after a picture was drawn (timing trace)
        # smooth zoom
        self.z_from = self.z_to = 1.0
        self.z_anchor = None
        self.z_t0 = 0.0
        self.z_dur = 0.17
        self.z_toast = True
        self.zoom_timer = QTimer(self, interval=7, timeout=self._zoom_step)
        self.smooth_zoom = True
        self.keep_zoom = False               # keep zoom and position when flipping pictures
        # flick panning
        self.samples = []                    # (time, QPointF) while dragging
        self.vx = self.vy = 0.0
        self.flick_t = 0.0
        self.flick_timer = QTimer(self, interval=7, timeout=self._flick_step)
        # navigator (mini map) shown while zoomed in
        self.nav_until = 0.0
        self.nav_drag = False
        self.nav_cache = None                # (preview key, QPixmap)
        self.nav_timer = QTimer(self, singleShot=True, timeout=self.update)
        self.mouse_dev = None                # last mouse position (device px) over the canvas
        self.fade_anim.finished.connect(self._fade_done)

    # ---------------------------------------------------------------- geometry
    def dpr(self):
        return self.devicePixelRatioF()

    def box(self):
        """Picture area in device pixels."""
        d = self.dpr()
        return max(1, round(self.width() * d)), max(1, round(self.height() * d))

    def fit_scale(self):
        if not self.pic_ok():
            return 1.0
        vw, vh = self.box()
        w, h = self.pic.width, self.pic.height
        return min(1.0, vw / w, vh / h)

    def eff_zoom(self):
        return self.fit_scale() if self.zoom is None else self.zoom

    def min_zoom(self):
        return min(self.fit_scale(), 1.0)

    def max_zoom(self):
        if not self.pic_ok():
            return 32.0
        vw, vh = self.box()
        fill = min(vw / self.pic.width, vh / self.pic.height)
        return max(32.0, fill * 2)

    def is_fit(self):
        return self.zoom is None

    def pic_ok(self):
        return self.pic is not None and self.pic.ok

    def origin(self):
        """Top-left corner of the picture (device pixels) and the zoom."""
        vw, vh = self.box()
        z = self.eff_zoom()
        W, H = self.pic.width * z, self.pic.height * z
        if self.zoom is None:
            return float((vw - round(W)) // 2), float((vh - round(H)) // 2), z
        x0 = vw / 2 - self.cx * z
        y0 = vh / 2 - self.cy * z
        return float(round(x0)), float(round(y0)), z

    def pannable(self):
        if not self.pic_ok() or self.zoom is None:
            return False
        vw, vh = self.box()
        z = self.zoom
        return self.pic.width * z > vw + 0.5 or self.pic.height * z > vh + 0.5

    def clamp(self):
        if not self.pic_ok() or self.zoom is None:
            return
        vw, vh = self.box()
        z = self.zoom
        w, h = self.pic.width, self.pic.height
        if w * z <= vw:
            self.cx = w / 2
        else:
            half = vw / (2 * z)
            self.cx = min(max(self.cx, half), w - half)
        if h * z <= vh:
            self.cy = h / 2
        else:
            half = vh / (2 * z)
            self.cy = min(max(self.cy, half), h - half)

    # ---------------------------------------------------------------- state
    def show_picture(self, pic, keep_view=False):
        """Show `pic` (a decode result).  keep_view: same picture, keep zoom and position."""
        same = pic is not None and self.pic is not None and pic.path == self.pic.path and pic.page == self.pic.page
        if not (keep_view and same):
            self._stop_motion()
            self._remember_view()
            kept = getattr(self, "kept", None)
            if self.keep_zoom and kept and pic is not None and pic.ok and not same:
                # same zoom, same relative spot: handy for comparing a series of shots
                self.zoom = kept[0]
                self.cx, self.cy = kept[1] * pic.width, kept[2] * pic.height
            else:
                self.zoom = None
            self.region = None
        if pic is not None and self.pic is not None and same and keep_view and self.zoom is not None \
                and (pic.width, pic.height) != (self.pic.width, self.pic.height):
            # turned: keep the zoom, recentre
            self.cx, self.cy = pic.width / 2, pic.height / 2
            self.region = None
        restart_anim = not same or pic is not self.pic
        self.pic = pic
        self.path = pic.path if pic is not None else self.path
        self.message = None
        if self.zoom is not None and self.pic_ok():
            self.zoom = max(self.min_zoom(), min(self.max_zoom(), self.zoom))
            if abs(self.zoom - self.fit_scale()) / self.fit_scale() < 0.012:
                self.zoom = None
        if pic is not None and pic.error is not None:
            self.message = error_text(pic)
        self.set_waiting(False)
        if restart_anim or self.anim is None:
            self._restart_anim()
        self.clamp()
        self.update()
        self.zoom_changed.emit()
        self._check_need()

    def show_message(self, title, detail=""):
        self._stop_anim()
        self.pic = None
        self.message = (title, detail)
        self.set_waiting(False)
        self.update()
        self.zoom_changed.emit()

    def set_waiting(self, on, path=None):
        if path is not None:
            self.path = path
        if on and not self.waiting:
            self.wait_started = time.monotonic()
        self.waiting = on
        if on:
            self.spin_timer.start()
        elif not self._upgrading():
            self.spin_timer.stop()
        self.update()

    def _remember_view(self):
        """Zoom and relative position of the picture shown now (for keep zoom)."""
        if self.pic_ok():
            self.kept = (self.zoom, self.cx / self.pic.width, self.cy / self.pic.height) \
                if self.zoom is not None else None

    def clear_for_wait(self):
        """The new picture takes long: drop the old one, show only the spinner."""
        self._remember_view()
        self._stop_anim()
        self.pic = None
        self.message = None
        self.update()

    def _upgrading(self):
        return False

    def _spin(self):
        self.spin_angle = (self.spin_angle + 12) % 360
        if not self.waiting:
            self.spin_timer.stop()
        self.update()

    # ---------------------------------------------------------------- animation
    def _restart_anim(self):
        self._stop_anim()
        if self.pic_ok() and self.pic.frames > 1 and self.isVisible():
            self.anim = Animator(self.pic, self.box(), self.update)
            if self.anim_paused:
                self.anim.set_paused(True)

    def _stop_anim(self):
        if self.anim is not None:
            self.anim.stop()
            self.anim = None

    def toggle_anim_pause(self):
        if self.anim is None:
            return False
        self.anim_paused = not self.anim_paused
        self.anim.set_paused(self.anim_paused)
        self.flash(("Paused" if self.anim_paused else "Playing"))
        return True

    def showEvent(self, e):
        super().showEvent(e)
        if self.anim is None and self.pic_ok() and self.pic.frames > 1:
            self._restart_anim()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._stop_anim()

    # ---------------------------------------------------------------- zoom
    def set_zoom(self, z, anchor=None, toast=True, settle=True, point=None):
        """Zoom to z (device px per picture px) at once, keeping the picture point under
        `anchor` (device coordinates) where it is."""
        if not self.pic_ok():
            return
        if settle and self.zoom_timer.isActive():
            self.zoom_timer.stop()
        z = max(self.min_zoom(), min(self.max_zoom(), z))
        vw, vh = self.box()
        x0, y0, z_old = self.origin()
        if anchor is None:
            anchor = (vw / 2, vh / 2)
        ax, ay = anchor
        px, py = point if point is not None else ((ax - x0) / z_old, (ay - y0) / z_old)
        fit = self.fit_scale()
        if abs(z - fit) / fit < 0.012:
            self.zoom = None
        else:
            self.zoom = z
            nx0, ny0 = ax - px * z, ay - py * z
            self.cx, self.cy = (vw / 2 - nx0) / z, (vh / 2 - ny0) / z
            self.clamp()
        if toast:
            self.flash(ui.pct(self.eff_zoom()))
        self.show_nav()
        self.update()
        self.zoom_changed.emit()
        if settle:
            self._check_need()

    def zoom_by(self, factor, anchor=None, detents=True):
        """Zoom in or out by `factor` (animated), stopping once at 100 % and at fit."""
        if not self.pic_ok():
            return
        base = self.z_to if self.zoom_timer.isActive() else self.eff_zoom()
        target = max(self.min_zoom(), min(self.max_zoom(), base * factor))
        now = time.monotonic()
        if detents:
            if now < getattr(self, "detent_until", 0.0) and abs(target - base) > 1e-9:
                return                      # resting at 100 % / fit: a short pause before going on
            for stop in (1.0, self.fit_scale()):
                if abs(base - stop) / stop > 0.01 and min(base, target) < stop < max(base, target):
                    target = stop
                    self.detent_until = now + self.z_dur + 0.3
                    break
        self.animate_zoom(target, anchor)

    def animate_zoom(self, z, anchor=None, toast=True):
        """Glide to zoom z, keeping the picture point under `anchor` still."""
        if not self.pic_ok():
            return
        z = max(self.min_zoom(), min(self.max_zoom(), z))
        if anchor is None:
            anchor = self.default_anchor()
        if not self.smooth_zoom or not self.isVisible():
            self.set_zoom(z, anchor, toast)
            return
        self.flick_timer.stop()
        if not self.zoom_timer.isActive() or anchor != self.z_anchor:
            # the picture point under the anchor now stays under it for the whole glide
            x0, y0, zc = self.origin()
            self.z_point = ((anchor[0] - x0) / zc, (anchor[1] - y0) / zc)
        self.z_from, self.z_to, self.z_anchor, self.z_toast = self.eff_zoom(), z, anchor, toast
        self.z_t0 = time.monotonic()
        if abs(self.z_from - z) < 1e-9:
            self.set_zoom(z, anchor, toast)
            return
        self.zoom_timer.start()
        self._zoom_step()

    def _zoom_step(self):
        t = min(1.0, (time.monotonic() - self.z_t0) / self.z_dur)
        e = 1 - (1 - t) ** 3
        z = self.z_from * (self.z_to / self.z_from) ** e
        if t >= 1.0:
            self.zoom_timer.stop()
            z = self.z_to
        self.set_zoom(z, self.z_anchor, self.z_toast, settle=t >= 1.0, point=self.z_point)

    def zooming(self):
        return self.zoom_timer.isActive()

    def default_anchor(self):
        """The mouse position when it is over the picture area, else the centre."""
        if self.underMouse() and self.mouse_dev is not None:
            return self.mouse_dev
        vw, vh = self.box()
        return (vw / 2, vh / 2)

    def toggle_fit_actual(self, anchor=None):
        """Fit <-> 100 % (keyboard Z, middle click), around the mouse."""
        if not self.pic_ok():
            return
        if self.is_fit() and abs(self.fit_scale() - 1.0) > 1e-6:
            self.animate_zoom(1.0, anchor)
        else:
            self.animate_zoom(self.fit_scale(), anchor)

    def fit(self):
        if self.pic_ok() and self.zoom is not None and self.isVisible() and self.smooth_zoom:
            self.animate_zoom(self.fit_scale())
            return
        self._stop_motion()
        self.zoom = None
        self.region = None
        self.update()
        self.zoom_changed.emit()
        self._check_need()

    def fill(self):
        """Zoom so the picture fills the whole window (cropping the long side)."""
        if self.pic_ok():
            vw, vh = self.box()
            self.animate_zoom(max(vw / self.pic.width, vh / self.pic.height), (vw / 2, vh / 2))

    def actual_size(self, anchor=None):
        if self.pic_ok():
            self.animate_zoom(1.0, anchor)

    def _stop_motion(self):
        self.zoom_timer.stop()
        self.flick_timer.stop()

    def pan(self, dx, dy):
        """Move the view by (dx, dy) device pixels."""
        if not self.pannable():
            return False
        z = self.zoom
        ox, oy = self.cx, self.cy
        self.cx += dx / z
        self.cy += dy / z
        self.clamp()
        if (ox, oy) != (self.cx, self.cy):
            self.show_nav()
            self.update()
            self._check_need()
            return True
        return False

    def can_pan(self, dx, dy):
        """Would panning by (dx, dy) move anything (for the arrow keys)?"""
        if not self.pannable():
            return False
        ox, oy = self.cx, self.cy
        self.cx += dx / self.zoom
        self.cy += dy / self.zoom
        self.clamp()
        moved = (ox, oy) != (self.cx, self.cy)
        self.cx, self.cy = ox, oy
        return moved

    def flash(self, text, ms=900):
        self.toast_text = text
        self.toast_until = time.monotonic() + ms / 1000
        self.toast_timer.start(ms + 20)
        self.update()

    # ---------------------------------------------------------------- video clips
    def play_rect(self):
        """The round play button in the middle of a video's poster (logical px)."""
        if not self.pic_ok() or not self.pic.video:
            return None
        d = self.dpr()
        x0, y0, z = self.origin()
        cx = (x0 + self.pic.width * z / 2) / d
        cy = (y0 + self.pic.height * z / 2) / d
        cx = min(max(cx, 40), self.width() - 40)
        cy = min(max(cy, 40), self.height() - 40)
        return QRectF(cx - 34, cy - 34, 68, 68)

    def _paint_video(self, p):
        r = self.play_rect()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        hot = self.mouse_dev is not None and r.contains(QPointF(self.mouse_dev[0] / self.dpr(),
                                                                self.mouse_dev[1] / self.dpr()))
        p.setPen(QPen(QColor(255, 255, 255, 230), 2))
        p.setBrush(QColor(0, 120, 215, 235) if hot else QColor(0, 0, 0, 150))
        p.drawEllipse(r)
        ui.glyph(p, ui.G_PLAY, r.center().x() + 3, r.center().y(), 26, QColor("#ffffff"))
        if self.pic.duration:
            import panels
            txt = panels.fmt_duration(self.pic.duration)
            fm = QFontMetrics(self.font())
            d = self.dpr()
            x0, y0, z = self.origin()
            pw = fm.horizontalAdvance(txt) + 16
            bx = max(8, x0 / d + 10)
            by = min(self.height() - 8, (y0 + self.pic.height * z) / d - 10) - (fm.height() + 6)
            box = QRectF(bx, by, pw, fm.height() + 6)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 170))
            p.drawRoundedRect(box, 3, 3)
            p.setPen(QColor("#ffffff"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, txt)
        p.restore()

    # ---------------------------------------------------------------- navigator (mini map)
    NAV_MAX = 168                            # logical px, longest side

    def show_nav(self, sec=1.6):
        self.nav_until = time.monotonic() + sec
        self.nav_timer.start(int(sec * 1000) + 30)

    def nav_rect(self):
        """Where the mini map sits (logical px), or None when it is not shown."""
        if not self.pic_ok() or not self.pannable() or self.slideshow:
            return None
        if time.monotonic() > self.nav_until and not self.nav_drag and not self._mouse_on_nav():
            return None
        w, h = self.pic.width, self.pic.height
        s = self.NAV_MAX / max(w, h)
        nw, nh = max(24, round(w * s)), max(24, round(h * s))
        return QRect(self.width() - nw - 14, self.height() - nh - 14, nw, nh)

    def _nav_geometry(self):
        w, h = self.pic.width, self.pic.height
        s = self.NAV_MAX / max(w, h)
        nw, nh = max(24, round(w * s)), max(24, round(h * s))
        return QRect(self.width() - nw - 14, self.height() - nh - 14, nw, nh)

    def _mouse_on_nav(self):
        if self.mouse_dev is None or not self.underMouse() or not self.pic_ok() or not self.pannable():
            return False
        d = self.dpr()
        return self._nav_geometry().adjusted(-6, -6, 6, 6).contains(
            QPoint(int(self.mouse_dev[0] / d), int(self.mouse_dev[1] / d)))

    def _nav_view_rect(self, r):
        """The visible part of the picture, inside the mini map rect r."""
        vw, vh = self.box()
        x0, y0, z = self.origin()
        k = r.width() / self.pic.width
        x, y = -x0 / z * k, -y0 / z * k
        return QRectF(r.x() + x, r.y() + y, vw / z * k, vh / z * k).intersected(QRectF(r))

    def _nav_move(self, pos):
        r = self._nav_geometry()
        k = self.pic.width / r.width()
        self.cx = (pos.x() - r.x()) * k
        self.cy = (pos.y() - r.y()) * k
        self.clamp()
        self.show_nav()
        self.update()
        self._check_need()

    def _paint_nav(self, p):
        r = self.nav_rect()
        if r is None:
            return
        pv = self.pic.preview
        key = (id(pv), r.width(), r.height(), self.dpr())
        if self.nav_cache is None or self.nav_cache[0] != key:
            d = self.dpr()
            img = pv.scaled(round(r.width() * d), round(r.height() * d), Qt.AspectRatioMode.IgnoreAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(d)
            self.nav_cache = (key, pm)
        p.save()
        p.fillRect(r.adjusted(-3, -3, 3, 3), QColor(20, 20, 20, 225))
        p.drawPixmap(r.topLeft(), self.nav_cache[1])
        v = self._nav_view_rect(r)
        dim = QColor(0, 0, 0, 120)
        p.fillRect(QRectF(r.x(), r.y(), r.width(), v.top() - r.y()), dim)
        p.fillRect(QRectF(r.x(), v.bottom(), r.width(), r.bottom() + 1 - v.bottom()), dim)
        p.fillRect(QRectF(r.x(), v.top(), v.left() - r.x(), v.height()), dim)
        p.fillRect(QRectF(v.right(), v.top(), r.right() + 1 - v.right(), v.height()), dim)
        p.setPen(QPen(QColor("#ffffff"), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(v)
        p.restore()

    # ---------------------------------------------------------------- flick panning
    def _flick_start(self):
        now = time.monotonic()
        pts = [s for s in self.samples if now - s[0] < 0.08]
        self.samples = []
        if len(pts) < 2 or now - pts[-1][0] > 0.05:
            return
        dt = pts[-1][0] - pts[0][0]
        if dt <= 0:
            return
        d = self.dpr()
        vx = -(pts[-1][1].x() - pts[0][1].x()) / dt * d
        vy = -(pts[-1][1].y() - pts[0][1].y()) / dt * d
        if (vx * vx + vy * vy) ** 0.5 < 600:            # device px / s: a slow release just stops
            return
        self.vx, self.vy = vx, vy
        self.flick_t = now
        self.flick_timer.start()

    def _flick_step(self):
        now = time.monotonic()
        dt = now - self.flick_t
        self.flick_t = now
        moved = self.pan(self.vx * dt, self.vy * dt)
        decay = 0.004 ** dt                           # loses ~99.6 % of its speed per second
        self.vx *= decay
        self.vy *= decay
        if not moved or (self.vx * self.vx + self.vy * self.vy) ** 0.5 < 40:
            self.flick_timer.stop()

    # ---------------------------------------------------------------- sharper sources
    def _check_need(self):
        self.need_timer.start()

    def wants(self):
        """What a sharper view needs now: None | 'full' | ('region', scale, QRect)."""
        if not self.pic_ok() or self.anim is not None or self.pic.frames > 1:
            return None
        pic = self.pic
        z = self.eff_zoom()
        ps = pic.preview.width() / pic.width
        if z <= ps * 1.02 and not pic.interim:
            return None
        if pic.vector or pic.region_mode:
            if z <= ps * 1.02:
                return None
            vw, vh = self.box()
            x0, y0, z = self.origin()
            W, H = round(pic.width * z), round(pic.height * z)
            # visible part plus a margin, in scaled-picture coordinates
            mx, my = vw // 3, vh // 3
            r = QRect(int(-x0) - mx, int(-y0) - my, vw + 2 * mx, vh + 2 * my).intersected(QRect(0, 0, W, H))
            if self.region is not None and self.region[0] == pic.path and abs(self.region[1] - z) < 1e-6 \
                    and self.region[2].contains(QRect(int(-x0), int(-y0), vw, vh).intersected(QRect(0, 0, W, H))):
                return None
            return ("region", z, r)
        if pic.full_ready():
            if pic.full is not None and not pic.mips and z < 0.5 and pic.full is not pic.preview:
                return "mips"
            return None
        return "full"

    def set_region(self, path, scale, rect, img):
        if self.pic_ok() and self.pic.path == path:
            self.region = (path, scale, rect, img)
            self.update()

    # ---------------------------------------------------------------- painting
    def _source(self, z):
        pic = self.pic
        if self.anim is not None and self.anim.current is not None:
            img = self.anim.current
            return img, img.width() / pic.width
        cands = []
        if pic.full is not None:
            cands.append((pic.full, pic.full.width() / pic.width))
        for m in pic.mips:
            cands.append((m, m.width() / pic.width))
        cands.append((pic.preview, pic.preview.width() / pic.width))
        for img, s in cands:
            if abs(s - z) <= z * 0.002:
                return img, s
        above = [c for c in cands if c[1] >= z]
        below = [c for c in cands if c[1] < z]
        if above:
            best = min(above, key=lambda c: c[1])
            if best[1] > z * 2.2 and below:
                nb = max(below, key=lambda c: c[1])
                if nb[1] > z * 0.7:
                    return nb
            return best
        return max(cands, key=lambda c: c[1])

    def paintEvent(self, e):
        p = QPainter(self)
        try:
            self._paint(p)
        finally:
            p.end()

    def _paint(self, p):
        bg = ui.C_FULL if self.dark else ui.C_BG
        self.k = ui.DK if self.dark else ui.C          # message / spinner colours: dark on the black backdrop
        p.fillRect(self.rect(), bg)
        if self.message is not None and not self.pic_ok():
            self._paint_message(p)
        elif self.pic_ok():
            self._paint_picture(p)
            if self.on_painted is not None:
                self.on_painted(self.pic)
        if self.fade_from is not None and self.fade_t < 1.0:
            p.setOpacity(1.0 - self.fade_t)
            p.drawPixmap(0, 0, self.fade_from)
            p.setOpacity(1.0)
        if self.waiting and time.monotonic() - self.wait_started > 0.15:
            self._paint_spinner(p, self.width() / 2, self.height() / 2, 15)
        if self.toast_text and time.monotonic() < self.toast_until:
            self._paint_toast(p)
        if self.pic_ok() and self.pic.video:
            self._paint_video(p)
        if self.pic_ok():
            self._paint_nav(p)
        if self.pic_ok() and self.pic.partial and not self.slideshow:
            self._paint_notice(p, "Only part of this picture could be read. The file may be damaged or incomplete.")

    def _paint_picture(self, p):
        pic = self.pic
        d = self.dpr()
        vw, vh = self.box()
        x0, y0, z = self.origin()
        W, H = pic.width * z, pic.height * z
        target = QRectF(x0, y0, W, H)
        vis = target.intersected(QRectF(0, 0, vw, vh))
        if vis.isEmpty():
            return
        p.save()
        try:
            self._paint_scaled(p, pic, d, x0, y0, z, vis)
        finally:
            p.restore()

    def _paint_scaled(self, p, pic, d, x0, y0, z, vis):
        p.scale(1 / d, 1 / d)
        if pic.alpha:
            if self.transparency == "checker":
                if self.checker is None or self.checker_dpr != d:
                    self.checker = ui.checker_brush(max(8, round(8 * d)))
                    self.checker_dpr = d
                p.setBrushOrigin(QPointF(x0, y0))
                p.fillRect(vis, self.checker)
            elif self.transparency == "light":
                p.fillRect(vis, QColor("#f0f0f0"))   # transparency "light": picture content, same in both modes
        img, s = self._source(z)
        k = s / z
        src = QRectF((vis.x() - x0) * k, (vis.y() - y0) * k, vis.width() * k, vis.height() * k)
        if abs(k - 1.0) < 1e-3:
            p.drawImage(QPoint(round(vis.x()), round(vis.y())), img, src.toAlignedRect())
        else:
            smooth = not (k < 1 and z >= 3.0) and not (self.zooming() and img.width() * img.height() > 40e6)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, smooth)
            p.drawImage(vis, img, src)
        r = self.region
        if r is not None and r[0] == pic.path and abs(r[1] - z) < 1e-6 and self.anim is None:
            rr = r[2]
            p.drawImage(QPoint(round(x0) + rr.x(), round(y0) + rr.y()), r[3])

    def _paint_spinner(self, p, cx, cy, radius):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(self.k["dim"], 2.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        rc = QRectF(cx - radius, cy - radius, 2 * radius, 2 * radius)
        p.drawArc(rc, -self.spin_angle * 16, 270 * 16)
        p.restore()

    def _paint_toast(self, p):
        fm = QFontMetrics(self.font())
        w = fm.horizontalAdvance(self.toast_text) + 28
        h = fm.height() + 14
        r = QRectF((self.width() - w) / 2, self.height() - h - 18, w, h)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(20, 20, 20, 215))
        p.drawRoundedRect(r, 4, 4)
        p.setPen(QColor("#ffffff"))          # bubble over the picture: dark in both modes
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.toast_text)
        p.restore()

    def _paint_notice(self, p, text):
        fm = QFontMetrics(self.font())
        w = min(self.width() - 20, fm.horizontalAdvance(text) + 46)
        h = fm.height() + 12
        r = QRectF((self.width() - w) / 2, 10, w, h)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(60, 48, 10, 230))
        p.drawRoundedRect(r, 4, 4)
        ui.glyph(p, ui.G_WARN, r.left() + 16, r.center().y(), 13, QColor("#fcd116"))
        p.setPen(QColor("#ffffff"))
        p.drawText(r.adjusted(30, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(text, Qt.TextElideMode.ElideRight, int(r.width() - 38)))
        p.restore()

    def _paint_message(self, p):
        title, detail = self.message
        w = min(self.width() - 40, 560)
        x = (self.width() - w) / 2
        f = QFont(self.font())
        f.setPointSizeF(f.pointSizeF() * 1.25)
        fm = QFontMetrics(f)
        flags = Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap
        th = fm.boundingRect(QRect(0, 0, int(w), 1000), flags, title).height()
        dfm = QFontMetrics(self.font())
        dh = dfm.boundingRect(QRect(0, 0, int(w), 1000), flags, detail).height() if detail else 0
        total = 64 + 18 + th + (10 + dh if detail else 0)
        y = max(10, (self.height() - total) / 2)
        ui.glyph(p, ui.G_PICTURE, self.width() / 2, y + 28, 56, self.k["empty"])
        ui.glyph(p, ui.G_WARN, self.width() / 2 + 30, y + 50, 22, self.k["warn"])
        p.setFont(f)
        p.setPen(self.k["text"])
        p.drawText(QRectF(x, y + 82, w, th), flags, title)
        if detail:
            p.setFont(self.font())
            p.setPen(self.k["grey"])
            p.drawText(QRectF(x, y + 82 + th + 10, w, dh), flags, detail)

    # ---------------------------------------------------------------- fades (slide show)
    def start_fade(self):
        if self.width() <= 0 or not self.isVisible():
            return
        self.fade_from = self.grab()
        self.fade_t = 0.0
        self.fade_anim.stop()
        self.fade_anim.start()

    def _fade_step(self, v):
        self.fade_t = float(v)
        self.update()

    def _fade_done(self):
        self.fade_from = None
        self.fade_t = 1.0
        self.update()

    # ---------------------------------------------------------------- mouse
    def wheelEvent(self, e):
        dx, dy = e.angleDelta().x(), e.angleDelta().y()
        d = self.dpr()
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier and not dx:
            dx, dy = dy, 0                                 # Shift+wheel: sideways
        if self.slideshow:
            if dy:
                self.wheel_nav.emit(-1 if dy > 0 else 1)
            return
        if dx and not dy:                                  # tilt wheel / sideways scroll pans
            self.pan(-dx / 120.0 * 0.15 * self.box()[0], 0)
            return
        if not dy:
            return
        pos = e.position()
        anchor = (pos.x() * d, pos.y() * d)
        steps = dy / 120.0
        # notched wheels glide in 25 % steps; touchpads (small deltas) follow the finger
        if abs(dy) < 120 and not e.pixelDelta().isNull():
            self.set_zoom(self.eff_zoom() * 1.0035 ** dy, anchor, settle=True)
            return
        self.zoom_by(1.25 ** steps, anchor)

    def event(self, e):
        if e.type() == QEvent.Type.NativeGesture and self.pic_ok() and not self.slideshow:
            if e.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
                d = self.dpr()
                pos = e.position()
                self.set_zoom(self.eff_zoom() * (1.0 + e.value()), (pos.x() * d, pos.y() * d))
                return True
            if e.gestureType() == Qt.NativeGestureType.SmartZoomNativeGesture:
                self.toggle_fit_actual()
                return True
        return super().event(e)

    def mousePressEvent(self, e):
        self.activity.emit()
        b = e.button()
        if b == Qt.MouseButton.BackButton:
            self.back_button.emit()
            return
        if b == Qt.MouseButton.ForwardButton:
            self.forward_button.emit()
            return
        self.flick_timer.stop()
        d = self.dpr()
        pr = self.play_rect()
        if b == Qt.MouseButton.LeftButton and pr is not None and pr.contains(e.position()) and not self.slideshow:
            self.play_clicked.emit()
            return
        if b == Qt.MouseButton.MiddleButton and self.pic_ok() and not self.slideshow:
            p = e.position()
            self.toggle_fit_actual((p.x() * d, p.y() * d))
            return
        if b == Qt.MouseButton.LeftButton and self.nav_rect() is not None and \
                self.nav_rect().adjusted(-3, -3, 3, 3).contains(e.position().toPoint()):
            self.nav_drag = True
            self._nav_move(e.position())
            return
        if b == Qt.MouseButton.LeftButton and self.pannable():
            self.drag = e.position()
            self.samples = [(time.monotonic(), e.position())]
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.press_pos = e.position() if b == Qt.MouseButton.LeftButton and self.pic_ok() and \
            not self.slideshow else None

    def mouseMoveEvent(self, e):
        self.activity.emit()
        d = self.dpr()
        self.mouse_dev = (e.position().x() * d, e.position().y() * d)
        if self.nav_drag:
            self._nav_move(e.position())
            return
        if self.drag is not None:
            delta = e.position() - self.drag
            self.drag = e.position()
            self.samples.append((time.monotonic(), e.position()))
            self.samples = self.samples[-12:]
            self.pan(-delta.x() * d, -delta.y() * d)
            return
        if self.pic_ok() and self.pic.video:
            self.update()
        if self.pannable() and self._mouse_on_nav() != getattr(self, "_was_on_nav", False):
            self._was_on_nav = not getattr(self, "_was_on_nav", False)
            self.update()
        if self.press_pos is not None and e.buttons() & Qt.MouseButton.LeftButton:
            from PyQt6.QtWidgets import QApplication
            if (e.position() - self.press_pos).manhattanLength() >= QApplication.startDragDistance():
                self.press_pos = None
                self.drag_out.emit()
                return
        self._update_cursor()

    def _update_cursor(self):
        if self.slideshow:
            return
        want = Qt.CursorShape.OpenHandCursor if self.pannable() else Qt.CursorShape.ArrowCursor
        if self.cursor().shape() != want and self.cursor().shape() != Qt.CursorShape.BlankCursor:
            self.setCursor(want)

    def mouseReleaseEvent(self, e):
        self.press_pos = None
        if self.nav_drag:
            self.nav_drag = False
            self.show_nav()
            return
        if self.drag is not None:
            self.drag = None
            self._flick_start()
            self._update_cursor()

    def leaveEvent(self, e):
        self.mouse_dev = None
        super().leaveEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()

    def contextMenuEvent(self, e):
        self.context_menu.emit(e.globalPos())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.resized.emit()
        self.clamp()
        self.zoom_changed.emit()
        self._check_need()


def error_text(pic):
    e = pic.error
    kind = e.kind if e is not None else "damaged"
    if kind == "missing":
        return ("Photo Viewer can't display this picture because the file was moved or deleted.",
                e.detail if e.detail and "no longer" not in e.detail else "")
    if kind == "denied":
        return ("Photo Viewer can't open this picture because you don't have permission to read it.", "")
    if kind == "large":
        return ("Photo Viewer can't open this picture because it is too large to show.",
                f"{e.detail} — more than this computer can hold in memory at once." if e.detail else "")
    if kind == "format":
        return ("Photo Viewer can't open this picture because it doesn't support this file format.",
                "")
    detail = e.detail if e is not None else ""
    if detail.startswith("cannot identify image file") or detail.startswith("Unable to read image data"):
        detail = ""
    return ("Photo Viewer can't open this picture because the file appears to be damaged, corrupted, "
            "or is too large.", detail)
