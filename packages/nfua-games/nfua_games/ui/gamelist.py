"""The list view: dense rows for big libraries (thousands of games). One table model and a
QTreeView (no widget per row); the small icons are decoded off the GUI thread by the cover
loader, only for the rows Qt draws. Columns sort on a header click (the order lasts until the
sort box above is changed); typing a name jumps to it. Same signals and calls as the tile grid
(`selected`, `activated`, `menu`, `set_games`, `select`, `current`, `games`), so the window
treats both alike."""
from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QPoint, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QAbstractItemView, QHeaderView, QStyledItemDelegate, QTreeView

from nfua_common import fmt

from . import widgets
from .look import C, qc

COLUMNS = (("name", "Name"), ("source", "Source"), ("state", "Status"), ("size", "Size"),
           ("last", "Last played"), ("time", "Play time"))
SOURCE_WORDS = {"steam": "Steam", "shortcut": "Steam (added)"}


def source_text(g):
    if g.get("source") in SOURCE_WORDS:
        return SOURCE_WORDS[g["source"]]
    gid = g.get("id") or ""
    if g.get("own"):
        return "Added here"
    if gid.startswith("desktop:"):
        return "Menu entry"
    return "Games folder"


def state_text(g):
    if g.get("running"):
        return "Running"
    if g.get("installing"):
        return "Installing"
    if g.get("installed") is False:
        return "Not installed"
    if g.get("available") is False:
        return "Drive not connected"
    return "Installed"


def playtime_text(minutes):
    if not minutes:
        return ""
    h, m = divmod(int(minutes), 60)
    return "%d h %02d min" % (h, m) if h else "%d min" % m


def sort_key(col, g):
    if col == 0:
        return (g.get("sort_name") or g.get("name") or "").lower()
    if col == 1:
        return source_text(g)
    if col == 2:
        return state_text(g)
    if col == 3:
        return g.get("size") or 0
    if col == 4:
        return g.get("last_played") or 0
    return g.get("playtime") or 0


class GameModel(QAbstractTableModel):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.games = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.games)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section][1]
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter) if section in (3, 5) else \
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.games):
            return None
        g = self.games[index.row()]
        c = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if c == 0:
                return g.get("name") or ""
            if c == 1:
                return source_text(g)
            if c == 2:
                return state_text(g)
            if c == 3:
                return fmt.size(g["size"]) if g.get("size") else ""
            if c == 4:
                return fmt.date(g["last_played"]) if g.get("last_played") else ("never" if g.get("installed", True)
                                                                                else "")
            return playtime_text(g.get("playtime"))
        if role == Qt.ItemDataRole.DecorationRole and c == 0:
            return self.view.icon_for(g)
        if role == Qt.ItemDataRole.ForegroundRole:
            if c == 2 and g.get("running"):
                return QColor(C["running"])
            if g.get("installed") is False or g.get("available") is False:
                return QColor(C["text_faint"])
            if c in (1, 3, 4, 5):
                return QColor(C["text_dim"])
            return None
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter) if c in (3, 5) else \
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.UserRole:
            return g["id"]
        if role == Qt.ItemDataRole.ToolTipRole and c == 0:
            return g.get("name")
        return None

    def set_games(self, games):
        self.beginResetModel()
        self.games = list(games)
        self.endResetModel()

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        if column < 0:
            return
        self.layoutAboutToBeChanged.emit()
        self.games.sort(key=lambda g: sort_key(column, g), reverse=order == Qt.SortOrder.DescendingOrder)
        self.layoutChanged.emit()
        self.view._mark(self.view.current)


