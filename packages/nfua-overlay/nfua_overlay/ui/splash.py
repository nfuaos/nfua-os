"""Non-focus-stealing, click-through in-game corner splash cards (2-3 s OSD notifications)."""
import ctypes
import os

from PyQt6.QtCore import QObject, QRect, Qt, QTimer
from PyQt6.QtGui import QGuiApplication, QPixmap
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .. import hotkeys, settings
from . import icons, look

SPLASH_DURATION_MS = 2500
SPLASH_KINDS = (
    "recording_started",
    "recording_saved",
    "replay_saved",
    "replay_on",
    "replay_off",
    "screenshot_saved",
    "mic_muted",
    "mic_live",
    "bench_started",
    "bench_saved",
)

_X11_LIBS = None


def _x11_shape_funcs():
    global _X11_LIBS
    if _X11_LIBS is not None:
        return _X11_LIBS
    try:
        x11 = ctypes.CDLL("libX11.so.6")
        xext = ctypes.CDLL("libXext.so.6")
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XFlush.argtypes = [ctypes.c_void_p]
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        xext.XShapeCombineRectangles.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
        ]
        _X11_LIBS = (x11, xext)
    except (OSError, AttributeError):
        _X11_LIBS = (None, None)
    return _X11_LIBS


def apply_x11_clickthrough(wid):
    """Set an empty XShape ShapeInput region so X11 routes all clicks straight through to the game."""
    if not wid or QGuiApplication.platformName() != "xcb" or not os.environ.get("DISPLAY"):
        return False
    x11, xext = _x11_shape_funcs()
    if not x11 or not xext:
        return False
    dpy = x11.XOpenDisplay(None)
    if not dpy:
        return False
    try:
        # ShapeInput = 2, ShapeSet = 0, Unsorted = 0
        xext.XShapeCombineRectangles(dpy, int(wid), 2, 0, 0, None, 0, 0, 0)
        x11.XFlush(dpy)
        return True
    finally:
        x11.XCloseDisplay(dpy)


