#!/usr/bin/env python3
"""Event Viewer for the systemd journal (dark or light, following the shell-wide app mode).

    eventviewer.py [log key]      e.g. system, application, security, setup, crashes, admin, kernel
    eventviewer.py --status | --get KEY | --set KEY VALUE | --keys [--json]
                                  the settings (the tray watcher's; watchercli.py): no Qt, no window
Env: NFUA_EVENTVIEWER_CONFIG=<file>  other settings file (tests)
     EVENTVIEWER_TIMING=1            print start-up timings to stderr
"""

import os
import sys
import time

T0 = time.perf_counter()

if __name__ == "__main__" and sys.argv[1:2] and sys.argv[1] in ("--status", "--get", "--set", "--keys"):
    # the app's settings are the tray watcher's: answered without Qt, a window or a display
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import watchercli  # noqa: E402
    sys.exit(watchercli.main(sys.argv[1:]))

if __name__ == "__main__":
    # A signal during the ~150 ms of imports would otherwise kill us with a traceback: remember it
    # and leave cleanly once Qt is up (crashlog.quit_on_signals takes over then).
    import signal as _signal
    _EARLY_QUIT = []
    for _s in (_signal.SIGTERM, _signal.SIGINT, _signal.SIGHUP):
        _signal.signal(_s, lambda *_a: _EARLY_QUIT.append(1))

import bisect
import copy
import json
import re
import shutil
import subprocess
import threading
from array import array
from collections import OrderedDict

from PyQt6.QtCore import (QAbstractTableModel, QModelIndex, QObject, QPoint, QRect, QSize, Qt, QTimer,
                          pyqtSignal)
from PyQt6.QtGui import QAction, QBrush, QColor, QIcon, QFont, QFontMetrics, QGuiApplication, QKeySequence, QPainter, QPen
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QDialog, QFrame,
                             QGridLayout, QHBoxLayout, QHeaderView, QLabel, QMainWindow, QMenu, QMessageBox,
                             QPlainTextEdit, QPushButton, QRadioButton, QSplitter, QStackedWidget, QStyle,
                             QStyledItemDelegate, QTableView, QTabWidget, QToolBar, QTreeView, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import journal as J  # noqa: E402  (imports libpath: the common library)
from nfua_common import config, winstate  # noqa: E402
from nfua_common.qt import about  # noqa: E402
from nfua_common.qt import winstate as qws  # noqa: E402
from nfua_common.qt import filedialog  # noqa: E402  (Save / Open: the shell's own dialog through the portal)
import style as S  # noqa: E402
import dialogs as D  # noqa: E402

from nfua_common import paths  # noqa: E402
import oldnames  # noqa: E402

APP_ID = "nfua-eventviewer"          # window class / desktop file name
CONFIG = (os.environ.get("NFUA_EVENTVIEWER_CONFIG")          # else ~/.config/nfua/eventviewer/config.json
          or os.path.join(paths.config_dir(oldnames.APP), "config.json"))
CACHE = paths.cache_dir(oldnames.APP)
TIMING = bool(os.environ.get("EVENTVIEWER_TIMING"))
ROLE = Qt.ItemDataRole.UserRole
MAX_SESSIONS = 8                 # logs kept loaded (and followed) for instant switching back...
MAX_CACHED_EVENTS = 2_500_000    # ...while they hold no more events than this together (~250 MB)


LAUNCH = float(os.environ.get("EVENTVIEWER_LAUNCHED") or 0)     # epoch seconds, set by a benchmark


def tlog(what):
    if TIMING:
        since = f", {(time.time() - LAUNCH) * 1000:.0f} ms after launch" if LAUNCH else ""
        sys.stderr.write(f"[timing] {what}: {(time.perf_counter() - T0) * 1000:.0f} ms{since}\n")
        sys.stderr.flush()


def load_config():
    """Window state and custom views; {} when the file is missing or broken (then it is replaced
    at the next save, the policy before the library)."""
    return config.read(CONFIG)


def save_config(cfg, since):
    """Write only what changed since `since` (nfua_common.config leaf-wise save): another viewer's
    or an outside change to other keys survives. Returns the new baseline."""
    try:
        return config.save_changes(CONFIG, cfg, since, replace_broken=True)
    except (OSError, ValueError):
        return since


TRANSPORTS = {"journal": "Journal", "syslog": "Syslog", "stdout": "Standard output", "kernel": "Kernel",
              "audit": "Audit", "driver": "Journal driver"}


# ======================================================================= one opened log
class LogSession(QObject):
    """A log being loaded/followed, its filter, sort and the rows on show."""
    wake = pyqtSignal()

    def __init__(self, spec, boot=None, boot_text=""):
        super().__init__()
        self.spec, self.boot, self.boot_text = spec, boot, boot_text
        self.store = J.Store()
        self.filter = J.Filter()
        self.sort_col, self.sort_desc = J.COL_DATE, True
        self.rows = array(J._U32)
        self.error = None
        self.model = None                 # EventModel showing this session, if any
        self.pending = []
        self.lock = threading.Lock()
        self.scheduled = False
        self.resort_due = False
        self.loaded_at = None
        self.first_at = None
        self.wake.connect(self._schedule, Qt.ConnectionType.QueuedConnection)
        self.loader = J.Loader(spec, boot=boot, follow=not spec.files)   # saved .journal files don't change
        self.started = time.perf_counter()
        self.loader.start(self._sink)
        self.listeners = []               # callables(session, what)

    def _sink(self, kind, data):          # loader thread
        if self.loader.stopped:
            return
        with self.lock:
            self.pending.append((kind, data))
            first = len(self.pending) == 1
        if first:
            try:
                self.wake.emit()
            except RuntimeError:          # the session's Qt object is gone (log closed meanwhile)
                self.loader.stopped = True

    def _schedule(self):
        if not self.scheduled:
            self.scheduled = True
            # the first rows go out at once; later ones are batched so the list stays responsive
            QTimer.singleShot(0 if not self.store.n else 60, self.process)

    def stop(self):
        self.loader.stop()

    def process(self):
        self.scheduled = False
        with self.lock:
            items, self.pending = self.pending, []
        if not items:
            return
        changed = set()
        budget = time.perf_counter() + 0.02           # keep the window responsive while loading
        for n_done, (kind, data) in enumerate(items):
            if n_done and time.perf_counter() > budget:
                with self.lock:
                    self.pending[:0] = items[n_done:]
                self.scheduled = True
                QTimer.singleShot(0, self.process)
                break
            if kind == "strings":
                for sid, text in data:
                    self.store.add_string(sid, text)
            elif kind == "block":
                start, end = J.apply_block(self.store, data)
                self._add_rows(start, data[2])
                changed.add("rows")
                if self.first_at is None:
                    self.first_at = time.perf_counter()
                    changed.add("first")
            elif kind == "done":
                self.store.history_done = True
                self.loaded_at = time.perf_counter()
                if self.sort_col != J.COL_DATE:
                    self.resort_due = True
                changed.add("done")
            elif kind == "error":
                self.error = data
                changed.add("error")
        if self.resort_due and self.store.history_done:
            self.resort_due = False
            self.apply_view()
            changed.add("reset")
        for fn in list(self.listeners):
            fn(self, changed)

    def _add_rows(self, start, live):
        sel = J.select(self.store, self.filter, start)
        if not len(sel):
            return
        if not live:                      # history: older than everything shown
            if self.sort_col == J.COL_DATE and not self.sort_desc:
                self._insert(0, array(J._U32, reversed(sel)))
            else:
                self._insert(len(self.rows), sel)
                if self.sort_col != J.COL_DATE:
                    self.resort_due = True
        else:                             # live: newer than everything shown
            if self.sort_col == J.COL_DATE and self.sort_desc:
                self._insert(0, array(J._U32, reversed(sel)))
            else:
                self._insert(len(self.rows), sel)
                if self.sort_col != J.COL_DATE:
                    self.resort_due = True

    def _insert(self, pos, new):
        if self.model is not None:
            self.model.insert_rows(pos, new)
        else:
            self.rows[pos:pos] = new

    def apply_view(self):
        """Recompute rows from filter + sort (filter change, sort change, end of load)."""
        if self.filter.active():
            keep = J.select(self.store, self.filter)       # store order: history newest first, then live
            k = bisect.bisect_left(keep, self.store.hist_n)
            nat = array(J._U32, reversed(keep[k:])) + keep[:k]
        else:
            nat = self.store.natural()
        rows = J.sort_rows(self.store, nat, self.sort_col, self.sort_desc)
        if self.model is not None:
            self.model.reset_rows(rows)
        else:
            self.rows = rows
        QTimer.singleShot(1000, malloc_trim)          # hand the sort's scratch memory back


# ======================================================================= event list model
class EventModel(QAbstractTableModel):
    HEAD = ["Level", "Date and Time", "Source", "Event ID", "Task Category", "User", "Message"]

    def __init__(self):
        super().__init__()
        self.session = None
        self.inserted = None              # callback(pos, count) for scroll keeping

    @property
    def rows(self):
        return self.session.rows if self.session else array(J._U32)

    def attach(self, session):
        self.beginResetModel()
        if self.session is not None:
            self.session.model = None
        self.session = session
        if session is not None:
            session.model = self
        self.endResetModel()

    def reset_rows(self, rows):
        self.beginResetModel()
        self.session.rows = rows
        self.endResetModel()

    def insert_rows(self, pos, new):
        if not len(new):
            return
        self.beginInsertRows(QModelIndex(), pos, pos + len(new) - 1)
        self.session.rows[pos:pos] = new
        self.endInsertRows()
        if self.inserted:
            self.inserted(pos, len(new))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() or self.session is None else len(self.session.rows)

    def columnCount(self, parent=QModelIndex()):
        return 7

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.HEAD[section]
        return None

    def store_row(self, r):
        return self.session.rows[r]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or self.session is None:
            return None
        st = self.session.store
        try:
            i = self.session.rows[index.row()]
        except IndexError:
            return None
        c = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if c == 0:
                return J.LEVEL_NAMES[st.level(i)]
            if c == 1:
                return J.fmt_time(st.rt[i])
            if c == 2:
                return st.source(i)
            if c == 3:
                return str(st.eid[i])
            if c == 4:
                return st.category(i)
            if c == 5:
                return J.user_name(st.uid[i])
            line = st.first_line(i)
            return line if len(line) < 400 else line[:400] + "..."
        if role == Qt.ItemDataRole.DecorationRole and c == 0:
            return S.level_icon(st.level(i))
        if role == Qt.ItemDataRole.ToolTipRole and c in (0, 2):
            line = st.first_line(i)
            return line if len(line) < 300 else line[:300] + "..."
        return None


