"""The windows of Disk Cleanup: drive picker -> scan progress -> "Disk Cleanup for <drive>" (Disk Cleanup and
More Options tabs) -> "Are you sure ...?" -> clean progress. Qt scales (model A); colours follow the
shell's dark / light mode; icons by slot (assets/slots.json); the font by role."""

import os
import shutil
import sys

from PyQt6.QtCore import QThread, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFrame, QGroupBox, QHBoxLayout, QLabel,
                             QListWidget, QListWidgetItem, QProgressBar, QPushButton, QTabWidget,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QSizePolicy, QHeaderView)

from nfua_common import assets, fmt, fonts, theme
from nfua_common.qt import accesskeys, leave, widgets
from nfua_common.qt import assets as qassets
from nfua_common.qt import mode as qmode

from nfua_cleanup import base, clean, client, gate, restore, scan, sense
from nfua_cleanup import drives as drv

APP = scan.APP
NAME = scan.NAME
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
SLOTS = os.path.join(REPO, "assets", "slots.json")
ICON_OF = {"trash": "cleanup.trash", "thumbnails": "cleanup.pictures", "temp": "cleanup.files",
           "crash-user": "cleanup.crash", "shell-logs": "cleanup.files", "devcaches": "cleanup.code",
           "fontcache": "cleanup.files", "shadercache": "cleanup.code", "apt": "cleanup.package",
           "journal": "cleanup.files", "crash-system": "cleanup.crash", "coredumps": "cleanup.crash",
           "snaps": "cleanup.package", "flatpak": "cleanup.package", "kernels": "cleanup.package"}
PROGRAMS_COMMANDS = ("nfua-programs",)        # Programs and Features (More Options)
QSS = """
QDialog, QWidget#page { background:%(dialog)s; color:%(text)s; }
QTabWidget::pane { border:1px solid %(border)s; background:%(dialog)s; top:-1px; }
QTabBar::tab { background:%(dialog)s; color:%(text)s; border:1px solid %(border)s; border-bottom:none;
    padding:3px 8px; margin-right:-1px; margin-top:2px; }
QTabBar::tab:selected { margin-top:0; padding-bottom:5px; }
QGroupBox { color:%(text)s; border:1px solid %(line)s; margin-top:8px; padding:8px 6px 6px 6px; }
QGroupBox::title { subcontrol-origin:margin; left:6px; padding:0 2px; }
QLabel { color:%(text)s; background:transparent; }
QLabel:disabled { color:%(text_disabled)s; }
QLabel#warn { color:%(warn_text)s; }
QTreeWidget, QListWidget { background:%(list)s; color:%(text)s; border:1px solid %(list_border)s; outline:0; }
QTreeWidget::item, QListWidget::item { min-height:19px; padding:1px 0; }
QTreeWidget::item:selected, QListWidget::item:selected { background:%(selected)s; color:%(text)s; }
QTreeWidget::item:disabled { color:%(text_disabled)s; }
QComboBox { background:%(field)s; color:%(field_text)s; border:1px solid %(field_border)s; padding:1px 4px; }
QComboBox QAbstractItemView { background:%(field)s; color:%(field_text)s; selection-background-color:%(selected)s; }
QProgressBar { border:1px solid %(border)s; background:%(field)s; height:14px; text-align:center; color:transparent; }
QProgressBar::chunk { background:%(accent)s; }
QCheckBox { color:%(text)s; }
"""


# red TEXT readable on the dialog colour (the library's "critical" #e81123 is 3.5:1 on the dark dialog and
# 4.1:1 on the light one: fine for the warning icon, too faint for words)
WARN_TEXT = {"dark": "#ff6b5b", "light": "#c42b1c"}
ICON_ROLE = Qt.ItemDataRole.UserRole + 41     # (slot, size, colour) of a tree row's icon, for Icons.retint()
DIM_ROLE = Qt.ItemDataRole.UserRole + 42      # a row shown in the disabled text colour


def colours():
    return theme.colours_now("apps")


