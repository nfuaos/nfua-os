"""The Import photos and videos window (PyQt6, model B: Qt's own scaling off, sizes x the
session scale).

Pages: Devices (choose a phone / camera / card) -> Looking (scan, Cancel) or Unlock (an iPhone
that is locked or does not trust this PC: it tries again by itself every few seconds) -> Review
(groups by date: tick, name, regroup, options, Import) -> Importing (progress, Cancel) -> Done.
Device reads, scans, imports and previews run on worker threads; the window never waits."""
import os
import queue
import signal
import threading
import time

from PyQt6.QtCore import QObject, QProcess, QProcessEnvironment, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QIcon, QImage, QImageReader, QPixmap
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QSlider, QDialog, QDialogButtonBox, QDoubleSpinBox,
                             QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget,
                             QListWidgetItem, QMainWindow, QMessageBox, QProgressBar, QPushButton, QScrollArea,
                             QStackedWidget, QTextEdit, QVBoxLayout, QWidget)

from nfua_common import assets, fmt, instance, scale, theme
from nfua_common.qt import accesskeys, leave, widgets
from nfua_common.qt import assets as qassets
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer

from .. import APP, CFG_APP, DISPLAY_NAME, devices, gioio, importer, listing, media, notify, plan as planmod, safety, \
    settings, state as statemod
from ..scan import Cancelled
from . import look

SOCK = instance.socket_path(APP)
HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
MANIFEST = os.path.join(HERE, "assets", "slots.json")
PAGES = ("devices", "scan", "locked", "review", "progress", "done")
RETRY_MS = 3000
ROLE_TINT = int(Qt.ItemDataRole.UserRole) + 7   # an item's kind while its icon is a tinted placeholder
THUMB = 96
SMALL = 1536 * 1024          # a photo on a phone this small is read whole for its preview
PATTERNS = ("YYYY-MM-DD Name", "YYYY/YYYY-MM-DD Name", "YYYY/MM/DD Name", "Name YYYY-MM-DD", "YYYY-MM Name")
_manifest = []


def slot_pixmap(slot, size, colour=None):
    try:
        if not _manifest:
            _manifest.append(assets.load(MANIFEST))
        m = _manifest[0]
        r = m.resolve(slot, size) if slot.startswith("import.") else assets.resolve(slot, size)
        return qassets.pixmap(r, size, colour=colour or look.C.get("text"))
    except Exception:
        return None


def app_icon():
    ic = QIcon()
    for s in (16, 24, 32, 48):
        pm = slot_pixmap("import.app", s, look.C.get("accent"))
        if pm is not None and not pm.isNull():
            ic.addPixmap(pm)
    return ic


_MNEMONIC = int(Qt.TextFlag.TextShowMnemonic) | int(Qt.TextFlag.TextHideMnemonic)


class KeyStyle(accesskeys.Style):
    """The library's access-key style, except where Qt asked for no access key at all: a label
    without a buddy (a device's name, a folder, a group's date, an error) shows its '&' as typed
    instead of hiding it. Library candidate: accesskeys.Style.drawItemText keeping text_flags as
    they are when they carry no mnemonic bit."""

    def drawItemText(self, painter, rect, text_flags, palette, enabled, text, *role):
        if not int(text_flags) & _MNEMONIC:
            from PyQt6.QtWidgets import QProxyStyle
            return QProxyStyle.drawItemText(self, painter, rect, text_flags, palette, enabled, text, *role)
        return super().drawItemText(painter, rect, text_flags, palette, enabled, text, *role)


def label(text="", name=None, wrap=False):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)        # a device's or a folder's name is never read as HTML
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def link(text, slot):
    b = QPushButton(text)
    b.setObjectName("link")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFlat(True)
    b.clicked.connect(slot)
    return b


def plural(n, one, many=None):
    return "%s %s" % (fmt.num(n), one if n == 1 else (many or one + "s"))


def short_home(p):
    h = settings.home()
    return "~" + p[len(h):] if p == h or p.startswith(h + os.sep) else p


class Worker(QObject):
    """A slow job off the window's thread; the answer comes back on the main thread."""
    done = pyqtSignal(object, object)
    note = pyqtSignal(object, object)

    def __init__(self, owner=None):
        super().__init__()
        self.threads = []
        self.owner = owner
        self.done.connect(self.deliver)
        self.note.connect(self.deliver)

    def deliver(self, cb, res):
        from PyQt6 import sip
        if self.owner is not None and sip.isdeleted(self.owner):
            return
        cb(res)

    def run(self, fn, cb):
        def go():
            try:
                res = fn()
            except Exception as e:      # the window never dies of a job
                res = {"error": "%s" % e, "exc": e}
            self.done.emit(cb, res)
        th = threading.Thread(target=go, daemon=True)
        self.threads = [x for x in self.threads if x.is_alive()] + [th]
        th.start()
        return th

    def tell(self, cb, value):
        """From a worker thread: call cb(value) on the main thread."""
        self.note.emit(cb, value)


class Thumbs(QObject):
    """Previews on one background thread: a local photo is read scaled; a photo on a phone gives
    the small picture inside its EXIF block (the first 256 KB only). Videos get the icon."""
    ready = pyqtSignal(int, str, QImage)

    def __init__(self):
        super().__init__()
        self.q = queue.Queue()
        self.gen = 0
        self.th = threading.Thread(target=self.loop, daemon=True)
        self.th.start()

    def clear(self):
        self.gen += 1

    def want(self, key, f, dev):
        self.q.put((self.gen, key, f, dev))

    def stop(self):
        self.gen += 1
        self.q.put(None)

    def loop(self):
        while True:
            job = self.q.get()
            if job is None:
                return
            gen, key, f, dev = job
            if gen != self.gen:
                continue
            img = self.load(f, dev)
            if img is not None and not img.isNull() and gen == self.gen:
                self.ready.emit(gen, key, img)

    @staticmethod
    def load(f, dev):
        size = QSize(THUMB * 2, THUMB * 2)
        try:
            if f.get("path"):
                r = QImageReader(f["path"])
                r.setAutoTransform(True)
                s = r.size()
                if s.isValid() and s.width() > 0:
                    r.setScaledSize(s.scaled(size, Qt.AspectRatioMode.KeepAspectRatio))
                img = r.read()
                if not img.isNull():
                    return img
                with open(f["path"], "rb") as fh:
                    head = fh.read(256 * 1024)
            elif 0 < (f.get("size") or 0) <= SMALL:
                img = QImage.fromData(gioio.read(f["uri"]))   # small enough: the whole picture
                if not img.isNull():
                    return img.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation)
                return None
            else:
                head = gioio.head(f["uri"], 256 * 1024)
            t = media.exif_thumb(head)
            if t:
                img = QImage.fromData(t)
                if not img.isNull():
                    return img.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation)
        except Exception:
            return None
        return None


