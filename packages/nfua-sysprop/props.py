"""System Properties (sysdm.cpl): Computer Name, Hardware, Advanced, System Protection, Remote;
the Computer Name/Domain Changes dialog and its More… dialog."""

import os

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QAbstractItemView, QDialog, QGridLayout, QHBoxLayout, QLineEdit, QPushButton, QRadioButton,
                             QCheckBox, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from nfua_common import brand
from nfua_common import fmt

import icons
import restore
import sysbus
import sysinfo
import ui
from sysbus import sp

TABS = ("name", "hardware", "advanced", "protection", "remote")
TAB_TITLES = {"name": "Computer Name", "hardware": "Hardware", "advanced": "Advanced",
              "protection": "System Protection", "remote": "Remote"}
NO_ACCOUNTS = "User Accounts (nfua-accounts) is not installed yet; it will do this once it is."


def page():
    w = QWidget()
    w.setObjectName("tabPage")
    lay = QVBoxLayout(w)
    return w, lay


def text_row(look, text, button):
    row = QHBoxLayout()
    row.setSpacing(look.px(10))
    lab = ui.label(text, wrap=True)
    row.addWidget(lab, 1)
    row.addWidget(button, 0, Qt.AlignmentFlag.AlignBottom)
    return row, lab


def when(t):
    if not t:
        return "never"
    return fmt.datetime(t)


