"""Panels and dialogs of the optional features: details pane, terminal, selection bar,
batch rename, tags and ratings, search filters, zoom slider."""

import ctypes
import os
import shlex
import subprocess
import sys
import time

from PyQt6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QImageReader, QKeySequence, QPainter, QPen, QPixmap, QPolygonF, QShortcut, QWindow
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame,
                             QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QScrollArea,
                             QSizePolicy, QSlider, QSpinBox, QStyle, QStyledItemDelegate, QTableWidget,
                             QTableWidgetItem, QVBoxLayout, QWidget)

import core
import extras as X
import look
import widgets as W
from look import K
from core import icon

HERE = os.path.dirname(os.path.abspath(__file__))


# ==========================================================================
# Star rating (0..10 = half stars, like Dolphin)
# ==========================================================================

class Stars(QWidget):
    changed = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.value = 0
        self.hover = -1
        self.setFixedSize(5 * 18 + 2, 18)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Rating: click a star (click it again to clear)")

    def set_value(self, v):
        self.value = int(v or 0)
        self.update()

    @staticmethod
    def _star(cx, cy, r):
        import math
        pts = []
        for i in range(10):
            a = -math.pi / 2 + i * math.pi / 5
            rr = r if i % 2 == 0 else r * 0.45
            pts.append(QPointF(cx + rr * math.cos(a), cy + rr * math.sin(a)))
        return QPolygonF(pts)

    def _value_at(self, x):
        v = int(x // 9) + 1
        return max(0, min(10, v))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        val = self.hover if self.hover >= 0 else self.value
        for i in range(5):
            star = self._star(9 + i * 18, 9.5, 8)
            p.setPen(K.star_edge)
            p.setBrush(K.star_empty)
            p.drawPolygon(star)
            full = val - 2 * i
            if full > 0:
                p.save()
                w = 18 if full >= 2 else 9
                p.setClipRect(QRectF(i * 18, 0, w, 18))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(K.star)
                p.drawPolygon(star)
                p.restore()

    def mouseMoveEvent(self, e):
        v = self._value_at(e.position().x())
        if v != self.hover:
            self.hover = v
            self.update()

    def leaveEvent(self, _):
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):
        v = self._value_at(e.position().x())
        if v == self.value:
            v = 0
        self.value = v
        self.update()
        self.changed.emit(v)


class TagsEdit(QWidget):
    """Tags as a comma separated line, with the known tags offered for completion."""
    changed = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.line = QLineEdit()
        self.line.setPlaceholderText("Add a tag")
        look.styled(self.line, "QLineEdit{background:%(field)s;color:%(text)s;border:1px solid %(border)s;"
                               "padding:2px 4px;}")
        self.line.editingFinished.connect(self._commit)
        lay.addWidget(self.line)
        self._last = []

    def set_tags(self, tags):
        self._last = list(tags)
        self.line.setText(", ".join(tags))

    def _commit(self):
        tags = [t.strip() for t in self.line.text().split(",") if t.strip()]
        if tags != self._last:
            self._last = tags
            self.changed.emit(tags)


# ==========================================================================
# Details pane (right side): preview and facts about the selection
# ==========================================================================

class InfoPanel(QFrame):
    def __init__(self, cfg, feat, parent=None):
        super().__init__(parent)
        self.cfg, self.feat = cfg, feat
        self.setMinimumWidth(180)
        look.styled(self, "InfoPanel{background:%(bg)s;border-left:1px solid %(info_edge)s;}"
                          "QLabel{color:%(text)s;}")
        self.gen = 0
        self.paths = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(area)
        inner = QWidget()
        look.styled(inner, "background:%(bg)s;")
        area.setWidget(inner)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(8)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(140)
        lay.addWidget(self.preview)
        self.name = QLabel()
        f = self.name.font()
        f.setPointSizeF(f.pointSizeF() + 2.5)
        self.name.setFont(f)
        self.name.setWordWrap(True)
        self.name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.name)
        self.kind = QLabel()
        look.styled(self.kind, "color:%(note)s;")
        lay.addWidget(self.kind)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(5)
        self.grid.setColumnStretch(1, 1)
        lay.addLayout(self.grid)
        self.stars = Stars()
        self.stars.changed.connect(self._set_rating)
        self.tags = TagsEdit()
        self.tags.changed.connect(self._set_tags)
        self.tag_row = QWidget()
        tl = QGridLayout(self.tag_row)
        tl.setContentsMargins(0, 6, 0, 0)
        tl.setHorizontalSpacing(10)
        tl.addWidget(self._dim("Rating"), 0, 0)
        tl.addWidget(self.stars, 0, 1, Qt.AlignmentFlag.AlignLeft)
        tl.addWidget(self._dim("Tags"), 1, 0)
        tl.addWidget(self.tags, 1, 1)
        tl.setColumnStretch(1, 1)
        lay.addWidget(self.tag_row)
        lay.addStretch(1)
        self.rows = []

    @staticmethod
    def _dim(text):
        l = QLabel(text)
        look.styled(l, "color:%(key_text)s;")
        return l

    def _clear_rows(self):
        for a, b in self.rows:
            a.deleteLater()
            b.deleteLater()
        self.rows = []

    def _row(self, label, value):
        a = self._dim(label)
        b = QLabel(value)
        b.setWordWrap(True)
        b.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        r = len(self.rows)
        self.grid.addWidget(a, r, 0, Qt.AlignmentFlag.AlignTop)
        self.grid.addWidget(b, r, 1)
        self.rows.append((a, b))
        return b

    def _halt_size(self):
        """End the folder size count of the previous selection: each selected folder started a
        walk of its whole tree, and the old walks kept running (and holding worker threads)
        while the user moved on (wave B2)."""
        st = getattr(self, "_stop", None)
        if st is not None:
            if isinstance(st, core.threading.Event):
                st.set()
            else:
                st.append(1)
        self._stop = None

    def _read_tags(self, entries, gen):
        """Rating and tags (extended attributes: on a network share or a sleeping disk a read can
        block) are read on a worker; the row shows when they arrive for this selection."""
        paths = [e.path for e in entries]
        single = len(paths) == 1

        def read():
            if not all(os.path.exists(p) for p in paths):
                return None
            if single:
                return X.get_rating(paths[0]), X.get_tags(paths[0])
            return 0, X.all_tags(paths)

        def got(r):
            if gen != self.gen or not isinstance(r, tuple):
                return
            self.stars.set_value(r[0])
            self.tags.set_tags(r[1])
            self.tag_row.setVisible(True)
        core.run_async(read, got)

    def show_items(self, entries, folder_title=None, folder_icon="folder", folder_path=None):
        self.gen += 1
        gen = self.gen
        self._halt_size()
        self._clear_rows()
        self.preview.clear()
        self.paths = [e.path for e in entries]
        tagged = bool(self.feat("tags") and entries)
        self.tag_row.setVisible(False)
        if tagged:
            self._read_tags(entries, gen)
        if not entries:
            self.name.setText(folder_title or "")
            self.kind.setText("Folder" if folder_path else "")
            self.preview.setPixmap(icon(folder_icon).pixmap(QSize(96, 96), self.devicePixelRatioF()))
            if folder_path:
                self.paths = []
                size = self._row("Items", "...")
                core.run_async(lambda: len(os.listdir(folder_path)),
                               lambda n: gen == self.gen and size.setText(str(n) if isinstance(n, int) else ""))
            return
        if len(entries) > 1:
            self.name.setText(f"{core.fmt_num(len(entries))} items selected")
            nd = sum(1 for e in entries if e.is_dir)
            self.kind.setText(f"{len(entries) - nd} files, {nd} folders")
            self.preview.setPixmap(icon("file").pixmap(QSize(96, 96), self.devicePixelRatioF()))
            if nd == 0:
                self._row("Total size", core.fmt_size(sum(e.size for e in entries)))
            return
        e = entries[0]
        self.name.setText(e.name)
        self.kind.setText(e.type)
        self.preview.setPixmap(icon(e.icon).pixmap(QSize(96, 96), self.devicePixelRatioF()))
        if not e.is_dir:
            self._row("Size", core.fmt_size(e.size))
        if e.mtime:
            self._row("Modified", core.fmt_date(e.mtime))
        orig = getattr(e, "orig", None)
        if orig:
            self._row("Original location", os.path.dirname(orig))
        path = e.path
        width = max(self.width() - 30, 120)

        def got_thumb(img):
            if gen != self.gen or img is None or isinstance(img, Exception) or img.isNull():
                return
            dpr = self.devicePixelRatioF()
            pm = QPixmap.fromImage(img).scaled(int(width * dpr), int(220 * dpr), Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation)
            pm.setDevicePixelRatio(dpr)
            self.preview.setPixmap(pm)
        ext = core.ext_of(e.name)
        if e.is_dir and e.icon == "folder" and self.cfg.get("folder_previews", True):
            core.run_async(lambda: W._load_folder_thumb(path, cancel_check=lambda: gen != self.gen),
                           got_thumb, thumbs=True)
        elif not e.is_dir and W.can_thumb(ext):
            core.run_async(lambda: W._load_thumb(path, plain=True, cancel_check=lambda: gen != self.gen),
                           got_thumb, thumbs=True)
        if e.is_dir:
            size = self._row("Size", "Calculating...")
            stop = core.StopEvent()
            self._stop = stop

            def got_size(r):
                if gen == self.gen and not stop.is_set() and isinstance(r, tuple):
                    size.setText(f"{core.fmt_size(r[0])}  ({core.fmt_num(r[1])} files)")
            core.run_async(lambda: core.folder_stats([path], stop), got_size, size=True)
        elif self.feat("media_info"):
            def got_media(rows):
                if gen != self.gen or not isinstance(rows, list):
                    return
                for k, v in rows:
                    self._row(k, v)
            core.run_async(lambda: X.media_info(path), got_media)

    def stop(self):
        self.gen += 1
        self._halt_size()

    def _set_rating(self, v):
        for p in self.paths:
            try:
                X.set_rating(p, v)
            except OSError:
                pass

    def _set_tags(self, tags):
        for p in self.paths:
            try:
                if len(self.paths) > 1:
                    X.set_tags(p, sorted(set(X.get_tags(p)) | set(tags)))
                else:
                    X.set_tags(p, tags)
            except OSError:
                pass


# ==========================================================================
# Terminal panel: an embedded xterm whose shell follows the folder
# ==========================================================================

_x11 = None


