"""The panel (PyQt6), resident after its first use. Started by run.py with Qt's own scaling
turned off: every size is the classic size at 100 % times the desktop scale, text is the shell's
interface font (nfua_common.crisp.px_font, the "ui" role) in hard device pixels, glyphs are drawn.

Layout at 100 % (compact, the classic volume indicator):
    65 x 140 panel, 56 / 60 px in from the work area's top-left corner
    the number at the top (16 px), a vertical slider (2 px track, accent fill, 24 x 8 thumb)
    from y 46 to 102, the speaker (or sun) glyph at the bottom, centred at y 120, 20 px box
Wide (media) variant: the same column, then 290 px with the player's name (12 px, dim), the
title (15 px), the artist (12 px, dim), the cover (64 x 64) at the right and three 48 x 40
buttons (previous, play / pause, next) along the bottom.

Behaviour (classic): shown only when asked (a key, `nfua-osd brightness N`), never for
changes made elsewhere; while shown it follows the volume live (pactl subscribe, running only
while the panel is up); it stays while the pointer is on it or the slider is held; after the
timeout it fades out in 300 ms. Without a compositor (the normal case here) the fade blends
with a picture of what was behind the panel, taken just before it appeared; with the xfwm4
compositor on it uses the real window opacity. Click the glyph = mute; drag or click the
slider = set the level; wheel = one step. The brightness panel only shows.

Idle: no timer, no thread, no child process while hidden (tests/idle_test.py measures it)."""

import json
import os
import sys
import threading

from PyQt6.QtCore import QObject, QProcess, QRect, QRectF, Qt, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter, QPainterPath
from PyQt6.QtWidgets import QApplication, QWidget

import wire
from nfua_common import config, instance, scale, theme, x11
from nfua_common.qt import crisp, leave, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer

import audio
import bar
import glyphs
import media

APP = wire.APP

# Colours per dark / light mode (the "shell" key): the classic flyout greys, the accent, and the
# hover / press fills of its glyph buttons (white or black at 10 % / 20 %).
LOOK = {
    "dark": {"bg": "#1f1f1f", "border": "#3d3d3d", "text": "#ffffff", "dim": "#a6a6a6",
             "track": "#7a7a7a", "fill": "#0078d7", "thumb": "#0078d7", "thumb_hover": "#ffffff",
             "thumb_down": "#cccccc", "hover": "#353535", "down": "#4c4c4c",
             "off": "#6d6d6d"},
    "light": {"bg": "#f2f2f2", "border": "#c4c4c4", "text": "#000000", "dim": "#575757",
              "track": "#8f8f8f", "fill": "#0078d7", "thumb": "#0078d7", "thumb_hover": "#171717",
              "thumb_down": "#cccccc", "hover": "#dadada", "down": "#c2c2c2",
              "off": "#a0a0a0"},
}

# Logical sizes (100 %).
COL_W, H = 65, 140
MEDIA_W = 290
MARGIN_X, MARGIN_Y = 56, 60
BAR_TOP, BAR_BOTTOM = 46, 102
THUMB_W, THUMB_H = 24, 8
GLYPH_CY, GLYPH = 120, 20
FADE_MS = 300
# Text panel (`nfua-osd text`): the wide panel's width, an optional 32 px icon at the left,
# a 15 px title and an optional 12 px dim second line, both cut with an ellipsis.
TEXT_W, TEXT_H, TEXT_H_SUB = COL_W + MEDIA_W, 52, 72
TEXT_ICON = 32
TEXT_GLYPH = 24                           # a drawn stand-in glyph inside the 32 px icon box
MEDIA_REREAD_MS = 450                     # a media key: the player's new track, read again
# Icon slots of the state panels (assets/slots.json): the user's picture when assigned, else the
# drawn stand-in glyph of glyphs.py named here.
SLOT_GLYPHS = {"osd.airplane-on": "airplane", "osd.airplane-off": "airplane_off",
               "osd.touchpad-on": "touchpad", "osd.touchpad-off": "touchpad_off"}
_manifest = []


def manifest():
    """The OSD's icon slots (assets/slots.json), None when it cannot be read."""
    if not _manifest:
        try:
            from nfua_common import assets
            _manifest.append(assets.load(os.path.join(os.path.dirname(os.path.realpath(__file__)),
                                                      "assets", "slots.json")))
        except Exception:
            _manifest.append(None)
    return _manifest[0]


