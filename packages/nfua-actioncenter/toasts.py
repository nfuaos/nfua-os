"""Classic-style notification popups ("toasts"): bottom right, up to 3 stacked, the rest
queued; shown for `toast_ms` (default 5000 ms), critical/resident ones until dismissed."""

import math
import os
import time

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen, QRegion
from PyQt6.QtWidgets import QMenu, QWidget

import crisp
import icons
import taskbar_geom

WIDTH = 372
CORNERS = {"bottom-right": "br", "top-right": "tr", "bottom-left": "bl", "top-left": "tl"}   # toast_corner
MARGIN = 12
GAP = 8
PAD = 14
IMG = 48
BTN_H = 30
BTN_ROW_GAP = 6
RADIUS = 8              # rounded corners (window shape; works with the compositor off)
HEAD = 34               # header row: app icon, app name, "+2", X
MAX_VISIBLE = 3
QUEUE_MAX = 30

# colours: paired dark/light table in look.py, recoloured in place by look.apply(mode)
import look  # noqa: E402
C_BG = QColor(look.TOASTS["C_BG"][0])
C_BG_HOVER = QColor(look.TOASTS["C_BG_HOVER"][0])
C_HEAD = QColor(look.TOASTS["C_HEAD"][0])
C_EDGE = QColor(look.TOASTS["C_EDGE"][0])
C_ACCENT = QColor(look.TOASTS["C_ACCENT"][0])
C_ACCENT_HOVER = QColor(look.TOASTS["C_ACCENT_HOVER"][0])
C_ON_ACCENT = QColor(look.TOASTS["C_ON_ACCENT"][0])
C_TRACK = QColor(look.TOASTS["C_TRACK"][0])
C_TEXT = QColor(look.TOASTS["C_TEXT"][0])
C_DIM = QColor(look.TOASTS["C_DIM"][0])
C_BTN = QColor(look.TOASTS["C_BTN"][0])
C_BTN_HOVER = QColor(look.TOASTS["C_BTN_HOVER"][0])
C_CLOSE_HOVER = QColor(look.TOASTS["C_CLOSE_HOVER"][0])
C_CLOSE = QColor(look.TOASTS["C_CLOSE"][0])
C_CRIT = QColor(look.TOASTS["C_CRIT"][0])

F_APP = crisp.font(12)
F_TITLE = crisp.font(14, bold=True)
F_BODY = crisp.font(13)


def popup_timeout():
    """Default time on screen when the config sets no toast_ms."""
    return 5000


