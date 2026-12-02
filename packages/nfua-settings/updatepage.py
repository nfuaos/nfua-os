"""Settings > Update & security > Update: the widgets (updates.py talks to App Installer's engine).

UpdateCard   the status card: glyph, "You're up to date" / "Updates available" / "Checking…" / "Installing… 42 %",
             Last checked, a progress bar fed by the engine's JSON lines (overall %, message), the buttons
             Check for updates / Install now / Cancel; when the engine stops with exit 3 the red lines are
             shown and only an explicit Yes runs it again with --accept-remove / --accept-downgrade.
             Below it: the two channels (NFUA OS, Ubuntu) with their waiting updates, View update history
             (sets, "Undo this update" on the newest undoable one), Remove old updates (the space, the plan).
Advanced     an expander with the old read-only facts (apt periodic switches, timers, release upgrade prompt).

Nothing runs by itself: the page reads `--updates list` when shown; every job starts on a click.
"""
import json

from PyQt6.QtCore import QProcess, Qt, pyqtSignal
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QToolButton,
                             QVBoxLayout, QWidget)

import controls
import look
import store
import updates
from displaypage import Job, _threads

G_SYNC, G_OK, G_WARN = 0xE895, 0xE930, 0xE7BA
SHOW_ROWS = 8
PATCH_NOTES_URL = "https://nfuaos.org/patches"


def _label(text="", name=None, wrap=True):
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    controls.selectable(lab)
    return lab


def _link(text, key):
    b = QPushButton(text)
    b.setObjectName("link")
    b.setProperty("key", key)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFlat(True)
    return b


