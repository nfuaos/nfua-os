"""System > Storage: the widget. Read-only; all reading happens in a worker thread
(storage.collect), the page is refreshed while it is open. Clicking a volume opens it in the
Explorer. There are no write actions on this page."""

import os
import time

from PyQt6.QtCore import QRect, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

import controls
import look
import storage
import store
import wire  # noqa: F401  (finds nfua-common)
from nfua_common import fmt
from look import K

REFRESH_MS = 10000
C_BAR_BG, C_BAR, C_BAR_FULL = "s_bar_bg", "s_accent", "s_bad"          # roles of look.K

_last = {"data": None}       # shown at once when the page is opened again
_threads = set()             # keep running workers alive after their page is gone


class Reader(QThread):
    done = pyqtSignal(dict)

    def run(self):
        self.done.emit(storage.collect())


class UsageRow(QWidget):
    """One volume or share: name line, usage bar, used / free line. Click = open."""
    clicked = pyqtSignal(str)

    def __init__(self, title, sub, used, total, free, path, note=""):
        super().__init__()
        self.path, self.used, self.total = path, used, total
        self.frac = (used / total) if (total and used is not None) else None
        self.full = self.frac is not None and self.frac >= storage.NEARLY_FULL
        self._hover = False
        if path:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip("Open %s in File Explorer" % store.tilde(path))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 7, 8, 8)
        lay.setSpacing(3)
        self.title = QLabel(title)
        lay.addWidget(self.title)
        self.sub = QLabel(sub)
        self.sub.setObjectName("dim")
        lay.addWidget(self.sub)
        lay.addSpacing(14 if self.frac is not None else 0)       # room for the bar (painted)
        if self.frac is not None:
            text = "%s used   ·   %s free   ·   %s" % (storage.human(used), storage.human(free), storage.human(total))
        else:
            text = note or "Not mounted"
        self.usage = QLabel(text)
        self.usage.setObjectName("err" if self.full else "dim")
        lay.addWidget(self.usage)
        for w in (self.title, self.sub, self.usage):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            w.setStyleSheet(w.styleSheet() + "background:transparent;")

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if self.path and e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.path)

    def bar_rect(self):
        return QRect(8, self.usage.y() - 12, min(self.width() - 16, 420), 6)

    def paintEvent(self, _):
        p = QPainter(self)
        if self._hover and self.path:
            p.fillRect(self.rect(), QColor(K["s_card"]))
        if self.frac is not None:
            r = self.bar_rect()
            p.fillRect(r, QColor(K[C_BAR_BG]))
            p.fillRect(QRect(r.x(), r.y(), max(1, int(r.width() * min(1.0, self.frac))), r.height()),
                       QColor(K[C_BAR_FULL if self.full else C_BAR]))


def volume_title(v, letters):
    name = v["label"] or v["partlabel"] or "Volume"
    letter = letters.get("/" if "/" in v["mounts"] else v["label"])
    return "%s (%s:)" % (name, letter) if letter else name


