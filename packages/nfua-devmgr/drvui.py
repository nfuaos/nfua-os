"""The Drivers view (View > Drivers), the Update Driver and Roll Back flows of the Driver tab, the
red confirmation with the recovery note, and the progress of a change.

The lists come from drivers.py in a worker thread (ubuntu-drivers takes seconds); a change goes
through drvjob.Job (App Installer for packages, fwupd for firmware). Inside a test harness the
real tools never run: without a fake $NFUA_DEVMGR_DRIVERS_ROOT the lists stay empty."""

import os
import threading

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QDialog, QFrame, QGridLayout, QGroupBox,
                             QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QProgressBar,
                             QPushButton, QRadioButton, QScrollArea, QStyle, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)

import drivers
import drvjob
import look as looks

NOT_READ = "Inside a test harness the real driver tools are not run."


def _icon_label(look, which):
    lab = QLabel()
    lab.setPixmap(lab.style().standardIcon(which).pixmap(look.px(32), look.px(32)))
    lab.setAlignment(Qt.AlignmentFlag.AlignTop)
    return lab


def _wrap(text, name=None):
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if name:
        lab.setObjectName(name)
    return lab


def _red(labels):
    for lab in labels:
        lab.setStyleSheet("color:%s;%s" % (looks.C["warn_red"], "font-weight:bold;"
                                           if lab.objectName() == "warn-head" else ""))


# ---------------------------------------------------------------------- the data
class Model(QObject):
    """drivers.state() and drivers.firmware(), each read once in a worker thread on first use."""
    changed = pyqtSignal()
    _got = pyqtSignal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.st = None
        self.fw = None
        self.loading = set()
        self.workers = []
        self._got.connect(self._store)

    def real_tools_allowed(self):
        return not drvjob.in_harness() or bool(os.environ.get("NFUA_DEVMGR_DRIVERS_ROOT")
                                               and os.environ.get("NFUA_DEVMGR_DRIVERS_BIN"))

    def ensure(self, what=("state", "firmware")):
        for w in what:
            if w in self.loading or (self.st if w == "state" else self.fw) is not None:
                continue
            self._load(w)

    def reload(self):
        self.st = self.fw = None
        self.changed.emit()
        self.ensure()

    def _load(self, what):
        self.loading.add(what)
        sig = self._got
        allowed = self.real_tools_allowed()

        def work():
            try:
                if not allowed:
                    res = drivers.empty_state(NOT_READ) if what == "state" else \
                        {"present": False, "devices": [], "error": NOT_READ}
                else:
                    res = drivers.state() if what == "state" else drivers.firmware()
            except Exception as e:                       # a list must always arrive
                why = "%s: %s" % (type(e).__name__, e)
                res = drivers.empty_state(why) if what == "state" else \
                    {"present": False, "devices": [], "error": why}
            sig.emit(what, res)
        th = threading.Thread(target=work, name="drivers-" + what, daemon=True)
        self.workers = [w for w in self.workers if w.is_alive()] + [th]
        th.start()

    def _store(self, what, res):
        self.loading.discard(what)
        if what == "state":
            self.st = res
        else:
            self.fw = res
        self.changed.emit()

    # what the Driver tab and the Action menu ask
    def device(self, dev_id):
        return drivers.device(self.st, dev_id) if self.st else None

    def firmware_for(self, dev):
        return drivers.firmware_for(self.fw, dev) if self.fw else None

    def update_info(self, dev):
        """(enabled, tooltip) of Update Driver for one device."""
        if self.st is None or self.fw is None:
            return False, "Looking for drivers..."
        d = self.device(dev.id) if dev else None
        f = self.firmware_for(dev)
        if d and len(d["choices"]) > 1 or f and f["updates"]:
            return True, "Choose another driver or update the firmware of this device."
        if d or f:
            return True, "Show the driver and firmware of this device."
        return False, "No other driver or firmware is offered for this device."

    def rollback_info(self, dev):
        if self.st is None:
            return False, "Looking for drivers..."
        d = self.device(dev.id) if dev else None
        prev = d.get("previous") if d else None
        if not prev:
            return False, "No earlier driver is known for this device."
        if not prev.get("offered"):
            return False, "%s was used before, but it is no longer offered." % prev["label"]
        g = drvjob.gate() or self.hold()
        if g:
            return False, g
        return True, "Go back to %s (used until %s)." % (prev["label"], prev["date"])

    def hold(self):
        """Why no package change can run now (App Installer / restore points), or None."""
        ui = getattr(self.parent(), "drivers_ui", None)
        if ui is None:
            return "Checking App Installer and restore points..."
        return drvjob.hold_reason(ui.installer, ui.restore)