def _length_text(seconds):
    sec = int(max(0, seconds or 0))
    if sec < 60:
        return "%d s" % sec
    return "%d min" % (sec // 60) if sec % 60 == 0 else "%d min %d s" % (sec // 60, sec % 60)


def _mmss(seconds):
    sec = int(max(0, seconds or 0))
    return "%d:%02d" % (sec // 60, sec % 60) if sec < 3600 else "%d:%02d:%02d" % (
        sec // 3600, sec // 60 % 60, sec % 60
    )


def splash_spec(kind, **kw):
    """Return {'kind', 'title', 'subtitle', 'tone', 'icon'} for a corner splash card."""
    s = kw.get("settings") or settings.load()
    key_rec = s.get("key_record") or ""
    key_mic = s.get("key_mic") or ""
    key_bench = s.get("key_bench") or ""
    game = kw.get("game") or ""
    filename = os.path.basename(kw["path"]) if kw.get("path") else (kw.get("filename") or "")
    secs = kw.get("seconds")

    if kind == "recording_started":
        bits = [b for b in (game, "%s to stop" % key_rec if key_rec else "") if b]
        return {"kind": kind, "title": "Recording started",
                "subtitle": " \u00b7 ".join(bits) or "Capturing video", "tone": "rec", "icon": "record"}
    if kind == "recording_saved":
        bits = [b for b in (_mmss(secs) if secs is not None else "", filename) if b]
        return {"kind": kind, "title": "Recording saved",
                "subtitle": " \u00b7 ".join(bits) or "Saved to clips folder", "tone": "good", "icon": "record"}
    if kind == "replay_saved":
        dur = "Last %s" % _length_text(secs) if secs else "Replay clip"
        bits = [b for b in (dur, filename) if b]
        return {"kind": kind, "title": "Instant Replay saved",
                "subtitle": " \u00b7 ".join(bits), "tone": "good", "icon": "replay"}
    if kind == "replay_on":
        if kw.get("waiting"):
            sub = "Armed \u00b7 starts when a game is in front"
        else:
            sub = "Keeping the last %s" % _length_text(secs or s.get("replay_seconds", 120))
        return {"kind": kind, "title": "Instant Replay ON", "subtitle": sub, "tone": "good", "icon": "replay"}
    if kind == "replay_off":
        return {"kind": kind, "title": "Instant Replay OFF",
                "subtitle": "Instant replay stopped", "tone": "muted", "icon": "replay"}
    if kind == "screenshot_saved":
        return {"kind": kind, "title": "Screenshot saved",
                "subtitle": filename or "Saved to Screenshots", "tone": "accent", "icon": "shot"}
    if kind == "mic_muted":
        sub = "Press %s to unmute" % key_mic if key_mic else "Microphone muted in clips"
        return {"kind": kind, "title": "Mic muted", "subtitle": sub, "tone": "warn", "icon": "mic_off"}
    if kind == "mic_live":
        return {"kind": kind, "title": "Mic live",
                "subtitle": "Microphone active in clips", "tone": "good", "icon": "mic"}
    if kind == "bench_started":
        label = kw.get("label") or ""
        bits = [b for b in (label, "%s to stop" % key_bench if key_bench else "") if b]
        return {"kind": kind, "title": "Benchmark started",
                "subtitle": " \u00b7 ".join(bits) or "Logging frame times", "tone": "accent", "icon": "hud"}
    if kind == "bench_saved":
        avg = kw.get("avg_fps")
        low1 = kw.get("low1_fps")
        if avg is not None and low1 is not None:
            sub = "%s avg \u00b7 1%% low %s" % (avg, low1)
        elif avg is not None:
            sub = "%s avg FPS" % avg
        else:
            sub = kw.get("subtitle") or "Run saved to Benchmarks"
        return {"kind": kind, "title": "Benchmark saved", "subtitle": sub, "tone": "good", "icon": "hud"}
    return {"kind": kind, "title": kw.get("title") or kind,
            "subtitle": kw.get("subtitle") or "", "tone": kw.get("tone") or "accent",
            "icon": kw.get("icon") or "replay"}


class SplashCard(QWidget):
    """Crisp, non-focus-stealing, click-through corner OSD splash card."""

    def __init__(self, lk):
        flags = (
            Qt.WindowType.X11BypassWindowManagerHint
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        super().__init__(None, flags)
        self.lk = lk
        self.setObjectName("splashOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.spec = {}
        self.x11_shaped = False

        px = lk.px
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.card = QFrame()
        self.card.setObjectName("splashCard")
        row = QHBoxLayout(self.card)
        row.setContentsMargins(px(10), px(8), px(14), px(8))
        row.setSpacing(px(10))

        self.stripe = QFrame()
        self.stripe.setObjectName("splashStripe")
        self.stripe.setFixedSize(max(3, px(3)), px(28))
        row.addWidget(self.stripe)

        self.icon_lab = QLabel()
        self.icon_lab.setFixedSize(px(20), px(20))
        self.icon_lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.icon_lab)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(px(1))
        self.title_lab = QLabel("")
        self.title_lab.setObjectName("splashTitle")
        self.title_lab.setFont(lk.font(12, bold=True))
        text_col.addWidget(self.title_lab)
        self.sub_lab = QLabel("")
        self.sub_lab.setObjectName("splashSub")
        self.sub_lab.setFont(lk.font(10))
        text_col.addWidget(self.sub_lab)
        row.addLayout(text_col)

        outer.addWidget(self.card)
        self.setMinimumWidth(px(220))
        self.setMaximumWidth(px(420))
        self.apply_style("accent")

    def _tone_colour(self, tone):
        c = look.C
        return {
            "rec": c.get("tile_rec_border", "#ff4d5e"),
            "good": c.get("good", "#38f2af"),
            "warn": c.get("warn", "#ff6b6b"),
            "muted": c.get("hint", "#8d9bb3"),
            "accent": c.get("accent", "#38bdf8"),
        }.get(tone, c.get("accent", "#38bdf8"))

    def apply_style(self, tone="accent"):
        px = self.lk.px
        c = look.C
        accent_col = self._tone_colour(tone)
        self.setStyleSheet("""
QWidget#splashOverlay { background: transparent; }
QFrame#splashCard {
    background: %s;
    border: %dpx solid %s;
    border-radius: %dpx;
}
QFrame#splashStripe {
    background: %s;
    border: none;
    border-radius: %dpx;
}
QLabel#splashTitle { color: %s; background: transparent; }
QLabel#splashSub { color: %s; background: transparent; }
""" % (
            c.get("panel", "#0f1520"),
            max(1, px(1)),
            c.get("panel_border", "#2a3548"),
            px(8),
            accent_col,
            max(1, px(1)),
            c.get("heading", "#f4f7fc"),
            c.get("hint", "#8d9bb3"),
        ))

    def set_spec(self, spec):
        self.spec = dict(spec)
        tone = spec.get("tone", "accent")
        self.apply_style(tone)
        self.title_lab.setText(spec.get("title", ""))
        sub = spec.get("subtitle", "")
        self.sub_lab.setText(sub)
        self.sub_lab.setVisible(bool(sub))
        col = self._tone_colour(tone)
        pm = icons.tile_pixmap(spec.get("icon", "replay"), self.lk.px(18), colour=col)
        if pm is not None and not pm.isNull():
            self.icon_lab.setPixmap(pm)
        else:
            self.icon_lab.setPixmap(QPixmap())
        self.adjustSize()

    def place(self, corner=None):
        s = settings.load()
        corner = corner or s.get("dot", "top-right")
        if corner == "off":
            corner = "top-right"
            below = self.lk.px(12)
        else:
            below = self.lk.px(44)
        scr_obj = QGuiApplication.primaryScreen()
        scr = scr_obj.geometry() if scr_obj else QRect(0, 0, 1920, 1080)
        m = self.lk.px(12)
        self.adjustSize()
        w, h = self.width(), self.height()
        x = scr.x() + m if "left" in corner else scr.right() - w - m + 1
        y = scr.bottom() - below - h + 1 if "bottom" in corner else scr.y() + below
        self.move(x, y)

    def _refresh_shape(self):
        wid = int(self.winId()) if self.winId() else 0
        self.x11_shaped = apply_x11_clickthrough(wid)

    def showEvent(self, ev):
        super().showEvent(ev)
        self._refresh_shape()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.isVisible():
            self._refresh_shape()


class SplashManager(QObject):
    """Owns the single corner SplashCard, handles auto-dismissal and helper coordination."""

    def __init__(self, lk, parent=None):
        super().__init__(parent)
        self.lk = lk
        self.card = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide_now)

    def _write_flag(self, active):
        flag = hotkeys.splash_flag()
        try:
            if active:
                os.makedirs(os.path.dirname(flag), mode=0o700, exist_ok=True)
                with open(flag, "w") as f:
                    f.write(str(os.getpid()))
            else:
                os.unlink(flag)
        except OSError:
            pass

    def show_event(self, kind, duration_ms=SPLASH_DURATION_MS, **kw):
        spec = splash_spec(kind, **kw)
        if self.card is None:
            self.card = SplashCard(self.lk)
        self.card.set_spec(spec)
        self.card.place(kw.get("corner"))
        self._write_flag(True)
        self.card.show()
        self.card.raise_()
        self.card._refresh_shape()
        self.timer.start(int(duration_ms))
        return spec

    def hide_now(self):
        self.timer.stop()
        if self.card is not None:
            self.card.hide()
        self._write_flag(False)

    def restyle(self):
        if self.card is not None and self.card.spec:
            self.card.set_spec(self.card.spec)

    def state(self):
        if self.card is None:
            return {"visible": False, "kind": None, "title": "", "subtitle": "", "x11_shaped": False, "geometry": []}
        return {
            "visible": bool(self.card.isVisible()),
            "kind": self.card.spec.get("kind"),
            "title": self.card.spec.get("title", ""),
            "subtitle": self.card.spec.get("subtitle", ""),
            "x11_shaped": bool(self.card.x11_shaped),
            "geometry": [self.card.x(), self.card.y(), self.card.width(), self.card.height()],
        }
