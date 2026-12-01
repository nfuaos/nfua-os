"""The list editor of the Settings pages (model.ListSpec says what it edits).

    rows        one per value; with a fixed set (spec.known) every value has a tick: shown / hidden
    reorder     drag a row, or Move up / Move down, or Alt+Up / Alt+Down      (spec.order)
    free lists  Add (a typed name, path or pattern) and Remove (button or Del) (spec.free)
    keys        arrows move the selection, Space ticks, Alt+Up / Alt+Down move, Del removes
    link        Restore defaults                                               (spec.defaults)
    line        Stored in: … · Applied by: …

Every change writes the WHOLE list at once through spec.set (the owning app's setter), then the
list is read again and shown as it really is; a refused change shows the app's own line. A
list without a setter is shown locked, with the place where it is edited. Colours: look.K,
read when painted, so the editor follows dark / light like the rest of the window.
"""
from PyQt6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QPushButton, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout,
                             QWidget)

import controls
import model
import store
from look import K

ROW_H = 36
MAX_ROWS = 12                    # rows shown without scrolling inside the list
LIST_W = 420
VALUE, ON = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1
BOX = QRect(12, (ROW_H - 13) // 2, 13, 13)          # the tick box inside a row (the shared 13 px box)
G_GRIP = 0xE700


class RowDelegate(QStyledItemDelegate):
    def __init__(self, editor):
        super().__init__(editor)
        self.ed = editor

    def sizeHint(self, option, index):
        return QSize(100, ROW_H)

    def paint(self, p, option, index):
        ed, r = self.ed, option.rect
        live = ed.writable
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.save()
        if selected and live:
            p.fillRect(r, QColor(K["s_popup_hover"]))
            if ed.list.hasFocus():
                p.fillRect(QRect(r.left(), r.top() + 6, 3, r.height() - 12), QColor(K["s_accent"]))
        elif hover and live:
            p.fillRect(r, QColor(K["s_card"]))
        ink = K["s_text" if live else "s_disabled"]
        x = r.left() + 12
        if ed.ticks:                     # the shared box (look.indicators: QAbstractItemView::indicator)
            box = QStyleOptionViewItem(option)
            box.rect = BOX.translated(r.topLeft())
            box.state &= ~(QStyle.StateFlag.State_On | QStyle.StateFlag.State_Off | QStyle.StateFlag.State_Enabled)
            box.state |= QStyle.StateFlag.State_On if index.data(ON) else QStyle.StateFlag.State_Off
            if live:
                box.state |= QStyle.StateFlag.State_Enabled
            w = option.widget
            (w.style() if w else QApplication.style()).drawPrimitive(
                QStyle.PrimitiveElement.PE_IndicatorItemViewItemCheck, box, p, w)
            x = r.left() + BOX.right() + 12
        value = index.data(VALUE)
        code = ed.spec.glyph(value)
        if code:
            dpr = p.device().devicePixelRatioF()
            pm = controls.glyph_pixmap(code, 16, ink, dpr, (22, 22))
            if pm is not None:
                p.drawPixmap(QRectF(x + 11 - pm.width() / dpr / 2, r.center().y() + 0.5 - pm.height() / dpr / 2,
                                    pm.width() / dpr, pm.height() / dpr), pm, QRectF(pm.rect()))
            x += 32
        p.setPen(QColor(ink))
        f = option.font
        p.setFont(f)
        right = r.right() - (34 if ed.spec.order and live else 10)
        text = p.fontMetrics().elidedText(ed.spec.label(value), Qt.TextElideMode.ElideMiddle, max(10, right - x))
        p.drawText(QRect(x, r.top(), right - x, r.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), text)
        if ed.spec.order and live:
            dpr = p.device().devicePixelRatioF()
            pm = controls.glyph_pixmap(G_GRIP, 12, K["s_dim"], dpr, (20, 20))
            if pm is not None:
                p.drawPixmap(QRectF(r.right() - 26 + 10 - pm.width() / dpr / 2, r.center().y() + 0.5 - pm.height() / dpr / 2,
                                    pm.width() / dpr, pm.height() / dpr), pm, QRectF(pm.rect()))
        p.restore()


class Rows(QListWidget):
    """The rows: a click on the box ticks, a drag moves the row under the pointer, keys as listed above."""
    ticked = pyqtSignal(int)          # row whose tick was clicked
    moved = pyqtSignal()              # a drag ended somewhere else than it began
    key = pyqtSignal(str)             # "space", "up", "down", "delete"

    def __init__(self, editor):
        super().__init__()
        self.ed = editor
        self.setObjectName("listedit")
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setUniformItemSizes(True)
        self._press = None            # (row at press, y at press, row now, moved?)

    def mousePressEvent(self, e):
        row = self.row(self.itemAt(e.position().toPoint())) if self.itemAt(e.position().toPoint()) else -1
        super().mousePressEvent(e)
        if e.button() == Qt.MouseButton.LeftButton and row >= 0 and self.ed.writable:
            r = self.visualItemRect(self.item(row))
            if self.ed.ticks and BOX.translated(r.topLeft()).adjusted(-4, -4, 4, 4).contains(e.position().toPoint()):
                self.ticked.emit(row)
                self._press = None
            else:
                self._press = [row, e.position().y(), row, False]

    def mouseMoveEvent(self, e):
        if self._press and e.buttons() & Qt.MouseButton.LeftButton and self.ed.spec.order:
            start, y0, now, _moved = self._press
            if abs(e.position().y() - y0) >= 6 or now != start:
                y = min(max(e.position().y(), 1), self.count() * ROW_H - 1 - self.verticalScrollBar().value())
                target = self.indexAt(QPointF(4, y).toPoint()).row()
                if target >= 0 and target != now:
                    it = self.takeItem(now)
                    self.insertItem(target, it)
                    self.setCurrentRow(target)
                    self._press[2], self._press[3] = target, True
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        press, self._press = self._press, None
        super().mouseReleaseEvent(e)
        if press and press[3]:
            self.moved.emit()

    def keyPressEvent(self, e):
        k, alt = e.key(), bool(e.modifiers() & Qt.KeyboardModifier.AltModifier)
        if k == Qt.Key.Key_Space:
            self.key.emit("space")
        elif alt and k == Qt.Key.Key_Up:
            self.key.emit("up")
        elif alt and k == Qt.Key.Key_Down:
            self.key.emit("down")
        elif k == Qt.Key.Key_Delete:
            self.key.emit("delete")
        else:
            super().keyPressEvent(e)


class ListEditor(QWidget):
    changed = pyqtSignal(bool)        # after a change was written (or refused) and the list read again

    def __init__(self, win, title, spec, key="", desc=""):
        super().__init__()
        self.win, self.spec, self.key = win, spec, key
        self.ticks = spec.known is not None
        self.writable = spec.set is not None and not spec.readonly
        self.current = []
        self.error = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 10)
        lay.setSpacing(5)
        self.title = QLabel(title)
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        if desc:
            lay.addWidget(self._line(__import__("appnames").plain(desc), "dim"))
        self.na = self._line("", "lock")
        self.na.hide()
        lay.addWidget(self.na)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.list = Rows(self)
        self.list.setItemDelegate(RowDelegate(self))
        self.list.setFixedWidth(LIST_W)
        self.list.installEventFilter(self)
        self.list.viewport().installEventFilter(self)
        row.addWidget(self.list, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(6)
        self.up, self.down = QPushButton("Move up"), QPushButton("Move down")
        self.remove = QPushButton("Remove")
        for b in (self.up, self.down, self.remove):
            b.setFixedWidth(130)
            col.addWidget(b)
        col.addStretch(1)
        row.addLayout(col)
        row.addStretch(1)
        lay.addLayout(row)
        self.empty = self._line(spec.empty, "dim")
        self.empty.hide()
        lay.addWidget(self.empty)
        add = QHBoxLayout()
        add.setSpacing(8)
        self.entry = QLineEdit()
        self.entry.setObjectName("textitem")
        self.entry.setFixedWidth(LIST_W - 96)
        self.entry.setPlaceholderText(spec.add_hint)
        self.add = QPushButton("Add")
        self.add.setFixedWidth(88)
        add.addWidget(self.entry)
        add.addWidget(self.add)
        add.addStretch(1)
        self.add_row = QWidget()
        self.add_row.setObjectName("pagebody")
        add.setContentsMargins(0, 2, 0, 0)
        self.add_row.setLayout(add)
        lay.addWidget(self.add_row)
        self.restore = QPushButton("Restore defaults")
        self.restore.setObjectName("link")
        self.restore.setCursor(Qt.CursorShape.PointingHandCursor)
        lay.addWidget(self.restore, 0, Qt.AlignmentFlag.AlignLeft)
        if spec.readonly:
            lay.addWidget(self._line("\U0001F512 Read-only: " + __import__("appnames").plain(spec.readonly), "lock"))
        if spec.stored:
            text = "Stored in: " + spec.stored
            if spec.reload and self.writable:
                text += "   ·   Applied by: " + spec.reload
            import tidy
            if getattr(spec, "compact", False) or not tidy.details():   # tidy rows: the detail only in the title's tooltip
                self.title.setToolTip(text.replace("   ·   ", "\n"))
                self.title.setProperty("technical", True)
            else:
                lay.addWidget(self._line(text, "stored"))
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        self.msg.hide()
        lay.addWidget(self.msg)
        self.up.setVisible(self.writable and spec.order)
        self.down.setVisible(self.writable and spec.order)
        self.remove.setVisible(self.writable and spec.free)
        self.add_row.setVisible(self.writable and spec.free and spec.add)
        self.restore.setVisible(self.writable and spec.defaults is not None)
        self.up.clicked.connect(lambda: self.move(-1))
        self.down.clicked.connect(lambda: self.move(1))
        self.remove.clicked.connect(self.remove_selected)
        self.add.clicked.connect(self.add_typed)
        self.entry.returnPressed.connect(self.add_typed)
        self.restore.clicked.connect(self.restore_defaults)
        self.list.ticked.connect(self.toggle)
        self.list.moved.connect(self.commit)
        self.list.key.connect(self._key)
        self.list.currentRowChanged.connect(lambda _r: self._buttons())
        self.reload()

    def _line(self, text, name):
        lab = QLabel(text)
        lab.setObjectName(name)
        lab.setWordWrap(True)
        controls.selectable(lab)
        return lab

    # ---- showing
    def reload(self, keep=None):
        """Read the list and show it. keep = the value whose row stays selected."""
        try:
            cur = self.spec.get()
            self.current, self.error = list(cur or []), None
        except store.Missing as e:
            self.current, self.error = [], str(e)
        except Exception as e:                       # a page must never take the window down
            self.current, self.error = [], "could not be read: %s" % e
        rows = [(v, True) for v in self.current]
        if self.ticks and self.error is None:
            have = {self.spec.ident(v) for v in self.current}
            rows += [(v, False) for v in self.spec.known() if self.spec.ident(v) not in have]
        self._fill(rows, keep)

    def _fill(self, rows, keep=None):
        at = self.list.currentRow()                   # a value that repeats (a separator) keeps its own row
        if keep is None and self.list.currentItem() is not None:
            keep = self.list.currentItem().data(VALUE)
        self.list.blockSignals(True)
        self.list.clear()
        for v, on in rows:
            it = QListWidgetItem()
            it.setData(VALUE, v)
            it.setData(ON, on)
            it.setData(Qt.ItemDataRole.AccessibleTextRole, self.spec.label(v))
            self.list.addItem(it)
        self.list.blockSignals(False)
        n = self.list.count()
        self.list.setFixedHeight(min(max(n, 1), MAX_ROWS) * ROW_H + 2)
        self.list.setVisible(n > 0 and self.error is None)
        self.empty.setVisible(n == 0 and self.error is None)
        self.na.setText("Not available: %s" % self.error if self.error else "")
        self.na.setVisible(self.error is not None)
        if keep is not None and 0 <= at < n and self.spec.ident(self.list.item(at).data(VALUE)) == self.spec.ident(keep):
            self.list.setCurrentRow(at)
        elif keep is not None:
            want = self.spec.ident(keep)
            for i in range(n):
                if self.spec.ident(self.list.item(i).data(VALUE)) == want:
                    self.list.setCurrentRow(i)
                    break
        self.list.setEnabled(self.writable and self.error is None)
        ok = self.writable and self.error is None       # a list that cannot be read offers nothing to press
        self.up.setVisible(ok and self.spec.order and n > 0)
        self.down.setVisible(ok and self.spec.order and n > 0)
        self.remove.setVisible(ok and self.spec.free and n > 0)
        self.add_row.setVisible(ok and self.spec.free and self.spec.add)
        self.restore.setVisible(ok and self.spec.defaults is not None)
        self._buttons()

    def _buttons(self):
        ok = self.writable and self.error is None
        r, n = self.list.currentRow(), self.list.count()
        self.up.setEnabled(ok and r > 0)
        self.down.setEnabled(ok and 0 <= r < n - 1)
        self.remove.setEnabled(ok and r >= 0)
        self.add.setEnabled(ok)
        self.entry.setEnabled(ok)
        d = self.spec.default_list() if self.spec.defaults is not None else None
        self.restore.setEnabled(ok and d is not None and self._idents(d) != self._idents(self.current))

    def _idents(self, values):
        return [self.spec.ident(v) for v in values]

    def rows(self):
        """[(value, ticked)] as shown."""
        return [(self.list.item(i).data(VALUE), bool(self.list.item(i).data(ON))) for i in range(self.list.count())]

    def values(self):
        """The list the rows stand for (the ticked ones, in order)."""
        return [v for v, on in self.rows() if on]

    def say(self, text, ok=False):
        self.msg.setObjectName("ok" if ok else "err")
        self.msg.setStyleSheet("")
        self.msg.style().unpolish(self.msg)
        self.msg.style().polish(self.msg)
        self.msg.setText(text)
        self.msg.setVisible(bool(text))

    # ---- changes
    def commit(self, new=None):
        """Write the whole list (default: what the rows show), read it again, say what happened."""
        if not self.writable or self.error is not None:
            return False
        new = self.values() if new is None else list(new)
        shown = self.rows()
        keep = self.list.currentItem().data(VALUE) if self.list.currentItem() is not None else None
        if self._idents(new) == self._idents(self.current):
            return True                               # e.g. a hidden row was moved: nothing to write
        err = note = None
        try:
            note = self.spec.set(new)
        except (model.SetError, store.Missing) as e:
            err = str(e)
        except Exception as e:
            err = "failed: %s" % e
        self.reload(keep)
        if err is None and self._idents(self.current) != self._idents(new):
            err = "The change did not stick (the list is as shown)."
        elif err is None and self.ticks and self._idents([v for v, on in shown if on]) == self._idents(self.current):
            self._fill(shown, keep)                   # keep the hidden rows where the user left them
        import tidy
        if getattr(self.spec, "compact", False) or not tidy.details():
            self.say(err or (note if isinstance(note, str) else ""), ok=err is None)
        else:
            self.say(err or (note if isinstance(note, str) and note else "Saved."), ok=err is None)
        self.changed.emit(err is None)
        if self.win is not None and hasattr(self.win, "changed"):
            self.win.changed.emit(self.key, err is None)
        return err is None

    def toggle(self, row=None):
        row = self.list.currentRow() if row is None else row
        if not (self.ticks and self.writable and 0 <= row < self.list.count()):
            return
        it = self.list.item(row)
        it.setData(ON, not it.data(ON))
        self.list.setCurrentRow(row)
        self.commit()

    def move(self, step):
        r = self.list.currentRow()
        t = r + step
        if not (self.writable and self.spec.order and 0 <= r and 0 <= t < self.list.count()):
            return
        it = self.list.takeItem(r)
        self.list.insertItem(t, it)
        self.list.setCurrentRow(t)
        self.commit()

    def remove_selected(self):
        r = self.list.currentRow()
        if not (self.writable and self.spec.free and r >= 0):
            return
        self.list.takeItem(r)
        if self.list.count():
            self.list.setCurrentRow(min(r, self.list.count() - 1))
        self.commit()

    def add_typed(self):
        text = self.entry.text().strip()
        if not (self.writable and self.spec.free and self.spec.add and text):
            return
        try:
            v = self.spec.make(text)
        except model.SetError as e:
            self.say(str(e))
            return
        if self.spec.ident(v) in self._idents(self.current) and not self.spec.repeats(v):
            self.say("Already in the list.")
            return
        if self.spec.limit is not None and len(self.current) >= self.spec.limit:
            self.say("The list holds at most %d entries: remove one first." % self.spec.limit)
            return
        if self.commit(self.current + [v]):
            self.entry.clear()
            self.reload(v)

    def restore_defaults(self):
        d = self.spec.default_list()
        if d is not None and self.writable:
            self.commit(d)
            self.reload()

    def _key(self, what):
        if what == "space":
            self.toggle()
        elif what == "up":
            self.move(-1)
        elif what == "down":
            self.move(1)
        elif what == "delete":
            self.remove_selected()

    def eventFilter(self, obj, e):
        # the wheel scrolls the page unless the list has the focus and something to scroll
        if e.type() == QEvent.Type.Wheel and not (self.list.hasFocus() and self.list.count() > MAX_ROWS):
            e.ignore()
            return True
        return False
