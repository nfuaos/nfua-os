"""PyQt6 GUI of Notepad (imported lazily by notepad.py so --status/--keys/--get/--set stay Qt-free)."""

import os
import sys
import threading
import time

from PyQt6.QtCore import (QEvent, QLocale, QObject, QPoint, QRect, Qt, QTimer, QUrl,
                          pyqtSignal)
from PyQt6.QtGui import (QAction, QColor, QDesktopServices, QFont, QFontDatabase, QFontMetrics,
                         QKeySequence, QPainter, QPalette)
from PyQt6.QtWidgets import (QApplication, QFontDialog, QStyleFactory, QMainWindow, QMenu, QMenuBar, QProxyStyle,
                             QStyle, QVBoxLayout, QWidget)

import appicon
from nfua_common.qt import winstate as QWS
from nfua_common.qt import leave
from nfua_common.qt import mode as QMODE
from nfua_common.qt import marks as MARKS
import editor as E
import dialogs as D
import crisp
import syntax as SX
from crisp import NPMenu

_np = sys.modules.get("notepad") or sys.modules.get("__main__")
if _np is None or not hasattr(_np, "Settings"):
    import notepad as _np

T = _np.T
SS = _np.SS
WS = _np.WS
WTH = _np.WTH
CTL = _np.CTL
DARK = _np.DARK
LIGHT = _np.LIGHT
THEME_CHOICES = _np.THEME_CHOICES
VERSION = _np.VERSION
HOME = _np.HOME
EARLY_SIGNALS = _np.EARLY_SIGNALS
ui_family = _np.ui_family
ui_sheet = _np.ui_sheet
_record_recent = _np._record_recent
mem_available = _np.mem_available
human = _np.human
_os_error = _np._os_error

# --------------------------------------------------------------------------------------------
# Status bar
# --------------------------------------------------------------------------------------------

class StatusBar(QWidget):
    cellClicked = pyqtSignal(str, QPoint)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cells = {"pos": "Ln 1, Col 1", "zoom": "100%", "eol": "LF", "enc": "UTF-8"}
        self.tips = {}
        self.dark = False
        self.setMouseTracking(True)
        self.setFixedHeight(QFontMetrics(self.font()).height() + 8)

    def set(self, key, text, tip=None):
        if self.cells.get(key) != text or self.tips.get(key) != tip:
            self.cells[key] = text
            self.tips[key] = tip
            self.update()

    def _rects(self):
        fm = QFontMetrics(self.font())
        widths = {"lang": max(110, fm.horizontalAdvance(self.cells.get("lang") or "") + 24),
                  "pos": max(150, fm.horizontalAdvance(self.cells["pos"]) + 24),
                  "zoom": 50,
                  "eol": max(120, fm.horizontalAdvance(self.cells["eol"]) + 24),
                  "enc": max(120, fm.horizontalAdvance(self.cells["enc"]) + 24)}
        x = self.width() - 16          # room for the size grip area
        out = {}
        for key in ("enc", "eol", "zoom", "pos", "lang"):
            if key == "lang" and not self.cells.get("lang"):
                continue
            w = widths[key]
            x -= w
            out[key] = QRect(x, 0, w, self.height())
        return out

    def paintEvent(self, ev):
        p = QPainter(self)
        bg = QColor("#2b2b2b") if self.dark else QColor("#f0f0f0")
        fg = QColor("#ffffff") if self.dark else QColor("#000000")
        line = QColor("#535353") if self.dark else QColor("#d7d7d7")
        p.fillRect(self.rect(), bg)
        p.setPen(line)
        p.drawLine(0, 0, self.width(), 0)
        for key, r in self._rects().items():
            p.setPen(line)
            p.drawLine(r.left(), 3, r.left(), self.height() - 3)
            crisp.draw_text(p, r.adjusted(7, 1, -2, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                            self.cells[key], fg, self.font())
        p.end()

    def mousePressEvent(self, ev):
        for key, r in self._rects().items():
            if r.contains(ev.position().toPoint()):
                self.cellClicked.emit(key, self.mapToGlobal(r.topLeft()))
                return

    def event(self, ev):
        if ev.type() == QEvent.Type.ToolTip:
            for key, r in self._rects().items():
                if r.contains(ev.pos()) and self.tips.get(key):
                    from PyQt6.QtWidgets import QToolTip
                    QToolTip.showText(ev.globalPos(), self.tips[key], self)
                    return True
            from PyQt6.QtWidgets import QToolTip
            QToolTip.hideText()
            return True
        return super().event(ev)


# --------------------------------------------------------------------------------------------
# Background loading
# --------------------------------------------------------------------------------------------

class Loader(QObject):
    progress = pyqtSignal(int, int)
    finished = pyqtSignal(object, object)        # (LoadResult | None, error | None)

    def __init__(self, path, key, data=None, fn=None):
        super().__init__()
        self.path, self.key, self.data, self.fn = path, key, data, fn
        self.cancel = threading.Event()
        self._last = 0.0

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True, name="notepad-load")
        self.thread.start()

    def _emit(self, r, err):
        try:
            self.finished.emit(r, err)
        except RuntimeError:                    # the window and this object are gone (quit during a load)
            pass

    def _prog(self, a, b):
        now = time.monotonic()
        if now - self._last > 0.05:
            self._last = now
            try:
                self.progress.emit(int(a), int(b))
            except RuntimeError:
                raise T.Cancelled()

    def _run(self):
        try:
            if self.fn is not None:
                r = self.fn()
            else:
                r = T.load_file(self.path, self.key, self._prog, self.cancel, data=self.data)
            self._emit(r, None)
        except T.Cancelled:
            self._emit(None, "cancelled")
        except MemoryError:
            self._emit(None, MemoryError("Not enough memory to open this file."))
        except Exception as e:
            self._emit(None, e)



# --------------------------------------------------------------------------------------------
# Main window
# --------------------------------------------------------------------------------------------