class Icons:
    def __init__(self):
        try:
            self.m = assets.load(SLOTS)
        except Exception:
            self.m = None
        self.placed = []                 # buttons, labels, combos and trees drawn again by retint()

    def pixmap(self, slot, size, colour="text"):
        if self.m is None or slot not in self.m:
            return None
        try:
            ratio = QApplication.instance().devicePixelRatio()
            return qassets.pixmap(self.m.resolve(slot, size), size, colour=colour, ratio=ratio)
        except Exception:
            return None

    def icon(self, slot, size=16, colour="text"):
        pm = self.pixmap(slot, size, colour)
        return QIcon(pm) if pm is not None and not pm.isNull() else QIcon()

    def label(self, slot, size, colour="text"):
        lab = QLabel()
        pm = self.pixmap(slot, size, colour)
        if pm is not None and not pm.isNull():
            lab.setPixmap(pm)
        lab.setFixedSize(size, size)
        self._keep(lab, slot, size, colour)
        return lab

    def _keep(self, w, slot, size, colour):
        w.setProperty("nfua_icon", (slot, size, colour))
        if not any(x is w for x in self.placed):
            self.placed.append(w)

    def put(self, target, slot, size=16, colour="text", tree=None, column=0):
        """Set a tinted icon on a button, every item of a combo box (target = the combo) or a row of a
        tree (tree given), and keep it for retint(): the tint is the look colour of the moment, so it
        went stale on a dark <-> light switch (white icons on the light dialog, black on the dark)."""
        ic = self.icon(slot, size, colour)
        if tree is not None:
            target.setIcon(column, ic)
            target.setData(column, ICON_ROLE, (slot, size, colour))
            if not any(x is tree for x in self.placed):
                self.placed.append(tree)
        elif isinstance(target, QComboBox):
            for i in range(target.count()):
                target.setItemIcon(i, ic)
            self._keep(target, slot, size, colour)
        else:
            target.setIcon(ic)
            self._keep(target, slot, size, colour)
        return ic

    def retint(self):
        """Every icon placed with put() / label() again in the look shown now, and rows marked dim in
        the disabled text colour shown now. Only QObjects are kept (a deleted one is dropped); tree
        rows are read from their living tree."""
        from PyQt6 import sip
        dim = QColor(colours()["text_disabled"])
        keep = []
        for w in self.placed:
            if sip.isdeleted(w):
                continue
            keep.append(w)
            if isinstance(w, QTreeWidget):
                todo = [w.topLevelItem(i) for i in range(w.topLevelItemCount())]
                while todo:
                    it = todo.pop()
                    todo += [it.child(i) for i in range(it.childCount())]
                    for col in range(w.columnCount()):
                        v = it.data(col, ICON_ROLE)
                        if v:
                            it.setIcon(col, self.icon(*v))
                        if it.data(col, DIM_ROLE):
                            it.setForeground(col, dim)
                continue
            slot, size, colour = w.property("nfua_icon") or (None, 16, "text")
            if not slot:
                continue
            if isinstance(w, QLabel):
                pm = self.pixmap(slot, size, colour)
                if pm is not None and not pm.isNull():
                    w.setPixmap(pm)
            elif isinstance(w, QComboBox):
                ic = self.icon(slot, size, colour)
                for i in range(w.count()):
                    w.setItemIcon(i, ic)
            else:
                w.setIcon(self.icon(slot, size, colour))
        self.placed = keep


def button(text, default=False):
    b = QPushButton(text)
    b.setDefault(default)
    b.setAutoDefault(default)
    b.setMinimumWidth(75)
    return b


def strip(*buttons, left=()):
    row = QHBoxLayout()
    for b in left:
        row.addWidget(b)
    row.addStretch(1)
    for b in buttons:
        row.addWidget(b)
    return row


# --------------------------------------------------------------------------- workers
class ScanThread(QThread):
    progress = pyqtSignal(int, int, str)
    done = pyqtSignal(object)

    def __init__(self, ctx, drive, system_too):
        super().__init__()
        self.ctx, self.drive, self.system_too = ctx, drive, system_too
        self.stop = False

    def run(self):
        try:
            rep = scan.run(self.ctx, drive=self.drive, system_too=self.system_too,
                           progress=lambda i, n, name: self.progress.emit(i, n, name))
        except Exception as e:
            rep = {"error": str(e), "categories": [], "drive": self.drive}
        self.done.emit(rep)


class AuthThread(QThread):
    done = pyqtSignal(bool, str)

    def run(self):
        try:
            ok = client.Client().authorize()
            self.done.emit(bool(ok), "" if ok else client.WORDS["NotAuthorized"])
        except client.ServiceError as e:
            self.done.emit(False, e.words())
        except Exception as e:
            self.done.emit(False, str(e))


class CleanThread(QThread):
    progress = pyqtSignal(str, int)
    done = pyqtSignal(object)

    def __init__(self, ctx, ids, options, need_helper):
        super().__init__()
        self.ctx, self.ids, self.options, self.need_helper = ctx, ids, options, need_helper

    def run(self):
        helper = None
        if self.need_helper:
            try:
                helper = client.Client()
            except Exception:
                helper = None
        try:
            res = clean.run(self.ctx, self.ids, options=self.options, helper=helper,
                            report=lambda cid, freed: self.progress.emit(cid, int(freed)))
        except clean.Refused as e:
            res = [{"id": "", "freed": 0, "files": 0, "problems": [str(e)]}]
        self.done.emit(res)


