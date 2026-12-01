"""The round Split Arc Blades wheel: an override-redirect window cut round with XShape (no
compositor needed), centred under the pointer. Slices = presets (2..6; 3-slice Beta 1 wheel
places Max FPS top-left, Max smoothness top-right, Normal bottom with a 12 o'clock vertical seam;
other counts start at the top clockwise, see store.wheel_order).

Choose: click a slice, or move the pointer towards one (the highlight follows the direction
anywhere around the wheel) and click; keys 1..6, arrows / Tab + Enter. Cancel: Esc, the centre,
the right button, a click far outside, or 20 s without a choice.
"""
import math
import time

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPainterPath, QPen, QPolygonF, QRegion
from PyQt6.QtWidgets import QWidget

from nfua_common import fonts, theme
from nfua_common.qt import crisp
from nfua_presets import levers, store

R_IN = 42            # center hub radius (logical px)
R_BLADE_IN = 49      # inner blade edge (leaves a ~7 px hub gap)
R_BLADE_OUT = 136    # resting outer blade edge
RIM_GAP = 4.5        # separation between blade outer edge and detached rim arc
R_RIM = 143          # center radius of detached outer accent rim arc
R_OUT = 150          # nominal wheel outer radius
POP_OUT = 7          # radial pop-out on hover along the slice bisector
MARGIN = 18          # logical px margin outside R_OUT for pop-out, rim glow and XShape AA
OUTER_BOUND = R_OUT + MARGIN
GAP_DEG = 3.5        # angular seam gap between blades
CANCEL_AFTER_MS = 20000


def slice_angles_for(n, i):
    """(start, span) in degrees, Qt convention (0 = east, counter-clockwise); 3 slices rotate
    60° CCW so the seam sits at 12 o'clock (top-left, top-right, bottom)."""
    n = max(1, n)
    span = 360.0 / n
    rot = 60.0 if n == 3 else 0.0
    start = 90.0 + rot - span / 2.0 - i * span
    return start, span


