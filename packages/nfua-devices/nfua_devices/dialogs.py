"""The page's dialogs: Properties (General + Hardware, which hands over to Device Manager),
Troubleshoot (read-only checks with plain answers), the print queue ("See what's printing"),
Printing preferences, Add a device (Bluetooth through BlueZ) and Add a printer (CUPS).

Every dialog is modeless and kept in `win.dialogs` (one per tile and kind; a second open
raises it). Changes go through win.change() (worker thread, gate, polkit)."""

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                             QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMainWindow, QMenu, QPushButton, QStackedWidget, QTabWidget, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

from nfua_common import fmt
from nfua_common.qt import widgets

from nfua_devices import TITLE, actions, bluez, cups, troubleshoot


def _alive(obj, fn):
    """FN, run only while the Qt object OBJ still exists: a dialog closed (WA_DeleteOnClose) while
    its worker runs must not get the late answer (a deleted object raises, which ends a PyQt program)."""
    def call(*a):
        if not sip.isdeleted(obj):
            return fn(*a)
        return None
    return call


def _mn(text):
    """Text from the system shown on a label with a buddy, a button or a menu: & is a character there,
    never an access key."""
    return str(text).replace("&", "&&")


def _keep(win, key, make):
    d = win.dialogs.get(key)
    if d is not None:
        try:
            d.show()
            widgets.raise_window(d)
            return d
        except RuntimeError:
            pass
    d = make()
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    d.destroyed.connect(lambda *_a: win.dialogs.pop(key, None))
    win.dialogs[key] = d
    d.show()
    widgets.raise_window(d)
    return d


def _ok_row(dialog, ok_text="OK", cancel=True):
    bb = QDialogButtonBox()
    ok = bb.addButton(ok_text, QDialogButtonBox.ButtonRole.AcceptRole)
    if cancel:
        bb.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
    bb.accepted.connect(dialog.accept)
    bb.rejected.connect(dialog.reject)
    return bb, ok


# ------------------------------------------------------------------ Properties
class Properties(QDialog):
    def __init__(self, win, t):
        super().__init__(win)
        self.win, self.t = win, t
        px = win.look.px
        self.setWindowTitle("%s Properties" % t.name)
        self.resize(px(400), px(440))
        v = QVBoxLayout(self)
        self.tabs = QTabWidget()
        v.addWidget(self.tabs)
        # General
        g = QWidget()
        gl = QVBoxLayout(g)
        head = QHBoxLayout()
        pic = QLabel()
        pic.setPixmap(win.pics.get(t.slot, px(48), t.default, bool(t.problem)))
        head.addWidget(pic)
        name = QLabel(t.name)
        name.setFont(win.look.font(15))
        head.addWidget(name, 1)
        gl.addLayout(head)
        form = QFormLayout()
        rows = [("Category", t.category)] + list(t.details) + [("Status", t.status)]
        seen = set()
        for k, val in rows:
            if k in seen or not val:
                continue
            seen.add(k)
            lab = QLabel(val)
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lab.setWordWrap(True)
            form.addRow("%s:" % _mn(k), lab)
        gl.addLayout(form)
        if "prefs" in t.actions:
            b = QPushButton("Printing &preferences...")
            b.clicked.connect(lambda: open_prefs(win, t))
            gl.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        gl.addStretch(1)
        self.tabs.addTab(g, "General")
        # Hardware: the device's functions, handed over to Device Manager
        if t.functions or t.devpath or t.kind == "computer":
            hw = QWidget()
            hl = QVBoxLayout(hw)
            hl.addWidget(QLabel("Device functions:"))
            self.funcs = QTreeWidget()
            self.funcs.setHeaderLabels(["Name", "Type"])
            self.funcs.setRootIsDecorated(False)
            for cat, n in t.functions:
                QTreeWidgetItem(self.funcs, [n, cat])
            if not t.functions:
                QTreeWidgetItem(self.funcs, [t.name, t.category])
            self.funcs.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            hl.addWidget(self.funcs, 1)
            info = QFormLayout()
            info.addRow("Status:", QLabel(t.status))
            if t.devpath:
                loc = QLabel(t.devpath)
                loc.setWordWrap(True)
                info.addRow("Location:", loc)
            hl.addLayout(info)
            self.devmgr_btn = QPushButton("&Device Manager properties" if t.devpath else "Open &Device Manager")
            self.devmgr_btn.clicked.connect(lambda: win.open_devmgr(t.devpath))
            hl.addWidget(self.devmgr_btn, 0, Qt.AlignmentFlag.AlignRight)
            self.tabs.addTab(hw, "Hardware")
        bb, _ok = _ok_row(self, cancel=False)
        v.addWidget(bb)


