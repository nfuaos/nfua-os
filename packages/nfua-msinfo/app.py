"""The System Information window (PyQt6), in the classic system-information layout. Started by
run.py with Qt's own scaling turned off (model B): every size is a design size x the session scale.

Left the category tree, right the table of the selected category, at the bottom the Find bar
("Find what", Find / Stop Find, Close Find, "Search selected category only", "Search category
names only"). Menus File (Export, Close), Edit (Copy, Select All, Find), View (System Summary,
Refresh), Help (About). Follows the shell's "apps" dark / light mode live. Read-only."""

import os

from PyQt6.QtCore import QPointF, QSize, Qt, QTimer
from PyQt6.QtGui import (QAction, QColor, QImage, QKeySequence, QPainter, QShortcut,
                         QPen, QPolygonF)
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox,
                             QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QPushButton,
                             QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import wire  # noqa: F401  (finds the library)
from nfua_common import assets, cli, config, instance, paths, scale, theme
from nfua_common.qt import about, accesskeys, crisp, filedialog, leave, marks, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

import info

APP = wire.APP
TITLE = "System Information"
SOCK = instance.socket_path(APP)
ROLE = Qt.ItemDataRole.UserRole
KEYS = {"refresh": cli.Action("read everything again (View > Refresh)")}

# ------------------------------------------------------------------ colours (dark / light)
OVERRIDES = {
    "dark": {"tree": "#191919", "table": "#191919", "table_text": "#ffffff", "chevron": "#b8b8b8",
             "header_line": "#636363", "row_sel": theme.DARK["accent"], "row_sel_text": "#ffffff",
             "find_bar": "#2b2b2b"},
    "light": {"tree": "#ffffff", "table": "#ffffff", "table_text": "#000000", "chevron": "#5f5f5f",
              "header_line": "#d7d7d7", "row_sel": "#cce8ff", "row_sel_text": "#000000",
              "find_bar": "#f0f0f0"},
}
MODE = {"now": "dark"}
C = {}


def table(mode):
    return dict(theme.LIGHT if mode == "light" else theme.DARK, **OVERRIDES[mode])


def use(mode):
    MODE["now"] = "light" if mode == "light" else "dark"
    C.clear()
    C.update(table(MODE["now"]))
    return C


use("dark")


def state_file():
    return paths.config_dir(wire.FILES, "state.json")


# ------------------------------------------------------------------ pictures
def _p(img, size):
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, size >= 24)
    p.scale(size / 16.0, size / 16.0)
    return p


_SLOTS = []


def slots():
    """The app's icon slots (assets/slots.json), loaded once."""
    if not _SLOTS:
        _SLOTS.append(assets.load(os.path.join(wire.HERE, "assets", "slots.json")))
    return _SLOTS[0]


def slot_image(sid, size, colour=None):
    """QImage of SIZE px for a slot the user assigned a picture to; None = draw our own."""
    try:
        r = slots().resolve(sid, size)
    except (OSError, ValueError, KeyError):
        return None
    if r.kind == "none":
        return None
    from nfua_common.qt import assets as qassets
    pm = qassets.pixmap(r, size, colour)
    return None if pm.isNull() else pm.toImage()


def icon_image(size):
    """The app icon (slot msinfo.app): the user's set picture carried in icons/app (appicon.py)."""
    import appicon
    return appicon.image(size)


def app_icon():
    import appicon
    return appicon.qicon()


