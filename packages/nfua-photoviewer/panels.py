"""Side and bottom panels: the info panel (details, histogram, map link) and the
filmstrip of thumbnails, with the thumbnail cache shared with Thunar / tumbler / Explorer
(freedesktop ~/.cache/thumbnails)."""

import hashlib
import os
import subprocess
import threading
import time
from collections import OrderedDict
from urllib.parse import quote

import wire  # noqa: F401  (finds nfua_common)
from PyQt6.QtCore import QObject, QPointF, QRect, QRectF, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import (QColor, QDesktopServices, QFont, QFontMetrics, QImage, QImageReader, QPainter,
                         QPainterPath, QPen, QPixmap)
from PyQt6.QtWidgets import QFrame, QGridLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

import decode as D
import folder as FO
import meta
import ui
from nfua_common import fmt

PANEL_W = 300


def fmt_duration(sec):
    sec = int(round(sec or 0))
    h, m, s = sec // 3600, sec // 60 % 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ---------------------------------------------------------------- info panel
class Histogram(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.data = None
        self.setFixedHeight(96)

    def set_data(self, data):
        self.data = data
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.fillRect(self.rect(), ui.C_HIST_BG)
        p.setPen(ui.C_HIST_GRID)
        for k in (1, 2, 3):
            x = r.left() + r.width() * k / 4
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        if not self.data:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r_, g_, b_, l_ = self.data
        # ignore the two ends when scaling (clipped black / white would flatten the rest)
        peak = max(max(ch[1:255]) for ch in (r_, g_, b_)) or 1
        light = ui.MODE[0] == "light"
        # channels add up on the dark backdrop and multiply (darken) on the light one
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply if light
                             else QPainter.CompositionMode.CompositionMode_Plus)
        cols = ((QColor(255, 110, 110), QColor(110, 215, 110), QColor(120, 150, 255)) if light
                else (QColor(200, 40, 40), QColor(40, 170, 50), QColor(50, 80, 220)))
        for ch, col in zip((r_, g_, b_), cols):
            p.fillPath(self._path(ch, r, peak), col)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        edge = QColor(ui.C_HIST_EDGE)
        edge.setAlpha(200)
        p.setPen(QPen(edge, 1.2))
        p.drawPath(self._path(l_, r, peak, closed=False))

    @staticmethod
    def _path(ch, r, peak, closed=True):
        path = QPainterPath()
        w, h = r.width(), r.height()
        if closed:
            path.moveTo(r.left(), r.bottom())
        for i, v in enumerate(ch):
            x = r.left() + w * i / 255
            y = r.bottom() - min(1.0, v / peak) * (h - 2)
            if i == 0 and not closed:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        if closed:
            path.lineTo(r.right(), r.bottom())
            path.closeSubpath()
        return path


