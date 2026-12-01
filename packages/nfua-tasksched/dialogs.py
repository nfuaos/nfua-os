"""Create Basic Task wizard, Create Task / Properties dialog, New Trigger and New Action.

Only switches that systemd really has are shown: Persistent (run as soon as possible after a
missed start), RandomizedDelaySec, the run-time limit (TimeoutStartSec), the AC power
condition (ConditionACPower). The dialogs only build a task dict (units.py); the window hands
it to model.Changes when the user presses OK / Finish."""

import datetime as _dt
import os
import time

from PyQt6.QtCore import QDate, QSize, Qt, QTime, pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDateEdit,
                             QDialog, QFormLayout, QGridLayout, QGroupBox,
                             QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox, QPlainTextEdit, QPushButton, QRadioButton,
                             QSpinBox, QStackedWidget, QTabWidget, QTimeEdit, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

from nfua_common import fmt
from nfua_common.qt import filedialog     # Browse: the shell's own dialog (portal), Qt's as fallback

import model
import sched
import units
from look import amp

SPANS = [(300, "5 minutes"), (600, "10 minutes"), (900, "15 minutes"), (1800, "30 minutes"),
         (3600, "1 hour"), (7200, "2 hours"), (14400, "4 hours"), (28800, "8 hours"),
         (43200, "12 hours"), (86400, "1 day"), (259200, "3 days")]
DELAYS = [(30, "30 seconds"), (60, "1 minute"), (300, "5 minutes"), (900, "15 minutes"),
          (1800, "30 minutes"), (3600, "1 hour"), (7200, "2 hours"), (14400, "4 hours"),
          (28800, "8 hours")]
KIND_TEXT = {"once": "One time", "daily": "Daily", "weekly": "Weekly", "monthly": "Monthly",
             "boot": "At startup", "logon": "At log on"}


def span_combo(values, current):
    cb = QComboBox()
    for sec, text in values:
        cb.addItem(text, sec)
    if current and current not in [v for v, _ in values]:
        cb.addItem(sched.span_words(current), current)
    i = cb.findData(current) if current else -1
    cb.setCurrentIndex(i if i >= 0 else 0)
    return cb


def trigger_text(t):
    """A trigger dict in plain wording (through the unit lines it becomes)."""
    k = t.get("kind")
    if k in ("daily", "weekly", "monthly", "once"):
        lines = units._calendar_lines(t)
        txt = " and ".join(sched.calendar_text(c) for c in lines)
    elif k == "boot":
        txt = "At system startup"
        if t.get("delay"):
            txt += " (delay %s)" % sched.span_words(t["delay"])
    elif k == "logon":
        txt = "At log on of " + model.user_name()
        if t.get("delay"):
            txt += " (delay %s)" % sched.span_words(t["delay"])
    else:
        txt = str(k)
    if t.get("repeat"):
        txt += " - After triggered, repeat every %s indefinitely." % sched.span_words(t["repeat"])
    return txt


def action_text(a):
    return ("%s %s" % (a.get("program", ""), a.get("arguments", ""))).strip()


class Strip(QWidget):
    """The button strip at the bottom of a classic dialog."""

    def __init__(self, look, buttons):
        super().__init__()
        self.setObjectName("strip")
        lay = QHBoxLayout(self)
        px = look.px
        lay.setContentsMargins(px(11), px(9), px(11), px(9))
        lay.setSpacing(px(8))
        lay.addStretch(1)
        self.buttons = {}
        for key, text in buttons:
            b = QPushButton(text)
            b.setObjectName("btn_" + key)
            b.setMinimumWidth(px(75))
            lay.addWidget(b)
            self.buttons[key] = b


