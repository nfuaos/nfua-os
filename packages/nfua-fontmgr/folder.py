"""The Fonts folder window (Control Panel > Appearance and Personalization > Fonts).

Every installed family as a tile (a sheet with "Abg" in the face; stacked sheets for a family
of several styles) or as a row of the Details view; a family opens to its styles; Preview,
Delete (your own fonts only), Hide / Show; install by dropping font files or folders on the
window. The list is read again after every change and when the user font folder or the hidden
list changes (inotify; nothing polls)."""

import os

from PyQt6.QtCore import (QAbstractTableModel, QFileSystemWatcher, QModelIndex, QPersistentModelIndex,
                          QRect, QSize, QSortFilterProxyModel, Qt, QTimer)
from PyQt6.QtGui import QAction, QActionGroup, QColor, QFontDatabase, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QListView,
                             QMainWindow, QMenu, QPushButton, QStackedWidget, QStyle,
                             QStyledItemDelegate, QToolButton, QTreeView, QVBoxLayout, QWidget)

import addressbar
import dialogs
import fontdb
import icons
import installflow
import smooth
from look import C

COLS = ("Name", "Font style", "Show/hide", "Designed for", "Category", "Designer/foundry",
        "Font embeddability")
ROLE = Qt.ItemDataRole.UserRole
HEADING = "Preview, delete, or show and hide the fonts installed on your computer"


def shell_families():
    """The families the shell's own windows draw with: every font role's chosen and resolved
    family (nfua_common.fonts) and fontconfig's sans-serif answer. Hiding one asks first."""
    out = set()
    try:
        from nfua_common import fonts
        for role in fonts.ROLES:
            r = fonts.resolve(role)
            out.update(x for x in (r.get("chosen"), r.get("family")) if x)
        sans = fonts.generic_family("sans-serif")
        if sans:
            out.add(sans)
    except Exception:
        pass
    return out


CRUMBS = ("Control Panel", "Appearance and Personalization", "Fonts")
_WS_NAMES = {}


def designed_for(face):
    fam = icons.qt_family_for(face)
    if fam not in _WS_NAMES:
        names = []
        for ws in QFontDatabase.writingSystems(fam):
            if ws == QFontDatabase.WritingSystem.Any:
                continue
            n = QFontDatabase.writingSystemName(ws)
            if n and n not in names:
                names.append(n)
        _WS_NAMES[fam] = "; ".join(names)
    return _WS_NAMES[fam]


class Entry:
    """A row: a family (top level) or one face (inside a family)."""

    def __init__(self, family=None, face=None):
        self.family = family
        self.face = face

    @property
    def is_family(self):
        return self.face is None

    @property
    def faces(self):
        return self.family.faces if self.is_family else [self.face]

    @property
    def show_face(self):
        return self.family.regular() if self.is_family else self.face

    @property
    def name(self):
        return self.family.name if self.is_family else self.face.name

    @property
    def hidden(self):
        return self.family.hidden if self.is_family else bool(self.face.hidden)

    @property
    def stacked(self):
        return self.is_family and len(self.family.faces) > 1


class FontsModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []
        self._cache = {}

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self._cache = {}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLS[section]
        return None

    def texts(self, e):
        k = id(e)
        if k not in self._cache:
            f = e.show_face
            info = fontdb.font_info(f.file, f.index)
            if e.is_family:
                style = "; ".join(dict.fromkeys(x.style for x in e.family.faces))
            else:
                style = e.face.style
            show = "Hide" if e.hidden else "Show"
            self._cache[k] = (e.name, style, show, designed_for(f), fontdb.category(f),
                              fontdb.designer(f, info), info.get("embedding", ""))
        return self._cache[k]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        e = self.rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return self.texts(e)[index.column()]
        if role == ROLE:
            return e
        if role == Qt.ItemDataRole.ForegroundRole and e.hidden:
            return QColor(C["item_text_hidden"])
        if role == Qt.ItemDataRole.DecorationRole and index.column() == 0:
            return getattr(self, "small_icon", lambda e: None)(e)
        if role == Qt.ItemDataRole.ToolTipRole and index.column() == 0:
            return e.name
        return None


class Filter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.text = ""
        self.setSortCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

    def set_text(self, t):
        self.text = t.strip().casefold()
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        if not self.text:
            return True
        e = self.sourceModel().rows[row]
        hay = e.name.casefold()
        if e.is_family:
            hay += " " + " ".join(f.name.casefold() for f in e.family.faces)
        return all(w in hay for w in self.text.split())