def open_properties(win, t):
    return _keep(win, ("properties", t.id), lambda: Properties(win, t))


# ------------------------------------------------------------------ Troubleshoot
class Troubleshoot(QDialog):
    def __init__(self, win, t):
        super().__init__(win)
        px = win.look.px
        self.setWindowTitle("Troubleshoot %s" % t.name)
        self.resize(px(460), px(320))
        v = QVBoxLayout(self)
        v.addWidget(QLabel("These checks only look; they change nothing."))
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["Check", "Answer"])
        self.list.setRootIsDecorated(False)
        self.list.setWordWrap(True)
        self.results = troubleshoot.checks(t, win.page)
        for r in self.results:
            it = QTreeWidgetItem(self.list, [("✔ " if r["ok"] else "✖ ") + r["check"], r["answer"]])
            it.setToolTip(1, r["answer"])
        self.list.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        v.addWidget(self.list, 1)
        bad = [r for r in self.results if not r["ok"]]
        self.summary = QLabel(("Found %d problem%s. %s" % (len(bad), "" if len(bad) == 1 else "s", bad[0]["answer"]))
                              if bad else "No problems were found.")
        self.summary.setWordWrap(True)
        v.addWidget(self.summary)
        bb, _ok = _ok_row(self, "Close", cancel=False)
        v.addWidget(bb)


def open_troubleshoot(win, t):
    return _keep(win, ("troubleshoot", t.id), lambda: Troubleshoot(win, t))


# ------------------------------------------------------------------ See what's printing
class Queue(QMainWindow):
    COLS = ["Document Name", "Status", "Owner", "Size", "Submitted"]

    def __init__(self, win, t):
        super().__init__(win)
        self.win, self.t = win, t
        self.name = t.ref["queue"]["name"]
        px = win.look.px
        self.resize(px(620), px(260))
        mb = self.menuBar()
        pm = mb.addMenu("&Printer")
        self.a_default = pm.addAction("Set As De&fault Printer", lambda: win.change("set-default", self.tile(),
                                                                                     after=self.reload))
        pm.addAction("Printing Pr&eferences...", lambda: open_prefs(win, self.tile()))
        pm.addSeparator()
        self.a_pause = pm.addAction("P&ause Printing", self.toggle_pause)
        self.a_pause.setCheckable(True)
        pm.addAction("Cancel All &Documents", self.cancel_all)
        pm.addSeparator()
        pm.addAction("P&roperties", lambda: open_properties(win, self.tile()))
        pm.addSeparator()
        pm.addAction("&Close", self.close)
        dm = mb.addMenu("&Document")
        self.a_hold = dm.addAction("&Pause", lambda: self.job("hold-job"))
        self.a_release = dm.addAction("&Resume", lambda: self.job("release-job"))
        self.a_restart = dm.addAction("Res&tart", lambda: self.job("restart-job"))
        self.a_cancel = dm.addAction("&Cancel", lambda: self.job("cancel-job"))
        self.table = QTreeWidget()
        self.table.setHeaderLabels(self.COLS)
        self.table.setRootIsDecorated(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.job_menu)
        self.table.itemSelectionChanged.connect(self.enable)
        self.setCentralWidget(self.table)
        self.fill(t)

    def tile(self):
        return self.win.page.by_id.get(self.t.id, self.t) if self.win.page else self.t

    def reload(self):
        t = self.tile()
        if t.id in (self.win.page.by_id if self.win.page else {}):
            self.fill(t)
        else:
            self.close()

    def fill(self, t):
        self.t = t
        q = t.ref["queue"]
        paused = q["state"] == 5
        self.setWindowTitle("%s%s" % (t.name, " - Paused" if paused else ""))
        self.a_pause.setChecked(paused)
        self.a_default.setEnabled(not t.default)
        self.a_default.setText("Set As De&fault Printer" + ("  ✔" if t.default else ""))
        self.table.clear()
        for j in q["jobs"]:
            status = "Paused" if j["held"] else ("Printing" if j.get("printing") else "")
            it = QTreeWidgetItem(self.table, [j.get("title") or j["id"], status, j["user"],
                                              fmt.size(j["size"]), j["date"]])
            it.setData(0, Qt.ItemDataRole.UserRole, j)
        n = len(q["jobs"])
        self.statusBar().showMessage("%d document(s) in queue" % n)
        self.enable()

    def selected_job(self):
        its = self.table.selectedItems()
        return its[0].data(0, Qt.ItemDataRole.UserRole) if its else None

    def enable(self):
        j = self.selected_job()
        for a in (self.a_hold, self.a_release, self.a_restart, self.a_cancel):
            a.setEnabled(j is not None)
        if j is not None:
            self.a_hold.setEnabled(not j["held"])
            self.a_release.setEnabled(j["held"])

    def job_menu(self, pos):
        if self.table.itemAt(pos) is None:
            return
        m = QMenu(self)
        for a in (self.a_hold, self.a_release, self.a_restart, None, self.a_cancel):
            if a is None:
                m.addSeparator()
            else:
                m.addAction(a)
        m.popup(self.table.viewport().mapToGlobal(pos))

    def job(self, action):
        j = self.selected_job()
        if j is None:
            return None
        if action == "cancel-job" and not self.win.ask("Are you sure you want to cancel the document %s?" %
                                                       (j.get("title") or j["id"]), "Printers"):
            return None
        return self.win.change(action, None, after=self.reload, job=j["id"])

    def toggle_pause(self):
        paused = self.t.ref["queue"]["state"] == 5
        return self.win.change("resume-printer" if paused else "pause-printer", None, after=self.reload,
                               name=self.name)

    def cancel_all(self):
        if not self.t.ref["queue"]["jobs"]:
            return None
        if self.win.ask("Are you sure you want to cancel all documents of %s?" % self.t.name, "Printers"):
            return self.win.change("cancel-all", None, after=self.reload, name=self.name)
        return None