class InfoPanel(QScrollArea):
    """Details of the shown picture: file, picture, camera, location, histogram."""
    ready = pyqtSignal(object)            # (token, kind, data) from worker threads

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(PANEL_W)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.restyle()
        self.body = QWidget()
        self.body.setObjectName("infobody")
        self.lay = QVBoxLayout(self.body)
        self.lay.setContentsMargins(16, 12, 14, 14)
        self.lay.setSpacing(4)
        self.setWidget(self.body)
        self.token = None
        self.path = None
        self.pic = None
        self.camera = {}
        self.hist = None
        self.ready.connect(self._ready)
        self.pending = None
        # while pictures are flipped quickly the panel catches up at most ~8 times a second
        self.timer = QTimer(self, singleShot=True, interval=120, timeout=self._apply)

    def paintEvent(self, e):
        super().paintEvent(e)

    def show_picture(self, path, pic):
        """Fill in for `path` (pic: its Picture or None while it loads)."""
        if path == self.path and pic is self.pic:
            return
        self.pending = (path, pic)
        if not self.timer.isActive():
            self.timer.start()

    def _apply(self):
        if self.pending is None:
            return
        path, pic = self.pending
        self.pending = None
        if path == self.path and pic is self.pic:
            return
        new_file = path != self.path
        self.path, self.pic = path, pic
        if new_file:
            self.camera, self.hist = {}, None
            self.token = object()
            tok = self.token
            if path:
                threading.Thread(target=lambda: self._emit((tok, "camera", meta.camera_info(path))),
                                 daemon=True, name="info").start()
        if pic is not None and pic.ok and self.hist is None:
            tok = self.token
            img = pic.preview
            threading.Thread(target=lambda: self._emit((tok, "hist", D.histogram(img))),
                             daemon=True, name="histogram").start()
        self._rebuild()

    def _emit(self, msg):
        try:
            self.ready.emit(msg)
        except RuntimeError:            # the panel's window was closed while this ran
            pass

    def _ready(self, msg):
        tok, kind, data = msg
        if tok is not self.token:
            return
        if kind == "camera":
            self.camera = data or {}
        else:
            self.hist = data
        self._rebuild()

    def _clear(self):
        while self.lay.count():
            it = self.lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()

    def restyle(self):
        """Style sheet and row colours of the mode in force (called at start and on a mode change)."""
        self.setStyleSheet("QScrollArea, QWidget#infobody { background:%s; }"
                           "QScrollBar:vertical { background:%s; width:10px; }"
                           "QScrollBar::handle:vertical { background:%s; min-height:24px; }"
                           "QScrollBar::add-line, QScrollBar::sub-line { height:0; }"
                           % ((ui.C_PANEL.name(),) * 2 + (ui.C_PANEL_HANDLE.name(),)))
        if getattr(self, "lay", None) is not None:
            self._rebuild()

    def _label(self, text, color=None, bold=False, size=None, wrap=True, select=True):
        color = color or ui.C_TEXT.name()
        lab = QLabel(text)
        lab.setTextFormat(Qt.TextFormat.PlainText)          # file names and camera texts are data, never markup
        f = QFont(self.font())
        if bold:
            f.setBold(True)
        if size:
            f.setPointSizeF(size)
        lab.setFont(f)
        lab.setStyleSheet(f"color:{color}; background:transparent;")
        lab.setWordWrap(wrap)
        if select:
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return lab

    def _section(self, title, rows):
        rows = [(k, v) for k, v in rows if v]
        if not rows:
            return
        self.lay.addSpacing(10)
        self.lay.addWidget(self._label(title.upper(), ui.C_PANEL_HEAD.name(), bold=True, size=7.5, select=False))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(3)
        grid.setColumnStretch(1, 1)
        for i, (k, v) in enumerate(rows):
            a = self._label(k, ui.C_PANEL_KEY.name(), wrap=False, select=False)
            if isinstance(v, QWidget):
                b = v
            else:
                b = self._label(str(v))
            grid.addWidget(a, i, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(b, i, 1)
        w = QWidget()
        w.setStyleSheet("background:transparent;")
        w.setLayout(grid)
        self.lay.addWidget(w)

    def _rebuild(self):
        self.setUpdatesEnabled(False)
        self._clear()
        path, pic = self.path, self.pic
        if not path:
            self.lay.addWidget(self._label("No picture", ui.C_PANEL_HEAD.name()))
            self.lay.addStretch(1)
            self.setUpdatesEnabled(True)
            return
        self.lay.addWidget(self._label(os.path.basename(path), bold=True, size=10.5))
        folder = self._label(os.path.dirname(path), ui.C_PANEL_HEAD.name())
        self.lay.addWidget(folder)
        hist = Histogram()
        hist.set_data(self.hist)
        self.lay.addSpacing(8)
        self.lay.addWidget(hist)
        try:
            st = os.stat(path)
        except OSError:
            st = None
        ok = pic is not None and pic.ok and pic.path == path
        pr = []
        if ok:
            mp = pic.width * pic.height / 1e6
            pr.append(("Dimensions", f"{fmt.num(pic.width, 0)} × {fmt.num(pic.height, 0)}" + (f"  ({fmt.num(mp, 1)} MP)" if mp >= 1 else "")))
        if st:
            pr.append(("Size", fmt.size(st.st_size)))
        ext = FO.ext_of(os.path.basename(path)).upper()
        if ok:
            kind = pic.fmt.upper() if pic.fmt else ext
            if pic.video:
                kind = f"{ext} video"
            pr.append(("Type", kind))
            if pic.video:
                pr.append(("Length", fmt_duration(pic.duration)))
            else:
                pr.append(("Bit depth", pic.depth))
                pr.append(("Colour", pic.color))
            if pic.frames > 1:
                pr.append(("Animation", "yes"))
            if pic.pages > 1:
                pr.append(("Pages", str(pic.pages)))
        elif pic is not None and pic.error is not None:
            pr.append(("Problem", pic.error.detail or pic.error.kind))
        self._section("Picture", pr)
        cam = self.camera
        cr = []
        for label, text in meta.describe_camera(cam):
            if label in ("Program name", "Authors", "Copyright"):
                continue
            cr.append((label, text))
        self._section("Camera", cr)
        g = cam.get("gps")
        if g:
            lat, lon, alt = g
            link = QLabel(f'<a href="https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}'
                          f'#map=16/{lat:.6f}/{lon:.6f}" style="color:{ui.C_LINK.name()};">Show on map</a>')
            link.setStyleSheet("background:transparent;")
            link.setOpenExternalLinks(True)
            lr = [("Latitude", f"{abs(lat):.5f}° {'N' if lat >= 0 else 'S'}"),
                  ("Longitude", f"{abs(lon):.5f}° {'E' if lon >= 0 else 'W'}")]
            if alt is not None:
                lr.append(("Altitude", f"{alt:.0f} m"))
            lr.append(("", link))
            self._section("Location", lr)
        fr = []
        if st:
            fr.append(("Modified", fmt.datetime(st.st_mtime)))
        for label, text in meta.describe_camera(cam):
            if label in ("Program name", "Authors", "Copyright"):
                fr.append((label, text))
        self._section("File", fr)
        self.lay.addStretch(1)
        self.setUpdatesEnabled(True)


# ---------------------------------------------------------------- thumbnails
THUMB = 256                                   # freedesktop "large"


def _cache_root():
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"),
                        "thumbnails")