# --------------------------------------------------------------------------- small windows
class DrivePicker(QDialog):
    def __init__(self, app, ds):
        super().__init__()
        self.setWindowTitle("%s : Drive Selection" % NAME)
        self.ds = ds
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(app.icons.label("cleanup.drive", 32))
        top.addWidget(QLabel("Select the drive you want to clean up."), 1)
        v.addLayout(top)
        row = QHBoxLayout()
        lab = QLabel("&Drives:")
        self.combo = QComboBox()
        for d in ds:
            self.combo.addItem(d["name"])
        app.icons.put(self.combo, "cleanup.drive")
        lab.setBuddy(self.combo)
        row.addWidget(lab)
        row.addWidget(self.combo, 1)
        v.addLayout(row)
        ok, ex = button("OK", True), button("E&xit")
        ok.clicked.connect(self.accept)
        ex.clicked.connect(self.reject)
        v.addLayout(strip(ok, ex))

    def chosen(self):
        return self.ds[self.combo.currentIndex()]


class Progress(QDialog):
    """The scan / clean progress window."""

    def __init__(self, app, title, text, cancel=True):
        super().__init__()
        self.setWindowTitle(title)
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(app.icons.label("cleanup.app", 32))
        self.text = QLabel(text)
        self.text.setWordWrap(True)
        top.addWidget(self.text, 1)
        v.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        v.addWidget(self.bar)
        self.step = QLabel("")
        v.addWidget(self.step)
        self.cancel = button("Cancel")
        self.cancel.setEnabled(cancel)
        self.cancel.clicked.connect(self.reject)
        v.addLayout(strip(self.cancel))
        self.setMinimumWidth(380)

    def set(self, i, n, what):
        self.bar.setValue(int(100 * i / max(1, n)))
        self.step.setText(what)


class Confirm(QDialog):
    """"Are you sure you want to permanently delete these files?" with red warnings for the risky parts."""

    def __init__(self, app, chosen, kernels):
        super().__init__()
        self.setWindowTitle(NAME)
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(app.icons.label("cleanup.warning", 32, colour=colours()["critical"]))
        q = QLabel("Are you sure you want to permanently delete these files?")
        top.addWidget(q, 1)
        v.addLayout(top)
        self.warnings = []
        if any(e["id"] == "trash" for e in chosen):
            self.warnings.append("Everything in the Recycle Bin is deleted for good and cannot be restored.")
        for k in kernels:
            w = "Kernel %s and its %d packages are removed." % (k["version"], len(k["packages"]))
            if k.get("newest"):
                w += " It is the newest kernel: the next start uses an older one."
            self.warnings.append(w)
        for w in self.warnings:
            lab = QLabel(w)
            lab.setObjectName("warn")
            lab.setWordWrap(True)
            v.addWidget(lab)
        self.ok, no = button("&Delete Files"), button("Cancel", True)
        self.ok.clicked.connect(self.accept)
        no.clicked.connect(self.reject)
        v.addLayout(strip(self.ok, no))


class RestoreConfirm(QDialog):
    """More Options > System Restore: "delete all but the most recent restore point?" (pinned ones in red)."""

    def __init__(self, app, st):
        super().__init__()
        self.setWindowTitle(NAME)
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(app.icons.label("cleanup.warning", 32, colour=colours()["critical"]))
        top.addWidget(QLabel("Are you sure you want to delete all but the most recent restore point?"), 1)
        v.addLayout(top)
        n = len(st["delete"])
        what = QLabel("%d restore point%s will be deleted. \"%s\" is kept." % (
            n, "" if n == 1 else "s", (st["newest"] or {}).get("description") or "The newest point"))
        what.setWordWrap(True)
        v.addWidget(what)
        self.warnings = ["\"%s\" is pinned and is deleted too." % (p.get("description") or p["id"])
                         for p in st["pinned"]]
        self.warnings.append("The system can no longer be restored to the deleted points.")
        for w in self.warnings:
            lab = QLabel(w)
            lab.setObjectName("warn")
            lab.setWordWrap(True)
            v.addWidget(lab)
        self.ok, no = button("&Delete"), button("Cancel", True)
        app.icons.put(self.ok, "cleanup.shield")
        self.ok.clicked.connect(self.accept)
        no.clicked.connect(self.reject)
        v.addLayout(strip(self.ok, no))


class RestoreThread(QThread):
    done = pyqtSignal(bool, str)

    def __init__(self, ids):
        super().__init__()
        self.ids = ids

    def run(self):
        try:
            ok, text = restore.delete_all_but_newest(self.ids)
        except Exception as e:
            ok, text = False, str(e)
        self.done.emit(ok, text)


