"""The window of App Installer: a sidebar (Apps, Updates, NFUA Extras, Sources & History) and the
dialogs every change goes through: "Confirm changes" (removals and downgrades in red, a tick to accept
them) -> the password prompt (polkit, from the root helper) -> progress (Cancel while downloading) ->
the post-change hooks (check-patches). Nothing is checked or installed unless the user clicks.

Qt scales (model A); colours follow the shell's dark / light mode; icons by slot (assets/slots.json); the
font by role."""

from collections import deque
import json
import os
import shutil
import signal
import subprocess
import sys
import threading

from PyQt6.QtCore import QEvent, QSize, QThread, QTime, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QFontMetrics, QIcon, QIconEngine, QPainter, QPixmap
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout,
                             QHeaderView, QLabel, QTimeEdit,
                             QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QProgressBar, QPushButton,
                             QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)

from nfua_common import assets, fmt, fonts, paths, theme
from nfua_common.qt import accesskeys, filedialog, leave, widgets
from nfua_common.qt import assets as qassets
from nfua_common.qt import mode as qmode

from nfua_install import (applaunch, aptplan, aptread, appicons, appimage, client, debfile, flatpak, gate,
                          geproton, history, hooks, names, resolve_setup, winboat)

APP = names.APP
NAME = names.NAME
PATCH_NOTES_URL = "https://nfuaos.org/patches"
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
SLOTS = os.path.join(REPO, "assets", "slots.json")
PAGES = (
    ("browse", "Apps", "install.browse"),
    ("updates", "Updates", "install.updates"),
    ("extras", "NFUA Extras", "install.extras"),
    ("sources", "Sources && History", "install.history"),
)
OP_WORDS = {"refresh": "Checking for updates", "install": "Installing", "remove": "Removing", "purge": "Removing",
            "update": "Updating", "update-all": "Updating", "full-upgrade": "Full system upgrade",
            "deb": "Installing the package file",
            "autoremove": "Removing packages that are no longer needed", "undo": "Undoing an update",
            "clean": "Removing old files", "auto": "Changing automatic updates"}
PHASE_WORDS = {"authorize": "Waiting for your password", "check": "Checking what will change",
               "download": "Downloading", "install": "Installing", "done": "Finished"}
QSS = """
QWidget#main, QDialog { background:%(dialog)s; color:%(text)s; }
QListWidget#side { background:%(pane)s; color:%(text)s; border:none; border-right:1px solid %(line)s; outline:0;
    padding-top:6px; }
QListWidget#side::item { min-height:30px; padding:0 8px; }
QListWidget#side::item:selected { background:%(selected)s; color:%(text)s; border-left:3px solid %(accent)s; }
QListWidget#side::item:hover:!selected { background:%(hover_list)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel#title { font-size:15pt; }
QLabel#name { font-size:12pt; font-weight:bold; }
QLabel#dim { color:%(text_dim)s; }
QLabel#warn { color:%(critical)s; }
QLabel#banner { background:%(box_bg)s; border:1px solid %(box_border)s; padding:6px; }
QTreeWidget, QListWidget, QPlainTextEdit { background:%(list)s; color:%(text)s; border:1px solid %(list_border)s;
    outline:0; }
QTreeWidget::item { min-height:20px; padding:1px 0; }
QTreeWidget::item:selected { background:%(selected)s; color:%(text)s; }
QLineEdit { background:%(field)s; color:%(field_text)s; border:1px solid %(field_border)s; padding:2px 4px; }
QLineEdit:focus { border-color:%(field_border_focus)s; }
QProgressBar { border:1px solid %(border)s; background:%(field)s; height:14px; text-align:center;
    color:transparent; }
QProgressBar::chunk { background:%(accent)s; }
QCheckBox { color:%(text)s; }
QCheckBox#red { color:%(critical)s; }
QScrollArea#detailsScroll, QWidget#detailsPane,
QScrollArea#cardsScroll, QWidget#cardsContainer,
QScrollArea#sourcesScroll, QWidget#sourcesContainer { background:transparent; border:none; }
QPushButton#detailsClose { border:none; background:transparent; color:%(text_dim)s; font-size:12pt; font-weight:bold;
    padding:2px 7px; border-radius:4px; }
QPushButton#detailsClose:hover { background:%(hover_list)s; color:%(text)s; }
QPushButton#catPill { border-radius:12px; padding:3px 11px; border:1px solid %(line)s; background:%(pane)s;
    color:%(text)s; }
QPushButton#catPill:checked { background:%(accent)s; color:#ffffff; border-color:%(accent)s; font-weight:bold; }
QPushButton#catPill:hover:!checked { background:%(hover_list)s; }
QPushButton#viewToggle { padding:4px 12px; border:1px solid %(line)s; background:%(pane)s; color:%(text)s; }
QPushButton#viewToggle:checked { background:%(selected)s; border-color:%(accent)s; font-weight:bold; }
QFrame#appCard, QFrame#extraCard { background:%(list)s; border:1px solid %(list_border)s; border-radius:8px; }
QFrame#appCard[selected="true"], QFrame#extraCard[selected="true"] { background:%(selected)s; border:1px solid %(accent)s; }
QFrame#appCard:hover:!selected, QFrame#extraCard:hover:!selected { border-color:%(accent)s; }
QFrame#geCard, QFrame#sourceCard { background:%(box_bg)s; border:1px solid %(box_border)s; border-radius:8px; }
QLabel#cardTitle { font-size:10.5pt; font-weight:bold; }
QLabel#cardPkg { font-size:8.5pt; color:%(text_dim)s; }
QLabel#cardNote { font-size:8.5pt; color:%(accent)s; }
QLabel#badgePill { background:%(box_bg)s; border:1px solid %(box_border)s; border-radius:4px;
    padding:1px 6px; font-size:8.5pt; color:%(text_dim)s; }
QLabel#alphaPill { background:%(alpha_bg)s; border:1px solid %(alpha_border)s; border-radius:4px;
    padding:1px 6px; font-size:8pt; font-weight:bold; color:%(alpha_fg)s; }
QPushButton#patchNotesLink { border:none; background:transparent; color:%(accent)s;
    text-decoration:underline; padding:1px 0; text-align:left; }
QPushButton#patchNotesLink:hover { color:%(text)s; }
QLabel#catSection { font-size:10.5pt; font-weight:bold; padding-top:4px; }
QFrame#postBanner, QFrame#postActionBar { background:%(box_bg)s; border:1px solid %(box_border)s; border-radius:4px; }
"""


def colours():
    return theme.colours_now("apps")


def no_modal():
    return bool(paths.test_env("NFUA_INSTALL_NO_MODAL"))


class _SlotEngine(QIconEngine):
    """X4: a slot icon drawn when it is shown, in the colours of the mode in force then. A glyph tinted with
    a theme colour ("text") made once into a QIcon(QPixmap) kept the colour of the mode it was made in, so
    after a live Dark <-> Light switch the sidebar / button / row glyphs stayed white on white (or black on
    dark). The library's pixmap cache holds every (mode, size) once; a palette change repaints the views."""

    def __init__(self, icons, slot, size, colour):
        super().__init__()
        self.icons, self.slot, self.size, self.colour = icons, slot, size, colour

    def _logical(self, size):
        n = min(size.width(), size.height()) if size is not None and size.isValid() else self.size
        return max(1, n)

    def scaledPixmap(self, size, mode, state, scale):
        pm = self.icons.pixmap(self.slot, self._logical(size), self.colour, ratio=scale or 1.0)
        if pm is None or pm.isNull():
            return QPixmap()
        if mode == QIcon.Mode.Disabled:
            from PyQt6.QtWidgets import QStyleOption
            dis = QApplication.style().generatedIconPixmap(QIcon.Mode.Disabled, pm, QStyleOption())
            return dis if not dis.isNull() else pm
        return pm

    def pixmap(self, size, mode, state):
        app = QApplication.instance()
        return self.scaledPixmap(size, mode, state, app.devicePixelRatio() if app else 1.0)

    def paint(self, painter, rect, mode, state):
        pm = self.scaledPixmap(rect.size(), mode, state, painter.device().devicePixelRatioF())
        if not pm.isNull():
            painter.drawPixmap(rect, pm)

    def actualSize(self, size, mode, state):
        return size

    def clone(self):
        return _SlotEngine(self.icons, self.slot, self.size, self.colour)


class SlotLabel(QLabel):
    """A slot picture in a label that re-tints itself on a live mode switch (X4)."""

    def __init__(self, icons, slot, size, colour):
        super().__init__()
        self.icons, self.slot, self.size_, self.colour = icons, slot, size, colour
        self.setFixedSize(size, size)
        self.retint()

    def retint(self):
        pm = self.icons.pixmap(self.slot, self.size_, self.colour)
        if pm is not None and not pm.isNull():
            self.setPixmap(pm)

    def changeEvent(self, e):
        from PyQt6.QtCore import QEvent
        if e.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange, QEvent.Type.StyleChange):
            self.retint()
        super().changeEvent(e)


class Icons:
    def __init__(self):
        self.cache = {}              # (slot, size, ratio, colour now) -> QPixmap: a paint never renders twice
        try:
            self.m = assets.load(SLOTS)
        except Exception:
            self.m = None

    def pixmap(self, slot, size, colour="text", ratio=None):
        if self.m is None or slot not in self.m:
            return None
        try:
            if ratio is None:
                ratio = QApplication.instance().devicePixelRatio()
            dev = max(1, int(round(size * ratio)))
            key = (slot, size, round(float(ratio), 3), assets.look_colour(colour, "apps"))
            hit = self.cache.get(key)
            if hit is None:
                hit = qassets.pixmap(self.m.resolve(slot, dev), size, colour=colour, ratio=ratio)
                if len(self.cache) > 400:
                    self.cache.clear()
                self.cache[key] = hit
            return QPixmap(hit)
        except Exception:
            return None

    def icon(self, slot, size=16, colour="text"):
        pm = self.pixmap(slot, size, colour)
        if pm is None or pm.isNull():
            return QIcon()
        return QIcon(_SlotEngine(self, slot, size, colour))

    def label(self, slot, size, colour="text"):
        return SlotLabel(self, slot, size, colour)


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


def label(text, obj=None, wrap=True):
    lab = QLabel(text)
    lab.setWordWrap(wrap)
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if obj:
        lab.setObjectName(obj)
    return lab


# --------------------------------------------------------------------------- workers
class Task(QThread):
    """Runs fn() off the window's thread; done(result) or failed(text)."""
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            r = self.fn()
        except Exception as e:
            self.failed.emit("%s: %s" % (type(e).__name__, e))
            return
        self.done.emit(r)


class JobThread(QThread):
    progress = pyqtSignal(str, float, str)
    output = pyqtSignal(str)
    done = pyqtSignal(object)
    failed = pyqtSignal(object)
    question = pyqtSignal(object)

    def __init__(self, request, method="Run"):
        super().__init__()
        self.request = dict(request)
        self.request.setdefault("token", client.new_token())
        self.method = method
        self.cli = None
        import threading
        self.answered = threading.Event()
        self.answers = {}

    def ask(self, questions):
        """On the job's thread: the window shows the package's questions; wait for the user."""
        self.answered.clear()
        self.answers = {}
        self.question.emit(questions)
        self.answered.wait()
        return self.answers

    def give(self, answers):
        self.answers = answers or {}
        self.answered.set()

    def run(self):
        try:
            self.cli = client.Client()
            if self.method == "Run":
                asks = client.at_least(client.helper_version(), names.HELPER_FOR["debconf"]) and \
                    self.request.get("op") != "refresh"
                r = self.cli.run(self.request, on_progress=lambda ph, pc, tx: self.progress.emit(ph, pc, tx),
                                 on_output=self.output.emit, on_question=self.ask if asks else None)
            else:
                r = self.cli.job(self.method, self.request,
                                 on_progress=lambda ph, pc, tx: self.progress.emit(ph, pc, tx),
                                 on_output=self.output.emit)
        except client.ServiceError as e:
            self.failed.emit(e)
            return
        except Exception as e:
            self.failed.emit(client.translate_exception(e))
            return
        self.done.emit(r)

    def cancel(self):
        try:
            return (self.cli or client.Client()).cancel(self.request["token"])
        except Exception:
            return False


# --------------------------------------------------------------------------- dialogs
class ConfirmDialog(QDialog):
    """What apt will do. Removals and downgrades in red; Continue needs the tick when there are any."""

    def __init__(self, parent, icons, plan, title, sizes=None, autoremove=False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.plan = plan
        self.red = aptplan.red_lines(plan)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 12)
        head = QHBoxLayout()
        head.addWidget(icons.label("install.package", 32))
        intro = ("These packages are not needed by anything any more. Only this exact list will be removed."
                 if autoremove else "These changes will be made to this PC:")
        head.addWidget(label(intro), 1)
        v.addLayout(head)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Package", "Version"])
        self.tree.setRootIsDecorated(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        crit = QApplication.instance().palette().text().color()
        red_colour = colours().get("critical", "#e81123")
        groups = [("Will be REMOVED", [(e["name"], e.get("version", "") + ("  (with settings files)" if e["purge"]
                                                                        else "")) for e in plan["remove"]], True),
                  ("Will be DOWNGRADED", [(e["name"], "%s -> %s" % (e["from"], e["version"])) for e in plan["downgrade"]],
                   True),
                  ("Will be installed", [(e["name"], e["version"]) for e in plan["install"]], False),
                  ("Will be updated", [(e["name"], "%s -> %s" % (e["from"], e["version"])) for e in plan["upgrade"]],
                   False),
                  ("Will be installed again", [(e["name"], e["version"]) for e in plan["reinstall"]], False)]
        from PyQt6.QtGui import QBrush, QColor
        self.groups = {}
        for text, rows, red in groups:
            if not rows:
                continue
            g = QTreeWidgetItem(["%s (%s)" % (text, fmt.num(len(rows))), ""])
            if red:
                g.setForeground(0, QBrush(QColor(red_colour)))
                g.setIcon(0, icons.icon("install.warning", 16, colour=None))
            self.tree.addTopLevelItem(g)
            for n, ver in rows:
                it = QTreeWidgetItem([n, ver])
                if red:
                    it.setForeground(0, QBrush(QColor(red_colour)))
                    it.setForeground(1, QBrush(QColor(red_colour)))
                g.addChild(it)
            g.setExpanded(True)
            self.groups[text] = rows
        del crit
        v.addWidget(self.tree, 1)
        if sizes:
            dl, disk = sizes
            parts = []
            if dl:
                parts.append("Download: %s" % fmt.size(dl))
            if disk > 0:
                parts.append("%s more disk space will be used" % fmt.size(disk))
            elif disk < 0:
                parts.append("%s of disk space will be freed" % fmt.size(-disk))
            if parts:
                v.addWidget(label(". ".join(parts) + ".", "dim"))
        if plan["kept_back"] or plan["phased"]:
            v.addWidget(label("Not updated now (they wait for other packages or are being rolled out step by "
                              "step): %s." % ", ".join(plan["kept_back"] + plan["phased"]), "dim"))
        self.i386_note = None
        if plan.get("needs_i386"):
            self.i386_note = label(
                "This will also enable 32-bit (i386) architecture support and update package lists.", "dim")
            v.addWidget(self.i386_note)
        self.tick = None
        if self.red:
            n_rm, n_dn = len(plan["remove"]), len(plan["downgrade"])
            what = []
            if n_rm:
                what.append("%s package%s will be removed" % (fmt.num(n_rm), "" if n_rm == 1 else "s"))
            if n_dn:
                what.append("%s package%s will go back to an older version" % (fmt.num(n_dn), "" if n_dn == 1 else "s"))
            warn = QHBoxLayout()
            warn.addWidget(icons.label("install.warning", 16, colour=None))
            warn.addWidget(label("Warning: %s. Programs that need %s may stop working." %
                                 (" and ".join(what), "them" if n_rm + n_dn > 1 else "it"), "warn"), 1)
            v.addLayout(warn)
            self.tick = QCheckBox("I understand: %s" % " and ".join(what))
            self.tick.setObjectName("red")
            v.addWidget(self.tick)
        self.ok = button("&Continue", default=not self.red)
        self.cancel = button("Cancel", default=bool(self.red))
        self.ok.clicked.connect(self.accept)
        self.cancel.clicked.connect(self.reject)
        if self.tick is not None:
            self.ok.setEnabled(False)
            self.tick.toggled.connect(self.ok.setEnabled)
        v.addLayout(strip(self.ok, self.cancel))
        self.resize(560, 420)

    def accept_list(self):
        return {"remove": aptplan.names(self.plan["remove"]), "downgrade": aptplan.names(self.plan["downgrade"])}


class QuestionDialog(QDialog):
    """A package's own questions while it is set up (debconf): its texts as the package wrote them (a licence,
    a choice). Nothing is answered for the user; closing the window keeps the package's defaults (a licence is
    then declined and the install stops)."""

    def __init__(self, parent, icons, questions):
        super().__init__(parent)
        self.questions = questions
        self.licence = any(q.get("licence") for q in questions)
        self.setWindowTitle("A package asks" if not self.licence else "Licence agreement")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 12)
        v.addWidget(label("The package being installed asks this. The text below is the package's own."
                          if not self.licence else "The package being installed has a licence of its own. Read it "
                          "and choose; if you do not accept it, the package is not installed.", "dim"))
        self.inputs = {}
        self.choice = None
        lic = [q for q in questions if q.get("licence")]
        self.licence_only = len(lic) == 1 and all(q is lic[0] or q.get("type") in ("note", "error")
                                                  for q in questions)
        for q in questions:
            v.addWidget(label(q.get("description") or q["name"], "name"))
            if q.get("extended"):
                txt = QPlainTextEdit()
                txt.setReadOnly(True)
                txt.setPlainText(q["extended"])
                txt.setObjectName("q-text")
                v.addWidget(txt, 1)
            t = q.get("type")
            if t == "boolean" and self.licence_only and q.get("licence"):
                self.inputs[q["name"]] = ("licence", None)
            elif t == "boolean":
                from PyQt6.QtWidgets import QRadioButton, QButtonGroup
                yes = QRadioButton("I &accept the licence" if q.get("licence") else "&Yes")
                no = QRadioButton("I do &not accept it" if q.get("licence") else "&No")
                grp = QButtonGroup(self)
                grp.addButton(yes)
                grp.addButton(no)
                (yes if q.get("default") == "true" else no).setChecked(True)
                v.addWidget(yes)
                v.addWidget(no)
                self.inputs[q["name"]] = ("bool", yes)
            elif t == "select" and q.get("choices"):
                cb = QComboBox()
                cb.addItems(q["choices"])
                if q.get("default") in q["choices"]:
                    cb.setCurrentText(q["default"])
                v.addWidget(cb)
                self.inputs[q["name"]] = ("select", cb)
            elif t == "multiselect" and q.get("choices"):
                chosen = [c.strip() for c in (q.get("default") or "").split(",")]
                boxes = []
                for c in q["choices"]:
                    b = QCheckBox(c)
                    b.setChecked(c in chosen)
                    v.addWidget(b)
                    boxes.append(b)
                self.inputs[q["name"]] = ("multi", boxes)
            elif t in ("string", "password"):
                e = QLineEdit(q.get("default", "") if t == "string" else "")
                if t == "password":
                    e.setEchoMode(QLineEdit.EchoMode.Password)
                v.addWidget(e)
                self.inputs[q["name"]] = ("text", e)
        if self.licence_only:                             # one click: Accept or Decline (Decline is the default)
            self.accept_b = button("&Accept")
            self.decline_b = button("&Decline", default=True)
            self.accept_b.clicked.connect(lambda: self._choose(True))
            self.decline_b.clicked.connect(lambda: self._choose(False))
            v.addLayout(strip(self.accept_b, self.decline_b))
            self.ok = self.accept_b
        else:
            self.ok = button("&Continue", default=True)
            self.ok.clicked.connect(self.accept)
            v.addLayout(strip(self.ok))
        self.resize(640, 520 if any(q.get("extended") for q in questions) else 240)

    def _choose(self, yes):
        self.choice = bool(yes)
        self.accept()

    def answers(self):
        out = {}
        for name, (kind, w) in self.inputs.items():
            if kind == "licence":
                out[name] = "true" if self.choice else "false"
            elif kind == "bool":
                out[name] = "true" if w.isChecked() else "false"
            elif kind == "select":
                out[name] = w.currentText()
            elif kind == "multi":
                out[name] = ", ".join(b.text() for b in w if b.isChecked())
            else:
                out[name] = w.text().replace("\n", " ")
        return out


class JobDialog(QDialog):
    """Progress of one job: phase, bar, apt's lines (Details), Cancel while it is safe; then the hooks."""

    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle(title)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 12)
        self.what = label(title + "...")
        v.addWidget(self.what)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        v.addWidget(self.bar)
        self.step = label("", "dim")
        v.addWidget(self.step)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(3000)
        self.log.setVisible(False)
        v.addWidget(self.log, 1)
        self.after = label("", wrap=True)
        self.after.setVisible(False)
        v.addWidget(self.after)
        self.post_bar = QFrame()
        self.post_bar.setObjectName("postActionBar")
        pbv = QVBoxLayout(self.post_bar)
        pbv.setContentsMargins(8, 6, 8, 6)
        pbv.setSpacing(4)
        pbr = QHBoxLayout()
        pbr.setSpacing(6)
        self.b_post_open = button("&Open")
        self.b_post_shortcut = button("Add &Desktop shortcut")
        pbr.addWidget(self.b_post_open)
        pbr.addWidget(self.b_post_shortcut)
        pbr.addStretch(1)
        pbv.addLayout(pbr)
        self.post_note = label("", "dim")
        self.post_note.setVisible(False)
        pbv.addWidget(self.post_note)
        self.post_bar.setVisible(False)
        v.addWidget(self.post_bar)
        self.details = button("&Details")
        self.details.clicked.connect(lambda: self.log.setVisible(not self.log.isVisible()))
        self.fix = button("&Fix patches")
        self.fix.setVisible(False)
        self.retry = button("&Retry")
        self.retry.setVisible(False)
        self.remove = button("Re&move")
        self.remove.setVisible(False)
        self.stop = button("Cancel")
        self.close_b = button("&Close", default=True)
        self.close_b.setEnabled(False)
        self.close_b.clicked.connect(self.accept)
        v.addLayout(strip(self.retry, self.remove, self.fix, self.stop, self.close_b, left=(self.details,)))
        self.resize(560, 220)
        self.finished_ok = None

    def set_phase(self, phase, pct, text):
        self.step.setText(text or PHASE_WORDS.get(phase, phase))
        self.stop.setEnabled(phase in ("authorize", "check", "download"))
        if phase in ("download", "install") and pct > 0:
            self.bar.setRange(0, 100)
            self.bar.setValue(int(pct))
        elif phase == "done":
            self.bar.setRange(0, 100)
            self.bar.setValue(100)
        else:
            self.bar.setRange(0, 0)

    def add_line(self, line):
        self.log.appendPlainText(line)

    def end(self, ok, text):
        self.finished_ok = ok
        self.what.setText(text)
        self.bar.setRange(0, 100)
        self.bar.setValue(100 if ok else self.bar.value())
        self.stop.setEnabled(False)
        self.close_b.setEnabled(True)
        if not ok:
            self.log.setVisible(True)

    def show_post_actions(self, app_info, on_open, on_shortcut):
        title = applaunch.clean_title(app_info.get("title") or "App") or "App"
        can_open = bool(app_info.get("exec") or app_info.get("flatpak_id") or app_info.get("desktop"))
        self.b_post_open.setText("Open %s" % title)
        self.b_post_open.setVisible(can_open)
        try:
            self.b_post_open.clicked.disconnect()
        except TypeError:
            pass
        self.b_post_open.clicked.connect(on_open)
        exists = os.path.exists(applaunch.shortcut_path(app_info))
        self.b_post_shortcut.setText("Shortcut added \u2713" if exists else "Add &Desktop shortcut")
        self.b_post_shortcut.setEnabled(not exists)
        try:
            self.b_post_shortcut.clicked.disconnect()
        except TypeError:
            pass
        self.b_post_shortcut.clicked.connect(on_shortcut)
        self.post_note.setVisible(False)
        self.post_bar.setVisible(True)

    def closeEvent(self, ev):
        if not self.close_b.isEnabled():
            ev.ignore()
            return
        super().closeEvent(ev)

    def reject(self):
        if self.close_b.isEnabled():
            super().reject()


