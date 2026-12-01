"""The Backup and Restore window (PyQt6, model B: Qt's own scaling off, sizes x the session scale).

Pages on the left: Back up (overview + Back up now), What to back up, Schedule, Restore files,
Older versions. A backup runs as its own process (`run.py --run`), so it goes on if the window
closes; the window reads its progress from the state file once a second while one runs.
Restores run on a worker thread of the window."""
import contextlib
import os
import signal
import sys
import threading
import time

from PyQt6.QtCore import QObject, QProcess, QProcessEnvironment, QSize, Qt, QTime, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QAction, QIcon, QKeySequence, QPixmap, QStandardItem, QStandardItemModel, QTextDocument
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
                             QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QProgressBar, QPushButton,
                             QRadioButton, QScrollArea, QSpinBox, QSplitter, QStackedWidget, QTableWidget,
                             QTableWidgetItem, QTextEdit, QTimeEdit, QTreeView, QVBoxLayout, QWidget)

from nfua_common import assets, cli, fmt, instance, scale, theme
from nfua_common.qt import about, accesskeys, leave, widgets
from nfua_common.qt import assets as qassets
from nfua_common.qt import mode as qmode
from nfua_common.qt.instance import QtLineServer

from .. import APP, DISPLAY_NAME, VERSION, apply, drives, engine, keyring, repo, restore, runner, safety, schedule, settings
from . import look

SOCK = instance.socket_path(APP)
HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
MANIFEST = os.path.join(HERE, "assets", "slots.json")
RUN_PY = os.path.join(HERE, "run.py")
PAGES = (("home", "Back up"), ("what", "What to back up"), ("schedule", "Schedule"),
         ("restore", "Restore files"), ("versions", "Older versions"))
THEMES = (("follow", "&Follow the Apps Setting"), ("light", "&Light"), ("dark", "&Dark"))
CONFLICT_TEXT = (("keep_both", "Keep both (the restored copy gets a new name)"),
                 ("replace", "Replace the file that is there"), ("skip", "Skip it"))
PSEUDO_FS = {"proc", "sysfs", "tmpfs", "devtmpfs", "cgroup", "cgroup2", "overlay", "squashfs", "autofs", "fusectl",
             "securityfs", "pstore", "bpf", "debugfs", "tracefs", "configfs", "mqueue", "hugetlbfs", "efivarfs",
             "binfmt_misc", "nsfs", "ramfs", "devpts", "fuse.portal", "fuse.gvfsd-fuse", "rpc_pipefs", "selinuxfs"}
_manifest = []


def slot_pixmap(slot, size, colour=None):
    try:
        if not _manifest:
            _manifest.append(assets.load(MANIFEST))
        m = _manifest[0]
        r = m.resolve(slot, size) if slot.startswith("backup.") else assets.resolve(slot, size)
        return qassets.pixmap(r, size, colour=colour or look.C.get("text"))
    except Exception:
        return None


def app_icon():
    ic = QIcon()
    for s in (16, 24, 32, 48):
        pm = slot_pixmap("backup.app", s, look.C.get("accent"))
        if pm is not None and not pm.isNull():
            ic.addPixmap(pm)
    return ic


def vtime(sn):
    """A version's date and time to the second (two backups in one minute stay apart)."""
    return "%s %s" % (fmt.date(sn["time"]), fmt.time(sn["time"], long=True)) if sn.get("time") else sn["name"]


def anyway_of(p):
    return "--anyway" in p.arguments()


def when_text(t):
    if not t:
        return "Never"
    return fmt.datetime(t)


class Worker(QObject):
    """A slow job off the window's thread; the answer comes back on the main thread."""
    done = pyqtSignal(object, object)

    def __init__(self, owner=None):
        super().__init__()
        self.threads = []
        self.owner = owner
        self.done.connect(self.deliver)

    def deliver(self, cb, res):
        from PyQt6 import sip
        if self.owner is not None and sip.isdeleted(self.owner):
            return                      # the window went while the job ran: nothing to show it in
        cb(res)

    def run(self, fn, cb):
        def go():
            try:
                res = fn()
            except Exception as e:      # the window never dies of a job
                res = {"error": "%s" % e}
            self.done.emit(cb, res)
        th = threading.Thread(target=go, daemon=True)
        self.threads = [x for x in self.threads if x.is_alive()] + [th]
        th.start()
        return th


ROLE_REL = Qt.ItemDataRole.UserRole + 1
ROLE_DIR = Qt.ItemDataRole.UserRole + 2
ROLE_SIZE = Qt.ItemDataRole.UserRole + 3
ROLE_TIME = Qt.ItemDataRole.UserRole + 4


def until_ready(win, seconds=60.0):
    """Wait (events running) until the versions are read. The caller clears `win.versions_ready`
    BEFORE it starts the reading: a reading that ends at once (no drive) sets it again inside the
    call, and clearing it here would then wait the whole time for nothing."""
    from PyQt6.QtCore import QEventLoop
    end = time.monotonic() + seconds
    while time.monotonic() < end and not win.versions_ready:
        loop = QEventLoop()
        QTimer.singleShot(50, loop.quit)
        loop.exec()
    return win.versions_ready


def label(text="", name=None, wrap=False):
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return w


def link(text, slot):
    b = QPushButton(text)
    b.setObjectName("link")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFlat(True)
    b.clicked.connect(slot)
    return b


class LocationDialog(QDialog):
    """Pick a drive from the list, or any folder."""

    def __init__(self, parent, lk):
        super().__init__(parent)
        self.setWindowTitle("Choose where to save backups")
        self.chosen = None
        lay = QVBoxLayout(self)
        lay.addWidget(label("Save backups on a drive or in a folder. A drive other than the one your files "
                            "are on keeps them safe when that drive fails.", wrap=True))
        self.list = QListWidget()
        self.list.setObjectName("drives")
        self.list.setMinimumSize(lk.px(460), lk.px(180))
        home_dev = drives.identify(settings.home())
        for m in drives.mounts():
            if m["fstype"] in PSEUDO_FS or m["mount"] in ("/", "/boot", "/boot/efi") or \
                    m["mount"].startswith(("/proc", "/sys", "/dev", "/snap", "/var/lib", "/run/user", "/boot")):
                continue
            if m["mount"] == home_dev["mount"]:
                continue
            info = drives.identify(m["mount"])
            free = drives.free_bytes(m["mount"])
            name = info.get("label") or os.path.basename(m["mount"]) or m["mount"]
            kind = "network" if info["network"] else m["fstype"]
            text = "%s   (%s, %s)%s" % (name, m["mount"], kind, ("   %s free" % fmt.size(free)) if free is not None else "")
            it = QListWidgetItem(text)
            it.setData(Qt.ItemDataRole.UserRole, m["mount"])
            self.list.addItem(it)
        if not self.list.count():
            it = QListWidgetItem("No other drive found. Connect a USB drive, or browse for a folder.")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(it)
        self.list.itemDoubleClicked.connect(lambda _i: self.accept_item())
        lay.addWidget(self.list)
        row = QHBoxLayout()
        b = QPushButton("&Browse for a folder...")
        b.clicked.connect(self.browse)
        row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept_item)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def accept_item(self):
        it = self.list.currentItem()
        if it and it.data(Qt.ItemDataRole.UserRole):
            self.chosen = it.data(Qt.ItemDataRole.UserRole)
            self.accept()

    def browse(self):
        try:
            from nfua_common.qt import filedialog
            p = filedialog.folder(self, "Choose a folder for backups", os.path.expanduser("~"))
        except Exception:
            p = ""
        if p:
            self.chosen = p
            self.accept()