# ---------------------------------------------------------------------- one device's choices
class ChoiceBox(QGroupBox):
    """A device with the drivers offered for it (radio buttons) and Apply Changes / Roll Back."""

    def __init__(self, win, d, st, display=False, parent=None):
        super().__init__(("Display adapter: " if display else "") + (d["model"] or d["id"]), parent)
        self.win, self.d, self.st = win, d, st
        self.setObjectName("drv-display" if display else "drv-device")
        px = win.look.px
        lay = QVBoxLayout(self)
        m = px(8)
        lay.setContentsMargins(m, m + px(4), m, m)
        lay.setSpacing(px(6))
        g = QGridLayout()
        g.setHorizontalSpacing(px(16))
        g.setVerticalSpacing(px(4))
        rows = [("Driver in use:", d["in_use_label"])]
        if display:
            ld = d.get("loaded")
            if ld:
                rows.append(("Loaded version:", ld["version"] or "Unknown"))
                rows.append(("Kernel modules:", "Open source (MIT / GPL)" if ld["open"] else
                             "Proprietary (closed source)" if ld["open"] is False else "Unknown"))
            rows.append(("Variable refresh:", st["vrr"]["note"]))
            prev = d.get("previous")
            rows.append(("Used before:", ("%s, until %s" % (prev["label"], prev["date"])) if prev else
                         "No earlier driver in apt's history"))
        self.values = {}
        for i, (k, v) in enumerate(rows):
            g.addWidget(QLabel(k), i, 0, Qt.AlignmentFlag.AlignTop)
            lab = _wrap(v)
            g.addWidget(lab, i, 1)
            self.values[k.rstrip(":")] = v
        g.setColumnStretch(1, 1)
        lay.addLayout(g)
        lay.addWidget(QLabel("Drivers the distribution offers for it:"))
        self.group = QButtonGroup(self)
        self.radios = {}
        for c in sorted(d["choices"], key=_order):
            tags = [t for t, on in (("in use", c["in_use"]), ("recommended", c["recommended"]),
                                    ("installed", c["installed"] and not c["in_use"]),
                                    ("free", c.get("free"))) if on]
            r = QRadioButton("%s%s" % (c["label"], ("   (" + ", ".join(tags) + ")") if tags else ""))
            r.setObjectName("choice")
            r.setToolTip("Package %s%s" % (c["package"], (", kernel modules %s" % c["modules"]) if c.get("modules")
                                          else ""))
            r.setChecked(c["in_use"])
            r.toggled.connect(self.sync)
            self.group.addButton(r)
            self.radios[c["package"]] = r
            lay.addWidget(r)
        row = QHBoxLayout()
        self.note = _wrap("")
        row.addWidget(self.note, 1)
        self.rollback = QPushButton("&Roll Back Driver...") if display else None
        if self.rollback is not None:
            self.rollback.clicked.connect(lambda: self.win.drivers_ui.ask_rollback(d["id"], self))
            row.addWidget(self.rollback)
        self.revert = QPushButton("Re&vert")
        self.revert.clicked.connect(self.reset)
        self.apply = QPushButton("&Apply Changes...")
        self.apply.clicked.connect(lambda: self.win.drivers_ui.ask_switch(d["id"], self.picked(), self))
        for b in (self.revert, self.apply):
            row.addWidget(b)
        for b in (self.rollback, self.revert, self.apply):
            if b is not None:
                b.setMinimumWidth(px(75))
        lay.addLayout(row)
        self.sync()

    def picked(self):
        for pkg, r in self.radios.items():
            if r.isChecked():
                return pkg
        return None

    def reset(self):
        for pkg, r in self.radios.items():
            r.setChecked(pkg == self.d["in_use"])
        self.sync()

    def sync(self, *_):
        pkg = self.picked()
        changed = bool(pkg) and pkg != self.d["in_use"]
        g = drvjob.gate() or self.win.drivers.hold()
        self.apply.setEnabled(changed and g is None)
        self.revert.setEnabled(changed)
        self.apply.setToolTip(g or ("Change to %s." % drivers.describe(pkg)["label"] if changed else
                                    "Pick another driver first."))
        if self.rollback is not None:
            on, tip = self.win.drivers.rollback_info(self.win.drivers_ui.fake_dev(self.d["id"]))
            self.rollback.setEnabled(on)
            self.rollback.setToolTip(tip)
        self.note.setText(("A change is made after your confirmation; it is used after a restart."
                           if changed else ""))


