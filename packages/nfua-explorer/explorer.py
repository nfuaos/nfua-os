#!/usr/bin/env python3
"""File Explorer for NFUA OS (PyQt6).

    explorer.py [folder | file:// URL | "This PC"]
"""

import os
import sys
import shutil
import subprocess

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
if __name__ == "__main__":
    # the feature modules import this file as "explorer"; make that the running copy
    sys.modules["explorer"] = sys.modules[__name__]

from PyQt6.QtCore import (QEvent, QFileSystemWatcher, QItemSelection, QItemSelectionModel, QMimeData,
                          QObject, QPoint, QRectF, Qt, QTimer, QUrl)
from PyQt6.QtGui import (QAction, QActionGroup, QCursor, QIcon, QKeySequence, QPainterPath, QPalette,
                         QPixmapCache, QRegion, QShortcut)
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog, QFrame, QInputDialog, QHBoxLayout,
                             QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSplitter, QStackedWidget,
                             QTabBar, QToolButton, QVBoxLayout, QWidget)

import archive as AR
import copydialog as CD
import core
import devices as DV
import netmap as NM
import extras as XT
import features as F
import hooks as HK                      # first of ours that needs the library: brings the path lines
import exwire as EW
import panels as PN
import look
import openwith as OW
import sharinghook as SH
import options as OPT
import widgets as W
from look import K
from core import icon
from nfua_common import cli, fonts as _nfonts, instance, winstate, x11
from nfua_common.qt import about as _nabout, winstate as qws
import explorer_features as EF
from explorer_features import FeatureMixin

windows = []
_INDEX_HOOK = None


def index_search(thread):
    """Indexed search (feature "index_search"): hand the crawl thread to the Search app
    (nfua-search's explorer_hook.py).  Folders its index covers are answered from the index
    at once; everything else (not indexed, excluded, offline, searchd not running, the hook
    missing) is crawled by `thread` exactly as before.  "index_search": false in config.json = off."""
    global _INDEX_HOOK
    try:
        if _INDEX_HOOK is None:
            import importlib.util
            from nfua_common import apps
            folder = apps.folder("nfua-search") or os.path.join(
                os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "nfua-search")
            path = os.path.join(folder, "explorer_hook.py")
            if not os.path.exists(path):
                _INDEX_HOOK = False
            else:
                spec = importlib.util.spec_from_file_location("nfua_search_explorer_hook", path)
                _INDEX_HOOK = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(_INDEX_HOOK)
        return _INDEX_HOOK.wrap(thread, core) if _INDEX_HOOK else thread
    except Exception:
        _INDEX_HOOK = False
        return thread
JOBS = []          # running file jobs; they outlive the window that started them
THREADS = set()    # search threads still winding down
LOG_PATH = EW.cache_path("error.log")


def log_exception(etype, value, tb):
    """Unhandled errors go to a log file instead of taking the whole app down
    (PyQt aborts the process when the default hook is left in place)."""
    import time
    import traceback
    text = "".join(traceback.format_exception(etype, value, tb))
    try:
        sys.stderr.write(text)
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 512 * 1024:
            os.replace(LOG_PATH, LOG_PATH + ".old")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("--- %Y-%m-%d %H:%M:%S\n") + text + "\n")
    except Exception:
        pass


CFG = {}           # the settings of this process (set in main)
SPARE = []         # fast start: a window built ahead of time, shown on the next request
QUITTING = [False]
STANDALONE = [False]   # another Explorer is the instance and stays silent: this process only shows its own windows
ONESHOT = [False]      # started by "run.py --options" alone: ends with the dialog unless a window was opened meanwhile
OPTIONS = [None]       # the one Folder Options dialog while it is open


def resident():
    return (bool(CFG) and F.on(CFG, "fast_start") and not QUITTING[0] and not STANDALONE[0]
            and not ONESHOT[0])


def maybe_quit():
    if windows or JOBS or OPTIONS[0] is not None:
        return
    if resident():
        QTimer.singleShot(2000, trim_memory)    # stay loaded, but give memory back
        return
    for w in list(SPARE):
        SPARE.remove(w)
        w.close()
    app = QApplication.instance()
    if app is not None:
        app.quit()


def trim_memory():
    if windows:
        return
    import gc
    import threading
    QPixmapCache.clear()
    core.clear_large_icon_cache()
    AR.trim_list_cache()
    threading.Thread(
        target=W.prune_disk_thumb_cache, args=(W.THUMB_DIR, W.THUMB_DISK_MAX_BYTES, False),
        daemon=True, name="nfx-thumb-trim",
    ).start()
    gc.collect()
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass


def make_spare():
    """Build the next window in advance (hidden), so opening one only has to show it."""
    if SPARE or not resident():
        return
    w = ExplorerWindow(CFG, PC)
    w.spare = True
    w.drive_timer.stop()
    SPARE.append(w)


def drop_spares():
    while SPARE:
        SPARE.pop().close()


AUTOSTART = os.path.join(os.path.expanduser("~"), ".config", "autostart", "nfua-explorer-background.desktop")
OLD_AUTOSTART = (os.path.join(os.path.dirname(AUTOSTART), EW.OLD_APP + "-background.desktop")
                 if EW.OLD_APP else None)


def autostart_switched_off(text):
    """True when an autostart entry is switched off by the XDG rule (Hidden=true, or the older
    X-GNOME-Autostart-enabled=false) in its [Desktop Entry] group: NFUA Startup's off switch
    (a session profile such as Low-RAM, or the user's own untick) puts Hidden=true there."""
    group, off = None, False
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            group = line[1:-1]
            continue
        if group != "Desktop Entry" or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k, v = k.strip(), v.strip().lower()
        if k == "Hidden":
            off = v == "true"            # the last one wins
        elif k == "X-GNOME-Autostart-enabled" and v == "false":
            off = True
    return off


INSTALLED_APPS = "/usr/lib/nfua"        # the packaged layout (nfua_common installer.SYSTEM_APPS)


def packaged(here=None):
    """True when this copy runs from the packaged folder /usr/lib/nfua/nfua-explorer (NFUA OS M3)."""
    here = os.path.realpath(here or os.path.dirname(os.path.realpath(__file__)))
    return os.path.dirname(here) == INSTALLED_APPS


def sync_autostart(cfg, here=None):
    """Fast start also starts the explorer (without a window) when the desktop starts.
    The login item itself belongs to NFUA Startup: an entry it switched off (Hidden=true) stays
    off when the Explorer starts; only the Exec line is kept current.  The user turns it back on
    in NFUA Startup (which removes the line; F.on is always true, there is no switch here).
    A packaged copy (M3) writes nothing: its login entry is the package's
    /etc/xdg/xdg-nfua/autostart/nfua-explorer-background.desktop (NFUA session only), and a copy in
    ~/.config/autostart would hide it and start in the plain Xfce session too; NFUA Startup's own
    off switch there (Hidden=true) is the user's and stays as it is."""
    here = here or os.path.dirname(os.path.realpath(__file__))
    if packaged(here):
        return
    want = F.on(cfg, "fast_start")
    text = ("[Desktop Entry]\nType=Application\nName=File Explorer (background)\n"
            f"Exec=/usr/bin/python3 {here}/run.py --background\n"      # run.py makes it the unit nfua-explorer
            "NoDisplay=true\n")
    try:
        old = None
        if os.path.exists(AUTOSTART):
            with open(AUTOSTART, encoding="utf-8") as f:
                old = f.read()
        off = autostart_switched_off(old)
        if OLD_AUTOSTART and os.path.exists(OLD_AUTOSTART):  # legacy name: never both (two background copies)
            if old is None:
                with open(OLD_AUTOSTART, encoding="utf-8") as f:
                    off = autostart_switched_off(f.read())    # an off switch moves with the name
            os.unlink(OLD_AUTOSTART)
        if off:
            text += "Hidden=true\n"                  # where NFUA Startup's own off switch puts it
        if want and old != text:
            os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
            with open(AUTOSTART, "w", encoding="utf-8") as f:
                f.write(text)
        elif not want and os.path.exists(AUTOSTART):
            os.unlink(AUTOSTART)
    except OSError:
        pass


PC, QA = ("pc",), ("qa",)
VIEW_NAMES = [("xlarge", "Extra large icons"), ("large", "Large icons"), ("medium", "Medium icons"),
              ("small", "Small icons"), ("list", "List"), ("details", "Details")]


class Grip(QWidget):
    """Invisible strip on a window edge that starts a native resize."""

    def __init__(self, win, edges, cursor):
        super().__init__(win)
        self.edges = edges
        self.setCursor(cursor)

    def mousePressEvent(self, e):
        h = self.window().windowHandle()
        if e.button() == Qt.MouseButton.LeftButton and h:
            h.startSystemResize(self.edges)


QUEUE = []         # copy queue feature: jobs waiting for the one before them
JOBS_WINDOW = None


def queue_parallel():
    """The copy window's Queue switch: all copies at once instead of one after another."""
    return CD.parallel() and not CD.use_classic()


def start_waiting(parallel=True):
    """Queue switched to all at once: start every copy that is still waiting."""
    if not parallel or JOBS_WINDOW is None:
        return
    for q in list(QUEUE):
        if not q.job.isRunning() and not q.job.isFinished() and not q.job.cancelled:
            JOBS_WINDOW.started(q.job)
            q.job.start()


def job_link_loc(path):
    """The location a folder link of the copy window stands for: the links carry a plain path
    (or a phone / camera uri, or a folder inside an open zip), while open_window wants a
    location tuple (a bare string there was read as ("/", "h...") -> "h is not accessible")."""
    if isinstance(path, (tuple, list)):
        return tuple(path)
    if DV.is_uri(path):
        root = DV._uri_root(path)
        return ("dev", root, DV.inner_of(root, path))
    if not os.path.isdir(path):
        inside = AR.split_virtual(path)
        if inside:
            return ("zip", inside[0], inside[1])
    return ("dir", path)


def open_job_folder(path):
    """A folder link in the copy window was clicked.  Uses the settings of this process
    (the window that started the first job may be closed by now)."""
    cfg = CFG or next((w.cfg for w in windows), None) or core.load_config()
    return open_window(cfg, job_link_loc(path))


def _sync_jobs_file():
    """Record active file job count beside the lock so restarts never kill an active copy/move."""
    import json
    p = EW.jobs_path()
    n = len(JOBS)
    if n <= 0 or QUITTING[0]:
        try:
            os.unlink(p)
        except OSError:
            pass
        return
    tmp = "%s.%d.tmp" % (p, os.getpid())
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "jobs": n}, f)
        os.replace(tmp, p)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


class JobUI(QObject):
    """Connects one background file job to its progress window and the explorer.

    Deliberately not a child of the window: closing the window must not destroy
    a copy that is still running.  With the copy queue feature, jobs run one after
    another and share one window."""

    def __init__(self, win, job, after=None, pane=None, queued=False):
        super().__init__()
        global JOBS_WINDOW
        self.win, self.job, self.after, self.pane = win, job, after, pane
        self.queued = queued
        job.conflict.connect(self.on_conflict, Qt.ConnectionType.QueuedConnection)
        job.finished_job.connect(self.on_done, Qt.ConnectionType.QueuedConnection)
        JOBS.append(self)
        _sync_jobs_file()
        self.classic = CD.use_classic()       # original plain windows instead of the modern ones
        if queued:
            kind = PN.JobsWindow if self.classic else CD.JobsDialog
            if JOBS_WINDOW is not None and not isinstance(JOBS_WINDOW, kind) and not QUEUE:
                JOBS_WINDOW.deleteLater()      # switched since last time; the old one is idle
                JOBS_WINDOW = None
            if JOBS_WINDOW is None:
                JOBS_WINDOW = kind()
                JOBS_WINDOW.setWindowIcon(icon("folder"))
                if hasattr(JOBS_WINDOW, "openFolder"):
                    # the shared window outlives this job: never tied to this JobUI or its window
                    JOBS_WINDOW.openFolder.connect(open_job_folder)
                if hasattr(JOBS_WINDOW, "parallelChanged"):
                    JOBS_WINDOW.parallelChanged.connect(start_waiting)
            self.dlg = JOBS_WINDOW
            if hasattr(job, "flush_moves"):
                job.flush_moves = CD.flush_moves()     # (the modern copy window sets it too)
            waiting = not queue_parallel() and any(q is not self for q in QUEUE)
            panel = JOBS_WINDOW.add(job, waiting)
            if panel is not None and hasattr(panel, "cancelledWhileWaiting"):
                panel.cancelledWhileWaiting.connect(self.drop_waiting)
            QUEUE.append(self)
            if not waiting:
                job.start()
            QTimer.singleShot(500, self.maybe_show)
            return
        self.dlg = W.ProgressDialog(job) if self.classic else CD.CopyDialog(job)
        self.dlg.setWindowIcon(icon("folder"))
        if hasattr(self.dlg, "openFolder"):
            self.dlg.openFolder.connect(open_job_folder)
        QTimer.singleShot(500, self.maybe_show)
        job.start()

    def maybe_show(self):
        if self.job.isRunning() or (self.queued and self in QUEUE):
            self.dlg.show()

    def drop_waiting(self, _job=None):
        """Cancelled while it waited in the queue: it never started, so it is simply
        forgotten (no other job is started here; the running one carries on)."""
        if self not in QUEUE or self.job.isRunning() or self.job.isFinished():
            return
        QUEUE.remove(self)
        if self in JOBS:
            JOBS.remove(self)
        _sync_jobs_file()
        if self.win in windows and self in self.win.jobs:
            self.win.jobs.remove(self)
        self.deleteLater()
        maybe_quit()

    def on_conflict(self, src, dst):
        parent = self.dlg if self.dlg.isVisible() else (self.win if self.win in windows else None)
        d = W.ConflictDialog(src, dst, parent) if self.classic else CD.ReplaceDialog(src, dst, parent, job=self.job)
        if d.exec():
            self.job.answer(d.choice, d.all.isChecked())
        else:
            self.job.answer("skip", False)

    def on_done(self, created, errors):
        self.job.wait(5000)
        if self.queued:
            JOBS_WINDOW.remove(self.job)
            if self in QUEUE:
                QUEUE.remove(self)
            busy = any(q.job.isRunning() for q in QUEUE)
            nxt = next((q for q in QUEUE if not q.job.isRunning() and not q.job.isFinished()), None)
            if nxt is not None and (not busy or queue_parallel()):
                JOBS_WINDOW.started(nxt.job)
                nxt.job.start()            # (a cancelled one ends at once and reports back)
        else:
            if hasattr(self.dlg, "finish"):
                self.dlg.finish()
            self.dlg.hide()
            self.dlg.deleteLater()
        if self in JOBS:
            JOBS.remove(self)
        _sync_jobs_file()
        if self.win in windows:
            self.win.record_job(self.job)
        if self.win in windows:
            if self.pane in self.win.panes():
                self.win._in(self.pane, self.win.job_finished, self, created, errors)
            else:
                self.win.job_finished(self, created, errors)
        else:
            if self.after:
                self.after()
            for _w, p in all_panes():   # another window may be showing the folder
                p.reload_timer.start(100)
        self.deleteLater()
        maybe_quit()


class Pane(QWidget):
    """One folder view with its own location, history, list and views.  A window has one
    pane per tab, or two when the tab is split; the window's toolbar, address bar and
    status bar always work on the active pane."""

    def __init__(self, win):
        super().__init__()
        cfg = win.cfg
        self.win = win
        self.loc = None
        self.history, self.hindex = [], -1
        self.gen = 0
        self.loading = False
        self.after_load = None
        self.search_thread = None
        self.search_text = ""
        self.view_mode = cfg.get("view", "details")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.mark = QWidget()          # a line on top showing the active side of a split view
        self.mark.setFixedHeight(2)
        self.mark.setAutoFillBackground(True)
        self.mark.hide()
        lay.addWidget(self.mark)
        self.notice = W.NoticeBar()    # yellow bar: an unclean/hibernated NTFS drive
        lay.addWidget(self.notice)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.pc = W.PCView(cfg)
        self.model = W.FileModel(cfg)
        self.details = W.DetailsView(self.model, cfg)
        self.icons = W.IconView(self.model)
        self.icons.setSelectionModel(self.details.selectionModel())
        self.stack.addWidget(self.pc)
        self.stack.addWidget(self.details)
        self.stack.addWidget(self.icons)
        # M-105 #2: Ctrl+I instant local filter bar (current folder only, 0 daemon traffic)
        self.filter_bar = QFrame()
        look.styled(self.filter_bar, "QFrame{background:%(chrome)s;border-top:1px solid %(border)s;}")
        fl = QHBoxLayout(self.filter_bar)
        fl.setContentsMargins(8, 3, 8, 3)
        fl.setSpacing(6)
        fl_lbl = QLabel("Filter:")
        look.styled(fl_lbl, "color:%(dim)s;border:none;background:transparent;")
        fl.addWidget(fl_lbl)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Filter current folder...")
        self.filter_edit.setClearButtonEnabled(True)
        look.styled(self.filter_edit, "QLineEdit{background:%(field)s;color:%(text)s;border:1px solid %(border)s;padding:1px 6px;}")
        self.filter_count = QLabel("")
        look.styled(self.filter_count, "color:%(dim)s;border:none;background:transparent;")
        self.filter_close = QPushButton("×")
        self.filter_close.setFixedSize(20, 20)
        look.styled(self.filter_close, "QPushButton{background:transparent;border:none;color:%(text)s;}QPushButton:hover{background:%(hover)s;}")
        fl.addWidget(self.filter_edit, 1)
        fl.addWidget(self.filter_count)
        fl.addWidget(self.filter_close)
        self.filter_bar.hide()
        lay.addWidget(self.filter_bar)
        self.filter_edit.textChanged.connect(lambda t: self._on_local_filter(t))
        self.filter_close.clicked.connect(self.close_local_filter)
        self.filter_edit.installEventFilter(self)
        self.watcher = QFileSystemWatcher(self)
        self.reload_timer = QTimer(self)
        self.reload_timer.setSingleShot(True)
        self._dirty_reload = False
        self._reload_burst = 0
        self._reload_first = 0.0

    def _on_local_filter(self, text):
        self.model.set_filter(text)
        if text.strip():
            n = len(self.model.rows)
            self.filter_count.setText("%d match%s" % (n, "" if n == 1 else "es"))
        else:
            self.filter_count.setText("")
        self.win._in(self, self.win._selection_changed)

    def open_local_filter(self):
        self.filter_bar.show()
        self.filter_edit.setFocus()
        self.filter_edit.selectAll()

    def close_local_filter(self):
        self.filter_edit.clear()
        self.filter_bar.hide()
        self.win.file_view().setFocus()

    def eventFilter(self, obj, e):
        if obj is self.filter_edit and e.type() == QEvent.Type.KeyPress and e.key() == Qt.Key.Key_Escape:
            self.close_local_filter()
            return True
        return super().eventFilter(obj, e)

    def set_marked(self, shown, active):
        self.mark.setVisible(shown)
        self.mark.setProperty("active_pane", bool(active))
        if not self.mark.property("follows_look"):
            self.mark.setProperty("follows_look", True)
            look.on_restyle(self.mark, _mark_colour)
        else:
            _mark_colour(self.mark)



NTFS_NOTES = {}      # drive key -> Disk Management's --ntfs-state JSON, when it has something to say


def _drives_changed():
    for w in list(windows):
        w._refreshing = False
        w.refresh_drives()


def all_panes():
    for w in list(windows):
        for p in w.panes():
            yield w, p


# ---------------------------------------------------------------- settings
# One place per option, used by the menus and by the outside hook ("SET", hooks.py),
# so a change from outside goes the same way as a click.

def outer_roots(roots):
    """The search roots without the ones inside another (a drive mounted in the home folder):
    each folder is searched once, so no file is listed twice.  Order kept."""
    real = [(r, os.path.realpath(r)) for r in roots]
    out = []
    for r, rp in real:
        if any(rp != op and (rp + os.sep).startswith(op.rstrip(os.sep) + os.sep) for _o, op in real):
            continue
        if any(os.path.realpath(o) == rp for o in out):
            continue
        out.append(r)
    return out


def set_option(cfg, key, value):
    """show_hidden / show_ext / folder_previews: every window and pane follows."""
    cfg[key] = bool(value)
    core.save_config(cfg)
    for w, p in all_panes():
        w._in(p, w._resort_keep_selection)


def set_folders_first(cfg, value):
    """Folders on top even when sorting descending (every window and pane)."""
    cfg["folders_first"] = bool(value)
    core.save_config(cfg)
    for w, p in all_panes():
        w._in(p, w._resort_keep_selection)


def set_default_view(cfg, mode):
    """The view of every folder that has no choice of its own."""
    cfg["view"] = mode
    core.save_config(cfg)
    for w, p in all_panes():
        if p.loc is not None and p.loc[0] != "pc" and not w._in(p, w._folder_settings).get("view"):
            w._in(p, w.set_view, mode, False)


def set_default_sort(cfg, col, desc):
    """The sort order of every folder that has no choice of its own."""
    cfg["sort"] = [min(col, 3), int(desc)]
    core.save_config(cfg)
    order = Qt.SortOrder.DescendingOrder if desc else Qt.SortOrder.AscendingOrder
    for w, p in all_panes():
        if p.loc is None or p.loc[0] == "pc" or w._in(p, w._folder_settings).get("sort"):
            continue
        h = p.details.header()
        h.blockSignals(True)               # not a choice for this one folder
        h.setSortIndicator(min(col, 3), order)
        h.blockSignals(False)
        h.viewport().update()
        p.model.sort(min(col, 3), order)


def set_folder_icons(cfg, name):
    """Classic / esports folder icons: every open window repaints with the other set at once
    (the Desktop follows the saved file)."""
    cfg["folder_icons"] = name
    core.save_config(cfg)
    if core.set_folder_icons(name):
        repaint_icons()


def repaint_icons():
    for w in list(windows) + list(SPARE):
        w.nav.viewport().update()
        w.setWindowIcon(icon(w.loc_icon(w.loc))) if w.loc else None
        for p in w.panes():
            p.model.icons_changed()           # folder pictures were drawn on the old set
            p.details.viewport().update()
            p.icons.viewport().update()
            p.pc.canvas.update()
        w._update_chrome()


def set_nav_visible(cfg, value):
    cfg["nav_visible"] = bool(value)
    core.save_config(cfg)
    for w in list(windows) + list(SPARE):
        w.nav.setVisible(cfg["nav_visible"])


def apply_settings(cfg, changes):
    """Checked values (hooks.parse / nfua_common.cli) from outside: apply to the running windows and save."""
    for key, value in changes.items():
        if key in ("show_hidden", "show_ext", "folder_previews"):
            set_option(cfg, key, value)
            for w in list(windows):
                w._selection_changed()
        elif key == "folders_first":
            set_folders_first(cfg, value)
        elif key == "view":
            set_default_view(cfg, value)
        elif key == "sort":
            set_default_sort(cfg, int(value[0]), bool(value[1]))
        elif key == "nav_visible":
            set_nav_visible(cfg, value)
        elif key == "folder_icons":
            set_folder_icons(cfg, value)
        elif key == "pins":
            if isinstance(cfg.get("pins"), list):
                cfg["pins"][:] = value       # the windows hold this very list
            else:
                cfg["pins"] = list(value)
            pins_changed(cfg)
        elif key in HK.KEYS:               # read where they are used: nothing to refresh
            cfg[key] = value
            core.save_config(cfg)
    if OPTIONS[0] is not None:
        OPTIONS[0].refresh()


def trash_full_changed():
    """The network shares' part of the Recycle Bin changed (found on a worker thread): every
    navigation pane redraws its Recycle Bin row."""
    for w in list(windows):
        if w.feat("recycle_bin"):
            w.nav_rebuild()