def open_queue(win, t):
    return _keep(win, ("queue", t.id), lambda: Queue(win, t))


# ------------------------------------------------------------------ Printing preferences
class Prefs(QDialog):
    def __init__(self, win, t):
        super().__init__(win)
        self.win, self.t = win, t
        self.name = t.ref["queue"]["name"]
        self.setWindowTitle("%s Printing Preferences" % t.name)
        v = QVBoxLayout(self)
        self.form = QFormLayout()
        v.addLayout(self.form)
        self.note = QLabel("Reading the printer's options...")
        v.addWidget(self.note)
        bb, self.ok = _ok_row(self)
        self.ok.setEnabled(False)
        v.addWidget(bb)
        self.combos = {}
        win.jobs.run(lambda: cups.options(self.name), _alive(self, self.got))

    def got(self, opts, err):
        if err is not None or not opts:
            self.note.setText("This printer has no options to choose." if err is None else str(err))
            return
        self.note.setText("These choices are yours alone (other users keep theirs).")
        for o in opts:
            c = QComboBox()
            c.addItems(o["choices"])
            if o["current"] in o["choices"]:
                c.setCurrentText(o["current"])
            self.form.addRow("%s:" % _mn(o["label"]), c)       # the label is the combo's buddy
            self.combos[o["key"]] = (c, o["current"])
        self.ok.setEnabled(True)

    def accept(self):
        changed = ["%s=%s" % (k, c.currentText()) for k, (c, was) in self.combos.items() if c.currentText() != was]
        if changed:         # one lpoptions call for all of them (parallel calls would lose changes)
            self.win.change("set-option", None, name=self.name, options=changed)
        super().accept()


def open_prefs(win, t):
    return _keep(win, ("prefs", t.id), lambda: Prefs(win, t))