def draw_slot_icon(p, slot, cx, cy, size_px, glyph_px, colour, ratio):
    """SLOT centred on (cx, cy): the user's picture through the library when the slot has one,
    else the drawn stand-in. Returns "picture", "glyph" or ""."""
    m = manifest()
    if m is not None and slot in m:
        try:
            if _draw_resolved(p, m, slot, cx, cy, size_px, colour, ratio):
                return "picture"
        except Exception:
            pass
    name = SLOT_GLYPHS.get(slot)
    if name and glyphs.draw(p, name, cx, cy, glyph_px, colour):
        return "glyph"
    return ""


def _draw_resolved(p, m, slot, cx, cy, size_px, colour, ratio):
    """Draw the slot's picture when the manifest resolves it to one (user choice / source /
    current / fallback), sized SIZE_PX device pixels. False: nothing to draw (the stand-in)."""
    r = m.resolve(slot, TEXT_ICON)
    if r.kind == "none":
        return False
    from nfua_common.qt import assets as qassets
    pm = qassets.slot_pixmap(slot, TEXT_ICON, colour, ratio, m)
    if pm.isNull():
        return False
    w, h = pm.width(), pm.height()
    if max(w, h) != size_px:
        from PyQt6.QtCore import Qt as _Qt
        pm = pm.scaled(size_px, size_px, _Qt.AspectRatioMode.KeepAspectRatio,
                       _Qt.TransformationMode.SmoothTransformation)
        w, h = pm.width(), pm.height()
    pm.setDevicePixelRatio(1.0)
    p.drawPixmap(int(round(cx - w / 2)), int(round(cy - h / 2)), pm)
    return True