class Notepad(QMainWindow):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.settings = app.settings
        self.setWindowIcon(app.icon)
        self.path = None
        self.enc = T.BY_KEY["utf-8"]
        self.enc_note = ""
        self.disk = None                 # (size, mtime_ns) when loaded / saved
        self.loader = None
        self._restoring_entry = None     # session Entry while async crash-recovery load is in flight
        self.find_dlg = None
        self.repl_dlg = None
        self.ed = E.TextView(self)
        central = QWidget(self)
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.ed, 1)
        self.status = StatusBar(central)
        lay.addWidget(self.status)
        self.setCentralWidget(central)
        self.setAcceptDrops(True)
        self._build_menus()
        s = self.settings
        fam = s["font_family"] or app.default_font
        self.ed.set_font(fam, float(s["font_pt"]), s["font_style"] or "")
        self.ed.wrap = bool(s["wrap"])
        self.ed.zoom = int(s["zoom"])
        self.ed.apply_font()
        self.ed.buf.default_eol = s["new_eol"] if s["new_eol"] in T.EOL_NAMES else "\n"
        self.a_wrap.setChecked(self.ed.wrap)
        self.a_status.setChecked(bool(s["statusbar"]))
        self.status.setVisible(bool(s["statusbar"]))
        self._tick_theme()
        self.lang_forced = None
        self.a_restore.setChecked(bool(s["restore_unsaved"]))
        self.a_keep.setChecked(bool(s["keep_on_close"]))
        self.a_keep.setEnabled(bool(s["restore_unsaved"]))
        if s["super"]:
            self.a_super.setChecked(True)
        self.apply_theme()
        self.ed.cursorChanged.connect(self._update_pos)
        # ---- session (unsaved text survives crashes, kills, logout, power loss)
        self.sid = SS.new_id()
        self._sess_version = None          # (id(buffer), version) of the text last handed to the writer
        self._sess_entry = False           # an entry exists on disk / is queued
        self._sess_restored_meta = None
        self._sess_timer = QTimer(self)
        self._sess_timer.setSingleShot(True)
        self._sess_timer.setInterval(1500)
        self._sess_timer.timeout.connect(self.autosave)
        self._sess_meta_timer = QTimer(self)
        self._sess_meta_timer.setSingleShot(True)
        self._sess_meta_timer.setInterval(3000)
        self._sess_meta_timer.timeout.connect(lambda: self.autosave(meta_only=True))
        self._sess_first_dirty = None      # first unsaved edit since the last autosave
        self.ed.textEdited.connect(self._sess_edited)
        self.ed.cursorChanged.connect(lambda: self._sess_entry and self._sess_meta_timer.start())
        self.ed.modifiedChanged.connect(lambda m: self._update_title())
        self.ed.zoomRequested.connect(lambda d: self.zoom_step(d))
        self.ed.contextMenuWanted.connect(self._context_menu)
        self.ed.filesDropped.connect(self._dropped)
        self.status.cellClicked.connect(self._status_menu)
        place = None
        if s["x"] is not None and s["y"] is not None and not app.windows:
            place = (int(s["x"]), int(s["y"]))
        elif app.windows:
            last = app.windows[-1]
            place = (last.x() + 26, last.y() + 26)
        if place is None:
            self.resize(int(s["width"]), int(s["height"]))
        else:       # a place saved on a screen that is gone (or half off it) comes back on screen
            rect = WS.fit({"x": place[0], "y": place[1], "w": int(s["width"]), "h": int(s["height"])},
                          QWS.work_areas())
            self.resize(rect[2], rect[3])
            self.move(rect[0], rect[1])
        self._update_title()
        self._update_status()

    # ================================================================== menus
    def _act(self, menu, text, slot, keys=None, checkable=False):
        a = QAction(text, self)
        if keys:
            if isinstance(keys, (list, tuple)):
                a.setShortcuts([QKeySequence(k) for k in keys])
            else:
                a.setShortcut(QKeySequence(keys))
            a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        a.setCheckable(checkable)
        if checkable:
            a.toggled.connect(slot)
        else:
            a.triggered.connect(slot)
        menu.addAction(a)
        self.addAction(a)
        return a

    def _build_menus(self):
        mb = self.menuBar()
        f = NPMenu("&File", self)
        mb.addMenu(f)
        self._act(f, "&New", self.file_new, "Ctrl+N")
        self._act(f, "New &Window", self.file_new_window, "Ctrl+Shift+N")
        self._act(f, "&Open...", self.file_open, "Ctrl+O")
        self._act(f, "&Save", self.file_save, "Ctrl+S")
        self._act(f, "Save &As...", self.file_save_as, "Ctrl+Shift+S")
        f.addSeparator()
        self._act(f, "Page Set&up...", self.page_setup)
        self._act(f, "&Print...", self.print_doc, "Ctrl+P")
        f.addSeparator()
        self._act(f, "E&xit", self.close)
        e = NPMenu("&Edit", self)
        mb.addMenu(e)
        e.aboutToShow.connect(self._update_edit_menu)
        e.aboutToHide.connect(self._enable_edit_actions)
        self.a_undo = self._act(e, "&Undo", self.ed_undo, ["Ctrl+Z", "Alt+Backspace"])
        self.a_redo = self._act(e, "&Redo", self.ed_redo, ["Ctrl+Y", "Ctrl+Shift+Z"])
        e.addSeparator()
        self.a_cut = self._act(e, "Cu&t", self.cut, ["Ctrl+X", "Shift+Del"])
        self.a_copy = self._act(e, "&Copy", self.copy, ["Ctrl+C", "Ctrl+Ins"])
        self.a_paste = self._act(e, "&Paste", self.paste, ["Ctrl+V", "Shift+Ins"])
        self.a_delete = self._act(e, "De&lete", self.delete)
        self.a_delete.setShortcut(QKeySequence("Del"))
        self.a_delete.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)   # Del is handled by the editor
        e.addSeparator()
        self.a_bing = self._act(e, "Search with &Google...", self.search_bing, "Ctrl+E")
        self._act(e, "&Find...", self.find_open, "Ctrl+F")
        self.a_fnext = self._act(e, "Find &Next", lambda: self.find_next(True), "F3")
        self.a_fprev = self._act(e, "Find Pre&vious", lambda: self.find_next(False), "Shift+F3")
        self.a_repl = self._act(e, "&Replace...", self.replace_open, "Ctrl+H")
        self.a_goto = self._act(e, "&Go To...", self.goto, "Ctrl+G")
        e.addSeparator()
        self._act(e, "Select &All", self.ed_select_all, "Ctrl+A")
        self._act(e, "Time/&Date", self.time_date, "F5")
        fm = NPMenu("F&ormat", self)
        mb.addMenu(fm)
        self.a_wrap = self._act(fm, "&Word Wrap", self.set_wrap, checkable=True)
        self._act(fm, "&Font...", self.choose_font)
        v = NPMenu("&View", self)
        mb.addMenu(v)
        z = v.submenu("&Zoom")
        self._act(z, "Zoom &In", lambda: self.zoom_step(1), ["Ctrl++", "Ctrl+="])
        self._act(z, "Zoom &Out", lambda: self.zoom_step(-1), "Ctrl+-")
        self._act(z, "&Restore Default Zoom", lambda: self.set_zoom(100), "Ctrl+0")
        self.a_status = self._act(v, "&Status Bar", self.set_statusbar, checkable=True)
        tm = v.submenu("&Theme")
        self.a_theme = {}
        for key, label in (("follow", "&Follow the Shell"), ("dark", "&Dark"), ("light", "&Light")):
            self.a_theme[key] = self._act(tm, label, lambda _=False, k=key: self.set_theme(k), checkable=True)
        v.addSeparator()
        self.a_super = self._act(v, "Super &User Mode", self.set_super, "Ctrl+Shift+U", checkable=True)
        v.addSeparator()
        self.a_restore = self._act(v, "&Restore Unsaved Text on Start", self.set_restore, checkable=True)
        self.a_keep = self._act(v, "&Keep Unsaved Text When Closing", self.set_keep, checkable=True)
        self._act(v, "D&iscard Kept Unsaved Text...", lambda: self.app.discard_sessions(self))
        h = NPMenu("&Help", self)
        mb.addMenu(h)
        self._act(h, "&About Notepad", self.about)

    def _update_edit_menu(self):
        ed = self.ed
        sel = ed.has_selection()
        self.a_undo.setEnabled(ed.can_undo())
        self.a_redo.setEnabled(ed.can_redo())
        self.a_cut.setEnabled(sel and not ed.read_only)
        self.a_copy.setEnabled(sel)
        self.a_delete.setEnabled(sel and not ed.read_only)
        self.a_bing.setEnabled(sel)
        self.a_paste.setEnabled(bool(QApplication.clipboard().text()) and not ed.read_only)
        has_text = len(ed.buf) > 1 or bool(ed.buf.line(0))
        for a in (self.a_fnext, self.a_fprev):
            a.setEnabled(has_text)
        self.a_goto.setEnabled(True)

    def _context_menu(self, gpos):
        self._update_edit_menu()
        m = NPMenu("", self)
        for a in (self.a_undo, None, self.a_cut, self.a_copy, self.a_paste, self.a_delete, None):
            if a is None:
                m.addSeparator()
            else:
                m.addAction(a)
        sa = m.addAction("Select All")
        sa.triggered.connect(self.ed_select_all)
        m.addSeparator()
        m.addAction(self.a_bing)
        m.exec(gpos)
        self._enable_edit_actions()

    def _enable_edit_actions(self):
        """Menus grey out what doesn't apply right now; shortcuts must keep working afterwards
        (each action checks its own state when triggered)."""
        for a in (self.a_cut, self.a_copy, self.a_delete, self.a_bing, self.a_paste, self.a_undo,
                  self.a_redo, self.a_fnext, self.a_fprev):
            a.setEnabled(True)

    # ================================================================== theme & status
    def apply_theme(self):
        dark = self.app.effective_dark()
        self.app.set_style(dark)
        self.ed.set_theme(E.Theme(dark))
        self.status.dark = dark
        NPMenu.dark = dark
        self.status.update()

    def _tick_theme(self):
        cur = self.settings["theme"]
        for k, a in self.a_theme.items():
            a.blockSignals(True)
            a.setChecked(k == cur)
            a.blockSignals(False)

    def set_theme(self, choice):
        """View > Theme: follow the shell-wide dark/light file, or pin this program to one look."""
        if choice not in THEME_CHOICES:
            return
        self.settings["theme"] = choice
        for w in list(self.app.windows):
            w._tick_theme()
        self.app.apply_look()
        self.settings.save()

    def _update_title(self):
        name = os.path.basename(self.path) if self.path else "Untitled"
        star = "*" if self.ed.is_modified() else ""
        self.setWindowTitle(f"{star}{name} - Notepad")

    def _update_pos(self):
        if self.status.isVisible():
            ln, col = self.ed.line_col()
            self.status.set("pos", f"Ln {ln:,}, Col {col:,}".replace(",", ","))

    def _update_status(self):
        self._update_pos()
        self.status.set("zoom", f"{self.ed.zoom}%")
        self.status.set("lang", self.ed.lang.name if self.ed.super else "",
                        "Super User Mode language - click to choose another")
        b = self.ed.buf
        mixed = b.has_mixed_eols()
        self.status.set("eol", T.EOL_NAMES.get(b.default_eol, "?") + (" mixed" if mixed else ""),
                        "This file has mixed line endings; each line keeps its own. "
                        "Click to convert them all." if mixed else "Click to change the line endings")
        tip = "Click to reopen with another encoding or choose the encoding to save with"
        text = self.enc.short
        if self.enc_note:
            text += " (raw bytes kept)"
            tip = self.enc_note + "\n" + tip
        self.status.set("enc", text, tip)

    def _status_menu(self, key, gpos):
        m = NPMenu("", self)
        if key == "eol":
            for eol, name in T.EOL_NAMES.items():
                a = m.addAction(name)
                a.setCheckable(True)
                a.setChecked(eol == self.ed.buf.default_eol and not self.ed.buf.has_mixed_eols())
                a.triggered.connect(lambda _=False, e=eol: self.convert_eol(e))
        elif key == "enc":
            ro = m.submenu("Reopen with Encoding")
            ro.setEnabled(self.path is not None)
            a = ro.addAction("Auto-Detect")
            a.triggered.connect(lambda: self.reopen(None))
            ro.addSeparator()
            sv = m.submenu("Save with Encoding")
            for e in T.ENCODINGS:
                a = ro.addAction(e.menu)
                a.setCheckable(True)
                a.setChecked(e is self.enc)
                a.triggered.connect(lambda _=False, k=e.key: self.reopen(k))
                b = sv.addAction(e.menu)
                b.setCheckable(True)
                b.setChecked(e is self.enc)
                b.triggered.connect(lambda _=False, k=e.key: self.save_with_encoding(k))
        elif key == "lang":
            a = m.addAction("Auto-Detect")
            a.setCheckable(True)
            a.setChecked(self.lang_forced is None)
            a.triggered.connect(lambda: self.choose_language(None))
            m.addSeparator()
            for lang in [SX.PLAIN] + sorted(SX.LANGS, key=lambda x: x.name.lower()):
                a = m.addAction(lang.name)
                a.setCheckable(True)
                a.setChecked(lang is self.ed.lang)
                a.triggered.connect(lambda _=False, lg=lang: self.choose_language(lg))
        elif key == "zoom":
            for z in (50, 75, 100, 125, 150, 200, 300):
                a = m.addAction(f"{z}%")
                a.triggered.connect(lambda _=False, z=z: self.set_zoom(z))
        elif key == "pos":
            m.addAction("Go To...").triggered.connect(self.goto)
        if not m.isEmpty():
            m.exec(gpos - QPoint(0, m.sizeHint().height()))

    # ================================================================== file operations
    def confirm_discard(self):
        """Save prompt before the document is replaced/closed. True = go ahead."""
        if self.loader is not None:
            if self._restoring_entry is None:
                return True
            entry = self._restoring_entry
            where = entry.meta.get("path") or entry.title
            r = D.Prompt(self, "Notepad", f"Restoring unsaved text for {where}.",
                         "Discard the restored text, or keep it for the next time Notepad starts?",
                         buttons=("&Keep for Later", "&Discard", "Cancel"), default=0, cancel=2).ask()
            if r == 2:
                return False
            self._restoring_entry = None
            if r == 1:
                self.app.writer.delete(entry.sid)
                if self.sid == entry.sid:
                    self._sess_entry = False
            elif self.sid == entry.sid:
                # Finished loading while the prompt was open: detach so session_delete() keeps it on disk
                self.sid = SS.new_id()
                self._sess_entry = False
            return True
        if not self.ed.is_modified():
            return True
        where = self.path or "Untitled"
        d = D.Prompt(self, "Notepad", f"Do you want to save changes to {where}?",
                     buttons=("&Save", "Do&n't Save", "Cancel"), default=0, cancel=2)
        r = d.ask()
        if r == 0:
            return self.file_save()
        if r == 1:
            self.session_delete()
        return r == 1

    def file_new(self):
        if not self.confirm_discard():
            return
        self._cancel_load()
        self.path = None
        self.enc = T.BY_KEY["utf-8"]
        self.enc_note = ""
        self.disk = None
        b = T.Buffer(default_eol=self.settings["new_eol"])
        self.ed.read_only = False
        self.ed.overlay = ""
        self.lang_forced = None
        self.ed.set_buffer(b, lang=self._detect_lang(b))
        self.session_delete()
        self._update_title()
        self._update_status()

    def file_new_window(self):
        self.app.new_window()

    def _start_dir(self):
        if self.path:
            return os.path.dirname(self.path)
        last = self.settings["last_dir"]
        if last and os.path.isdir(last):
            return last
        docs = os.path.join(HOME, "Documents")
        return docs if os.path.isdir(docs) else HOME

    def file_open(self):
        if not self.confirm_discard():
            return
        path, key = D.ask_file(self, False, self._start_dir())
        if path:
            self.settings["last_dir"] = os.path.dirname(path)
            self.open_path(path, key, confirmed=True)

    def open_path(self, path, key=None, confirmed=False, create_missing_ask=False):
        """Open a file in this window (asks about binary / huge files first)."""
        path = os.path.abspath(path)
        if not confirmed and not self.confirm_discard():
            return False
        if os.path.isdir(path):
            D.message(self, "Notepad", f"{path}\n\nThis is a folder, not a file.")
            return False
        if not os.path.exists(path):
            if create_missing_ask:
                r = D.Prompt(self, "Notepad", f"Cannot find the {path} file.",
                             "Do you want to create a new file?",
                             buttons=("&Yes", "&No", "Cancel"), default=0, cancel=2).ask()
                if r == 0:
                    self.file_new()
                    self.path = path
                    self._update_title()
                    return True
                return False
            D.message(self, "Notepad", f"{path}\n\nFile not found.\nCheck the file name and try again.")
            return False
        try:
            with open(path, "rb") as f:
                head = f.read(1 << 20)
            size = os.path.getsize(path)
        except OSError as e:
            D.message(self, "Notepad", f"{path}\n\n{_os_error(e)}")
            return False
        if key is None:
            det = T.detect(head, size)
            if det.binary:
                r = D.Prompt(self, "Notepad", f"“{os.path.basename(path)}” looks like a binary file.",
                             f"It {det.note} and is {human(size)}. Notepad can show it, and saving it "
                             "unchanged keeps every byte, but the text will look garbled.",
                             buttons=("&Open Anyway", "Cancel"), default=1, cancel=1).ask()
                if r != 0:
                    return False
        avail = mem_available()
        need = size * (4 if size > 0 else 1) + (64 << 20)
        if size > (256 << 20) and avail is not None and need > avail * 0.8:
            r = D.Prompt(self, "Notepad", f"“{os.path.basename(path)}” is {human(size)}.",
                         f"Opening it needs about {human(need)} of memory and {human(avail)} is free. "
                         "Your computer may slow down.", buttons=("&Open Anyway", "Cancel"),
                         default=1, cancel=1).ask()
            if r != 0:
                return False
        self._start_load(path, key)
        return True

    def open_bytes(self, data, name=None):
        """Open data that isn't a file (standard input)."""
        self._cancel_load()
        self._begin_loading("Reading input...")
        ld = Loader(None, None, data=data)
        self._run_loader(ld, None)

    def reopen(self, key):
        if not self.path:
            return
        if self.ed.is_modified():
            r = D.Prompt(self, "Notepad", "Reopen and lose your changes?",
                         "The file is read again from disk with the new encoding.",
                         buttons=("&Reopen", "Cancel"), default=1, cancel=1).ask()
            if r != 0:
                return
        self._start_load(self.path, key)

    def _begin_loading(self, text):
        self.ed.read_only = True
        self.ed.overlay = ""
        self._overlay_text = text
        QTimer.singleShot(150, self._show_overlay)

    def _show_overlay(self):
        if self.loader is not None:
            self.ed.overlay = self._overlay_text
            self.ed.viewport().update()

    def _start_load(self, path, key):
        self._cancel_load()
        self._begin_loading(f"Opening {os.path.basename(path)}...")
        ld = Loader(path, key)
        self._run_loader(ld, path)

    def _run_loader(self, ld, path):
        self.loader = ld
        self._load_path = path
        self._load_t0 = time.perf_counter()
        ld.progress.connect(self._load_progress)
        # the app keeps every loader until its thread has reported back on the GUI thread, so the
        # QObject is never freed from the worker thread (also when the window is already gone)
        self.app.loaders.add(ld)
        ld.finished.connect(lambda r, err, ld=ld, app=self.app: app.loaders.discard(ld))
        ld.finished.connect(lambda r, err, ld=ld: self._load_done(ld, r, err))
        self.setWindowTitle(f"{os.path.basename(path) if path else 'Untitled'} - Notepad")
        ld.start()

    def _cancel_load(self):
        if self.loader is not None:
            self.loader.cancel.set()
            self.loader = None
            self._restoring_entry = None
            self.ed.overlay = ""
            self.ed.read_only = False

    def _load_progress(self, a, b):
        if self.loader is None:
            return
        pct = int(a * 100 / b) if b else 0
        self._overlay_text = f"Opening {os.path.basename(self._load_path or 'input')}...  {pct}%"
        if self.ed.overlay:
            self.ed.overlay = self._overlay_text
            self.ed.viewport().update()

    def _load_done(self, ld, r, err):
        try:
            self.isVisible()
        except RuntimeError:
            return           # the window was closed (and deleted) while this file was loading
        if ld is not self.loader:
            return           # cancelled / superseded
        self.loader = None
        self.ed.overlay = ""
        self.ed.read_only = False
        if err is not None:
            self._restoring_entry = None
            if err != "cancelled":
                D.message(self, "Notepad", f"{self._load_path}\n\n{_os_error(err) if isinstance(err, OSError) else err}")
            self.ed.viewport().update()
            self._update_title()
            return
        self.load_ms = (time.perf_counter() - self._load_t0) * 1000
        if getattr(r, "restore_meta", None) is not None:
            return self._restore_done(r)
        self.path = self._load_path
        self.enc = r.enc
        notes = []
        if r.escapes:
            notes.append(f"{r.escapes:,} byte(s) are not valid {r.enc.label}; they are kept exactly as they are.")
        if r.fallback:
            notes.append("The file was opened byte for byte (ISO-8859-1) so that nothing in it changes.")
        self.enc_note = " ".join(notes)
        self.disk = (r.size, r.mtime) if r.stat is not None else None
        self.lang_forced = None
        self.ed.set_buffer(r.buffer, lang=self._detect_lang(r.buffer, self._load_path))
        if self.path is None:
            # standard input: unsaved new document
            self.ed.clean_idx = -1
            self.ed._emit_modified()
        self._update_title()
        self._update_status()
        if self.path:
            self.settings["last_dir"] = os.path.dirname(self.path)
            _record_recent(self.path)
        self._sess_version = None
        self._sess_timer.start()             # unmodified -> drops an old entry; stdin text -> saved
        self._dot_log()

    def _dot_log(self):
        """A file whose first line is .LOG gets the time and date appended when it is opened."""
        if self.ed.buf.line(0).rstrip("\r") == ".LOG":
            end = self.ed.doc_end()
            self.ed.set_cursor(end)
            self.ed.insert_text("\n" + self._now_text() + "\n")

    def _check_disk_changed(self):
        if not self.path or self.disk is None:
            return True
        try:
            st = os.stat(self.path)
        except FileNotFoundError:
            return True
        except OSError:
            return True
        if (st.st_size, st.st_mtime_ns) != self.disk:
            r = D.Prompt(self, "Notepad", f"{os.path.basename(self.path)} was changed by another program.",
                         "Saving replaces those changes with what you see here.",
                         buttons=("&Save Anyway", "Cancel"), default=1, cancel=1).ask()
            return r == 0
        return True

    def file_save(self):
        if self.loader is not None:
            return False
        if not self.path:
            return self.file_save_as()
        if not self._check_disk_changed():
            return False
        return self._write(self.path, self.enc)

    def file_save_as(self):
        if self.loader is not None:
            return False
        name = os.path.basename(self.path) if self.path else "*.txt"
        path, key = D.ask_file(self, True, os.path.dirname(self.path) if self.path else self._start_dir(),
                               self.enc.key, "" if name == "*.txt" else name)
        if not path:
            return False
        self.settings["last_dir"] = os.path.dirname(path)
        return self._write(path, T.BY_KEY[key])

    def save_with_encoding(self, key):
        if self.loader is not None:
            return False
        if self.path is None:
            old_enc = self.enc
            self.enc = T.BY_KEY[key]
            self._update_status()
            ok = self.file_save_as()
            if not ok:
                self.enc = old_enc
                self._update_status()
            return ok
        if not self._check_disk_changed():
            return False
        if self._write(self.path, T.BY_KEY[key]):
            self._update_status()
            return True
        return False

    def _write(self, path, enc, errors="npraw"):
        allow_wide_raw = (not enc.wide) or (self.enc is not None and self.enc.codec == enc.codec)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            T.save_file(path, self.ed.buf, enc, errors, allow_wide_raw=allow_wide_raw)
        except UnicodeEncodeError:
            QApplication.restoreOverrideCursor()
            first, count = T.check_encodable(self.ed.buf, enc, allow_wide_raw=allow_wide_raw)
            where = f" (the first is “{first[2]}” on line {first[0] + 1:,})" if first else ""
            r = D.Prompt(self, "Notepad", f"{count:,}{'+' if count >= 1000 else ''} character(s) can't be saved as {enc.label}{where}.",
                         "Save as UTF-8 to keep them, or replace each of them with “?”.",
                         buttons=("Save as &UTF-8", "&Replace with ?", "Cancel"), default=0, cancel=2).ask()
            if r == 0:
                return self._write(path, T.BY_KEY["utf-8"])
            if r == 1:
                return self._write(path, enc, "replace")
            return False
        except Exception as e:
            QApplication.restoreOverrideCursor()
            msg = _os_error(e) if isinstance(e, OSError) else str(e)
            D.message(self, "Notepad", f"{path}\n\n{msg}\n\nThe file was not changed.")
            if isinstance(e, PermissionError) or getattr(e, "errno", None) in (13, 30, 1):
                return self.file_save_as()
            return False
        QApplication.restoreOverrideCursor()
        renamed = os.path.abspath(path) != self.path
        self.path = os.path.abspath(path)
        if renamed and self.lang_forced is None:
            self.ed.set_language(self._detect_lang(self.ed.buf))
        self.enc = enc
        try:
            st = os.stat(self.path)
            self.disk = (st.st_size, st.st_mtime_ns)
        except OSError:
            self.disk = None
        if errors != "npraw":
            self.enc_note = ""
        self.ed.set_clean()
        self.session_delete()
        self._update_title()
        self._update_status()
        _record_recent(self.path)
        return True

    def convert_eol(self, eol):
        self.ed.convert_eol(eol)
        self._update_status()

    def _dropped(self, files):
        if files:
            self.open_path(files[0])
            for f in files[1:6]:
                w = self.app.new_window()
                w.open_path(f)

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        files = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
        if files:
            ev.acceptProposedAction()
            self._dropped(files)

    # ================================================================== printing
    def page_setup(self):
        d = D.PageSetupDialog(self, self.settings["page"])
        if d.exec():
            self.settings["page"] = d.page
            self.settings.save()

    def print_doc(self):
        from PyQt6.QtPrintSupport import QPrintDialog, QPrinter
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setDocName(os.path.basename(self.path) if self.path else "Untitled")
        dlg = QPrintDialog(printer, self)
        dlg.setWindowTitle("Print")
        if not dlg.exec():
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            D.print_document(printer, self.ed.buf, self.ed.family, self.ed.pt, self.ed.style_name,
                             self.settings["page"], os.path.basename(self.path) if self.path else "Untitled")
        except Exception as e:
            QApplication.restoreOverrideCursor()
            D.message(self, "Notepad", f"Printing failed.\n\n{e}")
            return
        QApplication.restoreOverrideCursor()

    # ================================================================== edit commands
    def ed_undo(self):
        self.ed.undo()

    def ed_redo(self):
        self.ed.redo()

    def ed_select_all(self):
        self.ed.select_all()

    def cut(self):
        if self.ed.has_selection() and not self.ed.read_only:
            self.copy()
            self.ed.delete_selection()

    def copy(self):
        if self.ed.has_selection():
            QApplication.clipboard().setText(E.clean_for_clipboard(self.ed.selected_text()))

    def paste(self):
        t = QApplication.clipboard().text()
        if t and not self.ed.read_only:
            self.ed.break_typing()
            self.ed.insert_text(t)
            self.ed.break_typing()

    def delete(self):
        self.ed.delete_selection()

    def search_bing(self):
        t = self.ed.selected_text().strip()
        if not t:
            return
        from urllib.parse import quote
        QDesktopServices.openUrl(QUrl("https://www.google.com/search?q=" + quote(t[:2000])))

    def _now_text(self):
        loc = QLocale.system()
        from PyQt6.QtCore import QDateTime
        now = QDateTime.currentDateTime()
        return loc.toString(now.time(), QLocale.FormatType.ShortFormat) + " " + \
            loc.toString(now.date(), QLocale.FormatType.ShortFormat)

    def time_date(self):
        self.ed.break_typing()
        self.ed.insert_text(self._now_text())
        self.ed.break_typing()

    # ---- find / replace -------------------------------------------------------------------------
    def _sel_for_find(self):
        a, b = self.ed.selection()
        if a != b and a[0] == b[0]:
            return self.ed.buf.line(a[0])[a[1]:b[1]]
        return None

    def find_open(self):
        if self.repl_dlg is not None and self.repl_dlg.isVisible():
            self.repl_dlg.close()
        st = self.settings["find"]
        sel = self._sel_for_find()
        if sel:
            st["what"] = sel
        if self.find_dlg is None:
            self.find_dlg = D.FindDialog(self, False, st)
            self.find_dlg.findNext.connect(lambda: self.find_next(self.settings["find"].get("down", True), dialog=self.find_dlg))
            self.find_dlg.prevRequested = lambda: self.find_next(False, dialog=self.find_dlg)
        else:
            if sel:
                self.find_dlg.what.setText(sel)
        self.find_dlg.show()
        self.find_dlg.raise_()
        self.find_dlg.activateWindow()
        self.find_dlg.what.selectAll()
        self.find_dlg.what.setFocus()

    def replace_open(self):
        if self.find_dlg is not None and self.find_dlg.isVisible():
            self.find_dlg.close()
        st = self.settings["find"]
        sel = self._sel_for_find()
        if sel:
            st["what"] = sel
        if self.repl_dlg is None:
            self.repl_dlg = D.FindDialog(self, True, st)
            self.repl_dlg.findNext.connect(lambda: self.find_next(True, dialog=self.repl_dlg))
            self.repl_dlg.prevRequested = lambda: self.find_next(False, dialog=self.repl_dlg)
            self.repl_dlg.replaceOne.connect(self.replace_one)
            self.repl_dlg.replaceAll.connect(self.replace_all)
        elif sel:
            self.repl_dlg.what.setText(sel)
        self.repl_dlg.show()
        self.repl_dlg.raise_()
        self.repl_dlg.activateWindow()
        self.repl_dlg.what.selectAll()
        self.repl_dlg.what.setFocus()

    def find_next(self, forward=True, dialog=None):
        st = self.settings["find"]
        what = st.get("what", "")
        if not what:
            self.find_open()
            return False
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            hit = self.ed.find(what, st.get("case", False), forward, st.get("wrap", False))
        finally:
            QApplication.restoreOverrideCursor()
        if hit is None:
            D.message(dialog or self, "Notepad", f"Cannot find \"{what}\"")
            return False
        a, b = hit
        if forward:
            self.ed.select(a, b)
        else:
            self.ed.select(b, a)
        return True

    def replace_one(self):
        st = self.settings["find"]
        what, repl = st.get("what", ""), st.get("repl", "")
        a, b = self.ed.selection()
        if a != b and a[0] == b[0]:
            sel = self.ed.buf.line(a[0])[a[1]:b[1]]
            if self.ed.make_rx(what, st.get("case", False)).fullmatch(sel):
                self.ed.break_typing()
                self.ed.replace_range(a, b, repl)
        self.find_next(True, dialog=self.repl_dlg)

    def replace_all(self):
        st = self.settings["find"]
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.ed.break_typing()
            n = self.ed.replace_all(st.get("what", ""), st.get("repl", ""), st.get("case", False))
        finally:
            QApplication.restoreOverrideCursor()
        if n == 0:
            D.message(self.repl_dlg or self, "Notepad", f"Cannot find \"{st.get('what', '')}\"")

    def goto(self):
        d = D.GoToDialog(self, self.ed.cur[0] + 1, len(self.ed.buf))
        if d.exec() and d.line:
            self.ed.set_cursor((d.line - 1, 0))

    # ================================================================== format / view
    def apply_settings(self, keys):
        """Apply settings changed from outside, through the same code the menus use (no saving)."""
        s = self.settings

        def tick(a, v):
            a.blockSignals(True)
            a.setChecked(bool(v))
            a.blockSignals(False)
        if "wrap" in keys:
            self.ed.set_wrap(bool(s["wrap"]))
            tick(self.a_wrap, s["wrap"])
        if keys & {"font_family", "font_style", "font_pt"}:
            self.ed.set_font(s["font_family"] or self.app.default_font, float(s["font_pt"]), s["font_style"] or "")
        if "zoom" in keys:
            self.ed.set_zoom(int(s["zoom"]))
            self.status.set("zoom", f"{self.ed.zoom}%")
        if "statusbar" in keys:
            self.status.setVisible(bool(s["statusbar"]))
            tick(self.a_status, s["statusbar"])
            self._update_status()
        if keys & {"theme", "dark"}:
            self._tick_theme()
            self.app.apply_look()
        if "super" in keys:
            tick(self.a_super, s["super"])
            self._apply_super(s["super"])
        if keys & {"restore_unsaved", "keep_on_close"}:
            tick(self.a_restore, s["restore_unsaved"])
            tick(self.a_keep, s["keep_on_close"])
            self.a_keep.setEnabled(bool(s["restore_unsaved"]))
            if "restore_unsaved" in keys and self is self.app.windows[0]:
                self._apply_restore(s["restore_unsaved"])
        if "new_eol" in keys and not self.path and not self.ed.is_modified():
            self.ed.buf.default_eol = s["new_eol"] if s["new_eol"] in T.EOL_NAMES else "\n"

    def set_wrap(self, on):
        self.ed.set_wrap(bool(on))
        self.settings["wrap"] = bool(on)
        self.settings.save()

    def choose_font(self):
        cur = QFont(self.ed.family)
        if self.ed.style_name:
            cur.setStyleName(self.ed.style_name)
        cur.setPointSizeF(self.ed.pt)
        dlg = QFontDialog(cur, self)
        dlg.setOption(QFontDialog.FontDialogOption.DontUseNativeDialog, True)
        dlg.setWindowTitle("Font")
        from PyQt6.QtWidgets import QGroupBox
        for gb in dlg.findChildren(QGroupBox):
            if gb.title().replace("&", "") == "Effects":      # Notepad's font dialog has no effects
                gb.hide()
        if not dlg.exec():
            return
        f = dlg.selectedFont()
        pt = f.pointSizeF() if f.pointSizeF() > 0 else 11.0
        style = f.styleName() or ""
        self.ed.set_font(f.family(), pt, style, f.weight(), f.italic())
        self.settings["font_family"] = f.family()
        self.settings["font_style"] = style
        self.settings["font_pt"] = pt
        self.settings.save()

    def set_zoom(self, z):
        self.ed.set_zoom(z)
        self.settings["zoom"] = self.ed.zoom
        self.status.set("zoom", f"{self.ed.zoom}%")

    def zoom_step(self, d):
        z = self.ed.zoom
        z = z + 10 * d if not (z < 100 and d < 0 and z <= 10) else z
        self.set_zoom(max(10, min(500, z)))

    def set_statusbar(self, on):
        self.status.setVisible(bool(on))
        self.settings["statusbar"] = bool(on)
        self._update_status()

    def set_super(self, on):
        """Super User Mode: syntax colours, indent guides, line numbers, current line, brackets."""
        self.settings["super"] = bool(on)
        self._apply_super(on)
        self.settings.save()

    def _apply_super(self, on):
        on = bool(on)
        lang = self.lang_forced or self._detect_lang(self.ed.buf)
        self.ed.set_super(on, lang)
        self.ed.ensure_visible()
        self._update_status()

    def set_restore(self, on):
        self.settings["restore_unsaved"] = bool(on)
        self._apply_restore(on)
        self.settings.save()

    def _apply_restore(self, on):
        for w in self.app.windows:
            for a, v in ((w.a_restore, on), ):
                a.blockSignals(True); a.setChecked(bool(v)); a.blockSignals(False)
            w.a_keep.setEnabled(bool(on))
            if on:
                w.autosave()
            else:
                w.session_delete()

    def set_keep(self, on):
        self.settings["keep_on_close"] = bool(on)
        for w in self.app.windows:
            w.a_keep.blockSignals(True); w.a_keep.setChecked(bool(on)); w.a_keep.blockSignals(False)
        self.settings.save()

    def _detect_lang(self, buf, path=None):
        return SX.detect(path or self.path, list(buf.lines_iter(0, 3)))

    def choose_language(self, lang):
        self.lang_forced = lang
        self.ed.set_language(lang or self._detect_lang(self.ed.buf))
        self._update_status()

    def about(self):
        D.AboutDialog(self, self.app.icon, VERSION).exec()

    # ================================================================== window life
    # ================================================================== session
    def session_meta(self, closed=False):
        ed = self.ed
        return {"path": self.path, "enc": self.enc.key, "enc_note": self.enc_note,
                "default_eol": ed.buf.default_eol, "disk": list(self.disk) if self.disk else None,
                "cur": list(ed.cur), "anc": list(ed.anc), "top": list(ed.top), "hx": ed.hx,
                "wrap": ed.wrap, "super": ed.super,
                "lang": self.lang_forced.name if self.lang_forced is not None else None,
                "lines": len(ed.buf), "closed": closed}

    MAX_AUTOSAVE_DELAY = 5.0

    def _sess_edited(self):
        """Debounce: save 1.5 s after typing stops, but at least every 5 s while it goes on."""
        now = time.monotonic()
        if self._sess_first_dirty is None:
            self._sess_first_dirty = now
        if now - self._sess_first_dirty >= self.MAX_AUTOSAVE_DELAY:
            self.autosave()
        else:
            self._sess_timer.start()

    def autosave(self, meta_only=False, closed=False, reason=None):
        """Hand this window's unsaved state to the session writer (never blocks typing: only the
        chunk lists are copied here)."""
        if not meta_only:
            self._sess_first_dirty = None
        if not self.settings["restore_unsaved"] or self.loader is not None:
            return
        if not self.ed.is_modified():
            self.session_delete()
            return
        key = (id(self.ed.buf), self.ed.buf.version)
        snap = None
        if key != self._sess_version and not meta_only:
            snap = SS.snapshot(self.ed.buf)
            self._sess_version = key
        elif key != self._sess_version:
            snap = SS.snapshot(self.ed.buf)          # the text changed since the last write
            self._sess_version = key
        meta = self.session_meta(closed)
        if reason:
            meta["reason"] = reason
        self.app.writer.submit(self.sid, meta, snap)
        self._sess_entry = True

    def session_delete(self):
        self._sess_version = None
        if self._sess_entry:
            self.app.writer.delete(self.sid)
            self._sess_entry = False

    def restore_entry(self, entry):
        """Open an orphaned session entry in this window (in the background; it stays unsaved)."""
        self._cancel_load()
        title = entry.title
        self._begin_loading(f"Restoring {title}...")

        def work():
            buf, meta = entry.load()
            r = T.LoadResult()
            r.buffer = buf
            r.restore_meta = meta
            return r
        self._restoring_entry = entry
        ld = Loader(None, None, fn=work)
        self._run_loader(ld, None)
        self.setWindowTitle(f"{title} - Notepad")

    def _restore_done(self, r):
        entry = self._restoring_entry
        self._restoring_entry = None
        if entry is not None:
            self.sid = entry.sid
            self._sess_entry = True
        m = r.restore_meta
        self.path = m.get("path")
        self.enc = T.BY_KEY.get(m.get("enc") or "utf-8", T.BY_KEY["utf-8"])
        self.enc_note = m.get("enc_note") or ""
        self.disk = tuple(m["disk"]) if m.get("disk") else None      # a later change on disk still warns
        lang = SX.BY_NAME.get(m.get("lang")) if m.get("lang") else None
        if m.get("lang") == SX.PLAIN.name:
            lang = SX.PLAIN
        self.lang_forced = lang
        ed = self.ed
        if bool(m.get("wrap")) != ed.wrap:
            self.a_wrap.setChecked(bool(m.get("wrap")))
        ed.set_buffer(r.buffer, lang=lang or self._detect_lang(r.buffer))
        ed.clean_idx = -1                      # restored text is unsaved until the user saves it
        ed._emit_modified()
        try:
            ed.anc = ed.clamp_pos(tuple(m.get("anc") or (0, 0)))
            ed.set_cursor(tuple(m.get("cur") or (0, 0)), keep_anchor=True)
            top = tuple(m.get("top") or (0, 0, 0))
            if 0 <= top[0] < len(ed.buf):
                ed.top = (top[0], 0, 0)
                ed.clamp_top()
            ed.hx = int(m.get("hx") or 0)
        except (TypeError, ValueError):
            pass
        if m.get("partial"):
            self.enc_note = (self.enc_note + " " if self.enc_note else "") + \
                "Only part of this text could be restored (its autosave was cut off)."
        elif m.get("damaged"):
            self.enc_note = (self.enc_note + " " if self.enc_note else "") + \
                "Restored from an older autosave (the newest one was damaged)."
        self._sess_version = None
        self._sess_timer.start()
        self._update_title()
        self._update_status()

    def recover_unsaved(self):
        """Write unsaved text to ~/.cache/nfua/notepad/recovered; returns the path or None."""
        if self.loader is not None or not self.ed.is_modified():
            return None
        d = os.path.join(_np.CACHE_DIR, "recovered")
        os.makedirs(d, mode=0o700, exist_ok=True)
        name = os.path.basename(self.path) if self.path else "Untitled.txt"
        p = os.path.join(d, time.strftime("%Y%m%d-%H%M%S-") + f"{os.getpid()}-{id(self) & 0xffff:04x}-" + name)
        try:
            T.save_file(p, self.ed.buf, self.enc, "npraw")
        except UnicodeEncodeError:
            T.save_file(p, self.ed.buf, T.BY_KEY["utf-8"], "npraw")
        return p

    def closeEvent(self, ev):
        if getattr(self, "_force_close", False):
            self._cancel_load()
            self._sess_timer.stop()
            self._sess_meta_timer.stop()
            ev.accept()
            if self in self.app.windows:
                self.app.windows.remove(self)
            self.deleteLater()
            return
        restoring_keep = (self._restoring_entry is not None and self.settings["keep_on_close"]
                          and self.settings["restore_unsaved"])
        keep = (self.settings["keep_on_close"] and self.settings["restore_unsaved"] and self.loader is None
                and self.ed.is_modified())
        if keep:
            # No prompt, the unsaved text comes back next time
            self.autosave(closed=True)
        elif not restoring_keep and not self.confirm_discard():
            ev.ignore()
            return
        self._cancel_load()
        self._sess_timer.stop()
        self._sess_meta_timer.stop()
        s = self.settings
        if not self.isMaximized() and not self.isFullScreen():
            s["width"], s["height"] = self.width(), self.height()
            s["x"], s["y"] = self.x(), self.y()
        s["maximized"] = self.isMaximized()
        s["zoom"] = self.ed.zoom
        s.save()
        for d in (self.find_dlg, self.repl_dlg):
            if d is not None:
                d.close()
        ev.accept()
        if self in self.app.windows:
            self.app.windows.remove(self)
        self.deleteLater()
        self.app.window_closed()