class StorageWidget(QWidget):
    updated = pyqtSignal()            # after each reading is drawn (tests wait on it)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.rows = []
        self.data = None
        self.reader = None
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(0)
        self.status = QLabel("Reading the drives…")
        self.status.setObjectName("dim")
        self.lay.addWidget(self.status)
        self.body = None
        if _last["data"]:
            self.show_data(_last["data"])
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.read)
        self.timer.start(REFRESH_MS)
        QTimer.singleShot(0, self.read)

    # ---- reading (never in the GUI thread)
    def read(self):
        if self.reader is not None and self.reader.isRunning():
            return                                  # the last reading is still waiting on a timeout
        if not self.isVisible() and self.data is not None:
            return
        r = Reader()
        _threads.add(r)
        r.done.connect(self._got)
        r.finished.connect(lambda r=r: _threads.discard(r))
        self.reader = r
        r.start()

    def _got(self, data):
        _last["data"] = data
        self.show_data(data)

    # ---- drawing
    def _add(self, w, top=0):
        if top:
            self.blay.addSpacing(top)
        self.blay.addWidget(w)
        return w

    def _label(self, text, name=None, top=0, style=""):
        lab = QLabel(text)
        if name:
            lab.setObjectName(name)
        if style:
            look.styled(lab, style)
        lab.setWordWrap(True)
        controls.selectable(lab)
        return self._add(lab, top)

    def show_data(self, data):
        self.data = data
        if self.body is not None:
            self.body.setParent(None)
            self.body.deleteLater()
        self.body = QWidget()
        self.body.setObjectName("pagebody")
        self.blay = QVBoxLayout(self.body)
        self.blay.setContentsMargins(0, 0, 0, 0)
        self.blay.setSpacing(2)
        self.rows = []
        try:
            letters = store.json_get(store.app_config("nfua-explorer", "config.json"), "letters", {}) or {}
        except store.Missing:
            letters = {}
        if data.get("error"):
            self._label(data["error"], "err")
        self._label("Local drives", "header", 6)
        for d in data["drives"]:
            self._label(d["role"], None, 16, "font-size:17px; font-weight:600;")
            self._label("%s   ·   %s   ·   %s %s" % (d["model"], storage.human(d["size"]), d["interface"], d["kind"]), "dim")
            s = d.get("smart") or {}
            self._label(storage.health_text(s), "err" if (s.get("ok") is False) else "dim")
            if not d["volumes"]:
                self._label("No volumes with a file system", "dim")
            for v in d["volumes"]:
                sub = "%s   ·   %s" % (v["fstype"], store.tilde(v["mount"]) if v["mount"] else "not mounted")
                row = UsageRow(volume_title(v, letters), sub, v["used"], v["total"], v["free"], v["mount"],
                               note="Not mounted   ·   %s" % storage.human(v["size"]))
                row.clicked.connect(self.open_path)
                self.rows.append(self._add(row, 4))
        self._label("Network shares", "header", 26)
        if not data["shares"]:
            self._label("No network shares are listed in /etc/fstab.", "dim")
        for s in data["shares"]:
            ok = s["mounted"] and s["reachable"]
            row = UsageRow(s["name"], "%s   ·   %s   ·   %s" % (s["source"], store.tilde(s["mount"]),
                                                              "mounted" if s["mounted"] else "not mounted"),
                           s["used"] if ok else None, s["total"] if ok else None, s["free"],
                           s["mount"] if ok else "", note=s["note"])
            if s["mounted"] and not s["reachable"]:
                row.usage.setObjectName("err")
            row.clicked.connect(self.open_path)
            self.rows.append(self._add(row, 4))
        self._label("Backups", "header", 26)
        if not data["backups"]:
            self._label("No backups are listed.", "dim")
            self._label("Add yours under \"backups\" in %s." % store.tilde(storage.USER_FILE()), "stored")
        for b in data["backups"]:
            self._label(b["name"], None, 10)
            self._label("Last: %s" % b["when"], "err" if b.get("bad") else None, 0,
                        "" if b.get("bad") else "color:%(s_soft)s; font-size:14px;")
            if b.get("detail"):
                self._label(b["detail"], "dim")
            if b.get("where"):
                self._label("Read from: " + store.tilde(b["where"]), "stored")
        self._label("What uses the space", "header", 26)
        self._label("Measuring every folder of the system drive is slow, so it is not done here. "
                    "Click a volume above to look inside it with File Explorer.", "dim")
        self._label("Read-only page: drives by serial number and label (lsblk), health by sudo -n smartctl "
                    "(a sleeping disk is not woken), shares by /etc/fstab. Roles and backups: "
                    "%s." % store.tilde(storage.USER_FILE()), "stored", 18)
        self.lay.addWidget(self.body)
        self.status.setText("Updated %s   ·   refreshes every %d seconds while this page is open"
                            % (fmt.time(data["time"], long=True), REFRESH_MS // 1000))
        self.updated.emit()

    def open_path(self, path):
        script = store.project("nfua-explorer", "run.py")
        if os.path.isfile(script):
            store.spawn(["/usr/bin/python3", script, path])
        elif store.which("xdg-open"):
            store.spawn([store.which("xdg-open"), path])
