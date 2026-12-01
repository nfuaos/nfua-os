"""The key overlay window: the keyboard of the held modifiers' layer, over everything except a
full-screen game; never takes the keyboard or the mouse.

- X11: an override-redirect, input-transparent window (Qt WindowTransparentForInput), shown
  without activation; the window manager never gives it focus and clicks / keys reach the window
  below.
- With a compositor: see-through backdrop. Without one (the default here): the window is shaped
  to the keys and the header, so the desktop shows between the keys.
- Held keys are read every 60 ms with XQueryKeymap (no grab) while it is shown; it exists only
  while shown (a process per show), so it costs nothing otherwise.
- Ends: the overlay key again (a second start sends TOGGLE), in hold mode when no key is held,
  after `idle_s` seconds with no key held (toggle mode), or when a full-screen / game window
  becomes active."""
import json
import os
import sys
import time

from . import lib  # noqa: F401
from . import NAME, look, overlay, readers
from .view import COLOURS, KeyboardView

from PyQt6.QtCore import QRect, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QRegion
from PyQt6.QtWidgets import QApplication, QWidget

TICK_MS = 60
GUARD_EVERY = 8          # ticks between two guard checks (about 0.5 s)


class OverlayWindow(QWidget):
    def __init__(self, result, settings=None, keys=None, compositor=False, font_family=""):
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                 | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.X11BypassWindowManagerHint
                 | Qt.WindowType.WindowTransparentForInput)
        super().__init__(None, flags)
        self.setWindowTitle(NAME + " overlay")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.compositor = compositor
        if compositor:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.result = result
        self.settings = dict(overlay.DEFAULTS, **(settings or {}))
        self.keys = keys
        self.font_family = font_family
        self.view = KeyboardView(self, font_family=font_family)
        self.view.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.view.see_through = compositor
        self.view.set_result(result)
        self.layer = frozenset()
        self.started = time.monotonic()
        self.last_held = time.monotonic()
        self.seen_held = False
        self.ticks = 0
        self.ended = None
        self.painted = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)

    # ------------------------------------------------------------------ geometry
    def place(self, screen_rect):
        w = int(screen_rect.width() * 0.72)
        h = int(w * 0.40)
        x = screen_rect.x() + (screen_rect.width() - w) // 2
        y = screen_rect.y() + screen_rect.height() - h - int(screen_rect.height() * 0.06)
        self.setGeometry(x, y, w, h)

    def header_rect(self):
        return QRect(0, 0, self.width(), max(28, int(self.height() * 0.11)))

    def resizeEvent(self, e):
        hr = self.header_rect()
        self.view.setGeometry(0, hr.height(), self.width(), self.height() - hr.height())
        self.view._geom = {}
        if not self.compositor:
            self.update_mask()
        super().resizeEvent(e)

    def update_mask(self):
        """Shape without a compositor: the header pill and every key; the desktop shows between."""
        region = QRegion(self.header_pill())
        off = self.view.pos()
        for r in self.view.key_rects().values():
            region = region.united(QRegion(r.toAlignedRect().translated(off)))
        self.setMask(region)

    def header_text(self):
        n = sum(1 for b in self.result.bindings if b.state == "active" and b.mods == self.layer)
        hint = "hold Ctrl / Shift / Alt / Super" if self.settings["mode"] == "toggle" else "release to close"
        return "%s  \u00b7  %s: %d  \u00b7  %s" % (NAME.upper(), overlay.layer_text(self.layer), n, hint)

    def header_font(self):
        hr = self.header_rect()
        f = QFont(self.font_family) if self.font_family else QFont()
        f.setBold(True)
        px = max(10, int(hr.height() * 0.5))
        while px > 9:                      # shrink until the text fits the window with room to spare
            f.setPixelSize(px)
            if QFontMetricsF(f).horizontalAdvance(self.header_text()) <= self.width() * 0.9 - hr.height():
                break
            px -= 1
        return f

    def header_pill(self):
        hr = self.header_rect()
        tw = QFontMetricsF(self.header_font()).horizontalAdvance(self.header_text())
        w = int(min(hr.width(), tw + hr.height() * 1.5))
        return QRect((hr.width() - w) // 2, 2, w, hr.height() - 4)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.compositor:
            bg = QColor(COLOURS["bg"])
            bg.setAlpha(COLOURS["veil_alpha"])
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(QRectF(self.rect()), 18, 18)
        pill = self.header_pill()
        p.setPen(QColor(COLOURS["select"]))
        p.setBrush(QColor(COLOURS["board"]))
        p.drawRoundedRect(QRectF(pill), pill.height() / 2, pill.height() / 2)
        p.setFont(self.header_font())
        p.setPen(QColor(COLOURS["text"]))
        p.drawText(QRectF(pill), Qt.AlignmentFlag.AlignCenter, self.header_text())
        p.end()
        self.painted = True

    def restyle(self):
        """Paint again with the table in force (the same Theme choice as the window)."""
        self.view.update()
        self.update()

    # ------------------------------------------------------------------ the tick
    def start(self):
        self.tick()                       # the held keys right away, not after the first period
        if self.ended is None:
            self.timer.start(TICK_MS)

    def tick(self):
        self.ticks += 1
        held = self.keys.held() if self.keys else set()
        layer = overlay.layer_of(held, self.result.keymap)
        if layer != self.layer:
            self.layer = layer
            self.view.set_layer(layer)
            if not self.compositor:
                self.update_mask()
            self.update()
        now = time.monotonic()
        if held:
            self.last_held = now
            self.seen_held = True
        if self.settings["mode"] == "hold" and not held and now - self.started > 0.15:
            return self.end("released")
        if self.settings["mode"] == "toggle" and now - self.last_held > self.settings["idle_s"]:
            return self.end("idle")
        if self.ticks % GUARD_EVERY == 0:
            why = overlay.guard_reason()
            if why:
                return self.end("guard: " + why)

    def end(self, why):
        self.ended = why
        self.timer.stop()
        self.hide()
        QApplication.instance().quit()

    def status(self):
        return {"visible": self.isVisible(), "painted": self.painted, "layer": overlay.layer_text(self.layer),
                "mode": self.settings["mode"], "idle_s": self.settings["idle_s"], "compositor": self.compositor,
                "masked": not self.mask().isEmpty(), "theme": look.mode_now(), "window": int(self.winId()), "pid": os.getpid(),
                "geometry": [self.x(), self.y(), self.width(), self.height()]}


def main(args=()):
    from nfua_common import fonts, instance
    from nfua_common.qt import widgets
    from nfua_common.qt.instance import QtLineServer
    sock = overlay.socket_path()
    lk = instance.lock(overlay.APP + "-" + instance.display_id())
    if lk is None:                       # another overlay is starting right now: toggle it off
        instance.ask(sock, "TOGGLE")
        return 0
    with widgets.plain_platform_theme():
        app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName(overlay.APP)
    app.setQuitOnLastWindowClosed(False)
    try:
        family = fonts.family("ui")
    except Exception:
        family = ""
    from nfua_common import x11
    from .app import follow_theme
    look.use(look.wanted())
    win = OverlayWindow(readers.collect(), overlay.settings(), overlay.Keys(),
                        compositor=x11.compositor_running(), font_family=family)
    scr = app.primaryScreen().geometry()
    win.place(scr)
    win.follow = follow_theme(app, [win])

    def command(line, _pid):
        if line in ("TOGGLE", "QUIT"):
            return "OK", lambda: win.end("toggle")
        if line == "STATUS":
            return json.dumps(win.status())
        return None
    server = QtLineServer(sock, command, parent=app)
    server.listen()
    win.show()
    win.start()
    rc = app.exec()
    sys.stdout.write("overlay closed: %s\n" % win.ended)
    sys.stdout.flush()
    from nfua_common.qt import leave
    leave.leave(rc)