class CheckGrid(QWidget):
    """Check boxes in rows of `columns` (weekdays, months, days of the month)."""

    def __init__(self, items, checked=(), columns=4):
        super().__init__()
        lay = QGridLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.boxes = []
        for i, text in enumerate(items):
            b = QCheckBox(text)
            b.setChecked(i in checked)
            lay.addWidget(b, i // columns, i % columns)
            self.boxes.append(b)
        lay.setColumnStretch(columns, 1)

    def checked(self):
        return [i for i, b in enumerate(self.boxes) if b.isChecked()]


def _check_list(items, checked=(), columns=1):
    return CheckGrid(items, checked, columns)


def _checked(w):
    return w.checked()


# ------------------------------------------------------------------ schedule editor (shared)
class ScheduleEditor(QWidget):
    """One time / Daily / Weekly / Monthly with its time and days (the wizard's trigger page and
    the New Trigger dialog)."""

    def __init__(self, look, kind="daily", trig=None, show_kind=True):
        super().__init__()
        px = look.px
        trig = trig or {}
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(px(12))
        self.kind_group = QButtonGroup(self)
        col = QVBoxLayout()
        self.radios = {}
        for k in ("once", "daily", "weekly", "monthly"):
            r = QRadioButton(KIND_TEXT[k])
            r.setObjectName("kind_" + k)
            self.radios[k] = r
            self.kind_group.addButton(r)
            col.addWidget(r)
            r.toggled.connect(self._kind_changed)
        col.addStretch(1)
        holder = QWidget()
        holder.setLayout(col)
        holder.setVisible(show_kind)
        lay.addWidget(holder)
        right = QVBoxLayout()
        row = QHBoxLayout()
        row.addWidget(QLabel("Start:"))
        self.date = QDateEdit()
        self.date.setObjectName("date")
        self.date.setButtonSymbols(QDateEdit.ButtonSymbols.NoButtons)
        self.date.setDisplayFormat("yyyy-MM-dd")
        d = trig.get("date")
        self.date.setDate(QDate.fromString(d, "yyyy-MM-dd") if d else QDate.currentDate())
        row.addWidget(self.date)
        self.time = QTimeEdit()
        self.time.setObjectName("time")
        self.time.setDisplayFormat("HH:mm")
        self.time.setButtonSymbols(QTimeEdit.ButtonSymbols.NoButtons)
        tm = trig.get("time") or "03:00"
        hh, mm = map(int, tm.split(":")[:2])
        self.time.setTime(QTime(hh, mm))
        row.addWidget(self.time)
        row.addStretch(1)
        right.addLayout(row)
        self.every = QLabel("Recur every day.")
        right.addWidget(self.every)
        self.days = _check_list(sched.DAYS, trig.get("days") or [], columns=4)
        self.days.setObjectName("days")
        right.addWidget(self.days)
        self.months_label = QLabel("Months (none checked = every month):")
        right.addWidget(self.months_label)
        self.months = _check_list(sched.MONTHS, [m - 1 for m in trig.get("months") or []], columns=4)
        self.months.setObjectName("months")
        right.addWidget(self.months)
        self.mdays_label = QLabel("Days:")
        right.addWidget(self.mdays_label)
        md = [d - 1 for d in trig.get("monthdays") or []]
        if trig.get("last_day"):
            md.append(31)
        self.mdays = _check_list([str(i) for i in range(1, 32)] + ["Last"], md, columns=8)
        self.mdays.setObjectName("monthdays")
        right.addWidget(self.mdays)
        right.addStretch(1)
        lay.addLayout(right, 1)
        self.radios.get(kind if kind in self.radios else "daily").setChecked(True)
        self._kind_changed()

    def kind(self):
        for k, r in self.radios.items():
            if r.isChecked():
                return k
        return "daily"

    def set_kind(self, k):
        self.radios[k].setChecked(True)

    def _kind_changed(self, *_):
        k = self.kind()
        self.date.setVisible(k == "once")
        self.every.setVisible(k == "daily")
        self.days.setVisible(k == "weekly")
        for w in (self.months_label, self.months, self.mdays_label, self.mdays):
            w.setVisible(k == "monthly")

    def trigger(self):
        k = self.kind()
        t = {"kind": k, "time": self.time.time().toString("HH:mm")}
        if k == "once":
            t["date"] = self.date.date().toString("yyyy-MM-dd")
        if k == "weekly":
            t["days"] = _checked(self.days)
        if k == "monthly":
            t["months"] = [i + 1 for i in _checked(self.months)]
            md = _checked(self.mdays)
            t["monthdays"] = [i + 1 for i in md if i < 31]
            t["last_day"] = 31 in md
        return t


# ------------------------------------------------------------------ New Trigger
class TriggerDialog(QDialog):
    def __init__(self, look, parent=None, trig=None, editable=True):
        super().__init__(parent)
        self.setWindowTitle("Edit Trigger" if trig else "New Trigger")
        self.setObjectName("triggerDialog")
        px = look.px
        trig = dict(trig or {"kind": "daily", "time": "03:00"})
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(px(11), px(11), px(11), px(11))
        row = QHBoxLayout()
        row.addWidget(QLabel("Begin the task:"))
        self.begin = QComboBox()
        self.begin.setObjectName("begin")
        for key, text in (("schedule", "On a schedule"), ("logon", "At log on"), ("boot", "At startup")):
            self.begin.addItem(text, key)
        k = trig.get("kind")
        self.begin.setCurrentIndex(self.begin.findData("logon" if k == "logon" else "boot" if k == "boot" else "schedule"))
        row.addWidget(self.begin, 1)
        bl.addLayout(row)
        self.box = QGroupBox("Settings")
        gl = QVBoxLayout(self.box)
        self.sched = ScheduleEditor(look, k if k in ("once", "daily", "weekly", "monthly") else "daily", trig)
        gl.addWidget(self.sched)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setObjectName("dim")
        gl.addWidget(self.note)
        bl.addWidget(self.box)
        adv = QGroupBox("Advanced settings")
        al = QGridLayout(adv)
        self.delay_on = QCheckBox("Delay task for:")
        self.delay_on.setObjectName("delayOn")
        self.delay = span_combo(DELAYS, trig.get("delay") or 0)
        self.delay.setObjectName("delay")
        self.delay_on.setChecked(bool(trig.get("delay")))
        al.addWidget(self.delay_on, 0, 0)
        al.addWidget(self.delay, 0, 1)
        self.repeat_on = QCheckBox("Repeat task every:")
        self.repeat_on.setObjectName("repeatOn")
        self.repeat = span_combo(SPANS, trig.get("repeat") or 3600)
        self.repeat.setObjectName("repeat")
        self.repeat_on.setChecked(bool(trig.get("repeat")))
        al.addWidget(self.repeat_on, 1, 0)
        al.addWidget(self.repeat, 1, 1)
        al.addWidget(QLabel("for a duration of: Indefinitely"), 1, 2)
        bl.addWidget(adv)
        lay.addWidget(body, 1)
        strip = Strip(look, [("ok", "OK"), ("cancel", "Cancel")])
        strip.buttons["ok"].setDefault(True)
        strip.buttons["ok"].clicked.connect(self.accept)
        strip.buttons["cancel"].clicked.connect(self.reject)
        strip.buttons["ok"].setEnabled(editable)
        lay.addWidget(strip)
        self.editable = editable
        for w in (self.begin, self.sched, self.repeat_on, self.repeat):
            w.setEnabled(editable)
        self.begin.currentIndexChanged.connect(self._begin_changed)
        self._begin_changed()            # after the editable switch: it decides the delay row by itself
        self.resize(px(560), px(470))

    def _begin_changed(self, *_):
        b = self.begin.currentData()
        self.sched.setVisible(b == "schedule")
        # a calendar trigger has no delay of its own in systemd (OnCalendar= takes none): the row stays
        # greyed for "On a schedule" and the note names the timer-wide random delay instead; it used to
        # be enabled again by the editable loop, so a ticked delay was dropped without a word
        on = self.editable and b != "schedule"
        self.delay_on.setEnabled(on)
        self.delay.setEnabled(on)
        self.note.setText({"schedule": "A delay is not possible on a schedule trigger (systemd has none per "
                                       "calendar time): use Settings > \"Delay task for up to (random delay)\".",
                           "logon": "Runs when your user manager starts: at your first log on.",
                           "boot": "User tasks run only while you are signed in: a start-up trigger "
                                   "runs at your first log on after the computer started."}[b])

    def trigger(self):
        b = self.begin.currentData()
        t = self.sched.trigger() if b == "schedule" else {"kind": b}
        if b != "schedule" and self.delay_on.isChecked():
            t["delay"] = self.delay.currentData()
        if self.repeat_on.isChecked():
            t["repeat"] = self.repeat.currentData()
        return t

    def accept(self):
        try:
            units.check({"name": "x", "triggers": [self.trigger()], "actions": [{"program": "/bin/true"}]})
        except ValueError as e:
            QMessageBox.warning(self, "Task Scheduler", str(e))
            return
        super().accept()


# ------------------------------------------------------------------ New Action
class ProgramFields(QWidget):
    def __init__(self, look, action=None):
        super().__init__()
        px = look.px
        a = action or {}
        lay = QGridLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setHorizontalSpacing(px(8))
        lay.addWidget(QLabel("Program/script:"), 0, 0, 1, 2)
        self.program = QLineEdit(a.get("program", ""))
        self.program.setObjectName("program")
        lay.addWidget(self.program, 1, 0)
        self.browse = QPushButton("Browse...")
        self.browse.setObjectName("btn_browse")
        self.browse.clicked.connect(self._browse)
        lay.addWidget(self.browse, 1, 1)
        lay.addWidget(QLabel("Add arguments (optional):"), 2, 0)
        self.arguments = QLineEdit(a.get("arguments", ""))
        self.arguments.setObjectName("arguments")
        lay.addWidget(self.arguments, 2, 1)
        lay.addWidget(QLabel("Start in (optional):"), 3, 0)
        self.start_in = QLineEdit(a.get("start_in", ""))
        self.start_in.setObjectName("startIn")
        lay.addWidget(self.start_in, 3, 1)
        lay.setColumnStretch(0, 1)
        lay.setColumnStretch(1, 1)

    def _browse(self):
        p = filedialog.open(self, "Open", folder=os.path.expanduser("~"))
        if p:
            self.program.setText(p)

    def action(self):
        return {"program": self.program.text().strip(), "arguments": self.arguments.text().strip(),
                "start_in": self.start_in.text().strip()}

    def set_enabled(self, on):
        for w in (self.program, self.browse, self.arguments, self.start_in):
            w.setEnabled(on)


class ActionDialog(QDialog):
    def __init__(self, look, parent=None, action=None, editable=True):
        super().__init__(parent)
        self.setWindowTitle("Edit Action" if action else "New Action")
        self.setObjectName("actionDialog")
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(px(11), px(11), px(11), px(11))
        bl.addWidget(QLabel("You must specify what action this task will perform."))
        row = QHBoxLayout()
        row.addWidget(QLabel("Action:"))
        kind = QComboBox()
        kind.addItem("Start a program")
        row.addWidget(kind, 1)
        bl.addLayout(row)
        box = QGroupBox("Settings")
        gl = QVBoxLayout(box)
        self.fields = ProgramFields(look, action)
        gl.addWidget(self.fields)
        bl.addWidget(box)
        bl.addStretch(1)
        lay.addWidget(body, 1)
        strip = Strip(look, [("ok", "OK"), ("cancel", "Cancel")])
        strip.buttons["ok"].setDefault(True)
        strip.buttons["ok"].clicked.connect(self.accept)
        strip.buttons["cancel"].clicked.connect(self.reject)
        strip.buttons["ok"].setEnabled(editable)
        self.fields.set_enabled(editable)
        lay.addWidget(strip)
        self.resize(px(460), px(300))

    def action(self):
        return self.fields.action()

    def accept(self):
        try:
            units.exec_line(self.action())
        except ValueError as e:
            QMessageBox.warning(self, "Task Scheduler", str(e).capitalize() + ".")
            return
        super().accept()


# ------------------------------------------------------------------ Create Task / Properties
class TaskDialog(QDialog):
    """Create Task (spec None, task None), or the Properties of a task. editable=False shows
    the task read-only with the reason at the top."""

    def __init__(self, look, parent=None, spec=None, task=None, editable=True, reason="",
                 history=None, open_file=None):
        super().__init__(parent)
        self.look = look
        self.task = task
        self.editable = editable
        px = look.px
        if task is not None:
            self.setWindowTitle("%s Properties (Local Computer)" % task.name)
        else:
            self.setWindowTitle("Create Task")
        self.setObjectName("taskDialog")
        spec = dict(spec or {})
        if task is not None and not spec:
            spec = task_to_spec(task)
        self.spec = spec
        self.triggers = [dict(t) for t in spec.get("triggers", [])]
        self.actions = [dict(a) for a in spec.get("actions", [])]
        st = dict(units.DEFAULT_SETTINGS, **(spec.get("settings") or {}))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(px(11), px(11), px(11), px(11))
        if reason:
            r = QLabel(amp(reason))
            r.setObjectName("readOnlyNote")
            r.setWordWrap(True)
            bl.addWidget(r)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("tabs")
        bl.addWidget(self.tabs, 1)
        # General
        g = QWidget()
        g.setObjectName("page")
        gl = QGridLayout(g)
        gl.setContentsMargins(px(11), px(11), px(11), px(11))
        gl.addWidget(QLabel("Name:"), 0, 0)
        self.name = QLineEdit(spec.get("name", ""))
        self.name.setObjectName("name")
        gl.addWidget(self.name, 0, 1)
        gl.addWidget(QLabel("Location:"), 1, 0)
        gl.addWidget(QLabel(amp(task.location) if task else "\\"), 1, 1)
        gl.addWidget(QLabel("Author:"), 2, 0)
        gl.addWidget(QLabel(amp(spec.get("author") or (task.author if task else model.user_name()))), 2, 1)
        gl.addWidget(QLabel("Description:"), 3, 0, Qt.AlignmentFlag.AlignTop)
        self.desc = QPlainTextEdit(spec.get("description", ""))
        self.desc.setObjectName("description")
        self.desc.setMaximumHeight(px(70))
        gl.addWidget(self.desc, 3, 1)
        sec = QGroupBox("Security options")
        sl = QVBoxLayout(sec)
        scope_user = task is None or task.scope == "user"
        sl.addWidget(QLabel("When running the task, use the following user account:"))
        sl.addWidget(QLabel("    " + amp(model.user_name() if scope_user else "SYSTEM (system manager)")))
        sl.addWidget(QLabel("Run only when user is logged on" if scope_user
                            else "Run whether user is logged on or not"))
        gl.addWidget(sec, 4, 0, 1, 2)
        self.enabled = QCheckBox("Enabled")
        self.enabled.setObjectName("enabled")
        self.enabled.setChecked(bool(spec.get("enabled", True)))
        gl.addWidget(self.enabled, 5, 0, 1, 2)
        gl.setRowStretch(6, 1)
        self.tabs.addTab(g, "General")
        # Triggers
        tw = QWidget()
        tw.setObjectName("page")
        tl = QVBoxLayout(tw)
        tl.setContentsMargins(px(11), px(11), px(11), px(11))
        tl.addWidget(QLabel("When you create a task, you can specify the conditions that will trigger the task."))
        self.trig_list = QTreeWidget()
        self.trig_list.setObjectName("list")
        self.trig_list.setHeaderLabels(["Trigger", "Details", "Status"])
        self.trig_list.setRootIsDecorated(False)
        self.trig_list.itemDoubleClicked.connect(lambda *_: self._edit_trigger())
        tl.addWidget(self.trig_list, 1)
        self.raw = QLabel("")
        self.raw.setObjectName("dim")
        self.raw.setWordWrap(True)
        self.raw.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        tl.addWidget(self.raw)
        tl.addLayout(self._buttons("trig", self._new_trigger, self._edit_trigger, self._del_trigger))
        self.tabs.addTab(tw, "Triggers")
        # Actions
        aw = QWidget()
        aw.setObjectName("page")
        alay = QVBoxLayout(aw)
        alay.setContentsMargins(px(11), px(11), px(11), px(11))
        alay.addWidget(QLabel("When you create a task, you must specify the action that will occur when your task starts."))
        self.act_list = QTreeWidget()
        self.act_list.setObjectName("list")
        self.act_list.setHeaderLabels(["Action", "Details"])
        self.act_list.setRootIsDecorated(False)
        self.act_list.itemDoubleClicked.connect(lambda *_: self._edit_action())
        alay.addWidget(self.act_list, 1)
        alay.addLayout(self._buttons("act", self._new_action, self._edit_action, self._del_action))
        self.tabs.addTab(aw, "Actions")
        # Conditions
        cw = QWidget()
        cw.setObjectName("page")
        cl = QVBoxLayout(cw)
        cl.setContentsMargins(px(11), px(11), px(11), px(11))
        cl.addWidget(QLabel("Specify the conditions that, along with the trigger, determine whether the task should run. "
                            "The task will not run if any condition specified here is not true."))
        box = QGroupBox("Power")
        bxl = QVBoxLayout(box)
        self.ac_power = QCheckBox("Start the task only if the computer is on AC power")
        self.ac_power.setObjectName("acPower")
        self.ac_power.setChecked(bool(st.get("ac_power")))
        bxl.addWidget(self.ac_power)
        cl.addWidget(box)
        n = QLabel("Idle, network and wake-to-run conditions are not offered: user timers have no such settings.")
        n.setObjectName("dim")
        n.setWordWrap(True)
        cl.addWidget(n)
        cl.addStretch(1)
        self.tabs.addTab(cw, "Conditions")
        # Settings
        sw = QWidget()
        sw.setObjectName("page")
        sgl = QGridLayout(sw)
        sgl.setContentsMargins(px(11), px(11), px(11), px(11))
        sgl.addWidget(QLabel("Specify additional settings that affect the behavior of the task."), 0, 0, 1, 2)
        self.persistent = QCheckBox("Run task as soon as possible after a scheduled start is missed")
        self.persistent.setObjectName("persistent")
        self.persistent.setChecked(bool(st.get("persistent")))
        sgl.addWidget(self.persistent, 1, 0, 1, 2)
        self.rnd_on = QCheckBox("Delay task for up to (random delay):")
        self.rnd_on.setObjectName("randomOn")
        self.rnd_on.setChecked(bool(st.get("random_delay")))
        self.rnd = span_combo(DELAYS, st.get("random_delay") or 1800)
        self.rnd.setObjectName("randomDelay")
        sgl.addWidget(self.rnd_on, 2, 0)
        sgl.addWidget(self.rnd, 2, 1)
        self.to_on = QCheckBox("Stop the task if it runs longer than:")
        self.to_on.setObjectName("timeoutOn")
        self.to_on.setChecked(bool(st.get("timeout")))
        self.to = span_combo(SPANS, st.get("timeout") or 259200)
        self.to.setObjectName("timeout")
        sgl.addWidget(self.to_on, 3, 0)
        sgl.addWidget(self.to, 3, 1)
        n = QLabel("The task can always be run on demand (Run). A new run does not start while it is still running.")
        n.setObjectName("dim")
        n.setWordWrap(True)
        sgl.addWidget(n, 4, 0, 1, 2)
        sgl.setRowStretch(5, 1)
        self.tabs.addTab(sw, "Settings")
        if history is not None:
            self.history = HistoryView(look, history)
            self.tabs.addTab(self.history, "History")
        lay.addWidget(body, 1)
        strip = Strip(look, [("ok", "OK"), ("cancel", "Cancel")])
        self.strip = strip
        strip.buttons["ok"].setDefault(True)
        strip.buttons["ok"].clicked.connect(self.accept)
        strip.buttons["cancel"].clicked.connect(self.reject)
        if open_file is not None:
            ob = QPushButton("Open unit file")
            ob.setObjectName("btn_open_file")
            ob.setToolTip("Opens the .timer file in the default text editor. Changes there are yours: "
                          "run systemctl --user daemon-reload afterwards.")
            ob.clicked.connect(open_file)
            strip.layout().insertWidget(0, ob)
            strip.buttons["open_file"] = ob
        lay.addWidget(strip)
        for lst in (self.trig_list, self.act_list):
            lst.itemSelectionChanged.connect(self._sync_buttons)
        self._fill()
        if not editable:
            for w in (self.name, self.desc, self.enabled, self.ac_power, self.persistent, self.rnd_on, self.rnd,
                      self.to_on, self.to):
                w.setEnabled(False)
            strip.buttons["cancel"].hide()
        self._sync_buttons()
        if task is not None and task.raw and task.kind == "timer":
            self.raw.setText("\n".join(r for _, r in task.triggers) or "")
        self.resize(px(640), px(520))

    def _buttons(self, key, new, edit, delete):
        row = QHBoxLayout()
        for k, text, fn in (("new", "New...", new), ("edit", "Edit...", edit), ("del", "Delete", delete)):
            b = QPushButton(text)
            b.setObjectName("btn_%s_%s" % (key, k))
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        return row

    def _sync_buttons(self):
        """Edit... / Delete follow the selection (greyed with no row picked); Delete and New only on an
        editable task. Edit... on a task not created here shows its unit file line (read-only)."""
        for key, lst in (("trig", self.trig_list), ("act", self.act_list)):
            picked = lst.currentItem() is not None and lst.currentItem().isSelected()
            for k, on in (("edit", picked), ("del", picked and self.editable), ("new", self.editable)):
                b = self.findChild(QPushButton, "btn_%s_%s" % (key, k))
                if b is not None:
                    b.setEnabled(on)

    def _fill(self):
        self.trig_list.clear()
        if self.task is not None and not self.task.owned:
            for text, raw in self.task.triggers:
                QTreeWidgetItem(self.trig_list, ["On a schedule" if "OnCalendar" in raw else
                                                 ("At log on" if "OnStartup" in raw else "At startup" if "OnBoot" in raw
                                                  else raw.split("=")[0]), text,
                                                 "Enabled" if self.task.enabled else "Disabled"])
        else:
            for t in self.triggers:
                QTreeWidgetItem(self.trig_list, [KIND_TEXT.get(t.get("kind"), t.get("kind", "")), trigger_text(t),
                                                 "Enabled"])
        self.act_list.clear()
        for a in self.actions:
            QTreeWidgetItem(self.act_list, ["Start a program", action_text(a)])
        for l in (self.trig_list, self.act_list):
            l.resizeColumnToContents(0)

    def _new_trigger(self):
        d = TriggerDialog(self.look, self)
        if d.exec():
            self.triggers.append(d.trigger())
            self._fill()

    def _edit_trigger(self):
        it = self.trig_list.currentItem()
        i = self.trig_list.indexOfTopLevelItem(it)
        if i < 0:
            return
        if self.task is not None and not self.task.owned:
            # the rows of a task not created here are its unit file's lines, not trigger dicts: Edit...
            # used to do nothing at all (no dict behind the row); it shows the line and where to change it
            raw = self.task.triggers[i][1] if i < len(self.task.triggers) else ""
            where = ("Edit... in the Actions pane changes it (a drop-in)." if "change" in self.task.ops
                     else "This task is read-only here.")
            QMessageBox.information(self, "Task Scheduler", "%s\n\n%s\n\n%s" % (it.text(1), raw, where))
            return None
        if i >= len(self.triggers):
            return
        d = TriggerDialog(self.look, self, self.triggers[i], editable=self.editable)
        if d.exec() and self.editable:
            self.triggers[i] = d.trigger()
            self._fill()
        return d

    def _del_trigger(self):
        i = self.trig_list.indexOfTopLevelItem(self.trig_list.currentItem())
        if 0 <= i < len(self.triggers):
            del self.triggers[i]
            self._fill()

    def _new_action(self):
        d = ActionDialog(self.look, self)
        if d.exec():
            self.actions.append(d.action())
            self._fill()

    def _edit_action(self):
        i = self.act_list.indexOfTopLevelItem(self.act_list.currentItem())
        if i < 0 or i >= len(self.actions):
            return
        d = ActionDialog(self.look, self, self.actions[i], editable=self.editable)
        if d.exec() and self.editable:
            self.actions[i] = d.action()
            self._fill()

    def _del_action(self):
        i = self.act_list.indexOfTopLevelItem(self.act_list.currentItem())
        if 0 <= i < len(self.actions):
            del self.actions[i]
            self._fill()

    def result_spec(self):
        return {"name": self.name.text().strip(), "description": self.desc.toPlainText().strip(),
                "author": self.spec.get("author") or model.user_name(), "created": self.spec.get("created"),
                "triggers": self.triggers, "actions": self.actions,
                "settings": {"persistent": self.persistent.isChecked(),
                             "random_delay": self.rnd.currentData() if self.rnd_on.isChecked() else 0,
                             "timeout": self.to.currentData() if self.to_on.isChecked() else 0,
                             "ac_power": self.ac_power.isChecked()},
                "enabled": self.enabled.isChecked()}

    def accept(self):
        if not self.editable:
            super().accept()
            return
        try:
            units.check(self.result_spec())
        except ValueError as e:
            QMessageBox.warning(self, "Task Scheduler", str(e))
            return
        super().accept()


def task_to_spec(task):
    """The editable dict of a task (own tasks: their JSON; others: what can be shown)."""
    if task.spec:
        spec = dict(task.spec)
        spec["enabled"] = task.enabled
        return spec
    return {"name": task.name, "description": task.description, "author": task.author,
            "created": task.created, "triggers": [], "actions": list(task.actions),
            "settings": {"persistent": bool(task.settings.get("persistent")),
                         "random_delay": task.settings.get("random_delay") or 0,
                         "timeout": task.settings.get("timeout") or 0,
                         "ac_power": bool(task.settings.get("ac_power"))},
            "enabled": task.enabled}


# ------------------------------------------------------------------ History
class HistoryView(QWidget):
    def __init__(self, look, rows):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        px = look.px
        lay.setContentsMargins(px(4), px(4), px(4), px(4))
        self.count = QLabel("")
        lay.addWidget(self.count)
        self.grid = QTreeWidget()
        self.grid.setObjectName("grid")
        self.grid.setRootIsDecorated(False)
        self.grid.setHeaderLabels(["Level", "Date and Time", "Event ID", "Task Category",
                                   "Operational Code", "Correlation Id", "Message"])
        lay.addWidget(self.grid, 1)
        self.set_rows(rows)

    def set_rows(self, rows):
        self.grid.clear()
        if rows is None:
            self.count.setText("History is not recorded for this kind of task.")
            return
        self.count.setText("Number of events: %s" % fmt.num(len(rows), 0))
        for r in rows:
            QTreeWidgetItem(self.grid, [r["level"], datetime_text(r["time"]), str(r["event_id"] or ""),
                                        r["category"], r["op"], r["correlation"], r["message"]])
        for i in range(6):
            self.grid.resizeColumnToContents(i)


def datetime_text(t):
    """The 'Next Run Time' form: date and time with seconds, in the regional format."""
    if not t:
        return ""
    return "%s %s" % (fmt.date(t), fmt.time(t, long=True))


# ------------------------------------------------------------------ Create Basic Task wizard
class BasicWizard(QDialog):
    STEPS = ("Create a Basic Task", "Trigger", "When", "Action", "Start a Program", "Finish")

    def __init__(self, look, parent=None):
        super().__init__(parent)
        self.look = look
        self.setWindowTitle("Create Basic Task Wizard")
        self.setObjectName("basicWizard")
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QLabel("  Create a Basic Task")
        head.setObjectName("wizTitle")
        self.head = head
        lay.addWidget(head)
        mid = QHBoxLayout()
        mid.setSpacing(0)
        steps = QWidget()
        steps.setObjectName("steps")
        sl = QVBoxLayout(steps)
        sl.setContentsMargins(0, px(6), 0, px(6))
        self.step_labels = []
        for s in self.STEPS:
            l = QLabel(s)
            l.setObjectName("step")
            sl.addWidget(l)
            self.step_labels.append(l)
        sl.addStretch(1)
        steps.setFixedWidth(px(150))
        mid.addWidget(steps)
        self.pages = QStackedWidget()
        self.pages.setObjectName("pages")
        mid.addWidget(self.pages, 1)
        lay.addLayout(mid, 1)
        # page 0: name
        p0 = self._page("Use this wizard to quickly schedule a common task. For more advanced options or "
                        "settings such as multiple task actions or triggers, use the Create Task command in "
                        "the Actions pane.")
        f = QFormLayout()
        self.name = QLineEdit()
        self.name.setObjectName("name")
        self.desc = QPlainTextEdit()
        self.desc.setObjectName("description")
        self.desc.setMaximumHeight(px(80))
        f.addRow("Name:", self.name)
        f.addRow("Description:", self.desc)
        p0.layout().addLayout(f)
        p0.layout().addStretch(1)
        # page 1: trigger
        p1 = self._page("When do you want the task to start?")
        self.trig_group = QButtonGroup(self)
        self.trig_radios = {}
        for k, text in (("daily", "Daily"), ("weekly", "Weekly"), ("monthly", "Monthly"), ("once", "One time"),
                        ("boot", "When the computer starts"), ("logon", "When I log on")):
            r = QRadioButton(text)
            r.setObjectName("trig_" + k)
            self.trig_group.addButton(r)
            self.trig_radios[k] = r
            p1.layout().addWidget(r)
        self.trig_radios["daily"].setChecked(True)
        n = QLabel("User tasks run while you are signed in: \"When the computer starts\" runs at your first "
                   "log on after a start.")
        n.setObjectName("dim")
        n.setWordWrap(True)
        p1.layout().addWidget(n)
        p1.layout().addStretch(1)
        # page 2: when
        p2 = self._page("")
        self.when_title = p2.findChild(QLabel, "pageText")
        self.sched = ScheduleEditor(look, "daily", None, show_kind=False)
        p2.layout().addWidget(self.sched)
        # page 3: action
        p3 = self._page("What action do you want the task to perform?")
        r = QRadioButton("Start a program")
        r.setChecked(True)
        p3.layout().addWidget(r)
        p3.layout().addStretch(1)
        # page 4: program
        p4 = self._page("")
        self.fields = ProgramFields(look)
        p4.layout().addWidget(self.fields)
        p4.layout().addStretch(1)
        # page 5: summary
        p5 = self._page("")
        self.summary = QLabel("")
        self.summary.setObjectName("summary")
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        p5.layout().addWidget(self.summary)
        self.open_props = QCheckBox("Open the Properties dialog for this task when I click Finish")
        self.open_props.setObjectName("openProps")
        p5.layout().addStretch(1)
        p5.layout().addWidget(self.open_props)
        n = QLabel("When you click Finish, the new task is created and added to your schedule.")
        n.setObjectName("dim")
        p5.layout().addWidget(n)
        strip = Strip(look, [("back", "< Back"), ("next", "Next >"), ("finish", "Finish"), ("cancel", "Cancel")])
        self.strip = strip
        strip.buttons["back"].clicked.connect(self.back)
        strip.buttons["next"].clicked.connect(self.next)
        strip.buttons["finish"].clicked.connect(self.finish)
        strip.buttons["cancel"].clicked.connect(self.reject)
        lay.addWidget(strip)
        self.at = 0
        self.show_page(0)
        self.resize(px(640), px(460))

    def _page(self, text):
        w = QWidget()
        w.setObjectName("page")
        l = QVBoxLayout(w)
        px = self.look.px
        l.setContentsMargins(px(14), px(12), px(14), px(12))
        t = QLabel(text)
        t.setObjectName("pageText")
        t.setWordWrap(True)
        l.addWidget(t)
        self.pages.addWidget(w)
        return w

    def trigger_kind(self):
        for k, r in self.trig_radios.items():
            if r.isChecked():
                return k
        return "daily"

    def path(self):
        k = self.trigger_kind()
        return [0, 1] + ([2] if k not in ("boot", "logon") else []) + [3, 4, 5]

    def show_page(self, i):
        self.at = i
        self.pages.setCurrentIndex(i)
        for n, l in enumerate(self.step_labels):
            l.setObjectName("stepNow" if n == i else "step")
            l.style().unpolish(l)
            l.style().polish(l)
        k = self.trigger_kind()
        self.step_labels[2].setText({"boot": "When", "logon": "When"}.get(k, KIND_TEXT.get(k, "When")))
        self.step_labels[2].setVisible(k not in ("boot", "logon"))
        heads = {0: "Create a Basic Task", 1: "Task Trigger", 2: KIND_TEXT.get(k, ""), 3: "Action",
                 4: "Start a Program", 5: "Summary"}
        self.head.setText("  " + heads[i])
        if i == 2:
            self.sched.set_kind(k)
            self.when_title.setText({"once": "Start once at:", "daily": "Start every day at:",
                                     "weekly": "Start at this time on the days checked:",
                                     "monthly": "Start at this time on the months and days checked:"}[k])
        if i == 5:
            sp = self.spec()
            self.summary.setText("Name:\t%s\nDescription:\t%s\n\nTrigger:\t%s\nAction:\tStart a program; %s"
                                 % (sp["name"], sp["description"], trigger_text(sp["triggers"][0]),
                                    action_text(sp["actions"][0])))
        p = self.path()
        self.strip.buttons["back"].setEnabled(i != 0)
        self.strip.buttons["next"].setVisible(i != 5)
        self.strip.buttons["finish"].setVisible(i == 5)
        (self.strip.buttons["finish"] if i == 5 else self.strip.buttons["next"]).setDefault(True)

    def _check(self):
        """A sentence for the user when the current page is not complete, else ''."""
        if self.at == 0 and not self.name.text().strip():
            return "Enter a name for the task."
        if self.at == 2:
            try:
                units.check({"name": "x", "triggers": [self.sched.trigger()], "actions": [{"program": "/bin/true"}]})
            except ValueError as e:
                return str(e)
        if self.at == 4:
            try:
                units.exec_line(self.fields.action())
            except ValueError as e:
                return str(e).capitalize() + "."
        return ""

    def next(self):
        msg = self._check()
        if msg:
            QMessageBox.warning(self, "Task Scheduler", msg)
            return
        p = self.path()
        self.show_page(p[p.index(self.at) + 1])

    def back(self):
        p = self.path()
        self.show_page(p[max(0, p.index(self.at) - 1)])

    def spec(self):
        k = self.trigger_kind()
        trig = self.sched.trigger() if k not in ("boot", "logon") else {"kind": k}
        return {"name": self.name.text().strip(), "description": self.desc.toPlainText().strip(),
                "author": model.user_name(), "created": None, "triggers": [trig],
                "actions": [self.fields.action()], "settings": dict(units.DEFAULT_SETTINGS), "enabled": True}

    def finish(self):
        try:
            units.check(self.spec())
        except ValueError as e:
            QMessageBox.warning(self, "Task Scheduler", str(e))
            return
        self.accept()


# ---------------------------------------------------------------------------------------------
# full control with warnings (2026-11-16): the red warning, Edit for timers not created here and
# for cron lines
class WarningBox(QDialog):
    """The red warning: yellow triangle, red headline, what happens, Yes / No (No is the default)."""
    answered = pyqtSignal(str)

    def __init__(self, look, parent, head, text, title="Task Scheduler"):
        super().__init__(parent)
        import icons
        self.setObjectName("dangerWarning")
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
        ic.setPixmap(icons.icon("warning", px(32)).pixmap(QSize(px(32), px(32))))
        ic.setAlignment(Qt.AlignmentFlag.AlignTop)
        bl.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(px(8))
        self.head = QLabel(amp(head))
        self.head.setObjectName("dangerHead")
        self.head.setWordWrap(True)
        col.addWidget(self.head)
        self.text = QLabel(text)
        self.text.setObjectName("messageText")
        self.text.setWordWrap(True)
        self.text.setMinimumWidth(px(380))
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        col.addWidget(self.text)
        bl.addLayout(col, 1)
        lay.addWidget(body, 1)
        self.strip = Strip(look, (("yes", "&Yes"), ("no", "&No")))
        lay.addWidget(self.strip)
        for key, b in self.strip.buttons.items():
            b.clicked.connect(lambda _c=False, k=key: self.press(k))
        self.strip.buttons["no"].setDefault(True)
        self.strip.buttons["no"].setFocus()

    def press(self, key):
        self.answer = key
        self.answered.emit(key)
        self.done(1 if key == "yes" else 0)


def _schedule_lines(task):
    out = []
    for _text, raw in task.triggers:
        for part in raw.split("; "):
            if "=" in part:
                out.append(part.strip())
    return out


class TimerEdit(QDialog):
    """Edit for a timer not created here (user or system): the schedule as systemd lines with
    plain words under them, the command, Persistent and the random delay. Written as this
    app's drop-ins; the unit files stay as they are."""

    def __init__(self, look, parent, task):
        super().__init__(parent)
        self.task = task
        self.look = look
        self.setObjectName("timerEdit")
        self.setWindowTitle("Edit %s" % task.name)
        px = look.px
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        body = QWidget()
        body.setObjectName("page")
        g = QGridLayout(body)
        g.setContentsMargins(px(12), px(12), px(12), px(12))
        g.setHorizontalSpacing(px(8))
        g.setVerticalSpacing(px(7))
        head = QLabel("Triggers, one systemd line each (OnCalendar=, OnBootSec=, OnStartupSec=, OnActiveSec=, "
                      "OnUnitActiveSec=, OnUnitInactiveSec=):")
        head.setWordWrap(True)
        g.addWidget(head, 0, 0, 1, 2)
        self.schedule = QPlainTextEdit("\n".join(_schedule_lines(task)))
        self.schedule.setObjectName("schedule")
        self.schedule.setFixedHeight(px(80))
        g.addWidget(self.schedule, 1, 0, 1, 2)
        self.words = QLabel("")
        self.words.setObjectName("dim")
        self.words.setWordWrap(True)
        g.addWidget(self.words, 2, 0, 1, 2)
        g.addWidget(QLabel("Program/script and arguments:"), 3, 0, 1, 2)
        a = task.actions[0] if task.actions else {"program": "", "arguments": ""}
        self.command = QLineEdit((a["program"] + (" " + a["arguments"] if a["arguments"] else "")).strip())
        self.command.setObjectName("command")
        if task.exec_count > 1:
            self.command.setEnabled(False)
            self.command.setToolTip("This service runs %d commands: change them in its unit file." % task.exec_count)
        g.addWidget(self.command, 4, 0, 1, 2)
        self.persistent = QCheckBox("Run task as soon as possible after a scheduled start is missed")
        self.persistent.setChecked(bool(task.settings.get("persistent")))
        g.addWidget(self.persistent, 5, 0, 1, 2)
        g.addWidget(QLabel("Delay task for up to (random delay):"), 6, 0)
        self.delay = QSpinBox()
        self.delay.setObjectName("randomDelay")
        self.delay.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.delay.setRange(0, 86400)
        self.delay.setSuffix(" seconds")
        self.delay.setValue(int(task.settings.get("random_delay") or 0))
        self.delay.setFixedWidth(px(130))
        g.addWidget(self.delay, 6, 1, Qt.AlignmentFlag.AlignLeft)
        where = ("/etc/systemd/system/%s.d/%s" % (task.unit, model.DROPIN)) if task.scope == "system" else \
            os.path.join(model.unit_dir(), task.unit + ".d", model.DROPIN)
        note = ("OK writes these settings to %s (a drop-in: the unit file %s is not changed; \"Use the unit file's "
                "schedule\" deletes it again)." % (where, task.fragment or task.unit))
        if task.scope == "system":
            note += " systemd asks for your password (polkit)."
        self.note = QLabel(amp(note))
        self.note.setObjectName("dim")
        self.note.setWordWrap(True)
        g.addWidget(self.note, 7, 0, 1, 2)
        self.error = QLabel("")
        self.error.setObjectName("error")
        self.error.setWordWrap(True)
        g.addWidget(self.error, 8, 0, 1, 2)
        g.setColumnStretch(1, 1)
        lay.addWidget(body, 1)
        self.strip = Strip(look, (("ok", "OK"), ("cancel", "Cancel")))
        self.strip.buttons["ok"].clicked.connect(self.accept)
        self.strip.buttons["cancel"].clicked.connect(self.reject)
        self.strip.buttons["ok"].setDefault(True)
        lay.addWidget(self.strip)
        self.schedule.textChanged.connect(self._words)
        self._words()
        self.setMinimumWidth(px(520))
        self.resize(px(560), px(420))

    def value(self):
        return {"schedule": [x for x in self.schedule.toPlainText().splitlines() if x.strip()],
                "command": self.command.text().strip() if self.command.isEnabled() else "",
                "persistent": self.persistent.isChecked(), "random_delay": self.delay.value()}

    def _words(self):
        sec = {}
        for x in self.value()["schedule"]:
            k, eq, v = x.partition("=")
            if eq:
                sec.setdefault(k.strip(), []).append(v.strip())
        try:
            trig = sched.timer_triggers(sec, user=(self.task.scope == "user"))
            self.words.setText("\n".join(text for text, _raw in trig) or "No trigger.")
        except Exception as e:                               # the words are a preview only
            self.words.setText("(%s)" % e)

    def accept(self):
        try:
            model.timer_dropins(self.value(), self.task)
        except model.ChangeRefused as e:
            self.error.setText(amp(e))
            return
        super().accept()


class CronEdit(QDialog):
    """Edit for one cron line: the schedule (five fields or @word) with plain words, the user
    (/etc files), the command."""

    def __init__(self, look, parent, task):
        super().__init__(parent)
        self.task = task
        self.setObjectName("cronEdit")
        self.setWindowTitle("Edit %s" % task.name)
        px = look.px
        c = task.cron
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        body = QWidget()
        body.setObjectName("page")
        g = QGridLayout(body)
        g.setContentsMargins(px(12), px(12), px(12), px(12))
        g.setHorizontalSpacing(px(8))
        g.setVerticalSpacing(px(7))
        g.addWidget(QLabel("Schedule (minute hour day month weekday, or @reboot, @daily ...):"), 0, 0, 1, 2)
        self.schedule = QLineEdit(c["schedule"])
        self.schedule.setObjectName("cronSchedule")
        g.addWidget(self.schedule, 1, 0, 1, 2)
        self.words = QLabel("")
        self.words.setObjectName("dim")
        g.addWidget(self.words, 2, 0, 1, 2)
        r = 3
        self.user = None
        if c["system"]:
            g.addWidget(QLabel("Run as user:"), r, 0)
            self.user = QLineEdit(c.get("user") or "root")
            self.user.setObjectName("cronUser")
            g.addWidget(self.user, r, 1)
            r += 1
        g.addWidget(QLabel("Command:"), r, 0, 1, 2)
        self.command = QLineEdit(c["command"])
        self.command.setObjectName("cronCommand")
        g.addWidget(self.command, r + 1, 0, 1, 2)
        where = c["etc"] if c["system"] else "your crontab"
        note = "OK changes line %d of %s; the whole file is backed up first." % (c["line"], where)
        if c["system"]:
            note += " systemd asks for your password (polkit)."
        self.note = QLabel(amp(note))
        self.note.setObjectName("dim")
        self.note.setWordWrap(True)
        g.addWidget(self.note, r + 2, 0, 1, 2)
        self.error = QLabel("")
        self.error.setObjectName("error")
        self.error.setWordWrap(True)
        g.addWidget(self.error, r + 3, 0, 1, 2)
        g.setColumnStretch(1, 1)
        lay.addWidget(body, 1)
        self.strip = Strip(look, (("ok", "OK"), ("cancel", "Cancel")))
        self.strip.buttons["ok"].clicked.connect(self.accept)
        self.strip.buttons["cancel"].clicked.connect(self.reject)
        self.strip.buttons["ok"].setDefault(True)
        lay.addWidget(self.strip)
        self.schedule.textChanged.connect(self._words)
        self._words()
        self.resize(px(520), px(260))

    def value(self):
        v = {"schedule": self.schedule.text().strip(), "command": self.command.text().strip()}
        if self.user is not None:
            v["user"] = self.user.text().strip()
        return v

    def _words(self):
        try:
            self.words.setText(sched.cron_text(" ".join(self.schedule.text().split())))
        except Exception:
            self.words.setText("")

    def accept(self):
        try:
            model.cron_line(self.task, self.value())
        except model.ChangeRefused as e:
            self.error.setText(amp(e))
            return
        super().accept()