def pins_changed(cfg):
    """Quick access changed: save, and every navigation pane and open Quick access page follows."""
    core.save_config(cfg)
    for w in list(windows):
        w.nav_rebuild()
    for w, p in all_panes():
        if p.loc == QA:
            w._in(p, w.navigate, QA, False)


def refresh_formats():
    """The regional format changed: every number and date on screen is drawn again."""
    for w, p in all_panes():
        if p.model.rows:
            p.model.dataChanged.emit(p.model.index(0, 0), p.model.index(len(p.model.rows) - 1, p.model.columnCount() - 1))
        w._in(p, w._selection_changed)
    for w in list(windows):
        w.pc.canvas.update()
        if getattr(w, "info", None) is not None and w.info.isVisible():
            w._update_info()


def _shown(text):
    """A path or title for the status: a name that is not valid UTF-8 must not break the JSON
    on its way through a terminal (the socket itself carries any name unchanged)."""
    return text.encode("utf-8", "replace").decode("utf-8") if isinstance(text, str) else text


# ---------------------------------------------------------------- Folder Options
# One dialog per process, from View > Options or from outside ("run.py --options TAB",
# README "Folder Options").  Its settings go through apply_settings like any other change.

def clear_history(cfg):
    """Folder Options > General > Clear: the address bar's list of folders typed or visited."""
    cfg["address_history"] = []
    core.save_config(cfg)


def reset_all_folder_views(cfg):
    """Folder Options > View > Reset Folders: forget every folder's own view and sort order."""
    cfg["folders"] = {}
    core.save_config(cfg)
    for w, p in all_panes():
        if p.loc is not None and p.loc[0] != "pc":
            w._in(p, w._apply_folder_settings)
            w._in(p, w.navigate, p.loc, False)


def letters_command(cfg, verb, arg):
    """PROPS:LETTERS -> "OK LETTERS <json>"; PROPS:LETTER\t<target>\t<letter|none> -> "OK LETTER
    <json of the drive>" or "ERR <reason>".  A change is saved and every window redraws its drives."""
    import json
    if verb == "PROPS:LETTERS":
        return "OK LETTERS " + json.dumps(core.letter_table(cfg), ensure_ascii=False)
    target, _, letter = arg.partition("\t")
    try:
        letter = core.parse_letter(letter)
    except ValueError as ex:
        return "ERR " + str(ex)
    entry, err = core.set_drive_letter(cfg, target, letter)
    if err:
        return "ERR " + err
    core.save_config(cfg)
    for w in list(windows) + list(SPARE):
        w._refreshing = False
        w.refresh_drives()
    return "OK LETTER " + json.dumps(entry, ensure_ascii=False)


def show_options(cfg, tab="general", window=None):
    """Open Folder Options on `tab`, or bring the open one forward on that tab.
    `window`: the Explorer window it was opened from (gives "Apply to Folders" its folder)."""
    d = OPTIONS[0]
    if d is None:
        def to_folders():
            if window is not None and window in windows:
                window.apply_to_all_folders()
        d = OPT.OptionsDialog(cfg, tab, apply=lambda changes: apply_settings(cfg, changes),
                              clear_history=lambda: clear_history(cfg),
                              reset_folders=lambda: reset_all_folder_views(cfg),
                              apply_to_folders=to_folders if window is not None else None)
        d.setWindowIcon(icon("folder"))
        d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        OPTIONS[0] = d

        def gone(*_):
            if OPTIONS[0] is d:
                OPTIONS[0] = None
                QTimer.singleShot(0, maybe_quit)
        d.finished.connect(gone)
        d.destroyed.connect(gone)
        if window is not None and window.isVisible():
            g = window.frameGeometry()
            d.move(g.center() - d.rect().center())
        d.show()
    else:
        d.show_tab(tab)
        d.showNormal()
    d.raise_()
    d.activateWindow()
    return d


def hook_state():
    """The part of "run.py --status" that is not settings, while this process runs.  Reads only."""
    wins = []
    for w in list(windows):
        loc = w.loc or (None,)
        sel = w.selected_paths()
        wins.append({"id": int(w.winId()), "title": _shown(w.windowTitle()), "location": loc[0],
                     "path": _shown(loc[1]) if loc[0] in ("dir", "search") else
                     _shown(DV.folder_uri(loc)) if loc[0] == "dev" else None,
                     "view": w.view_mode, "tabs": len(w.tabs), "visible": w.isVisible(),
                     "active": w.isActiveWindow(), "selection_count": len(sel),
                     "selection": [_shown(p) for p in sel[:500]]})
    jobs = []
    for ui in list(JOBS):
        j = ui.job
        src = list(getattr(j, "sources", None) or [])
        jobs.append({"mode": getattr(j, "mode", None), "dest": _shown(getattr(j, "dest", None)),
                     "sources": len(src), "first_source": _shown(src[0]) if src else None,
                     "running": bool(j.isRunning())})
    out = {"windows": wins, "jobs": jobs,
           "copy_window": HK.settings_of(CD._prefs(), HK.COPY_KEYS),
           "config": str(core.CFG_PATH), "socket": SERVER_NAME,
           "options_dialog": OPTIONS[0].tab() if OPTIONS[0] is not None else None}
    out.update(EW.theme_status())
    return out


def _hook_paths(arg):
    paths = [p for p in arg.split("\x1f") if p]
    if not paths:
        raise ValueError("no paths given")
    for p in paths:
        if not os.path.isabs(p) or not os.path.lexists(p):
            raise ValueError("not found: " + p)
        if HK.fenced_out(p):
            raise ValueError("outside the test fence: " + p)
    return paths


def hook_clip(arg, cut):
    """Outside "copy" / "cut": the given paths go to the clipboard as if chosen in a window."""
    paths = _hook_paths(arg)
    if windows:
        windows[-1].set_clipboard(paths, cut)
    else:
        QApplication.clipboard().setMimeData(clip_mime(paths, cut))
    return len(paths)


def hook_paste(dest):
    """Outside "paste": what is on the clipboard goes into `dest` as a normal file job."""
    if not dest or not os.path.isabs(dest) or not os.path.isdir(dest):
        raise ValueError("not a folder: " + dest)
    paths, _cut = ExplorerWindow.clipboard_files()
    paths = [p for p in paths if os.path.lexists(p)]
    if not paths:
        raise ValueError("the clipboard holds no files")
    for p in paths + [dest]:
        if HK.fenced_out(p):
            raise ValueError("outside the test fence: " + p)
    dest = dest.rstrip("/") or "/"
    w, done = _hook_host(dest)
    w.paste(dest, done)
    return len(paths)


def _hook_host(folder):
    """(window that will own a job started from outside, callback for when it is over).
    A window showing `folder` if there is one, else any; with none open, a hidden one."""
    w = next((w for w, p in all_panes() if p.loc == ("dir", folder)), None) or (windows[-1] if windows else None)
    if w is not None:
        return w, None
    w = ExplorerWindow(CFG, ("dir", folder))
    w.drive_timer.stop()
    PROPS_HOSTS.append(w)

    def done(host=w):
        if host in PROPS_HOSTS:
            PROPS_HOSTS.remove(host)
        host.deleteLater()
        maybe_quit()
    return w, done


def hook_extract(arg):
    """Outside "extract": ARCHIVE [DEST].  Without DEST into <folder of the archive>/<its name>."""
    parts = [p for p in arg.split("\x1f") if p]
    if not parts or len(parts) > 2:
        raise ValueError("needs ARCHIVE [DEST]")
    src, dest = parts[0], (parts[1].rstrip("/") or "/") if len(parts) == 2 else None
    if not os.path.isabs(src) or not os.path.isfile(src):
        raise ValueError("not a file: " + src)
    if dest is not None and (not os.path.isabs(dest) or os.path.lexists(dest) and not os.path.isdir(dest)):
        raise ValueError("not a folder: " + dest)
    for p in (src, dest):
        if p and HK.fenced_out(p):
            raise ValueError("outside the test fence: " + p)
    if not AR.is_native(src) and not (XT.is_archive(os.path.basename(src)) and XT.SEVENZIP):
        raise ValueError("not an archive this Explorer can extract: " + src)
    w, done = _hook_host(os.path.dirname(src))
    if AR.is_native(src):
        w.extract_native([src], dest or os.path.dirname(src), "exact" if dest else "folder", done=done)
    else:
        ui = w.run_archive("extract", [src], dest or os.path.dirname(src), "exact" if dest else "folder")
        ui.after = done
    return 1


def hook_compress(arg):
    """Outside "compress": OUT.zip PATH...  OUT must not exist yet."""
    parts = [p for p in arg.split("\x1f") if p]
    if len(parts) < 2:
        raise ValueError("needs OUT.zip PATH...")
    out, paths = parts[0], [p.rstrip("/") or "/" for p in parts[1:]]
    if not os.path.isabs(out) or not out.lower().endswith(".zip") or not os.path.isdir(os.path.dirname(out)):
        raise ValueError("the archive must be a .zip in an existing folder: " + out)
    if os.path.lexists(out):
        raise ValueError("already there: " + out)
    for p in paths:
        if not os.path.isabs(p) or not os.path.lexists(p):
            raise ValueError("not found: " + p)
    for p in paths + [out]:
        if HK.fenced_out(p):
            raise ValueError("outside the test fence: " + p)
    w, done = _hook_host(os.path.dirname(out))
    w.run_job("zip", paths, out, done)
    return len(paths)


def clip_mime(paths, cut):
    return DV.mime_with(QMimeData(), paths, cut)          # local paths and phone / camera uris


def _mark_colour(mark):
    """The line over a pane of a split window: accent on the active pane."""
    pal = mark.palette()
    pal.setColor(QPalette.ColorRole.Window, K.accent if mark.property("active_pane") else K.pane_mark_idle)
    mark.setPalette(pal)


def _fill_frame(w):
    pal = w.palette()
    pal.setColor(QPalette.ColorRole.Window, K.window_frame)
    w.setPalette(pal)