class RowDelegate(QStyledItemDelegate):
    """The row height of the Esports look; the icon drawn crisp at its size."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index):
        s = super().sizeHint(option, index)
        return QSize(s.width(), self.view.lk.px(30))


class GameList(QTreeView):
    sort_changed = pyqtSignal(str, bool)      # column name ("none"), downwards: a header click or reset
    selected = pyqtSignal(str)
    activated = pyqtSignal(str)
    menu = pyqtSignal(str, QPoint)

    def __init__(self, lk, loader, parent=None):
        super().__init__(parent)
        self.lk = lk
        self.loader = loader
        self.loader.loaded.connect(self._loaded)
        self.model_ = GameModel(self)
        self.setModel(self.model_)
        self.current = None
        self.empty_text = "No games here."
        self.icon_px = lk.px(20)
        self._pix = {}
        self._waiting = {}
        self.header_sorted = False
        self.setObjectName("gameList")
        self.setRootIsDecorated(False)
        self.setItemsExpandable(False)
        self.setUniformRowHeights(True)          # one height for all rows: cheap layout for thousands
        self.setAllColumnsShowFocus(True)
        self.setAlternatingRowColors(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setIconSize(QSize(self.icon_px, self.icon_px))
        self.setItemDelegate(RowDelegate(self))
        self.setSortingEnabled(True)
        self.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(lk.px(30))
        h = self.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c, w in ((1, 130), (2, 130), (3, 90), (4, 120), (5, 110)):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
            h.resizeSection(c, lk.px(w))
        h.setSectionsClickable(True)
        h.sectionClicked.connect(lambda _c: setattr(self, "header_sorted", True))
        h.sortIndicatorChanged.connect(self._sort_indicator)
        h.setHighlightSections(False)
        self.selectionModel().currentRowChanged.connect(self._row_changed)
        self.doubleClicked.connect(self._activate_index)

    # --- the grid's calls
    @property
    def games(self):
        return self.model_.games

    def set_games(self, games, keep=True):
        cur = self.current
        sec, order = self.header().sortIndicatorSection(), self.header().sortIndicatorOrder()
        self.model_.set_games(games)
        if self.header_sorted and 0 <= sec < len(COLUMNS):
            self.model_.sort(sec, order)
        ids = [g["id"] for g in self.model_.games]
        if not (keep and cur in ids):
            self.current = ids[0] if ids else None
        self._mark(self.current)
        self.viewport().update()
        if self.current != cur:
            self.selected.emit(self.current or "")

    def _sort_indicator(self, section, order):
        if getattr(self, "_quiet_sort", False):
            return
        name = COLUMNS[section][0] if self.header_sorted and 0 <= section < len(COLUMNS) else "none"
        self.sort_changed.emit(name, order == Qt.SortOrder.DescendingOrder)

    def restore_sort(self, name, desc):
        """The column sort kept from the last time (before the first fill)."""
        cols = [c for c, _t in COLUMNS]
        if name not in cols:
            return
        self._quiet_sort = True
        try:
            self.header_sorted = True
            self.header().setSortIndicator(cols.index(name), Qt.SortOrder.DescendingOrder if desc
                                           else Qt.SortOrder.AscendingOrder)
        finally:
            self._quiet_sort = False

    def reset_sort(self):
        """The sort box above was changed: its order again, no header sort."""
        self.header_sorted = False
        self.header().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.sort_changed.emit("none", False)

    def index_of(self, gid):
        for i, g in enumerate(self.model_.games):
            if g["id"] == gid:
                return i
        return -1

    def select(self, gid, emit=True):
        if gid == self.current:
            return
        self.current = gid
        self._mark(gid)
        if emit:
            self.selected.emit(gid or "")

    def ensure_visible(self, gid):
        i = self.index_of(gid)
        if i >= 0:
            self.scrollTo(self.model_.index(i, 0), QAbstractItemView.ScrollHint.EnsureVisible)

    def relayout(self):
        self.viewport().update()

    def _mark(self, gid):
        i = self.index_of(gid) if gid else -1
        sm = self.selectionModel()
        sm.blockSignals(True)
        if i >= 0:
            idx = self.model_.index(i, 0)
            self.setCurrentIndex(idx)
            self.scrollTo(idx, QAbstractItemView.ScrollHint.EnsureVisible)
        else:
            sm.clearSelection()
        sm.blockSignals(False)
        self.viewport().update()

    def _row_changed(self, cur, _prev):
        if not cur.isValid():
            return
        gid = self.model_.games[cur.row()]["id"]
        if gid != self.current:
            self.current = gid
            self.selected.emit(gid)

    def _activate_index(self, idx):
        if idx.isValid():
            self.activated.emit(self.model_.games[idx.row()]["id"])

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.current:
            self.activated.emit(self.current)
            return
        if e.key() == Qt.Key.Key_Menu and self.current:
            r = self.visualRect(self.currentIndex())
            self.menu.emit(self.current, self.viewport().mapToGlobal(r.center()))
            return
        super().keyPressEvent(e)

    def _context(self, pos):
        idx = self.indexAt(pos)
        if not idx.isValid():
            return
        gid = self.model_.games[idx.row()]["id"]
        self.select(gid)
        self.menu.emit(gid, self.viewport().mapToGlobal(pos))

    # --- icons: decoded off the GUI thread, only for the rows Qt draws
    def icon_for(self, g):
        cov = g.get("covers") or {}
        path = cov.get("icon") or cov.get("portrait") or ""
        if not path:
            return self._letters(g)
        pm = self._pix.get(path)
        if pm is not None:
            return pm
        img = self.loader.get(path, self.icon_px, self.icon_px, "fit" if cov.get("icon") else "crop")
        if img is not None and not img.isNull():
            pm = QPixmap.fromImage(img)
            if len(self._pix) > 3000:
                self._pix.clear()
            self._pix[path] = pm
            return pm
        self._waiting[self.loader.key(path, self.icon_px, self.icon_px, "fit" if cov.get("icon") else "crop")] = path
        return self._letters(g)

    def _letters(self, g):
        key = "letters|" + (g.get("name") or "?")[:2]
        pm = self._pix.get(key)
        if pm is None:
            n = self.icon_px
            img = QImage(n, n, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(qc("tile_a"))
            p = QPainter(img)
            f = self.lk.font(9, bold=True)
            p.setFont(f)
            p.setPen(QColor("#ffffff"))
            p.drawText(img.rect(), Qt.AlignmentFlag.AlignCenter, widgets.initials(g.get("name") or "?")[:2])
            p.end()
            pm = QPixmap.fromImage(img)
            self._pix[key] = pm
        return pm

    def _loaded(self, key, _img):
        if key in self._waiting:
            self._waiting.pop(key, None)
            self.viewport().update()

    def restyle(self):
        self._pix = {k: v for k, v in self._pix.items() if not k.startswith("letters|")}
        self.viewport().update()

    # --- empty list: the same words as the grid
    def paintEvent(self, e):
        super().paintEvent(e)
        if not self.model_.games:
            p = QPainter(self.viewport())
            p.setFont(self.lk.font(14))
            p.setPen(qc("text_dim"))
            p.drawText(self.viewport().rect().adjusted(self.lk.px(20), self.lk.px(40), -self.lk.px(20), 0),
                       Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                       self.empty_text)
            p.end()