# ======================================================================= the event list
class RowDelegate(QStyledItemDelegate):
    """Whole-row hover, no focus frame, text drawn crisp with the list's colours."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view

    def initStyleOption(self, opt, index):
        super().initStyleOption(opt, index)
        opt.state &= ~QStyle.StateFlag.State_HasFocus

    def paint(self, p, opt, index):
        if index.row() == self.view.hover_row and not opt.state & QStyle.StateFlag.State_Selected:
            p.fillRect(opt.rect, S.C_HOVER)
        super().paint(p, opt, index)


class EventTable(QTableView):
    """Flat list of events.  A table view: unlike QTreeView it never walks all rows on layout,
    which matters with a million events."""
    enterPressed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.hover_row = -1
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setCornerButtonEnabled(False)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        vh = self.verticalHeader()
        vh.hide()
        vh.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        vh.setDefaultSectionSize(22)
        vh.setMinimumSectionSize(10)
        self.setItemDelegate(RowDelegate(self))
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

    def header(self):
        return self.horizontalHeader()

    def _set_hover(self, row):
        if row != self.hover_row:
            old, self.hover_row = self.hover_row, row
            w = self.viewport().width()
            rh = self.verticalHeader().defaultSectionSize()
            for r in (old, row):
                if r >= 0:
                    y = self.rowViewportPosition(r)
                    if y > -rh:
                        self.viewport().update(0, y, w, rh)

    def mouseMoveEvent(self, e):
        self._set_hover(self.rowAt(int(e.position().y())))
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self._set_hover(-1)
        super().leaveEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not e.modifiers():
            self.enterPressed.emit()
            return
        super().keyPressEvent(e)


# ======================================================================= actions pane
class ActionsPane(QWidget):
    """Right-hand "Actions" pane: titled sections of clickable commands."""
    triggered = pyqtSignal(str, QPoint)

    ROW, HEAD = 22, 24

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.sections = []
        self.collapsed = set()
        self.hover = None
        self.hits = []
        self.setMinimumWidth(150)
        self.bold = QFont(self.font())
        self.bold.setBold(True)

    def set_sections(self, sections):
        """sections: [(title, [(key, text, icon, enabled, submenu)])]"""
        self.sections = sections
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), S.C_BG)
        w = self.width()
        fm = QFontMetrics(self.font())
        self.hits = []
        y = 0
        # pane title
        p.fillRect(0, 0, w, self.HEAD, S.C_PANEL)
        p.setFont(self.bold)
        p.setPen(S.C_TEXT)
        p.drawText(QRect(8, 0, w - 16, self.HEAD), Qt.AlignmentFlag.AlignVCenter, "Actions")
        p.fillRect(0, self.HEAD - 1, w, 1, S.q("line"))
        y = self.HEAD + 2
        for title, items in self.sections:
            hr = QRect(0, y, w, self.ROW)
            p.fillRect(hr, S.q("section_hover") if self.hover == ("sec", title) else S.q("panel"))
            p.setFont(self.bold)
            p.setPen(S.C_TEXT)
            p.drawText(hr.adjusted(8, 0, -24, 0), Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(title, Qt.TextElideMode.ElideRight, w - 36))
            S.draw_glyph(p, S.G_CHEVRON_D if title in self.collapsed else S.G_UP, w - 13, y + self.ROW / 2, 8,
                         S.c("section_text"))
            self.hits.append((hr, ("sec", title)))
            y += self.ROW
            p.setFont(self.font())
            if title not in self.collapsed:
                for key, text, icon, enabled, sub in items:
                    r = QRect(0, y, w, self.ROW)
                    if self.hover == ("item", key) and enabled:
                        p.fillRect(r.adjusted(2, 1, -2, -1), S.C_HOVER)
                    if icon is not None:
                        icon.paint(p, QRect(10, y + 3, 16, 16), Qt.AlignmentFlag.AlignCenter,
                                   QIcon_mode(enabled))
                    p.setPen(S.C_TEXT if enabled else S.q("disabled"))
                    p.drawText(QRect(32, y, w - 50, self.ROW), Qt.AlignmentFlag.AlignVCenter,
                               fm.elidedText(text, Qt.TextElideMode.ElideRight, w - 50))
                    if sub:
                        S.draw_glyph(p, S.G_CHEVRON_R, w - 12, y + self.ROW / 2, 7,
                                     S.c("dim") if enabled else S.c("disabled"))
                    if enabled:
                        self.hits.append((r, ("item", key)))
                    y += self.ROW
            y += 4

    def _at(self, pos):
        for r, what in self.hits:
            if r.contains(pos):
                return what
        return None

    def mouseMoveEvent(self, e):
        h = self._at(e.position().toPoint())
        if h != self.hover:
            self.hover = h
            self.setCursor(Qt.CursorShape.PointingHandCursor if h and h[0] == "item" else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        h = self._at(e.position().toPoint())
        if not h:
            return
        if h[0] == "sec":
            self.collapsed ^= {h[1]}
            self.update()
            return
        for r, what in self.hits:
            if what == h:
                self.triggered.emit(h[1], self.mapToGlobal(QPoint(r.left() + 30, r.bottom())))
                return


def QIcon_mode(enabled):
    from PyQt6.QtGui import QIcon
    return QIcon.Mode.Normal if enabled else QIcon.Mode.Disabled


# ======================================================================= details (General / Details)
class EventDetails(QWidget):
    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)
        gen = QWidget()
        g = QVBoxLayout(gen)
        g.setContentsMargins(8, 8, 8, 8)
        self.msg = QPlainTextEdit()
        self.msg.setReadOnly(True)
        self.msg.setMinimumHeight(60)
        g.addWidget(self.msg, 3)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(3)
        self.labels = {}
        self.label_keys = {}
        left = ["Log Name:", "Source:", "Event ID:", "Level:", "User:", "Process:", "Unit:"]
        right = ["Logged:", "Task Category:", "Keywords:", "Computer:", "Boot:", "Message ID:", "Error handler:"]
        for r, (a, b) in enumerate(zip(left, right)):
            for col, name in ((0, a), (2, b)):
                if not name:
                    continue
                k = QLabel(name)
                k.setProperty("role", "dim")
                v = QLabel("")
                v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                v.setMinimumWidth(60)
                self.grid.addWidget(k, r, col)
                self.grid.addWidget(v, r, col + 1)
                self.labels[name] = v
                self.label_keys[name] = k
        self.grid.setColumnStretch(1, 1)
        self.grid.setColumnStretch(3, 1)
        g.addLayout(self.grid)
        self.more = QLabel("")
        self.more.setWordWrap(True)
        self.more.setProperty("role", "dim")
        self.more.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        g.addWidget(self.more)
        self.tabs.addTab(gen, "General")

        det = QWidget()
        d = QVBoxLayout(det)
        d.setContentsMargins(8, 6, 8, 8)
        hb = QHBoxLayout()
        self.friendly = QRadioButton("Friendly View")
        self.textview = QRadioButton("Text View")
        grp = QButtonGroup(self)
        grp.addButton(self.friendly)
        grp.addButton(self.textview)
        (self.textview if cfg.get("details_view") == "text" else self.friendly).setChecked(True)
        hb.addWidget(self.friendly)
        hb.addWidget(self.textview)
        hb.addStretch(1)
        d.addLayout(hb)
        self.dstack = QStackedWidget()
        self.ftree = QTreeWidget()
        self.ftree.setColumnCount(2)
        self.ftree.setHeaderHidden(True)
        self.ftree.setUniformRowHeights(False)
        self.ftree.setWordWrap(True)
        self.ttext = QPlainTextEdit()
        self.ttext.setReadOnly(True)
        self.ttext.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.ttext.setStyleSheet("font-family:'%s'; font-size:9pt;" % S.mono_family())   # X2: the mono role
        self.dstack.addWidget(self.ftree)
        self.dstack.addWidget(self.ttext)
        d.addWidget(self.dstack)
        self.tabs.addTab(det, "Details")
        self.friendly.toggled.connect(self._view_changed)
        self._view_changed()
        if cfg.get("details_tab") == 1:
            self.tabs.setCurrentIndex(1)
        self.tabs.currentChanged.connect(lambda i: cfg.__setitem__("details_tab", i))
        self.info = None

    def _view_changed(self):
        text = self.textview.isChecked()
        self.dstack.setCurrentIndex(1 if text else 0)
        self.cfg["details_view"] = "text" if text else "friendly"

    def clear(self):
        self.info = None
        self.msg.setPlainText("")
        for v in self.labels.values():
            v.setText("")
        self.more.setText("")
        self.ftree.clear()
        self.ttext.setPlainText("")

    def set_info(self, info):
        self.info = info
        self.msg.setPlainText(info["message"])
        for k, v in (("Log Name:", info["log"]), ("Source:", info["source"]), ("Event ID:", str(info["eid"])),
                     ("Level:", info["level"]), ("User:", info["user"]), ("Process:", info["process"]),
                     ("Unit:", info["unit"]), ("Logged:", info["logged"]), ("Task Category:", info["category"]),
                     ("Keywords:", info["keywords"]), ("Computer:", info["computer"]), ("Boot:", info["boot"]),
                     ("Message ID:", info["message_id"]), ("Error handler:", info.get("handler", ""))):
            self.labels[k].setText(v)
        import errorwatch
        on = errorwatch.inbox_on(errorwatch.load_config())     # the handler line only while the inbox is on
        self.labels["Error handler:"].setVisible(on)
        self.label_keys["Error handler:"].setVisible(on)
        self.more.setText(info.get("more", ""))
        self.ftree.clear()
        fields = info["fields"]
        if fields is None:
            it = QTreeWidgetItem(["(The full entry could not be found in the journal any more: it may have "
                                  "been rotated away.)", ""])
            self.ftree.addTopLevelItem(it)
            self.ttext.setPlainText("(entry not found)")
            return
        system = QTreeWidgetItem(["System", ""])
        data = QTreeWidgetItem(["EventData", ""])
        bold = QFont(self.ftree.font())
        bold.setBold(True)
        for top in (system, data):
            top.setFont(0, bold)
        lines = []
        for k, v in fields:
            sv = J.show_value(v)
            lines.append(f"{k}={sv}")
            parent = system if k.startswith("_") else data
            QTreeWidgetItem(parent, [k, sv if len(sv) < 4000 else sv[:4000] + " ..."])
        self.ftree.addTopLevelItems([data, system])
        data.setExpanded(True)
        system.setExpanded(True)
        self.ftree.resizeColumnToContents(0)
        self.ttext.setPlainText("\n".join(lines))

    def as_text(self):
        return info_text(self.info) if self.info else ""


def info_text(i):
    """An event as text, like Event Viewer's "Copy Details as Text"."""
    out = [f"Log Name:      {i['log']}", f"Source:        {i['source']}", f"Date:          {i['logged']}",
           f"Event ID:      {i['eid']}", f"Task Category: {i['category']}", f"Level:         {i['level']}",
           f"Keywords:      {i['keywords']}", f"User:          {i['user']}", f"Computer:      {i['computer']}",
           f"Process:       {i['process']}", "Description:", i["message"]]
    if i["fields"]:
        out.append("Event Fields:")
        out += [f"  {k}={J.show_value(v)}" for k, v in i["fields"]]
    return "\n".join(out)


