"""The common file dialog: Open, Save As, Select Folder.

It IS the Explorer's window class (navigation pane with Quick access / This PC / Network /
Recycle Bin, address bar with breadcrumbs, Back / Forward / Recent / Up, search box, Details
and icon views with sort, right-click menus, Properties, the copy queue, dark / light look),
imported from the Explorer's folder (fdwire.EXPLORER, nfua_common.apps) the way the Desktop does, with:
  * the ribbon and the status bar hidden, the window manager's frame, a dialog window;
  * the classic command bar ("Organize", "New folder", the views button);
  * the bottom panel: File name / Folder box, the type drop-down, the portal's choices,
    Open / Save / Select Folder + Cancel, "Hide Folders" for Save.
Nothing of the Explorer is changed or written: in this process `core.save_config` does nothing,
pins go to the Explorer through its outside hook (`run.py --set pins`), "open in a new window"
goes to the real Explorer. The names used from the Explorer are listed in
tests/explorerapi_test.py.
"""
import json
import os
import subprocess
import sys
import time

import fdwire
fdwire.setup()
fdwire.explorer_on_path()

from PyQt6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, pyqtSignal      # noqa: E402
from PyQt6.QtGui import QCursor, QGuiApplication, QIcon, QKeySequence, QPainter, QShortcut, QWindow  # noqa: E402
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QHBoxLayout, QLabel, QMenu,      # noqa: E402
                             QMessageBox, QPushButton, QToolButton, QVBoxLayout, QWidget)

import core                         # noqa: E402  (the Explorer's modules)
import explorer as EX               # noqa: E402
import features as F                # noqa: E402
import look                         # noqa: E402
import widgets as W                 # noqa: E402
from look import K                  # noqa: E402

import fdcore as C                  # noqa: E402

# The dialog's own colours, as pairs (dark, light) in the Explorer's one table.
PAIRS = {
    "fd_bar":          ("#191919", "#ffffff"),   # command bar (Organize / New folder)
    "fd_bar_line":     ("#2b2b2b", "#e5e5e5"),   # 1 px under it
    "fd_bar_hover":    ("#333333", "#e5f3ff"),
    "fd_bar_down":     ("#4d4d4d", "#cce8ff"),
    "fd_bottom":       ("#202020", "#f0f0f0"),   # the panel with File name and the buttons
    "fd_bottom_line":  ("#2b2b2b", "#dfdfdf"),
    "fd_field":        ("#191919", "#ffffff"),   # File name / type boxes
    "fd_field_border": ("#7a7a7a", "#7a7a7a"),
    "fd_field_hover":  ("#c8c8c8", "#171717"),
    "fd_drop":         ("#2b2b2b", "#ffffff"),   # the open drop-down list
}
look.PAIRS.update(PAIRS)

# Explorer features a file dialog has no use for (they also build no widgets here).
FEATURES_OFF = frozenset(("tabs", "split", "info_panel", "terminal", "zoom", "fast_start", "session",
                          "selection_mode", "search_filters", "saved_searches", "global_view",
                          "expand_folders", "folder_sizes", "tags", "batch_rename"))

HIDE_FOLDERS, BROWSE_FOLDERS = "Hide Folders", "Browse Folders"
DEFAULT_SIZE = (960, 560)                       # logical px, the classic dialog's size at 100 %
FRAME_ROOM = (16, 40)                           # logical px kept free for the window manager's frame
NO_FOLDER_HERE = "You can't create a folder here. Open a folder or a drive first."


def log(msg):
    sys.stderr.write("%s: %s\n" % (fdwire.APP, msg))
    sys.stderr.flush()


# ------------------------------------------------------------------ process set-up
_STATE = {"setup": False, "look": None, "settings": None}


def _no_save(cfg):
    """core.save_config in this process: the Explorer's settings are never written from here."""
    return None


def _open_in_explorer(cfg=None, loc=EX.PC, select=None):
    """Anything that would open an Explorer window here goes to the real Explorer."""
    arg = ""
    if isinstance(loc, (tuple, list)) and loc:
        arg = loc[1] if loc[0] == "dir" and len(loc) > 1 else ("trash:" if loc[0] == "trash" else "")
    elif isinstance(loc, str):
        arg = loc
    run = os.path.join(fdwire.EXPLORER, "run.py")
    argv = ["/usr/bin/python3", run] + (["--select", select[0]] if select else ([arg] if arg else []))
    _spawn(argv)
    return None


def _spawn(argv):
    try:
        from nfua_common import scale
        env = scale.child_env(drop_prefixes=("NFUA_FILEDIALOG_",))
    except Exception:
        env = dict(os.environ)
    try:
        subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, cwd=core.HOME)
    except OSError as e:
        log("could not start %s: %s" % (argv[0], e))


def hand_pins(pins):
    """Pins changed in the dialog: the Explorer saves them (its outside hook, one writer)."""
    _spawn(["/usr/bin/python3", os.path.join(fdwire.EXPLORER, "run.py"), "--set", "pins",
            json.dumps(list(pins), ensure_ascii=False)])


