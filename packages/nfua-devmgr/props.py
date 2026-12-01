"""The device Properties dialog (General / Driver / Details / Events / Resources) and the
Driver File Details dialog. Update Driver and Roll Back Driver open the driver flows (drvui.py),
Disable / Enable the root helper's (disable.py); Uninstall stays greyed out."""

import threading

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFrame, QGridLayout,
                             QGroupBox, QHBoxLayout, QLabel, QListWidget, QMenu,
                             QPlainTextEdit, QPushButton, QTabWidget, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

import hw
import icons

WORKERS = []        # kernel-log readers of the open dialogs (ended by leave.leave at exit)
READ_ONLY_TIP = "Not available: Device Manager does not remove devices or add legacy hardware."


def device_icon_key(dev):
    return dev.icon or dev.category


class _Relay(QObject):
    done = pyqtSignal(object)


def header(look, dev, parent):
    """Big icon + device name, the top of every tab."""
    w = QWidget(parent)
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(look.px(18))
    ic = QLabel()
    ic.setObjectName("devmgr_header_icon")
    ic._devmgr_icon = (device_icon_key(dev), look.px(32), icons.mark(dev))
    paint_header_icon(ic)
    ic.setFixedSize(look.px(32), look.px(32))
    name = QLabel(dev.name)
    name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    lay.addWidget(ic)
    lay.addWidget(name, 1)
    return w


def paint_header_icon(label):
    key, size, warn = label._devmgr_icon
    label.setPixmap(icons.icon(key, size, warn=warn).pixmap(size))


def restyle_icons(dlg):
    """Repaint the device icons of an open dialog in the mode now in force (X4: a live theme switch)."""
    for label in dlg.findChildren(QLabel, "devmgr_header_icon"):
        if getattr(label, "_devmgr_icon", None):
            paint_header_icon(label)


def rule(look):
    f = QFrame()
    f.setObjectName("rule")
    f.setFixedHeight(max(1, look.px(1)))
    return f


def page(look):
    w = QWidget()
    w.setObjectName("page")
    lay = QVBoxLayout(w)
    m = look.px(10)
    lay.setContentsMargins(m, m, m, m)
    lay.setSpacing(look.px(10))
    return w, lay