def _order(c):
    return (c["family"] != "nvidia", -int(c["branch"] or 0), c["server"], not c["open"])


# ---------------------------------------------------------------------- the Drivers view
class DriversPage(QScrollArea):
    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.setObjectName("drivers-page")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.body = None
        self.boxes = []
        win.drivers.changed.connect(self.fill)
        self.fill()

    def fill(self):
        px = self.win.look.px
        st, fw = self.win.drivers.st, self.win.drivers.fw
        body = QWidget()
        body.setObjectName("drivers-body")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(px(12), px(10), px(12), px(12))
        lay.setSpacing(px(10))
        top = QHBoxLayout()
        head = QLabel("Drivers")
        head.setObjectName("drivers-head")
        head.setFont(self.win.look.font(15))
        top.addWidget(head, 1)
        self.refresh = QPushButton("Read the &lists again")
        self.refresh.clicked.connect(self.win.drivers.reload)
        top.addWidget(self.refresh)
        lay.addLayout(top)
        self.boxes = []
        if st is None:
            lay.addWidget(_wrap("Looking for drivers... (the distribution's driver list takes a few seconds)",
                                "drivers-wait"))
        else:
            disp = st.get("display")
            if disp:
                b = ChoiceBox(self.win, disp, st, display=True)
                self.boxes.append(b)
                lay.addWidget(b)
            others = [d for d in st["devices"] if d is not disp]
            for d in others:
                b = ChoiceBox(self.win, d, st)
                self.boxes.append(b)
                lay.addWidget(b)
            if not disp and not others:
                lay.addWidget(_wrap("No device here has a choice of drivers from the distribution.", "drivers-none"))
            for e in st.get("errors", []):
                lay.addWidget(_wrap(e, "drivers-error"))
        lay.addWidget(self.firmware_box(fw))
        foot = QGroupBox("How changes are made")
        fl = QVBoxLayout(foot)
        fl.setContentsMargins(px(8), px(12), px(8), px(8))
        inst = self.win.drivers_ui.installer
        rs = self.win.drivers_ui.restore
        lines = [("Packages: App Installer (one password, its own undo) - " +
                  ("ready." if inst and inst["jobs"] else (inst or {}).get("why") or "checking...")),
                 "Before any driver change: a restore point (made by App Installer) and, for the display "
                 "adapter, the console recovery note.",
                 "Now: " + (drvjob.hold_reason(inst, rs) or "driver changes can be made."),
                 "Kernel module builds (DKMS): " + (st["dkms"]["note"] if st else "..."),
                 "Firmware: fwupd (it asks for your password itself)."]
        g = drvjob.gate()
        if g:
            lines.append(g)
        for t in lines:
            fl.addWidget(_wrap(t))
        lay.addWidget(foot)
        lay.addStretch(1)
        self.setWidget(body)
        self.body = body

    def firmware_box(self, fw):
        px = self.win.look.px
        box = QGroupBox("Firmware (fwupd)")
        box.setObjectName("drv-firmware")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(px(8), px(12), px(8), px(8))
        self.fw_table = None
        self.fw_button = None
        if fw is None:
            lay.addWidget(_wrap("Reading firmware..."))
            return box
        if fw.get("error"):
            lay.addWidget(_wrap(fw["error"]))
        if not fw["devices"]:
            return box
        t = self.fw_table = QTreeWidget()
        t.setObjectName("table")
        t.setRootIsDecorated(False)
        t.setColumnCount(3)
        t.setHeaderLabels(["Device", "Version", "Update waiting"])
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        for x in fw["devices"]:
            up = x["updates"][0]["version"] if x["updates"] else ("" if x["updatable"] else "Not updatable here")
            it = QTreeWidgetItem([x["name"] + ((" (" + x["vendor"] + ")") if x["vendor"] else ""), x["version"], up])
            it.setData(0, Qt.ItemDataRole.UserRole, x["id"])
            if x["risk"] == "boot-keys" and x["updates"]:
                it.setToolTip(2, "Boot signature list: read the warning before updating.")
            t.addTopLevelItem(it)
        t.setColumnWidth(0, px(330))
        t.setColumnWidth(1, px(110))
        t.setMinimumHeight(px(18) * min(len(fw["devices"]) + 1, 10) + px(8))
        lay.addWidget(t)
        row = QHBoxLayout()
        row.addStretch(1)
        self.fw_button = QPushButton("&Update Firmware...")
        self.fw_button.clicked.connect(lambda: self.win.drivers_ui.ask_firmware(self.fw_selected(), self))
        row.addWidget(self.fw_button)
        lay.addLayout(row)
        t.currentItemChanged.connect(lambda *_: self.sync_fw())
        self.sync_fw()
        return box

    def fw_selected(self):
        it = self.fw_table.currentItem() if self.fw_table else None
        return it.data(0, Qt.ItemDataRole.UserRole) if it else None

    def sync_fw(self):
        fid = self.fw_selected()
        x = next((d for d in (self.win.drivers.fw or {}).get("devices", []) if d["id"] == fid), None)
        g = drvjob.gate()
        on = bool(x and x["updates"]) and g is None
        self.fw_button.setEnabled(on)
        self.fw_button.setToolTip(g or ("Update to %s." % x["updates"][0]["version"] if x and x["updates"]
                                        else "Pick a device with an update waiting."))

    def restyle(self):
        pass