# --------------------------------------------------------------------------- the main dialog
class CleanupDialog(QDialog):
    def __init__(self, app, report):
        super().__init__()
        self.app = app
        self.rep = report
        self.journal_choice = None
        self.kernel_ticks = set()
        d = report.get("drive") or {}
        self.setWindowTitle("%s for %s" % (NAME, d.get("name", "?")))
        v = QVBoxLayout(self)
        self.tabs = QTabWidget()
        v.addWidget(self.tabs)
        self.page = QWidget()
        self.page.setObjectName("page")
        self.tabs.addTab(self.page, "Disk Cleanup")
        p = QVBoxLayout(self.page)
        top = QHBoxLayout()
        top.addWidget(app.icons.label("cleanup.app", 32))
        self.intro = QLabel()
        self.intro.setWordWrap(True)
        top.addWidget(self.intro, 1)
        p.addLayout(top)
        lab = QLabel("&Files to delete:")
        p.addWidget(lab)
        self.list = QTreeWidget()
        self.list.setColumnCount(2)
        self.list.setHeaderHidden(True)
        self.list.setRootIsDecorated(False)
        self.list.header().setStretchLastSection(False)
        self.list.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.list.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.list.setMinimumHeight(150)
        lab.setBuddy(self.list)
        p.addWidget(self.list)
        tot = QHBoxLayout()
        tot.addWidget(QLabel("Total amount of disk space you gain:"))
        tot.addStretch(1)
        self.total = QLabel()
        tot.addWidget(self.total)
        p.addLayout(tot)
        cfg = sense.load_settings(app.ctx)
        st = sense.timer_status(app.ctx)
        self.sense_check = QCheckBox("Storage Sense: auto-empty Recycle Bin items older than 30 days")
        self.sense_check.setChecked(bool(cfg.get("storage_sense", False) and st.get("installed")
                                         and st.get("enabled")))
        self.sense_check.toggled.connect(self.on_sense_toggled)
        p.addWidget(self.sense_check)
        self.sense_status = QLabel()
        self.sense_status.setWordWrap(True)
        self.sense_status.setEnabled(False)
        p.addWidget(self.sense_status)
        self._update_sense_status(cfg, st)
        self.desc_box = QGroupBox("Description")
        dv = QVBoxLayout(self.desc_box)
        self.desc = QLabel()
        self.desc.setWordWrap(True)
        self.desc.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.desc.setMinimumHeight(60)
        dv.addWidget(self.desc)
        self.reason = QLabel()
        self.reason.setObjectName("warn")
        self.reason.setWordWrap(True)
        dv.addWidget(self.reason)
        jr = QHBoxLayout()
        self.journal_label = QLabel("&Keep the journal at:")
        self.journal_combo = QComboBox()
        self.journal_label.setBuddy(self.journal_combo)
        jr.addWidget(self.journal_label)
        jr.addWidget(self.journal_combo, 1)
        dv.addLayout(jr)
        self.kernel_list = QListWidget()
        self.kernel_list.setMinimumHeight(70)
        dv.addWidget(self.kernel_list)
        buttons = QHBoxLayout()
        self.system_button = button("Clean up &system files")
        app.icons.put(self.system_button, "cleanup.shield")
        self.view_button = button("&View Files")
        buttons.addWidget(self.system_button)
        buttons.addStretch(1)
        buttons.addWidget(self.view_button)
        dv.addLayout(buttons)
        p.addWidget(self.desc_box)
        self.more = self.more_options()
        self.ok, self.cancel = button("OK", True), button("Cancel")
        v.addLayout(strip(self.ok, self.cancel))
        self.ok.clicked.connect(self.on_ok)
        self.cancel.clicked.connect(self.reject)
        self.view_button.clicked.connect(self.on_view)
        self.system_button.clicked.connect(app.system_files)
        self.list.currentItemChanged.connect(lambda *_: self.describe())
        self.list.itemChanged.connect(lambda *_: self.update_total())
        self.journal_combo.currentIndexChanged.connect(self.on_journal)
        self.kernel_list.itemChanged.connect(self.on_kernel)
        self.fill(report)
        self.resize(420, 520)

    def more_options(self):
        page = QWidget()
        page.setObjectName("page")
        v = QVBoxLayout(page)
        g = QGroupBox("Programs and Features")
        h = QHBoxLayout(g)
        h.addWidget(self.app.icons.label("cleanup.programs", 32))
        t = QLabel("You can free more space by removing programs you no longer use.")
        t.setWordWrap(True)
        h.addWidget(t, 1)
        self.programs_button = button("Clean &up...")
        self.programs_button.clicked.connect(self.app.open_programs)
        h.addWidget(self.programs_button, 0, Qt.AlignmentFlag.AlignBottom)
        v.addWidget(g)
        g2 = QGroupBox("System Restore")
        h2 = QHBoxLayout(g2)
        h2.addWidget(self.app.icons.label("cleanup.snapshots", 32))
        t2 = QLabel("You can free more disk space by deleting all but the most recent restore point.")
        t2.setWordWrap(True)
        h2.addWidget(t2, 1)
        self.restore_button = button("Clean u&p...")
        self.restore_button.setEnabled(False)
        self.restore_button.clicked.connect(self.app.clean_restore_points)
        h2.addWidget(self.restore_button, 0, Qt.AlignmentFlag.AlignBottom)
        v.addWidget(g2)
        self.restore_state = None
        v.addStretch(1)
        return page

    # ---------------------------------------------------------------- content
    def fill(self, report):
        self.rep = report
        self.entries = report.get("categories", [])
        self.list.blockSignals(True)
        self.list.clear()
        for e in self.entries:
            it = QTreeWidgetItem([e["name"], fmt.size(e["size"]) if e["id"] != "kernels" else ""])
            it.setData(0, Qt.ItemDataRole.UserRole, e["id"])
            self.app.icons.put(it, ICON_OF.get(e["id"], "cleanup.web" if e["id"].startswith("browser-")
                                               else "cleanup.files"), tree=self.list)
            it.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
            if not e["available"]:
                flags &= ~Qt.ItemFlag.ItemIsUserCheckable
                # the look's disabled text colour (the dialog's own palette gave the NORMAL text colour:
                # the style sheet sets it, so the row was not greyed at all); retint() sets it again at a switch
                it.setForeground(0, QColor(colours()["text_disabled"]))
                it.setData(0, DIM_ROLE, True)
                it.setToolTip(0, e["reason"])
            it.setFlags(flags)
            it.setCheckState(0, Qt.CheckState.Checked if e["default"] and e["available"] and e["id"] != "kernels"
                             else Qt.CheckState.Unchecked)
            self.list.addTopLevelItem(it)
        self.list.blockSignals(False)
        if self.list.topLevelItemCount():
            self.list.setCurrentItem(self.list.topLevelItem(0))
        self.system_button.setVisible(not report.get("system"))
        if report.get("system") and self.tabs.count() == 1:
            self.tabs.addTab(self.more, "More Options")
        if report.get("system"):
            self.refresh_restore()
        self.update_total()
        self.describe()

    def refresh_restore(self):
        """Ask Restore points what it has; the button is greyed when it is missing, protection is off or
        there is no older point."""
        st = restore.state()
        self.restore_state = st
        self.restore_button.setEnabled(st["available"])
        tip = st["reason"]
        if st["available"]:
            tip = "%d older restore point%s" % (len(st["delete"]), "" if len(st["delete"]) == 1 else "s")
            if st.get("used_bytes"):
                tip += "; restore points use %s in all" % fmt.size(st["used_bytes"])
        self.restore_button.setToolTip(tip)
        return st

    def entry(self, cid):
        return next((e for e in self.entries if e["id"] == cid), None)

    def item(self, cid):
        for i in range(self.list.topLevelItemCount()):
            it = self.list.topLevelItem(i)
            if it.data(0, Qt.ItemDataRole.UserRole) == cid:
                return it
        return None

    def size_of(self, e):
        if e["id"] == "journal":
            key = (self.journal_choice or e["options"]["default"]).get("vacuum_size")
            return e["options"]["estimates"].get(key, 0) if key else e["size"]
        if e["id"] == "kernels":
            return sum(k["size"] for k in e["options"]["kernels"] if k["version"] in self.kernel_ticks)
        return e["size"]

    def ticked(self):
        out = []
        for i in range(self.list.topLevelItemCount()):
            it = self.list.topLevelItem(i)
            if it.checkState(0) == Qt.CheckState.Checked:
                e = self.entry(it.data(0, Qt.ItemDataRole.UserRole))
                if e and e["available"]:
                    out.append(e)
        return out

    def options(self):
        o = {}
        if self.journal_choice:
            o["journal"] = self.journal_choice
        if self.kernel_ticks:
            o["kernels"] = {"versions": sorted(self.kernel_ticks)}
        return o

    def update_total(self):
        total = sum(self.size_of(e) for e in self.ticked())
        self.total.setText(fmt.size(total))
        allsize = sum(self.size_of(e) if e["id"] == "journal" else e["size"]
                      for e in self.entries if e["available"] and e["id"] != "kernels")
        k = self.entry("kernels")
        if k and k["available"]:                         # every kernel that may go, ticked or not: counted once
            allsize += k.get("offered", 0)
        d = self.rep.get("drive") or {}
        self.intro.setText("You can use %s to free up to %s of disk space on %s." % (NAME, fmt.size(allsize),
                                                                                     d.get("name", "?")))
        it = self.item("kernels")
        if it is not None and k:
            it.setText(1, fmt.size(self.size_of(k)) if self.kernel_ticks else "")
        it = self.item("journal")
        j = self.entry("journal")
        if it is not None and j:
            it.setText(1, fmt.size(self.size_of(j)))
        self.ok.setEnabled(True)

    def describe(self):
        it = self.list.currentItem()
        e = self.entry(it.data(0, Qt.ItemDataRole.UserRole)) if it else None
        self.desc.setText(e["description"] if e else "")
        self.reason.setText("" if not e or e["available"] else e["reason"])
        self.reason.setVisible(bool(e and not e["available"]))
        view = e and e.get("view") and os.path.isdir(e["view"])
        self.view_button.setEnabled(bool(view))
        isj = bool(e and e["id"] == "journal" and e["available"])
        self.journal_label.setVisible(isj)
        self.journal_combo.setVisible(isj)
        if isj:
            self.journal_combo.blockSignals(True)
            self.journal_combo.clear()
            cur = self.journal_choice or e["options"]["default"]
            for s in e["options"]["sizes"]:
                self.journal_combo.addItem("%s (frees about %s)" % (s.replace("M", " MB").replace("G", " GB"),
                                                                   fmt.size(e["options"]["estimates"][s])),
                                           {"vacuum_size": s})
            for a in e["options"]["ages"]:
                self.journal_combo.addItem("the last %s" % a.replace("weeks", " weeks").replace("months", " months")
                                           .replace("month", " month"), {"vacuum_time": a})
            for i in range(self.journal_combo.count()):
                if self.journal_combo.itemData(i) == cur:
                    self.journal_combo.setCurrentIndex(i)
            self.journal_combo.blockSignals(False)
        isk = bool(e and e["id"] == "kernels" and e["available"])
        self.kernel_list.setVisible(isk)
        if isk:
            self.kernel_list.blockSignals(True)
            self.kernel_list.clear()
            for k in e["options"]["kernels"]:
                text = "%s  (%s)%s" % (k["version"], fmt.size(k["size"]),
                                       "  - running now, cannot be removed" if k.get("running")
                                       else "  - the way back, cannot be removed" if k["blocked"]
                                       else "  - newest" if k["newest"] else "")
                ki = QListWidgetItem(text)
                ki.setData(Qt.ItemDataRole.UserRole, k["version"])
                f = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
                if k["blocked"]:
                    f = Qt.ItemFlag.NoItemFlags
                    ki.setToolTip(k["why"])
                ki.setFlags(f)
                ki.setCheckState(Qt.CheckState.Checked if k["version"] in self.kernel_ticks else Qt.CheckState.Unchecked)
                self.kernel_list.addItem(ki)
            self.kernel_list.blockSignals(False)

    def on_journal(self, i):
        self.journal_choice = self.journal_combo.itemData(i)
        self.update_total()

    def on_kernel(self, ki):
        v = ki.data(Qt.ItemDataRole.UserRole)
        if ki.checkState() == Qt.CheckState.Checked:
            self.kernel_ticks.add(v)
        else:
            self.kernel_ticks.discard(v)
        it = self.item("kernels")
        if it is not None:
            self.list.blockSignals(True)
            it.setCheckState(0, Qt.CheckState.Checked if self.kernel_ticks else Qt.CheckState.Unchecked)
            self.list.blockSignals(False)
        self.update_total()

    def _update_sense_status(self, cfg=None, st=None):
        cfg = cfg if cfg is not None else sense.load_settings(self.app.ctx)
        st = st if st is not None else sense.timer_status(self.app.ctx)
        why_sense = gate.refusal()
        if cfg.get("storage_sense") and st.get("installed") and st.get("enabled") and st.get("active"):
            txt = "Schedule: daily (%s active)" % st["unit"]
            tip = "Daily systemd user timer %s is enabled and active." % st["unit"]
        elif cfg.get("storage_sense") and st.get("installed") and st.get("enabled"):
            txt = "Schedule: daily (%s enabled)" % st["unit"]
            tip = "Daily systemd user timer %s is enabled." % st["unit"]
        elif cfg.get("storage_sense"):
            txt = "Schedule: inactive — toggle Storage Sense to activate the daily timer"
            tip = "Storage Sense setting is on, but %s is not active." % st["unit"]
        else:
            txt = "Schedule: off"
            tip = "Enable Storage Sense to schedule a daily systemd user timer (%s)." % st["unit"]
        self.sense_status.setText(txt)
        self.sense_check.setToolTip(why_sense or tip)
        self.sense_status.setToolTip(why_sense or tip)

    def on_sense_toggled(self, checked):
        why = gate.refusal()
        if why:
            self.sense_check.blockSignals(True)
            self.sense_check.setChecked(not checked)
            self.sense_check.blockSignals(False)
            self.app.say(why)
            return
        try:
            cfg = sense.save_settings(self.app.ctx, {"storage_sense": bool(checked)})
            self._update_sense_status(cfg)
        except Exception as e:
            self.sense_check.blockSignals(True)
            self.sense_check.setChecked(not checked)
            self.sense_check.blockSignals(False)
            self._update_sense_status()
            self.app.say(str(e))

    def on_view(self):
        it = self.list.currentItem()
        e = self.entry(it.data(0, Qt.ItemDataRole.UserRole)) if it else None
        if e and e.get("view"):
            self.app.open_folder(e["view"])

    def on_ok(self):
        chosen = self.ticked()
        if not chosen:
            self.reject()
            return
        self.app.clean(self, chosen)


