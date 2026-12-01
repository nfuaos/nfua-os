"""The Change icon dialog (checks + preview + Save), the folder picker and the pack import preview."""
import os

from PyQt6.QtCore import QAbstractListModel, QModelIndex, QSize, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
                             QListView, QListWidget, QListWidgetItem, QPushButton, QScrollArea, QVBoxLayout,
                             QWidget)

from nfua_common import assets
from nfua_common.qt import assets as qassets

from .. import picture
from . import draw, look

LEVEL_TEXT = {"error": "Cannot be used", "warn": "Works, but", "ok": "Good"}
LEVEL_COLOUR = {"error": "err", "warn": "warn", "ok": "good"}
LEVEL_SYMBOL = {"error": "symbol.cancel", "warn": "symbol.warning", "ok": "symbol.check"}


def symbol_icon(level, dpr):
    from PyQt6.QtGui import QIcon
    try:
        pm = qassets.pixmap(assets.resolve(LEVEL_SYMBOL[level], 16), 16, colour=look.C[LEVEL_COLOUR[level]], ratio=dpr)
    except Exception:
        return QIcon()
    return QIcon(pm) if not pm.isNull() else QIcon()


def fit_to_screen(dlg, want):
    """X5: WANT (a QSize) but never larger than the work area of the dialog's screen (the parent's, else the
    primary one), so a 1366 x 768 screen shows the whole dialog; its content scrolls instead."""
    scr = (dlg.parentWidget().screen() if dlg.parentWidget() is not None else None) or QGuiApplication.primaryScreen()
    if scr is None:
        dlg.resize(want)
        return
    a = scr.availableGeometry()
    dlg.resize(min(want.width(), a.width() - 16), min(want.height(), a.height() - 40))


def fill_messages(lst, msgs, dpr):
    lst.clear()
    for level, text in msgs:
        it = QListWidgetItem(symbol_icon(level, dpr), text)
        it.setForeground(QColor(look.C["text"]))
        it.setData(Qt.ItemDataRole.UserRole, level)
        it.setToolTip(LEVEL_TEXT[level])
        lst.addItem(it)


