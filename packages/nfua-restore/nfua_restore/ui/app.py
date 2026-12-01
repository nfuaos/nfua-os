"""The windows of Restore points. Qt scales (model A); colours follow the shell's dark / light mode; icons by
slot (assets/slots.json); the font by role.

    System Restore wizard (--wizard, the default): first page (with Undo the last restore, a scheduled restore)
        -> the list of points (Show more, Scan for affected programs) -> Confirm (red warning) -> Finish ->
        "cannot be interrupted" question -> helper Restore (password) -> Restart now / Later
    Create a restore point (--create-dialog): description -> helper Create (password) with progress and Cancel
    Configure (--configure-dialog): protection on / off, before changes, schedule, space limit, keep count,
        the points with Pin / Delete, Delete all (red warning)
    Result (--result-dialog; --after-sign-in shows it once per restore)

Every change goes through the root helper (client.py); from an automation session every button that changes
something is greyed with the reason (gate.py)."""

import os
import signal
import sys
import time

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
                             QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QProgressBar,
                             QPushButton, QRadioButton, QSpinBox, QStackedWidget, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)

from nfua_common import assets, fmt, fonts, theme
from nfua_common.qt import accesskeys, leave, widgets
from nfua_common.qt import assets as qassets
from nfua_common.qt import mode as qmode

from nfua_restore import boot, client, engine, gate, info, names

APP = names.APP
WIZARD = names.WIZARD
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
SLOTS = os.path.join(REPO, "assets", "slots.json")
GB = engine.GB
SHORT_LIST = 5                       # points shown before "Show more restore points"
QSS = """
QDialog, QWidget#page { background:%(dialog)s; color:%(text)s; }
QGroupBox { color:%(text)s; border:1px solid %(line)s; margin-top:8px; padding:8px 6px 6px 6px; }
QGroupBox::title { subcontrol-origin:margin; left:6px; padding:0 2px; }
QLabel { color:%(text)s; background:transparent; }
QLabel:disabled { color:%(text_disabled)s; }
QLabel#warn { color:%(warn_text)s; }
QLabel#dim { color:%(text_dim)s; }
QLabel#heading { color:%(accent)s; font-size:13pt; }
QFrame#warnbox { border:1px solid %(critical)s; }
QTreeWidget { background:%(list)s; color:%(text)s; border:1px solid %(list_border)s; outline:0; }
QTreeWidget::item { min-height:19px; padding:1px 0; }
QTreeWidget::item:selected { background:%(selected)s; color:%(text)s; }
QLineEdit, QSpinBox, QComboBox { background:%(field)s; color:%(field_text)s; border:1px solid %(field_border)s;
    padding:1px 4px; }
QComboBox QAbstractItemView { background:%(field)s; color:%(field_text)s; selection-background-color:%(selected)s; }
QProgressBar { border:1px solid %(border)s; background:%(field)s; height:14px; text-align:center; color:transparent; }
QProgressBar::chunk { background:%(accent)s; }
QCheckBox, QRadioButton { color:%(text)s; }
"""
TYPE_WORDS = {"Manual": "Manual", "Install": "Install", "Update": "Update", "Driver": "Driver",
              "Settings": "Settings", "Scheduled": "Scheduled", "Undo": "Undo"}


# red TEXT readable on the dialog colour (the library's "critical" #e81123 is 3.5:1 on the dark dialog and
# 4.1:1 on the light one: fine for the warning icon and the box line, too faint for words)
WARN_TEXT = {"dark": "#ff6b5b", "light": "#c42b1c"}


def colours():
    return theme.colours_now("apps")


def when(m):
    t = m.get("time")
    return fmt.datetime(t) if t else (m.get("created") or "").replace("T", " ")


def size(n):
    return fmt.size(n) if n is not None else "not measured yet"


class Icons:
    def __init__(self):
        try:
            self.m = assets.load(SLOTS)
        except Exception:
            self.m = None
        self.placed = []                 # (target, slot, sz, colour, column): drawn again by retint()

    ROLE = Qt.ItemDataRole.UserRole + 41  # (slot, size, colour) of a tree row's icon, for retint()

    def put(self, target, slot, sz=16, colour="text", tree=None, column=0):
        """Set a tinted icon on a button, or (tree given) on a row of that tree, and keep it for
        retint(): the tint is the look colour of the moment, so it went stale on a dark <-> light
        switch (white icons on the light dialog, black ones on the dark)."""
        ic = self.icon(slot, sz, colour)
        if tree is None:
            target.setIcon(ic)
            target.setProperty("nfua_icon", (slot, sz, colour))
            if target not in self.placed:
                self.placed.append(target)
        else:
            target.setIcon(column, ic)
            target.setData(column, self.ROLE, (slot, sz, colour))
            if tree not in self.placed:
                self.placed.append(tree)
        return ic

    def retint(self):
        """Every icon placed with put() again in the look shown now. Buttons and trees are QObjects
        (a deleted one is dropped); rows are read from their living tree, never kept themselves."""
        from PyQt6 import sip
        from PyQt6.QtWidgets import QTreeWidget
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
                        v = it.data(col, self.ROLE)
                        if v:
                            it.setIcon(col, self.icon(*v))
            else:
                slot, sz, colour = w.property("nfua_icon") or (None, 16, "text")
                if slot:
                    w.setIcon(self.icon(slot, sz, colour))
        self.placed = keep

    def pixmap(self, slot, sz, colour="text"):
        if self.m is None or slot not in self.m:
            return None
        try:
            ratio = QApplication.instance().devicePixelRatio()
            return qassets.pixmap(self.m.resolve(slot, sz), sz, colour=colour, ratio=ratio)
        except Exception:
            return None

    def icon(self, slot, sz=16, colour="text"):
        pm = self.pixmap(slot, sz, colour)
        return QIcon(pm) if pm is not None and not pm.isNull() else QIcon()

    def label(self, slot, sz, colour="text"):
        lab = QLabel()
        pm = self.pixmap(slot, sz, colour)
        if pm is not None and not pm.isNull():
            lab.setPixmap(pm)
        lab.setFixedSize(sz, sz)
        return lab