def open_window(app, report):
    """The main window, back at its last place and size (nfua_common.qt.winstate.remember:
    ~/.config/nfua-cleanup/windows.json, key "main"; the first time 420 x 520 centred on the
    pointer's screen; a place off every screen comes back inside the work area). Before show()."""
    from nfua_common.qt import winstate as qws
    dlg = CleanupDialog(app, report)
    dlg.saver = qws.remember(dlg, APP, "main", default=(420, 520))
    return dlg


# --------------------------------------------------------------------------- the program
class App:
    def __init__(self, qapp, ctx, confirm=None, launch=None):
        self.qapp, self.ctx = qapp, ctx
        self.icons = Icons()
        if not hasattr(qapp, "nfua_icons"):
            qapp.nfua_icons = []
        qapp.nfua_icons.append(self.icons)       # restyle re-tints them on a dark <-> light switch
        self.confirm = confirm or (lambda dlg: dlg.exec() == QDialog.DialogCode.Accepted)
        self.launch = launch or self._launch
        self.dialog = None
        self.drive = None
        self.threads = []
        self.launched = []
        self.result = None
        self.restore_result = None
        self.message = None

    # ---------------------------------------------------------------- steps
    def pick_drive(self, wanted=None):
        ds = drv.drives(self.ctx)
        if not ds:
            return None
        if wanted:
            d = drv.find(ds, wanted)
            if d is None:
                raise ValueError("no such drive: %s" % wanted)
            return d
        if len(ds) == 1:
            return ds[0]
        p = DrivePicker(self, ds)
        home = drv.drive_for_path(ds, self.ctx.home or "/")
        p.combo.setCurrentIndex(ds.index(home) if home in ds else 0)
        self.picker = p
        return p.chosen() if p.exec() == QDialog.DialogCode.Accepted else None

    def start_scan(self, drive, system_too=False, then=None):
        self.drive = drive
        prog = Progress(self, NAME, "%s is calculating how much space you will be able to free on %s. This may "
                                    "take a few minutes." % (NAME, drive["name"]))
        th = ScanThread(self.ctx, drive, system_too)
        th.progress.connect(lambda i, n, name: prog.set(i, n, "Scanning: %s" % name if name else ""))

        def finished(rep):
            if th.stop:                                  # cancelled: the window is back with its old list
                return
            prog.accept()
            if then:
                then(rep)

        def cancelled():
            if self.dialog is None:                      # the first scan: nothing to go back to
                return self.qapp.quit()
            th.stop = True                               # the rescan's answer is dropped when it comes
            self.dialog.show()                           # (the window was hidden for the rescan)
        th.done.connect(finished)
        prog.rejected.connect(cancelled)
        self.threads.append(th)
        self.progress = prog
        prog.show()
        th.start()
        return th

    def show_report(self, rep):
        if self.dialog is None:
            self.dialog = open_window(self, rep)
            self.dialog.rejected.connect(self.qapp.quit)
            self.dialog.show()
        else:
            self.dialog.fill(rep)
            self.dialog.show()

    def system_files(self):
        why = gate.refusal()
        if why:
            return self.say(why)
        if not client.installed():
            return self.say("The system part of %s is not installed, so system files cannot be cleaned yet. It is "
                            "installed with the program's installer (install.py --helper)." % NAME)
        th = AuthThread()

        def done(ok, words):
            if ok:
                self.dialog.hide()
                self.start_scan(self.drive, system_too=True, then=self.show_report)
            elif words:
                self.say(words)
        th.done.connect(done)
        self.threads.append(th)
        th.start()

    def clean(self, dlg, chosen):
        why = gate.refusal()
        if why:
            return self.say(why)
        kernels = [k for k in (dlg.entry("kernels") or {}).get("options", {}).get("kernels", [])
                   if k["version"] in dlg.kernel_ticks] if any(e["id"] == "kernels" for e in chosen) else []
        c = Confirm(self, chosen, kernels)
        self.confirmation = c
        if not self.confirm(c):
            return
        ids = [e["id"] for e in chosen]
        need = any(e["system"] for e in chosen)
        prog = Progress(self, NAME, "%s is cleaning up files on your computer." % NAME, cancel=False)
        th = CleanThread(self.ctx, ids, dlg.options(), need)
        names = {e["id"]: e["name"] for e in chosen}
        th.progress.connect(lambda cid, freed: prog.set(ids.index(cid) + 1 if cid in ids else 0, len(ids),
                                                        "Cleaning: %s" % names.get(cid, "")))

        def done(res):
            self.result = res
            prog.accept()
            problems = [p for r in res for p in r.get("problems", [])]
            if problems:
                self.say("Some files could not be deleted:\n" + "\n".join(problems[:8]))
            dlg.accept()
            self.qapp.quit()
        th.done.connect(done)
        self.threads.append(th)
        dlg.hide()
        prog.show()
        th.start()

    def clean_restore_points(self):
        """More Options > System Restore > Clean up...: confirm, then nfua-restore --delete (its password
        prompt)."""
        why = gate.refusal()
        if why:
            return self.say(why)
        dlg = self.dialog
        st = dlg.refresh_restore()
        if not st["available"]:
            return self.say(st["reason"])
        c = RestoreConfirm(self, st)
        self.restore_confirmation = c
        if not self.confirm(c):
            return
        dlg.restore_button.setEnabled(False)
        th = RestoreThread(st["delete"])

        def done(ok, text):
            self.restore_result = (ok, text)
            dlg.refresh_restore()
            self.say(text)
        th.done.connect(done)
        self.threads.append(th)
        th.start()

    # ---------------------------------------------------------------- outside
    def say(self, text):
        self.message = text
        box = QDialog()
        box.setWindowTitle(NAME)
        v = QVBoxLayout(box)
        lab = QLabel(text)
        lab.setWordWrap(True)
        v.addWidget(lab)
        ok = button("OK", True)
        ok.clicked.connect(box.accept)
        v.addLayout(strip(ok))
        self.last_box = box
        if os.environ.get("NFUA_CLEANUP_NO_MODAL"):
            box.show()
        else:
            box.exec()

    def _launch(self, argv):
        from nfua_common import restart
        restart.launch(argv)

    def open_folder(self, path):
        self.launched.append(["xdg-open", path])
        self.launch(["xdg-open", path])

    def open_programs(self):
        for c in PROGRAMS_COMMANDS:
            if shutil.which(c):
                self.launched.append([c])
                return self.launch([c])
        self.say("Programs and Features was not found.")


