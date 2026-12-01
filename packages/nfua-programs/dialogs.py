"""The dialogs of an uninstall: confirmation (with everything the simulation lists), refusal,
the visible job with the package tool's live output, and plain messages.

None of them blocks: they are opened with open() and answer through signals, so the window
(and the tests) keep running."""

import threading

from PyQt6.QtCore import QProcess, QProcessEnvironment, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QListWidget, QPlainTextEdit,
                             QProgressBar, QPushButton, QVBoxLayout, QWidget)

import wire   # noqa: E402,F401  (puts nfua_common on the path)
from nfua_common import fmt   # noqa: E402

import icons
import tools
import uninstall

TITLE = "Uninstall a program"


class Dialog(QDialog):
    kind = "dialog"

    def __init__(self, parent, look, main_text, icon=None, width=460):
        super().__init__(parent)
        self.look = look
        px = look.px
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setFixedWidth(px(width))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        top = QWidget(self)
        row = QHBoxLayout(top)
        row.setContentsMargins(px(18), px(18), px(18), px(16))
        row.setSpacing(px(12))
        if icon is not None:
            pic = QLabel(top)
            pic.setPixmap(icon)
            pic.setFixedSize(icon.size())
            row.addWidget(pic, 0, Qt.AlignmentFlag.AlignTop)
        col = QWidget(top)
        self.body = QVBoxLayout(col)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(px(8))
        self.main = QLabel(main_text, col)
        self.main.setObjectName("dlgmain")
        self.main.setWordWrap(True)
        self.main.setTextFormat(Qt.TextFormat.PlainText)
        self.body.addWidget(self.main)
        row.addWidget(col, 1)
        outer.addWidget(top, 1)
        strip = QWidget(self)
        strip.setObjectName("strip")
        self.strip = QHBoxLayout(strip)
        self.strip.setContentsMargins(px(16), px(11), px(16), px(11))
        self.strip.setSpacing(px(8))
        self.strip.addStretch(1)
        outer.addWidget(strip, 0)
        self.buttons = {}

    def text(self, text, name=None, wrap=True):
        l = QLabel(text, self)
        l.setWordWrap(wrap)
        l.setTextFormat(Qt.TextFormat.PlainText)
        l.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if name:
            l.setObjectName(name)
        self.body.addWidget(l)
        return l

    def listing(self, lines, max_rows=8):
        w = QListWidget(self)
        w.setObjectName("dlglist")
        w.addItems(lines)
        w.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        w.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        row = self.look.px(19)
        w.setFixedHeight(row * max(1, min(max_rows, len(lines))) + self.look.px(6))
        self.body.addWidget(w)
        return w

    def button(self, key, text, slot, default=False):
        b = QPushButton(text, self)
        b.setMinimumWidth(self.look.px(86))
        b.setAutoDefault(False)
        b.clicked.connect(slot)
        self.strip.addWidget(b)
        self.buttons[key] = b
        if default:
            b.setDefault(True)
            b.setFocus()
        return b

    def lines(self):
        """Every text of the dialog (for --status and the tests)."""
        out = []
        for w in self.findChildren(QLabel):
            if w.text():
                out.append(w.text())
        for w in self.findChildren(QListWidget):
            out += [w.item(i).text() for i in range(w.count())]
        for w in self.findChildren(QCheckBox):
            out.append(w.text())
        return out


def size_text(n):
    return fmt.size(n) if n else ""