# --------------------------------------------------------------------------------------------
# Application
# --------------------------------------------------------------------------------------------

def make_icon():
    """The window icon (slot notepad.app): the user's set picture carried in icons/app, every size."""
    return appicon.qicon()


def make_palette(dark):
    pal = QPalette()
    R = QPalette.ColorRole
    if dark:
        cols = {R.Window: "#2b2b2b", R.WindowText: "#ffffff", R.Base: "#1e1e1e", R.AlternateBase: "#262626",
                R.Text: "#ffffff", R.Button: "#333333", R.ButtonText: "#ffffff", R.Highlight: "#0078d7",
                R.HighlightedText: "#ffffff", R.ToolTipBase: "#2b2b2b", R.ToolTipText: "#ffffff",
                R.PlaceholderText: "#9a9a9a", R.Light: "#4d4d4d", R.Midlight: "#3d3d3d", R.Mid: "#535353",
                R.Dark: "#191919", R.Shadow: "#000000", R.Link: "#99ccff"}
    else:
        cols = {R.Window: "#f0f0f0", R.WindowText: "#000000", R.Base: "#ffffff", R.AlternateBase: "#f7f7f7",
                R.Text: "#000000", R.Button: "#e1e1e1", R.ButtonText: "#000000", R.Highlight: "#0078d7",
                R.HighlightedText: "#ffffff", R.ToolTipBase: "#ffffff", R.ToolTipText: "#575757",
                R.PlaceholderText: "#6d6d6d", R.Light: "#ffffff", R.Midlight: "#e3e3e3", R.Mid: "#a0a0a0",
                R.Dark: "#a0a0a0", R.Shadow: "#696969", R.Link: "#0066cc"}
    for role, c in cols.items():
        pal.setColor(role, QColor(c))
    dis = QColor("#6d6d6d") if dark else QColor("#838383")
    for role in (R.WindowText, R.Text, R.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, dis)
    return pal