class ExplorerWindow(FeatureMixin, QWidget):
    def __init__(self, cfg, loc=PC, select=None):
        super().__init__()
        self.cfg = cfg
        self.native = bool(cfg.get("native_frame"))
        if not self.native:
            self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint |
                                Qt.WindowType.WindowMinMaxButtonsHint | Qt.WindowType.WindowSystemMenuHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.feat = lambda key: F.on(cfg, key)
        self.tabs = []                 # [{"page": QSplitter, "panes": [Pane, ...]}]
        self.closed_tabs = []          # M-105 #5: stack of closed tab pane location lists
        self.pane = self.active = None
        self.jobs = []
        cache = cfg.get("drive_cache") or [[], []]
        self.local, self.network = cache[0], cache[1]
        self._drive_sig = None
        self._refreshing = False

        self._build()
        self._build_features()
        self._shortcuts()
        self.track = qws.NormalTracker(self)      # the un-maximized place, also under xfwm4
        self.place_window()
        self.nav_rebuild()
        self.new_tab(loc, select=select, switch=True)
        self.refresh_drives()
        self.drive_timer = QTimer(self)
        self.drive_timer.timeout.connect(self.refresh_drives)
        self.drive_timer.start(10000)
        QApplication.instance().installEventFilter(self)
        QApplication.clipboard().dataChanged.connect(self._clipboard_changed)

    # ------------------------------------------------------------------ UI
    def _build(self):
        cfg = self.cfg
        look.on_restyle(self, _fill_frame)          # the 1 px frame around a window without a title bar
        self.setAutoFillBackground(True)
        self.outer = QVBoxLayout(self)
        self.outer.setSpacing(0)

        self.header = W.Header(self.native)
        self.header.tabClicked.connect(self.tab_menu)
        self.header.qatClicked.connect(self._qat)
        self.outer.addWidget(self.header)

        bar = W.ChromeBar()
        bar.setFixedHeight(37)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(5, 0, 12, 0)
        bl.setSpacing(0)
        self.b_back = W.NavButton("back", 29, "Back (Alt + Left Arrow)")
        self.b_fwd = W.NavButton("fwd", 29, "Forward (Alt + Right Arrow)")
        self.b_recent = W.NavButton("recent", 16, "Recent locations")
        self.b_up = W.NavButton("up", 25, "Up one level (Alt + Up Arrow)")
        self.b_back.clicked.connect(self.go_back)
        self.b_fwd.clicked.connect(self.go_forward)
        self.b_up.clicked.connect(self.go_up)
        self.b_recent.clicked.connect(self._recent_menu)
        for b in (self.b_back, self.b_fwd, self.b_recent, self.b_up):
            bl.addWidget(b)
        bl.addSpacing(1)
        self.addr = W.AddressBar()
        self.addr.navigate.connect(self.navigate)
        self.addr.typed.connect(self.go_typed)
        self.addr.refresh.connect(self.refresh)
        self.addr.historyMenu.connect(self._address_history_menu)
        self.addr.crumbMenu.connect(self._crumb_menu)
        self.addr.dropped.connect(lambda paths, dest: self.drop_files(paths, dest))
        bl.addWidget(self.addr, 4)
        bl.addSpacing(12)
        self.search = W.SearchBox()
        self.search.setMinimumWidth(120)
        self.search.setMaximumWidth(330)
        self.search.textChanged.connect(lambda _t: self.filter_timer.start(450 if self._live_search() else 180))
        self.search.returnPressed.connect(self.do_search)
        bl.addWidget(self.search, 1)
        self.outer.addWidget(bar)
        self.filter_timer = QTimer(self)
        self.filter_timer.setSingleShot(True)
        self.filter_timer.timeout.connect(self._apply_filter)

        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(3)
        self.split.setChildrenCollapsible(False)
        self.nav = W.NavPane(cfg)
        self.nav.activated_loc.connect(self._nav_clicked)
        self.nav.contextRequested.connect(self._nav_context)
        self.nav.dropped.connect(self.drop_files)
        self.nav.pinDropped.connect(self.pin_at)
        self.nav.unpinRequested.connect(self.unpin)
        self.content = QWidget()
        cl = QVBoxLayout(self.content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        self.tabbar = W.TabStrip()
        self.tabbar.currentChanged.connect(self._tab_switched)
        self.tabbar.tabCloseRequested.connect(lambda i: self.close_tab(i))
        self.tabbar.tabMoved.connect(self._tab_moved)
        self.tabbar.newRequested.connect(lambda: self.new_tab(self.loc if self.loc[0] != "search" else PC,
                                                              switch=True))
        self.tabbar.dropped.connect(self._drop_on_tab)
        self.tabbar.hide()
        cl.addWidget(self.tabbar)
        self.tabs_stack = QStackedWidget()
        cl.addWidget(self.tabs_stack, 1)
        self.split.addWidget(self.nav)
        self.split.addWidget(self.content)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([int(cfg.get("nav_width", 200)), 800])
        self.nav.setVisible(bool(cfg.get("nav_visible", True)))
        self.outer.addWidget(self.split, 1)

        self.status = W.StatusBar()
        self.status.viewRequested.connect(self.set_view)
        self.outer.addWidget(self.status)

        self.grips = []
        if not self.native:
            E, C = Qt.Edge, Qt.CursorShape
            for edges, cur in ((E.LeftEdge, C.SizeHorCursor), (E.RightEdge, C.SizeHorCursor),
                               (E.TopEdge, C.SizeVerCursor), (E.BottomEdge, C.SizeVerCursor),
                               (E.TopEdge | E.LeftEdge, C.SizeFDiagCursor),
                               (E.BottomEdge | E.RightEdge, C.SizeFDiagCursor),
                               (E.TopEdge | E.RightEdge, C.SizeBDiagCursor),
                               (E.BottomEdge | E.LeftEdge, C.SizeBDiagCursor)):
                self.grips.append(Grip(self, edges, cur))
        self._frame_changed()

    def _frame_changed(self):
        full = self.native or self.isMaximized() or self.isFullScreen()
        m = 0 if full else 1
        self.outer.setContentsMargins(m, m, m, m)
        w, h, t, c = self.width(), self.height(), 4, 9
        E = Qt.Edge
        for g in self.grips:
            g.setVisible(not full)
            e = g.edges
            if e == E.LeftEdge:
                g.setGeometry(0, c, t, h - 2 * c)
            elif e == E.RightEdge:
                g.setGeometry(w - t, c, t, h - 2 * c)
            elif e == E.TopEdge:
                g.setGeometry(c, 0, w - 2 * c, t)
            elif e == E.BottomEdge:
                g.setGeometry(c, h - t, w - 2 * c, t)
            elif e == (E.TopEdge | E.LeftEdge):
                g.setGeometry(0, 0, c, c)
            elif e == (E.BottomEdge | E.RightEdge):
                g.setGeometry(w - c, h - c, c, c)
            elif e == (E.TopEdge | E.RightEdge):
                g.setGeometry(w - c, 0, c, c)
            else:
                g.setGeometry(0, h - c, c, c)
            g.raise_()
        if full:
            self.clearMask()
            return
        r = min(int(look.frames_settings().get("corner_radius") or 0),
                self.header.title_h or 27, w // 2, h // 2)
        if r > 0 and w > 0 and h > 0:
            path = QPainterPath()
            path.addRoundedRect(QRectF(0, 0, w, h), r, r)
            bottom = QPainterPath()
            bottom.addRect(QRectF(0, r, w, h - r))
            path = path.united(bottom)
            self.setMask(QRegion(path.toFillPolygon().toPolygon()))
        else:
            self.clearMask()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._frame_changed()

    def changeEvent(self, e):
        if e.type() == QEvent.Type.WindowStateChange:
            self._frame_changed()
        if e.type() in (QEvent.Type.ActivationChange, QEvent.Type.WindowStateChange):
            self.header.update()
            self._flush_dirty_reloads()
        super().changeEvent(e)

    def _flush_dirty_reloads(self):
        if not self.tabs or self.isMinimized() or core.is_fullscreen_active():
            return
        cur_page = self.tabs_stack.currentWidget()
        for t in self.tabs:
            if t["page"] is cur_page:
                for p in t["panes"]:
                    if getattr(p, "_dirty_reload", False):
                        p._dirty_reload = False
                        p.reload_timer.start(80)

    def _on_dir_changed(self, p):
        tab = self.tab_of(p)
        hidden_tab = tab is not None and self.tabs_stack.currentWidget() is not tab["page"]
        if hidden_tab or self.isMinimized() or core.is_fullscreen_active():
            p._dirty_reload = True
            return
        import time as _t
        now = _t.monotonic()
        if not p.reload_timer.isActive():
            p._reload_first = now
            p._reload_burst = 1
            delay = 350
        else:
            p._reload_burst += 1
            delay = 50 if now - p._reload_first >= 2.5 else (350 if p._reload_burst <= 2 else 800)
        p.reload_timer.start(delay)

    def toggle_maximize(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    # --------------------------------------------------- panes and tabs
    def panes(self):
        return [p for t in self.tabs for p in t["panes"]]

    def tab_of(self, pane):
        return next((t for t in self.tabs if pane in t["panes"]), None)

    def _in(self, pane, fn, *args, **kw):
        """Run fn with `pane` as the pane the window's methods work on.  Used for
        results that arrive for a pane that is not the active one."""
        if pane is None or pane not in self.panes():
            return None
        old = self.pane
        self.pane = pane
        try:
            return fn(*args, **kw)
        finally:
            if old is not None and old in self.panes():
                self.pane = old
            else:
                self.pane = self.active

    def _make_pane(self):
        p = Pane(self)
        on = lambda fn: (lambda *a: self._in(p, fn, *a))
        c = p.pc.canvas
        c.opened.connect(on(self.open_drive))
        c.selectionChanged.connect(on(self._selection_changed))
        c.contextRequested.connect(on(self._pc_context))
        c.backgroundKey.connect(lambda e: self._in(p, self._view_key, e))
        p.model.renameRequested.connect(on(self.rename_entry))
        p.model.dropped.connect(lambda paths, dest: self._in(
            p, lambda: self.drop_files(paths, dest) if dest else self.pin_at(paths)))
        for v in (p.details, p.icons):
            v.key_handler = lambda e: bool(self._in(p, self._view_key, e))
            v.doubleClicked.connect(lambda idx: self._in(p, lambda: self.open_entry(p.model.entry(idx))))
            v.customContextMenuRequested.connect(lambda pos, v=v: self._in(p, self._view_context, v, pos))
            v.installEventFilter(self)
            v.viewport().installEventFilter(self)
        c.installEventFilter(self)
        p.details.selectionModel().selectionChanged.connect(on(self._selection_changed))
        p.details.header().sortIndicatorChanged.connect(on(self._sort_changed))
        p.watcher.directoryChanged.connect(lambda _p, p=p: self._on_dir_changed(p))
        p.reload_timer.timeout.connect(on(self._auto_reload))
        self._setup_pane_features(p)
        return p

    def new_tab(self, loc=PC, select=None, switch=True, panes=None):
        """Open a tab at loc (or with the given locations for a split tab)."""
        if self.tabs and not self.feat("tabs"):
            switch = True
            self.navigate(loc, select=select)
            return
        page = QSplitter(Qt.Orientation.Horizontal)
        page.setHandleWidth(3)
        page.setChildrenCollapsible(False)
        tab = {"page": page, "panes": []}
        self.tabs.append(tab)
        self.tabs_stack.addWidget(page)
        locs = panes or [loc]
        for i, l in enumerate(locs[:2]):
            p = self._make_pane()
            tab["panes"].append(p)
            page.addWidget(p)
            prev = self.pane
            self.pane = p
            self.set_view(p.view_mode, save=False)
            self.navigate(l, select=select if i == 0 else None)
            self.pane = prev if prev is not None else p
        self.tabbar.blockSignals(True)
        self.tabbar.addTab("")
        self.tabbar.blockSignals(False)
        self._tab_titles()
        if switch or self.active is None:
            self.switch_tab(len(self.tabs) - 1)
        self._tabbar_visibility()
        return tab

    def switch_tab(self, i):
        if not 0 <= i < len(self.tabs):
            return
        tab = self.tabs[i]
        self.tabs_stack.setCurrentWidget(tab["page"])
        if self.tabbar.currentIndex() != i:
            self.tabbar.blockSignals(True)
            self.tabbar.setCurrentIndex(i)
            self.tabbar.blockSignals(False)
        self._activate(tab.get("active") or tab["panes"][0], force=True)
        self._flush_dirty_reloads()

    def _tab_switched(self, i):
        self.switch_tab(i)

    def _tab_moved(self, a, b):
        self.tabs.insert(b, self.tabs.pop(a))

    def close_tab(self, i=None):
        if i is None:
            i = self.tabs.index(self.tab_of(self.active))
        if len(self.tabs) <= 1:
            self.close()
            return
        tab = self.tabs.pop(i)
        locs = [p.loc for p in tab["panes"] if p.loc]
        if locs:
            self.closed_tabs.append(locs)
            if len(self.closed_tabs) > 25:
                del self.closed_tabs[0]
        for p in tab["panes"]:
            self._in(p, self._stop_search)
            p.model.cancel_pending()
            p.model.clear_thumbs()
            p.gen += 1
        self.tabbar.blockSignals(True)
        self.tabbar.removeTab(i)
        self.tabbar.blockSignals(False)
        self.tabs_stack.removeWidget(tab["page"])
        tab["page"].deleteLater()
        if self.active in tab["panes"]:
            self.pane = self.active = None
        self.switch_tab(min(i, len(self.tabs) - 1) if self.active is None else
                        self.tabs.index(self.tab_of(self.active)))
        self._tabbar_visibility()

    def reopen_closed_tab(self):
        """Ctrl+Shift+T: restore most recently closed tab."""
        if not self.closed_tabs or not self.feat("tabs"):
            return None
        locs = self.closed_tabs.pop()
        return self.new_tab(panes=locs, switch=True)

    def _drop_on_tab(self, paths, tab_idx):
        if not 0 <= tab_idx < len(self.tabs):
            return
        p = self.tabs[tab_idx].get("active") or self.tabs[tab_idx]["panes"][0]
        if p.loc and p.loc[0] == "dir":
            self.drop_files(paths, p.loc[1])

    def open_local_filter(self):
        if self.pane and hasattr(self.pane, "open_local_filter") and self.loc[0] != "pc":
            self.pane.open_local_filter()

    def quick_look(self):
        if self.loc[0] == "pc":
            return
        sel = self.selected_paths()
        all_paths = [e.path for e in self.model.rows if os.path.exists(e.path)]
        if not sel:
            if not all_paths:
                return
            sel = [all_paths[0]]
        target = sel[0]
        paths = all_paths if target in all_paths else sel
        idx = paths.index(target) if target in paths else 0
        dlg = PN.QuickLookDialog(paths, idx, on_open=lambda p: self.open_entry(core.make_entry(p)), parent=self)
        dlg.exec()

    def _tabbar_visibility(self):
        self.tabbar.setVisible(self.feat("tabs") and len(self.tabs) > 1)

    def _tab_titles(self):
        for i, t in enumerate(self.tabs):
            p = t.get("active") or t["panes"][0]
            if p.loc is None:
                continue
            title = self.loc_title(p.loc)
            if len(t["panes"]) > 1:
                other = next(x for x in t["panes"] if x is not p)
                if other.loc is not None:
                    title += " | " + self.loc_title(other.loc)
            self.tabbar.setTabText(i, title.replace("&", "&&"))      # a folder name, never a mnemonic
            self.tabbar.setTabIcon(i, icon(self.loc_icon(p.loc)))
            self.tabbar.setTabToolTip(i, p.loc[1] if p.loc[0] == "dir" else title)

    def _activate(self, pane, force=False):
        if pane is None or pane not in self.panes():
            return
        if pane is self.active and not force:
            self.pane = pane
            return
        self.active = self.pane = pane
        tab = self.tab_of(pane)
        tab["active"] = pane
        split = len(tab["panes"]) > 1
        for p in tab["panes"]:
            p.set_marked(split, p is pane)
        self.search.blockSignals(True)
        self.search.setText(pane.search_text)
        self.search.blockSignals(False)
        if pane.loc is not None:
            self._update_chrome()
            self.nav.select_loc(pane.loc)
            self._selection_changed()
        self._tab_titles()

    def toggle_split(self):
        tab = self.tab_of(self.active)
        if tab is None:
            return
        if len(tab["panes"]) > 1:
            other = next(p for p in tab["panes"] if p is not self.active)
            self._close_pane(tab, other)
            return
        p = self._make_pane()
        tab["panes"].append(p)
        tab["page"].addWidget(p)
        tab["page"].setSizes([1000, 1000])
        loc = self.loc if self.loc[0] != "search" else PC
        prev = self.active
        self.pane = p
        self.set_view(p.view_mode, save=False)
        self.navigate(loc)
        self.pane = prev
        self._activate(p, force=True)

    def _close_pane(self, tab, pane):
        self._in(pane, self._stop_search)
        pane.model.cancel_pending()
        pane.model.clear_thumbs()
        pane.gen += 1
        tab["panes"].remove(pane)
        pane.setParent(None)
        pane.deleteLater()
        self._activate(tab["panes"][0], force=True)

    def other_pane(self):
        tab = self.tab_of(self.active)
        if tab and len(tab["panes"]) > 1:
            return next(p for p in tab["panes"] if p is not self.active)
        return None

    def to_other_pane(self, mode):
        other = self.other_pane()
        paths = self.selected_paths()
        if other is None or not paths or not other.loc or other.loc[0] != "dir":
            return
        self.run_job(mode, paths, other.loc[1])

    def session_state(self):
        tabs = []
        for t in self.tabs:
            locs = [list(p.loc) for p in t["panes"] if p.loc and p.loc[0] in ("dir", "pc", "qa", "trash",
                                                                               "recent")]
            if locs:
                act = t.get("active")
                tabs.append({"panes": locs, "active": t["panes"].index(act) if act in t["panes"] else 0})
        cur = self.tab_of(self.active)
        return {"tabs": tabs, "current": self.tabs.index(cur) if cur in self.tabs else 0}

    def restore_session(self, data):
        """Replace this window's single start tab by the tabs of a saved session."""
        try:
            tabs = [t for t in data.get("tabs", []) if t.get("panes")]
        except AttributeError:
            return
        good = []
        for t in tabs:
            locs = []
            for l in t["panes"][:2]:
                l = tuple(l)
                if l[0] == "dir" and not os.path.isdir(l[1]):
                    continue
                locs.append(l)
            if locs:
                good.append((locs, int(t.get("active", 0))))
        if not good:
            return
        if not self.feat("tabs"):
            locs, act = good[0]
            self.navigate(locs[0])
            if self.feat("split") and len(locs) > 1:
                self.toggle_split()
                self.navigate(locs[1])
                if act == 0:
                    self._activate(self.tabs[0]["panes"][0])
            return
        first = self.tabs[0]
        for locs, act in good:
            tab = self.new_tab(locs[0], switch=False, panes=locs if self.feat("split") else locs[:1])
            tab["active"] = tab["panes"][min(act, len(tab["panes"]) - 1)]
        self.close_tab(self.tabs.index(first))
        cur = data.get("current", 0) if isinstance(data.get("current", 0), int) else 0
        self.switch_tab(min(cur, len(self.tabs) - 1))

    def place_window(self):
        """Where a window comes up: the first one at the remembered place (nfua_common
        qt.winstate: a place that is on no screen any more comes back inside the nearest one),
        the next ones a step down and right of the last."""
        if not windows and qws.restore(self, self.cfg.get("geometry"), maximize=False):
            g = winstate.parse(self.cfg.get("geometry"))
            self.track.set((self.x(), self.y(), g["w"], g["h"]))    # for a window that opens maximized
            return
        self.resize(1010, 640)
        if windows:
            self.move(windows[-1].pos() + QPoint(26, 26))

    def closeEvent(self, e):
        if getattr(self, "spare", False):        # a fast-start window that was never shown
            for p in self.panes():
                p.gen += 1
            self.drive_timer.stop()
            QApplication.instance().removeEventFilter(self)
            super().closeEvent(e)
            return
        if self.feat("session"):
            self.cfg["session"] = self.session_state()
        if self.info is not None and self.info.isVisible():
            self.cfg["info_width"] = self.info.width()
        if self.terminal is not None:
            if self.terminal.isVisible():
                self.cfg["terminal_height"] = self.terminal.height()
            self.terminal.stop()
        for p in self.panes():
            self._in(p, self._stop_search)
            p.model.cancel_pending()
            p.model.clear_thumbs()
            p.gen += 1                     # late results from worker threads are ignored
        g = qws.save(self, self.track)             # the normal place, also of a maximized window
        self.cfg["geometry"] = winstate.to_list(g)     # the file keeps its two keys
        self.cfg["maximized"] = g["max"]
        if self.nav.isVisible():
            self.cfg["nav_width"] = self.split.sizes()[0]
        core.save_config(self.cfg)
        self.drive_timer.stop()
        QApplication.instance().removeEventFilter(self)
        if self in windows:
            windows.remove(self)
        super().closeEvent(e)
        QTimer.singleShot(0, maybe_quit)

    def _pane_at(self, w):
        while w is not None:
            if isinstance(w, Pane):
                return w if w.win is self else None
            w = w.parentWidget()
        return None

    def _autoscroll_area(self, obj):
        """The file view, navigation tree or This PC page that obj belongs to (else None)."""
        w = obj
        while w is not None and w is not self:
            if isinstance(w, (W.DetailsView, W.IconView, W.NavPane, W.PCView)):
                return w
            w = w.parentWidget()
        return None

    def eventFilter(self, obj, e):
        try:
            et = e.type()
            if et == QEvent.Type.Wheel and self.feat("zoom") and isinstance(obj, QWidget) and \
                    e.modifiers() & Qt.KeyboardModifier.ControlModifier and obj.window() is self:
                pane = self._pane_at(obj)
                if pane is not None:
                    dy = e.angleDelta().y()
                    if dy:
                        self._in(pane, self.zoom_step, 1 if dy > 0 else -1)
                    return True
            if et == QEvent.Type.MouseButtonPress and getattr(self, "selection_mode", False) and \
                    isinstance(obj, QWidget) and obj.window() is self:
                pane = self._pane_at(obj)
                if pane is not None and obj in (pane.details.viewport(), pane.icons.viewport()):
                    if pane is not self.active:
                        self._activate(pane)
                    if self.selection_click(obj.parentWidget(), e):
                        return True
            if et in (QEvent.Type.MouseButtonPress, QEvent.Type.FocusIn) and isinstance(obj, QWidget) \
                    and self.tabs and obj.window() is self:
                pane = self._pane_at(obj)
                if pane is not None and pane is not self.active:
                    self._activate(pane)
                if et == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.MiddleButton \
                        and pane is not None and self.feat("tabs"):
                    view = obj.parentWidget() if obj in (pane.details.viewport(), pane.icons.viewport()) else None
                    if view is not None:
                        ent = pane.model.entry(view.indexAt(e.position().toPoint()))
                        if ent is not None and ent.is_dir:
                            self.new_tab(("dir", ent.path), switch=False)
                            return True
            if et == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.MiddleButton \
                    and isinstance(obj, QWidget) and obj.window() is self and self.cfg.get("autoscroll", True):
                area = self._autoscroll_area(obj)        # (a folder with Tabs on was taken above)
                if area is not None and W.autoscroller().start(area, e.globalPosition().toPoint()):
                    return True
            if (et == QEvent.Type.MouseButtonDblClick and e.button() == Qt.MouseButton.LeftButton
                    and e.modifiers() == Qt.KeyboardModifier.NoModifier
                    and self.cfg.get("double_click_up", True)
                    and isinstance(obj, QWidget) and obj.window() is self):
                pane = self._pane_at(obj)
                if pane is not None and obj in (pane.details.viewport(), pane.icons.viewport()):
                    view = obj.parentWidget()
                    pos = e.position().toPoint()
                    loc = pane.loc
                    if (loc and loc[0] != "pc" and loc != ("net",)
                            and view.state() != QAbstractItemView.State.EditingState
                            and obj.childAt(pos) is None
                            and not view.indexAt(pos).isValid()):
                        self._in(pane, self.go_up)
                        return True
            if e.type() == QEvent.Type.MouseButtonPress and isinstance(obj, QWidget) and obj.window() is self:
                if e.button() == Qt.MouseButton.BackButton:
                    self.go_back()
                    return True
                if e.button() == Qt.MouseButton.ForwardButton:
                    self.go_forward()
                    return True
        except RuntimeError:      # a widget that is being torn down
            pass
        return False

    def _shortcuts(self):
        def sc(keys, fn):
            for k in keys if isinstance(keys, (list, tuple)) else [keys]:
                s = QShortcut(QKeySequence(k), self)
                s.setContext(Qt.ShortcutContext.WindowShortcut)
                s.activated.connect(fn)
        sc("Alt+Left", self.go_back)
        sc("Alt+Right", self.go_forward)
        sc("Alt+Up", self.go_up)
        sc("F5", self.refresh)
        sc("Ctrl+R", self.refresh)
        sc("Ctrl+N", lambda: open_window(self.cfg, self.loc if self.loc[0] != "search" else PC))
        sc("Ctrl+W", self.close_tab if self.feat("tabs") else self.close)
        sc(["Ctrl+L", "Alt+D"] + ([] if self.feat("terminal") else ["F4"]), self.addr.start_edit)
        sc(["Ctrl+E", "Ctrl+F"] + ([] if self.feat("split") else ["F3"]),
           lambda: (self.search.setFocus(), self.search.selectAll()))
        if self.feat("tabs"):
            here = lambda: self.loc if self.loc[0] != "search" else PC
            sc("Ctrl+T", lambda: self.new_tab(here(), switch=True))
            sc("Ctrl+Shift+T", self.reopen_closed_tab)
            sc(["Ctrl+Tab", "Ctrl+PgDown"], lambda: self.switch_tab(
                (self.tabs.index(self.tab_of(self.active)) + 1) % len(self.tabs)))
            sc(["Ctrl+Shift+Tab", "Ctrl+PgUp"], lambda: self.switch_tab(
                (self.tabs.index(self.tab_of(self.active)) - 1) % len(self.tabs)))
            for i in range(1, 10):
                sc(f"Alt+{i}", lambda i=i: self.switch_tab(i - 1 if i < 9 else len(self.tabs) - 1))
        sc("Ctrl+I", self.open_local_filter)
        sc("Ctrl+Space", self.quick_look)
        if self.feat("info_panel"):
            sc("Alt+P", self.toggle_info)
        if self.feat("terminal"):
            sc("F4", self.toggle_terminal)
        if self.feat("split"):
            sc("F3", self.toggle_split)
            sc("Shift+F5", lambda: self.to_other_pane("copy"))
            sc("Shift+F6", lambda: self.to_other_pane("move"))
        sc("Ctrl+Shift+N", self.new_folder)
        sc("F11", self.toggle_maximize)
        sc("Ctrl+H", lambda: self.toggle_opt("show_hidden"))
        for i, (mode, _) in enumerate(VIEW_NAMES):
            sc(f"Ctrl+Shift+{i + 1}", lambda mode=mode: self.set_view(mode))

    # ------------------------------------------------------------ helpers
    def menu(self):
        m = W.ContextMenu(self)          # opens via widgets.menu_point
        m.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)
        return m

    ACT_KEEPS_AMP = True        # act() shows a "&" as it is (the desktop then doubles nothing itself)

    @staticmethod
    def act(menu, text, fn=None, enabled=True, icon_name=None, checked=None, shortcut=None):
        # every entry text is shown as it is: a "&" in a file, folder, drive, app or device name
        # is no mnemonic (wave B2 X3); no fixed entry text here uses a mnemonic
        a = QAction(text.replace("&", "&&"), menu)
        if icon_name:
            a.setIcon(icon(icon_name))
        if checked is not None:
            a.setCheckable(True)
            a.setChecked(bool(checked))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
            a.setShortcutVisibleInContextMenu(True)
        a.setEnabled(enabled)
        if fn:
            a.triggered.connect(lambda _=False: fn())
        menu.addAction(a)
        return a

    def message(self, title, text, kind="warning", buttons=None, plain=False):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        if plain:
            box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        box.setIconPixmap(icon({"warning": "warning", "error": "error", "info": "info",
                                "question": "warning"}[kind]).pixmap(32, 32))
        box.setStandardButtons(buttons or QMessageBox.StandardButton.Ok)
        for b in box.buttons():          # Yes/No/OK carry no icons (the style's
            b.setIcon(QIcon())           # were dark glyphs on the dark buttons)
            label = b.text().replace("&", "")
            b.setText(label)             # no underlined letter (mnemonics only via shortcut)
            if label[:1].isalpha():
                b.setShortcut(QKeySequence(label[0]))   # Y / N still answer
        return box.exec()

    def all_drives(self):
        return self.local + self.network

    def drive_for(self, path):
        best = None
        for d in self.all_drives():
            m = d.get("mount")
            if m and (path == m or path.startswith(m.rstrip("/") + "/")):
                if best is None or len(m) > len(best["mount"]):
                    best = d
        return best

    def drive_at(self, path):
        return next((d for d in self.all_drives() if d.get("mount") == path), None)

    @staticmethod
    def drive_icon(d):
        return core.drive_icon_name(d)

    def current_dir(self):
        return self.loc[1] if self.loc and self.loc[0] == "dir" else None

    def view(self):
        return self.stack.currentWidget()

    def file_view(self):
        return self.icons if self.view_mode != "details" else self.details

    def selected_entries(self):
        if self.stack.currentWidget() is self.pc:
            return []
        rows = sorted(i.row() for i in self.details.selectionModel().selectedRows(0))
        return [self.model.rows[r] for r in rows if r < len(self.model.rows)]

    def selected_paths(self):
        return [e.path for e in self.selected_entries()]

    def select_paths(self, paths, edit=False):
        sm = self.details.selectionModel()
        rows = sorted({r for r in (self.model.row_of(p) for p in paths) if r >= 0})
        first = self.model.index(rows[0], 0) if rows else None
        sm.blockSignals(True)
        try:
            sm.clearSelection()
            if rows:
                sel = QItemSelection()
                start = end = rows[0]
                for r in rows[1:]:
                    if r == end + 1:
                        end = r
                    else:
                        sel.select(self.model.index(start, 0), self.model.index(end, 0))
                        start = end = r
                sel.select(self.model.index(start, 0), self.model.index(end, 0))
                sm.select(sel, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
            if first is not None:
                sm.setCurrentIndex(first, QItemSelectionModel.SelectionFlag.NoUpdate)
        finally:
            sm.blockSignals(False)
        self.details.viewport().update()
        self.icons.viewport().update()
        if first is not None:
            v = self.file_view()
            v.scrollTo(first)
            if edit:
                v.setFocus()
                v.edit(first)
        self._selection_changed()

    # --------------------------------------------------------- navigation
    def loc_title(self, loc):
        if loc[0] in self.SPECIAL:
            return self.special_title(loc)
        if loc[0] == "pc":
            return "This PC"
        if loc[0] == "qa":
            return "Quick access"
        if loc[0] == "search":
            return f"{loc[2]} - Search Results in {self.loc_title(('dir', loc[1]) if loc[1] else PC)}"
        d = self.drive_at(loc[1])
        if d:
            return d["name"]
        return os.path.basename(loc[1].rstrip("/")) or "/"

    def loc_icon(self, loc):
        if loc[0] in self.SPECIAL:
            return self.special_icon(loc)
        if loc[0] == "pc":
            return "this_pc"
        if loc[0] == "qa":
            return "quick_access"
        if loc[0] == "search":
            return "folder_open"
        d = self.drive_at(loc[1])
        return self.drive_icon(d) if d else core.icon_name_for(loc[1], True)

    def crumbs(self, loc):
        if loc[0] in self.SPECIAL:
            return self.special_crumbs(loc)
        if loc[0] == "pc":
            return [("This PC", PC)]
        if loc[0] == "qa":
            return [("Quick access", QA)]
        if loc[0] == "search":
            return [("Search Results in " + self.loc_title(("dir", loc[1]) if loc[1] else PC), loc)]
        path = loc[1]
        out = [("This PC", PC)]
        d = self.drive_for(path)
        if d:
            base = d["mount"]
            out.append((d["name"], ("dir", base)))
            rel = path[len(base):].strip("/")
        else:
            base, rel = "/", path.strip("/")
            out.append(("/", ("dir", "/")))
        cur = base
        for part in [p for p in rel.split("/") if p]:
            cur = os.path.join(cur, part)
            out.append((part, ("dir", cur)))
        return out

    def navigate(self, loc, record=True, select=None):
        if isinstance(loc, dict):   # nav-pane node
            loc = W.NavPane._loc_of(loc)
        if loc[0] == "dir":
            loc = ("dir", os.path.abspath(loc[1]))
        self._stop_search()
        if record and loc != self.loc:
            self.history = self.history[:self.hindex + 1] + [loc]
            self.hindex = len(self.history) - 1
        changed = loc != self.loc
        self.loc = loc
        if loc[0] != "search" and (self.pane.search_text or self.model.filter):
            self.pane.search_text = ""
            if self.pane is self.active:
                self.search.blockSignals(True)
                self.search.clear()
                self.search.blockSignals(False)
            self.model.filter = ""
            self.pc.canvas.filter = ""
        if changed:
            self.model.cancel_pending()
            self.pane._dirty_reload = False
            self._apply_folder_settings()
            if self.model.expanded:
                self.model.reset_expanded()
            if loc[0] != "search":
                self.model.result_filter = None
        self._update_chrome()
        if self.pane is self.active:
            self.nav.select_loc(loc)
        self.watcher.removePaths(self.watcher.directories()) if self.watcher.directories() else None
        self.model.readonly = loc[0] != "dir"
        self.model.renamable = loc[0] in ("dir", "search", "recent", "qa")
        self.model.pin_target = loc[0] == "qa"
        self.model.folder = loc[1] if loc[0] == "dir" else None
        self.details.setColumnHidden(4, loc[0] != "search")
        self.apply_columns()
        if loc[0] == "pc":
            self.gen += 1
            self.stack.setCurrentWidget(self.pc)
            self.pc.canvas.relayout()
            self.pc.canvas.setFocus()
            self.refresh_drives()
        else:
            self.stack.setCurrentWidget(self.file_view())
            for v in (self.details, self.icons):
                v.empty_text = ""
            if loc[0] == "qa":
                self.gen += 1
                entries = [core.make_entry(p) for p in self.cfg["pins"] if os.path.isdir(p)]
                for e in entries:
                    e.icon = core.qa_icon_name(e.path)       # the Quick access set
                self.model.set_entries(entries)
            elif loc[0] == "search":
                self._start_search(loc)
            elif loc[0] in self.SPECIAL:
                self.load_special(loc)
            else:
                self.load_dir(loc[1], select=select, clear=changed)
            self.file_view().setFocus()
        self._selection_changed()
        self._update_notice()
        self._terminal_follow()

    def _update_chrome(self):
        if self.tabs:
            self._tab_titles()
        if self.pane is not self.active:
            return
        loc = self.loc
        title = self.loc_title(loc)
        self.setWindowTitle(title)
        self.setWindowIcon(icon(self.loc_icon(loc)))
        edit = {"pc": "This PC", "qa": "Quick access"}.get(loc[0]) or \
            (loc[1] + ("/" + loc[2] if loc[2] else "") if loc[0] == "zip" else
             DV.folder_uri(loc) if loc[0] == "dev" else
             title if loc[0] in self.SPECIAL else loc[1]) or "This PC"
        self.addr.set_location(self.loc_icon(loc), self.crumbs(loc), edit)
        self.search.setPlaceholderText("Search " + (self.loc_title(("dir", loc[1]) if loc[1] else PC)
                                                    if loc[0] == "search" else title))
        self.b_back.setEnabled(self.hindex > 0)
        self.b_fwd.setEnabled(self.hindex < len(self.history) - 1)
        self.b_recent.setEnabled(len(self.history) > 1)
        self.b_up.setEnabled(loc[0] != "pc")
        self._update_tabs()
        self.status.set_mode(self.view_mode, loc[0] != "pc")

    def _update_tabs(self):
        if self.pane is not self.active:
            return
        loc = self.loc
        ctx = None
        if loc[0] == "pc":
            tabs = ["File", "Computer", "View"]
            if self.pc.canvas.selected_drive():
                ctx = ("Manage", "Drive Tools")
        else:
            tabs = ["File", "Home", "Share", "View"]
            if loc[0] == "dir" and self.drive_at(loc[1]):
                ctx = ("Manage", "Drive Tools")
            if loc[0] == "search" and (self.feat("search_filters") or self.feat("saved_searches") or
                                       self.feat("content_search")):
                ctx = ("Search Tools", "Search")
            if loc[0] == "trash":
                ctx = ("Manage", "Recycle Bin Tools")
            if loc[0] == "zip":
                ctx = ("Extract", "Compressed Folder Tools")
        self.header.set_state(tabs, ctx, self.loc_title(loc), loc[0] == "dir", self.loc_icon(loc))

    def go_back(self):
        if self.hindex > 0:
            self.hindex -= 1
            self.navigate(self.history[self.hindex], record=False)

    def go_forward(self):
        if self.hindex < len(self.history) - 1:
            self.hindex += 1
            self.navigate(self.history[self.hindex], record=False)

    def go_up(self):
        loc = self.loc
        if loc[0] == "net" and len(loc) > 1:
            self.navigate(("net",))
            return
        if loc[0] == "dev":                 # up on a phone: its parent folder, then This PC
            if loc[2]:
                parent = loc[2].rsplit("/", 1)[0] if "/" in loc[2] else ""
                self.navigate(("dev", loc[1], parent), select=[DV.folder_uri(loc)])
            else:
                self.navigate(PC)
            return
        if loc[0] == "zip":                 # out of the archive: its folder, the archive selected
            if loc[2]:
                self.navigate(("zip", loc[1], os.path.dirname(loc[2])), select=[loc[1] + "/" + loc[2]])
            else:
                self.navigate(("dir", os.path.dirname(loc[1])), select=[loc[1]])
            return
        if loc[0] in self.SPECIAL:
            self.navigate(QA)
            return
        if loc[0] == "dir":
            path = loc[1]
            if self.drive_at(path) or path == "/":
                self.navigate(PC)
            else:
                self.navigate(("dir", os.path.dirname(path)), select=[path])
        elif loc[0] == "search":
            self.navigate(("dir", loc[1]) if loc[1] else PC)
        elif loc[0] == "qa":
            self.navigate(PC)

    def parse_address(self, text):
        t = text.strip().strip('"')
        low = t.lower()
        if low in ("this pc", "computer", "my computer"):
            return PC
        if low == "quick access":
            return QA
        if low.startswith("file://"):
            t = QUrl(t).toLocalFile()
        if len(t) >= 2 and t[1] == ":" and t[0].isalpha():
            d = next((d for d in self.all_drives() if d["letter"] == t[0].upper() and d.get("mount")), None)
            if d is None:
                return None
            t = os.path.join(d["mount"], t[2:].replace("\\", "/").lstrip("/"))
        t = os.path.expanduser(t)
        if not os.path.isabs(t):
            t = os.path.join(self.current_dir() or core.HOME, t)
        return ("dir", os.path.normpath(t))

    def go_typed(self, text):
        low = text.strip().lower()
        if self.feat("network") and (low.startswith(("smb://", "sftp://", "ssh://")) or text.strip().startswith("\\\\")):
            self.go_network_address(text)
            return
        if DV.is_uri(text.strip()):            # mtp://, afc://, gphoto2://: that place on the device
            uri = text.strip()
            root = DV._uri_root(uri)
            self.navigate(("dev", root, DV.inner_of(root, uri)))
            return
        for key, (title, _ic) in self.SPECIAL.items():
            if key in ("zip", "dev"):
                continue
            feat = {"recent": "recent", "trash": "recycle_bin", "net": "network",
                    "searches": "saved_searches"}[key]
            if low == title.lower() and self.feat(feat):
                self.navigate((key,))
                return
        loc = self.parse_address(text)
        if loc is not None and loc[0] == "dir" and not os.path.isdir(loc[1]):
            inside = (loc[1], "") if AR.is_native(loc[1]) and os.path.isfile(loc[1]) else AR.split_virtual(loc[1])
            if inside:                          # a zip file, or a path that goes into one
                self.navigate(("zip", inside[0], inside[1]))
                return
        if loc is None or (loc[0] == "dir" and not os.path.exists(loc[1])):
            self.message("File Explorer", f"Can't find '{text}'. Check the spelling and try again.", "error")
            return
        if loc[0] == "dir" and not os.path.isdir(loc[1]):
            if core.is_appimage_name(loc[1]):
                self._open_appimage(loc[1])
            else:
                core.open_file(loc[1])
            return
        if loc[0] == "dir":
            h = [p for p in self.cfg["address_history"] if p != loc[1]]
            self.cfg["address_history"] = ([loc[1]] + h)[:15]
        self.navigate(loc)

    def refresh(self):
        if self.loc[0] in self.SPECIAL:
            self.load_special(self.loc)
            return
        if self.loc[0] == "pc":
            self.refresh_drives()
        elif self.loc[0] == "dir":
            self.load_dir(self.loc[1], select=self.selected_paths(), clear=False, keep_scroll=True)
            self.nav.reload_children(self.loc[1])
        else:
            self.navigate(self.loc, record=False)

    # ------------------------------------------------------------ loading
    def load_dir(self, path, select=None, clear=True, keep_scroll=False):
        self.gen += 1
        gen = self.gen
        self.loading = True
        scroll = self.file_view().verticalScrollBar().value() if keep_scroll else None
        pane = self.pane
        if clear:
            def show_wait():
                if gen == pane.gen and pane.loading:
                    for v in (pane.details, pane.icons):
                        v.empty_text = "Working on it..."
                    pane.model.set_entries([])
            QTimer.singleShot(200, lambda: self._in(pane, show_wait))
        core.run_async(lambda: core.list_dir(path),
                       lambda r: self._in(pane, self._loaded, gen, path, r, select, scroll))

    def _loaded(self, gen, path, result, select, scroll):
        if gen != self.gen:
            return
        self.loading = False
        if isinstance(result, Exception):
            reason = result.strerror if isinstance(result, OSError) and result.strerror else str(result)
            self.model.set_entries([])
            self.message("Location is not available", f"{path} is not accessible.\n\n{reason}.", "error")
            if self.hindex > 0 and self.history[self.hindex] == self.loc:
                del self.history[self.hindex]
                self.hindex -= 1
                self.navigate(self.history[self.hindex], record=False)
            return
        for v in (self.details, self.icons):
            v.empty_text = "This folder is empty."
        same_listing = (
            self.loc and self.loc[0] == "dir" and self.loc[1] == path
            and not self.after_load
            and len(self.model.raw) == len(result)
            and [(e.name, e.is_dir, e.size, e.mtime) for e in self.model.raw]
            == [(e.name, e.is_dir, e.size, e.mtime) for e in result]
        )
        if not same_listing:
            self.model.set_entries(result)
        if path not in self.watcher.directories():
            self.watcher.addPath(path)
        if not same_listing:
            if select:
                self.select_paths(select)
            if scroll is not None:
                self.file_view().verticalScrollBar().setValue(scroll)
            self._selection_changed()
        if self.after_load:
            fn, self.after_load = self.after_load, None
            fn()

    def _auto_reload(self):
        tab = self.tab_of(self.pane)
        hidden_tab = tab is not None and self.tabs_stack.currentWidget() is not tab["page"]
        if hidden_tab or self.isMinimized() or core.is_fullscreen_active():
            self.pane._dirty_reload = True
            return
        self.pane._dirty_reload = False
        self.pane._reload_burst = 0
        if self.loc[0] in ("trash", "recent", "zip"):       # (not "dev": a phone is read on F5)
            self.load_special(self.loc)
            return
        if self.loc[0] != "dir":
            return
        if self.file_view().state() == QAbstractItemView.State.EditingState or self.loading:
            self.reload_timer.start(800)
            return
        self.load_dir(self.loc[1], select=self.selected_paths(), clear=False, keep_scroll=True)
        if self.model.expanded:
            self.model.refresh_children()

    def reload(self, select=None, edit=False):
        if self.loc[0] == "dir":
            if select and edit:
                self.after_load = lambda: self.select_paths(select, edit=True)
            self.load_dir(self.loc[1], select=select or self.selected_paths(), clear=False,
                          keep_scroll=not select)
            self.nav.reload_children(self.loc[1])
        elif self.loc[0] == "qa":
            self.navigate(QA, record=False)
        elif self.loc[0] in ("trash", "recent", "zip", "dev"):
            self.load_special(self.loc)
        elif self.loc[0] == "search":                # e.g. after a batch rename in the results
            self.navigate(self.loc, record=False)

    # ------------------------------------------------------------- drives
    def refresh_drives(self, force=False):
        if self._refreshing or self.isMinimized() or (not force and core.is_fullscreen_active()):
            return
        self._flush_dirty_reloads()
        self._refreshing = True
        core.run_async(lambda: core.list_drives(self.cfg), self._drives_ready)

    def _drives_ready(self, r):
        self._refreshing = False
        if not isinstance(r, tuple):
            return
        self.local, self.network = r
        self.cfg["drive_cache"] = [self.local, self.network]
        for p in self.panes():
            p.pc.canvas.set_drives(self.local, self.network)
        if self.active is None:
            return
        self.pane = self.active
        sig = [(d["name"], d["mount"], d["kind"], bool(d.get("locked")), bool(d.get("clear_key")))
               for d in self.all_drives()]
        if sig != self._drive_sig:
            self._drive_sig = sig
            self.nav_rebuild()
            self._update_chrome()
        if self.loc[0] == "pc":
            self._selection_changed()

    def open_drive(self, d, new_window=False):
        if d is None:
            return
        if d.get("locked"):                     # locked BitLocker / LUKS partition (R10)
            self.unlock_encrypted_drive(d, new_window=new_window)
            return
        if d.get("optical_empty"):              # M-04: empty physical optical drive -> pop tray + prompt
            def ejected(err):
                self.message(d["name"], "Please insert a disc into %s." % d["name"]
                             + (("\n\n(%s)" % err) if err else ""), "info")
            core.run_async(lambda: core.eject_optical(d), ejected)
            return
        if d.get("device"):                     # a phone / camera (devices.py)
            self.open_device(d, new_window)
            return
        if d.get("mapped") and not d.get("mounted"):  # a mapped share not connected now (netmap.py)
            self.connect_mapped(d["mapped"], new_window=new_window)
            return
        go = (lambda p: open_window(self.cfg, ("dir", p))) if new_window else (lambda p: self.navigate(("dir", p)))
        if d.get("mount") and (d["mounted"] or d["network"]):
            go(d["mount"])
            if d["mounted"] and not d["network"] and (d.get("fstype") or "").lower() in core.NTFS_TYPES:
                core.run_async(lambda: core.ntfs_state(d["mount"]), lambda info: self._note_ntfs(d, info))
            return
        if d["network"]:
            return

        ntfs = (d.get("fstype") or "").lower() in core.NTFS_TYPES

        def mounted(r):
            path, err, info = r if isinstance(r, tuple) else (None, str(r), None)
            if path:
                d["mount"], d["mounted"] = path, True
                self._note_ntfs(d, info)
                self._refreshing = False
                self.refresh_drives()
                go(path)
            else:
                self.message("Location is not available", f"{d['name']} is not accessible.\n\n{err}", "error")
        if ntfs:          # read-only when hibernated / unclean (Disk Management)
            core.run_async(lambda: core.mount_ntfs(d), mounted)
        else:
            core.run_async(lambda: core.mount_drive(d["dev"]) + (None,), mounted)

    def unlock_encrypted_drive(self, d, new_window=False, backend=None):
        """Show the Unlock Encrypted Drive dialog (BitLocker / LUKS) and navigate on success."""
        import encrypted_drives as ED
        dlg = ED.UnlockDriveDialog(
            d, parent=self, backend=backend,
            fmt_size_fn=core.fmt_size, icon_fn=core.icon,
        )
        if dlg.exec() and dlg.mount_path:
            mp = dlg.mount_path
            self._refreshing = False
            self.refresh_drives(force=True)
            if new_window:
                open_window(self.cfg, ("dir", mp))
            else:
                self.navigate(("dir", mp))
            if dlg.notice:
                self.message("Encrypted Drive", dlg.notice, "info")

    # ------------------------------------------- unclean / hibernated NTFS drives
    def _note_ntfs(self, d, info):
        """Remember what Disk Management says about an NTFS drive and show it in every pane that
        is on that drive (texts always from its JSON)."""
        key = d.get("key")
        if not isinstance(info, dict) or info.get("state") not in core.NTFS_NOTE_STATES or not info.get("message"):
            if NTFS_NOTES.pop(key, None) is None:
                return
        else:
            NTFS_NOTES[key] = dict(info, _target=d.get("dev") or d.get("mount"), _mount=d.get("mount") or "")
        for w in list(windows):
            for p in w.panes():
                w._in(p, w._update_notice)

    def _update_notice(self):
        bar = self.pane.notice
        loc = self.loc
        path = loc[1] if loc and loc[0] == "dir" else None
        key, info = None, None
        for k, i in NTFS_NOTES.items():          # by where the drive is mounted (just mounted:
            m = i["_mount"].rstrip("/")          # the drive list may not show it yet)
            if path and m and (path == m or path.startswith(m + "/")) and len(m) > len((info or {}).get("_mount", "")):
                key, info = k, i
        d = {"key": key}
        if info is None:
            bar.key = None
            bar.hide()
            return
        if bar.key == d["key"] and bar.property("closed_for") == d["key"]:
            return                                # closed by the user for this drive
        for sig in (bar.linkClicked, bar.buttonClicked):
            try:
                sig.disconnect()
            except TypeError:
                pass
        bar.linkClicked.connect(lambda i=info: self.message(i.get("link") or "File Explorer", i.get("how_to") or "", "info"))
        bar.buttonClicked.connect(lambda i=info: core.ntfs_repair(i["_target"]))
        bar.show_note(d["key"], info["message"], info.get("link") or "",
                      "Check and Repair" if info.get("repair") else "")

    def _format_action(self, m, d, text):
        """Format... through Disk Management (its own Format dialog and tier rules): greyed with
        its reason where it refuses (the system volume, its ESP, swap...), left out while Disk
        Management is missing."""
        plan = core.format_plan(d)
        if plan is None:
            return
        a = self.act(m, text, lambda: self.format_drive(d), enabled=bool(plan.get("allowed")))
        if not plan.get("allowed"):
            a.setToolTip(plan.get("reason") or plan.get("refused") or "This volume can't be formatted.")
            m.setToolTipsVisible(True)

    def format_drive(self, d):
        def done(err):
            if err:
                self.message("Format", str(err), "warning")
            self._refreshing = False
            self.refresh_drives()
        core.run_async(lambda: core.format_drive(d), done)

    def eject_drive(self, d):
        def done(err):
            if err:
                target = d.get("mount") or d.get("dev")
                mount_eject = bool(
                    d.get("kind") != "os"
                    and d.get("mount")
                    and os.path.realpath(d["mount"]) not in ("/", os.path.realpath(core.HOME))
                )
                def got_handles(handles):
                    if handles or any(w in err.lower() for w in ("busy", "in use", "target is busy")):
                        dlg = PN.BusyUnlockerDialog(target, f"{d['name']} could not be ejected.\n\n{err}",
                                                    mount_eject=mount_eject, parent=self)
                        if dlg.exec():
                            self.eject_drive(d)
                        return
                    self.message("Problem Ejecting", f"{d['name']} could not be ejected.\n\n{err}", "warning")
                if target:
                    core.run_async(lambda: core.find_open_handles(target, mount_eject=mount_eject), got_handles)
                else:
                    got_handles([])
                return
            for p in self.panes():
                if p.loc and p.loc[0] == "dir" and d.get("mount") and self.drive_for(p.loc[1]) is d:
                    self._in(p, self.navigate, PC)
            self._refreshing = False
            self.refresh_drives()
        core.run_async(lambda: core.unmount_drive(d), done)

    # ---------------------------------------------------------- selection
    def _selection_changed(self, *_):
        if self.loc is None:
            return
        if self.loc[0] == "pc":
            n = len(self.pc.canvas.drives())
            sel = "1 item selected" if self.pc.canvas.selected_drive() else ""
            self._update_tabs()
        else:
            n = len(self.model.rows)
            entries = self.selected_entries()
            sel = ""
            if entries:
                sel = f"{core.fmt_num(len(entries))} item{'s' if len(entries) != 1 else ''} selected"
                if all(not e.is_dir for e in entries):
                    sel += "  " + core.fmt_size(sum(e.size for e in entries))
        items = f"{core.fmt_num(n)} item{'s' if n != 1 else ''}"
        if self.loc[0] == "search" and self.search_thread and self.search_thread.isRunning():
            items += "  Searching..."
        if self.pane is self.active:
            self.status.set_text(items, sel)
            if self.info is not None and self.info.isVisible():
                self.info_timer.start(120)
            if self.selbar is not None and self.selection_mode:
                self.selbar.set_count(len(self.selected_entries()) if self.loc[0] != "pc" else 0)

    # ------------------------------------------ view and sorting per folder
    MAX_FOLDERS = 3000

    @staticmethod
    def _folder_key(loc):
        if loc is None or loc[0] == "pc":
            return None
        return loc[1] if loc[0] == "dir" else "::" + loc[0]

    def _folder_settings(self, loc=None):
        key = self._folder_key(self.loc if loc is None else loc)
        st = self.cfg.setdefault("folders", {}).get(key) if key else None
        return st if isinstance(st, dict) else {}

    def _remember(self, **values):
        """Keep a view or sort choice for the folder shown now."""
        key = self._folder_key(self.loc)
        if not key:
            return
        folders = self.cfg.setdefault("folders", {})
        st = folders.pop(key, None)
        st = dict(st) if isinstance(st, dict) else {}
        st.update(values)
        folders[key] = st                      # newest last
        while len(folders) > self.MAX_FOLDERS:
            folders.pop(next(iter(folders)))
        core.save_config(self.cfg)

    def _apply_folder_settings(self):
        """Switch to the view and sort order remembered for this folder (or the defaults)."""
        if self._folder_key(self.loc) is None:
            return
        st = self._folder_settings()
        mode = st.get("view") or self.cfg.get("view", "details")
        if mode != self.view_mode:
            self.set_view(mode, save=False)
        srt = st.get("sort") or self.cfg.get("sort") or [0, 0]
        try:
            col, desc = int(srt[0]), bool(srt[1])
        except (TypeError, ValueError, IndexError):
            col, desc = 0, False
        if not 0 <= col <= 6 or (col == 4 and self.loc[0] != "search") or (col >= 5 and not self.feat("tags")):
            col = 0
        if (col, desc) != (self.model.sort_col, self.model.sort_desc):
            h = self.details.header()
            h.blockSignals(True)
            h.setSortIndicator(col, Qt.SortOrder.DescendingOrder if desc else Qt.SortOrder.AscendingOrder)
            h.blockSignals(False)
            self.model.sort_col, self.model.sort_desc = col, desc
            h.viewport().update()

    def _sort_changed(self, col, order):
        self._remember(sort=[int(col), int(order == Qt.SortOrder.DescendingOrder)])

    def apply_to_all_folders(self):
        r = self.message("Folder Views", "Use this folder's view and sort order for all folders?\n\n"
                         "Settings remembered for individual folders will be cleared.", "question",
                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if r != QMessageBox.StandardButton.Yes:
            return
        self.cfg["view"] = self.view_mode
        self.cfg["sort"] = [min(self.model.sort_col, 3), int(self.model.sort_desc)]
        self.cfg["folders"] = {}
        core.save_config(self.cfg)
        for w, p in all_panes():
            if p is not self.pane and p.loc is not None and p.loc[0] != "pc":
                w._in(p, w._apply_folder_settings)
                w._in(p, w.navigate, p.loc, False)

    def reset_folder_view(self):
        key = self._folder_key(self.loc)
        if key and self.cfg.setdefault("folders", {}).pop(key, None) is not None:
            core.save_config(self.cfg)
        self._apply_folder_settings()
        self.navigate(self.loc, record=False)

    def set_view(self, mode, save=True):
        if mode not in dict(VIEW_NAMES):
            mode = "details"
        self.view_mode = mode
        if save:
            self._remember(view=mode)
        if mode != "details" and self.model.expanded:
            self.model.reset_expanded()
            self.model.refilter()
        self.model.thumbs = mode in ("xlarge", "large", "medium")
        if mode != "details":
            self.icons.set_mode(mode)
        if self.loc is not None and self.loc[0] != "pc":
            cur = self.details.selectionModel().currentIndex()
            self.stack.setCurrentWidget(self.file_view())
            self.file_view().setFocus()
            if cur.isValid():
                self.file_view().scrollTo(cur)
        if self.pane is self.active:
            self.status.set_mode(mode, self.loc is not None and self.loc[0] != "pc")

    def toggle_opt(self, key):
        set_option(self.cfg, key, not self.cfg[key])
        self._selection_changed()

    def toggle_folders_first(self):
        set_folders_first(self.cfg, not self.cfg.get("folders_first", True))

    def _resort_keep_selection(self):
        sel = self.selected_paths()
        self.model.refilter()
        self.select_paths(sel)

    def toggle_nav(self):
        self.cfg["nav_visible"] = not self.nav.isVisible()
        self.nav.setVisible(self.cfg["nav_visible"])

    # View tab: with the global_view feature its choices become the default for every
    # folder that has no choice of its own (right-click / column headers set one folder)
    def _view_tab_view(self, mode):
        if not self.feat("global_view"):
            return self.set_view(mode)
        set_default_view(self.cfg, mode)

    def _view_tab_sort(self, col=None, desc=None):
        if not self.feat("global_view"):
            return self.sort_by(col=col, desc=desc)
        col = self.model.sort_col if col is None else col
        desc = self.model.sort_desc if desc is None else desc
        set_default_sort(self.cfg, col, desc)

    def sort_by(self, col=None, desc=None):
        col = self.model.sort_col if col is None else col
        desc = self.model.sort_desc if desc is None else desc
        self.details.header().setSortIndicator(
            col, Qt.SortOrder.DescendingOrder if desc else Qt.SortOrder.AscendingOrder)

    # ------------------------------------------------------------- search
    def _live_search(self):
        """Typing searches (no Enter needed) in a folder, in a search, and on This PC, where it
        searches every drive ("Search This PC"; 2026-11-16 user report: it only filtered the
        drive tiles there, so a file name showed nothing)."""
        return self.feat("live_search") and self.loc is not None and self.loc[0] in ("dir", "search", "pc")

    def _apply_filter(self):
        if self._live_search():
            self.do_search(live=True)
            return
        text = self.search.text()
        self.pane.search_text = text
        if self.loc[0] == "pc":
            self.pc.canvas.set_filter(text)
        elif self.loc[0] != "search":
            sel = self.selected_paths()
            self.model.set_filter(text)
            self.select_paths(sel)
            for v in (self.details, self.icons):
                v.empty_text = "No items match your search." if text else "This folder is empty."
        self._selection_changed()

    def do_search(self, live=False):
        text = self.search.text().strip()
        typing = self.search.hasFocus()
        if not text:
            if self.loc[0] == "search":
                self.go_up()
                if live and typing:
                    self.search.setFocus()
            elif not live:
                self._apply_filter()
            return
        if live:
            if self.loc[0] == "search" and self.loc[2] == text:
                return
            loc = ("search", self.loc[1] if self.loc[0] in ("dir", "search") else None, text)   # None = This PC
            self.filter_timer.stop()
            self.model.filter = ""
            self.pc.canvas.filter = ""
            # one history entry for the whole search, not one per typed letter
            searching = self.loc[0] == "search"
            self.navigate(loc, record=not searching)
            if searching and 0 <= self.hindex < len(self.history):
                self.history[self.hindex] = loc
            if typing:
                pos = self.search.cursorPosition()
                self.search.setFocus()
                self.search.setCursorPosition(pos)
            return
        base = self.loc[1] if self.loc[0] in ("dir", "search") else None
        if self.loc[0] == "qa":
            self._apply_filter()
            return
        self.filter_timer.stop()
        self.model.filter = ""
        self.pc.canvas.filter = ""
        self.navigate(("search", base, text))

    def _start_search(self, loc):
        self.gen += 1
        self.pane.search_text = loc[2]
        if self.pane is self.active and self.search.text().strip() != loc[2]:
            self.search.blockSignals(True)
            self.search.setText(loc[2])
            self.search.blockSignals(False)
        for v in (self.details, self.icons):
            v.empty_text = "Searching..."
        self.model.set_entries([])
        if loc[1]:
            roots = [loc[1]]
        else:
            roots = [core.HOME] + [d["mount"] for d in self.all_drives()
                                   if d.get("mount") and d["mounted"] and d["mount"] != "/"]
        t = self._search_thread(outer_roots(roots), loc)
        THREADS.add(t)
        pane = self.pane
        t.finished.connect(lambda t=t: THREADS.discard(t))
        t.found.connect(lambda batch, t=t: self._in(pane, self._search_found, batch, t))
        t.finished.connect(lambda t=t: self._in(pane, self._search_done, t))
        self.search_thread = t
        t.start()

    def _search_thread(self, roots, loc):
        if self.feat("search_filters"):
            self.apply_search_filters()
        if self.feat("content_search"):
            t = self.search_thread_for(roots, loc)
        else:
            t = core.SearchThread(roots, loc[2], self.cfg["show_hidden"])
        if self.feat("index_search") and self.cfg.get("index_search", True):
            t = index_search(t)
        return t

    def _search_found(self, batch, t):
        if t is self.search_thread:
            sel = self.selected_paths()
            self.model.add_entries(batch)
            self.select_paths(sel)
            self._selection_changed()

    def _search_done(self, t):
        if t is self.search_thread:
            for v in (self.details, self.icons):
                v.empty_text = "No items match your search."
                v.viewport().update()
            self._selection_changed()

    def _stop_search(self):
        t = self.search_thread
        if t is not None:
            t.stop = True
            self.search_thread = None

    # ------------------------------------------------------------ opening
    def open_entry(self, e):
        if e is None:
            return
        if e.path.startswith("smb://"):
            self.open_network_entry(e)
            return
        if e.path.startswith("::search:"):
            self.open_saved_search(int(e.path.rsplit(":", 1)[1]))
            return
        if self.loc and self.loc[0] == "trash":
            self.show_properties([e.path])
            return
        if isinstance(e, DV.DevEntry):          # on a phone / camera
            if e.is_dir:
                self.navigate(("dev", self.loc[1], DV.inner_of(self.loc[1], e.path)))
            else:
                self.dev_open_file(e)
            return
        if isinstance(e, EF.ArcEntry):          # inside a compressed folder
            if e.is_dir:
                self.navigate(("zip", e.arc, e.member))
            else:
                self.zip_open_file(e)
            return
        if not e.is_dir and AR.is_native(e.name) and os.path.isfile(e.path):
            if self.feat("recent"):
                XT.record_recent(self.cfg, e.path)
            core.record_recent_file(e.path)
            self.navigate(("zip", e.path, ""))      # an archive opens like a folder
            return
        if self.feat("recent"):
            XT.record_recent(self.cfg, e.path)
        if e.is_dir:
            self.navigate(("dir", e.path))
        elif e.name.lower().endswith(".desktop"):
            if core.is_trusted_desktop(e.path):
                if core._spawn(["gio", "launch", e.path]):
                    core.record_recent_file(e.path)
            else:
                info = core.parse_desktop_entry(e.path)
                choice = self.confirm_untrusted_desktop(e.path, info)
                if choice == "run":
                    if core._spawn(["gio", "launch", e.path]):
                        core.record_recent_file(e.path)
                elif choice == "notepad":
                    self._open_with_notepad(e.path)
        elif core.is_appimage_name(e.name):
            self._open_appimage(e.path)
        elif e.name.lower().endswith(".ovpn") and os.path.isfile(e.path):
            if not self._open_ovpn(e.path):
                self.message("File Explorer", f"Could not open {e.name}.", "error")
        elif os.path.isfile(e.path) and OW.no_program(OW.mime_of(e.path)):
            self.choose_app(e.path, always=True)      # no program for this type: ask first
        else:
            if not core.open_file(e.path):
                self.message("File Explorer", f"Could not open {e.name}.", "error")

    def _open_ovpn(self, path):
        mime = OW.mime_of(path)
        if not OW.has_explicit_default(mime):
            vpn_args = core.vpn_import_args(path)
            if vpn_args:
                ok = core._spawn(vpn_args, cwd=os.path.dirname(path) or core.HOME)
                if ok:
                    core.record_recent_file(path)
                return ok
        if OW.no_program(mime):
            self.choose_app(path, always=True)
            return True
        return core.open_file(path)

    # Enter / Open on more than this many items asks first (never opens many silently)
    OPEN_MANY = 15

    def open_selected(self):
        entries = self.selected_entries()
        dirs = [e for e in entries if e.is_dir]
        if len(entries) == 1 or (dirs and len(dirs) == len(entries) == 1):
            self.open_entry(entries[0])
            return
        files = [e for e in entries if not e.is_dir]
        n = len(files) + max(len(dirs) - 1, 0)          # the first folder opens in this window
        if n > self.OPEN_MANY and not self.confirm_open_many(len(entries)):
            return
        for e in dirs[1:]:
            open_window(self.cfg, ("dir", e.path))
        for e in files:
            self.open_entry(e)
        if dirs:
            self.navigate(("dir", dirs[0].path))

    def confirm_open_many(self, n):
        """Opening more than OPEN_MANY items at once: ask (wave B2 M-51; before, only the first
        15 files and 5 folders opened and the rest were left without a word)."""
        r = self.message("File Explorer",
                         "You are about to open %s items at once.\n\nEach one opens in its own window or "
                         "program, which can take a while.  Do you want to open them all?" % core.fmt_num(n),
                         "question", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        return r == QMessageBox.StandardButton.Yes

    def confirm_untrusted_desktop(self, path, info):
        """Warn before running an untrusted .desktop file; show raw Exec=/URL= as plain text."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Untrusted Application Launcher")
        box.setTextFormat(Qt.TextFormat.PlainText)
        details = [f"File: {path}"]
        if info.get("type"):
            details.append(f"Type: {info['type']}")
        if info.get("exec"):
            details.append(f"Exec: {info['exec']}")
        if info.get("url"):
            details.append(f"URL: {info['url']}")
        if not info.get("exec") and not info.get("url"):
            details.append("Exec: (none)")
        box.setText(
            "This launcher is not in a trusted location and may run arbitrary commands:\n\n"
            + "\n".join(details)
        )
        run_btn = box.addButton("Run anyway", QMessageBox.ButtonRole.DestructiveRole)
        edit_btn = box.addButton("Open in Notepad", QMessageBox.ButtonRole.ActionRole)
        cancel_btn = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel_btn)
        box.setEscapeButton(cancel_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is run_btn:
            return "run"
        if clicked is edit_btn:
            return "notepad"
        return "cancel"

    def build_appimage_prompt(self, path, info):
        """Build the native trust prompt dialog for a non-executable .AppImage file."""
        parent = self.desk.window() if getattr(self, "desk", None) is not None else (
            self if isinstance(self, QWidget) else None)
        box = QMessageBox(parent)
        box.setWindowTitle("Allow & Run AppImage")
        box.setIconPixmap(icon("warning").pixmap(32, 32))
        box.setTextFormat(Qt.TextFormat.PlainText)
        name = info.get("name") or os.path.basename(path)
        size = info.get("size")
        size_str = core.fmt_size(size) if isinstance(size, int) and size >= 0 else "Unknown"
        lines = [
            f"Run {name}?",
            "",
            "This AppImage isn't marked as executable yet. Only run AppImages from sources you trust.",
            "",
            f"Location: {path}",
        ]
        real = info.get("real") or ""
        if real and os.path.abspath(path) != real:
            lines.append(f"Target: {real}")
        lines.append(f"Size: {size_str}")
        box.setText("\n".join(lines))
        allow_btn = box.addButton("Allow && Run", QMessageBox.ButtonRole.AcceptRole)
        allow_btn.setAccessibleName("Allow & Run")
        cancel_btn = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        for b in box.buttons():
            b.setIcon(QIcon())
        box.setDefaultButton(cancel_btn)
        box.setEscapeButton(cancel_btn)
        return box, allow_btn, cancel_btn

    def confirm_appimage_run(self, path, info):
        """Ask before marking a non-executable .AppImage executable and running it.
        Returns 'run' when Allow & Run is chosen, else 'cancel'."""
        box, allow_btn, _cancel_btn = self.build_appimage_prompt(path, info)
        box.exec()
        return "run" if box.clickedButton() is allow_btn else "cancel"

    def _appimage_error(self, text):
        """Show an AppImage error dialog using PlainText (safe for HTML-like filenames and Desktop Host)."""
        try:
            return self.message("AppImage", text, "error", plain=True)
        except TypeError:
            parent = self.desk.window() if getattr(self, "desk", None) is not None else (
                self if isinstance(self, QWidget) else None)
            return ExplorerWindow.message(parent, "AppImage", text, "error", plain=True)

    def _open_appimage(self, path):
        """Handle activating / double-clicking a .AppImage file."""
        info = core.appimage_info(path)
        if info["error"]:
            self._appimage_error(info["error"])
            return False
        if info["noexec"]:
            self._appimage_error(core._appimage_noexec_error(info["name"]))
            return False
        expected = (info["real"], info["st_dev"], info["st_ino"])
        if not info["executable"]:
            choice = self.confirm_appimage_run(path, info)
            if choice != "run":
                return False
            ok, err = core.make_appimage_executable(path, expected=expected)
            if not ok:
                self._appimage_error(err)
                return False
        ok, err = core.launch_appimage(path, expected=expected)
        if not ok:
            self._appimage_error(err)
            return False
        return True

    def _nav_clicked(self, node):
        if node["kind"] == "saved":
            self.open_saved_search(node["index"])
            return
        if node["kind"] == "sep":
            return
        if node["kind"] == "drive":
            self.open_drive(node["drive"])
        elif node["kind"] == "dir" and not os.path.isdir(node["path"]):
            self.message("Location is not available", f"{node['path']} is unavailable.", "error")
            self.nav.select_loc(self.loc)
        else:
            self.navigate(node)

    # ---------------------------------------------------- file operations
    def run_job(self, mode, sources, dest=None, after=None):
        opts, self._job_opts = getattr(self, "_job_opts", None), None
        if not sources:
            return
        job = core.FileJob(mode, sources, dest)
        if opts:
            # "unzip": how / members / strip / pwd.  Handed over through self._job_opts and not
            # as an argument, because the desktop's Host overrides run_job(mode, sources, dest, after)
            job.arc = dict(opts)
        ui = JobUI(self, job, after, self.pane, queued=self.feat("job_queue"))
        self.jobs.append(ui)
        return ui

    def job_finished(self, ui, created, errors):
        if ui in self.jobs:
            self.jobs.remove(ui)
        job = ui.job
        if job.mode == "trash":
            XT.enforce_trash_limits(self.cfg)
            XT.trash_changed()               # a share's bin may have changed: looked at off the UI thread
        if job.mode == "trash" and errors and not job.cancelled:
            left = [p for p in job.sources if os.path.lexists(p)]
            if left:
                r = self.message(
                    "Delete File",
                    f"{len(left)} item{'s' if len(left) != 1 else ''} can't be moved to the Recycle Bin.\n"
                    "Do you want to permanently delete " + ("it?" if len(left) == 1 else "them?"),
                    "warning", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
                if r == QMessageBox.StandardButton.Yes:
                    self.run_job("delete", left)
                errors = []
        if errors:
            if job.mode == "delete" and len(job.sources) == 1 and any(
                    w in "\n".join(errors).lower() for w in ("busy", "in use", "text file busy")):
                src = job.sources[0]
                def got_del_handles(handles):
                    if handles:
                        dlg = PN.BusyUnlockerDialog(src, "\n".join(errors[:4]), parent=self)
                        if dlg.exec():
                            self.run_job("delete", [src], job.dest, ui.after)
                        return
                    more = f"\n... and {len(errors) - 8} more" if len(errors) > 8 else ""
                    self.message("File Explorer", "Some items could not be processed:\n\n" + "\n".join(errors[:8]) + more, "error")
                core.run_async(lambda: core.find_open_handles(src), got_del_handles)
            else:
                more = f"\n... and {len(errors) - 8} more" if len(errors) > 8 else ""
                self.message("File Explorer", "Some items could not be processed:\n\n" + "\n".join(errors[:8]) + more, "error")
        cur = self.current_dir()
        here = [p for p in created if cur and os.path.dirname(p) == cur]
        if self.loc[0] == "dir":
            self.reload(select=here or None)
        for _w, p in all_panes():
            if p is not self.pane and p.loc and p.loc[0] in ("dir", "trash"):
                p.reload_timer.start(150)
        if ui.after:
            ui.after()
        self._refreshing = False
        self.refresh_drives()

    def drop_files(self, paths, dest, mods=None):
        dnd_log(f"drop_files paths={paths[:5]} dest={dest!r} mods={mods}")
        paths = [p for p in paths if p]
        if not paths or not dest:
            return
        if dest != "::trash" and os.path.isdir(dest):
            paths = self.copy_from_device(paths, dest)     # dragged off a phone / camera: copy out
            if not paths:
                return
        elif dest == "::trash":
            paths = [p for p in paths if not DV.is_uri(p)]
        if dest != "::trash" and os.path.isdir(dest) and any(not os.path.lexists(p) for p in paths):
            paths = self.extract_virtual(paths, dest)      # dragged out of an archive: extract there
            if not paths:
                return
        if dest == "::trash":
            self.run_job("trash", [p for p in paths if os.path.lexists(p)])
            return
        if mods is None:
            mods = QApplication.keyboardModifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            mode = "copy"
        elif mods & Qt.KeyboardModifier.ShiftModifier:
            mode = "move"
        else:
            try:
                mode = "move" if os.stat(paths[0]).st_dev == os.stat(dest).st_dev else "copy"
            except OSError:
                mode = "copy"
        if mode == "move" and all(os.path.dirname(p.rstrip("/")) == dest.rstrip("/") for p in paths):
            return
        if any(p.rstrip("/") == dest.rstrip("/") for p in paths):
            return
        self.run_job(mode, paths, dest)

    def set_clipboard(self, paths, cut):
        if not paths:
            return
        md = clip_mime(paths, cut)
        self._own_clip = True
        QApplication.clipboard().setMimeData(md)
        self._own_clip = False
        for _w, p in all_panes():
            p.model.set_cut(paths if cut else [])

    def _clipboard_changed(self):
        if getattr(self, "_own_clip", False):
            return
        for p in self.panes():
            if p.model.cut:
                _paths, cut = self.clipboard_files()
                if not cut:
                    p.model.set_cut([])

    @staticmethod
    def clipboard_files():
        md = QApplication.clipboard().mimeData()
        if md is None or not md.hasUrls():
            return [], False
        paths = DV.paths_of_mime(md)                    # also items of a phone / camera
        cut = bytes(md.data("x-special/gnome-copied-files")).startswith(b"cut")
        return paths, cut

    def copy(self, cut=False):
        if self.loc and self.loc[0] in ("zip", "dev"):
            cut = False                        # read-only in there: Cut copies
        self.set_clipboard(self.selected_paths(), cut)

    def _clipboard_has_pasteable(self):
        paths, _cut = self.clipboard_files()
        if paths:
            return True
        md = QApplication.clipboard().mimeData()
        return bool(md and (md.hasImage() or (md.hasText() and md.text().strip())))

    def _paste_clipboard_content(self, dest):
        """M-105 #1: Paste clipboard image or plain text directly as a timestamped file."""
        from datetime import datetime
        from PyQt6.QtGui import QImage
        md = QApplication.clipboard().mimeData()
        if md is None or not dest or not os.path.isdir(dest) or md.hasUrls():
            return False
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        if md.hasImage():
            img = QImage(QApplication.clipboard().image())
            if img.isNull():
                return False
            out = core.unique_path(dest, f"Clipboard_{stamp}.png")
            try:
                if not img.save(out, "PNG"):
                    self.message("Paste", f"Could not save clipboard image to {out}.", "warning")
                    return False
            except OSError as ex:
                self.message("Paste", f"Could not save clipboard image.\n\n{ex}", "warning")
                return False
            try:
                st = os.lstat(out)
                self.record("create", [out], sizes={out: st.st_size}, mtimes={out: st.st_mtime_ns})
            except OSError:
                self.record("create", [out])
            self.reload(select=[out], edit=True)
            return True
        if md.hasText():
            txt = md.text()
            if not txt:
                return False
            out = core.unique_path(dest, f"Clipboard_{stamp}.txt")
            try:
                with open(out, "x", encoding="utf-8") as f:
                    f.write(txt)
            except OSError as ex:
                self.message("Paste", f"Could not save clipboard text.\n\n{ex}", "warning")
                return False
            try:
                st = os.lstat(out)
                self.record("create", [out], sizes={out: st.st_size}, mtimes={out: st.st_mtime_ns})
            except OSError:
                self.record("create", [out])
            self.reload(select=[out], edit=True)
            return True
        return False

    def paste(self, dest=None, done=None):
        dest = dest or self.current_dir()
        paths, cut = self.clipboard_files()
        if dest:
            paths = self.copy_from_device(paths, dest)     # copied on a phone / camera: copy out here
        if dest and any(not os.path.lexists(p) for p in paths):
            paths = self.extract_virtual(paths, dest)      # copied inside an archive: extract here
        paths = [p for p in paths if os.path.lexists(p)]
        if not dest or not paths:
            if dest and not cut and self._paste_clipboard_content(dest):
                if done:
                    done()
                return
            if done:
                done()
            return

        def after():
            if done:
                done()
            if cut:
                self._cut_done(paths)
        self.run_job("move" if cut else "copy", paths, dest, after)

    def _cut_done(self, paths):
        """A pasted Cut has ended.  Only what really moved leaves the clipboard (wave B2): after a
        cancel, a failure or a skipped item the items still at their old place stay cut, so a
        second Paste can finish the move; the clipboard is cleared only when all of them moved.
        A clipboard that holds something else by now is left alone."""
        now, still_cut = self.clipboard_files()
        if not still_cut or set(now) != set(paths):
            for _w, p in all_panes():
                p.model.set_cut([])
            return
        left = [p for p in paths if os.path.lexists(p)]
        if left:
            self.set_clipboard(left, True)
            return
        QApplication.clipboard().clear()
        for _w, p in all_panes():
            p.model.set_cut([])

    def paste_shortcut(self, dest=None):
        dest = dest or self.current_dir()
        paths, _ = self.clipboard_files()
        made = []
        for p in [p for p in paths if not DV.is_uri(p)]:
            try:
                link = core.unique_path(dest, os.path.basename(p.rstrip("/")) + " - Shortcut")
                os.symlink(p, link)
                made.append(link)
            except OSError as ex:
                self.message("File Explorer", f"Could not create the shortcut.\n\n{ex}", "error")
                break
        self.reload(select=made)

    def create_shortcut(self):
        made = []
        for e in self.selected_entries():
            try:
                link = core.unique_path(os.path.dirname(e.path), e.name + " - Shortcut")
                os.symlink(e.path, link)
                made.append(link)
            except OSError as ex:
                self.message("File Explorer", f"Could not create the shortcut.\n\n{ex}", "error")
                break
        self.reload(select=made)

    def copy_path(self, paths=None):
        paths = paths or self.selected_paths() or ([self.current_dir()] if self.current_dir() else [])
        if paths:
            QApplication.clipboard().setText("\n".join(f'"{p}"' for p in paths))

    def delete(self, permanent=False):
        paths = self.selected_paths()
        if self.loc[0] == "dev":
            self.dev_delete()                  # always asked: no Recycle Bin on a phone
            return
        if self.loc[0] == "trash":
            self.trash_delete()
            return
        if self.loc[0] in self.SPECIAL and self.loc[0] != "recent":
            return
        if self.loc[0] == "qa":
            self.unpin_many(paths)      # removes from the list only, the folders stay
            return
        if not paths:
            return
        if permanent:
            what = f"'{os.path.basename(paths[0])}'" if len(paths) == 1 else f"these {len(paths)} items"
            r = self.message("Delete File" if len(paths) == 1 else "Delete Multiple Items",
                             f"Are you sure you want to permanently delete {what}?", "warning",
                             QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if r != QMessageBox.StandardButton.Yes:
                return
            self.run_job("delete", paths)
            return
        to_trash, to_imm = XT.partition_trash_targets(self.cfg, paths)
        if to_imm:
            what = f"'{os.path.basename(to_imm[0])}'" if len(to_imm) == 1 else f"these {len(to_imm)} items"
            r = self.message("Delete File" if len(to_imm) == 1 else "Delete Multiple Items",
                             f"Recycle Bin is set to immediate deletion for this drive. Permanently delete {what}?",
                             "warning", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if r != QMessageBox.StandardButton.Yes:
                return
        if to_trash and self.cfg.get("confirm_trash", True):
            # "Display delete confirmation dialog" (Home > Delete menu switch)
            if len(to_trash) == 1:
                kind = "folder" if os.path.isdir(to_trash[0]) and not os.path.islink(to_trash[0]) else "file"
                title = "Delete Folder" if kind == "folder" else "Delete File"
                text = f"Are you sure you want to move this {kind} to the Recycle Bin?\n\n{os.path.basename(to_trash[0])}"
            else:
                title = "Delete Multiple Items"
                text = f"Are you sure you want to move these {len(to_trash)} items to the Recycle Bin?"
            r = self.message(title, text, "warning",
                             QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if r != QMessageBox.StandardButton.Yes:
                return
        if to_imm:
            self.run_job("delete", to_imm)
        if to_trash:
            self.run_job("trash", to_trash)

    def toggle_confirm_trash(self):
        self.cfg["confirm_trash"] = not self.cfg.get("confirm_trash", True)
        core.save_config(self.cfg)

    def rename_selected(self):
        if self.loc[0] == "pc" and self.feat("sidebar_edit"):
            d = self.pc.canvas.selected_drive()
            if d is not None:
                self.rename_drive(d)
            return
        v = self.view()
        idx = self.details.selectionModel().currentIndex()
        sel = self.selected_entries()
        if v is self.pc or not sel or not self.can_rename(sel):
            return                                   # the menu item is grey there
        if len(sel) > 1 and self.feat("batch_rename"):
            self.batch_rename()
            return
        if not idx.isValid() or self.model.entry(idx) not in sel:
            idx = self.model.index(self.model.row_of(sel[0].path), 0)
        v.setFocus()
        v.edit(self.model.index(idx.row(), 0))

    def rename_folder(self, path):
        """Rename a folder from the navigation pane (no inline editor there): a small dialog."""
        name, ok = QInputDialog.getText(self, "Rename", "New name of the folder:", text=os.path.basename(path.rstrip("/")))
        name = name.strip() if ok else ""
        if not name or name == os.path.basename(path.rstrip("/")):
            return
        e = core.make_entry(path)
        target = os.path.join(os.path.dirname(path.rstrip("/")), name)
        self.rename_entry(e, name)
        if os.path.isdir(target):
            self.nav.reload_children(os.path.dirname(path.rstrip("/")))
            if self.loc[0] == "dir" and (self.loc[1] == path or self.loc[1].startswith(path.rstrip("/") + "/")):
                self.navigate(("dir", target + self.loc[1][len(path.rstrip("/")):]), record=False)

    def can_rename(self, entries):
        """Rename works here: a place that lists real files (a folder, search results, Recent,
        Quick access) and only such files selected."""
        return bool(entries) and self.model.renamable and all(W.renamable_entry(e) for e in entries)

    def rename_entry(self, e, new):
        if "/" in new or new in (".", ".."):
            self.message("Rename", "A file name can't contain any of the following characters:\n/", "warning")
            return
        target = os.path.join(os.path.dirname(e.path), new)
        case_only = False
        if os.path.lexists(target):
            if core.is_case_only_rename(e.path, target):
                case_only = True
            else:
                self.message("Rename File", "There is already a file with the same name in this location.", "warning")
                return
        try:
            if case_only:
                done, errs = core.rename_pairs([(e.path, target)])
                if errs or not done:
                    raise OSError(errs[0] if errs else "Could not rename")
            else:
                os.rename(e.path, target)
        except OSError as ex:
            self.message("Rename", f"Could not rename {e.name}.\n\n{ex.strerror or ex}", "error")
            return
        folders = self.cfg.setdefault("folders", {})
        if e.is_dir and e.path in folders:
            folders[target] = folders.pop(e.path)
        pins = self.cfg["pins"]
        if e.path in pins:
            pins[pins.index(e.path)] = target
            self.nav_rebuild()
        self.record("rename", [(e.path, target)])
        if self.loc[0] in ("search", "recent"):      # a flat list: the row itself gets the new name
            r = self.model.row_of(e.path)
            if r >= 0:
                self.model.rows[r] = core.make_entry(target)
                self.model.dataChanged.emit(self.model.index(r, 0), self.model.index(r, self.model.columnCount() - 1))
                self.select_paths([target])
            return
        self.reload(select=[target])

    def _create(self, name, is_dir):
        cur = self.current_dir()
        if not cur:
            return
        path = core.unique_path(cur, name)
        try:
            if is_dir:
                os.mkdir(path)
            else:
                open(path, "x").close()
        except OSError as ex:
            self.message("Unable to create " + ("the folder" if is_dir else "the file"),
                         f"{ex.strerror or ex}", "error")
            return
        self.record("create", [path])
        self.reload(select=[path], edit=True)

    def new_folder(self):
        self._create("New folder", True)

    def new_text(self):
        self._create("New Text Document.txt", False)

    def zip_selected(self):
        """Send to > Compressed (zipped) folder: <name>.zip next to the items, named after the
        item that was right-clicked, then ready to be renamed."""
        paths = self.selected_paths()
        if not paths:
            return
        cur = self.model.entry(self.details.selectionModel().currentIndex())
        dest = AR.zip_name_for(paths, cur.path if cur is not None else None)
        ui = self.run_job("zip", paths, dest)

        def rename_it():
            made = [p for p in ui.job.created if os.path.lexists(p)]
            if made and not ui.job.cancelled and self.current_dir() == os.path.dirname(made[-1]):
                # rename mode only in a real Explorer view (the desktop has its own view)
                self.reload(select=made[-1:], edit=self.file_view() in (self.details, self.icons))
        ui.after = rename_it

    def extract_selected(self):
        """Extract All...: dialog for one archive; several go each to their own folder."""
        zips = [p for p in self.selected_paths() if AR.is_native(p) and not os.path.isdir(p)]
        if len(zips) > 1:
            return self.extract("folder", zips)
        if not zips:
            return
        d = PN.ExtractDialog(zips[0], self)
        if d.exec():
            self.extract_native(zips, d.dest(), "exact", show=d.show_files.isChecked())

    def transfer_to(self, mode):
        paths = self.selected_paths()
        if not paths:
            return
        dest = core.pick_folder(self, "Copy Items" if mode == "copy" else "Move Items",
                                self.current_dir() or core.HOME)
        if dest:
            self.remember_dest(dest)
            self.run_job(mode, paths, dest)

    def pin(self, path):
        self.pin_many([path])

    def pin_many(self, paths):
        pins, changed = self.cfg["pins"], False
        for p in paths:
            p = os.path.normpath(p) if p else p
            if p and p not in pins:
                pins.append(p)
                changed = True
        if changed:
            self._pins_changed()

    def unpin(self, path):
        self.unpin_many([path])

    def unpin_many(self, paths):
        pins = self.cfg["pins"]
        gone = [p for p in paths if p in pins]
        for p in gone:
            pins.remove(p)
        if gone:
            self._pins_changed()

    def pin_at(self, paths, pos=-1):
        """Pin folders at a place in the list; folders already pinned move there."""
        pins = self.cfg["pins"]
        paths = [os.path.normpath(p) for p in paths if p and (p in pins or os.path.isdir(p))]
        paths = list(dict.fromkeys(paths))
        if not paths:
            return
        before = list(pins)
        if pos < 0 or pos > len(pins):
            pos = len(pins)
        pos -= sum(1 for p in pins[:pos] if p in paths)
        pins[:] = [p for p in pins if p not in paths]
        pins[pos:pos] = paths
        if pins != before:
            self._pins_changed()

    def move_pin(self, path, delta):
        pins = self.cfg["pins"]
        if path in pins:
            i = pins.index(path)
            j = min(max(i + delta, 0), len(pins) - 1)
            if j != i:
                pins.insert(j, pins.pop(i))
                self._pins_changed()

    def _pin_actions(self, m, paths):
        """Pin / unpin entries of a menu for one or more folders."""
        pins = self.cfg["pins"]
        new = [p for p in paths if p not in pins]
        old = [p for p in paths if p in pins]
        if new:
            self.act(m, "Pin to Quick access", lambda: self.pin_many(new))      # symbol: menuglyphs
        if old:
            self.act(m, "Unpin from Quick access", lambda: self.unpin_many(old))

    def _pins_changed(self):
        pins_changed(self.cfg)

    def show_properties(self, paths=None, drive=None):
        if drive is not None and drive.get("device"):
            return self.device_properties(drive)
        if drive is None and not paths and self.loc and self.loc[0] == "dev":
            entries = self.dev_entries()
            if entries:
                self.dev_properties(entries)
            return
        if drive is None and not paths and self.loc and self.loc[0] == "zip":
            entries = [e for e in self.selected_entries() if isinstance(e, EF.ArcEntry)]
            if entries:
                self.zip_properties(entries)
            return
        if drive is None and not paths:
            paths = self.selected_paths()
            if not paths:
                if self.loc[0] == "pc":
                    drive = self.pc.canvas.selected_drive()
                    if drive is None:
                        core.system_info()
                        return
                elif self.loc[0] == "dir":
                    drive = self.drive_at(self.loc[1])
                    paths = [self.loc[1]]
                else:
                    return
        if drive is None and paths and len(paths) == 1:
            drive = self.drive_at(paths[0])
        extra = self.properties_extra if any(self.feat(k) for k in ("permissions", "media_info", "checksums",
                                                                   "tags", "menu_order")) else None
        W.PropertiesDialog(paths or [], drive, self, extra).exec()

    def select_all(self):
        if self.view() is not self.pc:
            self.view().selectAll()

    def select_none(self):
        self.details.selectionModel().clearSelection()

    def invert_selection(self):
        sm = self.details.selectionModel()
        for r in range(len(self.model.rows)):
            sm.select(self.model.index(r, 0),
                      QItemSelectionModel.SelectionFlag.Toggle | QItemSelectionModel.SelectionFlag.Rows)

    # ---------------------------------------------------------- keyboard
    def _view_key(self, e):
        k, m = e.key(), e.modifiers()
        ctrl = bool(m & Qt.KeyboardModifier.ControlModifier)
        shift = bool(m & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(m & Qt.KeyboardModifier.AltModifier)
        if k == Qt.Key.Key_Space and not (ctrl or alt or shift) and not self.typed and self.loc[0] != "pc":
            if self.feat("selection_mode"):
                self.toggle_selection_mode()
            else:
                self.quick_look()
            return True
        if self.feat("typeahead") and self.loc[0] != "pc":
            self._typeahead_key(e)
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if alt:
                self.show_properties()
            elif self.selected_entries():
                self.open_selected()
            return True
        if k == Qt.Key.Key_Backspace:
            self.go_back()
            return True
        if k == Qt.Key.Key_Delete:
            self.delete(permanent=shift)
            return True
        if k == Qt.Key.Key_F2:
            self.rename_selected()
            return True
        if k == Qt.Key.Key_Escape:
            if self.model.cut:
                QApplication.clipboard().clear()
                for _w, p in all_panes():
                    p.model.set_cut([])
            return False
        if ctrl and not alt:
            if k == Qt.Key.Key_C:
                self.copy_path() if shift else self.copy()
                return True
            if k == Qt.Key.Key_X:
                self.copy(cut=True)
                return True
            if k == Qt.Key.Key_V:
                self.paste()
                return True
            if k == Qt.Key.Key_A:
                self.select_all()
                return True
            if self.feat("undo") and k == Qt.Key.Key_Z:
                self.redo() if shift else self.undo()
                return True
            if self.feat("undo") and k == Qt.Key.Key_Y:
                self.redo()
                return True
            if self.feat("link_duplicate") and k == Qt.Key.Key_D and not shift:
                self.duplicate()
                return True
        return False

    # -------------------------------------------------------------- menus
    def _view_submenus(self, m):
        vm = m.addMenu("View")
        grp = QActionGroup(vm)
        for mode, text in VIEW_NAMES:
            a = self.act(vm, text, lambda mode=mode: self.set_view(mode), checked=self.view_mode == mode)
            grp.addAction(a)
        sm = m.addMenu("Sort by")
        for col, text in enumerate(["Name", "Date modified", "Type", "Size"]):
            self.act(sm, text, lambda col=col: self.sort_by(col=col), checked=self.model.sort_col == col)
        sm.addSeparator()
        self.act(sm, "Ascending", lambda: self.sort_by(desc=False), checked=not self.model.sort_desc)
        self.act(sm, "Descending", lambda: self.sort_by(desc=True), checked=self.model.sort_desc)
        sm.addSeparator()
        self.act(sm, "Folders first", self.toggle_folders_first, checked=self.cfg.get("folders_first", True))

    def _new_submenu(self, m):
        nm = m.addMenu("New")
        self.act(nm, "Folder", self.new_folder, icon_name="folder")
        nm.addSeparator()
        self.act(nm, "Text Document", self.new_text, icon_name="notepad_app")      # Notepad's own icon

    def _open_with_menu(self, m, path):
        """Open with: the registered apps, then "Choose another app" (openwith.py).
        With no registered app it is one item, "Open with..."."""
        apps = OW.registered_apps(OW.mime_of(path))
        if not apps:
            self.act(m, "Open with...", lambda: self.choose_app(path))
            return
        om = m.addMenu("Open with")
        for app in apps[:12]:
            a = self.act(om, app.name, lambda app=app: self._launch_app_file(app, path))
            a.setIcon(app.icon())
        om.addSeparator()
        self.act(om, "Choose another app", lambda: self.choose_app(path))

    def _launch_app_file(self, app, path):
        if OW.launch(app, [path]):
            if self.feat("recent"):
                XT.record_recent(self.cfg, path)
            core.record_recent_file(path)

    def choose_app(self, path, always=False):
        """"How do you want to open this file?": opens it with the chosen app (and makes that the
        default when "Always use this app" is ticked)."""
        return OW.choose(path, self, "open", always)

    # the Notepad app (nfua_common.apps: its folder, else its command)
    NOTEPAD = core.notepad_script()

    def _open_with_notepad(self, path):
        if core._spawn([self.NOTEPAD, path]):
            if self.feat("recent"):
                XT.record_recent(self.cfg, path)
            core.record_recent_file(path)

    def _notepad_edit(self, m, path):
        """'Edit with Notepad' for text files (scripts, configs, logs…).
        The Notepad clone is the nfua-notepad app."""
        if not os.path.isfile(self.NOTEPAD):
            return
        from PyQt6.QtCore import QMimeDatabase
        mt = QMimeDatabase().mimeTypeForFile(path)
        if mt.name() == "text/plain" or mt.inherits("text/plain"):
            self.act(m, "Edit with Notepad", lambda: self._open_with_notepad(path), icon_name="notepad_app")

    def _view_context(self, view, pos):
        idx = view.indexAt(pos)
        gpos = view.viewport().mapToGlobal(pos)
        entries = self.selected_entries() if idx.isValid() else []
        m = self.menu()
        loc = self.loc
        clip, _cut = self.clipboard_files()
        if loc[0] == "zip":
            self._zip_context(m, entries)
            m.exec(gpos)
            return
        if loc[0] == "dev":
            self._dev_context(m, entries)
            m.exec(gpos)
            return
        if loc[0] in ("trash", "net", "searches"):
            self._special_context(m, loc, entries)
            if not m.isEmpty():
                m.exec(gpos)
            return
        if entries:
            e = self.model.entry(idx) or entries[0]
            single = len(entries) == 1
            a = self.act(m, "Open", self.open_selected)
            f = a.font()
            f.setBold(True)
            a.setFont(f)
            if e.is_dir:
                if self.feat("tabs"):
                    self.act(m, "Open in new tab", lambda: [self.new_tab(("dir", x.path), switch=False)
                                                            for x in entries if x.is_dir][:10])
                self.act(m, "Open in new window", lambda: [open_window(self.cfg, ("dir", x.path))
                                                           for x in entries if x.is_dir][:5])
                self._pin_actions(m, [x.path for x in entries if x.is_dir])
                if single:
                    self.act(m, "Open in Terminal", lambda: core.open_terminal(e.path))
            elif single:
                self._notepad_edit(m, e.path)        # right under Open, then Open with (wave B2 M-45)
                self._open_with_menu(m, e.path)
            if loc[0] == "dir":
                if single and not e.is_dir and os.path.isfile(e.path):
                    self.act(m, "Quick Look", self.quick_look, shortcut="Ctrl+Space")
                if single and not e.is_dir and core.ext_of(e.name) in core.IMAGE_EXT and os.path.isfile(e.path):
                    self.act(m, "Set as desktop background", lambda p=e.path: self.set_desktop_wallpaper(p))
                    self.act(m, "Convert / Resize image...", lambda p=e.path: self.convert_resize_image(p))
                import resolve_convert as _rc
                if _rc.menu_enabled(self.cfg) and all(not x.is_dir and _rc.is_video_file(x.path) for x in entries):
                    self.act(m, "Convert for DaVinci Resolve...",
                             lambda ps=[x.path for x in entries]: self.convert_for_resolve(ps))
                has_media = (all(not x.is_dir and XT.is_media_file(x.path) for x in entries)
                             or (single and e.is_dir and XT.folder_has_media(e.path)))
                if has_media:
                    sample = e.path if not e.is_dir else None
                    prefer_audio = (not e.is_dir and core.ext_of(e.name) in core.AUDIO_EXT)
                    if single and e.is_dir:
                        first_m = XT.folder_media_files(e.path, cap_entries=40, max_depth=1, cap_total=1)
                        prefer_audio = bool(first_m and core.ext_of(os.path.basename(first_m[0])) in core.AUDIO_EXT)
                    pl = XT.resolve_media_player(sample, prefer_audio=prefer_audio)
                    if pl is not None:
                        pa = self.act(m, pl["label"], lambda ent=list(entries), pl=pl: XT.play_media_playlist(
                            [x.path for x in ent], pl))
                        if pl.get("icon") and not pl["icon"].isNull():
                            pa.setIcon(pl["icon"])
            arcs = [x for x in entries if not x.is_dir and (AR.is_native(x.name) or
                                                           self.feat("archives") and XT.is_archive(x.name))]
            if arcs:
                m.addSeparator()
                zip_only = all(AR.is_native(x.name) for x in arcs)
                stem = XT.archive_stem(e.name) if single else "each archive"
                if zip_only:
                    self.act(m, "Extract All...", self.extract_selected)
                self.act(m, "Extract here", lambda: self.extract("smart"))
                self.act(m, f"Extract to \"{stem}\\\"" if single else "Extract each to its own folder",
                         lambda: self.extract("folder"))
                if not (zip_only and single):
                    self.act(m, "Extract to...", lambda: self.extract("choose"))
            if single and core.usbwriter_args(e.path):     # nfua-usbwriter FILE, only while installed
                self.act(m, "Write to USB drive...", lambda: core._spawn(core.usbwriter_args(e.path)))
            if single and not e.is_dir and os.path.isfile(e.path):
                vpn_args = core.vpn_import_args(e.path)
                if vpn_args:
                    self.act(m, "Import VPN...", lambda a=vpn_args, p=e.path: core._spawn(
                        a, cwd=os.path.dirname(p) or core.HOME))
            if self.feat("iso_mount") and single and e.name.lower().endswith(XT.IMAGE_EXT):
                if XT.image_loop_devices(e.path):
                    self.act(m, "Unmount", lambda: self.unmount_image(e.path))
                else:
                    self.act(m, "Mount", lambda: self.mount_image(e.path), icon_name="disc_image")
            if loc[0] in ("search", "recent") and single:
                self.act(m, "Open file location", lambda: self.navigate(("dir", os.path.dirname(e.path)), select=[e.path]))
            if self.feat("service_menus"):
                self._service_menu(m, entries)
            if single and e.is_dir and loc[0] == "dir" and not e.link:
                m.addSeparator()                 # "Give access to" (the Sharing app, only when installed)
                SH.add_menu(m, e.path, self)
            m.addSeparator()
            send = m.addMenu("Send to")
            self.act(send, "Compressed (zipped) folder", self.zip_selected)
            if self.feat("archives"):
                if XT.SEVENZIP:                 # only while 7-Zip is installed
                    self.act(send, "7z archive", lambda: self.compress("7z"))
                self.act(send, "tar.gz archive", lambda: self.compress("tar.gz"))
            self.act(send, "Desktop (create shortcut)", lambda: self._shortcut_to_desktop(entries))
            self.act(send, "Start menu (pin)", lambda: self.pin_to_start([x.path for x in entries]), icon_name="start")
            self._phone_menu(send, entries)
            other = self.other_pane() if self.feat("split") else None
            if other is not None and other.loc and other.loc[0] == "dir":
                send.addSeparator()
                self.act(send, "Other pane (copy)", lambda: self.to_other_pane("copy"), shortcut="Shift+F5")
                self.act(send, "Other pane (move)", lambda: self.to_other_pane("move"), shortcut="Shift+F6")
            if self.feat("tags"):
                rm = m.addMenu("Rating")
                for n in range(6):
                    self.act(rm, ("\u2605" * n) if n else "No rating",
                             lambda n=n: self._rate([x.path for x in entries], n * 2))
            m.addSeparator()
            ro = loc[0] == "qa"
            self.act(m, "Cut", lambda: self.copy(cut=True), enabled=not ro)
            self.act(m, "Copy", self.copy)
            if single and e.is_dir:
                self.act(m, "Paste", lambda: self.paste(e.path), enabled=self._clipboard_has_pasteable())
            if self.feat("copy_move_menu"):
                self._dest_menu(m, "copy", "Copy to")
                if not ro:
                    self._dest_menu(m, "move", "Move to")
            m.addSeparator()
            if self.feat("link_duplicate") and loc[0] == "dir":
                self.act(m, "Duplicate", self.duplicate, shortcut="Ctrl+D")
                self.act(m, "Create link in...", self.link_to)
            self.act(m, "Create shortcut", self.create_shortcut, enabled=not ro)
            self.act(m, "Delete", lambda: self.delete(
                bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)),
                enabled=not ro or any(x.path in self.cfg["pins"] for x in entries))
            self.act(m, "Rename..." if len(entries) > 1 and self.feat("batch_rename") else "Rename",
                     self.rename_selected, enabled=self.can_rename(entries))
            m.addSeparator()
            self.act(m, "Copy as path", self.copy_path)
            self.act(m, "Properties", self.show_properties)
        else:
            self._view_submenus(m)
            self.act(m, "Refresh", self.refresh)
            if self.feat("undo"):
                self._undo_actions(m)
            if loc[0] == "dir":
                m.addSeparator()
                if loc[1] in self.cfg["pins"]:
                    self.act(m, "Unpin this folder from Quick access", lambda: self.unpin(loc[1]))
                else:
                    self.act(m, "Pin this folder to Quick access", lambda: self.pin(loc[1]))
                m.addSeparator()
                self.act(m, "Paste", self.paste, enabled=self._clipboard_has_pasteable())
                self.act(m, "Paste shortcut", self.paste_shortcut, enabled=bool(clip))
                self.act(m, "Open in Terminal", lambda: core.open_terminal(loc[1]))
                m.addSeparator()
                self._new_submenu(m)
                m.addSeparator()
                self.act(m, "Properties", lambda: self.show_properties([loc[1]]))
        if self.feat("menu_order"):
            self.arrange_menu(m, "items" if entries else "background")
        m.exec(gpos)

    def _rate(self, paths, value):
        for p in paths:
            try:
                XT.set_rating(p, value)
            except OSError:
                pass
        for _w, p in all_panes():
            p.model.forget_tags(paths)
        self.info_timer.start(50)

    def _undo_actions(self, m):
        from explorer_features import UNDO
        m.addSeparator()
        self.act(m, "Undo " + XT.UndoStack.describe(UNDO.done[-1]) if UNDO.done else "Undo", self.undo,
                 enabled=bool(UNDO.done), shortcut="Ctrl+Z")
        self.act(m, "Redo " + XT.UndoStack.describe(UNDO.undone[-1]) if UNDO.undone else "Redo", self.redo,
                 enabled=bool(UNDO.undone), shortcut="Ctrl+Y")

    def _special_context(self, m, loc, entries):
        if loc[0] == "trash":
            if entries:
                self.act(m, "Restore", lambda: self.trash_restore(entries))
                self.act(m, "Delete permanently", lambda: self.trash_delete(entries), shortcut="Del")
                m.addSeparator()
                self.act(m, "Properties", lambda: self.show_properties([entries[0].path]))
            else:
                self.act(m, "Refresh", self.refresh)
                m.addSeparator()
                self.act(m, "Restore all items", lambda: self.trash_restore(list(self.model.rows)),
                         enabled=bool(self.model.rows))
                self.act(m, "Empty Recycle Bin", self.trash_empty, enabled=bool(self.model.rows))
                m.addSeparator()
                self.act(m, "Properties", self.show_recycle_bin_properties)
        elif loc[0] == "net":
            if entries:
                self.act(m, "Open", lambda: self.open_entry(entries[0]))
                if self.feat("tabs"):
                    self.act(m, "Open in new tab", lambda: self._net_in_tab(entries[0]))
            else:
                self.act(m, "Refresh", self.refresh)
        elif loc[0] == "searches" and entries:
            i = int(entries[0].path.rsplit(":", 1)[1])
            self.act(m, "Open", lambda: self.open_saved_search(i))
            self.act(m, "Delete", lambda: (self.delete_saved_search(i), self.refresh()))

    def _net_in_tab(self, e):
        tab = self.new_tab(self.loc, switch=True)
        if tab is not None:
            self.open_entry(e)

    def _phone_menu(self, send, entries):
        """Send to > Phone (Phone Link, only while installed; files only; one entry per phone
        when several are connected)."""
        import phonesend
        files = [x.path for x in entries if not x.is_dir and os.path.isfile(x.path)]
        if not files or len(files) != len(entries) or not phonesend.available():
            return
        found = phonesend.phones()
        if len(found) > 1:
            sub = send.addMenu("Phone")             # entries: act() keeps a "&" in a phone's name
            for dev_id, name in found:
                self.act(sub, name, lambda d=dev_id: self.send_to_phone(files, d))
        else:
            self.act(send, "Phone", lambda: self.send_to_phone(files))

    def send_to_phone(self, files, to=None):
        import phonesend

        def done(err):
            if err:
                self.message("Send to Phone", str(err), "warning")
        core.run_async(lambda: phonesend.send(files, to), done)

    def _shortcut_to_desktop(self, entries):
        desk = os.path.join(core.HOME, "Desktop")
        for e in entries:
            try:
                os.symlink(e.path, core.unique_path(desk, e.name + " - Shortcut"))
            except OSError as ex:
                self.message("File Explorer", f"Could not create the shortcut.\n\n{ex}", "error")
                break

    def pin_to_start(self, paths):
        """Send to > Start menu (pin): hand every path to the Start menu's own pin command
        (core.start_pin_command).  The first one that cannot be run or fails gets the error
        box and ends it; nothing else is tried and no file of the Start menu is touched here."""
        cmd = core.start_pin_command(self.cfg)
        for p in paths:
            why = None
            if not cmd:
                why = "No pin command is set (start_pin_command)."
            else:
                try:
                    r = subprocess.run(cmd + [p], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True, errors="replace", timeout=15)
                    if r.returncode != 0:
                        said = (r.stdout or "").strip().splitlines()
                        why = said[-1][:300] if said else "The Start menu's pin command failed (exit code %d)." % r.returncode
                except subprocess.TimeoutExpired:
                    why = "The Start menu did not answer."
                except OSError as ex:
                    why = "The Start menu's pin command could not be run.\n%s" % ex
            if why:
                self.message("File Explorer", "Could not pin \"%s\" to the Start menu.\n\n%s"
                             % (os.path.basename(p.rstrip("/")) or p, why), "error")
                return False
        return True

    def _drive_actions(self, m, d):
        if d.get("device"):
            return self.device_actions(m, d)
        if d.get("locked"):
            a = self.act(m, "Unlock Drive...", lambda: self.unlock_encrypted_drive(d))
            f = a.font()
            f.setBold(True)
            a.setFont(f)
            self.act(m, "Unlock Drive in new window...", lambda: self.unlock_encrypted_drive(d, new_window=True))
            m.addSeparator()
            self.act(m, "Properties", lambda: self.show_properties(drive=d))
            return
        a = self.act(m, "Open", lambda: self.open_drive(d))
        f = a.font()
        f.setBold(True)
        a.setFont(f)
        self.act(m, "Open in new window", lambda: self.open_drive(d, new_window=True))
        mount = d.get("mount")
        if mount:
            self._pin_actions(m, [mount])
            self.act(m, "Open in Terminal", lambda: core.open_terminal(mount), enabled=d["mounted"])
        m.addSeparator()
        if d.get("mapped"):                 # Map network drive: the way back
            self.act(m, "Disconnect", lambda: self.disconnect_mapped([d["key"]]))
        elif not d["network"] and d["kind"] != "os":
            if d["mounted"] or d.get("kind") == "optical":
                self.act(m, "Eject", lambda: self.eject_drive(d))
            else:
                self.act(m, "Mount", lambda: self.open_drive(d))
        if d.get("key") != "/" and d.get("kind") != "os":
            self.act(m, "Change drive letter...", lambda: self.change_drive_letter(d))
        if not d.get("network") and d["kind"] in ("fixed", "usb") and d.get("dev"):
            self.act(m, "Mount automatically at startup...", lambda: core.open_diskmgmt_properties(d["dev"]))
        if mount:
            clip, _ = self.clipboard_files()
            self.act(m, "Paste", lambda: self.paste(mount), enabled=bool(clip) and d["mounted"])
            self.act(m, "Copy as path", lambda: self.copy_path([mount]))
        m.addSeparator()
        if core.can_clean(d):               # nfua-cleanup --drive <mount>, only while it is installed
            self.act(m, "Disk Cleanup", lambda: core.disk_cleanup(mount))
        self._format_action(m, d, "Format...")
        self.act(m, "Properties", lambda: self.show_properties(drive=d))

    def _pc_context(self, d, gpos):
        m = self.menu()
        if d and d.get("device"):
            self.device_actions(m, d)
            if self.feat("menu_order"):
                self.arrange_menu(m, "device")
        elif d:
            self._drive_actions(m, d)
            if self.feat("sidebar_edit"):
                self.act(m, "Rename", lambda: self.rename_drive(d), shortcut="F2")
                hidden = d.get("key") in self.cfg.get("hidden_drives", [])
                self.act(m, "Show this drive" if hidden else "Hide this drive",
                         lambda: self.hide_drive(d, not hidden))
            if self.feat("menu_order"):
                self.arrange_menu(m, "drive")
        else:
            self.act(m, "Refresh", self.refresh)
            if self.feat("sidebar_edit") and self.cfg.get("hidden_drives"):
                self.act(m, "Show hidden drives", self.toggle_show_hidden_drives,
                         checked=self.cfg.get("show_hidden_drives", False))
            m.addSeparator()
            self.act(m, "Map network drive...", self.map_network_drive)
            self.act(m, "Disconnect network drive...", self.disconnect_network_drive,
                     enabled=bool(NM.mappings(self.cfg)))
            m.addSeparator()
            self.act(m, "Open Settings", core.open_settings)
            self.act(m, "Properties", lambda: core.system_info())
        m.exec(gpos)

    def _nav_context(self, node, gpos):
        m = self.menu()
        kind = node["kind"]
        if kind == "sep":
            self.act(m, "Remove separator", lambda: self.remove_separator(node["index"]))
            m.exec(gpos)
            return
        if kind == "saved":
            self.act(m, "Open", lambda: self.open_saved_search(node["index"]))
            self.act(m, "Delete", lambda: self.delete_saved_search(node["index"]))
            m.exec(gpos)
            return
        if kind == "loc":
            loc = W.NavPane._loc_of(node)
            self.act(m, "Open", lambda: self.navigate(loc))
            if self.feat("tabs"):
                self.act(m, "Open in new tab", lambda: self.new_tab(loc, switch=False))
            self.act(m, "Open in new window", lambda: open_window(self.cfg, loc))
            if loc == ("trash",):
                m.addSeparator()
                self.act(m, "Empty Recycle Bin", self.trash_empty)
                self.act(m, "Properties", self.show_recycle_bin_properties)
            if loc == ("recent",):
                m.addSeparator()
                self.act(m, "Clear recent files", lambda: (XT.clear_recent(self.cfg), self._reload_everywhere()))
            m.exec(gpos)
            return
        if kind == "drive" and node["drive"].get("device"):
            self.device_actions(m, node["drive"])
            if self.feat("menu_order"):
                self.arrange_menu(m, "device")
        elif kind == "drive":
            self._drive_actions(m, node["drive"])
            if self.feat("sidebar_edit"):
                m.addSeparator()
                self.act(m, "Rename", lambda: self.rename_drive(node["drive"]))
                self.act(m, "Hide this drive", lambda: self.hide_drive(node["drive"], True))
            if self.feat("menu_order"):
                self.arrange_menu(m, "drive")
        elif kind == "dir":
            path = node["path"]
            a = self.act(m, "Open", lambda: self._nav_clicked(node))
            f = a.font()
            f.setBold(True)
            a.setFont(f)
            if self.feat("tabs"):
                self.act(m, "Open in new tab", lambda: self.new_tab(("dir", path), switch=False))
            self.act(m, "Open in new window", lambda: open_window(self.cfg, ("dir", path)))
            self._pin_actions(m, [path])
            if node.get("pinned"):
                pins = self.cfg["pins"]
                i = pins.index(path) if path in pins else -1
                self.act(m, "Move up", lambda: self.move_pin(path, -1), enabled=i > 0)
                self.act(m, "Move down", lambda: self.move_pin(path, 1), enabled=0 <= i < len(pins) - 1)
                if self.feat("sidebar_edit"):
                    self.act(m, "Rename...", lambda: self.rename_pin(path))
                    self.act(m, "Add separator below", lambda: self.add_separator(path))
            if not node.get("pinned"):           # a folder in the tree: renames the folder itself
                self.act(m, "Rename", lambda: self.rename_folder(path), enabled=os.path.isdir(path) and path != "/")
            self.act(m, "Open in Terminal", lambda: core.open_terminal(path))
            m.addSeparator()
            clip, _ = self.clipboard_files()
            self.act(m, "Paste", lambda: self.paste(path), enabled=self._clipboard_has_pasteable())
            self.act(m, "Copy as path", lambda: self.copy_path([path]))
            m.addSeparator()
            self.act(m, "Properties", lambda: self.show_properties([path]))
        else:
            self.act(m, "Open", lambda: self.navigate(node))
            if self.feat("tabs"):
                self.act(m, "Open in new tab", lambda: self.new_tab(W.NavPane._loc_of(node), switch=False))
            self.act(m, "Open in new window", lambda: open_window(self.cfg, W.NavPane._loc_of(node)))
            if kind == "qa" and self.feat("sidebar_edit"):
                self.act(m, "Add separator", lambda: self.add_separator())
            if kind == "pc" and core.can_manage():
                m.addSeparator()
                self.act(m, "Manage", core.open_manage, icon_name="admin_shield")      # Computer Management
            if kind == "pc" and self.feat("sidebar_edit") and self.cfg.get("hidden_drives"):
                self.act(m, "Show hidden drives", self.toggle_show_hidden_drives,
                         checked=self.cfg.get("show_hidden_drives", False))
            if kind == "qa" and self.current_dir():
                cur = self.current_dir()
                m.addSeparator()
                if cur in self.cfg["pins"]:
                    self.act(m, "Unpin current folder from Quick access", lambda: self.unpin(cur))
                else:
                    self.act(m, "Pin current folder to Quick access", lambda: self.pin(cur), icon_name="pin")
            if kind == "pc":
                m.addSeparator()
                self.act(m, "Properties", lambda: core.system_info())      # the System page
        m.exec(gpos)

    def _recent_menu(self):
        m = self.menu()
        for i in range(len(self.history) - 1, -1, -1):
            loc = self.history[i]

            def go(i=i):
                self.hindex = i
                self.navigate(self.history[i], record=False)
            self.act(m, self.loc_title(loc), go, checked=(i == self.hindex), icon_name=None)
        m.exec(self.b_back.mapToGlobal(QPoint(0, self.b_back.height() - 6)))

    def _address_history_menu(self, gpos):
        m = self.menu()
        paths = [p for p in self.cfg["address_history"] if os.path.isdir(p)]
        if not paths:
            paths = [l[1] for l in reversed(self.history) if l[0] == "dir"]
            paths = list(dict.fromkeys(paths))[:12]
        for p in paths:
            self.act(m, p, lambda p=p: self.navigate(("dir", p)), icon_name=self.loc_icon(("dir", p)))
        if not paths:
            self.act(m, "(empty)", enabled=False)
        m.setMinimumWidth(self.addr.width())
        m.exec(gpos)

    def _crumb_menu(self, loc, gpos):
        m = self.menu()
        if loc is None:
            self.act(m, "Quick access", lambda: self.navigate(QA), icon_name="quick_access")
            self.act(m, "This PC", lambda: self.navigate(PC), icon_name="this_pc")
            m.addSeparator()
            for p in self.cfg["pins"]:
                if p == W.SEPARATOR:            # a line among the pins, not a folder (wave B2)
                    m.addSeparator()
                    continue
                self.act(m, self.cfg.get("pin_names", {}).get(p) or os.path.basename(p.rstrip("/")) or p,
                         lambda p=p: self.navigate(("dir", p)), icon_name=core.icon_name_for(p, True))
        elif loc[0] == "pc":
            for d in self.all_drives():
                self.act(m, d["name"], lambda d=d: self.open_drive(d), icon_name=self.drive_icon(d))
        elif loc[0] == "dir":
            subs = core.list_subdirs(loc[1], self.cfg["show_hidden"])[:60]
            for p in subs:
                self.act(m, os.path.basename(p), lambda p=p: self.navigate(("dir", p)),
                         icon_name=core.icon_name_for(p, True))
            if not subs:
                self.act(m, "(empty)", enabled=False)
        else:
            return
        m.exec(gpos)

    def _qat(self, which):
        if which == "props":
            self.show_properties()
        elif which == "newfolder":
            self.new_folder()

    def set_edition(self, full):
        apply_features(self.cfg, {k: bool(full) for k in F.KEYS})

    def choose_features(self):
        d = F.FeaturesDialog(self.cfg, self)
        if d.exec():
            apply_features(self.cfg, d.values())

    def tab_menu(self, tab, gpos):
        m = self.menu()
        loc = self.loc
        in_dir = loc[0] == "dir"
        sel = self.selected_entries()
        drive = self.pc.canvas.selected_drive() if loc[0] == "pc" else (self.drive_at(loc[1]) if in_dir else None)
        clip, _ = self.clipboard_files()
        if tab == "edition":
            ed = F.edition(self.cfg)
            self.act(m, "Simple edition", lambda: self.set_edition(False), checked=ed == "simple")
            self.act(m, "Full edition", lambda: self.set_edition(True), checked=ed == "full")
            m.addSeparator()
            self.act(m, "Choose features...", self.choose_features)
            self.header.open_tab = tab
            self.header.update()
            m.exec(gpos)
            self.header.open_tab = None
            self.header.update()
            return
        if tab == "?":
            ic = icon("app")
            if ic.isNull():
                ic = self.windowIcon()
            dlg = ExplorerAboutDialog(self, ic)
            try:
                dlg.exec()
            finally:
                dlg._unwatch()
                dlg.setParent(None)
                dlg.deleteLater()
            return
        if tab == "File":
            self.act(m, "Open new window", lambda: open_window(self.cfg, loc if loc[0] != "search" else PC), shortcut="Ctrl+N")
            if self.feat("tabs"):
                self.act(m, "Open new tab", lambda: self.new_tab(loc if loc[0] != "search" else PC, switch=True),
                         shortcut="Ctrl+T")
                self.act(m, "Close tab", self.close_tab, enabled=len(self.tabs) > 1)
            self.act(m, "Open terminal here", lambda: core.open_terminal(self.current_dir() or core.HOME))
            m.addSeparator()
            self.act(m, "Hidden items", lambda: self.toggle_opt("show_hidden"), checked=self.cfg["show_hidden"])
            self.act(m, "File name extensions", lambda: self.toggle_opt("show_ext"), checked=self.cfg["show_ext"])
            m.addSeparator()
            # the same as its shortcut Ctrl+W: closes the tab (the window with its last tab)
            self.act(m, "Close", self.close_tab if self.feat("tabs") else self.close, shortcut="Ctrl+W")
        elif tab == "Computer":
            # the selected drive (or item); System properties is the whole PC
            in_pc = loc[0] == "pc"
            self.act(m, "Properties", (lambda: self.show_properties(drive=drive)) if in_pc else self.show_properties,
                     enabled=bool(drive) or not in_pc)
            self.act(m, "Open", lambda: self.open_drive(drive), enabled=bool(drive))
            m.addSeparator()
            self.act(m, "Map network drive...", self.map_network_drive)
            self.act(m, "Disconnect network drive...", self.disconnect_network_drive,
                     enabled=bool(NM.mappings(self.cfg)))
            m.addSeparator()
            self.act(m, "Open Settings", core.open_settings)
            self.act(m, "System properties", lambda: core.system_info())
            if core.can_manage():
                self.act(m, "Manage", core.open_manage, icon_name="admin_shield")      # Computer Management
        elif tab == "Home":
            cur = self.current_dir()
            self.act(m, "Pin to Quick access", lambda: self.pin(sel[0].path if sel and sel[0].is_dir else cur),
                     enabled=bool((sel and sel[0].is_dir) or cur))
            if self.feat("undo"):
                self._undo_actions(m)
                m.addSeparator()
            self.act(m, "Copy", self.copy, enabled=bool(sel), shortcut="Ctrl+C")
            self.act(m, "Paste", self.paste, enabled=in_dir and self._clipboard_has_pasteable(), shortcut="Ctrl+V")
            self.act(m, "Cut", lambda: self.copy(cut=True), enabled=bool(sel) and in_dir, shortcut="Ctrl+X")
            self.act(m, "Copy path", self.copy_path, shortcut="Ctrl+Shift+C")
            self.act(m, "Paste shortcut", self.paste_shortcut, enabled=in_dir and bool(clip))
            m.addSeparator()
            if self.feat("copy_move_menu"):
                self._dest_menu(m, "move", "Move to").setEnabled(bool(sel) and loc[0] != "qa")
                self._dest_menu(m, "copy", "Copy to")
            else:
                self.act(m, "Move to...", lambda: self.transfer_to("move"), enabled=bool(sel) and loc[0] != "qa")
                self.act(m, "Copy to...", lambda: self.transfer_to("copy"), enabled=bool(sel))
            if self.feat("link_duplicate"):
                self.act(m, "Duplicate", self.duplicate, enabled=bool(sel) and in_dir, shortcut="Ctrl+D")
                self.act(m, "Create link in...", self.link_to, enabled=bool(sel))
            self.act(m, "Delete", self.delete, enabled=bool(sel), shortcut="Del")
            self.act(m, "Permanently delete", lambda: self.delete(True), enabled=bool(sel) and loc[0] != "qa", shortcut="Shift+Del")
            self.act(m, "Show recycle confirmation", self.toggle_confirm_trash,
                     checked=self.cfg.get("confirm_trash", True))
            self.act(m, "Rename", self.rename_selected, enabled=self.can_rename(self.selected_entries()), shortcut="F2")
            m.addSeparator()
            self.act(m, "New folder", self.new_folder, enabled=in_dir, shortcut="Ctrl+Shift+N", icon_name="folder")
            self.act(m, "New text document", self.new_text, enabled=in_dir, icon_name="file_txt")
            m.addSeparator()
            self.act(m, "Properties", self.show_properties, shortcut="Alt+Return")
            self.act(m, "Open", self.open_selected, enabled=bool(sel), shortcut="Return")
            m.addSeparator()
            self.act(m, "Select all", self.select_all, shortcut="Ctrl+A")
            self.act(m, "Select none", self.select_none)
            self.act(m, "Invert selection", self.invert_selection)
            if self.feat("selection_mode"):
                self.act(m, "Selection mode", self.toggle_selection_mode, checked=self.selection_mode,
                         shortcut="Space")
        elif tab == "Share":
            self.act(m, "Zip", self.zip_selected, enabled=bool(sel))
            if self.feat("archives"):
                if XT.SEVENZIP:
                    self.act(m, "7z archive", lambda: self.compress("7z"), enabled=bool(sel) and in_dir)
                self.act(m, "tar.gz archive", lambda: self.compress("tar.gz"), enabled=bool(sel) and in_dir)
                arch = any(XT.is_archive(e.name) and not e.is_dir for e in sel)
                self.act(m, "Extract all", self.extract_selected,
                         enabled=any(AR.is_native(e.name) and not e.is_dir for e in sel))
                self.act(m, "Extract here", lambda: self.extract("smart"), enabled=arch)
                self.act(m, "Extract to folder", lambda: self.extract("folder"), enabled=arch)
                self.act(m, "Extract to...", lambda: self.extract("choose"), enabled=arch)
            else:
                self.act(m, "Extract all", self.extract_selected,
                         enabled=any(e.name.lower().endswith(".zip") for e in sel))
            m.addSeparator()
            self.act(m, "Copy path", self.copy_path)
            self.act(m, "Create shortcut on Desktop", lambda: self._shortcut_to_desktop(sel), enabled=bool(sel))
        elif tab == "View":
            self.act(m, "Navigation pane", self.toggle_nav, checked=self.nav.isVisible())
            if self.info is not None:
                self.act(m, "Details pane", self.toggle_info, checked=self.info.isVisible(), shortcut="Alt+P")
            if self.vsplit is not None:
                self.act(m, "Terminal", self.toggle_terminal,
                         checked=self.terminal is not None and self.terminal.isVisible(), shortcut="F4")
            if self.feat("split"):
                self.act(m, "Split view", self.toggle_split, checked=self.other_pane() is not None, shortcut="F3")
            if self.feat("selection_mode"):
                self.act(m, "Selection mode", self.toggle_selection_mode, checked=self.selection_mode)
            m.addSeparator()
            grp = QActionGroup(m)
            for i, (mode, text) in enumerate(VIEW_NAMES):
                a = self.act(m, text, lambda mode=mode: self._view_tab_view(mode), checked=self.view_mode == mode,
                             shortcut=f"Ctrl+Shift+{i + 1}", enabled=loc[0] != "pc")
                grp.addAction(a)
            m.addSeparator()
            sm = m.addMenu("Sort by")
            sm.setEnabled(loc[0] != "pc")
            for col, text in enumerate(["Name", "Date modified", "Type", "Size"]):
                self.act(sm, text, lambda col=col: self._view_tab_sort(col=col), checked=self.model.sort_col == col)
            sm.addSeparator()
            self.act(sm, "Ascending", lambda: self._view_tab_sort(desc=False), checked=not self.model.sort_desc)
            self.act(sm, "Descending", lambda: self._view_tab_sort(desc=True), checked=self.model.sort_desc)
            sm.addSeparator()
            self.act(sm, "Folders first", self.toggle_folders_first, checked=self.cfg.get("folders_first", True))
            self.act(m, "Apply to all folders", self.apply_to_all_folders, enabled=loc[0] != "pc")
            self.act(m, "Reset this folder", self.reset_folder_view,
                     enabled=bool(self._folder_settings()))
            m.addSeparator()
            self.act(m, "File name extensions", lambda: self.toggle_opt("show_ext"), checked=self.cfg["show_ext"])
            self.act(m, "Hidden items", lambda: self.toggle_opt("show_hidden"), checked=self.cfg["show_hidden"], shortcut="Ctrl+H")
            self.act(m, "Folder previews", lambda: self.toggle_opt("folder_previews"),
                     checked=self.cfg.get("folder_previews", True))
            if self.feat("expand_folders") and self.view_mode == "details" and in_dir:
                self.act(m, "Collapse all folders", lambda: (self.model.reset_expanded(), self.model.refilter()),
                         enabled=bool(self.model.expanded))
            if self.feat("sidebar_edit") and self.cfg.get("hidden_drives"):
                self.act(m, "Hidden drives", self.toggle_show_hidden_drives,
                         checked=self.cfg.get("show_hidden_drives", False))
            m.addSeparator()
            self.act(m, "Options", lambda: show_options(self.cfg, "view", self))
            self.act(m, "Refresh", self.refresh, shortcut="F5")
        elif tab == "Search":
            p = self.pane
            flt = getattr(p, "search_filters", {}) or {}
            if self.feat("search_filters"):
                for key, title, opts in (("kind", "Kind", PN.KINDS), ("date", "Date modified", PN.DATES),
                                         ("size", "Size", PN.SIZES)):
                    sub = m.addMenu((title + (": " + opts.get(flt.get(key), "") if flt.get(key) else "")).replace("&", "&&"))
                    for val, text in opts.items():
                        self.act(sub, text, lambda key=key, val=val: self.set_search_filter(key, val),
                                 checked=(flt.get(key) or "") == val)
                self.act(m, "Clear filters", lambda: (setattr(p, "search_filters", {}), self.apply_search_filters()),
                         enabled=any(flt.values()))
            if self.feat("content_search"):
                m.addSeparator()
                self.act(m, "Search in file contents", self.toggle_content_search,
                         checked=getattr(p, "search_contents", False))
            if self.feat("saved_searches"):
                m.addSeparator()
                self.act(m, "Save search...", self.save_search)
            m.addSeparator()
            self.act(m, "Close search", self.go_up)
        elif tab == "Compressed Folder Tools":
            self.act(m, "Extract all", self.zip_extract_all)
            self.act(m, "Extract the selected items...", self.zip_extract_selected, enabled=bool(sel))
            self.act(m, "Extract this folder...", self.zip_extract_selected, enabled=not sel)
        elif tab == "Recycle Bin Tools":
            self.act(m, "Empty Recycle Bin", self.trash_empty, enabled=bool(self.model.rows))
            self.act(m, "Restore all items", lambda: self.trash_restore(list(self.model.rows)),
                     enabled=bool(self.model.rows))
            self.act(m, "Restore the selected items", self.trash_restore, enabled=bool(sel))
        elif tab == "Drive Tools" and drive and drive.get("device"):
            self.act(m, "Open", lambda: self.open_drive(drive), enabled=loc[0] == "pc")
            if DV.import_args(drive["device"]):
                self.act(m, "Import pictures and videos", lambda: self.device_import(drive["device"]))
            m.addSeparator()
            self.act(m, "Properties", lambda: self.show_properties(drive=drive))
        elif tab == "Drive Tools" and drive and drive.get("locked"):
            self.act(m, "Unlock Drive...", lambda: self.unlock_encrypted_drive(drive))
            m.addSeparator()
            self.act(m, "Properties", lambda: self.show_properties(drive=drive))
        elif tab == "Drive Tools" and drive:
            self.act(m, "Open", lambda: self.open_drive(drive), enabled=loc[0] == "pc")
            if drive.get("mapped"):             # a mapped folder / share: the way back, as in its menu
                self.act(m, "Disconnect", lambda: self.disconnect_mapped([drive["key"]]))
            elif not drive["network"] and drive["kind"] != "os":
                if drive["mounted"] or drive.get("kind") == "optical":
                    self.act(m, "Eject", lambda: self.eject_drive(drive))
                else:
                    self.act(m, "Mount", lambda: self.open_drive(drive))
            if drive.get("mount"):
                self.act(m, "Open in Terminal", lambda: core.open_terminal(drive["mount"]), enabled=drive["mounted"])
            if core.can_clean(drive):
                self.act(m, "Cleanup", lambda: core.disk_cleanup(drive["mount"]))
            self._format_action(m, drive, "Format")
            m.addSeparator()
            self.act(m, "Properties", lambda: self.show_properties(drive=drive))
        if m.isEmpty():
            return
        self.header.open_tab = tab
        self.header.update()
        m.exec(gpos)
        self.header.open_tab = None
        self.header.update()


ABOUT_FEATURES = (
    "Tabbed browsing, split dual-pane view, Quick Access pins, and clickable breadcrumb bar",
    "Background copy and move queues with pause, speed display, and per-file conflict resolution",
    "Create and extract ZIP, 7z, and TAR archives; browse inside archives like folders",
    "Instant search across folders or This PC, batch rename, Convert / Resize image, and Quick Look",
)

ABOUT_SHORTCUTS = (
    ("Alt+Left / Alt+Right", "Back / forward (also Backspace and mouse side buttons)"),
    ("Alt+Up", "Up one folder (or double-click empty space)"),
    ("Ctrl+L / Alt+D", "Edit address bar"),
    ("Ctrl+E / Ctrl+F / Ctrl+I", "Focus search box / open local filter"),
    ("F5 / Ctrl+R", "Refresh folder"),
    ("Ctrl+N / Ctrl+T / Ctrl+W", "New window / new tab / close tab (Ctrl+Shift+T: reopen)"),
    ("Ctrl+Tab / Ctrl+Shift+Tab", "Next / previous tab (Alt+1..9: jump to tab)"),
    ("F2 / Ctrl+Shift+N", "Rename (batch rename if multiple) / new folder"),
    ("Del / Shift+Del", "Move to Recycle Bin / delete permanently"),
    ("Ctrl+C / Ctrl+X / Ctrl+V", "Copy / cut / paste (Ctrl+Shift+C: copy path)"),
    ("Ctrl+Z / Ctrl+Y / Ctrl+D", "Undo / redo file action / duplicate"),
    ("Alt+Enter / Ctrl+A", "Properties / select all"),
    ("Ctrl+H / Ctrl+Shift+1..6", "Hidden items / switch view mode (Ctrl+Wheel: zoom)"),
    ("Ctrl+Space / Alt+P", "Quick Look preview / toggle Details pane"),
    ("F3 / F4 / F11", "Toggle split view / embedded terminal / maximize"),
    ("Shift+F5 / Shift+F6", "Copy / move to the other split pane"),
)


class ExplorerAboutDialog(_nabout.AboutDialog):
    """Standard About & Keyboard Shortcuts dialog styled against Explorer's app-wide sheet."""

    def __init__(self, parent=None, icon_arg=None):
        super().__init__(
            parent=parent,
            title="File Explorer",
            summary="Fast, native tabbed file manager for NFUA OS with archive, search, and media tools.",
            features=ABOUT_FEATURES,
            shortcuts=ABOUT_SHORTCUTS,
            icon=icon_arg,
            dark=(look.K.mode == "dark"),
            which="apps",
        )
        look._hooks.setdefault(self, []).append(lambda d: d.restyle(dark=(look.K.mode == "dark")))
        self.adjustSize()

    def _unwatch(self):
        look._hooks.pop(self, None)
        super()._unwatch()

    def restyle(self, dark=None):
        if dark is None:
            dark = (look.K.mode == "dark")
        super().restyle(dark=dark)
        # Explorer's app-wide `* { font-family:...; font-size:9pt; }` rule overrides setFont() on
        # child widgets; restore AboutDialog's exact typography via higher-specificity ID rules.
        ui_fam = (_nfonts.family("ui") or "Sans Serif").replace("'", "").replace("\\", "")
        mono_fam = (_nfonts.family("mono") or "monospace").replace("'", "").replace("\\", "")
        s = self.scale
        font_qss = (
            "QLabel#nfuaAboutTitle { font-family:'%s'; font-size:%.2fpt; font-weight:bold; }\n"
            "QLabel#nfuaAboutVersion { font-family:'%s'; font-size:%.2fpt; font-weight:600; }\n"
            "QLabel#nfuaAboutSummary, QLabel#nfuaAboutSectionHeading "
            "{ font-family:'%s'; font-size:%.2fpt; }\n"
            "QLabel#nfuaAboutSectionHeading { font-weight:bold; }\n"
            "QLabel#nfuaAboutBullet { font-family:'%s'; font-size:%.2fpt; font-weight:bold; }\n"
            "QLabel#nfuaAboutFeature, QLabel#nfuaAboutShortcutDesc, QPushButton#nfuaAboutOk "
            "{ font-family:'%s'; font-size:%.2fpt; }\n"
            "QLabel#nfuaAboutKeycap { font-family:'%s'; font-size:%.2fpt; font-weight:600; }\n"
            "QLabel#nfuaAboutExtra { font-family:'%s'; font-size:%.2fpt; }\n"
        ) % (
            ui_fam, 13.5 * s,
            ui_fam, 8.5 * s,
            ui_fam, 9.5 * s,
            ui_fam, 9.0 * s,
            ui_fam, 9.0 * s,
            mono_fam, 8.5 * s,
            ui_fam, 8.5 * s,
        )
        self.setStyleSheet(self.styleSheet() + "\n" + font_qss)


def apply_features(cfg, values):
    """Store new feature switches and rebuild every window with them, keeping the
    tabs, folders and window positions."""
    if values == {k: F.on(cfg, k) for k in F.KEYS}:
        return
    old = list(windows)
    states = [(w.session_state(), w.geometry(), w.isMaximized()) for w in old]
    cfg["features"] = dict(values)
    core.save_config(cfg)
    drop_spares()
    sync_autostart(cfg)
    for state, geo, maxed in states:
        w = ExplorerWindow(cfg, PC)
        windows.append(w)
        w.restore_session(state)
        w.setGeometry(geo)
        w.showMaximized() if maxed else w.show()
    for w in old:
        w.close()
    if resident():
        QTimer.singleShot(1500, make_spare)


def _pane_property(name):
    return property(lambda self: getattr(self.pane, name),
                    lambda self, value: setattr(self.pane, name, value))


for _name in ("loc", "history", "hindex", "gen", "loading", "after_load", "search_thread", "model",
              "details", "icons", "pc", "stack", "watcher", "reload_timer", "view_mode"):
    setattr(ExplorerWindow, _name, _pane_property(_name))


def open_window(cfg, loc=PC, select=None):
    if SPARE and resident():
        w = SPARE.pop()
        w.spare = False
        w.place_window()
        w._frame_changed()
        w.header.update()
        w.history, w.hindex = [], -1
        w.nav_rebuild()
        w.navigate(loc, select=select)
        w.drive_timer.start(10000)
        QTimer.singleShot(0, w.refresh_drives)
    else:
        w = ExplorerWindow(cfg, loc, select)
    windows.append(w)
    if cfg.get("maximized") and len(windows) == 1:
        w.showMaximized()
    else:
        w.show()
    if resident():
        QTimer.singleShot(1500, make_spare)
    return w


def dark_palette():
    """The application palette of the look in force (the name is from the time there was
    one look; the Desktop calls it)."""
    return look.palette()


def _refresh_frames():
    for w in list(windows) + list(SPARE):
        try:
            w._frame_changed()
            w.header.update()
        except RuntimeError:
            pass


def start_look(app):
    """Colours of the whole program: palette and style sheet from the table (look.PAIRS).
    Once the light look is complete (exwire.HAS_LIGHT_LOOK) the shell-wide mode is followed live:
    nfua_common.qt.mode.follow calls look.apply, the Explorer's one restyle."""
    stop_frames = look.watch_frames(_refresh_frames, app)
    if EW.HAS_LIGHT_LOOK:
        from nfua_common.qt import mode as qmode
        stop_mode = qmode.follow(app, lambda _c, m: look.apply(m, app), which="apps", set_palette=False)

        def stop():
            stop_mode()
            stop_frames()
        return stop
    look.apply("dark", app)
    return stop_frames


SELECT = "select:"       # "select:<path>": open the folder holding <path> with it selected


# settings another program of ours (the desktop) may hand over with "PROPS:CFG"
SHARED_LAYOUT_KEYS = ("props_order", "props_hidden", "menu_order", "menu_hidden")

PROPS_HOSTS = []    # hidden windows that own a Properties dialog opened from outside


def show_properties_only(paths):
    """Properties window alone (no Explorer window), as the desktop or a browser asks.
    A hidden window hosts it: the dialog's extra sections (permissions, checksums,
    tags...) come from a window; the host goes away with the dialog."""
    host = ExplorerWindow(CFG, ("dir", os.path.dirname(paths[0]) or "/"))
    host.drive_timer.stop()
    PROPS_HOSTS.append(host)
    try:
        host.show_properties(paths)
    finally:
        PROPS_HOSTS.remove(host)
        host.deleteLater()
        maybe_quit()


# Drag-and-drop trace (2026-11-12): written only while this flag file exists, so a
# failing drag on the real desktop can be followed without restarting the Explorer.
DND_FLAG = EW.cache_path("dnd-trace")
DND_LOG = DND_FLAG + ".log"


def dnd_log(msg):
    if not os.path.exists(DND_FLAG):
        return
    try:
        import time as _t
        with open(DND_LOG, "a", encoding="utf-8") as f:
            f.write(_t.strftime("%H:%M:%S ") + msg + "\n")
    except OSError:
        pass


class DndTrace(QObject):
    """App-wide event filter: logs drag enter / first move / leave / drop on any widget."""
    KINDS = {QEvent.Type.DragEnter: "enter", QEvent.Type.DragMove: "move",
             QEvent.Type.DragLeave: "leave", QEvent.Type.Drop: "drop"}

    def __init__(self):
        super().__init__()
        self._moved = None

    def eventFilter(self, obj, ev):
        kind = self.KINDS.get(ev.type())
        if kind is None or not os.path.exists(DND_FLAG):
            return False
        try:
            name = type(obj).__name__
            if kind == "move":
                if self._moved is obj:
                    return False
                self._moved = obj
            if kind in ("enter", "leave"):
                self._moved = None
            if kind == "leave":
                dnd_log(f"leave  {name}")
                return False
            md = ev.mimeData()
            urls = [u.toString() for u in md.urls()][:3]
            dnd_log(f"{kind:5}  {name} pos={ev.position().toPoint().x()},{ev.position().toPoint().y()} "
                    f"proposed={ev.proposedAction()} possible={ev.possibleActions()} "
                    f"mods={ev.modifiers()} src={'inside' if ev.source() is not None else 'outside'} "
                    f"formats={md.formats()[:8]} urls={urls}")
        except Exception as e:
            dnd_log(f"trace error {e!r}")
        return False


def start_target(arg):
    """Location to open for a command-line argument, and what to select there.  A network address
    starts on This PC; open_target then mounts it and moves the window there."""
    if not arg or arg.lower() in ("this pc", "pc") or XT.is_net_url(arg):
        return PC, None
    if arg.startswith("trash:"):           # from fmproxy (desktop Trash icon, DisplayTrash)
        return ("trash",), None
    if DV.is_uri(arg):                     # a phone / camera folder (mtp://, afc://, gphoto2://): the
        return job_link_loc(arg), None     # Desktop's copy window links hand these over (wave B1 G2)
    pick = arg.startswith(SELECT)
    if pick:
        arg = arg[len(SELECT):]
    if arg.startswith("file://"):
        arg = QUrl(arg).toLocalFile()
    path = os.path.abspath(os.path.expanduser(arg))
    if os.path.isdir(path) and not pick:
        return ("dir", path), None
    if not pick and AR.is_native(path) and os.path.isfile(path):
        return ("zip", path, ""), None
    if os.path.exists(path):
        return ("dir", os.path.dirname(path)), [path]
    if pick and os.path.isdir(os.path.dirname(path)):
        return ("dir", os.path.dirname(path)), None
    return PC, None


def open_target(cfg, arg):
    """A window for a command-line / OPEN argument; a network address (smb://, \\\\server\\share,
    sftp://, ssh://) is mounted the address bar's way and the window goes there when it is ready."""
    w = open_window(cfg, *start_target(arg))
    if XT.is_net_url(arg):
        w.go_network_address(arg.strip())
    return w


def start_location(arg):
    return start_target(arg)[0]


SERVER_NAME = HK.server_path()      # the local socket a running explorer listens on (exwire.py)


def hand_over(arg):
    """If an explorer is already running, ask it to open the window.  One shared
    process means every window sees the same pins and settings.  Returns False
    when nobody answers (no instance, or a silent one: README "A silent Explorer")."""
    if arg == "--quit":
        force = "--force" in sys.argv
        if not force and EW.active_jobs() > 0:
            return False
        r = EW.deliver("QUIT\tforce" if force else "QUIT")
    else:
        r = EW.deliver("OPEN\t" + (arg or ""))
    return bool(r) and not r.startswith("ERR")


def serve(cfg, app):
    """Become THE Explorer of this session: take the lifetime lock and listen on the socket
    (nfua_common: a stale socket file is removed only when nobody answers on it; two starts at
    once cannot both get here).  Returns the server, or None when another Explorer holds the
    lock (it runs, or is starting right now) or still answers on the socket."""
    from nfua_common.qt.instance import QtLineServer
    lock = instance.lock(path=EW.lock_path())
    if lock is None:
        return None
    server = QtLineServer(SERVER_NAME, lambda line, pid: command(cfg, server, line), parent=app)
    try:
        listening = server.listen()
    except OSError:
        listening = False
    if not listening:
        os.close(lock)
        return None
    server.lock = lock                    # only the new name: nothing under the old one (audit H-29)
    return server


def stop_serving(server):
    """Stop being the instance at once: the socket goes and the lock is given back, so a start
    right after this becomes the new instance instead of waiting for this process to end."""
    server.close()
    lock, server.lock = getattr(server, "lock", None), None
    if lock is not None:
        try:
            os.close(lock)
        except OSError:
            pass
    try:
        os.unlink(EW.jobs_path())
    except OSError:
        pass


HOOK_CALLS = {"PROPS:COPY": lambda arg: hook_clip(arg, False), "PROPS:CUT": lambda arg: hook_clip(arg, True),
              "PROPS:PASTE": lambda arg: hook_paste(arg), "PROPS:EXTRACT": lambda arg: hook_extract(arg),
              "PROPS:COMPRESS": lambda arg: hook_compress(arg)}


def command(cfg, server, line):
    """One line from the socket -> the reply, or (reply, what to do once it is sent).  Lines:
    STATUS / GET / SET / SETMANY (nfua_common.cli), OPEN\t<target>, QUIT, PROPS\t<paths>,
    PROPS:CFG\t<json> and the calls in HOOK_CALLS (hooks.py lists them).  Only OPEN opens a
    window; a line nobody knows gets the empty answer (PING: PONG)."""
    try:
        reply = cli.serve_hook(line, HK.KEYS, settings=lambda: cfg,
                               apply=lambda key, value: apply_settings(cfg, {key: value}),
                               apply_many=lambda values: apply_settings(cfg, values), state=hook_state)
        if reply is not None:
            return reply
        verb, _, arg = line.partition("\t")
        if verb == "QUIT":                 # run.py --quit: close every window normally
            if JOBS and arg.strip() != "force":
                return "ERR %d file job(s) are running" % len(JOBS)
            def quit_now():
                # stop answering at once, so a launch right after --quit starts a new
                # copy instead of handing its window to this one, which is closing
                stop_serving(server)
                QUITTING[0] = True
                drop_spares()
                if OPTIONS[0] is not None:
                    OPTIONS[0].reject()    # Folder Options closes like Cancel
                QTimer.singleShot(0, lambda: ([w.close() for w in list(windows)], maybe_quit()))
            return "OK", quit_now
        if verb in ("PROPS:LETTERS", "PROPS:LETTER"):     # run.py --letters / --set-letter
            return letters_command(cfg, verb, arg)
        if verb == "PROPS:OPTIONS":        # run.py --options [general|view|search]
            tab = OPT.tab_of(arg)
            if tab is None:
                return "ERR unknown tab %r (general, view, search)" % arg
            QTimer.singleShot(0, lambda: show_options(cfg, tab))
            return "OK OPTIONS " + tab
        if verb == "OPEN":
            ONESHOT[0] = False             # a window was asked for: an ordinary Explorer from now on
            first = not windows
            w = open_target(cfg, arg)
            if first and not arg and F.on(cfg, "session") and cfg.get("session"):
                w.restore_session(cfg["session"])
            w.raise_()
            w.activateWindow()
            return "OK"
        if verb in HOOK_CALLS:             # outside hooks (hooks.py, README "Outside hooks")
            try:
                return "OK %s %d" % (verb[6:], HOOK_CALLS[verb](arg))
            except ValueError as ex:
                return "ERR " + str(ex).replace("\n", " ")
        if verb == "PROPS:CFG":
            # the desktop (nfua-desktop) changed a layout setting in its own process
            # (Properties parts, menu order): take it over and save it here, the one
            # place this file is written.
            import json
            try:
                data = json.loads(arg)
            except ValueError:
                data = {}
            took = {k: v for k, v in data.items() if k in SHARED_LAYOUT_KEYS} if isinstance(data, dict) else {}
            if took:
                cfg.update(took)
                core.save_config(cfg)
            return "OK CFG"
        if verb == "PROPS":                # fmproxy: Properties of files (\x1f-separated)
            paths = [p for p in arg.split("\x1f") if p and os.path.lexists(p)]
            if paths:
                QTimer.singleShot(0, lambda paths=paths: show_properties_only(paths))
            return "OK"
        return None
    except Exception:                      # the caller gets a line, the log gets the reason
        log_exception(*sys.exc_info())
        return "ERR failed, see the Explorer's log"


def main(handed_over=False, silent=False, options=None):
    """handed_over: run.py already tried to give the request to a running explorer;
    silent: one took the request and did not answer (README "A silent Explorer");
    options: a Folder Options tab: this process shows only that dialog and ends with it
    (run.py --options, when no Explorer runs)."""
    sys.excepthook = log_exception
    argv = [a for a in sys.argv[1:] if not a.startswith("--")]
    background = "--background" in sys.argv
    # X not there yet (sign-in, a relaunch while X restarts): wait briefly, else exit 75 (EX_TEMPFAIL)
    # with one clear line instead of Qt's abort + core dump (the lifetime lock comes after the
    # QApplication, so instance.lock()'s own display gate never runs here)
    import nfua_common
    nfua_common.require(1, "0.2.38")      # x11.require_display
    x11.require_display(EW.APP)
    QApplication.setDesktopFileName("nfua-explorer")   # launcher id (rebrand 2b)
    app = QApplication(sys.argv[:1])
    app._dnd_trace = DndTrace()
    app.installEventFilter(app._dnd_trace)
    if "--quit" in sys.argv:
        if not handed_over:
            hand_over("--quit")
        return
    arg = argv[0] if argv else ""
    if arg and not arg.startswith("file://") and arg.lower() not in ("this pc", "pc") and not XT.is_net_url(arg):
        arg = os.path.abspath(os.path.expanduser(arg))     # the running copy has another working folder
    if arg and "--select" in sys.argv:
        arg = SELECT + arg
    if not background and not handed_over and options is None:
        r = EW.deliver("OPEN\t" + arg)
        if r and not r.startswith("ERR"):
            return
        silent = r == ""
    app.setQuitOnLastWindowClosed(False)     # we decide: no windows and no running copy jobs
    app.setApplicationName("nfua-explorer")         # the window class (rebrand 2b step 4; wheel rule takes both)
    app.setApplicationDisplayName("")
    app.setStyle("Fusion")
    app.setFont(W.ui_font(9))            # the shell's "ui" font role (nfua_common.fonts)
    start_look(app)
    core.migrate_slot_choices()           # icon choices saved under a renamed slot id (H-39)
    app.setWindowIcon(icon("app"))       # the user's File Explorer icon (folder windows show their place's)
    core.init_async()
    XT.on_trash_full_change(trash_full_changed)   # a share's bin filled / emptied: the bin icons follow
    cfg = core.load_config()
    if not isinstance(cfg.get("features"), dict) or not cfg["features"]:
        F.set_all(cfg, True)              # first start of this version: the full edition
    else:
        missing = [k for k in F.KEYS if k not in cfg["features"]]
        if missing and all(cfg["features"].values()):
            for k in missing:             # features added later join the full edition
                cfg["features"][k] = True
    if "--native-frame" in sys.argv:
        cfg["native_frame"] = True
    globals()["CFG"] = cfg
    sync_autostart(cfg)
    if background and not F.on(cfg, "fast_start"):
        return
    server = serve(cfg, app)
    if options is not None:
        # the instance (or, when another one holds the lock, a process of its own) with no
        # window and no spare: only the dialog, and the process ends when it closes
        STANDALONE[0] = server is None
        ONESHOT[0] = True
    elif server is None:
        # another Explorer is the instance: it runs, is starting right now, or is silent
        if background:
            return                        # never a second resident copy
        took = None if silent else instance.hand_over(SERVER_NAME, "OPEN\t" + arg, wait=3.0)
        if took and not took.startswith("ERR"):
            return                        # it was only starting, and has the request now
        STANDALONE[0] = True              # README "A silent Explorer": the user still gets the window
    if core.FMT is not None:
        core.FMT.on_change(refresh_formats)     # the Region page of Settings changed the format
    EF.zip_temp_sweep()                   # files opened from archives by Explorers that are gone
    if not DV.in_test():                  # Event-driven SMB Mount Keeper (netmap.py, 0 idle CPU)
        keeper = NM.MountKeeper(cfg, on_done=lambda _r: _drives_changed(), run_bg=core.run_async)
        app._mount_keeper = keeper
        keeper.start()
        app.aboutToQuit.connect(keeper.stop)
    if options is not None:
        show_options(cfg, options)
    elif background:
        QTimer.singleShot(800, make_spare)
    else:
        w = open_target(cfg, arg)
        if not arg and F.on(cfg, "session") and cfg.get("session"):
            w.restore_session(cfg["session"])
    app.exec()
    if server is not None:
        stop_serving(server)
    else:
        try:
            os.unlink(EW.jobs_path())
        except OSError:
            pass
    core.save_config(cfg)
    EF.zip_temp_sweep(own=True)
    for t in list(THREADS):
        t.stop = True
    # leave at once: a worker stuck on a dead network share must never keep a
    # windowless process alive (that would swallow every later launch)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


def __getattr__(name):
    # Compat alias for external callers until they switch to `windows`.
    if name.lower() == "windows" and name.isupper():
        return windows
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


if __name__ == "__main__":
    main()