class ConfirmDialog(Dialog):
    """'Are you sure you want to uninstall X?' with everything that would happen."""
    kind = "confirm"
    confirmed = pyqtSignal(bool)

    def __init__(self, parent, look, pl, repair=False):
        name = pl.title
        if repair:
            main = "Repair %s?" % name
        elif len(pl.main) > 1 and pl.kind == "deb":
            main = "Are you sure you want to uninstall these %d packages?" % len(pl.main)
        else:
            main = "Are you sure you want to uninstall %s?" % name
        super().__init__(parent, look, main, icons.program_pixmap(pl.program.icon, look.px(32), pl.program.system))
        self.plan = pl
        self.repair = repair
        self.purge = None
        if repair:
            self.text("The same version (%s) is installed again from the local package cache. "
                      "Nothing is downloaded." % pl.program.version)
        elif pl.handoff:
            self.text("This starts:  %s" % " ".join(pl.handoff), "dlgdim")
        if pl.kind == "deb" and not repair:
            if len(pl.main) > 1:
                rows = [(n, "", 0) for n in pl.main] + list(pl.also)
                self.text("This will remove:")
            else:
                rows = list(pl.also)
                if rows:
                    self.text("This will also remove:")
            if rows:
                self.also_list = self.listing(["%s  %s%s" % (n, v, ("  (%s)" % size_text(s)) if s else "")
                                               for n, v, s in rows])
        if pl.trash:
            self.text("These will be moved to the Trash:")
            self.trash_list = self.listing(["%s  (%s)" % (p, w) for p, w in pl.trash], 6)
        if pl.kept:
            self.text("These stay where they are:")
            self.listing(["%s  (%s)" % (p, w) for p, w in pl.kept], 4)
        if pl.freed and not repair:
            self.text("Space freed: %s" % size_text(pl.freed))
        if pl.orphans and not repair:
            self.text("Afterwards %d automatically installed package%s will no longer be needed by anything "
                      "(%s). They stay installed; you are shown the list again after the uninstall."
                      % (len(pl.orphans), "" if len(pl.orphans) == 1 else "s",
                         ", ".join(pl.orphans[:6]) + (" ..." if len(pl.orphans) > 6 else "")), "dlgdim")
        for note in pl.notes:
            self.text(note, "dlgwarn" if note.startswith("Local patches") else "dlgdim")
        if pl.can_purge and not repair:
            self.purge = QCheckBox(pl.purge_text, self)
            self.purge.setChecked(False)
            self.body.addWidget(self.purge)
        self.button("ok", "Repair" if repair else "Uninstall", self._yes)
        self.button("cancel", "Cancel", self.reject, default=True)

    def _yes(self):
        purge = bool(self.purge is not None and self.purge.isChecked())
        self.accept()
        self.confirmed.emit(purge)


class RefuseDialog(Dialog):
    """Why a program is not uninstalled from here. No Uninstall button."""
    kind = "refuse"

    def __init__(self, parent, look, pl, verb="uninstalled"):
        super().__init__(parent, look, "%s cannot be %s from here." % (pl.title, verb),
                         icons.shield_pixmap(look.px(32)), width=500)
        self.plan = pl
        for headline, details in pl.refused:
            self.text(headline)
            if details:
                self.listing(details, 6)
        self.text("Nothing was changed.", "dlgdim")
        self.button("close", "Close", self.reject, default=True)


class MessageDialog(Dialog):
    kind = "message"
    chosen = pyqtSignal(str)

    def __init__(self, parent, look, main, texts=(), lines=(), buttons=(("close", "Close"),), kind="message", icon=None):
        super().__init__(parent, look, main, icon)
        self.kind = kind
        for t in texts:
            self.text(t)
        if lines:
            self.listing(list(lines), 10)
        for i, (key, label) in enumerate(buttons):
            self.button(key, label, lambda _c=False, k=key: self._pick(k), default=(i == len(buttons) - 1))

    def _pick(self, key):
        self.accept() if key != "close" else self.reject()
        self.chosen.emit(key)