GAPS = (0.5, 1, 2, 3, 4, 6, 8, 12, 24, 48, 72, 168, 0)


def gap_text(v):
    if not v:
        return "one group per day"
    if v < 1:
        return "new group after %s minutes" % fmt.num(int(v * 60))
    if v >= 48 and v % 24 == 0:
        return "new group after %s days" % fmt.num(int(v // 24))
    return "new group after %s" % plural(v if v != int(v) else int(v), "hour")


class GapSlider(QSlider):
    """The group gap as steps (30 minutes ... a week, then 'per day'); value() in hours.
    A value set from code (the options' "New group after", --set gap_hours, the saved setting)
    is kept exactly: the handle only shows the nearest step, and value() stays that exact value
    until the user moves the handle (then it is the step's value). So 5 hours stays 5, never
    the 4 or 6 of the nearest step."""
    hoursChanged = pyqtSignal(float)

    def __init__(self, lk):
        super().__init__(Qt.Orientation.Horizontal)
        self.setRange(0, len(GAPS) - 1)
        self.setPageStep(1)
        self.setFixedWidth(lk.px(180))
        self.setAccessibleName("Adjust groups")
        self._exact = None              # hours set from code, None once the user moved the handle
        self._placing = False
        self.valueChanged.connect(self._moved)

    @staticmethod
    def step_for(hours):
        h = float(hours or 0)
        if h == 0:
            return len(GAPS) - 1
        return min(range(len(GAPS) - 1), key=lambda k: abs(GAPS[k] - h))

    def _moved(self, i):
        if self._placing:
            return
        self._exact = None
        self.hoursChanged.emit(float(GAPS[i]))

    def value(self):
        if self._exact is not None:
            return self._exact
        return float(GAPS[super().value()])

    def setValue(self, hours):
        h = float(hours or 0)
        was = self.value()
        self._placing = True
        try:
            super().setValue(self.step_for(h))
        finally:
            self._placing = False
        self._exact = h
        if h != was:
            self.hoursChanged.emit(h)


class GroupBox(QFrame):
    """One date group: tick box, dates and counts, a name, the folder it goes to, previews."""

    def __init__(self, win, g):
        super().__init__()
        self.setObjectName("group")
        self.win, self.g = win, g
        lk = win.lk
        lay = QVBoxLayout(self)
        lay.setContentsMargins(lk.px(10), lk.px(8), lk.px(10), lk.px(8))
        lay.setSpacing(lk.px(6))
        top = QHBoxLayout()
        self.tick = QCheckBox()
        self.tick.setTristate(True)
        self.tick.clicked.connect(self.ticked)
        top.addWidget(self.tick)
        self.title = label(name="h2")
        top.addWidget(self.title)
        top.addStretch(1)
        self.counts = label(name="dim")
        top.addWidget(self.counts)
        lay.addLayout(top)
        row = QHBoxLayout()
        self.name = QLineEdit(g.get("name", ""))
        self.name.setPlaceholderText("Enter a name")
        self.name.setAccessibleName("Group name")
        self.name.setMaximumWidth(lk.px(320))
        self.name.textChanged.connect(self.renamed)
        row.addWidget(self.name)
        self.folder = label(name="dim")
        row.addWidget(self.folder, 1)
        lay.addLayout(row)
        self.list = QListWidget()
        self.list.setObjectName("thumbs")
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setFlow(QListView.Flow.LeftToRight)
        self.list.setWrapping(False)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setIconSize(QSize(lk.px(THUMB), lk.px(THUMB)))
        self.list.setGridSize(QSize(lk.px(THUMB + 28), lk.px(THUMB + 26)))
        self.list.setWordWrap(False)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.list.setFixedHeight(lk.px(THUMB + 26) + lk.px(8))
        self.list.setHorizontalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.items = {}
        for b in g["bundles"]:
            it = QListWidgetItem(self.caption(b))
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
            it.setCheckState(Qt.CheckState.Checked if b.get("selected") else Qt.CheckState.Unchecked)
            it.setIcon(win.kind_icon(b["kind"]))
            it.setData(ROLE_TINT, b["kind"])        # a tinted placeholder until the real preview comes
            tip = "\n".join(f["rel"] for f in b["files"])
            tip += "\n%s · %s" % (fmt.datetime(b["time"]), fmt.size(b["size"]))
            if not b["new"]:
                tip += "\nImported before"
            it.setToolTip(tip)
            it.setData(Qt.ItemDataRole.UserRole, b["key"])
            self.list.addItem(it)
            self.items[b["key"]] = (it, b)
        self.list.itemChanged.connect(self.item_changed)
        lay.addWidget(self.list)
        self.refresh()

    @staticmethod
    def caption(b):
        n = b["main"]["name"]
        extra = []
        if b["live"]:
            extra.append("Live")
        elif len(b["files"]) > 1:
            extra.append("+%d" % (len(b["files"]) - 1))
        if not b["new"]:
            extra.append("old")
        return n if not extra else "%s · %s" % (" · ".join(extra), n)

    def item_changed(self, it):
        key = it.data(Qt.ItemDataRole.UserRole)
        if key in self.items and self.win.plan is not None:
            on = it.checkState() == Qt.CheckState.Checked
            if on == bool(self.items[key][1].get("selected")):
                return                          # a preview arrived, not a tick
            self.items[key][1]["selected"] = on
            self.refresh(items=False)
            self.win.update_totals()

    def ticked(self):
        on = self.tick.checkState() != Qt.CheckState.Unchecked
        self.set_all(on)

    def set_all(self, on, only_new=False):
        self.list.blockSignals(True)
        for it, b in self.items.values():
            v = bool(on and (b["new"] or not only_new))
            b["selected"] = v
            it.setCheckState(Qt.CheckState.Checked if v else Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self.refresh(items=False)
        self.win.update_totals()

    def renamed(self, text):
        self.g["name"] = text
        self.refresh(items=False)

    def refresh(self, items=True):
        if self.win.plan is None:
            return
        g, bs = self.g, self.g["bundles"]
        sel = sum(1 for b in bs if b.get("selected"))
        self.tick.blockSignals(True)
        self.tick.setCheckState(Qt.CheckState.Checked if sel == len(bs) else
                                Qt.CheckState.Unchecked if sel == 0 else Qt.CheckState.PartiallyChecked)
        self.tick.blockSignals(False)
        a, z = g["start"], g["end"]
        if time.localtime(a)[:3] == time.localtime(z)[:3]:
            when = "%s, %s – %s" % (fmt.date(a, long=True), fmt.time(a), fmt.time(z)) if z - a >= 60 else \
                "%s, %s" % (fmt.date(a, long=True), fmt.time(a))
        else:
            when = "%s – %s" % (fmt.date(a), fmt.date(z))
        self.title.setText(when)
        photos = sum(1 for b in bs if b["kind"] == "photo")
        videos = len(bs) - photos
        parts = []
        if photos:
            parts.append(plural(photos, "photo"))
        if videos:
            parts.append(plural(videos, "video"))
        new = sum(1 for b in bs if b["new"])
        self.counts.setText("%s · %s new · %s selected · %s" % (", ".join(parts), fmt.num(new), fmt.num(sel),
                                                                fmt.size(sum(b["size"] for b in bs))))
        tg = planmod.targets(g, self.win.s, self.win.plan["dest"])
        kinds = {b["kind"] for b in bs}
        dests = [short_home(tg[k]) for k in ("photo", "video") if k in kinds]
        self.folder.setText("→ " + "   ".join(dests))


class OptionsDialog(QDialog):
    """Where photos and videos go, the folder pattern, grouping and delete-after."""

    def __init__(self, win):
        super().__init__(win)
        self.setWindowTitle("Import options")
        self.win = win
        s = win.s
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.pic = QLineEdit(s.get("pictures") or "")
        self.pic.setPlaceholderText(short_home(settings.user_dir("PICTURES")))
        self.vid = QLineEdit(s.get("videos") or "")
        self.vid.setPlaceholderText(short_home(settings.user_dir("VIDEOS")))
        self.field_labels = {}
        for edit, title, text in ((self.pic, "Photos", "Import &photos to:"), (self.vid, "Videos", "Import &videos to:")):
            row = QHBoxLayout()
            row.addWidget(edit, 1)
            b = QPushButton("Browse...")
            b.clicked.connect(lambda _c=False, e=edit, t=title: self.browse(e, t))
            row.addWidget(b)
            lab = QLabel(text)                  # a row of a field + Browse: Qt sets no buddy by itself
            lab.setBuddy(edit)
            self.field_labels[title] = lab
            form.addRow(lab, row)
        self.pattern = QComboBox()
        self.pattern.setEditable(True)
        self.pattern.addItems(PATTERNS)
        self.pattern.setCurrentText(s.get("pattern") or settings.DEFAULT_PATTERN)
        self.pattern.currentTextChanged.connect(self.preview)
        form.addRow("&Folder name:", self.pattern)
        self.example = label(name="dim")
        form.addRow("", self.example)
        self.gap = QDoubleSpinBox()
        self.gap.setRange(0, 720)
        self.gap.setDecimals(1)
        self.gap.setSingleStep(0.5)
        self.gap.setSuffix(" hours")
        self.gap.setSpecialValueText("one group per day")
        self.gap.setValue(float(s.get("gap_hours", 4)))
        self.gap.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        form.addRow("New &group after:", self.gap)
        lay.addLayout(form)
        self.delete = QCheckBox("&Delete from device after importing")
        self.delete.setChecked(bool(s.get("delete_after")))
        lay.addWidget(self.delete)
        lay.addWidget(label("Only items whose copy on this PC was read back and checked are deleted. "
                            "Deleted items cannot be brought back on the device.", name="warn", wrap=True))
        self.err = label(name="warn", wrap=True)
        lay.addWidget(self.err)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        for b in bb.buttons():
            b.setIcon(QIcon())
        bb.accepted.connect(self.check)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.setMinimumWidth(win.lk.px(520))
        m = win.lk.px(14)
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(win.lk.px(8))
        self.preview()

    def browse(self, edit, title):
        try:
            from nfua_common.qt import filedialog
            start = edit.text().strip() or edit.placeholderText()
            if start.startswith("~"):
                start = settings.home() + start[1:]
            # filedialog.folder returns the chosen folder as a str, "" when cancelled
            p = filedialog.folder(self, "Choose where to import %s" % title.lower(), folder=start)
        except Exception as e:              # no dialog at all: say so, keep the field as it is
            self.err.setText("The folder picker could not open: %s" % e)
            return
        if isinstance(p, str) and p:
            edit.setText(p)

    def preview(self, *_a):
        try:
            pat = settings._pattern(self.pattern.currentText())
            self.example.setText("Example: " + planmod.folder_name(pat, time.time(), "Holiday"))
        except ValueError as e:
            self.example.setText(str(e))

    def check(self):
        vals = {"pictures": self.pic.text().strip(), "videos": self.vid.text().strip(),
                "pattern": self.pattern.currentText().strip(), "gap_hours": self.gap.value(),
                "delete_after": self.delete.isChecked()}
        if vals["gap_hours"] == int(vals["gap_hours"]):
            vals["gap_hours"] = int(vals["gap_hours"])
        try:
            from nfua_common import cli
            for k, v in vals.items():
                cli.parse(settings.KEYS, k, v)
        except Exception as e:
            self.err.setText(str(e))
            return
        if vals["delete_after"] and not self.win.s.get("delete_after"):
            if not self.win.ask_delete():
                return
        self.values = vals
        self.accept()


class Main(QMainWindow):
    def __init__(self, lk):
        super().__init__()
        self.lk = lk
        self.setWindowTitle(DISPLAY_NAME)
        self.worker = Worker(self)
        self.thumbs = Thumbs()
        self.thumbs.ready.connect(self.thumb_ready)
        self.paint_watch = widgets.PaintWatch(self)
        self.s = settings.load()
        self.dev = None
        self.plan = None
        self.devs = []
        self.scan_cancel = threading.Event()
        self.import_cancel = threading.Event()
        self.busy = None                   # "scan" | "import" | None
        self.last_result = None
        self.message = ""
        self.leaving = False
        self.monitor = None
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self.retry_locked)
        self.poll = QTimer(self)
        self.poll.setInterval(RETRY_MS)
        self.poll.timeout.connect(self.refresh_devices)
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(400)
        self.debounce.timeout.connect(self.refresh_devices)
        self.boxes = []
        self.marks = {}
        self.thumb_count = 0
        self.build_ui()
        self.go("devices")

    # ---- building ----
    def page(self, name):
        w = QWidget()
        w.setObjectName("page")
        lay = QVBoxLayout(w)
        m = self.lk.px(18)
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(self.lk.px(10))
        self.pages[name] = w
        self.stack.addWidget(w)
        return lay

    def build_ui(self):
        px = self.lk.px
        central = QWidget()
        central.setObjectName("central")
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.banner = label(name="banner", wrap=True)
        self.banner.setVisible(False)
        outer.addWidget(self.banner)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self.pages = {}

        lay = self.page("devices")
        lay.addWidget(label("Import photos and videos", "h1"))
        lay.addWidget(label("Choose the phone, camera or memory card to import from.", wrap=True))
        self.dev_list = QListWidget()
        self.dev_list.setObjectName("devices")
        self.dev_list.setIconSize(QSize(px(32), px(32)))
        self.dev_list.itemActivated.connect(self.device_chosen)
        lay.addWidget(self.dev_list, 1)
        self.dev_hint = label("No phone, camera or memory card with photos is connected. Connect one with its "
                              "cable. On a phone choose \"File transfer\" in its USB notification, or unlock it "
                              "and tap Trust when it asks about this computer.", "dim", wrap=True)
        lay.addWidget(self.dev_hint)
        row = QHBoxLayout()
        self.dev_err = label(name="warn", wrap=True)
        row.addWidget(self.dev_err, 1)
        b = QPushButton("&Refresh")
        b.clicked.connect(self.refresh_devices)
        row.addWidget(b)
        self.b_open = QPushButton("&Import from this device")
        self.b_open.setDefault(True)
        self.b_open.clicked.connect(lambda: self.device_chosen(self.dev_list.currentItem()))
        row.addWidget(self.b_open)
        lay.addLayout(row)

        lay = self.page("scan")
        self.scan_head = label("", "h1", wrap=True)
        lay.addWidget(self.scan_head)
        self.scan_text = label("Looking for photos and videos...", wrap=True)
        lay.addWidget(self.scan_text)
        self.scan_bar = QProgressBar()
        self.scan_bar.setRange(0, 0)
        lay.addWidget(self.scan_bar)
        lay.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        b = QPushButton("&Cancel")
        b.clicked.connect(self.cancel_scan)
        row.addWidget(b)
        lay.addLayout(row)

        lay = self.page("locked")
        row = QHBoxLayout()
        self.lock_icon = QLabel()
        row.addWidget(self.lock_icon, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.addWidget(label(devices.LOCKED_TEXT, "h1", wrap=True))
        col.addWidget(label(devices.LOCKED_MORE, wrap=True))
        self.lock_state = label("", "dim", wrap=True)
        col.addWidget(self.lock_state)
        row.addLayout(col, 1)
        lay.addLayout(row)
        lay.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        b = QPushButton("&Try again")
        b.clicked.connect(self.retry_locked)
        row.addWidget(b)
        b = QPushButton("&Back")
        b.clicked.connect(self.back_to_devices)
        row.addWidget(b)
        lay.addLayout(row)

        lay = self.page("review")
        self.rev_head = label("", "h1", wrap=True)
        lay.addWidget(self.rev_head)
        self.rev_sub = label("", "dim", wrap=True)
        lay.addWidget(self.rev_sub)
        row = QHBoxLayout()
        row.addWidget(label("Select:"))
        row.addWidget(link("All &new", lambda: self.select("new")))
        row.addWidget(link("&All", lambda: self.select("all")))
        row.addWidget(link("N&one", lambda: self.select("none")))
        row.addStretch(1)
        row.addWidget(label("Adjust groups:"))
        self.gap = GapSlider(self.lk)
        self.gap.setValue(float(self.s.get("gap_hours", 4)))
        self.gap.hoursChanged.connect(self.regroup_later)
        self.gap_text = label("", "dim")
        self.gap.hoursChanged.connect(lambda v: self.gap_text.setText(gap_text(v)))
        self.gap_text.setText(gap_text(self.gap.value()))
        self.regroup_timer = QTimer(self)
        self.regroup_timer.setSingleShot(True)
        self.regroup_timer.setInterval(350)
        self.regroup_timer.timeout.connect(self.regroup)
        row.addWidget(self.gap)
        row.addWidget(self.gap_text)
        lay.addLayout(row)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("groups")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.inner = QWidget()
        self.inner.setObjectName("groupsInner")
        self.inner_lay = QVBoxLayout(self.inner)
        self.inner_lay.setContentsMargins(0, 0, 0, 0)
        self.inner_lay.setSpacing(px(10))
        self.scroll.setWidget(self.inner)
        lay.addWidget(self.scroll, 1)
        bottom = QFrame()
        bottom.setObjectName("bottom")
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(0, px(8), 0, 0)
        col = QVBoxLayout()
        self.dest_text = label("", "dim", wrap=True)
        col.addWidget(self.dest_text)
        self.del_text = label("Items will be deleted from the device after their copy is checked.", "warn")
        col.addWidget(self.del_text)
        bl.addLayout(col, 1)
        b = QPushButton("&More options...")
        b.clicked.connect(self.options)
        bl.addWidget(b)
        self.b_import = QPushButton("&Import")
        self.b_import.setDefault(True)
        self.b_import.clicked.connect(self.start_import)
        bl.addWidget(self.b_import)
        b = QPushButton("&Back")
        b.clicked.connect(self.back_to_devices)
        bl.addWidget(b)
        lay.addWidget(bottom)

        lay = self.page("progress")
        self.prog_head = label("Importing...", "h1", wrap=True)
        lay.addWidget(self.prog_head)
        self.prog_text = label("", wrap=True)
        lay.addWidget(self.prog_text)
        self.prog_bar = QProgressBar()
        self.prog_bar.setRange(0, 1000)
        lay.addWidget(self.prog_bar)
        self.prog_file = label("", "dim", wrap=True)
        lay.addWidget(self.prog_file)
        lay.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.b_stop = QPushButton("&Cancel")
        self.b_stop.clicked.connect(self.cancel_import)
        row.addWidget(self.b_stop)
        lay.addLayout(row)

        lay = self.page("done")
        row = QHBoxLayout()
        self.done_icon = QLabel()
        row.addWidget(self.done_icon, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        self.done_head = label("", "h1", wrap=True)
        col.addWidget(self.done_head)
        self.done_text = label("", wrap=True)
        col.addWidget(self.done_text)
        row.addLayout(col, 1)
        lay.addLayout(row)
        self.errors = QTextEdit()
        self.errors.setObjectName("errors")
        self.errors.setReadOnly(True)
        lay.addWidget(self.errors, 1)
        self.done_space = QWidget()
        lay.addWidget(self.done_space, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.b_folder = QPushButton("&Open folder")
        self.b_folder.clicked.connect(self.open_folder)
        row.addWidget(self.b_folder)
        b = QPushButton("Import &more")
        b.clicked.connect(self.back_to_devices)
        row.addWidget(b)
        b = QPushButton("&Close")
        b.clicked.connect(self.close)
        row.addWidget(b)
        lay.addLayout(row)
        self.show_gate()

    def set_mark(self, lab, slot, colour):
        """A page's big tinted picture (done, locked), kept so a theme switch can tint it again."""
        self.marks[lab] = (slot, colour)
        pm = slot_pixmap(slot, self.lk.px(48), look.C.get(colour))
        if pm is not None:
            lab.setPixmap(pm)

    def retint(self):
        """A live Dark <-> Light switch: every picture tinted from the old mode's colours is drawn
        again (device icons, previews still waiting for their photo, the done / locked marks)."""
        for i in range(self.dev_list.count()):
            it = self.dev_list.item(i)
            if it.data(ROLE_TINT):
                it.setIcon(self.kind_icon(it.data(ROLE_TINT), self.lk.px(32)))
        for box in self.boxes:
            box.list.blockSignals(True)
            for it, _b in box.items.values():
                if it.data(ROLE_TINT):
                    it.setIcon(self.kind_icon(it.data(ROLE_TINT)))
            box.list.blockSignals(False)
        for lab, (slot, colour) in list(self.marks.items()):
            self.set_mark(lab, slot, colour)

    def kind_icon(self, kind, size=None):
        size = size or self.lk.px(THUMB)
        slot = {"photo": "import.photo", "video": "import.video"}.get(kind, "import." + kind)
        pm = slot_pixmap(slot, size, look.C.get("text_dim"))
        return QIcon(pm) if pm is not None else QIcon()

    def show_gate(self):
        why = safety.gate()
        self.banner.setText(why or "")
        self.banner.setVisible(bool(why))

    # ---- pages ----
    def go(self, name):
        self.stack.setCurrentWidget(self.pages[name])
        if name == "devices":
            self.start_monitor()
        else:
            self.poll.stop()

    def current_page(self):
        w = self.stack.currentWidget()
        return next((k for k, v in self.pages.items() if v is w), "")

    # ---- devices ----
    def start_monitor(self):
        """Device changes from `gio mount -o` (no polling); a 3 s look while this page shows when
        the monitor cannot run."""
        if self.monitor is not None and self.monitor.state() != QProcess.ProcessState.NotRunning:
            return
        try:
            cmd = gioio.command()
        except Exception:
            cmd = None
        if not cmd:
            self.poll.start()
            return
        p = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        p.setProcessEnvironment(env)
        p.readyReadStandardOutput.connect(lambda: (p.readAllStandardOutput(), self.debounce.start()))
        started = time.monotonic()

        def ended(*_a):
            from PyQt6 import sip
            if self.leaving or sip.isdeleted(self) or sip.isdeleted(self.stack):
                return
            if time.monotonic() - started < 5 and self.current_page() == "devices":
                self.poll.start()          # no live monitor: look every few seconds on this page
        p.finished.connect(ended)
        p.start(cmd, ["mount", "-o"])
        self.monitor = p

    def refresh_devices(self):
        if self.busy:
            return
        self.worker.run(devices.discover, self.got_devices)

    def got_devices(self, res):
        if isinstance(res, dict) and res.get("error"):
            self.devs = []
            self.dev_err.setText(res["error"])
        else:
            self.devs = res
            self.dev_err.setText("")
        st = statemod.State()
        cur = self.dev_list.currentItem().data(Qt.ItemDataRole.UserRole) if self.dev_list.currentItem() else None
        self.dev_list.clear()
        for d in self.devs:
            last = st.last_import(d["id"])
            sub = devices.KIND_TEXT[d["kind"]] + (" · last import %s" % fmt.datetime(last) if last else
                                                  " · not imported from yet")
            it = QListWidgetItem("%s\n%s" % (d["name"], sub))
            it.setIcon(self.kind_icon(d["kind"], self.lk.px(32)))
            it.setData(Qt.ItemDataRole.UserRole, d["id"])
            it.setData(ROLE_TINT, d["kind"])
            self.dev_list.addItem(it)
            if d["id"] == cur:
                self.dev_list.setCurrentItem(it)
        if self.dev_list.count() and not self.dev_list.currentItem():
            self.dev_list.setCurrentRow(0)
        self.dev_hint.setVisible(not self.devs)
        self.b_open.setEnabled(bool(self.devs))
        cb, self.after_devices = getattr(self, "after_devices", None), None
        if cb:
            cb()

    def device_chosen(self, it):
        if it is None:
            return
        did = it.data(Qt.ItemDataRole.UserRole)
        d = next((x for x in self.devs if x["id"] == did), None)
        if d:
            self.open_device(d)

    def start(self, spec=""):
        """The first look: a named device opens at once; without one, a single connected device
        opens at once, several are listed."""
        if spec:
            self.open_spec(spec)
            return

        def after():
            if len(self.devs) == 1:
                self.open_device(self.devs[0])
        self.after_devices = after
        self.refresh_devices()

    def open_spec(self, spec):
        if self.busy == "import":
            return False

        def found(res):
            if not res or "id" not in res:
                self.go("devices")
                self.refresh_devices()
                why = res.get("error") if isinstance(res, dict) else ""
                self.dev_err.setText("No device %s is connected.%s" % (spec, (" (%s)" % why) if why else ""))
                self.message = "no device" + (": " + why if why else "")
                return
            self.open_device(res)
        self.worker.run(lambda: devices.resolve(spec), found)
        return True

    def back_to_devices(self):
        self.retry.stop()
        self.scan_cancel.set()
        self.thumbs.clear()
        self.busy = None
        self.go("devices")
        self.refresh_devices()

    # ---- scanning ----
    def open_device(self, d):
        if self.busy == "import":
            return
        self.dev = d
        self.plan = None
        self.thumbs.clear()
        self.retry.stop()
        self.scan_cancel = threading.Event()
        cancel = self.scan_cancel
        self.busy = "scan"
        self.scan_head.setText("Looking on %s" % d["name"])
        self.scan_text.setText("Connecting...")
        self.go("scan")
        self.s = settings.load()
        sett = dict(self.s, gap_hours=self.gap.value() if self.plan is None and hasattr(self, "gap") else
                    self.s.get("gap_hours", 4))

        def job():
            state = devices.probe(d)
            if state != "ready":
                return {"state": state}
            from .. import scan

            def prog(n, where):
                if cancel.is_set():
                    return False
                self.worker.tell(self.scan_progress, (n, where))
                return True
            files = scan.scan(d, prog)
            p = planmod.build(d, files, s=sett)
            return {"state": "ready", "plan": p}
        self.worker.run(job, lambda r, c=cancel: self.scanned(r, c))

    def scan_progress(self, v):
        n, where = v
        if self.current_page() == "scan":
            self.scan_text.setText("Found %s so far%s" % (plural(n, "photo or video", "photos and videos"),
                                                         (" · " + where) if where and where != "." else ""))

    def cancel_scan(self):
        self.scan_cancel.set()
        self.back_to_devices()

    def scanned(self, r, cancel):
        if cancel.is_set():
            return
        self.busy = None
        exc = r.get("exc")
        if isinstance(exc, Cancelled):
            return
        if r.get("error"):
            self.go("devices")
            self.dev_err.setText("Could not read %s: %s" % (self.dev["name"], r["error"]))
            self.message = r["error"]
            self.refresh_devices()
            return
        if r["state"] == "locked":
            self.show_locked()
            return
        if r["state"] != "ready":
            self.go("devices")
            self.dev_err.setText(r["state"])
            self.message = r["state"]
            self.refresh_devices()
            return
        self.plan = r["plan"]
        self.show_review()

    def show_locked(self):
        self.set_mark(self.lock_icon, "import.locked", "accent")
        self.lock_state.setText("%s · trying again every few seconds" % self.dev["name"])
        self.message = devices.LOCKED_TEXT
        self.go("locked")
        self.retry.start(RETRY_MS)

    def retry_locked(self):
        if self.dev and self.current_page() == "locked":
            self.open_device(self.dev)

    # ---- review ----
    def show_review(self):
        p, d = self.plan, self.dev
        self.thumbs.clear()
        for b in self.boxes:
            b.setParent(None)
            b.deleteLater()
        self.boxes = []
        while self.inner_lay.count():
            it = self.inner_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        total = sum(len(g["bundles"]) for g in p["groups"])
        new = sum(1 for g in p["groups"] for b in g["bundles"] if b["new"])
        if not total:
            self.rev_head.setText("No photos or videos on %s" % d["name"])
        elif new:
            self.rev_head.setText("%s found on %s" % (plural(new, "new item"), d["name"]))
        else:
            self.rev_head.setText("Nothing new on %s" % d["name"])
        last = p.get("last_import")
        self.rev_sub.setText(("%s on the device · last import %s" % (plural(total, "item"), fmt.datetime(last)))
                             if last else "%s on the device · not imported from before" % plural(total, "item"))
        for g in p["groups"]:
            box = GroupBox(self, g)
            self.boxes.append(box)
            self.inner_lay.addWidget(box)
            for b in g["bundles"]:
                if b["kind"] == "photo":
                    self.thumbs.want(b["key"], b["main"], d)
        self.inner_lay.addStretch(1)
        self.update_totals()
        self.go("review")
        self.message = "review"

    def thumb_ready(self, gen, key, img):
        if gen != self.thumbs.gen:
            return
        size = self.lk.px(THUMB)
        small = img.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        pm = QPixmap(size, size)                 # always square: the caption never moves
        pm.fill(Qt.GlobalColor.transparent)
        from PyQt6.QtGui import QPainter
        p = QPainter(pm)
        p.drawImage((size - small.width()) // 2, (size - small.height()) // 2, small)
        p.end()
        for box in self.boxes:
            if key in box.items:
                box.list.blockSignals(True)
                box.items[key][0].setIcon(QIcon(pm))
                box.items[key][0].setData(ROLE_TINT, None)
                box.list.blockSignals(False)
                self.thumb_count += 1
                return

    def select(self, how):
        for box in self.boxes:
            box.set_all(how != "none", only_new=how == "new")
        self.update_totals()

    def regroup_later(self, *_a):
        self.regroup_timer.start()

    def regroup(self):
        if not self.plan:
            return
        g = self.gap.value()
        g = int(g) if g == int(g) else g
        bl = [b for grp in self.plan["groups"] for b in grp["bundles"]]
        self.plan["groups"] = planmod.make_groups(bl, g)
        self.s["gap_hours"] = g
        if not safety.gate():
            try:
                settings.save({"gap_hours": g})
            except Exception:
                pass
        self.show_review()

    def update_totals(self):
        if not self.plan:
            return
        sel = planmod.selected(self.plan)
        dest = self.plan["dest"]
        self.dest_text.setText("%s selected (%s) · photos to %s, videos to %s · folders named \"%s\"" % (
            fmt.num(len(sel)), fmt.size(sum(b["size"] for b in sel)), short_home(dest["photo"]),
            short_home(dest["video"]), self.s.get("pattern")))
        self.del_text.setVisible(bool(self.s.get("delete_after")))
        self.b_import.setEnabled(bool(sel))
        self.b_import.setText("&Import %s" % fmt.num(len(sel)) if sel else "&Import")

    def options(self):
        dlg = OptionsDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.values
        why = safety.gate()
        if why:
            self.s.update(vals)                   # this window only: nothing is saved
        else:
            settings.save(vals)
            self.s = settings.load()
        if self.plan:
            self.plan["dest"] = settings.destinations(self.s)
            if float(vals["gap_hours"]) != float(self.gap.value()):
                self.gap.blockSignals(True)
                self.gap.setValue(float(vals["gap_hours"]))   # exact: the slider keeps 5 h as 5 h
                self.gap.blockSignals(False)
                self.gap_text.setText(gap_text(self.gap.value()))
                self.regroup()
            else:
                for box in self.boxes:
                    box.refresh(items=False)
                self.update_totals()

    def ask_delete(self):
        m = QMessageBox(self)
        m.setIcon(QMessageBox.Icon.Warning)
        m.setWindowTitle("Delete from device")
        m.setText("Delete the imported items from the device?")
        m.setInformativeText("Each item is read again from the device and compared with its copy on this PC "
                             "first; only matching items are deleted. Deleted items cannot be brought back on "
                             "the device.")
        m.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        m.setDefaultButton(QMessageBox.StandardButton.No)
        return m.exec() == QMessageBox.StandardButton.Yes

    # ---- importing ----
    def start_import(self):
        why = safety.gate()
        if why:
            QMessageBox.information(self, DISPLAY_NAME, why)
            self.message = "refused"
            return
        if not self.plan or not planmod.selected(self.plan):
            return
        if self.s.get("delete_after") and not self.ask_delete():
            return
        self.import_cancel = threading.Event()
        self.busy = "import"
        self.thumbs.clear()
        self.b_stop.setEnabled(True)
        self.prog_head.setText("Importing from %s" % self.dev["name"])
        self.prog_text.setText("Starting...")
        self.prog_bar.setValue(0)
        self.go("progress")
        d, p, s, cancel = self.dev, self.plan, dict(self.s), self.import_cancel

        def job():
            res = importer.run(d, p, s=s, cancel=cancel,
                               progress=lambda v: self.worker.tell(self.import_progress, v))
            if s.get("notify") and not self.leaving:
                notify.send("Import finished" if res["done"] else "Import stopped", importer.text(res))
            return res
        self.worker.run(job, self.imported)

    def import_progress(self, v):
        if self.current_page() != "progress":
            return
        n, total = v["index"], v["items"]
        self.prog_text.setText("Item %s of %s · %s of %s" % (fmt.num(min(n + 1, total)), fmt.num(total),
                                                           fmt.size(v["bytes"]), fmt.size(v["bytes_total"])))
        if v["bytes_total"]:
            self.prog_bar.setValue(int(1000 * v["bytes"] / max(1, v["bytes_total"])))
        else:
            self.prog_bar.setValue(int(1000 * n / max(1, total)))
        self.prog_file.setText(v["current"] or "")

    def cancel_import(self):
        self.import_cancel.set()
        self.b_stop.setEnabled(False)
        self.prog_text.setText("Stopping after the current item...")

    def imported(self, res):
        self.busy = None
        self.last_result = res
        if res.get("error"):
            res = {"done": False, "imported": 0, "duplicates": 0, "failed": 0, "deleted": 0, "kept_on_device": 0,
                   "folders": [], "errors": [{"item": "", "why": res["error"]}], "cancelled": False, "locked": False}
            self.last_result = res
        if res.get("locked"):
            self.show_locked()
            return
        self.set_mark(self.done_icon, "import.done", "good")
        if res["cancelled"]:
            self.done_head.setText("Import stopped")
        elif res["failed"]:
            self.done_head.setText("Import finished with problems")
        elif res["imported"] == 0 and res["duplicates"]:
            self.done_head.setText("Everything was already on this PC")
        else:
            self.done_head.setText("Import finished")
        self.done_text.setText(importer.text(res).capitalize() + ".")
        errs = "\n".join(("%s: %s" % (e["item"], e["why"])) if e["item"] else e["why"] for e in res["errors"])
        self.errors.setPlainText(errs)
        self.errors.setVisible(bool(errs))
        self.done_space.setVisible(not errs)
        if res.get("folders"):
            more = len(res["folders"]) - 1
            self.done_text.setText(self.done_text.text() + "\nSaved in %s%s" % (
                short_home(res["folders"][0]), (" and %s" % plural(more, "other folder")) if more else ""))
        self.b_folder.setEnabled(bool(res.get("folders")))
        self.message = "done"
        self.go("done")

    def open_folder(self):
        r = self.last_result or {}
        if not r.get("folders"):
            return
        folder = r["folders"][0]
        argv = os.environ.get("NFUA_IMPORT_OPEN")
        if not argv and safety.in_harness():
            return
        from nfua_common import restart
        try:
            restart.launch([argv or "xdg-open", folder], drop_prefixes=("NFUA_IMPORT_",))
        except OSError:
            pass

    # ---- the window ----
    def status(self):
        st = {"visible": self.isVisible(), "page": self.current_page(), "busy": self.busy or "",
              "device": self.dev["id"] if self.dev else "", "gate": safety.gate() or "",
              "message": self.message, "painted": self.paint_watch.painted,
              "items": sum(len(g["bundles"]) for g in self.plan["groups"]) if self.plan else 0,
              "selected": len(planmod.selected(self.plan)) if self.plan else 0,
              "groups": len(self.plan["groups"]) if self.plan else 0,
              "devices": len(self.devs)}
        if self.last_result:
            st["result"] = {k: self.last_result.get(k) for k in ("imported", "duplicates", "failed", "deleted",
                                                                 "kept_on_device", "cancelled")}
        f = getattr(QApplication.instance(), "_import_follow", None)
        st.update(f.status_fields() if f is not None and hasattr(f, "status_fields")
                  else theme.status_fields("apps", has_light=True, setting=self.s.get("theme", "follow")))
        return st

    def closeEvent(self, e):
        if self.busy == "import" and not self.leaving:
            m = QMessageBox(self)
            m.setIcon(QMessageBox.Icon.Question)
            m.setWindowTitle(DISPLAY_NAME)
            m.setText("An import is running. Stop it after the current item?")
            m.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            m.setDefaultButton(QMessageBox.StandardButton.No)
            if m.exec() != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
        self.leaving = True
        self.import_cancel.set()
        self.scan_cancel.set()
        self.retry.stop()
        self.poll.stop()
        self.thumbs.stop()
        if self.monitor is not None and self.monitor.state() != QProcess.ProcessState.NotRunning:
            self.monitor.kill()
            self.monitor.waitForFinished(1000)
        super().closeEvent(e)


def wake_on_signals(app, quit_fn, signals=(signal.SIGTERM, signal.SIGINT, signal.SIGHUP)):
    """Quit at once on SIGTERM / SIGINT / SIGHUP: the C-level handler writes a byte into a socket
    pair that Qt's loop watches, so the loop wakes and the Python handler runs (no timer)."""
    import socket
    from PyQt6.QtCore import QSocketNotifier
    r, w = socket.socketpair()
    r.setblocking(False)
    w.setblocking(False)
    signal.set_wakeup_fd(w.fileno(), warn_on_full_buffer=False)

    def drain():
        try:
            while r.recv(64):
                pass
        except OSError:
            pass

    note = QSocketNotifier(r.fileno(), QSocketNotifier.Type.Read, app)
    note.activated.connect(lambda *_: drain())
    for sig in signals:
        signal.signal(sig, lambda *_: QTimer.singleShot(0, quit_fn))
    return r, w, note


def build(scale_factor=None):
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    app.setApplicationName(APP)
    app.setApplicationDisplayName("")
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app, style=KeyStyle(app.style().name() or "Fusion"))
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    lk = look.Look(s)
    app.setFont(lk.font())

    def restyle(c, m):                  # the ONE place that applies colours (dark / light)
        look.use(m)
        app.setStyleSheet(lk.qss())
        for w in app.topLevelWidgets():
            if isinstance(w, Main):
                w.retint()
            w.update()

    def pin():
        v = settings.load().get("theme", "follow")
        return v if v in ("follow", "light", "dark") else "follow"
    app._import_follow = qmode.follow(app, restyle, which="apps", colours=look.table, pin=pin)
    app.setWindowIcon(app_icon())
    win = Main(lk)
    # back at its last place and size (~/.config/nfua/import/windows.json, key "main"); the first
    # time centred on the screen under the pointer
    from nfua_common.qt import winstate as qws
    win.saver = qws.remember(win, "nfua/" + CFG_APP, "main", default=(lk.px(980), lk.px(680)))
    return app, win


def main(device=""):
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, "SHOW\t" + device if device else "SHOW", wait=8) else 1
    app, win = build()

    def apply_setting(key, value):
        settings.save({key: value})
        win.s = settings.load()
        if key == "theme":
            app._import_follow.set_pin(value)
        if key == "gap_hours":
            win.gap.setValue(float(value))
        win.update_totals()

    from nfua_common import cli

    def command(line, pid):
        r = cli.serve_hook(line, settings.KEYS, settings=lambda: settings.load(), apply=apply_setting,
                           state=win.status)
        if r is not None:
            return r
        if line.startswith("SHOW"):
            spec = line[5:] if "\t" in line else ""
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            if spec and win.busy != "import":
                win.open_spec(spec)
            return "OK"
        if line == "PING":
            return "OK"
        if line == "QUIT":
            def bye():
                win.leaving = True
                win.close()
                app.quit()
            return "OK", bye
        return "ERR unknown command"

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    win.show()
    widgets.raise_window(win)

    def quit_now():
        win.leaving = True
        win.close()
        app.quit()
    keep = wake_on_signals(app, quit_now)   # noqa: F841  (kept alive for the run)
    QTimer.singleShot(0, lambda: win.start(device))
    app.exec()
    server.close()
    return leave.leave(0, threads=[t for t in win.worker.threads if t.is_alive()])