class CliThread(QThread):
    """One `nfua-install --updates ... --json-progress` run (the same engine Settings drives): its JSON lines
    become progress / output; done(last line, exit code). Cancel = SIGTERM (the CLI asks the helper to stop
    while it is still safe)."""
    progress = pyqtSignal(str, float, str)
    output = pyqtSignal(str)
    line = pyqtSignal(object)
    done = pyqtSignal(object, int)

    def __init__(self, args):
        super().__init__()
        self.args = list(args)
        self.proc = None

    def run(self):
        last, rc = {"phase": "error", "message": "the update engine did not answer", "kind": "Failed"}, 1
        try:
            self.proc = subprocess.Popen([sys.executable, os.path.join(REPO, "run.py"), "--updates"] + self.args +
                                         ["--json-progress"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         text=True, stdin=subprocess.DEVNULL)
            for raw in self.proc.stdout:
                try:
                    d = json.loads(raw)
                except ValueError:
                    self.output.emit(raw.rstrip("\n"))
                    continue
                last = d
                self.line.emit(d)
                ph = d.get("phase", "")
                if ph in ("authorize", "check", "plan", "download", "install", "hooks", "start"):
                    self.progress.emit(ph if ph != "plan" else "check", float(d.get("percent") or 0),
                                       d.get("message") or "")
                if ph == "download" and d.get("message", "").startswith("Get:"):
                    self.output.emit(d["message"])
                if ph == "hooks" and d.get("output"):
                    self.output.emit("--- %s ---" % d.get("hook", ""))
                    for l in d["output"].splitlines():
                        self.output.emit(l)
                for l in d.get("tail") or []:
                    self.output.emit(l)
            rc = self.proc.wait()
        except OSError as e:
            last = {"phase": "error", "message": str(e), "kind": "Failed"}
        self.done.emit(last, rc)

    def cancel(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            return True
        return False


def plan_for_dialog(summ):
    """An engine plan summary (undo) in the shape ConfirmDialog reads."""
    return {"remove": summ.get("remove", []), "downgrade": summ.get("downgrade", []),
            "install": summ.get("install", []) + summ.get("new", []), "upgrade": summ.get("upgrade", []),
            "reinstall": [], "kept_back": summ.get("kept_back", []), "phased": summ.get("phased", [])}


class AutoDialog(QDialog):
    """Automatic updates: on / off, when, what, and whether they are installed or only announced."""

    DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

    def __init__(self, parent, icons, st):
        super().__init__(parent)
        self.setWindowTitle("Automatic updates")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 12)
        v.addWidget(label("App Installer can look for updates by itself. It never runs while Game Mode is on, a game "
                          "is running, on battery or on a metered connection, never removes or downgrades a "
                          "package, and every automatic update can be undone."))
        self.on = QCheckBox("&Turn on automatic updates")
        self.on.setChecked(bool(st.get("enabled")))
        v.addWidget(self.on)
        grid = QVBoxLayout()

        def row(text, w):
            h = QHBoxLayout()
            lab = QLabel(text)
            lab.setMinimumWidth(110)
            h.addWidget(lab)
            h.addWidget(w)
            h.addStretch(1)
            grid.addLayout(h)
            return w
        self.schedule = row("How often:", QComboBox())
        self.schedule.addItems(["Every day", "Once a week"])
        self.schedule.setCurrentIndex(1 if st.get("schedule") == "weekly" else 0)
        self.day = row("Day:", QComboBox())
        self.day.addItems(self.DAYS)
        self.day.setCurrentIndex(int(st.get("day", 0)))
        self.time = row("Time:", QTimeEdit())
        self.time.setDisplayFormat("HH:mm")
        hh, mm = (int(x) for x in str(st.get("time", "03:30")).split(":"))
        self.time.setTime(QTime(hh, mm))
        self.what = row("Which:", QComboBox())
        self.what.addItems(["Security updates", "All updates"])
        self.what.setCurrentIndex(1 if st.get("what") == "all" else 0)
        self.mode = row("Then:", QComboBox())
        self.mode.addItems(["Tell me (install nothing)", "Install them"])
        self.mode.setCurrentIndex(1 if st.get("mode") == "install" else 0)
        v.addLayout(grid)
        self.schedule.currentIndexChanged.connect(self.sync)
        self.on.toggled.connect(self.sync)
        self.sync()
        v.addStretch(1)
        self.ok = button("OK", default=True)
        self.ok.setIcon(icons.icon("install.shield"))
        cancel = button("Cancel")
        self.ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        v.addLayout(strip(self.ok, cancel))
        self.resize(480, 300)

    def sync(self):
        on = self.on.isChecked()
        for w in (self.schedule, self.time, self.what, self.mode):
            w.setEnabled(on)
        self.day.setEnabled(on and self.schedule.currentIndex() == 1)

    def settings(self):
        return {"enabled": self.on.isChecked(), "schedule": "weekly" if self.schedule.currentIndex() == 1 else "daily",
                "day": self.day.currentIndex(), "time": self.time.time().toString("HH:mm"),
                "what": "all" if self.what.currentIndex() == 1 else "security",
                "mode": "install" if self.mode.currentIndex() == 1 else "notify"}


class CleanDialog(QDialog):
    """Remove old: a tick per kind with its size; packages nothing needs are red and need their own tick."""

    KINDS = (("kernel", "Old kernels (the running one and one fallback stay)"),
             ("cache", "Downloaded package files that are no longer installed"),
             ("set", "Old copies kept for Undo"),
             ("autoremove", "Packages that nothing needs any more"))

    def __init__(self, parent, icons, plan):
        super().__init__(parent)
        self.setWindowTitle("Remove old files")
        self.plan = plan
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 12)
        v.addWidget(label("Choose what to remove:"))
        self.ticks = {}
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["What", "Size"])
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        from PyQt6.QtGui import QBrush, QColor
        red = colours().get("critical", "#e81123")
        for kind, text in self.KINDS:
            items = [i for i in plan["items"] if i["kind"] == kind]
            if not items:
                continue
            g = QTreeWidgetItem(["%s (%s)" % (text, fmt.num(len(items))), fmt.size(sum(i["bytes"] for i in items))])
            g.setData(0, Qt.ItemDataRole.UserRole, kind)
            g.setFlags(g.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            g.setCheckState(0, Qt.CheckState.Unchecked if kind == "autoremove" else Qt.CheckState.Checked)
            if kind == "autoremove":
                g.setForeground(0, QBrush(QColor(red)))
                g.setIcon(0, icons.icon("install.warning", 16, colour=None))
            for i in items[:300]:
                name = i["name"] if kind != "kernel" else "%s (%s)" % (i["name"], ", ".join(i.get("packages", [])))
                c = QTreeWidgetItem([name, fmt.size(i["bytes"])])
                if kind == "set" and not i.get("undoable"):
                    c.setToolTip(0, i.get("why") or "")
                g.addChild(c)
            self.tree.addTopLevelItem(g)
            self.ticks[kind] = g
        self.tree.itemChanged.connect(lambda *_: self.sync())
        v.addWidget(self.tree, 1)
        self.total = label("", "dim")
        v.addWidget(self.total)
        self.red_tick = None
        if "autoremove" in self.ticks:
            self.red_tick = QCheckBox("I understand: the ticked packages that nothing needs will be removed")
            self.red_tick.setObjectName("red")
            self.red_tick.toggled.connect(lambda *_: self.sync())
            v.addWidget(self.red_tick)
        self.ok = button("&Remove", default=True)
        self.ok.setIcon(icons.icon("install.shield"))
        cancel = button("Cancel")
        self.ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        v.addLayout(strip(self.ok, cancel))
        self.sync()
        self.resize(600, 420)

    def kinds(self):
        return [k for k, g in self.ticks.items() if g.checkState(0) == Qt.CheckState.Checked]

    def sync(self):
        ks = self.kinds()
        n = sum(i["bytes"] for i in self.plan["items"] if i["kind"] in ks)
        self.total.setText("Space freed: %s" % fmt.size(n))
        red_ok = "autoremove" not in ks or (self.red_tick is not None and self.red_tick.isChecked())
        if self.red_tick is not None:
            self.red_tick.setEnabled("autoremove" in ks)
        self.ok.setEnabled(bool(ks) and red_ok)

    def autoremove_list(self):
        return [i["name"] for i in self.plan["items"] if i["kind"] == "autoremove"] if "autoremove" in self.kinds() \
            else []


# --------------------------------------------------------------------------- pages
class Page(QWidget):
    def __init__(self, app, title, sub=""):
        super().__init__()
        self.app = app
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(20, 14, 20, 14)
        self.title = label(title, "title", wrap=False)
        self.v.addWidget(self.title)
        self.sub = label(sub, "dim")
        self.v.addWidget(self.sub)

    def shown(self):
        pass


class UpdatesPage(Page):
    def __init__(self, app):
        super().__init__(app, "Updates", "Updates are only looked for and installed when you click, unless you "
                                         "turn on automatic updates below.")
        ic = app.icons
        notes_row = QHBoxLayout()
        notes_row.setContentsMargins(0, 0, 0, 2)
        self.patch_notes_link = QPushButton("Read NFUA OS Patch Notes")
        self.patch_notes_link.setObjectName("patchNotesLink")
        self.patch_notes_link.setFlat(True)
        self.patch_notes_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.patch_notes_link.setToolTip(PATCH_NOTES_URL)
        self.patch_notes_link.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.patch_notes_link.clicked.connect(lambda: app.open_external_url(PATCH_NOTES_URL))
        notes_row.addWidget(self.patch_notes_link)
        notes_row.addStretch(1)
        self.v.addLayout(notes_row)
        row = QHBoxLayout()
        self.check = button("&Check for updates", default=True)
        self.check.setIcon(ic.icon("install.shield"))
        self.check.clicked.connect(app.check_updates)
        self.all = button("Update &all")
        self.all.setIcon(ic.icon("install.shield"))
        self.all.clicked.connect(lambda: app.update(None))
        self.full_b = button("Full &upgrade...")
        self.full_b.setIcon(ic.icon("install.shield"))
        self.full_b.setToolTip("Update held-back packages (may replace or remove obsolete packages after confirmation)")
        self.full_b.setVisible(False)
        self.full_b.clicked.connect(lambda: app.update(None, full=True))
        self.some = button("Update &selected")
        self.some.clicked.connect(lambda: app.update(self.ticked()))
        row.addWidget(self.check)
        row.addWidget(self.all)
        row.addWidget(self.full_b)
        row.addWidget(self.some)
        row.addStretch(1)
        self.last = label("", "dim", wrap=False)
        row.addWidget(self.last)
        self.v.addLayout(row)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Package", "Installed", "New version", "From"])
        self.tree.setRootIsDecorated(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.itemChanged.connect(lambda *_: self.count_ticks())
        self.v.addWidget(self.tree, 1)
        self.note = label("", "dim")
        self.v.addWidget(self.note)
        # programs that came as their maker's own package (no update source): found by Check for updates
        self.maker_title = label("Programs from their makers (no update source of their own; asked at Check for "
                                 "updates):", wrap=True)
        self.v.addWidget(self.maker_title)
        self.maker = QTreeWidget()
        self.maker.setHeaderLabels(["Program", "Installed", "New version", "From"])
        self.maker.setRootIsDecorated(False)
        self.maker.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.maker.setMaximumHeight(90)
        self.v.addWidget(self.maker)
        mr = QHBoxLayout()
        self.maker_note = label("", "dim", wrap=True)
        self.maker_b = button("Update &program")
        self.maker_b.setIcon(ic.icon("install.shield"))
        self.maker_b.clicked.connect(lambda: self.maker.currentItem() and
                                     self.maker.currentItem().data(0, Qt.ItemDataRole.UserRole) and
                                     app.install_program(self.maker.currentItem().data(0, Qt.ItemDataRole.UserRole),
                                                         update=True))
        self.maker.currentItemChanged.connect(lambda cur, _p: self.maker_b.setEnabled(
            bool(cur and cur.data(0, Qt.ItemDataRole.UserRole))))
        mr.addWidget(self.maker_note, 1)
        mr.addStretch(0)
        mr.addWidget(self.maker_b, 0, Qt.AlignmentFlag.AlignRight)
        self.v.addLayout(mr)
        self.fill_makers({"checked": None, "rows": []})
        # M-03: GE-Proton compatibility layer tracker (installed version, available update, 1-click update)
        self.ge_frame = QFrame()
        self.ge_frame.setObjectName("geCard")
        ger = QHBoxLayout(self.ge_frame)
        ger.setContentsMargins(10, 6, 10, 6)
        ge_col = QVBoxLayout()
        ge_col.setSpacing(1)
        self.ge_title = label("GE-Proton (Steam / NFUA Games)", wrap=False)
        self.ge_info = label("Not checked yet.", "dim", wrap=True)
        ge_col.addWidget(self.ge_title)
        ge_col.addWidget(self.ge_info)
        ger.addLayout(ge_col, 1)
        self.ge_btn = button("Install GE-Proton")
        self.ge_btn.clicked.connect(lambda: app.install_geproton())
        ger.addWidget(self.ge_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self.v.addWidget(self.ge_frame)
        self.ge_state = None
        auto = QHBoxLayout()
        self.unneeded = label("", wrap=True)
        self.review = button("&Review...")
        self.review.clicked.connect(app.autoremove)
        auto.addWidget(self.unneeded, 1)
        auto.addWidget(self.review)
        self.v.addLayout(auto)
        # automatic updates, update sets (Undo), Remove old: the same engine Settings > Update drives
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        self.v.addWidget(line)
        ar = QHBoxLayout()
        self.auto_text = label("", wrap=True)
        self.auto_b = button("Automatic &updates...")
        self.auto_b.setIcon(ic.icon("install.shield"))
        self.auto_b.clicked.connect(app.auto_settings)
        ar.addWidget(self.auto_text, 1)
        ar.addWidget(self.auto_b)
        self.v.addLayout(ar)
        self.sets_title = label("Recent updates (each can be undone while nothing has changed them since):",
                                wrap=True)
        self.v.addWidget(self.sets_title)
        self.sets = QTreeWidget()
        self.sets.setHeaderLabels(["Date", "By", "Packages", "State"])
        self.sets.setRootIsDecorated(False)
        self.sets.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.sets.setMaximumHeight(110)
        self.sets.currentItemChanged.connect(lambda *_: self.sync_sets())
        self.v.addWidget(self.sets)
        sr = QHBoxLayout()
        self.clean_text = label("", "dim", wrap=True)
        self.undo_b = button("U&ndo this update")
        self.undo_b.setIcon(ic.icon("install.shield"))
        self.undo_b.clicked.connect(lambda: app.undo_set(self.current_set()))
        self.clean_b = button("Remove &old files...")
        self.clean_b.clicked.connect(app.remove_old)
        sr.addWidget(self.clean_text, 1)
        sr.addWidget(self.undo_b)
        sr.addWidget(self.clean_b)
        self.v.addLayout(sr)
        self.engine = None
        self.data = None
        self.set_busy("Reading the package lists...")

    def set_busy(self, text):
        self.tree.clear()
        self.note.setText(text)
        for b in (self.all, self.full_b, self.some, self.review):
            b.setEnabled(False)
        self.full_b.setVisible(False)
        self.unneeded.setText("")
        self.review.setVisible(False)

    def ticked(self):
        out = []
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if it.checkState(0) == Qt.CheckState.Checked:
                out.append(it.data(0, Qt.ItemDataRole.UserRole))
        return out

    def count_ticks(self):
        self.some.setEnabled(bool(self.ticked()))

    def fill_makers(self, d):
        self.maker.clear()
        for r in d.get("rows", []):
            it = QTreeWidgetItem([r["title"], r["installed"], r["new"] or "can't check", "the maker's package"])
            it.setData(0, Qt.ItemDataRole.UserRole, r["id"] if r["new"] else None)
            if not r["new"]:
                it.setToolTip(2, r.get("why", ""))
            it.setIcon(0, self.app.icons.icon("install.package"))
            self.maker.addTopLevelItem(it)
        if self.maker.topLevelItemCount():
            self.maker.setCurrentItem(self.maker.topLevelItem(0))
        rows = bool(d.get("rows"))
        for w in (self.maker_title, self.maker, self.maker_b):
            w.setVisible(rows)
        probs = d.get("problems") or []
        self.maker_note.setText("Could not check: %s" % "; ".join(probs) if probs else "")
        self.maker_note.setVisible(bool(probs))

    def fill_geproton(self, st):
        self.ge_state = st
        if not st:
            self.ge_info.setText("Could not read GE-Proton status.")
            self.ge_btn.setText("Check GE-Proton")
            self.ge_btn.setEnabled(True)
            return
        inst = st.get("installed") or []
        latest = st.get("latest_available")
        cur_tag = inst[0]["tag"] if inst else None
        older_n = max(0, len(inst) - 1)
        parts = []
        if cur_tag:
            parts.append("Installed: %s" % cur_tag + (" (+%d older kept)" % older_n if older_n else ""))
        else:
            parts.append("Installed: none")
        if latest:
            if st.get("update_available"):
                parts.append("Update available: %s" % latest["tag"])
                self.ge_btn.setText("Update to %s" % latest["tag"])
            else:
                parts.append("Latest: %s (up to date)" % latest["tag"])
                self.ge_btn.setText("Reinstall / Check GE-Proton")
        else:
            parts.append("Click Check for updates to check GitHub releases")
            self.ge_btn.setText("Install GE-Proton..." if not cur_tag else "Check / Update GE-Proton")
        self.ge_info.setText(" · ".join(parts))
        tip = [b["tag"] for b in inst]
        self.ge_frame.setToolTip(("Installed builds in %s:\n%s" % (st.get("compat_dir", ""), "\n".join(tip)))
                                 if tip else "Target folder: %s" % st.get("compat_dir", ""))

    def fill(self, data):
        self.data = data
        p = data["plan"]
        self.tree.blockSignals(True)
        self.tree.clear()
        ic = self.app.icons
        rows = sorted(p["upgrade"], key=lambda e: (not e["security"], e["name"]))
        for e in rows:
            it = QTreeWidgetItem([e["name"], e["from"], e["version"],
                                  ("security, " if e["security"] else "") + e["origin"].split(",")[0]])
            it.setData(0, Qt.ItemDataRole.UserRole, e["name"].split(":", 1)[0])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Unchecked)
            it.setIcon(0, ic.icon("install.security" if e["security"] else "install.package"))
            self.tree.addTopLevelItem(it)
        for e in p["install"]:
            it = QTreeWidgetItem([e["name"], "(new)", e["version"], e["origin"].split(",")[0]])
            it.setIcon(0, ic.icon("install.package"))
            it.setToolTip(0, "Needed by an update: installed with Update all")
            self.tree.addTopLevelItem(it)
        self.tree.blockSignals(False)
        for c in (1, 2, 3):
            self.tree.resizeColumnToContents(c)
        n = len(rows)
        sec = sum(1 for e in rows if e["security"])
        lines = []
        if not p["ok"]:
            lines.append("The package lists could not be read: %s" % "; ".join(p["errors"][:2]))
        elif n == 0:
            lines.append("This PC is up to date.")
        else:
            lines.append("%s update%s waiting%s." % (fmt.num(n), "" if n == 1 else "s",
                                                     ", %s for security" % fmt.num(sec) if sec else ""))
        if p["kept_back"] or p["phased"]:
            lines.append("Not offered now: %s." % ", ".join(p["kept_back"] + p["phased"]))
        if data.get("held"):
            lines.append("Held, they stay as they are: %s." % ", ".join(data["held"]))
        self.note.setText(" ".join(lines))
        self.all.setEnabled(p["ok"] and bool(n or p["install"]))
        self.full_b.setVisible(bool(p["kept_back"]))
        self.full_b.setEnabled(p["ok"] and bool(p["kept_back"]))
        self.some.setEnabled(False)
        t = data.get("last_checked")
        self.last.setText("Last checked: %s" % (fmt.datetime(t) if t else "never"))
        ar = p["autoremovable"]
        self.review.setVisible(bool(ar))
        self.review.setEnabled(bool(ar))
        self.unneeded.setText("%s package%s %s no longer needed by anything." %
                              (fmt.num(len(ar)), "" if len(ar) == 1 else "s", "is" if len(ar) == 1 else "are")
                              if ar else "")

    def shown(self):
        if self.data is None:
            self.app.load_updates()

    def current_set(self):
        it = self.sets.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it is not None else None

    def sync_sets(self):
        it = self.sets.currentItem()
        e = self.engine or {}
        can = (e.get("helper") or {}).get("can", {})
        ok = it is not None and bool(it.data(1, Qt.ItemDataRole.UserRole)) and can.get("undo")
        self.undo_b.setEnabled(bool(ok))
        if it is not None and not it.data(1, Qt.ItemDataRole.UserRole):
            self.undo_b.setToolTip(it.toolTip(3))
        elif not can.get("undo"):
            self.undo_b.setToolTip(client.WORDS["Outdated"])
        else:
            self.undo_b.setToolTip("")

    def fill_engine(self, e):
        """e: {"auto", "sets", "helper"} (read from the same modules the --updates command line uses)."""
        self.engine = e
        a, can = e["auto"], e["helper"]["can"]
        days = AutoDialog.DAYS
        if a.get("enabled"):
            when = "every day" if a["schedule"] == "daily" else "every %s" % days[a["day"]]
            txt = "Automatic updates are on: %s at %s, %s, %s." % (
                when, a["time"], "security updates" if a["what"] == "security" else "all updates",
                "installed" if a["mode"] == "install" else "you are told and nothing is installed")
        else:
            txt = "Automatic updates are off."
        lr = a.get("last_run")
        if lr:
            txt += " Last run %s: %s%s." % (fmt.datetime(lr["time"]), lr.get("result", ""),
                                            " (%s)" % lr["reason"] if lr.get("reason") else "")
        if not can.get("auto"):
            txt += " Changing them needs the updated system part of App Installer."
        self.auto_text.setText(txt)
        self.auto_b.setEnabled(bool(can.get("auto")) and bool(a.get("installed")))
        self.sets.clear()
        for s_ in e["sets"]:
            ch = s_["changes"]
            what = ", ".join("%s %s" % (c["name"], c["to"] or "removed") for c in ch[:4]) + \
                (" and %s more" % fmt.num(len(ch) - 4) if len(ch) > 4 else "")
            state = "can be undone" if s_["undoable"] else (s_["why"] or s_["state"])
            it = QTreeWidgetItem([fmt.datetime(s_["time"]) if s_.get("time") else "",
                                  "automatic" if s_["source"] == "automatic" else "you", what, state])
            it.setData(0, Qt.ItemDataRole.UserRole, s_["id"])
            it.setData(1, Qt.ItemDataRole.UserRole, bool(s_["undoable"]))
            it.setToolTip(3, state)
            it.setIcon(0, self.app.icons.icon("install.history"))
            self.sets.addTopLevelItem(it)
        for c in (0, 1, 3):
            self.sets.resizeColumnToContents(c)
        self.sets.setVisible(bool(e["sets"]))
        self.sets_title.setVisible(bool(e["sets"]))
        if e["sets"]:
            self.sets.setCurrentItem(self.sets.topLevelItem(0))
        self.sync_sets()
        self.clean_b.setEnabled(bool(can.get("clean")))
        self.clean_text.setText("" if can.get("clean") else "Remove old files needs the updated system part.")
        if e.get("hooks_pending"):
            self.app.pending_hooks(e["hooks_pending"])


BROWSE_CATS = (
    ("all", "All"),
    ("gaming", "Gaming"),
    ("internet", "Internet"),
    ("video", "Video"),
    ("graphics", "Graphics"),
    ("office", "Office"),
    ("system", "System"),
)

_CAT_ALIAS = {
    "featured": "all",
    "games": "gaming",
    "gaming": "gaming",
    "launchers": "gaming",
    "recording": "gaming",
    "performance": "gaming",
    "devices": "gaming",
    "mods": "gaming",
    "voice": "gaming",
    "office": "office",
    "fonts": "office",
    "system": "system",
    "tools": "system",
    "video": "video",
    "graphics": "graphics",
    "internet": "internet",
}

TILE_PRIORITY = {
    "steam-installer": 1,
    "prog:steam": 1,
    "ge-proton": 2,
    "obs-studio": 3,
    "prog:obs": 3,
    "lutris": 4,
    "prog:lutris": 4,
    "prog:heroic": 5,
    "prog:prism": 6,
    "prog:bottles": 7,
    "mangohud": 8,
    "prog:mangohud": 8,
    "gamemode": 9,
    "prog:gamemode": 9,
    "gamescope": 10,
    "prog:gamescope": 10,
    "goverlay": 11,
    "prog:goverlay": 11,
    "vkbasalt": 12,
    "prog:vkbasalt": 12,
    "prog:gpu-screen-recorder": 13,
    "ttf-mscorefonts-installer": 14,
    "prog:chrome": 20,
    "prog:firefox": 21,
    "prog:brave": 22,
    "prog:chromium": 23,
    "prog:ungoogled-chromium": 24,
    "prog:discord": 25,
    "prog:telegram": 26,
    "prog:spotify": 27,
    "prog:vscode": 28,
    "gimp": 30,
    "inkscape": 31,
    "krita": 32,
    "blender": 33,
    "vlc": 34,
    "mpv": 35,
    "kdenlive": 36,
    "libreoffice": 37,
    "pro:davinci-resolve": 38,
    "prog:winboat": 39,
    "prog:photocraft": 42,
    "prog:vectorcraft": 43,
    "prog:wordcraft": 44,
    "prog:gridcraft": 45,
    "prog:artcraft-launcher": 46,
    "prog:protonup-qt": 70,
    "prog:protontricks": 71,
    "prog:openrgb": 72,
    "prog:piper": 73,
    "prog:lact": 74,
    "prog:corectrl": 75,
    "prog:curseforge": 76,
    "prog:mumble": 80,
    "prog:moonlight": 81,
    "prog:sunshine": 82,
    "prog:teamspeak": 90,
    "prog:parsec": 91,
}

OBS_GAMECAPTURE_NOTE = "linux-gamecapture is preinstalled for Vulkan/OpenGL capture."

_PROG_CATS = {
    "chrome": "internet",
    "firefox": "internet",
    "brave": "internet",
    "chromium": "internet",
    "ungoogled-chromium": "internet",
    "discord": "internet",
    "telegram": "internet",
    "signal": "internet",
    "slack": "internet",
    "zoom": "internet",
    "thunderbird": "internet",
    "qbittorrent": "internet",
    "spotify": "video",
    "obs": "video",
    "vlc": "video",
    "libreoffice": "office",
    "vscode": "system",
    "winboat": "system",
    "photocraft": "graphics",
    "vectorcraft": "graphics",
    "artcraft-launcher": "graphics",
    "wordcraft": "office",
    "gridcraft": "office",
}

_ENTRY_ALIASES = {
    "steam": "steam-installer",
    "obs": "obs-studio",
    "heroics": "heroic",
    "geproton": "ge-proton",
    "davinci": "pro:davinci-resolve",
    "resolve": "pro:davinci-resolve",
}


def _norm_cat(cat_id):
    return _CAT_ALIAS.get((cat_id or "").lower(), (cat_id or "system").lower())


def _category_matches(cats, pill_id):
    if pill_id == "all":
        return True
    if isinstance(cats, str):
        cats = (_norm_cat(cats),)
    return pill_id in {_norm_cat(c) for c in cats}


class _ShrinkLabel(QLabel):
    """QLabel that keeps its natural sizeHint when space is available but shrinks below long tokens
    so cards inside a horizontally non-scrolling QScrollArea never push action buttons out of view."""

    def minimumSizeHint(self):
        sz = super().minimumSizeHint()
        return QSize(0, sz.height())


class _ElidedLabel(QLabel):
    """Single-line QLabel that elides long tokens (e.g. Flatpak IDs) cleanly with '...' and shows full tooltip."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._full_text = text or ""
        self.setToolTip(self._full_text)

    def setText(self, text):
        self._full_text = text or ""
        self.setToolTip(self._full_text)
        super().setText(self._full_text)
        self.update()

    def minimumSizeHint(self):
        sz = super().minimumSizeHint()
        return QSize(0, sz.height())

    def elided_text(self, width=None):
        w = self.width() if width is None else width
        return self.fontMetrics().elidedText(self._full_text, Qt.TextElideMode.ElideRight, max(16, w))

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(self.palette().color(self.foregroundRole()))
        rect = self.contentsRect()
        avail = max(16, self.width() if rect.width() <= 0 else min(self.width(), rect.width()))
        txt = self.fontMetrics().elidedText(self._full_text, Qt.TextElideMode.ElideRight, avail)
        p.drawText(rect, self.alignment(), txt)
        p.end()


class _ViewToggleButton(QPushButton):
    """Checkable view-toggle button sized for its bold checked state across 100%-200% DPI."""

    def __init__(self, text, checked=False, parent=None):
        super().__init__(text, parent)
        self.setObjectName("viewToggle")
        self.setCheckable(True)
        self.setChecked(checked)
        self.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self._update_min_width()

    def _bold_min_width(self):
        f = self.font()
        f.setBold(True)
        return QFontMetrics(f).horizontalAdvance(self.text()) + 28

    def _update_min_width(self):
        self.setMinimumWidth(self._bold_min_width())

    def sizeHint(self):
        sz = super().sizeHint()
        return QSize(max(sz.width(), self._bold_min_width()), sz.height())

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange, QEvent.Type.ApplicationFontChange):
            self._update_min_width()


class _IconFetchThread(QThread):
    """Background worker draining a queue of Flathub IDs and caching verified PNG icons."""
    icon_ready = pyqtSignal(str)

    def __init__(self, queue, lock, parent=None):
        super().__init__(parent)
        self._queue = queue
        self._lock = lock

    def run(self):
        while not self.isInterruptionRequested():
            with self._lock:
                fid = self._queue.popleft() if self._queue else None
            if not fid:
                break
            if appicons.fetch_flathub_icon(fid):
                if not self.isInterruptionRequested():
                    self.icon_ready.emit(fid)


class AppCard(QFrame):
    """Square icon tile for Apps tab: 48x48 runtime icon, human title + secondary package id,
    source badge (Archive / Flathub / Official), concise description, optional note, and inline action."""
    selected_key = pyqtSignal(str)
    action_key = pyqtSignal(str)

    def __init__(self, key, title, pkg_id, summary, source, icon_spec, installed=False,
                 action_text=None, note=None, meta=None, tag_badge=None, parent=None):
        super().__init__(parent)
        self.setObjectName("appCard")
        self.setProperty("selected", False)
        self.item_key = key
        self.icon_spec = dict(icon_spec or {})
        self.meta = dict(meta or {})
        self.installed = bool(installed)
        self.tag_badge = tag_badge or ""
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(0)
        self.setMinimumHeight(max(188, self.fontMetrics().height() * 10))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        col = QVBoxLayout(self)
        col.setContentsMargins(10, 12, 10, 10)
        col.setSpacing(6)

        self.icon_lbl = QLabel()
        self.icon_lbl.setFixedSize(48, 48)
        self.icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon_dark = None
        self._icon_ratio = None
        self.refresh_icon()
        col.addWidget(self.icon_lbl, 0, Qt.AlignmentFlag.AlignHCenter)

        self.title_lbl = _ShrinkLabel(title or pkg_id or "")
        self.title_lbl.setObjectName("cardTitle")
        self.title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_lbl.setWordWrap(True)
        col.addWidget(self.title_lbl)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(5)
        meta_row.addStretch(1)
        self.badge_lbl = QLabel(source or "Archive")
        self.badge_lbl.setObjectName("badgePill")
        meta_row.addWidget(self.badge_lbl)
        if self.tag_badge:
            self.alpha_lbl = QLabel(self.tag_badge)
            self.alpha_lbl.setObjectName("alphaPill")
            meta_row.addWidget(self.alpha_lbl)
        else:
            self.alpha_lbl = None
        if pkg_id and pkg_id.lower() != (title or "").lower():
            self.pkg_lbl = _ElidedLabel(pkg_id)
            self.pkg_lbl.setObjectName("cardPkg")
            meta_row.addWidget(self.pkg_lbl)
        else:
            self.pkg_lbl = None
        meta_row.addStretch(1)
        col.addLayout(meta_row)

        self.desc_lbl = _ShrinkLabel(summary or "")
        self.desc_lbl.setObjectName("dim")
        self.desc_lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.desc_lbl.setWordWrap(True)
        col.addWidget(self.desc_lbl)

        if note:
            self.note_lbl = _ShrinkLabel(note)
            self.note_lbl.setObjectName("cardNote")
            self.note_lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            self.note_lbl.setWordWrap(True)
            col.addWidget(self.note_lbl)
        else:
            self.note_lbl = None

        col.addStretch(1)

        btn_label = action_text or ("Installed \u2713" if self.installed else "Install")
        self.action_btn = QPushButton(btn_label)
        self.action_btn.setMinimumWidth(92)
        self.action_btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.action_btn.clicked.connect(self._on_action)
        col.addWidget(self.action_btn, 0, Qt.AlignmentFlag.AlignHCenter)

    def refresh_icon(self):
        dark = theme.mode("apps") != "light"
        ratio = QApplication.instance().devicePixelRatio() if QApplication.instance() else 1.0
        self._icon_dark = dark
        self._icon_ratio = ratio
        pm = appicons.pixmap(
            pkg_name=self.icon_spec.get("pkg"),
            app_id=self.icon_spec.get("app_id"),
            icon_hint=self.icon_spec.get("hint"),
            appstream_icon=self.icon_spec.get("appstream_icon"),
            flathub_id=self.icon_spec.get("flathub_id"),
            category=self.icon_spec.get("category", "tools"),
            size=48,
            dark=dark,
            ratio=ratio,
        )
        if pm is not None and not pm.isNull():
            self.icon_lbl.setPixmap(pm)

    def update_content(self, title, pkg_id, summary, source, icon_spec, installed=False,
                       action_text=None, note=None, meta=None, tag_badge=None):
        """Update card labels, badge, action button, and icon in place without rebuilding widgets."""
        self.installed = bool(installed)
        self.meta = dict(meta or {})
        self.tag_badge = tag_badge or ""
        new_title = title or pkg_id or ""
        if self.title_lbl.text() != new_title:
            self.title_lbl.setText(new_title)
        new_src = source or "Archive"
        if self.badge_lbl.text() != new_src:
            self.badge_lbl.setText(new_src)
        if self.alpha_lbl is not None and self.alpha_lbl.text() != self.tag_badge:
            self.alpha_lbl.setText(self.tag_badge)
        if self.pkg_lbl is not None and pkg_id and self.pkg_lbl.text() != pkg_id:
            self.pkg_lbl.setText(pkg_id)
        new_sum = summary or ""
        if self.desc_lbl.text() != new_sum:
            self.desc_lbl.setText(new_sum)
        if self.note_lbl is not None and note is not None and self.note_lbl.text() != note:
            self.note_lbl.setText(note)
        btn_label = action_text or ("Installed \u2713" if self.installed else "Install")
        if self.action_btn.text() != btn_label:
            self.action_btn.setText(btn_label)
        new_spec = dict(icon_spec or {})
        if new_spec != self.icon_spec:
            self.icon_spec = new_spec
            self.refresh_icon()

    def set_selected(self, on):
        if bool(self.property("selected")) != bool(on):
            self.setProperty("selected", bool(on))
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()

    def _on_action(self):
        self.selected_key.emit(self.item_key)
        self.action_key.emit(self.item_key)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self.selected_key.emit(self.item_key)
        super().mousePressEvent(ev)

    def changeEvent(self, e):
        from PyQt6.QtCore import QEvent as _QEvent
        if e.type() in (_QEvent.Type.PaletteChange, _QEvent.Type.ApplicationPaletteChange, _QEvent.Type.StyleChange):
            dark = theme.mode("apps") != "light"
            ratio = QApplication.instance().devicePixelRatio() if QApplication.instance() else 1.0
            if dark != self._icon_dark or ratio != self._icon_ratio:
                self.refresh_icon()
        super().changeEvent(e)


class BrowsePage(Page):
    def __init__(self, app, title="Apps",
                 sub="Programs from the distribution's archive, Flathub and the makers' own packages."):
        super().__init__(app, title, sub)
        row = QHBoxLayout()
        self.field = QLineEdit()
        self.field.setPlaceholderText("Search for an app or a package")
        self.field.addAction(app.icons.icon("install.search"), QLineEdit.ActionPosition.LeadingPosition)
        self.field.returnPressed.connect(self.search)
        self.go = button("&Search")
        self.go.clicked.connect(self.search)
        self.featured_b = button("&All")
        self.featured_b.clicked.connect(lambda: self.set_category("all", clear_search=True))
        self.view_cards_b = _ViewToggleButton("Cards", checked=True)
        self.view_cards_b.clicked.connect(lambda: self.set_view_mode("cards"))
        self.view_table_b = _ViewToggleButton("Compact Table", checked=False)
        self.view_table_b.clicked.connect(lambda: self.set_view_mode("table"))
        row.addWidget(self.field, 1)
        row.addWidget(self.go)
        row.addWidget(self.featured_b)
        row.addWidget(self.view_cards_b)
        row.addWidget(self.view_table_b)
        self.v.addLayout(row)

        # Category filter pills: All / Gaming / Internet / Video / Graphics / Office / System
        self.cat_bar_w = QWidget()
        cat_row = QHBoxLayout(self.cat_bar_w)
        cat_row.setContentsMargins(0, 2, 0, 4)
        cat_row.setSpacing(6)
        self.cat_buttons = {}
        self.active_category = "all"
        for cid, text in BROWSE_CATS:
            b = QPushButton(text)
            b.setObjectName("catPill")
            b.setCheckable(True)
            b.setChecked(cid == "all")
            b.clicked.connect(lambda _chk=False, c=cid: self.set_category(c, clear_search=True))
            cat_row.addWidget(b)
            self.cat_buttons[cid] = b
        cat_row.addStretch(1)
        self.v.addWidget(self.cat_bar_w)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        self.list_stack = QStackedWidget()
        self.list_stack.setMinimumWidth(300)

        self.cards_scroll = QScrollArea()
        self.cards_scroll.setObjectName("cardsScroll")
        self.cards_scroll.setWidgetResizable(True)
        self.cards_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.cards_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.cards_container = QWidget()
        self.cards_container.setObjectName("cardsContainer")
        self.cards_container.setMinimumWidth(0)
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(0, 0, 6, 0)
        self.cards_layout.setSpacing(10)
        self.cards_layout.addStretch(1)
        self.cards_scroll.setWidget(self.cards_container)
        self.cards_scroll.viewport().installEventFilter(self)
        self.list_stack.addWidget(self.cards_scroll)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Name", "Description", "Installed"])
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tree.currentItemChanged.connect(lambda cur, _prev: self.pick(cur))
        self.list_stack.addWidget(self.tree)
        self.view_mode = "cards"
        self.cards = {}
        self._tile_sections = []
        self._tile_headers = []
        self._grid_cols = None
        self._featured_cache = None
        self._apt_ready = False
        self.ge_state = None
        self.resolve_state = None
        self._inst_map = None
        split.addWidget(self.list_stack)

        right = QFrame()
        right.setObjectName("detailsPane")
        rv = QVBoxLayout(right)
        rv.setContentsMargins(12, 0, 4, 0)
        d_head = QHBoxLayout()
        d_head.setSpacing(10)
        self.d_icon = QLabel()
        self.d_icon.setFixedSize(48, 48)
        self.d_icon.setVisible(False)
        d_head.addWidget(self.d_icon, 0, Qt.AlignmentFlag.AlignTop)
        d_titles = QVBoxLayout()
        d_titles.setSpacing(2)
        self.d_name = label("", "name", wrap=True)
        self.d_badge = QLabel("")
        self.d_badge.setObjectName("alphaPill")
        self.d_badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.d_badge.setVisible(False)
        self.d_sum = label("")
        d_titles.addWidget(self.d_name)
        d_titles.addWidget(self.d_badge)
        d_titles.addWidget(self.d_sum)
        d_head.addLayout(d_titles, 1)
        self.b_close_details = QPushButton("\u00d7")
        self.b_close_details.setObjectName("detailsClose")
        self.b_close_details.setToolTip("Close details")
        self.b_close_details.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_close_details.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.b_close_details.clicked.connect(self.close_details)
        d_head.addWidget(self.b_close_details, 0, Qt.AlignmentFlag.AlignTop)
        rv.addLayout(d_head)
        self.d_facts = label("", "dim")
        self.d_desc = label("")
        self.d_desc.setAlignment(Qt.AlignmentFlag.AlignTop)
        rv.addWidget(self.d_facts)
        rv.addWidget(self.d_desc, 1)
        brow = QHBoxLayout()
        self.b_install = button("&Install", default=True)
        self.b_install.setIcon(app.icons.icon("install.shield"))
        self.b_install.clicked.connect(lambda: app.change("install", [self.current]))
        self.b_update = button("&Update")
        self.b_update.clicked.connect(lambda: app.change("update", [self.current]))
        self.b_remove = button("&Remove")
        self.b_remove.clicked.connect(lambda: app.change("remove", [self.package]))
        self.b_retry = button("Retry the &download")
        self.b_retry.setIcon(app.icons.icon("install.shield"))
        self.b_retry.clicked.connect(lambda: app.retry_entry(self.entry_id))
        self.b_open = button("Open in &browser", default=True)
        self.b_open.clicked.connect(lambda: app.open_alt(self.alt_id))
        self.b_pin = button("&Pin as app")
        self.b_pin.clicked.connect(lambda: app.pin_alt(self.alt_id))
        self.b_flathub = button("Install from &Flathub", default=True)
        self.b_flathub.clicked.connect(lambda: app.flatpak_install(self.flathub_id))
        self.b_setup = button("Set up &Flatpak...")
        self.b_setup.clicked.connect(lambda: app.win.show_page("flatpak"))
        self.b_geproton = button("Install / &Update GE-Proton...", default=True)
        self.b_geproton.clicked.connect(lambda: app.install_geproton())
        self.b_resolve_dl = button("Open Blackmagic &Download Page")
        self.b_resolve_dl.clicked.connect(lambda: app.open_external_url(resolve_setup.DOWNLOAD_URL))
        self.b_resolve_pick = button("Pick &DaVinci_Resolve_*_Linux.zip...", default=True)
        self.b_resolve_pick.setIcon(app.icons.icon("install.shield"))
        self.b_resolve_pick.clicked.connect(lambda: app.pick_resolve_zip())
        self.b_launch = button("&Open")
        self.b_launch.clicked.connect(lambda: app.launch_app_info(self._launch_info))
        self._launch_info = None
        self.b_install.clicked.disconnect()
        self.b_install.clicked.connect(lambda: app.install_program(self.prog_id) if self.prog_id else
                                       app.install_entry(self.entry_id) if self.entry_id else
                                       app.change("install", [self.current]))
        for b in (self.b_install, self.b_update, self.b_remove, self.b_retry, self.b_open, self.b_pin, self.b_flathub,
                  self.b_setup, self.b_geproton, self.b_resolve_dl, self.b_resolve_pick, self.b_launch):
            brow.addWidget(b)
            b.setVisible(False)
        brow.addStretch(1)
        rv.addLayout(brow)
        rscroll = QScrollArea()
        rscroll.setObjectName("detailsScroll")
        rscroll.setWidgetResizable(True)
        rscroll.setFrameShape(QFrame.Shape.NoFrame)
        rscroll.setMinimumWidth(250)
        rscroll.setWidget(right)
        rscroll.setVisible(False)
        self.rscroll = rscroll
        self.split = split
        split.addWidget(rscroll)
        split.setSizes([520, 360])
        self.v.addWidget(split, 1)
        self.status = label("", "dim")
        self.v.addWidget(self.status)
        self.current = None
        self.entry_id = None
        self.alt_id = None
        self.flathub_id = None
        self.prog_id = None
        self.programs = {}
        self.package = None
        self.loaded = False
        self.want_entry = None
        self._icon_queue = deque()
        self._icon_lock = threading.Lock()
        self._icon_seen = set()
        self._icon_worker = None
        self._detail_icon_spec = None

    def eventFilter(self, obj, ev):
        if obj is self.cards_scroll.viewport() and ev.type() == QEvent.Type.Resize:
            self._relayout_grids()
        return super().eventFilter(obj, ev)

    def _calc_cols(self):
        vp_w = self.cards_scroll.viewport().width()
        if vp_w <= 20:
            vp_w = max(self.list_stack.width(), 520)
        btn_w = max([104] + [c.action_btn.sizeHint().width() for c in self.cards.values()])
        min_tile = max(185, btn_w + 36)
        avail = max(1, vp_w - 14)
        return max(1, min(4, avail // (min_tile + 8)))

    def _relayout_grids(self, force=False):
        if not self._tile_sections:
            return
        cols = self._calc_cols()
        if not force and cols == self._grid_cols:
            return
        self._grid_cols = cols
        for grid, cards in self._tile_sections:
            while grid.count():
                grid.takeAt(0)
            for idx, card in enumerate(cards):
                grid.addWidget(card, idx // cols, idx % cols)
            for c in range(6):
                grid.setColumnStretch(c, 1 if c < cols else 0)

    def set_view_mode(self, mode):
        mode = "table" if mode == "table" else "cards"
        self.view_mode = mode
        self.view_cards_b.setChecked(mode == "cards")
        self.view_table_b.setChecked(mode == "table")
        if mode == "table" and self.tree.topLevelItemCount() == 0 and self._featured_cache is not None:
            cats, curated, gaming_items, ge_state, resolve_state = self._featured_cache
            items = self._build_unified_items(cats, gaming_items, ge_state, resolve_state)
            self._populate_tree(items, curated)
        self.list_stack.setCurrentWidget(self.tree if mode == "table" else self.cards_scroll)

    def set_category(self, cat_id, clear_search=False, reload=True):
        cat_id = {"featured": "all", "games": "gaming", "tools": "system"}.get(cat_id, cat_id)
        if cat_id not in self.cat_buttons:
            cat_id = "all"
        self.active_category = cat_id
        for cid, b in self.cat_buttons.items():
            b.setChecked(cid == cat_id)
        if clear_search and self.field.text().strip():
            self.field.clear()
        if not reload:
            return
        if self._featured_cache is not None and not self.field.text().strip():
            self._render_featured_cards(*self._featured_cache)
            if self.current and self.current not in self.cards:
                self.close_details()
        elif not self.field.text().strip():
            self.loaded = True
            self.featured()

    def close_details(self):
        self.tree.blockSignals(True)
        self.tree.setCurrentItem(None)
        self.tree.clearSelection()
        self.tree.blockSignals(False)
        self.pick_key(None)

    def find_card(self, key):
        return self.cards.get(key)

    def tile_keys(self):
        """Keys of rendered tiles in visual grid order."""
        return [c.item_key for _grid, cards in self._tile_sections for c in cards]

    def _clear_cards(self):
        self.cards = {}
        self._tile_sections = []
        self._tile_headers = []
        self._grid_cols = None
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _select_key(self, key):
        for k, card in self.cards.items():
            card.set_selected(k == key)
        hit = self.find_row(key)
        if hit is not None:
            if hit.parent() is not None:
                hit.parent().setExpanded(True)
            if self.tree.currentItem() is not hit:
                self.tree.setCurrentItem(hit)
                return
        self.pick_key(key)

    def _activate_key(self, key):
        self._select_key(key)
        if key == "ge-proton":
            self.app.install_geproton()
        elif key == "pro:davinci-resolve":
            self.app.pick_resolve_zip()
        elif key.startswith("prog:"):
            p = self.programs.get(key[5:])
            if not p or p.get("installed"):
                return
            if p["via"] == "flathub":
                if p["available"]:
                    self.app.flatpak_install(p["flatpak"])
                else:
                    self.app.win.show_page("flatpak")
            else:
                self.app.install_program(p["id"])
        elif key.startswith("entry:"):
            eid = key[6:]
            st = getattr(self, "curated", {}).get(eid) or {}
            if not st.get("installed"):
                self.app.install_entry(eid)
        elif key.startswith("alt:"):
            self.app.open_alt(key[4:])
        elif key.startswith("fp:"):
            self.app.flatpak_install(key[3:])
        else:
            card = self.cards.get(key)
            if card and not card.installed:
                self.app.change("install", [key])

    def _add_section_header(self, text):
        lab = QLabel(text)
        lab.setObjectName("catSection")
        self.cards_layout.addWidget(lab)

    def _begin_tile_grid(self):
        wrap = QWidget()
        wrap.setObjectName("cardsContainer")
        grid = QGridLayout(wrap)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)
        self.cards_layout.addWidget(wrap)
        cards = []
        self._tile_sections.append((grid, cards))
        return grid, cards

    def _add_card(self, key, title, pkg_id, summary, source, icon_spec, installed=False, action_text=None,
                  note=None, meta=None, tag_badge=None, grid_bucket=None):
        card = AppCard(key, title, pkg_id, summary, source, icon_spec, installed=installed,
                       action_text=action_text, note=note, meta=meta, tag_badge=tag_badge)
        card.selected_key.connect(self._select_key)
        card.action_key.connect(self._activate_key)
        self.cards[key] = card
        if grid_bucket is not None:
            grid_bucket.append(card)
        else:
            self.cards_layout.addWidget(card)
        return card

    def _program_row(self, p):
        row = QTreeWidgetItem([p["title"], p["about"], p["installed"] and "installed" or p["badge"]])
        row.setData(0, Qt.ItemDataRole.UserRole, "prog:" + p["id"])
        row.setToolTip(2, p["where"])
        row.setIcon(0, self.app.icons.icon("install.package"))
        return row

    @staticmethod
    def _build_unified_items(cats, gaming_items=(), ge_state=None, resolve_state=None):
        """Merge catalog categories, gaming.json programs, GE-Proton, and Pro Tools into a de-duplicated,
        priority-ordered list of tile dicts."""
        src_map = {"archive": "Archive", "flathub": "Flathub", "deb": "Official"}
        by_key = {}
        pkg_to_key = {}
        prog_to_key = {}
        order = []

        def ensure_item(key, title, pkg_id, summary, source, icon_spec, installed=False,
                        action_text=None, note=None, program=None, cat=None, prog_id=None, aliases=(),
                        tag_badge="", pro_tool=False):
            if key in by_key:
                it = by_key[key]
                if cat:
                    it["cats"].add(_norm_cat(cat))
                if prog_id:
                    it.setdefault("prog_id", prog_id)
                    it["aliases"].add(prog_id)
                if tag_badge and not it.get("tag_badge"):
                    it["tag_badge"] = tag_badge
                if pro_tool:
                    it["pro_tool"] = True
                for al in aliases:
                    it["aliases"].add(al)
                return it
            it = {
                "key": key,
                "title": title,
                "pkg_id": pkg_id,
                "summary": summary,
                "source": source,
                "icon_spec": icon_spec,
                "installed": installed,
                "action_text": action_text,
                "note": note,
                "tag_badge": tag_badge or "",
                "pro_tool": bool(pro_tool),
                "program": program,
                "prog_id": prog_id,
                "aliases": set(aliases),
                "cats": {_norm_cat(cat)} if cat else set(),
                "orig_idx": len(order),
            }
            by_key[key] = it
            order.append(it)
            return it

        for c in cats:
            nc = _norm_cat(c["id"])
            for e in c["apps"]:
                if e.get("program"):
                    p = dict(e["program"], category_id=c["id"])
                    key = "prog:" + p["id"]
                    action = "Installed \u2713" if p.get("installed") else (
                        "Set up..." if (p["via"] == "flathub" and not p["available"]) else "Install")
                    note = p.get("note") or (OBS_GAMECAPTURE_NOTE if p["id"] == "obs" else None)
                    src_badge = ("Official" if (p["via"] == "flathub" and p.get("installed") and
                                                p.get("installed") != "Flathub" and p.get("package"))
                                 else src_map.get(p["via"], "Official"))
                    it = ensure_item(
                        key, p["title"], p.get("package") or p.get("flatpak") or "",
                        p["about"], src_badge,
                        {"pkg": p.get("package"), "app_id": p.get("flatpak"), "hint": p["id"], "category": nc},
                        installed=bool(p.get("installed")), action_text=action, note=note, program=p, cat=nc,
                        prog_id=p["id"], aliases=([p.get("package")] if p.get("package") else ()),
                        tag_badge=p.get("status_badge") or "",
                    )
                    if p["id"] == "obs":
                        it["cats"].add("gaming")
                    prog_to_key[p["id"]] = key
                    if p.get("package"):
                        pkg_to_key[p["package"]] = key
                else:
                    key = e["name"]
                    summary = e.get("display_summary") or e.get("summary", "")
                    note = OBS_GAMECAPTURE_NOTE if key == "obs-studio" else None
                    if note and note.lower() in summary.lower():
                        summary = summary.replace(note, "").strip()
                    alias_pid = {"steam-installer": "steam", "obs-studio": "obs", "lutris": "lutris"}.get(key)
                    it = ensure_item(
                        key, e.get("title") or e["name"], e["name"], summary,
                        e.get("source") or "Archive",
                        {"pkg": e["name"], "appstream_icon": e.get("appstream_icon"),
                         "flathub_id": e.get("flathub_id"), "category": nc},
                        installed=bool(e.get("installed")), note=note, cat=nc,
                        prog_id=alias_pid, aliases=([alias_pid] if alias_pid else ()),
                    )
                    if key == "obs-studio":
                        it["cats"].add("gaming")
                    pkg_to_key[key] = key
                    if alias_pid:
                        prog_to_key[alias_pid] = key

        if resolve_state is not None:
            r_inst = bool(resolve_state.get("installed"))
            r_ed = resolve_state.get("edition")
            r_act = ("Installed (%s) \u2713" % r_ed if (r_inst and r_ed) else
                     ("Installed \u2713" if r_inst else "Pick Zip..."))
            ensure_item(
                "pro:davinci-resolve",
                resolve_setup.CARD_TITLE,
                "Blackmagic Design",
                resolve_setup.CARD_SUMMARY,
                "Pro Tools",
                {"hint": "davinci-resolve", "category": "video"},
                installed=r_inst,
                action_text=r_act,
                note=resolve_setup.CARD_NOTE,
                cat="video",
                prog_id="davinci-resolve",
                aliases=("davinci", "resolve", "davinci-resolve"),
                pro_tool=True,
            )

        if ge_state is not None:
            inst = ge_state.get("installed") or []
            latest = ge_state.get("latest_available")
            cur_tag = inst[0]["tag"] if inst else None
            if ge_state.get("update_available") and latest:
                act = "Update"
                summ = "Installed: %s. Update %s available." % (cur_tag or "none", latest["tag"])
            elif cur_tag:
                act = "Installed \u2713"
                extra = (" (%d older build%s kept)" % (len(inst) - 1, "" if len(inst) == 2 else "s")
                         if len(inst) > 1 else "")
                summ = "Installed: %s%s." % (cur_tag, extra)
            else:
                act = "Install"
                summ = "Custom Proton compatibility layer for Steam and NFUA Games."
            ensure_item(
                "ge-proton", "GE-Proton", "compatibilitytools.d", summ, "Official",
                {"hint": "ge-proton", "category": "gaming"},
                installed=bool(cur_tag) and not ge_state.get("update_available"),
                action_text=act, cat="gaming", prog_id="ge-proton", aliases=("geproton",),
            )

        for p in gaming_items or ():
            pid = p["id"]
            pkg = p.get("package")
            item_cats = []
            if p.get("gaming_section"):
                item_cats.append("gaming")
            if pid in _PROG_CATS:
                item_cats.append(_PROG_CATS[pid])
            if p.get("category"):
                item_cats.append(_norm_cat(p["category"]))
            if not item_cats:
                item_cats.append("gaming" if p.get("gaming_section") is not None else "system")
            existing = prog_to_key.get(pid) or (pkg_to_key.get(pkg) if pkg else None)
            if existing and existing in by_key:
                ex = by_key[existing]
                for mc in item_cats:
                    ex["cats"].add(_norm_cat(mc))
                ex["aliases"].add(pid)
                ex.setdefault("prog_id", pid)
                if p.get("status_badge") and not ex.get("tag_badge"):
                    ex["tag_badge"] = p["status_badge"]
                continue
            key = "prog:" + pid
            primary_cat = _norm_cat(item_cats[0])
            p_copy = dict(p, category_id=primary_cat)
            via = p.get("via") or (p.get("route") or {}).get("via", "deb")
            action = "Installed \u2713" if p.get("installed") else (
                "Set up..." if (via == "flathub" and not p.get("available")) else "Install")
            note = p.get("note") or (OBS_GAMECAPTURE_NOTE if (pid == "obs" or pkg == "obs-studio") else None)
            it = ensure_item(
                key, p["title"], pkg or p.get("flatpak") or "",
                p["about"], src_map.get(via, "Official"),
                {"pkg": pkg, "app_id": p.get("flatpak"), "hint": pid, "category": primary_cat},
                installed=bool(p.get("installed")), action_text=action, note=note, program=p_copy,
                cat=primary_cat, prog_id=pid, aliases=([pkg] if pkg else ()),
                tag_badge=p.get("status_badge") or "",
            )
            for mc in item_cats:
                it["cats"].add(_norm_cat(mc))
            prog_to_key[pid] = key
            if pkg:
                pkg_to_key[pkg] = key

        order.sort(key=lambda it: (TILE_PRIORITY.get(it["key"], 50), it["orig_idx"]))
        return order

    def _featured_card_sections(self, items, curated=()):
        """Build [(header_or_None, [card_spec_dict, ...]), ...] for the active category."""
        sections = []
        shown = 0
        essential_keys = set()
        curated_pkgs = {e["package"] for e in curated if e.get("package")}

        def _spec_of(it):
            meta = {
                "key": it["key"],
                "pkg": it["pkg_id"],
                "prog_id": it.get("prog_id"),
                "hint": it["icon_spec"].get("hint"),
                "aliases": tuple(sorted(it.get("aliases") or ())),
            }
            return {
                "key": it["key"], "title": it["title"], "pkg_id": it["pkg_id"], "summary": it["summary"],
                "source": it["source"], "icon_spec": it["icon_spec"], "installed": it["installed"],
                "action_text": it["action_text"], "note": it["note"], "tag_badge": it.get("tag_badge") or "",
                "meta": meta,
            }

        if curated and self.active_category == "all":
            specs = []
            for e in curated:
                meta = {"key": "entry:" + e["id"], "pkg": e["package"], "hint": e["id"], "aliases": (e["id"],)}
                specs.append({
                    "key": "entry:" + e["id"], "title": e["title"], "pkg_id": e["package"],
                    "summary": e.get("subtitle", ""), "source": "Recommended",
                    "icon_spec": {"pkg": e["package"], "hint": e["id"], "category": "office"},
                    "installed": bool(e.get("installed")), "action_text": None, "note": None, "tag_badge": "",
                    "meta": meta,
                })
                shown += 1
            by_k = {it["key"]: it for it in items}
            for ek in ("steam-installer", "prog:discord", "prog:chrome", "obs-studio"):
                it = by_k.get(ek)
                if it is None:
                    continue
                essential_keys.add(ek)
                specs.append(_spec_of(it))
                shown += 1
            essential_keys |= curated_pkgs
            sections.append(("Essentials", specs))

        pro_items = [it for it in items if it.get("pro_tool") and _category_matches(it["cats"], self.active_category)
                     and it["key"] not in essential_keys]
        pro_keys = {it["key"] for it in pro_items}
        if pro_items:
            sections.append(("Pro Tools", [_spec_of(it) for it in pro_items]))
            shown += len(pro_items)

        filtered = [it for it in items if _category_matches(it["cats"], self.active_category) and
                    it["key"] not in essential_keys and it["key"] not in pro_keys]
        if filtered:
            hdr = "All apps" if ((essential_keys or pro_keys) and self.active_category == "all") else (
                "Video & audio" if (pro_keys and self.active_category == "video") else None)
            specs = [_spec_of(it) for it in filtered]
            shown += len(specs)
            sections.append((hdr, specs))
        return sections, shown

    def _can_update_cards_in_place(self, sections):
        if len(sections) != len(self._tile_sections) or len(sections) != len(self._tile_headers):
            return False
        for (hdr, specs), (_grid, cards), cur_hdr in zip(sections, self._tile_sections, self._tile_headers):
            if hdr != cur_hdr or len(specs) != len(cards):
                return False
            for sp, card in zip(specs, cards):
                if card.item_key != sp["key"]:
                    return False
                if (card.note_lbl is not None) != bool(sp["note"]):
                    return False
                if (card.alpha_lbl is not None) != bool(sp.get("tag_badge")):
                    return False
                want_pkg = bool(sp["pkg_id"] and sp["pkg_id"].lower() != (sp["title"] or "").lower())
                if (card.pkg_lbl is not None) != want_pkg:
                    return False
        return True

    def _render_featured_cards(self, cats, curated=(), gaming_items=(), ge_state=None, resolve_state=None,
                               in_place=False):
        items = self._build_unified_items(cats, gaming_items, ge_state, resolve_state)
        self.programs = {it["program"]["id"]: it["program"] for it in items if it.get("program")}
        sections, shown = self._featured_card_sections(items, curated)
        if in_place and self._can_update_cards_in_place(sections):
            for _hdr, specs in sections:
                for sp in specs:
                    self.cards[sp["key"]].update_content(
                        sp["title"], sp["pkg_id"], sp["summary"], sp["source"], sp["icon_spec"],
                        installed=sp["installed"], action_text=sp["action_text"], note=sp["note"],
                        meta=sp["meta"], tag_badge=sp.get("tag_badge") or "",
                    )
        else:
            scroll_y = self.cards_scroll.verticalScrollBar().value() if in_place else 0
            self._clear_cards()
            for hdr, specs in sections:
                if hdr:
                    self._add_section_header(hdr)
                self._tile_headers.append(hdr)
                _grid, bucket = self._begin_tile_grid()
                for sp in specs:
                    self._add_card(
                        sp["key"], sp["title"], sp["pkg_id"], sp["summary"], sp["source"], sp["icon_spec"],
                        installed=sp["installed"], action_text=sp["action_text"], note=sp["note"],
                        meta=sp["meta"], tag_badge=sp.get("tag_badge") or "", grid_bucket=bucket,
                    )
            self.cards_layout.addStretch(1)
            self._relayout_grids(force=True)
            if in_place and scroll_y:
                self.cards_scroll.verticalScrollBar().setValue(scroll_y)
        self._enqueue_icon_fetch([c.icon_spec for c in self.cards.values()])
        if self.active_category == "all":
            self.status.setText("%s apps. Search to find any other package." % fmt.num(len(items)))
        else:
            label_cat = self.cat_buttons[self.active_category].text().replace("&&", "&")
            self.status.setText("%s apps in %s." % (fmt.num(shown), label_cat))
        if self.current and self.current in self.cards:
            self.cards[self.current].set_selected(True)

    def _populate_tree(self, items, curated=()):
        self.tree.blockSignals(True)
        try:
            self.tree.clear()
            if items:
                g_apps = QTreeWidgetItem(["Apps", "", ""])
                g_apps.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.tree.addTopLevelItem(g_apps)
                for it in items:
                    if it.get("program"):
                        p = it["program"]
                        self.programs[p["id"]] = p
                        g_apps.addChild(self._program_row(p))
                    elif it["key"] in ("ge-proton", "pro:davinci-resolve"):
                        row = QTreeWidgetItem([it["title"], it["summary"],
                                               "installed" if it["installed"] else it["source"]])
                        row.setData(0, Qt.ItemDataRole.UserRole, it["key"])
                        row.setIcon(0, self.app.icons.icon("install.package"))
                        g_apps.addChild(row)
                    else:
                        g_apps.addChild(self.row({
                            "name": it["key"],
                            "summary": it["summary"],
                            "installed": "installed" if it["installed"] else "",
                        }))
                g_apps.setExpanded(True)
            if curated:
                g = QTreeWidgetItem(["Recommended", "", ""])
                g.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.tree.addTopLevelItem(g)
                for e in curated:
                    it = QTreeWidgetItem([e["title"], e["subtitle"], e["installed"] or ""])
                    it.setData(0, Qt.ItemDataRole.UserRole, "entry:" + e["id"])
                    it.setIcon(0, self.app.icons.icon("install.package"))
                    g.addChild(it)
                g.setExpanded(True)
            self.tree.resizeColumnToContents(0)
        finally:
            self.tree.blockSignals(False)

    def show_package(self, name):
        """--package NAME / a second start's PACKAGE line: its details when a package has exactly that name, else
        the search for it. Only shows: nothing installs before Install is pressed."""
        self.loaded = True
        self.want_package = name
        self.field.setText(name)
        self.search()

    def show_entry(self, eid):
        """--entry ID / a second start's ENTRY line: Apps tab with that curated entry picked."""
        self.want_entry = eid
        self.loaded = True
        self.set_category("all", clear_search=True, reload=False)
        self.field.clear()
        self.featured()                                   # picked when the list is drawn

    def _resolve_entry_card(self, eid):
        """Resolve an --entry ID against curated entries, unified app keys, prog:<id>, package names, or aliases."""
        norm = (eid or "").strip()
        if not norm:
            return None
        low = norm.lower()
        alias = _ENTRY_ALIASES.get(low)
        probe = [norm] + ([alias] if alias else [])
        for cand in probe:
            for k in ("entry:" + cand, cand, "prog:" + cand):
                if k in self.cards:
                    return k
        for k, card in self.cards.items():
            m = getattr(card, "meta", None) or {}
            vals = {v for v in (m.get("prog_id"), m.get("pkg"), m.get("hint")) if v}
            vals.update(m.get("aliases") or ())
            if norm in vals or (alias and alias in vals):
                return k
        return None

    def _pick_wanted(self):
        eid, self.want_entry = self.want_entry, None
        if not eid:
            return False
        matched = self._resolve_entry_card(eid)
        norm = (eid or "").strip()
        alias = _ENTRY_ALIASES.get(norm.lower())
        tree_keys = ([matched] if matched else []) + [
            k for cand in ([norm] + ([alias] if alias else []))
            for k in ("entry:" + cand, cand, "prog:" + cand)
        ]
        found = False
        for tk in tree_keys:
            row = self.find_row(tk)
            if row is not None:
                if row.parent() is not None:
                    row.parent().setExpanded(True)
                self.tree.setCurrentItem(row)
                found = True
                break
        if matched and matched in self.cards:
            self._select_key(matched)
            self.cards_scroll.ensureWidgetVisible(self.cards[matched])
            found = True
        if not found:
            self.status.setText("There is no recommended entry “%s”." % eid)
        return found

    def shown(self):
        if not self.loaded:
            self.loaded = True
            self.featured()

    def refresh(self):
        """Draw the list again (after a package job: what is installed changed), the picked row kept."""
        if not self.loaded:
            return
        self.want_package = self.current
        if self.field.text().strip():
            self.search()
        else:
            self.featured()

    @staticmethod
    def _build_program_states(pdata, show_fn, inst_map, fp_fn, optimistic_archive=False):
        from nfua_install import programs
        all_progs = []
        try:
            gaming_sec_of = {}
            seen_pids = set()
            for sec in programs.gaming():
                for pid in sec["programs"]:
                    gaming_sec_of.setdefault(pid, sec["id"])
                    if pid in seen_pids:
                        continue
                    pr = programs.entry(pid, pdata)
                    if pr:
                        seen_pids.add(pid)
                        st = programs.state(pr, show=show_fn, installed=inst_map, flatpak_state=fp_fn)
                        if optimistic_archive and (pr.get("route") or {}).get("via") == "archive":
                            st["available"] = True
                            st["how"] = ""
                        st["gaming_section"] = sec["id"]
                        all_progs.append(st)
            for pr in pdata.get("programs", ()):
                pid = pr["id"]
                if pid in seen_pids:
                    continue
                seen_pids.add(pid)
                st = programs.state(pr, show=show_fn, installed=inst_map, flatpak_state=fp_fn)
                if optimistic_archive and (pr.get("route") or {}).get("via") == "archive":
                    st["available"] = True
                    st["how"] = ""
                st["gaming_section"] = gaming_sec_of.get(pid)
                all_progs.append(st)
        except Exception:
            return []
        return all_progs

    def featured(self):
        self._featured_cache = None
        self._apt_ready = False
        from nfua_install import appstream, catalog, programs
        self.load_no = getattr(self, "load_no", 0) + 1
        n = self.load_no                                  # only the newest load draws (a deep link reloads)

        # Phase 1: Instant first paint using local JSON + one fast dpkg-query (zero apt-cache show calls).
        inst_map = aptread.installed()
        self._inst_map = inst_map
        comps = aptread.components()
        try:
            curated_raw = catalog.curated()
        except Exception:
            curated_raw = []
        try:
            pdata = programs.load()
        except Exception:
            pdata = {"programs": []}
        try:
            as_cached = appstream.cached_index()
        except Exception:
            as_cached = {}
        empty_show = lambda _ps: {}
        no_fp = lambda: (False, False, set())
        cur_fast = [catalog.entry_state(e, show=empty_show, installed=inst_map, components=comps)
                    for e in curated_raw]
        try:
            cats_fast = catalog.load(
                with_details=False, installed=inst_map, programs_data=pdata, appstream_index=as_cached,
            )
        except Exception:
            cats_fast = []
        progs_fast = self._build_program_states(pdata, empty_show, inst_map, no_fp, optimistic_archive=True)
        try:
            ge_st = geproton.status()
        except Exception:
            ge_st = None
        try:
            resolve_st = resolve_setup.status(installed=inst_map)
        except Exception:
            resolve_st = None
        self._apply_featured(cats_fast, cur_fast, progs_fast, ge_st, resolve_state=resolve_st,
                             preliminary=True, in_place=False)

        # Phase 2: Single batched aptread.show() + Flatpak + AppStream enrichment on worker thread.
        def load_apt():
            try:
                feat_raw = catalog.raw()
            except Exception:
                feat_raw = {"categories": []}
            all_pkgs = set()
            for e in curated_raw:
                if e.get("package"):
                    all_pkgs.add(e["package"])
            for c in feat_raw.get("categories", ()):
                for p in c.get("packages", ()):
                    if not p.startswith(catalog.PROG_PREFIX):
                        all_pkgs.add(p)
            for pr in pdata.get("programs", ()):
                all_pkgs.update(programs.route_packages(pr.get("route")))
            with_details = not aptread.lists_empty()
            batch = programs._call_show(sorted(all_pkgs), inst=inst_map) if (with_details and all_pkgs) else {}
            show_fn = lambda ps, _b=batch: {p: _b[p] for p in ps if p in _b}
            cur = [catalog.entry_state(e, show=show_fn, installed=inst_map, components=comps)
                   for e in curated_raw]
            fp = programs.flatpak_state()
            fp_fn = lambda fp=fp: fp
            cats = catalog.load(
                with_details=with_details,
                show=show_fn,
                installed=inst_map,
                flatpak_state=fp_fn,
                programs_data=pdata,
            )
            all_progs = self._build_program_states(pdata, show_fn, inst_map, fp_fn, optimistic_archive=False)
            return cur, cats, all_progs, ge_st, resolve_st

        def on_fail(text):
            if n != self.load_no or getattr(self.app.win, "_closed", False):
                return
            self.app.say("Something went wrong: %s" % text)

        self.app.task(
            load_apt,
            lambda r: self._apply_featured(r[1], r[0], r[2], r[3], resolve_state=r[4],
                                           preliminary=False, in_place=True)
            if n == self.load_no and not getattr(self.app.win, "_closed", False) else None,
            on_fail,
        )

    def fill_featured(self, cats, curated=(), gaming_items=(), ge_state=None, resolve_state=None):
        self.load_no = getattr(self, "load_no", 0) + 1
        self._apply_featured(cats, curated, gaming_items, ge_state, resolve_state=resolve_state,
                             preliminary=False, in_place=False)

    def _apply_featured(self, cats, curated=(), gaming_items=(), ge_state=None, resolve_state=None,
                        preliminary=False, in_place=False):
        self._featured_cache = (cats, curated, gaming_items, ge_state, resolve_state)
        self.ge_state = ge_state
        self.resolve_state = resolve_state
        self.programs = {}
        self.curated = {e["id"]: e for e in curated}
        self._apt_ready = not preliminary
        items = self._build_unified_items(cats, gaming_items, ge_state, resolve_state)
        if not preliminary or self.view_mode == "table":
            self._populate_tree(items, curated)
        self._render_featured_cards(cats, curated, gaming_items, ge_state, resolve_state, in_place=in_place)
        want = getattr(self, "want_package", None)
        picked = False
        if want:                                          # refresh(): the row that was picked
            hit = self.find_row(want)
            if hit is not None or want in self.cards:
                self.want_package = None
                if hit is not None:
                    self.tree.setCurrentItem(hit)
                self._select_key(want)
                picked = True
            elif not preliminary:
                self.want_package = None
        if self.want_entry:
            if preliminary:
                if self._resolve_entry_card(self.want_entry) is not None:
                    picked = self._pick_wanted() or picked
            else:
                picked = self._pick_wanted() or picked
        if preliminary:
            if not picked:
                self.close_details()
        elif not picked:
            if self.current:
                if self.current in self.cards or self.find_row(self.current) is not None:
                    hit = self.find_row(self.current)
                    if hit is not None:
                        self.tree.blockSignals(True)
                        if hit.parent() is not None:
                            hit.parent().setExpanded(True)
                        self.tree.setCurrentItem(hit)
                        self.tree.blockSignals(False)
                    if self.current in self.cards:
                        self.cards[self.current].set_selected(True)
                    if self.current.startswith("prog:") and not self.rscroll.isHidden():
                        self.pick_key(self.current)
                else:
                    self.close_details()
            elif not in_place:
                self.close_details()

    def row(self, e):
        it = QTreeWidgetItem([e["name"], e.get("summary", ""), e.get("installed") or ""])
        it.setData(0, Qt.ItemDataRole.UserRole, e["name"])
        it.setIcon(0, self.app.icons.icon("install.package"))
        return it

    def search(self):
        text = self.field.text().strip()
        if not text:
            return self.featured()
        self.status.setText("Searching...")

        def find():
            rows = aptread.search(text)
            try:
                from nfua_install import alternatives
                c = alternatives.card(text, [r["name"] for r in rows],
                                      flatpak_on=lambda: flatpak.available() and flatpak.has_flathub())
            except Exception:
                c = None                                  # the table is only a help: search works without it
            try:
                from nfua_install import programs
                progs = programs.card(text)
            except Exception:
                progs = []
            try:
                from nfua_install import appstream
                groups = appstream.group(rows, text)
            except Exception:                             # no AppStream data: one plain list
                groups = None
            return rows, c, progs, groups
        self.load_no = getattr(self, "load_no", 0) + 1
        n = self.load_no                                  # a featured load still running is dropped
        self.app.task(find, lambda r: self.fill_search(text, *r) if n == self.load_no else None)

    def group_item(self, title, expanded=True):
        g = QTreeWidgetItem([title, "", ""])
        g.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.tree.addTopLevelItem(g)
        g.setExpanded(expanded)
        return g

    def app_row(self, e):
        it = QTreeWidgetItem([e.get("title") or e["name"], e.get("app_summary") or e.get("summary", ""),
                              e.get("installed") or ""])
        it.setData(0, Qt.ItemDataRole.UserRole, e["name"])
        it.setToolTip(0, e["name"])
        icon = QIcon(e["icon"]) if e.get("icon") else QIcon()
        it.setIcon(0, icon if not icon.isNull() else self.app.icons.icon("install.package"))
        return it

    def fill_search(self, text, rows, card=None, progs=(), groups=None):
        self.tree.clear()
        self.card = card
        self.programs = {p["id"]: p for p in progs or ()}
        if progs:                                         # well-known programs by name: always on top
            g = self.group_item("Programs")
            for p in progs:
                g.addChild(self._program_row(p))
        card_item = None
        if card:                                          # "X isn't made for Linux. Similar:" above the results
            g = card_item = QTreeWidgetItem([card["text"], "", ""])
            g.setFlags(Qt.ItemFlag.ItemIsEnabled)
            g.setIcon(0, self.app.icons.icon("install.search"))
            self.tree.addTopLevelItem(g)
            g.setFirstColumnSpanned(True)                 # only once the item is in the tree
            for it in card["items"]:
                key = {"package": it.get("package"), "flatpak": "fp:" + it.get("flatpak", ""),
                       "web": "alt:" + it["id"], "maker": "alt:" + it["id"], "entry": "entry:" + it.get("entry", "")}
                row = QTreeWidgetItem([it["title"], it.get("about", ""), it.get("installed") or it["badge"]])
                row.setData(0, Qt.ItemDataRole.UserRole, key[it["kind"]])
                row.setToolTip(2, it["badge"])
                row.setIcon(0, self.app.icons.icon("install.browse" if it["kind"] in ("web", "maker")
                                                   else "install.package"))
                g.addChild(row)
            g.setExpanded(True)
        if groups is None:
            for e in rows:
                self.tree.addTopLevelItem(self.row(e))
        else:                                             # apps first; libraries and friends folded away
            if groups["apps"]:
                g = self.group_item("Apps (%s)" % fmt.num(len(groups["apps"])))
                for e in groups["apps"]:
                    g.addChild(self.app_row(e))
            if groups["other"]:
                g = self.group_item("Other packages (%s)" % fmt.num(len(groups["other"])),
                                    expanded=not (groups["apps"] or progs or card))
                for e in groups["other"]:
                    g.addChild(self.row(e))
            if groups["developer"]:
                g = self.group_item("Developer packages (%s)" % fmt.num(len(groups["developer"])), expanded=False)
                for e in groups["developer"]:
                    g.addChild(self.row(e))
        if card_item is not None:                         # the spanned card line does not size the column
            card_item.setText(0, "")                      # (its own item: `g` is the last group by now)
            self.tree.resizeColumnToContents(0)
            card_item.setText(0, card["text"])
        else:
            self.tree.resizeColumnToContents(0)
        self._render_search_cards(text, rows, card, progs, groups)
        want, self.want_package = getattr(self, "want_package", None), None
        picked = False
        if want:
            hit = self.find_row(want)
            if hit is not None:
                if hit.parent() is not None:
                    hit.parent().setExpanded(True)
                self.tree.setCurrentItem(hit)
                self._select_key(want)
                picked = True
        if not picked:
            self.close_details()
        if progs and not rows:
            self.status.setText("No package is called “%s”; the program is above." % text)
        elif rows:
            self.status.setText("%s result%s for “%s”." % (fmt.num(len(rows)), "" if len(rows) == 1 else "s", text))
        elif card:
            self.status.setText("No package is called “%s”; the similar programs are above." % text)
        else:
            self.status.setText("Nothing found for “%s”." % text)

    def _render_search_cards(self, text, rows, card=None, progs=(), groups=None):
        self._clear_cards()
        src_map = {"archive": "Archive", "flathub": "Flathub", "deb": "Official"}
        qlow = (text or "").strip().lower()
        if any(tok in qlow for tok in ("davinci", "resolve", "pro tools")):
            st = self.resolve_state or resolve_setup.status(installed=self._inst_map)
            self.resolve_state = st
            r_inst = bool(st.get("installed"))
            r_ed = st.get("edition")
            r_act = ("Installed (%s) \u2713" % r_ed if (r_inst and r_ed) else
                     ("Installed \u2713" if r_inst else "Pick Zip..."))
            self._add_section_header("Pro Tools")
            _g, bucket = self._begin_tile_grid()
            self._add_card(
                "pro:davinci-resolve", resolve_setup.CARD_TITLE, "Blackmagic Design",
                resolve_setup.CARD_SUMMARY, "Pro Tools", {"hint": "davinci-resolve", "category": "video"},
                installed=r_inst, action_text=r_act, note=resolve_setup.CARD_NOTE, grid_bucket=bucket,
            )
        if progs:
            self._add_section_header("Programs")
            _g, bucket = self._begin_tile_grid()
            for p in progs:
                action = "Installed \u2713" if p.get("installed") else (
                    "Set up..." if (p["via"] == "flathub" and not p["available"]) else "Install")
                note = p.get("note") or (OBS_GAMECAPTURE_NOTE if p["id"] == "obs" else None)
                self._add_card(
                    "prog:" + p["id"], p["title"], p.get("package") or p.get("flatpak") or "",
                    p["about"], src_map.get(p["via"], "Official"),
                    {"pkg": p.get("package"), "app_id": p.get("flatpak"), "hint": p["id"], "category": "tools"},
                    installed=bool(p.get("installed")), action_text=action, note=note,
                    tag_badge=p.get("status_badge") or "", grid_bucket=bucket,
                )
        if card:
            self._add_section_header(card["text"])
            _g, bucket = self._begin_tile_grid()
            for it in card["items"]:
                key_map = {"package": it.get("package"), "flatpak": "fp:" + it.get("flatpak", ""),
                           "web": "alt:" + it["id"], "maker": "alt:" + it["id"],
                           "entry": "entry:" + it.get("entry", "")}
                k = key_map[it["kind"]]
                src = {"package": "Archive", "flatpak": "Flathub", "web": "Web", "maker": "Official",
                       "entry": "Recommended"}.get(it["kind"], "Archive")
                act = "Open" if it["kind"] in ("web", "maker") else None
                self._add_card(
                    k, it["title"], it.get("package") or it.get("flatpak") or "",
                    it.get("about", ""), src,
                    {"pkg": it.get("package"), "app_id": it.get("flatpak"), "hint": it["id"], "category": "internet"},
                    installed=bool(it.get("installed")), action_text=act, grid_bucket=bucket,
                )
        if groups is None:
            if rows:
                self._add_section_header("Packages (%s)" % fmt.num(len(rows)))
                _g, bucket = self._begin_tile_grid()
                for e in rows[:60]:
                    self._add_card(e["name"], e["name"], e["name"], e.get("summary", ""), "Archive",
                                   {"pkg": e["name"], "category": "tools"}, installed=bool(e.get("installed")),
                                   grid_bucket=bucket)
        else:
            if groups["apps"]:
                self._add_section_header("Apps (%s)" % fmt.num(len(groups["apps"])))
                _g, bucket = self._begin_tile_grid()
                for e in groups["apps"][:60]:
                    self._add_card(
                        e["name"], e.get("title") or e["name"], e["name"],
                        e.get("app_summary") or e.get("summary", ""), "Archive",
                        {"pkg": e["name"], "appstream_icon": e.get("icon"), "category": "tools"},
                        installed=bool(e.get("installed")), grid_bucket=bucket,
                    )
            if groups["other"] and not (groups["apps"] or progs or card):
                self._add_section_header("Other packages (%s)" % fmt.num(len(groups["other"])))
                _g, bucket = self._begin_tile_grid()
                for e in groups["other"][:40]:
                    self._add_card(e["name"], e["name"], e["name"], e.get("summary", ""), "Archive",
                                   {"pkg": e["name"], "category": "tools"}, installed=bool(e.get("installed")),
                                   grid_bucket=bucket)
        self.cards_layout.addStretch(1)
        self._relayout_grids(force=True)
        self._enqueue_icon_fetch([c.icon_spec for c in self.cards.values()])

    def find_row(self, key):
        """The row (top level or in a group) whose key is `key`, or None."""
        for i in range(self.tree.topLevelItemCount()):
            t = self.tree.topLevelItem(i)
            if t.data(0, Qt.ItemDataRole.UserRole) == key:
                return t
            for j in range(t.childCount()):
                if t.child(j).data(0, Qt.ItemDataRole.UserRole) == key:
                    return t.child(j)
        return None

    def pick(self, item):
        name = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        self.pick_key(name)

    def _enqueue_icon_fetch(self, specs):
        if not appicons.online_fetch_allowed():
            return
        added = False
        with self._icon_lock:
            for spec in specs:
                if not spec:
                    continue
                fid = appicons.flathub_id_for(
                    pkg_name=spec.get("pkg"),
                    app_id=spec.get("app_id"),
                    icon_hint=spec.get("hint"),
                    flathub_id=spec.get("flathub_id"),
                )
                if not fid or fid in self._icon_seen or appicons.is_negative_cached(fid):
                    continue
                if appicons.resolve_path(
                    pkg_name=spec.get("pkg"),
                    app_id=spec.get("app_id"),
                    icon_hint=spec.get("hint"),
                    appstream_icon=spec.get("appstream_icon"),
                    flathub_id=fid,
                ):
                    self._icon_seen.add(fid)
                    continue
                self._icon_seen.add(fid)
                self._icon_queue.append(fid)
                added = True
        if added and (self._icon_worker is None or not self._icon_worker.isRunning()):
            w = _IconFetchThread(self._icon_queue, self._icon_lock)
            w.icon_ready.connect(self._on_icon_ready)
            w.finished.connect(lambda w=w: self._on_icon_worker_finished(w))
            self._icon_worker = w
            self.app.threads.append(w)
            w.start()

    def _on_icon_worker_finished(self, worker):
        if worker in self.app.threads:
            self.app.threads.remove(worker)
        if self._icon_worker is worker:
            self._icon_worker = None
        with self._icon_lock:
            more = bool(self._icon_queue)
        if more and appicons.online_fetch_allowed():
            w = _IconFetchThread(self._icon_queue, self._icon_lock)
            w.icon_ready.connect(self._on_icon_ready)
            w.finished.connect(lambda w=w: self._on_icon_worker_finished(w))
            self._icon_worker = w
            self.app.threads.append(w)
            w.start()

    def _on_icon_ready(self, flathub_id):
        try:
            for card in self.cards.values():
                sp = card.icon_spec
                fid = appicons.flathub_id_for(
                    pkg_name=sp.get("pkg"),
                    app_id=sp.get("app_id"),
                    icon_hint=sp.get("hint"),
                    flathub_id=sp.get("flathub_id"),
                )
                if fid == flathub_id:
                    card.refresh_icon()
            if self._detail_icon_spec and self.rscroll.isVisible():
                dfid = appicons.flathub_id_for(
                    pkg_name=self._detail_icon_spec.get("pkg"),
                    app_id=self._detail_icon_spec.get("app_id"),
                    icon_hint=self._detail_icon_spec.get("hint"),
                    flathub_id=self._detail_icon_spec.get("flathub_id"),
                )
                if dfid == flathub_id:
                    self._set_detail_icon(self._detail_icon_spec)
        except RuntimeError as e:
            if "has been deleted" not in str(e):
                raise

    def _set_detail_icon(self, spec=None):
        self._detail_icon_spec = dict(spec) if spec else None
        if not spec:
            self.d_icon.clear()
            self.d_icon.setVisible(False)
            return
        dark = theme.mode("apps") != "light"
        ratio = QApplication.instance().devicePixelRatio() if QApplication.instance() else 1.0
        pm = appicons.pixmap(
            pkg_name=spec.get("pkg"), app_id=spec.get("app_id"), icon_hint=spec.get("hint"),
            appstream_icon=spec.get("appstream_icon"), flathub_id=spec.get("flathub_id"),
            category=spec.get("category", "tools"), size=48, dark=dark, ratio=ratio,
        )
        if pm is not None and not pm.isNull():
            self.d_icon.setPixmap(pm)
            self.d_icon.setVisible(True)
        else:
            self.d_icon.setVisible(False)
        self._enqueue_icon_fetch([spec])

    def pick_key(self, name):
        for k, c in self.cards.items():
            c.set_selected(k == name)
        self.current = name
        self.entry_id = None
        self.alt_id = None
        self.flathub_id = None
        self.prog_id = None
        self.package = name
        self._launch_info = None
        self.d_badge.setVisible(False)
        self.d_badge.setText("")
        for b in (self.b_install, self.b_update, self.b_remove, self.b_retry, self.b_open, self.b_pin, self.b_flathub,
                  self.b_setup, self.b_geproton, self.b_resolve_dl, self.b_resolve_pick, self.b_launch):
            b.setVisible(False)
        if name == "pro:davinci-resolve":
            self.rscroll.setVisible(True)
            self._set_detail_icon({"hint": "davinci-resolve", "category": "video"})
            st = resolve_setup.status(installed=self._inst_map)
            self.resolve_state = st
            self.d_name.setText(resolve_setup.CARD_TITLE)
            self.d_sum.setText(resolve_setup.CARD_SUMMARY)
            deps = st.get("packages") or {}
            missing_pkgs = deps.get("missing") or []
            desk = st.get("desktop") or {}
            facts = [
                "Publisher: Blackmagic Design (Pro Tools)",
                "Install status: %s" % (
                    "Installed (%s Edition)" % (st["edition"] or "Free") if st["installed"] else "Not installed"),
                "GPU OpenCL ICD: %s (detected GPU: %s)" % (
                    deps.get("opencl_icd") or "mesa-opencl-icd", deps.get("gpu_vendor") or "generic"),
                "Runtime & OpenCL packages: %s" % (
                    "all installed" if not missing_pkgs else "will install " + ", ".join(missing_pkgs)),
            ]
            if st["installed"]:
                if st["conflicting_libs"]:
                    facts.append("Ubuntu 26.04 library fix: %d conflicting bundled GLib/GIO libs need moving to _disabled/"
                                 % len(st["conflicting_libs"]))
                else:
                    facts.append("Ubuntu 26.04 library fix: clean (/opt/resolve/libs/_disabled/)")
                facts.append("Desktop entry: StartupWMClass=%s, HiDPI=%s" % (
                    desk.get("startup_wm_class") or "missing", "enabled" if desk.get("has_hidpi") else "default"))
            self.d_facts.setText("\n".join(facts))
            self.d_desc.setText(
                resolve_setup.CARD_NOTE + "\n\n"
                "App Installer never redistributes Blackmagic Design binaries:\n"
                "1. Click Open Blackmagic Download Page to download DaVinci_Resolve_*_Linux.zip (Free or Studio).\n"
                "2. Click Pick DaVinci_Resolve_*_Linux.zip... to auto-detect Free vs Studio, install the required "
                "Ubuntu 26.04 runtime & GPU OpenCL packages, run Blackmagic's official installer, move conflicting "
                "bundled GLib/GIO libraries to /opt/resolve/libs/_disabled/, and verify StartupWMClass=resolve & HiDPI."
            )
            self.b_resolve_dl.setVisible(True)
            self.b_resolve_pick.setVisible(True)
            if st["installed"]:
                self._launch_info = {"title": "DaVinci Resolve", "exec": [st["binary"]],
                                     "desktop": desk.get("path")}
                self.b_launch.setVisible(True)
            return
        if name == "ge-proton":
            self.rscroll.setVisible(True)
            self._set_detail_icon({"hint": "ge-proton", "category": "gaming"})
            st = self.ge_state or geproton.status()
            self.ge_state = st
            inst = st.get("installed") or []
            latest = st.get("latest_available")
            self.d_name.setText("GE-Proton")
            self.d_sum.setText("Custom Proton compatibility layer for Steam and NFUA Games")
            facts = [
                "Publisher: GloriousEggroll (proton-ge-custom)",
                "Target folder: %s" % st.get("compat_dir", ""),
                "Installed: %s" % (", ".join(b["tag"] for b in inst) if inst else "none"),
            ]
            if latest:
                facts.append("Latest release: %s" % latest["tag"])
            self.d_facts.setText("\n".join(facts))
            self.d_desc.setText("Verifies SHA-512 checksum (.sha512sum) before extraction and keeps older GE-Proton "
                                "builds intact so existing game prefixes never break.")
            self.b_geproton.setText("Update to %s..." % latest["tag"] if st.get("update_available") and latest
                                    else ("Install GE-Proton..." if not inst else "Install / &Update GE-Proton..."))
            self.b_geproton.setVisible(True)
            return
        if name and name.startswith("prog:"):
            p = self.programs.get(name[5:])
            if not p:
                self.current = None
                self.rscroll.setVisible(False)
                return
            self.rscroll.setVisible(True)
            self.prog_id, self.package = p["id"], p.get("package")
            self._set_detail_icon({"pkg": p.get("package"), "app_id": p.get("flatpak"), "hint": p["id"],
                                   "category": p.get("category_id") or "tools"})
            self.d_name.setText(p["title"])
            if p.get("status_badge"):
                self.d_badge.setText(p["status_badge"])
                self.d_badge.setVisible(True)
            self.d_sum.setText(p["about"])
            facts = ["Publisher: %s" % p["publisher"], p["where"]]
            if p["installed"]:
                facts.append("Installed: %s" % p["installed"])
            if p["via"] == "deb" and not p.get("via_apt"):
                facts.append(p["source"])
            if p.get("checked"):
                facts.append("Route checked on %s" % p["checked"])
            wb_prereqs = None
            if p["id"] == "winboat":
                wb_prereqs = winboat.check_prereqs(installed=self._inst_map)
                facts.extend(wb_prereqs["summary_lines"])
            self.d_facts.setText("\n".join(facts))
            desc = p["how"]
            if p["via"] == "deb" and not p.get("via_apt"):
                desc += ("\n\nInstall shows the download size first; nothing is downloaded before you agree. "
                         "Then the usual plan and your password.")
            if p["via"] == "flathub" and p["available"]:
                desc = "Installed for you only; its sandbox permissions are shown first."
            if wb_prereqs and wb_prereqs.get("guidance"):
                desc = wb_prereqs["guidance"] + "\n\n" + desc
            if p.get("note"):
                desc = p["note"] + "\n\n" + desc
            self.d_desc.setText(desc.strip())
            if p["via"] == "flathub":
                self.flathub_id = p["flatpak"]
                if p.get("installed") and p.get("installed") != "Flathub" and p.get("package"):
                    self.b_flathub.setVisible(False)
                    self.b_setup.setVisible(False)
                    self.b_remove.setVisible(not names.critical([p["package"]]))
                    self._launch_info = applaunch.resolve_app([p["package"]], title=p["title"])
                    self.b_launch.setVisible(bool(self._launch_info and (self._launch_info.get("exec")
                                                                         or self._launch_info.get("desktop"))))
                else:
                    self.b_flathub.setVisible(p["available"] and not p["installed"])
                    self.b_setup.setVisible(not p["available"] and not p["installed"])
                    if p["installed"]:
                        self._launch_info = applaunch.resolve_app(flatpak_id=p["flatpak"], title=p["title"])
                        self.b_launch.setVisible(bool(self._launch_info))
            else:
                self.b_install.setVisible(p["available"] and not p["installed"])
                self.b_remove.setVisible(bool(p["installed"]) and bool(p.get("package")))
                if p["installed"] and p.get("package"):
                    self._launch_info = applaunch.resolve_app([p["package"]], title=p["title"])
                    self.b_launch.setVisible(bool(self._launch_info and (self._launch_info.get("exec")
                                                                         or self._launch_info.get("desktop"))))
            return
        if name and name.startswith("alt:"):
            from nfua_install import alternatives
            it = alternatives.item(name[4:])
            if not it:
                self.current = None
                self.rscroll.setVisible(False)
                return
            self.rscroll.setVisible(True)
            self.alt_id, self.package = it["id"], None
            self._set_detail_icon({"hint": it["id"], "category": "internet"})
            from urllib.parse import urlparse
            self.d_name.setText(it["title"])
            self.d_sum.setText(it.get("about", ""))
            facts = ["%s · %s" % ("Web app" if it["kind"] == "web" else "From the maker's site",
                                  alternatives.PRICES[it["price"]]), "Opens %s" % urlparse(it["url"]).netloc]
            self.d_facts.setText("\n".join(facts))
            self.d_desc.setText(it.get("howto", "") if it["kind"] == "maker" else
                                "Pin as app adds it to the menu; it then opens in its own window.")
            self.b_open.setText("Open &download page" if it["kind"] == "maker" else "Open in &browser")
            self.b_open.setVisible(True)
            self.b_pin.setText("Un&pin" if alternatives.pinned(it["id"]) else "&Pin as app")
            self.b_pin.setVisible(it["kind"] == "web")
            return
        if name and name.startswith("fp:"):
            self.rscroll.setVisible(True)
            self.flathub_id, self.package = name[3:], None
            self._set_detail_icon({"app_id": self.flathub_id, "category": "tools"})
            self.d_name.setText(name[3:])
            self.d_sum.setText("Not in the distribution's archive; Flathub has it.")
            self.d_facts.setText("Installed for you only; its sandbox permissions are shown first.")
            self.d_desc.setText("")
            self.b_flathub.setVisible(True)
            return
        if name and name.startswith("entry:"):
            self.entry_id = name[6:]
            from nfua_install import catalog
            e = catalog.entry(self.entry_id)
            if not e:
                self.current = None
                self.entry_id = None
                self.rscroll.setVisible(False)
                return
            self.rscroll.setVisible(True)
            self.package = e["package"]
            self._set_detail_icon({"pkg": self.package, "hint": self.entry_id, "category": "office"})
            self.d_name.setText(e["title"])
            self.d_sum.setText(e.get("subtitle", ""))
            self.d_facts.setText("Reading...")
            self.d_desc.setText(e.get("note", ""))
            eid = self.entry_id
            self.app.task(lambda: catalog.entry_state(e), lambda st: self.fill_entry(eid, st))
            return
        if not name:
            self._set_detail_icon(None)
            for w in (self.d_name, self.d_sum, self.d_facts, self.d_desc):
                w.setText("")
            self.rscroll.setVisible(False)
            return
        self.rscroll.setVisible(True)
        card = self.cards.get(name)
        self._set_detail_icon(card.icon_spec if card else {"pkg": name, "category": "tools"})
        self.d_name.setText(card.title_lbl.text() if card else name)
        self.d_sum.setText("")
        self.d_facts.setText("Reading...")
        self.d_desc.setText("")
        self.app.task(lambda: aptread.show([name]).get(name), lambda d: self.fill_details(name, d))

    def fill_entry(self, eid, st):
        if eid != self.entry_id:
            return
        facts = ["Package: %s%s" % (st["package"], " (%s)" % st["summary"] if st["summary"] else "")]
        if st["installed"]:
            facts.append("Installed: %s" % st["installed"])
            if st["files_ok"] is False:
                facts.append(st["failed_words"] or "Its files are missing.")
        elif st["available"]:
            facts.append("Version %s from the distribution's archive" % st["candidate"])
        elif not st["component_on"]:
            facts.append("Install turns on the “%s” part of the distribution's archive first (software that is "
                         "not free), then installs it." % st["component"])
        else:
            facts.append("Not in the package lists: Check for updates first.")
        if not client.at_least(client.helper_version(), names.HELPER_FOR["debconf"]):
            facts.append("Installing it needs the updated system part of App Installer.")
        self.d_facts.setText("\n".join(facts))
        self.b_install.setVisible(not st["installed"] and (st["available"] or not st["component_on"]))
        self.b_remove.setVisible(bool(st["installed"]))
        self.b_retry.setVisible(bool(st["installed"]) and st["files_ok"] is False)

    def fill_details(self, name, d):
        if name != self.current:
            return
        if d is None:
            self.d_facts.setText("No details: the package is not in the package lists.")
            return
        self.d_sum.setText(d["summary"])
        facts = ["Version %s" % d["version"]]
        if d["installed"]:
            facts.append("installed: %s" % d["installed"] + (" (held)" if d["held"] else ""))
        facts.append("download %s, %s on disk" % (fmt.size(d["size"]), fmt.size(d["installed_size"])))
        if d["homepage"]:
            facts.append(d["homepage"])
        self.d_facts.setText("\n".join(facts))
        desc = d["description"]
        if name == "obs-studio" and OBS_GAMECAPTURE_NOTE.lower() not in desc.lower():
            desc = (OBS_GAMECAPTURE_NOTE + "\n\n" + desc).strip()
        self.d_desc.setText(desc)
        if d["snap_wrapper"]:
            self.d_facts.setText(self.d_facts.text() + "\nThis package only installs a snap; it is not offered here.")
            return
        self.b_install.setVisible(not d["installed"])
        self.b_update.setVisible(bool(d["installed"]) and d["installed"] != d["version"] and not d["held"])
        self.b_remove.setVisible(bool(d["installed"]) and not names.critical([name]) and not d["essential"])
        if d["installed"]:
            self._launch_info = applaunch.resolve_app([name])
            self.b_launch.setVisible(bool(self._launch_info and (self._launch_info.get("exec")
                                                                 or self._launch_info.get("desktop"))))


class FlatpakPage(Page):
    """Flatpak, opt-in: off -> "Turn on Flatpak" (the package through the helper) -> "Add Flathub" (your click)
    -> search, install for you only (permissions shown first), update and remove."""

    def __init__(self, app, embedded=False):
        super().__init__(app, "Flatpak", "Apps in their own sandbox, installed for you only. Nothing updates by "
                                         "itself.")
        if embedded:
            self.v.setContentsMargins(12, 10, 12, 10)
            self.title.setObjectName("name")
        self.off = label("", wrap=True)
        self.v.addWidget(self.off)
        self.b_on = button("&Turn on Flatpak...")
        self.b_on.setIcon(app.icons.icon("install.shield"))
        self.b_on.clicked.connect(app.flatpak_on)
        self.b_hub = button("Add &Flathub...")
        self.b_hub.clicked.connect(app.flatpak_hub)
        self.v.addLayout(strip(left=(self.b_on, self.b_hub)))
        self.body = QWidget()
        bv = QVBoxLayout(self.body)
        bv.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.field = QLineEdit()
        self.field.setPlaceholderText("Search Flathub")
        self.field.returnPressed.connect(self.search)
        self.go = button("&Search")
        self.go.clicked.connect(self.search)
        row.addWidget(self.field, 1)
        row.addWidget(self.go)
        bv.addLayout(row)
        self.results = QTreeWidget()
        self.results.setHeaderLabels(["Name", "Description", "Version"])
        self.results.setRootIsDecorated(False)
        self.results.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        if embedded:
            self.results.setMinimumHeight(110)
        self.results.currentItemChanged.connect(lambda *_: self.b_install.setEnabled(bool(self.picked(self.results))))
        bv.addWidget(self.results, 2)
        self.b_install = button("&Install")
        self.b_install.clicked.connect(lambda: app.flatpak_install(self.picked(self.results)))
        bv.addLayout(strip(self.b_install))
        bv.addWidget(label("Installed for you", "name", wrap=False))
        self.mine = QTreeWidget()
        self.mine.setHeaderLabels(["Name", "Version", "Update"])
        self.mine.setRootIsDecorated(False)
        self.mine.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        if embedded:
            self.mine.setMinimumHeight(90)
        self.mine.currentItemChanged.connect(lambda *_: self.b_remove.setEnabled(bool(self.picked(self.mine))))
        bv.addWidget(self.mine, 1)
        self.b_check = button("&Check for updates")
        self.b_check.clicked.connect(app.flatpak_check)
        self.b_update = button("&Update all")
        self.b_update.clicked.connect(lambda: app.flatpak_update(None))
        self.b_remove = button("&Remove")
        self.b_remove.clicked.connect(lambda: app.flatpak_remove(self.picked(self.mine)))
        bv.addLayout(strip(self.b_update, self.b_remove, left=(self.b_check,)))
        self.v.addWidget(self.body, 1)
        self.status = label("", "dim")
        self.v.addWidget(self.status)
        self.state = None
        self.updates = {}

    @staticmethod
    def picked(tree):
        it = tree.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it else None

    def shown(self):
        self.status.setText("Reading...")

        def read():
            on = flatpak.available()
            return {"on": on, "hub": on and flatpak.has_flathub(), "mine": flatpak.installed() if on else []}
        self.app.task(read, self.fill)

    def fill(self, st):
        self.state = st
        self.b_on.setVisible(not st["on"])
        self.b_hub.setVisible(st["on"] and not st["hub"])
        self.body.setVisible(st["on"] and st["hub"])
        if not st["on"]:
            self.off.setText("Flatpak is off. Turning it on installs the flatpak package from the distribution "
                             "(a few small packages, your password). Flathub, the app store behind it, is added "
                             "only when you click it afterwards.")
        elif not st["hub"]:
            self.off.setText("Flatpak is on. Add Flathub to find apps: %s (for your account only)." %
                             flatpak.FLATHUB_URL)
        else:
            self.off.setText("Apps installed here appear in the menu after your next sign-in.")
        self.mine.clear()
        for a in st["mine"]:
            it = QTreeWidgetItem([a["name"], a["version"], self.updates.get(a["id"], "")])
            it.setData(0, Qt.ItemDataRole.UserRole, a["id"])
            self.mine.addTopLevelItem(it)
        self.b_install.setEnabled(bool(self.picked(self.results)))
        self.b_remove.setEnabled(False)
        self.b_update.setEnabled(bool(self.updates))
        self.status.setText("%s app%s installed for you." % (fmt.num(len(st["mine"])), "" if len(st["mine"]) == 1
                                                             else "s") if st["on"] and st["hub"] else "")

    def search(self):
        text = self.field.text().strip()
        if not text:
            return
        self.status.setText("Searching...")
        self.app.task(lambda: flatpak.search(text), self.fill_search)

    def fill_search(self, rows):
        self.results.clear()
        for r in rows:
            it = QTreeWidgetItem([r["name"], r["summary"], r["version"]])
            it.setData(0, Qt.ItemDataRole.UserRole, r["id"])
            it.setToolTip(0, r["id"])
            self.results.addTopLevelItem(it)
        self.results.resizeColumnToContents(0)
        self.status.setText("%s result%s." % (fmt.num(len(rows)), "" if len(rows) == 1 else "s"))


class ExtraCard(QFrame):
    """Polished card widget for NFUA Extras bundles and components."""
    selected_key = pyqtSignal(str)
    toggled_key = pyqtSignal(str, bool)

    def __init__(self, key, title, about, state_text, icon, checked=False, parent=None):
        super().__init__(parent)
        self.setObjectName("extraCard")
        self.setProperty("selected", False)
        self.item_key = key
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 9, 10, 9)
        row.setSpacing(10)

        self.check = QCheckBox()
        self.check.setChecked(bool(checked))
        self.check.toggled.connect(lambda on: self.toggled_key.emit(self.item_key, bool(on)))
        row.addWidget(self.check, 0, Qt.AlignmentFlag.AlignTop)

        self.icon_lbl = QLabel()
        self.icon_lbl.setFixedSize(24, 24)
        self.icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if not icon.isNull():
            self.icon_lbl.setPixmap(icon.pixmap(24, 24))
        row.addWidget(self.icon_lbl, 0, Qt.AlignmentFlag.AlignTop)

        mid = QVBoxLayout()
        mid.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.title_lbl = _ShrinkLabel(title)
        self.title_lbl.setObjectName("cardTitle")
        self.title_lbl.setWordWrap(True)
        top.addWidget(self.title_lbl, 1)
        self.badge_lbl = QLabel(state_text)
        self.badge_lbl.setObjectName("badgePill")
        top.addWidget(self.badge_lbl, 0, Qt.AlignmentFlag.AlignTop)
        mid.addLayout(top)

        self.desc_lbl = _ShrinkLabel(about or "")
        self.desc_lbl.setObjectName("dim")
        self.desc_lbl.setWordWrap(True)
        mid.addWidget(self.desc_lbl)
        row.addLayout(mid, 1)

    def set_selected(self, on):
        if bool(self.property("selected")) != bool(on):
            self.setProperty("selected", bool(on))
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self.selected_key.emit(self.item_key)
        super().mousePressEvent(ev)


class ExtrasPage(Page):
    """Bundles and optional NFUA OS parts (catalog/extras.json): polished cards + details, Install /
    Remove. Packages go through the helper with the usual confirmation; the parts' own installers run as you."""

    def __init__(self, app):
        super().__init__(app, "NFUA Extras", "Optional parts of NFUA OS and ready-made bundles. Tick "
                                             "several to install them together.")
        top_row = QHBoxLayout()
        self.note = label("", "dim")
        self.note.setTextFormat(Qt.TextFormat.PlainText)      # ids from outside are shown as they are
        self.note.setVisible(False)
        top_row.addWidget(self.note, 1)
        self.view_cards_b = _ViewToggleButton("Cards", checked=True)
        self.view_cards_b.clicked.connect(lambda: self.set_view_mode("cards"))
        self.view_table_b = _ViewToggleButton("Compact List", checked=False)
        self.view_table_b.clicked.connect(lambda: self.set_view_mode("table"))
        top_row.addWidget(self.view_cards_b)
        top_row.addWidget(self.view_table_b)
        self.v.addLayout(top_row)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        self.list_stack = QStackedWidget()
        self.list_stack.setMinimumWidth(260)

        self.cards_scroll = QScrollArea()
        self.cards_scroll.setObjectName("cardsScroll")
        self.cards_scroll.setWidgetResizable(True)
        self.cards_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.cards_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.cards_container = QWidget()
        self.cards_container.setObjectName("cardsContainer")
        self.cards_container.setMinimumWidth(0)
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(0, 0, 6, 0)
        self.cards_layout.setSpacing(8)
        self.cards_layout.addStretch(1)
        self.cards_scroll.setWidget(self.cards_container)
        self.list_stack.addWidget(self.cards_scroll)

        self.tree = QTreeWidget()
        self.tree.setMinimumWidth(240)
        self.tree.setHeaderLabels(["Name", "State"])
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.tree.setColumnWidth(0, 240)
        self.tree.currentItemChanged.connect(lambda *_: self.pick())
        self.tree.itemChanged.connect(self._on_tree_item_changed)
        self.list_stack.addWidget(self.tree)
        self.cards = {}
        self.view_mode = "cards"
        split.addWidget(self.list_stack)

        right = QFrame()
        right.setObjectName("detailsPane")
        rv = QVBoxLayout(right)
        rv.setContentsMargins(12, 0, 12, 0)
        self.d_name = label("", "name", wrap=True)
        self.d_about = label("", wrap=True)
        self.d_plan = label("", "dim", wrap=True)
        self.d_guide = label("", wrap=True)
        self.d_guide.setAlignment(Qt.AlignmentFlag.AlignTop)
        for w in (self.d_name, self.d_about, self.d_plan):
            rv.addWidget(w)
        rv.addWidget(self.d_guide, 1)
        self.b_install = button("&Install", default=True)
        self.b_install.clicked.connect(lambda: app.install_extras(self.ticked() or [self.current()]))
        self.b_remove = button("&Remove")
        self.b_remove.clicked.connect(lambda: app.remove_extra(self.current()))
        rv.addLayout(strip(self.b_install, self.b_remove))
        scroll = QScrollArea()
        scroll.setObjectName("detailsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setMinimumWidth(280)
        scroll.setWidget(right)
        split.addWidget(scroll)
        split.setSizes([440, 400])
        self.v.addWidget(split, 1)
        self.data = None
        self.states = {}
        self.pending = None             # ids asked for from outside (--select), ticked at the next fill

    def set_view_mode(self, mode):
        mode = "table" if mode == "table" else "cards"
        self.view_mode = mode
        self.view_cards_b.setChecked(mode == "cards")
        self.view_table_b.setChecked(mode == "table")
        self.list_stack.setCurrentWidget(self.tree if mode == "table" else self.cards_scroll)

    def _clear_cards(self):
        self.cards = {}
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _on_tree_item_changed(self, item, col):
        key = item.data(0, Qt.ItemDataRole.UserRole)
        card = self.cards.get(key)
        if card is not None:
            on = item.checkState(0) == Qt.CheckState.Checked
            if card.check.isChecked() != on:
                card.check.blockSignals(True)
                card.check.setChecked(on)
                card.check.blockSignals(False)
        self.pick()

    def _on_card_toggled(self, key, on):
        for it in self.rows():
            if it.data(0, Qt.ItemDataRole.UserRole) == key:
                want = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
                if it.checkState(0) != want:
                    self.tree.blockSignals(True)
                    it.setCheckState(0, want)
                    self.tree.blockSignals(False)
                break
        self.pick()

    def _select_key(self, key):
        for it in self.rows():
            if it.data(0, Qt.ItemDataRole.UserRole) == key:
                self.tree.setCurrentItem(it)
                break
        for k, card in self.cards.items():
            card.set_selected(k == key)

    def current(self):
        it = self.tree.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it else None

    def rows(self):
        for g in range(self.tree.topLevelItemCount()):
            grp = self.tree.topLevelItem(g)
            for i in range(grp.childCount()):
                yield grp.child(i)

    def ticked(self):
        return [it.data(0, Qt.ItemDataRole.UserRole) for it in self.rows() if it.checkState(0) == Qt.CheckState.Checked]

    def select(self, ids):
        """Tick exactly these bundles / components (from `--select` or a second start); unknown ids are left
        out with a note. Only ticks: nothing installs until Install is pressed."""
        self.pending = list(ids)
        if self.data is not None:
            self.fill(self.data, self.states, self.inst)

    def shown(self):
        from nfua_install import extras
        self.status_text = "Reading..."

        def read():
            data = extras.load()
            inst = aptread.installed()
            return data, {c["id"]: extras.state(c, inst) for c in data["components"]}, inst
        self.app.task(read, lambda r: self.fill(*r))

    def fill(self, data, states, inst):
        self.data, self.states, self.inst = data, states, inst
        keep = self.current()
        known = [b["id"] for b in data.get("bundles", [])] + [c["id"] for c in data["components"]]
        if self.pending is not None:
            want, unknown = [i for i in self.pending if i in known], []
            for i in self.pending:
                if i not in known and i not in unknown:
                    unknown.append(i)
            self.pending = None
            notes = []
            if want:
                names_ = {x["id"]: x["name"] for x in data.get("bundles", []) + data["components"]}
                notes.append("Ticked for you: %s. Nothing is installed until you press Install." %
                             ", ".join(names_[i] for i in dict.fromkeys(want)))
                keep = want[0]
            if unknown:
                notes.append("Not known here, left out: %s." % ", ".join(unknown))
            self.note.setText("\n".join(notes))
            self.note.setVisible(bool(notes))
        else:
            want = self.ticked()
        self.tree.blockSignals(True)
        self.tree.clear()
        self._clear_cards()
        gb = QTreeWidgetItem(["Bundles", ""])
        gc = QTreeWidgetItem(["Components", ""])
        for g in (gb, gc):
            g.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.tree.addTopLevelItem(g)
        if data.get("bundles"):
            hdr = QLabel("Bundles")
            hdr.setObjectName("catSection")
            self.cards_layout.addWidget(hdr)
        for b in data.get("bundles", []):
            st_text = self.bundle_state(b)
            ic = self.app.icons.icon("install.extras", 24)
            it = QTreeWidgetItem([b["name"], st_text])
            it.setData(0, Qt.ItemDataRole.UserRole, b["id"])
            it.setIcon(0, ic)
            it.setCheckState(0, Qt.CheckState.Checked if b["id"] in want else Qt.CheckState.Unchecked)
            gb.addChild(it)
            card = ExtraCard(b["id"], b["name"], b.get("about", ""), st_text, ic, checked=(b["id"] in want))
            card.selected_key.connect(self._select_key)
            card.toggled_key.connect(self._on_card_toggled)
            self.cards[b["id"]] = card
            self.cards_layout.addWidget(card)
        if data["components"]:
            hdr = QLabel("Components")
            hdr.setObjectName("catSection")
            self.cards_layout.addWidget(hdr)
        for c in data["components"]:
            st_text = states[c["id"]][0]
            ic = self.app.icons.icon("install.package", 24)
            it = QTreeWidgetItem([c["name"], st_text])
            it.setData(0, Qt.ItemDataRole.UserRole, c["id"])
            it.setIcon(0, ic)
            it.setCheckState(0, Qt.CheckState.Checked if c["id"] in want else Qt.CheckState.Unchecked)
            gc.addChild(it)
            card = ExtraCard(c["id"], c["name"], c.get("about", ""), st_text, ic, checked=(c["id"] in want))
            card.selected_key.connect(self._select_key)
            card.toggled_key.connect(self._on_card_toggled)
            self.cards[c["id"]] = card
            self.cards_layout.addWidget(card)
        self.cards_layout.addStretch(1)
        for g in (gb, gc):
            g.setExpanded(True)
        self.tree.resizeColumnToContents(1)
        for g in (gb, gc):
            for i in range(g.childCount()):
                if g.child(i).data(0, Qt.ItemDataRole.UserRole) == keep:
                    self.tree.setCurrentItem(g.child(i))
        if self.tree.currentItem() is None and gb.childCount():
            self.tree.setCurrentItem(gb.child(0))
        elif self.tree.currentItem() is None and gc.childCount():
            self.tree.setCurrentItem(gc.child(0))
        self.tree.blockSignals(False)
        self.pick()

    def bundle_state(self, b):
        sts = [self.states.get(p, ("installed", ""))[0] if not p.startswith("apt:") else
               ("installed" if p[4:] in self.inst else "not installed") for p in b["parts"]]
        if all(x == "installed" for x in sts):
            return "installed"
        return "partly" if any(x == "installed" for x in sts) else "not installed"

    def pick(self):
        cid = self.current()
        for k, card in self.cards.items():
            card.set_selected(k == cid)
        ticked = self.ticked()
        self.b_install.setText("&Install ticked (%s)" % fmt.num(len(ticked)) if ticked else "&Install")
        self.b_install.setEnabled(False)
        self.b_remove.setEnabled(False)
        if self.data and ticked:
            self.d_name.setText(", ".join(it.text(0) for it in self.rows()
                                          if it.checkState(0) == Qt.CheckState.Checked))
            self.d_about.setText("Install installs everything ticked, in one go.")
            self.d_guide.setText("")
        elif not cid or not self.data:
            for w in (self.d_name, self.d_about, self.d_plan, self.d_guide):
                w.setText("")
            return
        from nfua_install import extras
        b = next((x for x in self.data.get("bundles", []) if x["id"] == cid), None) if cid else None
        c = extras.components(self.data).get(cid) if cid else None
        if not ticked:
            item = b or c
            self.d_name.setText(item["name"])
            self.d_about.setText(item.get("about", ""))
            self.d_guide.setText("\n".join("%d. %s" % (i + 1, g) for i, g in enumerate(b.get("guide", [])))
                                 if b else "")
        p = extras.plan(ticked or [cid], self.inst, self.data)
        lines = []
        if p["apt"]:
            lines.append("Packages to install (password): %s" % ", ".join(p["apt"]))
        for s_ in p["steps"]:
            lines.append("Then, as you: %s" % " ".join(os.path.basename(a) if i == 0 else a
                                                      for i, a in enumerate(s_["argv"])))
        for u in p["unavailable"]:
            lines.append("Not available: %s" % u)
        if p["already"]:
            lines.append("Already here: %s" % ", ".join(p["already"]))
        if not (p["apt"] or p["steps"]) and not p["unavailable"]:
            lines.append("Everything is installed.")
        undo = extras.undo_steps(cid, self.data, self.inst) if c else []
        if c and self.states.get(cid, ("",))[0] in ("installed", "partly") and not undo:
            pkg_steps = [s["package"] for s in c["steps"] if s.get("package") and s["package"] in self.inst]
            if pkg_steps:
                lines.append("Installed as a package (%s); remove it under Apps if you want." % ", ".join(pkg_steps))
        self.d_plan.setText("\n".join(lines))
        self.b_install.setEnabled(bool(p["apt"] or p["steps"]))
        self.b_remove.setEnabled(bool(c) and self.states.get(cid, ("",))[0] in ("installed", "partly")
                                 and bool(undo))


class HistoryPage(Page):
    def __init__(self, app, embedded=False):
        super().__init__(app, "History", "Changes made with App Installer on this PC.")
        if embedded:
            self.v.setContentsMargins(12, 10, 12, 10)
            self.title.setObjectName("name")
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Date", "What", "Result", "Packages"])
        self.tree.setRootIsDecorated(False)
        self.tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        if embedded:
            self.tree.setMinimumHeight(130)
        self.v.addWidget(self.tree, 1)

    def shown(self):
        self.tree.clear()
        for r in reversed(history.read()):
            res = "cancelled" if r.get("cancelled") else ("done" if r.get("ok") else "failed")
            it = QTreeWidgetItem([fmt.datetime(r["t"]), names.OPS.get(r["op"], EXTRA_OPS.get(r["op"], r["op"])).split(" (")[0], res,
                                  " ".join(r.get("packages", []))])
            self.tree.addTopLevelItem(it)
        for c in (0, 1, 2):
            self.tree.resizeColumnToContents(c)


class DebPage(Page):
    """A package file opened from the file manager (or `nfua-install FILE.deb`)."""

    def __init__(self, app):
        super().__init__(app, "Package file", "")
        head = QHBoxLayout()
        head.addWidget(app.icons.label("install.file", 32))
        self.name = label("", "name", wrap=False)
        head.addWidget(self.name, 1)
        self.v.addLayout(head)
        self.facts = label("")
        self.v.addWidget(self.facts)
        self.desc = label("")
        self.desc.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.v.addWidget(self.desc, 1)
        self.trust = label("Install package files only from people you trust: a package runs its own set-up "
                           "steps with full rights over this PC.", "warn")
        self.v.addWidget(self.trust)
        self.b_install = button("&Install", default=True)
        self.b_install.setIcon(app.icons.icon("install.shield"))
        self.b_install.clicked.connect(lambda: app.install_deb(self.info))
        self.v.addLayout(strip(self.b_install))
        self.info = None

    def show_file(self, path):
        self.info = None
        self.name.setText(os.path.basename(path))
        self.facts.setText("Reading the file...")
        self.desc.setText("")
        self.b_install.setEnabled(False)
        self.app.task(lambda: self.read(path), self.fill)

    @staticmethod
    def read(path):
        info = debfile.inspect(path)
        f = info["fields"]
        if f.get("Package"):
            info["installed"] = (aptread.installed().get(f["Package"]) or {}).get("version")
        return info

    def fill(self, info):
        self.info = info
        f = info["fields"]
        if info["problems"]:
            self.facts.setText("\n".join(info["problems"]))
            return
        self.name.setText("%s %s" % (f["Package"], f["Version"]))
        facts = [info.get("summary", ""), "File: %s (%s)" % (info["path"], fmt.size(info["size"])),
                 "Made by: %s" % f.get("Maintainer", "?"), "For: %s" % f.get("Architecture", "?")]
        if info.get("installed"):
            facts.append("Installed now: %s" % info["installed"])
        facts.append("SHA-256: %s" % info["sha256"])
        self.facts.setText("\n".join(x for x in facts if x))
        self.desc.setText(info.get("description", ""))
        self.b_install.setEnabled(True)


EXTRA_OPS = {"extras": "Components & Extras", "flatpak": "Flatpak", "appimage": "Install an AppImage", "appimage-remove": "Remove an AppImage",
             "appimage-update": "Update an AppImage", "undo": "Undo an update", "clean": "Remove old files",
             "language-add": "Add a language", "language-remove": "Remove a language",
             "reinstall": "Install again", "webapp-pin": "Pin a web app", "webapp-unpin": "Unpin a web app",
             "program-download": "Download a program", "ge-proton": "Install GE-Proton"}
SANDBOX_WORDS = ("AppImages run without a sandbox, with all of your rights: install only AppImages from people you "
                 "trust. No password is needed; nothing outside your home folder changes.")


class AppImagePage(Page):
    """An AppImage opened from the file manager (or `nfua-install FILE.AppImage`). Never run to be read."""

    def __init__(self, app):
        super().__init__(app, "AppImage", "")
        head = QHBoxLayout()
        self.icon = QLabel()
        self.icon.setFixedSize(48, 48)
        head.addWidget(self.icon)
        self.name = label("", "name", wrap=False)
        head.addWidget(self.name, 1)
        self.v.addLayout(head)
        self.facts = label("")
        self.v.addWidget(self.facts)
        self.v.addStretch(1)
        self.trust = label(SANDBOX_WORDS, "warn")
        self.v.addWidget(self.trust)
        self.b_install = button("&Install", default=True)
        self.b_install.clicked.connect(lambda: app.install_appimage(self.info))
        self.v.addLayout(strip(self.b_install))
        self.info = None

    def show_file(self, path):
        self.trust.setText(SANDBOX_WORDS)
        appimage.cleanup(self.info)
        self.info = None
        self.icon.clear()
        self.name.setText(os.path.basename(path))
        self.facts.setText("Reading the file...")
        self.b_install.setEnabled(False)
        self.app.task(lambda: appimage.inspect(path), self.fill)

    def fill(self, info):
        self.info = info
        if info["problems"]:
            self.facts.setText("\n".join(info["problems"]))
            return
        if info.get("icon"):
            from PyQt6.QtGui import QPixmap
            pm = QPixmap(info["icon"])
            if not pm.isNull():
                self.icon.setPixmap(pm.scaled(48, 48, Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))
        self.name.setText(info["name"] + (" " + info["version"] if info.get("version") else ""))
        same = appimage.find(info["path"])
        facts = [info.get("comment", ""), "File: %s (%s)" % (info["path"], fmt.size(info["size"])),
                 "Installs into: %s, with an entry in the menu" % appimage.folder(),
                 "Updates: %s" % ("from an address its publisher put inside the AppImage (%s), only when you "
                                  "click Check for update" % info["update"].split("|")[0]
                                  if info.get("update") else "this AppImage does not say where updates come from"),
                 "SHA-256: %s" % info["sha256"]]
        facts += info.get("problems_soft", [])
        if "|http://" in info.get("update", ""):
            self.trust.setText(SANDBOX_WORDS + " Its update address is plain http (not encrypted): an update "
                                               "could be changed on the way.")
        self.facts.setText("\n".join(x for x in facts if x))
        self.b_install.setText("Already installed" if same else "&Install")
        self.b_install.setEnabled(not same)


class AppImagesPage(Page):
    """The AppImages installed with App Installer: Check for an update, Remove (to the Recycle Bin)."""

    def __init__(self, app, embedded=False):
        super().__init__(app, "AppImages", "Programs in one file. App Installer keeps them in %s with a menu "
                                           "entry each. " % appimage.folder() + SANDBOX_WORDS.split(":")[0] + ".")
        if embedded:
            self.v.setContentsMargins(12, 10, 12, 10)
            self.v.setSpacing(6)
            self.title.setObjectName("name")
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Name", "Version", "File", "Updates"])
        self.tree.setRootIsDecorated(False)
        if embedded:
            self.tree.setMinimumHeight(110)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tree.currentItemChanged.connect(lambda *_: self.pick())
        self.v.addWidget(self.tree, 1)
        self.status = label("", "dim")
        self.v.addWidget(self.status)
        self.b_add = button("&Add an AppImage...")
        self.b_add.clicked.connect(app.add_appimage)
        self.b_update = button("Check for &update")
        self.b_update.clicked.connect(lambda: app.update_appimage(self.current()))
        self.b_remove = button("&Remove")
        self.b_remove.clicked.connect(lambda: app.remove_appimage(self.current()))
        self.v.addLayout(strip(self.b_update, self.b_remove, left=(self.b_add,)))

    def current(self):
        it = self.tree.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it else None

    def pick(self):
        row = next((r for r in self.rows if r["id"] == self.current()), None) if hasattr(self, "rows") else None
        self.b_update.setEnabled(bool(row and row.get("update") and row["present"]))
        self.b_remove.setEnabled(bool(row))

    def shown(self):
        self.rows = appimage.installed()
        self.tree.clear()
        for r in self.rows:
            it = QTreeWidgetItem([r["name"], r.get("version") or "", r["file"] + ("" if r["present"] else " (missing)"),
                                  r["update"].split("|")[0] if r.get("update") else "not offered"])
            it.setData(0, Qt.ItemDataRole.UserRole, r["id"])
            if r.get("icon") and os.path.isfile(r["icon"]):
                it.setIcon(0, QIcon(r["icon"]))
            self.tree.addTopLevelItem(it)
        for c in (0, 1, 3):
            self.tree.resizeColumnToContents(c)
        n = len(self.rows)
        self.status.setText("%s AppImage%s installed with App Installer." % (fmt.num(n), "" if n == 1 else "s")
                            if n else "No AppImages installed with App Installer yet. Double-click an AppImage "
                                      "file or use Add an AppImage.")
        self.pick()


class SourcesHistoryPage(Page):
    """Consolidated Sources & History tab: Flatpak (Flathub), AppImages, and History at the bottom."""

    def __init__(self, app):
        super().__init__(app, "Sources & History",
                         "Manage additional package sources (Flatpak and AppImages) and review recent changes.")
        self.scroll = QScrollArea()
        self.scroll.setObjectName("sourcesScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body = QWidget()
        self.body.setObjectName("sourcesContainer")
        bv = QVBoxLayout(self.body)
        bv.setContentsMargins(0, 0, 4, 4)
        bv.setSpacing(12)

        self.flatpak = FlatpakPage(app, embedded=True)
        self.appimages = AppImagesPage(app, embedded=True)
        self.history = HistoryPage(app, embedded=True)
        self.sections = {"flatpak": self.flatpak, "appimages": self.appimages, "history": self.history}

        for sec in (self.flatpak, self.appimages, self.history):
            card = QFrame()
            card.setObjectName("sourceCard")
            cv = QVBoxLayout(card)
            cv.setContentsMargins(0, 0, 0, 0)
            cv.addWidget(sec)
            bv.addWidget(card)
        bv.addStretch(1)
        self.scroll.setWidget(self.body)
        self.v.addWidget(self.scroll, 1)

    def shown(self):
        for sec in (self.flatpak, self.appimages, self.history):
            sec.shown()

    def focus_section(self, key):
        w = self.sections.get(key)
        if w is not None:
            self.scroll.ensureWidgetVisible(w)


# --------------------------------------------------------------------------- the window
class MainWindow(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("main")
        self.setWindowTitle(NAME)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.side = QListWidget()
        self.side.setObjectName("side")
        self.side.setFixedWidth(210)
        self.side.setIconSize(QSize(20, 20))
        self.stack = QStackedWidget()
        sources = SourcesHistoryPage(app)
        self.pages = {"browse": BrowsePage(app), "updates": UpdatesPage(app),
                      "extras": ExtrasPage(app), "sources": sources,
                      "deb": DebPage(app), "appimage": AppImagePage(app)}
        for key, text, slot in PAGES:
            it = QListWidgetItem(app.icons.icon(slot, 20), text.replace("&&", "&"))
            it.setData(Qt.ItemDataRole.UserRole, key)
            self.side.addItem(it)
            self.stack.addWidget(self.pages[key])
        self.stack.addWidget(self.pages["deb"])
        self.stack.addWidget(self.pages["appimage"])
        self.side.setCurrentRow(0)
        self.side.currentItemChanged.connect(lambda cur, _p: cur and self.show_page(cur.data(Qt.ItemDataRole.UserRole)))
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.side)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        self.banner = label("", "banner")
        self.banner.setVisible(False)
        right.addWidget(self.banner)
        self.post_banner = QFrame()
        self.post_banner.setObjectName("postBanner")
        pbh = QHBoxLayout(self.post_banner)
        pbh.setContentsMargins(10, 6, 10, 6)
        pbh.setSpacing(8)
        self.post_banner_text = label("", wrap=True)
        self.post_banner_open = button("&Open")
        self.post_banner_shortcut = button("Add &Desktop shortcut")
        self.post_banner_close = button("Dismiss")
        self.post_banner_close.clicked.connect(lambda: self.post_banner.setVisible(False))
        pbh.addWidget(self.post_banner_text, 1)
        pbh.addWidget(self.post_banner_open)
        pbh.addWidget(self.post_banner_shortcut)
        pbh.addWidget(self.post_banner_close)
        self.post_banner.setVisible(False)
        right.addWidget(self.post_banner)
        right.addWidget(self.stack, 1)
        h.addLayout(right, 1)
        w, h_ = 1000, 640
        scr = QApplication.primaryScreen()
        if scr is not None:
            avail = scr.availableGeometry()
            if avail.isValid() and (avail.width() > 400 or avail.height() > 400):
                w = min(w, avail.width())
                h_ = min(h_, avail.height())
        self.resize(w, h_)
        self._closed = False

    def closeEvent(self, ev):
        self._closed = True
        br = self.pages.get("browse")
        if br is not None:
            br.load_no = getattr(br, "load_no", 0) + 1
        super().closeEvent(ev)

    def show_page(self, key):
        sub_source = key if key in ("flatpak", "appimages", "history") else None
        is_gaming = (key == "gaming")
        if key in ("apps", "gaming"):
            key = "browse"
        elif sub_source:
            key = "sources"
        page = self.pages[key]
        was_loaded = getattr(page, "loaded", False)
        if is_gaming:
            page.set_category("gaming", clear_search=True, reload=False)
        self.stack.setCurrentWidget(page)
        for i in range(self.side.count()):
            it = self.side.item(i)
            if it.data(Qt.ItemDataRole.UserRole) == key:
                if self.side.currentItem() is not it:
                    self.side.setCurrentItem(it)
                it.setSelected(True)
        if key in ("deb", "appimage"):
            self.side.clearSelection()
        page.shown()
        if is_gaming and was_loaded:
            page.set_category("gaming", clear_search=True, reload=True)
        if sub_source:
            page.focus_section(sub_source)

    def show_post_banner(self, app_info, on_open, on_shortcut):
        title = applaunch.clean_title(app_info.get("title") or "App") or "App"
        self.post_banner_text.setText("%s is installed and ready." % title)
        can_open = bool(app_info.get("exec") or app_info.get("flatpak_id") or app_info.get("desktop"))
        self.post_banner_open.setText("Open %s" % title)
        self.post_banner_open.setVisible(can_open)
        try:
            self.post_banner_open.clicked.disconnect()
        except TypeError:
            pass
        self.post_banner_open.clicked.connect(on_open)
        exists = os.path.exists(applaunch.shortcut_path(app_info))
        self.post_banner_shortcut.setText("Shortcut added \u2713" if exists else "Add &Desktop shortcut")
        self.post_banner_shortcut.setEnabled(not exists)
        try:
            self.post_banner_shortcut.clicked.disconnect()
        except TypeError:
            pass
        self.post_banner_shortcut.clicked.connect(on_shortcut)
        self.post_banner.setVisible(True)

    def page(self):
        for k, p in self.pages.items():
            if self.stack.currentWidget() is p:
                return k
        return None


class App:
    """Everything the window does. `confirm(dialog) -> bool` and `say` are replaced in tests."""

    def __init__(self, qapp, confirm=None):
        self.qapp = qapp
        self.icons = Icons()
        self.threads = []
        self.messages = []
        self.jobs = []
        self.last_job = None
        self.last_box = None
        self.confirm = confirm or (lambda dlg: dlg.exec() == QDialog.DialogCode.Accepted)
        self.win = MainWindow(self)
        self.helper = None
        self.task(client.installed, self.helper_known)
        from nfua_install import makerauto                # the makers' check timer follows automatic updates
        self.task(makerauto.sync, lambda _r: None, lambda _t: None)

    # ---------------------------------------------------------------- small things
    def task(self, fn, then, failed=None):
        th = Task(fn)

        def done(r):
            try:
                then(r)
            except RuntimeError as e:                     # its page was closed meanwhile (the window quitting)
                if "has been deleted" not in str(e):
                    raise
        def fail(text):
            try:
                if failed is None and getattr(self.win, "_closed", False):
                    return
                (failed or (lambda t: self.say("Something went wrong: %s" % t)))(text)
            except RuntimeError as e:                     # the window went away meanwhile: nobody to tell
                if "has been deleted" not in str(e):
                    raise
        th.done.connect(done)
        th.failed.connect(fail)
        th.finished.connect(lambda: self.threads.remove(th) if th in self.threads else None)
        self.threads.append(th)
        th.start()
        return th

    def helper_known(self, ok):
        self.helper = bool(ok)
        ro = gate.refusal()
        if ro:
            self.win.banner.setText("Read-only: started from an automation session. You can look and check what would "
                                    "change; installing, removing and updating are switched off here.")
        elif not ok:
            self.win.banner.setText(client.WORDS["NotInstalled"])
        self.win.banner.setVisible(bool(ro) or not ok)

    def say(self, text):
        self.messages.append(text)
        box = QDialog(self.win)
        box.setWindowTitle(NAME)
        v = QVBoxLayout(box)
        v.setContentsMargins(16, 14, 16, 12)
        v.addWidget(label(text))
        ok = button("OK", True)
        ok.clicked.connect(box.accept)
        v.addLayout(strip(ok))
        self.last_box = box
        if no_modal():
            box.show()
        else:
            box.exec()

    def may_change(self):
        why = gate.refusal()
        if why:
            self.say(why)
            return False
        if self.helper is False and not client.installed():
            self.say(client.WORDS["NotInstalled"])
            return False
        return True

    # ---------------------------------------------------------------- updates
    def load_updates(self):
        page = self.win.pages["updates"]
        page.set_busy("Reading the package lists...")
        self.task(aptread.updates, page.fill)
        self.load_engine()
        self.load_makers()
        self.load_geproton()

    def _fill_geproton_pages(self, st):
        up = self.win.pages.get("updates")
        if up is not None and hasattr(up, "fill_geproton"):
            up.fill_geproton(st)
        br = self.win.pages.get("browse")
        if br is not None:
            br.ge_state = st

    def load_geproton(self):
        """Local-only GE-Proton status (no network)."""
        self.task(geproton.status, self._fill_geproton_pages, lambda _t: None)

    def check_geproton(self, notify_error=False):
        """Query GitHub releases for GE-Proton updates (user-triggered, refused in automation sessions)."""
        if gate.refusal():
            if notify_error:
                self.say(gate.WORDS)
            return
        up = self.win.pages.get("updates")
        if up is not None:
            up.ge_info.setText("Checking GitHub for GE-Proton updates...")

        def fail(text):
            self.load_geproton()
            if notify_error:
                self.say("Could not check GE-Proton releases: %s" % text)
        self.task(geproton.check_updates, self._fill_geproton_pages, fail)

    def install_geproton(self, release=None):
        """Fetch release info if needed, confirm with the user, verify SHA-512, and extract GE-Proton
        into compatibilitytools.d while keeping older GE-Proton builds intact."""
        why = gate.refusal()
        if why:
            return self.say(why)
        up = self.win.pages.get("updates")
        br = self.win.pages.get("browse")
        if up is not None:
            up.ge_info.setText("Checking latest GE-Proton release...")

        def prepared(data):
            rel, cur_st = data
            dest = cur_st["compat_dir"]
            existing = [b["tag"] for b in cur_st.get("installed") or []]
            lines = [
                "Release: %s (from GloriousEggroll/proton-ge-custom on GitHub)" % rel["tag"],
                "Archive: %s%s" % (rel["tarball_name"],
                                   " (%s)" % fmt.size(rel["tarball_size"]) if rel.get("tarball_size") else ""),
                "Target folder: %s" % dest,
                "Verification: SHA-512 checksum (.sha512sum) is checked before extraction.",
            ]
            if existing:
                lines.append("Existing builds kept intact: %s" % ", ".join(existing))
            if not self.ask_yes("Install %s" % rel["tag"], "\n".join(lines)):
                self._fill_geproton_pages(cur_st)
                return

            def work(on_line):
                try:
                    res = geproton.install(release=rel, on_progress=on_line)
                    return {"ok": True, "rc": 0, "geproton": res}
                except geproton.Problem as e:
                    return {"ok": False, "rc": 1, "error": str(e)}

            def after_install():
                self.load_geproton()
                if br is not None and br.loaded:
                    br.refresh()
            self.run_local("Installing %s" % rel["tag"], "ge-proton", [rel["tag"]], work, after_install)

        def fetch_prep():
            rel = release or geproton.latest_release()
            return rel, geproton.status()

        def fail(text):
            self.load_geproton()
            self.say("GE-Proton could not be prepared: %s" % text)
        self.task(fetch_prep, prepared, fail)

    def load_makers(self):
        """What the last Check found for programs that came as their maker's package (no network)."""
        from nfua_install import programs
        self.task(programs.saved_updates, self.win.pages["updates"].fill_makers, lambda _t: None)

    def check_makers(self):
        """Part of Check for updates (the user's click): ask each maker for its current version (no download)."""
        from nfua_install import programs
        if gate.refusal():
            return
        page = self.win.pages["updates"]
        page.maker_note.setText("Asking the makers of your programs for their current versions...")
        page.maker_note.setVisible(True)
        self.task(programs.check_updates, page.fill_makers,
                  lambda text: (page.maker_note.setText("Could not ask the makers: %s" % text),
                                page.maker_note.setVisible(True)))

    def load_engine(self):
        def read():
            from nfua_install import autoconf, sets, updates
            return {"auto": autoconf.state(), "sets": sets.summary(), "helper": updates.helper_state(),
                    "hooks_pending": sets.hooks_pending()}
        self.task(read, self.win.pages["updates"].fill_engine)

    def pending_hooks(self, ids):
        """An automatic update installed packages while the window was closed: run the after-change checks once."""
        if getattr(self, "hooks_ran_for", None) == ids or gate.refusal():
            return
        self.hooks_ran_for = ids
        self.run_cli(["hooks"], "Running the after-update checks", after=self.load_engine)

    # ---------------------------------------------------------------- the engine's changes (--updates)
    def run_cli(self, args, title, after=None, then=None):
        """A change through `nfua-install --updates ARGS --json-progress` in the usual progress window."""
        dlg = JobDialog(self.win, title)
        th = CliThread(args)
        th.progress.connect(dlg.set_phase)
        th.output.connect(dlg.add_line)
        dlg.stop.clicked.connect(lambda: dlg.step.setText("Stopping..." if th.cancel() else
                                                          "It is too late to stop safely."))
        job = {"args": list(args), "dialog": dlg, "thread": th, "result": None, "rc": None, "hooks": None}
        self.jobs.append(job)
        self.last_job = job

        def done(last, rc):
            job["result"], job["rc"] = last, rc
            job["hooks"] = last.get("hooks")
            if rc == 0:
                dlg.end(True, last.get("message") or "Done.")
            else:
                dlg.end(False, last.get("message") or "It did not finish (code %s)." % rc)
            if last.get("fix_patches"):
                dlg.after.setVisible(True)
                dlg.after.setText("A package update replaced files with local patches. Fix patches puts them back.")
                dlg.fix.setVisible(True)
                dlg.fix.clicked.connect(lambda: self.fix_patches(job))
            if after:
                after()
            if then and rc == 0:
                then()
        th.done.connect(done)
        self.threads.append(th)
        th.start()
        if no_modal():
            dlg.show()
        else:
            dlg.exec()
        return job

    def _cli_read(self, args):
        """Run the engine read-only and return its JSON (an object, or the last progress line)."""
        r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--updates"] + list(args),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL,
                           timeout=600)
        text = r.stdout.strip()
        try:
            return json.loads(text)
        except ValueError:
            lines = [l for l in text.splitlines() if l.startswith("{")]
            return json.loads(lines[-1]) if lines else {"phase": "error", "message": r.stderr[-300:]}

    def auto_settings(self):
        if not self.may_change():
            return
        e = self.win.pages["updates"].engine or {}
        dlg = AutoDialog(self.win, self.icons, e.get("auto") or {})
        self.auto_dialog = dlg
        if not self.confirm(dlg):
            return
        st = dlg.settings()
        self.run_cli(["auto", "set"] + ["%s=%s" % (k, str(v).lower() if isinstance(v, bool) else v)
                                         for k, v in st.items()], OP_WORDS["auto"], after=self.load_engine)

    def undo_set(self, sid):
        if not sid or not self.may_change():
            return

        def plan():
            return self._cli_read(["undo", sid, "--plan", "--json-progress"])

        def got(last):
            if last.get("phase") != "done":
                return self.say("This update cannot be undone: %s" % last.get("message", ""))
            summ = last["plan"]
            dlg = ConfirmDialog(self.win, self.icons, plan_for_dialog(summ), "Undo this update")
            self.confirmation = dlg
            if not self.confirm(dlg):
                return
            acc = dlg.accept_list()
            args = ["undo", sid]
            if acc["downgrade"]:
                args += ["--accept-downgrade", ",".join(acc["downgrade"])]
            if acc["remove"]:
                args += ["--accept-remove", ",".join(acc["remove"])]
            self.run_cli(args, OP_WORDS["undo"], after=self.after_change)
        self.task(plan, got)

    def remove_old(self):
        if not self.may_change():
            return

        def got(plan):
            if not plan.get("items"):
                return self.say("There is nothing old to remove.")
            dlg = CleanDialog(self.win, self.icons, plan)
            self.clean_dialog = dlg
            if not self.confirm(dlg):
                return
            args = ["clean"] + dlg.kinds()
            ar = dlg.autoremove_list()
            if ar:
                args += ["--accept-remove", ",".join(ar)]
            self.run_cli(args, OP_WORDS["clean"], after=self.after_change)
        self.task(lambda: self._cli_read(["clean", "--plan", "--json"]), got)

    def check_updates(self):
        if not self.may_change():
            return
        self.run_job({"op": "refresh", "packages": [], "accept": {"remove": [], "downgrade": []}},
                     OP_WORDS["refresh"], after=lambda *a: (self.load_updates(), self.check_makers(), self.check_geproton()),
                     hooks_after=False)

    def update(self, pkgs, full=False):
        if full:
            return self.change("full-upgrade", [])
        if pkgs is None:
            return self.change("update-all", [])
        if pkgs:
            return self.change("update", pkgs)

    def autoremove(self):
        self.change("autoremove", [])

    # ---------------------------------------------------------------- changes
    def _refresh_then(self, then):
        """Refresh empty/stale package catalog once via the root helper, then resume `then`."""
        req = {"op": "refresh", "packages": [], "accept": {"remove": [], "downgrade": []}}
        self.run_job(req, "Refreshing package catalog", hooks_after=False, then=then, auto_close=True)

    def change(self, op, pkgs, deb=None, sha=None, then=None, did_update_once=False):
        """Simulate -> confirm (red removals / downgrades) -> helper job -> hooks; then() after a job that ended
        well (Components & Extras go on with their user-space steps)."""
        if not self.may_change():
            return
        req = {"op": op, "packages": list(pkgs), "accept": {"remove": [], "downgrade": []},
               "token": client.new_token()}
        if op == "deb":
            req["deb"], req["sha256"] = deb, sha
        try:
            req = names.check_request(req)
        except names.Invalid as e:
            return self.say("This cannot be done: %s." % e)

        def plan_it():
            if not did_update_once and op not in ("refresh", "remove", "purge", "autoremove", "deb") and aptread.lists_empty():
                return {"ok": False, "needs_refresh": True, "errors": []}, (0, 0)
            plan = aptplan.simulate(req, deb_path=req.get("deb"))
            deb_pkg = debfile.fields(req["deb"]).get("Package") if op == "deb" and req.get("deb") else None
            need_i386 = op in ("install", "deb") and names.needs_i386(req, deb_pkg) and not aptplan.i386_enabled()
            if need_i386 and not plan["ok"]:
                # On a fresh system without i386 enabled yet, client apt-get -s fails on i386 deps
                # (e.g. steam-installer -> steam-libs-i386) until root enables i386 + apt-get update.
                show_pkgs = [deb_pkg] if deb_pkg else list(req["packages"])
                plan = {
                    "ok": True, "needs_i386": True,
                    "install": [{"name": p, "version": "after 32-bit setup", "origin": "apt"}
                                for p in show_pkgs],
                    "upgrade": [], "remove": [], "downgrade": [], "reinstall": [],
                    "kept_back": [], "phased": [], "errors": [],
                }
                return plan, (0, 0)
            if (not plan["ok"] and not did_update_once and op not in ("refresh", "remove", "purge", "autoremove")
                    and aptplan.has_missing_candidate(plan)):
                return {"ok": False, "needs_refresh": True, "errors": plan.get("errors", [])}, (0, 0)
            if plan["ok"] and need_i386:
                plan = dict(plan, needs_i386=True)
            sizes = aptread.download_size(plan) if plan["ok"] else (0, 0)
            return plan, sizes
        self.task(plan_it, lambda r: self.planned(req, *r, then=then, did_update_once=did_update_once))

    def planned(self, req, plan, sizes, then=None, entry=None, did_update_once=False):
        if plan.get("needs_refresh") and not did_update_once:
            return self._refresh_then(lambda: self.change(
                req["op"], req.get("packages") or [], deb=req.get("deb"), sha=req.get("sha256"),
                then=then, did_update_once=True))
        self.last_plan = plan
        if not plan["ok"]:
            return self.say("apt cannot do this:\n%s" % "\n".join(plan["errors"][:6]))
        if not (plan["install"] or plan["upgrade"] or plan["remove"] or plan["downgrade"] or plan["reinstall"]):
            if then:
                return then()
            return self.say("Nothing to do: everything asked for is already in place.")
        hit = names.critical(aptplan.names(plan["remove"]))
        if hit:
            return self.say("This would remove %s, which the running desktop needs; it is not offered." %
                            ", ".join(hit))
        titles = {"autoremove": "Remove packages that are no longer needed", "remove": "Confirm removal",
                  "purge": "Confirm removal"}
        dlg = ConfirmDialog(self.win, self.icons, plan, titles.get(req["op"], "Confirm changes"), sizes,
                            autoremove=req["op"] == "autoremove")
        self.confirmation = dlg
        if not self.confirm(dlg):
            return
        req = dict(req)
        req["accept"] = dlg.accept_list()
        title = OP_WORDS.get(req["op"], "Working")
        self.run_job(req, title, after=self.after_change, then=then, entry=entry)

    # ---------------------------------------------------------------- curated entries (e.g. Classic web fonts)
    def _entry_req(self, e, op, components=None):
        req = {"op": op, "packages": [e["package"]], "accept": {"remove": [], "downgrade": []},
               "token": client.new_token()}
        if client.at_least(client.helper_version(), names.HELPER_FOR["debconf"]):
            if e.get("expect"):
                req["expect"] = dict(e["expect"])
            if components:
                req["components"] = list(components)
        return names.check_request(req)

    def install_entry(self, eid, did_update_once=False):
        """Install -> (the password) -> the package's own licence prompt -> done; the plan dialog only when
        something would be removed or downgraded, and a question first when an archive part must be turned on."""
        if not self.may_change():
            return
        from nfua_install import catalog
        e = catalog.entry(eid)
        if not e:
            return
        if not client.at_least(client.helper_version(), names.HELPER_FOR["debconf"]):
            # an older helper cannot show the package's licence or check its files: the install would end
            # "done" without what it is for (the licence declined by default), so it is not started
            return self.say(client.WORDS["Outdated"])

        def state():
            if not did_update_once and aptread.lists_empty():
                return {"needs_refresh": True}
            return catalog.entry_state(e)

        def go(st):
            if st.get("needs_refresh") and not did_update_once:
                return self._refresh_then(lambda: self.install_entry(eid, did_update_once=True))
            if st["installed"]:
                return self.say("%s is already installed." % e["title"])
            if not st["available"]:
                if st["component_on"] or not e.get("component"):
                    if not did_update_once:
                        return self._refresh_then(lambda: self.install_entry(eid, did_update_once=True))
                    return self.say("%s is not in the package lists. Check for updates first." % e["title"])
                if not client.at_least(client.helper_version(), names.HELPER_FOR["debconf"]):
                    return self.say(client.WORDS["Outdated"])
                if not self.ask_yes("Install %s" % e["title"], "To install %s, the “%s” part of the distribution's "
                                    "archive is turned on first (software that is not free; you can see it in the "
                                    "package sources), then the package lists are read again and %s is installed."
                                    % (e["title"], e["component"], e["package"])):
                    return
                req = self._entry_req(e, "install", [e["component"]])
                return self.run_job(req, "Installing %s" % e["title"], after=self.after_change,
                                    entry=e)
            req = self._entry_req(e, "install")

            def planned(plan):
                if not plan["ok"]:
                    if not did_update_once and aptplan.has_missing_candidate(plan):
                        return self._refresh_then(lambda: self.install_entry(eid, did_update_once=True))
                    return self.say("apt cannot do this:\n%s" % "\n".join(plan["errors"][:6]))
                if aptplan.red_lines(plan):              # something would go: the usual red confirmation
                    dlg = ConfirmDialog(self.win, self.icons, plan, "Confirm changes")
                    self.confirmation = dlg
                    if not self.confirm(dlg):
                        return
                    req["accept"] = dlg.accept_list()
                self.run_job(req, "Installing %s" % e["title"], after=self.after_change, entry=e)
            self.task(lambda: aptplan.simulate(req), planned)
        self.task(state, go)

    # ---------------------------------------------------------------- external links (R11 / R8)
    def open_external_url(self, url):
        """Open a trusted https:// URL in the user's browser (xdg-open matching alternatives.py, else Qt)."""
        if not isinstance(url, str) or not url.startswith("https://"):
            return None
        env = applaunch._child_env()
        xdg_open = shutil.which("xdg-open", path=env.get("PATH"))
        if xdg_open and applaunch.spawn_detached([xdg_open, url], env=env):
            return url
        QDesktopServices.openUrl(QUrl(url))
        return url

    # ---------------------------------------------------------------- well-known programs (catalog/programs.json)
    def program_page(self, pid):
        return self.win.pages["browse"]

    def install_program(self, pid, update=False):
        """Archive: the usual install. Flathub: the Flatpak install (permissions first). The maker's .deb: the
        size and checks first (asks before anything is downloaded), the download, then the package-file install
        (plan, red lines, password)."""
        from nfua_install import programs
        p = programs.entry(pid)
        if not p:
            return
        r = p["route"]
        if r["via"] == "flathub":
            return self.flatpak_install(r["id"])
        if r["via"] == "archive":
            return self.change("install", [r["package"]])
        page = self.program_page(pid)
        st = page.programs.get(pid) or {}
        if st.get("via_apt") and not update:              # the maker's update source is already set up here
            return self.change("install", [r["package"]])
        if not self.may_change():
            return
        if pid == "winboat" and not update:
            prereqs = winboat.check_prereqs(installed=page._inst_map)
            if not prereqs["kvm_ready"]:
                warn_lines = [
                    "Hardware virtualization (KVM / /dev/kvm) is not currently active on this PC.",
                    prereqs.get("guidance") or (
                        "Enable Intel VT-x or AMD SVM in your BIOS/UEFI settings so WinBoat can run its local VM."
                    ),
                    "",
                    "Continue installing WinBoat anyway?",
                ]
                if not self.ask_yes("WinBoat: KVM Virtualization Check", "\n".join(warn_lines),
                                    warn="WinBoat cannot boot a local VM until KVM is enabled in BIOS/UEFI."):
                    return
            if prereqs["docker_desktop_detected"] and not prereqs["container_ok"]:
                if not self.ask_yes(
                    "WinBoat: Native Container Engine Required",
                    "Docker Desktop was detected, which WinBoat does not support.\n\n"
                    "WinBoat needs native docker.io + docker-compose-v2 or podman. Continue?",
                    warn="Docker Desktop is not supported by WinBoat.",
                ):
                    return
            if prereqs["missing_apt"]:
                missing = list(prereqs["missing_apt"])
                lines = [
                    "WinBoat needs these system packages first:",
                    "  " + ", ".join(missing),
                    "",
                ]
                if prereqs.get("needs_relogin"):
                    lines.append("After installation, sign out and back in for container group permissions.")
                lines.append("Install these prerequisites now, then download and install WinBoat?")
                if not self.ask_yes("Install WinBoat Prerequisites", "\n".join(lines)):
                    return
                return self.change("install", missing,
                                   then=lambda: self._install_deb_program(pid, update=update))
        return self._install_deb_program(pid, update=update)

    def _install_deb_program(self, pid, update=False):
        from nfua_install import programs
        p = programs.entry(pid)
        if not p:
            return
        r = p["route"]
        page = self.program_page(pid)
        page.status.setText("Asking %s for the file's size..." % p["title"])

        def asked(info):
            page.status.setText("")
            lines = ["%s, from %s" % (p["title"], info["host"] or "the maker"), "Publisher: %s" % p["publisher"],
                     "Download: %s" % (fmt.size(info["size"]) if info["size"] else "size not given by the server"),
                     ("Signature: the maker signs its package; checked after the download against the key "
                      "fingerprint the maker publishes" if info.get("signature") else
                      "Checksum: %s" % ("published by the maker; checked after the download" if info["digest"] else
                                        "the maker publishes none; the file's package name is checked")),
                     r["source"], "",
                     "Download it now? After the download you see the usual plan and give your password."]
            if not self.ask_yes(("Update %s" if update else "Install %s") % p["title"], "\n".join(lines),
                                warn="A package runs its own set-up steps with full rights over this PC."):
                return
            got = {}

            def work(on_line):
                last = [-1]

                def prog(n, total):
                    step = int(n * 20 / total) if total else n >> 23
                    if step != last[0]:
                        last[0] = step
                        on_line("Downloaded %s%s" % (fmt.size(n), " of %s" % fmt.size(total) if total else ""))
                try:
                    got.update(programs.download(pid, on_progress=prog))
                except programs.Problem as e:
                    return {"ok": False, "rc": None, "error": str(e)}
                on_line("Checked: package %s %s by %s (%s)" % (got["fields"].get("Package"), got["version"],
                                                              got["maintainer"] or "?",
                                                              {"digest": "checksum matches the maker's",
                                                               "signature": "signed by the maker's key"}.get(
                                                                  got["checked"], "no checksum published")))
                return {"ok": True, "rc": 0}

            def then():
                if not got:
                    return
                for j in getattr(self, "local_jobs", [])[-1:]:
                    j["dialog"].accept()
                self.task(lambda: DebPage.read(got["path"]), self.install_deb)
                if update:
                    self.load_makers()
            self.run_local("Downloading %s" % p["title"], "program-download", [p["title"]], work, then)
        self.task(lambda: programs.probe(pid), asked,
                  lambda text: (page.status.setText(""), self.say("%s could not be prepared: %s" % (p["title"], text))))

    # ---------------------------------------------------------------- DaVinci Resolve Pro Tools (R8)
    def pick_resolve_zip(self, zip_path=None):
        """Pick a local DaVinci_Resolve_*_Linux.zip (Free or Studio) and run the Ubuntu 26.04 setup flow."""
        if zip_path is None:
            zip_path = filedialog.open(
                self.win,
                "Pick DaVinci Resolve Linux archive",
                folder=os.path.expanduser("~/Downloads"),
                filters="DaVinci Resolve archive (*.zip);;All files (*)",
            )
            if not zip_path:
                return
        self.install_resolve_zip(zip_path)

    def install_resolve_zip(self, zip_path):
        try:
            meta = resolve_setup.inspect_zip(zip_path)
        except resolve_setup.Problem as e:
            return self.say("DaVinci Resolve archive could not be used: %s" % e)
        if not self.may_change():
            return
        if not client.at_least(client.helper_version(), names.HELPER_FOR["resolve"]):
            return self.say(client.WORDS["Outdated"])
        page = self.win.pages["browse"]
        deps = resolve_setup.required_packages(installed=page._inst_map)
        missing = list(deps["missing"])
        lines = [
            "Detected: DaVinci Resolve %s %s" % (meta["edition"], meta["version"]),
            "Archive: %s" % os.path.basename(meta["zip_path"]),
            "Installer inside zip: %s (%s)" % (meta["run_name"], fmt.size(meta["run_size"])),
            "GPU OpenCL ICD: %s (detected GPU: %s)" % (deps["opencl_icd"], deps["gpu_vendor"] or "generic"),
            "Runtime & OpenCL packages: %s" % (
                "all already installed" if not missing else "will install " + ", ".join(missing)),
            "Post-install fixes: moves conflicting Ubuntu 26.04 GLib/GIO libs into /opt/resolve/libs/_disabled/ "
            "and checks StartupWMClass=resolve & HiDPI scaling.",
            "",
            resolve_setup.CARD_NOTE,
            "",
            "Continue installing DaVinci Resolve %s?" % meta["edition"],
        ]
        if not self.ask_yes("Install DaVinci Resolve %s" % meta["edition"], "\n".join(lines),
                            warn="Blackmagic's official installer runs with full system rights to install into /opt/resolve."):
            return

        def run_extract_and_install():
            got = {}

            def work(on_line):
                try:
                    on_line("Inspecting and safely extracting %s..." % meta["run_name"])
                    got.update(resolve_setup.extract_installer(zip_path, on_progress=on_line))
                except resolve_setup.Problem as e:
                    return {"ok": False, "rc": None, "error": str(e)}
                on_line("Extracted %s (SHA-256: %s...)" % (got["name"], got["sha256"][:16]))
                return {"ok": True, "rc": 0}

            def then_run_helper():
                if not got:
                    return
                for j in getattr(self, "local_jobs", [])[-1:]:
                    j["dialog"].accept()
                stage_dir = got.get("staging_dir")

                def cleanup_stage():
                    if stage_dir and os.path.isdir(stage_dir):
                        shutil.rmtree(stage_dir, ignore_errors=True)

                req = {"installer": got["path"], "sha256": got["sha256"]}
                self.run_job(
                    req,
                    "Installing DaVinci Resolve %s %s" % (got["edition"], got["version"]),
                    after=self.after_change,
                    on_finish=cleanup_stage,
                    hooks_after=False,
                    method="InstallResolve",
                )

            self.run_local("Extracting DaVinci Resolve %s" % meta["edition"], "resolve-extract",
                           [meta["run_name"]], work, then_run_helper)

        if missing:
            self.change("install", missing, then=run_extract_and_install)
        else:
            run_extract_and_install()

    # ---------------------------------------------------------------- smart search: web apps and makers' pages
    def open_alt(self, iid):
        from nfua_install import alternatives
        it = alternatives.item(iid)
        if not it:
            return None
        url = alternatives.open_url(it)
        self.win.pages["browse"].status.setText("Opened %s in your browser." % url)
        return url

    def pin_alt(self, iid):
        from nfua_install import alternatives
        it = alternatives.item(iid)
        if not it:
            return
        why = gate.refusal()
        if why:
            return self.say(why)
        page = self.win.pages["browse"]
        if alternatives.pinned(iid):
            alternatives.unpin(iid)
            history.add("webapp-unpin", [it["title"]], {"ok": True, "rc": 0})
            page.status.setText("%s is no longer in the menu." % it["title"])
        else:
            alternatives.pin(it)
            history.add("webapp-pin", [it["title"]], {"ok": True, "rc": 0})
            page.status.setText("%s is in the menu now; it opens in its own window." % it["title"])
        page.b_pin.setText("Un&pin" if alternatives.pinned(iid) else "&Pin as app")

    def retry_entry(self, eid):
        """The package's own set-up again (its download), as the same install: reinstall through the helper."""
        if not self.may_change():
            return
        from nfua_install import catalog
        e = catalog.entry(eid)
        if not e:
            return
        if not client.at_least(client.helper_version(), names.HELPER_FOR["debconf"]):
            return self.say(client.WORDS["Outdated"])
        req = self._entry_req(e, "reinstall")
        self.run_job(req, "Downloading %s again" % e["title"], after=self.after_change, entry=e)

    def install_deb(self, info):
        if not info or info.get("problems") or not info.get("sha256"):
            return
        self.change("deb", [], deb=info["path"], sha=info["sha256"])

    def launch_app_info(self, app_info, note_cb=None):
        if not app_info:
            return
        res = applaunch.launch_app(app_info)
        if res.get("steam_bootstrap"):
            msg = "Starting Steam \u2014 downloading first-time client files (~1 min)..."
            if note_cb:
                note_cb(msg)
            else:
                self.win.post_banner_text.setText(msg)
        elif not res.get("launched"):
            msg = "Could not start %s from here; try opening it from the Start menu." % (app_info.get("title") or "the app")
            if note_cb:
                note_cb(msg)

    def add_app_shortcut(self, app_info, dlg=None):
        why = gate.refusal()
        if why:
            return self.say(why)
        try:
            dest = applaunch.add_desktop_shortcut(app_info)
        except OSError as e:
            return self.say("Could not create the Desktop shortcut: %s" % e)
        for btn in (getattr(dlg, "b_post_shortcut", None), self.win.post_banner_shortcut):
            if btn is not None:
                try:
                    btn.setText("Shortcut added \u2713")
                    btn.setEnabled(False)
                except RuntimeError:
                    pass
        note = "Added Desktop shortcut: %s" % os.path.basename(dest)
        if dlg is not None:
            try:
                dlg.post_note.setText(note)
                dlg.post_note.setVisible(True)
            except RuntimeError:
                pass
        self.win.post_banner_text.setText("%s is installed. %s" % (app_info.get("title") or "App", note))

    def show_post_install(self, app_info, dlg=None):
        if not app_info:
            return

        def on_open():
            def set_note(txt):
                if dlg is not None:
                    try:
                        dlg.post_note.setText(txt)
                        dlg.post_note.setVisible(True)
                    except RuntimeError:
                        pass
                self.win.post_banner_text.setText(txt)
            self.launch_app_info(app_info, note_cb=set_note)

        def on_shortcut():
            self.add_app_shortcut(app_info, dlg=dlg)

        if dlg is not None:
            dlg.show_post_actions(app_info, on_open, on_shortcut)
        self.win.show_post_banner(app_info, on_open, on_shortcut)

    def run_job(self, req, title, after=None, hooks_after=True, then=None, entry=None, auto_close=False,
                method="Run", on_finish=None):
        dlg = JobDialog(self.win, title)
        th = JobThread(req, method=method)
        th.progress.connect(dlg.set_phase)
        th.output.connect(dlg.add_line)
        th.question.connect(lambda qs: self.ask_package(th, qs))
        dlg.stop.clicked.connect(lambda: dlg.step.setText("Stopping..." if th.cancel() else
                                                          "It is too late to stop safely: packages are being "
                                                          "installed."))
        job = {"req": req, "dialog": dlg, "thread": th, "result": None, "hooks": None, "method": method}
        self.jobs.append(job)
        self.last_job = job

        def done(res):
            job["result"] = res
            op_name = req.get("op") or ("install-resolve" if method == "InstallResolve" else method.lower())
            hist_items = (req.get("packages")
                          or ([os.path.basename(req.get("deb", ""))] if req.get("deb") else [])
                          or ([os.path.basename(req.get("installer", ""))] if req.get("installer") else []))
            history.add(op_name, hist_items, res, {"entry": entry["id"]} if entry else None)
            if res.get("cancelled"):
                dlg.end(False, "Stopped. Nothing was installed.")
            elif res.get("expect_failed"):
                dlg.end(False, (entry or {}).get("failed") or res.get("note") or "Its files did not arrive.")
                if entry:
                    dlg.retry.setVisible(True)
                    dlg.remove.setVisible(True)
                    dlg.retry.clicked.connect(lambda: (dlg.accept(), self.retry_entry(entry["id"])))
                    dlg.remove.clicked.connect(lambda: (dlg.accept(), self.change("remove", [entry["package"]])))
            elif res.get("declined"):
                dlg.end(False, res.get("note") or "The licence was not accepted; the package was not installed.")
            elif res.get("ok"):
                dlg.end(True, "Done.")
                if op_name in ("install", "deb"):
                    info = applaunch.resolve_app(
                        packages=req.get("packages"),
                        deb_path=req.get("deb"),
                        title=(entry or {}).get("title"),
                    )
                    if info:
                        self.show_post_install(info, dlg=dlg)
                elif op_name == "install-resolve":
                    st = resolve_setup.status()
                    if st.get("installed"):
                        self.show_post_install(
                            {"title": "DaVinci Resolve", "exec": [st["binary"]],
                             "desktop": (st.get("desktop") or {}).get("path")},
                            dlg=dlg,
                        )
            else:
                dlg.end(False, "%s ended with an error (code %s). The details are below." % (
                    "Installer" if method == "InstallResolve" else "apt-get", res.get("rc")))
            if hooks_after and not res.get("cancelled") and res.get("phase") == "done":
                self.run_hooks(job)
            if after:
                after()
            if on_finish:
                on_finish()
            if auto_close and res.get("ok"):
                try:
                    dlg.accept()
                except RuntimeError:
                    pass
            if then and res.get("ok"):
                then()

        def failed(err):
            job["result"] = {"ok": False, "error": err.kind}
            if err.kind == "PlanChanged":
                _bad, plan = err.plan()
                dlg.end(False, err.words())
                if plan:                                  # the retry keeps what was to follow (then, entry)
                    QTimer.singleShot(0, lambda: self.planned(dict(req, token=client.new_token()), plan, None,
                                                              then=then, entry=entry))
                return
            if on_finish:
                on_finish()
            dlg.end(False, err.words())
        th.done.connect(done)
        th.failed.connect(failed)
        self.threads.append(th)
        th.start()
        if no_modal():
            dlg.show()
        else:
            dlg.exec()

    def ask_package(self, th, questions):
        dlg = QuestionDialog(self.win, self.icons, questions)
        self.question_dialog = dlg
        th.give(dlg.answers() if self.confirm(dlg) else {})

    def run_hooks(self, job):
        dlg = job["dialog"]
        if not hooks.planned():
            return
        dlg.after.setVisible(True)
        dlg.after.setText("Running the after-change checks...")

        def show(res):
            job["hooks"] = res
            try:
                dlg.objectName()                          # the progress window may be gone (closed, quitting)
            except RuntimeError:
                return
            lines = []
            need_fix = False
            for r in res:
                state = "OK" if r["rc"] == 0 else ("needs fixing" if r["name"] == "check-patches" and r["rc"] == 1
                                                   else "ended with code %s" % r["rc"])
                need_fix = need_fix or (r["name"] == "check-patches" and r["rc"] == 1)
                lines.append("%s: %s" % (r["name"], state))
                if r["output"]:
                    dlg.add_line("--- %s ---" % r["name"])
                    for l in r["output"].splitlines():
                        dlg.add_line(l)
            if need_fix:
                lines.append("A package update replaced files with local patches. Fix patches puts them back.")
                dlg.fix.setVisible(True)
                try:
                    dlg.fix.clicked.disconnect()
                except TypeError:
                    pass
                dlg.fix.clicked.connect(lambda: self.fix_patches(job))
            dlg.after.setText("After the change: " + "; ".join(lines))
        self.task(hooks.run_all, show)

    def fix_patches(self, job):
        if gate.refusal():
            return self.say(gate.WORDS)
        dlg = job["dialog"]
        dlg.fix.setEnabled(False)

        def show(r):
            job["fix"] = r
            dlg.add_line("--- check-patches --fix ---")
            for l in r["output"].splitlines():
                dlg.add_line(l)
            dlg.after.setText(dlg.after.text() + (" " + r["needs_terminal"] if r.get("needs_terminal") else
                                                  " Fix patches: %s." % ("done" if r["rc"] == 0 else
                                                                         "ended with code %s" % r["rc"])))
        self.task(hooks.fix_patches, show)

    def after_change(self):
        """After a package job: the Updates list is read again, and Apps redraws its list
        (Installed status, program tiles) with the same item picked, so details and buttons are current."""
        appicons.clear_index_cache()
        self.win.pages["updates"].data = None
        if self.win.page() == "updates":
            self.load_updates()
        br = self.win.pages.get("browse")
        if br is not None:
            br.refresh()
        if self.win.page() == "sources":
            self.win.pages["sources"].history.shown()

    # ---------------------------------------------------------------- outside
    def command(self, line):
        """Lines from a second start: SHOW, PAGE <name>, OPEN<TAB><path>, SELECT<TAB><id>[<TAB><id>...]."""
        if line == "SHOW":
            widgets.raise_window(self.win)
            return "OK"
        if line.startswith("PAGE ") and line[5:] in ("browse", "apps", "updates", "extras", "sources",
                                                    "appimages", "flatpak", "history", "gaming"):
            self.win.show_page(line[5:])
            widgets.raise_window(self.win)
            return "OK"
        if line.startswith("PACKAGE\t") and names.valid_package(line[8:]):
            self.win.show_page("browse")
            self.win.pages["browse"].show_package(line[8:])
            widgets.raise_window(self.win)
            return "OK"
        if line.startswith("ENTRY\t"):
            self.win.show_page("browse")
            self.win.pages["browse"].show_entry(line[6:])
            widgets.raise_window(self.win)
            return "OK"
        if line.startswith("SELECT\t"):
            page = self.win.pages["extras"]
            page.select([x for x in line[7:].split("\t") if x])
            self.win.show_page("extras")
            widgets.raise_window(self.win)
            return "OK"
        if line == "INSTALL_GE_PROTON":
            self.win.show_page("gaming")
            widgets.raise_window(self.win)
            QTimer.singleShot(0, self.install_geproton)
            return "OK"
        if line.startswith("OPEN\t"):
            self.open_file(line[5:])
            widgets.raise_window(self.win)
            return "OK"
        return None

    def open_file(self, path):
        from nfua_install import cli
        path = os.path.abspath(path)
        kind = cli.kind_of(path)
        if kind in ("deb", "appimage"):
            self.win.show_page(kind)
            self.win.pages[kind].show_file(path)
        else:
            self.say("App Installer opens package files (.deb) and AppImages. %s is neither." %
                     os.path.basename(path))

    # ---------------------------------------------------------------- AppImages (user space, no password)
    def install_appimage(self, info):
        if not info or info.get("problems"):
            return
        why = gate.refusal()
        if why:
            return self.say(why)
        page = self.win.pages["appimage"]
        page.b_install.setEnabled(False)

        def done(row):
            self.last_appimage = row
            appimage.cleanup(info)
            history.add("appimage", [row["name"]], {"ok": True, "rc": 0})
            page.b_install.setText("Installed")
            self.say("%s is installed: %s\nIt is in the menu now." % (row["name"], row["file"]))

        def failed(text):
            page.b_install.setEnabled(True)
            self.say("The AppImage was not installed: %s" % text)
        self.task(lambda: appimage.install(info), done, failed)

    def add_appimage(self):
        path = filedialog.open(self.win, "Add an AppImage", folder=os.path.expanduser("~"),
                               filters="AppImages (*.AppImage *.appimage);;All files (*)")
        if path:
            self.open_file(path)

    def remove_appimage(self, app_id):
        if not app_id:
            return
        why = gate.refusal()
        if why:
            return self.say(why)
        row = next((r for r in appimage.installed() if r["id"] == app_id), None)
        if row is None or not self.ask_yes("Remove %s?" % row["name"],
                                           "%s goes to the Recycle Bin (you can get it back from there); its menu "
                                           "entry is deleted." % row["file"]):
            return
        try:
            appimage.remove(app_id)
            history.add("appimage-remove", [row["name"]], {"ok": True, "rc": 0})
        except appimage.Problem as e:
            self.say(str(e))
        self.win.pages["sources"].appimages.shown()
        self.win.pages["sources"].history.shown()

    def update_appimage(self, app_id):
        row = next((r for r in appimage.installed() if r["id"] == app_id), None)
        if not row:
            return
        why = gate.refusal()
        if why:
            return self.say(why)

        def found(url):
            if appimage.plain_http(url):
                return self.say("Only HTTPS update URLs are allowed for %s. "
                                "This plain HTTP update address cannot be used (%s)." % (row["name"], url))
            use_zsync = appimage.has_zsync()
            how = ("zsync only fetches the parts that changed and checks the result." if use_zsync else
                   "zsync is not installed, so the full file will be downloaded over HTTPS and verified against "
                   "the .zsync checksum.")
            if not self.ask_yes("Update %s?" % row["name"],
                                "The new version is downloaded from an address the AppImage's publisher put inside "
                                "it:\n%s\n\n%s The old version goes to the Recycle Bin." % (url, how), warn=None):
                return
            self.task(lambda: appimage.update(app_id, url), updated,
                      lambda text: self.say("The update did not finish: %s" % text))

        def updated(r):
            history.add("appimage-update", [r["name"]], {"ok": True, "rc": 0})
            self.say("%s is updated%s." % (r["name"], " to " + r["version"] if r.get("version") else ""))
            self.win.pages["sources"].appimages.shown()
            self.win.pages["sources"].history.shown()
        self.task(lambda: appimage.update_source(row.get("update")), found,
                  lambda text: self.say("No update could be found: %s" % text))

    # ---------------------------------------------------------------- Components & Extras
    def install_extras(self, ids):
        """Packages first (through the helper, the usual confirmation), then each part's own installer as the
        user, shown before it runs, one after the other in a progress window."""
        from nfua_install import extras
        why = gate.refusal()
        if why:
            return self.say(why)
        try:
            p = extras.plan(ids, aptread.installed())
        except ValueError as e:
            return self.say(str(e))
        self.last_extras_plan = p
        if p["unavailable"] and not (p["apt"] or p["steps"]):
            return self.say("Not available now:\n" + "\n".join(p["unavailable"]))
        steps = p["steps"]
        if steps and not self.ask_yes("Install", "These installers run as you, one after the other:\n\n" +
                                      "\n".join(" ".join(s_["argv"]) for s_ in steps) +
                                      ("\n\nNot available, left out:\n" + "\n".join(p["unavailable"])
                                       if p["unavailable"] else "")):
            return
        go = (lambda: self.run_steps("Installing", steps)) if steps else self.refresh_extras
        if p["apt"]:
            self.change("install", p["apt"], then=go)
        else:
            go()

    def remove_extra(self, cid):
        from nfua_install import extras
        why = gate.refusal()
        if why:
            return self.say(why)
        steps = extras.undo_steps(cid)
        if not steps or not self.ask_yes("Remove", "These run as you:\n\n" + "\n".join(" ".join(s_["argv"])
                                                                                  for s_ in steps) +
                                         "\n\nPackages it needed stay installed; remove them under Browse apps "
                                         "if you want."):
            return
        self.run_steps("Removing", steps)

    def run_steps(self, title, steps):
        from nfua_install import extras
        dlg = JobDialog(self.win, title)
        dlg.stop.setEnabled(False)
        job = {"steps": steps, "dialog": dlg, "result": None}
        self.extras_jobs = getattr(self, "extras_jobs", []) + [job]

        class StepThread(QThread):
            line = pyqtSignal(str)
            step = pyqtSignal(str)

            def run(self_):
                rcs = []
                for s_ in steps:
                    self_.step.emit("%s: %s" % (s_["name"], os.path.basename(s_["argv"][1])))
                    self_.line.emit("$ " + " ".join(s_["argv"]))
                    rc = extras.run_step(s_, on_line=self_.line.emit)
                    rcs.append(rc)
                    if rc != 0:
                        break
                self_.rcs = rcs
        th = StepThread()
        th.line.connect(dlg.add_line)
        th.step.connect(lambda text: dlg.step.setText(text))

        def done():
            rcs = getattr(th, "rcs", [1])
            ok = len(rcs) == len(steps) and all(r == 0 for r in rcs)
            job["result"] = {"ok": ok, "rcs": rcs}
            history.add("extras", [s_["name"] for s_ in steps], {"ok": ok, "rc": rcs[-1] if rcs else None})
            dlg.end(ok, "Done." if ok else "A step ended with code %s; the details are below." % rcs[-1])
            self.refresh_extras()
        th.finished.connect(done)
        self.threads.append(th)
        th.start()
        if no_modal():
            dlg.show()
        else:
            dlg.exec()

    def refresh_extras(self):
        if self.win.page() == "extras":
            self.win.pages["extras"].shown()

    # ---------------------------------------------------------------- Flatpak (opt-in)
    def flatpak_page(self):
        return self.win.pages["sources"].flatpak

    def flatpak_on(self):
        self.change("install", ["flatpak"], then=self.flatpak_page().shown)

    def flatpak_hub(self):
        why = gate.refusal()
        if why:
            return self.say(why)
        if not self.ask_yes("Add Flathub", "Flathub is added for your account only, from:\n%s\n\nflatpak checks the "
                                           "signing key that comes with it." % flatpak.FLATHUB_URL):
            return
        self.task(flatpak.add_flathub, lambda _ok: (history.add("flatpak", ["add Flathub"], {"ok": True, "rc": 0}),
                                                    self.flatpak_page().shown()),
                  lambda text: self.say("Flathub was not added: %s" % text))

    def flatpak_install(self, appid):
        if not appid:
            return
        why = gate.refusal()
        if why:
            return self.say(why)

        def asked(perms):
            if not self.ask_yes("Install %s" % appid, "%s is installed for you only. It may use:\n\n%s" %
                                (appid, "\n".join("  - " + p for p in perms))):
                return
            from nfua_install import browserflags

            def work(on_line):
                # a Chromium-based browser of the catalog: Hardware setup writes its own flags file next (M-16)
                return browserflags.after_flatpak_install(appid, flatpak.install(appid, on_line=on_line), on_line)
            self.run_local("Installing", "flatpak", [appid], work, self.flatpak_page().shown)
        self.task(lambda: flatpak.permissions(appid), asked,
                  lambda text: self.say("The app's permissions could not be read: %s" % text))

    def flatpak_remove(self, appid):
        if not appid:
            return
        why = gate.refusal()
        if why:
            return self.say(why)
        if not self.ask_yes("Remove %s?" % appid, "%s is removed from your account (its data folder stays in "
                                                  "~/.var/app)." % appid):
            return
        self.run_local("Removing", "flatpak", [appid], lambda on_line: flatpak.remove(appid, on_line=on_line),
                       self.flatpak_page().shown)

    def flatpak_check(self):
        page = self.flatpak_page()
        page.status.setText("Asking Flathub...")

        def got(rows):
            page.updates = {r["id"]: r["version"] for r in rows}
            page.shown()
        self.task(flatpak.updates, got, lambda text: self.say("Could not check: %s" % text))

    def flatpak_update(self, appid):
        why = gate.refusal()
        if why:
            return self.say(why)

        def then():
            self.flatpak_page().updates = {}
            self.flatpak_page().shown()
        self.run_local("Updating", "flatpak", [appid or "all"],
                       lambda on_line: flatpak.update(appid, on_line=on_line), then)

    def run_local(self, title, op, names_, work, then=None):
        """A job that runs as the user (no helper): work(on_line) -> {"ok", "rc"}; progress window, history."""
        dlg = JobDialog(self.win, title)
        dlg.stop.setEnabled(False)
        job = {"dialog": dlg, "result": None, "op": op}
        self.local_jobs = getattr(self, "local_jobs", []) + [job]

        class LocalThread(QThread):
            line = pyqtSignal(str)

            def run(self_):
                try:
                    self_.res = work(self_.line.emit)
                except Exception as e:
                    self_.res = {"ok": False, "rc": None, "error": str(e)}
        th = LocalThread()
        th.line.connect(dlg.add_line)

        def done():
            res = getattr(th, "res", {"ok": False, "rc": None})
            job["result"] = res
            history.add(op, names_, res)
            dlg.end(bool(res.get("ok")), "Done." if res.get("ok") else
                    "It did not finish (%s); the details are below." % (res.get("error") or "code %s" % res.get("rc")))
            if res.get("ok") and op == "flatpak" and title == "Installing" and names_:
                info = applaunch.resolve_app(flatpak_id=names_[0])
                if info:
                    self.show_post_install(info, dlg=dlg)
            if then:
                then()
        th.finished.connect(done)
        self.threads.append(th)
        th.start()
        if no_modal():
            dlg.show()
        else:
            dlg.exec()

    def ask_yes(self, title, text, warn=None):
        box = QDialog(self.win)
        box.setWindowTitle(title)
        v = QVBoxLayout(box)
        v.setContentsMargins(16, 14, 16, 12)
        v.addWidget(label(text))
        box.warn = warn
        if warn:
            row = QHBoxLayout()
            row.addWidget(self.icons.label("install.warning", 16, colour=None))
            row.addWidget(label(warn, "warn"), 1)
            v.addLayout(row)
        yes, no = button("&Yes"), button("&No", default=True)
        yes.clicked.connect(box.accept)
        no.clicked.connect(box.reject)
        v.addLayout(strip(yes, no))
        box.text = text
        return self.confirm(box)


def restyle_for(qapp):
    def restyle(c, m):
        from nfua_common.qt import marks
        fam = fonts.family("ui")
        size = theme.METRICS["indicator"] * max(1, int(round(qapp.devicePixelRatio())))
        pal = dict(c)
        if m == "light":
            pal.setdefault("alpha_bg", "#fef3c7")
            pal.setdefault("alpha_border", "#d97706")
            pal.setdefault("alpha_fg", "#92400e")
        else:
            pal.setdefault("alpha_bg", "#422006")
            pal.setdefault("alpha_border", "#d97706")
            pal.setdefault("alpha_fg", "#fbbf24")
        qapp.setStyleSheet(theme.style_sheet(font=fam or None, light=(m == "light"), indicators=True,
                                             **marks.for_sheet(c, size)) + QSS % pal)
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


def open_app(qapp, confirm=None):
    """The App with its window back at its last place and size (nfua_common.qt.winstate.remember:
    ~/.config/nfua/install/windows.json, key "main"; the first time 1000 x 640 centred on the
    screen under the pointer)."""
    from nfua_common.qt import winstate as qws
    app = App(qapp, confirm=confirm)
    app.win.saver = qws.remember(app.win, "nfua/install", "main", default=(app.win.width(), app.win.height()))
    return app


def main(argv):
    from nfua_common import instance
    from nfua_common.qt.instance import QtLineServer
    page, path = "browse", None
    from nfua_install import cli
    try:
        a = cli.parse(argv)
    except SystemExit:
        print("usage: nfua-install [FILE.deb] [--page PAGE]  (nfua-install --help)", file=sys.stderr)
        return 2
    page = a["page"] or page
    if a.get("entry") or a.get("package"):
        page = "browse"
    path = os.path.abspath(a["file"]) if a["file"] else None
    sock = instance.socket_path(APP)
    line = ("INSTALL_GE_PROTON" if a.get("install_ge_proton") else
            ("OPEN\t" + path) if path else ("SELECT\t" + "\t".join(a["select"]) if a["select"] else
                                            ("ENTRY\t" + a["entry"] if a.get("entry") else
                                             ("PACKAGE\t" + a["package"] if a.get("package") else
                                              ("PAGE " + page if a["page"] else "SHOW")))))
    if instance.deliver(sock, line, starting=False):
        return 0
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(sock, line, wait=8) else 1
    qapp = build()
    app = open_app(qapp)
    qapp.setWindowIcon(app.icons.icon("install.app", 48))
    server = QtLineServer(sock, lambda l, _pid: app.command(l), parent=qapp)
    server.listen()
    app.win.show()
    if path:
        app.open_file(path)
    else:
        if a["select"]:
            app.win.pages["extras"].select(a["select"])
        app.win.show_page(page)
        if a.get("entry"):
            app.win.pages["browse"].show_entry(a["entry"])
        if a.get("package"):
            app.win.pages["browse"].show_package(a["package"])
        if a.get("install_ge_proton"):
            QTimer.singleShot(0, app.install_geproton)
    rc = qapp.exec()
    server.close()
    return leave.leave(rc, threads=app.threads)