class ProgressDialog(Dialog):
    """The real run as one visible job: checks, then the command(s) with their live output.
    Cancel works only before the first command starts; a running package tool is never killed."""
    kind = "progress"
    job_done = pyqtSignal(bool, str)
    _checked = pyqtSignal(bool, str, object)

    def __init__(self, parent, look, pl, replan, purge=False, action="uninstall"):
        verb = {"uninstall": "Uninstalling", "repair": "Repairing"}[action]
        super().__init__(parent, look, "%s %s..." % (verb, pl.title),
                         icons.program_pixmap(pl.program.icon, look.px(32), pl.program.system), width=520)
        self.plan, self.replan, self.purge, self.action = pl, replan, purge, action
        self.state = "checking"          # checking -> running -> done | failed | cancelled
        self.result_text = ""
        self.output = ""
        self.steps, self.index, self.proc, self.log = [], -1, None, None
        self.commands = []
        self.cancelled = False
        self.status = self.text("Checking...", "dlgdim")
        self.bar = QProgressBar(self)
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 0)
        self.body.addWidget(self.bar)
        self.toggle = QPushButton("Show details", self)
        self.toggle.setObjectName("flat")
        self.toggle.setAutoDefault(False)
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle.clicked.connect(lambda: self.show_details(not self.out.isVisible()))
        self.body.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.out = QPlainTextEdit(self)
        self.out.setObjectName("dlgout")
        self.out.setReadOnly(True)
        self.out.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.out.setFixedHeight(look.px(190))
        self.out.setVisible(False)
        self.body.addWidget(self.out)
        self.logline = self.text("", "dlgdim")
        self.logline.setVisible(False)
        self.cancel = self.button("cancel", "Cancel", self._cancel, default=True)
        self._checked.connect(self._on_checked)
        QTimer.singleShot(0, self.begin)

    # ---------------------------------------------------------------- before the run
    def show_details(self, on):
        self.out.setVisible(on)
        self.toggle.setText("Hide details" if on else "Show details")
        self.adjustSize()

    def begin(self):
        allowed, why = tools.may_change()
        if not allowed:
            return self.finish(False, "Nothing was changed: %s." % why)
        spawn = getattr(self.parent(), "spawn", None)        # the window keeps track of its workers
        if spawn is not None:
            spawn(self._precheck)
        else:
            threading.Thread(target=self._precheck, daemon=True).start()

    def _precheck(self):
        try:
            if self.plan.kind == "deb":
                busy = uninstall.package_tool_running()
                if busy:
                    return self._checked.emit(False, "Another package tool is running: %s. Nothing was changed. "
                                                     "Wait until it has finished and try again." % busy, None)
            now = self.replan()
            same = now.ok and sorted(now.names()) == sorted(self.plan.names()) and now.trash == self.plan.trash \
                and getattr(now, "repair_names", None) == getattr(self.plan, "repair_names", None)
            if not same:
                return self._checked.emit(False, "The system changed since you confirmed: the simulation now "
                                                 "gives a different result. Nothing was changed. Try again.", None)
            steps = uninstall.repair_steps(self.plan) if self.action == "repair" else uninstall.steps(self.plan, self.purge)
            self._checked.emit(True, "", steps)
        except Exception as e:                       # a refusal or a missing tool: say it, change nothing
            self._checked.emit(False, "Nothing was changed: %s." % e, None)

    def _on_checked(self, ok, message, steps):
        if self.state != "checking":
            return
        if self.cancelled:
            return self.finish(False, "Cancelled. Nothing was changed.", state="cancelled")
        if not ok:
            return self.finish(False, message)
        self.steps = steps
        self.total = sum(len(s.expect) for s in steps) or 1
        self.count = 0
        self.bar.setRange(0, self.total)
        self.bar.setValue(0)
        self.log = uninstall.JobLog(self.action, self.plan, self.purge)
        self.state = "running"
        self.cancel.setEnabled(False)                # from here on the package tool is never interrupted
        self.next_step()

    def _cancel(self):
        if self.state == "checking":
            self.cancelled = True
            self.status.setText("Cancelling...")
            self.cancel.setEnabled(False)
        elif self.state in ("done", "failed", "cancelled"):
            self.accept()

    def reject(self):                                # Esc and the close button of the frame
        if self.state in ("done", "failed", "cancelled"):
            super().reject()
        elif self.state == "checking":
            self._cancel()

    def closeEvent(self, ev):
        if self.state in ("checking", "running"):
            ev.ignore()
            self.reject()
        else:
            super().closeEvent(ev)

    # ---------------------------------------------------------------- the run
    def next_step(self):
        self.index += 1
        if self.index >= len(self.steps):
            what = {"deb": "uninstalled", "snap": "uninstalled", "flatpak": "uninstalled"}.get(self.plan.kind, "moved to the Trash")
            if self.action == "repair":
                what = "repaired"
            return self.finish(True, "%s was %s." % (self.plan.title, what))
        step = self.steps[self.index]
        if self.plan.kind == "deb" and uninstall.apt_verb(step) == "purge":
            ok, msg = uninstall.purge_check(self.plan)
            if not ok:
                self.append("\n[settings not deleted: %s]\n" % msg)
                self.note = "The settings were kept: %s." % msg
                return self.next_step()
            if msg:
                self.append("\n[%s]\n" % msg)
                return self.next_step()
            step = uninstall.purge_step(self.plan) or step
        try:
            uninstall.check_step(step, self.plan, self.purge)
        except uninstall.Refused as e:
            return self.finish(False, "Nothing more was done: %s." % e)
        self.status.setText(step.title + "...")
        self.commands.append(list(step.argv))
        self.log.command(step)
        self.append("$ %s\n" % " ".join(step.argv))
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        env = QProcessEnvironment()
        for k, v in tools.read_env().items():
            env.insert(k, v)
        self.proc.setProcessEnvironment(env)
        self.proc.readyRead.connect(self._read)
        self.proc.finished.connect(self._finished)
        self.proc.errorOccurred.connect(self._error)
        self.proc.start(step.argv[0], step.argv[1:])
        self.proc.closeWriteChannel()

    def _read(self):
        text = bytes(self.proc.readAll()).decode("utf-8", "replace")
        if not text:
            return
        self.log.output(text)
        self.append(text)
        for line in text.splitlines():
            if line.startswith(("Removing ", "Purging configuration files for ", "Unpacking ", "Uninstalling ")) \
                    or line.endswith(" removed"):
                self.count += 1
        self.bar.setValue(min(self.total, self.count))

    def append(self, text):
        self.output += text
        self.out.moveCursor(self.out.textCursor().MoveOperation.End)
        self.out.insertPlainText(text)
        self.out.moveCursor(self.out.textCursor().MoveOperation.End)

    def _error(self, err):
        if err == QProcess.ProcessError.FailedToStart and self.state == "running":
            self.finish(False, "The command could not be started (%s)." % self.steps[self.index].argv[0])

    def _finished(self, code, status):
        if self.state != "running":
            return
        self._read()
        if status != QProcess.ExitStatus.NormalExit or code != 0:
            lock = uninstall.lock_message(self.output)
            if lock:
                return self.finish(False, lock)
            done = "uninstalled" if self.action == "uninstall" else "repaired"
            step = self.steps[self.index]
            polkit = uninstall.root_failure(step, code) if status == QProcess.ExitStatus.NormalExit else None
            if polkit:                               # pkexec said no / the window was closed: never silent
                return self.finish(False, "%s was not %s. %s" % (self.plan.title, done, polkit))
            reason = [l for l in self.output.splitlines()
                      if l.startswith(("E: ", "dpkg: error", "error: ", "Error executing command", "gio: "))]
            return self.finish(False, "%s was not %s (exit code %d).%s" % (
                self.plan.title, done, code, (" " + reason[-1]) if reason else ""))
        self.next_step()

    def finish(self, ok, text, state=None):
        note = getattr(self, "note", "")
        if note:
            text = text + " " + note
        self.state = state or ("done" if ok else "failed")
        self.result_text = text
        self.main.setText(text)
        self.status.setText("Finished." if ok else "")
        self.status.setVisible(ok)
        self.bar.setRange(0, 1)
        self.bar.setValue(1 if ok else 0)
        self.bar.setVisible(ok)
        if self.log is not None:
            self.log.result(text)
            self.log.close()
            self.logline.setText("Log: %s" % self.log.path)
            self.logline.setVisible(True)
        self.toggle.setVisible(bool(self.output))
        if not ok and self.output:
            self.show_details(True)
        self.cancel.setText("Close")
        self.cancel.setEnabled(True)
        self.cancel.setFocus()
        self.adjustSize()
        self.job_done.emit(ok, text)