def _button_rows(buttons, dpr):
    """Pack toast action buttons onto >=1 rows so combined wide labels wrap instead of ellipsizing."""
    if not buttons:
        return []
    avail = WIDTH - 2 * PAD
    gap = 4
    widths = [min(avail, int(math.ceil(crisp.width(label, F_BODY, dpr))) + 18) for _k, label in buttons]
    rows = []
    cur, cur_w = [], 0
    for idx, w in enumerate(widths):
        need = w if not cur else cur_w + gap + w
        if cur and need > avail:
            rows.append(cur)
            cur, cur_w = [(idx, w)], w
        else:
            cur.append((idx, w))
            cur_w = need
    if cur:
        rows.append(cur)
    out = []
    for row in rows:
        m = len(row)
        total_gap = (m - 1) * gap
        eq_w = (avail - total_gap) // m
        if all(w <= eq_w for _i, w in row):
            ws = [eq_w] * m
        else:
            extra = max(0, avail - total_gap - sum(w for _i, w in row))
            ws = [w + extra // m for _i, w in row]
            ws[-1] += max(0, avail - total_gap - sum(ws))
        x = PAD
        line = []
        for (idx, _w), bw in zip(row, ws):
            line.append((idx, x, bw))
            x += bw + gap
        out.append(line)
    return out


# ---------------------------------------------------------------------------- one toast
class Toast(QWidget):
    clicked = pyqtSignal(int)
    actionClicked = pyqtSignal(int, str)
    closed = pyqtSignal(int)            # X: hide (stays in the Action Center)
    expired = pyqtSignal(int)
    muteSource = pyqtSignal(str, str)
    quietSource = pyqtSignal(str, str, bool)
    snooze = pyqtSignal(int, float)
    contentChanged = pyqtSignal()

    def __init__(self, pixmaps):
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus |
                         Qt.WindowType.NoDropShadowWindowHint)
        self.setWindowTitle("Notification")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self.pixmaps = pixmaps          # (entry -> picture, entry -> app icon)
        self.entry = None
        self.hover = None
        self.pressed = None
        self.timer = QTimer(self, singleShot=True, timeout=self._expire)
        self.shaped = None              # (width, height) the window shape was last cut for
        self.more = 0                   # notifications waiting behind this one ("+2")
        self.ms = 5000
        self.sticky = False
        self.layout_ = None

    def set_entry(self, e, ms, sticky):
        self.entry = e
        self.ms, self.sticky = ms, sticky
        self.hover = self.pressed = None
        self._layout()
        self.update()

    def restart_timer(self):
        self.timer.stop()
        if not self.sticky:
            self.timer.start(self.ms)

    def _expire(self):
        if self.hover is not None or self.underMouse():
            self.timer.start(1500)      # never vanish under the pointer
            return
        if self.entry:
            self.expired.emit(self.entry["uid"])

    def dpr(self):
        return self.devicePixelRatioF() or 1.0

    def _layout(self):
        e = self.entry
        d = self.dpr()
        has_img = bool(e.get("image") or e.get("image_icon"))
        tx = PAD + (IMG + 12 if has_img else 0)
        tw = WIDTH - tx - PAD
        summary = (e.get("summary") or "").replace("\n", " ").strip()
        body = e.get("body") or ""
        if not summary:
            summary, body = (body.split("\n", 1) + [""])[:2] if body else (e.get("app") or "", "")
        title = crisp.wrap(summary, F_TITLE, d, tw, 2)
        lines = crisp.wrap(body, F_BODY, d, tw, 3) if body else []
        lt, lb = crisp.line_height(F_TITLE, d), crisp.line_height(F_BODY, d)
        head = HEAD + 10
        h = head + len(title) * lt + (4 + len(lines) * lb if lines else 0)
        if has_img:
            h = max(h, head + IMG)
        buttons = [(a[0], a[1]) for a in e.get("actions", []) if a and a[0] != "default" and a[1]][:3]
        btn_rows = _button_rows(buttons, d)
        btn_h = len(btn_rows) * BTN_H + max(0, len(btn_rows) - 1) * BTN_ROW_GAP if btn_rows else 0
        if e.get("value") is not None:
            h += 10                          # progress bar
        if btn_rows:
            h += 12 + btn_h
        h += PAD
        self.layout_ = (tx, title, lines, buttons, has_img, lt, lb, head, btn_rows, btn_h)
        self.resize(WIDTH, int(round(h)))
        self._shape()

    def _shape(self):
        """Round the window's corners.  On X the shape is set in device pixels (smooth at
        200 %); Qt's own mask (logical pixels, 2-pixel steps) is only the fallback."""
        size = (WIDTH, self.height(), int(self.winId()))   # Qt may recreate the X window
        if size == self.shaped:
            return
        self.shaped = size
        if QGuiApplication.platformName() == "xcb":
            try:
                import xwin
                d = self.dpr()
                xwin.round_shape(int(self.winId()), round(WIDTH * d), round(self.height() * d), round(RADIUS * d))
                return
            except (OSError, AttributeError):
                pass
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, WIDTH, self.height()), RADIUS, RADIUS)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def _close_rect(self):
        return QRect(WIDTH - 36, 4, 28, 26)

    def _btn_rects(self):
        btn_rows, btn_h = self.layout_[8], self.layout_[9]
        if not btn_rows:
            return []
        rects = [None] * len(self.layout_[3])
        y = self.height() - PAD - btn_h
        for ri, row in enumerate(btn_rows):
            ry = y + ri * (BTN_H + BTN_ROW_GAP)
            for idx, x, bw in row:
                rects[idx] = QRect(x, ry, bw, BTN_H)
        return rects

    def hit(self, pos):
        if self._close_rect().contains(pos):
            return ("close",)
        for i, r in enumerate(self._btn_rects()):
            if r.contains(pos):
                return ("btn", self.layout_[3][i][0])
        return ("body",) if self.rect().contains(pos) else None

    def paintEvent(self, ev):
        if not self.entry or not self.layout_:
            return
        p = QPainter(self)
        d = self.dpr()
        e = self.entry
        W, H = WIDTH, self.height()
        tx, title, lines, buttons, has_img, lt, lb, head, _btn_rows, btn_h = self.layout_
        hov = self.hover is not None
        crit = e.get("urgency") == 2
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(0, 0, W, H), RADIUS, RADIUS)
        p.fillRect(self.rect(), C_CRIT if e.get("urgency") == 2 else C_EDGE)   # edge pixels of the window shape
        p.setClipPath(shape)                 # nothing pokes out of the rounded corners
        p.fillRect(self.rect(), C_BG_HOVER if hov else C_BG)
        # header band: app icon + name, "+N" waiting, X
        p.fillRect(QRect(0, 0, W, HEAD), C_CRIT if crit else C_HEAD)
        app_pm = self.pixmaps[1](e)
        if app_pm is not None and not app_pm.isNull():
            p.drawPixmap(QPointF(PAD, (HEAD - 16) / 2), app_pm)
        else:
            icons.draw(p, "bell", PAD + 8, HEAD / 2, 14, C_ON_ACCENT if crit else C_DIM)
        name = crisp.elide(e.get("app") or "", F_APP, d, W - PAD - 24 - 90)
        crisp.draw(p, QRect(PAD + 24, 0, W - PAD - 24 - 90, HEAD), name, C_ON_ACCENT if crit else C_DIM, F_APP)
        cr = self._close_rect()
        if self.more:
            crisp.draw(p, QRect(cr.x() - 50, 0, 44, HEAD), f"+{self.more}", C_ON_ACCENT if crit else C_DIM, F_APP,
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if self.hover == ("close",):
            p.fillRect(cr, C_CLOSE_HOVER)
        icons.draw(p, "close", cr.center().x() + 0.5, cr.center().y() + 0.5, 10,
                   (C_ON_ACCENT if crit else C_TEXT if hov else C_CLOSE))
        if has_img:
            pm = self.pixmaps[0](e)
            if pm is not None and not pm.isNull():
                sz = pm.deviceIndependentSize()
                p.drawPixmap(QPointF(PAD + (IMG - sz.width()) / 2, head + (IMG - sz.height()) / 2), pm)
        y = head
        for line in title:
            crisp.draw(p, QRectF(tx, y, W - tx - PAD + 1, lt), line, C_TEXT, F_TITLE)
            y += lt
        if lines:
            y += 4
            for line in lines:
                crisp.draw(p, QRectF(tx, y, W - tx - PAD + 1, lb), line, C_DIM, F_BODY)
                y += lb
        if e.get("value") is not None:
            py = H - PAD - 4 - (12 + btn_h if buttons else 0)
            p.fillRect(QRect(PAD, py, W - 2 * PAD, 4), C_TRACK)
            p.fillRect(QRect(PAD, py, int((W - 2 * PAD) * e["value"] / 100), 4), C_ACCENT)
        # buttons: the first one is the main action (accent), the others plain
        for i, ((key, label), r) in enumerate(zip(buttons, self._btn_rects())):
            bh = self.hover == ("btn", key)
            if i == 0:
                bg = C_ACCENT_HOVER if bh else C_ACCENT
            else:
                bg = C_BTN_HOVER if bh else C_BTN
            p.save()
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(QRectF(r), 4, 4)
            p.restore()
            crisp.draw(p, r.adjusted(6, 0, -6, 0), crisp.elide(label, F_BODY, d, r.width() - 12),
                       C_ON_ACCENT if i == 0 else C_TEXT,
                       F_BODY, Qt.AlignmentFlag.AlignCenter)
        # rounded outline (the window itself is cut to the same shape)
        p.setClipping(False)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # a 2 px pen centred on the edge: its inner half is the 1 px border and it covers
        # the outermost pixels of the window shape completely (no background showing through)
        p.setPen(QPen(C_CRIT if crit else C_EDGE, 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(0, 0, W, H), RADIUS, RADIUS)
        p.end()

    def showEvent(self, ev):
        self._shape()
        super().showEvent(ev)

    def enterEvent(self, ev):
        self.timer.stop()

    def leaveEvent(self, ev):
        self.hover = None
        self.update()
        self.restart_timer()

    def mouseMoveEvent(self, ev):
        h = self.hit(ev.position().toPoint())
        if h != self.hover:
            self.hover = h
            self.update()

    def mousePressEvent(self, ev):
        self.pressed = self.hit(ev.position().toPoint())
        if ev.button() == Qt.MouseButton.MiddleButton and self.entry:
            self.closed.emit(self.entry["uid"])      # middle-click hides it (stays in the history)
            return
        if ev.button() == Qt.MouseButton.RightButton and self.entry:
            e = self.entry
            m = QMenu(self)
            from panel import MENU_STYLE, Panel
            m.setStyleSheet(MENU_STYLE)
            app = e.get("app") or e.get("key")
            key = e.get("key") or app
            m.addAction("Hide", lambda: self.closed.emit(e["uid"]))
            if e["uid"] > 0:
                sm = m.addMenu("Remind me")
                sm.setStyleSheet(MENU_STYLE)
                for label, t in Panel.snooze_choices():
                    sm.addAction(label, lambda t=t: self.snooze.emit(e["uid"], t))
                m.addSeparator()
                m.addAction(look.amp(f"Deliver quietly from {app}"), lambda: self.quietSource.emit(key, app, True))
                m.addAction(look.amp(f"Turn off all notifications for {app}"), lambda: self.muteSource.emit(key, app))
            self.timer.stop()
            m.exec(ev.globalPosition().toPoint())
            m.deleteLater()
            self.restart_timer()

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton or not self.entry:
            return
        h = self.hit(ev.position().toPoint())
        if h is None or h != self.pressed:
            return
        uid = self.entry["uid"]
        if h == ("close",):
            self.closed.emit(uid)
        elif h[0] == "btn":
            self.actionClicked.emit(uid, h[1])
        else:
            self.clicked.emit(uid)


# ---------------------------------------------------------------------------- the stack
class Toasts:
    """Shows up to MAX_VISIBLE toasts stacked at the bottom right (newest at the bottom),
    queues the rest; reuses a small pool of windows."""

    def __init__(self, daemon, pixmaps):
        self.d = daemon
        self.corner = "auto"             # look key toast_corner
        self.pixmaps = pixmaps
        self.pool = []
        self.shown = []                  # Toast widgets, oldest first
        self.bar = None                  # the taskbar's geometry at the last placement
        self.queue = []                  # entries waiting
        self.count = 0
        self.suppressed = 0

    def _widget(self):
        for t in self.pool:
            if t.entry is None:
                return t
        t = Toast(self.pixmaps)
        t.clicked.connect(self._clicked)
        t.actionClicked.connect(self._action)
        t.closed.connect(self._closed)
        t.expired.connect(self.remove)
        t.muteSource.connect(self.d.mute_source)
        t.quietSource.connect(self.d.quiet_source)
        t.snooze.connect(self.d.snooze_entry)
        self.pool.append(t)
        return t

    def warm_up(self):
        t = self._widget()
        t.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        t.set_entry({"uid": -1, "app": "x", "summary": "x", "body": "x", "actions": []}, 1000, True)
        t.show()
        t.grab()
        t.hide()
        t.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, False)
        t.entry = None

    def _duration(self, e):
        ms = self.d.settings.get("toast_ms") or popup_timeout()
        sticky = e.get("urgency") == 2 or bool(e.get("resident"))
        return int(ms), sticky

    def notify(self, e):
        """Show a toast for a new entry (or update the one it replaces)."""
        for t in self.shown:
            if t.entry and t.entry.get("nid") == e.get("replaced_nid") and e.get("replaced_nid"):
                ms, sticky = self._duration(e)
                t.set_entry(e, ms, sticky)
                t.restart_timer()
                self._place()
                return
        self.queue.append(e)
        del self.queue[:-QUEUE_MAX]
        self._fill()

    def _notify_active_toasts(self):
        cb = getattr(self.d, "_on_toasts_changed", None)
        if cb is not None:
            cb()

    def _fill(self):
        while self.queue and len(self.shown) < MAX_VISIBLE:
            e = self.queue.pop(0)
            t = self._widget()
            ms, sticky = self._duration(e)
            t.set_entry(e, ms, sticky)
            self.shown.append(t)
            self._place()
            t.show()
            t.raise_()
            t.restart_timer()
            self.count += 1
        self._place()
        self._notify_active_toasts()

    def _place(self):
        # the taskbar's monitor (where the clock is; audit H-24), else the primary screen
        self.bar = taskbar_geom.geometry()
        scr = ((taskbar_geom.screen_for(self.bar, QGuiApplication.screens()) if self.bar else None)
               or QGuiApplication.primaryScreen())
        area = scr.availableGeometry() if scr else QRect(0, 0, 1920, 1080)
        dpr, origin = taskbar_geom.screen_scale(scr)
        for i, t in enumerate(self.shown):       # the newest one says how many more wait
            more = len(self.queue) if i == len(self.shown) - 1 else 0
            if t.more != more:
                t.more = more
                t.update()
        # the work area's corner nearest the clock (taskbar_geom); no taskbar file = bottom right
        # of the available geometry, newest at the bottom, as before
        spots = taskbar_geom.toast_spots(self.bar, (area.x(), area.y(), area.width(), area.height()),
                                         dpr, [t.height() for t in self.shown], WIDTH, MARGIN, GAP,
                                         corner=CORNERS.get(self.corner), origin=origin)
        for t, (x, y) in zip(self.shown, spots):
            if scr is not None and t.screen() is not scr:
                self._to_screen(t, scr, x, y)
            else:
                t.move(x, y)

    @staticmethod
    def _to_screen(t, scr, x, y):
        """Put toast T on screen SCR (another monitor): Qt keeps the native size across a screen
        change, so the logical size and the corner shape are set again; a shown toast is hidden
        for the move (Qt does not move a shown window across screens reliably)."""
        shown = t.isVisible()
        h = t.height()
        if shown:
            t.hide()
        t.setScreen(scr)
        t.resize(WIDTH, h)
        t.move(x, y)
        t.shaped = None
        t._shape()
        if shown:
            t.show()

    def restack(self):
        """Place the showing toasts again (a new toast_corner)."""
        if self.shown:
            self._place()

    def _closed(self, uid):
        """X (or middle-click / Hide) on a toast.  A normal toast only hides: it stays in the
        Action Center and the app is not told.  A CRITICAL toast (a ringing alarm or timer) is
        dismissed: out of the history and NotificationClosed(2) at once, so the app stops."""
        t = next((t for t in self.shown if t.entry and t.entry["uid"] == uid), None)
        if t is not None and t.entry.get("urgency") == 2 and uid >= 0:
            self.d.dismiss_entry(uid)
        self.remove(uid)                 # no-op when dismiss_entry already took it away

    def remove(self, uid):
        for t in list(self.shown):
            if t.entry and t.entry["uid"] == uid:
                t.timer.stop()
                t.hide()
                t.entry = None
                self.shown.remove(t)
        self.queue = [e for e in self.queue if e["uid"] != uid]
        self._fill()
        panel = getattr(self.d, "panel", None)
        if panel is not None and not panel.isVisible():
            panel._pix.pop(uid, None)
            if not self.shown:
                panel._app_pix.clear()
                crisp.clear_cache()

    def remove_key(self, key):
        for t in list(self.shown):
            if t.entry and t.entry.get("key") == key:
                self.remove(t.entry["uid"])
        self.queue = [e for e in self.queue if e.get("key") != key]

    def hide_all(self):
        self.queue = []                  # first, or each removal would show the next one
        for t in list(self.shown):
            self.remove(t.entry["uid"] if t.entry else -1)

    def visible_uids(self):
        return [t.entry["uid"] for t in self.shown if t.entry]

    def _clicked(self, uid):
        self.remove(uid)
        self.d.activate_entry(uid)

    def _action(self, uid, key):
        self.remove(uid)
        self.d.action_entry(uid, key)