def thumb_uri(path):
    return "file://" + quote(os.path.abspath(path), safe="/")


def _cached_thumb(path, mtime):
    """A valid freedesktop thumbnail (large, x-large, then normal), or None."""
    uri = thumb_uri(path)
    name = hashlib.md5(uri.encode()).hexdigest() + ".png"
    root = _cache_root()
    for sub in ("large", "x-large", "normal"):
        p = os.path.join(root, sub, name)
        if not os.path.exists(p):
            continue
        try:
            D.inspect_media_header(p, max_side=1024, max_pixels=1024 * 1024)
        except D.DecodeError:
            continue
        r = QImageReader(p)
        s = r.size()
        if s.isValid() and (s.width() > 1024 or s.height() > 1024):
            continue
        img = r.read()                         # (the reader's own text() splits keys at ':')
        if img.isNull() or img.text("Thumb::URI") not in ("", uri):
            continue
        mt = img.text("Thumb::MTime")
        try:
            if not mt or int(float(mt)) != int(mtime):
                continue
        except ValueError:
            continue
        return img
    return None


def _png_with_text(png, texts):
    """PNG bytes with tEXt chunks added after IHDR (Qt's writer mangles keys containing '::')."""
    import struct
    import zlib
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        return png
    ihdr_end = 8 + 8 + struct.unpack(">I", png[8:12])[0] + 4
    chunks = b""
    for k, v in texts.items():
        data = k.encode("latin-1") + b"\0" + v.encode("latin-1", "replace")
        chunks += struct.pack(">I", len(data)) + b"tEXt" + data + struct.pack(">I", zlib.crc32(b"tEXt" + data) & 0xFFFFFFFF)
    return png[:ihdr_end] + chunks + png[ihdr_end:]


def _store_thumb(path, mtime, img):
    """Save to the freedesktop cache (large), the way Thunar and tumbler find it."""
    root = _cache_root()
    if os.path.abspath(path).startswith(root + os.sep):
        return
    uri = thumb_uri(path)
    d = os.path.join(root, "large")
    try:
        from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not img.save(buf, "PNG"):
            return
        data = _png_with_text(bytes(ba), {"Thumb::URI": uri, "Thumb::MTime": str(int(mtime)),
                                          "Software": "nfua-photoviewer"})
        os.makedirs(d, mode=0o700, exist_ok=True)
        final = os.path.join(d, hashlib.md5(uri.encode()).hexdigest() + ".png")
        tmp = final + f".{os.getpid()}.{threading.get_ident()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, final)
    except OSError:
        pass


def make_thumb(path):
    """A thumbnail (longest side <= 256) for the filmstrip, or None."""
    try:
        return _make_thumb(path)
    except Exception:                            # a broken file just gets the warning tile
        return None