class NPStyle(QProxyStyle):
    """Fusion, but menu/label mnemonics are underlined only while Alt is in use (as in common editors)."""
    mnemonics = False

    def styleHint(self, hint, opt=None, widget=None, ret=None):
        if hint == QStyle.StyleHint.SH_UnderlineShortcut:
            return 1 if NPStyle.mnemonics else 0
        return super().styleHint(hint, opt, widget, ret)

    def drawItemText(self, painter, rect, flags, pal, enabled, text, role=QPalette.ColorRole.NoRole):
        """Labels, buttons, check boxes, group boxes and the menu bar: hard-pixel text."""
        if role == QPalette.ColorRole.NoRole:
            color = painter.pen().color()
        else:
            group = QPalette.ColorGroup.Active if enabled else QPalette.ColorGroup.Disabled
            color = pal.color(group, role)
        if not NPStyle.mnemonics:
            flags = (int(flags) & ~int(Qt.TextFlag.TextShowMnemonic)) | int(Qt.TextFlag.TextHideMnemonic)
        crisp.draw_text(painter, rect, flags, text, color)


class MnemonicFilter(QObject):
    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Type.KeyPress and ev.key() == Qt.Key.Key_Alt:
            self._set(True)
        elif t == QEvent.Type.KeyPress and NPStyle.mnemonics and ev.key() == Qt.Key.Key_Escape \
                and QApplication.activePopupWidget() is None:
            self._set(False)
        elif t == QEvent.Type.KeyPress and NPStyle.mnemonics and isinstance(obj, E.TextView) \
                and not ev.modifiers() & Qt.KeyboardModifier.AltModifier:
            self._set(False)
        elif t in (QEvent.Type.MouseButtonPress, QEvent.Type.ApplicationDeactivate) and NPStyle.mnemonics:
            if QApplication.activePopupWidget() is None:
                self._set(False)
        return False

    def _set(self, on):
        if NPStyle.mnemonics != on:
            NPStyle.mnemonics = on
            for w in QApplication.topLevelWidgets():
                if w.isVisible():
                    for c in [w] + w.findChildren(QWidget):
                        c.update()


