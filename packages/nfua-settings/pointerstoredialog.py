"""Mouse Properties > Pointers > "Get more pointers…": a small window over the public pointer-theme catalogue
(pointerstore.py). Search, sort, pages of 20 with previews; the chosen theme's author, licence ("Licence: not
stated" in yellow when it has none), downloads, size and date; Install (download, then the same checks as "Add from
file", pointerthemes.py) and "Open the page". Every request runs in a worker thread, only after a click (opening
the window counts as the first click); offline or a refusal is one plain line, the Pointers tab keeps working."""
import tempfile
import threading

from PyQt6.QtCore import QObject, QSize, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QIcon, QPixmap
from PyQt6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QPushButton, QVBoxLayout)

import look
import pointerstore

PREVIEW = 96


class _Bridge(QObject):
    done = pyqtSignal(str, object, object)          # what, result, error text


class StoreDialog(QDialog):
    """`install_path(path) -> [names]` installs a downloaded file (Mouse Properties' add_path)."""

    def __init__(self, parent=None, install_path=None):
        super().__init__(parent)
        self.setWindowTitle("Get more pointers")
        self.resize(720, 560)
        self.install_path = install_path
        self.items, self.total, self.number, self.busy = [], 0, 0, False
        self.bridge = _Bridge()
        self.bridge.done.connect(self._done)
        self._gen = 0
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search pointer themes")
        self.search.returnPressed.connect(lambda: self.load(0))
        self.sort = QComboBox()
        for v, t in pointerstore.SORTS:
            self.sort.addItem(t, v)
        self.sort.activated.connect(lambda _i: self.load(0))
        self.go = QPushButton("Search")
        self.go.clicked.connect(lambda: self.load(0))
        top.addWidget(self.search, 1)
        top.addWidget(self.sort)
        top.addWidget(self.go)
        lay.addLayout(top)
        self.list = QListWidget()
        self.list.setIconSize(QSize(PREVIEW, PREVIEW))
        self.list.setSpacing(2)
        self.list.currentRowChanged.connect(self._picked)
        lay.addWidget(self.list, 1)
        nav = QHBoxLayout()
        self.prev = QPushButton("Previous")
        self.prev.clicked.connect(lambda: self.load(self.number - 1))
        self.next = QPushButton("Next")
        self.next.clicked.connect(lambda: self.load(self.number + 1))
        self.where = QLabel("")
        self.where.setObjectName("dim")
        nav.addWidget(self.prev)
        nav.addWidget(self.next)
        nav.addWidget(self.where, 1)
        lay.addLayout(nav)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.info)
        row = QHBoxLayout()
        self.licence = QLabel("")
        self.open_page = QPushButton("Open the page")
        self.open_page.clicked.connect(self._open_page)
        self.install = QPushButton("Install")
        self.install.setDefault(True)
        self.install.clicked.connect(self._install)
        row.addWidget(self.licence, 1)
        row.addWidget(self.open_page)
        row.addWidget(self.install)
        lay.addLayout(row)
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        note = QLabel("Themes come from store.kde.org, made and shared by their authors. Nothing is sent but the "
                      "search; a theme is checked before it is installed.")
        note.setObjectName("dim")
        note.setWordWrap(True)
        lay.addWidget(note)
        self._picked(-1)

    # ---- background work
    def _run(self, what, fn):
        gen = self._gen

        def work():
            try:
                res, err = fn(), None
            except pointerstore.StoreError as e:
                res, err = None, str(e)
            except Exception as e:                    # never take the window down
                res, err = None, "failed: %s" % e
            try:
                self.bridge.done.emit(what, (gen, res), err)
            except RuntimeError:
                pass                                   # the window is gone
        threading.Thread(target=work, daemon=True).start()

    def _done(self, what, packed, err):
        gen, res = packed
        if what == "page":
            self.busy = False
            self._buttons()
            if gen != self._gen:
                return
            if err:
                self.say("%s%s. Themes from a file can still be added." % (err[:1].upper(), err[1:]), False)
                return
            self.items, self.total = res
            self._fill()
        elif what.startswith("preview:") and gen == self._gen:
            row = int(what.split(":", 1)[1])
            if res and 0 <= row < self.list.count():
                pm = QPixmap(res)
                if not pm.isNull():
                    self.list.item(row).setIcon(QIcon(pm.scaled(PREVIEW, PREVIEW, Qt.AspectRatioMode.KeepAspectRatio,
                                                                Qt.TransformationMode.SmoothTransformation)))
        elif what == "download":
            self.busy = False
            self._buttons()
            if err:
                self.say("Not installed: %s." % err, False)
                return
            path, tmp = res
            names = self.install_path(path) if self.install_path else []
            self.say("Installed %s. Choose it in the Scheme list, then Apply or OK." % ", ".join(names) if names else
                     "Not installed (see the Pointers tab for the reason).", bool(names))
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    # ---- pages
    def load(self, number=0):
        if number < 0 or self.busy:
            return
        self._gen += 1
        self.number, self.busy = number, True
        self.say("Loading…", True)
        self._buttons()
        search, sort = self.search.text(), self.sort.currentData()
        self._run("page", lambda: pointerstore.page(search, sort, number))

    def _fill(self):
        self.list.clear()
        for i, it in enumerate(self.items):
            li = QListWidgetItem("%s\nby %s · %s downloads · %s" % (it.name, it.author or "unknown", format(it.downloads, ","),
                                                                     it.size_text()))
            li.setSizeHint(QSize(0, PREVIEW + 8))
            self.list.addItem(li)
            if it.preview:
                self._run("preview:%d" % i, lambda u=it.preview: pointerstore.preview(u))
        pages = max(1, (self.total + pointerstore.PAGE_SIZE - 1) // pointerstore.PAGE_SIZE)
        self.where.setText("Page %d of %d · %s themes" % (self.number + 1, pages, format(self.total, ",")))
        self.say("" if self.items else "No pointer themes found.", True)
        if self.items:
            self.list.setCurrentRow(0)
        self._buttons()

    def _buttons(self):
        pages = max(1, (self.total + pointerstore.PAGE_SIZE - 1) // pointerstore.PAGE_SIZE)
        self.prev.setEnabled(not self.busy and self.number > 0)
        self.next.setEnabled(not self.busy and self.number + 1 < pages)
        it = self.current()
        self.install.setEnabled(not self.busy and it is not None and it.file() is not None)
        self.open_page.setEnabled(it is not None and it.page.startswith("https://"))

    def current(self):
        r = self.list.currentRow()
        return self.items[r] if 0 <= r < len(self.items) else None

    def _picked(self, _row):
        it = self.current()
        if it is None:
            self.info.setText("")
            self.licence.setText("")
        else:
            self.info.setText("%s\nby %s · %s downloads · %s · updated %s%s" % (
                it.name, it.author or "unknown", format(it.downloads, ","), it.size_text(), it.changed or "?",
                ("\n" + it.summary[:300]) if it.summary else ""))
            if it.licence:
                self.licence.setText("Licence: %s" % it.licence)
                look.styled(self.licence, "color:%(s_text)s;")
            else:
                self.licence.setText("Licence: not stated")
                look.styled(self.licence, "color:#e0b000;")      # yellow: the user decides
        self._buttons()

    def _open_page(self):
        it = self.current()
        if it and it.page.startswith("https://"):
            QDesktopServices.openUrl(QUrl(it.page))

    def _install(self):
        it = self.current()
        if it is None or self.busy:
            return
        self.busy = True
        self._buttons()
        self.say("Downloading %s (%s)…" % (it.name, it.size_text()), True)

        def fetch():
            tmp = tempfile.mkdtemp(prefix="nfua-pointers-dl-")
            return pointerstore.download(it, None, tmp), tmp
        self._run("download", fetch)

    def say(self, text, ok=True):
        self.msg.setObjectName("dim" if ok else "err")
        self.msg.setText(text)
        self.msg.setStyleSheet("")
        self.msg.style().unpolish(self.msg)
        self.msg.style().polish(self.msg)

    def showEvent(self, e):
        super().showEvent(e)
        if not self.items and not self.busy:
            self.load(0)
