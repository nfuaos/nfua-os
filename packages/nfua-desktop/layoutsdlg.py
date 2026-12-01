"""Restore icon layout > More...: every saved layout (name or reason, date, screen size, icons) with a
small preview of the arrangement (dots on the screen's shape); Restore, Rename, Delete, Export...,
Import... (one .json file of names and places, no file contents; the shell's own file dialog)."""
import os
import time

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QInputDialog, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)

import snapshots


class Preview(QWidget):
    """The arrangement as dots on the screen's shape (its columns x rows)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.snap = None
        self.setMinimumSize(240, 150)

    def set_snapshot(self, snap):
        self.snap = snap
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = self.palette()
        p.fillRect(self.rect(), pal.window())
        s = self.snap
        if not s:
            p.end()
            return
        cols, rows = max(int(s.get("cols") or 1), 1), max(int(s.get("rows") or 1), 1)
        try:                                   # the screen's shape: its key "WxH@cwxch" in pixels
            cw, ch = (float(v) for v in s["screen"].split("@")[1].split("x"))
            aspect = (cols * cw) / max(rows * ch, 1)
        except (KeyError, IndexError, ValueError):
            aspect = cols / rows
        w, h = self.width() - 12, self.height() - 12
        if w / h > aspect:
            w = h * aspect
        else:
            h = w / aspect
        box = QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)
        p.setPen(QColor(128, 128, 128))
        p.setBrush(QColor(30, 60, 110))
        p.drawRect(box)
        r = max(1.5, min(box.width() / cols, box.height() / rows) * 0.28)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255))
        for gx, gy in s["pos"].values():
            x = box.x() + (gx + 0.5) * box.width() / cols
            y = box.y() + (gy + 0.5) * box.height() / rows
            p.drawEllipse(QRectF(x - r, y - r, 2 * r, 2 * r))
        p.end()


class LayoutsDialog(QDialog):
    def __init__(self, view, parent=None):
        super().__init__(parent)
        self.view = view
        self.setWindowTitle("Icon layouts")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.resize(720, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Saved icon layouts. Ones you saved yourself are kept; automatic ones are kept for a while."))
        row = QHBoxLayout()
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["Name", "Date", "Screen", "Icons"])
        self.list.setRootIsDecorated(False)
        self.list.setColumnWidth(0, 190)
        self.list.setColumnWidth(1, 120)
        self.list.setColumnWidth(2, 95)
        row.addWidget(self.list, 3)
        self.preview = Preview()
        row.addWidget(self.preview, 2)
        lay.addLayout(row, 1)
        btns = QHBoxLayout()
        self.restore = QPushButton("Restore")
        self.rename = QPushButton("Rename...")
        self.delete = QPushButton("Delete")
        self.export = QPushButton("Export...")
        self.imp = QPushButton("Import...")
        close = QPushButton("Close")
        for b in (self.restore, self.rename, self.delete, self.export, self.imp):
            btns.addWidget(b)
        btns.addStretch(1)
        btns.addWidget(close)
        lay.addLayout(btns)
        self.restore.clicked.connect(self._restore)
        self.rename.clicked.connect(self._rename)
        self.delete.clicked.connect(self._delete)
        self.export.clicked.connect(self._export)
        self.imp.clicked.connect(self._import)
        close.clicked.connect(self.close)
        self.list.currentItemChanged.connect(lambda cur, _old: self.preview.set_snapshot(self.snap_of(cur)))
        self.list.itemDoubleClicked.connect(lambda _it, _c: self._restore())
        self.fill()

    @staticmethod
    def snap_of(it):
        return it.data(0, Qt.ItemDataRole.UserRole) if it is not None else None

    def fill(self, select=None):
        self.list.clear()
        first = None
        for s in self.view.snapshots():
            screen = s.get("screen", "")
            it = QTreeWidgetItem([snapshots.title(s), time.strftime("%Y-%m-%d %H:%M", time.localtime(s.get("time", 0))),
                                  "%s x %s cells" % (s.get("cols", "?"), s.get("rows", "?")), str(s.get("count", len(s["pos"])))])
            it.setToolTip(2, screen)
            it.setData(0, Qt.ItemDataRole.UserRole, s)
            self.list.addTopLevelItem(it)
            if first is None or (select and s.get("file") == select):
                first = it
        if first is not None:
            self.list.setCurrentItem(first)
        self._buttons()

    def _buttons(self):
        on = self.list.currentItem() is not None
        for b in (self.restore, self.rename, self.delete, self.export):
            b.setEnabled(on)

    def current(self):
        return self.snap_of(self.list.currentItem())

    def _restore(self):
        s = self.current()
        if s:
            self.view.restore_snapshot(s)
            self.fill()

    def _rename(self):
        s = self.current()
        if not s:
            return
        name, ok = QInputDialog.getText(self, "Rename layout", "Name:", text=s.get("name") or snapshots.title(s))
        if ok:
            snapshots.rename(s, name)
            self.fill(select=s["file"])

    def _delete(self):
        s = self.current()
        if s:
            snapshots.delete(s)
            self.fill()

    def _export(self):
        s = self.current()
        if not s:
            return
        import core
        path = core.pick_folder(self, "Export icon layout to", os.path.expanduser("~"))
        if path:
            name = "icon-layout-%s.json" % time.strftime("%Y-%m-%d", time.localtime(s.get("time", 0)))
            snapshots.export(s, core.unique_path(path, name))

    def _import(self):
        import config as C
        import core
        path = core.pick_file(self, "Import icon layout", os.path.expanduser("~"), "Icon layouts (*.json)")
        if path:
            s = snapshots.import_file(C.CONFIG_DIR, path)
            if s is None:
                self.view.notify("That file is not an icon layout.")
            self.fill(select=s and s["file"])


_open = []


def show(view):
    if _open:
        _open[0].fill()
        _open[0].raise_()
        _open[0].activateWindow()
        return _open[0]
    d = LayoutsDialog(view)
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    d.destroyed.connect(lambda *_: _open.clear())
    _open.append(d)
    d.show()
    return d