def _xlib():
    global _x11
    if _x11 is None:
        try:
            lib = ctypes.cdll.LoadLibrary("libX11.so.6")
            lib.XOpenDisplay.restype = ctypes.c_void_p
            lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
            lib.XQueryTree.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                                       ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
                                       ctypes.POINTER(ctypes.c_uint)]
            lib.XFree.argtypes = [ctypes.c_void_p]
            lib.XFlush.argtypes = [ctypes.c_void_p]
            disp = lib.XOpenDisplay(None)
            _x11 = (lib, disp) if disp else False
        except OSError:
            _x11 = False
    return _x11 or None


def _children(win):
    x = _xlib()
    if x is None:
        return []
    lib, disp = x
    root, parent = ctypes.c_ulong(), ctypes.c_ulong()
    kids, n = ctypes.POINTER(ctypes.c_ulong)(), ctypes.c_uint()
    if not lib.XQueryTree(disp, win, ctypes.byref(root), ctypes.byref(parent), ctypes.byref(kids), ctypes.byref(n)):
        return []
    out = [kids[i] for i in range(n.value)]
    if kids:
        lib.XFree(kids)
    return out


import exwire as _EW                                   # noqa: E402
RCFILE = _EW.cache_path("terminal-bashrc")


def _write_rc():
    os.makedirs(os.path.dirname(RCFILE), exist_ok=True)
    with open(RCFILE, "w", encoding="utf-8") as f:
        f.write('[ -f ~/.bashrc ] && . ~/.bashrc\nHISTCONTROL=ignoreboth\n')


class TerminalPanel(QWidget):
    """An xterm running inside this panel.  Its shell is started through termproxy.py,
    which can type a `cd` into the shell when the folder changes and the shell is idle."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(80)
        self.setStyleSheet("background:#0c0c0c;")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.holder = QWidget()
        self.holder.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.holder.setStyleSheet("background:#0c0c0c;")
        self.lay.addWidget(self.holder)
        self.proc = None
        self.container = None
        import termproxy
        self.sock = os.path.join(termproxy.runtime_sock_dir(),
                                 f"term-{os.getpid()}-{id(self)}.sock")
        self.cwd = None
        self.failed = None

    def start(self, cwd):
        if self.proc is not None and self.proc.poll() is None:
            self.follow(cwd)
            return
        import shutil
        xterm = shutil.which("xterm")
        if not xterm:
            self.failed = "xterm is not installed"
            return
        _write_rc()
        self.cwd = cwd
        wid = int(self.holder.winId())
        args = [xterm, "-into", str(wid), "-bg", "#0c0c0c", "-fg", "#cccccc", "-fa", "Monospace", "-fs", "9",
                "-bc", "-sl", "5000", "-b", "4", "-bw", "0",
                "-xrm", "XTerm*scrollBar: false", "-xrm", "XTerm*selectToClipboard: true",
                "-xrm", "XTerm*metaSendsEscape: true", "-xrm", "XTerm*termName: xterm-256color",
                "-e", sys.executable, os.path.join(HERE, "termproxy.py"), self.sock, RCFILE]
        try:
            self.proc = subprocess.Popen(args, cwd=cwd if cwd and os.path.isdir(cwd) else None,
                                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as e:
            self.failed = str(e)
            return
        self._tries = 0
        QTimer.singleShot(150, self._adopt)

    def _adopt(self):
        """Wrap xterm's window so Qt sizes it with the panel and passes focus on."""
        kids = _children(int(self.holder.winId()))
        if not kids:
            self._tries += 1
            if self._tries < 40 and self.proc and self.proc.poll() is None:
                QTimer.singleShot(100, self._adopt)
            return
        win = QWindow.fromWinId(kids[0])
        self.container = QWidget.createWindowContainer(win, self)
        self.container.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.lay.removeWidget(self.holder)
        self.holder.hide()
        self.lay.addWidget(self.container)

    def follow(self, path):
        """Change the shell's folder, unless a program is running in it."""
        if not path or path == self.cwd:
            return
        self.cwd = path
        import socket
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(0.3)
            s.connect(self.sock)
            s.sendall(("CD\t" + path + "\n").encode("utf-8", "surrogateescape"))
            s.close()
        except OSError:
            pass

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except OSError:
                pass
        self.proc = None
        try:
            os.unlink(self.sock)
        except OSError:
            pass

    def setFocusToTerminal(self):
        if self.container is not None:
            self.container.setFocus()


# ==========================================================================
# Selection mode bar
# ==========================================================================

class SelectionBar(QFrame):
    action = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(34)
        look.styled(self, "SelectionBar{background:%(sel_bar)s;border-bottom:1px solid %(accent)s;}"
                          "QLabel{color:%(text)s;}"
                          "QPushButton{background:transparent;border:1px solid transparent;color:%(text)s;"
                          "padding:2px 10px;min-width:0;}"
                          "QPushButton:hover{background:%(sel_bar_hover)s;border-color:%(sel_bar_edge)s;}"
                          "QPushButton:disabled{color:%(sel_bar_off)s;}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 2, 6, 2)
        lay.setSpacing(2)
        self.label = QLabel("Selection mode")
        lay.addWidget(self.label)
        lay.addSpacing(10)
        self.btns = {}
        for key, text in (("all", "Select all"), ("invert", "Invert"), ("none", "Select none"),
                          ("copy", "Copy"), ("cut", "Cut"), ("delete", "Delete"), ("rename", "Rename"),
                          ("open", "Open")):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, k=key: self.action.emit(k))
            lay.addWidget(b)
            self.btns[key] = b
        lay.addStretch(1)
        close = QPushButton("Exit selection mode")
        close.clicked.connect(lambda: self.action.emit("exit"))
        lay.addWidget(close)

    def set_count(self, n):
        self.label.setText(f"{n} selected" if n else "Click items to select them")
        for k in ("copy", "cut", "delete", "rename", "open", "none"):
            self.btns[k].setEnabled(n > 0)


# ==========================================================================
# Batch rename dialog
# ==========================================================================