class PropertiesDialog(QDialog):
    def __init__(self, look, scan, dev, parent=None):
        super().__init__(parent)
        self.look, self.scan, self.dev = look, scan, dev
        self.setWindowTitle("%s Properties" % dev.name)
        self.setObjectName("properties")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(7), px(7), px(7), px(7))
        lay.setSpacing(px(7))
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self.tabs.addTab(self.general_tab(), "General")
        self.tabs.addTab(self.driver_tab(), "Driver")
        self.tabs.addTab(self.details_tab(), "Details")
        if dev.resources:
            self.tabs.addTab(self.resources_tab(), "Resources")
        strip = QHBoxLayout()
        strip.addStretch(1)
        self.ok = QPushButton("OK")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self.reject)
        for b in (self.ok, self.cancel):
            b.setMinimumWidth(px(75))
            strip.addWidget(b)
        lay.addLayout(strip)
        self.resize(px(410), px(470))
        self.events = None
        self._relay = _Relay()
        self._relay.done.connect(self._events_ready)
        self.load_events()

    # ---------------------------------------------------------------- General
    def general_tab(self):
        w, lay = page(self.look)
        lay.addWidget(header(self.look, self.dev, w))
        lay.addWidget(rule(self.look))
        g = QGridLayout()
        g.setHorizontalSpacing(self.look.px(20))
        g.setVerticalSpacing(self.look.px(6))
        rows = [("Device type:", self.dev.category_name), ("Manufacturer:", self.dev.manufacturer),
                ("Location:", self.dev.location or "Unknown")]
        self.general_values = {}
        for i, (k, v) in enumerate(rows):
            g.addWidget(QLabel(k), i, 0, Qt.AlignmentFlag.AlignTop)
            lab = QLabel(v)
            lab.setWordWrap(True)
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            g.addWidget(lab, i, 1)
            self.general_values[k.rstrip(":")] = v
        g.setColumnStretch(1, 1)
        lay.addLayout(g)
        box = QGroupBox("Device status")
        bl = QVBoxLayout(box)
        m = self.look.px(8)
        bl.setContentsMargins(m, m + self.look.px(4), m, m)
        self.status_box = QPlainTextEdit()
        self.status_box.setReadOnly(True)
        text = self.dev.status_text
        if self.dev.problem and self.dev.problem[0] == 28:
            text += "\n\nThere is no driver for this device on this system (no kernel module " \
                    "claims it). Update Driver on the Driver tab lists what the distribution " \
                    "offers for it."
        self.status_box.setPlainText(text)
        bl.addWidget(self.status_box)
        lay.addWidget(box, 1)
        return w

    # ---------------------------------------------------------------- Driver
    def driver_tab(self):
        w, lay = page(self.look)
        lay.addWidget(header(self.look, self.dev, w))
        lay.addWidget(rule(self.look))
        self.drv = hw.driver_info(self.scan, self.dev)
        d = self.drv
        g = QGridLayout()
        g.setHorizontalSpacing(self.look.px(20))
        g.setVerticalSpacing(self.look.px(6))
        if d["none"]:
            rows = [("Driver Provider:", "Not available"), ("Driver Date:", "Not available"),
                    ("Driver Version:", "Not available"), ("Digital Signer:", "Not available")]
        else:
            rows = [("Driver Provider:", d["provider"] or "Unknown"),
                    ("Driver Date:", d["date"] or "Not available"),
                    ("Driver Version:", d["version"] or "Not available"),
                    ("Digital Signer:", d["signer"] or ("Not digitally signed" if not d["builtin"]
                                                         else "Part of the signed kernel image"))]
            rows.insert(0, ("Driver:", "%s%s" % (d["name"], ("  (module %s)" % d["module"])
                                                  if d["module"] and d["module"] != d["name"] else "")))
        self.driver_values = {}
        for i, (k, v) in enumerate(rows):
            g.addWidget(QLabel(k), i, 0)
            lab = QLabel(v)
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            g.addWidget(lab, i, 1)
            self.driver_values[k.rstrip(":")] = v
        g.setColumnStretch(1, 1)
        lay.addLayout(g)
        lay.addSpacing(self.look.px(6))
        self.driver_buttons = {}
        rows = [("Driver &Details", "View details about the installed driver files.", True),
                ("&Update Driver", "Choose another driver or update the firmware of this device.", True),
                ("&Roll Back Driver", "If the device fails after a driver change, go back to the "
                                      "driver it used before.", True),
                ("D&isable Device", "Disable the device.", False),
                ("U&ninstall Device", "Uninstall the device from the system (Advanced).", False)]
        bg = QGridLayout()
        bg.setHorizontalSpacing(self.look.px(12))
        bg.setVerticalSpacing(self.look.px(8))
        for i, (t, desc, on) in enumerate(rows):
            b = QPushButton(t)
            b.setMinimumWidth(self.look.px(110))
            b.setEnabled(on and (not d["none"] or t == "&Update Driver"))
            if not on:
                b.setToolTip(READ_ONLY_TIP)
            lab = QLabel(desc)
            lab.setWordWrap(True)
            lab.setEnabled(on)
            bg.addWidget(b, i, 0, Qt.AlignmentFlag.AlignTop)
            bg.addWidget(lab, i, 1)
            self.driver_buttons[t.replace("&", "")] = b
        bg.setColumnStretch(1, 1)
        self.driver_buttons["Driver Details"].clicked.connect(self.open_driver_details)
        self.disable_button = self.driver_buttons["Disable Device"]
        self.disable_label = bg.itemAtPosition(3, 1).widget()
        self.disable_button.clicked.connect(self.toggle_device)
        self.update_button = self.driver_buttons["Update Driver"]
        self.rollback_button = self.driver_buttons["Roll Back Driver"]
        self.update_label = bg.itemAtPosition(1, 1).widget()
        self.rollback_label = bg.itemAtPosition(2, 1).widget()
        self.update_button.clicked.connect(self.update_driver)
        self.rollback_button.clicked.connect(self.roll_back)
        self.sync_disable_button()
        self.sync_driver_buttons()
        lay.addLayout(bg)
        lay.addStretch(1)
        if d["none"]:
            note = QLabel("No driver files are required or have been loaded for this device.")
            note.setWordWrap(True)
            lay.insertWidget(3, note)
        return w

    def sync_disable_button(self):
        """Disable Device / Enable Device, as the window's Action menu says it."""
        ch = getattr(self.parent(), "changer", None)
        if ch is None:
            return
        cur = self.scan.devices.get(self.dev.id) if self.scan else None
        on, word, tip, _a = ch.info(cur or self.dev)
        self.disable_button.setText("D&isable Device" if word == "Disable" else "En&able Device")
        self.disable_button.setEnabled(on)
        self.disable_button.setToolTip(tip)
        self.disable_label.setText("Disable the device." if word == "Disable" else "Enable the device.")
        self.disable_label.setEnabled(on)

    def sync_driver_buttons(self):
        """Update Driver / Roll Back Driver: what the window's driver lists say about this device."""
        m = getattr(self.parent(), "drivers", None)
        if m is None:
            for b in (self.update_button, self.rollback_button):
                b.setEnabled(False)
            return
        m.ensure()
        for b, lab, (on, tip) in ((self.update_button, self.update_label, m.update_info(self.dev)),
                                  (self.rollback_button, self.rollback_label, m.rollback_info(self.dev))):
            b.setEnabled(on)
            b.setToolTip(tip)
            lab.setEnabled(on)

    def update_driver(self):
        win = self.parent()
        if hasattr(win, "update_driver"):
            self.update_dialog = win.update_driver(self.dev)

    def roll_back(self):
        win = self.parent()
        ui = getattr(win, "drivers_ui", None)
        if ui is not None:
            ui.ask_rollback(self.dev.id, self)

    def toggle_device(self):
        ch = getattr(self.parent(), "changer", None)
        if ch is not None:
            ch.request(self.dev, parent=self)

    def open_driver_details(self):
        dlg = DriverDetailsDialog(self.look, self.dev, self.drv, self)
        dlg.setModal(True)
        dlg.show()
        self.driver_details = dlg

    # ---------------------------------------------------------------- Details
    def details_tab(self):
        w, lay = page(self.look)
        lay.addWidget(header(self.look, self.dev, w))
        lay.addWidget(QLabel("Property"))
        self.rows = hw.details(self.scan, self.dev)
        self.prop = QComboBox()
        self.prop.setMaxVisibleItems(20)
        for k, _v in self.rows:
            self.prop.addItem(k)
        lay.addWidget(self.prop)
        lay.addWidget(QLabel("Value"))
        self.values = QListWidget()
        self.values.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.values.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.values.customContextMenuRequested.connect(self.values_menu)
        lay.addWidget(self.values, 1)
        self.prop.currentIndexChanged.connect(self.show_property)
        QShortcut(QKeySequence.StandardKey.Copy, self.values, self.copy_values,
                  context=Qt.ShortcutContext.WidgetShortcut)
        self.show_property(0)
        return w

    def show_property(self, i):
        self.values.clear()
        if 0 <= i < len(self.rows):
            for v in self.rows[i][1]:
                self.values.addItem(str(v))
            if self.values.count():
                self.values.setCurrentRow(0)

    def select_property(self, name):
        for i, (k, _v) in enumerate(self.rows):
            if k == name:
                self.prop.setCurrentIndex(i)
                return True
        return False

    def copy_values(self):
        items = self.values.selectedItems() or ([self.values.currentItem()] if self.values.currentItem() else [])
        text = "\n".join(i.text() for i in items)
        QGuiApplication.clipboard().setText(text)
        return text

    def values_menu(self, pos):
        m = QMenu(self)
        m.addAction("Copy", self.copy_values)
        m.addAction("Select All", self.values.selectAll)
        m.exec(self.values.viewport().mapToGlobal(pos))

    # ---------------------------------------------------------------- Resources
    def resources_tab(self):
        w, lay = page(self.look)
        lay.addWidget(header(self.look, self.dev, w))
        lay.addWidget(QLabel("Resource settings:"))
        t = QTreeWidget()
        t.setObjectName("table")
        t.setRootIsDecorated(False)
        t.setHeaderLabels(["Resource type", "Setting"])
        t.setColumnWidth(0, self.look.px(120))
        for kind, text in self.dev.resources:
            it = QTreeWidgetItem([kind, text])
            t.addTopLevelItem(it)
        self.resources = t
        lay.addWidget(t, 1)
        lay.addWidget(QLabel("Setting based on:   Current configuration"))
        lay.addWidget(QLabel("Conflicting device list:"))
        c = QPlainTextEdit("No conflicts.")
        c.setReadOnly(True)
        c.setMaximumHeight(self.look.px(60))
        lay.addWidget(c)
        return w

    # ---------------------------------------------------------------- Events
    def load_events(self):
        pat = hw.events_pattern(self.dev)
        if not pat:
            return
        relay = self._relay

        def work():
            try:
                lines = self.scan.src.kernel_log(pat)
            except Exception:              # the log is a bonus: never break the dialog
                lines = []
            try:
                relay.done.emit(lines)
            except RuntimeError:
                pass

        self._thread = threading.Thread(target=work, daemon=True)
        WORKERS[:] = [w for w in WORKERS if w.is_alive()] + [self._thread]
        self._thread.start()

    def _events_ready(self, lines):
        if not lines:
            return
        w, lay = page(self.look)
        lay.addWidget(header(self.look, self.dev, w))
        t = QTreeWidget()
        t.setObjectName("table")
        t.setRootIsDecorated(False)
        t.setHeaderLabels(["Timestamp", "Description"])
        t.setColumnWidth(0, self.look.px(150))
        for ts, text in reversed(lines):
            QTreeWidgetItem(t, [hw.log_time(ts), text])
        lay.addWidget(t, 1)
        lay.addWidget(QLabel("Information"))
        info = QPlainTextEdit()
        info.setReadOnly(True)
        info.setMaximumHeight(self.look.px(90))
        lay.addWidget(info)
        t.currentItemChanged.connect(lambda cur, _p: info.setPlainText(
            "%s\n%s" % (cur.text(0), cur.text(1)) if cur else ""))
        if t.topLevelItemCount():
            t.setCurrentItem(t.topLevelItem(0))
        lay.addWidget(QLabel("Kernel log of this boot (journalctl -k), newest first."))
        idx = 3
        self.tabs.insertTab(idx, w, "Events")
        self.events = t