# ---------------------------------------------------------------------- one device (Driver tab)
class UpdateDialog(QDialog):
    """Update Driver for one device: its driver choices (if the distribution offers any) and its
    firmware (if fwupd knows it)."""

    def __init__(self, win, dev, parent=None):
        super().__init__(parent or win)
        self.win, self.dev = win, dev
        self.setObjectName("update-driver")
        self.setWindowTitle("Update Drivers - %s" % dev.name)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        px = win.look.px
        lay = self.lay = QVBoxLayout(self)
        lay.setContentsMargins(px(12), px(12), px(12), px(10))
        lay.setSpacing(px(8))
        self.body = QWidget()
        lay.addWidget(self.body, 1)
        bb = QHBoxLayout()
        bb.addStretch(1)
        self.close_b = QPushButton("&Close")
        self.close_b.setMinimumWidth(px(75))
        self.close_b.setDefault(True)
        self.close_b.clicked.connect(self.accept)
        bb.addWidget(self.close_b)
        lay.addLayout(bb)
        self.setMinimumWidth(px(520))
        win.drivers.changed.connect(self.fill)
        win.drivers.ensure()
        self.fill()

    def fill(self):
        try:
            self.body.objectName()
        except RuntimeError:                    # closed meanwhile
            return
        px = self.win.look.px
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(px(8))
        m = self.win.drivers
        self.choices = None
        self.fw_button = None
        if m.st is None or m.fw is None:
            lay.addWidget(_wrap("Looking for drivers and firmware for this device...", "update-wait"))
        else:
            d = m.device(self.dev.id)
            f = m.firmware_for(self.dev)
            if d:
                self.choices = ChoiceBox(self.win, d, m.st, display=d["display"])
                lay.addWidget(self.choices)
            if f:
                box = QGroupBox("Firmware")
                box.setObjectName("update-firmware")
                bl = QHBoxLayout(box)
                bl.setContentsMargins(px(8), px(12), px(8), px(8))
                up = f["updates"][0]["version"] if f["updates"] else None
                bl.addWidget(_wrap("Version %s%s" % (f["version"] or "unknown", ("; update %s waiting" % up) if up
                                                     else "; no update waiting")), 1)
                self.fw_button = QPushButton("&Update Firmware...")
                g = drvjob.gate()
                self.fw_button.setEnabled(bool(up) and g is None)
                self.fw_button.setToolTip(g or ("Update to %s." % up if up else "No update waiting."))
                self.fw_button.clicked.connect(lambda: self.win.drivers_ui.ask_firmware(f["id"], self))
                bl.addWidget(self.fw_button)
                lay.addWidget(box)
            if not d and not f:
                mod = self.dev.module or self.dev.driver
                lay.addWidget(_wrap("No other driver or firmware is offered for this device. %s" % (
                    ("It uses the kernel's own driver (%s)." % mod) if mod else "It has no driver loaded."),
                    "update-none"))
        old = self.body
        self.lay.replaceWidget(old, body)
        old.deleteLater()
        self.body = body
        self.adjustSize()