# ------------------------------------------------------------------ Add a device (Bluetooth)
class AddDevice(QDialog):
    """Choose a device to add: searches with BlueZ while open (one read a second), pairs the
    chosen one. Says plainly when there is no adapter, it is off, or BlueZ does not run."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        px = win.look.px
        self.setWindowTitle("Add a device")
        self.resize(px(520), px(380))
        v = QVBoxLayout(self)
        self.head = QLabel("Choose a device to add to this PC")
        self.head.setFont(win.look.font(15))
        v.addWidget(self.head)
        self.state = QLabel("")
        self.state.setWordWrap(True)
        v.addWidget(self.state)
        self.list = QListWidget()
        self.list.itemSelectionChanged.connect(self.enable)
        self.list.itemDoubleClicked.connect(lambda _i: self.add())
        v.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.power = QPushButton("&Turn on Bluetooth")
        self.power.clicked.connect(self.power_on)
        row.addWidget(self.power)
        row.addStretch(1)
        self.next = QPushButton("&Next")
        self.next.clicked.connect(self.add)
        row.addWidget(self.next)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        v.addLayout(row)
        self.adapter = None
        self.searching = False
        self.working = False
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.read)
        self.read()

    def read(self):
        self.win.jobs.run(bluez.state, _alive(self, self.got))

    def got(self, st, err):
        if err is not None:
            st = {"state": "unreadable", "text": str(err), "adapters": [], "devices": []}
        self.st = st
        s = st["state"]
        if s == "no-service" and self.win.page is not None and self.win.page.bt.get("state") == "no-adapter":
            s = "no-adapter"
        self.adapter = st["adapters"][0]["path"] if st.get("adapters") else None
        self.power.setVisible(s == "off")
        if s == "on":
            if not self.searching:
                self.searching = True
                self.win.jobs.run(lambda: actions.perform("search", adapter=self.adapter), lambda r, e: None)
                self.timer.start()
            self.state.setText("Searching for Bluetooth devices. Make sure your device is turned on and can "
                               "be found (often a button on it starts pairing).")
        else:
            self.timer.stop()
            self.state.setText({"off": "Bluetooth is off. Turn it on to look for devices.",
                                "no-adapter": "This PC has no Bluetooth adapter, so no wireless device can be "
                                              "added. Plug in a Bluetooth adapter and try again.",
                                "no-service": "The Bluetooth service (BlueZ) is not running on this PC.",
                                }.get(s, "Bluetooth cannot be read: %s" % st.get("why", "")))
        keep = self.chosen()
        self.list.clear()
        for d in bluez.found(st):
            it = QListWidgetItem(QIcon(self.win.pics.get(_bt_slot(d), self.win.look.px(32))), "%s\n%s" % (
                d["name"], _kind_label(d)))
            it.setData(Qt.ItemDataRole.UserRole, d)
            self.list.addItem(it)
            if keep and d["path"] == keep["path"]:
                it.setSelected(True)
        self.enable()

    def chosen(self):
        its = self.list.selectedItems()
        return its[0].data(Qt.ItemDataRole.UserRole) if its else None

    def enable(self):
        self.next.setEnabled(self.chosen() is not None and not self.working)

    def power_on(self):
        if self.adapter:
            self.win.change("power-on", None, after=_alive(self, self.read), adapter=self.adapter)

    def add(self):
        d = self.chosen()
        if d is None or self.working:
            return None
        self.timer.stop()
        self.working = True
        self.enable()
        self.state.setText("Connecting to %s..." % d["name"])

        def after():                # paired: the dialog has done its job
            self.done(QDialog.DialogCode.Accepted)

        def failed(err):            # not paired: stay open, say so, look again (the user may retry)
            self.working = False
            self.state.setText("%s could not be added: %s" % (d["name"], err))
            if self.searching:
                self.timer.start()
            self.enable()
        return self.win.change("pair", None, after=_alive(self, after), failed=_alive(self, failed),
                               device=d["path"])

    def done(self, r):
        self.timer.stop()
        if self.searching and self.adapter:
            self.win.jobs.run(lambda: bluez.stop_search(self.adapter), lambda r_, e: None)
            self.searching = False
        super().done(r)


def _bt_slot(d):
    from nfua_devices import model
    return model.KINDS.get(d["kind"], model.KINDS["bluetooth"])[1]


def _kind_label(d):
    from nfua_devices import model
    return model.KINDS.get(d["kind"], model.KINDS["bluetooth"])[0]


def open_add_device(win):
    return _keep(win, ("add_device",), lambda: AddDevice(win))


# ------------------------------------------------------------------ Add a printer
class AddPrinter(QDialog):
    def __init__(self, win, usb_tile=None):
        super().__init__(win)
        self.win = win
        self.usb_tile = usb_tile
        px = win.look.px
        self.setWindowTitle("Add a printer")
        self.resize(px(540), px(400))
        v = QVBoxLayout(self)
        self.pages = QStackedWidget()
        v.addWidget(self.pages, 1)
        # page 1: found printers
        p1 = QWidget()
        l1 = QVBoxLayout(p1)
        self.head = QLabel("Select a printer to add to this PC")
        self.head.setFont(win.look.font(15))
        l1.addWidget(self.head)
        self.state = QLabel("Searching for printers...")
        self.state.setWordWrap(True)
        l1.addWidget(self.state)
        self.list = QListWidget()
        self.list.itemSelectionChanged.connect(self.enable)
        self.list.itemDoubleClicked.connect(lambda _i: self.next_page())
        l1.addWidget(self.list, 1)
        self.manual = QPushButton("The printer that I want isn't &listed")
        self.manual.setFlat(True)
        self.manual.clicked.connect(lambda: self.show_page(1))
        l1.addWidget(self.manual, 0, Qt.AlignmentFlag.AlignLeft)
        self.pages.addWidget(p1)
        # page 2: by address
        p2 = QWidget()
        l2 = QFormLayout(p2)
        l2.addRow(QLabel("Type the printer's address (it must understand driverless printing, as "
                         "almost every network printer made since 2012 does):"))
        self.uri = QLineEdit()
        self.uri.setPlaceholderText("ipp://192.0.2.10/ipp/print")
        self.uri.textChanged.connect(self.enable)
        l2.addRow("&Address:", self.uri)
        self.pages.addWidget(p2)
        # page 3: name
        p3 = QWidget()
        l3 = QFormLayout(p3)
        l3.addRow(QLabel("Type a printer name"))
        self.pname = QLineEdit()
        self.pname.textChanged.connect(self.enable)
        l3.addRow("Printer &name:", self.pname)
        self.default = None
        self.pages.addWidget(p3)
        row = QHBoxLayout()
        row.addStretch(1)
        self.back = QPushButton("&Back")
        self.back.clicked.connect(lambda: self.show_page(0))
        row.addWidget(self.back)
        self.next = QPushButton("&Next")
        self.next.clicked.connect(self.next_page)
        row.addWidget(self.next)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        v.addLayout(row)
        self.choice = None
        self.working = False
        self.show_page(0)
        svc = win.page.printing.get("service") if win.page else "unreadable"
        self.svc = svc
        zc = [{"uri": t.ref["found"]["uri"], "info": t.ref["found"]["name"], "make": t.ref["found"]["model"],
               "scheme": "dnssd"} for t in (win.page.tiles if win.page else []) if "found" in t.ref]
        if svc == "on":
            win.jobs.run(lambda: zc + cups.discover(), _alive(self, self.found))
        elif svc == "off":
            self.found(zc, None)
        else:
            self.state.setText(cups.SERVICE_TEXT.get(svc, ""))
            self.manual.setEnabled(False)

    def found(self, devs, err):
        if err is not None:
            self.state.setText("Searching failed: %s" % err)
            return
        self.list.clear()
        seen, uniq = set(), []
        for d in devs or []:
            k = (d["info"] or d["make"] or d["uri"]).lower()
            if k not in seen and d["uri"] not in seen:
                seen.update((k, d["uri"]))
                uniq.append(d)
        devs = uniq
        for d in devs:
            it = QListWidgetItem(QIcon(self.win.pics.get("devices.printer", self.win.look.px(32))),
                                 "%s\n%s" % (d["info"] or d["make"] or d["uri"], d["uri"]))
            it.setData(Qt.ItemDataRole.UserRole, d)
            self.list.addItem(it)
            if self.usb_tile is not None and self.usb_tile.ref.get("found", {}).get("uri") == d["uri"]:
                it.setSelected(True)
        self.state.setText(("Found %d printer%s." % (len(devs or []), "" if len(devs or []) == 1 else "s")
                            if devs else "No printers were found.") +
                           (" Printing is off: adding a printer turns it on." if self.svc == "off" else ""))
        self.enable()

    def show_page(self, n):
        self.pages.setCurrentIndex(n)
        self.back.setVisible(n > 0)
        self.next.setText("&Add" if n == 2 else "&Next")
        self.enable()

    def enable(self):
        n = self.pages.currentIndex()
        ok = {0: bool(self.list.selectedItems()), 1: "://" in self.uri.text(), 2: bool(self.pname.text().strip())}[n]
        self.next.setEnabled(ok and not self.working)

    def next_page(self):
        n = self.pages.currentIndex()
        if n == 0 and self.list.selectedItems():
            d = self.list.selectedItems()[0].data(Qt.ItemDataRole.UserRole)
            self.choice = d["uri"]
            self.pname.setText(cups.queue_name(d["info"] or d["make"] or "Printer"))
            self.show_page(2)
        elif n == 1 and "://" in self.uri.text():
            self.choice = self.uri.text().strip()
            host = self.choice.split("://", 1)[1].split("/")[0]
            self.pname.setText(cups.queue_name("Printer_" + host))
            self.show_page(2)
        elif n == 2 and not self.working:
            name = cups.queue_name(self.pname.text())
            self.working = True
            self.enable()

            def failed(_err):       # not added (the window told why): stay on this page, Add again
                self.working = False
                self.enable()
            self.win.change("add-printer", None, after=_alive(self, lambda: self.done(QDialog.DialogCode.Accepted)),
                            failed=_alive(self, failed), name=name, uri=self.choice)


def open_add_printer(win, usb_tile=None):
    return _keep(win, ("add_printer",), lambda: AddPrinter(win, usb_tile))


__all__ = ["open_properties", "open_troubleshoot", "open_queue", "open_prefs", "open_add_device",
           "open_add_printer", "TITLE"]
