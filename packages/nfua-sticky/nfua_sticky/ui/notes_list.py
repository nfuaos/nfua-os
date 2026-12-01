"""The notes list: every note (newest change first), search, open, delete, and the notes deleted
in the last 7 days (restore or delete for good)."""
import time

from PyQt6.QtCore import QRect, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMenu, QMessageBox, QPushButton, QStyle,
                             QStyledItemDelegate, QTabBar, QVBoxLayout, QWidget)

from nfua_common import config, fmt, paths
from nfua_common.qt import crisp, widgets
from nfua_common.qt import winstate as qws

from .. import DISPLAY_NAME, KEEP_DELETED_DAYS, SHORT, store
from . import look

ROLE = Qt.ItemDataRole.UserRole


def place_file():
    return paths.config_dir(SHORT, "list-window.json")


class NoteRow(QStyledItemDelegate):
    """A note in the list: a colour bar, the first line, the time and the start of the text."""

    def __init__(self, lk, parent=None):
        super().__init__(parent)
        self.lk = lk

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), self.lk.px(58))

    def paint(self, p, option, index):
        d = index.data(ROLE) or {}
        px = self.lk.px
        r = option.rect.adjusted(px(6), px(3), -px(6), -px(3))
        sel = bool(option.state & QStyle.StateFlag.State_Selected)
        hov = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.save()
        p.fillRect(r, QColor(look.C["card_sel"] if sel else look.C["card_hover"] if hov else look.C["card"]))
        strip = look.note_colours(d.get("colour", "yellow"))["strip"]
        bar = QRect(r.x(), r.y(), px(5), r.height())
        edge = look.swatch_edge(d.get("colour", "yellow"))
        if edge:                                 # light look: the pale colour alone vanishes on the card
            p.fillRect(bar, QColor(edge))
            bar = bar.adjusted(max(1, px(1)), max(1, px(1)), -max(1, px(1)), -max(1, px(1)))
        p.fillRect(bar, QColor(strip))
        tr = r.adjusted(px(14), px(6), -px(10), -px(6))
        f1 = self.lk.font(12, bold=True)
        f2 = self.lk.font(11)
        lh = int(round(crisp.line_height(f1)))
        title = store.title(d) or "(empty note)"
        when = fmt.datetime(d.get("deleted") or d.get("modified") or 0)
        ww = int(crisp.text_width(when, f2)) + px(8)
        crisp.draw_text(p, QRect(tr.x(), tr.y(), tr.width() - ww, lh), Qt.AlignmentFlag.AlignLeft,
                        crisp.elide(title, f1, 1.0, tr.width() - ww), QColor(look.C["text"]), f1)
        crisp.draw_text(p, QRect(tr.right() - ww, tr.y(), ww, lh), Qt.AlignmentFlag.AlignRight,
                        when, QColor(look.C["text_dim"]), f2)
        rest = " ".join(l.strip() for l in (d.get("text") or "").splitlines()[1:] if l.strip())
        if d.get("deleted"):
            left = KEEP_DELETED_DAYS - int((time.time() - d["deleted"]) // 86400)
            rest = ("kept %d more day%s" % (left, "" if left == 1 else "s")) + (" · " + rest if rest else "")
        if rest:
            crisp.draw_text(p, QRect(tr.x(), tr.y() + lh + px(2), tr.width(), lh), Qt.AlignmentFlag.AlignLeft,
                            crisp.elide(rest, f2, 1.0, tr.width()), QColor(look.C["text_dim"]), f2)
        p.restore()


class NotesList(QWidget):
    def __init__(self, shell):
        super().__init__(None, Qt.WindowType.Window)
        self.shell, self.lk = shell, shell.lk
        px = self.lk.px
        self.setObjectName("listRoot")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowTitle(DISPLAY_NAME)
        self.setWindowIcon(shell.icon)
        self.last_error = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(10), px(10), px(10), px(8))
        lay.setSpacing(px(8))

        top = QHBoxLayout()
        self.new_b = QPushButton("&New note")
        self.new_b.setObjectName("primary")
        self.new_b.clicked.connect(lambda: shell.new_note())
        top.addWidget(self.new_b)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search notes")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _t: self.fill())
        self.search_act = self.search.addAction(shell.slot_icon("sticky.search", px(16), look.C["text_dim"]),
                                                QLineEdit.ActionPosition.LeadingPosition)
        top.addWidget(self.search, 1)
        lay.addLayout(top)

        self.tabs = QTabBar()
        self.tabs.addTab("Notes")
        self.tabs.addTab("Recently deleted")
        self.tabs.setDrawBase(False)
        self.tabs.currentChanged.connect(lambda _i: self.fill())
        lay.addWidget(self.tabs)

        self.view = QListWidget()
        self.view.setObjectName("notes")
        self.view.setItemDelegate(NoteRow(self.lk, self.view))
        self.view.setMouseTracking(True)
        self.view.setUniformItemSizes(True)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.itemActivated.connect(self.activated)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self.menu)
        lay.addWidget(self.view, 1)

        self.foot = QLabel()
        self.foot.setObjectName("dim")
        lay.addWidget(self.foot)

        sc = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.view)
        sc.activated.connect(self.delete_selected)
        sc = QShortcut(QKeySequence("Ctrl+F"), self)
        sc.activated.connect(self.search.setFocus)
        sc = QShortcut(QKeySequence("Ctrl+N"), self)
        sc.activated.connect(lambda: shell.new_note())
        sc = QShortcut(QKeySequence("Escape"), self)
        sc.activated.connect(self.close)

        self.refresh_timer = QTimer(self, singleShot=True, interval=150)
        self.refresh_timer.timeout.connect(self.fill)
        self.notes, self.bad = [], []
        g = config.read(place_file()).get("geometry")
        qws.restore(self, g, default=(px(380), px(520)), maximize=False)
        self.paint_watch = widgets.PaintWatch(self)

    def restyle(self):
        """After a dark <-> light switch: the search glass again in the new dim text colour (it
        kept the old one: 2.4:1 on the new field) and the rows redrawn."""
        self.search_act.setIcon(self.shell.slot_icon("sticky.search", self.lk.px(16), look.C["text_dim"]))
        self.view.viewport().update()

    # ---- content -----------------------------------------------------------------------------
    def deleted_tab(self):
        return self.tabs.currentIndex() == 1

    def fill(self):
        self.notes, self.bad = self.shell.all_notes()
        want_deleted = self.deleted_tab()
        q = self.search.text()
        keep = {it.data(ROLE)["id"] for it in self.view.selectedItems()}
        self.view.clear()
        shown = 0
        for d in self.notes:
            if (d["deleted"] is not None) != want_deleted or not store.matches(d, q):
                continue
            it = QListWidgetItem()
            it.setData(ROLE, d)
            it.setToolTip(store.title(d, 200) or "(empty note)")
            self.view.addItem(it)
            if d["id"] in keep:
                it.setSelected(True)
            shown += 1
        total = sum(1 for d in self.notes if d["deleted"] is None)
        gone = len(self.notes) - total
        parts = ["%d note%s" % (total, "" if total == 1 else "s")]
        if gone:
            parts.append("%d recently deleted" % gone)
        if q.strip():
            parts.append("%d found" % shown)
        text = " · ".join(parts)
        if self.bad:
            text += " · %d file%s could not be read (left as they are)" % (len(self.bad), "" if len(self.bad) == 1 else "s")
        if want_deleted:
            text += " · deleted notes are kept %d days" % KEEP_DELETED_DAYS
        self.foot.setText(text)
        self.foot.setObjectName("warn" if self.bad else "dim")
        self.foot.setStyleSheet("")
        return shown

    def refresh(self):
        if self.isVisible():
            self.refresh_timer.start()

    def ids(self, items=None):
        return [it.data(ROLE)["id"] for it in (items if items is not None else self.view.selectedItems())]

    # ---- actions -------------------------------------------------------------------------------
    def activated(self, it):
        d = it.data(ROLE)
        if d["deleted"] is not None:
            self.shell.restore_notes([d["id"]])
        else:
            self.shell.open_note(d["id"])

    def menu(self, pos):
        it = self.view.itemAt(pos)
        if it is None:
            return
        if not it.isSelected():
            self.view.clearSelection()
            it.setSelected(True)
        m = QMenu(self)
        if self.deleted_tab():
            m.addAction("&Restore", lambda: self.shell.restore_notes(self.ids()))
            m.addAction("&Delete for good…", self.delete_selected)
        else:
            m.addAction("&Open note", lambda: [self.shell.open_note(i) for i in self.ids()])
            m.addAction("&Delete note", self.delete_selected)
        m.exec(self.view.viewport().mapToGlobal(pos))

    def delete_selected(self, ask=True):
        ids = self.ids()
        if not ids:
            return 0
        if self.deleted_tab():
            if ask:
                n = len(ids)
                r = QMessageBox.question(self, DISPLAY_NAME,
                                         "Delete %s for good? This cannot be undone." %
                                         ("this note" if n == 1 else "these %d notes" % n),
                                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                         QMessageBox.StandardButton.No)
                if r != QMessageBox.StandardButton.Yes:
                    return 0
            return self.shell.forget_notes(ids)
        return self.shell.delete_notes(ids)

    # ---- window ------------------------------------------------------------------------------
    def showEvent(self, e):
        super().showEvent(e)
        self.fill()

    def closeEvent(self, e):
        try:
            if not store.gate():
                config.merge_write(place_file(), {"geometry": qws.save(self)})
        except (OSError, ValueError):
            pass
        e.accept()
        QTimer.singleShot(0, self.shell.maybe_quit)

    def status(self):
        return {"visible": self.isVisible(), "tab": "deleted" if self.deleted_tab() else "notes",
                "rows": self.view.count(), "search": self.search.text(), "unreadable": len(self.bad)}