class EventPropertiesDialog(QDialog):
    def __init__(self, win, cfg):
        super().__init__(win)
        self.win = win
        self.setMinimumSize(640, 520)
        lay = QVBoxLayout(self)
        self.details = EventDetails(cfg)
        lay.addWidget(self.details)
        hb = QHBoxLayout()
        copy = QPushButton("Copy")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.details.as_text()))
        hb.addWidget(copy)
        hb.addStretch(1)
        up = QPushButton("▲")
        up.setToolTip("Previous event")
        down = QPushButton("▼")
        down.setToolTip("Next event")
        up.clicked.connect(lambda: self.step(-1))
        down.clicked.connect(lambda: self.step(1))
        for b in (up, down):
            b.setMinimumWidth(30)
            b.setStyleSheet("min-width:30px; padding:3px 6px;")
            hb.addWidget(b)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        close.setDefault(True)
        hb.addWidget(close)
        lay.addLayout(hb)
        self.refresh()

    def refresh(self):
        info = self.win.current_info()
        if info:
            self.setWindowTitle(f"Event Properties - Event {info['eid']}, {info['source']}")
            self.details.set_info(info)

    def step(self, d):
        self.win.move_current(d)
        self.refresh()


# ======================================================================= main window
class Header(QWidget):
    """The strip above the event list: log name and number of events (and the filter line)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.top = QLabel()
        self.top.setObjectName("evtop")
        self.top.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.top)
        self.filt = QLabel()
        self.filt.setObjectName("evfilt")
        self.filt.setWordWrap(True)
        lay.addWidget(self.filt)
        self.filt.hide()

    def set(self, name, count_text, filt_text=None):
        # rich text collapses runs of spaces: the gaps in count_text become non-breaking ones
        self.top.setText(f"<b>{_esc(name)}</b>&nbsp;&nbsp;&nbsp;&nbsp;"
                         + _esc(count_text).replace("    ", "&nbsp;&nbsp;&nbsp;&nbsp;"))
        if filt_text:
            self.filt.setText(filt_text)
            self.filt.show()
        else:
            self.filt.hide()


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class EventViewer(QMainWindow):
    unitsReady = pyqtSignal(object)
    bootsReady = pyqtSignal(object)

    def __init__(self, cfg, start_key=None, start_filter=None):
        super().__init__()
        self.cfg = cfg
        self._since = copy.deepcopy(cfg)       # what the file held: only later changes are written
        self.track = qws.NormalTracker(self)   # the un-maximized place, right under xfwm4
        self.setWindowTitle("Event Viewer")
        self.specs = J.standard_logs()
        self.sessions = OrderedDict()
        self.session = None
        self.current_key = None
        self.history, self.hpos = [], -1
        self.custom_filters = {}
        self.start_filter = None
        import errorwatch
        self.status_index = errorwatch.StatusIndex()
        self._record = True
        self._pending_unit = None
        self.boots = None
        self.boot = None                  # (boot_id, text) or None = all boots
        self.details_reader = J.DetailReader()
        self.find_dlg = None
        self.find_state = None
        self.props_dlg = None
        self.start_filter = start_filter
        self._build()
        self._restore()
        from PyQt6.QtCore import QFileSystemWatcher
        self.setup_watch = QFileSystemWatcher(self)
        self._setup_timer = QTimer(self)
        self._setup_timer.setSingleShot(True)
        self._setup_timer.setInterval(1500)
        self._setup_timer.timeout.connect(self._setup_changed)
        self.setup_watch.fileChanged.connect(lambda _p: self._setup_timer.start())
        for f in ("/var/log/apt/history.log", "/var/log/dpkg.log"):
            if os.path.exists(f):
                self.setup_watch.addPath(f)
        self.unitsReady.connect(self._add_units)
        self.bootsReady.connect(self._got_boots)
        key = start_key or cfg.get("last_log") or "system"
        self.select_key(key if key in self.specs or key.startswith("unit:") else "system")
        if key.startswith("unit:"):
            self._pending_unit = key
        QTimer.singleShot(30, self._load_units)

    # ------------------------------------------------------------------ building
    def _build(self):
        mb = self.menuBar()
        fm = mb.addMenu("&File")
        fm.addAction(self._act("Open Saved Log...", self.open_saved, icon=S.glyph_icon(S.G_OPEN, "g_yellow")))
        fm.addAction(self._act("Save All Events As...", self.save_all, "Ctrl+S", S.glyph_icon(S.G_SAVE)))
        fm.addSeparator()
        fm.addAction(self._act("Exit", self.close))
        am = mb.addMenu("&Action")
        self.a_filter = self._act("Filter Current Log...", self.filter_dialog, "Ctrl+L", S.filter_icon())
        self.a_clear = self._act("Clear Filter", self.clear_filter)
        self.a_find = self._act("Find...", self.find_dialog, "Ctrl+F", S.glyph_icon(S.G_FIND))
        self.a_findnext = self._act("Find Next", self.find_next, "F3")
        self.a_refresh = self._act("Refresh", self.refresh, "F5", S.glyph_icon(S.G_REFRESH, "g_green"))
        self.a_props = self._act("Properties", self.log_properties, "Alt+Return", S.glyph_icon(S.G_GEAR))
        self.a_evprops = self._act("Event Properties", self.event_properties, None, S.glyph_icon(S.G_PAGE))
        self.a_copy = self._act("Copy Details as Text", self.copy_events, "Ctrl+C", S.glyph_icon(S.G_COPY))
        self.a_savesel = self._act("Save Selected Events...", self.save_selected, None, S.glyph_icon(S.G_SAVE))
        self.a_custom = self._act("Create Custom View...", self.create_custom_view, None, S.filter_icon())
        for a in (self.a_custom, None, self.a_filter, self.a_clear, self.a_find, self.a_findnext, None, self.a_props, self.a_evprops,
                  self.a_copy, self.a_savesel, None, self.a_refresh):
            am.addSeparator() if a is None else am.addAction(a)
        vm = mb.addMenu("&View")
        self.a_tree = self._act("Console Tree", self.toggle_tree, checkable=True)
        self.a_actions = self._act("Action Pane", self.toggle_actions, checkable=True)
        self.a_preview = self._act("Preview Pane", self.toggle_preview, checkable=True)
        vm.addAction(self.a_tree)
        vm.addAction(self.a_actions)
        vm.addAction(self.a_preview)
        self.col_menu = vm.addMenu("Add/Remove Columns")
        self.a_cols = {}
        for col, text in ((5, "User"), (6, "Message")):
            a = self._act(text, lambda c=col: self.toggle_column(c), checkable=True)
            self.a_cols[col] = a
            self.col_menu.addAction(a)
        vm.addSeparator()
        self.boot_menu = vm.addMenu("Boot")
        self.boot_menu.aboutToShow.connect(lambda: self._fill_boot_menu(self.boot_menu))
        hm = mb.addMenu("&Help")
        hm.addAction(self._act("About Event Viewer", self.about))

        tb = self.toolbar = QToolBar()
        tb.setMovable(False)
        tb.setIconSize(QSize(16, 16))
        self.addToolBar(tb)
        self.a_back = self._act("Back", lambda: self.go_history(-1), "Alt+Left", S.glyph_icon(S.G_BACK, em=13))
        self.a_fwd = self._act("Forward", lambda: self.go_history(1), "Alt+Right", S.glyph_icon(S.G_FWD, em=13))
        self.a_treebtn = self._act("Show/Hide Console Tree", self.toggle_tree, icon=S.glyph_icon(S.G_PANE_CLOSE, em=14))
        self.a_actbtn = self._act("Show/Hide Action Pane", self.toggle_actions, icon=S.glyph_icon(S.G_PANE_OPEN, em=14))
        for a in (self.a_back, self.a_fwd, None, self.a_treebtn, None, self.a_props, self.a_refresh, self.a_filter,
                  self.a_find, None, self.a_actbtn):
            tb.addSeparator() if a is None else tb.addAction(a)

        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(1)
        self.setCentralWidget(self.split)
        # console tree
        self.nav = QTreeWidget()
        self.nav.setObjectName("nav")
        self.nav.setHeaderHidden(True)
        self.nav.setIndentation(14)
        self.nav.setIconSize(QSize(16, 16))
        self.nav.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.nav.customContextMenuRequested.connect(self._nav_menu)
        self.nav.currentItemChanged.connect(self._nav_changed)
        self.nav.itemExpanded.connect(lambda it: it.data(0, ROLE) and it.data(0, ROLE)[0] == "folder"
                                      and it.setIcon(0, S.folder_icon(True)))
        self.nav.itemCollapsed.connect(lambda it: it.data(0, ROLE) and it.data(0, ROLE)[0] == "folder"
                                       and it.setIcon(0, S.folder_icon(False)))
        self.split.addWidget(self.nav)
        self._build_tree()
        # middle
        mid = QWidget()
        mid.setObjectName("central")
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        self.header = Header()
        ml.addWidget(self.header)
        self.stack = QStackedWidget()
        ml.addWidget(self.stack)
        self.vsplit = QSplitter(Qt.Orientation.Vertical)
        self.vsplit.setHandleWidth(3)
        self.model = EventModel()
        self.model.inserted = self._rows_inserted
        self.view = EventTable()
        self._region_off = J.fmt.on_change(self._region_changed)   # Settings > Region changed
        self.view.setModel(self.model)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._list_menu)
        self.view.doubleClicked.connect(lambda _: self.event_properties())
        self.view.enterPressed.connect(self.event_properties)
        hd = self.view.header()
        hd.setSectionsClickable(True)
        hd.setSortIndicatorShown(True)
        hd.setStretchLastSection(True)
        hd.setHighlightSections(False)
        hd.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hd.setSortIndicator(1, Qt.SortOrder.DescendingOrder)
        hd.sectionClicked.connect(self._header_clicked)
        for c, w in enumerate((110, 160, 190, 70, 120, 90, 500)):
            hd.resizeSection(c, w)
        self.view.selectionModel().currentRowChanged.connect(lambda *_: self._detail_timer.start())
        self.view.selectionModel().selectionChanged.connect(lambda *_: self._update_actions())
        self.vsplit.addWidget(self.view)
        # preview pane
        self.preview = QWidget()
        pl = QVBoxLayout(self.preview)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)
        ph = QWidget()
        ph.setObjectName("previewhead")
        ph.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        phl = QHBoxLayout(ph)
        phl.setContentsMargins(8, 3, 4, 3)
        self.ev_title = QLabel("")
        self.ev_title.setStyleSheet("font-weight:bold;")
        phl.addWidget(self.ev_title, 1)
        xb = QPushButton()
        xb.setIcon(S.glyph_icon(S.G_CLOSE, em=10))
        xb.setFlat(True)
        xb.setToolTip("Close the preview pane")
        xb.setStyleSheet("QPushButton { border:none; background:transparent; min-width:18px; padding:2px; }"
                         "QPushButton:hover { background:#e81123; }")
        xb.clicked.connect(self.toggle_preview)
        phl.addWidget(xb)
        pl.addWidget(ph)
        self.details = EventDetails(self.cfg)
        pl.addWidget(self.details)
        self.vsplit.addWidget(self.preview)
        self.vsplit.setStretchFactor(0, 3)
        self.vsplit.setStretchFactor(1, 2)
        self.stack.addWidget(self.vsplit)
        # summary page (root / folders)
        self.summary = QTreeWidget()
        self.summary.setRootIsDecorated(True)
        self.summary.itemDoubleClicked.connect(self._summary_open)
        self.stack.addWidget(self.summary)
        # message page (errors)
        self.msgpage = QLabel()
        self.msgpage.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.msgpage.setWordWrap(True)
        self.msgpage.setObjectName("msgpage")
        self.stack.addWidget(self.msgpage)
        self.split.addWidget(mid)
        # actions
        self.actions_pane = ActionsPane()
        self.actions_pane.triggered.connect(self._action)
        self.split.addWidget(self.actions_pane)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 0)
        self.split.setSizes([230, 900, 220])
        self.split.setCollapsible(1, False)
        self.statusBar().setSizeGripEnabled(True)

        self._detail_timer = QTimer(self)
        self._detail_timer.setSingleShot(True)
        self._detail_timer.setInterval(25)
        self._detail_timer.timeout.connect(self.show_details)
        self._header_timer = QTimer(self)
        self._header_timer.setSingleShot(True)
        self._header_timer.setInterval(150)
        self._header_timer.timeout.connect(self._update_header)

    def _act(self, text, fn, shortcut=None, icon=None, checkable=False):
        a = QAction(text, self)
        if icon is not None:
            a.setIcon(icon)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
            a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        a.setCheckable(checkable)
        a.triggered.connect(lambda checked=False: fn())
        self.addAction(a)
        return a

    def _item(self, parent, text, kind, key, icon):
        it = QTreeWidgetItem(parent, [text])
        it.setData(0, ROLE, (kind, key))
        it.setIcon(0, icon)
        self.items[key] = it
        return it

    def _build_tree(self):
        self.items = {}
        root = self._item(self.nav, "Event Viewer (Local)", "root", "root", S.root_icon())
        cv = self._item(root, "Custom Views", "folder", "folder:custom", S.folder_icon())
        self._item(cv, "Administrative Events", "log", "admin", S.filter_icon())
        for view in self.cfg.get("custom_views", []):
            try:
                self._add_custom_node(view)
            except (KeyError, TypeError):
                pass
        wl = self._item(root, "System Logs", "folder", "folder:main", S.folder_icon())
        for k in ("application", "security", "setup", "system", "crashes"):
            self._item(wl, self.specs[k].name, "log", k, S.log_icon())
        asl = self._item(root, "Applications and Services Logs", "folder", "folder:apps", S.folder_icon())
        self._item(asl, "Kernel", "log", "kernel", S.log_icon())
        root.setExpanded(True)
        wl.setExpanded(True)
        cv.setExpanded(True)

    def _add_custom_node(self, view):
        key = view["key"]
        spec = J.LogSpec.from_dict(view["spec"])
        spec.key, spec.name, spec.path = key, view["name"], "Custom Views\\" + view["name"]
        self.specs[key] = spec
        self.custom_filters[key] = view.get("filter", {})
        it = self._item(self.items["folder:custom"], view["name"], "log", key, S.filter_icon())
        it.setToolTip(0, f"{view.get('log', '')}: {J.Filter.from_dict(view.get('filter')).describe() or 'all events'}")
        return it

    def create_custom_view(self):
        s = self.session
        if s is None:
            return
        from PyQt6.QtWidgets import QInputDialog
        base = s.spec.name
        name, ok = QInputDialog.getText(self, "Create Custom View",
                                        f"Name for a view of \"{base}\" with the current filter:",
                                        text=f"{base} - {s.filter.describe()[:40] or 'all events'}")
        name = name.strip()
        if not ok or not name:
            return
        views = self.cfg.setdefault("custom_views", [])
        n = max([int(v["key"].split(":")[1]) for v in views if v.get("key", "").startswith("custom:")] + [0]) + 1
        spec = s.spec.to_dict()
        view = {"key": f"custom:{n}", "name": name, "log": base, "spec": spec, "filter": s.filter.to_dict()}
        views.append(view)
        self._since = save_config(self.cfg, self._since)
        self._add_custom_node(view)
        self.items["folder:custom"].setExpanded(True)
        self.select_key(view["key"])

    def delete_custom_view(self, key):
        views = self.cfg.get("custom_views", [])
        self.cfg["custom_views"] = [v for v in views if v.get("key") != key]
        self._since = save_config(self.cfg, self._since)
        for skey in [k for k in self.sessions if k[0] == key]:
            self.sessions.pop(skey).stop()
        it = self.items.pop(key, None)
        self.specs.pop(key, None)
        if it is not None:
            it.parent().removeChild(it)

    def _setup_changed(self, _path=None):
        """apt/dpkg wrote: reload any loaded Setup log (a few ms; the files are small)."""
        for skey, s in list(self.sessions.items()):
            if s.spec.kind != "setup":
                continue
            if s is self.session:
                self.refresh()
            else:
                s.stop()
                del self.sessions[skey]
        for f in ("/var/log/apt/history.log", "/var/log/dpkg.log"):
            if os.path.exists(f) and f not in self.setup_watch.files():
                self.setup_watch.addPath(f)            # re-add after logrotate replaced the file

    def toggle_column(self, col):
        hidden = not self.view.isColumnHidden(col)
        self.view.setColumnHidden(col, hidden)
        self.a_cols[col].setChecked(not hidden)

    def _restore(self):
        c = self.cfg
        # window place: nfua_common.qt.winstate (kept on a screen that still exists); keys unchanged:
        # "geometry" [x, y, w, h] of the normal window + "maximized"
        if qws.restore(self, c.get("geometry"), default=(1400, 860), maximize=False):
            g = c.get("geometry")
            self.track.set(g[:4] if isinstance(g, list) else None)
        if c.get("maximized"):
            QTimer.singleShot(0, self.showMaximized)
        if isinstance(c.get("split"), list) and len(c["split"]) == 3:
            self.split.setSizes(c["split"])
        if isinstance(c.get("vsplit"), list) and len(c["vsplit"]) == 2:
            self.vsplit.setSizes(c["vsplit"])
        else:
            self.vsplit.setSizes([520, 330])
        cols = c.get("columns")
        if isinstance(cols, list) and len(cols) in (5, 7):
            for i, w in enumerate(cols):
                if isinstance(w, int) and w > 10:
                    self.view.header().resizeSection(i, w)
        shown = c.get("extra_columns", [])
        for col in (5, 6):
            self.view.setColumnHidden(col, col not in shown)
            self.a_cols[col].setChecked(col in shown)
        self.nav.setVisible(c.get("tree", True))
        self.actions_pane.setVisible(c.get("actions", True))
        self.preview.setVisible(c.get("preview", True))
        self.a_tree.setChecked(self.nav.isVisible())
        self.a_actions.setChecked(self.actions_pane.isVisible())
        self.a_preview.setChecked(self.preview.isVisible())

    def save_state(self):
        if getattr(self, "_embed", None) is not None:
            return                             # embedded in Computer Management: its place is the host's
        c = self.cfg
        g = qws.save(self, self.track)
        c["maximized"] = g["max"]
        c["geometry"] = winstate.to_list(g)
        if self.nav.isVisible() and self.actions_pane.isVisible():
            c["split"] = self.split.sizes()
        if self.preview.isVisible():
            c["vsplit"] = self.vsplit.sizes()
        c["columns"] = [self.view.header().sectionSize(i) for i in range(7)]
        c["extra_columns"] = [i for i in (5, 6) if not self.view.isColumnHidden(i)]
        c["tree"] = self.nav.isVisible()
        c["actions"] = self.actions_pane.isVisible()
        c["preview"] = self.preview.isVisible()
        if self.current_key:
            c["last_log"] = self.current_key
        self._since = save_config(c, self._since)

    def _region_changed(self):
        """Numbers and dates follow the Region setting at once: redraw what shows them."""
        if getattr(self, "_closing", False):
            return
        self.view.viewport().update()
        try:
            self._update_header()
            self.show_details()
        except Exception:                       # nothing loaded yet
            pass
        admin = self.sessions.get(("admin", None))
        if admin is not None and admin.store.history_done:
            self._admin_ready(admin, {"done"})

    def closeEvent(self, e):
        if getattr(self, "_closing", False):
            e.accept()
            return
        self._closing = True
        self._region_off()
        for t in (self._detail_timer, self._header_timer):
            t.stop()
        try:
            self.save_state()
        finally:
            for s in self.sessions.values():
                s.listeners.clear()
                s.stop()
            for d in (self.find_dlg, self.props_dlg):
                if d is not None:
                    d.close()
            self.details_reader.close()
        super().closeEvent(e)

    # ------------------------------------------------------------------ units (Applications and Services Logs)
    def _load_units(self):
        def run():
            try:
                groups = J.unit_groups()
            except Exception as e:      # journal not readable: keep the standard logs
                sys.stderr.write(f"units: {e}\n")
                groups = {}
            self.unitsReady.emit(groups)
        threading.Thread(target=run, daemon=True).start()

    def _add_units(self, groups):
        asl = self.items["folder:apps"]
        for folder in ("Applications", "User Services", "System Services", "Other Units"):
            labels = groups.get(folder)
            if not labels:
                continue
            fkey = f"folder:apps/{folder}"
            fit = self._item(asl, folder, "folder", fkey, S.folder_icon())
            for label in sorted(labels, key=str.lower):
                sysu, useru = labels[label]
                key = f"unit:{folder}/{label}"
                self.specs[key] = J.unit_spec(key, label, sysu, useru, folder)
                it = self._item(fit, label, "log", key, S.log_icon("g_unit"))
                n = len(sysu) + len(useru)
                it.setToolTip(0, ", ".join(sysu + useru)[:600] if n < 40 else f"{J.fmt.num(n)} units")
        tlog("units in tree")
        pend = getattr(self, "_pending_unit", None)
        if pend:
            self._pending_unit = None
            self.select_key(pend if pend in self.items else "system")

    # ------------------------------------------------------------------ navigation
    def select_key(self, key, record=True):
        it = self.items.get(key)
        if it is None:
            return
        self._record = record
        if self.nav.currentItem() is it:
            self._nav_changed(it, None)
        else:
            self.nav.setCurrentItem(it)
        self._record = True

    def _nav_changed(self, item, _prev):
        if item is None:
            return
        kind, key = item.data(0, ROLE)
        if getattr(self, "_record", True) and (self.hpos < 0 or self.history[self.hpos] != key):
            del self.history[self.hpos + 1:]
            self.history.append(key)
            self.hpos = len(self.history) - 1
        self.a_back.setEnabled(self.hpos > 0)
        self.a_fwd.setEnabled(self.hpos < len(self.history) - 1)
        if kind == "log":
            self.open_log(key)
        else:
            self.open_summary(item)

    def go_history(self, d):
        p = self.hpos + d
        if 0 <= p < len(self.history):
            self.hpos = p
            self.select_key(self.history[p], record=False)

    def open_log(self, key):
        spec = self.specs.get(key)
        if spec is None:
            return
        self.current_key = key
        skey = (key, self.boot[0] if self.boot else None)
        s = self.sessions.get(skey)
        if s is None:
            s = LogSession(spec, self.boot[0] if self.boot else None, self.boot[1] if self.boot else "")
            if key in self.custom_filters:
                s.filter = J.Filter.from_dict(self.custom_filters[key])
            if self.start_filter is not None:
                s.filter, self.start_filter = self.start_filter, None
            s.listeners.append(self._session_changed)
            self.sessions[skey] = s
            self._trim_sessions(s)
        else:
            self.sessions.move_to_end(skey)
        self.session = s
        self.model.attach(s)
        hd = self.view.header()
        hd.setSortIndicator(s.sort_col, Qt.SortOrder.DescendingOrder if s.sort_desc else Qt.SortOrder.AscendingOrder)
        self.stack.setCurrentIndex(2 if s.error and not s.store.n else 0)
        if s.error and not s.store.n:
            self.msgpage.setText(f"The log could not be read:\n\n{s.error}")
        self.details.clear()
        self.ev_title.setText("")
        if s.store.n:
            self._select_first()
        self._update_header()
        self._update_actions()

    def _trim_sessions(self, keep):
        """Drop the least recently used logs beyond MAX_SESSIONS or MAX_CACHED_EVENTS."""
        while len(self.sessions) > 1:
            total = sum(x.store.n for x in self.sessions.values())
            if len(self.sessions) <= MAX_SESSIONS and total <= MAX_CACHED_EVENTS:
                break
            old_key, old = next(iter(self.sessions.items()))
            if old is keep:
                break
            old.stop()
            old.listeners.clear()
            del self.sessions[old_key]
            self._trim_later()

    def _trim_later(self):
        """Give freed log memory back to the system.  The reader threads allocate in their own
        malloc arenas, which glibc keeps after the arrays are freed (measured: 525 -> 274 MB)."""
        if not hasattr(self, "_trim_timer"):
            self._trim_timer = QTimer(self)
            self._trim_timer.setSingleShot(True)
            self._trim_timer.setInterval(800)
            self._trim_timer.timeout.connect(malloc_trim)
        self._trim_timer.start()

    def _select_first(self):
        if self.model.rowCount():
            idx = self.model.index(0, 0)
            self.view.selectionModel().setCurrentIndex(
                idx, self.view.selectionModel().SelectionFlag.ClearAndSelect
                | self.view.selectionModel().SelectionFlag.Rows)
            self.view.scrollToTop()

    def _session_changed(self, s, changed):
        if s is not self.session:
            return
        if "first" in changed:
            tlog(f"first events shown ({s.store.n}) [{(s.first_at - s.started) * 1000:.0f} ms after reader start]")
            if not self.view.selectionModel().hasSelection():
                self._select_first()
        if "done" in changed:
            tlog(f"history loaded ({s.store.n} events) [{(s.loaded_at - s.started) * 1000:.0f} ms after reader start]")
            if not self.view.selectionModel().hasSelection():
                self._select_first()
        if "error" in changed and not s.store.n:
            self.stack.setCurrentIndex(2)
            self.msgpage.setText(f"The log could not be read:\n\n{s.error}")
        if "reset" in changed and not self.view.selectionModel().hasSelection():
            self._select_first()
        if not self._header_timer.isActive():
            self._header_timer.start()

    def _rows_inserted(self, pos, count):
        """Live rows above the visible ones: keep what the user looks at in place."""
        sb = self.view.verticalScrollBar()
        if pos == 0 and sb.value() > 0:
            sb.setValue(sb.value() + count * self.view.verticalHeader().defaultSectionSize())

    def _update_header(self):
        s = self.session
        if s is None or self.stack.currentIndex() == 1:
            return
        n = s.store.n
        txt = f"Number of events: {J.fmt.num(n)}"
        if not s.store.history_done and not s.error:
            txt += " (loading...)"
        if s.boot_text:
            txt += f"    [{s.boot_text}]"
        new_live = s.store.n - s.store.hist_n
        if new_live > 0:
            txt += f"    {J.fmt.num(new_live)} new since opened"
        ft = None
        if s.filter.active():
            ft = f"Filtered: Log: {s.spec.name}; {s.filter.describe()}. Number of events: {J.fmt.num(len(s.rows))}"
        self.header.set(s.spec.name, txt, ft)

    def open_summary(self, item):
        kind, key = item.data(0, ROLE)
        self.current_key = None
        self.session = None
        self.model.attach(None)
        self.stack.setCurrentIndex(1)
        self.summary.clear()
        self.header.set(item.text(0), "")
        if kind == "root":
            self._root_summary()
        else:
            self.summary.setColumnCount(3)
            self.summary.setHeaderLabels(["Name", "Type", "Size"])
            for i in range(item.childCount()):
                ch = item.child(i)
                ck, ckey = ch.data(0, ROLE)
                size = ""
                if ck == "log" and ckey in self.specs and not ckey.startswith("unit:"):
                    b = J.journal_size(self.specs[ckey])[0]
                    size = f"{J.fmt.num(b / 2**20, 1)} MB" if b else ""
                it = QTreeWidgetItem(self.summary, [ch.text(0), "Folder" if ck == "folder" else "Administrative", size])
                it.setIcon(0, ch.icon(0))
                it.setData(0, ROLE, ckey)
            self.summary.header().resizeSection(0, 320)
        self._update_actions()

    def _root_summary(self):
        self.summary.setColumnCount(7)
        self.summary.setHeaderLabels(["Event Type", "Event ID", "Source", "Log", "Last hour", "24 hours", "7 days"])
        self.summary.header().resizeSection(0, 200)
        admin = self.sessions.get(("admin", None))
        if admin is None or not admin.store.history_done:
            if admin is None:
                admin = LogSession(self.specs["admin"])
                admin.listeners.append(self._admin_ready)
                self.sessions[("admin", None)] = admin
                self.sessions.move_to_end(("admin", None), last=False)
            QTreeWidgetItem(self.summary, ["Summary of Administrative Events: loading..."])
            return
        self._fill_root(admin)

    def _admin_ready(self, s, changed):
        if "done" in changed and self.stack.currentIndex() == 1 and self.nav.currentItem() is self.items.get("root"):
            self.summary.clear()
            self._fill_root(s)

    def _fill_root(self, s):
        st = s.store
        now = time.time() * 1_000_000
        hour, day, week = now - 3600e6, now - 86400e6, now - 7 * 86400e6
        groups = {}
        for i in range(st.n):
            t = st.rt[i]
            if t < week:
                continue
            lvl = st.level(i)
            src = st.source(i)
            uid = st.uid[i]
            log = ("Security" if st.cat[i] in (4, 10) else "Application" if uid != J.NO_UID and uid >= 1000
                   else "System")
            g = groups.setdefault(lvl, {})
            c = g.setdefault((st.eid[i], src, log), [0, 0, 0])
            c[2] += 1
            if t >= day:
                c[1] += 1
                if t >= hour:
                    c[0] += 1
        bold = QFont(self.summary.font())
        bold.setBold(True)
        for lvl in (J.CRITICAL, J.ERROR, J.WARNING):
            g = groups.get(lvl, {})
            tot = [sum(v[k] for v in g.values()) for k in range(3)]
            top = QTreeWidgetItem(self.summary, [J.LEVEL_NAMES[lvl], "-", "-", "-"] + [str(x) for x in tot])
            top.setIcon(0, S.level_icon(lvl))
            top.setFont(0, bold)
            for (eid, src, log), c in sorted(g.items(), key=lambda kv: -kv[1][2])[:200]:
                QTreeWidgetItem(top, ["", str(eid), src, log] + [J.fmt.num(x) for x in c])
        last = QTreeWidgetItem(self.summary, ["Log Summary"])
        last.setFont(0, bold)
        for k in ("application", "security", "setup", "system", "crashes"):
            b, nf, newest, _ = J.journal_size(self.specs[k])
            what = {"security": "all journal files", "setup": "apt and dpkg logs",
                    "crashes": "coredump files"}.get(k, f"{nf} journal files")
            mod = J.fmt_short(newest * 1e6) if newest else "-"
            it = QTreeWidgetItem(last, [f"{self.specs[k].name}:   {J.fmt.num(b / 2**20, 1)} MB on disk ({what}), "
                                        f"modified {mod}"])
            it.setFirstColumnSpanned(True)
            it.setData(0, ROLE, k)
            it.setIcon(0, S.log_icon())
        last.setExpanded(True)

    def _summary_open(self, item, _col):
        key = item.data(0, ROLE)
        if key and key in self.items:
            self.select_key(key)

    # ------------------------------------------------------------------ details
    def current_row(self):
        idx = self.view.currentIndex()
        if not idx.isValid() or self.session is None:
            return None
        try:
            return self.session.rows[idx.row()]
        except IndexError:
            return None

    def info_for(self, row):
        s = self.session
        st = s.store
        fields = self.details_reader.fields(s.spec, st, row)
        f = {}
        for k, v in fields or []:
            f.setdefault(k, v)
        sv = lambda k: J.show_value(f[k]) if k in f else ""
        pid, comm = sv("_PID"), sv("_COMM")
        mid = sv("MESSAGE_ID")
        msg = sv("MESSAGE") if "MESSAGE" in f and s.spec.kind not in ("setup", "crashes") else st.message(row)
        more = ""
        if mid:
            cat = J.catalog_text(mid)
            if cat:
                more = cat if len(cat) < 1500 else cat[:1500] + " ..."
        if st.flg[row] & J.FLAG_TRUNCATED and "MESSAGE" not in f:
            msg += "\n[message cut at 64 KB]"
        hit = None
        import errorwatch
        if st.prio[row] <= 3 and errorwatch.inbox_on(errorwatch.load_config()):
            try:
                hit = self.status_index.lookup(st.rt[row], st.source(row))
            except OSError:
                hit = None
        handler = ""
        if hit:
            handler = {"new": "in the inbox, not handled yet", "investigating": "investigating",
                       "fix-proposed": "fix proposed", "fixed": "fixed", "ignored": "ignored"}.get(hit[1], hit[1])
            if hit[2]:
                handler += f" ({hit[2][:120]})"
        return {"handler": handler, "log": s.spec.name, "source": st.source(row), "eid": st.eid[row],
                "level": J.LEVEL_NAMES[st.level(row)] + (f" ({J.PRIO_NAMES[st.prio[row]]})" if st.prio[row] < 8 else ""),
                "user": J.user_name(st.uid[row]), "process": f"{pid} ({comm})" if pid else comm,
                "unit": sv("_SYSTEMD_USER_UNIT") or sv("_SYSTEMD_UNIT") or sv("UNIT"),
                "logged": J.fmt_time(st.rt[row]), "category": st.category(row),
                "keywords": TRANSPORTS.get(sv("_TRANSPORT"), sv("_TRANSPORT") or
                                           ({"setup": "Setup", "crashes": "Coredump"}.get(s.spec.kind, ""))),
                "computer": sv("_HOSTNAME") or os.uname().nodename, "boot": sv("_BOOT_ID")[:12],
                "message_id": mid, "message": msg, "fields": fields, "more": more}

    def current_info(self):
        row = self.current_row()
        return self.info_for(row) if row is not None else None

    def show_details(self):
        if not self.preview.isVisible() and not (self.props_dlg and self.props_dlg.isVisible()):
            self._update_actions()
            return
        info = self.current_info()
        if info is None:
            self.details.clear()
            self.ev_title.setText("")
        else:
            self.details.set_info(info)
            self.ev_title.setText(f"Event {info['eid']}, {info['source']}")
        if self.props_dlg and self.props_dlg.isVisible():
            self.props_dlg.refresh()
        self._update_actions()

    def move_current(self, d):
        idx = self.view.currentIndex()
        r = (idx.row() if idx.isValid() else -1) + d
        if 0 <= r < self.model.rowCount():
            i = self.model.index(r, 0)
            self.view.selectionModel().setCurrentIndex(
                i, self.view.selectionModel().SelectionFlag.ClearAndSelect
                | self.view.selectionModel().SelectionFlag.Rows)
            self.view.scrollTo(i)

    # ------------------------------------------------------------------ actions pane / menus
    def _update_actions(self):
        s = self.session
        log = s is not None
        has_filter = log and s.filter.active()
        row = self.current_row() if log else None
        nsel = len(self.view.selectionModel().selectedRows()) if log else 0
        for a, on in ((self.a_filter, log), (self.a_clear, has_filter), (self.a_find, log),
                      (self.a_findnext, log and bool(self.find_state)), (self.a_props, log),
                      (self.a_evprops, row is not None), (self.a_copy, row is not None),
                      (self.a_savesel, nsel > 0), (self.a_refresh, True)):
            a.setEnabled(on)
        if not self.actions_pane.isVisible():
            return
        if log:
            name = s.spec.name
            sec = [("open", "Open Saved Log...", S.glyph_icon(S.G_OPEN, "g_yellow"), True, False),
                   ("custom", "Create Custom View...", S.filter_icon(), True, False),
                   ("filter", "Filter Current Log...", S.filter_icon(), True, False),
                   ("clear", "Clear Filter", S.glyph_icon(S.G_FILTER, "g_grey", em=13), has_filter, False),
                   ("props", "Properties", S.glyph_icon(S.G_GEAR), True, False),
                   ("find", "Find...", S.glyph_icon(S.G_FIND), True, False),
                   ("saveall", "Save Filtered Log File As..." if has_filter else "Save All Events As...",
                    S.glyph_icon(S.G_SAVE), True, False),
                   ("boot", "Boot", S.glyph_icon(S.G_POWER, "g_blue"), True, True),
                   ("view", "View", S.glyph_icon(S.G_EYE), True, True),
                   ("refresh", "Refresh", S.glyph_icon(S.G_REFRESH, "g_green"), True, False),
                   ("help", "Help", S.glyph_icon(S.G_HELP, "g_blue"), True, True)]
            sections = [(name, sec)]
            if row is not None:
                st = s.store
                sections.append((f"Event {st.eid[row]}, {st.source(row)}", [
                    ("evprops", "Event Properties", S.glyph_icon(S.G_PAGE), True, False),
                    ("copy", "Copy", S.glyph_icon(S.G_COPY), True, True),
                    ("savesel", "Save Selected Events...", S.glyph_icon(S.G_SAVE), nsel > 0, False),
                    ("refresh", "Refresh", S.glyph_icon(S.G_REFRESH, "g_green"), True, False),
                    ("help", "Help", S.glyph_icon(S.G_HELP, "g_blue"), True, True)]))
        else:
            it = self.nav.currentItem()
            sections = [(it.text(0) if it else "Event Viewer", [
                ("open", "Open Saved Log...", S.glyph_icon(S.G_OPEN, "g_yellow"), True, False),
                ("view", "View", S.glyph_icon(S.G_EYE), True, True),
                ("refresh", "Refresh", S.glyph_icon(S.G_REFRESH, "g_green"), True, False),
                ("help", "Help", S.glyph_icon(S.G_HELP, "g_blue"), True, True)])]
        self.actions_pane.set_sections(sections)

    def _action(self, key, pos):
        if key == "boot":
            m = QMenu(self)
            self._fill_boot_menu(m)
            m.exec(pos)
        elif key == "view":
            m = QMenu(self)
            for a in (self.a_tree, self.a_actions, self.a_preview):
                m.addAction(a)
            m.addMenu(self.col_menu)
            m.exec(pos)
        elif key == "help":
            m = QMenu(self)
            m.addAction("About Event Viewer", self.about)
            m.exec(pos)
        elif key == "copy":
            m = QMenu(self)
            m.addAction(self.a_copy)
            m.addAction("Copy Message", self.copy_message)
            m.exec(pos)
        else:
            {"open": self.open_saved, "filter": self.filter_dialog, "clear": self.clear_filter,
             "props": self.log_properties, "find": self.find_dialog, "saveall": self.save_all,
             "refresh": self.refresh, "evprops": self.event_properties, "savesel": self.save_selected,
             "custom": self.create_custom_view}[key]()

    def _list_menu(self, pos):
        m = QMenu(self)
        for a in (self.a_evprops, None, self.a_copy):
            m.addSeparator() if a is None else m.addAction(a)
        m.addAction("Copy Message", self.copy_message).setEnabled(self.current_row() is not None)
        m.addAction(self.a_savesel)
        row = self.current_row()
        if row is not None:
            st = self.session.store
            src, eid = st.source(row), st.eid[row]
            im = m.addMenu("Ignore in tray notifications")
            esc = src.replace("&", "&&")             # X3: a source name is text, not a mnemonic
            im.addAction(f"All events from {esc}", lambda: self.ignore_in_tray(src, None))
            im.addAction(f"Event {eid} from {esc}", lambda: self.ignore_in_tray(src, eid))
        m.addSeparator()
        m.addAction(self.a_refresh)
        m.exec(self.view.viewport().mapToGlobal(pos))

    def ignore_in_tray(self, source, eid):
        import errorwatch
        rule = errorwatch.add_ignore(source, eid)
        self.statusBar().showMessage(f"Tray watcher ignores {rule} from now on "
                                     f"(edit {errorwatch.CONFIG} to undo)", 8000)

    def _nav_menu(self, pos):
        it = self.nav.itemAt(pos)
        if it is None:
            return
        if it is not self.nav.currentItem():
            self.nav.setCurrentItem(it)
        m = QMenu(self)
        m.addAction("Open Saved Log...", self.open_saved)
        key = it.data(0, ROLE)[1]
        if it.data(0, ROLE)[0] == "log":
            m.addAction(self.a_custom)
        if key.startswith("custom:"):
            m.addAction("Delete Custom View", lambda k=key: self.delete_custom_view(k))
        if it.data(0, ROLE)[0] == "log":
            for a in (self.a_filter, self.a_clear, self.a_props, self.a_find):
                m.addAction(a)
            m.addAction("Save All Events As...", self.save_all)
        m.addSeparator()
        m.addAction(self.a_refresh)
        m.exec(self.nav.viewport().mapToGlobal(pos))

    def _fill_boot_menu(self, m):
        m.clear()
        cur = self.boot[0] if self.boot else None
        a = m.addAction("All boots", lambda: self.set_boot(None))
        a.setCheckable(True)
        a.setChecked(cur is None)
        if self.boots is None:
            self.boots = J.list_boots()
        for idx, bid, first, last in self.boots[:40]:
            when = f"{J.fmt_time(first)} - {J.fmt.time(last / 1e6)}"
            text = ("Current boot" if idx == 0 else "Previous boot" if idx == -1 else f"Boot {idx}") + f"   ({when})"
            a = m.addAction(text, lambda b=bid, t=text: self.set_boot((b, t.split("   ")[0] + " " + t.split("   ")[1])))
            a.setCheckable(True)
            a.setChecked(bid == cur)

    def _got_boots(self, boots):
        self.boots = boots

    def set_boot(self, boot):
        self.boot = boot
        if self.current_key:
            self.open_log(self.current_key)

    # ------------------------------------------------------------------ commands
    def _header_clicked(self, col):
        s = self.session
        if s is None:
            return
        if col == s.sort_col:
            s.sort_desc = not s.sort_desc
        else:
            s.sort_col, s.sort_desc = col, col == J.COL_DATE
        self.view.header().setSortIndicator(col, Qt.SortOrder.DescendingOrder if s.sort_desc
                                            else Qt.SortOrder.AscendingOrder)
        keep = self.current_row()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            s.apply_view()
        finally:
            QApplication.restoreOverrideCursor()
        self._reselect(keep)

    def _reselect(self, row):
        self._detail_timer.start()
        if row is None:
            self._select_first()
            return
        try:
            pos = self.session.rows.index(row)
        except ValueError:
            self._select_first()
            return
        i = self.model.index(pos, 0)
        self.view.selectionModel().setCurrentIndex(
            i, self.view.selectionModel().SelectionFlag.ClearAndSelect | self.view.selectionModel().SelectionFlag.Rows)
        self.view.scrollTo(i, QAbstractItemView.ScrollHint.PositionAtCenter)

    def filter_dialog(self):
        s = self.session
        if s is None:
            return
        st = s.store
        sources = [x for x in st.strings if x]
        cats = sorted({J.CATEGORIES[c] for c in set(st.cat) if c < len(J.CATEGORIES)})
        d = D.FilterDialog(s.filter, s.spec.name, sources, cats, self)
        if d.exec() == QDialog.DialogCode.Accepted:
            self.apply_filter(d.flt)

    def apply_filter(self, flt):
        s = self.session
        keep = self.current_row()
        s.filter = flt
        t = time.perf_counter()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            s.apply_view()
        finally:
            QApplication.restoreOverrideCursor()
        tlog(f"filter applied in {(time.perf_counter() - t) * 1000:.0f} ms ({len(s.rows)} of {s.store.n})")
        self._reselect(keep)
        self._update_header()
        self._update_actions()

    def clear_filter(self):
        if self.session and self.session.filter.active():
            self.apply_filter(J.Filter())

    def refresh(self):
        it = self.nav.currentItem()
        if self.session is None:
            if it:
                self.boots = None
                if it.data(0, ROLE)[0] == "root":
                    old = self.sessions.pop(("admin", None), None)
                    if old:
                        old.stop()
                self.open_summary(it)
            return
        s = self.session
        skey = next((k for k, v in self.sessions.items() if v is s), None)
        s.stop()
        s.listeners.clear()
        if skey:
            del self.sessions[skey]
        self._trim_later()
        flt, col, desc = s.filter, s.sort_col, s.sort_desc
        self.boots = None
        self.open_log(self.current_key)
        self.session.filter, self.session.sort_col, self.session.sort_desc = flt, col, desc
        self.view.header().setSortIndicator(col, Qt.SortOrder.DescendingOrder if desc else Qt.SortOrder.AscendingOrder)
        self._update_header()
        self._update_actions()            # open_log() set Clear Filter / the pane for the new session's own filter

    def find_dialog(self):
        if self.session is None:
            return
        if self.find_dlg is None:
            self.find_dlg = D.FindDialog(self)
            self.find_dlg.find.connect(self.find)
        self.find_dlg.status.setText("")
        self.find_dlg.show()
        self.find_dlg.raise_()
        self.find_dlg.activateWindow()
        self.find_dlg.text.setFocus()
        self.find_dlg.text.selectAll()

    def find_next(self):
        if self.find_state:
            self.find(*self.find_state)

    def find(self, text, case, down):
        """Next row (in view order) whose message, source, ID or category contains text."""
        s = self.session
        if s is None or not text:
            return
        self.find_state = (text, case, down)
        st = s.store
        if case:
            pat = re.compile(re.escape(text.encode("utf-8")))
            mask = bytearray(st.n)
            for b in st.blocks:
                off, pos = b.off, 0
                while True:
                    m = pat.search(b.blob, pos)
                    if m is None:
                        break
                    k = bisect.bisect_right(off, m.start()) - 1
                    mask[b.start + k] = 1
                    pos = off[k + 1]
        else:
            mask = J.text_mask(st, text)
        low = text if case else text.lower()
        hit_src = {sid for sid, name in enumerate(st.strings) if low in (name if case else name.lower())}
        cats = {c for c, name in enumerate(J.CATEGORIES) if low in (name if case else name.lower())}
        ids = int(text) if text.isdigit() and int(text) < 65536 else None
        rows = s.rows
        n = len(rows)
        cur = self.view.currentIndex().row() if self.view.currentIndex().isValid() else -1
        order = range(cur + 1, n) if down else range(cur - 1 if cur >= 0 else n - 1, -1, -1)
        src, cat, eid = st.src, st.cat, st.eid
        found = None
        for pos in order:
            i = rows[pos]
            if mask[i] or src[i] in hit_src or cat[i] in cats or (ids is not None and eid[i] == ids):
                found = pos
                break
        if found is None:
            msg = f"Searched to the {'end' if down else 'start'} of the log; \"{text}\" was not found."
            if self.find_dlg:
                self.find_dlg.status.setText(msg)
            if not (self.find_dlg and self.find_dlg.isVisible()):
                QMessageBox.information(self, "Event Viewer", msg)
            return
        if self.find_dlg:
            self.find_dlg.status.setText("")
        idx = self.model.index(found, 0)
        self.view.selectionModel().setCurrentIndex(
            idx, self.view.selectionModel().SelectionFlag.ClearAndSelect | self.view.selectionModel().SelectionFlag.Rows)
        self.view.scrollTo(idx, QAbstractItemView.ScrollHint.PositionAtCenter)
        self._update_actions()

    def selected_rows(self):
        s = self.session
        if s is None:
            return []
        return [s.rows[i.row()] for i in sorted(self.view.selectionModel().selectedRows(), key=lambda x: x.row())]

    def _save(self, rows, title):
        s = self.session
        if s is None:
            return
        r = filedialog.ask("save", self, title, folder=os.path.expanduser("~"), name=f"{s.spec.name}.csv",
                           filters="CSV (Comma delimited) (*.csv);;Text (Tab delimited) (*.txt)")
        if r.cancelled or not r.paths:
            return
        path, flt = r.paths[0], r.filter or ""
        fmt = "txt" if path.lower().endswith(".txt") or ("Tab" in flt and not path.lower().endswith(".csv")) else "csv"
        if "." not in os.path.basename(path):
            path += "." + fmt
        try:
            n = J.export(s.store, rows, path, fmt, s.spec.name)
        except OSError as e:
            QMessageBox.warning(self, "Event Viewer", f"Could not save the events:\n{e}")
            return
        self.statusBar().showMessage(f"Saved {J.fmt.num(n)} events to {path}", 6000)

    def save_all(self):
        if self.session:
            self._save(self.session.rows, "Save Filtered Log File As" if self.session.filter.active()
                       else "Save All Events As")

    def save_selected(self):
        rows = self.selected_rows()
        if rows:
            self._save(rows, "Save Selected Events")

    def copy_events(self):
        rows = self.selected_rows()
        if not rows:
            return
        texts = [info_text(self.info_for(r)) for r in rows[:500]]
        QGuiApplication.clipboard().setText("\n\n".join(texts))

    def copy_message(self):
        row = self.current_row()
        if row is not None:
            QGuiApplication.clipboard().setText(self.session.store.message(row))

    def event_properties(self):
        if self.current_row() is None:
            return
        if self.props_dlg is None:
            self.props_dlg = EventPropertiesDialog(self, self.cfg)
        self.props_dlg.refresh()
        self.props_dlg.show()
        self.props_dlg.raise_()

    def log_properties(self):
        s = self.session
        if s:
            D.LogPropertiesDialog(s.spec, s.store, s.boot_text, self).exec()

    def open_saved(self):
        paths = filedialog.open(self, "Open Saved Log", folder="/var/log/journal",
                                filters="Journal files (*.journal *.journal~);;All files (*)", multiple=True)
        if paths:
            self.add_saved(paths)

    def add_saved(self, paths):
        root = self.items["root"]
        sl = self.items.get("folder:saved") or self._item(root, "Saved Logs", "folder", "folder:saved",
                                                          S.folder_icon())
        name = os.path.basename(paths[0]) + (f" (+{len(paths) - 1})" if len(paths) > 1 else "")
        key = "saved:" + "|".join(paths)
        if key not in self.specs:
            self.specs[key] = J.LogSpec(key, name, files=paths, path="Saved Logs\\" + name)
            self._item(sl, name, "log", key, S.log_icon("g_saved"))
        sl.setExpanded(True)
        self.select_key(key)

    def toggle_tree(self):
        self.nav.setVisible(not self.nav.isVisible())
        self.a_tree.setChecked(self.nav.isVisible())

    def toggle_actions(self):
        self.actions_pane.setVisible(not self.actions_pane.isVisible())
        self.a_actions.setChecked(self.actions_pane.isVisible())
        self._update_actions()

    def toggle_preview(self):
        self.preview.setVisible(not self.preview.isVisible())
        self.a_preview.setChecked(self.preview.isVisible())
        if self.preview.isVisible():
            self.show_details()

    def about(self):
        reader = "evtread (C helper)" if os.access(J.HELPER, os.X_OK) else "python-systemd"
        icon = self.windowIcon()
        if icon.isNull():
            icon = QApplication.windowIcon()
        if icon.isNull():
            icon = S.root_icon()
        return about.show_about(
            self,
            title="Event Viewer",
            summary="Views system, application, security, setup, kernel, and crash logs from the systemd journal and saved log files.",
            features=(
                "Built-in logs, per-unit logs, and saved JSON or CSV log files",
                "Custom Views and filtering by severity, time range, boot, source, and event ID",
                "Live log updates, column sorting, and event details preview",
                "Search, copy details or message, and export all or selected events",
            ),
            shortcuts=(
                ("Ctrl+L", "Filter current log"),
                ("Ctrl+F", "Find in current log"),
                ("F3", "Find next match"),
                ("F5", "Refresh current log"),
                ("Enter", "Open selected event properties"),
                ("Alt+Enter", "Open log properties"),
                ("Ctrl+C", "Copy event details as text"),
                ("Ctrl+S", "Save all events"),
                ("Alt+Left", "Back in log history"),
                ("Alt+Right", "Forward in log history"),
            ),
            icon=icon,
            extra=f"Reader: {reader}",
        )


def malloc_trim():
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass


def ensure_helper():
    """Rebuild evtread when its source is newer (or it is missing) and gcc is there."""
    if J._test_env_path("EVENTVIEWER_EVTREAD"):
        return
    src = os.path.join(J.HERE, "evtread.c")
    try:
        if os.path.exists(J.HELPER) and os.path.getmtime(J.HELPER) >= os.path.getmtime(src):
            return
        if shutil.which("gcc"):
            subprocess.run(["sh", os.path.join(J.HERE, "build.sh")], timeout=60, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        pass


def install_accesskeys(app):
    """Fusion wrapped so access-key underlines show only while Alt is held or a menu is used by
    keyboard (house rule)."""
    from nfua_common.qt import accesskeys
    return accesskeys.install(app, style=accesskeys.Style("Fusion"))


def restyle(app, mode):
    """The ONE place that applies the colours: palette, style sheet, picture PNGs, then a repaint.
    Drawn icons need nothing (they read the table when painted); open windows keep their state."""
    S.set_mode(mode)
    app.setPalette(S.palette(mode))
    app.setStyleSheet(S.style_sheet(S.branch_images(os.path.join(CACHE, "img"), mode), mode))
    for w in app.allWidgets():
        w.update()


def follow_mode(app):
    """Follow the shell-wide app mode live (nfua_common.theme)."""
    from nfua_common.qt import mode as qmode
    return qmode.follow(app, lambda _c, m: restyle(app, m), which="apps", set_palette=False)


def main():
    from nfua_common import embed as embed_spec
    try:
        spec = embed_spec.parse(sys.argv)      # Computer Management: --embed-into SLOT --embed-top TOP
    except ValueError as e:
        print("nfua-eventviewer: %s" % e, file=sys.stderr)
        return 2
    # A widgets-only app: no GL stack (Mesa/NVIDIA libGL is 60+ MB mapped and ~35 ms to load) and
    # Qt's generic platform theme instead of the desktop's (which can pull in Qt Quick): measured 2026-11-11,
    # start 250 -> 174 ms, private memory 90 -> 69 MB, mapped files 141 -> 54 MB.  File dialogs
    # then are Qt's own (dark via the style sheet).  EVENTVIEWER_SYSTEM_THEME=1 keeps the desktop's (qt6ct).
    os.environ.setdefault("QT_XCB_GL_INTEGRATION", "none")
    if not os.environ.get("EVENTVIEWER_SYSTEM_THEME"):
        os.environ["QT_QPA_PLATFORMTHEME"] = "generic"
    oldnames.migrate()                  # once: copy the settings of the build before the rename
    import crashlog
    crashlog.install("eventviewer")
    ensure_helper()
    QApplication.setDesktopFileName(APP_ID)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName("")
    install_accesskeys(app)
    app.setFont(QFont(S.ui_family(), 9))
    follow_mode(app)
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        path = S.app_icon_file(size)            # slot eventviewer.app
        if path:
            icon.addFile(path, QSize(size, size))
    app.setWindowIcon(icon if not icon.isNull() else S.root_icon())
    tlog("Qt ready")
    cfg = load_config()
    argv = sys.argv[1:]
    flt = None
    args = []
    i = 0
    while i < len(argv):                 # [log] [--levels 1,2] [--since USEC]
        a = argv[i]
        if a in ("--levels", "--since") and i + 1 < len(argv):
            flt = flt or J.Filter()
            try:
                if a == "--levels":
                    flt.levels = {int(x) for x in argv[i + 1].split(",") if x.strip()} & set(J.LEVEL_NAMES)
                else:
                    flt.since = int(argv[i + 1])
                    flt.range_name = f"From {J.fmt_time(flt.since)}"
            except ValueError:
                pass
            i += 2
            continue
        if a in ("-session", "--session") and i + 1 < len(argv):
            i += 2                       # an X session manager's restart id, not a log name
            continue
        if not a.startswith("-"):
            args.append(a)
        i += 1
    w = EventViewer(cfg, args[0] if args else None, flt)
    if spec is None:
        w.show()
    tlog("window shown")

    def quit_now():
        for top in QApplication.topLevelWidgets():          # leave modal dialogs (their own loops)
            if isinstance(top, QDialog) and top.isVisible():
                top.reject()
        w.close()
        app.exit(0)          # app.quit() does not end the loop of an embedded window
    crashlog.quit_on_signals(app, quit_now)
    if spec is not None:                      # inside Computer Management
        from nfua_common.qt import embed
        try:
            embed.attach(w, spec, quit=quit_now, tree=w.nav, toolbar=w.toolbar, pane=w.actions_pane)
        except RuntimeError as e:             # not X11: the app's own window, as without the option
            print("nfua-eventviewer: %s" % e, file=sys.stderr)
            w.show()
    crashlog.no_session_restart(app)
    if globals().get("_EARLY_QUIT"):
        QTimer.singleShot(0, quit_now)
    auto = os.environ.get("EVENTVIEWER_AUTOCLOSE_MS")         # stress tests: close after N ms
    if auto:
        QTimer.singleShot(int(auto), quit_now)
    rc = app.exec()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)


if __name__ == "__main__":
    sys.exit(main())