class SystemProperties(QDialog):
    def __init__(self, look, app):
        super().__init__(None)
        self.look = look
        self.app = app
        self.setObjectName("sysprop")
        self.setWindowTitle("System Properties")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.gate = sysbus.gate()
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(7), px(7), px(7), 0)
        lay.setSpacing(0)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("tabs")
        self.tabs.setUsesScrollButtons(False)
        lay.addWidget(self.tabs, 1)
        self.strip = ui.Strip(look, (("ok", "OK"), ("cancel", "Cancel"), ("apply", "&Apply")))
        self.strip.layout().setContentsMargins(0, px(7), 0, px(7))
        lay.addWidget(self.strip)
        self.strip.buttons["ok"].setDefault(True)
        self.strip.buttons["ok"].clicked.connect(self.ok)
        self.strip.buttons["cancel"].clicked.connect(self.reject)
        self.strip.buttons["apply"].clicked.connect(self.apply)
        self.pages = {}
        for key, build in (("name", self.build_name), ("hardware", self.build_hardware),
                           ("advanced", self.build_advanced), ("protection", self.build_protection),
                           ("remote", self.build_remote)):
            w = build()
            w.setObjectName("tab_" + key)
            self.pages[key] = w
            self.tabs.addTab(w, TAB_TITLES[key])
        self.restart_needed = False
        self.refresh_name()
        self.refresh_protection()
        self.update_apply()
        self.setFixedSize(px(420), px(486))

    # ---------------------------------------------------------------- Computer Name
    def build_name(self):
        px = self.look.px
        w, lay = page()
        lay.setContentsMargins(px(12), px(14), px(12), px(12))
        lay.setSpacing(px(10))
        top = QHBoxLayout()
        top.setSpacing(px(12))
        top.addWidget(ui.icon_label(self.look, "computer", 32), 0, Qt.AlignmentFlag.AlignTop)
        top.addWidget(ui.label(brand.OS_NAME + " uses the following information to identify your computer on the network.",
                               wrap=True), 1)
        lay.addLayout(top)
        grid = QGridLayout()
        grid.setHorizontalSpacing(px(10))
        grid.setVerticalSpacing(px(6))
        self.description = QLineEdit()
        grid.addWidget(ui.buddy(ui.label("Computer &description:"), self.description), 0, 0)
        self.description.setObjectName("description")
        self.description.setMaxLength(64)
        grid.addWidget(self.description, 0, 1)
        grid.addWidget(ui.label('For example: "Kitchen Computer" or "Mary\'s Computer".', "dim", wrap=True), 1, 1)
        grid.addWidget(ui.label("Full computer name:"), 2, 0)
        self.full_name = ui.label("", "fullName", select=True)
        grid.addWidget(self.full_name, 2, 1)
        grid.addWidget(ui.label("Workgroup:"), 3, 0)
        self.workgroup = ui.label("", "workgroupValue", select=True)
        grid.addWidget(self.workgroup, 3, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        lay.addSpacing(px(6))
        self.netid = ui.greyed(ui.button(self.look, "&Network ID...", "btn_netid", width=90),
                               "There is no domain on this PC: it is in a workgroup (Samba).")
        row, _ = text_row(self.look, "To use a wizard to join a domain or workgroup, click Network ID.", self.netid)
        lay.addLayout(row)
        self.change = ui.button(self.look, "&Change...", "btn_change", shield=True, width=90)
        self.change.clicked.connect(self.open_change)
        row, _ = text_row(self.look, "To rename this computer or change its domain or workgroup, click Change.",
                          self.change)
        lay.addLayout(row)
        lay.addStretch(1)
        self.pending_row = QWidget()
        pr = QHBoxLayout(self.pending_row)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(px(8))
        pr.addWidget(ui.icon_label(self.look, "warning", 16), 0, Qt.AlignmentFlag.AlignTop)
        self.pending_text = ui.label("", "pendingText", wrap=True)
        pr.addWidget(self.pending_text, 1)
        lay.addWidget(self.pending_row)
        self.tidy = ui.link_button("", "btn_tidy", icon="shield", look=self.look)
        self.tidy.clicked.connect(self.tidy_hosts)
        lay.addWidget(self.tidy, 0, Qt.AlignmentFlag.AlignLeft)
        self.description.textChanged.connect(self.update_apply)
        return w

    def refresh_name(self):
        self.info = sysinfo.computer()
        pretty, err = sysinfo.pretty(self.app.hostnamed)
        self.pretty0 = pretty
        self.pretty_error = err
        self.description.blockSignals(True)
        self.description.setText(pretty)
        self.description.blockSignals(False)
        ui.gate(self.description, self.gate or (None if err is None else
                                                "hostnamed did not answer (%s): the description cannot be changed now" % err))
        self.full_name.setText(self.info["kernel"] or self.info["static"])
        wg = self.info["workgroup"]
        self.workgroup.setText(wg or "WORKGROUP (Samba is not set up)")
        reason = self.gate or self.helper_reason()
        ui.gate(self.change, reason)
        pending = self.info["pending"]
        self.pending_row.setVisible(pending)
        if pending:
            self.pending_text.setText("Changes will take effect after you restart this computer. The new name is "
                                      "%s." % self.info["static"])
        self.tidy.setVisible(self.info["tidy"])
        if self.info["tidy"]:
            self.tidy.setText("Remove the old name %s from /etc/hosts" % ui.amp(self.info["old"]))
            ui.gate(self.tidy, reason)
        self.update_apply()

    def helper_reason(self):
        if not self.app.helper_installed():
            return sysbus.INSTALL_HINT
        return None

    def open_change(self):
        d = NameChanges(self.look, self, self.app, self.info)
        self.app.run(d, lambda r: self.refresh_name() if r else None)

    def tidy_hosts(self):
        self.tidy.setEnabled(False)

        def done(r, e):
            if e is not None:
                self.app.not_changed(self, "System Properties", "/etc/hosts was not changed.", e)
            self.refresh_name()
        ui.Job(self.app.helper.tidy_hosts, done, "tidy", owner=self)

    def description_changed(self):
        return self.description.isEnabled() and self.description.text().strip() != (self.pretty0 or "")

    # ---------------------------------------------------------------- Hardware
    def build_hardware(self):
        px = self.look.px
        w, lay = page()
        lay.setContentsMargins(px(10), px(10), px(10), px(10))
        lay.setSpacing(px(10))
        g, gl = ui.group(self.look, "Device Manager")
        row = QHBoxLayout()
        row.setSpacing(px(10))
        row.addWidget(ui.icon_label(self.look, "devmgr", 32), 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(ui.label("The Device Manager lists all the hardware devices installed on your computer. Use the "
                               "Device Manager to change the properties of any device.", wrap=True), 1)
        gl.addLayout(row)
        self.devmgr = ui.button(self.look, "&Device Manager", "btn_devmgr", width=110)
        self.devmgr.clicked.connect(lambda: self.app.launch("nfua-devmgr"))
        if not sysinfo.tool("nfua-devmgr"):
            ui.greyed(self.devmgr, "Device Manager (nfua-devmgr) is not installed.")
        gl.addWidget(self.devmgr, 0, Qt.AlignmentFlag.AlignRight)
        lay.addWidget(g)
        lay.addStretch(1)
        return w

    # ---------------------------------------------------------------- Advanced
    def build_advanced(self):
        px = self.look.px
        w, lay = page()
        lay.setContentsMargins(px(10), px(10), px(10), px(10))
        lay.setSpacing(px(8))
        lay.addWidget(ui.label("You must be logged on as an Administrator to make most of these changes.", wrap=True))
        for key, title, text, cb in (
                ("perf", "Performance", "Visual effects, processor scheduling, memory usage, and virtual memory",
                 lambda: self.app.open_dialog("performance", self)),
                ("profiles", "User Profiles", "Desktop settings related to your sign-in",
                 lambda: self.app.open_dialog("profiles", self)),
                ("startup", "Startup and Recovery", "System startup, system failure, and debugging information",
                 lambda: self.app.open_dialog("startup", self))):
            g, gl = ui.group(self.look, title)
            gl.addWidget(ui.label(text, wrap=True))
            b = ui.button(self.look, "S&ettings..." if key == "perf" else ("Se&ttings..." if key == "profiles"
                                                                             else "Settin&gs..."), "btn_" + key)
            b.clicked.connect(cb)
            gl.addWidget(b, 0, Qt.AlignmentFlag.AlignRight)
            lay.addWidget(g)
        b = ui.button(self.look, "E&nvironment Variables...", "btn_env", width=150)
        b.clicked.connect(lambda: self.app.open_dialog("env", self))
        lay.addWidget(b, 0, Qt.AlignmentFlag.AlignRight)
        lay.addStretch(1)
        return w

    # ---------------------------------------------------------------- System Protection
    def build_protection(self):
        px = self.look.px
        w, lay = page()
        lay.setContentsMargins(px(10), px(12), px(10), px(10))
        lay.setSpacing(px(8))
        top = QHBoxLayout()
        top.setSpacing(px(12))
        top.addWidget(ui.icon_label(self.look, "drive", 32), 0, Qt.AlignmentFlag.AlignTop)
        top.addWidget(ui.label("Use system protection to undo unwanted system changes.", wrap=True), 1)
        lay.addLayout(top)
        g, gl = ui.group(self.look, "System Restore")
        b = ui.button(self.look, "S&ystem Restore...", "btn_restore", width=110)
        b.clicked.connect(lambda: self.open_restore("--wizard"))
        ui.greyed(b, restore.MISSING if not restore.command() else "Reading the restore points...")
        self.restore_btn = b
        self.restore_procs = []
        self.restore_poll = QTimer(self)
        self.restore_poll.setInterval(1000)
        self.restore_poll.timeout.connect(self.restore_closed)
        row, _ = text_row(self.look, "You can undo system changes by reverting your computer to a previous restore "
                                     "point.", b)
        gl.addLayout(row)
        lay.addWidget(g)
        g, gl = ui.group(self.look, "Protection Settings")
        t = QTreeWidget()
        t.setObjectName("backups")
        t.setColumnCount(2)
        t.setHeaderLabels(["Available Drives and Backups", "Protection"])
        t.setRootIsDecorated(False)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setFixedHeight(px(74))
        t.setColumnWidth(0, px(250))
        t.itemSelectionChanged.connect(self.sync_protection)
        self.backups = t
        gl.addWidget(t)
        self.backup_detail = ui.label("", "dim", wrap=True, select=True)
        self.backup_detail.setObjectName("backupDetail")
        gl.addWidget(self.backup_detail)
        self.configure = ui.button(self.look, "C&onfigure...", "btn_configure", width=90)
        self.configure.clicked.connect(self.configure_clicked)
        row, self.configure_text = text_row(self.look, "See what the selected backup keeps, where, and how to "
                                                       "restore from it.", self.configure)
        gl.addLayout(row)
        self.create = ui.button(self.look, "C&reate...", "btn_create", shield=True, width=90)
        self.create.clicked.connect(self.create_clicked)
        row, self.create_text = text_row(self.look, "Run the selected backup right now.", self.create)
        gl.addLayout(row)
        lay.addWidget(g)
        lay.addStretch(1)
        return w

    def refresh_protection(self):
        self.backup_rows = getattr(self, "backup_rows", [])

        def read():
            return restore.status(), sysinfo.backup_rows()

        def done(res, e):
            st, rows = res if res else (None, [])
            self.restore_st = st
            self.backup_rows = ([{"kind": "restore", "title": restore.ROW_TITLE, "icon": "drive", "user": False,
                                  "st": st}] if st is not None else []) + (rows or [])
            sel = self.backups.currentIndex().row()
            self.backups.clear()
            for r in self.backup_rows:
                state = "Unknown" if r.get("on") is None else ("On" if r["on"] else "Off")
                if r.get("kind") == "restore":
                    state = restore.state_text(r["st"])
                elif r.get("running"):
                    state = "Running"
                it = QTreeWidgetItem([r["title"], state])
                it.setIcon(0, icons.icon(r["icon"], self.look.px(16)))
                self.backups.addTopLevelItem(it)
            self.backups.setCurrentItem(self.backups.topLevelItem(max(0, sel)))
            self.sync_protection()
            if any(r.get("running") for r in self.backup_rows) or (st or {}).get("running"):
                QTimer.singleShot(1500, lambda: None if sip.isdeleted(self) else self.refresh_protection())
        ui.Job(read, done, "backups", owner=self)

    def selected_backup(self):
        i = self.backups.indexOfTopLevelItem(self.backups.currentItem()) if self.backups.currentItem() else -1
        return self.backup_rows[i] if 0 <= i < len(self.backup_rows) else None

    def restore_reason(self, create=False):
        """Why a Restore points button is greyed, or None."""
        st = getattr(self, "restore_st", None)
        if not restore.command() or st is None:
            return restore.MISSING
        if st.get("error"):
            return "Restore points do not answer: %s" % st["error"]
        if not restore.helper_ok(st):
            return restore.NO_HELPER
        if create:
            if self.gate is not None:
                return self.gate
            if st.get("running"):
                return "Restore points is busy right now."
            if not st.get("protection"):
                return restore.TURN_ON
        return None

    def sync_protection(self):
        ui.gate(self.restore_btn, self.restore_reason())
        r = self.selected_backup()
        if r is not None and r.get("kind") == "restore":
            self.backup_detail.setText(restore.detail(r["st"]))
            self.configure_text.setText("Change restore settings, manage disk space, and delete restore points.")
            self.create_text.setText("Create a restore point right now for the system disk.")
            self.create.setIcon(icons.icon("shield", self.look.px(16)))
            ui.gate(self.configure, self.restore_reason())
            ui.gate(self.create, self.restore_reason(create=True))
            return
        self.configure_text.setText("See what the selected backup keeps, where, and how to restore from it.")
        self.create_text.setText("Run the selected backup right now.")
        self.configure.setToolTip("")
        if r is None:
            self.backup_detail.setText("" if self.backup_rows else
                                       "No backups are listed. Add your backup timers to %s." % sysinfo.backups_file())
            self.create.setEnabled(False)
            self.configure.setEnabled(False)
            return
        if r.get("error"):
            self.backup_detail.setText("Not readable: %s" % r["error"])
        else:
            res = {"success": "succeeded", None: "", "": ""}.get(r.get("result"), r.get("result") or "")
            self.backup_detail.setText("Last run: %s%s.  Next run: %s." % (
                when(r.get("last_start") or r.get("last_trigger")), " (%s)" % res if res else "", when(r.get("next"))))
        self.configure.setEnabled(True)
        self.create.setIcon(icons.icon("shield", self.look.px(16)) if not r["user"] else QIcon())
        reason = self.gate
        if reason is None and r.get("installed") is False:
            reason = "This backup is not set up on this PC."
        if reason is None and r.get("running"):
            reason = "It is running now."
        ui.gate(self.create, reason)

    def configure_clicked(self):
        r = self.selected_backup()
        if r is not None and r.get("kind") == "restore":
            self.open_restore("--configure-dialog")
        else:
            self.show_backup_info()

    def create_clicked(self):
        r = self.selected_backup()
        if r is not None and r.get("kind") == "restore":
            self.open_restore("--create-dialog")
        else:
            self.run_backup()

    def open_restore(self, arg):
        """One of nfua-restore's own windows; the row is read again when it closes."""
        self.app.launched.append([restore.NAME, arg])
        try:
            p = restore.start([arg])
        except OSError as e:
            self.app.message("System Protection", "Could not start Restore points: %s" % e, "error", parent=self)
            return
        self.restore_procs.append(p)
        if not self.restore_poll.isActive():
            self.restore_poll.start()

    def restore_closed(self):
        """Polled once a second while nfua-restore windows are open (no thread to wait on at exit)."""
        left = [p for p in self.restore_procs if p.poll() is None]
        if len(left) < len(self.restore_procs):
            self.refresh_protection()
        self.restore_procs = left
        if not left:
            self.restore_poll.stop()

    def show_backup_info(self):
        r = self.selected_backup()
        if r is None:
            return
        size = "being counted..." if r.get("size_path") else (r.get("size_hint") or "not known")
        d = ui.Message(self.look, self, "System Protection", r["title"], icon="info", name="backupInfo",
                       detail="What: %s\n\nWhere: %s\n\nRestore: %s\n\nSchedule: %s timer %s (%s). Size: %s\n\n"
                              "To turn it on or off, use the Task Scheduler." % (
                                  r["what"], r["where"], r["restore"], "user" if r["user"] else "system", r["timer"],
                                  r.get("enabled") or "?", size))
        self.app.run(d)
        if r.get("size_path"):
            path = r["size_path"]

            def counted(n, e):
                lab = [x for x in d.findChildren(type(self.backup_detail)) if x.objectName() == "dim"]
                if lab:
                    lab[0].setText(lab[0].text().replace("being counted...", (fmt.size(n) if n is not None else
                                                                                 "not readable (drive not mounted?)")))
            ui.Job(lambda: sysinfo.du(path) if os.path.isdir(path) else None, counted, "du", owner=d)

    def run_backup(self):
        r = self.selected_backup()
        if r is None:
            return
        if not r["user"]:
            w = ui.Warning(self.look, self, "System Protection", "Run the backup \"%s\" now?" % r["title"],
                           r.get("run_note") or ("It runs the backup's system unit %s now." % r["service"]),
                           points=["It runs as the system unit %s; you are asked for your password." % r["service"]],
                           go="Run now", name="backupWarning")
            if not self.app.run(w, modal=True):
                return
        self.create.setEnabled(False)

        def done(res, e):
            if e is not None:
                self.app.not_changed(self, "System Protection", "The backup did not start.", e)
            self.refresh_protection()
        ui.Job(lambda: sysbus.Systemd(user=r["user"]).start(r["service"]), done, "backup", owner=self)

    # ---------------------------------------------------------------- Remote
    def build_remote(self):
        px = self.look.px
        w, lay = page()
        lay.setContentsMargins(px(10), px(10), px(10), px(10))
        lay.setSpacing(px(8))
        why = "Remote Desktop isn't installed on this PC."
        g, gl = ui.group(self.look, "Remote Assistance")
        gl.addWidget(ui.greyed(QCheckBox("Allow &Remote Assistance connections to this computer"),
                               "Remote Assistance isn't installed on this PC."))
        gl.addWidget(ui.greyed(ui.label("What happens when I enable Remote Assistance?", "link"),
                               "Remote Assistance isn't installed on this PC."))
        gl.addWidget(ui.greyed(ui.button(self.look, "Ad&vanced...", "btn_ra_adv"),
                               "Remote Assistance isn't installed on this PC."), 0, Qt.AlignmentFlag.AlignRight)
        lay.addWidget(g)
        g, gl = ui.group(self.look, "Remote Desktop")
        gl.addWidget(ui.label("Choose an option, and then specify who can connect.", wrap=True))
        r1 = ui.greyed(QRadioButton("Don't allow remote connections to this computer"), why)
        r1.setChecked(True)
        gl.addWidget(r1)
        gl.addWidget(ui.greyed(QRadioButton("Allow remote connections to this computer"), why))
        c = ui.greyed(QCheckBox("Allow connections only from computers running\nRemote Desktop with Network Level "
                                "Authentication\n(recommended)"), why)
        c.setChecked(True)
        gl.addWidget(c)
        row = QHBoxLayout()
        row.addWidget(ui.greyed(ui.label("Help me choose", "link"), why))
        row.addStretch(1)
        row.addWidget(ui.greyed(ui.button(self.look, "&Select Users...", "btn_users", width=95), why))
        gl.addLayout(row)
        lay.addWidget(g)
        lay.addWidget(ui.label("Remote Desktop isn't installed on this PC (no xrdp, no SSH server). Parsec is "
                               "installed as a client only.", "dim", wrap=True))
        lay.addStretch(1)
        return w

    # ---------------------------------------------------------------- OK / Apply
    def update_apply(self, *_):
        self.strip.buttons["apply"].setEnabled(self.description_changed())

    def apply(self, then=None):
        if not self.description_changed():
            if then:
                then()
            return
        value = self.description.text().strip()
        self.strip.buttons["apply"].setEnabled(False)

        def done(r, e):
            if e is not None:
                self.app.not_changed(self, "System Properties", "The computer description was not changed.", e)
                self.update_apply()
                return
            self.pretty0 = value
            self.app.log_change("description", [], [], [])
            self.update_apply()
            if then:
                then()
        ui.Job(lambda: self.app.hostnamed.set_pretty(value), done, "pretty", owner=self)

    def ok(self):
        self.apply(then=self.accept)

    def show_tab(self, key):
        if key in TABS:
            self.tabs.setCurrentIndex(TABS.index(key))

    def done(self, r):
        if self.restart_needed:
            self.restart_needed = False
            self.app.ask_restart(self)
        super().done(r)


class NameChanges(ui.Base):
    """Computer Name/Domain Changes."""

    def __init__(self, look, parent, app, info):
        super().__init__(look, parent, "Computer Name/Domain Changes", "nameChanges")
        self.app = app
        self.info = info
        self.props = parent
        px = look.px
        self.bl.addWidget(ui.label("You can change the name and the membership of this computer. Changes might affect "
                                   "access to network resources.", wrap=True))
        self.name = QLineEdit(info["static"])
        self.bl.addWidget(ui.buddy(ui.label("&Computer name:"), self.name))
        self.name.setObjectName("newName")
        self.name.setMaxLength(63)
        self.bl.addWidget(self.name)
        self.bl.addWidget(ui.label("Full computer name:"))
        self.full = ui.label(info["static"], "fullNew", select=True)
        self.bl.addWidget(self.full)
        more = ui.button(look, "&More...", "btn_more")
        more.clicked.connect(self.more)
        self.bl.addWidget(more, 0, Qt.AlignmentFlag.AlignRight)
        g, gl = ui.group(look, "Member of")
        why = "There is no domain on this PC."
        d = ui.greyed(QRadioButton("&Domain:"), why)
        gl.addWidget(d)
        gl.addWidget(ui.greyed(QLineEdit(""), why))
        wg = QRadioButton("&Workgroup:")
        wg.setChecked(True)
        ui.greyed(wg, "The workgroup is Samba's setting (folder sharing); it is changed there.")
        gl.addWidget(wg)
        wge = ui.greyed(QLineEdit(info["workgroup"] or "WORKGROUP"),
                        "The workgroup is Samba's setting (folder sharing); it is changed there.")
        wge.setObjectName("workgroupEdit")
        gl.addWidget(wge)
        self.bl.addWidget(g)
        self.problem = ui.label("", "warnText", wrap=True)
        self.problem.setObjectName("warnText")
        self.bl.addWidget(self.problem)
        self.name.textChanged.connect(self.check)
        self.strip.buttons["ok"].clicked.connect(self.ok)
        self.setMinimumWidth(px(380))
        self.check()

    def check(self, *_):
        n = self.name.text().strip()
        self.full.setText(n)
        p = ""
        if n:
            try:
                sp.check_hostname(n)
            except sp.Invalid:
                p = ("The new computer name may contain only letters (a-z, A-Z), numbers (0-9) and hyphens (-), "
                     "may not start or end with a hyphen and may not be only numbers.")
        self.problem.setText(p)
        self.problem.setVisible(bool(p))
        self.strip.buttons["ok"].setEnabled(bool(n) and not p)

    def more(self):
        n = self.name.text().strip() or self.info["static"]
        d = ui.Base(self.look, self, "DNS Suffix and NetBIOS Computer Name", "dnsSuffix")
        suffix = ui.greyed(QLineEdit(""), "There is no domain or DNS suffix set on this PC.")
        d.bl.addWidget(ui.buddy(ui.label("&Primary DNS suffix of this computer:"), suffix))
        d.bl.addWidget(suffix)
        d.bl.addWidget(ui.greyed(QCheckBox("C&hange primary DNS suffix when domain membership changes"),
                                 "There is no domain on this PC."))
        d.bl.addWidget(ui.label("NetBIOS computer name:"))
        d.bl.addWidget(ui.label(n.upper()[:15], "netbios", select=True))
        d.bl.addWidget(ui.label("This name is used for interoperability with older computers and services (Samba's "
                                "folder sharing).", "dim", wrap=True))
        d.strip.buttons["ok"].clicked.connect(d.accept)
        self.app.run(d, modal=True)

    def ok(self):
        n = self.name.text().strip()
        if n == self.info["static"]:
            self.accept()
            return
        if len(n) > 15:
            m = ui.Message(self.look, self, "Computer Name/Domain Changes",
                           "The computer name is longer than 15 characters. Older computers and folder sharing (Samba's "
                           "NetBIOS name) will see it shortened to \"%s\". Do you want to continue?" % n.upper()[:15],
                           (("yes", "Yes"), ("no", "No")), icon="warning", name="longName", default="no")
            if not self.app.run(m, modal=True):
                return
        old = self.info["kernel"] or self.info["static"]
        w = ui.Warning(self.look, self, "Computer Name/Domain Changes", "Rename this computer to %s?" % n,
                       "The new name takes effect when you restart the PC. Things that know this PC as %s:" % old,
                       points=["Other computers: drive mappings and shortcuts to \\\\%s, and their ssh "
                               "known_hosts entries for %s, stop matching." % (old.upper(), old),
                               "Devices and services on your network that use %s.local (home automation, "
                               "printers, ...)." % old,
                               "Folder sharing: Samba's NetBIOS name and Network discovery (wsdd) show the new name; "
                               "your shares move to \\\\%s." % n.upper()[:15],
                               "Other systems on this PC (dual boot, clones) keep their own names.",
                               "Web browsers and apps built on a browser engine: fine after the restart (their old "
                               "profile locks are cleared at the next sign-in).",
                               "A copy of /etc/hostname and /etc/hosts is kept first; you are asked for your password."],
                       go="Rename", name="renameWarning")
        if not self.app.run(w, modal=True):
            return
        self.strip.buttons["ok"].setEnabled(False)

        def done(r, e):
            self.strip.buttons["ok"].setEnabled(True)
            if e is not None:
                self.app.not_changed(self, "Computer Name/Domain Changes", "The computer was not renamed.", e)
                return
            self.app.log_change("hostname", [], [], [])
            if r.get("pending"):
                self.props.restart_needed = True
                self.app.message("Computer Name/Domain Changes", "You must restart your computer to apply these "
                                 "changes.", "info", parent=self, detail="Before restarting, save any open files and "
                                 "close all programs.")
            self.accept()
        ui.Job(lambda: self.app.helper.set_computer_name(n, self.info["base"]), done, "rename", owner=self)