class UpdateCard(QWidget):
    settled = pyqtSignal(str, int)        # job name, exit code (tests wait on it)
    shown_state = pyqtSignal()            # after a reading is drawn

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.st = None
        self.proc = None
        self.job = None                   # (name, args) of the job running
        self.last = {}                    # its last JSON line
        self.reading = None
        self.hist = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(6)

        card = QHBoxLayout()
        card.setSpacing(16)
        self.glyph = controls.Glyph(G_SYNC, 44)
        card.addWidget(self.glyph, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(4)
        self.headline = _label("Reading the update state…")
        look.styled(self.headline, "font-size:20px;")
        self.headline.setObjectName("update-headline")
        self.sub = _label("", "dim")
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setMaximumWidth(460)
        self.bar.hide()
        self.step = _label("", "dim")
        self.step.hide()
        col.addWidget(self.headline)
        col.addWidget(self.sub)
        col.addWidget(self.bar)
        col.addWidget(self.step)
        card.addLayout(col, 1)
        lay.addLayout(card)

        row = QHBoxLayout()
        self.check_btn = QPushButton("Check for updates")
        self.install_btn = QPushButton("Install now")
        self.cancel_btn = QPushButton("Cancel")
        for b in (self.check_btn, self.install_btn, self.cancel_btn):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.install_btn.hide()
        self.cancel_btn.hide()
        self.check_btn.clicked.connect(lambda: self.start("check", ["check"]))
        self.install_btn.clicked.connect(lambda: self.start("install", ["install"]))
        self.cancel_btn.clicked.connect(self.cancel)
        self.msg = _label("")
        self.msg.hide()
        lay.addWidget(self.msg)
        self.banner = _label("", "warn")
        self.banner.hide()
        lay.addWidget(self.banner)

        self.channels = QVBoxLayout()
        self.channels.setSpacing(2)
        lay.addLayout(self.channels)

        links = QVBoxLayout()
        links.setSpacing(0)
        self.history_link = _link("View update history", "update.history-view")
        self.clean_link = _link("Remove old updates", "update.clean")
        self.app_link = _link("Open App Installer", "update.app")
        self.patch_notes_link = _link("Read NFUA OS Patch Notes", "update.patch-notes")
        self.patch_notes_link.setToolTip(PATCH_NOTES_URL)
        self.patch_notes_link.setProperty("url", PATCH_NOTES_URL)
        for b in (self.history_link, self.clean_link, self.app_link, self.patch_notes_link):
            links.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addSpacing(8)
        lay.addLayout(links)
        self.history_box = QVBoxLayout()
        lay.addLayout(self.history_box)
        self.clean_box = QVBoxLayout()
        lay.addLayout(self.clean_box)
        self.history_link.clicked.connect(self.toggle_history)
        self.clean_link.clicked.connect(self.show_clean)
        self.app_link.clicked.connect(self.open_app)
        self.patch_notes_link.clicked.connect(self.open_patch_notes)
        self.reread()

    # ------------------------------------------------------------------ reading
    def _bg(self, tag, fn):
        j = Job(tag, fn)
        _threads.add(j)
        j.done.connect(self._read_done)
        j.finished.connect(lambda j=j: _threads.discard(j))
        j.start()
        return j

    def reread(self):
        if self.reading is None:
            self.reading = self._bg("state", lambda: updates.state(fresh=True))

    def _read_done(self, tag, result, error):
        if tag == "state":
            self.reading = None
            if error is not None:
                self.st = None
                self.headline.setText("Updates cannot be read")
                self.sub.setText(error)
                self._glyph(G_WARN, "s_warn")
                for b in (self.check_btn, self.install_btn):
                    b.setEnabled(False)
                self.history_link.setEnabled(False)
                self.clean_link.setEnabled(False)
                self.app_link.setEnabled(updates.installed())
            else:
                self.st = result
                self.show_state()
            self.shown_state.emit()
        elif tag == "history":
            self._show_history(result, error)
        elif tag == "clean":
            self._show_clean(result, error)

    def _glyph(self, code, colour):
        self.glyph.code, self.glyph.colour = code, colour
        self.glyph.update()

    def can(self, what):
        return bool(((self.st or {}).get("helper") or {}).get("can", {}).get(what))

    def show_state(self):
        st = self.st
        n = st.get("counts", {}).get("total", 0)
        sec = st.get("counts", {}).get("security", 0)
        if self.proc is None:
            self._glyph(G_SYNC if n else G_OK, "s_accent" if n else "s_ok")
            if n:
                self.headline.setText("Updates available")
                self.sub.setText("%d update%s waiting%s.   Last checked: %s" % (
                    n, "" if n == 1 else "s", (", %d for security" % sec) if sec else "", updates.when(st.get("last_checked"))))
            else:
                self.headline.setText("You're up to date")
                self.sub.setText("Last checked: %s" % updates.when(st.get("last_checked")))
        ro = st.get("read_only_reason")
        self.banner.setVisible(bool(ro))
        self.banner.setText(("Only shown here: %s" % ro) if ro else "")
        busy = self.proc is not None
        self.check_btn.setEnabled(not busy and not ro and self.can("check"))
        self.install_btn.setVisible(bool(n) and not busy)
        self.install_btn.setEnabled(bool(n) and not ro and self.can("install"))
        if not (st.get("helper") or {}).get("installed"):
            self.banner.setText("App Installer's system part (its root helper) is not installed: updates are only shown.")
            self.banner.show()
        self.history_link.setEnabled(True)
        self.clean_link.setEnabled(self.can("clean"))
        self.clean_link.setToolTip("" if self.can("clean") else "Comes with App Installer's next system part.")
        self.app_link.setEnabled(True)
        self._channels(st)

    def _channels(self, st):
        while self.channels.count():
            it = self.channels.takeAt(0)
            w = it.widget() if it is not None else None
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        for s in st.get("sections") or []:
            if self.channels.count():
                self.channels.addSpacing(6)
            else:
                self.channels.addSpacing(10)
            h = _label(s.get("name", s.get("id", "")))
            h.setObjectName("update-section-" + s.get("id", ""))
            look.styled(h, "font-size:17px; font-weight:600;")
            self.channels.addWidget(h)
            ups = s.get("updates") or []
            lines = []
            if s.get("message"):
                lines.append(s["message"])
            elif s.get("version"):
                lines.append("Installed version %s" % s["version"])
            if ups:
                lines.append("%d update%s waiting:" % (len(ups), "" if len(ups) == 1 else "s"))
                for u in ups[:SHOW_ROWS]:
                    lines.append("    %s   %s → %s%s" % (u["name"], u.get("from") or "new", u["version"],
                                                       "   (security)" if u.get("security") else ""))
                if len(ups) > SHOW_ROWS:
                    lines.append("    … and %d more (Open App Installer)" % (len(ups) - SHOW_ROWS))
            elif not s.get("message"):
                lines.append("No updates waiting.")
            body = _label("\n".join(lines))
            body.setObjectName("update-body-" + s.get("id", ""))
            look.styled(body, "color:%(s_dim)s; font-size:14px;")
            self.channels.addWidget(body)

    # ------------------------------------------------------------------ jobs (the engine's JSON lines)
    def start(self, name, args):
        if self.proc is not None:
            return
        try:
            argv = updates.job_args(*args)
        except Exception as e:
            self.say(str(e), err=True)
            return
        self.job, self.last = (name, list(args)), {}
        self.say("")
        self.proc = QProcess(self)
        self.proc.setProgram(argv[0])
        self.proc.setArguments(argv[1:])
        self.proc.readyReadStandardOutput.connect(self._lines)
        self.proc.finished.connect(self._finished)
        self._buf = b""
        self.bar.setValue(0)
        self.bar.show()
        self.step.show()
        self.step.setText("Starting…")
        self.headline.setText({"check": "Checking for updates…", "install": "Installing…", "undo": "Undoing the update…",
                               "clean": "Removing old updates…"}.get(name, "Working…"))
        self.check_btn.setEnabled(False)
        self.install_btn.hide()
        self.cancel_btn.show()
        self.cancel_btn.setEnabled(True)
        self.proc.start()

    def _lines(self):
        self._buf += bytes(self.proc.readAllStandardOutput())
        while b"\n" in self._buf:
            raw, self._buf = self._buf.split(b"\n", 1)
            try:
                d = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
            if isinstance(d, dict):
                self.progress(d)

    def progress(self, d):
        self.last = d
        pct = int(round(d.get("overall") or 0))
        self.bar.setValue(pct)
        name = self.job[0] if self.job else ""
        if name == "install" and d.get("phase") in ("download", "install", "hooks"):
            self.headline.setText("Installing… %d %%" % pct)
        elif name == "check" and d.get("phase") == "check":
            self.headline.setText("Checking for updates… %d %%" % pct)
        if d.get("phase") in ("download", "install"):
            self.cancel_btn.setEnabled(d.get("phase") == "download")    # too late once unpacking began
        msg = d.get("message") or ""
        self.step.setText(("%s: %s" % (d["package"], msg)) if d.get("package") and d["package"] not in msg else msg)

    def _finished(self, code, _status):
        self._lines()
        name, args = self.job
        last = self.last
        self.proc.deleteLater()
        self.proc, self.job = None, None
        self.bar.hide()
        self.step.hide()
        self.cancel_btn.hide()
        if code == updates.EXIT_CONFIRM:
            self.confirm(name, args, last)
        elif code == updates.EXIT_OK:
            done = {"check": "Checked.", "install": "Updates installed.", "undo": "The update was undone.",
                    "clean": "Old updates removed%s." % ((": %s freed" % updates.human_bytes(last.get("freed")))
                                                         if last.get("freed") else "")}.get(name, "Done.")
            if last.get("fix_patches"):
                done += " A local patch to a packaged file needs check-patches --fix (see Advanced)."
            self.say(done, ok=True)
        else:
            self.say(last.get("message") or "The job ended with exit code %s." % code, err=True)
        self.reread()
        if self.hist is not None and name in ("install", "undo"):
            self.hist = None
            self.toggle_history()
        self.settled.emit(name, code)

    def confirm(self, name, args, last):
        red = last.get("red") or []
        un = last.get("unaccepted") or {}
        box = QMessageBox(QMessageBox.Icon.Warning, "Confirm the changes",
                          "%s\n\n%s\n\nGo on?" % (last.get("message") or "These changes need your confirmation.",
                                                  "\n".join(red[:30]) or "(no details)"),
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self.window())
        box.setDefaultButton(QMessageBox.StandardButton.No)
        self.confirm_box = box

        def answer(btn):
            self.confirm_box = None
            if box.standardButton(btn) != QMessageBox.StandardButton.Yes:
                self.say("Nothing was changed.", ok=True)
                return
            more = []
            if un.get("remove"):
                more += ["--accept-remove", ",".join(un["remove"])]
            if un.get("downgrade"):
                more += ["--accept-downgrade", ",".join(un["downgrade"])]
            self.start(name, list(args) + more)
        box.buttonClicked.connect(answer)
        box.open()

    def cancel(self):
        if self.proc is not None:
            self.cancel_btn.setEnabled(False)
            self.step.setText("Stopping…")
            self.proc.terminate()                       # SIGTERM: the engine asks its helper to stop

    def say(self, text, ok=False, err=False):
        self.msg.setText(text)
        self.msg.setObjectName("err" if err else ("ok" if ok else "dim"))
        self.msg.style().unpolish(self.msg)
        self.msg.style().polish(self.msg)
        self.msg.setVisible(bool(text))

    # ------------------------------------------------------------------ history, clean, App Installer
    def _clear(self, box):
        while box.count():
            w = box.takeAt(0).widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def toggle_history(self):
        if self.hist is not None:
            self._clear(self.history_box)
            self.hist = None
            return
        self.hist = "reading"
        self._clear(self.history_box)
        self.history_box.addWidget(_label("Reading the history…", "dim"))
        self._bg("history", updates.history)

    def _show_history(self, h, error):
        self._clear(self.history_box)
        if error is not None:
            self.history_box.addWidget(_label(error, "err"))
            return
        self.hist = h
        sets = h.get("sets") or []
        if not sets:
            self.history_box.addWidget(_label("No update sets yet.", "dim"))
        undo_done = False
        for s in sets[:10]:
            ch = s.get("changes") or []
            text = "%s   %s   %d package%s%s" % (updates.when(s.get("time")), s.get("source", ""), len(ch),
                                                 "" if len(ch) == 1 else "s", "   (undone)" if s.get("undone") else "")
            text += "".join("\n    %s   %s → %s" % (c["name"], c.get("from") or "new", c.get("to")) for c in ch[:6])
            if not s.get("undoable") and s.get("why") and not s.get("undone"):
                text += "\n    Cannot be undone: %s" % s["why"]
            lab = _label(text, "dim")
            lab.setObjectName("update-set-" + str(s.get("id")))
            self.history_box.addWidget(lab)
            if s.get("undoable") and not undo_done:
                undo_done = True
                b = QPushButton("Undo this update")
                b.setObjectName("undo-" + str(s.get("id")))
                b.setEnabled(self.can("undo") and not (self.st or {}).get("read_only_reason"))
                b.setToolTip("" if self.can("undo") else "Comes with App Installer's next system part.")
                b.clicked.connect(lambda _c=False, sid=s["id"]: self.start("undo", ["undo", sid]))
                self.history_box.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        self.history_box.addWidget(_label("Undo puts the older package versions back (kept by App Installer); "
                                          "there are no file-system snapshots on this PC.", "dim"))
        apt = h.get("apt") or []
        if apt:
            self.history_box.addWidget(_label("apt's own log: %d entries (Open App Installer for them)." % len(apt), "dim"))

    def show_clean(self):
        self._clear(self.clean_box)
        self.clean_box.addWidget(_label("Working out what can go…", "dim"))
        self._bg("clean", updates.clean_plan)

    def _show_clean(self, plan, error):
        self._clear(self.clean_box)
        if error is not None:
            self.clean_box.addWidget(_label(error, "err"))
            return
        items = plan.get("items") or []
        if not items:
            self.clean_box.addWidget(_label("Nothing old to remove.", "dim"))
            return
        lab = _label("%s can be freed:\n%s" % (updates.human_bytes(plan.get("bytes")), "\n".join(
            "    %s   %s   %s" % (i.get("kind", ""), i.get("name", ""), updates.human_bytes(i.get("bytes")))
            for i in items[:15])), "dim")
        lab.setObjectName("update-clean-plan")
        self.clean_box.addWidget(lab)
        b = QPushButton("Remove")
        b.setObjectName("update-clean-run")
        b.setEnabled(not (self.st or {}).get("read_only_reason"))
        b.clicked.connect(lambda: (self._clear(self.clean_box), self.start("clean", ["clean"])))
        self.clean_box.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)

    def open_app(self):
        from nfua_common import apps
        argv = apps.run_args(updates.APP, "--page", "updates")
        if not argv or not store.spawn(argv):
            self.say("App Installer (nfua-install) is not installed.", err=True)

    def open_patch_notes(self):
        from model import SetError
        from pages.common import open_url
        try:
            open_url(PATCH_NOTES_URL)
            self.say("")
        except SetError as e:
            self.say(str(e), err=True)


class Expander(QWidget):
    """A header with ▸ / ▾ that shows or hides read-only lines (read when first opened)."""

    def __init__(self, title, rows):
        super().__init__()
        self.rows, self.filled = rows, False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        self.button = QToolButton()
        self.button.setObjectName("expander")
        self.button.setText(title)
        self.button.setCheckable(True)
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.setArrowType(Qt.ArrowType.RightArrow)
        look.styled(self.button, "QToolButton { border:none; font-size:15px; color:%(s_text)s; }")
        lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignLeft)
        self.body = QFrame()
        self.blay = QVBoxLayout(self.body)
        self.blay.setContentsMargins(22, 4, 0, 0)
        self.body.hide()
        lay.addWidget(self.body)
        self.button.toggled.connect(self.toggle)

    def toggle(self, on):
        self.button.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        if on and not self.filled:
            self.filled = True
            for label, fn, why in self.rows:
                try:
                    v = fn()
                    v = "\n".join(v) if isinstance(v, (list, tuple)) else str(v)
                except Exception as e:
                    v = "could not be read: %s" % e
                self.blay.addWidget(_label(label))
                self.blay.addWidget(_label(v + ("   (%s)" % why if why else ""), "dim"))
        self.body.setVisible(on)