# ---------------------------------------------------------------------- confirmation
class ChangeDialog(QDialog):
    """The red confirmation of a driver or firmware change."""

    def __init__(self, look, plan, firmware=False, restore=None, parent=None):
        super().__init__(parent)
        self.setObjectName("confirm-driver")
        self.plan = plan
        px = look.px
        self.setWindowTitle("Update Firmware" if firmware else
                            ("Roll Back Driver" if plan.get("rollback") else "Change Driver"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(12), px(12), px(12), px(10))
        lay.setSpacing(px(8))
        top = QHBoxLayout()
        top.setSpacing(px(12))
        top.addWidget(_icon_label(look, QStyle.StandardPixmap.SP_MessageBoxWarning))
        col = QVBoxLayout()
        col.setSpacing(px(6))
        if firmware:
            text = "Update the firmware of %s from %s to %s?" % (plan["device"], plan["from"] or "?", plan["to"])
        else:
            text = "Change the driver of %s?\n%s  ->  %s" % (plan["device"], plan["from_label"], plan["to_label"])
        self.text = _wrap(text)
        col.addWidget(self.text)
        self.red = []
        if plan["red"]:
            head = QLabel("On this PC:")
            head.setObjectName("warn-head")
            col.addWidget(head)
            self.red.append(head)
            for r in plan["red"]:
                lab = _wrap("•  " + r, "warn-red")
                col.addWidget(lab)
                self.red.append(lab)
        self.note_box = None
        if not firmware:
            pk = []
            if plan["install"]:
                pk.append("Installed: " + ", ".join(plan["install"]))
            if plan["remove"]:
                pk.append("Removed: " + ", ".join(plan["remove"]))
            for act in plan.get("system_actions") or ():
                pk.append(act)
            pkl = _wrap("\n".join(pk) or "No package changes.", "packages")
            col.addWidget(pkl)
            col.addWidget(_wrap("A restore point is made first (App Installer makes it before any package "
                                "changes).", "restore"))
            if plan.get("display"):
                col.addWidget(QLabel("Recovery note (saved before anything changes):"))
                self.note_box = QPlainTextEdit(plan["recovery"])
                self.note_box.setObjectName("recovery")
                self.note_box.setReadOnly(True)
                self.note_box.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
                self.note_box.setMinimumHeight(px(150))
                col.addWidget(self.note_box)
                cp = QPushButton("&Copy the note")
                cp.clicked.connect(lambda: QGuiApplication.clipboard().setText(plan["recovery"]))
                r = QHBoxLayout()
                r.addWidget(cp)
                r.addStretch(1)
                col.addLayout(r)
            col.addWidget(_wrap("App Installer asks for your password next. The new driver is used after a restart."))
        else:
            col.addWidget(_wrap("fwupd asks for your password next."))
        col.addStretch(1)
        top.addLayout(col, 1)
        lay.addLayout(top)
        bb = QHBoxLayout()
        bb.addStretch(1)
        self.yes = QPushButton("&Update" if firmware else "C&hange Driver")
        self.no = QPushButton("&Cancel")
        for b in (self.yes, self.no):
            b.setMinimumWidth(px(75))
            bb.addWidget(b)
        self.yes.clicked.connect(self.accept)
        self.no.clicked.connect(self.reject)
        self.yes.setAutoDefault(False)
        self.no.setDefault(True)
        self.no.setFocus()
        lay.addLayout(bb)
        self.setFixedWidth(px(520))
        self.restyle()

    def showEvent(self, ev):
        super().showEvent(ev)
        h = self.layout().totalHeightForWidth(self.width())      # wrapped lines: no empty strip below
        if h > 0:
            self.resize(self.width(), h)

    def restyle(self):
        _red(self.red)



class ProgressDialog(QDialog):
    def __init__(self, look, title, parent=None):
        super().__init__(parent)
        self.setObjectName("driver-progress")
        self.setWindowTitle(title)
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(12), px(12), px(12), px(10))
        self.label = _wrap("Starting...")
        lay.addWidget(self.label)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        lay.addWidget(self.bar)
        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(px(120))
        lay.addWidget(self.log)
        bb = QHBoxLayout()
        bb.addStretch(1)
        self.cancel = QPushButton("&Cancel")
        self.close_b = QPushButton("&Close")
        self.close_b.setEnabled(False)
        self.close_b.clicked.connect(self.accept)
        for b in (self.cancel, self.close_b):
            b.setMinimumWidth(px(75))
            bb.addWidget(b)
        lay.addLayout(bb)
        self.setFixedWidth(px(480))

    def event_in(self, ev):
        msg = ev.get("message") or ""
        if msg:
            self.log.appendPlainText(msg)
        if ev.get("phase") == "finished":
            self.label.setText(msg)
            self.bar.setRange(0, 100)
            self.bar.setValue(100 if ev.get("ok") else 0)
            self.cancel.setEnabled(False)
            self.close_b.setEnabled(True)
            self.close_b.setDefault(True)
            return
        if msg and ev.get("phase") != "output":
            self.label.setText(msg)
        p = ev.get("percent")
        if isinstance(p, (int, float)):
            self.bar.setRange(0, 100)
            self.bar.setValue(int(p))


