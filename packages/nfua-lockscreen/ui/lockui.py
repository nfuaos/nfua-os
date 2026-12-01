#!/usr/bin/env python3
"""Lock screen: the look (lock view, slide-up, sign-in view, power menu, Other user).

This file is ONLY the picture. It never grabs input, never sees a password and cannot unlock:
- as xsecurelock's saver module (`saver_nfua` runs `lockui.py --saver`) it draws into the window
  xsecurelock gives it and learns what to show from auth_nfua over a unix socket ("dots 5",
  "wrong", ...); it may only answer "submit", "cancel", "ok". Clicks are read with XQueryPointer
  because xsecurelock holds the pointer grab, and the arrow cursor is drawn here.
- `--preview`: an ordinary window with the same views, no grab, no PAM (Settings' Preview button).
- `--demo STATE --shot FILE`: pictures for the README (hidden screens only).
"""
import argparse
import datetime
import os
import pwd
import random
import select
import signal
import socket
import stat
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import lockscreen as L  # noqa: E402
from lockscreen import APP, locker, settings as S  # noqa: E402


_UI_FAMILY = []


def ui_family():
    """The shell's interface font (the library's "ui" role), looked up once."""
    if not _UI_FAMILY:
        try:
            from nfua_common import fonts
            _UI_FAMILY.append(fonts.family("ui") or "sans-serif")
        except Exception:  # noqa: BLE001  (a missing roles file never stops the lock screen)
            _UI_FAMILY.append("sans-serif")
    return _UI_FAMILY[0]


def _font_config(smooth):
    """Lock-screen text is smooth (big thin digits break up in hard pixels).
    Own fontconfig file: everything the system has, then antialias / hinting assigned."""
    cache = S.cache_dir()
    path = os.path.join(cache, "fonts-%s.conf" % ("smooth" if smooth else "hard"))
    text = ("<?xml version='1.0'?>\n<!DOCTYPE fontconfig SYSTEM 'fonts.dtd'>\n<fontconfig>\n"
            "  <include ignore_missing='yes'>/etc/fonts/fonts.conf</include>\n"
            "  <match target='font'>\n"
            "    <edit name='antialias' mode='assign'><bool>%s</bool></edit>\n"
            "    <edit name='hinting' mode='assign'><bool>true</bool></edit>\n"
            "    <edit name='hintstyle' mode='assign'><const>hintslight</const></edit>\n"
            "    <edit name='rgba' mode='assign'><const>none</const></edit>\n"
            "  </match>\n</fontconfig>\n" % ("true" if smooth else "false"))
    try:
        if open(path).read() == text:
            return path
    except OSError:
        pass
    with open(path + ".tmp", "w") as f:
        f.write(text)
    os.replace(path + ".tmp", path)
    return path


def _early_setup(argv):
    cfg = S.load()
    smooth = cfg["smooth_text"] and "--hard-pixel" not in argv
    os.environ["FONTCONFIG_FILE"] = _font_config(smooth)
    from nfua_common import scale
    scale.qt_scaling_off(APP)                 # model B: we draw in device pixels, factor below
    return scale.app_scale(APP) or 1.0


if __name__ == "__main__":
    SCALE = _early_setup(sys.argv)
else:
    SCALE = 1.0

from PyQt6.QtCore import (QEasingCurve, QEvent, QFileSystemWatcher, QObject, QPointF, QRectF,  # noqa: E402
                          QSocketNotifier, Qt, QTimer, QVariantAnimation, pyqtSignal)
from PyQt6.QtGui import (QColor, QFont, QFontMetricsF, QGuiApplication, QImage, QImageReader,  # noqa: E402
                         QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
                         QWindow)
from PyQt6.QtWidgets import (QApplication, QGraphicsBlurEffect, QGraphicsPixmapItem,  # noqa: E402
                             QGraphicsScene, QWidget)

WHITE = QColor(255, 255, 255)
WRONG_TEXT = "The password is incorrect. Try again."
PICTURE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp")