class ChangeDialog(QDialog):
    """Use ICON for SLOT: every check, the icon NOW and the NEW one at every size (100 % and 200 %,
    on light and dark), Recolour, Save."""

    def __init__(self, slot, icon, parent=None, readonly=None):
        super().__init__(parent)
        self.slot, self.icon, self.readonly = slot, icon, readonly
        self.setWindowTitle("Change icon - %s" % slot.id)
        self.setObjectName("changeDialog")
        lay = QVBoxLayout(self)
        head = QLabel("<b>%s</b><br>%s" % (slot.id, slot.where))
        head.setWordWrap(True)
        lay.addWidget(head)
        self.what = QLabel()
        self.what.setObjectName("dim")
        self.what.setWordWrap(True)
        lay.addWidget(self.what)
        # the two previews show every size at 100 % and 200 % in true pixels: for an app icon up to 256 px that
        # is far taller and wider than a small screen (X5), so they scroll inside the dialog
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(QLabel("<b>Now</b>"))
        self.current = draw.Preview(box)                   # what the place draws today
        self.current.setObjectName("currentPreview")
        self.current.set_source(slot.sizes, lambda dev, s=slot: s.resolve(dev))
        bl.addWidget(self.current)
        bl.addWidget(QLabel("<b>New</b>"))
        self.preview = draw.Preview(box)
        self.preview.setObjectName("newPreview")
        bl.addWidget(self.preview)
        bl.addStretch(1)
        self.previews = QScrollArea()
        self.previews.setObjectName("previews")
        self.previews.setWidgetResizable(True)
        self.previews.setFrameShape(QFrame.Shape.NoFrame)
        self.previews.setWidget(box)
        lay.addWidget(self.previews, 2)
        self.tint = QCheckBox("&Recolour to the text colour (one-colour icon)")
        self.tint.setChecked(slot.tint)
        self.tint.toggled.connect(self.recheck)
        lay.addWidget(self.tint)
        self.messages = QListWidget()
        self.messages.setObjectName("messages")
        self.messages.setWordWrap(True)
        self.messages.setMinimumHeight(120)
        lay.addWidget(self.messages, 1)
        if readonly:
            note = QLabel(readonly)
            note.setObjectName("banner")
            note.setWordWrap(True)
            lay.addWidget(note)
        self.buttons = QDialogButtonBox()
        self.save_btn = self.buttons.addButton("&Save", QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        self.save_btn.setDefault(True)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.msgs = []
        self.recheck()
        want = box.sizeHint() + QSize(40, 0)
        fit_to_screen(self, QSize(max(560, want.width()), max(520, want.height() + self.messages.minimumHeight()
                                                              + 200)))

    def recheck(self):
        tint = self.tint.isChecked()
        self.msgs = picture.check(self.icon, self.slot.sizes, tint)
        files = self.icon.files()
        self.what.setText("%s<br>%d file%s: %s" % (
            os.path.join(self.icon.folder, self.icon.name), len(files), "" if len(files) == 1 else "s",
            ", ".join(sorted(set(os.path.basename(p) for _k, _z, p in files)))[:400]))
        fill_messages(self.messages, self.msgs, max(1.0, self.devicePixelRatioF()))
        self.preview.set_source(self.slot.sizes, lambda dev, t=tint: draw.icon_resolved(self.icon, dev, t))
        self.save_btn.setEnabled(picture.worst(self.msgs) != "error" and not self.readonly)

    def entry_tint(self):
        """The "tint" to save: None when it equals the slot's own."""
        t = self.tint.isChecked()
        return None if t == self.slot.tint else t


class IconsModel(QAbstractListModel):
    def __init__(self, icons, tint, parent=None):
        super().__init__(parent)
        self.all, self.icons, self.tint, self.cache = list(icons), list(icons), tint, {}

    def set_filter(self, text):
        self.beginResetModel()
        t = text.lower().strip()
        self.icons = [i for i in self.all if t in i.name.lower()] if t else list(self.all)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.icons)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        ic = self.icons[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return ic.name
        if role == Qt.ItemDataRole.DecorationRole:
            dpr = 2.0
            pm = self.cache.get(ic.name)
            if pm is None:
                try:
                    pm = qassets.pixmap(draw.icon_resolved(ic, int(32 * dpr), self.tint), 32,
                                        colour=look.C["text"], ratio=dpr)
                except Exception:
                    pm = None
                self.cache[ic.name] = pm
            return pm
        if role == Qt.ItemDataRole.ToolTipRole:
            return os.path.join(ic.folder, ic.name)
        return None


class FolderDialog(QDialog):
    """Every icon of a folder (a set or a plain folder): pick one."""

    def __init__(self, folder, slot, parent=None):
        super().__init__(parent)
        self.folder, self.slot = folder, slot
        self.setWindowTitle("Pick an icon - %s" % folder)
        lay = QVBoxLayout(self)
        self.icons = picture.icons_in(folder)
        info = QLabel("%d icons in %s. Double-click one to check it for <b>%s</b>." % (len(self.icons), folder, slot.id))
        info.setWordWrap(True)
        lay.addWidget(info)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find an icon by name")
        self.find.setClearButtonEnabled(True)
        lay.addWidget(self.find)
        self.view = QListView()
        self.view.setObjectName("folderIcons")
        self.view.setViewMode(QListView.ViewMode.IconMode)
        self.view.setResizeMode(QListView.ResizeMode.Adjust)
        self.view.setMovement(QListView.Movement.Static)
        self.view.setUniformItemSizes(True)
        self.view.setGridSize(QSize(104, 72))
        self.view.setIconSize(QSize(32, 32))
        self.view.setWordWrap(True)
        self.model = IconsModel(self.icons, slot.tint, self)
        self.view.setModel(self.model)
        self.view.doubleClicked.connect(lambda _i: self.accept())
        self.find.textChanged.connect(self.model.set_filter)
        lay.addWidget(self.view, 1)
        bb = QDialogButtonBox()
        self.ok = bb.addButton("&Check this icon", QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        if self.icons:
            self.view.setCurrentIndex(self.model.index(0))
        fit_to_screen(self, QSize(720, 560))

    def chosen(self):
        i = self.view.currentIndex()
        return self.model.icons[i.row()] if i.isValid() and i.row() < len(self.model.icons) else None


class ImportDialog(QDialog):
    """What a pack would set: one line per icon, warnings, Import."""

    def __init__(self, plan, parent=None, readonly=None):
        super().__init__(parent)
        self.plan = plan
        self.setWindowTitle("Import icon pack - %s" % plan.name)
        lay = QVBoxLayout(self)
        n_use = len(plan.usable())
        head = QLabel("<b>%s</b>%s<br>%d of %d icons can be used. Your current icons are backed up first: "
                      "Edit &gt; Undo puts them back." % (plan.name, (" by %s" % plan.data.get("author")) if plan.data.get("author") else "",
                                                          n_use, len(plan.rows)))
        head.setWordWrap(True)
        lay.addWidget(head)
        self.list = QListWidget()
        self.list.setObjectName("messages")
        self.list.setWordWrap(True)
        dpr = max(1.0, self.devicePixelRatioF())
        for r in plan.rows:
            lvl = r["level"] if r["known"] else "warn"
            text = r["slot"] + (": " + "; ".join(r["messages"]) if r["messages"] else ": fits")
            it = QListWidgetItem(symbol_icon(lvl, dpr), text)
            it.setData(Qt.ItemDataRole.UserRole, r["slot"])
            self.list.addItem(it)
        lay.addWidget(self.list, 1)
        if readonly:
            note = QLabel(readonly)
            note.setObjectName("banner")
            note.setWordWrap(True)
            lay.addWidget(note)
        bb = QDialogButtonBox()
        self.ok = bb.addButton("&Import %d icons" % n_use, QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        self.ok.setEnabled(n_use > 0 and not readonly)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        fit_to_screen(self, QSize(680, 520))


def ask_text(parent, title, label, text=""):
    d = QDialog(parent)
    d.setWindowTitle(title)
    lay = QVBoxLayout(d)
    lay.addWidget(QLabel(label))
    e = QLineEdit(text)
    lay.addWidget(e)
    row = QHBoxLayout()
    row.addStretch(1)
    ok, no = QPushButton("OK"), QPushButton("Cancel")
    ok.setDefault(True)
    ok.clicked.connect(d.accept)
    no.clicked.connect(d.reject)
    row.addWidget(ok)
    row.addWidget(no)
    lay.addLayout(row)
    return e.text().strip() if d.exec() == QDialog.DialogCode.Accepted else None
