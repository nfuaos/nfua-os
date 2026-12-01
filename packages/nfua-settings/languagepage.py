"""Time & language > Language: the widget (the classic Language page). Back end: language.py, langdata.py.

    Display language           drop-down of the installed languages (own words + English); a pick asks
                               first, then AccountsService + the account's sign-in file (next sign-in); Undo
    Preferred languages        the ordered list (first = display language): move up / down, remove,
                               "Add a language" (every language glibc has, searchable, own names, no flags;
                               installing one = App Installer, greyed until it can), Save asks first
    Language files on this PC  the installed locales; Uninstall only for one that nothing uses
    Sign-in screen and new users   the system LANG (systemd-localed's SetLocale, polkit asks; asked first, red
                                   line, Restore previous: region.set_system_language)
"""
from PyQt6.QtCore import QProcess, Qt, pyqtSignal
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                             QVBoxLayout, QWidget)

import controls
import langdata
import language
import region
import store
import tlwidgets as tw


class LanguageWidget(QWidget):
    done = pyqtSignal()                 # a change was answered and the page shows the new state (tests)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.proc = None
        self.job = None
        self.added = None               # the language last added (for its keyboards)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        # ---- display language
        lay.addWidget(tw.label("Display language", "header"))
        lay.addWidget(tw.label("Programs that have a translation show their menus and messages in this language. "
                               "It takes effect the next time you sign in. The shell apps are in English for now.",
                               "dim"))
        self.display = controls.Combo()
        self.display.setStyleSheet("QComboBox { min-width:420px; max-width:420px; }")
        self.display.activated.connect(self.pick_display)
        lay.addSpacing(6)
        lay.addWidget(self.display, 0, Qt.AlignmentFlag.AlignLeft)
        self.state = tw.label("", "dim")
        controls.selectable(self.state)
        lay.addWidget(self.state)
        self.signin = tw.label("", "warn")
        lay.addWidget(self.signin)
        row = QHBoxLayout()
        self.undo = QPushButton("Undo the last change")
        self.undo.clicked.connect(self.ask_undo)
        row.addWidget(self.undo)
        row.addStretch(1)
        lay.addLayout(row)
        self.confirm = tw.Confirm()
        lay.addWidget(self.confirm)
        self.note = tw.label("", "dim")
        lay.addWidget(self.note)

        # ---- preferred languages
        lay.addSpacing(18)
        lay.addWidget(tw.label("Preferred languages", "header"))
        lay.addWidget(tw.label("Programs show the first language of this list they have a translation for. "
                               "The first one is the display language.", "dim"))
        self.rows = QVBoxLayout()
        self.rows.setSpacing(2)
        lay.addLayout(self.rows)
        row = QHBoxLayout()
        self.add_btn = QPushButton("+  Add a language")
        self.add_btn.clicked.connect(self.toggle_add)
        self.save = QPushButton("Save for the next sign-in")
        self.save.clicked.connect(self.ask_save)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.cancel_list)
        for b in (self.add_btn, self.save, self.cancel_btn):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        # ---- the add panel
        self.add = QWidget()
        al = QVBoxLayout(self.add)
        al.setContentsMargins(0, 6, 0, 6)
        al.addWidget(QLabel("Choose a language to add"))
        self.search = QLineEdit()
        self.search.setObjectName("textitem")
        self.search.setPlaceholderText("Type a language or country (English or its own words)")
        self.search.setFixedWidth(420)
        self.search.textChanged.connect(self.filter_add)
        al.addWidget(self.search)
        self.list = QListWidget()
        self.list.setObjectName("listedit")
        self.list.setFixedSize(520, 260)
        self.list.currentItemChanged.connect(lambda *_a: self.picked_add())
        al.addWidget(self.list)
        arow = QHBoxLayout()
        self.add_one = QPushButton("Add to my languages")
        self.add_one.clicked.connect(self.add_to_list)
        self.install = QPushButton("Install…")
        self.install.clicked.connect(lambda: self.ask_files("add"))
        arow.addWidget(self.add_one)
        arow.addWidget(self.install)
        arow.addStretch(1)
        al.addLayout(arow)
        self.add_note = tw.label("", "dim")
        al.addWidget(self.add_note)
        self.keyboards = QPushButton("")
        self.keyboards.setObjectName("link")
        self.keyboards.setCursor(Qt.CursorShape.PointingHandCursor)
        self.keyboards.clicked.connect(self.open_keyboards)
        al.addWidget(self.keyboards, 0, Qt.AlignmentFlag.AlignLeft)
        self.add.hide()
        lay.addWidget(self.add)

        # ---- installed language files
        lay.addSpacing(18)
        lay.addWidget(tw.label("Language files on this PC", "header"))
        lay.addWidget(tw.label("The languages and regions installed on this PC (generated locales). Removing one "
                               "goes through App Installer; a language that is in use cannot be removed.", "dim"))
        self.files = QVBoxLayout()
        self.files.setSpacing(2)
        lay.addLayout(self.files)
        self.files_note = tw.label("", "dim")
        lay.addWidget(self.files_note)

        # ---- the system language
        lay.addSpacing(18)
        lay.addWidget(tw.label("Sign-in screen and new users", "header"))
        self.system = tw.label("", "dim")
        controls.selectable(self.system)
        lay.addWidget(self.system)
        row = QHBoxLayout()
        self.use_system = QPushButton("")
        self.use_system.clicked.connect(self.ask_system)
        self.restore = QPushButton("Restore previous")
        self.restore.clicked.connect(self.ask_restore)
        row.addWidget(self.use_system)
        row.addWidget(self.restore)
        row.addStretch(1)
        lay.addLayout(row)
        self.sys_note = tw.label("", "dim")
        lay.addWidget(self.sys_note)
        lay.addWidget(tw.label("Your account: %s + AccountsService  ·  system: /etc/default/locale (org.freedesktop.locale1 SetLocale)  "
                               "·  backups: %s" % (store.tilde(language.env_file()), store.tilde(store.BACKUP_DIR())),
                               "stored"))
        self.entries = langdata.supported()
        self.fill()

    # ---- reading
    def fill(self):
        self.saved = language.preferred()
        self.pending = list(self.saved)
        inst = language.installed()
        self.display.clear()
        names = sorted(set(inst) | set(self.saved[:1]), key=lambda n: langdata.english(n).lower())
        for n in names:
            e = langdata.entry(n)
            self.display.addItem(e.label() if e else n, n)
        self.display.setCurrentIndex(self.display.findData(self.saved[0]))
        sess = language.session()
        now = langdata.base(sess.get("LANG", "")) or "C"
        self.state.setText("In use now: %s (LANG=%s%s).%s" % (
            langdata.native(now), sess.get("LANG", "not set"),
            ", LANGUAGE=" + sess["LANGUAGE"] if sess.get("LANGUAGE") else "",
            ("  At your next sign-in: %s." % langdata.native(self.saved[0])) if self.saved[0] != now else ""))
        ok, text = language.signin_step()
        tw.say(self.signin, "" if ok else text, "warn")
        self.undo.setEnabled(language.previous() is not None)
        self.fill_rows()
        self.fill_files()
        self.fill_system()

    def fill_rows(self):
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, n in enumerate(self.pending):
            self.rows.addWidget(self._row(i, n))
        dirty = self.pending != self.saved
        self.save.setEnabled(dirty)
        self.cancel_btn.setVisible(dirty)

    def _row(self, i, n):
        w = QWidget()
        w.setObjectName("langrow")
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 2, 0, 2)
        e = langdata.entry(n)
        name = QLabel(e.label() if e else n)
        name.setMinimumWidth(380)
        h.addWidget(name)
        tag = QLabel("Display language" if i == 0 else "")
        tag.setObjectName("dim")
        tag.setMinimumWidth(130)
        h.addWidget(tag)
        for text, tip, fn, ok in (("↑", "Move up", lambda _c=False, i=i: self.move(i, -1), i > 0),
                                  ("↓", "Move down", lambda _c=False, i=i: self.move(i, 1),
                                   i < len(self.pending) - 1),
                                  ("Remove", "Remove from the list", lambda _c=False, i=i: self.remove(i),
                                   i > 0 or len(self.pending) > 1)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setAccessibleName("%s %s" % (tip, langdata.english(n)))
            b.setEnabled(ok)
            b.clicked.connect(fn)
            h.addWidget(b)
        h.addStretch(1)
        return w

    def fill_files(self):
        while self.files.count():
            w = self.files.takeAt(0).widget()
            if w:
                w.deleteLater()
        ok, why = language.installer_support()
        for n in language.installed():
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 1, 0, 1)
            lab = QLabel(langdata.entry(n).label() if langdata.entry(n) else n)
            lab.setMinimumWidth(380)
            h.addWidget(lab)
            b = QPushButton("Uninstall…")
            b.setAccessibleName("Uninstall %s" % langdata.english(n))
            reasons = language.in_use(n)
            b.setEnabled(ok and not reasons)
            b.setToolTip(("In use: " + "; ".join(reasons)) if reasons else why)
            b.clicked.connect(lambda _c=False, n=n: self.ask_files("remove", n))
            h.addWidget(b)
            used = QLabel(("in use: " + reasons[0]) if reasons else "")
            used.setObjectName("dim")
            h.addWidget(used)
            h.addStretch(1)
            self.files.addWidget(w)
        tw.say(self.files_note, "" if ok else why, "dim")

    def fill_system(self):
        cur = region.system_values()
        lang = langdata.base(cur.get("LANG", "")) or "C"
        self.system.setText("The sign-in screen and users without their own choice use: %s (LANG=%s)." % (
            langdata.native(lang), cur.get("LANG", "not set")))
        want = self.saved[0]
        self.use_system.setText("Use %s for them too…" % langdata.native(want))
        self.use_system.setEnabled(bool(cur) and want != lang and want in language.installed())
        self.restore.setEnabled(bool(region.previous_language()))

    # ---- display language + list
    def pick_display(self, _i=None):
        n = self.display.currentData()
        self.display.setCurrentIndex(self.display.findData(self.saved[0]))
        if not n or n == self.saved[0]:
            return
        self._ask_list([n] + [x for x in self.saved if x != n])

    def move(self, i, d):
        j = i + d
        self.pending[i], self.pending[j] = self.pending[j], self.pending[i]
        self.fill_rows()

    def remove(self, i):
        del self.pending[i]
        self.fill_rows()

    def cancel_list(self):
        self.pending = list(self.saved)
        self.fill_rows()

    def ask_save(self):
        self._ask_list(list(self.pending))

    def _ask_list(self, new):
        try:
            p = language.plan_preferred(new)
        except language.LanguageError as e:
            tw.say(self.note, "Not changed: %s" % e, "err")
            return
        if p["same"]:
            tw.say(self.note, "Nothing to change.", "ok")
            return
        ok, text = language.signin_step()
        self.confirm.ask("Change your languages at the next sign-in?\n%s" % "\n".join(p["changes"]),
                         lambda: self._apply_list(new), yes="Change at next sign-in",
                         red="" if ok else text)

    def _apply_list(self, new):
        tw.say(self.note, "Saving…", "dim")
        language.set_preferred(new, controls.if_alive(self, lambda err: self._answered(
            err, "Saved. Sign out and in again to use it. \"Undo the last change\" puts the old one back.")))

    def ask_undo(self):
        prev = language.previous() or {}
        self.confirm.ask("Put back your languages as they were before the last change (%s)?" % prev.get("what", "?"),
                         self._do_undo, yes="Undo")

    def _do_undo(self):
        language.undo(controls.if_alive(self, lambda err: self._answered(err, "Put back. It takes effect at the next sign-in.")))

    def _answered(self, err, ok_text):
        self.fill()
        tw.say(self.note, ("Not changed: %s" % err) if err else ok_text, "err" if err else "ok")
        self.done.emit()

    # ---- adding a language
    def toggle_add(self):
        self.add.setVisible(not self.add.isVisible())
        if self.add.isVisible():
            if not self.list.count():
                self.filter_add("")
            self.search.setFocus()

    def filter_add(self, text):
        self.list.clear()
        inst = set(language.installed())
        for e in langdata.search(text, self.entries):
            it = QListWidgetItem(e.label() + ("   (installed)" if e.name in inst else ""))
            it.setData(Qt.ItemDataRole.UserRole, e.name)
            it.setToolTip(e.full)
            self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)
        else:
            self.picked_add()

    def selected(self):
        it = self.list.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def picked_add(self):
        n = self.selected()
        inst = n in language.installed() if n else False
        ok, why = language.installer_support()
        self.add_one.setEnabled(bool(n) and inst and n not in self.pending)
        self.install.setEnabled(bool(n) and not inst and ok)
        if not n:
            tw.say(self.add_note, "No language matches.", "dim")
        elif inst:
            tw.say(self.add_note, "Installed. " + ("Already in your list." if n in self.pending else
                                                  "Add it to your preferred languages."), "dim")
        else:
            tw.say(self.add_note, ("Not installed yet: App Installer generates it and adds its language support "
                                   "(translations, fonts, spelling) after you confirm." if ok else why), "dim")
        self.show_keyboards(n)

    def add_to_list(self):
        n = self.selected()
        if n and n not in self.pending:
            self.pending.append(n)
            self.fill_rows()
            tw.say(self.add_note, "%s is in the list: press \"Save for the next sign-in\"." % langdata.english(n), "ok")
            self.picked_add()

    def show_keyboards(self, n):
        self.added = n
        if not n:
            self.keyboards.hide()
            return
        import keyboard
        lays = keyboard.for_language(n)
        if not lays:
            self.keyboards.hide()
            return
        names = ", ".join(x["name"] for x in lays[:4]) + (" …" if len(lays) > 4 else "")
        self.keyboards.setText("Keyboards for %s: %s  ›" % (langdata.language_english(n), names))
        self.keyboards.show()

    def open_keyboards(self):
        if not self.added:
            return
        self.win.open_page("keyboard-layouts")
        w = self.win.widget_for("keyboard-layouts")
        if w is not None and hasattr(w.control, "offer_language"):
            w.control.offer_language(self.added)

    # ---- language files (App Installer)
    def ask_files(self, op, n=None):
        n = n or self.selected()
        if not n:
            return
        note = self.add_note if op == "add" else self.files_note
        tw.say(note, "Asking App Installer what it would do…", "dim")
        self.job = tw.Job(language.install_plan_full, op, n,
                          done=lambda plan: self._plan_ready(op, n, plan),
                          failed=lambda text: tw.say(note, "Not possible: %s" % text, "err"))

    def _plan_ready(self, op, n, plan):
        note = self.add_note if op == "add" else self.files_note
        tw.say(note, "", "dim")
        if plan.get("nothing"):
            tw.say(note, "\n".join(plan["lines"]), "dim")
            return
        verb = "Install" if op == "add" else "Remove"
        e = langdata.entry(n)
        red = [] if op == "add" else ["Programs lose this language's translations and formats."]
        if plan.get("remove"):
            red.append("These packages are removed: %s." % ", ".join(plan["remove"]))
        self.confirm.ask("%s %s with App Installer?\n%s" % (verb, e.label() if e else n, "\n".join(plan["lines"])),
                         lambda: self._run_files(op, n, plan.get("remove") or ()), yes=verb, red=" ".join(red))
        self.confirm.setFocus()

    def _run_files(self, op, n, accept=()):
        note = self.add_note if op == "add" else self.files_note
        why = language.sysdbus.gate()
        if why:
            tw.say(note, "Not changed: %s" % why, "err")
            self.done.emit()
            return
        cmd = language.install_cmd(op, n, run=True, accept=accept)
        tw.say(note, "App Installer is working (it asks for your password)…", "dim")
        p = QProcess(self)
        self.proc = p

        def finished(code, _status):
            err = bytes(p.readAllStandardError()).decode(errors="replace").strip()
            out = bytes(p.readAllStandardOutput()).decode(errors="replace")
            if code == 3:                                  # the plan changed: more removals to accept first
                last = (language.json_lines(out) or [{}])[-1]
                more = list((last.get("unaccepted") or {}).get("remove") or [])
                tw.say(note, "", "dim")
                self.confirm.ask("App Installer has to remove more than it said:\n%s" % "\n".join(
                                     last.get("red") or ["Remove: %s" % x for x in more]),
                                 lambda: self._run_files(op, n, list(accept) + more), yes="Remove them",
                                 red="These packages are removed: %s." % ", ".join(more))
                self.confirm.setFocus()
                return
            langdata.forget_installed()
            store.log_change("language files", op, n, " ".join(cmd))
            pend = list(self.pending)
            self.fill()
            if code == 0 and op == "add":
                self.pending = [x for x in pend if x in language.installed()] + \
                    ([n] if n not in pend and n in language.installed() else [])
                self.fill_rows()
                self.filter_add(self.search.text())
            tw.say(note, ("Done: %s %s. %s" % (langdata.english(n), "installed" if op == "add" else "removed",
                                               "It is in your list: press \"Save for the next sign-in\"."
                                               if op == "add" else "")) if code == 0 else
                   "Not changed: %s" % language.failure(code, out, err), "ok" if code == 0 else "err")
            self.done.emit()
        p.finished.connect(finished)
        p.start(cmd[0], cmd[1:])

    # ---- system language
    def ask_system(self):
        n = self.saved[0]
        try:
            new = region.wanted_language(n)
        except region.RegionError as e:
            tw.say(self.sys_note, "Not possible: %s" % e, "err")
            return
        cur = region.system_values()
        changes = ["%s: %s → %s" % (k, cur.get(k, "(not set)"), new.get(k)) for k in sorted(new)
                   if new.get(k) != cur.get(k)]
        self.confirm.ask("%s\n%s" % (region.CONFIRM_LANG, "\n".join(changes)), self._do_system,
                         yes="Change for everyone", red="Every user without their own language and the sign-in "
                                                         "screen change. \"Restore previous\" puts it back.")

    def _sys_answered(self, err, text):
        tw.say(self.sys_note, ("Not changed: %s" % err) if err else text, "err" if err else "ok")
        self.fill_system()
        self.done.emit()

    def _do_system(self):
        why = language.sysdbus.gate()
        try:
            if why:
                raise region.RegionError(why)
            region.set_system_language(self.saved[0], self._sys_answered)     # systemd-localed, polkit asks
        except region.RegionError as e:
            self._sys_answered(str(e), None)

    def ask_restore(self):
        prev, cur = region.previous_language(), region.system_values()
        self.confirm.ask("Put the sign-in screen's language back to %s (LANG=%s; now %s)?" % (
            langdata.native(prev.get("LANG", "C")), prev.get("LANG", "?"), cur.get("LANG", "?")),
            self._do_restore, yes="Restore")

    def _do_restore(self):
        why = language.sysdbus.gate()
        try:
            if why:
                raise region.RegionError(why)
            region.restore_language(self._sys_answered)
        except region.RegionError as e:
            self._sys_answered(str(e), None)