def restyle_for(qapp):
    def restyle(c, m):
        from nfua_common.qt import marks
        fam = fonts.family("ui")
        size = theme.METRICS["indicator"] * max(1, int(round(qapp.devicePixelRatio())))
        qapp.setStyleSheet(theme.style_sheet(font=fam or None, light=(m == "light"), indicators=True,
                                             **marks.for_sheet(c, size))
                           + QSS % dict(c, warn_text=WARN_TEXT["light" if m == "light" else "dark"]))
        for icons in getattr(qapp, "nfua_icons", ()):
            icons.retint()
    return restyle


def build(argv=None):
    qapp = QApplication.instance()
    if qapp is None:
        with widgets.plain_platform_theme():
            qapp = QApplication(list(argv or [APP]))
    qapp.setApplicationName(APP)
    qapp.setDesktopFileName(APP)
    accesskeys.install(qapp)
    qapp.follow = qmode.follow(qapp, restyle_for(qapp), which="apps")
    return qapp


def main(argv):
    wanted = None
    if argv[:1] == ["--drive"] and len(argv) == 2:
        wanted = argv[1]
    elif argv[:1] and argv[0].startswith("--drive="):
        wanted = argv[0][8:]
    elif argv:
        print("usage: nfua-cleanup [--drive PATH]  (nfua-cleanup --help for the command line)", file=sys.stderr)
        return 2
    qapp = build()
    app = App(qapp, base.Ctx.for_user())
    qapp.setWindowIcon(app.icons.icon("cleanup.app", 48))
    try:
        d = app.pick_drive(wanted)
    except ValueError as e:
        print("nfua-cleanup: %s" % e, file=sys.stderr)
        return 1
    if d is None:
        return 0
    app.start_scan(d, then=app.show_report)
    qapp.exec()
    return leave.leave(0, threads=app.threads)
