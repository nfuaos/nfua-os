"""Tables and the collapsible sections that hold them.

`RowModel` keeps raw rows (dicts) keyed by an id, sorts them itself (no proxy model: a Python
proxy calls back into Python for every comparison) and formats a cell only when Qt asks for
it, i.e. only for the rows on screen. A refresh with the same rows in the same order only
emits dataChanged for rows whose values changed; otherwise the model is reset and the
selection and scroll position are put back by key.
"""
from PyQt6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPalette, QPolygonF
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QSizePolicy, QStyle, QStyledItemDelegate,
                             QStyleOptionViewItem, QTreeView,
                             QVBoxLayout, QWidget)

from nfua_common.qt import crisp

from . import look

R = Qt.ItemDataRole
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


FLAGS = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
FLAGS_CHECK = FLAGS | Qt.ItemFlag.ItemIsUserCheckable
DISPLAY = R.DisplayRole
ALIGN = R.TextAlignmentRole
A_LEFT = int(LEFT.value) if hasattr(LEFT, "value") else int(LEFT)
A_RIGHT = int(RIGHT.value) if hasattr(RIGHT, "value") else int(RIGHT)
WANTED_ROLES = frozenset((R.DisplayRole, R.TextAlignmentRole, R.CheckStateRole, R.ForegroundRole, R.ToolTipRole))


class Col:
    def __init__(self, key, title, fmt=str, right=False, width=80, sort=None):
        self.key = key
        self.title = title
        self.fmt = fmt
        self.right = right
        self.width = width
        self.sort = sort or (lambda r, k=key: _sortable(r.get(k)))


def _sortable(v):
    if v is None:
        return (0, 0)
    if isinstance(v, (int, float)):
        return (1, v)
    return (2, str(v).lower())