class TypeDialog(QDialog):
    """Plain folders (default) or encrypted."""

    def __init__(self, parent, kind):
        super().__init__(parent)
        self.setWindowTitle("Backup type")
        self.setObjectName("typeDialog")
        self.kind = kind
        lay = QVBoxLayout(self)
        self.r_plain = QRadioButton("&Plain folders (recommended)")
        self.r_enc = QRadioButton("&Encrypted, with a password")
        lay.addWidget(self.r_plain)
        lay.addWidget(label("Every backup is a normal folder on the drive: any computer and any file manager "
                            "can open it. Anyone who has the drive can read your files.", "dim", wrap=True))
        lay.addWidget(self.r_enc)
        lay.addWidget(label("Your files are locked with a password (restic). Nobody can read them without it, "
                            "and neither can you: there is no way to get a lost password back.", "dim", wrap=True))
        (self.r_enc if kind == "encrypted" else self.r_plain).setChecked(True)
        lay.addWidget(label("Backups of the other type stay on the drive; this window shows the type chosen here.",
                            "dim", wrap=True))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.done_ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def done_ok(self):
        self.kind = "encrypted" if self.r_enc.isChecked() else "folders"
        self.accept()


class PasswordDialog(QDialog):
    """The password of the encrypted backup: twice for a new one, once for one already on the drive."""

    def __init__(self, parent, lk, new):
        super().__init__(parent)
        self.setWindowTitle("Password of the encrypted backup")
        self.setObjectName("passwordDialog")
        self.new, self.password = new, ""
        lay = QVBoxLayout(self)
        warn = label("If you lose this password, these backups cannot be restored.", "warnBig", wrap=True)
        lay.addWidget(warn)
        lay.addWidget(label(("Choose a password for the encrypted backups on this drive. It is kept in your "
                             "keyring, so backups run without asking; write it down somewhere safe as well: you "
                             "need it to restore on a new computer.") if new else
                            ("There is an encrypted backup on this drive already. Type its password; it is then "
                             "kept in your keyring."), wrap=True))
        g = QGridLayout()
        g.addWidget(label("&Password:"), 0, 0)
        self.e1 = QLineEdit()
        self.e1.setObjectName("password1")
        self.e1.setEchoMode(QLineEdit.EchoMode.Password)
        self.e1.setMinimumWidth(lk.px(260))
        g.addWidget(self.e1, 0, 1)
        g.itemAtPosition(0, 0).widget().setBuddy(self.e1)
        self.e2 = QLineEdit()
        self.e2.setObjectName("password2")
        self.e2.setEchoMode(QLineEdit.EchoMode.Password)
        if new:
            l2 = label("&Again:")
            l2.setBuddy(self.e2)
            g.addWidget(l2, 1, 0)
            g.addWidget(self.e2, 1, 1)
        lay.addLayout(g)
        self.show_box = QCheckBox("&Show the password")
        self.show_box.toggled.connect(lambda on: [e.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)
                                                  for e in (self.e1, self.e2)])
        lay.addWidget(self.show_box)
        self.err = label("", "warn")
        lay.addWidget(self.err)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.check)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def check(self):
        p = self.e1.text()
        if not p:
            return self.err.setText("Type a password.")
        if self.new and len(p) < 8:
            return self.err.setText("Use at least 8 characters.")
        if self.new and p != self.e2.text():
            return self.err.setText("The two passwords are not the same.")
        self.password = p
        self.accept()