class BatchRenameDialog(QDialog):
    def __init__(self, paths, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Rename {len(paths)} items")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.paths = list(paths)
        self.names = [os.path.basename(p) for p in self.paths]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        self.r_num = QRadioButton("Same name with numbers")
        self.r_rep = QRadioButton("Find and replace")
        self.r_num.setChecked(True)
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.addWidget(self.r_num, 0, 0, 1, 4)
        g.addWidget(QLabel("Name:"), 1, 0)
        stem = os.path.splitext(self.names[0])[0] if self.names else ""
        self.base = QLineEdit(stem)
        self.base.setToolTip("A # stands for the number; without one the names become 'Name (1)', 'Name (2)' ...")
        g.addWidget(self.base, 1, 1, 1, 3)
        g.addWidget(QLabel("Start at:"), 2, 0)
        self.start = QSpinBox()
        self.start.setRange(0, 999999)
        self.start.setValue(1)
        g.addWidget(self.start, 2, 1)
        g.addWidget(QLabel("Digits:"), 2, 2)
        self.digits = QSpinBox()
        self.digits.setRange(0, 8)
        g.addWidget(self.digits, 2, 3)
        self.keep_ext = QCheckBox("Keep file name extensions")
        self.keep_ext.setChecked(True)
        g.addWidget(self.keep_ext, 3, 1, 1, 3)
        g.addWidget(self.r_rep, 4, 0, 1, 4)
        g.addWidget(QLabel("Find:"), 5, 0)
        self.find = QLineEdit()
        g.addWidget(self.find, 5, 1, 1, 3)
        g.addWidget(QLabel("Replace with:"), 6, 0)
        self.repl = QLineEdit()
        g.addWidget(self.repl, 6, 1, 1, 3)
        self.regex = QCheckBox("Regular expression")
        self.case = QCheckBox("Match case")
        self.ext_too = QCheckBox("Include extension")
        row = QHBoxLayout()
        row.setSpacing(16)                   # the 13 px shared boxes leave no gap of their own
        for w in (self.regex, self.case, self.ext_too):
            row.addWidget(w)
        row.addStretch(1)
        g.addLayout(row, 7, 1, 1, 3)
        lay.addLayout(g)
        self.table = QTableWidget(len(self.names), 2)
        self.table.setHorizontalHeaderLabels(["Current name", "New name"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        look.styled(self.table, "QTableWidget{background:%(bg)s;color:%(text)s;gridline-color:%(grid)s;}")
        look.on_restyle(self.table, self._recolour)
        self.table.setMinimumHeight(220)
        lay.addWidget(self.table, 1)
        self.warn = QLabel("")
        look.styled(self.warn, "color:%(warn)s;")
        lay.addWidget(self.warn)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.ok = QPushButton("Rename")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        btns.addWidget(self.ok)
        btns.addWidget(cancel)
        lay.addLayout(btns)
        for w in (self.base, self.find, self.repl):
            w.textChanged.connect(self.update_preview)
            w.textChanged.connect(lambda _t, w=w: (self.r_rep if w is not self.base else self.r_num).setChecked(True))
        for w in (self.start, self.digits):
            w.valueChanged.connect(self.update_preview)
        for w in (self.keep_ext, self.regex, self.case, self.ext_too, self.r_num, self.r_rep):
            w.toggled.connect(self.update_preview)
        self.resize(620, 520)
        self.update_preview()

    def new_names(self):
        if self.r_num.isChecked():
            return X.numbered_names(self.names, self.base.text().strip() or "File", self.start.value(),
                                    self.digits.value(), self.keep_ext.isChecked())
        return X.replaced_names(self.names, self.find.text(), self.repl.text(), self.regex.isChecked(),
                                self.case.isChecked(), self.ext_too.isChecked())

    def update_preview(self):
        new = self.new_names()
        bad = ""
        if len(set(new)) != len(new):
            bad = "Some new names are the same."
        elif any("/" in n or n in ("", ".", "..") for n in new):
            bad = "A name can't be empty or contain /"
        self.warn.setText(bad)
        self.ok.setEnabled(not bad)
        for i, (old, n) in enumerate(zip(self.names, new)):
            self.table.setItem(i, 0, QTableWidgetItem(old))
            it = QTableWidgetItem(n)
            if n != old:
                it.setForeground(K.changed)
            self.table.setItem(i, 1, it)

    def _recolour(self, _w=None):
        """Changed names in the colour of the look in force (also after a live Dark <-> Light
        switch while the dialog is open; wave B2 X4)."""
        for i in range(self.table.rowCount()):
            old, it = self.table.item(i, 0), self.table.item(i, 1)
            if it is not None and old is not None and it.text() != old.text():
                it.setForeground(K.changed)

    def pairs(self):
        return [(p, os.path.join(os.path.dirname(p), n)) for p, n in zip(self.paths, self.new_names())
                if os.path.basename(p) != n]


# ==========================================================================
# Search filters (Search tab)
# ==========================================================================

KINDS = {
    "": "Any kind",
    "folder": "Folder",
    "video": "Video",
    "image": "Picture",
    "audio": "Music",
    "document": "Document",
    "archive": "Archive",
}
DATES = {"": "Any time", "today": "Today", "week": "This week", "month": "This month",
         "year": "This year", "older": "Older than a year"}
SIZES = {"": "Any size", "tiny": "Tiny (0 - 16 KB)", "small": "Small (16 KB - 1 MB)",
         "medium": "Medium (1 - 128 MB)", "large": "Large (128 MB - 1 GB)", "huge": "Huge (1 - 4 GB)",
         "gigantic": "Gigantic (> 4 GB)"}
DOC_EXT = {"txt", "md", "pdf", "doc", "docx", "odt", "rtf", "xls", "xlsx", "ods", "ppt", "pptx", "odp",
           "csv", "html", "htm", "epub", "log", "json", "xml"}


def kind_of(e):
    if e.is_dir:
        return "folder"
    ext = core.ext_of(e.name)
    if ext in core.VIDEO_EXT:
        return "video"
    if ext in core.THUMB_EXT:
        return "image"
    if ext in core.AUDIO_EXT:
        return "audio"
    if ext in DOC_EXT:
        return "document"
    if X.is_archive(e.name):
        return "archive"
    return "other"


def passes(e, flt, now=None):
    """Does an entry match the search filters {kind, date, size}?"""
    if not flt:
        return True
    k = flt.get("kind")
    if k and kind_of(e) != k:
        return False
    d = flt.get("date")
    if d:
        now = now or time.time()
        age = now - (e.mtime or 0)
        lim = {"today": 86400, "week": 7 * 86400, "month": 31 * 86400, "year": 365 * 86400}.get(d)
        if d == "older":
            if age < 365 * 86400:
                return False
        elif lim and age > lim:
            return False
    s = flt.get("size")
    if s:
        if e.is_dir:
            return False
        lo, hi = {"tiny": (0, 16 << 10), "small": (16 << 10, 1 << 20), "medium": (1 << 20, 128 << 20),
                  "large": (128 << 20, 1 << 30), "huge": (1 << 30, 4 << 30),
                  "gigantic": (4 << 30, 1 << 62)}[s]
        if not lo <= e.size < hi:
            return False
    return True


# ==========================================================================
# Zoom slider for the status bar
# ==========================================================================

ZOOM_STEPS = ["details", "list", "small", "medium", "large", "xlarge"]


class ZoomSlider(QSlider):
    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setRange(0, len(ZOOM_STEPS) - 1)
        self.setPageStep(1)
        self.setFixedWidth(110)
        self.setFixedHeight(18)
        self.setToolTip("Icon size (Ctrl + mouse wheel)")
        look.styled(self, "QSlider::groove:horizontal{height:2px;background:%(slider_groove)s;}"
                          "QSlider::handle:horizontal{background:%(slider_handle)s;width:8px;margin:-6px 0;"
                          "border-radius:1px;}QSlider::handle:horizontal:hover{background:%(slider_handle_hover)s;}")

    def set_mode(self, mode):
        self.blockSignals(True)
        self.setValue(ZOOM_STEPS.index(mode) if mode in ZOOM_STEPS else 0)
        self.blockSignals(False)


# ==========================================================================
# Copy queue: one window for every file operation, run one after another
# ==========================================================================

class JobsWindow(QDialog):
    def __init__(self):
        super().__init__(None)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setWindowTitle("File operations")
        self.setMinimumWidth(470)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(16, 12, 16, 12)
        self.lay.setSpacing(10)
        self.rows = {}

    def add(self, job, waiting):
        row = QFrame()
        look.styled(row, "QFrame{border-bottom:1px solid %(rule)s;}QLabel{border:none;}")
        v = QVBoxLayout(row)
        v.setContentsMargins(0, 0, 0, 8)
        head = QLabel(job.headline())
        state = QLabel("Waiting for the operations above..." if waiting else "Preparing...")
        look.styled(state, "color:%(dim)s;")
        from PyQt6.QtWidgets import QProgressBar
        bar = QProgressBar()
        bar.setTextVisible(False)
        bar.setRange(0, 0 if not waiting else 1)
        h = QHBoxLayout()
        h.addWidget(bar, 1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(job.cancel)
        h.addWidget(cancel)
        v.addWidget(head)
        v.addLayout(h)
        v.addWidget(state)
        self.lay.addWidget(row)
        self.rows[job] = (row, head, bar, state)

        def progress(frac, headline, detail):
            if job not in self.rows:
                return
            head.setText(headline)
            fm = state.fontMetrics()
            state.setText("\n".join(fm.elidedText(l, Qt.TextElideMode.ElideMiddle, 420) for l in detail.split("\n")))
            if frac < 0:
                bar.setRange(0, 0)
            else:
                bar.setRange(0, 1000)
                bar.setValue(int(frac * 1000))
        job.progress.connect(progress)
        self._title()

    def started(self, job):
        if job in self.rows:
            row, head, bar, state = self.rows[job]
            bar.setRange(0, 0)
            state.setText("Preparing...")

    def remove(self, job):
        r = self.rows.pop(job, None)
        if r:
            r[0].setParent(None)
            r[0].deleteLater()
        self._title()
        if not self.rows:
            self.hide()
        else:
            self.adjustSize()

    def _title(self):
        n = len(self.rows)
        self.setWindowTitle(f"{n} operation{'s' if n != 1 else ''}" if n else "File operations")

    def reject(self):
        for job in list(self.rows):
            job.cancel()
        super().reject()


# ==========================================================================
# Arranging a right-click menu (M-100 modern redesign)
# ==========================================================================

_MENU_CONTEXT_BADGE = {
    "Pin to Quick access": "Folders",
    "Unpin from Quick access": "When pinned",
    "Extract All...": "Archives",
    "Extract here": "Archives",
    "Extract to": "Archives",
    "Edit with Notepad": "Files",
    "Open with": "Files",
    "Open with...": "Files",
    "Set as desktop background": "Images",
    "Convert / Resize image...": "Images",
    "Convert for DaVinci Resolve...": "Videos",
    "Play with mpv": "Media",
    "Actions": "Submenu",
    "Send to": "Submenu",
    "Rating": "Submenu",
    "Copy to": "Submenu",
    "Move to": "Submenu",
    "Give access to": "Submenu",
    "View": "Submenu",
    "Sort by": "Submenu",
    "Group by": "Submenu",
    "New": "Submenu",
}

_MENU_MINIMAL_ALLOW = {
    "Open", "Open in new tab", "Open with", "Open with...", "Quick Look",
    "Cut", "Copy", "Paste", "Delete", "Rename", "Properties",
    "View", "Sort by", "Refresh", "New", "Edit this menu", "Arrange this menu...",
}


class _MenuOrderDelegate(QStyledItemDelegate):
    """Paints drag grip, context badge, modern toggle switch, and hover remove on divider rows."""
    SEP = "---"

    def __init__(self, dialog):
        super().__init__(dialog)
        self.dlg = dialog

    def sizeHint(self, option, index):
        k = index.data(Qt.ItemDataRole.UserRole)
        return QSize(option.rect.width(), 28 if k == self.SEP else 34)

    def _rects(self, rect):
        del_rc = QRect(rect.right() - 28, rect.top() + 4, 22, rect.height() - 8)
        tog_rc = QRect(rect.right() - 46, rect.center().y() - 9, 34, 18)
        return del_rc, tog_rc

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rc = option.rect
        k = index.data(Qt.ItemDataRole.UserRole)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected:
            p.fillRect(rc, K.selfocus)
        elif hovered:
            p.fillRect(rc, K.hover)

        # Left drag handle (⋮⋮)
        grip_c = K.text if selected else K.dim
        gx = rc.left() + 8
        cy = rc.center().y()
        for dx in (0, 4):
            for dy in (-4, 0, 4):
                p.fillRect(gx + dx, cy + dy - 1, 2, 2, grip_c)

        if k == self.SEP:
            p.setPen(QPen(K.sep_item, 1))
            y = rc.center().y()
            left_x = rc.left() + 26
            right_x = rc.right() - (34 if hovered or selected else 12)
            label = " Divider "
            fm = p.fontMetrics()
            lw = fm.horizontalAdvance(label)
            mid = (left_x + right_x) // 2
            p.drawLine(left_x, y, max(left_x, mid - lw // 2 - 4), y)
            p.drawLine(min(right_x, mid + lw // 2 + 4), y, right_x, y)
            p.setPen(K.sep_item)
            p.drawText(QRect(mid - lw // 2 - 2, rc.top(), lw + 4, rc.height()),
                       Qt.AlignmentFlag.AlignCenter, label)
            if hovered or selected:
                del_rc, _ = self._rects(rc)
                p.setPen(K.warn_note)
                p.drawText(del_rc, Qt.AlignmentFlag.AlignCenter, "×")
            p.restore()
            return

        cs = index.data(Qt.ItemDataRole.CheckStateRole)
        shown = cs not in (None, 0, Qt.CheckState.Unchecked)
        badge = _MENU_CONTEXT_BADGE.get(k, "")
        del_rc, tog_rc = self._rects(rc)
        badge_w = (p.fontMetrics().horizontalAdvance(badge) + 14) if badge else 0
        text_right = tog_rc.left() - (badge_w + 10 if badge else 8)
        text_rc = QRect(rc.left() + 26, rc.top(), max(40, text_right - (rc.left() + 26)), rc.height())

        f = QFont(option.font)
        f.setStrikeOut(not shown)
        f.setItalic(not shown)
        p.setFont(f)
        p.setPen(K.text if (shown or selected) else K.disabled)
        elided = p.fontMetrics().elidedText(str(k or ""), Qt.TextElideMode.ElideRight, text_rc.width())
        p.drawText(text_rc, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

        if badge:
            b_rc = QRect(tog_rc.left() - badge_w - 6, rc.center().y() - 9, badge_w, 18)
            p.setPen(QPen(K.border, 1))
            p.setBrush(K.nav)
            p.drawRoundedRect(b_rc, 4, 4)
            f2 = QFont(option.font)
            f2.setPointSizeF(max(7.5, f2.pointSizeF() - 1.5))
            p.setFont(f2)
            p.setPen(K.dim)
            p.drawText(b_rc, Qt.AlignmentFlag.AlignCenter, badge)

        # Toggle switch pill
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(K.accent if shown else K.border)
        p.drawRoundedRect(tog_rc, 9, 9)
        knob_x = tog_rc.right() - 15 if shown else tog_rc.left() + 3
        p.setBrush(K.on_accent if shown else K.bg)
        p.drawEllipse(knob_x, tog_rc.top() + 3, 12, 12)
        p.restore()


class MenuOrderDialog(QDialog):
    """Drag entries (or divider rows) into the order you like, toggle visibility cleanly,
    switch between Files & folders / Empty space / Desktop targets, and preview live."""
    SEP = "---"

    def __init__(self, title, order, default, parent=None, hidden=()):
        super().__init__(parent)
        self.setWindowTitle("Arrange menu")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self._parent_win = parent
        self._targets, self._active_target = self._detect_targets(title, order, default, hidden, parent)
        self.default = list(self._targets[self._active_target]["default"])
        self._filter = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(8)

        # Top row: heading + segmented target switcher
        top = QHBoxLayout()
        head = QLabel("Arrange right-click menu")
        f = head.font()
        f.setBold(True)
        f.setPointSizeF(max(10.5, f.pointSizeF() + 1.5))
        head.setFont(f)
        top.addWidget(head)
        top.addStretch(1)
        self._target_btns = {}
        self._target_group = QButtonGroup(self)
        self._target_group.setExclusive(True)
        _btn_qss = "QPushButton{padding:3px 10px;min-width:0;}"
        for tkey, tlabel in (("items", "Files && folders"), ("background", "Empty space"), ("desktop", "Desktop")):
            b = QPushButton(tlabel)
            b.setCheckable(True)
            b.setChecked(tkey == self._active_target)
            b.setEnabled(tkey in self._targets)
            b.setStyleSheet(_btn_qss)
            b.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _c, k=tkey: self._switch_target(k))
            self._target_group.addButton(b)
            self._target_btns[tkey] = b
            top.addWidget(b)
        lay.addLayout(top)

        tip = QLabel("Drag by the left handle to reorder, click the toggle to hide/show, or add dividers. "
                     "Shift+right-click always shows the menu tools.")
        tip.setWordWrap(True)
        look.styled(tip, "color:%(note)s;")
        lay.addWidget(tip)

        # Toolbar: search + add divider + presets
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search entries...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        bar.addWidget(self.search, 1)
        self.buttons = {}
        for text, fn in (("+ Add divider", self._add_sep),
                         ("Move up", lambda: self._move(-1)),
                         ("Move down", lambda: self._move(1)),
                         ("Minimal", self._preset_minimal)):
            b = QPushButton(text)
            b.setStyleSheet(_btn_qss)
            b.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            b.clicked.connect(fn)
            bar.addWidget(b)
            self.buttons[text] = b
        lay.addLayout(bar)

        # Split body: left editor list + right live preview
        body = QHBoxLayout()
        body.setSpacing(12)

        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setMouseTracking(True)
        self.list.setItemDelegate(_MenuOrderDelegate(self))
        style = ("QListWidget{background:%(bg)s;color:%(text)s;border:1px solid %(border)s;border-radius:4px;}"
                 "QListWidget::item:selected{background:%(selfocus)s;color:%(text)s;}")
        look.styled(self.list, style)
        self.list.setMinimumSize(340, 290)
        self.list.viewport().installEventFilter(self)
        self.list.model().rowsMoved.connect(lambda *_: (setattr(self, "is_default", False), self._refresh_preview()))
        left.addWidget(self.list, 1)

        # Hidden list drawer (compact, kept synced for compatibility & quick unhide)
        hrow = QHBoxLayout()
        self.hidden_head = QLabel("Hidden: none")
        look.styled(self.hidden_head, "color:%(note)s;")
        hrow.addWidget(self.hidden_head, 1)
        show = QPushButton("Show")
        show.clicked.connect(self._show_selected_hidden)
        self.buttons["Show"] = show
        hrow.addWidget(show)
        left.addLayout(hrow)
        self.hidden_list = QListWidget()
        self.hidden_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        look.styled(self.hidden_list, style)
        self.hidden_list.setMaximumHeight(68)
        self.hidden_list.itemDoubleClicked.connect(lambda it: self._show_key(it.data(Qt.ItemDataRole.UserRole)))
        left.addWidget(self.hidden_list)
        body.addLayout(left, 3)

        # Right live preview
        prev_box = QFrame()
        prev_box.setObjectName("prevBox")
        prev_box.setMinimumWidth(250)
        prev_box.setMaximumWidth(290)
        look.styled(prev_box, "QFrame#prevBox{background:%(dialog)s;border:1px solid %(border)s;border-radius:4px;}")
        pl = QVBoxLayout(prev_box)
        pl.setContentsMargins(10, 8, 10, 10)
        pl.setSpacing(6)
        ph = QLabel("Live preview")
        look.styled(ph, "color:%(note)s;font-weight:bold;border:none;")
        pl.addWidget(ph)
        self.preview_scroll = QScrollArea()
        self.preview_scroll.setWidgetResizable(True)
        self.preview_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.preview_card = QFrame()
        self.preview_card.setObjectName("previewCard")
        look.styled(self.preview_card, "QFrame#previewCard{background:%(menu_bg)s;border:1px solid %(menu_border)s;}")
        self.preview_lay = QVBoxLayout(self.preview_card)
        self.preview_lay.setContentsMargins(2, 4, 2, 4)
        self.preview_lay.setSpacing(1)
        self.preview_scroll.setWidget(self.preview_card)
        pl.addWidget(self.preview_scroll, 1)
        body.addWidget(prev_box, 2)
        lay.addLayout(body, 1)

        # Clean balanced footer: [Reset to default] left, [Cancel] [OK] right
        bot = QHBoxLayout()
        rst = QPushButton("Reset to default")
        rst.clicked.connect(self._reset)
        self.buttons["Reset to default"] = rst
        bot.addWidget(rst)
        bot.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        bot.addWidget(cancel)
        bot.addWidget(ok)
        lay.addLayout(bot)

        self._filling = False
        self.list.itemChanged.connect(self._changed)
        look.on_restyle(self.list, self._tint)
        self._fill(order, hidden)
        self.is_default = False
        self.ensurePolished()
        mh = self.minimumSizeHint()
        self.resize(max(820, mh.width() + 24), max(540, mh.height()))

    def _detect_targets(self, title, order, default, hidden, parent):
        import explorer_features as EF
        cur_kind = "background" if "empty" in (title or "").lower() or "background" in (title or "").lower() else (
            "desktop" if "desktop" in (title or "").lower() else "items")
        targets = {
            cur_kind: {
                "order": list(order),
                "default": list(default),
                "hidden": list(hidden),
                "is_default": False,
                "touched": False,
            }
        }
        cfg = getattr(parent, "cfg", None)
        if isinstance(cfg, dict):
            for k in ("items", "background", "desktop"):
                if k == cur_kind:
                    continue
                saved = EF.fix_order(cfg.get("menu_order", {}).get(k))
                seen = list(cfg.get("menu_seen", {}).get(k, []))
                if k == "desktop" and not saved and not seen:
                    seen = ["View", "Sort by", "Refresh", "---", "Paste", "---", "New", "---",
                            "Display settings", "Personalize", "---", "Recycle Bin Properties"]
                if not saved and not seen:
                    continue
                base = list(saved or seen)
                base = EF.merge_order(base, seen)
                hid = [x for x in base if x != self.SEP and EF.is_hidden(cfg, k, x)]
                targets[k] = {
                    "order": base,
                    "default": list(seen or base),
                    "hidden": hid,
                    "is_default": False,
                    "touched": False,
                }
        return targets, cur_kind

    def _save_active_target(self):
        st = self._targets[self._active_target]
        st["order"] = [it.data(Qt.ItemDataRole.UserRole) for it in self._items()]
        st["hidden"] = self.hidden()
        st["is_default"] = self.is_default

    def _switch_target(self, target_key):
        if target_key == self._active_target or target_key not in self._targets:
            return
        self._save_active_target()
        self._active_target = target_key
        st = self._targets[target_key]
        self.default = list(st["default"])
        self._fill(st["order"], st["hidden"])
        self.is_default = st["is_default"]
        self._apply_filter(self.search.text())

    def target_changes(self):
        """Return {kind: {'order': [...], 'hidden': [...]}} for all edited targets."""
        self._save_active_target()
        out = {}
        for k, st in self._targets.items():
            if st["touched"] or k == self._active_target:
                ord_val = [] if (st["is_default"] and st["order"] == st["default"]) else list(st["order"])
                out[k] = {"order": ord_val, "hidden": list(st["hidden"])}
        return out

    def eventFilter(self, obj, ev):
        from PyQt6.QtCore import QEvent
        if obj is self.list.viewport() and ev.type() == QEvent.Type.MouseButtonRelease:
            pos = ev.position().toPoint()
            it = self.list.itemAt(pos)
            if it is not None:
                rc = self.list.visualItemRect(it)
                k = it.data(Qt.ItemDataRole.UserRole)
                if k == self.SEP and pos.x() >= rc.right() - 30:
                    row = self.list.row(it)
                    self.list.takeItem(row)
                    self.is_default = False
                    self._targets[self._active_target]["touched"] = True
                    self._refresh_preview()
                    return True
                if k != self.SEP and pos.x() >= rc.right() - 50:
                    on = it.checkState() == Qt.CheckState.Checked
                    it.setCheckState(Qt.CheckState.Unchecked if on else Qt.CheckState.Checked)
                    return True
        return super().eventFilter(obj, ev)

    def showEvent(self, e):
        for b in self.buttons.values():
            b.ensurePolished()
        super().showEvent(e)

    def _apply_filter(self, text):
        q = (text or "").strip().lower()
        self._filter = q
        for it in self._items():
            k = it.data(Qt.ItemDataRole.UserRole)
            it.setHidden(bool(q) and (k == self.SEP or q not in str(k).lower()))

    def _fill(self, order, hidden=()):
        self._filling = True
        self.list.clear()
        hidden = set(hidden)
        for k in order:
            it = QListWidgetItem("" if k == self.SEP else k)
            it.setData(Qt.ItemDataRole.UserRole, k)
            if k != self.SEP:
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Unchecked if k in hidden else Qt.CheckState.Checked)
            else:
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
            self.list.addItem(it)
        self._tint()
        self._filling = False
        self._sync_hidden()

    def _items(self):
        return [self.list.item(i) for i in range(self.list.count())]

    def _tint(self, _w=None):
        was = getattr(self, "_filling", False)
        self._filling = True
        try:
            for it in self._items():
                k = it.data(Qt.ItemDataRole.UserRole)
                if k == self.SEP:
                    it.setForeground(K.sep_item)
                    continue
                f = it.font()
                hid = it.checkState() == Qt.CheckState.Unchecked
                f.setStrikeOut(hid)
                f.setItalic(hid)
                it.setFont(f)
        finally:
            self._filling = was
        self._refresh_preview()

    def _changed(self, _it):
        if self._filling:
            return
        self.is_default = False
        self._targets[self._active_target]["touched"] = True
        self._filling = True
        self._tint()
        self._filling = False
        self._sync_hidden()

    def _sync_hidden(self):
        self.hidden_list.clear()
        for k in self.hidden():
            it = QListWidgetItem(k)
            it.setData(Qt.ItemDataRole.UserRole, k)
            self.hidden_list.addItem(it)
        none = not self.hidden_list.count()
        self.hidden_head.setText("Hidden: none" if none else "Hidden (double-click to restore):")
        self.hidden_list.setVisible(not none)
        self.buttons["Show"].setVisible(not none)
        self.buttons["Show"].setEnabled(not none)

    def _refresh_preview(self):
        if not hasattr(self, "preview_lay"):
            return
        import menuglyphs as MG
        while self.preview_lay.count():
            ch = self.preview_lay.takeAt(0)
            w = ch.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        prev_sep = True
        rows = []
        for it in self._items():
            k = it.data(Qt.ItemDataRole.UserRole)
            if k == self.SEP:
                if not prev_sep:
                    rows.append(self.SEP)
                    prev_sep = True
            elif it.checkState() != Qt.CheckState.Unchecked:
                rows.append(k)
                prev_sep = False
        while rows and rows[-1] == self.SEP:
            rows.pop()
        for k in rows:
            if k == self.SEP:
                sep = QFrame()
                sep.setFixedHeight(1)
                look.styled(sep, "background:%(menu_sep)s;border:none;margin:3px 6px;")
                self.preview_lay.addWidget(sep)
                continue
            row = QWidget()
            row.setFixedHeight(26)
            rl = QHBoxLayout(row)
            rl.setContentsMargins(6, 3, 8, 3)
            rl.setSpacing(8)
            ic_lbl = QLabel()
            ic_lbl.setFixedSize(16, 16)
            ic_lbl.setStyleSheet("border:none;background:transparent;")
            gname = MG.FOR_TEXT.get(k)
            if gname:
                ic_lbl.setPixmap(MG.icon(gname).pixmap(16, 16))
            rl.addWidget(ic_lbl)
            tx = QLabel(k)
            look.styled(tx, "color:%(text)s;border:none;background:transparent;")
            rl.addWidget(tx, 1)
            if _MENU_CONTEXT_BADGE.get(k) == "Submenu":
                arr = QLabel("▸")
                look.styled(arr, "color:%(dim)s;border:none;background:transparent;")
                rl.addWidget(arr)
            self.preview_lay.addWidget(row)
        self.preview_lay.addStretch(1)

    def set_shown(self, key, shown):
        for it in self._items():
            if it.data(Qt.ItemDataRole.UserRole) == key:
                it.setCheckState(Qt.CheckState.Checked if shown else Qt.CheckState.Unchecked)

    def _show_key(self, key):
        self.set_shown(key, True)

    def _show_selected_hidden(self):
        it = self.hidden_list.currentItem() or self.hidden_list.item(0)
        if it is not None:
            self._show_key(it.data(Qt.ItemDataRole.UserRole))

    def _toggle_current(self):
        it = self.list.currentItem()
        if it is None or it.data(Qt.ItemDataRole.UserRole) == self.SEP:
            return
        on = it.checkState() == Qt.CheckState.Checked
        it.setCheckState(Qt.CheckState.Unchecked if on else Qt.CheckState.Checked)

    def _move(self, d):
        r = self.list.currentRow()
        if r < 0 or not 0 <= r + d < self.list.count():
            return
        it = self.list.takeItem(r)
        self.list.insertItem(r + d, it)
        self.list.setCurrentRow(r + d)
        self.is_default = False
        self._targets[self._active_target]["touched"] = True
        self._refresh_preview()

    def _add_sep(self):
        r = max(self.list.currentRow(), 0)
        it = QListWidgetItem("")
        it.setData(Qt.ItemDataRole.UserRole, self.SEP)
        it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
        it.setForeground(K.sep_item)
        self._filling = True
        self.list.insertItem(r + 1 if self.list.count() else 0, it)
        self._filling = False
        self.list.setCurrentRow(min(self.list.count() - 1, r + 1))
        self.is_default = False
        self._targets[self._active_target]["touched"] = True
        self._refresh_preview()

    def _del_sep(self):
        r = self.list.currentRow()
        if r >= 0 and self.list.item(r).data(Qt.ItemDataRole.UserRole) == self.SEP:
            self.list.takeItem(r)
            self.is_default = False
            self._targets[self._active_target]["touched"] = True
            self._refresh_preview()

    def _preset_minimal(self):
        for it in self._items():
            k = it.data(Qt.ItemDataRole.UserRole)
            if k != self.SEP:
                it.setCheckState(Qt.CheckState.Checked if k in _MENU_MINIMAL_ALLOW else Qt.CheckState.Unchecked)
        self.is_default = False
        self._targets[self._active_target]["touched"] = True

    def _reset(self):
        """Default order, every entry shown."""
        self._fill(self.default)
        self.is_default = True
        self._targets[self._active_target]["touched"] = True

    def order(self):
        """The new order, or [] for the default one."""
        out = [it.data(Qt.ItemDataRole.UserRole) for it in self._items()]
        return [] if self.is_default and out == self.default else out

    def hidden(self):
        """The entries left unticked, in list order."""
        return [it.data(Qt.ItemDataRole.UserRole) for it in self._items()
                if it.data(Qt.ItemDataRole.UserRole) != self.SEP and it.checkState() == Qt.CheckState.Unchecked]


class ExtractDialog(QDialog):
    """The "Extract Compressed (Zipped) Folders" dialog: destination, Browse, show when done."""

    def __init__(self, archive_path, parent=None):
        super().__init__(parent)
        import archive
        self.setWindowTitle("Extract Compressed (Zipped) Folders")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 14)
        head = QLabel("Select a Destination and Extract Files")
        look.styled(head, "color:%(link)s;font-size:12pt;")
        lay.addWidget(head)
        lay.addSpacing(14)
        lay.addWidget(QLabel("Files will be extracted to this folder:"))
        row = QHBoxLayout()
        self.path = QLineEdit(os.path.join(os.path.dirname(archive_path), archive.stem(os.path.basename(archive_path))))
        row.addWidget(self.path, 1)
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        lay.addLayout(row)
        lay.addSpacing(10)
        self.show_files = QCheckBox("Show extracted files when complete")
        self.show_files.setChecked(True)
        lay.addWidget(self.show_files)
        self.note = QLabel("")
        look.styled(self.note, "color:%(warn_note)s;")
        lay.addWidget(self.note)
        lay.addStretch(1)
        lay.addSpacing(16)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.ok = QPushButton("Extract")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(self.ok)
        buttons.addWidget(cancel)
        lay.addLayout(buttons)

    def _browse(self):
        start = self.dest()
        while start and not os.path.isdir(start):
            parent = os.path.dirname(start)
            if parent == start:
                break
            start = parent
        d = core.pick_folder(self, "Select a destination", start or core.HOME)
        if d:
            self.path.setText(d)

    def dest(self):
        return os.path.normpath(os.path.expanduser(self.path.text().strip())) if self.path.text().strip() else ""

    def _accept(self):
        d = self.dest()
        if not d or not os.path.isabs(d):
            self.note.setText("Type the full path of a folder.")
        elif os.path.lexists(d) and not os.path.isdir(d):
            self.note.setText("A file with this name is in the way.")
        else:
            self.accept()


class MapDriveDialog(QDialog):
    """The "Map Drive" dialog: assign a drive letter to a LAN network share or local folder,
    with LAN share discovery and optional kernel CIFS boot automount."""

    def __init__(self, free, history=(), parent=None):
        super().__init__(parent)
        self.setWindowTitle("Map Network Drive")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(580)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 14)
        head = QLabel("Map a drive letter to a network share or folder")
        look.styled(head, "color:%(link)s;font-size:12pt;")
        lay.addWidget(head)
        lay.addSpacing(4)
        lay.addWidget(QLabel("Choose a drive letter and select a LAN shared folder or local folder:"))
        lay.addSpacing(8)
        grid = QGridLayout()
        grid.addWidget(QLabel("Drive:"), 0, 0)
        self.letter = QComboBox()
        for c in free:
            self.letter.addItem(c + ":", c)
        grid.addWidget(self.letter, 0, 1, Qt.AlignmentFlag.AlignLeft)
        grid.addWidget(QLabel("Folder:"), 1, 0)
        self.folder = QComboBox()
        self.folder.setEditable(True)
        for h in history:
            self.folder.addItem(h)
        self.folder.setCurrentText("")
        self.folder.setMinimumWidth(320)
        self.folder.currentTextChanged.connect(self._update_smb_opts)
        grid.addWidget(self.folder, 1, 1)
        pick_row = QHBoxLayout()
        pick_row.setSpacing(6)
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        pick_row.addWidget(browse)
        self.lan_btn = QPushButton("LAN shares...")
        self.lan_btn.clicked.connect(self._browse_lan)
        pick_row.addWidget(self.lan_btn)
        grid.addLayout(pick_row, 1, 2)
        example = QLabel("Example: \\\\server\\share, smb://server/share, or /path/to/folder")
        look.styled(example, "color:%(dim)s;")
        grid.addWidget(example, 2, 1)
        lay.addLayout(grid)
        lay.addSpacing(6)
        self.reconnect = QCheckBox("Reconnect at sign-in")
        self.reconnect.setChecked(True)
        lay.addWidget(self.reconnect)
        self.other = QCheckBox("Connect using different credentials")
        lay.addWidget(self.other)
        self.automount = QCheckBox("Register permanent kernel CIFS automount at boot (asks admin password)")
        self.automount.setVisible(False)
        lay.addWidget(self.automount)
        self.note = QLabel("")
        look.styled(self.note, "color:%(warn_note)s;")
        lay.addWidget(self.note)
        lay.addStretch(1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.ok = QPushButton("Finish")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(self.ok)
        buttons.addWidget(cancel)
        lay.addLayout(buttons)
        self.ok.setEnabled(bool(free))
        if not free:
            self.note.setText("Every drive letter is in use.")

    def _update_smb_opts(self, text):
        self.automount.setVisible(False)

    def _browse(self):
        d = core.pick_folder(self, "Browse For Folder", core.HOME)
        if d:
            self.folder.setCurrentText(d)

    @staticmethod
    def _scan_lan(cfg, discover_fn=None, shares_fn=None):
        disc = discover_fn or X.discover_hosts
        lister = shares_fn or X.list_shares
        out = []
        try:
            hosts = disc(cfg, timeout=4) or []
        except Exception:
            hosts = []
        for host in hosts[:12]:
            h = host[1] if isinstance(host, (list, tuple)) else str(host)
            try:
                shares = lister(h) or []
            except OSError:
                continue
            for item in shares:
                s = item[0] if isinstance(item, (list, tuple)) else str(item)
                comment = item[1] if isinstance(item, (list, tuple)) and len(item) > 1 else ""
                label = "%s (%s)" % (s, comment or h) if comment else "%s (%s)" % (s, h)
                out.append(("\\\\" + h + "\\" + s, label))
        return out

    def _browse_lan(self):
        import devices
        dlg = QDialog(self)
        dlg.setWindowTitle("Browse LAN Shared Folders")
        dlg.setMinimumSize(420, 320)
        dl = QVBoxLayout(dlg)
        info = QLabel("Scanning local network for SMB hosts and shares...")
        dl.addWidget(info)
        lw = QListWidget()
        dl.addWidget(lw, 1)
        brow = QHBoxLayout()
        brow.addStretch(1)
        pick = QPushButton("Select")
        pick.setEnabled(False)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(dlg.reject)
        brow.addWidget(pick)
        brow.addWidget(cancel)
        dl.addLayout(brow)
        lw.itemSelectionChanged.connect(lambda: pick.setEnabled(bool(lw.currentItem())))
        lw.itemDoubleClicked.connect(lambda _it: dlg.accept())
        pick.clicked.connect(dlg.accept)
        cfg = getattr(self.parentWidget(), "cfg", None) or core.load_config()

        def scan():
            if devices.in_test():
                return []
            return self._scan_lan(cfg)

        def loaded(items):
            if not dlg.isVisible():
                return
            for unc, label in items or ():
                it = QListWidgetItem("%s   [%s]" % (unc, label))
                it.setData(Qt.ItemDataRole.UserRole, unc)
                lw.addItem(it)
            info.setText("Select a shared folder:" if lw.count() else "No LAN SMB shares advertised.")

        core.run_async(scan, loaded)
        if dlg.exec() and lw.currentItem():
            self.folder.setCurrentText(lw.currentItem().data(Qt.ItemDataRole.UserRole))

    def _accept(self):
        import netmap
        if netmap.parse_target(self.folder.currentText()) is None:
            self.note.setText("This folder can't be found. Type \\\\server\\share or a folder on this PC.")
            return
        self.accept()

    def values(self):
        return {"letter": self.letter.currentData(), "target": self.folder.currentText().strip(),
                "reconnect": self.reconnect.isChecked(), "other": self.other.isChecked(),
                "automount": False}


class CredentialsDialog(QDialog):
    """"Enter network credentials": user name (DOMAIN\\user or user), password, remember.  The
    password goes only to netmount_helper.py over a pipe."""

    def __init__(self, where, message="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Network credentials")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 14)
        head = QLabel("Enter network credentials")
        look.styled(head, "font-size:12pt;")
        lay.addWidget(head)
        lay.addWidget(QLabel("Enter your credentials to connect to: " + where))
        if message:
            m = QLabel(message)
            m.setWordWrap(True)
            look.styled(m, "color:%(warn_note)s;")
            lay.addWidget(m)
        self.user = QLineEdit()
        self.user.setPlaceholderText("User name (or DOMAIN\\user)")
        self.password = QLineEdit()
        self.password.setPlaceholderText("Password")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        lay.addWidget(self.user)
        lay.addWidget(self.password)
        self.remember = QCheckBox("Remember my credentials")
        lay.addWidget(self.remember)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addWidget(cancel)
        lay.addLayout(buttons)

    def values(self):
        user, domain = self.user.text().strip(), ""
        if "\\" in user:
            domain, user = user.split("\\", 1)
        return {"user": user, "domain": domain, "password": self.password.text(),
                "remember": self.remember.isChecked()}


class DisconnectDialog(QDialog):
    """"Disconnect Network Drives": the mapped drives; the selected ones are disconnected."""

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Disconnect Network Drives")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Select the network drive(s) you want to disconnect, and then click OK."))
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        for key, text in items:
            it = QListWidgetItem(text)
            it.setData(Qt.ItemDataRole.UserRole, key)
            self.list.addItem(it)
        lay.addWidget(self.list)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addWidget(cancel)
        lay.addLayout(buttons)

    def keys(self):
        return [it.data(Qt.ItemDataRole.UserRole) for it in self.list.selectedItems()]


# ==========================================================================
# Change Drive Letter (M-101)
# ==========================================================================

class ChangeLetterDialog(QDialog):
    """Change drive letter with optional 1-click swap when a letter is already in use."""

    def __init__(self, drive, all_drives, parent=None):
        super().__init__(parent)
        self.drive = drive
        self.setWindowTitle("Change Drive Letter")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        cur = drive.get("letter")
        head = QLabel("Assign a drive letter to %s:" % (drive.get("name") or drive.get("label") or drive.get("key")))
        head.setWordWrap(True)
        lay.addWidget(head)
        self.combo = QComboBox()
        used_by = {d.get("letter"): d for d in all_drives if d is not drive and d.get("letter")}
        for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            if c == "C":
                continue
            other = used_by.get(c)
            if other:
                oname = other.get("name") or other.get("label") or other.get("key")
                self.combo.addItem("%s:  (in use by %s — swap)" % (c, oname), (c, other))
            else:
                self.combo.addItem("%s:" % c, (c, None))
        self.combo.addItem("None (remove drive letter)", (None, None))
        if cur:
            for i in range(self.combo.count()):
                if self.combo.itemData(i)[0] == cur:
                    self.combo.setCurrentIndex(i)
                    break
        lay.addWidget(self.combo)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        look.styled(self.note, "color:%(note)s;")
        lay.addWidget(self.note)
        self.combo.currentIndexChanged.connect(self._update_note)
        self._update_note()
        bot = QHBoxLayout()
        bot.addStretch(1)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self._on_ok)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bot.addWidget(ok)
        bot.addWidget(cancel)
        lay.addLayout(bot)

    def _update_note(self):
        data = self.combo.currentData()
        if not data:
            return
        letter, other = data
        if other is not None:
            oname = other.get("name") or other.get("label") or other.get("key")
            cur = self.drive.get("letter")
            if cur:
                self.note.setText("Clicking OK swaps letters: this drive gets %s:, and %s gets %s:." % (letter, oname, cur))
            else:
                self.note.setText("Clicking OK moves %s: here and unassigns %s." % (letter, oname))
        elif letter is None:
            self.note.setText("Removing the letter hides this drive from This PC without deleting data.")
        else:
            self.note.setText("")

    def _on_ok(self):
        letter, other = self.combo.currentData()
        if other is not None and letter == self.drive.get("letter"):
            self.accept()
            return
        self.accept()

    def selection(self):
        letter, other = self.combo.currentData()
        return {"letter": letter, "swap": other is not None, "other": other}


# ==========================================================================
# Recycle Bin Properties (M-44, cleanly reusable by Desktop)
# ==========================================================================

class RecycleBinPropertiesDialog(QDialog):
    """Per-location Recycle Bin size limit, immediate-delete policy, confirmation toggle, and Empty."""

    def __init__(self, cfg, on_apply=None, on_empty=None, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._on_apply = on_apply
        self._on_empty = on_empty
        self.setWindowTitle("Recycle Bin Properties")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.resize(520, 470)
        self._locs = X.trash_locations_info(cfg)
        self._policies = {loc["key"]: {"max_mb": loc["max_mb"], "immediate": loc["immediate"]} for loc in self._locs}
        self._loading = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)

        lay.addWidget(QLabel("Recycle Bin Location:"))
        self.table = QTableWidget(len(self._locs), 4)
        self.table.setHorizontalHeaderLabels(["Location", "Used", "Free space", "Policy"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in (1, 2, 3):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        look.styled(self.table, "QTableWidget{background:%(field)s;color:%(text)s;border:1px solid %(border)s;}"
                               "QHeaderView::section{background:%(dialog)s;color:%(text)s;border:1px solid %(border)s;padding:3px 6px;}")
        self.table.setMinimumHeight(130)
        lay.addWidget(self.table, 1)

        box = QGroupBox("Settings for selected location")
        bl = QVBoxLayout(box)
        self.custom_radio = QRadioButton("Custom size:")
        self.imm_radio = QRadioButton("Don't move files to the Recycle Bin. Remove files immediately when deleted.")
        sz_row = QHBoxLayout()
        sz_row.addWidget(self.custom_radio)
        sz_row.addWidget(QLabel("Maximum size (MB):"))
        self.max_mb = QSpinBox()
        self.max_mb.setRange(1, 1048576)
        self.max_mb.setValue(4096)
        sz_row.addWidget(self.max_mb)
        sz_row.addStretch(1)
        bl.addLayout(sz_row)
        bl.addWidget(self.imm_radio)
        lay.addWidget(box)

        self.confirm_cb = QCheckBox("Display delete confirmation dialog")
        self.confirm_cb.setChecked(bool(cfg.get("confirm_trash", True)))
        lay.addWidget(self.confirm_cb)

        act_row = QHBoxLayout()
        self.empty_btn = QPushButton("Empty Recycle Bin")
        self.empty_btn.clicked.connect(self._empty_now)
        act_row.addWidget(self.empty_btn)
        act_row.addStretch(1)
        lay.addLayout(act_row)

        bot = QHBoxLayout()
        bot.addStretch(1)
        self.ok_btn = QPushButton("OK")
        self.ok_btn.setDefault(True)
        self.cancel_btn = QPushButton("Cancel")
        self.apply_btn = QPushButton("Apply")
        self.apply_btn.setEnabled(False)
        for b in (self.ok_btn, self.cancel_btn, self.apply_btn):
            b.setMinimumWidth(75)
            bot.addWidget(b)
        lay.addLayout(bot)

        self._populate_table()
        self.table.currentCellChanged.connect(lambda r, *_: self._select_row(r))
        self.custom_radio.toggled.connect(self._policy_edited)
        self.imm_radio.toggled.connect(self._policy_edited)
        self.max_mb.valueChanged.connect(self._policy_edited)
        self.confirm_cb.toggled.connect(lambda _v: self.apply_btn.setEnabled(True))
        self.apply_btn.clicked.connect(self.apply_changes)
        self.ok_btn.clicked.connect(self._ok)
        self.cancel_btn.clicked.connect(self.reject)
        if self._locs:
            self.table.selectRow(0)
            self._select_row(0)

    def _populate_table(self):
        for i, loc in enumerate(self._locs):
            pol = self._policies[loc["key"]]
            self.table.setItem(i, 0, QTableWidgetItem(loc["label"]))
            self.table.setItem(i, 1, QTableWidgetItem(core.fmt_size(loc["used"])))
            self.table.setItem(i, 2, QTableWidgetItem(core.fmt_size(loc["free"]) if loc["free"] is not None else "—"))
            ptxt = "Immediate delete" if pol["immediate"] else (("%d MB max" % pol["max_mb"]) if pol["max_mb"] else "Unlimited")
            self.table.setItem(i, 3, QTableWidgetItem(ptxt))

    def _cur_key(self):
        r = self.table.currentRow()
        return self._locs[r]["key"] if 0 <= r < len(self._locs) else None

    def _select_row(self, row):
        if not 0 <= row < len(self._locs):
            return
        self._loading = True
        try:
            pol = self._policies[self._locs[row]["key"]]
            self.imm_radio.setChecked(bool(pol["immediate"]))
            self.custom_radio.setChecked(not pol["immediate"])
            self.max_mb.setValue(int(pol["max_mb"] or 4096))
            self.max_mb.setEnabled(not pol["immediate"])
        finally:
            self._loading = False

    def _policy_edited(self, *_):
        if self._loading:
            return
        key = self._cur_key()
        if key is None:
            return
        imm = self.imm_radio.isChecked()
        self.max_mb.setEnabled(not imm)
        self._policies[key] = {"max_mb": None if imm else int(self.max_mb.value()), "immediate": imm}
        r = self.table.currentRow()
        if 0 <= r < self.table.rowCount():
            self.table.item(r, 3).setText("Immediate delete" if imm else "%d MB max" % self.max_mb.value())
        self.apply_btn.setEnabled(True)

    def _empty_now(self):
        if self._on_empty is not None:
            self._on_empty()
        else:
            r = QMessageBox.question(self, "Empty Recycle Bin",
                                     "Are you sure you want to permanently delete all items in the Recycle Bin?")
            if r != QMessageBox.StandardButton.Yes:
                return
            errors = X.empty_trash()
            X.trash_changed()
            if not errors:
                core.play_event_sound("empty_trash")

        def reloaded(locs):
            if isinstance(locs, list):
                self._locs = locs
                self._populate_table()
        if core._bridge is not None:
            core.run_async(lambda: X.trash_locations_info(self.cfg), reloaded)
        else:
            reloaded(X.trash_locations_info(self.cfg))

    def apply_changes(self):
        limits = {}
        for k, pol in self._policies.items():
            if pol["immediate"] or pol["max_mb"]:
                limits[k] = {"max_mb": pol["max_mb"], "immediate": bool(pol["immediate"])}
        self.cfg["trash_limits"] = limits
        self.cfg["confirm_trash"] = bool(self.confirm_cb.isChecked())
        core.save_config(self.cfg)
        if core._bridge is not None and not self._is_direct_test():
            core.run_async(lambda: X.enforce_trash_limits(self.cfg),
                           lambda _n: self._on_apply(self.cfg) if self._on_apply else None)
        else:
            X.enforce_trash_limits(self.cfg)
            if self._on_apply is not None:
                self._on_apply(self.cfg)
        self.apply_btn.setEnabled(False)

    @staticmethod
    def _is_direct_test():
        import devices
        return devices.in_test()

    def _ok(self):
        self.apply_changes()
        self.accept()


def show_recycle_bin_properties(cfg, on_apply=None, on_empty=None, parent=None):
    """Convenience entry point so Desktop or Explorer can open Recycle Bin Properties uniformly."""
    d = RecycleBinPropertiesDialog(cfg, on_apply=on_apply, on_empty=on_empty, parent=parent)
    return d.exec()


# ==========================================================================
# Quick Look Preview Popup (M-105 #3)
# ==========================================================================

class QuickLookDialog(QDialog):
    """Lightweight modal/floating Quick Look preview for images, text, video/audio, PDFs & archives."""
    MAX_TEXT_BYTES = 256 * 1024

    def __init__(self, paths, index=0, on_open=None, parent=None):
        super().__init__(parent)
        self.paths = list(paths or [])
        self.idx = max(0, min(index, len(self.paths) - 1)) if self.paths else 0
        self._on_open = on_open
        self._gen = 0
        self.setWindowTitle("Quick Look")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.resize(760, 540)
        look.styled(self, "QDialog{background:%(dialog)s;color:%(text)s;}")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        head = QHBoxLayout()
        self.title_lbl = QLabel("")
        f = self.title_lbl.font()
        f.setBold(True)
        f.setPointSizeF(max(10.5, f.pointSizeF() + 1.0))
        self.title_lbl.setFont(f)
        head.addWidget(self.title_lbl, 1)
        self.meta_lbl = QLabel("")
        look.styled(self.meta_lbl, "color:%(dim)s;")
        head.addWidget(self.meta_lbl)
        lay.addLayout(head)

        self.body = QFrame()
        look.styled(self.body, "QFrame{background:%(bg)s;border:1px solid %(border)s;border-radius:4px;}")
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(10, 10, 10, 10)
        lay.addWidget(self.body, 1)

        foot = QHBoxLayout()
        self.prev_btn = QPushButton("‹ Prev")
        self.next_btn = QPushButton("Next ›")
        self.prev_btn.clicked.connect(lambda: self.step(-1))
        self.next_btn.clicked.connect(lambda: self.step(1))
        foot.addWidget(self.prev_btn)
        foot.addWidget(self.next_btn)
        foot.addStretch(1)
        self.open_btn = QPushButton("Open")
        self.open_btn.clicked.connect(self._open_cur)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        foot.addWidget(self.open_btn)
        foot.addWidget(close_btn)
        lay.addLayout(foot)

        for seq, fn in (("Left", lambda: self.step(-1)), ("Up", lambda: self.step(-1)),
                        ("Right", lambda: self.step(1)), ("Down", lambda: self.step(1))):
            QShortcut(QKeySequence(seq), self, fn)
        self.show_current()

    def current_path(self):
        return self.paths[self.idx] if 0 <= self.idx < len(self.paths) else None

    def step(self, delta):
        if len(self.paths) <= 1:
            return
        self.idx = (self.idx + delta) % len(self.paths)
        self.show_current()

    def _open_cur(self):
        p = self.current_path()
        self.accept()
        if p and self._on_open:
            self._on_open(p)

    def _clear_body(self):
        while self.body_lay.count():
            ch = self.body_lay.takeAt(0)
            if ch.widget():
                ch.widget().deleteLater()

    def show_current(self):
        self._gen += 1
        gen = self._gen
        self._clear_body()
        p = self.current_path()
        self.prev_btn.setEnabled(len(self.paths) > 1)
        self.next_btn.setEnabled(len(self.paths) > 1)
        if not p:
            self.title_lbl.setText("No item selected")
            return
        name = os.path.basename(p)
        ext = core.ext_of(name)
        self.title_lbl.setText(name)
        try:
            st = os.stat(p)
            sz_txt = "Folder" if os.path.isdir(p) else core.fmt_size(st.st_size)
            self.meta_lbl.setText("%s  ·  %s" % (core.type_name(name, os.path.isdir(p)), sz_txt))
        except OSError:
            self.meta_lbl.setText(core.type_name(name, os.path.isdir(p)))

        if ext in core.IMAGE_EXT:
            rd = QImageReader(p)
            rd.setAutoTransform(True)
            sz = rd.size()
            ok_sz = (sz.isValid() and 0 < sz.width() <= 16384 and 0 < sz.height() <= 16384
                     and sz.width() * sz.height() <= 100_000_000)
            if ok_sz or ext == "svg":
                if sz.isValid() and (sz.width() > 700 or sz.height() > 410):
                    rd.setScaledSize(sz.scaled(700, 410, Qt.AspectRatioMode.KeepAspectRatio))
                elif ext == "svg":
                    rd.setScaledSize(QSize(700, 410))
                img = rd.read()
                if not img.isNull() and 0 < img.width() <= 16384 and 0 < img.height() <= 16384:
                    w_txt = "%dx%d" % (sz.width(), sz.height()) if sz.isValid() else "%dx%d" % (img.width(), img.height())
                    self.meta_lbl.setText("%s  ·  %s" % (w_txt, self.meta_lbl.text()))
                    lbl = QLabel()
                    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    pm = QPixmap.fromImage(img).scaled(700, 410, Qt.AspectRatioMode.KeepAspectRatio,
                                                       Qt.TransformationMode.SmoothTransformation)
                    lbl.setPixmap(pm)
                    self.body_lay.addWidget(lbl, 1)
                    return

        if ext in ("txt", "md", "py", "json", "toml", "yaml", "yml", "ini", "cfg", "conf",
                   "sh", "log", "csv", "xml", "html", "css", "js", "ts", "rs", "c", "cpp", "h"):
            try:
                with open(p, "rb") as f:
                    raw = f.read(self.MAX_TEXT_BYTES)
                if b"\0" not in raw[:2048]:
                    ed = QPlainTextEdit()
                    ed.setReadOnly(True)
                    fnt = QFont("monospace")
                    fnt.setStyleHint(QFont.StyleHint.Monospace)
                    ed.setFont(fnt)
                    ed.setPlainText(raw.decode("utf-8", errors="replace"))
                    look.styled(ed, "background:%(bg)s;color:%(text)s;border:none;")
                    self.body_lay.addWidget(ed, 1)
                    return
            except OSError:
                pass

        if ext == "pdf":
            lbl = QLabel("Loading PDF preview...")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.body_lay.addWidget(lbl, 1)

            def render_pdf():
                return W._pdf_page1(p, 680)

            def done_pdf(img):
                if gen != self._gen or not self.isVisible():
                    return
                if img is not None and not img.isNull():
                    lbl.setPixmap(QPixmap.fromImage(img).scaled(
                        680, 410, Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation))
                    return
                lbl.setText("PDF document — click Open to view.")

            core.run_async(render_pdf, done_pdf)
            return

        if X.is_archive(name):
            import archive
            lw = QListWidget()
            look.styled(lw, "background:%(bg)s;color:%(text)s;border:none;")
            lw.addItem("Reading archive...")
            self.body_lay.addWidget(lw, 1)

            def load_arc():
                try:
                    return archive.inspect(p).get("entries") or []
                except archive.NeedsPassword:
                    return None
                except Exception:
                    return []

            def done_arc(entries):
                if gen != self._gen or not self.isVisible():
                    return
                lw.clear()
                if entries is None:
                    lw.addItem("Password-protected archive.")
                    return
                for ent in entries[:250]:
                    lw.addItem("%s   (%s)" % (ent.name or ent.raw, "Folder" if ent.is_dir else core.fmt_size(ent.size)))
                if not entries:
                    lw.addItem("Empty archive.")
                elif len(entries) > 250:
                    lw.addItem("... and %d more items" % (len(entries) - 250))
                self.meta_lbl.setText("%d items  ·  %s" % (len(entries), self.meta_lbl.text()))

            if core._bridge is not None:
                core.run_async(load_arc, done_arc)
            else:
                done_arc(load_arc())
            return

        if ext in core.VIDEO_EXT or ext in core.AUDIO_EXT:
            box = QListWidget()
            look.styled(box, "background:%(bg)s;color:%(text)s;border:none;")
            box.addItem("Loading media info...")
            self.body_lay.addWidget(box, 1)

            def done_med(info):
                if gen != self._gen or not self.isVisible():
                    return
                box.clear()
                for k, v in info or ():
                    box.addItem("%s:  %s" % (k, v))
                if not info:
                    box.addItem("Media file — click Open or Play with mpv.")

            if core._bridge is not None:
                core.run_async(lambda: X.media_info(p) or [], done_med)
            else:
                done_med(X.media_info(p) or [])
            return

        info = QLabel("Path: %s\nType: %s" % (p, self.meta_lbl.text()))
        info.setWordWrap(True)
        info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body_lay.addWidget(info, 1)


# ==========================================================================
# Eject / Busy Unlocker Dialog (M-105 #4)
# ==========================================================================

class BusyUnlockerDialog(QDialog):
    """Inspect processes holding open handles on a drive/folder and let the user close & retry."""
    RETRY = 1

    def __init__(self, target, error_msg="", handles_fn=None, kill_fn=None, mount_eject=False, parent=None):
        super().__init__(parent)
        self.target = target
        self.mount_eject = bool(mount_eject)
        self._handles_fn = handles_fn or core.find_open_handles
        self._kill_fn = kill_fn or core.terminate_handle_pids
        self.setWindowTitle("Item in Use")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.resize(520, 360)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(8)
        msg = QLabel((error_msg + "\n\n" if error_msg else "") +
                     "The following programs may be using '%s':" % target)
        msg.setWordWrap(True)
        lay.addWidget(msg)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["PID", "Process", "User"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(self.table, 1)

        act = QHBoxLayout()
        self.refresh_btn = QPushButton("Refresh")
        self.close_btn = QPushButton("Close App")
        self.force_btn = QPushButton("Force Close")
        self.refresh_btn.clicked.connect(self.refresh)
        self.close_btn.clicked.connect(lambda: self._kill_selected(False))
        self.force_btn.clicked.connect(lambda: self._kill_selected(True))
        act.addWidget(self.refresh_btn)
        act.addWidget(self.close_btn)
        act.addWidget(self.force_btn)
        act.addStretch(1)
        lay.addLayout(act)

        bot = QHBoxLayout()
        bot.addStretch(1)
        self.retry_btn = QPushButton("Retry")
        self.retry_btn.setDefault(True)
        self.retry_btn.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bot.addWidget(self.retry_btn)
        bot.addWidget(cancel)
        lay.addLayout(bot)
        self.close_btn.setEnabled(False)
        self.force_btn.setEnabled(False)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._sync_buttons())
        self.refresh()

    def _sync_buttons(self):
        has_sel = bool(self.table.selectionModel().selectedRows())
        self.close_btn.setEnabled(has_sel)
        self.force_btn.setEnabled(has_sel)

    def _apply_rows(self, rows):
        self.table.setRowCount(len(rows or ()))
        for i, h in enumerate(rows or ()):
            it_pid = QTableWidgetItem(str(h["pid"]))
            it_pid.setData(Qt.ItemDataRole.UserRole, int(h["pid"]))
            it_pid.setData(Qt.ItemDataRole.UserRole + 1, str(h.get("starttime") or ""))
            self.table.setItem(i, 0, it_pid)
            self.table.setItem(i, 1, QTableWidgetItem(str(h.get("comm") or "")))
            self.table.setItem(i, 2, QTableWidgetItem(str(h.get("user") or "")))
        self._sync_buttons()

    def refresh(self):
        def call_handles():
            try:
                return self._handles_fn(self.target, mount_eject=self.mount_eject) or []
            except TypeError:
                return self._handles_fn(self.target) or []
        if self._handles_fn is core.find_open_handles and core._bridge is not None:
            core.run_async(call_handles, self._apply_rows)
        else:
            self._apply_rows(call_handles())

    def _selected_pids(self):
        rows = sorted({idx.row() for idx in self.table.selectionModel().selectedRows()})
        return [int(self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)) for r in rows]

    def _selected_starttimes(self):
        rows = sorted({idx.row() for idx in self.table.selectionModel().selectedRows()})
        return {
            int(self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)): str(self.table.item(r, 0).data(Qt.ItemDataRole.UserRole + 1) or "")
            for r in rows
        }

    def _kill_selected(self, force):
        pids = self._selected_pids()
        if not pids:
            return
        starttimes = self._selected_starttimes()
        names = [self.table.item(r, 1).text() for r in range(self.table.rowCount())
                 if int(self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)) in pids]
        verb = "Force terminate" if force else "Close"
        r = QMessageBox.question(self, verb + " process",
                                 "%s %s (PID %s)?" % (verb, ", ".join(names), ", ".join(map(str, pids))))
        if r != QMessageBox.StandardButton.Yes:
            return
        try:
            self._kill_fn(pids, force=force, expected_starttimes=starttimes)
        except TypeError:
            self._kill_fn(pids, force=force)
        self.refresh()


# ==========================================================================
# Convert / Resize Image Dialog (M-105 #6)
# ==========================================================================

class ImageConvertDialog(QDialog):
    """Convert or resize an image file (.jpg / .png / .webp) with optional EXIF stripping."""

    def __init__(self, src_path, parent=None):
        super().__init__(parent)
        self.src_path = src_path
        self.output_path = None
        self.setWindowTitle("Convert / Resize Image")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)

        rd = QImageReader(src_path)
        rd.setAutoTransform(True)
        sz = rd.size()
        self._orig_w = sz.width() if sz.isValid() else 0
        self._orig_h = sz.height() if sz.isValid() else 0
        src_lbl = QLabel("Source: %s%s" % (
            os.path.basename(src_path),
            (" (%dx%d)" % (self._orig_w, self._orig_h)) if self._orig_w else ""))
        src_lbl.setWordWrap(True)
        lay.addWidget(src_lbl)

        grid = QGridLayout()
        grid.addWidget(QLabel("Format:"), 0, 0)
        self.fmt = QComboBox()
        for label, fmt_id in (("JPG", "jpeg"), ("PNG", "png"), ("WEBP", "webp")):
            self.fmt.addItem(label, fmt_id)
        grid.addWidget(self.fmt, 0, 1)

        grid.addWidget(QLabel("Resize:"), 1, 0)
        self.resize_preset = QComboBox()
        self.resize_preset.addItem("Original size", 0)
        if self._orig_w or self._orig_h:
            half = max(1, max(self._orig_w, self._orig_h) // 2)
            self.resize_preset.addItem("50%% (%d px max)" % half, half)
        for px in (1920, 1280, 800):
            self.resize_preset.addItem("%d px max edge" % px, px)
        self.resize_preset.addItem("Custom...", -1)
        grid.addWidget(self.resize_preset, 1, 1)

        self.custom_px = QSpinBox()
        self.custom_px.setRange(16, 16384)
        self.custom_px.setValue(1920)
        self.custom_px.setEnabled(False)
        grid.addWidget(self.custom_px, 1, 2)

        grid.addWidget(QLabel("Quality:"), 2, 0)
        qrow = QHBoxLayout()
        self.quality = QSlider(Qt.Orientation.Horizontal)
        self.quality.setRange(10, 100)
        self.quality.setValue(90)
        self.q_lbl = QLabel("90")
        self.quality.valueChanged.connect(lambda v: self.q_lbl.setText(str(v)))
        qrow.addWidget(self.quality, 1)
        qrow.addWidget(self.q_lbl)
        grid.addLayout(qrow, 2, 1, 1, 2)

        grid.addWidget(QLabel("Output:"), 3, 0)
        self.dest = QLineEdit()
        grid.addWidget(self.dest, 3, 1, 1, 2)
        lay.addLayout(grid)

        self.strip_exif = QCheckBox("Strip EXIF / metadata")
        self.strip_exif.setChecked(True)
        lay.addWidget(self.strip_exif)

        self.err_lbl = QLabel("")
        look.styled(self.err_lbl, "color:%(warn_note)s;")
        lay.addWidget(self.err_lbl)

        bot = QHBoxLayout()
        bot.addStretch(1)
        ok = QPushButton("Convert")
        ok.setDefault(True)
        ok.clicked.connect(self._run)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bot.addWidget(ok)
        bot.addWidget(cancel)
        lay.addLayout(bot)

        self.fmt.currentIndexChanged.connect(self._update_dest)
        self.resize_preset.currentIndexChanged.connect(lambda: self.custom_px.setEnabled(self.resize_preset.currentData() == -1))
        self._update_dest()

    def _update_dest(self):
        ext = self.fmt.currentData()
        if ext == "jpeg":
            ext = "jpg"
        stem = os.path.splitext(os.path.basename(self.src_path))[0]
        folder = os.path.dirname(self.src_path)
        self.dest.setText(core.unique_path(folder, "%s_converted.%s" % (stem, ext)))
        self.quality.setEnabled(self.fmt.currentData() in ("webp", "jpeg"))

    def _run(self, confirm_overwrite=True):
        preset = self.resize_preset.currentData()
        max_dim = self.custom_px.value() if preset == -1 else (preset or None)
        dest = self.dest.text().strip()
        if not dest:
            self.err_lbl.setText("Enter an output path.")
            return
        overwrite = True
        if confirm_overwrite and os.path.lexists(dest) and os.path.realpath(dest) != os.path.realpath(self.src_path):
            r = QMessageBox.question(self, "Overwrite File",
                                     "Replace existing file '%s'?" % os.path.basename(dest))
            if r != QMessageBox.StandardButton.Yes:
                return
        ok, err = X.convert_image(self.src_path, dest, fmt=self.fmt.currentData(),
                                  max_dim=max_dim, quality=self.quality.value(),
                                  strip_exif=self.strip_exif.isChecked(), overwrite=overwrite)
        if not ok:
            self.err_lbl.setText(err or "Conversion failed.")
            return
        self.output_path = dest
        self.accept()