class RowModel(QAbstractTableModel):
    ticked_changed = pyqtSignal()

    def __init__(self, cols, key, checkable=False, parent=None):
        super().__init__(parent)
        self.cols = cols
        self.key = key
        self.checkable = checkable
        self.rows = []
        self.keys = []
        self.sort_col = None
        self.sort_desc = True
        self.ticked = None               # shared set of tick keys (process tables)
        self.tick_key = None             # row -> key in the ticked set
        self.dim = None                  # row -> colour key or None (ended / suspended rows)
        self.resets = 0
        self.edits = 0

    # -------------------------------------------------------- Qt
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.cols)

    def headerData(self, section, orientation, role=R.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if role == R.DisplayRole:
                return self.cols[section].title
            if role == R.TextAlignmentRole:
                return int(RIGHT if self.cols[section].right else LEFT)
        return None

    def flags(self, index):
        return FLAGS_CHECK if (self.checkable and index.column() == 0) else FLAGS

    def data(self, index, role=R.DisplayRole):
        if role not in WANTED_ROLES:
            return None
        r = index.row()
        if r >= len(self.rows):
            return None
        row = self.rows[r]
        col = self.cols[index.column()]
        if role == DISPLAY:
            v = row.get(col.key)
            try:
                return col.fmt(v) if v is not None else ""
            except (TypeError, ValueError):
                return str(v)
        if role == ALIGN:
            return A_RIGHT if col.right else A_LEFT
        if role == R.CheckStateRole and self.checkable and index.column() == 0:
            return Qt.CheckState.Checked if self.is_ticked(row) else Qt.CheckState.Unchecked
        if role == R.ForegroundRole and self.dim is not None:
            k = self.dim(row)
            if k:
                return QColor(look.C[k])
        if role == R.ToolTipRole and col.key in ("description", "name", "path", "file"):
            return str(row.get(col.key) or "")
        return None

    def setData(self, index, value, role=R.EditRole):
        if role == R.CheckStateRole and self.checkable and index.column() == 0 and self.ticked is not None:
            k = self.tick_key(self.rows[index.row()])
            on = Qt.CheckState(value) == Qt.CheckState.Checked
            if on:
                self.ticked.add(k)
            else:
                self.ticked.discard(k)
            self.dataChanged.emit(index, index, [R.CheckStateRole])
            self.ticked_changed.emit()
            return True
        return False

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        self.sort_col = column
        self.sort_desc = order == Qt.SortOrder.DescendingOrder
        self.set_rows(list(self.rows), force=True)

    # -------------------------------------------------------- data
    def is_ticked(self, row):
        return self.ticked is not None and self.tick_key(row) in self.ticked

    def _ordered(self, rows):
        rows = list(rows)                     # the caller's list is shared by several tables
        if self.sort_col is not None and 0 <= self.sort_col < len(self.cols):
            fn = self.cols[self.sort_col].sort
            rows.sort(key=fn, reverse=self.sort_desc)
        if self.checkable and self.ticked:                    # ticked processes first
            rows.sort(key=lambda r: not self.is_ticked(r))
        return rows

    def _edit_rows(self, rows, keys):
        self.rows = list(self.rows)
        self.keys = list(self.keys)
        new = set(keys)
        gone = [i for i, k in enumerate(self.keys) if k not in new]
        # contiguous runs, last first, so earlier indexes stay valid
        while gone:
            hi = gone.pop()
            lo = hi
            while gone and gone[-1] == lo - 1:
                lo = gone.pop()
            self.beginRemoveRows(QModelIndex(), lo, hi)
            del self.rows[lo:hi + 1]
            del self.keys[lo:hi + 1]
            self.endRemoveRows()
            self.edits += 1
        have = set(self.keys)
        added = [(k, r) for k, r in zip(keys, rows) if k not in have]
        if added:
            n = len(self.rows)
            self.beginInsertRows(QModelIndex(), n, n + len(added) - 1)
            self.rows = self.rows + [r for _k, r in added]
            self.keys = self.keys + [k for k, _r in added]
            self.endInsertRows()
            self.edits += 1

    def set_rows(self, rows, force=False, view=None, _ordered=False):
        if not _ordered:
            rows = self._ordered(rows)
        keys = [self.key(r) for r in rows]
        if not force and len(keys) == len(self.keys) and (keys == self.keys or set(keys) == set(self.keys)):
            # same rows (maybe another order): repaint the changed rows only, keep the current row
            old, old_keys = self.rows, self.keys
            cur_key = None
            if view is not None and keys != old_keys:
                cur = view.currentIndex()
                if cur.isValid() and cur.row() < len(old_keys):
                    cur_key = old_keys[cur.row()]
            self.rows = rows
            self.keys = keys
            if view is None:
                self.dataChanged.emit(self.index(0, 0), self.index(len(rows) - 1, len(self.cols) - 1))
            else:
                # only the cells on screen whose value changed: a range would repaint the whole viewport
                vp = view.viewport()
                top = view.indexAt(vp.rect().topLeft())
                bot = view.indexAt(vp.rect().bottomLeft())
                lo = top.row() if top.isValid() else 0
                hi = bot.row() if bot.isValid() else len(rows) - 1
                keys_c = [c.key for c in self.cols]
                emit = self.dataChanged.emit
                idx = self.index
                for i in range(lo, min(hi, len(rows) - 1) + 1):
                    a, b = old[i], rows[i]
                    if a is b or a == b:
                        continue
                    if old_keys[i] != keys[i]:
                        emit(idx(i, 0), idx(i, 0))
                        for j in range(1, len(keys_c)):
                            emit(idx(i, j), idx(i, j))
                        continue
                    for j, k in enumerate(keys_c):
                        if a.get(k) != b.get(k):
                            emit(idx(i, j), idx(i, j))
            if cur_key is not None:
                sm = view.selectionModel()
                sm.setCurrentIndex(self.index(keys.index(cur_key), 0),
                                   sm.SelectionFlag.ClearAndSelect | sm.SelectionFlag.Rows)
            return False
        if not force and self.keys and keys and len(set(keys)) == len(keys) and len(set(self.keys)) == len(self.keys):
            # rows came and went (processes start and end): remove and insert just those rows, then
            # the same-rows path above puts them in order. A reset makes the view lay out everything.
            self._edit_rows(rows, keys)
            return self.set_rows(rows, view=view, _ordered=True)
        sel_key = scroll = None
        if view is not None:
            cur = view.currentIndex()
            if cur.isValid() and cur.row() < len(self.keys):
                sel_key = self.keys[cur.row()]
            scroll = view.verticalScrollBar().value()
        self.beginResetModel()
        self.rows = rows
        self.keys = keys
        self.endResetModel()
        self.resets += 1
        if view is not None:
            if sel_key is not None and sel_key in keys:
                i = keys.index(sel_key)
                view.setCurrentIndex(self.index(i, 0))
            view.verticalScrollBar().setValue(scroll or 0)
        return True

    def row_at(self, index):
        if index.isValid() and index.row() < len(self.rows):
            return self.rows[index.row()]
        return None


class CellPainter(QStyledItemDelegate):
    """Paints a cell in ONE call into Python (the plain delegate asks the model for about nine
    roles per cell: three to six milliseconds for a visible table at 4K). Fixed row height:
    the style sheet has no per-item rules."""

    def __init__(self, view, h):
        super().__init__(view)
        self.view = view
        self.h = h
        self.pad = max(2, h // 6)

    def sizeHint(self, option, index):
        return QSize(40, self.h)

    def paint_row(self, p, option, m, r, header, offset, selected=None):
        """One whole row: background, then every visible column (one Python call per row).
        selected: whether the row is selected. QTreeView marks State_Selected per CELL inside
        its own drawRow, never in the option handed to drawRow, so the table passes it."""
        row = m.rows[r]
        rect = option.rect
        c = look.C
        if selected is None:
            selected = bool(option.state & QStyle.StateFlag.State_Selected)
        active = False
        if selected:
            active = bool(option.state & QStyle.StateFlag.State_Active) and self.view.hasFocus()
            p.fillRect(rect, QColor(c["row_sel"] if active else c["selected_inactive"]))
            fg = QColor(c["row_sel_text"] if active else c["table_text"])
        else:
            k = m.dim(row) if m.dim is not None else None
            fg = QColor(c[k] if k else c["table_text"])
        p.setPen(fg)
        fm = option.fontMetrics
        clip = p.clipBoundingRect() if p.hasClipping() else None
        cl, cr = (clip.left(), clip.right()) if clip is not None and not clip.isEmpty() else (0, self.view.viewport().width())
        for vis in range(header.count()):
            ci = header.logicalIndex(vis)
            if header.isSectionHidden(ci):
                continue
            x0 = header.sectionViewportPosition(ci)
            w0 = header.sectionSize(ci)
            if x0 + w0 < cl or x0 > cr:
                continue
            self._cell(p, option, m, row, ci, QRect(x0, rect.y(), w0, rect.height()), fm, fg, selected and active)

    def _cell(self, p, option, m, row, ci, rect, fm, fg, on_blue=False):
        col = m.cols[ci]
        x = rect.x() + self.pad
        if m.checkable and ci == 0:
            box = self.h - 2 * self.pad
            o = QStyleOptionViewItem(option)
            o.rect = QRect(x, rect.y() + (rect.height() - box) // 2, box, box)
            # the shell's accent boxes (look.qss, QAbstractItemView::indicator): State_Selected only on
            # the blue (focused) selection, where the box gets a white outline instead of the field
            # colour (a black square) and a ticked box keeps its accent fill inside that outline
            S = QStyle.StateFlag
            st = o.state & ~(S.State_Off | S.State_On | S.State_NoChange | S.State_Selected | S.State_Enabled)
            st |= S.State_On if m.is_ticked(row) else S.State_Off
            if on_blue:
                st |= S.State_Selected
            if self.view.isEnabled():
                st |= S.State_Enabled
            o.state = st
            self.view.style().drawPrimitive(QStyle.PrimitiveElement.PE_IndicatorItemViewItemCheck, o, p, self.view)
            p.setPen(fg)
            x += box + self.pad
        v = row.get(col.key)
        try:
            text = col.fmt(v) if v is not None else ""
        except (TypeError, ValueError):
            text = str(v)
        if not text:
            return
        w = rect.right() - x - self.pad
        if fm.horizontalAdvance(text) > w:
            text = fm.elidedText(text, Qt.TextElideMode.ElideRight, max(0, w))
        p.setPen(fg)
        p.drawText(QRect(x, rect.y(), max(0, w), rect.height()), RIGHT if col.right else LEFT, text)

    def editorEvent(self, event, model, option, index):
        """A click on the tick box of a process row ticks it."""
        if (model.checkable and index.column() == 0 and event.type() == QEvent.Type.MouseButtonRelease
                and event.button() == Qt.MouseButton.LeftButton):
            box = self.h - 2 * self.pad
            if event.position().x() <= option.rect.x() + box + 2 * self.pad:
                row = model.rows[index.row()]
                model.setData(index, Qt.CheckState.Unchecked.value if model.is_ticked(row)
                              else Qt.CheckState.Checked.value, R.CheckStateRole)
                return True
        return False


class Table(QTreeView):
    """menu_requested(row index, global pos): a right-click or the Menu key on a row (the row
    is selected first)."""
    menu_requested = pyqtSignal(object, object)

    def __init__(self, model, lk):
        super().__init__()
        self.setModel(model)
        self.lk = lk
        self.setItemDelegate(CellPainter(self, lk.px(18)))
        self.apply_palette()
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAllColumnsShowFocus(True)
        self.setSortingEnabled(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        h = self.header()
        h.setStretchLastSection(False)
        h.setSectionsMovable(True)
        h.setSortIndicatorShown(True)
        h.setDefaultAlignment(LEFT)
        self.apply_widths()

    def drawRow(self, p, option, index):
        m = self.model()
        r = index.row()
        if r < len(m.rows):
            sm = self.selectionModel()
            sel = sm is not None and sm.isRowSelected(r, index.parent())
            self.itemDelegate().paint_row(p, option, m, r, self.header(), 0, selected=sel)

    def contextMenuEvent(self, ev):
        """Right-click (mouse) or the Menu key (keyboard: at the current row)."""
        if ev.reason() == ev.Reason.Keyboard:
            idx = self.currentIndex()
            if not idx.isValid():
                return
            rect = self.visualRect(idx)
            pos = self.viewport().mapToGlobal(rect.bottomLeft() if rect.isValid() else rect.topLeft())
        else:
            vp = self.viewport().mapFromGlobal(ev.globalPos())
            idx = self.indexAt(vp)
            if not idx.isValid():
                return
            pos = ev.globalPos()
        self.select_row(idx.row())
        self.menu_requested.emit(idx.row(), pos)
        ev.accept()

    def select_row(self, r):
        m = self.model()
        if 0 <= r < m.rowCount():
            sm = self.selectionModel()
            sm.setCurrentIndex(m.index(r, 0), sm.SelectionFlag.ClearAndSelect | sm.SelectionFlag.Rows)
            self.viewport().update()

    def focusInEvent(self, ev):
        super().focusInEvent(ev)
        self.viewport().update()

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        self.viewport().update()

    def apply_palette(self):
        c = look.C
        pal = self.palette()
        for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
            active = group == QPalette.ColorGroup.Active
            pal.setColor(group, QPalette.ColorRole.Highlight, QColor(c["row_sel"] if active else c["selected_inactive"]))
            pal.setColor(group, QPalette.ColorRole.HighlightedText,
                         QColor(c["row_sel_text"] if active else c["table_text"]))
        pal.setColor(QPalette.ColorRole.Base, QColor(c["table"]))
        pal.setColor(QPalette.ColorRole.Text, QColor(c["table_text"]))
        self.setPalette(pal)

    def title_width(self, i):
        """What the heading of column i needs: Qt's own measure (text, style-sheet padding, sort
        arrow) plus a little room, so a right-aligned title is never cut on the left."""
        return self.header().sectionSizeHint(i) + self.lk.px(6)

    def apply_widths(self):
        h = self.header()
        for i, c in enumerate(self.model().cols):
            h.resizeSection(i, max(self.lk.px(c.width), self.title_width(i)))
        self.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)


class Header(QWidget):
    """The bar of a section: chevron, title, then the summary (coloured squares + texts)."""
    toggled = pyqtSignal(bool)

    def __init__(self, title, lk):
        super().__init__()
        self.title = title
        self.lk = lk
        self.open = True
        self.parts = []                  # [(colour key or None, text)]
        self.hover = False
        self.setFixedHeight(lk.px(24))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_parts(self, parts):
        if parts != self.parts:
            self.parts = parts
            self.update()

    def enterEvent(self, _e):
        self.hover = True
        self.update()

    def leaveEvent(self, _e):
        self.hover = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.open = not self.open
            self.update()
            self.toggled.emit(self.open)

    def paintEvent(self, _e):
        c = look.C
        px = self.lk.px
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(c["header_bar_hover" if self.hover else "header_bar"]))
        p.setPen(QColor(c["header_line"]))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        h = self.height()
        # chevron
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["chevron"]))
        cx, cy, s = px(12), h / 2.0, px(4)
        if self.open:
            pts = [QPointF(cx - s, cy - s / 2), QPointF(cx + s, cy - s / 2), QPointF(cx, cy + s / 2 + 1)]
        else:
            pts = [QPointF(cx - s / 2, cy - s), QPointF(cx + s / 2 + 1, cy), QPointF(cx - s / 2, cy + s)]
        p.drawPolygon(QPolygonF(pts))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        fb = self.lk.font(12, bold=True)
        f = self.lk.font(12)
        x = px(24)
        tw = crisp.text_width(self.title, fb, self)
        crisp.draw_text(p, QRectF(x, 0, tw + px(4), h), LEFT, self.title, QColor(c["header_text"]), fb)
        x += tw + px(24)
        for ckey, text in self.parts:
            if x > self.width() - px(20):
                break
            if ckey:
                sq = px(9)
                p.fillRect(QRectF(x, (h - sq) / 2.0, sq, sq), QColor(c[ckey]))
                x += sq + px(5)
            w = crisp.text_width(text, f, self)
            room = self.width() - x - px(6)
            t = text if w <= room else crisp.elide(text, f, 1.0, room)
            crisp.draw_text(p, QRectF(x, 0, min(w, room) + px(2), h), LEFT, t, QColor(c["header_dim"]), f)
            x += min(w, room) + px(18)
        p.end()


class Section(QWidget):
    """Header + body (a table or any widget). Collapsed: only the header shows."""
    changed = pyqtSignal()

    def __init__(self, sid, title, body, lk, open_=True):
        super().__init__()
        self.sid = sid
        self.header = Header(title, lk)
        self.body = body
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.header)
        lay.addWidget(body, 1)
        self.header.toggled.connect(self.set_open)
        self.set_open(open_)

    def is_open(self):
        return self.header.open

    def set_open(self, on):
        self.header.open = on
        self.header.update()
        self.body.setVisible(on)
        if on:
            self.setMaximumHeight(16777215)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        else:
            self.setMaximumHeight(self.header.height())
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.changed.emit()


class Note(QLabel):
    def __init__(self, text=""):
        super().__init__(text)
        self.setObjectName("note")
        self.setWordWrap(True)


def body_with_note(table, note_widget=None, top=None):
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(2)
    if top is not None:
        lay.addWidget(top)
    lay.addWidget(table, 1)
    if note_widget is not None:
        lay.addWidget(note_widget)
    return w


def hbox(*widgets, margins=(0, 0, 0, 0)):
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(*margins)
    for x in widgets:
        if isinstance(x, int):
            lay.addStretch(x)
        else:
            lay.addWidget(x)
    return w