def ui_font(pt=9):
    """The application font: the shell's "ui" font role (nfua_common.fonts) through the Explorer's
    widgets.ui_font, so the dialog draws the family the Explorer and its style sheet use; no family
    is named here. Called from setup(), after the QApplication exists. The role lookup itself is
    screen-free (the roles file, the desktop's xsettings XML file, fontconfig's fc-list / fc-match
    on the default PATH), so it works in the portal's D-Bus activated environment too."""
    return W.ui_font(pt)


def setup(app):
    """Once per process: the Explorer's look (following the shell-wide mode live), workers, and
    the three things a dialog must not do (write the Explorer's settings, quit with the last
    window, open Explorer windows here)."""
    if _STATE["setup"]:
        return
    _STATE["setup"] = True
    app.setStyle("Fusion")
    app.setFont(ui_font(9))                # the shell's "ui" font role, as the Explorer sets its own
    try:                                   # house rule: underlines only while Alt is held
        from nfua_common.qt import accesskeys
        _STATE["accesskeys"] = accesskeys.install(app)
    except Exception as e:                 # noqa: BLE001  (an older library: underlines stay)
        log("access keys: %s" % e)
    _STATE["look"] = EX.start_look(app)
    core.init_async()
    core.save_config = _no_save
    EX.maybe_quit = lambda: None
    EX.make_spare = lambda: None
    EX.open_window = _open_in_explorer
    base_on = F.on
    F.on = lambda cfg, key: key not in FEATURES_OFF and base_on(cfg, key)


def explorer_cfg():
    """A private copy of the Explorer's settings (pins, drive letters, hidden files, views …)."""
    cfg = json.loads(json.dumps(core.load_config()))
    cfg["native_frame"] = True
    cfg["geometry"], cfg["maximized"] = None, False
    cfg["nav_visible"] = True
    return cfg


# ------------------------------------------------------------------ the dialog's own settings
def _utf8_ok(text):
    try:
        text.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


class Settings:
    """~/.config/nfua/filedialog/config.json (fdwire.config_file) through nfua_common.config (changed keys only)."""
    DEFAULTS = {"view": "details", "size": list(DEFAULT_SIZE), "save_collapsed": False,
                "idle_minutes": 30, "last_folder": {}, "names": {}}

    def __init__(self, path=None):
        from nfua_common import config
        self.cfg = config.Config(path or fdwire.config_file(), self.DEFAULTS)

    def get(self, key):
        return self.cfg.fresh().get(key, self.DEFAULTS.get(key))

    def set(self, key, value):
        try:
            self.cfg.set(key, value)
        except Exception as e:          # a broken file: the dialog still works
            log("settings not saved (%s): %s" % (key, e))

    def remember(self, app_id, folder, name=None):
        key = app_id or "-"
        if folder and _utf8_ok(folder):
            lf = dict(self.get("last_folder") or {})
            lf.pop(key, None)
            lf[key] = folder
            while len(lf) > 200:
                lf.pop(next(iter(lf)))
            self.set("last_folder", lf)
        if name and _utf8_ok(name):
            names = dict(self.get("names") or {})
            lst = [n for n in names.get(key, []) if n != name]
            names[key] = ([name] + lst)[:12]
            while len(names) > 200:
                names.pop(next(iter(names)))
            self.set("names", names)


def settings():
    if _STATE["settings"] is None:
        _STATE["settings"] = Settings()
    return _STATE["settings"]


# ------------------------------------------------------------------ small widgets
FIELD_QSS = ("QComboBox{background:%(fd_field)s;color:%(text)s;border:1px solid %(fd_field_border)s;"
             "padding:2px 6px;min-height:17px;}"
             "QComboBox:hover{border-color:%(fd_field_hover)s;}"
             "QComboBox:focus{border-color:%(accent)s;}"
             "QComboBox:disabled{color:%(disabled)s;}"
             "QComboBox::drop-down{border:none;width:18px;}"
             "QComboBox QAbstractItemView{background:%(fd_drop)s;color:%(text)s;border:1px solid %(menu_border)s;"
             "selection-background-color:%(menu_hover)s;selection-color:%(text)s;outline:0;}"
             "QComboBox QLineEdit{background:transparent;color:%(text)s;border:none;"
             "selection-background-color:%(accent)s;selection-color:%(on_accent)s;}")


class Field(QComboBox):
    """The classic combo box: flat frame, a chevron drawn in the look's colours."""

    def __init__(self, editable=False, parent=None):
        super().__init__(parent)
        self.setEditable(editable)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(8)
        look.styled(self, FIELD_QSS)
        look.styled(self.view(), "QListView::item{padding:2px 4px;min-height:18px;}")

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W.draw_chevron(p, self.width() - 11, self.height() / 2 + 0.5, "d", 3.5,
                       K.disabled if not self.isEnabled() else K.text)
        p.end()


class BuddyLabel(QLabel):
    """A field's label whose access key (Alt+N on "File &name:") is the ONE owner of that key:
    it puts the focus into its field and selects the text, also when the field already has the
    focus (a second shortcut on the same key made Qt's presses ambiguous: every other press did
    nothing)."""

    def event(self, e):
        if e.type() == QEvent.Type.Shortcut and self.buddy() is not None:
            b = self.buddy()
            b.setFocus(Qt.FocusReason.ShortcutFocusReason)
            le = b.lineEdit() if isinstance(b, QComboBox) else None
            if le is not None:
                le.selectAll()
            return True
        return super().event(e)