class NotepadApp:
    def __init__(self, qapp, resident=False):
        self.qapp = qapp
        self.resident = resident
        self.settings = _np.Settings()
        self.windows = []
        self.loaders = set()
        self.writer = SS.Writer()
        qapp.aboutToQuit.connect(lambda: self.writer.flush(30))
        qapp.commitDataRequest.connect(self._commit_data)
        qapp.saveStateRequest.connect(self._save_state)
        self.icon = make_icon()
        qapp.setWindowIcon(self.icon)
        # hard-pixel text everywhere: no antialiasing in menus, dialogs and the status bar either
        self.ui_family = ui_family()
        uf = QFont(self.ui_family, 9)
        uf.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
        uf.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        qapp.setFont(uf)
        qapp.setStyle(NPStyle(QStyleFactory.create("Fusion")))
        self._mnemonics = MnemonicFilter()
        qapp.installEventFilter(self._mnemonics)
        self.default_font = self.ui_family          # the editor's default: the ui role (was a named family)
        self._style_dark = None
        self.follow = None                      # qt.mode.Follow, set in main()

    def effective_dark(self):
        """The look in force: a pinned Dark / Light, or the shell-wide apps mode (nfua_common)."""
        return WTH.mode_for(self.settings["theme"], "apps") != "light"

    def apply_look(self):
        """After a change of View > Theme (or of the setting from outside)."""
        if self.follow is not None:
            self.follow.apply()
        else:
            self.restyle_all()

    def restyle_all(self, *_):
        for w in list(self.windows):
            w.apply_theme()
        self.set_style(self.effective_dark())

    def set_style(self, dark):
        if dark != self._style_dark:
            self._style_dark = dark
            self.qapp.setPalette(make_palette(dark))
            # check boxes / radio buttons: the shared accent form (nfua_common 0.1.21)
            c = WTH.DARK if dark else WTH.LIGHT
            self.qapp.setStyleSheet(ui_sheet(DARK if dark else LIGHT, self.ui_family) + WTH.indicator_qss(
                c, WTH.METRICS, **MARKS.for_sheet(c, WTH.METRICS["indicator"])))

    def new_window(self, show=True):
        w = Notepad(self)
        self.windows.append(w)
        if show:
            if self.settings["maximized"]:
                w.showMaximized()
            else:
                w.show()
            w.ed.setFocus()
        return w

    def open_args(self, args, cwd=None, stdin_data=None):
        files = [a for a in args if not a.startswith("--") or a == "-"]
        if not files:
            w = self.new_window()
            return w
        first = None
        for f in files[:20]:
            w = self.new_window()
            first = first or w
            if f == "-":
                w.open_bytes(stdin_data or b"")
            else:
                if f.startswith("file://"):
                    f = QUrl(f).toLocalFile()
                p = f if os.path.isabs(f) else os.path.join(cwd or os.getcwd(), f)
                w.open_path(p, confirmed=True, create_missing_ask=True)
        return first

    def _commit_data(self, manager=None):
        """Logout / shutdown (Xfce's xfce4-session): put every window's unsaved
        text on disk now, marked as coming from a logout.  With restore turned off it goes to
        ~/.cache/nfua/notepad/recovered instead.  Never asks: a prompt would hold up the logout."""
        self._no_restart(manager)
        if self.settings["restore_unsaved"]:
            for w in list(self.windows):
                w.autosave(reason="logout")
            self.writer.flush(20)
        else:
            for w in list(self.windows):
                try:
                    w.recover_unsaved()
                except Exception as e:
                    sys.stderr.write(f"Notepad: could not keep unsaved text: {e}\n")

    def _save_state(self, manager=None):
        self._no_restart(manager)

    @staticmethod
    def _no_restart(manager):
        """The session manager must not relaunch Notepad at the next login (Xfce saves sessions by
        default): Notepad's own restore brings unsaved text back, both together would open
        every document twice."""
        if manager is not None:
            try:
                from PyQt6.QtGui import QSessionManager
                manager.setRestartHint(QSessionManager.RestartHint.RestartNever)
            except Exception:
                pass

    def restore_orphans(self, first=None):
        """Offer (or, for windows kept on close, simply reopen) unsaved text of Notepads that are gone.
        ``first`` = an empty start-up window that may take the first document."""
        if not self.settings["restore_unsaved"]:
            return 0
        with SS.ClaimLock():
            found = SS.orphans()
            if not found:
                return 0
            kept = [e for e in found if e.meta.get("closed")]
            lost = [e for e in found if not e.meta.get("closed")]
            take = list(kept)
            if lost:
                names = ", ".join(e.title for e in lost[:6]) + (" …" if len(lost) > 6 else "")
                plural = "s" if len(lost) > 1 else ""
                if all(e.meta.get("reason") == "logout" for e in lost):
                    head = f"Restore {len(lost)} unsaved document{plural} from before you logged out?"
                else:
                    head = f"Notepad didn't close properly. Restore {len(lost)} unsaved document{plural}?"
                r = D.Prompt(first if first is not None and first.isVisible() else None, "Notepad", head,
                             f"{names}\n\nRestored text stays unsaved until you save it; nothing on disk is "
                             "changed.", buttons=("&Restore", "&Discard", "Not &Now"), default=0, cancel=2).ask()
                if r == 0:
                    take += lost
                elif r == 1:
                    for e in lost:
                        SS.remove(e.sid)
            for e in take:
                SS.claim(e)
        for e in take:
            if first is not None and not first.ed.is_modified() and first.path is None and first.loader is None:
                w, first = first, None
            else:
                w = self.new_window()
            w.restore_entry(e)
        return len(take)

    def discard_sessions(self, parent):
        found = SS.orphans()
        if not found:
            D.message(parent, "Notepad", "There is no kept unsaved text.")
            return
        r = D.Prompt(parent, "Notepad", f"Discard {len(found)} kept unsaved document{'s' if len(found) > 1 else ''}?",
                     "Text of open Notepad windows is not affected. This can't be undone.",
                     buttons=("&Discard", "Cancel"), default=1, cancel=1).ask()
        if r == 0:
            with SS.ClaimLock():
                for e in SS.orphans():
                    SS.remove(e.sid)

    def window_closed(self):
        if not self.windows and not self.resident:
            self.qapp.quit()

    # ---- Ctrl+C / SIGTERM / SIGHUP --------------------------------------------------------------
    def install_signal_handlers(self):
        """Quit cleanly on Ctrl+C, SIGTERM and SIGHUP.  Qt's event loop doesn't let Python run
        signal handlers, so a socket pair wakes it up; unsaved documents are kept in
        ~/.cache/nfua/notepad/recovered before quitting (there is no one to answer a prompt)."""
        import signal
        import socket
        from PyQt6.QtCore import QSocketNotifier
        rd, wr = socket.socketpair()
        rd.setblocking(False)
        wr.setblocking(False)
        self._sig_socks = (rd, wr)
        signal.set_wakeup_fd(wr.fileno(), warn_on_full_buffer=False)
        self._sig_pending = list(EARLY_SIGNALS)
        EARLY_SIGNALS.clear()
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGUSR1):
            signal.signal(sig, lambda num, frame: self._sig_pending.append(num))
        CTL.register()
        self._sig_notifier = QSocketNotifier(rd.fileno(), QSocketNotifier.Type.Read)
        self._sig_notifier.activated.connect(self._on_signal)
        if self._sig_pending:                   # a signal came during start-up
            QTimer.singleShot(0, self._on_signal)

    def _on_signal(self, *_):
        try:
            while self._sig_socks[0].recv(64):
                pass
        except OSError:
            pass
        if not self._sig_pending:
            return
        nums = list(self._sig_pending)
        self._sig_pending.clear()
        import signal
        if any(n != signal.SIGUSR1 for n in nums):
            self.emergency_quit()
        else:
            self.reload_settings()

    def reload_settings(self):
        """SIGUSR1 (sent by ``notepad --set``): follow the settings file in every open window."""
        ch = set(self.settings.reload())
        for w in list(self.windows):
            w.apply_settings(ch)

    def emergency_quit(self):
        kept = []
        if self.settings["restore_unsaved"]:
            for w in list(self.windows):
                try:
                    w.autosave()
                except Exception as e:
                    sys.stderr.write(f"Notepad: autosave failed: {e}\n")
            if self.writer.flush(20) and self.writer.error is None:
                if any(w._sess_entry for w in self.windows):
                    sys.stderr.write(f"Notepad: unsaved text kept for the next start ({SS.SESSIONS})\n")
                for w in list(self.windows):
                    w._cancel_load()
                self._finish_quit()
                return
        for w in list(self.windows):
            try:
                p = w.recover_unsaved()
                if p:
                    kept.append(p)
            except Exception as e:              # keep going: other windows may still be saved
                sys.stderr.write(f"Notepad: could not keep unsaved text: {e}\n")
            w._cancel_load()
        for p in kept:
            sys.stderr.write(f"Notepad: unsaved changes kept in {p}\n")
        self._finish_quit()

    def _finish_quit(self):
        CTL.unregister()
        self.settings.save()
        self.resident = False
        for w in list(self.windows):
            w._force_close = True
            w.close()
        self.qapp.quit()

