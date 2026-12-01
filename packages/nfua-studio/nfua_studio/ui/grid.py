"""The icon grid: one tile per slot (its picture now, its name, a dot for its state)."""
from PyQt6.QtCore import QAbstractListModel, QModelIndex, QRect, QSize, Qt
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QListView, QStyle, QStyledItemDelegate

from nfua_common.qt import assets as qassets
from nfua_common.qt import crisp

from .. import catalog
from . import look

TILE = QSize(112, 92)
PIC = 32
SLOT_ROLE = Qt.ItemDataRole.UserRole + 1


class SlotModel(QAbstractListModel):
    def __init__(self, parent=None, dev=False):
        super().__init__(parent)
        self.slots = []
        self.dev = dev

    def set_slots(self, slots):
        self.beginResetModel()
        self.slots = list(slots)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.slots)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.slots):
            return None
        s = self.slots[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return s.id if self.dev else s.friendly_name
        if role == Qt.ItemDataRole.ToolTipRole:
            if self.dev:
                return "%s\n%s\n%s" % (s.id, s.where, catalog.STATE_TEXT[s.state()])
            return "%s — %s" % (s.src.title, s.where or s.friendly_name)
        if role == SLOT_ROLE:
            return s
        return None

    def row_of(self, sid):
        for i, s in enumerate(self.slots):
            if s.id == sid:
                return i
        return -1


class TileDelegate(QStyledItemDelegate):
    def __init__(self, parent=None, dev=False):
        super().__init__(parent)
        self.dev = dev
        self.cache = {}
        self.painted = 0
        self.badges = 0                  # "Modified" badges drawn (tests read it)

    def clear(self):
        self.cache.clear()

    def sizeHint(self, _opt, _index):
        return TILE

    def pixmap(self, slot, dpr):
        key = (slot.id, look.MODE["now"], dpr)
        pm = self.cache.get(key)
        if pm is None:
            try:
                pm = qassets.pixmap(slot.resolve(PIC), PIC, colour=look.C["text"], ratio=dpr)
            except Exception:
                pm = None
            self.cache[key] = pm
        return pm

    def paint(self, p, opt, index):
        s = index.data(SLOT_ROLE)
        if s is None:
            return
        r = opt.rect.adjusted(3, 3, -3, -3)
        sel = bool(opt.state & QStyle.StateFlag.State_Selected)
        hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.fillRect(r, QColor(look.C["tile_sel"] if sel else (look.C["tile_hover"] if hover else look.C["tile"])))
        if sel:
            p.setPen(QPen(QColor(look.C["tile_sel_border"]), 1))
            p.drawRect(r.adjusted(0, 0, -1, -1))
        dpr = max(1.0, p.device().devicePixelRatioF())
        pm = self.pixmap(s, dpr)
        top = r.top() + 10
        if pm is not None and not pm.isNull():
            p.drawPixmap(r.left() + (r.width() - PIC) // 2, top, pm)
            self.painted += 1
        else:
            p.setPen(QPen(QColor(look.C["text_faint"]), 1, Qt.PenStyle.DashLine))
            p.drawRect(QRect(r.left() + (r.width() - PIC) // 2, top, PIC - 1, PIC - 1))
        st = s.state()
        if st == "user":
            bf = crisp.ui_font(7)
            badge = "Modified" if self.dev else "Custom"
            crisp.draw_text(p, QRect(r.left() + 4, r.top() + 2, r.width() - 22, 13), Qt.AlignmentFlag.AlignLeft,
                            badge, look.C["user"], bf)
            self.badges += 1
        if self.dev:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(look.C[look.STATE_COLOUR[st]]))
            p.drawRect(QRect(r.right() - 11, r.top() + 5, 7, 7))
        name = (s.id.split(".", 1)[1] if "." in s.id else s.id) if self.dev else s.friendly_name
        font = crisp.ui_font(8)
        txt = crisp.elide(name, font, dpr, r.width() - 8)
        crisp.draw_text(p, QRect(r.left() + 4, top + PIC + 6, r.width() - 8, 16), Qt.AlignmentFlag.AlignHCenter,
                        txt, look.C["text"], font)
        crisp.draw_text(p, QRect(r.left() + 4, top + PIC + 22, r.width() - 8, 16), Qt.AlignmentFlag.AlignHCenter,
                        crisp.elide(s.src.title, font, dpr, r.width() - 8),
                        look.C["text_dim"], font)
        p.restore()


class Grid(QListView):
    def __init__(self, parent=None, dev=False):
        super().__init__(parent)
        self.dev = dev
        self.setObjectName("grid")
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setGridSize(TILE)
        self.setSpacing(0)
        self.setMouseTracking(True)
        self.setSelectionMode(QListView.SelectionMode.SingleSelection)
        self.model_ = SlotModel(self, dev=dev)
        self.setModel(self.model_)
        self.tiles = TileDelegate(self, dev=dev)
        self.setItemDelegate(self.tiles)

    def current_slot(self):
        i = self.currentIndex()
        return i.data(SLOT_ROLE) if i.isValid() else None

    def select(self, sid):
        row = self.model_.row_of(sid)
        if row < 0:
            return False
        idx = self.model_.index(row)
        self.setCurrentIndex(idx)
        self.scrollTo(idx)
        return True
