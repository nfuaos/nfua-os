"""The Services window's dialogs: Properties (General, Log On, Recovery, Dependencies), the stop
confirmation ("Stop Other Services"), messages (protected, refused, failed) and the "Service
Control" progress window shown while systemd (and polkit's prompt) works.

Every dialog is opened modeless-safe (`open()` + signals), so the window stays in charge and the
tests can read and press them."""

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                             QLineEdit, QListWidget, QPlainTextEdit, QProgressBar, QPushButton, QRadioButton,
                             QSpinBox, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from nfua_common import brand

import icons
import model

RESTART_WORDS = {"no": "Take No Action", "on-failure": "Restart the Service (when it fails)",
                 "always": "Restart the Service (always, also after a clean exit)",
                 "on-abnormal": "Restart the Service (after a signal, a time-out or a watchdog)",
                 "on-abort": "Restart the Service (after an uncaught signal)",
                 "on-watchdog": "Restart the Service (after a watchdog time-out)",
                 "on-success": "Restart the Service (after a clean exit only)"}
DEP_UP = (("Requires", "Requires (stops with it)"), ("Requisite", "Requisite"), ("BindsTo", "Binds to"),
          ("Wants", "Wants"), ("After", "Starts after"))
DEP_DOWN = (("RequiredBy", "Required by (stop with this service)"), ("RequisiteOf", "Requisite of"),
            ("BoundBy", "Bound by"), ("WantedBy", "Wanted by"), ("TriggeredBy", "Triggered by"),
            ("Before", "Starts before"))


def seconds(usec):
    if not usec or usec >= 2 ** 63:
        return "-"
    s = usec / 1e6
    return ("%g second" % s) + ("" if s == 1 else "s")


class Strip(QWidget):
    """The grey button strip at the bottom of a dialog."""

    def __init__(self, look, buttons):
        super().__init__()
        self.setObjectName("strip")
        lay = QHBoxLayout(self)
        px = look.px
        lay.setContentsMargins(px(10), px(10), px(10), px(10))
        lay.setSpacing(px(8))
        lay.addStretch(1)
        self.buttons = {}
        for key, text in buttons:
            b = QPushButton(text)
            b.setObjectName("btn_" + key)
            lay.addWidget(b)
            self.buttons[key] = b


def _label(text, name=None, wrap=False, select=False):
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    if select:
        lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lab


def _rule():
    f = QFrame()
    f.setObjectName("rule")
    f.setFixedHeight(1)
    return f


class Message(QDialog):
    """A message box with the app's look: icon, text, buttons (key, text); `answer` is the key pressed."""
    answered = pyqtSignal(str)

    def __init__(self, look, parent, title, text, buttons=(("ok", "OK"),), icon="help", items=None, after=None,
                 name="message", default=None, head=None, typed=None):
        super().__init__(parent)
        self.setObjectName(name)
        self.setWindowTitle(title)
        self.answer = None
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        body = QWidget()
        body.setObjectName("page")
        bl = QHBoxLayout(body)
        bl.setContentsMargins(px(14), px(14), px(14), px(14))
        bl.setSpacing(px(12))
        ic = QLabel()
        ic.setPixmap(icons.icon(icon, px(32)).pixmap(QSize(px(32), px(32))))
        ic.setAlignment(Qt.AlignmentFlag.AlignTop)
        bl.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(px(8))
        self.head = None
        if head:
            self.head = _label(head, "dangerHead", wrap=True)
            col.addWidget(self.head)
        self.text = _label(text, "messageText", wrap=True, select=True)
        self.text.setMinimumWidth(px(360))
        col.addWidget(self.text)
        self.items = None
        if items:
            self.items = QListWidget()
            self.items.setObjectName("alsoStop")
            self.items.addItems(items)
            self.items.setMaximumHeight(px(20) * min(6, len(items)) + px(8))
            col.addWidget(self.items)
        if after:
            col.addWidget(_label(after, "messageAfter", wrap=True))
        self.typed = None
        if typed:
            self.typed = QLineEdit()
            self.typed.setObjectName("typedName")
            self.typed.setPlaceholderText(typed)
            col.addWidget(self.typed)
        bl.addLayout(col, 1)
        lay.addWidget(body, 1)
        self.strip = Strip(look, buttons)
        lay.addWidget(self.strip)
        for key, b in self.strip.buttons.items():
            b.clicked.connect(lambda _c=False, k=key: self.press(k))
        d = self.strip.buttons.get(default or buttons[-1][0])
        if d is not None:
            d.setDefault(True)
            d.setFocus()
        if typed:
            yes = self.strip.buttons.get("yes")
            if yes is not None:
                yes.setEnabled(False)
                self.typed.textChanged.connect(
                    lambda v: yes.setEnabled(v.strip().lower() == typed.lower()))
            self.typed.setFocus()

    def typed_text(self):
        return self.typed.text().strip() if self.typed is not None else ""

    def press(self, key):
        self.answer = key
        self.answered.emit(key)
        self.done(1 if key in ("ok", "yes") else 0)