class DriverDetailsDialog(QDialog):
    def __init__(self, look, dev, drv, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Driver File Details")
        px = look.px
        lay = QVBoxLayout(self)
        m = px(10)
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(px(8))
        lay.addWidget(header(look, dev, self))
        lay.addWidget(QLabel("Driver files:"))
        self.files = QListWidget()
        for fn, _desc in drv["files"] or []:
            self.files.addItem(fn)
        lay.addWidget(self.files, 1)
        g = QGridLayout()
        g.setHorizontalSpacing(px(20))
        self.values = {"Provider": drv["provider"] or "Unknown",
                       "File version": drv["version"] or "Not available",
                       "Description": "",
                       "License": drv.get("license") or "Not available",
                       "Digital Signer": drv["signer"] or "Not digitally signed"}
        self.labels = {}
        for i, k in enumerate(self.values):
            g.addWidget(QLabel(k + ":"), i, 0)
            lab = QLabel(self.values[k])
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lab.setWordWrap(True)
            g.addWidget(lab, i, 1)
            self.labels[k] = lab
        g.setColumnStretch(1, 1)
        lay.addLayout(g)
        descs = dict(drv["files"] or [])

        def pick(row):
            it = self.files.item(row)
            self.labels["Description"].setText(descs.get(it.text(), "") if it else "")
        self.files.currentRowChanged.connect(pick)
        if self.files.count():
            self.files.setCurrentRow(0)
        strip = QHBoxLayout()
        strip.addStretch(1)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.setMinimumWidth(px(75))
        self.ok = ok
        ok.clicked.connect(self.accept)
        strip.addWidget(ok)
        lay.addLayout(strip)
        self.resize(px(380), px(400))