class BarButton(QToolButton):
    """A flat button of the command bar (text, optional chevron menu)."""

    def __init__(self, text, menu=None, glyph=None, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setAutoRaise(True)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        if menu is not None:
            self.setMenu(menu)
            self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        look.styled(self, "QToolButton{color:%(text)s;background:transparent;border:1px solid transparent;"
                          "padding:3px 8px;}"
                          "QToolButton:hover{background:%(fd_bar_hover)s;}"
                          "QToolButton:pressed,QToolButton:open{background:%(fd_bar_down)s;}"
                          "QToolButton:disabled{color:%(disabled)s;}"
                          "QToolButton::menu-indicator{image:none;width:0;}")
        self._chev = menu is not None and glyph is None

    def sizeHint(self):
        s = super().sizeHint()
        return QSize(s.width() + (14 if self._chev else 0), max(s.height(), 26))

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._chev:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            W.draw_chevron(p, self.width() - 11, self.height() / 2 + 1, "d", 3.0, K.text)
            p.end()


class ViewButton(QToolButton):
    """The views button at the right end of the command bar: a click steps to the next view,
    the chevron opens the list (the classic "Change your view")."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setAutoRaise(True)
        self.setToolTip("Change your view.")
        self.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.setFixedSize(42, 26)
        m = QMenu(self)
        for mode, label in EX.VIEW_NAMES:
            a = m.addAction(label)
            a.setCheckable(True)
            a.setData(mode)
            a.triggered.connect(lambda _c, mode=mode: self.win.set_view(mode))
        m.aboutToShow.connect(lambda: [a.setChecked(a.data() == self.win.view_mode) for a in m.actions()])
        self.setMenu(m)
        self.clicked.connect(self.step)
        look.styled(self, "QToolButton{background:transparent;border:1px solid transparent;}"
                          "QToolButton:hover{background:%(fd_bar_hover)s;}"
                          "QToolButton:pressed{background:%(fd_bar_down)s;}"
                          "QToolButton::menu-button{border:none;width:12px;}"
                          "QToolButton::menu-arrow{image:none;}")

    def step(self):
        order = ["list", "details", "small", "medium", "large", "xlarge"]
        cur = self.win.view_mode if self.win.view_mode in order else "details"
        self.win.set_view(order[(order.index(cur) + 1) % len(order)])

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        c = K.text
        p.setPen(c)
        x, y = 8, 7                       # a small "details" sheet: three lines with a dot each
        for i in range(3):
            p.fillRect(x, y + i * 4, 2, 2, c)
            p.fillRect(x + 4, y + i * 4, 10, 2, c)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W.draw_chevron(p, self.width() - 7, self.height() / 2 + 1, "d", 3.0, c)
        p.end()


class HideButton(QToolButton):
    """Save As: "^ Hide Folders" / "v Browse Folders" at the bottom left."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setAutoRaise(True)
        self.setText(HIDE_FOLDERS)
        look.styled(self, "QToolButton{color:%(text)s;background:transparent;border:none;padding:2px 4px 2px 20px;}"
                          "QToolButton:hover{color:%(link)s;}")

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W.draw_chevron(p, 9, self.height() / 2 + 0.5, "d" if self.win.collapsed else "u", 3.5,
                       K.link if self.underMouse() else K.text)
        p.end()


# ------------------------------------------------------------------ the dialog
class Chooser(EX.ExplorerWindow):
    """One file dialog. `finished(code, results)`: 0 + fdcore.answer(...) when a choice was
    made, 1 + {} for Cancel / Esc / closing, 2 + {} when the caller closed it (portal Close)."""

    finished = pyqtSignal(int, object)

    def __init__(self, req, start=None, store=None):
        self.req = req
        self.store = store or settings()
        self._done = False
        self._typed = None                    # patterns typed in the name box ("*.py")
        self.name_edited = False              # True only when user manually edited the File name box
        self._from_selection = False          # True while File name holds text populated from selection
        self._setting_name = False
        self._booting = True
        self._foreign = None
        self.t_built = None
        start = start or self._start_folder()
        cfg = explorer_cfg()
        view = self.store.get("view")
        if view in dict(EX.VIEW_NAMES):
            cfg["view"] = view
        super().__init__(cfg, ("dir", start) if start else EX.PC)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.drive_timer.stop()               # drives are read when This PC or the pane needs them
        self.setWindowFlag(Qt.WindowType.Dialog, True)
        self.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint, False)
        self.header.hide()
        self.status.hide()
        self._build_dialog()
        self._booting = False
        self._apply_type_filter()
        self._update_chrome()
        self.setWindowTitle(req.title)
        w, h = self.store.get("size") or DEFAULT_SIZE
        try:
            self.resize(max(560, int(w)), max(360, int(h)))
        except (TypeError, ValueError):
            self.resize(*DEFAULT_SIZE)
        if req.mode == C.SAVE and self.store.get("save_collapsed"):
            QTimer.singleShot(0, lambda: self.set_collapsed(True))
        self.t_built = time.monotonic()

    # ---------------------------------------------------------------- where it starts
    def _start_folder(self):
        r = self.req
        for p in (r.current_folder, os.path.dirname(r.current_file) if r.current_file else "",
                  (self.store.get("last_folder") or {}).get(r.app_id or "-")):
            if p and os.path.isdir(p):
                return os.path.abspath(p)
        docs = os.path.join(core.HOME, "Documents")
        return docs if os.path.isdir(docs) else core.HOME

    # ---------------------------------------------------------------- building
    def _build_dialog(self):
        r = self.req
        # command bar between the address row and the panes
        self.cmdbar = QWidget()
        self.cmdbar.setFixedHeight(34)
        self.cmdbar.setAutoFillBackground(True)
        look.styled(self.cmdbar, "QWidget#fdbar{background:%(fd_bar)s;border-bottom:1px solid %(fd_bar_line)s;}")
        self.cmdbar.setObjectName("fdbar")
        self.cmdbar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        cb = QHBoxLayout(self.cmdbar)
        cb.setContentsMargins(6, 3, 8, 3)
        cb.setSpacing(2)
        self.organize = BarButton("Organize", self._organize_menu())
        self.b_newfolder = BarButton("New folder")
        self.b_newfolder.clicked.connect(self.new_folder)
        cb.addWidget(self.organize)
        cb.addWidget(self.b_newfolder)
        cb.addStretch(1)
        self.b_views = ViewButton(self)
        cb.addWidget(self.b_views)
        self.outer.insertWidget(self.outer.indexOf(self.split), self.cmdbar)

        # the bottom panel
        self.bottom = QWidget()
        self.bottom.setObjectName("fdbottom")
        self.bottom.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        look.styled(self.bottom, "QWidget#fdbottom{background:%(fd_bottom)s;border-top:1px solid %(fd_bottom_line)s;}"
                                 "QLabel{color:%(text)s;background:transparent;}"
                                 "QCheckBox{color:%(text)s;background:transparent;}")
        bl = QVBoxLayout(self.bottom)
        bl.setContentsMargins(12, 9, 12, 11)
        bl.setSpacing(7)

        self.name_label = BuddyLabel("&Folder:" if r.mode in (C.FOLDER, C.SAVE_FILES) else "File &name:")
        self.name = Field(editable=True)
        self.name.lineEdit().returnPressed.connect(self.accept)
        self.name.lineEdit().textEdited.connect(self._name_typed)
        self.name.lineEdit().textChanged.connect(self._name_changed)
        self.name_label.setBuddy(self.name)
        for n in (self.store.get("names") or {}).get(r.app_id or "-", []) if r.mode in (C.OPEN, C.SAVE) else []:
            self.name.addItem(n)
        self.name.setCurrentIndex(-1)
        self.name.setEditText("")
        self.types = Field()
        for f in r.filters:
            self.types.addItem(f.label())
        if r.filters:
            self.types.setCurrentIndex(r.filter_index)
        self._type_index = r.filter_index
        self.types.currentIndexChanged.connect(self._type_changed)
        self.types_label = BuddyLabel("Save as &type:")
        self.types_label.setBuddy(self.types)

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        lab_w = 86
        self.name_label.setFixedWidth(lab_w)
        self.name_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row1.addWidget(self.name_label)
        row1.addWidget(self.name, 1)
        if r.mode == C.OPEN and r.filters:
            self.types.setFixedWidth(230)
            row1.addWidget(self.types)
        bl.addLayout(row1)
        if r.mode == C.SAVE:
            row2 = QHBoxLayout()
            row2.setSpacing(8)
            self.types_label.setFixedWidth(lab_w)
            self.types_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row2.addWidget(self.types_label)
            row2.addWidget(self.types, 1)
            bl.addLayout(row2)
            self.types.setEnabled(bool(r.filters))
            if not r.filters:
                self.types.addItem("All files (*.*)")

        row3 = QHBoxLayout()
        row3.setSpacing(8)
        self.b_hide = None
        if r.mode == C.SAVE:
            self.b_hide = HideButton(self)
            self.b_hide.clicked.connect(lambda: self.set_collapsed(not self.collapsed))
            row3.addWidget(self.b_hide)
        row3.addStretch(1)
        self.choice_widgets = {}
        for ch in r.choices:
            if ch.is_check:
                w = QCheckBox(C.plain_text(ch.label))        # the caller's text: an & is a real &
                w.setChecked(ch.value == "true")
                w.toggled.connect(lambda on, ch=ch: setattr(ch, "value", "true" if on else "false"))
                row3.addWidget(w)
            else:
                lab = QLabel(C.plain_text(ch.label + ":" if ch.label and not ch.label.endswith(":") else ch.label))
                lab.setTextFormat(Qt.TextFormat.PlainText)
                w = Field()
                for vid, vlabel in ch.values:
                    w.addItem(vlabel, vid)
                w.setCurrentIndex([v for v, _ in ch.values].index(ch.value))
                w.currentIndexChanged.connect(lambda i, ch=ch, w=w: setattr(ch, "value", w.itemData(i)))
                lab.setBuddy(w)
                row3.addWidget(lab)
                row3.addWidget(w)
            self.choice_widgets[ch.id] = w
            row3.addSpacing(10)
        # the dialog's own access keys (Alt+N / Alt+F name box, Alt+T type, Alt+D address) stay
        # the dialog's: an app's accept label that asks for one of them shows no access key
        taken = {C.access_key(self.name_label.text()), "n", "d"} | ({"t"} if r.mode == C.SAVE else set())
        label = r.accept_label
        if C.access_key(label) in taken:
            label = C.drop_access_key(label)
        self.b_accept = QPushButton(label)
        self.b_accept.setDefault(True)
        self.b_accept.clicked.connect(self.accept)
        self.b_cancel = QPushButton("Cancel")
        self.b_cancel.clicked.connect(self.cancel)
        for b in (self.b_accept, self.b_cancel):
            b.setMinimumWidth(88)
        row3.addWidget(self.b_accept)
        row3.addWidget(self.b_cancel)
        bl.addLayout(row3)
        self.outer.addWidget(self.bottom)
        self.collapsed = False

        esc = QShortcut(QKeySequence("Escape"), self)
        esc.setContext(Qt.ShortcutContext.WindowShortcut)
        esc.activated.connect(self._escape)
        if C.access_key(self.name_label.text()) != "n":     # "&Folder:" owns Alt+F; Alt+N still finds
            alt_n = QShortcut(QKeySequence("Alt+N"), self)  # the box (one owner: the label has no N)
            alt_n.activated.connect(lambda: self.name_label.event(QEvent(QEvent.Type.Shortcut)))
        if r.mode == C.SAVE and r.current_name:
            self._set_name_text(r.current_name)
        if r.mode == C.SAVE:
            QTimer.singleShot(0, self._select_stem)

    def _select_stem(self):
        """Save: the name is ready to type over, without its extension (classic behaviour)."""
        le = self.name.lineEdit()
        le.setFocus()
        t = le.text()
        stem = len(t) - len(os.path.splitext(t)[1]) if "." in t.lstrip(".") else len(t)
        le.setSelection(0, stem)

    def _organize_menu(self):
        m = QMenu(self)
        m.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)
        acts = {}

        def add(text, fn, key=None):
            a = m.addAction(text)
            a.triggered.connect(fn)
            if key:
                a.setShortcut(QKeySequence(key))
                a.setShortcutVisibleInContextMenu(True)
            acts[text] = a
            return a
        add("Cut", lambda: self.copy(cut=True), "Ctrl+X")
        add("Copy", self.copy, "Ctrl+C")
        add("Paste", lambda: self.paste(), "Ctrl+V")
        if hasattr(self, "undo"):
            add("Undo", self.undo, "Ctrl+Z")
            add("Redo", self.redo, "Ctrl+Y")
        add("Select all", self.select_all, "Ctrl+A")
        m.addSeparator()
        layout = m.addMenu("Layout")
        nav = layout.addAction("Navigation pane")
        nav.setCheckable(True)
        nav.triggered.connect(lambda on: self.nav.setVisible(on))
        m.addSeparator()
        add("Delete", lambda: self.delete())
        add("Rename", self.rename_selected)
        add("Properties", lambda: self.show_properties())
        m.addSeparator()
        add("Close", self.cancel)

        def refresh():
            here = self.loc is not None and self.loc[0] == "dir"
            sel = bool(here and self.selected_entries())
            for k in ("Cut", "Copy", "Delete", "Rename"):
                acts[k].setEnabled(sel)
            acts["Paste"].setEnabled(here and bool(self.clipboard_files()))
            acts["Properties"].setEnabled(here)
            nav.setChecked(self.nav.isVisible())
        m.aboutToShow.connect(refresh)
        return m

    # ---------------------------------------------------------------- Explorer overrides
    def _update_chrome(self):
        super()._update_chrome()
        if hasattr(self, "req"):
            self.setWindowTitle(self.req.title)
        if hasattr(self, "b_newfolder"):
            on = self.current_dir() is not None
            self.b_newfolder.setEnabled(on)
            self.b_newfolder.setToolTip("" if on else NO_FOLDER_HERE)

    def set_view(self, mode, save=True):
        super().set_view(mode, save=False)
        if save and not self._booting:
            self.store.set("view", self.view_mode)

    def _remember(self, **values):            # per-folder memory is the Explorer's; the sort and
        if "view" in values and not self._booting:     # view choice stay the dialog's own
            self.store.set("view", values["view"])

    def _pins_changed(self):
        EX.pins_changed(self.cfg)             # this window follows at once (save_config does nothing here)
        hand_pins(self.cfg["pins"])

    def new_tab(self, loc=EX.PC, select=None, switch=True, panes=None):
        if self._booting or not getattr(self, "tabs", None):
            return super().new_tab(loc, select=select, switch=switch, panes=panes)
        self.navigate(loc, select=select)     # no tabs in a dialog: "open in new tab" opens here
        return None

    def navigate(self, loc, record=True, select=None):
        old = self.loc
        super().navigate(loc, record=record, select=select)
        if not self._booting:
            if hasattr(self, "name") and self.loc != old:
                self._name_on_navigate()
            self._apply_type_filter()

    def _name_on_navigate(self):
        """Another place: in Open and Select Folder the File name / Folder box is cleared (the name
        of a file or folder of the place before means nothing here, and Open would answer
        "File not found."); a typed pattern ("*.py") that still filters the list stays. Save As
        keeps the name: choosing the folder after typing the name is how Save As is used. Going
        into a search keeps it as well (still the same place)."""
        if self.req.mode == C.SAVE or (self.loc and self.loc[0] == "search"):
            return
        text = self.name.currentText().strip()
        if self._typed and C.is_pattern(text) and not text.startswith('"'):
            return
        if text:
            self._set_name_text("")

    def new_folder(self):
        """"New folder" / Ctrl+Shift+N: only in a folder; elsewhere (This PC, Quick access, Network,
        Recycle Bin, a search) the button is off and the key says why instead of doing nothing."""
        if self.current_dir() is None:
            QApplication.beep()
            return self._error(NO_FOLDER_HERE)
        return super().new_folder()

    def _selection_changed(self, *a):
        super()._selection_changed(*a)
        if not self._booting and hasattr(self, "name"):
            self._selection_to_name()

    def open_entry(self, e):
        """Double-click: a folder (or drive, link to a folder) is entered; a file is chosen."""
        if e is None:
            return
        if e.is_dir or EX.DV.is_uri(e.path) or e.path.startswith("::search:") or (self.loc and self.loc[0] == "trash"):
            return super().open_entry(e)
        if self.req.mode in (C.FOLDER, C.SAVE_FILES):
            return
        if self.req.mode == C.OPEN:
            self._finish_paths([e.path])
        else:
            self._set_name_text(e.name)
            self.accept()

    def open_selected(self):
        """Enter in the file list: one folder is entered; files are chosen."""
        if self.loc and self.loc[0] == "trash":
            return
        entries = self.selected_entries()
        dirs = [e for e in entries if e.is_dir]
        if len(entries) == 1 and dirs:
            return self.open_entry(dirs[0])
        if self.req.mode == C.OPEN:
            files = [e for e in entries if not e.is_dir and not e.path.startswith("::")]
            if len(files) == 1 and EX.DV.is_uri(files[0].path):
                return self.open_entry(files[0])
            paths = [e.path for e in files if not EX.DV.is_uri(e.path)]
            if paths:
                self._finish_paths(paths if self.req.multiple else paths[:1])
            return
        self.accept()

    def closeEvent(self, e):
        if not self.collapsed and not self.isMaximized():
            self.store.set("size", [self.width(), self.height()])
        if not self._done:
            self._done = True
            self.finished.emit(1, {})
        super().closeEvent(e)

    # ---------------------------------------------------------------- filters
    def _entry_ok(self, e):
        if self.req.mode in (C.FOLDER, C.SAVE_FILES):
            return e.is_dir
        if e.is_dir:
            return True
        if self._typed:
            low = e.name.lower()
            import fnmatch
            return any(fnmatch.fnmatchcase(low, p.lower()) for p in self._typed)
        f = self.current_filter()
        return f is None or f.matches(e.name)

    def current_filter(self):
        i = self.types.currentIndex() if hasattr(self, "types") else self.req.filter_index
        return self.req.filters[i] if 0 <= i < len(self.req.filters) else None

    def _apply_type_filter(self):
        if self.loc is None or self.loc[0] == "pc":
            return
        sel = self.selected_paths()
        self.model.result_filter = self._entry_ok
        self.model.refilter()
        if sel:
            self.select_paths(sel)
        self._selection_changed()

    def _type_changed(self, i):
        old = self.req.filters[self._type_index] if 0 <= self._type_index < len(self.req.filters) else None
        new = self.req.filters[i] if 0 <= i < len(self.req.filters) else None
        self._type_index = i
        self._typed = None
        if self.req.mode == C.SAVE:
            t = self.name.currentText()
            n = C.change_ext(t, old, new)
            if n != t:
                self.name.setEditText(n)
        self._apply_type_filter()

    # ---------------------------------------------------------------- the name box
    def _set_name_text(self, text, from_selection=False):
        self._setting_name = True
        try:
            self.name.setEditText(text)
        finally:
            self._setting_name = False
        self.name_edited = False
        self._from_selection = from_selection

    def _name_typed(self, _text):
        self._user_typed = True
        self.name_edited = True
        self._from_selection = False

    def _name_changed(self, _text):
        if not self._setting_name:
            self._from_selection = False

    def _selection_to_name(self):
        if self.name.lineEdit().hasFocus():
            return
        if self.loc and self.loc[0] == "trash":
            return
        entries = [e for e in self.selected_entries() if not e.path.startswith("::")]
        here = self.current_dir()
        if here is not None:                  # rows of the folder before, until the new listing is in
            entries = [e for e in entries if os.path.dirname(os.path.abspath(e.path)) == here]
        mode = self.req.mode
        if mode in (C.FOLDER, C.SAVE_FILES):
            dirs = [e for e in entries if e.is_dir]
            if len(dirs) == 1:
                self._set_name_text(dirs[0].name, from_selection=True)
            return
        files = [e for e in entries if not e.is_dir]
        if not files:
            if mode == C.OPEN and self._from_selection and not self._typed:
                self._set_name_text("", from_selection=False)
            return
        if mode == C.SAVE:
            self._set_name_text(files[0].name, from_selection=True)
        elif len(files) == 1 or not self.req.multiple:
            self._set_name_text(files[0].name, from_selection=True)
        else:
            self._set_name_text(C.format_names([e.name for e in files]), from_selection=True)

    # ---------------------------------------------------------------- accepting
    def _folder(self):
        return self.current_dir()

    def accept(self):
        if self._done:
            return
        if self.loc and self.loc[0] == "trash" and not self.name_edited:
            QApplication.beep()
            return
        r, text = self.req, self.name.currentText().strip()
        folder = self._folder()
        entries = [e for e in self.selected_entries() if not e.path.startswith("::")]
        if not self.name_edited and self._from_selection and entries:
            if r.mode in (C.FOLDER, C.SAVE_FILES):
                dirs = [e.path for e in entries if e.is_dir]
                if len(dirs) == 1:
                    return self._finish_folder(dirs[0])
            elif r.mode == C.OPEN:
                dirs = [e for e in entries if e.is_dir]
                if len(entries) == 1 and dirs:
                    return self.open_entry(dirs[0])
                files = [e.path for e in entries if not e.is_dir]
                if files:
                    return self._finish_paths(files if r.multiple else files[:1])
        if not text:
            if r.mode in (C.FOLDER, C.SAVE_FILES):
                dirs = [e.path for e in entries if e.is_dir]
                if len(dirs) == 1:
                    return self._finish_folder(dirs[0])
                if folder:
                    return self._finish_folder(folder)
                return self._error("Choose a folder.")
            if r.mode == C.OPEN:
                dirs = [e for e in entries if e.is_dir]
                if len(entries) == 1 and dirs:
                    return self.open_entry(dirs[0])
                files = [e.path for e in entries if not e.is_dir]
                if files:
                    return self._finish_paths(files if r.multiple else files[:1])
            QApplication.beep()
            return
        if folder is None:
            if r.mode == C.SAVE and (not self.name_edited or (not os.path.isabs(os.path.expanduser(text)) and not text.startswith("file://"))):
                return self._error("You can't save here. Please choose another location.")
            is_pat = r.mode in (C.OPEN, C.SAVE) and C.is_pattern(text) and not text.startswith('"')
            is_abs = self.name_edited and (os.path.isabs(os.path.expanduser(text)) or text.startswith("file://"))
            if not is_pat and not is_abs:
                if r.mode in (C.FOLDER, C.SAVE_FILES):
                    return self._error("%s\nPath does not exist.\nCheck the path and try again." % text)
                return self._error("%s\nFile not found.\nCheck the file name and try again." % text)
        what = C.interpret(text, folder, r.mode, self.current_filter(), r.multiple, allow_path=self.name_edited)
        kind = what[0]
        if kind == "none":
            return
        if kind == "filter":
            self._typed = what[1]
            self._apply_type_filter()
            return
        if kind == "navigate":
            self._set_name_text("")
            return self.navigate(("dir", what[1]))
        if kind == "error":
            return self._error(what[2])
        if kind == "replace":
            if not self.ask_replace(what[1]):
                return
            return self._finish_paths([what[1]])
        if r.mode in (C.FOLDER, C.SAVE_FILES):
            return self._finish_folder(what[1][0])
        return self._finish_paths(what[1])

    def _finish_folder(self, folder):
        if not os.path.isdir(folder):
            return self._error("%s\nPath does not exist.\nCheck the path and try again." % folder)
        if self.req.mode == C.SAVE_FILES:
            if not os.access(folder, os.W_OK | os.X_OK):
                return self._error("%s\nYou can't save here. Please choose another location." % folder)
            paths, exist = C.save_files_targets(folder, self.req.files)
            if exist and not self.ask_replace(exist[0] if len(exist) == 1 else None, len(exist), folder):
                return
            return self._finish(0, paths, folder)
        if self.req.writable and not os.access(folder, os.W_OK | os.X_OK):
            return self._error("%s\nYou can't save here. Please choose another location." % folder)
        return self._finish(0, [folder], folder)

    def _finish_paths(self, paths):
        folder = os.path.dirname(paths[0]) if paths else None
        if self.req.mode == C.OPEN:
            missing = [p for p in paths if not os.path.exists(p)]
            if missing:
                return self._error("%s\nFile not found.\nCheck the file name and try again." % os.path.basename(missing[0]))
            if self.req.writable:
                ro = [p for p in paths if not os.access(p, os.W_OK)]
                if ro:
                    return self._error("%s\nThis file is read-only. Please choose a writable file." % os.path.basename(ro[0]))
        elif self.req.mode == C.SAVE:
            for p in paths:
                parent = os.path.dirname(p)
                if not os.path.isdir(parent):
                    return self._error("%s\nPath does not exist.\nCheck the path and try again." % parent)
                if not os.access(parent, os.W_OK | os.X_OK):
                    return self._error("%s\nYou can't save here. Please choose another location." % parent)
        return self._finish(0, paths, folder)

    def _finish(self, code, paths, folder=None):
        if self._done:
            return
        res = C.answer(paths, self.req, self.types.currentIndex() if self.req.filters else None) if code == 0 else {}
        self._done = True
        if code == 0:
            name = os.path.basename(paths[0]) if (paths and self.req.mode in (C.OPEN, C.SAVE) and len(paths) == 1) else None
            self.store.remember(self.req.app_id, folder, name)
        self.finished.emit(code, res)
        self.close()

    def cancel(self):
        if not self._done:
            self._done = True
            self.finished.emit(1, {})
        self.close()

    def close_by_caller(self):
        """org.freedesktop.impl.portal.Request.Close"""
        if not self._done:
            self._done = True
            self.finished.emit(2, {})
        self.close()

    def _escape(self):
        if self.addr.line.isVisible():          # Esc first leaves the address edit (Explorer's own)
            return
        self.cancel()

    # ---------------------------------------------------------------- questions
    def _box(self, title, text, kind="warning", yes_no=False):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        box.setIconPixmap(core.icon(kind).pixmap(32, 32))
        if yes_no:
            box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            box.setDefaultButton(QMessageBox.StandardButton.No)
        else:
            box.setStandardButtons(QMessageBox.StandardButton.Ok)
        for b in box.buttons():
            b.setIcon(QIcon())
            label = b.text().replace("&", "")
            b.setText(label)
            if label[:1].isalpha():
                b.setShortcut(QKeySequence(label[0]))
        self._last_box = box
        return box.exec()

    def _error(self, text):
        self._box(self.req.title, text, "warning")

    def ask_replace(self, path, count=1, folder=None):
        if path is not None:
            text = C.replace_text(path)
        else:
            text = "%d files already exist in %s.\nDo you want to replace them?" % (count, folder)
        return self._box("Confirm Save As", text, "warning", yes_no=True) == QMessageBox.StandardButton.Yes

    # ---------------------------------------------------------------- Hide Folders (Save)
    def set_collapsed(self, on):
        if self.req.mode != C.SAVE or on == self.collapsed:
            return
        if on:
            self._full_h = self.height()
        self.collapsed = on
        self.split.setVisible(not on)
        self.cmdbar.setVisible(not on)
        self.b_hide.setText(BROWSE_FOLDERS if on else HIDE_FOLDERS)
        self.store.set("save_collapsed", on)
        if on:
            QTimer.singleShot(0, lambda: self.resize(self.width(), self.minimumSizeHint().height()))
        else:
            self.resize(self.width(), max(getattr(self, "_full_h", DEFAULT_SIZE[1]), 360))
        self.b_hide.update()

    # ---------------------------------------------------------------- placing
    def place_for(self, parent):
        """Transient for the caller's window ("x11:<hex>"), centred over it; else centred on the
        screen under the pointer."""
        rect = None
        if parent.startswith("x11:"):
            try:
                xid = int(parent[4:], 16)
            except ValueError:
                xid = 0
            if xid:
                self.winId()
                fw = QWindow.fromWinId(xid)
                if fw is not None:
                    self.windowHandle().setTransientParent(fw)
                    self._foreign = fw
                    g = fw.geometry()
                    if g.width() > 50:
                        rect = g
                        top = fw.mapToGlobal(QPoint(0, 0))
                        rect = QRect(top, g.size())
        screen = QGuiApplication.screenAt(rect.center() if rect else QCursor.pos()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        self.fit_to(area)
        base = rect if rect is not None and area.intersects(rect) else area
        x = base.x() + (base.width() - self.width()) // 2
        y = base.y() + (base.height() - self.height()) // 2
        x = max(area.left(), min(x, area.right() - self.width()))
        y = max(area.top(), min(y, area.bottom() - self.height()))
        self.move(x, y)

    def fit_to(self, area):
        """The whole dialog (with its frame) fits the work area: a size saved on a bigger screen
        (or a 1366x768 one at 100 %) is cut down, never below what the panels need when that fits."""
        room_w, room_h = area.width() - FRAME_ROOM[0], area.height() - FRAME_ROOM[1]
        w, h = min(self.width(), room_w), min(self.height(), room_h)
        if (w, h) != (self.width(), self.height()):
            self.resize(max(w, 1), max(h, 1))

    def state(self):
        """For --status and the tests."""
        return {"mode": self.req.mode, "title": self.req.title, "app_id": self.req.app_id,
                "folder": self.current_dir(), "loc": list(self.loc) if self.loc else None,
                "view": self.view_mode, "name": self.name.currentText(),
                "filter": self.types.currentText() if self.req.filters else None,
                "rows": [e.name for e in self.model.rows] if self.loc and self.loc[0] != "pc" else [],
                "collapsed": self.collapsed, "wid": int(self.winId()),
                "organize": _global_rect(self.organize), "types_box": _global_rect(self.types),
                "views": _global_rect(self.b_views)}


def _global_rect(w):
    """[x, y, w, h] of a widget on the screen in device pixels (tests click there)."""
    if w is None or not w.isVisible():
        return None
    r = w.devicePixelRatioF()
    p = w.mapToGlobal(QPoint(0, 0))
    return [round(p.x() * r), round(p.y() * r), round(w.width() * r), round(w.height() * r)]