def button(text, default=False, name=None):
    b = QPushButton(text)
    b.setDefault(default)
    b.setAutoDefault(default)
    b.setMinimumWidth(75)
    if name:
        b.setObjectName(name)
    return b


def strip(*buttons, left=()):
    row = QHBoxLayout()
    for b in left:
        row.addWidget(b)
    row.addStretch(1)
    for b in buttons:
        row.addWidget(b)
    return row


def text(s, name=None, wrap=True):
    lab = QLabel(s)
    lab.setWordWrap(wrap)
    if name:
        lab.setObjectName(name)
    return lab


def greyed(widget, why):
    """Disabled with the reason as tooltip (the automation gate, a missing helper)."""
    widget.setEnabled(False)
    widget.setToolTip(why)
    return widget


class Call(QThread):
    """fn(progress) on a worker; done(result, error) on the GUI thread."""
    progress = pyqtSignal(str, float, str)
    done = pyqtSignal(object, object)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            r = self.fn(lambda ph, pc, tx: self.progress.emit(ph, float(pc), tx or ""))
            self.done.emit(r, None)
        except client.ServiceError as e:
            self.done.emit(None, e)
        except Exception as e:
            self.done.emit(None, client.ServiceError("Failed", str(e)))


# --------------------------------------------------------------------------- small dialogs
class Message(QDialog):
    def __init__(self, app, title, body, icon="restore.app", colour="accent", detail=None, name="message"):
        super().__init__()
        self.setObjectName(name)
        self.setWindowTitle(title)
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(app.icons.label(icon, 32, colour=colour), 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        self.body = text(body)
        col.addWidget(self.body)
        if detail:
            d = text(detail)
            d.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            col.addWidget(d)
        top.addLayout(col, 1)
        v.addLayout(top)
        self.buttons = []
        self.ok = button("OK", True)
        self.ok.clicked.connect(self.accept)
        self.row = strip(self.ok)
        v.addLayout(self.row)
        self.setMinimumWidth(420)


class Question(QDialog):
    """A yes / no question; `red` lines are shown as warnings. No is the default button."""

    def __init__(self, app, title, question, red=(), yes="&Yes", no="&No", name="question"):
        super().__init__()
        self.setObjectName(name)
        self.setWindowTitle(title)
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(app.icons.label("restore.warning", 32, colour=colours()["critical"]), 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.addWidget(text(question))
        for w in red:
            col.addWidget(text(w, "warn"))
        top.addLayout(col, 1)
        v.addLayout(top)
        self.yes, self.no = button(yes), button(no, True)
        self.yes.clicked.connect(self.accept)
        self.no.clicked.connect(self.reject)
        v.addLayout(strip(self.yes, self.no))
        self.setMinimumWidth(440)


class Progress(QDialog):
    def __init__(self, app, title, words, cancel=None):
        super().__init__()
        self.setObjectName("progress")
        self.setWindowTitle(title)
        v = QVBoxLayout(self)
        v.addWidget(text(words))
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        v.addWidget(self.bar)
        self.note = text("", "dim")
        v.addWidget(self.note)
        self.cancel = button("Cancel")
        if cancel:
            self.cancel.clicked.connect(cancel)
            v.addLayout(strip(self.cancel))
        self.setMinimumWidth(420)

    def set(self, phase, pc, tx):
        if phase in ("copy", "restore"):
            self.bar.setRange(0, 100)
            self.bar.setValue(int(pc))
            self.note.setText("Copying the system files: %d %%" % pc)
        elif phase == "measure":
            self.note.setText("Measuring the space used")
        elif tx:
            self.note.setText(tx)


# --------------------------------------------------------------------------- scan for affected programs
class ScanDialog(QDialog):
    def __init__(self, app, scan):
        super().__init__()
        self.setObjectName("scan")
        self.setWindowTitle(WIZARD)
        p = scan["point"]
        v = QVBoxLayout(self)
        v.addWidget(text("Description:  %s\nDate:  %s" % (p.get("description", ""), when(p))))
        d = scan["packages"] or {"removed": [], "added": [], "changed": []}
        self.trees = {}
        for key, title, cols in (
                ("removed", "Programs and drivers that will be deleted:", ("Name", "Version now")),
                ("added", "Programs and drivers that will be put back (they might need to be set up again):",
                 ("Name", "Version")),
                ("changed", "Programs and drivers that go back to an earlier version:",
                 ("Name", "Version now", "After the restore"))):
            g = QGroupBox(title)
            gl = QVBoxLayout(g)
            tr = QTreeWidget()
            tr.setObjectName("scan-" + key)
            tr.setRootIsDecorated(False)
            tr.setColumnCount(len(cols))
            tr.setHeaderLabels(list(cols))
            tr.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            for x in d.get(key, []):
                row = [x["name"], x.get("version", x.get("now", ""))] + ([x["then"]] if key == "changed" else [])
                it = QTreeWidgetItem(row)
                app.icons.put(it, "restore.package", tree=tr)
                tr.addTopLevelItem(it)
            if not d.get(key):
                tr.addTopLevelItem(QTreeWidgetItem(["None detected"]))
            tr.setMinimumHeight(90)
            gl.addWidget(tr)
            v.addWidget(g)
            self.trees[key] = tr
        k = scan["kernels"]
        v.addWidget(text("Kernels in the point: %s.  %s" % (", ".join(k["then"]) or "none found", scan["boot_loader"])))
        for n in scan["notes"][:2]:
            v.addWidget(text(n, "dim"))
        close = button("&Close", True)
        close.clicked.connect(self.accept)
        v.addLayout(strip(close))
        self.resize(560, 560)


# --------------------------------------------------------------------------- the wizard
class Wizard(QDialog):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("wizard")
        self.setWindowTitle(WIZARD)
        self.ctx = app.ctx
        self.points = info.points(self.ctx)
        self.result = boot.last_result(self.ctx)
        self.pending = boot.pending(self.ctx)
        self.chosen = None
        v = QVBoxLayout(self)
        self.back, self.next, self.cancel = button("< &Back"), button("&Next >", True), button("Cancel")
        self.finish = button("&Finish", name="finish")
        self.stack = QStackedWidget()
        v.addWidget(self.stack, 1)
        self.stack.addWidget(self.page_welcome())
        self.stack.addWidget(self.page_list())
        self.stack.addWidget(self.page_confirm())
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        v.addWidget(line)
        app.icons.put(self.finish, "restore.shield")
        self.back.clicked.connect(self.go_back)
        self.next.clicked.connect(self.go_next)
        self.cancel.clicked.connect(self.reject)
        self.finish.clicked.connect(self.do_finish)
        v.addLayout(strip(self.back, self.next, self.finish, self.cancel))
        self.resize(620, 470)
        self.show_page(0)

    # ---- pages
    def page(self):
        w = QWidget()
        w.setObjectName("page")
        lay = QVBoxLayout(w)
        return w, lay

    def page_welcome(self):
        w, lay = self.page()
        top = QHBoxLayout()
        top.addWidget(self.app.icons.label("restore.app", 48, colour="accent"), 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.addWidget(text("Restore system files and settings", "heading"))
        col.addWidget(text("System Restore can help fix problems that might be making your computer run slowly or "
                           "stop responding.\n\nSystem Restore does not change your documents, pictures or other "
                           "personal files. Programs and drivers installed after the restore point you pick might "
                           "be removed."))
        self.radio_undo = QRadioButton("&Undo the last restore")
        self.radio_undo.setObjectName("radio-undo")
        self.radio_choose = QRadioButton("&Choose a restore point")
        self.radio_choose.setObjectName("radio-choose")
        grp = QButtonGroup(w)
        grp.addButton(self.radio_undo)
        grp.addButton(self.radio_choose)
        self.radio_choose.setChecked(True)
        undo = self.undo_point()
        if undo:
            col.addSpacing(8)
            col.addWidget(self.radio_undo)
            col.addWidget(text("    Goes back to how the system was before the restore of %s." % when(undo), "dim"))
            col.addWidget(self.radio_choose)
            self.radio_undo.setChecked(True)
        if self.pending:
            m = engine.Index(self.ctx).get(self.pending["id"]) or {"id": self.pending["id"]}
            col.addSpacing(8)
            col.addWidget(text("A restore to %s (%s) is scheduled for the next start." % (
                when(m) or m["id"], m.get("description", "")), "warn"))
            self.cancel_pending = button("Cancel the scheduled &restore", name="cancel-pending")
            self.cancel_pending.clicked.connect(self.do_cancel_pending)
            if self.app.gate:
                greyed(self.cancel_pending, self.app.gate)
            col.addWidget(self.cancel_pending, 0, Qt.AlignmentFlag.AlignLeft)
        if not self.points:
            col.addSpacing(8)
            col.addWidget(text("No restore points have been made on the system disk. Turn on system protection "
                               "with the button below, then create a point (System Properties > System Protection "
                               "> Create, or Create a restore point in Search).", "warn"))
            self.configure = button("&Configure system protection...", name="open-configure")
            self.configure.clicked.connect(lambda: self.app.window(ConfigureDialog(self.app)))
            col.addWidget(self.configure, 0, Qt.AlignmentFlag.AlignLeft)
        col.addStretch(1)
        top.addLayout(col, 1)
        lay.addLayout(top)
        return w

    def undo_point(self):
        r = self.result
        if r and r.get("ok") and r.get("undo_id"):
            return engine.Index(self.ctx).get(r["undo_id"])
        return None

    def page_list(self):
        w, lay = self.page()
        lay.addWidget(text("Restore your computer to the state it was in before the selected event", "heading"))
        lay.addWidget(text("Time zone: %s" % (time.strftime("%Z") or "local time")))
        t = QTreeWidget()
        t.setObjectName("points")
        t.setRootIsDecorated(False)
        t.setColumnCount(3)
        t.setHeaderLabels(["Date and Time", "Description", "Type"])
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        t.itemSelectionChanged.connect(self.sync)
        t.itemDoubleClicked.connect(lambda *_: self.go_next())
        self.tree = t
        lay.addWidget(t, 1)
        row = QHBoxLayout()
        self.more = QCheckBox("Show &more restore points")
        self.more.setObjectName("more")
        self.more.toggled.connect(self.fill)
        row.addWidget(self.more)
        row.addStretch(1)
        self.scan = button("&Scan for affected programs", name="scan")
        self.scan.clicked.connect(self.do_scan)
        row.addWidget(self.scan)
        lay.addLayout(row)
        self.fill()
        return w

    def fill(self, *_):
        self.tree.clear()
        pts = self.points if self.more.isChecked() else self.points[:SHORT_LIST]
        self.more.setVisible(len(self.points) > SHORT_LIST)
        self.shown = pts
        for m in pts:
            it = QTreeWidgetItem([when(m), m.get("description", ""), TYPE_WORDS.get(m.get("type"), m.get("type", ""))])
            self.app.icons.put(it, "restore.point", tree=self.tree)
            self.tree.addTopLevelItem(it)
        for c in (0, 2):
            self.tree.resizeColumnToContents(c)
        if pts:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self.sync()

    def selected(self):
        it = self.tree.currentItem()
        i = self.tree.indexOfTopLevelItem(it) if it else -1
        return self.shown[i] if 0 <= i < len(self.shown) else None

    def page_confirm(self):
        w, lay = self.page()
        lay.addWidget(text("Confirm your restore point", "heading"))
        lay.addWidget(text("Your computer will be restored to the state it was in before the event in the "
                           "Description field below."))
        self.summary = text("")
        self.summary.setObjectName("summary")
        lay.addWidget(self.summary)
        self.scan2 = button("Scan for affected &programs", name="scan2")
        self.scan2.clicked.connect(self.do_scan)
        lay.addWidget(self.scan2, 0, Qt.AlignmentFlag.AlignLeft)
        box = QFrame()
        box.setObjectName("warnbox")
        bl = QHBoxLayout(box)
        bl.addWidget(self.app.icons.label("restore.warning", 32, colour=colours()["critical"]), 0,
                     Qt.AlignmentFlag.AlignTop)
        self.warning = text("", "warn")
        self.warning.setObjectName("warn")
        bl.addWidget(self.warning, 1)
        lay.addWidget(box)
        lay.addStretch(1)
        return w

    # ---- navigation
    def show_page(self, i):
        self.stack.setCurrentIndex(i)
        self.back.setEnabled(i > 0)
        self.next.setVisible(i < 2)
        self.finish.setVisible(i == 2)
        if i == 2:
            self.fill_confirm()
            self.finish.setDefault(True)
            if self.app.gate:
                greyed(self.finish, self.app.gate)
            elif not self.app.helper:
                greyed(self.finish, client.WORDS["NotInstalled"])
        self.sync()

    def sync(self):
        i = self.stack.currentIndex()
        if i == 0:
            self.next.setEnabled(bool(self.points) or bool(self.undo_point()))
        elif i == 1:
            self.next.setEnabled(self.selected() is not None)
            self.scan.setEnabled(self.selected() is not None)

    def go_next(self):
        i = self.stack.currentIndex()
        if i == 0 and self.radio_undo.isChecked() and self.undo_point():
            self.chosen = self.undo_point()
            self.show_page(2)
        elif i == 0:
            self.show_page(1)
        elif i == 1 and self.selected():
            self.chosen = self.selected()
            self.show_page(2)

    def go_back(self):
        i = self.stack.currentIndex()
        u = self.undo_point()
        if i == 2 and self.radio_undo.isChecked() and u and (self.chosen or {}).get("id") == u["id"]:
            self.show_page(0)
        else:
            self.show_page(max(0, i - 1))

    def fill_confirm(self):
        m = self.chosen or {}
        self.summary.setText("Time:  %s\nDescription:  %s (%s)\nDrive:  the system disk (personal folders, other "
                             "drives and the EFI system partition are not changed)" % (
                                 when(m), m.get("description", ""), TYPE_WORDS.get(m.get("type"), "")))
        try:
            s = info.scan(self.ctx, m["id"])
            c = s["counts"]
            pk = "%d program(s) and driver(s) removed, %d put back, %d changed to an earlier version. " % (
                c.get("removed", 0), c.get("added", 0), c.get("changed", 0))
        except Exception:
            pk = ""
        self.warning.setText(pk + "The computer restarts, restores the system files while it starts, and restarts "
                             "once more. Save your files and close your programs before you continue. A restore "
                             "point of the current system is made first, so you can undo this restore.")

    # ---- actions
    def do_scan(self):
        m = self.selected() if self.stack.currentIndex() == 1 else self.chosen
        if not m:
            return
        try:
            s = info.scan(self.ctx, m["id"])
        except engine.Failure as e:
            self.app.show(Message(self.app, WIZARD, e.message, "restore.error", colours()["critical"]))
            return
        self.app.show(ScanDialog(self.app, s))

    def do_cancel_pending(self):
        def fn(_p):
            return self.app.client().cancel_restore()
        self.app.run(fn, lambda r, e: (self.cancel_pending.setEnabled(False) if e is None else None,
                                       self.app.error(e) if e else None))

    def do_finish(self):
        m = self.chosen
        if not m:
            return
        q = Question(self.app, WIZARD, "Once started, System Restore cannot be interrupted until it has finished. "
                                       "Do you want to continue?",
                     red=["Restore to %s (%s): programs installed after it are removed." % (when(m),
                                                                                           m.get("description", "")),
                          "Save your work: the computer restarts twice."], yes="&Yes, restore", no="&No",
                     name="confirm-restore")
        if not self.app.confirm(q):
            return
        self.finish.setEnabled(False)

        def fn(p):
            return self.app.client().restore(m["id"], on_progress=p)

        def done(r, e):
            self.finish.setEnabled(True)
            if e is not None:
                self.app.error(e)
                return
            self.accept()
            self.app.ask_restart(m)
        self.app.run(fn, done)


# --------------------------------------------------------------------------- create
class CreateDialog(QDialog):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("create")
        self.setWindowTitle("System Protection")
        v = QVBoxLayout(self)
        v.addWidget(text("Create a restore point", "heading"))
        v.addWidget(text("Type a description to help you find the restore point. The current date and time are "
                         "added to it automatically."))
        self.edit = QLineEdit()
        self.edit.setObjectName("description")
        self.edit.setMaxLength(names.DESC_MAX)
        self.edit.textChanged.connect(self.sync)
        v.addWidget(self.edit)
        self.status = text("", "dim")
        v.addWidget(self.status)
        self.create, cancel = button("&Create", True, "create-button"), button("Cancel")
        app.icons.put(self.create, "restore.shield")
        self.create.clicked.connect(self.do_create)
        cancel.clicked.connect(self.reject)
        self.configure = button("C&onfigure...", name="open-configure")
        self.configure.clicked.connect(self.open_configure)
        v.addLayout(strip(self.create, cancel, left=[self.configure]))
        self.setMinimumWidth(440)
        self.creating = None            # the running Create's token: no second one meanwhile
        self.sync()

    def open_configure(self):
        dlg = ConfigureDialog(self.app)
        dlg.finished.connect(lambda *_: self.sync())
        self.app.window(dlg)

    def sync(self):
        why = self.app.gate or (None if self.app.helper else client.WORDS["NotInstalled"])
        off = not self.app.settings()["enabled"]
        self.configure.setVisible(off and why is None)
        if why is None and off:
            why = client.WORDS["ProtectionOff"]
        self.status.setText(why or "")
        self.create.setEnabled(why is None and bool(self.edit.text().strip()) and self.creating is None)
        self.create.setToolTip(why or "")

    def do_create(self):
        if self.creating is not None:                     # one Create at a time (typing re-ran sync())
            return
        desc = self.edit.text()
        tok = client.new_token()
        self.creating = tok
        stopping = []

        def cancel():                                     # Cancel, or the progress window closed (X, Esc)
            if stopping or self.creating != tok:
                return
            stopping.append(1)
            prog.note.setText("Stopping...")
            self.app.run(lambda _p: self.app.client().cancel(tok), lambda r, e: None)
        prog = Progress(self.app, "System Protection", "Creating a restore point...", cancel=cancel)
        prog.rejected.connect(cancel)
        self.app.show(prog)
        self.progress = prog
        self.create.setEnabled(False)

        def fn(p):
            return self.app.client().create(names.clean_description(desc), on_progress=p, token=tok)

        def done(r, e):
            self.creating = None
            prog.accept()
            if e is not None:
                self.app.error(e)
                self.sync()
                return
            self.accept()
            self.app.show(Message(self.app, "System Protection", "The restore point was created successfully.",
                                  "restore.ok", "accent", detail="%s, %s" % (r.get("description"), when(r)),
                                  name="created"))
        self.app.run(fn, done, prog.set)


# --------------------------------------------------------------------------- configure
class ConfigureDialog(QDialog):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("configure")
        self.setWindowTitle("System Protection for the system disk")
        self.cfg = app.settings()
        self.st = info.status(app.ctx)
        v = QVBoxLayout(self)
        g = QGroupBox("Restore Settings")
        gl = QVBoxLayout(g)
        gl.addWidget(text("With system protection on, you can undo unwanted changes by going back to an earlier "
                          "point in time."))
        self.on = QRadioButton("&Turn on system protection")
        self.on.setObjectName("on")
        self.off = QRadioButton("&Disable system protection")
        self.off.setObjectName("off")
        grp = QButtonGroup(g)
        grp.addButton(self.on)
        grp.addButton(self.off)
        (self.on if self.cfg["enabled"] else self.off).setChecked(True)
        self.on.toggled.connect(self.sync)
        gl.addWidget(self.on)
        gl.addWidget(self.off)
        self.before = QCheckBox("Make a restore point &before installs, updates and driver changes")
        self.before.setObjectName("before")
        self.before.setChecked(self.cfg["auto_before_changes"])
        gl.addWidget(self.before)
        row = QHBoxLayout()
        row.addWidget(QLabel("&Scheduled restore points:"))
        self.schedule = QComboBox()
        self.schedule.setObjectName("schedule")
        for k, w in (("none", "None"), ("daily", "Every day"), ("weekly", "Every week")):
            self.schedule.addItem(w, k)
        self.schedule.setCurrentIndex(["none", "daily", "weekly"].index(self.cfg["schedule"]))
        row.itemAt(0).widget().setBuddy(self.schedule)
        row.addWidget(self.schedule)
        row.addStretch(1)
        gl.addLayout(row)
        v.addWidget(g)
        g = QGroupBox("Disk Space Usage")
        gl = QVBoxLayout(g)
        d = self.st["disk"]
        gl.addWidget(text("Current usage: %s of %s.  Free: %s; %s always stays free." % (
            size(self.st["used_bytes"]), size(d["total"]), size(d["free"]), size(d["floor"]))))
        row = QHBoxLayout()
        row.addWidget(QLabel("Max usage (%):"))
        self.pct = QSpinBox()
        self.pct.setObjectName("max-percent")
        self.pct.setRange(0, 90)
        self.pct.setValue(int(self.cfg["max_percent"]))
        self.pct.valueChanged.connect(self.sync)
        row.addWidget(self.pct)
        self.pct_words = QLabel("")
        row.addWidget(self.pct_words)
        row.addStretch(1)
        row.addWidget(QLabel("Keep at most:"))
        self.keep = QSpinBox()
        self.keep.setObjectName("keep-count")
        self.keep.setRange(1, 100)
        self.keep.setValue(int(self.cfg["keep_count"]))
        row.addWidget(self.keep)
        row.addWidget(QLabel("points"))
        gl.addLayout(row)
        v.addWidget(g)
        g = QGroupBox("Restore points")
        gl = QVBoxLayout(g)
        t = QTreeWidget()
        t.setObjectName("manage")
        t.setRootIsDecorated(False)
        t.setColumnCount(4)
        t.setHeaderLabels(["Date and Time", "Description", "Type", "Kept"])
        t.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        t.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        t.itemSelectionChanged.connect(self.sync)
        self.tree = t
        gl.addWidget(t)
        row = QHBoxLayout()
        self.pin = button("&Pin", name="pin")
        self.pin.clicked.connect(self.do_pin)
        self.delete = button("D&elete", name="delete")
        app.icons.put(self.delete, "restore.shield")
        self.delete.clicked.connect(lambda: self.do_delete(self.selected_ids()))
        self.delete_all = button("Delete &all", name="delete-all")
        self.delete_all.clicked.connect(lambda: self.do_delete([m["id"] for m in self.points], everything=True))
        row.addWidget(self.pin)
        row.addWidget(self.delete)
        row.addStretch(1)
        row.addWidget(self.delete_all)
        gl.addLayout(row)
        v.addWidget(g)
        self.note = text("", "dim")
        v.addWidget(self.note)
        self.ok, cancel, self.apply = button("OK", True, "ok"), button("Cancel"), button("&Apply", name="apply")
        self.ok.clicked.connect(lambda: self.do_apply(close=True))
        cancel.clicked.connect(self.reject)
        self.apply.clicked.connect(lambda: self.do_apply(close=False))
        v.addLayout(strip(self.ok, cancel, self.apply))
        self.fill()
        self.resize(600, 600)

    def fill(self):
        self.points = info.points(self.app.ctx)
        self.tree.clear()
        for m in self.points:
            it = QTreeWidgetItem([when(m), m.get("description", ""), TYPE_WORDS.get(m.get("type"), ""),
                                  "Pinned" if m.get("pinned") else ""])
            self.app.icons.put(it, "restore.pinned" if m.get("pinned") else "restore.point", tree=self.tree)
            self.tree.addTopLevelItem(it)
        for c in (0, 2, 3):
            self.tree.resizeColumnToContents(c)
        self.sync()

    def selected_ids(self):
        return [self.points[self.tree.indexOfTopLevelItem(it)]["id"] for it in self.tree.selectedItems()]

    def changes(self):
        now = {"enabled": self.on.isChecked(), "auto_before_changes": self.before.isChecked(),
               "schedule": self.schedule.currentData(), "max_percent": self.pct.value(), "keep_count": self.keep.value()}
        return {k: v for k, v in now.items() if self.cfg.get(k) != v}

    def sync(self, *_):
        total = self.st["disk"]["total"]
        self.pct_words.setText(" = %s" % size(total * self.pct.value() / 100) if self.pct.value() else " no limit")
        why = self.app.gate or (None if self.app.helper else client.WORDS["NotInstalled"])
        sel = self.selected_ids()
        for b, need in ((self.pin, bool(sel)), (self.delete, bool(sel)), (self.delete_all, bool(self.points)),
                        (self.apply, True), (self.ok, True)):
            b.setEnabled(why is None and need)
            b.setToolTip(why or "")
        if why:
            self.ok.setEnabled(True)               # OK just closes when nothing can be changed
        if sel:
            pinned = all(m.get("pinned") for m in self.points if m["id"] in sel)
            self.pin.setText("Un&pin" if pinned else "&Pin")
        self.note.setText(why or ("Turning protection off keeps the existing points; delete them with Delete all."
                                  if self.off.isChecked() and self.points else ""))

    def do_apply(self, close):
        if self.app.busy():
            return
        ch = self.changes()
        if not ch or self.app.gate:
            if close:
                self.accept()
            return
        if ch.get("enabled") is True and not self.points:
            q = Question(self.app, "System Protection", "Turn on system protection?",
                         red=["The first restore point is a full copy of the system files (about %s here); later "
                              "points only store what changed." % size(self.app.system_size())],
                         yes="&Turn on", no="&Cancel", name="confirm-on")
            if not self.app.confirm(q):
                return

        def done(r, e):
            if e is not None:
                self.app.error(e)
                return
            self.cfg = r["settings"]
            self.sync()
            if close:
                self.accept()
        self.app.run(lambda _p: self.app.client().configure(ch), done)

    def do_pin(self):
        if self.app.busy():
            return
        ids = self.selected_ids()
        pinned = not all(m.get("pinned") for m in self.points if m["id"] in ids)

        def fn(_p):
            return [self.app.client().pin(i, pinned) for i in ids]
        self.app.run(fn, lambda r, e: self.app.error(e) if e else self.fill())

    def do_delete(self, ids, everything=False):
        if self.app.busy():
            return
        if not ids:
            return
        pinned = [m for m in self.points if m["id"] in ids and m.get("pinned")]
        red = ["Deleted restore points cannot be brought back. You will not be able to undo system changes made "
               "before the newest point you keep."]
        if pinned:
            red.append("%d of them are pinned (kept on purpose)." % len(pinned))
        if (boot.pending(self.app.ctx) or {}).get("id") in ids:
            red.append("The restore scheduled for the next start is cancelled with it.")
        q = Question(self.app, "System Protection",
                     "Delete all restore points on the system disk?" if everything else
                     "Delete %d restore point(s)?" % len(ids), red=red, yes="&Delete", no="&Cancel",
                     name="confirm-delete")
        if not self.app.confirm(q):
            return
        self.app.run(lambda _p: self.app.client().delete(ids),
                     lambda r, e: self.app.error(e) if e else self.fill())


# --------------------------------------------------------------------------- result after a restore
class ResultDialog(QDialog):
    def __init__(self, app, r):
        super().__init__()
        self.app = app
        self.setObjectName("result")
        self.setWindowTitle(WIZARD)
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        ok = bool(r.get("ok"))
        top.addWidget(app.icons.label("restore.ok" if ok else "restore.error", 32,
                                      colour="accent" if ok else colours()["critical"]), 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        m = engine.Index(app.ctx).get(r["id"]) if r.get("id") and names.ID_RE.fullmatch(r["id"]) else None
        if ok:
            col.addWidget(text("System Restore completed successfully.", "heading"))
            col.addWidget(text("The system has been restored to %s (%s). Your documents have not been affected." % (
                when(m) if m else r.get("id"), (m or {}).get("description", r.get("description", "")))))
            if r.get("warnings"):
                wlab = text("\n".join(str(w) for w in r["warnings"]), "warn")
                wlab.setTextFormat(Qt.TextFormat.PlainText)
                col.addWidget(wlab)
        else:
            col.addWidget(text("System Restore did not complete successfully.", "heading"))
            col.addWidget(text(r.get("message", ""), "warn"))
        top.addLayout(col, 1)
        v.addLayout(top)
        btns = []
        self.undo = None
        if ok and r.get("undo_id"):
            self.undo = button("&Undo this restore...", name="undo")
            app.icons.put(self.undo, "restore.undo")
            self.undo.clicked.connect(self.do_undo)
            btns.append(self.undo)
        close = button("&Close", True)
        close.clicked.connect(self.accept)
        v.addLayout(strip(close, left=btns))
        self.setMinimumWidth(460)

    def do_undo(self):
        self.accept()
        self.app.open_wizard()


# --------------------------------------------------------------------------- places
# The windows the user keeps open and moves around reopen at their last place and size
# (nfua_common.qt.winstate.remember: ~/.config/nfua/restore/windows.json, one key per kind; the first
# time their own size centred on the pointer's screen). Questions, messages, progress, the scan list
# and the result notice are not remembered: they stay centred.
PLACES = {"wizard": "wizard", "configure": "configure", "create": "create"}     # object name -> key


def remember_place(w):
    key = PLACES.get(w.objectName())
    if key is None or getattr(w, "saver", None) is not None:
        return None
    from nfua_common.qt import winstate as qws
    if w.testAttribute(Qt.WidgetAttribute.WA_Resized):
        size = (w.width(), w.height())
    else:
        hint = w.sizeHint()
        size = (hint.width(), hint.height())
    w.saver = qws.remember(w, "nfua/restore", key, default=size)
    return w.saver


# --------------------------------------------------------------------------- the app
class App:
    def __init__(self, qapp, ctx=None, confirm=None, restart=None, modal=True):
        self.qapp = qapp
        self.ctx = ctx or info.user_ctx()
        self.icons = Icons()
        if not hasattr(qapp, "nfua_icons"):
            qapp.nfua_icons = []
        qapp.nfua_icons.append(self.icons)       # restyle re-tints them on a dark <-> light switch
        self.gate = gate.refusal()
        self.helper = client.installed()
        self.modal = modal
        self.confirm = confirm or (lambda dlg: dlg.exec() == QDialog.DialogCode.Accepted)
        self.restart = restart or self._restart
        self.threads = []
        self.shown = []
        self.windows = []
        self._client = None

    def client(self):
        if self._client is None:
            self._client = client.Client()
        return self._client

    def settings(self):
        from nfua_restore import config
        return config.load(self.ctx.root)

    def system_size(self):
        total, free = self.ctx.disk()
        return max(0, total - free)

    def busy(self):
        return any(th.isRunning() for th in self.threads)

    def run(self, fn, done, progress=None):
        th = Call(fn)
        if progress:
            th.progress.connect(progress)
        th.done.connect(done)
        th.finished.connect(lambda: self.threads.remove(th) if th in self.threads else None)
        self.threads.append(th)
        th.start()
        return th

    def show(self, dlg):
        self.shown.append(dlg)
        if self.modal and not isinstance(dlg, Progress):
            dlg.exec()
        else:
            dlg.show()
        return dlg

    def error(self, e):
        words = e.words() if isinstance(e, client.ServiceError) else str(e)
        self.show(Message(self, WIZARD, words, "restore.error", colours()["critical"], name="error"))

    def window(self, w):
        self.windows.append(w)
        remember_place(w)
        w.show()
        widgets.raise_window(w)
        return w

    def open_wizard(self):
        return self.window(Wizard(self))

    def ask_restart(self, m):
        q = Question(self, WIZARD, "The restore to %s runs when the computer starts. Restart now?" % when(m),
                     red=["Save your files and close your programs first."], yes="&Restart now", no="Restart &later",
                     name="restart")
        if self.confirm(q):
            self.restart()
        else:
            self.show(Message(self, WIZARD, "The restore runs at the next start of the computer. To cancel it, open "
                                            "System Restore again.", name="later"))

    def _restart(self):
        from nfua_common import restart as nrestart
        nrestart.launch(["xfce4-session-logout", "--reboot"])


def restyle_for(qapp):
    def restyle(c, m):
        from nfua_common.qt import marks
        fam = fonts.family("ui")
        sz = theme.METRICS["indicator"] * max(1, int(round(qapp.devicePixelRatio())))
        qapp.setStyleSheet(theme.style_sheet(font=fam or None, light=(m == "light"), indicators=True,
                                             **marks.for_sheet(c, sz))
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
    signal.signal(signal.SIGINT, signal.SIG_DFL)          # quit at once on Ctrl+C / SIGTERM (default actions)
    which = argv[0] if argv else "--wizard"
    ctx = info.user_ctx()
    if which == "--after-sign-in":
        r = info.unseen_result(ctx)
        if r is None:
            return 0                                      # the usual case: nothing new, no window
    # X not there yet (--after-sign-in runs at sign-in, maybe before X answers): wait briefly, else exit
    # 75 (EX_TEMPFAIL) with one clear line instead of Qt's abort + core dump; the result stays unseen,
    # so the next sign-in shows it. The autostart entry starts --after-sign-in only once, so after a 75 it
    # starts itself again (displayretry: pause NFUA_RESTORE_DISPLAY_PAUSE, 2 s; at most
    # NFUA_RESTORE_DISPLAY_TRIES, 5, in a row); each new start checks "nothing new" again first
    import nfua_common
    from nfua_common import paths, x11
    nfua_common.require(1, "0.2.38")                      # x11.require_display
    if which == "--after-sign-in":
        from nfua_restore import displayretry
        displayretry.call(lambda: x11.require_display(APP), APP, "NFUA_RESTORE",
                          log_path=paths.cache_dir("restore", "after-sign-in.log"))
    else:
        x11.require_display(APP)                          # a window someone opened: one wait, no new start
    qapp = build()
    app = App(qapp, ctx)
    qapp.setWindowIcon(app.icons.icon("restore.app", 48))
    if which in ("--after-sign-in", "--result-dialog"):
        r = boot.last_result(ctx)
        if r is None:
            print("nfua-restore: no restore has run yet", file=sys.stderr)
            return 1
        if r.get("result_id"):
            info.mark_seen(r)
        dlg = ResultDialog(app, r)
        app.window(dlg)
    elif which == "--create-dialog":
        app.window(CreateDialog(app))
    elif which == "--configure-dialog":
        app.window(ConfigureDialog(app))
    else:
        app.open_wizard()
    qapp.setQuitOnLastWindowClosed(True)
    qapp.exec()
    return leave.leave(0, threads=app.threads)