# ---------------------------------------------------------------- pictures
def default_picture(w, h):
    """Own default picture: deep blue, light beams from a bright point. Drawn here (no
    third-party image is shipped)."""
    import math
    img = QImage(w, h, QImage.Format.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(0, 0, w, h)
    g.setColorAt(0.0, QColor("#020b1f"))
    g.setColorAt(0.55, QColor("#03215a"))
    g.setColorAt(1.0, QColor("#010a1c"))
    p.fillRect(0, 0, w, h, g)
    cx, cy = w * 0.58, h * 0.42
    for ang, spread, alpha in [(-28, 7, 70), (-12, 5, 90), (4, 6, 80), (19, 4, 60), (33, 6, 45), (-40, 4, 40)]:
        path = QPainterPath(QPointF(cx, cy))
        r = max(w, h) * 1.4
        a1, a2 = math.radians(180 + ang - spread), math.radians(180 + ang + spread)
        path.lineTo(cx + r * math.cos(a1), cy + r * math.sin(a1) * 0.55)
        path.lineTo(cx + r * math.cos(a2), cy + r * math.sin(a2) * 0.55)
        path.closeSubpath()
        lg = QRadialGradient(cx, cy, w * 0.75)
        lg.setColorAt(0.0, QColor(120, 190, 255, alpha + 60))
        lg.setColorAt(0.35, QColor(40, 120, 230, alpha))
        lg.setColorAt(1.0, QColor(10, 40, 120, 0))
        p.fillPath(path, lg)
    glow = QRadialGradient(cx, cy, h * 0.30)
    glow.setColorAt(0.0, QColor(210, 235, 255, 230))
    glow.setColorAt(0.08, QColor(120, 190, 255, 160))
    glow.setColorAt(1.0, QColor(20, 70, 180, 0))
    p.fillRect(0, 0, w, h, glow)
    p.end()
    return img


def slideshow_files(folder):
    try:
        names = sorted(n for n in os.listdir(os.path.expanduser(folder)) if n.lower().endswith(PICTURE_EXT))
    except OSError:
        return []
    return [os.path.join(os.path.expanduser(folder), n) for n in names]


def wallpaper_file():
    """The desktop's picture (the Desktop app's setting), or None."""
    import json
    for path in desktop_config_files():
        try:
            with open(path) as f:
                img = (json.load(f).get("wallpaper") or {}).get("image") or ""
            return img if img and os.path.isfile(img) else None
        except FileNotFoundError:
            continue
        except (OSError, ValueError, AttributeError):
            return None
    return None


def desktop_config_files():
    """The Desktop app's config file: its new folder, then its old ones (until it moves)."""
    out = []
    try:
        from nfua_common import apps, config, paths
        out.append(paths.config_dir("desktop", "config.json"))
        out += [os.path.join(config.config_home(), n, "config.json") for n in apps.names("nfua-desktop", "folder")[1:]]
    except Exception:  # noqa: BLE001  (never stop the lock screen over a picture)
        pass
    return out


def picture_for(cfg, now=None):
    """The picture file the settings ask for now, or None (= built-in blue)."""
    kind = cfg["background"]
    if kind == "picture":
        p = os.path.expanduser(cfg["picture"])
        return p if os.path.isfile(p) else None
    if kind == "wallpaper":
        return wallpaper_file()
    if kind == "slideshow":
        files = slideshow_files(cfg["slideshow_folder"])
        if not files:
            return None
        slot = int((now or time.time()) // (60 * cfg["slideshow_minutes"]))
        return random.Random(slot).choice(files)
    return None


def load_picture(path, w, h):
    img = QImage(path) if path else QImage()
    if img.isNull():
        cache = os.path.join(S.cache_dir(), "default-%dx%d.png" % (w, h))
        img = QImage(cache)
        if img.isNull():
            img = default_picture(w, h)
            try:
                os.makedirs(os.path.dirname(cache), exist_ok=True)
                img.save(cache)
            except OSError:
                pass
    s = max(w / img.width(), h / img.height())          # fill the screen, centred crop
    img = img.scaled(max(1, round(img.width() * s)), max(1, round(img.height() * s)),
                     Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return img.copy((img.width() - w) // 2, (img.height() - h) // 2, w, h).convertToFormat(
        QImage.Format.Format_RGB32)


def acrylic(img, radius_px):
    """Sign-in background: heavy blur + slight dim. Blurred at 1/8 size."""
    w, h = img.width(), img.height()
    small = img.scaled(max(1, w // 8), max(1, h // 8), Qt.AspectRatioMode.IgnoreAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(QPixmap.fromImage(small))
    eff = QGraphicsBlurEffect()
    eff.setBlurRadius(radius_px / 8)
    eff.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
    item.setGraphicsEffect(eff)
    scene.addItem(item)
    out = QImage(small.size(), QImage.Format.Format_RGB32)
    out.fill(Qt.GlobalColor.black)
    p = QPainter(out)
    scene.render(p, QRectF(out.rect()), QRectF(small.rect()))
    p.end()
    mid = out.scaled(max(1, w // 2), max(1, h // 2), Qt.AspectRatioMode.IgnoreAspectRatio,
                     Qt.TransformationMode.SmoothTransformation)
    big = mid.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    p = QPainter(big)
    p.fillRect(big.rect(), QColor(0, 0, 0, 56))
    p.end()
    return big


def plain_signin(w, h):
    """Sign-in background when "show the picture on the sign-in screen" is off: the accent colour."""
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor("#0063b1"))
    return img


def user_name():
    pw = pwd.getpwuid(os.getuid())
    full = (pw.pw_gecos or "").split(",")[0].strip()
    return full or pw.pw_name


def _tactical_octagon(cx, cy, half, chamfer):
    """Symmetric chamfered tactical octagon path centered at (cx, cy)."""
    ch = min(half * 0.85, max(0.0, chamfer))
    pts = [
        QPointF(cx - half + ch, cy - half),
        QPointF(cx + half - ch, cy - half),
        QPointF(cx + half, cy - half + ch),
        QPointF(cx + half, cy + half - ch),
        QPointF(cx + half - ch, cy + half),
        QPointF(cx - half + ch, cy + half),
        QPointF(cx - half, cy + half - ch),
        QPointF(cx - half, cy - half + ch),
    ]
    path = QPainterPath(pts[0])
    for pt in pts[1:]:
        path.lineTo(pt)
    path.closeSubpath()
    return path


def _default_avatar(p, size):
    """Beveled tactical octagon frame with metallic/accent rim glow and geometric visor silhouette."""
    s = float(size)
    cx = cy = s * 0.5
    outer_half = s * 0.455
    outer_ch = outer_half * 0.36
    inner_half = s * 0.402
    inner_ch = inner_half * 0.36

    for expand, alpha in ((s * 0.032, 26), (s * 0.018, 52)):
        glow_path = _tactical_octagon(cx, cy, outer_half + expand, (outer_half + expand) * 0.36)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(72, 184, 255, alpha), max(1.2, s * 0.022),
                      Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin))
        p.drawPath(glow_path)

    outer = _tactical_octagon(cx, cy, outer_half, outer_ch)
    bg = QLinearGradient(cx, cy - outer_half, cx, cy + outer_half)
    bg.setColorAt(0.0, QColor("#253344"))
    bg.setColorAt(0.52, QColor("#17212e"))
    bg.setColorAt(1.0, QColor("#0e151f"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(bg)
    p.drawPath(outer)

    p.save()
    p.setClipPath(outer)
    ambient = QRadialGradient(cx, cy - s * 0.14, outer_half * 1.15)
    ambient.setColorAt(0.0, QColor(96, 178, 245, 42))
    ambient.setColorAt(1.0, QColor(16, 26, 40, 0))
    p.fillRect(QRectF(0, 0, s, s), ambient)

    inner = _tactical_octagon(cx, cy, inner_half, inner_ch)
    p.setClipPath(inner)

    shoulders = QPainterPath(QPointF(cx - s * 0.35, cy + s * 0.44))
    shoulders.lineTo(QPointF(cx - s * 0.32, cy + s * 0.25))
    shoulders.lineTo(QPointF(cx - s * 0.19, cy + s * 0.145))
    shoulders.lineTo(QPointF(cx - s * 0.085, cy + s * 0.145))
    shoulders.lineTo(QPointF(cx, cy + s * 0.195))
    shoulders.lineTo(QPointF(cx + s * 0.085, cy + s * 0.145))
    shoulders.lineTo(QPointF(cx + s * 0.19, cy + s * 0.145))
    shoulders.lineTo(QPointF(cx + s * 0.32, cy + s * 0.25))
    shoulders.lineTo(QPointF(cx + s * 0.35, cy + s * 0.44))
    shoulders.closeSubpath()
    sh_grad = QLinearGradient(cx, cy + s * 0.14, cx, cy + s * 0.44)
    sh_grad.setColorAt(0.0, QColor("#dce8f5"))
    sh_grad.setColorAt(1.0, QColor("#8ea7bf"))
    p.setBrush(sh_grad)
    p.setPen(QPen(QColor(255, 255, 255, 130), max(0.8, s * 0.008)))
    p.drawPath(shoulders)

    helm = QPainterPath(QPointF(cx - s * 0.085, cy - s * 0.27))
    helm.lineTo(QPointF(cx + s * 0.085, cy - s * 0.27))
    helm.lineTo(QPointF(cx + s * 0.168, cy - s * 0.185))
    helm.lineTo(QPointF(cx + s * 0.168, cy - s * 0.025))
    helm.lineTo(QPointF(cx + s * 0.095, cy + s * 0.095))
    helm.lineTo(QPointF(cx, cy + s * 0.118))
    helm.lineTo(QPointF(cx - s * 0.095, cy + s * 0.095))
    helm.lineTo(QPointF(cx - s * 0.168, cy - s * 0.025))
    helm.lineTo(QPointF(cx - s * 0.168, cy - s * 0.185))
    helm.closeSubpath()
    helm_grad = QLinearGradient(cx, cy - s * 0.27, cx, cy + s * 0.12)
    helm_grad.setColorAt(0.0, QColor("#f0f6fc"))
    helm_grad.setColorAt(1.0, QColor("#b3c8de"))
    p.setBrush(helm_grad)
    p.setPen(QPen(QColor(255, 255, 255, 170), max(0.8, s * 0.008)))
    p.drawPath(helm)

    visor_shell = QPainterPath(QPointF(cx - s * 0.145, cy - s * 0.145))
    visor_shell.lineTo(QPointF(cx - s * 0.035, cy - s * 0.122))
    visor_shell.lineTo(QPointF(cx + s * 0.035, cy - s * 0.122))
    visor_shell.lineTo(QPointF(cx + s * 0.145, cy - s * 0.145))
    visor_shell.lineTo(QPointF(cx + s * 0.145, cy - s * 0.055))
    visor_shell.lineTo(QPointF(cx + s * 0.045, cy - s * 0.032))
    visor_shell.lineTo(QPointF(cx - s * 0.045, cy - s * 0.032))
    visor_shell.lineTo(QPointF(cx - s * 0.145, cy - s * 0.055))
    visor_shell.closeSubpath()
    p.setBrush(QColor("#101a26"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawPath(visor_shell)

    visor_core = QPainterPath(QPointF(cx - s * 0.126, cy - s * 0.122))
    visor_core.lineTo(QPointF(cx - s * 0.032, cy - s * 0.104))
    visor_core.lineTo(QPointF(cx + s * 0.032, cy - s * 0.104))
    visor_core.lineTo(QPointF(cx + s * 0.126, cy - s * 0.122))
    visor_core.lineTo(QPointF(cx + s * 0.120, cy - s * 0.072))
    visor_core.lineTo(QPointF(cx + s * 0.038, cy - s * 0.055))
    visor_core.lineTo(QPointF(cx - s * 0.038, cy - s * 0.055))
    visor_core.lineTo(QPointF(cx - s * 0.120, cy - s * 0.072))
    visor_core.closeSubpath()
    v_grad = QLinearGradient(cx - s * 0.13, cy, cx + s * 0.13, cy)
    v_grad.setColorAt(0.0, QColor("#38b6ff"))
    v_grad.setColorAt(0.5, QColor("#a8ecff"))
    v_grad.setColorAt(1.0, QColor("#38b6ff"))
    p.setBrush(v_grad)
    p.drawPath(visor_core)
    p.restore()

    bevel_grad = QLinearGradient(cx - outer_half, cy - outer_half, cx + outer_half, cy + outer_half)
    bevel_grad.setColorAt(0.0, QColor("#d4e6f7"))
    bevel_grad.setColorAt(0.45, QColor("#7491ad"))
    bevel_grad.setColorAt(1.0, QColor("#304357"))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(bevel_grad, max(1.4, s * 0.028),
                  Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin))
    p.drawPath(_tactical_octagon(cx, cy, outer_half - s * 0.012, (outer_half - s * 0.012) * 0.36))

    p.setPen(QPen(QColor(84, 194, 255, 200), max(1.0, s * 0.012),
                  Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin))
    p.drawPath(_tactical_octagon(cx, cy, inner_half + s * 0.004, (inner_half + s * 0.004) * 0.36))


DEFAULT_AVATAR_PATHS = (
    "/usr/share/nfua/avatars/nfua-default-avatar.png",
    "/usr/share/pixmaps/nfua-default-avatar.png",
    os.path.join(os.path.dirname(ROOT), "nfua-backgrounds", "avatars", "default", "nfua-default-avatar.png"),
    os.path.join(os.path.dirname(os.path.dirname(ROOT)), "nfua-backgrounds", "avatars", "default",
                 "nfua-default-avatar.png"),
)


AVATAR_MAX_BYTES = 4 * 1024 * 1024
AVATAR_MAX_DIM = 4096
AVATAR_SCALED_MAX = 2048
AVATAR_FORMATS = (b"png", b"jpeg", b"jpg")


def _load_face_image(path):
    """Load configured avatar PATH, else first valid shipped M-144 default avatar, else null QImage."""
    candidates = []
    if path:
        candidates.append(os.path.expanduser(path))
    candidates.extend(p for p in DEFAULT_AVATAR_PATHS if p)
    for candidate in candidates:
        if not os.path.isfile(candidate):
            continue
        try:
            st = os.stat(candidate)
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode) or not (0 < st.st_size <= AVATAR_MAX_BYTES):
            continue
        reader = QImageReader(candidate)
        reader.setDecideFormatFromContent(True)
        if bytes(reader.format()).lower() not in AVATAR_FORMATS:
            continue
        sz = reader.size()
        if sz.isValid():
            w, h = sz.width(), sz.height()
            if w <= 0 or h <= 0 or w > AVATAR_MAX_DIM or h > AVATAR_MAX_DIM:
                continue
            if w > AVATAR_SCALED_MAX or h > AVATAR_SCALED_MAX:
                reader.setScaledSize(sz.scaled(AVATAR_SCALED_MAX, AVATAR_SCALED_MAX,
                                               Qt.AspectRatioMode.KeepAspectRatio))
        img = reader.read()
        if not img.isNull() and img.width() <= AVATAR_MAX_DIM and img.height() <= AVATAR_MAX_DIM:
            return img
    return QImage()


def user_picture(path, size):
    """User picture (round crop from PATH or shipped default avatar, else beveled tactical avatar)."""
    size = max(1, int(size))
    out = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    face = _load_face_image(path)
    if not face.isNull():
        clip = QPainterPath()
        clip.addEllipse(QRectF(0, 0, size, size))
        p.setClipPath(clip)
        s = max(size / face.width(), size / face.height())
        fw, fh = face.width() * s, face.height() * s
        p.drawImage(QRectF((size - fw) / 2, (size - fh) / 2, fw, fh), face)
    else:
        _default_avatar(p, size)
    p.end()
    return out


def network_up():
    try:
        for n in os.listdir("/sys/class/net"):
            if n == "lo":
                continue
            try:
                if open("/sys/class/net/%s/operstate" % n).read().strip() in ("up", "unknown") and \
                        open("/sys/class/net/%s/carrier" % n).read().strip() == "1":
                    return True
            except OSError:
                continue
    except OSError:
        pass
    return False


def log(text):
    print("lockui: " + text, file=sys.stderr, flush=True)


def active_vt():
    try:
        with open(os.environ.get("NFUA_LOCK_TEST_ACTIVE_VT") or "/sys/class/tty/tty0/active") as f:
            return f.read().strip()
    except OSError:
        return ""


def can_suspend():
    v = L.env("CANSUSPEND")
    if v:
        return v == "yes"
    try:
        out = subprocess.run(["gdbus", "call", "--system", "--dest", "org.freedesktop.login1",
                              "--object-path", "/org/freedesktop/login1", "--method",
                              "org.freedesktop.login1.Manager.CanSuspend"],
                             capture_output=True, text=True, timeout=1.5).stdout
        return "'yes'" in out
    except (OSError, subprocess.SubprocessError):
        return False


# ---------------------------------------------------------------- wall-clock minutes
class MinuteClock(QObject):
    """`timeout` at every wall-clock minute (the clock shows minutes), instead of a 1 s timer.
    A CLOCK_REALTIME timerfd with an absolute deadline: it also fires at once after a suspend that
    slept past the minute (a monotonic timer would not count the sleep), and when the clock is set
    (TFD_TIMER_CANCEL_ON_SET). Without timerfd: the old 1 s timer."""
    timeout = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fd, self.n, self.timer = -1, None, None
        try:
            self.fd = os.timerfd_create(time.CLOCK_REALTIME, flags=os.TFD_NONBLOCK | os.TFD_CLOEXEC)
        except (AttributeError, OSError):
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.timeout.emit)

    def arm(self):
        nxt = (int(time.time()) // 60 + 1) * 60 + 0.02
        os.timerfd_settime(self.fd, flags=os.TFD_TIMER_ABSTIME | os.TFD_TIMER_CANCEL_ON_SET,
                           initial=nxt, interval=0.0)

    def start(self):
        if self.timer is not None:
            self.timer.start(1000)
            return
        self.arm()
        if self.n is None:
            self.n = QSocketNotifier(self.fd, QSocketNotifier.Type.Read, self)
            self.n.activated.connect(self._ready)
        self.n.setEnabled(True)

    def stop(self):
        if self.timer is not None:
            self.timer.stop()
        elif self.n is not None:
            self.n.setEnabled(False)
            os.timerfd_settime(self.fd, initial=0.0)

    def _ready(self, *_):
        try:
            os.read(self.fd, 8)
        except OSError:                       # ECANCELED: the clock was set; EAGAIN: nothing
            pass
        self.arm()
        self.timeout.emit()


# ---------------------------------------------------------------- the view
class LockView(QWidget):
    """Draws everything itself, in device pixels of a virtual screen W x H (= its own size,
    except in the preview, which scales the whole screen into its window)."""
    poked = pyqtSignal()               # a worker thread changed power_failed / note (poke())

    def __init__(self, s, cfg, virtual=None, software_cursor=False):
        super().__init__()
        self.s = s
        self.cfg = dict(cfg)
        self.virtual = virtual
        self.software_cursor = software_cursor
        self.state = "lock"            # lock | signin | busy | wrong | welcome | bye
        self.bye_text = ""
        self.secondary = False         # another monitor's picture: no clock, no controls (saver: not the
                                       # instance on the primary monitor; the greeter sets it too)
        self.info = ""                 # lines under the password box: PAM info / error messages
                                       # (a lockout), or why Shut down / Restart did not happen
        self.info_until = 0.0          # monotonic end of `info`; 0 = until the next attempt clears it
        self.power_failed = ""         # set by the power watcher thread, shown by the GUI thread
        self.wrong_text = ""           # PAM's own words for a failed attempt (a lockout) instead of
                                       # "The password is incorrect. Try again."
        self.note = ""                 # short note over the user list ("Couldn't open ...")
        self.note_until = 0.0
        self.slide = 0.0               # 0 = lock view down, 1 = up (sign-in visible)
        self.dots = 0
        self.caps = False
        self.layout = "ENG"
        self.power_menu = False
        self.sleep_ok = False
        self.net_up = True
        self.hover = None
        self.pressed = None
        self.cursor_pos = None
        self.now = None
        self.rects = {}
        self._layers = None
        self._picture_path = None
        self._t_slide = None
        self.anim = QVariantAnimation(self)
        self.anim.valueChanged.connect(self._slide_step)
        self.anim.finished.connect(self._slide_done)
        self.frames = 0
        self.slide_stats = None                 # (frames, ms) of the last slide-up, for tests
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.clock = MinuteClock(self)
        self.clock.timeout.connect(self._tick)
        self.clock.start()
        self._minute = None

    def poke(self):
        """From a worker thread: the GUI thread looks at power_failed / note now (queued signal)."""
        self.poked.emit()

    # ------------------------------------------------------------ model
    @property
    def W(self):
        return self.virtual[0] if self.virtual else self.width()

    @property
    def H(self):
        return self.virtual[1] if self.virtual else self.height()

    def px(self, v):
        return v * self.s

    def font(self, size, weight=QFont.Weight.Normal):
        f = QFont(ui_family())
        f.setPixelSize(round(self.px(size)))
        f.setWeight(weight)
        f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        return f

    def set_cfg(self, cfg):
        old, self.cfg = self.cfg, dict(cfg)
        if any(old.get(k) != cfg.get(k) for k in ("background", "picture", "slideshow_folder",
                                                  "slideshow_minutes", "signin_picture", "user_picture")):
            self._layers = None
        self.update()

    def _tick(self):
        now = datetime.datetime.now()
        key = now.strftime("%Y%m%d%H%M")
        if key != self._minute:
            self._minute = key
            self.net_up = network_up()
            if self.cfg["background"] in ("slideshow", "wallpaper") and \
                    picture_for(self.cfg) != self._picture_path:
                self._layers = None
            self.update()

    def layers(self):
        size = (self.W, self.H)
        if self._layers is None or self._layers["size"] != size:
            self._picture_path = picture_for(self.cfg)
            pic = load_picture(self._picture_path, *size)
            back = acrylic(pic, self.px(60)) if self.cfg["signin_picture"] else plain_signin(*size)
            self._layers = {"picture": pic, "signin": back, "size": size,
                            "avatar": user_picture(self.cfg["user_picture"], round(self.px(192))),
                            "small": user_picture(self.cfg["user_picture"], round(self.px(48))),
                            "other": user_picture("", round(self.px(48)))}
        return self._layers

    def slide_to(self, target):
        self.anim.stop()
        if abs(self.slide - target) < 1e-3:
            return
        self.anim.setStartValue(float(self.slide))
        self.anim.setEndValue(float(target))
        self.anim.setDuration(300 if target > self.slide else 220)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.frames, self._t_slide = 0, time.monotonic()
        self.anim.start()

    def _slide_step(self, v):
        self.slide = float(v)
        self.update()

    def _slide_done(self):
        if self.slide >= 1.0 and self._t_slide:
            self.slide_stats = (self.frames, round((time.monotonic() - self._t_slide) * 1000))

    def to_lock(self):
        self.state, self.dots, self.power_menu, self.hover = "lock", 0, False, None
        self.slide_to(0.0)

    def to_signin(self):
        if self.state in ("lock", "welcome", "bye"):
            self.state = "signin"
        self.slide_to(1.0)

    # ------------------------------------------------------------ painting
    def paintEvent(self, ev):
        L = self.layers()
        p = QPainter(self)
        if self.virtual:
            p.scale(self.width() / self.W, self.height() / self.H)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        self.rects = {}
        self.frames += 1
        e = self.slide
        if e > 0.0:
            p.drawImage(0, 0, L["signin"])
            p.save()
            p.setOpacity(min(1.0, e * 1.3))
            self.paint_signin(p)
            p.restore()
        if e < 1.0:
            p.save()
            p.translate(0, -round(e * self.H))
            p.drawImage(0, 0, L["picture"])
            self.paint_lock_text(p)
            p.restore()
        if self.software_cursor and self.cursor_pos is not None and e > 0.0:
            self.paint_cursor(p, self.cursor_pos)
        p.end()

    def shadow_text(self, p, x, y, text, font):
        p.setFont(font)
        p.setPen(QColor(0, 0, 0, 70))
        for dx, dy in ((0, 1), (1, 1), (0, 2)):
            p.drawText(QPointF(x + self.px(dx * .5), y + self.px(dy * .5)), text)
        p.setPen(WHITE)
        p.drawText(QPointF(x, y), text)

    def paint_lock_text(self, p):
        if self.secondary:
            return
        now = self.now or datetime.datetime.now()
        h, w = self.H, self.W
        left = self.px(48)
        tf = self.font(120, QFont.Weight.Light)
        df = self.font(40, QFont.Weight.Light)
        date_base = h - self.px(98)
        if self.cfg["clock_24h"]:
            t = now.strftime("%H:%M")
        else:
            t = "%d:%02d" % ((now.hour % 12) or 12, now.minute)
        if self.cfg["show_date"]:
            time_base = date_base - QFontMetricsF(df).ascent() - self.px(12)
            self.shadow_text(p, left + self.px(4), date_base, now.strftime("%A, %B ") + str(now.day), df)
        else:
            time_base = date_base
        self.shadow_text(p, left, time_base, t, tf)
        if not self.cfg["clock_24h"]:
            x = left + QFontMetricsF(tf).horizontalAdvance(t) + self.px(10)
            self.shadow_text(p, x, time_base, "PM" if now.hour >= 12 else "AM", self.font(40, QFont.Weight.Light))
        if self.cfg["show_network"]:
            self.paint_network(p, QRectF(w - self.px(24 + 48), h - self.px(24 + 48), self.px(48), self.px(48)))

    def paint_network(self, p, box):
        """Ethernet glyph; crossed when no network is up."""
        s = self.px(1)
        c = box.center()
        pen = QPen(WHITE, max(1.0, round(s)))
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        p.save()
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        r = QRectF(c.x() - 9 * s, c.y() - 8 * s, 18 * s, 12 * s)
        p.drawRect(r)
        p.drawLine(QPointF(c.x(), r.bottom()), QPointF(c.x(), r.bottom() + 4 * s))
        p.drawLine(QPointF(c.x() - 5 * s, r.bottom() + 4 * s), QPointF(c.x() + 5 * s, r.bottom() + 4 * s))
        if not self.net_up:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(QPen(WHITE, round(1.4 * s)))
            q = QPointF(c.x() + 9 * s, c.y() + 7 * s)
            p.drawLine(q + QPointF(-3 * s, -3 * s), q + QPointF(3 * s, 3 * s))
            p.drawLine(q + QPointF(-3 * s, 3 * s), q + QPointF(3 * s, -3 * s))
        p.restore()

    def paint_power(self, p, box):
        s = self.px(1)
        c = box.center()
        p.save()
        pen = QPen(WHITE, round(1.4 * s))
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        r = QRectF(c.x() - 8 * s, c.y() - 7 * s, 16 * s, 16 * s)
        p.drawArc(r, 60 * 16, -300 * 16)
        p.drawLine(QPointF(c.x(), c.y() - 10 * s), QPointF(c.x(), c.y() - 1 * s))
        p.restore()

    def hover_box(self, p, box, name):
        if self.hover == name:
            p.fillRect(box, QColor(255, 255, 255, 60 if self.pressed == name else 40))

    def paint_signin(self, p):
        if self.secondary:
            return
        L = self.layers()
        w, h = self.W, self.H
        cx = w / 2
        av = L["avatar"]
        top = h / 2 - self.px(192 + 24 + 52 + 32 + 32) / 2 - self.px(24)
        p.drawImage(QPointF(cx - av.width() / 2, top), av)
        p.setFont(self.font(40, QFont.Weight.Light))
        p.setPen(WHITE)
        name_top = top + av.height() + self.px(18)
        p.drawText(QRectF(0, name_top, w, self.px(56)), Qt.AlignmentFlag.AlignHCenter, user_name())
        row = name_top + self.px(56) + self.px(28)
        field_w, btn = self.px(264), self.px(32)
        x0 = cx - (field_w + btn) / 2
        if self.state == "wrong":
            self.paint_error(p, cx, row)
        elif self.state in ("welcome", "bye"):
            p.setFont(self.font(28, QFont.Weight.Light))
            p.setPen(WHITE)
            p.drawText(QRectF(0, row - self.px(6), w, self.px(44)), Qt.AlignmentFlag.AlignHCenter,
                       "Welcome" if self.state == "welcome" else self.bye_text)
        else:
            self.paint_field(p, QRectF(x0, row, field_w, btn), QRectF(x0 + field_w, row, btn, btn))
            if self.info and (not self.info_until or time.monotonic() < self.info_until):
                p.setFont(self.font(15))
                p.setPen(WHITE)
                p.drawText(QRectF(self.px(48), row + btn + self.px(36), w - self.px(96), self.px(96)),
                           Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                           self.info)
        # bottom-right: layout, network, power (right to left)
        y = h - self.px(24 + 48)
        x = w - self.px(24)
        items = []
        if self.cfg["show_power"]:
            items.append(("power", 48))
        if self.cfg["show_network"]:
            items.append(("network", 48))
        items.append(("layout", 56))
        for name, width in items:
            box = QRectF(x - self.px(width), y, self.px(width), self.px(48))
            x -= self.px(width)
            self.rects[name] = box
            if name != "network":
                self.hover_box(p, box, name)
            if name == "power":
                self.paint_power(p, box)
            elif name == "network":
                self.paint_network(p, box)
            else:
                p.setFont(self.font(15))
                p.setPen(WHITE)
                p.drawText(box, Qt.AlignmentFlag.AlignCenter, self.layout)
        if self.cfg["show_switch_user"]:
            self.paint_users(p)
        if self.power_menu and "power" in self.rects:
            self.paint_power_menu(p, self.rects["power"])

    def paint_users(self, p):
        """Bottom-left user list: this user (selected) and Other user."""
        L = self.layers()
        h = self.H
        rows = [("user:me", L["small"], user_name()), ("user:other", L["other"], "Other user")]
        y = h - self.px(24) - self.px(64) * len(rows)
        p.setFont(self.font(15))
        for name, pic, label in rows:
            r = QRectF(self.px(24), y, self.px(280), self.px(64))
            self.rects[name] = r
            if name == "user:me":
                p.fillRect(r, QColor(255, 255, 255, 50))
            else:
                self.hover_box(p, r, name)
            p.drawImage(QPointF(r.left() + self.px(8), r.top() + self.px(8)), pic)
            p.setPen(WHITE)
            p.drawText(r.adjusted(self.px(68), 0, 0, 0),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
            y += self.px(64)
        if self.note and time.monotonic() < self.note_until:
            top = h - self.px(24) - self.px(64) * len(rows)
            self.paint_tooltip(p, QPointF(self.px(24), top - self.px(40)), self.note)

    def paint_field(self, p, field, arrow):
        s = self.px(1)
        busy = self.state == "busy"
        self.rects["field"] = field
        self.rects["arrow"] = arrow
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.fillRect(field, QColor(255, 255, 255, 150 if busy else 242))
        p.fillRect(arrow, QColor(255, 255, 255, 110 if self.pressed == "arrow" else
                                 90 if self.hover == "arrow" else 60))
        p.restore()
        c = arrow.center()
        p.save()
        p.setPen(QPen(WHITE, round(1.3 * s), cap=Qt.PenCapStyle.FlatCap, join=Qt.PenJoinStyle.MiterJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(c.x() - 7 * s, c.y()), QPointF(c.x() + 7 * s, c.y()))
        p.drawPolyline([QPointF(c.x() + 1 * s, c.y() - 6 * s), QPointF(c.x() + 7 * s, c.y()),
                        QPointF(c.x() + 1 * s, c.y() + 6 * s)])
        p.restore()
        pad = self.px(10)
        if self.dots == 0:
            p.setFont(self.font(15))
            p.setPen(QColor("#6d6d6d"))
            p.drawText(field.adjusted(pad, 0, 0, 0),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "Password")
            caret_x = field.left() + pad
        else:
            d, pitch = self.px(7), self.px(10)
            n = min(self.dots, int((field.width() - pad * 2) // pitch))
            p.setBrush(QColor("#000000"))
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(n):
                p.drawEllipse(QRectF(field.left() + pad + i * pitch, field.center().y() - d / 2, d, d))
            caret_x = field.left() + pad + n * pitch + self.px(1)
        if not busy:
            p.fillRect(QRectF(round(caret_x), field.center().y() - self.px(9), max(1, round(s)), self.px(18)),
                       QColor("#000000"))
        if self.caps:
            self.paint_tooltip(p, QPointF(field.left(), field.bottom() + self.px(6)), "Caps Lock is on")

    def paint_tooltip(self, p, at, text):
        f = self.font(12)
        fm = QFontMetricsF(f)
        pad_x, pad_y = self.px(8), self.px(5)
        r = QRectF(at.x(), at.y(), fm.horizontalAdvance(text) + pad_x * 2, fm.height() + pad_y * 2)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.fillRect(r, QColor("#f2f2f2"))
        p.setPen(QPen(QColor("#767676"), self.px(1)))
        p.drawRect(r.adjusted(self.px(.5), self.px(.5), -self.px(.5), -self.px(.5)))
        p.setFont(f)
        p.setPen(QColor("#000000"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
        p.restore()

    def paint_error(self, p, cx, row):
        """The failed attempt: "The password is incorrect. Try again." + OK, or PAM's own words
        (a lockout: "The account is locked ...") when PAM said why; more lines push OK down."""
        f = self.font(15)
        p.setFont(f)
        p.setPen(WHITE)
        text = self.wrong_text or WRONG_TEXT
        flags = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap
        box = QRectF(self.px(48), row - self.px(8), self.W - self.px(96), self.px(24))
        need = QFontMetricsF(f).boundingRect(box.adjusted(0, 0, 0, self.px(400)), flags, text).height()
        extra = max(0.0, need - self.px(24))
        p.drawText(box.adjusted(0, 0, 0, extra), flags, text)
        b = QRectF(cx - self.px(148), row + self.px(32) + extra, self.px(296), self.px(32))
        self.rects["ok"] = b
        s = self.px(1)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.fillRect(b, QColor(255, 255, 255, 90 if self.pressed == "ok" else 70 if self.hover == "ok" else 50))
        p.setPen(QPen(QColor(255, 255, 255, 200), 2 * s))
        p.drawRect(b.adjusted(s, s, -s, -s))
        p.restore()
        p.setPen(WHITE)
        p.drawText(b, Qt.AlignmentFlag.AlignCenter, "OK")

    def menu_items(self):
        return (["Sleep"] if self.sleep_ok else []) + ["Shut down", "Restart"]

    def paint_power_menu(self, p, power):
        items = self.menu_items()
        ih, mw = self.px(40), self.px(200)
        r = QRectF(power.right() - mw, power.top() - self.px(8) - ih * len(items) - self.px(16), mw,
                   ih * len(items) + self.px(16))
        self.rects["menu"] = r
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.fillRect(r, QColor(43, 43, 43, 242))
        p.setPen(QPen(QColor(118, 118, 118), self.px(1)))
        p.drawRect(r.adjusted(self.px(.5), self.px(.5), -self.px(.5), -self.px(.5)))
        p.setFont(self.font(15))
        for i, t in enumerate(items):
            ir = QRectF(r.left() + self.px(1), r.top() + self.px(8) + i * ih, mw - self.px(2), ih)
            self.rects["menu:" + t] = ir
            if self.hover == "menu:" + t:
                p.fillRect(ir, QColor(255, 255, 255, 40))
            p.setPen(WHITE)
            p.drawText(ir.adjusted(self.px(16), 0, 0, 0),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, t)
        p.restore()

    def paint_cursor(self, p, pos):
        """Software arrow (xsecurelock's grab hides the X cursor): white arrow, black edge."""
        s = self.px(1)
        pts = [(0, 16), (4, 12), (7, 18.5), (9.2, 17.5), (6.3, 11.2), (11.5, 11.2)]
        path = QPainterPath(QPointF(pos.x(), pos.y()))
        for x, y in pts:
            path.lineTo(QPointF(pos.x() + x * s, pos.y() + y * s))
        path.closeSubpath()
        p.save()
        p.setPen(QPen(QColor("#000000"), s))
        p.setBrush(WHITE)
        p.drawPath(path)
        p.restore()

    def cursor_rect(self, pos):
        return QRectF(pos.x() - self.px(2), pos.y() - self.px(2), self.px(16), self.px(23)).toAlignedRect()

    def hit(self, pos):
        """Control under a point (virtual pixels): the menu first, then the rest."""
        order = sorted(self.rects.items(), key=lambda kv: not kv[0].startswith("menu:"))
        for name, r in order:
            if name in ("menu", "field", "user:me"):
                continue
            if r.contains(pos):
                return name
        if "menu" in self.rects and self.rects["menu"].contains(pos):
            return "menu"
        return None


# ---------------------------------------------------------------- actions shared by saver and preview
class Actions:
    def __init__(self, view, preview=False):
        self.v = view
        self.preview = preview
        self.layout_codes = ["us"]
        self.x = None

    def label(self, group):
        codes = self.layout_codes
        code = codes[group] if 0 <= group < len(codes) else (codes[0] if codes else "us")
        if hasattr(S, "layout_label"):
            return S.layout_label(code)
        return S.LAYOUT_LABELS.get(code, code[:3].upper())

    def next_layout(self):
        if self.x is None or len(self.layout_codes) < 2:
            return
        g, _ = self.x.kbd()
        self.x.lock_group((g + 1) % len(self.layout_codes))

    def activate(self, name, send):
        v = self.v
        if name != "power" and not (name or "").startswith("menu"):
            v.power_menu = False
        if name == "arrow" and v.state == "signin" and v.dots:
            send("submit")
        elif name == "ok" and v.state == "wrong":
            send("ok")
        elif name == "layout":
            self.next_layout()
        elif name == "power":
            v.power_menu = not v.power_menu
        elif name and name.startswith("menu:"):
            v.power_menu = False
            self.power(name[5:])
        elif name == "user:other":
            log("Other user clicked")
            self.switch_user()
        v.update()

    POWER = {"Sleep": (["systemctl", "suspend"], "sleep"), "Shut down": (["systemctl", "poweroff"], "shut down"),
             "Restart": (["systemctl", "reboot"], "restart")}

    def power(self, what):
        """Sleep / Shut down / Restart through systemctl, watched: "Shutting down" stays only while
        systemctl accepted the request. A refusal (polkit: another user signed in, an inhibitor),
        a command that cannot run or hangs, or a PC still running long after an accepted request
        puts the sign-in view back with the reason under the box (it used to stay on "Shutting
        down" until the idle timeout, and typing there went into the hidden box)."""
        if self.preview:
            return
        cmd, verb = self.POWER[what]
        v = self.v
        if what != "Sleep":
            v.state, v.bye_text = "bye", "Shutting down" if what == "Shut down" else "Restarting"
        log("power: %s" % " ".join(cmd))
        locker.mark_was_locked()
        try:
            p = subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        except OSError as e:
            log("power: cannot run %s: %s" % (cmd[0], e))
            v.power_failed = "Couldn't %s. %s" % (verb, e.strerror or e)
            v.poke()
            return
        try:
            wait_s = float(os.environ.get("NFUA_LOCK_TEST_POWER_WAIT") or 0) or 90.0
        except ValueError:
            wait_s = 90.0

        def watch():
            try:
                out = p.communicate(timeout=30)[0].decode(errors="replace").strip()
            except subprocess.TimeoutExpired:
                log("power: %s gave no answer in 30 s" % " ".join(cmd))
                v.power_failed = "Couldn't %s. The system did not answer." % verb
                v.poke()
                return
            if p.returncode != 0:
                first = (out.splitlines() or [""])[0][:200]
                log("power: %s failed (exit %d)%s" % (" ".join(cmd), p.returncode, (": " + first) if first else ""))
                v.power_failed = "Couldn't %s.%s" % (verb, (" " + first) if first else "")
                v.poke()
                return
            log("power: %s accepted" % " ".join(cmd))
            if what == "Sleep":
                return
            time.sleep(wait_s)                    # the PC is going down; still here = it did not
            if v.state == "bye":
                log("power: still running %d s after %s" % (wait_s, " ".join(cmd)))
                v.power_failed = "Couldn't %s. The PC is still running." % verb
                v.poke()

        threading.Thread(target=watch, daemon=True).start()

    def switch_user(self):
        """dm-tool switch-to-greeter, logged; then check that the VT really changed.
        lightdm answers the request at once even when the login screen's X server then fails
        (2026-11-16: a test Xvfb held :1 without a lock file), so the VT is the only proof."""
        if self.preview:
            return
        vt = os.environ.get("XDG_VTNR", "")
        try:
            p = subprocess.Popen(["dm-tool", "switch-to-greeter"], start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT)
        except OSError as e:
            log("dm-tool switch-to-greeter: cannot run: %s" % e)
            return
        log("dm-tool switch-to-greeter started (pid %d, session VT %s)" % (p.pid, vt or "?"))

        def wait():
            try:
                out = p.communicate(timeout=20)[0].decode(errors="replace").strip()
            except subprocess.TimeoutExpired:
                log("dm-tool switch-to-greeter: no answer after 20 s")
                return
            log("dm-tool switch-to-greeter exited %d%s" % (p.returncode, (": " + out[:300]) if out else ""))
            if p.returncode != 0 or not vt:
                return
            for _ in range(10):                      # up to 5 s for the switch
                time.sleep(0.5)
                if active_vt() not in ("", "tty" + vt):
                    log("switched to the login screen (%s)" % active_vt())
                    return
            log("the login screen did NOT come up: still on tty%s "
                "(lightdm could not start it; see /var/log/lightdm/lightdm.log)" % vt)
            self.v.note, self.v.note_until = "Couldn't open the sign-in screen", time.monotonic() + 8
            self.v.note_dirty = True                 # the GUI thread repaints (poke)
            self.v.poke()

        threading.Thread(target=wait, daemon=True).start()


# ---------------------------------------------------------------- saver mode (inside xsecurelock)
def _stat(pid):
    """(comm, ppid) of a process, or None."""
    try:
        with open("/proc/%d/stat" % pid) as f:
            st = f.read()
        comm = st[st.index("(") + 1:st.rindex(")")]
        return comm, int(st[st.rindex(")") + 2:].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def ancestors(pid):
    """The parent chain of pid (without pid itself), at most 64 deep."""
    out = []
    for _ in range(64):
        st = _stat(pid)
        if not st or st[1] <= 1:
            break
        pid = st[1]
        out.append(pid)
    return out


def xsecurelock_ancestor(pid):
    for a in ancestors(pid):
        st = _stat(a)
        if st and st[0] == "xsecurelock":
            return a
    return None


def is_own_saver(pid):
    """pid is a lock-screen saver (lockui.py --saver) of this user."""
    try:
        if os.stat("/proc/%d" % pid).st_uid != os.getuid():
            return False
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            cmd = f.read().split(b"\0")
    except OSError:
        return False
    return any(c.endswith(b"lockui.py") for c in cmd) and b"--saver" in cmd


class Saver:
    """Draws into xsecurelock's window; serves auth_nfua on the UI socket; reads the pointer.

    With several monitors xsecurelock's saver_multiplex runs one saver per monitor, all with the
    same UI socket path. Exactly ONE of them is the primary: it holds an exclusive lock on
    "<UI socket>.lock" for its whole life, and only the lock holder may unlink, bind and remove the
    socket and write / remove ui-state.json (before 2026-11-27 every instance unlinked and bound the
    path and the last one won; when any instance ended, its cleanup removed the socket of the one
    that was serving, and auth_nfua fell back to the plain prompt). The instance on the primary
    monitor (the one whose window holds the primary screen's centre) takes the lock at once; any
    other instance shows the picture only, follows the primary's lock / sign-in view, and takes
    over only when no instance has held the lock for SECONDARY_TAKEOVER_S (the primary monitor's
    saver died or never started)."""

    SECONDARY_TAKEOVER_S = 3.0
    STALE_KILL_S = 2.0                      # a stale holder that ignores SIGTERM this long gets SIGKILL

    def __init__(self, app, wid):
        from x11 import X, layouts
        self.app = app
        self.x = X()
        gx, gy, gw, gh = self.x.geometry(wid)
        self.origin = (gx, gy)
        self.v = LockView(SCALE, S.load(), software_cursor=True)
        self.acts = Actions(self.v)
        self.acts.x = self.x
        self.acts.layout_codes = layouts()
        self.v.sleep_ok = can_suspend()
        self.v.net_up = network_up()
        self.v.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.v.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.v.winId()
        self.foreign = QWindow.fromWinId(wid)
        self.v.windowHandle().setParent(self.foreign)
        self.v.setGeometry(0, 0, gw, gh)
        self.client = None
        self.buf = b""
        self.pam_lines = []                 # PAM info / error lines since the last answer (or the attempt's start)
        self.before_lines = []              # the lines that came before the answer (a lockout said at the prompt)
        self.path = S.ui_socket()
        self.state_file = os.path.join(S.runtime_dir(), "ui-state.json")
        self.lock_fd = None                 # held = this instance is the primary
        self.bound = None                   # (st_dev, st_ino) of the socket this instance bound
        self.srv = self.n_srv = self.n_cli = None
        self.index = os.environ.get("XSCREENSAVER_SAVER_INDEX", "")
        self.preferred = self.on_primary_monitor(gx, gy, gw, gh)
        self.started = time.monotonic()
        self.primary_seen = time.monotonic()     # last time some instance held the lock
        self.xsl = xsecurelock_ancestor(os.getpid())   # None outside xsecurelock (direct tests)
        self.stale = {}                          # stale holder pid -> when it got SIGTERM
        self.last_primary_state = None
        if not (self.preferred and self.serve()):
            self.v.secondary = True
        self.v.layers()                                   # pictures ready before the first frame
        self.v.show()
        # Nothing here runs on a short timer while nobody touches anything (2026-11-27; before: an 8 ms
        # pointer poll for the whole lock, 10 Hz state dumps, a 2 s settings check, a 1 s life check):
        # the pointer through XI2 raw events, Caps Lock / layout through XKB state events, the state
        # file after each paint, settings through inotify, xsecurelock's end through a pidfd.
        self.last_buttons = 0
        self.last_step = 0.0
        self.step_timer = self.single(self.step)          # pointer moves coalesced to <= 125 Hz
        self.xi = self.x.watch_input(raw=not L.env("TEST_NO_XI2"))
        self.x_n = QSocketNotifier(self.x.fileno(), QSocketNotifier.Type.Read)
        self.x_n.activated.connect(self.x_ready)
        self.poll = None
        if not self.xi:                                  # no XInput 2.1+: poll, but only while the sign-in shows
            log("no XInput 2 raw events: the pointer is polled while the sign-in view shows")
            self.poll = QTimer()
            self.poll.timeout.connect(self.step)
        self.v.anim.valueChanged.connect(self.slide_moved)
        self.v.anim.finished.connect(self.slide_moved)
        self.v.poked.connect(self.chores, Qt.ConnectionType.QueuedConnection)
        self.chore_timer = self.single(self.chores)       # info / note run out
        self.last_dump, self.last_dump_t = None, 0.0
        self.dump_timer = self.single(self.dump_state)
        self.painted_rects = None
        self.after_paint_timer = self.single(self.after_paint, 0)
        self.v.installEventFilter(self.paint_filter())
        from nfua_common import config
        self.cfg_sig = config.signature(S.path())        # the settings this view was made with
        self.watcher = QFileSystemWatcher()
        self.watcher.directoryChanged.connect(self.files_changed)
        self.watcher.fileChanged.connect(self.files_changed)
        self.watch_files()
        self.role_timer = QTimer()
        self.role_timer.timeout.connect(self.follow_primary)
        if self.v.secondary:
            self.role_timer.start(100)
        self.life_n = self.life_timer = None     # a saver whose xsecurelock is gone leaves (and frees the lock)
        if self.xsl:
            try:
                self.life_fd = os.pidfd_open(self.xsl)
                self.life_n = QSocketNotifier(self.life_fd, QSocketNotifier.Type.Read)
                self.life_n.activated.connect(self.check_alive)
            except (AttributeError, OSError):
                self.life_timer = QTimer()
                self.life_timer.timeout.connect(self.check_alive)
                self.life_timer.start(1000)
            self.check_alive()                   # gone between the ancestor walk and the pidfd
        self.dump_soon()
        print("lockui: saver ready %dx%d at %d,%d socket %s role %s (monitor index %s%s)" % (
            gw, gh, gx, gy, self.path, self.role(), self.index or "-",
            ", primary monitor" if self.preferred else ""), file=sys.stderr, flush=True)

    def role(self):
        return "secondary" if self.v.secondary else "primary"

    @staticmethod
    def single(fn, ms=None):
        t = QTimer()
        t.setSingleShot(True)
        if ms is not None:
            t.setInterval(ms)
        t.timeout.connect(fn)
        return t

    # -- events instead of timers
    def paint_filter(self):
        saver = self

        class F(QObject):
            def eventFilter(self, obj, ev):
                if ev.type() == QEvent.Type.Paint and not saver.after_paint_timer.isActive():
                    saver.after_paint_timer.start()
                return False
        self._filter = F()
        return self._filter

    def after_paint(self):
        """After each paint: the state file follows what is shown; new rects (a menu opened under a
        resting pointer) get the hover worked out again."""
        self.dump_soon()
        if self.v.rects != self.painted_rects:
            self.painted_rects = dict(self.v.rects)
            if self.v.slide > 0.0:
                self.input_soon()

    def dump_soon(self):
        """ui-state.json at most every 50 ms, the last change always written."""
        if not self.dump_timer.isActive():
            wait = 0.05 - (time.monotonic() - self.last_dump_t)
            self.dump_timer.start(max(0, int(wait * 1000)))

    def x_ready(self, *_):
        pointer, other = self.x.drain()
        if other and not self.v.secondary:
            self.refresh_kbd()
        if pointer:
            self.input_soon()
        if self.x.queued():                       # read into Xlib's queue by a reply: no new fd event
            QTimer.singleShot(0, self.x_ready)

    def input_soon(self):
        if self.step_timer.isActive():
            return
        wait = 0.008 - (time.monotonic() - self.last_step)
        if wait <= 0:
            self.step()
        else:
            self.step_timer.start(max(1, int(wait * 1000)))

    def slide_moved(self, *_):
        if self.poll is not None:
            if self.v.slide > 0.0 and not self.poll.isActive():
                self.poll.start(8)
            elif self.v.slide <= 0.0:
                self.poll.stop()
        if self.v.slide > 0.0:
            self.input_soon()                     # the arrow shows where the pointer rests
        self.dump_soon()

    def watch_files(self):
        """inotify (QFileSystemWatcher) on the settings file and its folder (an atomic replace is a
        rename in the folder), or on the nearest folder above that exists; the secondary also
        watches the runtime folder for the primary's ui-state.json."""
        want = []
        cfg = S.path()
        d = os.path.dirname(cfg)
        while d and not os.path.isdir(d) and d != os.path.dirname(d):
            d = os.path.dirname(d)
        want.append(d)
        if os.path.isfile(cfg):
            want.append(cfg)
        if self.v.secondary:
            want.append(os.path.dirname(self.state_file))
        have = set(self.watcher.files() + self.watcher.directories())
        new = [w for w in want if w and w not in have]
        if new:
            self.watcher.addPaths(new)
        old = [h for h in have if h not in want]
        if old:
            self.watcher.removePaths(old)

    def files_changed(self, path):
        self.watch_files()
        if path == os.path.dirname(self.state_file) and self.v.secondary:
            self.follow_primary()
        self.reload()

    @staticmethod
    def on_primary_monitor(gx, gy, gw, gh):
        """True when this window holds the centre of the primary screen (RandR's primary monitor;
        without RandR monitors Qt's one screen is the whole root, whose centre one window holds)."""
        try:
            c = QGuiApplication.primaryScreen().geometry().center()
        except AttributeError:
            return True
        return gx <= c.x() < gx + gw and gy <= c.y() < gy + gh

    # -- the primary's lock and socket
    def take_lock(self):
        """The exclusive lock on "<UI socket>.lock" (non-blocking): True = this instance holds it."""
        import fcntl
        import stat
        try:
            fd = os.open(self.path + ".lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        except OSError as e:
            log("cannot open %s.lock: %s" % (self.path, e))
            return False
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
                raise OSError("not our own lock file")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        self.lock_fd = fd
        try:
            os.ftruncate(fd, 0)
            os.write(fd, b"%d\n" % os.getpid())
        except OSError:
            pass
        return True

    def lock_free(self):
        """True when no instance holds the lock now (probe: take it and let it go)."""
        import fcntl
        try:
            fd = os.open(self.path + ".lock", os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return True
        except OSError:
            return False
        finally:
            os.close(fd)

    def serve(self):
        """Become the primary: take the lock, then (only then) replace a stale socket and listen."""
        if not self.take_lock():
            return False
        try:
            os.unlink(self.path)                 # a socket left by a primary that was killed
        except OSError:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
        old = os.umask(0o077)
        try:
            srv.bind(self.path)
            st = os.stat(self.path)
            srv.listen(4)
        except OSError as e:                     # never a lock holder without a socket
            log("cannot listen on %s: %s" % (self.path, e))
            srv.close()
            os.close(self.lock_fd)
            self.lock_fd = None
            return False
        finally:
            os.umask(old)
        self.srv, self.bound = srv, (st.st_dev, st.st_ino)
        self.srv.setblocking(False)
        self.n_srv = QSocketNotifier(self.srv.fileno(), QSocketNotifier.Type.Read)
        self.n_srv.activated.connect(self.accept)
        return True

    def check_alive(self):
        """xsecurelock killed (the runner locks again at once) can leave this saver behind: its window is
        gone and, as the primary, it would hold the lock against the next lock's savers. Leave then."""
        if self.xsl and self.xsl not in ancestors(os.getpid()):
            log("saver at %d,%d: its xsecurelock (pid %d) is gone, leaving" % (self.origin + (self.xsl,)))
            self.cleanup()
            os._exit(0)
        if self.life_n is not None and self.life_timer is None and self.xsl:
            try:
                ended = bool(select.select([self.life_fd], [], [], 0)[0])
            except (OSError, ValueError):
                ended = True
            if ended:                            # a pidfd stays readable: never spin on it, look once a second
                self.life_n.setEnabled(False)
                self.life_timer = QTimer()
                self.life_timer.timeout.connect(self.check_alive)
                self.life_timer.start(1000)

    def end_stale_holder(self):
        """The lock is held: by a saver of THIS xsecurelock (fine), or by one left behind by an earlier
        xsecurelock (killed, its saver not yet gone): that one is ended by pid, after checking it is our
        own user's lock-screen saver and not under our xsecurelock. SIGTERM (it cleans up), SIGKILL after
        STALE_KILL_S."""
        if not self.xsl:
            return
        try:
            with open(self.path + ".lock") as f:
                pid = int(f.read(32).strip() or 0)
        except (OSError, ValueError):
            return
        if pid <= 1 or pid == os.getpid() or self.xsl in ancestors(pid) or not is_own_saver(pid):
            return
        now = time.monotonic()
        first = self.stale.setdefault(pid, now)
        sig = signal.SIGKILL if now - first >= self.STALE_KILL_S else signal.SIGTERM
        if now == first or sig == signal.SIGKILL:
            log("the lock-screen lock is held by saver %d of an earlier xsecurelock: %s" % (
                pid, "SIGKILL" if sig == signal.SIGKILL else "SIGTERM"))
            try:
                os.kill(pid, sig)
            except OSError:
                pass

    def follow_primary(self):
        """Secondary: the primary's view (picture down / blurred up); take over when none is left."""
        if not self.v.secondary:
            return
        now = time.monotonic()
        if not self.lock_free():
            self.primary_seen = now
            self.end_stale_holder()
        elif (self.preferred or now - max(self.primary_seen, self.started) >= self.SECONDARY_TAKEOVER_S) \
                and self.serve():
            log("saver at %d,%d: no primary left, this one serves the sign-in now" % self.origin)
            self.v.secondary = False
            self.role_timer.stop()
            self.watch_files()
            self.refresh_kbd()
            self.v.update()
            self.dump_soon()
            return
        import json
        try:
            with open(self.state_file) as f:
                st = json.load(f).get("state")
        except (OSError, ValueError, AttributeError):
            st = None
        if st and st != self.last_primary_state:
            self.last_primary_state = st
            self.v.slide_to(0.0 if st == "lock" else 1.0)
        # the view follows through inotify; the timer is for the election only: quick while it can
        # still matter (start-up, a stale holder being ended), then once a second
        busy = self.stale or now - self.started < self.SECONDARY_TAKEOVER_S + 2
        want = 100 if busy else 1000
        if self.role_timer.interval() != want:
            self.role_timer.setInterval(want)

    def reload(self):
        from nfua_common import config
        sig = config.signature(S.path())
        if sig != self.cfg_sig:
            if self.cfg_sig is not None:
                self.v.set_cfg(S.load())
            self.cfg_sig = sig

    def cleanup(self):
        """Removes only what this instance owns: the socket it bound (same inode) and ui-state.json,
        both only while it holds the lock (the primary); the .pid file only when it names us."""
        if self.lock_fd is not None:
            try:
                st = os.stat(self.path)
                if (st.st_dev, st.st_ino) == self.bound:
                    os.unlink(self.path)
            except OSError:
                pass
            try:
                os.unlink(self.state_file)
            except OSError:
                pass
        try:                                   # saver_nfua's "a UI is starting" file, when it is ours
            with open(self.path + ".pid") as f:
                mine = f.read().strip() == str(os.getpid())
            if mine:
                os.unlink(self.path + ".pid")
        except OSError:
            pass

    def dump_state(self):
        """What the UI shows (no secrets: the dot count only), for --status and the tests.
        Rects are in root pixels. Only the primary writes it."""
        if self.lock_fd is None:
            return
        import json
        v = self.v
        ox, oy = self.origin
        d = {"pid": os.getpid(), "state": v.state, "slide": round(v.slide, 2), "dots": v.dots,
             "layout": v.layout, "caps": v.caps, "power_menu": v.power_menu, "hover": v.hover,
             "connected": self.client is not None, "slide_stats": v.slide_stats, "note": v.note,
             "info": v.info, "wrong_text": v.wrong_text, "bye_text": v.bye_text if v.state == "bye" else "",
             "monitor": [ox, oy, v.width(), v.height()], "monitor_index": self.index,
             "rects": {k: [round(r.x() + ox), round(r.y() + oy), round(r.width()), round(r.height())]
                       for k, r in v.rects.items()}}
        self.last_dump_t = time.monotonic()
        if d != self.last_dump:
            self.last_dump = d
            try:
                with open(self.state_file + ".tmp", "w") as f:
                    json.dump(d, f)
                os.replace(self.state_file + ".tmp", self.state_file)
            except OSError:
                pass

    # -- auth_nfua connection
    def accept(self):
        try:
            c, _ = self.srv.accept()
        except OSError:
            return
        import struct
        cred = c.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        if struct.unpack("3i", cred)[1] != os.getuid():
            c.close()
            return
        self.drop_client()
        c.setblocking(False)
        self.client, self.buf = c, b""
        self.n_cli = QSocketNotifier(c.fileno(), QSocketNotifier.Type.Read)
        self.n_cli.activated.connect(self.read_client)
        self.dump_soon()

    def drop_client(self):
        if self.n_cli is not None:
            self.n_cli.setEnabled(False)
            self.n_cli.deleteLater()
            self.n_cli = None
        if self.client is not None:
            try:
                self.client.close()
            except OSError:
                pass
            self.client = None
            self.dump_soon()

    def send(self, line):
        if self.client is not None:
            try:
                self.client.sendall((line + "\n").encode())
            except OSError:
                pass

    def read_client(self):
        try:
            data = self.client.recv(4096)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            self.drop_client()
            self.clear_pam()
            if self.v.state not in ("welcome", "bye"):
                self.v.to_lock()                   # auth ended without unlocking
            return
        self.buf += data
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            self.message(line.decode(errors="replace"))

    def clear_pam(self):
        self.pam_lines, self.before_lines = [], []
        self.v.wrong_text = ""
        if not self.v.info_until:              # a timed power note stays until it runs out
            self.v.info = ""

    def pam_line(self, text):
        """PAM's info / error text (auth_nfua already made it one line of printable text): shown
        under the box now, and instead of "The password is incorrect" if this attempt fails."""
        text = "".join(ch for ch in text if ch.isprintable()).strip()[:200]
        if not text:
            return
        self.pam_lines = (self.pam_lines + [text])[-4:]
        self.v.info, self.v.info_until = "\n".join(self.pam_lines), 0.0

    def message(self, line):
        v = self.v
        word, _, arg = line.partition(" ")
        if word == "hello":
            self.clear_pam()
            v.state, v.dots, v.power_menu = "signin", 0, False
            v.to_signin()
            self.refresh_kbd()
        elif word == "dots":
            v.dots = int(arg) if arg.isdigit() else 0
            if v.state in ("lock", "signin"):
                v.state = "signin"
        elif word == "busy":                   # what PAM says from now on is about this answer
            self.before_lines, self.pam_lines = self.pam_lines, []
            if not v.info_until:
                v.info = ""
            v.state = "busy"
        elif word in ("info", "error"):
            self.pam_line(arg)
        elif word == "wrong":
            v.state, v.dots = "wrong", 0
            if self.pam_lines:                 # PAM said why after the answer (or with no prompt at all)
                v.wrong_text = "\n".join(self.pam_lines)
            elif self.before_lines:            # said at the prompt (a lockout PAM still asked through)
                v.wrong_text = "\n".join([WRONG_TEXT] + self.before_lines)
            else:
                v.wrong_text = ""
        elif word == "again":
            self.clear_pam()
            v.state, v.dots = "signin", 0
        elif word == "unlocked":
            self.clear_pam()
            v.state = "welcome"
        elif word == "cancel":
            self.clear_pam()
            v.to_lock()
        elif word == "layoutnext":
            self.acts.next_layout()
        v.update()
        self.chores()

    # -- pointer and keyboard state (the grab gives our window no events)
    def refresh_kbd(self):
        g, caps = self.x.kbd()
        label = self.acts.label(g)
        if (label, caps) != (self.v.layout, self.v.caps):
            self.v.layout, self.v.caps = label, caps
            self.v.update()

    def chores(self):
        """What the 8 ms poll also did: the power watcher's answer, timed texts that run out. Called on
        a worker thread's poke, after each message, and by a one-shot timer at the next deadline."""
        v = self.v
        if v.power_failed:                       # the power watcher: the request did not happen
            text, v.power_failed = v.power_failed, ""
            if v.state == "bye":
                v.state = "signin"
            v.info, v.info_until = text, time.monotonic() + 15
            v.to_signin()
            v.update()
        elif v.info and v.info_until and time.monotonic() >= v.info_until:
            v.info, v.info_until = "", 0.0
            v.update()
        if getattr(v, "note_dirty", False) or (v.note and time.monotonic() >= v.note_until):
            v.note_dirty = False
            if v.note and time.monotonic() >= v.note_until:
                v.note = ""
            if v.slide <= 0.0 and v.note:
                v.to_signin()                        # the note sits on the sign-in view
            v.update()
        now = time.monotonic()
        due = [u for u, on in ((v.info_until, v.info), (v.note_until, v.note)) if on and u > now]
        if due:
            self.chore_timer.start(max(1, int((min(due) - now) * 1000) + 5))
        else:
            self.chore_timer.stop()

    def step(self):
        """The pointer: where it is, what it is over, button 1 pressed / released (XQueryPointer:
        the grab gives our window no events). Runs on raw pointer events (<= 125 Hz) and while
        the slide moves; without XI2 on the fallback poll."""
        v = self.v
        self.last_step = time.monotonic()
        if v.slide <= 0.0:
            return
        rx, ry, mask = self.x.pointer()
        pos = QPointF(rx - self.origin[0], ry - self.origin[1])
        if v.cursor_pos != pos:
            old = v.cursor_pos
            inside = 0 <= pos.x() < v.width() and 0 <= pos.y() < v.height()
            v.cursor_pos = pos if inside or not v.secondary else None
            v.update(v.cursor_rect(pos))
            if old is not None:
                v.update(v.cursor_rect(old))
        if v.secondary:                              # the picture and the arrow only
            return
        h = v.hit(pos)
        if h != v.hover:
            v.hover = h
            v.update()
        b1 = mask & (1 << 8)
        if b1 and not self.last_buttons:
            v.pressed = h
            v.update()
        elif not b1 and self.last_buttons:
            if v.pressed is not None and v.pressed == h:
                self.acts.activate(h, self.send)
            elif v.power_menu and h is None:
                v.power_menu = False
            v.pressed = None
            v.update()
        self.last_buttons = b1
        if self.x.queued():
            QTimer.singleShot(0, self.x_ready)


# ---------------------------------------------------------------- preview mode (ordinary window)
class Preview(LockView):
    """Settings' Preview: the same views in a normal window. No grab, no PAM, no power actions."""

    def __init__(self, cfg, screen_size):
        super().__init__(SCALE, cfg, virtual=screen_size)
        from x11 import layouts
        self.acts = Actions(self, preview=True)
        self.acts.layout_codes = layouts()
        self.layout = self.acts.label(0)
        self.sleep_ok = can_suspend()
        self.net_up = network_up()
        self.setMouseTracking(True)
        self.setWindowTitle("Lock screen preview")
        self.cfg_sig = None
        t = QTimer(self)
        t.timeout.connect(self.reload)
        t.start(1000)

    def reload(self):
        from nfua_common import config
        sig = config.signature(S.path())
        if sig != self.cfg_sig:
            if self.cfg_sig is not None:
                self.set_cfg(S.load())
            self.cfg_sig = sig

    def vpos(self, e):
        return QPointF(e.position().x() * self.W / self.width(), e.position().y() * self.H / self.height())

    def mouseMoveEvent(self, e):
        h = self.hit(self.vpos(e)) if self.slide > 0 else None
        if h != self.hover:
            self.hover = h
            self.update()

    def mousePressEvent(self, e):
        if self.state == "lock":
            self.to_signin()
            return
        self.pressed = self.hit(self.vpos(e))
        self.update()

    def mouseReleaseEvent(self, e):
        h = self.hit(self.vpos(e))
        if self.pressed is not None and h == self.pressed:
            self.acts.activate(h, self.fake_auth)
        elif self.power_menu and h is None:
            self.power_menu = False
        self.pressed = None
        self.update()

    def wheelEvent(self, e):
        if self.state == "lock":
            self.to_signin()

    def fake_auth(self, word):
        """Preview only: no password is checked anywhere; Enter shows the wrong-password view."""
        if word == "submit":
            self.state, self.dots = "wrong", 0
        elif word == "ok":
            self.state = "signin"
        self.update()

    def keyPressEvent(self, e):
        k = e.key()
        if self.state == "lock":
            self.to_signin()
            if e.text() and e.text().isprintable() and e.text() != " ":
                self.dots = 1
            return
        if self.state == "wrong":
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape, Qt.Key.Key_Space):
                self.fake_auth("ok")
            return
        if k == Qt.Key.Key_Escape:
            self.to_lock()
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.dots:
                self.fake_auth("submit")
        elif k == Qt.Key.Key_Backspace:
            self.dots = max(0, self.dots - 1)
        elif e.text() and e.text().isprintable():
            self.dots += 1
        self.update()


# ---------------------------------------------------------------- demo pictures
DEMOS = {
    "lock":        dict(state="lock"),
    "lock-12h":    dict(state="lock", cfg={"clock_24h": False}),
    "slide":       dict(state="signin", slide=0.42),
    "signin":      dict(state="signin", slide=1.0),
    "typing":      dict(state="signin", slide=1.0, dots=9, hover="arrow", cursor="arrow"),
    "busy":        dict(state="busy", slide=1.0, dots=9),
    "caps":        dict(state="signin", slide=1.0, dots=3, caps=True),
    "layout-ua":   dict(state="signin", slide=1.0, dots=5, layout="УКР"),
    "wrong":       dict(state="wrong", slide=1.0, hover="ok", cursor="ok"),
    "power":       dict(state="signin", slide=1.0, power_menu=True, hover="menu:Shut down",
                        cursor="menu:Shut down"),
    "power-sleep": dict(state="signin", slide=1.0, power_menu=True, sleep_ok=True, hover="menu:Sleep",
                        cursor="menu:Sleep"),
    "other-user":  dict(state="signin", slide=1.0, hover="user:other", cursor="user:other"),
    "plain-signin": dict(state="signin", slide=1.0, cfg={"signin_picture": False}),
    "minimal":     dict(state="signin", slide=1.0, cfg={"show_power": False, "show_network": False,
                                                       "show_switch_user": False}),
    "welcome":     dict(state="welcome", slide=1.0),
    "locked-out":  dict(state="wrong", slide=1.0, wrong_text="The account is locked due to 3 failed logins.\n"
                                                             "(10 minutes left to unlock)"),
    "power-failed": dict(state="signin", slide=1.0, info="Couldn't shut down. Call to PowerOff failed: "
                                                         "Interactive authentication required."),
    "secondary":   dict(state="lock", secondary=True),
}


def run_demo(app, a):
    cfg = S.load()
    d = dict(DEMOS[a.demo])
    cfg.update(d.pop("cfg", {}))
    cursor = d.pop("cursor", None)
    v = LockView(SCALE, cfg, software_cursor=True)
    for k, val in d.items():
        setattr(v, k, val)
    v.now = datetime.datetime.strptime(a.time, "%Y-%m-%d %H:%M")
    v.clock.stop()
    v.setGeometry(QGuiApplication.primaryScreen().geometry())
    v.setWindowFlag(Qt.WindowType.FramelessWindowHint)
    v.show()

    def shoot():
        v.layers()
        v.repaint()
        if cursor and cursor in v.rects:
            r = v.rects[cursor]
            v.cursor_pos = QPointF(r.center().x() + v.px(6), r.center().y() + v.px(4))
        v.repaint()
        QApplication.processEvents()
        QTimer.singleShot(300, lambda: (QGuiApplication.primaryScreen().grabWindow(0).save(a.shot),
                                        print("shot", a.shot), app.quit()))
    QTimer.singleShot(300, shoot)
    return v


def signal_notifier():
    """Python runs a signal handler only when it next runs Python code: the C handler writes to a
    socket (signal.set_wakeup_fd) and this notifier brings Qt's loop back into Python at once."""
    r, w = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
    r.setblocking(False)
    w.setblocking(False)
    signal.set_wakeup_fd(w.fileno(), warn_on_full_buffer=False)
    n = QSocketNotifier(r.fileno(), QSocketNotifier.Type.Read)

    def drain(*_):
        try:
            r.recv(512)
        except OSError:
            pass
    n.activated.connect(drain)
    n.keep = (r, w)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--saver", action="store_true", help="xsecurelock saver module (window from XSCREENSAVER_WINDOW)")
    ap.add_argument("--preview", action="store_true", help="ordinary preview window: no grab, no PAM")
    ap.add_argument("--demo", choices=sorted(DEMOS))
    ap.add_argument("--time", default="2026-11-16 10:24", help="fixed clock for --demo pictures")
    ap.add_argument("--shot")
    ap.add_argument("--hard-pixel", action="store_true")
    a, _ = ap.parse_known_args()
    disp = os.environ.get("DISPLAY", "")
    if a.demo and disp.split(".")[0] in (":0", ""):
        sys.exit("lockui: refusing to draw demo pictures on the real screen (%r)" % disp)
    app = QApplication(sys.argv[:1])
    from nfua_common.qt import crash
    crash.install(app, "nfua-lockscreen")
    if a.saver:
        wid = int(os.environ.get("XSCREENSAVER_WINDOW", "0"), 0)
        if not wid:
            sys.exit("lockui --saver: no XSCREENSAVER_WINDOW")
        saver = Saver(app, wid)

        def bye(*_):
            saver.cleanup()
            os._exit(0)
        signal.signal(signal.SIGTERM, bye)
        signal.signal(signal.SIGINT, bye)
        signal.signal(signal.SIGUSR1, lambda *_: None)
        keep = signal_notifier()                       # lets Python run its signal handlers (no 5 Hz timer)
        app.exec()
        bye()
    elif a.preview:
        scr = QGuiApplication.primaryScreen().geometry()
        v = Preview(S.load(), (scr.width(), scr.height()))
        v.resize(scr.width() // 2, scr.height() // 2)
        v.show()
        app.exec()
        os._exit(0)
    elif a.demo:
        keep = run_demo(app, a)  # noqa: F841  (the window must live until the shot)
        app.exec()
        os._exit(0)
    else:
        ap.print_help()
        sys.exit(2)


if __name__ == "__main__":
    main()