class Main(QMainWindow):
    def __init__(self, lk):
        super().__init__()
        self.lk = lk
        self.worker = Worker(self)
        self.proc = None
        self.gate_text = safety.gate()
        self.s = settings.load()
        self.state = {}
        self.busy_restore = False
        self.last_message = ""
        self.painted = False
        self.setWindowTitle(DISPLAY_NAME)
        self.setObjectName("main")
        self.build()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(1000)
        self.refresh_all()

    # ------------------------------------------------------------ building
    def build(self):
        px = self.lk.px
        mb = self.menuBar()
        m = mb.addMenu("&File")
        self.act_now = QAction("&Back up now", self)
        self.act_now.setShortcut(QKeySequence("Ctrl+B"))
        self.act_now.triggered.connect(self.backup_now)
        m.addAction(self.act_now)
        m.addSeparator()
        x = QAction("E&xit", self)
        x.triggered.connect(self.close)
        m.addAction(x)
        m = mb.addMenu("&View")
        r = QAction("&Refresh", self)
        r.setShortcut(QKeySequence("F5"))
        r.triggered.connect(self.refresh_all)
        m.addAction(r)
        tm = m.addMenu("&Theme")
        self.theme_actions = {}
        for key, text in THEMES:
            a = tm.addAction(text)
            a.setCheckable(True)
            a.triggered.connect(lambda _c=False, k=key: self.set_theme(k))
            self.theme_actions[key] = a
        self.check_theme()
        m = mb.addMenu("&Help")
        a = QAction("&About %s" % DISPLAY_NAME, self)
        a.triggered.connect(self.about)
        m.addAction(a)

        central = QWidget()
        central.setObjectName("central")
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(px(190))
        for key, text in PAGES:
            it = QListWidgetItem(text)
            it.setData(Qt.ItemDataRole.UserRole, key)
            it.setSizeHint(QSize(px(180), px(30)))
            self.nav.addItem(it)
        row.addWidget(self.nav)
        self.stack = QStackedWidget()
        row.addWidget(self.stack, 1)
        self.pages = {}
        for key, _t in PAGES:
            w = getattr(self, "page_" + key)()
            sc = QScrollArea()
            sc.setObjectName("pageScroll")
            sc.setWidgetResizable(True)
            sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            sc.setFrameShape(QFrame.Shape.NoFrame)
            sc.setWidget(w)
            self.pages[key] = sc
            self.stack.addWidget(sc)
        self.nav.currentRowChanged.connect(self.go_row)
        self.nav.setCurrentRow(0)
        self.setCentralWidget(central)

    def page(self, title):
        w = QWidget()
        w.setObjectName("page")
        lay = QVBoxLayout(w)
        m = self.lk.px(18)
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(self.lk.px(10))
        h = label(title, "h1")
        lay.addWidget(h)
        if self.gate_text:
            lay.addWidget(label(self.gate_text, "warn", wrap=True))
        return w, lay

    def page_home(self):
        w, lay = self.page("Back up or restore your files")
        box = QFrame()
        box.setObjectName("box")
        g = QGridLayout(box)
        px = self.lk.px
        g.setContentsMargins(px(14), px(12), px(14), px(12))
        g.setHorizontalSpacing(px(16))
        g.setVerticalSpacing(px(7))
        g.addWidget(label("Backup", "h2"), 0, 0, 1, 3)
        self.home_vals = {}
        rows = (("location", "Location:"), ("kind", "Type:"), ("free", "Free space:"), ("last", "Last backup:"),
                ("next", "Next backup:"), ("contents", "Contents:"), ("sched", "Schedule:"))
        for i, (k, t) in enumerate(rows, 1):
            g.addWidget(label(t, "key"), i, 0, Qt.AlignmentFlag.AlignTop)
            v = label("", wrap=True)
            v.setObjectName("val_" + k)
            self.home_vals[k] = v
            g.addWidget(v, i, 1)
        g.addWidget(link("Change &location...", self.change_location), 1, 2)
        g.addWidget(link("Change t&ype...", self.change_type), 2, 2)
        g.addWidget(link("C&hange...", lambda: self.go("what")), 6, 2)
        g.addWidget(link("Change sc&hedule...", lambda: self.go("schedule")), 7, 2)
        g.setColumnStretch(1, 1)
        n = len(rows) + 1
        self.status_label = label("", "warn", wrap=True)
        self.status_label.setObjectName("statusText")
        g.addWidget(self.status_label, n, 0, 1, 3)
        self.prog_row = QWidget()
        pr = QHBoxLayout(self.prog_row)
        pr.setContentsMargins(0, 0, 0, 0)
        self.prog = QProgressBar()
        self.prog.setRange(0, 1000)
        self.prog.setTextVisible(False)
        self.prog_text = label("")
        self.cancel_btn = QPushButton("&Stop backup")
        self.cancel_btn.clicked.connect(self.cancel_backup)
        pr.addWidget(self.prog, 1)
        pr.addWidget(self.cancel_btn)
        g.addWidget(self.prog_row, n + 1, 0, 1, 3)
        g.addWidget(self.prog_text, n + 2, 0, 1, 3)
        self.now_btn = QPushButton("&Back up now")
        self.now_btn.setObjectName("backupNow")
        self.now_btn.setDefault(True)
        self.now_btn.clicked.connect(self.backup_now)
        bl = QHBoxLayout()
        bl.addStretch(1)
        bl.addWidget(self.now_btn)
        g.addLayout(bl, n + 3, 0, 1, 3)
        lay.addWidget(box)

        box2 = QFrame()
        box2.setObjectName("box")
        v = QVBoxLayout(box2)
        v.setContentsMargins(px(14), px(12), px(14), px(12))
        v.addWidget(label("Restore", "h2"))
        v.addWidget(label("Bring back files, folders or your settings as they were on an earlier date.", wrap=True))
        bl = QHBoxLayout()
        b = QPushButton("&Restore my files...")
        b.clicked.connect(lambda: self.go("restore"))
        bl.addWidget(b)
        self.settings_btn = QPushButton("Restore se&ttings...")
        self.settings_btn.clicked.connect(lambda: self.restore_settings(None))
        bl.addWidget(self.settings_btn)
        bl.addStretch(1)
        v.addLayout(bl)
        lay.addWidget(box2)
        lay.addStretch(1)
        return w

    def page_what(self):
        w, lay = self.page("What to back up")
        px = self.lk.px
        lay.addWidget(label("My files", "h2"))
        grid = QGridLayout()
        self.chk_files = {}
        for i, n in enumerate(settings.MY_FILES):
            c = QCheckBox(n)
            c.toggled.connect(self.save_what)
            self.chk_files[n] = c
            grid.addWidget(c, i // 3, i % 3)
        lay.addLayout(grid)
        lay.addWidget(label("Settings", "h2"))
        self.chk_settings = QCheckBox("Settings of my programs and of the desktop (the .config folder and "
                                      "the sign-in files)")
        self.chk_settings.toggled.connect(self.save_what)
        lay.addWidget(self.chk_settings)
        self.chk_extra = {}
        ex = QGridLayout()
        ex.setContentsMargins(px(24), 0, 0, 0)
        for i, (k, (_p, t)) in enumerate(settings.SETTINGS_EXTRA.items()):
            c = QCheckBox(t)
            c.toggled.connect(self.save_what)
            self.chk_extra[k] = c
            ex.addWidget(c, i // 2, i % 2)
        lay.addLayout(ex)
        lay.addWidget(label("Everything", "h2"))
        self.chk_all = QCheckBox("&Everything in my home folder (caches, the trash, game libraries and virtual "
                                 "machine disks are left out)")
        self.chk_all.toggled.connect(self.save_what)
        lay.addWidget(self.chk_all)
        lay.addWidget(label("More folders", "h2"))
        self.custom_list = QListWidget()
        self.custom_list.setObjectName("custom")
        self.custom_list.setMaximumHeight(px(110))
        lay.addWidget(self.custom_list)
        bl = QHBoxLayout()
        b = QPushButton("&Add a folder...")
        b.clicked.connect(self.add_custom)
        bl.addWidget(b)
        b = QPushButton("Re&move")
        b.clicked.connect(lambda: self.remove_from(self.custom_list, "custom"))
        bl.addWidget(b)
        bl.addStretch(1)
        lay.addLayout(bl)
        lay.addWidget(label("Leave out", "h2"))
        lay.addWidget(label("Names or patterns to skip, for example  *.iso   or   Downloads/old/  (a leading / "
                            "means: from the home folder).", "dim", wrap=True))
        self.ex_list = QListWidget()
        self.ex_list.setObjectName("excludes")
        self.ex_list.setMaximumHeight(px(110))
        lay.addWidget(self.ex_list)
        bl = QHBoxLayout()
        self.ex_edit = QLineEdit()
        self.ex_edit.setObjectName("excludeEdit")
        self.ex_edit.returnPressed.connect(self.add_exclude)
        bl.addWidget(self.ex_edit, 1)
        b = QPushButton("A&dd")
        b.clicked.connect(self.add_exclude)
        bl.addWidget(b)
        b = QPushButton("Remo&ve")
        b.clicked.connect(lambda: self.remove_from(self.ex_list, "excludes"))
        bl.addWidget(b)
        lay.addLayout(bl)
        bl = QHBoxLayout()
        self.est_btn = QPushButton("Es&timate the size")
        self.est_btn.clicked.connect(self.estimate)
        bl.addWidget(self.est_btn)
        self.est_label = label("", wrap=True)
        self.est_label.setObjectName("estimate")
        bl.addWidget(self.est_label, 1)
        lay.addLayout(bl)
        lay.addStretch(1)
        return w

    def page_schedule(self):
        w, lay = self.page("Schedule")
        lay.addWidget(label("Back up on its own. Nothing runs while Game Mode or power saving is on, or "
                            "while the backup drive is away: a scheduled backup waits for them.", wrap=True))
        self.sched_group = QButtonGroup(self)
        self.sched_radio = {}
        for key, text in (("off", "&Off (only when I choose Back up now)"), ("hourly", "Every &hour"),
                          ("daily", "Every &day"), ("weekly", "Every &week")):
            r = QRadioButton(text)
            r.setObjectName("sched_" + key)
            self.sched_group.addButton(r)
            self.sched_radio[key] = r
            r.toggled.connect(self.sched_changed)
            lay.addWidget(r)
        g = QGridLayout()
        g.addWidget(label("At:", "key"), 0, 0)
        self.sched_time = QTimeEdit()
        self.sched_time.setDisplayFormat("HH:mm")
        self.sched_time.timeChanged.connect(self.sched_changed)
        g.addWidget(self.sched_time, 0, 1)
        g.addWidget(label("On:", "key"), 1, 0)
        self.sched_day = QComboBox()
        for d, n in zip(settings.DAYS, ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")):
            self.sched_day.addItem(n, d)
        self.sched_day.currentIndexChanged.connect(self.sched_changed)
        g.addWidget(self.sched_day, 1, 1)
        g.addWidget(label("Wait up to:", "key"), 2, 0)
        self.sched_wait = QSpinBox()
        self.sched_wait.setRange(0, 1440)
        self.sched_wait.setSuffix(" minutes")
        g.addWidget(self.sched_wait, 2, 1)
        g.addWidget(label("for the drive, Game Mode or power saving", "dim"), 2, 2)
        g.setColumnStretch(3, 1)
        lay.addLayout(g)
        self.chk_notify = QCheckBox("Show a &notification when a backup ends or fails")
        lay.addWidget(self.chk_notify)
        self.sched_next = label("", wrap=True)
        self.sched_next.setObjectName("schedNext")
        lay.addWidget(self.sched_next)
        bl = QHBoxLayout()
        self.sched_save = QPushButton("&Save schedule")
        self.sched_save.setObjectName("saveSchedule")
        self.sched_save.clicked.connect(self.save_schedule)
        bl.addWidget(self.sched_save)
        bl.addStretch(1)
        lay.addLayout(bl)
        lay.addStretch(1)
        return w

    def page_restore(self):
        w, lay = self.page("Restore files")
        px = self.lk.px
        lay.addWidget(label("Pick a date on the left, then the files or folders to bring back (none picked: "
                            "everything of that date).", wrap=True))
        sp = QSplitter()
        self.ver_list = QListWidget()
        self.ver_list.setObjectName("versionList")
        self.ver_list.setMinimumWidth(px(150))
        self.ver_list.currentRowChanged.connect(self.version_picked)
        sp.addWidget(self.ver_list)
        self.model = QStandardItemModel()
        self.tree = QTreeView()
        self.tree.setObjectName("versionTree")
        self.tree.setModel(self.model)
        self.tree.setHeaderHidden(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.expanded.connect(self.expand_item)
        self.tree.setMinimumWidth(px(260))
        self.tree.selectionModel().selectionChanged.connect(lambda *_: self.preview())
        sp.addWidget(self.tree)
        self.prev = QTextEdit()
        self.prev.setObjectName("preview")
        self.prev.setReadOnly(True)
        self.prev.setMinimumWidth(px(150))
        self.prev.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        sp.addWidget(self.prev)
        sp.setStretchFactor(1, 1)
        sp.setMinimumHeight(px(320))
        lay.addWidget(sp, 1)
        g = QHBoxLayout()
        g.addWidget(label("If a file is already there:", "key"))
        self.conflict = QComboBox()
        self.conflict.setObjectName("conflict")
        for k, t in CONFLICT_TEXT:
            self.conflict.addItem(t, k)
        g.addWidget(self.conflict, 1)
        lay.addLayout(g)
        bl = QHBoxLayout()
        self.rest_btn = QPushButton("&Restore to the original place")
        self.rest_btn.setObjectName("restoreOriginal")
        self.rest_btn.clicked.connect(lambda: self.restore_files(False))
        bl.addWidget(self.rest_btn)
        self.rest_to_btn = QPushButton("Restore &to a folder...")
        self.rest_to_btn.clicked.connect(lambda: self.restore_files(True))
        bl.addWidget(self.rest_to_btn)
        self.rest_set_btn = QPushButton("Restore se&ttings of this date...")
        self.rest_set_btn.clicked.connect(lambda: self.restore_settings(self.current_version()))
        bl.addWidget(self.rest_set_btn)
        bl.addStretch(1)
        lay.addLayout(bl)
        self.rest_status = label("", wrap=True)
        self.rest_status.setObjectName("restoreStatus")
        lay.addWidget(self.rest_status)
        return w

    def page_versions(self):
        w, lay = self.page("Older versions")
        lay.addWidget(label("Each backup is a complete copy of that date; files that did not change are stored "
                            "once and shared between the versions.", wrap=True))
        g = QGridLayout()
        self.keep = {}
        for i, (k, t, suf) in enumerate((("keep_last", "Always keep the newest", " versions"),
                                         ("keep_daily", "And one a day for", " days"),
                                         ("keep_weekly", "And one a week for", " weeks"),
                                         ("keep_monthly", "And one a month for", " months"))):
            g.addWidget(label(t, "key"), i, 0)
            sb = QSpinBox()
            sb.setObjectName(k)
            key = settings.KEYS[k]
            sb.setRange(key.lo, key.hi)
            sb.setSuffix(suf)
            sb.valueChanged.connect(lambda v, k=k: self.save_keys({k: v}))
            self.keep[k] = sb
            g.addWidget(sb, i, 1)
        g.setColumnStretch(2, 1)
        lay.addLayout(g)
        lay.addWidget(label("Older versions are removed after each backup by these rules.", "dim"))
        self.ver_table = QTableWidget(0, 5)
        self.ver_table.setObjectName("versionTable")
        self.ver_table.setHorizontalHeaderLabels(["Date", "Result", "Files", "Size", "New in this one"])
        self.ver_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.ver_table.verticalHeader().setVisible(False)
        self.ver_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.ver_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.ver_table.setMinimumHeight(self.lk.px(220))
        lay.addWidget(self.ver_table, 1)
        bl = QHBoxLayout()
        self.del_btn = QPushButton("&Delete version...")
        self.del_btn.setObjectName("deleteVersion")
        self.del_btn.clicked.connect(self.delete_version)
        bl.addWidget(self.del_btn)
        bl.addStretch(1)
        lay.addLayout(bl)
        return w

    # ------------------------------------------------------------ navigation
    def go_row(self, row):
        self.stack.setCurrentIndex(row)
        key = PAGES[row][0]
        if key in ("restore", "versions"):
            self.load_versions()

    def go(self, key):
        for i, (k, _t) in enumerate(PAGES):
            if k == key:
                self.nav.setCurrentRow(i)

    def current_page(self):
        return PAGES[self.stack.currentIndex()][0]

    # ------------------------------------------------------------ refresh
    def refresh_all(self):
        self.s = settings.load()
        self._loading = True
        try:
            for n, c in self.chk_files.items():
                c.setChecked(n in self.s["my_files"])
            self.chk_settings.setChecked(self.s["settings"])
            for k, c in self.chk_extra.items():
                c.setChecked(k in self.s["settings_extra"])
                c.setEnabled(self.s["settings"] and not self.s["everything"])
            self.chk_all.setChecked(self.s["everything"])
            for c in list(self.chk_files.values()) + [self.chk_settings]:
                c.setEnabled(not self.s["everything"])
            self.custom_list.clear()
            self.custom_list.addItems(self.s["custom"])
            self.ex_list.clear()
            self.ex_list.addItems(self.s["excludes"])
            self.sched_radio[self.s["schedule"]].setChecked(True)
            hh, mm = self.s["schedule_time"].split(":")
            self.sched_time.setTime(QTime(int(hh), int(mm)))
            self.sched_day.setCurrentIndex(settings.DAYS.index(self.s["schedule_day"]))
            self.sched_wait.setValue(self.s["wait_minutes"])
            self.chk_notify.setChecked(self.s["notify"])
            for k, sb in self.keep.items():
                sb.setValue(self.s[k])
        finally:
            self._loading = False
        self.sched_changed()
        self.refresh_home()
        if self.current_page() in ("restore", "versions"):
            self.load_versions()

    def refresh_home(self):
        s = self.s
        target, why = runner.where(s)
        rem = runner.remembered()
        v = self.home_vals
        if not s["target"]:
            v["location"].setText("Not chosen yet")
        else:
            name = rem.get("label") or ""
            v["location"].setText(("%s  (%s)" % (name, s["target"])) if name else s["target"])
        v["kind"].setText("Encrypted with a password (restic)" if s.get("kind") == "encrypted"
                          else "Plain folders")
        free = drives.free_bytes(target) if target else None
        v["free"].setText(fmt.size(free) if free is not None else "-")
        st = runner.read_state()
        self.state = st
        last = st.get("last") or {}
        if last.get("done"):
            txt = when_text(last.get("finished"))
            if last.get("warnings"):
                txt += "  (%d files could not be read)" % last["warnings"]
        elif last:
            txt = "%s: did not finish (%s)" % (when_text(last.get("finished")), last.get("why", ""))
        else:
            txt = "Never"
        v["last"].setText(txt)
        nxt = schedule.next_run(s)
        v["next"].setText(fmt.datetime(nxt.timestamp()) if nxt else "Not scheduled")
        parts = []
        if s["everything"]:
            parts.append("Everything in my home folder")
        else:
            if s["my_files"]:
                parts.append(", ".join(s["my_files"]))
            if s["settings"]:
                parts.append("settings")
        if s["custom"]:
            parts.append("%d more folder%s" % (len(s["custom"]), "" if len(s["custom"]) == 1 else "s"))
        v["contents"].setText("; ".join(parts) or "Nothing chosen")
        v["sched"].setText(schedule.describe(s))
        msg = self.last_message
        if not msg and s["target"] and not target:
            msg = why
        if not msg and not s["target"]:
            msg = "Choose where to save backups first (Change location)."
        if self.gate_text:
            msg = self.gate_text
        self.status_label.setText(msg or "")
        self.status_label.setVisible(bool(msg))
        self.update_running()

    def update_running(self):
        pid = runner.running_pid()
        run = (self.state.get("running") or {}) if pid else {}
        busy = bool(pid) or self.proc is not None
        self.prog_row.setVisible(busy)
        self.prog_text.setVisible(busy)
        if busy:
            pct = float(run.get("percent") or 0)
            ph = run.get("phase") or "starting"
            self.prog.setValue(int(pct * 10))
            if ph == "waiting":
                t = run.get("why") or "Waiting"
            elif ph in ("starting", "counting"):
                t = "Getting ready: counting the files..."
            else:
                t = "Backing up: %s%%" % fmt.num(pct, 0)
                if run.get("rate"):
                    t += ",  %s" % run["rate"]
                if run.get("eta") and run.get("eta") != "0:00:00":
                    t += ",  about %s left" % run["eta"]
            self.prog_text.setText(t)
        can = not self.gate_text and not busy and bool(self.s["target"]) and not self.busy_restore
        self.now_btn.setEnabled(can)
        self.act_now.setEnabled(can)
        self.cancel_btn.setEnabled(bool(pid) and not self.gate_text)
        for b in (self.settings_btn, self.rest_btn, self.rest_to_btn, self.rest_set_btn, self.del_btn, self.sched_save):
            b.setEnabled(not self.gate_text and not self.busy_restore)
        return busy

    def poll(self):
        if not self.isVisible() or self.isMinimized():
            return
        was = bool(self.state.get("running"))
        self.state = runner.read_state()
        if runner.running_pid() or was or self.proc is not None:
            self.refresh_home()

    # ------------------------------------------------------------ backup
    def change_location(self):
        if self.gate_text:
            return self.say(self.gate_text)
        d = LocationDialog(self, self.lk)
        if d.exec() != QDialog.DialogCode.Accepted or not d.chosen:
            return
        info = drives.identify(d.chosen)
        home = drives.identify(settings.home())
        if info["mount"] == home["mount"] and (info.get("uuid") == home.get("uuid")):
            r = QMessageBox.warning(self, DISPLAY_NAME,
                                    "This folder is on the same drive as your files. If that drive fails, the "
                                    "backup is lost with them.\n\nUse it anyway?",
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No)
            if r != QMessageBox.StandardButton.Yes:
                return
        try:
            runner.set_target(d.chosen)
        except (safety.Refused, OSError) as e:
            return self.say("%s" % e)
        self.last_message = ""
        self.refresh_all()

    def backup_now(self, anyway=False):
        if self.gate_text or self.proc is not None or runner.running_pid():
            return
        self.last_message = ""
        p = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        p.setProcessEnvironment(env)
        p.setProgram(sys.executable)
        p.setArguments([RUN_PY, "--run"] + (["--anyway"] if anyway else []))
        p.finished.connect(lambda code, _st, p=p: self.backup_done(p, code))
        self.proc = p
        p.start()
        self.refresh_home()

    def backup_done(self, p, code):
        import json
        out = bytes(p.readAllStandardOutput()).decode("utf-8", "replace")
        self.proc = None
        try:
            res = json.loads(out)
        except ValueError:
            res = {"why": (out or bytes(p.readAllStandardError()).decode("utf-8", "replace")).strip()[-300:]}
        was_anyway = anyway_of(p)
        p.deleteLater()
        if res.get("need_password") and not self.gate_text:
            target, _ = runner.where(self.s)
            if target and self.ask_password(repo.ResticRepo(self.s, target)):
                return self.backup_now(anyway=was_anyway)
            self.last_message = res.get("why") or ""
        elif res.get("waiting") and not res.get("done"):
            r = QMessageBox.question(self, DISPLAY_NAME,
                                     "A backup now may slow the computer down: %s.\n\nBack up anyway?"
                                     % " and ".join(res["waiting"]),
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                     QMessageBox.StandardButton.No)
            if r == QMessageBox.StandardButton.Yes:
                return self.backup_now(anyway=True)
            self.last_message = "Not started: %s." % ", ".join(res["waiting"])
        elif not res.get("done"):
            self.last_message = res.get("why") or "The backup did not finish."
        else:
            self.last_message = ""
        self.refresh_home()
        if self.current_page() in ("restore", "versions"):
            self.load_versions()

    def cancel_backup(self):
        try:
            err = runner.cancel()
        except safety.Refused as e:
            err = str(e)
        if err:
            self.say(err)

    # ------------------------------------------------------------ what
    def save_keys(self, changes):
        """Write some settings keys. Refused (and the boxes put back) in read-only mode: a window
        from an agent session or with $NFUA_BACKUP_READONLY changes nothing."""
        if getattr(self, "_loading", False):
            return False
        if self.gate_text:
            self.s = settings.load()
            self.refresh_all()
            self.say(self.gate_text)
            return False
        try:
            settings.save(changes)
        except (cli.Bad, ValueError, OSError) as e:
            self.say("%s" % e)
        self.s = settings.load()
        self.refresh_home()
        return True

    def save_what(self):
        if getattr(self, "_loading", False):
            return
        self.save_keys({"my_files": [n for n, c in self.chk_files.items() if c.isChecked()],
                        "settings": self.chk_settings.isChecked(),
                        "settings_extra": [k for k, c in self.chk_extra.items() if c.isChecked()],
                        "everything": self.chk_all.isChecked()})
        self.refresh_all()

    def add_custom(self):
        try:
            from nfua_common.qt import filedialog
            p = filedialog.folder(self, "Add a folder to back up", os.path.expanduser("~"))
        except Exception:
            p = ""
        if p:
            self.save_keys({"custom": self.s["custom"] + [p]})
            self.refresh_all()

    def add_exclude(self):
        t = self.ex_edit.text().strip()
        if t:
            self.save_keys({"excludes": self.s["excludes"] + [t]})
            self.ex_edit.clear()
            self.refresh_all()

    def remove_from(self, lst, key):
        rows = sorted({i.row() for i in lst.selectedIndexes()} | ({lst.currentRow()} if lst.currentRow() >= 0 else set()))
        if rows:
            keep = [x for i, x in enumerate(self.s[key]) if i not in rows]
            self.save_keys({key: keep})
            self.refresh_all()

    def estimate(self):
        self.est_btn.setEnabled(False)
        self.est_label.setText("Counting...")
        from .. import listing
        self.worker.run(listing.plan_backup, self.estimate_done)

    def estimate_done(self, r):
        self.est_btn.setEnabled(True)
        if r.get("why") or r.get("error"):
            self.est_label.setText(r.get("why") or r.get("error"))
            return
        t = "%s files, %s in all. The next backup copies about %s." % (
            fmt.num(r.get("files", 0)), fmt.size(r.get("bytes", 0)), fmt.size(r.get("bytes_new", 0)))
        if r.get("free_bytes") is not None:
            t += " Free on the backup drive: %s." % fmt.size(r["free_bytes"])
        if not r.get("enough_room", True):
            t += " NOT ENOUGH ROOM."
        if not r.get("links", True):
            t += " This drive cannot share unchanged files between versions: every backup is a full copy."
        self.est_label.setText(t)

    # ------------------------------------------------------------ schedule
    def sched_values(self):
        key = next((k for k, r in self.sched_radio.items() if r.isChecked()), "off")
        return {"schedule": key, "schedule_time": self.sched_time.time().toString("HH:mm"),
                "schedule_day": self.sched_day.currentData(), "wait_minutes": self.sched_wait.value(),
                "notify": self.chk_notify.isChecked()}

    def sched_changed(self, *_):
        v = self.sched_values()
        self.sched_time.setEnabled(v["schedule"] != "off")
        self.sched_day.setEnabled(v["schedule"] == "weekly")
        s = dict(self.s, **v)
        nxt = schedule.next_run(s)
        t = schedule.describe(s)
        if nxt:
            t += ".  Next: %s" % fmt.datetime(nxt.timestamp())
        if v["schedule"] != self.s["schedule"] or v["schedule_time"] != self.s["schedule_time"] or \
                v["schedule_day"] != self.s["schedule_day"]:
            t += "  (not saved yet)"
        self.sched_next.setText(t)

    def save_schedule(self):
        if self.gate_text:
            return self.say(self.gate_text)
        v = self.sched_values()
        try:
            settings.save(v)
            err = schedule.sync(settings.load())
        except (safety.Refused, cli.Bad, ValueError, OSError) as e:
            err = "%s" % e
        self.s = settings.load()
        if err:
            self.say("The schedule is saved, but the timer could not be set: %s" % err)
        self.refresh_all()

    # ------------------------------------------------------------ restore
    def repo(self):
        """(the backup of the chosen type at the target now, None) or (None, why)."""
        target, why = runner.where(self.s)
        if not target:
            return None, why
        return repo.open_repo(self.s, target), None

    def load_versions(self):
        rp, why = self.repo()
        self.rp = rp
        if rp is None:
            return self.versions_loaded({"versions": [], "why": why})
        self.rest_status.setText("Reading the backups...")
        self.worker.run(lambda: {"versions": rp.versions()}, self.versions_loaded)

    def versions_loaded(self, r):
        if r.get("error"):
            r = {"versions": [], "why": r["error"]}
        self.snaps = r["versions"]
        cur = getattr(self, "_cur_name", None)
        self.ver_list.blockSignals(True)
        self.ver_list.clear()
        for sn in self.snaps:
            it = QListWidgetItem(vtime(sn))
            it.setData(Qt.ItemDataRole.UserRole, sn["name"])
            if sn["status"] == "warnings":
                it.setToolTip("%d files could not be read" % sn["warnings"])
            self.ver_list.addItem(it)
        self.ver_list.blockSignals(False)
        names = [sn["name"] for sn in self.snaps]
        row = names.index(cur) if cur in names else (0 if names else -1)
        self.ver_list.setCurrentRow(row)          # currentRowChanged opens it
        if row < 0:
            self.model.clear()
            self.rest_status.setText(r.get("why") or "No backups on this drive yet.")
            if self.s.get("kind") == "encrypted" and isinstance(r.get("why"), str) and "password" in r["why"]:
                self.rest_status.setText(r["why"] + " Choose Back up > Change type > Encrypted to type it.")
        t = self.ver_table
        t.setRowCount(len(self.snaps))
        for i, sn in enumerate(self.snaps):
            cells = (vtime(sn), {"ok": "Complete", "warnings": "%d files missing" % sn["warnings"]}.get(sn["status"], "?"),
                     fmt.num(sn["files"] or 0), fmt.size(sn["bytes"] or 0), fmt.size(sn["bytes_new"] or 0))
            for c, txt in enumerate(cells):
                it = QTableWidgetItem(txt)
                it.setData(Qt.ItemDataRole.UserRole, sn["name"])
                t.setItem(i, c, it)
        self.versions_ready = True

    def current_version(self):
        it = self.ver_list.currentItem() if hasattr(self, "ver_list") else None
        if not it:
            return None
        n = it.data(Qt.ItemDataRole.UserRole)
        return next((s for s in getattr(self, "snaps", []) if s["name"] == n), None)

    def children(self, sn, rel):
        """[(name, is_dir, size, mtime)] below `rel` of a version ('' = the top: home, root)."""
        if sn.get("path"):
            base = os.path.join(sn["path"], rel)
            out = []
            try:
                with os.scandir(base) as it:
                    for e in it:
                        if not rel and e.name not in ("home", "root"):
                            continue
                        try:
                            st = e.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        out.append((e.name, e.is_dir(follow_symlinks=False), st.st_size, st.st_mtime))
            except OSError:
                pass
        else:
            out = list(self.rp.listing(sn).get(rel, []))
        out.sort(key=lambda x: (not x[1], x[0].lower()))
        return out

    def fill(self, parent_item, sn, rel, kids):
        for name, is_dir, size, mtime in kids:
            it = QStandardItem(("Home folder" if name == "home" else "Other folders") if not rel else name)
            it.setEditable(False)
            child = "%s/%s" % (rel, name) if rel else name
            it.setData(child, ROLE_REL)
            it.setData(is_dir, ROLE_DIR)
            it.setData(size, ROLE_SIZE)
            it.setData(mtime, ROLE_TIME)
            if is_dir:
                ph = QStandardItem("...")
                ph.setEditable(False)
                it.appendRow(ph)
            parent_item.appendRow(it)

    def version_picked(self, _row):
        sn = self.current_version()
        if not sn:
            return
        self._cur_name = sn["name"]
        self.model.clear()
        self.prev.clear()
        self.rest_status.setText("%s: %s files, %s." % (vtime(sn), fmt.num(sn["files"] or 0), fmt.size(sn["bytes"] or 0)))
        self.tree_ready = False

        def job():
            return {"kids": self.children(sn, "")}

        def done(r):
            if self.current_version() is not sn:
                return
            if r.get("error"):
                self.rest_status.setText(r["error"])
                return
            self.model.clear()
            self.fill(self.model.invisibleRootItem(), sn, "", r["kids"])
            self.tree_ready = True
        self.worker.run(job, done)

    def expand_item(self, index):
        it = self.model.itemFromIndex(index)
        if it is None or it.rowCount() != 1 or it.child(0).data(ROLE_REL) is not None:
            return
        sn = self.current_version()
        rel = it.data(ROLE_REL)
        it.removeRow(0)
        self.fill(it, sn, rel, self.children(sn, rel))

    def select_rel(self, rel):
        """Expand down to `rel` and select it (the tree's own way; also for tests). True when found."""
        parent = self.model.invisibleRootItem()
        parts = rel.split("/")
        for i in range(len(parts)):
            want = "/".join(parts[:i + 1])
            found = None
            for r in range(parent.rowCount()):
                if parent.child(r).data(ROLE_REL) == want:
                    found = parent.child(r)
            if found is None:
                return False
            if i < len(parts) - 1:
                self.tree.expand(found.index())
                self.expand_item(found.index())
            parent = found
        self.tree.selectionModel().clearSelection()
        self.tree.selectionModel().select(parent.index(), self.tree.selectionModel().SelectionFlag.Select |
                                          self.tree.selectionModel().SelectionFlag.Rows)
        self.tree.scrollTo(parent.index())
        return True

    def selected_items(self):
        sn = self.current_version()
        if not sn:
            return None, []
        out = []
        for idx in self.tree.selectionModel().selectedRows(0):
            rel = idx.data(ROLE_REL)
            if rel and rel.split("/")[0] in ("home", "root"):
                out.append(rel)
        out = [x for x in out if not any(x != y and x.startswith(y + "/") for y in out)]
        return sn, out

    def preview(self):
        sn, items = self.selected_items()
        idxs = self.tree.selectionModel().selectedRows(0)
        if not sn or len(items) != 1 or len(idxs) != 1:
            self.prev.clear()
            return
        rel, idx = items[0], idxs[0]
        is_dir, size, mtime = idx.data(ROLE_DIR), idx.data(ROLE_SIZE) or 0, idx.data(ROLE_TIME)
        dest = restore.destination(rel)
        head = "%s\n%s%s\n" % (rel.split("/", 1)[-1], "folder" if is_dir else fmt.size(size),
                               (", changed %s" % fmt.datetime(mtime)) if mtime else "")
        head += "Goes back to: %s\n%s\n\n" % (dest, "(there is a file there now)" if os.path.lexists(dest) else "")
        self.prev.setPlainText(head)
        if is_dir:
            it = self.model.itemFromIndex(idx)
            if it is not None:
                self.expand_item(idx)
                names = [it.child(r).text() for r in range(it.rowCount())]
                self.prev.append("%d items: %s" % (len(names), ", ".join(names[:30])))
            return
        image = os.path.splitext(rel)[1].lower() in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")
        if image and size > 30 * 1024 * 1024:
            return
        limit = size + 1 if image else 16384
        rp = self.rp

        def done(r):
            if self.selected_items()[1] != [rel] or r.get("error"):
                return
            data = r["data"]
            if image:
                pm = QPixmap()
                if pm.loadFromData(data) and not pm.isNull():
                    w = self.lk.px(240)
                    self.prev.document().addResource(QTextDocument.ResourceType.ImageResource.value,
                                                     QUrl("preview:image"), pm.scaledToWidth(min(w, pm.width())))
                    self.prev.append('<img src="preview:image">')
                return
            if b"\0" not in data:
                self.prev.append(data.decode("utf-8", "replace"))
        self.worker.run(lambda: {"data": rp.head(sn, rel, limit)}, done)

    def restore_files(self, to_folder):
        if self.gate_text:
            return self.say(self.gate_text)
        sn, items = self.selected_items()
        if not sn:
            return self.say("Pick a date first.")
        if not items:
            items = [self.model.item(r).data(ROLE_REL) for r in range(self.model.rowCount())]
        to = None
        if to_folder:
            try:
                from nfua_common.qt import filedialog
                to = filedialog.folder(self, "Restore to which folder?", os.path.expanduser("~"))
            except Exception:
                to = ""
            if not to:
                return
        conflict = self.conflict.currentData()

        def confirm(plan):
            what = {"keep_both": "%d kept beside the file that is there" % plan["both"],
                    "replace": "%d replace the file that is there" % plan["replaced"],
                    "skip": "%d skipped (a file is there)" % plan["skipped"]}[conflict]
            text = ("Restore %d item%s from %s to %s?\n\n%d files come back, %s, %d are the same already." % (
                len(items), "" if len(items) == 1 else "s", vtime(sn), to or "their original place",
                plan["new"], what, plan["same"]))
            icon = QMessageBox.Icon.Warning if conflict == "replace" and plan["replaced"] else QMessageBox.Icon.Question
            return self.ask(text, icon) == QMessageBox.StandardButton.Yes
        self.run_restore(sn, items, to, conflict, confirm=confirm)

    def run_restore(self, sn, items, to, conflict, save_to=None, confirm=None):
        """Stage the version (encrypted: restic restores it into the cache), count, ask, restore."""
        self.busy_restore = True
        self.update_running()
        self.rest_status.setText("Getting the files ready...")
        rp = self.rp

        def stage():
            stack = contextlib.ExitStack()
            try:
                view = stack.enter_context(rp.opened(sn, items))
                plan = restore.run(view, items, to=to, conflict=conflict, dry=True)
            except BaseException:
                stack.close()
                raise
            return {"stack": stack, "view": view, "plan": plan}

        def staged(r):
            if r.get("error"):
                return self.restore_done(r)
            if confirm and not confirm(r["plan"]):
                r["stack"].close()
                self.busy_restore = False
                self.update_running()
                self.rest_status.setText("")
                return
            self.rest_status.setText("Restoring...")

            def job():
                try:
                    return restore.run(r["view"], items, to=to, conflict=conflict, save_to=save_to)
                finally:
                    r["stack"].close()
            self.worker.run(job, self.restore_done)
        self.worker.run(stage, staged)

    def restore_done(self, r):
        self.busy_restore = False
        self.update_running()
        if r.get("error"):
            t = "The restore stopped: %s" % r["error"]
        else:
            t = "Restored: %d new, %d replaced, %d kept both, %d skipped, %d already the same." % (
                r["new"], r["replaced"], r["both"], r["skipped"], r["same"])
            if r["failed"]:
                t += " %d could not be written (%s)." % (r["failed"], r["errors"][0] if r["errors"] else "")
            if r.get("saved_to"):
                t += " The settings files that were replaced are kept in %s." % r["saved_to"]
        self.rest_status.setText(t)
        self.last_message = ""
        self.say(t, info=True)

    def restore_settings(self, sn):
        if self.gate_text:
            return self.say(self.gate_text)
        if sn is None:
            rp, why = self.repo()
            if rp is None:                 # no drive chosen or it is away: say so at once
                return self.say(why or "Choose where to save backups first (Change location).")
            self.versions_ready = False
            if self.current_page() == "restore":
                self.load_versions()       # go() would not read them again on the same page
            else:
                self.go("restore")
            if not until_ready(self):
                return self.say("The backups could not be read: %s" % self.rest_status.text())
            sn = self.snaps[0] if getattr(self, "snaps", None) else None
        if not sn:
            return self.say("There is no backup to restore settings from yet.")
        rp = self.rp
        items = restore.settings_items(sn.get("path"), exists=lambda rel: rp.exists(sn, rel))
        if not items:
            return self.say("The backup of %s holds no settings." % vtime(sn))
        from nfua_common import paths
        save_to = os.path.join(paths.state_dir("backup"), "settings-before-restore-" + engine.stamp())
        text = ("Put your settings back as they were on %s?\n\nClose your other programs first: a program that "
                "is open may write its settings again when it closes, or behave oddly until you sign out and in "
                "again.\n\nSettings files that are there now are replaced. A copy of each replaced file is kept in\n%s"
                % (vtime(sn), save_to))
        if self.ask(text, QMessageBox.Icon.Warning) != QMessageBox.StandardButton.Yes:
            return
        self.run_restore(sn, items, None, "replace", save_to=save_to)

    def delete_version(self):
        if self.gate_text:
            return self.say(self.gate_text)
        rows = sorted({i.row() for i in self.ver_table.selectedIndexes()})
        if len(rows) != 1:
            return self.say("Pick one version in the list first.")
        sn = self.snaps[rows[0]]
        text = ("Delete the backup of %s for good?\n\nFiles that only this version holds are gone afterwards; the "
                "other versions stay complete." % vtime(sn))
        if self.ask(text, QMessageBox.Icon.Warning) != QMessageBox.StandardButton.Yes:
            return
        rp = self.rp
        self.busy_restore = True
        self.update_running()

        def done(r):
            self.busy_restore = False
            self.update_running()
            if r.get("error"):
                self.say(r["error"])
            self.load_versions()
        self.worker.run(lambda: (rp.delete(sn), {})[1], done)

    # ------------------------------------------------------------ backup type / password
    def change_type(self):
        if self.gate_text:
            return self.say(self.gate_text)
        d = TypeDialog(self, self.s.get("kind", "folders"))
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        if d.kind == self.s.get("kind") == "folders":
            return
        if d.kind == "folders":
            self.save_keys({"kind": "folders"})
            return self.refresh_all()
        target, why = runner.where(self.s)
        if not target:
            return self.say(why or "Choose where to save backups first.")
        if not repo.restic_bin():
            return self.say(repo.MISSING_RESTIC)
        try:
            keyring.tool()
        except keyring.Unavailable as e:
            return self.say(str(e))
        # Encrypted again (already the type): the way to type the password again when the keyring
        # has none or a wrong one (the Restore page points here).
        if self.ask_password(repo.ResticRepo(self.s, target)):
            if self.s.get("kind") != "encrypted":
                try:
                    apply.write_many({"kind": "encrypted"})
                except ValueError as e:
                    self.say("%s" % e)
            self.refresh_all()

    def ask_password(self, rp):
        """The password dialog for `rp` until a right password is kept, or Cancel. True when kept."""
        new = not rp.exists_repo()
        while True:
            d = PasswordDialog(self, self.lk, new)
            if d.exec() != QDialog.DialogCode.Accepted:
                return False
            try:
                rp.set_password(d.password)
                return True
            except repo.NeedPassword as e:
                self.say("%s Try again." % e)
            except Exception as e:
                self.say("The password could not be kept in the keyring: %s" % e)
                return False

    # ------------------------------------------------------------ small things
    def ask(self, text, icon=QMessageBox.Icon.Question):
        b = QMessageBox(icon, DISPLAY_NAME, text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        b.setDefaultButton(QMessageBox.StandardButton.No)
        b.setObjectName("confirm")
        return b.exec()

    def say(self, text, info=False):
        b = QMessageBox(QMessageBox.Icon.Information if info else QMessageBox.Icon.Warning, DISPLAY_NAME, text,
                        QMessageBox.StandardButton.Ok, self)
        b.setObjectName("message")
        b.exec()

    def about(self):
        t = self.theme_setting()
        about.show_about(
            self,
            title=DISPLAY_NAME,
            version=VERSION,
            summary="Versioned backups of your files and settings to a drive or folder you choose, with scheduled runs and restore by date.",
            features=(
                "Plain or encrypted backups to local folders and drives",
                "Choose home folders, app and desktop settings, custom folders, and exclude patterns",
                "Hourly, daily, or weekly schedule that waits for Game Mode, power saving, or the drive",
                "Browse older snapshots with file preview, conflict handling, and settings restore",
            ),
            shortcuts=(
                ("Ctrl+B", "Back up now"),
                ("F5", "Refresh drives, status, and versions"),
            ),
            icon=app_icon(),
            dark=None if t == "follow" else (t == "dark"),
            scale=self.lk.s,
        )

    def theme_setting(self):
        v = getattr(self, "_theme_now", None) or settings.load().get("theme", "follow")
        return v if v in ("follow", "light", "dark") else "follow"

    def check_theme(self):
        cur = self.theme_setting()
        for k, a in self.theme_actions.items():
            a.setChecked(k == cur)

    def set_theme(self, value, save=True):
        if save and self.gate_text:
            self._theme_now = value        # read-only: this window only, nothing saved
        elif save:
            self.save_keys({"theme": value})
        self.check_theme()
        f = getattr(QApplication.instance(), "_backup_follow", None)
        if f is not None:
            f.set_pin(value)

    def paintEvent(self, e):
        super().paintEvent(e)
        self.painted = True

    def status(self):
        st = {"visible": self.isVisible(), "page": self.current_page(), "running": bool(runner.running_pid()),
              "process": self.proc is not None, "restoring": self.busy_restore, "gate": self.gate_text,
              "message": self.last_message, "painted": self.painted,
              "versions": len(getattr(self, "snaps", []))}
        f = getattr(QApplication.instance(), "_backup_follow", None)
        st.update(f.status_fields() if f is not None and hasattr(f, "status_fields")
                  else theme.status_fields("apps", has_light=True, setting=self.theme_setting()))
        return st

    def closeEvent(self, e):
        for t in self.worker.threads:
            t.join(timeout=0.1)
        super().closeEvent(e)


def build(scale_factor=None):
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    app.setApplicationName(APP)
    app.setApplicationDisplayName("")
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app)
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    lk = look.Look(s)
    app.setFont(lk.font())

    def restyle(c, m):                  # the ONE place that applies colours (dark / light)
        look.use(m)
        app.setStyleSheet(lk.qss())
        for w in app.topLevelWidgets():
            w.update()

    def pin():
        v = settings.load().get("theme", "follow")
        return v if v in ("follow", "light", "dark") else "follow"
    app._backup_follow = qmode.follow(app, restyle, which="apps", colours=look.table, pin=pin)
    app.setWindowIcon(app_icon())
    win = Main(lk)
    win.resize(lk.px(900), lk.px(640))
    return app, win


def main():
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, "SHOW", wait=8) else 1
    if not safety.gate():
        try:
            schedule.migrate_legacy(settings.load())
        except (OSError, safety.Refused, ValueError):
            pass
    app, win = build()

    def apply_setting(key, value):
        apply.write_many({key: value})            # the checked path of --set (gate, timer, drive)
        if key == "theme":
            win.set_theme(value, save=False)
        win.refresh_all()

    def command(line, pid):
        r = cli.serve_hook(line, settings.KEYS, settings=lambda: settings.load(), apply=apply_setting,
                           state=win.status)
        if r is not None:
            return r
        if line.startswith("SHOW"):
            page = line[5:] if "\t" in line else ""
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            if page:
                win.go(page)
            return "OK"
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", win.close
        return "ERR unknown command"

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    win.show()
    widgets.raise_window(win)
    signal.signal(signal.SIGTERM, lambda *_: QTimer.singleShot(0, win.close))
    app.exec()
    server.close()
    return leave.leave(0, threads=[t for t in win.worker.threads if t.is_alive()])
