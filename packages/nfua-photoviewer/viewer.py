#!/usr/bin/env python3
"""Photo Viewer: a picture viewer in the style of the classic desktop viewers.

One resident process serves every window (run.py hands requests over a local socket),
decodes in background threads, prefetches the neighbours of the shown picture and keeps
a small cache.  See README.md."""

import ctypes
import json
import os
import random
import shutil
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from PyQt6.QtCore import (QEvent, QMimeData, QMimeDatabase, QObject, QPoint, QRect, QSize, Qt, QTimer, QUrl,
                          pyqtSignal, qInstallMessageHandler)
from PyQt6.QtGui import (QAction, QColor, QDrag, QFont, QFontMetrics, QGuiApplication, QIcon, QImage,
                         QImageReader, QImageWriter, QKeySequence, QPainter, QPalette, QShortcut)
from PyQt6.QtWidgets import (QApplication, QCheckBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                             QMenu, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget)

import wire
from wire import CONFIG, DEFAULTS, KEYS
from nfua_common import apps, cli, config, fmt, fonts, instance, paths, recent, theme, winstate
from nfua_common.qt import filedialog     # Open / Make a copy / Copy to: the shell's own dialog (portal)
from nfua_common.qt import mode as qmode
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

import canvas as CV
import decode as D
import folder as FO
import meta
import panels
import store as S
import trashcan
import ui

APP = "Photo Viewer"
LOG = os.environ.get("NFUA_PHOTOVIEWER_LOG") or paths.cache_dir("photoviewer", "error.log")
TRACE = os.environ.get("NFUA_PHOTOVIEWER_TRACE")      # file: log open / flip timings
SPEEDS = (("Slow", 7000), ("Medium", 4000), ("Fast", 2000))

HIDDEN_APPS = ("gwenview", "kolourpaint", "ristretto")   # left out of Open with (Photo Viewer and Paint
                                                         # replace KDE's and XFCE's viewer / paint program)
LOSSLESS_WRITE = {"png", "bmp", "tga", "ppm", "pgm", "pbm", "qoi", "pcx", "xpm", "sgi", "rgb"}
LOSSY_WRITE = {"webp", "heif", "heic", "avif", "jxl", "jp2"}


def log_exception(kind, value, tb):
    import traceback
    text = "".join(traceback.format_exception(kind, value, tb))
    sys.stderr.write(text)
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a") as f:
            f.write(time.strftime("--- %Y-%m-%d %H:%M:%S\n") + text + "\n")
    except OSError:
        pass


_since = {}          # what the file held when we last read or wrote it (the leaf-wise save compares with it)


def load_config():
    global _since
    cfg = dict(DEFAULTS)
    data, err = config.read_checked(CONFIG)
    cfg.update(data)
    _since = config.baseline(data, cfg)
    return cfg


def save_config(cfg):
    """Write only the keys this process changed since it last read or wrote the file; every other
    key stays as the file has it now (an outside edit is never written back as an old value)."""
    global _since
    try:
        _since = config.save_changes(CONFIG, cfg, _since, nested=())
    except (OSError, ValueError):
        pass


def _record_recent(path):
    """Record an opened or saved picture in freedesktop recently-used.xbel."""
    if not path or not os.path.isfile(path):
        return False
    try:
        return bool(recent.record(path, app_name=wire.APP))
    except Exception:
        return False


# ---------------------------------------------------------------- clipboard
class PictureMime(QMimeData):
    """Clipboard data for Ctrl+C: the file (for file managers) and the picture (for
    editors and chats).  The full-size picture is decoded only when something pastes it."""

    def __init__(self, path, image=None, page=0):
        super().__init__()
        self.path, self._image, self.page = path, image, page
        url = QUrl.fromLocalFile(path)
        self.setUrls([url])
        self.setData("x-special/gnome-copied-files", f"copy\n{url.toString()}".encode())
        self.setText(path)

    def hasImage(self):
        return True

    def formats(self):
        f = list(super().formats())
        for x in ("application/x-qt-image", "image/png"):
            if x not in f:
                f.append(x)
        return f

    def hasFormat(self, mime):
        return mime in self.formats()

    def _picture(self):
        if self._image is None or self._image.isNull():
            img = D.decode_full(self.path, self.page)
            self._image = img if img is not None else QImage()
        return self._image

    def retrieveData(self, mime, type_):
        if mime == "application/x-qt-image":
            return self._picture()
        if mime == "image/png":
            from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            self._picture().save(buf, "PNG", 1)
            return ba
        return super().retrieveData(mime, type_)


# ---------------------------------------------------------------- bars
class TopBar(QWidget):
    def __init__(self, win):
        super().__init__(win)
        self.setFixedHeight(32)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 3, 6, 3)
        lay.setSpacing(2)
        self.file_btn = ui.MenuButton("File", self)
        self.open_btn = ui.MenuButton("Open", self)
        self.view_btn = ui.MenuButton("View", self)
        lay.addWidget(self.file_btn)
        lay.addWidget(self.open_btn)
        lay.addWidget(self.view_btn)
        lay.addStretch(1)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), ui.C_BAR)
        p.fillRect(0, self.height() - 1, self.width(), 1, ui.C_LINE)