def chevron_png(path, size, open_, color):
    own = slot_image("msinfo.tree-open" if open_ else "msinfo.tree-closed", size, color)
    if own is not None:
        own.save(path)
        return path
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = _p(img, size)
    p.translate(8, 8)
    if open_:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.rotate(45)
        p.drawPolygon(QPolygonF([QPointF(-0.5, -3.5), QPointF(-0.5, 2.8), QPointF(-6.8, 2.8)]).translated(2.6, 0.4))
    else:
        p.setPen(QPen(QColor(color), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(QPolygonF([QPointF(-2, -4), QPointF(2, 0), QPointF(-2, 4)]))
    p.end()
    img.save(path)
    return path


# ------------------------------------------------------------------ look
def amp(text):
    """Dynamic text for a plain QLabel / button / menu title: "&" doubled, so the shell's access-key style
    never eats it (a search for "R&D" or a page note with a path stays as it is)."""
    return str(text).replace("&", "&&")


class Look:
    def __init__(self, s):
        self.s = float(s or 1.0)

    def px(self, v):
        return int(round(v * self.s))

    def font(self, size=12, bold=False):
        return crisp.px_font(self.px(size), bold=bold)

    def qss(self):
        px = self.px
        cache = paths.cache_dir(wire.FILES, "img-%d" % px(16))
        os.makedirs(cache, exist_ok=True)
        b = {}
        for name, open_ in (("closed", False), ("open", True)):
            b[name] = chevron_png(os.path.join(cache, "branch-%s-%s.png" % (name, MODE["now"])),
                                  px(16), open_, C["chevron"])
        m = theme.scaled(self.s)
        base = theme.style_sheet(font=None, light=MODE["now"] == "light", scale=self.s,
                                 metrics={"scrollbar": 17}, indicators=True,
                                 **marks.for_sheet(C, m["indicator"]))
        d = dict(C, px1=max(1, px(1)), closed=b["closed"], open=b["open"], item_h=px(18), tb=px(2),
                 mb=px(7), pad="%dpx %dpx" % (px(2), px(4)), find_pad="%dpx %dpx" % (px(6), px(8)))
        return base + """
QMainWindow, QWidget#central { background:%(window)s; }
QMenuBar { background:%(window)s; color:%(text)s; border:none; padding:0 %(tb)dpx; }
QMenuBar::item { background:transparent; padding:%(tb)dpx %(mb)dpx; }
QMenuBar::item:selected { background:%(hover)s; }
QMenuBar::item:pressed { background:%(hover_list)s; }
QSplitter::handle { background:%(line)s; }
QTreeWidget#categories, QTreeWidget#items { background:%(table)s; color:%(table_text)s;
    border:%(px1)dpx solid %(border)s; outline:0; }
QTreeWidget#categories::item, QTreeWidget#items::item { height:%(item_h)dpx; border:none; padding:0 %(tb)dpx; }
QTreeWidget#categories::item:hover, QTreeWidget#items::item:hover { background:%(hover_list)s; }
QTreeWidget#categories::item:selected:active, QTreeWidget#items::item:selected:active { background:%(row_sel)s; color:%(row_sel_text)s; }
QTreeWidget#categories::item:selected:!active, QTreeWidget#items::item:selected:!active { background:%(selected_inactive)s; color:%(table_text)s; }
QTreeView::branch { background:transparent; }
QTreeWidget#categories { show-decoration-selected:1; }
QTreeView::branch:selected:active { background:%(row_sel)s; }
QTreeView::branch:selected:!active { background:%(selected_inactive)s; }
QTreeView::branch:has-children:closed { image:url(%(closed)s); }
QTreeView::branch:has-children:open { image:url(%(open)s); }
QHeaderView::section { background:%(table)s; color:%(text_dim)s; border:none;
    border-right:%(px1)dpx solid %(header_line)s; border-bottom:%(px1)dpx solid %(line)s; padding:%(pad)s; }
QWidget#findbar { background:%(find_bar)s; border-top:%(px1)dpx solid %(line)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel#note { color:%(text_dim)s; }
QCheckBox { color:%(text)s; background:transparent; }
QLineEdit { background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s; padding:%(pad)s;
    selection-background-color:%(accent)s; selection-color:#ffffff; }
QLineEdit:hover { border-color:%(field_border_hover)s; }
QLineEdit:focus { border-color:%(field_border_focus)s; }
QDialog { background:%(dialog)s; color:%(text)s; }
QPushButton:default { border:%(tb)dpx solid %(accent)s; }
""" % d


# ------------------------------------------------------------------ the window
class SysInfo(QMainWindow):
    def __init__(self, look, src=None):
        super().__init__()
        self.look = look
        self.src = src or info.Src()
        self.pages = info.tree()
        self.cache = {}
        self.modules_pid = None
        self.find_state = None          # (text, list of hits, index) while a search is open
        self.setWindowTitle(TITLE)
        self.setObjectName(APP)
        self.build_ui()
        st = config.read(state_file())
        qws.restore(self, st.get("geometry"), default=(look.px(780), look.px(560)))
        self.track = qws.NormalTracker(self)
        sp = st.get("splitter")
        if isinstance(sp, list) and len(sp) == 2:
            self.split.setSizes([int(x) for x in sp])
        self.show_page(("System Summary",))

    # ------------------------------------------------------------ UI
    def build_ui(self):
        px = self.look.px
        a = self.actions = {}

        def act(key, text, slot, shortcut=None):
            x = QAction(text, self)
            x.triggered.connect(slot)
            if shortcut:
                x.setShortcut(QKeySequence(shortcut))
            a[key] = x
            return x

        mb = self.menuBar()
        m = mb.addMenu("&File")
        m.addAction(act("export", "&Export...", self.export_dialog))
        m.addSeparator()
        m.addAction(act("close", "&Close", self.close))
        m = mb.addMenu("&Edit")
        m.addAction(act("copy", "&Copy", self.copy, "Ctrl+C"))
        m.addAction(act("selectall", "Select &All", self.select_all, "Ctrl+A"))
        m.addSeparator()
        m.addAction(act("find", "&Find", self.open_find, "Ctrl+F"))
        m = mb.addMenu("&View")
        m.addAction(act("summary", "&System Summary", lambda: self.show_page(("System Summary",))))
        m.addSeparator()
        m.addAction(act("refresh", "&Refresh", self.refresh, "F5"))
        m = mb.addMenu("&Help")
        m.addAction(act("about", "&About System Information", self.about))

        central = QWidget()
        central.setObjectName("central")
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(max(1, px(4)))
        self.cats = QTreeWidget()
        self.cats.setObjectName("categories")
        self.cats.setHeaderHidden(True)
        self.cats.setIndentation(px(19))
        self.cats.setUniformRowHeights(True)
        self.items_by_path = {}

        def add(parent, pages, path=()):
            for pg in pages:
                it = QTreeWidgetItem([pg.name])
                p = path + (pg.name,)
                it.setData(0, ROLE, p)
                it.setSizeHint(0, QSize(0, px(18)))
                self.items_by_path[p] = it
                if parent is None:
                    self.cats.addTopLevelItem(it)
                else:
                    parent.addChild(it)
                add(it, pg.children, p)
        add(None, self.pages)
        self.cats.topLevelItem(0).setExpanded(True)
        self.cats.currentItemChanged.connect(self._cat_changed)
        self.table = QTreeWidget()
        self.table.setObjectName("items")
        self.table.setRootIsDecorated(False)
        self.table.setUniformRowHeights(True)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.table.header().setStretchLastSection(True)
        self.split.addWidget(self.cats)
        self.split.addWidget(self.table)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([px(200), px(560)])
        lay.addWidget(self.split, 1)

        bar = self.findbar = QWidget()
        bar.setObjectName("findbar")
        fl = QVBoxLayout(bar)
        fl.setContentsMargins(px(8), px(6), px(8), px(6))
        fl.setSpacing(px(6))
        row = QHBoxLayout()
        lab = QLabel("Fi&nd what:")
        self.find_edit = QLineEdit()
        lab.setBuddy(self.find_edit)
        self.find_btn = QPushButton("&Find")
        self.find_btn.clicked.connect(self.find_next)
        self.find_edit.returnPressed.connect(self.find_next)
        self.find_edit.textChanged.connect(lambda _t: self._reset_find())
        esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.find_edit)
        esc.setContext(Qt.ShortcutContext.WidgetShortcut)
        esc.activated.connect(self.close_find)
        self.close_find_btn = QPushButton("&Close Find")
        self.close_find_btn.clicked.connect(self.close_find)
        row.addWidget(lab)
        row.addWidget(self.find_edit, 1)
        row.addWidget(self.find_btn)
        row.addWidget(self.close_find_btn)
        fl.addLayout(row)
        row = QHBoxLayout()
        self.only_selected = QCheckBox("&Search selected category only")
        self.only_names = QCheckBox("Search category names o&nly")
        for c in (self.only_selected, self.only_names):
            c.toggled.connect(lambda _v: self._reset_find())
            row.addWidget(c)
        row.addSpacing(px(16))
        self.note = QLabel("")
        self.note.setObjectName("note")
        row.addWidget(self.note, 1)
        fl.addLayout(row)
        lay.addWidget(bar)
        self.setCentralWidget(central)
        self.statusBar().hide()

    # ------------------------------------------------------------ pages
    def page(self, path):
        for p, pg in info.walk(self.pages):
            if p == tuple(path):
                return pg
        return None

    def rows(self, path):
        path = tuple(path)
        pg = self.page(path)
        if pg is None:
            return []
        if pg.name == "Loaded Modules":
            return info.loaded_modules(self.src, self.modules_pid) if self.modules_pid else []
        if path not in self.cache:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                self.cache[path] = info.rows_of(self.src, pg)
            finally:
                QApplication.restoreOverrideCursor()
        return self.cache[path]

    def current_path(self):
        it = self.cats.currentItem()
        return it.data(0, ROLE) if it is not None else ("System Summary",)

    def show_page(self, path):
        it = self.items_by_path.get(tuple(path))
        if it is None:
            return False
        p = it.parent()
        while p is not None:
            p.setExpanded(True)
            p = p.parent()
        if self.cats.currentItem() is it:
            self._fill(tuple(path))
        else:
            self.cats.setCurrentItem(it)
        return True

    def _cat_changed(self, cur, _prev):
        if cur is not None:
            self._fill(cur.data(0, ROLE))

    def _fill(self, path):
        pg = self.page(path)
        self.table.clear()
        cols = pg.columns or ("Item", "Value")
        self.table.setColumnCount(len(cols))
        self.table.setHeaderLabels(list(cols))
        rows = self.rows(path) if pg.columns else []
        self.table.addTopLevelItems([QTreeWidgetItem(list(r)) for r in rows])
        px = self.look.px
        for i in range(len(cols) - 1):
            self.table.resizeColumnToContents(i)
            w = self.table.columnWidth(i)
            self.table.setColumnWidth(i, max(px(90), min(w + px(12), px(320))))
        note = pg.note
        if pg.name == "Loaded Modules" and self.modules_pid:
            note = "Shared libraries of process %s." % self.modules_pid
        self.note.setText(amp(note or ""))
        self.shown = tuple(path)

    def refresh(self):
        self.cache.clear()
        self.src = info.Src(self.src.root if self.src.fake else None)
        self._fill(self.current_path())

    # ------------------------------------------------------------ edit
    def _find_box_focused(self):
        return self.findbar.isVisible() and self.find_edit.hasFocus()

    def copy(self):
        if self._find_box_focused():
            # Edit > Copy (and Ctrl+C) with the focus in the Find box copies the box's selection, not the
            # table rows behind it (they were copied over the user's clipboard)
            self.find_edit.copy()
            return self.find_edit.selectedText()
        sel = self.table.selectedItems()
        if not sel:
            return ""
        n = self.table.columnCount()
        text = "\n".join("\t".join(it.text(i) for i in range(n)) for it in sel)
        QApplication.clipboard().setText(text)
        return text

    def select_all(self):
        if self._find_box_focused():
            self.find_edit.selectAll()           # the box's text, not every row of the table
            return
        self.table.setFocus()
        self.table.selectAll()

    def _table_menu(self, pos):
        it = self.table.itemAt(pos)
        m = QMenu(self)
        m.addAction(self.actions["copy"])
        m.addAction(self.actions["selectall"])
        if it is not None and self.current_path()[-1] == "Running Tasks":
            m.addSeparator()
            m.addAction("Show &loaded modules", lambda: self.show_modules(it.text(2)))
        m.popup(self.table.viewport().mapToGlobal(pos))
        self.popup = m

    def show_modules(self, pid):
        self.modules_pid = str(pid)
        self.show_page(("System Summary", "Software Environment", "Loaded Modules"))

    # ------------------------------------------------------------ find
    def open_find(self):
        self.findbar.show()
        self.find_edit.setFocus()
        self.find_edit.selectAll()

    def close_find(self):
        """Close Find (and Esc in the box): the search ends, the box is emptied and the Find bar hides
        (it used to stay); Edit > Find / Ctrl+F shows it again."""
        self._reset_find()
        self.find_edit.clear()
        self.note.setText("")
        self.findbar.hide()
        self.table.setFocus()

    def _reset_find(self):
        self.find_state = None
        self.find_btn.setText("&Find")

    def _search_paths(self):
        cur = tuple(self.current_path())
        paths = [p for p, _pg in info.walk(self.pages)]
        if self.only_selected.isChecked():
            paths = [p for p in paths if p[:len(cur)] == cur]
        return paths

    def find_next(self):
        """Find the next match after the last one (Find / Find Next). Returns
        (path, row or None) of the hit, or None when nothing more matches."""
        text = self.find_edit.text().strip().lower()
        if not text:
            return None
        if self.find_state is None or self.find_state[0] != text:
            hits = []
            names_only = self.only_names.isChecked()
            for p in self._search_paths():
                if text in p[-1].lower():
                    hits.append((p, None))
                if names_only:
                    continue
                pg = self.page(p)
                if pg.columns:
                    for i, r in enumerate(self.rows(p)):
                        if any(text in v.lower() for v in r):
                            hits.append((p, i))
            self.find_state = [text, hits, -1]
            self.find_btn.setText("&Find Next")
        st = self.find_state
        st[2] += 1
        if st[2] >= len(st[1]):
            self.note.setText(amp("Search complete: no more matches for \"%s\"." % self.find_edit.text().strip()))
            st[2] = -1
            return None
        path, row = st[1][st[2]]
        self.show_page(path)
        if row is None:
            self.cats.setFocus()
        else:
            it = self.table.topLevelItem(row)
            self.table.setCurrentItem(it)
            self.table.scrollToItem(it)
        self.note.setText("Match %d of %d." % (st[2] + 1, len(st[1])))
        return path, row

    # ------------------------------------------------------------ export / about
    def export_dialog(self):
        fn = filedialog.save(self, "Export As", folder=os.path.expanduser("~"), name="msinfo.txt",
                             filters="Text File (*.txt)")
        if fn:
            self.export(fn)

    def export(self, fn, path=None):
        text = info.export_text(self.src, self.pages, path or self.current_path())
        with open(fn, "w", encoding="utf-8") as f:
            f.write(text)
        return fn

    def about(self):
        return about.show_about(
            self,
            title=TITLE,
            summary="Read-only system information viewer for hardware, resources, and software environment.",
            features=(
                "Reads hardware, kernel, and system state from /proc, /sys, udev, and read-only commands.",
                "Search across all categories or within the selected category using the Find bar.",
                "Inspect shared libraries from Running Tasks (right-click > Show loaded modules).",
                "Export the current category or full report as plain text (File > Export...).",
            ),
            shortcuts=(
                ("Ctrl+C", "Copy selected rows or Find box text"),
                ("Ctrl+A", "Select all rows or Find box text"),
                ("Ctrl+F", "Open Find bar"),
                ("Esc", "Close Find bar (when Find box is focused)"),
                ("F5", "Refresh system information"),
            ),
            icon=app_icon(),
            extra="Read-only: never modifies the system or requires root. Values that look like secrets or session tokens are hidden.",
            which="apps",
            scale=self.look.s,
        )

    # ------------------------------------------------------------ state
    def closeEvent(self, ev):
        st = config.read(state_file())
        st["geometry"] = qws.save(self, self.track)
        st["splitter"] = self.split.sizes()
        try:
            config.atomic_write(state_file(), st)
        except OSError:
            pass
        super().closeEvent(ev)

    def status(self):
        st = {"visible": self.isVisible(), "category": " > ".join(self.current_path()),
              "rows": self.table.topLevelItemCount(), "cached": len(self.cache)}
        st.update(theme.status_fields("apps", has_light=True))
        return st


def build(scale_factor=None, src=None):
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    app.setApplicationName(APP)
    app.setApplicationDisplayName("")
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app)
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    look = Look(s)
    app.setFont(look.font())

    def restyle(c, m):                      # the ONE place that applies colours (dark / light)
        use(m)
        app.setStyleSheet(look.qss())

    app._msinfo_follow = qmode.follow(app, restyle, which="apps", colours=table)
    app.setWindowIcon(app_icon())
    win = SysInfo(look, src)
    return app, win


def main(category=None):
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, "SHOW\t" + (category or ""), wait=8) else 1
    wire.migrate()
    app, win = build()

    def command(line, pid):
        r = cli.serve_hook(line, KEYS, settings=dict, apply=None, state=win.status,
                           do=lambda name, arg: (win.refresh(), None)[1])
        if r is not None:
            return r
        if line.startswith("SHOW"):
            cat = line[5:] if "\t" in line else ""
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            if cat:
                path, _pg = info.find_page(cat, win.pages)
                if path:
                    win.show_page(path)
            return "OK"
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", win.close
        return "ERR unknown command"

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    if category:
        path, _pg = info.find_page(category, win.pages)
        if path:
            win.show_page(path)
    win.show()
    widgets.raise_window(win)
    win.cats.setFocus()
    app.exec()
    server.close()
    return leave.leave(0)