class TileDelegate(QStyledItemDelegate):
    """Explorer's large-icon item: hover / selection box, the tile, the name in two lines."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win

    def sizeHint(self, option, index):
        return self.win.cell

    def paint(self, p, option, index):
        e = index.data(ROLE)
        if e is None:
            return
        lk = self.win.look
        px = lk.px
        r = option.rect.adjusted(px(1), px(1), -px(1), -px(1))
        st = option.state
        sel = bool(st & QStyle.StateFlag.State_Selected)
        hov = bool(st & QStyle.StateFlag.State_MouseOver)
        active = bool(st & QStyle.StateFlag.State_Active)
        p.save()
        if sel:
            p.fillRect(r, QColor(C["item_sel"] if active else C["item_sel_inactive"]))
            if active:
                p.setPen(QColor(C["item_sel_border"]))
                p.drawRect(r.adjusted(0, 0, -1, -1))
        elif hov:
            p.fillRect(r, QColor(C["item_hover"]))
        tile = QRect(r.left(), r.top() + px(4), r.width(), px(self.win.TILE))
        icons.draw_tile(p, tile, e.show_face, e.stacked, e.hidden, lk.s)
        f = lk.font()
        p.setFont(f)
        p.setPen(QColor(C["item_text_hidden"] if e.hidden and not sel else C["item_text"]))
        text_r = QRect(r.left() + px(3), tile.bottom() + px(5), r.width() - px(6), r.bottom() - tile.bottom() - px(5))
        lines = wrap_lines(e.name, f, text_r.width(), 2)
        lh = p.fontMetrics().height()
        for i, line in enumerate(lines):
            p.drawText(QRect(text_r.left(), text_r.top() + i * lh, text_r.width(), lh),
                       int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop), line)
        p.restore()


def wrap_lines(text, font, width, max_lines):
    from PyQt6.QtGui import QFontMetrics
    fm = QFontMetrics(font)
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if fm.horizontalAdvance(t) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines - 1] + [" ".join(lines[max_lines - 1:])]
    return [fm.elidedText(l, Qt.TextElideMode.ElideRight, width) for l in lines]


class FontsFolder(QMainWindow):
    TILE = 72          # the tile picture, logical px (the Large icons view)

    def __init__(self, look, settings, host):
        super().__init__()
        self.look = look
        self.settings = settings          # nfua_common Config of the options
        self.host = host                  # the app (opens viewers, saves options)
        self.setWindowTitle("Fonts")
        self.setObjectName("nfua-fontmgr")
        self.setAcceptDrops(True)
        px = look.px
        self.cell = QSize(px(100), px(self.TILE + 4 + 5 + 2 * 15 + 6))
        self.level = None                 # None = all families; a family name = inside it
        self.history, self.future = [], []
        self.fams = {}
        self.refreshes = 0
        self.last_action = None
        self.drops = 0
        self.installing = False
        self.notice = ""
        self.model = FontsModel(self)
        self.model.small_icon = self.small_icon
        self._small = {}
        self.proxy = Filter(self)
        self.proxy.setSourceModel(self.model)
        self.build_ui()
        self.watch = QFileSystemWatcher(self)
        self.watch.directoryChanged.connect(lambda *_: self.debounce.start())
        self.watch.fileChanged.connect(lambda *_: self.debounce.start())
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(int(os.environ.get("NFUA_FONTMGR_DEBOUNCE_MS") or 500))
        self.debounce.timeout.connect(self.refresh_if_changed)
        self.smooth_stop = smooth.on_change(self.smoothing_changed)
        self.resize(px(900), px(620))

    # ---------------------------------------------------------------- UI
    def build_ui(self):
        px = self.look.px
        central = QWidget()
        central.setObjectName("central")
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        # navigation bar: back, forward, recent, up | address | refresh | search
        nav = QWidget()
        nav.setObjectName("navbar")
        h = QHBoxLayout(nav)
        h.setContentsMargins(px(6), px(6), px(6), px(6))
        h.setSpacing(px(2))
        self.nav = {}
        for key, tip in (("back", "Back (Alt+Left Arrow)"), ("forward", "Forward (Alt+Right Arrow)"),
                         ("down", "Recent locations"), ("up", "Up (Alt+Up Arrow)")):
            b = QToolButton()
            b.setObjectName("nav")
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.setIconSize(QSize(px(16) if key != "down" else px(12), px(16) if key != "down" else px(12)))
            self.nav[key] = b
            h.addWidget(b)
        self.nav["back"].clicked.connect(self.go_back)
        self.nav["forward"].clicked.connect(self.go_forward)
        self.nav["up"].clicked.connect(self.go_up)
        self.nav["down"].clicked.connect(self.recent_menu)
        self.address = addressbar.AddressBar(self.crumb_clicked, self.go_typed, px)
        h.addSpacing(px(4))
        h.addWidget(self.address, 1)
        self.nav["refresh"] = b = QToolButton()
        b.setObjectName("nav")
        b.setToolTip("Refresh “Fonts” (F5)")
        b.setIconSize(QSize(px(16), px(16)))
        b.clicked.connect(self.refresh)
        h.addWidget(b)
        h.addSpacing(px(4))
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Search Fonts")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(px(220))
        self.search.textChanged.connect(self.search_changed)
        h.addWidget(self.search)
        v.addWidget(nav)
        # body: task pane | content
        body = QWidget()
        bh = QHBoxLayout(body)
        bh.setContentsMargins(0, 0, 0, 0)
        bh.setSpacing(0)
        pane = QWidget()
        pane.setObjectName("taskpane")
        pane.setFixedWidth(px(210))
        pv = QVBoxLayout(pane)
        pv.setContentsMargins(px(16), px(14), px(10), px(12))
        pv.setSpacing(px(6))
        self.links = {}

        def link(key, text, slot, tip=None):
            b = QPushButton(text)
            b.setObjectName("link")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFlat(True)
            b.clicked.connect(slot)
            if tip:
                b.setToolTip(tip)
            self.links[key] = b
            pv.addWidget(b)
            return b
        link("home", "Control Panel Home", lambda: self.open_settings("control"))
        link("settings", "Font settings", self.font_settings)
        link("cleartype", "Adjust text smoothing", self.adjust_cleartype,
             "Font smoothing (smooth edges of screen fonts)")
        self.charmap = find_charmap()
        if self.charmap:
            link("charmap", "Find a character", lambda: self.launch_or_say(self.charmap, "Character Map"))
        link("size", "Change font size", lambda: self.open_settings("display"),
             "Text size and scale: Settings > Display")
        pv.addStretch(1)
        t = QLabel("See also")
        t.setObjectName("paneTitle")
        pv.addWidget(t)
        link("language", "Text Services and Input Language", lambda: self.open_settings("language"))
        link("personal", "Personalization", lambda: self.open_settings("colours"))
        bh.addWidget(pane)
        content = QWidget()
        content.setObjectName("content")
        cv = QVBoxLayout(content)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)
        head = QWidget()
        hv = QVBoxLayout(head)
        hv.setContentsMargins(px(12), px(12), px(12), px(10))
        hv.setSpacing(px(4))
        self.heading = QLabel(HEADING)
        self.heading.setObjectName("heading")
        self.heading.setFont(self.look.font(15))
        hv.addWidget(self.heading)
        self.note = QLabel("")
        self.note.setObjectName("note")
        self.note.setWordWrap(True)
        self.note.hide()
        hv.addWidget(self.note)
        cv.addWidget(head)
        bar = QWidget()
        bar.setObjectName("cmdbar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(px(6), px(2), px(6), px(2))
        bl.setSpacing(px(2))
        self.cmd = {}
        for key, text, slot in (("preview", "Preview", self.preview), ("delete", "Delete", self.delete),
                                ("hide", "Hide", self.toggle_hidden)):
            b = QToolButton()
            b.setObjectName("cmd")
            b.setText(text)
            b.clicked.connect(slot)
            self.cmd[key] = b
            bl.addWidget(b)
        bl.addStretch(1)
        self.count = QLabel("")
        self.count.setObjectName("count")
        bl.addWidget(self.count)
        bl.addSpacing(px(8))
        self.view_btn = QToolButton()
        self.view_btn.setObjectName("cmd")
        self.view_btn.setToolTip("Change your view")
        self.view_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.view_btn.setIconSize(QSize(px(16), px(16)))
        m = QMenu(self.view_btn)
        g = QActionGroup(self)
        self.view_actions = {}
        for key, text in (("icons", "Large icons"), ("details", "Details")):
            a = QAction(text, self)
            a.setCheckable(True)
            a.triggered.connect(lambda _c=False, k=key: self.set_view(k))
            g.addAction(a)
            m.addAction(a)
            self.view_actions[key] = a
        self.view_btn.setMenu(m)
        bl.addWidget(self.view_btn)
        cv.addWidget(bar)
        self.stack = QStackedWidget()
        self.tiles = QListView()
        self.tiles.setObjectName("tiles")
        self.tiles.setViewMode(QListView.ViewMode.IconMode)
        self.tiles.setResizeMode(QListView.ResizeMode.Adjust)
        self.tiles.setMovement(QListView.Movement.Static)
        self.tiles.setUniformItemSizes(True)
        self.tiles.setWrapping(True)
        self.tiles.setSpacing(px(2))
        self.tiles.setGridSize(QSize(self.cell.width() + px(4), self.cell.height() + px(4)))
        self.tiles.setItemDelegate(TileDelegate(self))
        self.tiles.setMouseTracking(True)
        self.tiles.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tiles.setModel(self.proxy)
        self.tiles.setDragEnabled(False)
        self.tiles.viewport().setAcceptDrops(False)
        self.tiles.activated.connect(self.open_index)
        self.tiles.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tiles.verticalScrollBar().setSingleStep(px(20))
        self.details = QTreeView()
        self.details.setObjectName("details")
        self.details.setRootIsDecorated(False)
        self.details.setUniformRowHeights(True)
        self.details.setSortingEnabled(True)
        self.details.setModel(self.proxy)
        self.details.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.details.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.details.setIconSize(QSize(px(16), px(16)))
        self.details.viewport().setAcceptDrops(False)
        self.details.activated.connect(self.open_index)
        self.details.setAllColumnsShowFocus(True)
        for i, w in enumerate((220, 150, 70, 160, 70, 200, 110)):
            self.details.setColumnWidth(i, px(w))
        self.details.header().setStretchLastSection(False)
        self.stack.addWidget(self.tiles)
        self.stack.addWidget(self.details)
        cv.addWidget(self.stack, 1)
        for view in (self.tiles, self.details):
            view.selectionModel().selectionChanged.connect(self.selection_changed)
            view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            view.customContextMenuRequested.connect(lambda pos, vw=view: self.context_menu(vw, pos))
        # details pane (bottom)
        self.dpane = QWidget()
        self.dpane.setObjectName("detailsPane")
        self.dpane.setFixedHeight(px(86))
        dh = QHBoxLayout(self.dpane)
        dh.setContentsMargins(px(12), px(6), px(12), px(6))
        dh.setSpacing(px(14))
        self.dtile = QLabel()
        self.dtile.setFixedSize(px(72), px(72))
        dh.addWidget(self.dtile)
        self.dname = QLabel("")
        self.dname.setFont(self.look.font(15))
        nv = QVBoxLayout()
        nv.setSpacing(px(2))
        nv.addWidget(self.dname)
        self.dkind = QLabel("")
        self.dkind.setObjectName("detailsLabel")
        nv.addWidget(self.dkind)
        nv.addStretch(1)
        dh.addLayout(nv)
        self.dfields = []
        for _col in range(2):
            grid = QVBoxLayout()
            grid.setSpacing(px(2))
            for _r in range(3):
                row = QHBoxLayout()
                k = QLabel("")
                k.setObjectName("detailsLabel")
                val = QLabel("")
                row.addWidget(k)
                row.addWidget(val, 1)
                grid.addLayout(row)
                self.dfields.append((k, val))
            grid.addStretch(1)
            dh.addLayout(grid, 1)
        self.dsmooth = QLabel("")
        self.dsmooth.setObjectName("detailsLabel")
        self.dsmooth.setWordWrap(True)
        self.dsmooth.setFixedWidth(px(190))
        dh.addWidget(self.dsmooth)
        cv.addWidget(self.dpane)
        bh.addWidget(content, 1)
        v.addWidget(body, 1)
        self.setCentralWidget(central)
        # keys
        for keys, slot in ((QKeySequence.StandardKey.Back, self.go_back), ("Backspace", self.go_back),
                           (QKeySequence.StandardKey.Forward, self.go_forward), ("Alt+Up", self.go_up),
                           ("F5", self.refresh), ("Ctrl+R", self.refresh), ("Delete", self.delete),
                           ("Ctrl+F", self.focus_search), ("F3", self.focus_search),
                           ("Ctrl+E", self.focus_search), ("Alt+D", self.address.edit),
                           ("Ctrl+L", self.address.edit), ("F4", self.address.edit)):
            sc = QShortcut(QKeySequence(keys), self)
            sc.activated.connect(slot)
        self.set_view(self.settings.data.get("view", "icons"), save=False)
        self.restyle_glyphs()

    def restyle_glyphs(self):
        px = self.look.px
        for key in ("back", "forward", "up", "down", "refresh"):
            self.nav[key].setIcon(icons.icon(key, px(16), C["cp_glyph"], C["cp_glyph_off"]))
        self.view_btn.setIcon(icons.icon("icons" if self.view == "icons" else "details", px(16), C["cp_glyph"]))
        self._small = {}
        n = self.model.rowCount()
        if n:     # repaint only: a bare layoutChanged leaves the sort proxy with stale indexes (crash)
            self.model.dataChanged.emit(self.model.index(0, 0),
                                        self.model.index(n - 1, self.model.columnCount() - 1))
        self.tiles.viewport().update()
        self.details.viewport().update()
        self.update_details_pane()

    def small_icon(self, e):
        if self.view != "details":
            return None
        k = (e.name, e.is_family, e.hidden)
        if k not in self._small:
            from PyQt6.QtGui import QIcon
            self._small[k] = QIcon(icons.tile_pixmap(e.show_face, self.look.px(16), e.stacked, e.hidden, self.look.s / 4))
        return self._small[k]

    # ---------------------------------------------------------------- data
    def load(self):
        """Read the fonts (fc-list + the hidden list) and show the current level."""
        faces = fontdb.all_faces()
        self.faces = faces
        self.fams = fontdb.families(faces)
        self.refreshes += 1
        self.sig = self.signature()
        self.rewatch()
        if self.level and self.level not in self.fams:
            self.level = None
        self.show_level(keep_selection=True)

    def signature(self):
        out = []
        for d in [fontdb.user_font_dir(), os.path.dirname(fontdb.hidden_file()), fontdb.hidden_file()]:
            try:
                st = os.stat(d)
                out.append((d, st.st_mtime_ns, st.st_size))
            except OSError:
                out.append((d, None))
        try:
            for n in sorted(os.listdir(fontdb.user_font_dir())):
                p = os.path.join(fontdb.user_font_dir(), n)
                out.append((n, os.stat(p).st_mtime_ns))
        except OSError:
            pass
        return out

    def rewatch(self):
        want = []
        root = fontdb.user_font_dir()
        for d in (root, os.path.dirname(root), os.path.dirname(fontdb.hidden_file()),
                  os.path.dirname(os.path.dirname(fontdb.hidden_file()))):
            if os.path.isdir(d):
                want.append(d)
        if os.path.isdir(root):
            for n in os.listdir(root):
                p = os.path.join(root, n)
                if os.path.isdir(p):
                    want.append(p)
        have = set(self.watch.directories())
        drop = [d for d in have if d not in want]
        if drop:
            self.watch.removePaths(drop)
        add = [d for d in want if d not in have]
        if add:
            self.watch.addPaths(add)

    def refresh_if_changed(self):
        if self.installing:
            return
        if self.signature() != getattr(self, "sig", None):
            self.load()

    def refresh(self):
        icons.forget_families()
        self.load()

    def show_level(self, keep_selection=False):
        before = self.selected_names() if keep_selection else []
        if self.level is None:
            rows = [Entry(family=f) for f in fontdb.sorted_families(self.fams)]
        else:
            fam = self.fams[self.level]
            rows = [Entry(family=fam, face=f) for f in fam.faces]
        self.model.set_rows(rows)
        if self.level is not None:
            self.proxy.sort(-1)          # a family's styles in their own order (Regular, Italic, Bold...)
        elif self.view == "details":
            h = self.details.header()
            self.proxy.sort(max(0, h.sortIndicatorSection()), h.sortIndicatorOrder())
        else:
            self.proxy.sort(0, Qt.SortOrder.AscendingOrder)
        crumbs = list(CRUMBS) + ([self.level] if self.level else [])
        self.address.set_crumbs(crumbs)
        self.setWindowTitle(self.level or "Fonts")
        self.nav["back"].setEnabled(bool(self.history))
        self.nav["forward"].setEnabled(bool(self.future))
        self.nav["up"].setEnabled(True)
        self.nav["down"].setEnabled(bool(self.recent_places()))
        if before:
            self.select_names(before)
        self.update_count()
        self.selection_changed()

    def update_count(self):
        n = self.proxy.rowCount()
        self.count.setText("%d item%s" % (n, "" if n == 1 else "s"))

    # ---------------------------------------------------------------- navigation
    def enter(self, family_name):
        if family_name not in self.fams:
            return False
        self.history.append((self.level, self.search.text()))
        self.future = []
        self.level = family_name
        self.search.blockSignals(True)
        self.search.clear()
        self.proxy.set_text("")
        self.search.blockSignals(False)
        self.show_level()
        self.current_view().setFocus()
        return True

    def go_back(self):
        if not self.history:
            return
        self.future.append((self.level, self.search.text()))
        self._go(*self.history.pop())

    def go_forward(self):
        if not self.future:
            return
        self.history.append((self.level, self.search.text()))
        self._go(*self.future.pop())

    def go_up(self):
        if self.level is None:
            self.open_control("appearance")
            return
        was = self.level
        self.history.append((self.level, self.search.text()))
        self.future = []
        self._go(None, "")
        self.select_names([was])

    def navigate(self, level):
        """Go to a place (None = all fonts, else a family) as a new step in the history."""
        if level is not None and level not in self.fams:
            return False
        if level == self.level and not self.search.text():
            return True
        was = self.level
        self.history.append((self.level, self.search.text()))
        self.future = []
        self._go(level, "")
        if level is None and was:
            self.select_names([was])
        return True

    def place_name(self, level):
        return level or "Fonts"

    def recent_places(self):
        seen, out = set(), []
        for lv, _t in list(reversed(self.history)) + list(self.future):
            if lv != self.level and lv not in seen and (lv is None or lv in self.fams):
                seen.add(lv)
                out.append(lv)
        return out

    def recent_menu(self):
        m = QMenu(self)
        for lv in self.recent_places():
            a = m.addAction(self.place_name(lv).replace("&", "&&"))    # X3: family names are text
            a.triggered.connect(lambda _c=False, x=lv: self.navigate(x))
        self.last_menu = [a.text() for a in m.actions()]
        if m.actions() and not os.environ.get("NFUA_FONTMGR_NO_MENU"):
            b = self.nav["down"]
            m.exec(b.mapToGlobal(b.rect().bottomLeft()))
        return m

    def crumb_clicked(self, i):
        if i == 0:
            self.open_settings("control")
        elif i == 1:
            self.open_control("appearance")
        elif i == 2:
            self.navigate(None)
        self.last_action = ("crumb", i)

    def go_typed(self, text):
        """A place typed in the address bar. True when found."""
        raw = text.strip().strip('"')
        path = os.path.expanduser(raw)
        if raw.startswith(("/", "~")):
            if os.path.isdir(path):
                return self.launch_or_say(["nfua-explorer", path], "File Explorer")
            if os.path.isfile(path) and path.lower().endswith(fontdb.FONT_EXTS):
                self.host.open_viewer(path, 0)
                return True
        t = raw.replace("/", "\\")
        low = t.lower().rstrip("\\")
        parts = [x.strip() for x in low.split("\\") if x.strip()]
        fams = {n.lower(): n for n in self.fams}
        cp = ["control panel", "appearance and personalization", "fonts"]
        if low in ("fonts", "shell:fonts", "font", "control panel\\fonts") or parts == cp:
            return self.navigate(None)
        if parts and parts[0] in ("control panel", "control") and len(parts) == 1:
            self.open_settings("control")
            return True
        if parts == cp[:2] or low == "appearance and personalization":
            self.open_control("appearance")
            return True
        last = parts[-1] if parts else ""
        if last in fams and (len(parts) == 1 or parts[-2] == "fonts"):
            return self.navigate(fams[last])
        dialogs.message(self, self.look, "Fonts",
                        "Can't find '%s'. Check the spelling and try again." % text.strip())
        return False

    def _go(self, level, text):
        self.level = level if (level is None or level in self.fams) else None
        self.search.blockSignals(True)
        self.search.setText(text)
        self.proxy.set_text(text)
        self.search.blockSignals(False)
        self.show_level()

    def open_index(self, index):
        if not index.isValid():
            return
        e = index.data(ROLE)
        if e is None:
            return
        if e.is_family and len(e.family.faces) > 1:
            self.enter(e.family.name)
        else:
            self.host.open_viewer(e.show_face.file, e.show_face.index)

    # ---------------------------------------------------------------- views
    @property
    def view(self):
        return getattr(self, "_view", "icons")

    def set_view(self, key, save=True):
        key = key if key in ("icons", "details") else "icons"
        self._view = key
        before = self.selected_names()
        self.stack.setCurrentWidget(self.tiles if key == "icons" else self.details)
        self.view_actions[key].setChecked(True)
        self._small = {}
        if hasattr(self, "nav"):
            self.view_btn.setIcon(icons.icon("icons" if key == "icons" else "details", self.look.px(16), C["cp_glyph"]))
        if key == "icons" and self.level is None:
            self.proxy.sort(0, Qt.SortOrder.AscendingOrder)
        if key == "details" and self.level is None:
            self.details.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.select_names(before)
        if save:
            self.host.save_option("view", key)
        self.selection_changed()

    def current_view(self):
        return self.tiles if self.view == "icons" else self.details

    def search_changed(self, text):
        self.proxy.set_text(text)
        self.update_count()
        self.selection_changed()

    def focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    # ---------------------------------------------------------------- selection
    def selected_entries(self):
        v = self.current_view()
        rows = sorted({i.row() for i in v.selectionModel().selectedIndexes()})
        return [self.proxy.index(r, 0).data(ROLE) for r in rows]

    def selected_names(self):
        return [e.name for e in self.selected_entries()] if hasattr(self, "stack") else []

    def select_names(self, names):
        v = self.current_view()
        sm = v.selectionModel()
        sm.clearSelection()
        first = None
        from PyQt6.QtCore import QItemSelectionModel
        flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        for r in range(self.proxy.rowCount()):
            idx = self.proxy.index(r, 0)
            if idx.data(ROLE).name in names:
                sm.select(idx, flags)
                if first is None:
                    first = idx
        if first is not None:
            sm.setCurrentIndex(first, QItemSelectionModel.SelectionFlag.NoUpdate)
            v.scrollTo(first)

    def selection_changed(self, *_a):
        sel = self.selected_entries()
        self.cmd["preview"].setEnabled(bool(sel))
        self.cmd["delete"].setEnabled(bool(sel))
        self.cmd["hide"].setEnabled(bool(sel))
        self.cmd["hide"].setText("Show" if sel and all(e.hidden for e in sel) else "Hide")
        self.update_details_pane()

    def update_details_pane(self):
        if not hasattr(self, "dpane"):
            return
        sel = self.selected_entries()
        px = self.look.px
        fields = []
        self.dsmooth.setText(smooth.describe())
        if len(sel) == 1:
            e = sel[0]
            t = self.model.texts(e)
            self.dtile.setPixmap(icons.tile_pixmap(e.show_face, px(72), e.stacked, e.hidden, self.look.s))
            self.dname.setText(e.name)
            if e.is_family:
                self.dkind.setText("Font family" if len(e.family.faces) > 1 else "Font")
            else:
                self.dkind.setText(fontdb.kind_name(e.face.file) + " font")
            where = "Your fonts" if all(f.user for f in e.faces) else \
                "System" if not any(f.user for f in e.faces) else "System and your fonts"
            fields = [("Font style:", t[1]), ("Show/hide:", t[2]), ("Designed for:", t[3]),
                      ("Category:", t[4]), ("Designer/foundry:", t[5]), ("Installed in:", where)]
        elif sel:
            self.dtile.setPixmap(icons.tile_pixmap(sel[0].show_face, px(72), True, False, self.look.s))
            self.dname.setText("%d items selected" % len(sel))
            self.dkind.setText("")
        else:
            self.dtile.clear()
            n = self.proxy.rowCount()
            self.dname.setText("%d item%s" % (n, "" if n == 1 else "s"))
            self.dkind.setText(self.level and "Font family" or "")
        for i, (k, v) in enumerate(self.dfields):
            k.setText(fields[i][0] if i < len(fields) else "")
            v.setText(fields[i][1] if i < len(fields) else "")

    def context_menu(self, view, pos):
        idx = view.indexAt(pos)
        if not idx.isValid():
            return None
        if not view.selectionModel().isSelected(idx):
            view.selectionModel().clearSelection()
            view.setCurrentIndex(idx)
        m = QMenu(self)
        e = idx.data(ROLE)
        if e is not None and e.is_family and len(e.family.faces) > 1:
            pidx = QPersistentModelIndex(idx)
            a = m.addAction("&Open", lambda _c=False, p=pidx: self._open_persistent(p))
            m.setDefaultAction(a)
        m.addAction("Pre&view", self.preview)
        m.addAction("&Show" if self.cmd["hide"].text() == "Show" else "&Hide", self.toggle_hidden)
        m.addSeparator()
        m.addAction("&Delete", self.delete)
        m.addSeparator()
        m.addAction("P&roperties", self.properties)
        self.last_context_menu = m
        m.popup(view.viewport().mapToGlobal(pos))
        return m

    def _open_persistent(self, pidx):
        if pidx.isValid():
            self.open_index(QModelIndex(pidx))

    # ---------------------------------------------------------------- commands
    def preview(self):
        sel = self.selected_entries()
        faces = []
        for e in sel:
            faces += e.faces if (e.is_family and len(sel) == 1) else [e.show_face]
        for f in faces[:12]:
            self.host.open_viewer(f.file, f.index)
        self.last_action = ("preview", len(faces[:12]))

    def properties(self):
        sel = self.selected_entries()
        if not sel:
            return
        e = sel[0]
        f = e.show_face
        info = fontdb.font_info(f.file, f.index)
        pk = fontdb.owners([x.file for x in e.faces if not x.user])
        lines = []
        for x in e.faces:
            where = "your font" if x.user else ("package %s" % pk.get(x.file) if pk.get(x.file) else "system")
            lines.append("%s: %s (%s)" % (x.style, x.file, where))
        dialogs.message(self, self.look, "%s Properties" % e.name,
                        "%s\n%s" % (e.name, info.get("version") or f.version_text()),
                        detail="\n".join(lines))

    def delete(self):
        sel = self.selected_entries()
        if not sel:
            return
        faces = [f for e in sel for f in e.faces]
        user = [f for f in faces if f.user]
        system = [f for f in faces if not f.user]
        if not user:
            pk = fontdb.owners([f.file for f in system])
            names = list(dict.fromkeys(e.name for e in sel))
            first = system[0]
            reason = fontdb.delete_reason(first, pk.get(first.file))
            more = sorted({p for p in pk.values() if p} - {pk.get(first.file)})
            if more:
                reason += " Other packages in this selection: %s." % ", ".join(more)
            self.last_action = ("delete-refused", names, sorted({p for p in pk.values() if p}))
            dialogs.message(self, self.look, "Delete Font",
                            "%s cannot be deleted." % (names[0] if len(names) == 1 else "These fonts"),
                            detail=reason)
            return
        files = list(dict.fromkeys(f.file for f in user))
        if len(sel) == 1:
            q = "Are you sure you want to move “%s” to the Recycle Bin?" % sel[0].name
        else:
            q = "Are you sure you want to move these %d items to the Recycle Bin?" % len(sel)
        detail_parts = []
        if system:
            detail_parts.append("Only your own copies are deleted (%d file%s). The system copies stay: they "
                                "are read-only here." % (len(files), "" if len(files) == 1 else "s"))
        user_keys = {f.key for f in user}
        file_reals = {os.path.realpath(p) for p in files}
        shared = [f.name for f in getattr(self, "faces", [])
                  if os.path.realpath(f.file) in file_reals and f.key not in user_keys]
        if shared:
            shown = ", ".join(dict.fromkeys(shared[:8]))
            if len(shared) > 8:
                shown += " (+%d more)" % (len(shared) - 8)
            detail_parts.append("Deleting this font collection file will also remove other faces inside it: %s." % shown)
        detail = "\n\n".join(detail_parts) if detail_parts else None
        a = dialogs.Box(self, self.look, "Delete Font", q, (("yes", "&Yes"), ("no", "&No")), detail=detail).ask()
        if a != "yes":
            self.last_action = ("delete-cancelled", len(files))
            return
        try:
            moved = fontdb.delete(files)
        except (fontdb.Refused, OSError) as ex:
            dialogs.message(self, self.look, "Delete Font", "The font could not be deleted.", detail=str(ex))
            return
        self.last_action = ("deleted", [m[0] for m in moved])
        self.load()

    def toggle_hidden(self):
        sel = self.selected_entries()
        if not sel:
            return
        files = list(dict.fromkeys(f.file for e in sel for f in e.faces))
        if all(e.hidden for e in sel):
            try:
                fontdb.show(files)
            except (fontdb.Refused, OSError) as ex:
                dialogs.message(self, self.look, "Show Font", "Could not update hidden fonts.", detail=str(ex))
                return
            self.last_action = ("shown", [e.name for e in sel])
            self.set_note("Shown again: programs started from now on can use %s." % self.names_text(sel))
        else:
            shell = shell_families()
            ui = [e.name for e in sel if e.family.name in shell]
            if ui:
                a = dialogs.Box(self, self.look, "Hide Font",
                                "%s is used by the shell's own windows. Hidden, programs started from "
                                "now on show another font in its place. Hide it anyway?" % ui[0],
                                (("no", "&No"), ("yes", "&Yes"))).ask()
                if a != "yes":
                    self.last_action = ("hide-cancelled", ui)
                    return
            try:
                fontdb.hide(files)
            except (fontdb.Refused, OSError) as ex:
                dialogs.message(self, self.look, "Hide Font", "Could not update hidden fonts.", detail=str(ex))
                return
            self.last_action = ("hidden", [e.name for e in sel])
            self.set_note("Hidden: programs started from now on do not offer %s. It stays listed "
                          "here, faded; select it and press Show to bring it back." % self.names_text(sel))
        names = [e.name for e in sel]
        self.load()
        self.select_names(names)

    @staticmethod
    def names_text(sel):
        return ("“%s”" % sel[0].name) if len(sel) == 1 else ("these %d fonts" % len(sel))

    def set_note(self, text):
        self.notice = text
        self.note.setText(text)
        self.note.setVisible(bool(text))

    # ---------------------------------------------------------------- task pane
    def launch_or_say(self, argv, what):
        """Start another app; when it is not installed say so in plain words (no dead end)."""
        if dialogs.launch(argv):
            return True
        dialogs.message(self, self.look, what,
                        "%s could not be started: the command %s is not installed on this PC."
                        % (what, argv[0]))
        return False

    def open_settings(self, page):
        self.last_action = ("settings", page)
        return self.launch_or_say(["nfua-settings", "--page", page], "Settings")

    def open_control(self, where):
        self.last_action = ("control", where)
        return self.launch_or_say(["nfua-settings", "--control", where], "Control Panel")

    def font_settings(self):
        n = len(fontdb.hidden_files())
        b = dialogs.Box(self, self.look, "Font settings",
                        "Hidden fonts: %d file%s. Restore default font settings shows every hidden "
                        "font again." % (n, "" if n == 1 else "s"),
                        (("restore", "&Restore default font settings"), ("close", "Close")),
                        detail="Font smoothing: %s.\nYour fonts are installed to %s; hidden fonts are "
                               "listed in %s." % (smooth.smoothing(), fontdb.user_font_dir(),
                                                  fontdb.hidden_file()))
        b.buttons["restore"].setEnabled(n > 0)
        if not n:
            b.buttons["close"].setDefault(True)
        if b.ask() == "restore":
            fontdb.show_all()
            self.last_action = ("restored", n)
            self.set_note("Every hidden font is shown again.")
            self.load()

    def adjust_cleartype(self):
        """The real text-smoothing switch (nfua-fonts, the library's command that Settings >
        Personalization > Fonts also uses): shows the state, switches it, reports what changed."""
        title = "Adjust text smoothing"
        r = dialogs.run_cmd(["nfua-fonts", "--status"])
        if r is None:
            self.last_action = ("cleartype", "missing")
            b = dialogs.Box(self, self.look, title,
                            "Text smoothing can't be changed here: the font-smoothing command "
                            "(nfua-fonts) is not installed on this PC. Font smoothing is %s now."
                            % smooth.smoothing(),
                            (("settings", "Open &Settings"), ("close", "Close")))
            if b.ask() == "settings":
                self.open_settings("fonts")
            return
        on = smooth.is_smooth()
        try:
            import json
            on = ((json.loads(r[1]).get("setting") or {}).get("smoothing") == "on") if r[0] == 0 else on
        except (ValueError, AttributeError):
            pass
        b = dialogs.Box(self, self.look, title,
                        "Smooth edges of screen fonts makes text look softer (grey-scale "
                        "smoothing). Off draws hard pixels. The change applies to the whole "
                        "desktop; some programs show it after a restart.",
                        (("ok", "OK"), ("cancel", "Cancel"), ("settings", "Open &Settings")),
                        detail="Font smoothing is %s now." % ("on" if on else "off"),
                        check="&Smooth edges of screen fonts")
        b.check.setChecked(on)
        ans = b.ask()
        if ans == "settings":
            self.open_settings("fonts")
            self.last_action = ("cleartype", "settings")
            return
        if ans != "ok":
            self.last_action = ("cleartype", "cancel")
            return
        want = b.check.isChecked()
        if want == on:
            self.last_action = ("cleartype", "unchanged")
            self.set_note("Font smoothing stays %s; nothing was changed." % ("on" if on else "off"))
            return
        word = "on" if want else "off"
        res = dialogs.run_cmd(["nfua-fonts", "--smoothing", word], timeout=30)
        if res is None or res[0] != 0:
            self.last_action = ("cleartype", "failed")
            why = "" if res is None else (res[2] or res[1]).strip()
            dialogs.message(self, self.look, title,
                            "Font smoothing could not be switched %s; nothing was changed." % word,
                            detail=why or "The command nfua-fonts did not run.")
            return
        self.last_action = ("cleartype", word)
        report = (res[1] or "").strip()
        dialogs.message(self, self.look, title,
                        "Font smoothing is now %s. Undo: switch it back here, or run nfua-fonts "
                        "--undo." % word, detail=report[:1500] or None)
        self.smoothing_changed()

    # ---------------------------------------------------------------- install by drop
    def dragEnterEvent(self, ev):
        if self.drop_paths(ev.mimeData()):
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dragMoveEvent(self, ev):
        if self.drop_paths(ev.mimeData()):
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        paths = self.drop_paths(ev.mimeData())
        if not paths:
            ev.ignore()
            return
        ev.acceptProposedAction()
        self.drops += 1
        QTimer.singleShot(0, lambda: self.install_paths(paths))

    @staticmethod
    def drop_paths(md):
        if not md.hasUrls():
            return []
        out = []
        for u in md.urls():
            if u.isLocalFile():
                p = u.toLocalFile()
                if os.path.isdir(p) or p.lower().endswith(fontdb.FONT_EXTS):
                    out.append(p)
        return out

    def install_paths(self, paths):
        """Ask about duplicates here, copy in a worker, then read the list again."""
        if self.installing:
            return False
        job = installflow.Job(self, self.look, paths, getattr(self, "faces", None))
        job.done.connect(lambda _plans, j=job: self._installed(j))
        self.installing = True
        if not job.start():
            self.installing = False
            self.last_action = ("install-" + job.state, len(job.plans))
            return False
        self.job = job
        return True

    def _installed(self, job):
        self.installing = False
        icons.forget_families()
        done = job.installed()
        self.last_action = ("installed", job.summary())
        self.host.installed(job.plans)
        self.load()
        if done:
            fams = list(dict.fromkeys(pl.family for pl in done))
            if self.level is not None and self.level not in fams:
                self._go(None, "")
            self.select_names(fams)
            self.set_note("Installed: %s. Programs started from now on can use %s." % (
                ", ".join(pl.name for pl in done[:4]) + (" and %d more" % (len(done) - 4) if len(done) > 4 else ""),
                "it" if len(done) == 1 else "them"))
        job.report_errors()

    # ---------------------------------------------------------------- live changes
    def smoothing_changed(self):
        icons._samples.clear()
        self.restyle_glyphs()

    def closeEvent(self, ev):
        try:
            self.smooth_stop()
        except Exception:
            pass
        self.host.folder_closed(self)
        super().closeEvent(ev)

    def status(self):
        sel = self.selected_entries()
        return {"visible": self.isVisible(), "view": self.view, "level": self.level,
                "search": self.search.text(), "items": self.proxy.rowCount(),
                "families": len(self.fams), "selected": [e.name for e in sel],
                "refreshes": self.refreshes, "drops": self.drops, "installing": self.installing,
                "notice": self.notice, "last_action": self.last_action,
                "commands": {k: [b.text(), b.isEnabled()] for k, b in self.cmd.items()},
                "links": sorted(self.links)}


def find_charmap():
    import shutil
    for name in ("gucharmap", "kcharselect", "gnome-characters"):
        p = shutil.which(name)
        if p:
            return [p]
    return None