class BottomBar(QWidget):
    def __init__(self, win):
        super().__init__(win)
        self.setFixedHeight(54)
        B = ui.GlyphButton
        self.percent = ui.PercentButton(self)
        self.zoom = B(ui.G_ZOOM, "Change the display size (wheel)", self)
        self.actual = B(ui.G_ACTUAL, "Actual size (Ctrl+1)", self)
        self.prev = B(ui.G_PREV, "Previous (Left arrow)", self)
        self.play = B(ui.G_PLAY, "Play slide show (F5)", self, size=42, glyph_size=17, round_=True)
        self.next = B(ui.G_NEXT, "Next (Right arrow)", self)
        self.rot_l = B(ui.G_ROT_L, "Rotate counterclockwise (Ctrl+,)", self)
        self.rot_r = B(ui.G_ROT_R, "Rotate clockwise (Ctrl+.)", self)
        self.edit = B(ui.G_EDIT, "Edit in Paint (E)", self)
        self.delete = B(ui.G_DELETE, "Delete (Del)", self, color="red", glyph_size=15)
        self.group = QWidget(self)
        lay = QHBoxLayout(self.group)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        for w in (self.percent, self.zoom, self.actual, ui.Separator(self.group), self.prev, self.play, self.next,
                  ui.Separator(self.group), self.rot_l, self.rot_r, self.edit, ui.Separator(self.group), self.delete):
            w.setParent(self.group)
            lay.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
        self.pages = ui.PageBox(self)
        self.pages.hide()
        self.index_text = ""

    def set_index(self, text):
        self.index_text = text
        self.update()

    def resizeEvent(self, e):
        g = self.group
        g.adjustSize()
        g.move((self.width() - g.width()) // 2, (self.height() - g.height()) // 2)
        self.pages.move(10, (self.height() - self.pages.height()) // 2)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), ui.C_BAR)
        p.fillRect(0, 0, self.width(), 1, ui.C_LINE)
        if self.index_text:
            fm = QFontMetrics(self.font())
            right = self.width() - 14
            if right - fm.horizontalAdvance(self.index_text) > self.group.geometry().right() + 20:
                p.setPen(ui.C_GREY)
                p.drawText(QRect(0, 0, right, self.height()),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self.index_text)


class OverlayBar(QWidget):
    """Controls floating over a full-screen picture or slide show; hide when idle."""

    def __init__(self, win, canvas):
        super().__init__(canvas)
        self.win = win
        # the bar is dark in both modes (#202020 like the full-screen chrome): its buttons and its
        # separator paint with the dark set, never the light mode's black glyphs
        def B(*a, **k):
            return ui.GlyphButton(*a, dark=True, **k)
        self.prev = B(ui.G_PREV, "Previous", self)
        self.play = B(ui.G_PLAY, "Play slide show", self, size=42, glyph_size=17, round_=True)
        self.next = B(ui.G_NEXT, "Next", self)
        self.exit = B(ui.G_FIT, "Exit full screen (Esc)", self)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 12, 6)
        lay.setSpacing(6)
        for w in (self.prev, self.play, self.next, ui.Separator(self, dark=True), self.exit):
            lay.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
        self.adjustSize()
        self.hide()

    def place(self):
        c = self.parentWidget()
        self.adjustSize()
        self.move((c.width() - self.width()) // 2, c.height() - self.height() - 28)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(32, 32, 32, 225))
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 6, 6)


# ---------------------------------------------------------------- the window
class ViewerWindow(QWidget):
    _ids = 0

    def restyle(self):
        """After a dark/light change: caches that hold colours are dropped, painted widgets repaint."""
        self.canvas.checker = None
        self.canvas.k = ui.DK if self.canvas.dark else ui.C
        self.info.restyle()
        for ch in self.findChildren(QWidget):
            ch.update()
        self.update()

    def __init__(self, app):
        super().__init__()
        ViewerWindow._ids += 1
        self.id = ViewerWindow._ids
        self.app = app
        self.store = app.store
        self.cfg = app.cfg
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle(APP)
        self.setMinimumSize(420, 300)
        self.setAcceptDrops(True)
        self.path = None
        self.page = 0
        self.dir = None
        self.items = []
        self.index = -1
        self.dir_stamp = None
        self.listing = None
        self.pending_nav = 0
        self.direction = 1
        self.spare = False
        self.is_full = False
        self.slideshow = False
        self.slide_paused = False
        self.was_maximized = False
        self.normal_geo = None
        self.track = qws.NormalTracker(self)       # the un-maximized place, right under xfwm4
        self.rotating = False
        self.shown_at = 0.0
        self.last_deleted = None
        self.mark = None           # (path, wall clock start, what) while timing
        self.closing = False       # set in closeEvent: late background results are dropped

        self.top = TopBar(self)
        self.canvas = CV.Canvas(self)
        self.canvas.transparency = self.cfg.get("transparency", "checker")
        self.canvas.keep_zoom = bool(self.cfg.get("keep_zoom", False))
        self.canvas.smooth_zoom = bool(self.cfg.get("smooth_zoom", True))
        self.bottom = BottomBar(self)
        self.info = panels.InfoPanel(self)
        self.strip = panels.Filmstrip(app.thumbs, self)
        self.strip.activated.connect(lambda i: self.go_to(i))
        mid = QHBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(0)
        mid.addWidget(self.canvas, 1)
        mid.addWidget(self.info)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.top)
        lay.addLayout(mid, 1)
        lay.addWidget(self.strip)
        lay.addWidget(self.bottom)
        self.info.setVisible(bool(self.cfg.get("info_panel")))
        self.strip.setVisible(bool(self.cfg.get("filmstrip")))
        self.undo_stack = []         # [{kind: delete | move | copy, ...}] newest last
        self.overlay = OverlayBar(self, self.canvas)
        self.zoom_popup = ui.ZoomPopup(self)
        self.zoom_popup.moved.connect(self._zoom_slider)

        b = self.bottom
        b.zoom.clicked.connect(self.show_zoom_popup)
        b.percent.clicked.connect(self.zoom_menu)
        b.actual.clicked.connect(self.toggle_actual)
        b.prev.clicked.connect(lambda: self.navigate(-1))
        b.next.clicked.connect(lambda: self.navigate(1))
        b.play.clicked.connect(self.start_slideshow)
        b.rot_l.clicked.connect(lambda: self.rotate(-1))
        b.rot_r.clicked.connect(lambda: self.rotate(1))
        b.delete.clicked.connect(self.delete_current)
        b.edit.clicked.connect(self.edit_in_paint)
        b.pages.page.connect(self.set_page)
        o = self.overlay
        o.prev.clicked.connect(lambda: self.navigate(-1, user=True))
        o.next.clicked.connect(lambda: self.navigate(1, user=True))
        o.play.clicked.connect(self.toggle_slideshow_play)
        o.exit.clicked.connect(self.leave_full)
        self.top.file_btn.clicked.connect(lambda: self.file_menu(self.top.file_btn))
        self.top.open_btn.clicked.connect(lambda: self.open_menu(self.top.open_btn))
        self.top.view_btn.clicked.connect(lambda: self.view_menu(self.top.view_btn))

        c = self.canvas
        c.double_clicked.connect(self.toggle_full)
        c.context_menu.connect(self.context_menu)
        c.back_button.connect(lambda: self.navigate(-1, user=True))
        c.forward_button.connect(lambda: self.navigate(1, user=True))
        c.zoom_changed.connect(self.update_bar)
        c.need.connect(self.feed_canvas)
        c.activity.connect(self.on_activity)
        c.wheel_nav.connect(lambda d: self.navigate(d, user=True))
        c.drag_out.connect(self.drag_file)
        c.play_clicked.connect(self.play_video)
        c.resized.connect(lambda: self.resize_timer.start())
        if TRACE:
            c.on_painted = self._painted

        self.wait_timer = QTimer(self, singleShot=True, interval=160, timeout=self._wait_long)
        self.full_timer = QTimer(self, singleShot=True, interval=450, timeout=self._idle_full)
        self.resize_timer = QTimer(self, singleShot=True, interval=140, timeout=self._resized)
        self.idle_timer = QTimer(self, singleShot=True, interval=2500, timeout=self._idle)
        self.slide_timer = QTimer(self, singleShot=True, timeout=self._slide_next)
        self._shortcuts()

    # ---------------------------------------------------------------- keys
    def _shortcuts(self):
        def sc(keys, fn):
            for k in keys if isinstance(keys, (list, tuple)) else [keys]:
                s = QShortcut(QKeySequence(k), self)
                s.setContext(Qt.ShortcutContext.WindowShortcut)
                s.activated.connect(fn)
        sc(["PgUp"], lambda: self.navigate(-1, user=True))
        sc(["PgDown"], lambda: self.navigate(1, user=True))
        sc(["Home"], lambda: self.go_to(0))
        sc(["End"], lambda: self.go_to(len(self.items) - 1))
        sc(["Ctrl+PgUp"], lambda: self.set_page(self.page - 1))
        sc(["Ctrl+PgDown"], lambda: self.set_page(self.page + 1))
        sc(["Ctrl+0"], self.fit)
        sc(["Z"], lambda: self.canvas.toggle_fit_actual())
        sc(["I"], lambda: self.toggle_panel("info_panel"))
        sc(["F"], lambda: self.toggle_panel("filmstrip"))
        sc(["M"], lambda: self.transfer_menu(True))
        sc(["C"], lambda: self.transfer_menu(False))
        sc(["Return", "Enter"], self.play_video)
        sc(["Ctrl+9"], self.canvas.fill)
        sc(["Ctrl+1", "Ctrl+Alt+0"], self.actual_size)
        sc(["Ctrl+=", "Ctrl++", "+", "="], lambda: self.canvas.zoom_by(1.25))
        sc(["Ctrl+-", "-"], lambda: self.canvas.zoom_by(0.8))
        sc(["Ctrl+.", "Ctrl+R"], lambda: self.rotate(1))
        sc(["Ctrl+,", "Ctrl+Shift+R", "Ctrl+L"], lambda: self.rotate(-1))
        sc(["Del"], self.delete_current)
        sc(["Ctrl+Z"], self.undo_last)
        sc(["Ctrl+C"], self.copy)
        sc(["Ctrl+Shift+C"], self.copy_path)
        sc(["F11"], self.toggle_full)
        sc(["F5"], self.start_slideshow)
        sc(["Esc"], self.escape)
        sc(["Alt+Return", "Alt+Enter"], self.properties)
        sc(["Ctrl+S"], self.make_copy)
        sc(["Ctrl+O"], self.open_dialog)
        sc(["Ctrl+E"], self.show_in_folder)
        sc(["E"], self.edit_in_paint)
        sc(["Ctrl+W", "Ctrl+Q"], self.close)
        sc(["Space"], self.space)

    def keyPressEvent(self, e):
        k = e.key()
        mods = e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if mods == Qt.KeyboardModifier.NoModifier and k in (Qt.Key.Key_Left, Qt.Key.Key_Right,
                                                              Qt.Key.Key_Up, Qt.Key.Key_Down):
            step = 0.12 * max(self.canvas.box())
            d = {Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0),
                 Qt.Key.Key_Up: (0, -step), Qt.Key.Key_Down: (0, step)}[k]
            if not self.slideshow and self.canvas.pannable():
                self.canvas.pan(*d)                  # zoomed in: arrows only move the view
            elif k in (Qt.Key.Key_Left, Qt.Key.Key_Right):
                self.navigate(-1 if k == Qt.Key.Key_Left else 1, user=True)
            elif self.page_count() > 1:
                self.set_page(self.page + (1 if k == Qt.Key.Key_Down else -1))
            return
        super().keyPressEvent(e)

    def space(self):
        if self.slideshow:
            self.toggle_slideshow_play()
        else:
            self.canvas.toggle_anim_pause()

    def escape(self):
        if self.slideshow or self.is_full:
            self.leave_full()

    # ---------------------------------------------------------------- opening
    def open_path(self, path, t0=None):
        path = os.path.abspath(path)
        if os.path.isdir(path):
            items = FO.list_images(path, videos=self.cfg.get("show_videos", True))
            if not items:
                self.dir = path
                self.items, self.index, self.path = [], -1, None
                self.setWindowTitle(APP)
                self.canvas.show_message("There are no pictures in this folder.", path)
                self.update_bar()
                return
            path = items[0]
        self.page = 0
        self.path = path
        d = os.path.dirname(path)
        if d != self.dir or path not in self.items:
            self.dir = d
            self.items = [path]
            self.index = 0
            self.relist()
        else:
            self.index = self.items.index(path)
        self.show_current(t0, "open")
        _record_recent(path)

    def relist(self):
        """List the folder in the background (network folders can be slow)."""
        d, keep = self.dir, self.path
        videos = self.cfg.get("show_videos", True)
        self.dir_stamp = FO.folder_stamp(d)
        token = object()
        self.listing = token

        def work():
            try:
                items = FO.list_images(d, include=keep, videos=videos)
            except Exception:
                items = None
            self.app.bridge.call.emit(lambda: self._listed(token, d, items))
        threading.Thread(target=work, daemon=True, name="list").start()

    def _listed(self, token, d, items):
        if self.closing:
            return
        if token is not self.listing or d != self.dir or items is None:
            return
        self.listing = None
        cur = self.path
        if cur is not None and cur not in items and os.path.exists(cur):
            items.append(cur)
        self.items = items
        self.index = items.index(cur) if cur in items else min(max(self.index, 0), len(items) - 1)
        if self.pending_nav:
            n, self.pending_nav = self.pending_nav, 0
            self.navigate(n)
        else:
            self.prefetch()
            self.update_bar()
            self.refresh_panels()

    def page_count(self):
        pic = self.canvas.pic
        return pic.pages if pic is not None and pic.ok and pic.path == self.path else 1

    def navigate(self, delta, user=False):
        if self.listing is not None:
            self.pending_nav += delta
            return
        if not self.items:
            return
        self.direction = 1 if delta > 0 else -1
        if FO.folder_stamp(self.dir) != self.dir_stamp and self.dir_stamp is not None:
            self.relist()                             # the folder changed: list it again
        n = len(self.items)
        if self.slideshow and self.cfg.get("shuffle") and n > 2:
            i = self.index
            while i == self.index:
                i = random.randrange(n)
        else:
            i = self.index + delta
            if not 0 <= i < n:
                if self.slideshow and not self.cfg.get("loop", True):
                    self.leave_full()
                    return
                i %= n
        if user and self.slideshow:
            self.slide_timer.start(self.cfg.get("slideshow_speed", 4000))
        self.index = i
        self.path = self.items[i]
        self.page = 0
        self.show_current()

    def go_to(self, i):
        if self.listing is not None or not self.items:
            return
        i = max(0, min(i, len(self.items) - 1))
        self.direction = 1 if i >= self.index else -1
        self.index = i
        self.path = self.items[i]
        self.page = 0
        self.show_current()

    def set_page(self, page):
        n = self.page_count()
        if n <= 1 or not 0 <= page < n or page == self.page:
            return
        self.page = page
        self.show_current()

    def _painted(self, pic):
        m = self.mark
        if m is None or pic.path != m[0] or pic.interim:
            return
        self.mark = None
        ms = (time.time() - m[1]) * 1000
        try:
            with open(TRACE, "a") as f:
                f.write(f"{m[2]}\t{ms:.1f}\t{os.path.basename(pic.path)}\t{pic.width}x{pic.height}\n")
        except OSError:
            pass

    def show_current(self, t0=None, what="flip"):
        path, page = self.path, self.page
        if path is None:
            return
        if TRACE:
            self.mark = (path, t0 or time.time(), what)
        self.setWindowTitle(f"{os.path.basename(path)} - {APP}")
        box = self.canvas.box()
        pic = self.store.get(path, page, check=True)
        if pic is not None and (pic.error is not None or self.store.fits(pic, box)):
            self.wait_timer.stop()
            self.canvas.show_picture(pic)
        else:
            if pic is not None and pic.ok:
                self.canvas.show_picture(pic)        # made for another size: shown until the new one
            else:
                self.canvas.set_waiting(True, path)
                self.wait_timer.start()
        self.store.request(self.id, path, box, page, S.P_CURRENT)
        self.prefetch()
        self.update_bar()
        self.refresh_panels()
        self.shown_at = time.monotonic()
        self.full_timer.start()

    def _wait_long(self):
        cur = self.canvas.pic
        if self.canvas.waiting and (cur is None or cur.path != self.path or cur.page != self.page):
            self.canvas.clear_for_wait()

    def prefetch(self):
        if self.path is None:
            return
        box = self.canvas.box()
        keys = [(self.path, self.page)]
        n = len(self.items)
        if n > 1 and self.listing is None and 0 <= self.index < n:
            d = self.direction
            order = [(d, S.P_NEAR), (2 * d, S.P_NEAR + 1), (-d, S.P_NEAR + 1)]
            if self.slideshow:
                order = [(1, S.P_NEAR)]
            for off, prio in order:
                p = self.items[(self.index + off) % n]
                if (p, 0) in keys:
                    continue
                keys.append((p, 0))
                self.store.request(self.id, p, box, 0, prio)
        self.store.want(self.id, keys, current=(self.path, self.page))

    def on_store_update(self, path):
        if path != self.path:
            return
        pic = self.store.get(path, self.page)
        if pic is None:
            return
        same = self.canvas.pic is not None and self.canvas.pic.path == path and self.canvas.pic.page == self.page
        self.wait_timer.stop()
        self.canvas.show_picture(pic, keep_view=same)
        self.update_bar()
        if self.info.isVisible():
            self.info.show_picture(self.path, pic)
        if not self.store.fits(pic, self.canvas.box()) and pic.ok:
            self.store.request(self.id, path, self.canvas.box(), self.page, S.P_CURRENT)

    def on_region(self, job):
        if job.info.get("owner") != self.id:
            return
        self.canvas.set_region(job.info["path"], job.info["scale"], job.info["rect"], job.result)

    def feed_canvas(self):
        """The canvas wants a sharper picture for its zoom."""
        w = self.canvas.wants()
        pic = self.canvas.pic
        if w is None or pic is None:
            return
        if w == "full":
            self.store.request_full(pic.path, pic.page, prio=S.P_FULL)
        elif w == "mips":
            self.store.request_mips(pic)
        else:
            _, z, rect = w
            self.store.request_region(self.id, pic, z, rect, None)

    def _idle_full(self):
        pic = self.canvas.pic
        if pic is not None and pic.ok and pic.path == self.path and not self.slideshow:
            self.store.request_full(pic.path, pic.page, prio=S.P_NEAR + 1)

    def _resized(self):
        if self.path is not None:
            self.store.request(self.id, self.path, self.canvas.box(), self.page, S.P_CURRENT)
        self.overlay.place()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.resize_timer.start()
        self.overlay.place()

    # ---------------------------------------------------------------- bar state
    def update_bar(self):
        c = self.canvas
        ok = c.pic_ok()
        b = self.bottom
        fit = c.is_fit()
        if not ok or fit:
            b.actual.set_glyph(ui.G_ACTUAL, "Actual size (Ctrl+1)")
        else:
            b.actual.set_glyph(ui.G_FIT, "Fit to window (Ctrl+0)")
        can_actual = ok and not (fit and abs(c.fit_scale() - 1.0) < 1e-6)
        b.actual.setEnabled(can_actual)
        b.zoom.setEnabled(ok)
        b.percent.setEnabled(ok)
        b.percent.setText(ui.pct(c.eff_zoom()) if ok else "")
        many = len(self.items) > 1
        for w in (b.prev, b.next, b.play):
            w.setEnabled(many or (w is b.play and bool(self.items)))
        have = self.path is not None and bool(self.items)
        for w in (b.rot_l, b.rot_r):
            w.setEnabled(ok)
        b.edit.setEnabled(self.can_paint())
        b.delete.setEnabled(have and not (self.canvas.pic is not None and self.canvas.pic.error is not None
                                          and self.canvas.pic.error.kind == "missing"))
        n = self.page_count()
        if n > 1:
            b.pages.set_pages(self.page, n)
            b.pages.show()
        else:
            b.pages.hide()
        if self.items and 0 <= self.index < len(self.items) and self.listing is None:
            b.set_index(f"{self.index + 1} of {len(self.items)}")
        else:
            b.set_index("")
        if self.zoom_popup.isVisible():
            self._sync_popup()

    # ---------------------------------------------------------------- zoom controls
    def _zoom_range(self):
        c = self.canvas
        return c.min_zoom(), c.max_zoom()

    def _sync_popup(self):
        lo, hi = self._zoom_range()
        z = self.canvas.eff_zoom()
        import math
        v = 0.0 if hi <= lo else math.log(z / lo) / math.log(hi / lo)
        self.zoom_popup.set_value(v, ui.pct(z))

    def show_zoom_popup(self):
        if not self.canvas.pic_ok():
            return
        btn = self.bottom.zoom
        self._sync_popup()
        g = btn.mapToGlobal(QPoint(btn.width() // 2, 0))
        self.zoom_popup.move(g.x() - self.zoom_popup.width() // 2, g.y() - self.zoom_popup.height() - 4)
        self.zoom_popup.show()

    def _zoom_slider(self, v):
        lo, hi = self._zoom_range()
        z = lo * (hi / lo) ** v if hi > lo else lo
        self.canvas.set_zoom(z, toast=False)
        self._sync_popup()

    def toggle_actual(self):
        c = self.canvas
        vw, vh = c.box()
        if c.is_fit():
            c.actual_size((vw / 2, vh / 2))
        else:
            self.fit()

    def zoom_menu(self):
        c = self.canvas
        if not c.pic_ok():
            return
        m = QMenu(self)
        z = c.eff_zoom()
        vw, vh = c.box()
        mid = (vw / 2, vh / 2)
        self._act(m, "Fit to window", self.fit, "Ctrl+0", checked=c.is_fit())
        self._act(m, "Fill window", c.fill, "Ctrl+9")
        m.addSeparator()
        for p in (25, 50, 100, 200, 400, 800):
            ok = c.min_zoom() <= p / 100 <= c.max_zoom() + 1e-9
            self._act(m, f"{p}%" + ("   (actual size)" if p == 100 else ""),
                      lambda p=p: c.animate_zoom(p / 100, mid), "Ctrl+1" if p == 100 else None,
                      checked=not c.is_fit() and abs(z - p / 100) < 1e-6, enabled=ok)
        m.addSeparator()
        self._act(m, "Keep zoom when changing pictures", lambda: self._toggle_zoom_opt("keep_zoom"),
                  checked=c.keep_zoom)
        self._act(m, "Smooth zooming", lambda: self._toggle_zoom_opt("smooth_zoom"), checked=c.smooth_zoom)
        btn = self.bottom.percent
        m.exec(btn.mapToGlobal(QPoint(0, 0)) - QPoint(0, m.sizeHint().height()))

    def _toggle_zoom_opt(self, key):
        val = not bool(self.cfg.get(key, key == "smooth_zoom"))
        self._set_cfg(key, val)
        for w in self.app.windows:
            setattr(w.canvas, key, val)

    def fit(self):
        self.canvas.fit()

    def actual_size(self):
        self.canvas.actual_size()

    # ---------------------------------------------------------------- full screen / slide show
    def toggle_full(self):
        if self.is_full or self.slideshow:
            self.leave_full()
        else:
            self.enter_full()

    def enter_full(self):
        if self.is_full:
            return
        self.was_maximized = self.isMaximized()
        if not self.was_maximized:
            self.normal_geo = self.geometry()
        self.is_full = True
        self._full_ui(True)
        self.showFullScreen()

    def leave_full(self):
        if self.slideshow:
            self.stop_slideshow()
        if not self.is_full:
            return
        self.is_full = False
        self._full_ui(False)
        if self.was_maximized:
            self.showMaximized()
        else:
            self.showNormal()
            if self.normal_geo is not None:
                self.setGeometry(self.normal_geo)
        self.canvas.update()

    def _full_ui(self, on):
        """Bars, panels, black background and cursor for full screen (on) or the window."""
        self.canvas.dark = on
        for w in (self.top, self.bottom):
            w.setVisible(not on)
        if on:
            self.info.hide()
            self.strip.hide()
            self.on_activity()
        else:
            self.info.setVisible(bool(self.cfg.get("info_panel")))
            self.strip.setVisible(bool(self.cfg.get("filmstrip")))
            self.refresh_panels()
            self.overlay.hide()
            self.canvas.unsetCursor()
            self.idle_timer.stop()
        self.canvas.update()

    def _sync_full(self, old_state):
        """The window manager changed full screen itself (XFCE's Alt+F11, KWin's window
        menu ...): follow it, so bars, Esc and double-click keep working."""
        fs = bool(self.windowState() & Qt.WindowState.WindowFullScreen)
        if fs == self.is_full or self.closing:
            return
        if fs:
            self.was_maximized = bool(old_state & Qt.WindowState.WindowMaximized)
            self.normal_geo = None                # the window manager puts the window back itself
            self.is_full = True
            self._full_ui(True)
        else:
            if self.slideshow:
                self.stop_slideshow()
            self.is_full = False
            self._full_ui(False)

    def on_activity(self):
        if not self.is_full:
            return
        if self.canvas.cursor().shape() == Qt.CursorShape.BlankCursor:
            self.canvas.unsetCursor()
            self.canvas._update_cursor()
        playing = self.slideshow and not self.slide_paused
        self.overlay.play.set_glyph(ui.G_PAUSE if playing else ui.G_PLAY,
                                    "Pause (Space)" if playing else "Play slide show (F5)")
        self.overlay.place()
        self.overlay.show()
        self.overlay.raise_()
        self.idle_timer.start()

    def _idle(self):
        if not self.is_full:
            return
        if self.overlay.underMouse():
            self.idle_timer.start()
            return
        self.overlay.hide()
        self.canvas.setCursor(Qt.CursorShape.BlankCursor)

    def start_slideshow(self):
        if not self.items:
            return
        if self.slideshow:
            return
        self.enter_full()
        self.slideshow = True
        self.slide_paused = False
        self.canvas.slideshow = True
        self.canvas.fit()
        self.slide_timer.start(self.cfg.get("slideshow_speed", 4000))
        self.prefetch()
        self.on_activity()
        self.canvas.flash("Slide show — Esc to stop, Space to pause", 1600)

    def stop_slideshow(self):
        self.slideshow = False
        self.canvas.slideshow = False
        self.slide_timer.stop()
        self.prefetch()

    def toggle_slideshow_play(self):
        if not self.slideshow:
            self.start_slideshow()
            return
        self.slide_paused = not self.slide_paused
        if self.slide_paused:
            self.slide_timer.stop()
            self.canvas.flash("Paused")
        else:
            self.slide_timer.start(self.cfg.get("slideshow_speed", 4000))
            self.canvas.flash("Playing")
        self.on_activity()

    def _slide_next(self):
        if not self.slideshow or self.slide_paused:
            return
        n = len(self.items)
        if n > 1:
            nxt = self.items[(self.index + 1) % n]
            pic = self.store.get(nxt, 0)
            if pic is None and self.store.jobs.get(("decode", nxt, 0)) is not None:
                self.slide_timer.start(120)          # not decoded yet: wait a little, no blank frame
                return
            self.canvas.start_fade()
            self.navigate(1)
        self.slide_timer.start(self.cfg.get("slideshow_speed", 4000))

    def slideshow_menu(self, pos):
        m = QMenu(self)
        self._act(m, "Pause" if not self.slide_paused else "Play", self.toggle_slideshow_play, "Space")
        self._act(m, "Next", lambda: self.navigate(1, user=True), "Right")
        self._act(m, "Back", lambda: self.navigate(-1, user=True), "Left")
        m.addSeparator()
        self._act(m, "Shuffle", lambda: self._set_cfg("shuffle", not self.cfg.get("shuffle")),
                  checked=self.cfg.get("shuffle"))
        self._act(m, "Loop", lambda: self._set_cfg("loop", not self.cfg.get("loop", True)),
                  checked=self.cfg.get("loop", True))
        m.addSeparator()
        for name, ms in SPEEDS:
            self._act(m, f"Slide show speed: {name}", lambda ms=ms: self._set_speed(ms),
                      checked=self.cfg.get("slideshow_speed") == ms)
        m.addSeparator()
        self._act(m, "Exit", self.leave_full, "Esc")
        m.exec(pos)

    def _set_speed(self, ms):
        self._set_cfg("slideshow_speed", ms)
        if self.slideshow and not self.slide_paused:
            self.slide_timer.start(ms)

    def _set_cfg(self, key, value):
        self.cfg[key] = value
        save_config(self.cfg)

    # ---------------------------------------------------------------- menus
    def _act(self, menu, text, fn, shortcut=None, checked=None, enabled=True):
        a = QAction(text, menu)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
            a.setShortcutVisibleInContextMenu(True)
        if checked is not None:
            a.setCheckable(True)
            a.setChecked(bool(checked))
        a.setEnabled(enabled)
        a.triggered.connect(lambda _=False: fn())
        menu.addAction(a)
        return a

    def file_menu(self, btn):
        m = QMenu(self)
        have = self.path is not None and os.path.exists(self.path or "")
        self._act(m, "Open...", self.open_dialog, "Ctrl+O")
        self._act(m, "Make a copy...", self.make_copy, "Ctrl+S", enabled=have)
        self._act(m, "Copy", self.copy, "Ctrl+C", enabled=have)
        self._act(m, "Copy as path", self.copy_path, "Ctrl+Shift+C", enabled=have)
        self._act(m, "Show in folder", self.show_in_folder, "Ctrl+E", enabled=have)
        self._act(m, "Edit in Paint", self.edit_in_paint, "E", enabled=self.can_paint())
        m.addSeparator()
        self._act(m, "Move to...", lambda: self.transfer_menu(True), "M", enabled=have)
        self._act(m, "Copy to...", lambda: self.transfer_menu(False), "C", enabled=have)
        self._act(m, "Delete", self.delete_current, "Del", enabled=have)
        if self.undo_stack:
            self._act(m, self._undo_text(), self.undo_last, "Ctrl+Z")
        m.addSeparator()
        self._act(m, "Properties", self.properties, "Alt+Return", enabled=have)
        m.addSeparator()
        self._act(m, "Exit", self.close, "Ctrl+W")
        m.exec(btn.mapToGlobal(QPoint(0, btn.height())))

    def open_menu(self, btn):
        m = QMenu(self)
        self._fill_open_with(m)
        m.exec(btn.mapToGlobal(QPoint(0, btn.height())))

    def _fill_open_with(self, m):
        have = self.path is not None and os.path.exists(self.path or "")
        apps = self.app.apps_for(self.path) if have else []
        for name, desktop in apps:
            self._act(m, ui.amp(name), lambda d=desktop: self.launch(d))
        if not apps:
            a = m.addAction("No other programs found")
            a.setEnabled(False)
        m.addSeparator()
        self._act(m, "Show in folder", self.show_in_folder, "Ctrl+E", enabled=have)

    def context_menu(self, pos):
        if self.slideshow:
            self.slideshow_menu(pos)
            return
        m = QMenu(self)
        have = self.path is not None and os.path.exists(self.path or "")
        ok = self.canvas.pic_ok()
        sub = m.addMenu("Open with")
        self._fill_open_with(sub)
        sub.setEnabled(have)
        self._act(m, "Show in folder", self.show_in_folder, "Ctrl+E", enabled=have)
        self._act(m, "Edit in Paint", self.edit_in_paint, "E", enabled=self.can_paint())
        m.addSeparator()
        self._act(m, "Copy", self.copy, "Ctrl+C", enabled=have)
        self._act(m, "Copy as path", self.copy_path, "Ctrl+Shift+C", enabled=have)
        self._act(m, "Make a copy...", self.make_copy, "Ctrl+S", enabled=have)
        mv = m.addMenu("Move to")
        self._fill_transfer(mv, True)
        cp = m.addMenu("Copy to")
        self._fill_transfer(cp, False)
        if self.canvas.pic is not None and self.canvas.pic.ok and self.canvas.pic.video:
            self._act(m, "Play video", self.play_video, "Enter")
        m.addSeparator()
        self._act(m, "Rotate clockwise", lambda: self.rotate(1), "Ctrl+.", enabled=ok)
        self._act(m, "Rotate counterclockwise", lambda: self.rotate(-1), "Ctrl+,", enabled=ok)
        m.addSeparator()
        zm = m.addMenu("Zoom")
        zm.setEnabled(ok)
        self._act(zm, "Fit to window", self.fit, "Ctrl+0", enabled=ok)
        self._act(zm, "Actual size", self.actual_size, "Ctrl+1", enabled=ok)
        self._act(zm, "Fill window", self.canvas.fill, "Ctrl+9", enabled=ok)
        self._act(zm, "Fit / actual size", self.canvas.toggle_fit_actual, "Z", enabled=ok)
        zm.addSeparator()
        self._act(zm, "Keep zoom when changing pictures", lambda: self._toggle_zoom_opt("keep_zoom"),
                  checked=self.canvas.keep_zoom)
        self._act(zm, "Smooth zooming", lambda: self._toggle_zoom_opt("smooth_zoom"),
                  checked=self.canvas.smooth_zoom)
        self._act(m, "Full screen", self.toggle_full, "F11", checked=self.is_full)
        self._act(m, "Play slide show", self.start_slideshow, "F5", enabled=bool(self.items))
        if self.canvas.anim is not None:
            self._act(m, "Pause animation", self.canvas.toggle_anim_pause, "Space", checked=self.canvas.anim_paused)
        bg = m.addMenu("Transparent areas")
        for key, label in (("checker", "Checkerboard"), ("dark", "Dark"), ("light", "Light")):
            self._act(bg, label, lambda k=key: self.set_transparency(k), checked=self.canvas.transparency == key)
        m.addSeparator()
        self._act(m, "Delete", self.delete_current, "Del", enabled=have)
        m.addSeparator()
        self._act(m, "Properties", self.properties, "Alt+Return", enabled=have)
        m.exec(pos)

    def set_transparency(self, key):
        self._set_cfg("transparency", key)
        for w in self.app.windows:
            w.canvas.transparency = key
            w.canvas.update()

    # ---------------------------------------------------------------- actions
    def launch(self, desktop):
        if self.path:
            launch(["gio", "launch", desktop, self.path])

    def can_paint(self):
        pic = self.canvas.pic
        return bool(self.path and os.path.exists(self.path) and paint_command()
                    and not (pic is not None and pic.ok and pic.video))

    def edit_in_paint(self):
        """Open the current picture in Paint (its own program) to crop or edit it.
        When Paint saves it, the viewer shows the new version as soon as it is active again."""
        if not self.can_paint():
            return
        launch(paint_command() + [self.path])
        self.canvas.flash("Opening in Paint")

    def show_in_folder(self):
        if not self.path:
            return
        launch(apps.run_args("nfua-explorer", "--select", self.path) or ["xdg-open", os.path.dirname(self.path)])

    def copy(self):
        if not self.path or not os.path.exists(self.path):
            return
        pic = self.canvas.pic
        img = None
        if pic is not None and pic.ok and pic.path == self.path:
            if pic.full is not None:
                img = pic.full
            elif pic.preview is not None and pic.preview.width() >= pic.width:
                img = pic.preview
            if pic.frames > 1:
                img = pic.preview
        QGuiApplication.clipboard().setMimeData(PictureMime(self.path, img, self.page))
        self.canvas.flash("Copied")

    def copy_path(self):
        if self.path:
            QGuiApplication.clipboard().setText(self.path)
            self.canvas.flash("Path copied")

    def make_copy(self):
        if not self.path or not os.path.exists(self.path):
            return
        base, ext = os.path.splitext(os.path.basename(self.path))
        dest = filedialog.save(self, "Make a copy", folder=os.path.dirname(self.path), name=f"{base} - Copy{ext}",
                               filters=f"Pictures (*{ext});;All files (*)")
        if not dest:
            return
        try:
            if os.path.realpath(dest) == os.path.realpath(self.path):
                raise OSError("A file cannot be copied onto itself.")
            shutil.copy2(self.path, dest)
            meta.copy_xattrs(self.path, dest)
            _record_recent(dest)
        except OSError as e:
            QMessageBox.warning(self, APP, f"The copy could not be made.\n\n{e}")

    def open_dialog(self):
        start = self.dir or os.path.expanduser("~/Pictures")
        exts = " ".join(f"*.{e}" for e in sorted(FO.ALL_EXT))
        path = filedialog.open(self, "Open", folder=start, filters=f"Pictures ({exts});;All files (*)")
        if path:
            self.open_path(path)

    def delete_current(self):
        path = self.path
        if not path or not os.path.lexists(path):
            return
        try:
            when = trashcan.move_to_trash(path)
        except trashcan.TrashError as e:
            QMessageBox.warning(self, APP, f"{os.path.basename(path)} could not be moved to the Recycle Bin.\n\n{e}")
            return
        self.last_deleted = (path, when)
        self._push_undo({"kind": "delete", "path": path, "when": when})
        if self._gone(path, "Ctrl+Z puts the deleted picture back."):
            self.canvas.flash("Moved to the Recycle Bin — Ctrl+Z to undo", 1800)

    def _gone(self, path, hint=""):
        """`path` left the folder: show the next picture.  False when none is left."""
        self.store.forget(path)
        if path in self.items:
            i = self.items.index(path)
            self.items.pop(i)
            self.index = min(i, len(self.items) - 1)
        self.dir_stamp = FO.folder_stamp(self.dir)
        if not self.items:
            self.path = None
            self.index = -1
            self.setWindowTitle(APP)
            self.canvas.show_message("There are no more pictures in this folder.", hint)
            self.update_bar()
            self.refresh_panels()
            return False
        self.path = self.items[self.index]
        self.page = 0
        self.show_current()
        return True

    def undo_delete(self):
        if not self.last_deleted:
            return
        path, when = self.last_deleted
        try:
            trashcan.restore(path, when)
        except trashcan.TrashError as e:
            QMessageBox.warning(self, APP, f"{os.path.basename(path)} could not be put back.\n\n{e}")
            return
        self.last_deleted = None
        self._back_in_folder(path)
        self.canvas.flash("Restored")

    def _back_in_folder(self, path):
        """A file came back (undo): show it."""
        if os.path.dirname(path) == self.dir:
            self.path = path
            if path not in self.items:
                self.items.append(path)
            self.index = self.items.index(path)
            self.relist()
            self.show_current()
        else:
            self.open_path(path)

    # ---------------------------------------------------------------- undo
    def _push_undo(self, rec):
        self.undo_stack.append(rec)
        del self.undo_stack[:-20]

    def _undo_text(self):
        r = self.undo_stack[-1]
        name = os.path.basename(r.get("path") or r.get("src") or r.get("dst"))
        name = ui.amp(name)                                  # a menu entry: '&' shown as it is
        return {"delete": f"Undo delete of {name}", "move": f"Undo move of {name}",
                "copy": f"Undo copy of {name}"}[r["kind"]]

    def undo_last(self):
        if not self.undo_stack:
            return
        r = self.undo_stack[-1]
        if r["kind"] == "delete":
            self.last_deleted = (r["path"], r["when"])
            self.undo_delete()
            if self.last_deleted is None:
                self.undo_stack.pop()
            return
        if r["kind"] == "move":
            src, dst = r["src"], r["dst"]
            if os.path.lexists(src) or not os.path.lexists(dst):
                QMessageBox.warning(self, APP, f"{os.path.basename(src)} can't be moved back: "
                                    f"{'a file of that name is there again' if os.path.lexists(src) else 'it is gone'}.")
                self.undo_stack.pop()
                return
            self.undo_stack.pop()
            self._run_transfer(dst, os.path.dirname(src), True, os.path.basename(src), undoing=True)
            return
        if r["kind"] == "copy":
            self.undo_stack.pop()
            dst = r["dst"]
            try:
                trashcan.move_to_trash(dst)
            except trashcan.TrashError as e:
                QMessageBox.warning(self, APP, f"The copy {os.path.basename(dst)} could not be removed.\n\n{e}")
                return
            if os.path.dirname(dst) == self.dir:
                self._gone(dst)
            self.canvas.flash(f"Copy removed (in the Recycle Bin)")

    # ---------------------------------------------------------------- move / copy to a folder
    def _targets(self):
        return [t for t in self.cfg.get("targets", []) if isinstance(t, str)]

    def _remember_target(self, d):
        t = [x for x in self._targets() if x != d]
        self._set_cfg("targets", ([d] + t)[:9])

    def _fill_transfer(self, m, move):
        have = self.path is not None and os.path.exists(self.path or "")
        for i, d in enumerate(self._targets()):
            label = f"&{i + 1}   {ui.amp(os.path.basename(d.rstrip('/')) or d)}"
            a = self._act(m, label, lambda d=d: self.transfer(d, move), enabled=have and os.path.isdir(d)
                          and d != self.dir)
            a.setToolTip(d)
            a.setStatusTip(d)
        if self._targets():
            m.addSeparator()
        self._act(m, "Choose folder...", lambda: self.transfer(None, move), enabled=have)
        if self._targets():
            self._act(m, "Forget these folders", lambda: self._set_cfg("targets", []))
        m.setToolTipsVisible(True)

    def transfer_menu(self, move):
        """M / C: the remembered folders as a menu; a number key picks one."""
        if not self.path:
            return
        m = QMenu(self)
        m.setTitle("Move to" if move else "Copy to")
        head = m.addAction(("Move " if move else "Copy ") + ui.amp(os.path.basename(self.path)) + " to:")
        head.setEnabled(False)
        m.addSeparator()
        self._fill_transfer(m, move)
        c = self.canvas
        m.exec(c.mapToGlobal(QPoint(c.width() // 2 - 120, c.height() // 2 - 80)))

    def transfer(self, dest_dir, move):
        src = self.path
        if not src or not os.path.exists(src):
            return
        if dest_dir is None:
            start = self._targets()[0] if self._targets() else os.path.dirname(src)
            dest_dir = filedialog.folder(self, "Move to" if move else "Copy to", folder=start)
            if not dest_dir:
                return
        dest_dir = os.path.abspath(dest_dir)
        if dest_dir == os.path.dirname(os.path.abspath(src)):
            self.canvas.flash("It is already in that folder")
            return
        name = os.path.basename(src)
        dst = os.path.join(dest_dir, name)
        replace = False
        if os.path.lexists(dst):
            box = QMessageBox(self)
            box.setWindowTitle(APP)
            box.setIcon(QMessageBox.Icon.Question)
            box.setText(f"The folder already has a file named {name}.")
            rep_b = box.addButton("Replace (old one to the Recycle Bin)", QMessageBox.ButtonRole.AcceptRole)
            both_b = box.addButton("Keep both", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(both_b)
            box.exec()
            if box.clickedButton() is rep_b:
                replace = True
            elif box.clickedButton() is both_b:
                name = unique_name(dest_dir, name)
            else:
                return
        self._remember_target(dest_dir)
        self._run_transfer(src, dest_dir, move, name, replace=replace)

    def _run_transfer(self, src, dest_dir, move, name, replace=False, undoing=False):
        dst = os.path.join(dest_dir, name)
        self.canvas.set_waiting(True)

        def work():
            err = None
            try:
                if replace and os.path.lexists(dst):
                    trashcan.move_to_trash(dst)
                transfer_file(src, dst, move)
            except Exception as e:                  # noqa: BLE001 - reported
                err = e
            self.app.bridge.call.emit(lambda: self._transferred(src, dst, move, err, undoing))
        threading.Thread(target=work, daemon=True, name="transfer").start()

    def _transferred(self, src, dst, move, err, undoing):
        if self.closing:
            return
        self.canvas.set_waiting(False)
        verb = "moved" if move else "copied"
        if err is not None:
            QMessageBox.warning(self, APP, f"{os.path.basename(src)} could not be {verb}.\n\n{err}")
            return
        self.app.thumbs.forget(src)
        if undoing:
            self._back_in_folder(dst)
            self.canvas.flash("Moved back")
            return
        self._push_undo({"kind": "move", "src": src, "dst": dst} if move else {"kind": "copy", "dst": dst})
        where = os.path.basename(os.path.dirname(dst)) or os.path.dirname(dst)
        if move and os.path.dirname(src) == self.dir:
            self._gone(src)
        elif os.path.dirname(dst) == self.dir:
            self.relist()
        _record_recent(dst)
        self.canvas.flash(f"{'Moved' if move else 'Copied'} to {where} — Ctrl+Z to undo", 2000)

    # ---------------------------------------------------------------- panels, view menu, video
    def toggle_panel(self, key):
        on = not bool(self.cfg.get(key))
        self._set_cfg(key, on)
        if self.is_full:
            return
        (self.info if key == "info_panel" else self.strip).setVisible(on)
        self.refresh_panels()

    def refresh_panels(self):
        if self.info.isVisible():
            self.info.show_picture(self.path, self.store.get(self.path, self.page) if self.path else None)
        if self.strip.isVisible():
            self.strip.set_items(self.items, self.index)

    def view_menu(self, btn):
        m = QMenu(self)
        self._act(m, "Info panel", lambda: self.toggle_panel("info_panel"), "I", checked=self.cfg.get("info_panel"))
        self._act(m, "Filmstrip", lambda: self.toggle_panel("filmstrip"), "F", checked=self.cfg.get("filmstrip"))
        self._act(m, "Show video clips with the pictures", self.toggle_videos,
                  checked=self.cfg.get("show_videos", True))
        m.addSeparator()
        self._act(m, "Full screen", self.toggle_full, "F11", checked=self.is_full)
        self._act(m, "Play slide show", self.start_slideshow, "F5", enabled=bool(self.items))
        m.addSeparator()
        bg = m.addMenu("Transparent areas")
        for key, label in (("checker", "Checkerboard"), ("dark", "Dark"), ("light", "Light")):
            self._act(bg, label, lambda k=key: self.set_transparency(k), checked=self.canvas.transparency == key)
        m.exec(btn.mapToGlobal(QPoint(0, btn.height())))

    def toggle_videos(self):
        self._set_cfg("show_videos", not self.cfg.get("show_videos", True))
        if self.dir:
            self.relist()

    def play_video(self):
        pic = self.canvas.pic
        if pic is None or not pic.ok or not pic.video or not self.path:
            return
        if self.slideshow:
            self.toggle_slideshow_play() if not self.slide_paused else None
        launch(["xdg-open", self.path])
        self.canvas.flash("Playing in the video player")

    def rotate(self, q):
        pic = self.canvas.pic
        path = self.path
        if pic is None or not pic.ok or pic.path != path or self.rotating:
            return
        kind = rotation_kind(pic)
        name = os.path.basename(path)
        if kind == "view":
            self.store.turn(path, q, saved=False)
            self.canvas.flash(f"Turned on screen only: {describe_kind(pic)} files can't be saved turned", 2600)
            return
        if not os.access(path, os.W_OK):
            self.store.turn(path, q, saved=False)
            self.canvas.flash("Turned on screen only: the file is read-only", 2400)
            return
        if kind == "lossy" and self.cfg.get("ask_lossy", True):
            box = QMessageBox(self)
            box.setWindowTitle(APP)
            box.setIcon(QMessageBox.Icon.Question)
            box.setText(f"Rotating {name} saves it again, which can lower its quality a little.")
            box.setInformativeText("Rotate and save the picture, or only show it turned?")
            save_b = box.addButton("Rotate and save", QMessageBox.ButtonRole.AcceptRole)
            view_b = box.addButton("Only show it turned", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            cb = QCheckBox("Don't ask again")
            box.setCheckBox(cb)
            box.setDefaultButton(save_b)
            box.exec()
            clicked = box.clickedButton()
            if clicked is view_b:
                self.store.turn(path, q, saved=False)
                return
            if clicked is not save_b:
                return
            if cb.isChecked():
                self._set_cfg("ask_lossy", False)
        if kind in ("jpeg", "tiff"):
            try:
                if kind == "jpeg":
                    meta.rotate_jpeg(path, q % 4)
                else:
                    meta.rotate_tiff(path, q % 4)
            except (OSError, meta.RotateError, ValueError) as e:
                if isinstance(e, meta.RotateError):
                    self.store.turn(path, q, saved=False)
                    self.canvas.flash(f"Turned on screen only: {e}", 2600)
                    return
                QMessageBox.warning(self, APP, f"{name} could not be rotated.\n\n{e}")
                return
            self.store.turn(path, q, saved=True)
            self.dir_stamp = FO.folder_stamp(self.dir)
            _record_recent(path)
            return
        # re-encode (lossless formats, or lossy ones the user agreed to)
        self.rotating = True
        self.canvas.set_waiting(True)
        fmt = pic.fmt

        def work():
            err = None
            try:
                rewrite_turned(path, fmt, q % 4, lossless=(kind == "lossless"))
            except Exception as e:                  # noqa: BLE001 - reported to the user
                err = e
            self.app.bridge.call.emit(lambda: self._rotated(path, q, err))
        threading.Thread(target=work, daemon=True, name="rotate").start()

    def _rotated(self, path, q, err):
        if self.closing:
            return
        self.rotating = False
        self.canvas.set_waiting(False)
        if err is not None:
            QMessageBox.warning(self, APP, f"{os.path.basename(path)} could not be rotated.\n\n{err}")
            return
        self.store.turn(path, q, saved=True)
        self.dir_stamp = FO.folder_stamp(self.dir)
        _record_recent(path)

    def properties(self):
        if not self.path or not os.path.exists(self.path):
            return
        PropertiesDialog(self, self.path, self.canvas.pic).exec()

    # ---------------------------------------------------------------- drag and drop
    def drag_file(self):
        """Drag the shown picture's file to another program (Explorer, browser, chat)."""
        if not self.path or not os.path.exists(self.path):
            return
        md = QMimeData()
        url = QUrl.fromLocalFile(self.path)
        md.setUrls([url])
        md.setData("x-special/gnome-copied-files", f"copy\n{url.toString()}".encode())
        drag = QDrag(self)
        drag.setMimeData(md)
        pic = self.canvas.pic
        if pic is not None and pic.ok:
            from PyQt6.QtGui import QPixmap
            d = self.devicePixelRatioF()
            thumb = pic.preview.scaled(int(160 * d), int(160 * d), Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
            pm = QPixmap.fromImage(thumb)
            pm.setDevicePixelRatio(d)
            drag.setPixmap(pm)
            drag.setHotSpot(QPoint(int(pm.width() / d / 2), int(pm.height() / d / 2)))
        self._dragging_out = True
        try:
            drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction | Qt.DropAction.LinkAction,
                      Qt.DropAction.CopyAction)
        finally:
            self._dragging_out = False
        if self.path and not os.path.exists(self.path):      # moved away by the drop target
            self._gone(self.path)

    def dragEnterEvent(self, e):
        if getattr(self, "_dragging_out", False):
            return                                     # our own drag over our own window
        if e.mimeData().hasUrls() and any(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            if u.isLocalFile():
                self.open_path(u.toLocalFile())
                break

    # ---------------------------------------------------------------- lifetime
    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            QTimer.singleShot(0, self.reload_if_changed)
        elif e.type() == QEvent.Type.WindowStateChange:
            old = e.oldState()
            QTimer.singleShot(0, lambda: self._sync_full(old))

    def reload_if_changed(self):
        """The shown file was changed by another program (saved in Paint ...): show it anew."""
        pic = self.canvas.pic
        if not self.path or pic is None or pic.path != self.path or pic.stamp is None:
            return
        try:
            stamp = D.file_stamp(self.path)
        except OSError:
            return
        if stamp == pic.stamp:
            return
        self.store.forget(self.path)
        self.app.thumbs.forget(self.path)
        self.show_current()
        if self.info.isVisible():
            self.info.path = None              # re-read EXIF too
            self.refresh_panels()

    def closeEvent(self, e):
        self.closing = True
        for t in (self.wait_timer, self.full_timer, self.resize_timer, self.idle_timer, self.slide_timer):
            t.stop()
        if self.slideshow:
            self.stop_slideshow()
        if not self.spare and not self.is_full:
            g = qws.save(self, self.track)
            self.cfg["maximized"] = g["max"]
            self.cfg["geometry"] = winstate.to_list(g)       # the file keeps its [x, y, w, h] form
            save_config(self.cfg)
        self.canvas._stop_anim()
        self.store.release(self.id)
        self.app.window_closed(self)
        super().closeEvent(e)


def paint_command():
    """How to start Paint (the library finds its command, new name or old; [] when it is not installed)."""
    return apps.run_args("nfua-paint") or []


def launch(cmd):
    """Start another program (video player, Explorer, an app from Open with), detached."""
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def unique_name(folder_, name):
    """'name (2).ext', 'name (3).ext' ... not yet taken in folder_."""
    stem, ext = os.path.splitext(name)
    n = 2
    while os.path.lexists(os.path.join(folder_, f"{stem} ({n}){ext}")):
        n += 1
    return f"{stem} ({n}){ext}"


def transfer_file(src, dst, move):
    """Copy or move one file; never overwrites (the caller cleared the way)."""
    if os.path.lexists(dst):
        raise OSError(f"{os.path.basename(dst)} is already there.")
    if move:
        try:
            os.rename(src, dst)                      # same drive: instant
            return
        except OSError as e:
            import errno
            if e.errno != errno.EXDEV:
                raise
    part = os.path.join(os.path.dirname(dst), f".{os.path.basename(dst)}.{os.getpid()}.part")
    try:
        shutil.copy2(src, part)                      # data, times, mode and xattrs (tags)
        os.rename(part, dst)
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    if move:
        os.remove(src)


def rotation_kind(pic):
    """How a picture can be turned: jpeg / tiff (orientation tag), lossless (saved again
    without loss), lossy (saved again with loss: ask), view (cannot be written)."""
    if pic.frames > 1 or pic.pages > 1 or pic.vector or pic.via not in ("qt",):
        return "view"
    f = pic.fmt
    if f == "jpeg":
        return "jpeg"
    if f in ("tiff", "tif"):
        return "tiff"
    if f in LOSSLESS_WRITE:
        return "lossless"
    if f == "webp":
        return "lossless" if _webp_lossless(pic.path) else "lossy"
    if f in LOSSY_WRITE:
        return "lossy"
    return "view"


def describe_kind(pic):
    if pic.frames > 1:
        return "animated"
    if pic.pages > 1:
        return "multi-page"
    return {"raw": "camera RAW", "svg": "SVG", "svgz": "SVG", "psd": "Photoshop"}.get(pic.fmt, (pic.fmt or "these").upper())


def _webp_lossless(path):
    import struct
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"WEBP":
                return False
            for _ in range(64):
                ch = f.read(8)
                if len(ch) < 8:
                    break
                cid, clen = struct.unpack("<4sI", ch)
                if cid == b"VP8L":
                    return True
                if cid in (b"VP8 ", b"ANIM", b"ANMF"):
                    return False
                if clen > 256 * 1024 * 1024:
                    break
                f.seek(clen + (clen & 1), os.SEEK_CUR)
    except OSError:
        return False
    return False


def _write_rgba_bmp(path, img):
    """Write a 32-bit BGRA BMP with BITMAPV4HEADER so straight RGBA alpha is preserved."""
    import struct
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    w, h = img.width(), img.height()
    bpl = img.bytesPerLine()
    row_bytes = w * 4
    ptr = img.constBits()
    ptr.setsize(img.sizeInBytes())
    mv = memoryview(ptr)
    pix_off = 122
    img_size = row_bytes * h
    fh = struct.pack("<2sIHHI", b"BM", pix_off + img_size, 0, 0, pix_off)
    v4 = struct.pack(
        "<IiiHHIIIIIIIIII4s",
        108, w, h, 1, 32, 3, img_size, 2835, 2835, 0, 0,
        0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000, b"BGRs",
    ) + b"\x00" * 48
    with open(path, "wb") as f:
        f.write(fh)
        f.write(v4)
        for y in range(h - 1, -1, -1):
            start = y * bpl
            f.write(mv[start:start + row_bytes])
        f.flush()
        os.fsync(f.fileno())


def rewrite_turned(path, fmt, q, lossless):
    """Save the picture again, turned clockwise q times (pixels as they are: depth,
    palette, ICC profile and text kept by Qt's writers)."""
    if fmt == "gif":
        raise OSError("GIF files cannot be saved turned.")
    target = os.path.realpath(path)
    r = QImageReader(target)
    r.setAutoTransform(True)
    if r.imageCount() > 1 or r.supportsAnimation():
        raise OSError("Animated or multi-page files cannot be saved turned.")
    img = r.read()
    if img.isNull():
        raise OSError(r.errorString())
    texts = {k: img.text(k) for k in img.textKeys()}
    from PyQt6.QtGui import QTransform
    out = img.transformed(QTransform().rotate(90 * q))
    out.setColorSpace(img.colorSpace())
    for k, v in texts.items():
        out.setText(k, v)
    d, name = os.path.split(target)
    tmp = os.path.join(d, f".{name}.{os.getpid()}.pvtmp")
    try:
        if fmt == "bmp" and out.hasAlphaChannel():
            _write_rgba_bmp(tmp, out)
        else:
            w = QImageWriter(tmp, fmt.encode())
            if fmt == "webp" and lossless:
                w.setQuality(100)
            elif not lossless:
                w.setQuality(95)
            if not w.write(out):
                raise OSError(w.errorString())
            with open(tmp, "rb") as f:
                os.fsync(f.fileno())
        try:
            shutil.copymode(target, tmp)
        except OSError:
            pass
        meta.copy_xattrs(target, tmp)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


class PropertiesDialog(QDialog):
    def __init__(self, win, path, pic):
        super().__init__(win)
        self.setWindowTitle(f"{os.path.basename(path)} Properties")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(5)
        rows = []
        st = os.stat(path)
        rows.append(("Name", os.path.basename(path)))
        rows.append(("Folder", os.path.dirname(path)))
        mime = QMimeDatabase().mimeTypeForFile(path)
        rows.append(("Type", f"{mime.comment()} ({mime.name()})"))
        rows.append(("Size", f"{fmt.size(st.st_size)} ({fmt.byte_count(st.st_size)})"))
        rows.append(("Modified", fmt.datetime(st.st_mtime)))
        if pic is not None and pic.ok and pic.path == path:
            rows.append(("Dimensions", f"{fmt.num(pic.width, 0)} × {fmt.num(pic.height, 0)}" +
                         (f" ({fmt.num(pic.width * pic.height / 1e6, 1)} megapixels)" if pic.width * pic.height >= 1e6 else "")))
            if pic.depth:
                rows.append(("Bit depth", pic.depth))
            if pic.color:
                rows.append(("Colour profile", pic.color))
            if pic.frames > 1:
                rows.append(("Frames", "animated"))
            if pic.pages > 1:
                rows.append(("Pages", str(pic.pages)))
            rows.append(("Opened with", {"qt": f"Qt ({pic.fmt})", "pillow": "Pillow", "raw preview":
                                         "Camera's embedded preview", "libraw": "LibRaw"}.get(pic.via, pic.via)))
            if pic.partial:
                rows.append(("Note", "Only part of the file could be read"))
        for label, text in meta.describe_camera(meta.camera_info(path)):
            rows.append((label, text))
        # the rows scroll when they are more than the screen holds (a camera with many tags on a
        # 1366 x 768 screen): the dialog itself always fits the screen's free area
        inner = QWidget()
        inner.setObjectName("propsrows")
        grid.setContentsMargins(0, 0, 0, 0)
        inner.setLayout(grid)
        self.rows_area = sa = QScrollArea(self)
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.Shape.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sa.setWidget(inner)
        sa.viewport().setAutoFillBackground(False)       # the dialog's own colour shows through
        inner.setAutoFillBackground(False)
        sa.setStyleSheet("QScrollArea { background:transparent; } QWidget#propsrows { background:transparent; }")
        for i, (k, v) in enumerate(rows):
            a = QLabel(k + ":")
            a.setTextFormat(Qt.TextFormat.PlainText)
            a.setStyleSheet("color:%s;" % ui.C_DIM.name())
            b = QLabel(v)
            b.setTextFormat(Qt.TextFormat.PlainText)         # camera texts are data, never markup
            b.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            b.setWordWrap(True)
            b.setMinimumWidth(320)
            grid.addWidget(a, i, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(b, i, 1)
        lay.addWidget(sa, 1)
        bl = QHBoxLayout()
        bl.addStretch(1)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        bl.addWidget(ok)
        lay.addSpacing(10)
        lay.addLayout(bl)
        self._fit_rows(win)

    def _fit_rows(self, win):
        """The rows area as tall as its rows, but never taller than the screen's free area leaves
        room for (title bar, margins, the OK row)."""
        inner = self.rows_area.widget()
        inner.adjustSize()
        need = inner.sizeHint()
        scr = (win.screen() if win is not None else None) or QGuiApplication.primaryScreen()
        avail = scr.availableGeometry().height() if scr is not None else need.height()
        room = max(120, avail - 140)                    # frame title bar + margins + OK row + spacing
        bar = self.rows_area.verticalScrollBar().sizeHint().width()
        self.rows_area.setMinimumWidth(need.width() + (bar if need.height() > room else 0))
        self.rows_area.setMinimumHeight(min(need.height(), room))
        self.rows_area.setMaximumHeight(max(need.height(), 1))


# ---------------------------------------------------------------- the process
class Bridge(QObject):
    """Runs callables on the GUI thread (from worker threads)."""
    call = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(self._run)

    @staticmethod
    def _run(fn):
        """A finished background step reports back; if its window was closed meanwhile
        there is nothing left to update (the file work itself is done)."""
        try:
            fn()
        except RuntimeError as e:
            if "has been deleted" not in str(e):
                raise


class App:
    def __init__(self, qapp, cfg):
        self.qapp, self.cfg = qapp, cfg
        self.store = S.Store(threads=3)
        self.thumbs = panels.Thumbs()
        self.bridge = Bridge()
        self.windows = []
        self.spare = []
        self.quitting = False
        self._apps = {}
        self.store.updated.connect(self._updated)
        self.store.region_ready.connect(self._region)
        fmt.on_change(self.refresh_numbers)          # the Region page changed: redraw the panels
        self.trim_timer = QTimer(singleShot=True, interval=1500, timeout=self.trim_memory)

    def resident(self):
        return bool(self.cfg.get("resident", True)) and not self.quitting

    def set_option(self, key, value):
        """Outside change (run.py --set): same effect as the menu entries, then saved once.
        `value` is already checked by nfua_common.cli."""
        self.cfg[key] = value
        for w in list(self.windows):
            c = w.canvas
            if key == "transparency":
                c.transparency = value
                c.update()
            elif key in ("keep_zoom", "smooth_zoom"):
                setattr(c, key, value)
            elif key in ("info_panel", "filmstrip") and not w.is_full:
                (w.info if key == "info_panel" else w.strip).setVisible(value)
                w.refresh_panels()
            elif key == "slideshow_speed" and w.slideshow and not w.slide_paused:
                w.slide_timer.start(value)
            # "targets" is read from self.cfg whenever the Move / Copy menu opens: nothing to push
        save_config(self.cfg)

    def refresh_numbers(self):
        for w in list(self.windows):
            w.refresh_panels()

    def state(self):
        return dict({"windows": len(self.windows), "visible": any(w.isVisible() for w in self.windows)},
                    **theme.status_fields("apps", has_light=True))

    def restyle(self, colours=None, mode=None):
        """The one place that applies a dark/light mode: the paint table, palette and style sheet, then every
        window (open ones keep their state; spare windows too)."""
        m = ui.apply_mode(mode or theme.mode("apps"))
        self.qapp.setPalette(ui.palette(m))
        self.qapp.setStyleSheet(ui.STYLE)
        for w in list(self.windows) + list(self.spare):
            w.restyle()

    def _updated(self, path):
        for w in list(self.windows):
            w.on_store_update(path)

    def _region(self, job):
        for w in list(self.windows):
            w.on_region(job)

    def new_window(self):
        w = ViewerWindow(self)
        return w

    def open(self, path, t0=None):
        if self.spare:
            w = self.spare.pop()
            w.spare = False
        else:
            w = self.new_window()
        self.place(w)
        self.windows.append(w)
        maxed = self.cfg.get("maximized") and len(self.windows) == 1
        if maxed:
            w.setGeometry(QGuiApplication.primaryScreen().availableGeometry())
        w.layout().activate()                   # the picture area's size decides the decode size
        if maxed:
            w.showMaximized()
        else:
            w.show()
        self.store.dpr = w.devicePixelRatioF() or 1.0
        if path:
            w.open_path(path, t0)
        else:
            w.canvas.show_message("Open a picture with File > Open (Ctrl+O), or drop one here.")
            w.update_bar()
        w.raise_()
        w.activateWindow()
        if self.resident():
            QTimer.singleShot(1200, self.make_spare)
        return w

    def place(self, w):
        scr = QGuiApplication.primaryScreen().availableGeometry()
        default = (int(scr.width() * 0.62), int(scr.height() * 0.72))
        geo = self.cfg.get("geometry")
        qws.restore(w, geo if isinstance(geo, list) and len(geo) == 4 else None, default=default,
                    maximize=False)             # a maximized start is made by open()
        if self.windows and geo:
            last = self.windows[-1]
            x, y = last.x() + 26, last.y() + 26
            # the cascade step never pushes a window over the screen edge: when the next step would
            # (frame included, as the last window has it), it starts again at the work area's corner
            f = last.frameGeometry()
            ew, eh = max(0, f.width() - last.width()), max(0, f.height() - last.height())
            a = (last.screen() or QGuiApplication.primaryScreen()).availableGeometry()
            if x + w.width() + ew > a.x() + a.width() or y + w.height() + eh > a.y() + a.height():
                x, y = a.x(), a.y()
            w.move(x, y)
        w.track.set((w.x(), w.y(), w.width(), w.height()))

    def make_spare(self):
        if self.spare or not self.resident():
            return
        w = self.new_window()
        w.spare = True
        self.place(w)
        w.ensurePolished()
        w.layout().activate()
        self.spare.append(w)

    def window_closed(self, w):
        if w in self.windows:
            self.windows.remove(w)
        if w in self.spare:
            self.spare.remove(w)
        if not self.windows:
            if self.resident():
                self.trim_timer.start()
            else:
                QTimer.singleShot(0, self.qapp.quit)

    def trim_memory(self):
        if self.windows:
            return
        self.store.clear()
        import gc
        gc.collect()
        try:
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except (OSError, AttributeError):
            pass

    def quit(self):
        self.quitting = True
        for w in list(self.spare):
            w.close()
        for w in list(self.windows):
            w.close()
        QTimer.singleShot(0, self.qapp.quit)

    def apps_for(self, path):
        mime = QMimeDatabase().mimeTypeForFile(path).name()
        hit = self._apps.get(mime)
        if hit is not None and time.monotonic() - hit[0] < 120:
            return hit[1]
        apps = []
        try:
            out = subprocess.run(["gio", "mime", mime], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        seen, names = set(), set()
        dirs = [os.path.join(os.path.expanduser("~"), ".local", "share")] + \
            os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
        for line in out.splitlines():
            app_id = line.strip()
            if not app_id.endswith(".desktop") or app_id in seen or app_id.startswith("nfua-photoviewer") \
                    or any(h in app_id.lower() for h in HIDDEN_APPS):
                continue
            seen.add(app_id)
            for d in dirs:
                p = os.path.join(d, "applications", app_id)
                if os.path.isfile(p):
                    name = _desktop_name(p)
                    if name and name.lower() not in names:
                        names.add(name.lower())
                        apps.append((name, p))
                    break
        apps.sort(key=lambda a: a[0].lower())
        self._apps[mime] = (time.monotonic(), apps[:16])
        return apps[:16]


def _desktop_name(path):
    name, hidden = None, False
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            in_entry = False
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    in_entry = line == "[Desktop Entry]"
                    continue
                if not in_entry:
                    continue
                if line.startswith("Name=") and name is None:
                    name = line[5:].strip()
                elif line in ("NoDisplay=true", "Hidden=true"):
                    hidden = True
    except OSError:
        return None
    return None if hidden and name is None else name


# ---------------------------------------------------------------- start-up and the socket
def serve(app):
    """The command socket on Qt's loop. Lines: OPEN\t<path>\t<t0>, QUIT, PING and the hooks
    STATUS / GET / SET (nfua_common.cli). One line back: OK ..., or ERR reason."""
    server = None

    def command(line, pid):
        r = cli.serve_hook(line, KEYS, settings=lambda: app.cfg, apply=app.set_option, state=app.state)
        if r is not None:
            return r
        parts = line.split("\t")
        if parts[0] == "OPEN":
            try:
                t0 = float(parts[2]) if len(parts) > 2 else None
            except ValueError:
                t0 = None
            app.open(parts[1] if len(parts) > 1 else "", t0)
            return "OK"
        if parts[0] == "PING":
            return "OK"
        if parts[0] == "QUIT":
            def after():
                server.close()                 # the socket goes at once, so a new start does not meet us
                app.quit()
            return "OK", after
        return "ERR unknown command"
    server = QtLineServer(wire.SOCK, command, parent=app.qapp)
    return server


def app_palette():
    """The application palette of the mode in force (ui.MODE): dark unless the shell-wide switch says light."""
    return ui.palette()


dark_palette = app_palette                         # old name (the tests use it)


def app_icon():
    """The window icon (slot photoviewer.app): the user's set picture carried in icons/app, every size."""
    import appicon
    return appicon.qicon()


T_START = None


def take_lock(background, arg):
    """The lifetime lock of the one viewer process, or None when another copy has it and took
    the request (it may be starting up, or quitting: we wait up to 10 s and take the lock over
    if it ends). A copy that holds the lock but never answers is NOT replaced by a second
    one: `instance.deliver` tells busy (the request is sent once, then PING) from hung, and a
    hung copy gets a message on stderr and exit 1."""
    line = "PING" if background else "OPEN\t%s\t%.6f" % (arg, T_START or time.time())
    end = time.monotonic() + 10
    while True:
        lock = instance.lock(wire.APP)
        if lock is not None:
            return lock
        r = instance.deliver(wire.SOCK, line, wait=max(0.5, end - time.monotonic()), starting=False)
        if r:                                       # answered, or busy and done by now
            return None
        if r == "":
            print(instance.hung_text(wire.APP) + " (run.py --restart)", file=sys.stderr)
            sys.exit(1)
        if time.monotonic() >= end:                 # nobody listens and the lock never came free
            print("Photo Viewer: could not start (the lock is held, nobody answers)", file=sys.stderr)
            sys.exit(1)
        time.sleep(0.05)


def _quit_on_signals(app):
    """Ctrl+C, SIGTERM and SIGHUP close the viewer the normal way (windows save their
    place, then exit 0).  Qt's loop runs in C, so the signal wakes it through a socket."""
    import signal
    import socket
    from PyQt6.QtCore import QSocketNotifier
    r, w = socket.socketpair()
    r.setblocking(False)
    w.setblocking(False)
    signal.set_wakeup_fd(w.fileno(), warn_on_full_buffer=False)
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, lambda *a: None)          # the C handler writes to the wake-up socket

    def woke():
        try:
            r.recv(64)
        except OSError:
            pass
        app.quit()
    n = QSocketNotifier(r.fileno(), QSocketNotifier.Type.Read, app.qapp)
    n.activated.connect(woke)
    app._signal_keep = (r, w, n)


def main(t0=None):
    global T_START
    T_START = t0
    sys.excepthook = log_exception
    qInstallMessageHandler(D.qt_message)
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    background = "--background" in sys.argv
    if "--quit" in sys.argv:
        instance.hand_over(wire.SOCK, "QUIT", wait=1.5, ok=lambda r: r.startswith("OK"))
        return
    arg = args[0] if args else ""
    if arg.startswith("file:"):
        arg = QUrl(arg).toLocalFile()
    elif arg:
        arg = os.path.abspath(os.path.expanduser(arg))
    wire.migrate()                              # the old settings folder is copied once (the old one stays)
    lock = take_lock(background, arg)
    if lock is None:
        return                                  # another copy took the request
    QApplication.setDesktopFileName("nfua-photoviewer")
    qapp = QApplication(sys.argv[:1])
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setApplicationName("nfua-photoviewer")
    qapp.setApplicationDisplayName("")
    qapp.setStyle("Fusion")
    qapp.setPalette(app_palette())
    qapp.setFont(QFont(fonts.family("ui"), 9))
    qapp.setStyleSheet(ui.STYLE)
    qapp.setWindowIcon(app_icon())
    QImageReader.setAllocationLimit(D.FULL_LIMIT // D.MB)
    D.tune_malloc()
    cfg = load_config()
    app = App(qapp, cfg)
    qapp._viewer = app
    app._stop_follow = qmode.follow(qapp, app.restyle, which="apps", set_palette=False)
    server = serve(app)
    if not server.listen():                     # we hold the lifetime lock, so nobody else should answer
        log_exception(RuntimeError, RuntimeError("socket is taken: " + wire.SOCK), None)
        os._exit(1)
    app._lock = lock                            # held for the whole life of the process
    _quit_on_signals(app)
    D.warm_up()
    if background:
        QTimer.singleShot(600, app.make_spare)
    else:
        app.open(arg, T_START)
    qapp.exec()
    server.close()
    app.store.pool.stop()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