def _make_thumb(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    hit = _cached_thumb(path, st.st_mtime)
    if hit is not None:
        return hit
    try:
        D.inspect_media_header(path, st_size=st.st_size)
    except D.DecodeError:
        return None
    D._ensure_alloc_limit()
    ext = FO.ext_of(os.path.basename(path))
    img = None
    if ext in FO.VIDEO_EXT:
        img, _ = D.video_frame(path, THUMB)
    elif ext in FO.RAW_EXT:
        r = QImageReader(path, b"raw")
        s = r.size()
        if s.isValid() and (s.width() > D.MAX_SIDE or s.height() > D.MAX_SIDE or s.width() * s.height() > D.MAX_PIXELS):
            return None
        r.setQuality(0)
        img = r.read()
        if not img.isNull():
            img = D._thumb_upright(img, meta.raw_orientation(path), D._raw_size(path))
    else:
        with D._Collect():
            r = QImageReader(path)
            r.setAutoTransform(True)
            fmt = bytes(r.format())
            s = r.size()
            if s.isValid() and s.width() > 0:
                sw, sh = s.width(), s.height()
                if sw > D.MAX_SIDE or sh > D.MAX_SIDE or sw * sh > D.MAX_PIXELS:
                    return None
                if fmt in (b"svg", b"svgz") or fmt == b"jpeg":
                    k = min(1.0, THUMB / max(sw, sh)) if fmt != b"jpeg" else 1.0
                    if fmt == b"jpeg":
                        k = 1.0
                        for cand in (8, 4, 2):
                            if max(sw, sh) / cand >= THUMB:
                                k = 1 / cand
                                break
                    r.setScaledSize(QSize(max(1, round(sw * k)), max(1, round(sh * k))))
                elif sw * sh * 4 > D.BIG:
                    return None                      # huge: not worth decoding just for a thumbnail
            img = r.read()
        if img.isNull():
            try:
                img, *_ = D.decode_pillow(path)
            except D.DecodeError:
                img = None
    if img is None or img.isNull():
        return None
    w, h = img.width(), img.height()
    k = min(1.0, THUMB / max(w, h))
    if k < 1:
        img = D.smooth_scaled(img.convertToFormat(D.F.Format_ARGB32), max(1, round(w * k)), max(1, round(h * k)))
    img, _ = D.to_screen(img)
    _store_thumb(path, st.st_mtime, img)
    return img


class Thumbs(QObject):
    """Thumbnails in memory (most recent 800), made by two background threads."""
    ready = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mem = OrderedDict()                 # path -> QImage, or False when none can be made
        self.pool = None
        self.jobs = {}

    def get(self, path):
        v = self.mem.get(path)
        if v is not None:
            self.mem.move_to_end(path)
        return v

    def want(self, paths):
        """Make thumbnails for `paths` (most important first); others queued are dropped."""
        if self.pool is None:
            self.pool = D.Pool(2, self)
            self.pool.done.connect(self._done)
        keep = set(paths)
        for p, job in list(self.jobs.items()):
            if p not in keep and not job.started:
                job.cancelled = True
                del self.jobs[p]
        for prio, p in enumerate(paths):
            if p in self.mem or p in self.jobs:
                continue
            self.jobs[p] = self.pool.submit(D.Job(prio, ("thumb", p), lambda p=p: make_thumb(p), path=p))

    def _done(self, job):
        p = job.info["path"]
        if self.jobs.get(p) is job:
            del self.jobs[p]
        if job.info.get("stale"):
            return
        img = job.result if job.error is None else None
        self.mem[p] = img if img is not None and not img.isNull() else False
        while len(self.mem) > 800:
            self.mem.popitem(last=False)
        self.ready.emit(p)

    def forget(self, path):
        self.mem.pop(path, None)
        j = self.jobs.pop(path, None)
        if j is not None:
            j.cancelled = True
            j.info["stale"] = True

    def clear(self):
        self.mem.clear()


# ---------------------------------------------------------------- filmstrip
class Filmstrip(QWidget):
    """Thumbnails of the folder's pictures; the shown one is framed and kept in the middle."""
    activated = pyqtSignal(int)
    ITEM_W, BOX_W, BOX_H = 92, 84, 64

    def __init__(self, thumbs, parent=None):
        super().__init__(parent)
        self.thumbs = thumbs
        self.items, self.index = [], -1
        self.offset = 0.0                        # logical x of item 0's left edge relative to centre
        self.target = 0.0
        self.hover = -1
        self.videos = set()
        self.setFixedHeight(self.BOX_H + 22)
        self.setMouseTracking(True)
        self.anim = QTimer(self, interval=8, timeout=self._step)
        thumbs.ready.connect(self._thumb_ready)
        self.pix = OrderedDict()                 # (path, id(img), dpr) -> QPixmap fitted to the box

    def set_items(self, items, index):
        same_list = items is self.items or items == self.items
        self.items, self.index = list(items), index
        self.target = -(index * self.ITEM_W + self.ITEM_W / 2)
        if not same_list or not self.isVisible():
            self.offset = self.target
        if abs(self.offset - self.target) > self.width() * 2:
            self.offset = self.target
        self.anim.start()
        self._request()
        self.update()

    def _step(self):
        d = self.target - self.offset
        if abs(d) < 0.5:
            self.offset = self.target
            self.anim.stop()
        else:
            self.offset += d * 0.28
        self._request()
        self.update()

    def _first_x(self):
        return self.width() / 2 + self.offset

    def _visible_range(self, margin=0):
        x0 = self._first_x()
        first = max(0, int((-x0) // self.ITEM_W) - margin)
        last = min(len(self.items) - 1, int((self.width() - x0) // self.ITEM_W) + margin)
        return first, last

    def _request(self):
        if not self.items or not self.isVisible():
            return
        first, last = self._visible_range(margin=8)
        c = self.index if 0 <= self.index < len(self.items) else first
        order = sorted(range(first, last + 1), key=lambda i: abs(i - c))
        self.thumbs.want([self.items[i] for i in order])

    def _thumb_ready(self, path):
        if self.isVisible():
            self.update()

    def showEvent(self, e):
        super().showEvent(e)
        self.offset = self.target
        self._request()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._request()

    def _pixmap(self, path, img):
        d = self.devicePixelRatioF()
        key = (path, id(img), d)
        pm = self.pix.get(key)
        if pm is None:
            bw, bh = round(self.BOX_W * d), round(self.BOX_H * d)
            fw, fh = D.fit_size(img.width(), img.height(), bw, bh, upscale=True)
            pm = QPixmap.fromImage(D.smooth_scaled(img, fw, fh) if (fw, fh) != (img.width(), img.height()) else img)
            pm.setDevicePixelRatio(d)
            self.pix[key] = pm
            while len(self.pix) > 300:
                self.pix.popitem(last=False)
        return pm

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), ui.C_STRIP)
        p.fillRect(0, 0, self.width(), 1, ui.C_LINE)
        if not self.items:
            return
        first, last = self._visible_range()
        x0 = self._first_x()
        top = (self.height() - self.BOX_H) / 2
        for i in range(first, last + 1):
            x = x0 + i * self.ITEM_W + (self.ITEM_W - self.BOX_W) / 2
            box = QRectF(x, top, self.BOX_W, self.BOX_H)
            if i == self.index:
                p.fillRect(box.adjusted(-4, -4, 4, 4), ui.C_STRIP_SEL)
            elif i == self.hover:
                p.fillRect(box.adjusted(-4, -4, 4, 4), ui.C_STRIP_HOV)
            path = self.items[i]
            img = self.thumbs.get(path)
            if img:
                pm = self._pixmap(path, img)
                w, h = pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()
                p.drawPixmap(QPointF(round(x + (self.BOX_W - w) / 2), round(top + (self.BOX_H - h) / 2)), pm)
            else:
                ui.glyph(p, ui.G_PICTURE if img is not False else ui.G_WARN, box.center().x(), box.center().y(), 22,
                         ui.C_STRIP_GLYPH)
            if FO.ext_of(os.path.basename(path)) in FO.VIDEO_EXT:
                c = QPointF(box.left() + 12, box.bottom() - 11)
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(0, 0, 0, 170))
                p.drawEllipse(c, 9, 9)
                ui.glyph(p, ui.G_PLAY, c.x() + 1, c.y(), 9, QColor("#ffffff"))
                p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            if i == self.index:
                p.setPen(QPen(ui.C_ACCENT, 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(box.adjusted(-3, -3, 3, 3))

    def _item_at(self, x):
        i = int((x - self._first_x()) // self.ITEM_W)
        return i if 0 <= i < len(self.items) else -1

    def mouseMoveEvent(self, e):
        h = self._item_at(e.position().x())
        if h != self.hover:
            self.hover = h
            self.setToolTip(os.path.basename(self.items[h]) if h >= 0 else "")
            self.update()

    def leaveEvent(self, e):
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            i = self._item_at(e.position().x())
            if i >= 0:
                self.activated.emit(i)

    def wheelEvent(self, e):
        d = e.angleDelta().y() or e.angleDelta().x()
        if not d:
            return
        n = len(self.items)
        lo, hi = -(n * self.ITEM_W), 0.0
        self.target = max(lo, min(hi, self.target + d / 120.0 * self.ITEM_W * 3))
        self.anim.start()