class Progress(QDialog):
    """The classic "Service Control" window: what is being done, an endless bar, Close."""

    def __init__(self, look, parent, verb, service, where):
        super().__init__(parent)
        self.setObjectName("serviceControl")
        self.setWindowTitle("Service Control")
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        body = QWidget()
        body.setObjectName("page")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(px(14), px(14), px(14), px(10))
        bl.setSpacing(px(8))
        bl.addWidget(_label("%s is attempting to %s the following service on %s..." % (brand.OS_NAME, verb, where),
                            "progressText", wrap=True))
        bl.addWidget(_label(service, "progressName"))
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(px(15))
        bl.addWidget(self.bar)
        self.note = _label("", "dim", wrap=True)
        bl.addWidget(self.note)
        lay.addWidget(body)
        self.strip = Strip(look, (("close", "Close"),))
        self.strip.buttons["close"].clicked.connect(self.close)
        lay.addWidget(self.strip)
        self.setMinimumWidth(px(420))


class Properties(QDialog):
    """<Display name> Properties (Local Computer): General, Log On, Recovery, Dependencies.
    Asks the window for every change (`request(service, action, extra)`): the same path,
    confirmations and protection as the list."""

    def __init__(self, look, parent, service, request, lookup=None):
        super().__init__(parent)
        self.look = look
        self.s = service
        self.request = request
        self.lookup = lookup or (lambda scope, name: None)
        self.setObjectName("properties")
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("propTabs")
        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(px(8), px(8), px(8), px(8))
        tl.addWidget(self.tabs)
        lay.addWidget(top, 1)
        self.tabs.addTab(self._general(), "General")
        self.tabs.addTab(self._logon(), "Log On")
        self.tabs.addTab(self._recovery(), "Recovery")
        self.tabs.addTab(self._deps(), "Dependencies")
        self.strip = Strip(look, (("ok", "OK"), ("cancel", "Cancel"), ("apply", "Apply")))
        b = self.strip.buttons
        b["ok"].clicked.connect(self.ok)
        b["cancel"].clicked.connect(self.reject)
        b["apply"].clicked.connect(self.apply)
        b["ok"].setDefault(True)
        lay.addWidget(self.strip)
        self.resize(px(410), px(470))
        self.fill(service)

    # ---------------------------------------------------------------- pages
    def _page(self):
        w = QWidget()
        w.setObjectName("page")
        g = QGridLayout(w)
        px = self.look.px
        g.setContentsMargins(px(10), px(10), px(10), px(10))
        g.setHorizontalSpacing(px(8))
        g.setVerticalSpacing(px(7))
        return w, g

    def _general(self):
        w, g = self._page()
        px = self.look.px
        r = 0
        g.addWidget(_label("Service name:"), r, 0)
        self.v_name = _label("", "serviceName", select=True)
        g.addWidget(self.v_name, r, 1)
        r += 1
        g.addWidget(_label("Display name:"), r, 0)
        self.v_display = QLineEdit()
        self.v_display.setReadOnly(True)
        self.v_display.setObjectName("displayName")
        g.addWidget(self.v_display, r, 1)
        r += 1
        g.addWidget(_label("Description:"), r, 0, Qt.AlignmentFlag.AlignTop)
        self.v_desc = QPlainTextEdit()
        self.v_desc.setReadOnly(True)
        self.v_desc.setObjectName("description")
        self.v_desc.setFixedHeight(px(52))
        g.addWidget(self.v_desc, r, 1)
        r += 1
        g.addWidget(_label("Path to executable:"), r, 0, 1, 2)
        r += 1
        self.v_exec = QLineEdit()
        self.v_exec.setReadOnly(True)
        self.v_exec.setObjectName("executable")
        g.addWidget(self.v_exec, r, 0, 1, 2)
        r += 1
        g.addWidget(_label("Startup type:"), r, 0)
        self.v_startup = QComboBox()
        self.v_startup.setObjectName("startupType")
        for t in ("Automatic (Delayed Start)", "Automatic", "Manual", "Disabled"):
            self.v_startup.addItem(t, t)
        self.v_startup.currentIndexChanged.connect(self._dirty)
        g.addWidget(self.v_startup, r, 1)
        r += 1
        self.v_state = _label("", "dim", wrap=True)
        g.addWidget(self.v_state, r, 1)
        r += 1
        self.v_protected = _label("", "protected", wrap=True)
        g.addWidget(self.v_protected, r, 0, 1, 2)
        r += 1
        g.addWidget(_rule(), r, 0, 1, 2)
        r += 1
        g.addWidget(_label("Service status:"), r, 0)
        self.v_status = _label("", "serviceStatus")
        g.addWidget(self.v_status, r, 1)
        r += 1
        row = QHBoxLayout()
        row.setSpacing(px(6))
        self.btn = {}
        for key, text in (("start", "&Start"), ("stop", "S&top"), ("pause", "&Pause"), ("resume", "&Resume")):
            b = QPushButton(text)
            b.setObjectName("btn_" + key)
            b.clicked.connect(lambda _c=False, k=key: self.request(self.s, k, None))
            row.addWidget(b)
            self.btn[key] = b
        g.addLayout(row, r, 0, 1, 2)
        r += 1
        g.addWidget(_label("You can specify the start parameters that apply when you start the service from here.",
                           "dim", wrap=True), r, 0, 1, 2)
        r += 1
        g.addWidget(_label("Start parameters:"), r, 0)
        self.v_params = QLineEdit()
        self.v_params.setEnabled(False)
        self.v_params.setToolTip("systemd starts a service with its unit's own command line: parameters cannot be "
                                 "passed for one start (a template unit name@value.service is the systemd way)")
        g.addWidget(self.v_params, r, 1)
        g.setRowStretch(r + 1, 1)
        g.setColumnStretch(1, 1)
        return w

    def _logon(self):
        w, g = self._page()
        g.addWidget(_label("Log on as:"), 0, 0, 1, 2)
        self.r_system = QRadioButton("Local System account")
        self.r_account = QRadioButton("This account:")
        grp = QButtonGroup(w)
        grp.addButton(self.r_system)
        grp.addButton(self.r_account)
        for r in (self.r_system, self.r_account):
            r.setEnabled(False)
        g.addWidget(self.r_system, 1, 0, 1, 2)
        g.addWidget(self.r_account, 2, 0)
        self.v_account = QLineEdit()
        self.v_account.setReadOnly(True)
        self.v_account.setObjectName("account")
        g.addWidget(self.v_account, 2, 1)
        g.addWidget(_label("Group:"), 3, 0)
        self.v_group = _label("", select=True)
        g.addWidget(self.v_group, 3, 1)
        g.addWidget(_label("Other groups:"), 4, 0)
        self.v_groups = _label("", select=True, wrap=True)
        g.addWidget(self.v_groups, 4, 1)
        self.v_logon_note = _label("", "dim", wrap=True)
        g.addWidget(self.v_logon_note, 5, 0, 1, 2)
        g.setRowStretch(6, 1)
        g.setColumnStretch(1, 1)
        return w

    def _recovery(self):
        w, g = self._page()
        px = self.look.px
        g.addWidget(_label("Select the computer's response if this service fails.", wrap=True), 0, 0, 1, 3)
        g.addWidget(_label("After a failure:"), 1, 0)
        self.v_restart = QComboBox()
        self.v_restart.setObjectName("restartPolicy")
        for k, text in RESTART_WORDS.items():
            self.v_restart.addItem(text, k)
        g.addWidget(self.v_restart, 1, 1, 1, 2)
        g.addWidget(_label("Restart service after:"), 2, 0)
        self.v_restart_after = QSpinBox()
        self.v_restart_after.setObjectName("restartAfter")
        self.v_restart_after.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.v_restart_after.setRange(0, 86400)
        self.v_restart_after.setSuffix(" seconds")
        g.addWidget(self.v_restart_after, 2, 1)
        g.addWidget(_label("Give up after:"), 3, 0)
        row = QHBoxLayout()
        row.setSpacing(px(6))
        self.v_burst = QSpinBox()
        self.v_burst.setObjectName("startLimitBurst")
        self.v_burst.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.v_burst.setRange(0, 1000)
        self.v_burst.setSpecialValueText("no limit")
        row.addWidget(self.v_burst)
        row.addWidget(_label("starts in"))
        self.v_interval = QSpinBox()
        self.v_interval.setObjectName("startLimitInterval")
        self.v_interval.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.v_interval.setRange(0, 86400)
        self.v_interval.setSuffix(" seconds")
        row.addWidget(self.v_interval)
        row.addStretch(1)
        g.addLayout(row, 3, 1, 1, 2)
        for wdg in (self.v_restart, self.v_restart_after, self.v_burst, self.v_interval):
            sig = wdg.currentIndexChanged if isinstance(wdg, QComboBox) else wdg.valueChanged
            sig.connect(self._dirty)
        g.addWidget(_label("Restarts so far:"), 4, 0)
        self.v_nrestarts = _label("", "v_nrestarts", select=True)
        g.addWidget(self.v_nrestarts, 4, 1, 1, 2)
        g.addWidget(_label("Last result:"), 5, 0)
        self.v_result = _label("", "v_result", select=True, wrap=True)
        g.addWidget(self.v_result, 5, 1, 1, 2)
        self.v_recovery_note = _label("", "dim", wrap=True)
        g.addWidget(self.v_recovery_note, 6, 0, 1, 3)
        self.b_unitfile = QPushButton("Use the unit file's settings")
        self.b_unitfile.setObjectName("btn_unitfile")
        self.b_unitfile.clicked.connect(lambda: self.request(self.s, "recovery", "remove"))
        rb = QHBoxLayout()
        rb.addWidget(self.b_unitfile)
        rb.addStretch(1)
        g.addLayout(rb, 7, 0, 1, 3)
        g.setRowStretch(8, 1)
        g.setColumnStretch(2, 1)
        return w

    def _deps(self):
        w, g = self._page()
        g.addWidget(_label("Some services depend on other services or units. If a service is stopped or is not "
                           "running properly, dependent services can be affected.", wrap=True), 0, 0)
        self.v_dep_head = _label("", wrap=True)
        g.addWidget(self.v_dep_head, 1, 0)
        self.t_up = QTreeWidget()
        self.t_up.setObjectName("deps")
        self.t_up.setHeaderHidden(True)
        g.addWidget(self.t_up, 2, 0)
        self.v_dep_head2 = _label("", wrap=True)
        g.addWidget(self.v_dep_head2, 3, 0)
        self.t_down = QTreeWidget()
        self.t_down.setObjectName("deps")
        self.t_down.setHeaderHidden(True)
        g.addWidget(self.t_down, 4, 0)
        return w

    # ---------------------------------------------------------------- filling
    def fill(self, s):
        self.s = s
        px = self.look.px
        where = "Local Computer" if s.scope == "system" else "User: %s" % model.me()
        self.setWindowTitle("%s Properties (%s)" % (s.display, where))
        self.v_name.setText(s.name)
        self.v_display.setText(s.display)
        self.v_display.setCursorPosition(0)
        desc = model.long_text(s)
        if s.description and s.description != s.display:
            desc = (desc + "\n" if desc else "") + s.description
        if s.package:
            desc = (desc + "\n" if desc else "") + "Package: %s" % s.package
        self.v_desc.setPlainText(desc)
        self.v_exec.setText(s.command or s.fragment)
        self.v_exec.setCursorPosition(0)
        self.v_exec.setToolTip(s.fragment)
        al = s.allowed()
        choices = s.startup_choices()
        cur = s.startup.split(" (")[0]
        m = self.v_startup.model()
        self.v_startup.blockSignals(True)
        for i in range(self.v_startup.count()):
            t = self.v_startup.itemData(i)
            ok, why = choices[t]
            it = m.item(i)
            it.setEnabled(ok)
            it.setToolTip(why)
        self.v_startup.setCurrentIndex(self.v_startup.findData(cur))
        self.v_startup.blockSignals(False)
        self.v_startup.setEnabled(al["startup"][0])
        self.v_startup.setToolTip("" if al["startup"][0] else al["startup"][1])
        trig = s.deps("TriggeredBy")
        self.v_state.setText("systemd: unit file %s%s%s" % (
            s.file_state or "-", (", preset %s" % s.preset) if s.preset else "",
            ("; also started by " + ", ".join(trig)) if trig else ""))
        notes = []
        if s.protected:
            notes.append("Warning: %s. Services asks before it stops, restarts, pauses or disables it." % s.protected)
        if s.blocks:
            notes.append("Not offered here (%s): %s." % (", ".join(sorted(s.blocks)), sorted(set(s.blocks.values()))[0]))
        self.v_protected.setVisible(bool(notes))
        self.v_protected.setText("\n".join(notes))
        self.v_status.setText(s.status or "Stopped")
        for k, b in self.btn.items():
            b.setEnabled(al[k][0])
            b.setToolTip("" if al[k][0] else al[k][1])
        self.strip.buttons["apply"].setEnabled(False)
        # Log On
        sv = s.svc
        if s.scope == "user":
            self.r_account.setChecked(True)
            self.v_account.setText(model.me())
            self.v_logon_note.setText("A service of your own user manager runs as you (systemctl --user).")
        elif sv.get("DynamicUser"):
            self.r_account.setChecked(True)
            self.v_account.setText(sv.get("User") or "(made for each run)")
            self.v_logon_note.setText("DynamicUser=yes: systemd makes a user of its own for each run of this service "
                                      "and removes it afterwards.")
        elif s.logon == "Local System":
            self.r_system.setChecked(True)
            self.v_account.setText("")
            self.v_logon_note.setText("No User= in the unit file: the service runs as root.")
        else:
            self.r_account.setChecked(True)
            self.v_account.setText(sv.get("User", ""))
            self.v_logon_note.setText("User= in the unit file.")
        self.v_group.setText(sv.get("Group") or "-")
        self.v_groups.setText(", ".join(sv.get("SupplementaryGroups") or []) or "-")
        self.v_logon_note.setText(self.v_logon_note.text() + " The account is set in the unit file; "
                                  "this window shows it, it does not change it.")
        # Recovery
        rec = s.recovery()
        self._rec_now = rec
        for wdg in (self.v_restart, self.v_restart_after, self.v_burst, self.v_interval):
            wdg.blockSignals(True)
        i = self.v_restart.findData(rec["restart"])
        if i < 0:
            self.v_restart.addItem(rec["restart"], rec["restart"])
            i = self.v_restart.count() - 1
        self.v_restart.setCurrentIndex(i)
        self.v_restart_after.setValue(int(round(rec["restart_sec"])))
        self.v_burst.setValue(rec["burst"])
        self.v_interval.setValue(int(round(rec["interval_sec"])))
        for wdg in (self.v_restart, self.v_restart_after, self.v_burst, self.v_interval):
            wdg.blockSignals(False)
        ok, why = al.get("recovery", (False, ""))
        for wdg in (self.v_restart, self.v_restart_after, self.v_burst, self.v_interval):
            wdg.setEnabled(ok)
            wdg.setToolTip("" if ok else why)
        self.v_nrestarts.setText(str(sv.get("NRestarts", 0)))
        res = sv.get("Result", "")
        self.v_result.setText((res or "-") + (" (exit status %s)" % sv.get("ExecMainStatus")
                                              if sv.get("ExecMainStatus") else ""))
        where = model.dropin_path(s)
        note = ("Apply writes these settings to %s (a drop-in: the unit file itself is not changed) and reloads "
                "systemd." % where)
        if s.scope == "system":
            note += " systemd asks for your password (polkit)."
        if rec["ours"]:
            note += " The settings shown come from that file now."
        self.v_recovery_note.setText(note if ok else why)
        self.b_unitfile.setEnabled(ok and rec["ours"])
        self.b_unitfile.setToolTip("Deletes %s and reloads systemd" % where)
        # Dependencies
        self.v_dep_head.setText("%s depends on the following units:" % s.display)
        self.v_dep_head2.setText("The following units depend on %s:" % s.display)
        for tree, groups in ((self.t_up, DEP_UP), (self.t_down, DEP_DOWN)):
            tree.clear()
            tree.setIconSize(QSize(px(16), px(16)))
            for key, title in groups:
                names = s.deps(key)
                if not names:
                    continue
                top = QTreeWidgetItem(tree, ["%s (%d)" % (title, len(names))])
                top.setData(0, Qt.ItemDataRole.UserRole, key)
                for n in names:
                    other = self.lookup(s.scope, n)
                    it = QTreeWidgetItem(top, [other.display if other else n])
                    it.setToolTip(0, n)
                    it.setData(0, Qt.ItemDataRole.UserRole, n)
                    it.setIcon(0, icons.icon("service", px(16)))
                top.setExpanded(key in ("Requires", "BindsTo", "RequiredBy", "BoundBy", "Wants", "TriggeredBy"))
            if tree.topLevelItemCount() == 0:
                QTreeWidgetItem(tree, ["<No Dependencies>"])

    def _dirty(self):
        self.strip.buttons["apply"].setEnabled(self.chosen() is not None or self.chosen_recovery() is not None)

    def chosen(self):
        t = self.v_startup.currentData()
        cur = self.s.startup.split(" (")[0]
        return t if t and t != cur else None

    def chosen_recovery(self):
        """The recovery settings as the user set them, or None when unchanged."""
        now = getattr(self, "_rec_now", None)
        if now is None:
            return None
        rec = {"restart": self.v_restart.currentData(), "restart_sec": self.v_restart_after.value(),
               "burst": self.v_burst.value(), "interval_sec": self.v_interval.value()}
        same = (rec["restart"] == now["restart"] and rec["restart_sec"] == int(round(now["restart_sec"]))
                and rec["burst"] == now["burst"] and rec["interval_sec"] == int(round(now["interval_sec"])))
        return None if same else rec

    def apply(self):
        t = self.chosen()
        r = self.chosen_recovery()
        if t:
            self.request(self.s, "startup", t)
        if r:
            self.request(self.s, "recovery", r)
        self.strip.buttons["apply"].setEnabled(False)

    def ok(self):
        self.apply()
        self.accept()