def index_for_angle(n, ang):
    """Slice index 0..N-1 for angle ANG (degrees, 0 = east, counter-clockwise)."""
    n = max(1, n)
    span = 360.0 / n
    rot = 60.0 if n == 3 else 0.0
    rel = (90.0 + rot + span / 2.0 - ang) % 360.0
    return int(rel // span) % n


def short(preset, hz=None, vrr=None):
    """The one line under a slice's name (HZ: refresh rate; VRR: active variable refresh support)."""
    if preset["restore"]:
        return "Restore Settings"
    st = preset["settings"]
    bits = []
    if st.get("fps_cap") is not None:
        v = st["fps_cap"]
        if v == "auto":
            if vrr is None:
                vrr = levers.Ctx().vrr_active()
            cap = levers.auto_cap_for_hz(hz, vrr=vrr) if hz else None
            if not cap:
                bits.append("cap: refresh - 3" if (vrr and not hz) else "No cap")
            else:
                bits.append("%d FPS" % cap)
        else:
            bits.append("No cap" if v == 0 else "%d FPS" % v)
    if st.get("vsync") is not None:
        bits.append("V-Sync " + ("on" if st["vsync"] else "off"))
    if st.get("window_effects"):
        bits.append("see-through drag")
    if st.get("compositor") is True:
        bits.insert(0, "compositor on")
    if st.get("gamemode") is not None and not bits:
        bits.append("Game Mode " + ("on" if st["gamemode"] else "off"))
    return " · ".join(bits) or "no changes"


def _mix(a, b, t):
    a, b = QColor(a), QColor(b)
    return QColor(int(a.red() + (b.red() - a.red()) * t), int(a.green() + (b.green() - a.green()) * t),
                  int(a.blue() + (b.blue() - a.blue()) * t))


def _luma(c):
    c = QColor(c)
    return 0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF()


_FILE_CACHE = {}


def file_pixmap(path, size, ratio=1.0):
    """A user-picked picture scaled to fit SIZE x SIZE logical px (aspect kept, centred), or None
    when it cannot be read. Cached by path, change time and size."""
    import os
    from PyQt6.QtGui import QImageReader, QPixmap
    p = os.path.expanduser(path)
    try:
        key = (p, os.stat(p).st_mtime_ns, size, ratio)
    except OSError:
        return None
    if key in _FILE_CACHE:
        return _FILE_CACHE[key]
    r = QImageReader(p)
    r.setAutoTransform(True)
    img = r.read()
    out = None
    if not img.isNull():
        px = max(1, int(round(size * ratio)))
        img = img.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        canvas = QPixmap(px, px)
        canvas.fill(Qt.GlobalColor.transparent)
        pa = QPainter(canvas)
        pa.drawImage((px - img.width()) // 2, (px - img.height()) // 2, img)
        pa.end()
        canvas.setDevicePixelRatio(ratio)
        out = canvas
    if len(_FILE_CACHE) > 64:
        _FILE_CACHE.clear()
    _FILE_CACHE[key] = out
    return out


def render(presets, mode, active=None, pixmap_for=None, ratio=1.0, hz=None, hover=None):
    """The wheel exactly as drawn (same paint code, nothing under it: the window colour around the
    rim), as a QPixmap at RATIO device pixels per logical pixel: the editor's live preview."""
    from PyQt6.QtGui import QPixmap
    w = Wheel(pixmap_for=pixmap_for)
    w.set_mode(mode)
    w.presets = store.filter_visible(presets)[:6]
    w.active = active
    w.hover = hover
    if hz:
        w._preview_hz = hz
    side = w.width()
    pm = QPixmap(int(round(side * ratio)), int(round(side * ratio)))
    pm.setDevicePixelRatio(ratio)
    pm.fill(QColor(w.c["window"]))
    w._preview_ratio = ratio
    w.render(pm)
    w.deleteLater()
    return pm


class Wheel(QWidget):
    chosen = pyqtSignal(dict)
    cancelled = pyqtSignal(str)

    def __init__(self, pixmap_for=None):
        super().__init__(None, Qt.WindowType.X11BypassWindowManagerHint | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setWindowTitle("Performance Presets wheel")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # the shape (1-bit XShape, no compositor) encompasses pop-out, detached rim and outer glow;
        # the screen under the wheel is painted directly behind the gaps so blades float cleanly
        side = 2 * OUTER_BOUND
        self.setFixedSize(side, side)
        self.setMask(QRegion(0, 0, side, side, QRegion.RegionType.Ellipse))
        self.under = None              # QPixmap of the screen under the wheel (device pixels)
        self._vrr = levers.Ctx().vrr_active()
        self.presets = []
        self.active = None
        self.hover = None              # index, "centre" or None
        self.pixmap_for = pixmap_for
        self.c = theme.named("dark")
        self.mode = "dark"
        self.grabbed = {"mouse": False, "keyboard": False}
        self.shown_at = self.asked_at = self.painted_at = 0.0
        self.paints = 0
        self.last = None               # ("chosen", id) / ("cancelled", why)
        self._grab_tries = 0
        self._grab = QTimer(self, interval=40, timeout=self._try_grab)
        self._idle = QTimer(self, singleShot=True, timeout=lambda: self.cancel("timeout"))
        self._fonts()

    # -- look ----------------------------------------------------------------------------------
    def _fonts(self):
        fam = fonts.family("ui")
        self.f_name = crisp.ui_font(9.5, bold=True, family=fam)
        self.f_sub = crisp.ui_font(8, family=fam)
        self.f_key = crisp.ui_font(8, bold=True, family=fam)
        self.f_hub = crisp.ui_font(9, bold=True, family=fam)

    def set_mode(self, mode):
        self.mode = mode
        self.c = theme.named(mode)
        self.update()

    # -- showing -------------------------------------------------------------------------------
    def popup(self, presets, active=None, at=None, asked_at=None):
        self.presets = store.filter_visible(presets)[:6]
        self._vrr = levers.Ctx().vrr_active()
        self.active = active
        self.hover = None
        self.last = None
        self.asked_at = asked_at or time.time()
        self.painted_at = 0.0
        pos = at if at is not None else QCursor.pos()
        scr = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        g = scr.geometry()
        x = min(max(pos.x() - OUTER_BOUND, g.left()), g.right() - self.width() + 1)
        y = min(max(pos.y() - OUTER_BOUND, g.top()), g.bottom() - self.height() + 1)
        self.move(x, y)
        self.under = self.grab_under(scr, x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        self.shown_at = time.time()
        self.grabbed = {"mouse": False, "keyboard": False}
        self._grab_tries = 0
        self._try_grab()
        if not all(self.grabbed.values()):
            self._grab.start()
        self._idle.start(CANCEL_AFTER_MS)
        self._update_hover(self.mapFromGlobal(QCursor.pos()))

    @staticmethod
    def grab_under(scr, x, y, side=None):
        """The screen's pixels under the wheel's square, taken while the wheel is unmapped (X
        GetImage of the root; works without a compositor). SCR-local coordinates (Qt's
        grabWindow(0, ...) counts from the screen's own corner). None when it fails."""
        side = side or 2 * OUTER_BOUND
        g = scr.geometry()
        try:
            pm = scr.grabWindow(0, x - g.x(), y - g.y(), side, side)
        except Exception:
            return None
        return None if pm is None or pm.isNull() else pm

    def _try_grab(self):
        """The desktop's middle press still holds the pointer for a moment: try again until free."""
        h = self.windowHandle()
        if h is None or not self.isVisible():
            self._grab.stop()
            return
        if not self.grabbed["mouse"]:
            self.grabbed["mouse"] = bool(h.setMouseGrabEnabled(True))
        if not self.grabbed["keyboard"]:
            self.grabbed["keyboard"] = bool(h.setKeyboardGrabEnabled(True))
        self._grab_tries += 1
        if all(self.grabbed.values()) or self._grab_tries > 75:
            self._grab.stop()

    def _close(self):
        self._grab.stop()
        self._idle.stop()
        h = self.windowHandle()
        if h is not None:
            h.setMouseGrabEnabled(False)
            h.setKeyboardGrabEnabled(False)
        self.under = None
        self.hide()

    def choose(self, i):
        if not (isinstance(i, int) and 0 <= i < len(self.presets)) or not self.isVisible():
            return
        p = self.presets[i]
        self.last = ("chosen", p["id"])
        self._close()
        self.chosen.emit(p)

    def cancel(self, why="cancel"):
        if not self.isVisible():
            return
        self.last = ("cancelled", why)
        self._close()
        self.cancelled.emit(why)

    def state(self):
        return {"visible": self.isVisible(), "presets": [p["id"] for p in self.presets],
                "hover": self.hover, "grabbed": dict(self.grabbed), "paints": self.paints,
                "asked_at": self.asked_at, "shown_at": self.shown_at, "painted_at": self.painted_at,
                "open_ms": round((self.painted_at - self.asked_at) * 1000, 1) if self.painted_at else None,
                "last": list(self.last) if self.last else None, "geometry": [self.x(), self.y(), self.width(), self.height()],
                "mode": self.mode}

    # -- geometry ------------------------------------------------------------------------------
    def centre(self):
        return QPointF(self.width() / 2, self.height() / 2)

    def slice_angles(self, i):
        """(start, span) in degrees, Qt convention (0 = east, counter-clockwise)."""
        return slice_angles_for(len(self.presets), i)

    def index_at(self, p):
        """Index under P (widget coords), "centre", or None (far outside)."""
        d = p - self.centre()
        r = math.hypot(d.x(), d.y())
        if r < R_IN:
            return "centre"
        if r > R_OUT * 2.2 or not self.presets:
            return None
        ang = math.degrees(math.atan2(-d.y(), d.x()))          # 0 = east, counter-clockwise
        return index_for_angle(len(self.presets), ang)

    def _update_hover(self, p):
        h = self.index_at(p)
        if h != self.hover:
            self.hover = h
            self.update()

    # -- events --------------------------------------------------------------------------------
    def mouseMoveEvent(self, e):
        self._update_hover(e.position())
        self._idle.start(CANCEL_AFTER_MS)

    def mousePressEvent(self, e):
        b = e.button()
        h = self.index_at(e.position())
        if b == Qt.MouseButton.RightButton:
            self.cancel("right button")
        elif isinstance(h, int) and b in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton):
            self.choose(h)
        else:
            self.cancel("centre" if h == "centre" else "outside")

    def keyPressEvent(self, e):
        k = e.key()
        n = len(self.presets)
        if k == Qt.Key.Key_Escape:
            self.cancel("escape")
        elif Qt.Key.Key_1 <= k <= Qt.Key.Key_6:
            self.choose(k - Qt.Key.Key_1)
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if isinstance(self.hover, int):
                self.choose(self.hover)
        elif k in (Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_Tab, Qt.Key.Key_Left, Qt.Key.Key_Up,
                   Qt.Key.Key_Backtab) and n:
            step = 1 if k in (Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_Tab) else -1
            cur = self.hover if isinstance(self.hover, int) else (-1 if step > 0 else 0)
            self.hover = (cur + step) % n
            self.update()
        self._idle.start(CANCEL_AFTER_MS)

    # -- labels ----------------------------------------------------------------------------------
    def _inside(self, i, x, y):
        """Is the point (logical, relative to the centre; y down) inside blade I with a margin?"""
        r = math.hypot(x, y)
        if r < R_BLADE_IN + 3 or r > R_BLADE_OUT - 3:
            return False
        start, span = self.slice_angles(i)
        b_start = start + GAP_DEG / 2.0
        b_span = span - GAP_DEG
        ang = math.degrees(math.atan2(-y, x))
        rel = (ang - b_start) % 360
        if not (0 <= rel <= b_span):
            return False
        for edge in (b_start, b_start + b_span):
            e = math.radians(edge)
            if len(self.presets) > 1 and abs(-x * math.sin(e) - y * math.cos(e)) < 3.5 \
                    and (x * math.cos(e) - y * math.sin(e)) > 0:
                return False
        return True

    def _room(self, i, ax, y0, y1):
        """The x interval [left, right] around AX (relative) free inside blade I for rows y0..y1."""
        lo, hi = -R_BLADE_OUT, R_BLADE_OUT
        for y in (y0, (y0 + y1) / 2, y1):
            if not self._inside(i, ax, y):
                return None
            l = ax
            while l - 2 > -R_BLADE_OUT and self._inside(i, l - 2, y):
                l -= 2
            r = ax
            while r + 2 < R_BLADE_OUT and self._inside(i, r + 2, y):
                r += 2
            lo, hi = max(lo, l), min(hi, r)
        return lo, hi

    def hz(self):
        """Refresh rate for the "auto" cap: the same source as the apply process (levers.Ctx)."""
        import os
        if getattr(self, "_preview_hz", None):
            return self._preview_hz
        given = os.environ.get("NFUA_PRESETS_REFRESH")
        if given:
            try:
                return int(round(float(given)))
            except ValueError:
                pass
        scr = self.screen()
        return int(round(scr.refreshRate())) if scr is not None and scr.refreshRate() > 1 else None

    def _draw_numbered_title(self, p, rect, dpr, num, name, font, fg):
        """Draw '<num> | <name>' centred inside RECT with a subtle vertical bar separator."""
        num_s = str(num)
        bar_s = " | "
        nw = crisp.text_width(num_s, font, self)
        bw = crisp.text_width(bar_s, font, self)
        avail = max(8.0, rect.width() - nw - bw)
        nm = crisp.elide(name, font, dpr, avail)
        tw = nw + bw + crisp.text_width(nm, font, self)
        x = rect.center().x() - tw / 2.0
        bar_col = QColor(fg)
        bar_col.setAlpha(140)
        crisp.draw_text(p, QRectF(x, rect.y(), nw + 1, rect.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        num_s, fg, font)
        crisp.draw_text(p, QRectF(x + nw, rect.y(), bw + 1, rect.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        bar_s, bar_col, font)
        crisp.draw_text(p, QRectF(x + nw + bw, rect.y(), avail + 2, rect.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        nm, fg, font)

    def _label(self, p, i, pr, fg, dim, ctr):
        """Centered icon above '1 | Name' and short sublabel; wraps narrow blades cleanly."""
        start, span = self.slice_angles(i)
        mid = math.radians(start + span / 2)
        rr = (R_BLADE_IN + R_BLADE_OUT) / 2.0 + (4 if len(self.presets) <= 4 else 9)
        ax, ay = rr * math.cos(mid), -rr * math.sin(mid)
        dpr = getattr(self, "_preview_ratio", None) or self.devicePixelRatioF()
        show_text = pr.get("show_text", True) is not False
        isz = 24 if show_text else 32
        num_prefix = "%d | " % (i + 1)
        raw_lines = [(True, pr["name"], self.f_name, fg),
                     (False, short(pr, self.hz(), vrr=self._vrr), self.f_sub, dim)] if show_text else []

        def layout(items):
            hs = [crisp.line_height(f, self) for _t_is_title, _t, f, _c in items]
            block = isz + (4 if hs else 0) + sum(hs)
            y = ay - block / 2
            rows = [(y, y + isz)]
            y += isz + 4
            for h in hs:
                rows.append((y, y + h))
                y += h
            return rows, [self._room(i, ax, a, b) or (ax - 22, ax + 22) for a, b in rows]

        rows, rooms = layout(raw_lines)
        split = []
        for n_idx, (is_title, text, font, col) in enumerate(raw_lines):
            l, r = rooms[n_idx + 1]
            measure = (num_prefix + text) if is_title else text
            if crisp.text_width(measure, font, self) > r - l and " " in text:
                words = text.split(" ")
                cut = min(range(1, len(words)), key=lambda k: abs(len(" ".join(words[:k])) - len(" ".join(words[k:]))))
                first, rest = " ".join(words[:cut]), " ".join(words[cut:])
                if first.endswith(" ·"):
                    first = first[:-2]
                if rest.startswith("· "):
                    rest = rest[2:]
                split += [(is_title, first, font, col), (False, rest, font, col)]
            else:
                split.append((is_title, text, font, col))
        if len(split) != len(raw_lines):
            rows, rooms = layout(split)
            raw_lines = split

        l0, r0 = rooms[0]
        cx = (l0 + r0) / 2
        pm = self.icon_pixmap(pr, isz, fg.name())
        if show_text:
            if pm is not None and not pm.isNull():
                p.drawPixmap(QRectF(ctr.x() + cx - isz / 2, ctr.y() + rows[0][0], isz, isz), pm, QRectF(pm.rect()))
        else:
            kw = crisp.text_width(str(i + 1), self.f_key, self) + 6
            icon_x = ctr.x() + cx - isz / 2 + kw / 2
            if pm is not None and not pm.isNull():
                p.drawPixmap(QRectF(icon_x, ctr.y() + rows[0][0], isz, isz), pm, QRectF(pm.rect()))
            crisp.draw_text(p, QRectF(icon_x - kw - 2, ctr.y() + rows[0][0], kw, isz),
                            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(i + 1), dim, self.f_key)
        for (a, b), (l, r), (is_title, text, font, col) in zip(rows[1:], rooms[1:], raw_lines):
            box = QRectF(ctr.x() + l, ctr.y() + a, r - l, b - a)
            if is_title:
                self._draw_numbered_title(p, box, dpr, i + 1, text, font, col)
            else:
                elided = crisp.elide(text, font, dpr, r - l)
                crisp.draw_text(p, box, Qt.AlignmentFlag.AlignHCenter, elided, col, font)

    def icon_pixmap(self, pr, size, colour):
        """The slice's icon: the picture file the user picked (scaled to fit, kept as it is drawn,
        never recoloured) while it can be read, else the icon slot in the label colour."""
        path = pr.get("icon_file")
        if path:
            pm = file_pixmap(path, size, getattr(self, "_preview_ratio", None) or self.devicePixelRatioF())
            if pm is not None:
                return pm
        return self.pixmap_for(pr["icon"], size, colour) if self.pixmap_for else None

    # -- painting ------------------------------------------------------------------------------
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = self.c
        bg = QColor(c["window"])
        ctr = self.centre()
        if self.under is not None:
            p.drawPixmap(QRectF(self.rect()), self.under, QRectF(self.under.rect()))
        else:
            p.fillRect(self.rect(), bg)

        b_outer = QRectF(ctr.x() - R_BLADE_OUT, ctr.y() - R_BLADE_OUT, 2 * R_BLADE_OUT, 2 * R_BLADE_OUT)
        b_inner = QRectF(ctr.x() - R_BLADE_IN, ctr.y() - R_BLADE_IN, 2 * R_BLADE_IN, 2 * R_BLADE_IN)
        rim_rect = QRectF(ctr.x() - R_RIM, ctr.y() - R_RIM, 2 * R_RIM, 2 * R_RIM)
        n = len(self.presets)

        for i, pr in enumerate(self.presets):
            start, span = self.slice_angles(i)
            b_start = start + GAP_DEG / 2.0
            b_span = max(4.0, span - GAP_DEG)
            mid_rad = math.radians(start + span / 2.0)
            hot = self.hover == i
            is_active = pr["id"] == self.active

            col = QColor(pr["colour"])
            is_light = _luma(col) > 0.85
            base_fill = QColor("#48515d") if is_light else col
            rim_col = QColor("#ffffff") if is_light else _mix(col, "#ffffff", 0.35)
            fill = _mix(base_fill, "#ffffff", 0.14) if hot else base_fill

            p.save()
            if hot:
                p.translate(POP_OUT * math.cos(mid_rad), -POP_OUT * math.sin(mid_rad))

            # blade fill + subtle crisp perimeter hairline
            path = QPainterPath()
            path.arcMoveTo(b_outer, b_start)
            path.arcTo(b_outer, b_start, b_span)
            path.arcTo(b_inner, b_start + b_span, -b_span)
            path.closeSubpath()
            p.fillPath(path, fill)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(255, 255, 255, 68 if hot else 30), 1.0))
            p.drawPath(path)

            # detached outer accent rim arc (+ soft outer glow when hovered or active)
            rim_w = 5.0 if (hot or is_active) else 4.2
            cap_pad = math.degrees((rim_w * 0.5) / R_RIM) + 0.5
            r_start = b_start + cap_pad
            r_span = max(2.0, b_span - 2.0 * cap_pad)
            rim_path = QPainterPath()
            rim_path.arcMoveTo(rim_rect, r_start)
            rim_path.arcTo(rim_rect, r_start, r_span)
            if hot or is_active:
                glow_steps = ((14.0, 28), (10.5, 52), (7.5, 92)) if hot else ((11.0, 22), (8.0, 48))
                for gw, ga in glow_steps:
                    gc = QColor(rim_col)
                    gc.setAlpha(ga)
                    p.setPen(QPen(gc, gw, cap=Qt.PenCapStyle.RoundCap))
                    p.drawPath(rim_path)
            p.setPen(QPen(rim_col, rim_w, cap=Qt.PenCapStyle.RoundCap))
            p.drawPath(rim_path)

            on_dark = _luma(fill) < 0.55
            fg = QColor("#ffffff" if on_dark else "#000000")
            dim = _mix(fill, fg, 0.80)
            self._label(p, i, pr, fg, dim, ctr)
            p.restore()

        # matte dark center hub (× ESC) + directional white pointer wedge
        hot_centre = self.hover == "centre"
        hub_rect = QRectF(ctr.x() - R_IN, ctr.y() - R_IN, 2 * R_IN, 2 * R_IN)
        p.setPen(QPen(QColor(255, 255, 255, 105 if hot_centre else 48), 1.2))
        p.setBrush(QColor("#232832" if hot_centre else "#171a21"))
        p.drawEllipse(hub_rect)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 22), 1.0))
        p.drawEllipse(hub_rect.adjusted(3, 3, -3, -3))

        ptr_idx = self.hover if isinstance(self.hover, int) else next(
            (idx for idx, pr in enumerate(self.presets) if pr["id"] == self.active), None)
        if ptr_idx is not None and 0 <= ptr_idx < n:
            p_start, p_span = self.slice_angles(ptr_idx)
            p_mid = math.radians(p_start + p_span / 2.0)
            ux, uy = math.cos(p_mid), -math.sin(p_mid)
            px, py = -uy, ux
            tip = QPointF(ctr.x() + (R_IN + 6.5) * ux, ctr.y() + (R_IN + 6.5) * uy)
            b1 = QPointF(ctr.x() + (R_IN - 5.0) * ux + 5.5 * px, ctr.y() + (R_IN - 5.0) * uy + 5.5 * py)
            b2 = QPointF(ctr.x() + (R_IN - 5.0) * ux - 5.5 * px, ctr.y() + (R_IN - 5.0) * uy - 5.5 * py)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#ffffff"))
            p.drawPolygon(QPolygonF([tip, b1, b2]))

        hub_fg = QColor("#ffffff" if hot_centre else "#e6e9ef")
        crisp.draw_text(p, hub_rect, Qt.AlignmentFlag.AlignCenter, "× ESC", hub_fg, self.f_hub)

        if n == 0:
            crisp.draw_text(p, b_outer, Qt.AlignmentFlag.AlignCenter, "No presets", QColor(c["text"]), self.f_name)
        p.end()
        self.paints += 1
        if not self.painted_at and self.isVisible():
            self.painted_at = time.time()