# ---------------------------------------------------------------------- the flows
class _Relay(QObject):
    event = pyqtSignal(object)


class _Dev:
    def __init__(self, id):
        self.id, self.name, self.props = id, "", {}


class DriversUI(QObject):
    """One per window: asks, confirms, runs and reports driver / firmware changes."""
    finished = pyqtSignal(str, str)            # kind, message
    probed = pyqtSignal()                      # App Installer / nfua-restore checked

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.installer = None
        self.restore = None
        self.job = None
        self.dialog = None
        self.progress = None
        self.history = []
        self.workers = []
        self._relay = _Relay()
        self._relay.event.connect(self._event)
        self.probed.connect(self._after_probe)
        self._probe()

    def fake_dev(self, dev_id):
        return _Dev(dev_id)

    def _probe(self):
        """App Installer and nfua-restore: can they do their part? (child processes, worker thread)"""
        if not self.win.drivers.real_tools_allowed():
            self.installer = {"path": None, "jobs": False, "why": NOT_READ}
            self.restore = {"path": None, "enabled": False, "why": NOT_READ}
            return

        sig = self.probed

        def work():
            self.installer = drvjob.installer()
            self.restore = drvjob.restore()
            sig.emit()
        th = threading.Thread(target=work, name="drivers-probe", daemon=True)
        self.workers.append(th)
        th.start()

    def _after_probe(self):
        if self.win.drivers_page is not None:
            self.win.drivers_page.fill()
        self.win.drivers_changed()

    def busy(self):
        return self.job is not None

    def _refused(self, title, text):
        self.history.append((title, "refused", text))
        self.finished.emit("refused", text)
        if os.environ.get("NFUA_DEVMGR_NO_MESSAGES"):
            return
        box = QMessageBox(QMessageBox.Icon.Warning, title, text, QMessageBox.StandardButton.Ok, self.win)
        box.setObjectName("driver-refused")
        box.open()
        self.box = box

    def ask_switch(self, dev_id, target, parent=None):
        st = self.win.drivers.st
        if not st or not target:
            return None
        return self._confirm(drivers.plan_switch(st, dev_id, target), parent)

    def ask_rollback(self, dev_id, parent=None):
        st = self.win.drivers.st
        if not st:
            return None
        return self._confirm(drivers.plan_rollback(st, dev_id), parent)

    def ask_firmware(self, fw_id, parent=None):
        fw = self.win.drivers.fw
        if not fw or not fw_id:
            return None
        return self._confirm(drivers.plan_firmware(fw, fw_id), parent, firmware=True)

    def _confirm(self, plan, parent, firmware=False, accept_remove=None):
        title = "Update Firmware" if firmware else "Change Driver"
        why = drvjob.gate() or plan.get("refused")
        if not why and self.busy():
            why = "Another driver change is still running."
        if not why and not firmware:
            why = drvjob.hold_reason(self.installer, self.restore)
        if why:
            self._refused(title, why)
            return None
        dlg = self.dialog = ChangeDialog(self.win.look, plan, firmware=firmware, restore=self.restore,
                                         parent=parent or self.win)
        dlg.finished.connect(lambda r, p=plan, f=firmware, a=accept_remove: self._answered(r, p, f, a))
        dlg.open()
        return dlg

    def _answered(self, r, plan, firmware, accept_remove):
        self.dialog = None
        what = ("firmware %s" if firmware else "driver %s") % plan["device"]
        if r != QDialog.DialogCode.Accepted:
            drvjob.log_change(what, "cancelled")
            return
        self.start(plan, firmware, accept_remove)

    def start(self, plan, firmware=False, accept_remove=None):
        self.progress = ProgressDialog(self.win.look, "Update Firmware" if firmware else "Change Driver", self.win)
        relay = self._relay
        self.job = drvjob.Job(lambda ev: relay.event.emit(ev))
        self.job.plan, self.job.firmware = plan, firmware
        self.progress.cancel.clicked.connect(self.job.cancel)
        self.progress.open()
        if firmware:
            self.job.start_firmware(plan)
        else:
            self.job.start_switch(plan, accept_remove=accept_remove)
        self.workers = [w for w in self.workers if w.is_alive()] + [self.job.thread]
        self.win.statusBar().showMessage("Driver change running...")

    def _event(self, ev):
        if self.progress is not None:
            self.progress.event_in(ev)
        if ev.get("phase") != "finished":
            return
        job, self.job = self.job, None
        self.win.statusBar().clearMessage()
        kind, msg = ev.get("kind"), ev.get("message", "")
        self.history.append(("firmware" if job.firmware else "driver", kind, msg))
        self.finished.emit(kind, msg)
        if kind == "confirm" and ev.get("unaccepted"):
            more = ev["unaccepted"]
            if os.environ.get("NFUA_DEVMGR_NO_MESSAGES"):
                return
            box = QMessageBox(QMessageBox.Icon.Warning, "Change Driver",
                              "App Installer would also remove: %s.\nRemove them too?" % ", ".join(more),
                              QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self.win)
            box.setObjectName("driver-more")
            box.setDefaultButton(QMessageBox.StandardButton.No)
            box.finished.connect(lambda r, p=job.plan, m=more: r == QMessageBox.StandardButton.Yes and
                                 self.start(p, False, list(p["remove"]) + list(m)))
            box.open()
            self.box = box
        if kind == "done":
            self.win.drivers.reload()

    def stop(self):
        if self.job is not None:
            self.job.cancel()