def load_icon(name, size):
    """QImage of an icon-theme name or an absolute PNG path, or None."""
    if not name:
        return None
    from PyQt6.QtGui import QIcon
    if os.path.isabs(name):
        img = QImage(name)
        return None if img.isNull() else img
    ic = QIcon.fromTheme(name)
    if not ic.isNull():
        pm = ic.pixmap(size, size)
        if not pm.isNull():
            return pm.toImage()
    dirs = [os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "icons")]
    dirs += [os.path.join(d, "icons") for d in
             (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    dirs.append("/usr/share/pixmaps")
    best = None
    for base in dirs:
        for sub in ("scalable", "512x512", "256x256", "128x128", "96x96", "64x64", "48x48", "32x32"):
            for ext in (".svg", ".png"):
                f = os.path.join(base, "hicolor", sub, "apps", name + ext)
                if os.path.isfile(f):
                    best = f
                    break
            if best:
                break
        if best:
            break
        for ext in (".png", ".svg"):
            f = os.path.join(base, name + ext)
            if os.path.isfile(f):
                best = f
                break
        if best:
            break
    if not best:
        return None
    if best.endswith(".svg"):
        ic = QIcon(best)
        img = ic.pixmap(size, size).toImage()
    else:
        img = QImage(best)
    return None if img.isNull() else img


class Worker(QObject):
    """Runs blocking calls (wpctl, D-Bus) in short-lived threads; results come back as signals."""
    volume = pyqtSignal(object)          # (level, muted) or None
    media = pyqtSignal(object)           # dict or None
    key_done = pyqtSignal(object)        # (level, muted) or None after key burst

    def run(self, fn, signal, *args):
        def job():
            try:
                r = fn(*args)
            except Exception:
                r = None
            if signal is not None:
                signal.emit(r)
        threading.Thread(target=job, daemon=True).start()


class Osd(QWidget):
    def __init__(self, s):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                 Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.X11BypassWindowManagerHint |
                 Qt.WindowType.WindowDoesNotAcceptFocus)
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_X11NetWmWindowTypeNotification)
        self.setWindowTitle(APP)
        self.setMouseTracking(True)
        self.M = scale.Metrics(s)
        self.mode = theme.mode("shell")
        self.kind = "volume"              # volume | brightness | text
        self.text = None                  # {"title", "sub", "icon"} while kind == text
        self.text_icon = None             # QImage of the text panel's icon
        self.text_slot = None             # or its OSD icon slot ("osd.airplane-on")
        self.slot_drawn = ""              # what painted it: picture | glyph | ""
        self.text_ms = None               # its own timeout (ms) or None
        self.level, self.muted = 0, False
        self.player = None                # media dict while the wide panel shows
        self.art = None                   # QImage of the cover
        self.alpha = 1.0
        self.backdrop = None              # picture behind the panel (fade without compositor)
        self.fade_how = ""
        self.hover = ""                   # glyph | bar | prev | play | next | ""
        self.pressed = ""
        self.dragging = False
        self.inside = False
        self.pending_show = False
        self.media_busy = False
        self.drag_target = None
        self.drag_thread = None
        self.drag_lock = threading.Lock()
        self.shows = 0
        self.media_key = False            # the last show came from a media key
        self.worker = Worker()
        self.worker.volume.connect(self._volume_read)
        self.worker.media.connect(self._media_read)
        self.worker.key_done.connect(self._key_done)
        self._pending_keys = []
        self._key_busy = False
        self._key_timer = QTimer(self, singleShot=True, interval=25, timeout=self._flush_keys)
        self.hide_timer = QTimer(self, singleShot=True, timeout=self.fade_out)
        self.fade = QVariantAnimation(self, duration=FADE_MS, startValue=1.0, endValue=0.0)
        self.fade.valueChanged.connect(self._fade_step)
        self.fade.finished.connect(self._fade_done)
        self.sub = None                   # pactl subscribe, only while shown
        self.reread = QTimer(self, singleShot=True, interval=40, timeout=self._reread)
        self.bar_edge = None
        self.place_screen = None          # name of the screen of the last placement
        self.bar_watch = bar.watch(self._bar_changed)

    # ------------------------------------------------------------------ geometry
    def px(self, v):
        return self.M.px(v)

    def wide(self):
        return self.kind == "volume" and self.player is not None

    def size_now(self):
        if self.kind == "text":
            return self.px(TEXT_W), self.px(TEXT_H_SUB if (self.text or {}).get("sub") else TEXT_H)
        w = COL_W + (MEDIA_W if self.wide() else 0)
        return self.px(w), self.px(H)

    def place(self):
        """The panel's place: the work area of the taskbar's monitor (the geometry file); no
        file: the primary screen's available area (the classic indicator shows on the main
        display, where the taskbar and its tray are). Qt's scaling is off here: Qt's px are
        screen px, so the file's rectangles are used as they are (audit H-24)."""
        w, h = self.size_now()
        geo = bar.geometry()                 # the taskbar's file: its work area wins
        self.bar_edge = geo.get("edge") if isinstance(geo, dict) else None
        scr = bar.screen_for(geo, QApplication.screens()) or QApplication.primaryScreen()
        self.place_screen = scr.name() if scr else None
        qa = scr.availableGeometry() if scr else QRect(0, 0, 1920, 1080)
        area = bar.workarea(geo, (qa.x(), qa.y(), qa.width(), qa.height()))
        x, y = bar.place(wire.settings().get("position", "top-left"), (w, h), area,
                         (self.px(MARGIN_X), self.px(MARGIN_Y)))
        self.setGeometry(x, y, w, h)

    def _bar_changed(self, _geo=None):
        """Library watch (when it has one): the bar moved while the panel is shown."""
        if self.isVisible():
            self.backdrop = None
            self.place()

    def bar_rect(self):
        """The slider's hit area (device px)."""
        return QRect(self.px(8), self.px(BAR_TOP - 8), self.px(COL_W - 16),
                     self.px(BAR_BOTTOM - BAR_TOP + 14))

    def glyph_rect(self):
        g = self.px(40)
        return QRect((self.px(COL_W) - g) // 2, self.px(GLYPH_CY) - self.px(16), g, self.px(32))

    def button_rects(self):
        if not self.wide():
            return {}
        bw, bh, gap = self.px(48), self.px(40), self.px(8)
        x0 = self.px(COL_W) + (self.px(MEDIA_W) - 3 * bw - 2 * gap) // 2
        y = self.px(H - 12) - bh
        return {n: QRect(x0 + i * (bw + gap), y, bw, bh) for i, n in enumerate(("prev", "play", "next"))}

    def button_able(self, n):
        """A media button the player allows (CanGoPrevious / CanPlay|CanPause / CanGoNext); a
        disabled one is drawn grey and a click on it does nothing."""
        m = self.player or {}
        return bool(self.player) and bool(m.get({"prev": "can_prev", "play": "can_play",
                                                  "next": "can_next"}[n], True))

    def level_at(self, y):
        top, bottom = self.px(BAR_TOP), self.px(BAR_BOTTOM)
        f = (bottom - y) / max(1, bottom - top)
        return max(0, min(100, int(round(f * 100))))

    # ------------------------------------------------------------------ showing
    def show_kind(self, kind, level, muted=False):
        s = wire.settings()
        if not s["enabled"]:
            return
        if kind == "media":                     # a media key: the volume panel with the track,
            kind = "volume"                     # read again once the player switched tracks
            self.media_key = True
            QTimer.singleShot(MEDIA_REREAD_MS, self.fetch_media)
        else:
            self.media_key = False
        self.shows += 1
        self.kind, self.muted = kind, bool(muted)
        self.text, self.text_icon, self.text_ms, self.text_slot = None, None, None, None
        if not self.dragging:
            self.level = int(level)
        if kind != "volume":
            self.player = None
        if self.fade.state() == QVariantAnimation.State.Running:
            self.fade.stop()
            self._set_alpha(1.0)
        if kind == "volume":
            self.reread.start()                 # keys of other processes may arrive out of order
        if kind == "volume" and s["show_media"]:
            self.fetch_media()
            if not self.isVisible():
                if not self.pending_show:      # give the player list 150 ms: no jump in width
                    self.pending_show = True
                    QTimer.singleShot(150, self._show_pending)
                return
        elif kind == "volume":
            self.player = None
        self._show_now()

    def show_text(self, title, sub="", icon="", ms=None):
        """The text panel: replaces whatever shows (volume, brightness or an older text)."""
        if not wire.settings()["enabled"]:
            return False
        self.shows += 1
        self.pending_show = False
        self.kind, self.player, self.art = "text", None, None
        self.text = {"title": str(title), "sub": str(sub or ""), "icon": str(icon or "")}
        # "slot:osd.airplane-on": an icon slot of the OSD (drawn at paint time, so it follows the
        # dark / light mode); anything else: an icon-theme name or a PNG path
        self.text_slot = self.text["icon"][5:] if self.text["icon"].startswith("slot:") else None
        self.slot_drawn = ""
        self.text_icon = None if self.text_slot else load_icon(self.text["icon"], self.px(TEXT_ICON))
        self.text_ms = ms
        if self.fade.state() == QVariantAnimation.State.Running:
            self.fade.stop()
            self._set_alpha(1.0)
        self._show_now()
        return True

    def _show_pending(self):
        if self.pending_show:
            self._show_now()

    def _show_now(self):
        self.pending_show = False
        w, h = self.size_now()
        if not self.isVisible():
            self.mode = theme.mode("shell")
            self.place()
            self.backdrop = None
            if not self.compositing():
                self.backdrop = self.grab_backdrop()
            self._set_alpha(1.0)
            self.show()
            self.raise_()
            self.watch_volume(self.kind == "volume")
        else:
            if (self.width(), self.height()) != (w, h):
                self.backdrop = None            # the old picture no longer fits
                self.place()
            self.raise_()
            self.watch_volume(self.kind == "volume")
        self.update()
        self.arm()

    def grab_backdrop(self):
        """The picture behind the panel's place (taken before it shows). QScreen.grabWindow(0,
        x, y, ...) counts x / y from THAT screen's top-left, so the screen under the panel is
        asked with coordinates relative to it (the primary screen with global coordinates gave
        another monitor's picture as soon as the primary did not start at 0,0; audit H-24)."""
        g = self.geometry()
        scr = QApplication.screenAt(g.center()) or QApplication.primaryScreen()
        if scr is None:
            return None
        o = scr.geometry().topLeft()
        return scr.grabWindow(0, g.x() - o.x(), g.y() - o.y(), g.width(), g.height())

    def arm(self):
        """(Re)start the hide timer, unless the pointer is on the panel or the slider is held."""
        self.hide_timer.stop()
        if self.inside or self.dragging:
            return
        ms = self.text_ms if self.kind == "text" and self.text_ms else wire.settings()["timeout"]
        self.hide_timer.start(ms)

    def compositing(self):
        try:
            return bool(x11.compositor_running())
        except Exception:
            return False

    def fade_out(self):
        if not self.isVisible() or self.inside or self.dragging:
            return
        self.fade_how = "opacity" if self.compositing() else ("blend" if self.backdrop else "none")
        if self.fade_how == "none":
            self._fade_done()
            return
        self.fade.start()

    def _fade_step(self, v):
        self._set_alpha(float(v))

    def _set_alpha(self, a):
        self.alpha = a
        if self.fade_how == "opacity":
            self.setWindowOpacity(a)
        else:
            if self.windowOpacity() != 1.0:
                self.setWindowOpacity(1.0)
            self.update()

    def _fade_done(self):
        if self.inside or self.dragging:
            return
        self.hide_now()

    def hide_now(self):
        self.hide_timer.stop()
        self.fade.stop()
        self.pending_show = False
        self.hide()
        self.watch_volume(False)
        self.backdrop = None
        self.art = None
        self.player = None
        self.hover = self.pressed = ""
        self.inside = False
        self.alpha = 1.0
        self.fade_how = ""
        self.setWindowOpacity(1.0)

    # ------------------------------------------------------------------ live volume while shown
    def watch_volume(self, on):
        if on and self.sub is None:
            p = QProcess(self)
            p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
            p.readyReadStandardOutput.connect(self._sub_out)
            p.start(os.environ.get("NFUA_OSD_PACTL") or "pactl", ["subscribe"])
            self.sub = p
        elif not on and self.sub is not None:
            p, self.sub = self.sub, None
            p.readyReadStandardOutput.disconnect()
            p.kill()
            p.waitForFinished(500)
            p.deleteLater()

    def _sub_out(self):
        if self.sub is None:
            return
        data = bytes(self.sub.readAllStandardOutput())
        # P2-14: match sink events ("on sink #N"), not per-stream "on sink-input #M" noise.
        if b"on sink #" in data or b"on server" in data:
            self.reread.start()

    def enqueue_key(self, action):
        """Queue volume key ACTION ('up'|'down'|'mute') and coalesce repeats in 25 ms window."""
        self._pending_keys.append(action)
        if not self._key_busy and not self._key_timer.isActive():
            self._key_timer.start()

    def _flush_keys(self):
        if self._key_busy or not self._pending_keys:
            return
        actions, self._pending_keys = self._pending_keys, []
        self._key_busy = True
        step = wire.settings()["step"]
        self.worker.run(audio.key_batch, self.worker.key_done, actions, step)

    def _key_done(self, r):
        self._key_busy = False
        if r is None:
            if wire.settings()["enabled"]:
                self.show_text("No audio output device", "", "audio-volume-muted")
        else:
            if wire.settings()["enabled"]:
                self.show_kind("volume", r[0], r[1])
        if self._pending_keys and not self._key_timer.isActive():
            self._key_timer.start()

    def _reread(self):
        self.worker.run(audio.read, self.worker.volume)

    def _volume_read(self, r):
        if r is None or self.kind != "volume" or self.dragging or \
                not (self.isVisible() or self.pending_show):
            return
        if (r[0], r[1]) != (self.level, self.muted):
            self.level, self.muted = r
            self.update()

    # ------------------------------------------------------------------ media
    def fetch_media(self):
        if self.media_busy:
            return
        self.media_busy = True
        self.worker.run(media.current, self.worker.media)

    def _media_read(self, m):
        self.media_busy = False
        if not wire.settings()["show_media"] or self.kind != "volume":
            m = None
        old = self.player
        self.player = m
        if m and (not old or old.get("art") != m.get("art")):
            path = media.art_path(m.get("art") or "")
            img = QImage(path) if path else QImage()
            self.art = None if img.isNull() else img
        elif not m:
            self.art = None
        if self.pending_show:
            self._show_now()
        elif self.isVisible():
            if (old is None) != (m is None):
                self.backdrop = None
                self.place()
            self.update()

    def media_command(self, what):
        if not self.player:
            return
        bus = self.player.get("bus", "")
        if what == "PlayPause":                 # show the new state at once (classic)
            st = self.player.get("status")
            self.player = dict(self.player, status="Paused" if st == "Playing" else "Playing")
            self.update()
        self.worker.run(media.command, None, bus, what)
        QTimer.singleShot(300, self.fetch_media)

    # ------------------------------------------------------------------ volume from the panel
    def drag_to(self, level):
        self.level, self.muted = level, (self.muted and level == 0)
        self.update()
        with self.drag_lock:
            self.drag_target = level
            if self.drag_thread is not None and self.drag_thread.is_alive():
                return
            t = threading.Thread(target=self._drag_loop, daemon=True)
            self.drag_thread = t
        t.start()

    def _drag_loop(self):
        """Writes the newest wanted level; levels asked for while wpctl ran are coalesced."""
        while True:
            with self.drag_lock:
                level, self.drag_target = self.drag_target, None
                if level is None:
                    self.drag_thread = None
                    return
            try:
                audio.set_level(level)
            except Exception:
                pass

    def toggle_mute(self):
        self.muted = not self.muted
        self.update()
        self.worker.run(audio.set_mute, self.worker.volume, self.muted)

    def wheel_step(self, up):
        step = wire.settings()["step"]
        self.level = audio.next_level(self.level, step, up)
        if up:
            self.muted = False
        self.update()
        self.worker.run(audio.key, self.worker.volume, "up" if up else "down", step)

    # ------------------------------------------------------------------ mouse
    def hit(self, pos):
        if self.kind == "volume":
            if self.glyph_rect().contains(pos):
                return "glyph"
            if self.bar_rect().contains(pos):
                return "bar"
        for n, r in self.button_rects().items():
            if r.contains(pos):
                return n
        return ""

    def enterEvent(self, e):
        self.inside = True
        self.hide_timer.stop()
        if self.fade.state() == QVariantAnimation.State.Running:
            self.fade.stop()
            self._set_alpha(1.0)

    def leaveEvent(self, e):
        self.inside = False
        if not self.pressed:
            self.hover = ""
        self.update()
        self.arm()

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        if self.dragging:
            self.drag_to(self.level_at(pos.y()))
            return
        h = self.hit(pos)
        if h != self.hover:
            self.hover = h
            self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        pos = e.position().toPoint()
        self.pressed = self.hit(pos)
        if self.pressed == "bar":
            self.dragging = True
            self.hide_timer.stop()
            self.drag_to(self.level_at(pos.y()))
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        pos = e.position().toPoint()
        was, self.pressed = self.pressed, ""
        if self.dragging:
            self.dragging = False
            self.drag_to(self.level_at(pos.y()))
        elif was and was == self.hit(pos):
            if was == "glyph":
                self.toggle_mute()
            elif was in ("prev", "play", "next") and self.button_able(was):
                self.media_command({"prev": "Previous", "play": "PlayPause", "next": "Next"}[was])
        self.inside = self.rect().contains(pos)
        self.hover = self.hit(pos) if self.inside else ""
        self.update()
        self.arm()

    def wheelEvent(self, e):
        if self.kind != "volume":
            return
        d = e.angleDelta().y()
        if d:
            self.wheel_step(d > 0)

    # ------------------------------------------------------------------ painting
    def colours(self):
        return LOOK["light" if self.mode == "light" else "dark"]

    def paintEvent(self, e):
        p = QPainter(self)
        c = self.colours()
        if self.alpha < 1.0 and self.fade_how == "blend" and self.backdrop is not None:
            p.drawPixmap(0, 0, self.backdrop)
            p.setOpacity(self.alpha)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor(c["bg"]))
        p.fillRect(0, 0, w, 1, QColor(c["border"]))
        p.fillRect(0, h - 1, w, 1, QColor(c["border"]))
        p.fillRect(0, 0, 1, h, QColor(c["border"]))
        p.fillRect(w - 1, 0, 1, h, QColor(c["border"]))
        if self.kind == "text":
            self.paint_text(p, c)
        else:
            self.paint_column(p, c)
        if self.wide():
            self.paint_media(p, c)
        p.end()

    def paint_column(self, p, c):
        px = self.px
        col = px(COL_W)
        off = self.kind == "volume" and self.muted
        crisp.draw_text(p, QRect(0, px(12), col, px(26)), Qt.AlignmentFlag.AlignCenter,
                        str(self.level), c["text"], crisp.px_font(px(16)))
        # slider: track, accent fill from the bottom, thumb
        cx = col // 2
        tw = px(2)
        top, bottom = px(BAR_TOP), px(BAR_BOTTOM)
        fy = bottom - int(round((bottom - top) * max(0, min(100, self.level)) / 100.0))
        p.fillRect(cx - tw // 2, top, tw, fy - top, QColor(c["track"]))
        p.fillRect(cx - tw // 2, fy, tw, bottom - fy, QColor(c["off"] if off else c["fill"]))
        th, thw = px(THUMB_H), px(THUMB_W)
        thumb = c["thumb"]
        if self.kind == "volume":
            if self.pressed == "bar" or self.dragging:
                thumb = c["thumb_down"]
            elif self.hover == "bar":
                thumb = c["thumb_hover"]
        if off and thumb == c["thumb"]:
            thumb = c["off"]
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath()
        path.addRoundedRect(QRectF(cx - thw / 2.0, fy - th / 2.0, thw, th), th / 2.0, th / 2.0)
        p.fillPath(path, QColor(thumb))
        p.restore()
        # glyph (a button for the speaker)
        g = self.glyph_rect()
        if self.kind == "volume" and self.hover == "glyph":
            p.fillRect(g, QColor(c["down"] if self.pressed == "glyph" else c["hover"]))
        name = glyphs.speaker_name(self.level, self.muted) if self.kind == "volume" else "sun"
        glyphs.draw(p, name, g.center().x() + 0.5, g.center().y() + 0.5, px(GLYPH), c["text"])

    def paint_text(self, p, c):
        px = self.px
        t = self.text or {}
        h = self.height()
        x0 = px(16)
        if self.text_slot:
            a = px(TEXT_ICON)
            self.slot_drawn = draw_slot_icon(p, self.text_slot, x0 + a / 2.0, h / 2.0, a,
                                             px(TEXT_GLYPH), c["text"], self.M.s)
            x0 += a + px(12)
        elif self.text_icon is not None:
            a = px(TEXT_ICON)
            img = self.text_icon
            if (img.width(), img.height()) != (a, a):
                img = img.scaled(a, a, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
            p.drawImage(x0 + (a - img.width()) // 2, (h - img.height()) // 2, img)
            x0 += a + px(12)
        tw = max(10, self.width() - px(16) - x0)
        big, small = crisp.px_font(px(15)), crisp.px_font(px(12))
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        if t.get("sub"):
            crisp.draw_text(p, QRect(x0, px(14), tw, px(22)), left,
                            crisp.elide(t.get("title", ""), big, 1.0, tw), c["text"], big)
            crisp.draw_text(p, QRect(x0, px(39), tw, px(18)), left,
                            crisp.elide(t["sub"], small, 1.0, tw), c["dim"], small)
        else:
            crisp.draw_text(p, QRect(x0, 0, tw, h), left,
                            crisp.elide(t.get("title", ""), big, 1.0, tw), c["text"], big)

    def paint_media(self, p, c):
        px = self.px
        m = self.player
        x0 = px(COL_W) + px(12)
        right = self.width() - px(12)
        if self.art is not None:
            a = px(64)
            img = self.art.scaled(a, a, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                  Qt.TransformationMode.SmoothTransformation)
            sx, sy = (img.width() - a) // 2, (img.height() - a) // 2
            p.drawImage(QRect(right - a, px(12), a, a), img, QRect(sx, sy, a, a))
            right -= a + px(10)
        small, big = crisp.px_font(px(12)), crisp.px_font(px(15))
        tw = max(10, right - x0)
        crisp.draw_text(p, QRect(x0, px(10), tw, px(18)), Qt.AlignmentFlag.AlignLeft |
                        Qt.AlignmentFlag.AlignVCenter, crisp.elide(m.get("name", ""), small, 1.0, tw),
                        c["dim"], small)
        crisp.draw_text(p, QRect(x0, px(32), tw, px(22)), Qt.AlignmentFlag.AlignLeft |
                        Qt.AlignmentFlag.AlignVCenter, crisp.elide(m.get("title", ""), big, 1.0, tw),
                        c["text"], big)
        crisp.draw_text(p, QRect(x0, px(55), tw, px(18)), Qt.AlignmentFlag.AlignLeft |
                        Qt.AlignmentFlag.AlignVCenter, crisp.elide(m.get("artist", ""), small, 1.0, tw),
                        c["dim"], small)
        for n, r in self.button_rects().items():
            able = self.button_able(n)
            if able and self.hover == n:
                p.fillRect(r, QColor(c["down"] if self.pressed == n else c["hover"]))
            g = n
            if n == "play":
                g = "pause" if m.get("status") == "Playing" else "play"
            glyphs.draw(p, g, r.center().x() + 0.5, r.center().y() + 0.5, px(16),
                        c["text"] if able else c["off"])

    # ------------------------------------------------------------------ status
    def _backdrop_px(self):
        """#rrggbb of the backdrop picture's centre (tests check it was taken from the right
        place), None without one."""
        if self.backdrop is None or self.backdrop.isNull():
            return None
        im = self.backdrop.toImage()
        return im.pixelColor(im.width() // 2, im.height() // 2).name()

    def state(self):
        g = self.geometry()
        return {"visible": self.isVisible(), "kind": self.kind, "level": self.level,
                "muted": self.muted, "wide": self.wide(),
                "text": None if self.kind != "text" else dict(self.text or {},
                                                              icon_loaded=self.text_icon is not None,
                                                              slot=self.text_slot,
                                                              slot_drawn=self.slot_drawn,
                                                              ms=self.text_ms),
                "media_key": self.media_key,
                "media": None if not self.player else {k: self.player.get(k) for k in
                                                        ("name", "title", "artist", "status")},
                "geometry": [g.x(), g.y(), g.width(), g.height()], "alpha": round(self.alpha, 3),
                "fade": self.fade_how, "hovered": self.inside, "dragging": self.dragging,
                "watching_volume": self.sub is not None, "shows": self.shows,
                "taskbar_edge": self.bar_edge, "taskbar_watch": self.bar_watch is not None,
                "screen": self.place_screen, "backdrop_px": self._backdrop_px(),
                "scale": self.M.s, **theme.status_fields("shell")}


# ---------------------------------------------------------------------- daemon
def apply_setting(osd, key, value):
    config.merge_write(wire.config_file(), {key: value})
    if key == "enabled" and not value:
        osd.hide_now()
    elif key == "show_media" and not value and osd.player is not None:
        osd.player = None
        if osd.isVisible():
            osd.backdrop = None
            osd.place()
            osd.update()
    elif key == "position" and osd.isVisible():
        osd.backdrop = None
        osd.place()
    elif key == "timeout" and osd.isVisible():
        osd.arm()


def parse_show(text):
    """'volume 40 1' / 'media 40 1' / 'brightness 60' -> (kind, level, muted) or None. A media
    key shows the volume panel with the track (the classic media flyout)."""
    parts = text.split()
    try:
        if len(parts) == 3 and parts[0] in ("volume", "media"):     # media: a media key
            return parts[0], max(0, min(999, int(parts[1]))), parts[2] in ("1", "true", "muted")
        if len(parts) == 2 and parts[0] == "brightness":
            return "brightness", max(0, min(100, int(parts[1]))), False
    except ValueError:
        return None
    return None


def parse_text(text):
    """'{"title": ..., "sub": ..., "icon": ..., "ms": N}' (JSON on one line) -> dict or None."""
    try:
        d = json.loads(text)
    except ValueError:
        return None
    if not isinstance(d, dict) or not isinstance(d.get("title"), str) or not d["title"]:
        return None
    ms = d.get("ms")
    if ms is not None and not (isinstance(ms, int) and 200 <= ms <= 60000):
        return None
    return {"title": d["title"], "sub": str(d.get("sub") or ""), "icon": str(d.get("icon") or ""),
            "ms": ms}


def first_request(osd, first):
    if first.startswith("TEXT "):
        req = parse_text(first[5:])
        if req:
            osd.show_text(**req)
        return
    if first.startswith("KEY "):
        action = first[4:].strip()
        if action in ("up", "down", "mute"):
            osd.enqueue_key(action)
        return
    req = parse_show(first)
    if req:
        osd.show_kind(*req)


def main(first=None):
    from nfua_common import cli
    lock = instance.lock(APP)
    if lock is None:                       # another copy is starting: hand the request over
        line = (first if (first.startswith("TEXT ") or first.startswith("KEY ")) else "SHOW " + first) if first else instance.PING
        return 0 if instance.hand_over(wire.SOCK, line, wait=8) else 1
    wire.quit_old()                        # a panel of the old build: this one takes over
    s = scale.qt_scaling_off(APP)
    s = scale.app_scale(APP) or s or 1.0
    # P2-14: drop Qt XCB GL integration as well as qt6ct for this pure raster widget.
    with widgets.plain_platform_theme(drop_gl=True):
        app = QApplication(sys.argv[:1])
    from nfua_common.qt import crash
    crash.install(app, APP)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(APP)
    osd = Osd(s)

    def restyle(colours, mode):
        osd.mode = mode
        osd.update()
    follow = qmode.follow(app, restyle, which="shell", set_palette=False)

    def command(line, pid):
        r = cli.serve_hook(line, wire.KEYS, settings=wire.settings,
                           apply=lambda k, v: apply_setting(osd, k, v), state=osd.state)
        if r is not None:
            return r
        if line.startswith("KEY "):
            action = line[4:].strip()
            if action not in ("up", "down", "mute"):
                return "ERR bad KEY line"
            osd.enqueue_key(action)
            return "OK" if wire.settings()["enabled"] else "OFF"
        if line.startswith("SHOW "):
            req = parse_show(line[5:])
            if req is None:
                return "ERR bad SHOW line"
            osd.show_kind(*req)
            return "OK"
        if line.startswith("TEXT "):
            req = parse_text(line[5:])
            if req is None:
                return "ERR bad TEXT line"
            return "OK" if osd.show_text(**req) else "OFF"
        if line == "HIDE":
            osd.hide_now()
            return "OK"
        if line == "FADE":                 # tests: start the fade now
            osd.hide_timer.stop()
            osd.fade_out()
            return "OK"
        if line == "QUIT":
            return "OK", app.quit
        return None

    server = QtLineServer(wire.SOCK, command, parent=app)
    if not server.listen():
        print("nfua-osd: cannot listen on %s" % wire.SOCK, file=sys.stderr)
        return 1
    if first:
        QTimer.singleShot(0, lambda: first_request(osd, first))
    rc = app.exec()
    osd.hide_now()
    try:
        follow()
    except Exception:
        pass
    server.close()
    return leave.leave(rc)
