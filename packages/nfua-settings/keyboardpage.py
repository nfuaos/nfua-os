"""Time & language > Keyboard: the widget. Back end: keyboard.py (same rules as Welcome's keyboard step).

    Keyboards           the session's layouts (up to 4): move, remove; dead-key hint beside each
    Add a keyboard      every XKB layout and variant, searchable; offer_language(locale) shows that
                        language's keyboards first (the Language page links here after adding a language)
    Third-level key     AltGr chooser (lv3: options); kept only through the system default (note)
    Compose key         compose: options
    Switch key          only when no other layout switcher runs; else says which one does it
    Apply               plan shown and asked first (red lines for take-over / system default), Undo
"""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QPushButton, QVBoxLayout, QWidget)

import controls
import keyboard
import langdata
import store
import tlwidgets as tw


class KeyboardWidget(QWidget):
    done = pyqtSignal()                 # a change was answered and the page shows the new state (tests)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.job = None
        self.st = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        lay.addWidget(tw.label("Keyboards", "header"))
        lay.addWidget(tw.label("The keyboard layouts you switch between (up to four). Layouts marked \"dead keys\" "
                               "type accents in two strokes (´ then e = é); AltGr reaches the third level.", "dim"))
        self.rows = QVBoxLayout()
        self.rows.setSpacing(2)
        lay.addLayout(self.rows)
        self.rows_note = tw.label("", "dim")
        lay.addWidget(self.rows_note)
        row = QHBoxLayout()
        self.add_btn = QPushButton("+  Add a keyboard")
        self.add_btn.clicked.connect(self.toggle_add)
        row.addWidget(self.add_btn)
        row.addStretch(1)
        lay.addLayout(row)

        self.add = QWidget()
        al = QVBoxLayout(self.add)
        al.setContentsMargins(0, 6, 0, 6)
        self.offer = tw.label("", "dim")
        al.addWidget(self.offer)
        self.search = QLineEdit()
        self.search.setObjectName("textitem")
        self.search.setPlaceholderText("Type a layout, language or country (e.g. German, intl, dead keys)")
        self.search.setFixedWidth(420)
        self.search.textChanged.connect(self.filter_add)
        al.addWidget(self.search)
        self.list = QListWidget()
        self.list.setObjectName("listedit")
        self.list.setFixedSize(520, 240)
        self.list.currentItemChanged.connect(lambda *_a: self.picked())
        self.list.itemDoubleClicked.connect(lambda *_a: self.add_one())
        al.addWidget(self.list)
        arow = QHBoxLayout()
        self.add_ok = QPushButton("Add")
        self.add_ok.clicked.connect(self.add_one)
        arow.addWidget(self.add_ok)
        arow.addStretch(1)
        al.addLayout(arow)
        self.add.hide()
        lay.addWidget(self.add)

        lay.addSpacing(16)
        lay.addWidget(tw.label("Special keys", "header"))
        lay.addWidget(QLabel("Third-level key (AltGr)"))
        self.lv3 = controls.Combo()
        self.lv3.setStyleSheet("QComboBox { min-width:380px; max-width:380px; }")
        self.lv3.activated.connect(self.changed)
        lay.addWidget(self.lv3, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(tw.label("Most European layouts already use Right Alt as AltGr; this adds it to layouts "
                               "that lack one (English (US) has none).", "dim"))
        lay.addSpacing(6)
        lay.addWidget(QLabel("Compose key"))
        self.compose = controls.Combo()
        self.compose.setStyleSheet("QComboBox { min-width:380px; max-width:380px; }")
        self.compose.activated.connect(self.changed)
        lay.addWidget(self.compose, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(tw.label("Compose, then two keys: ' e = é, o \" = ö, - - - = —.", "dim"))
        lay.addSpacing(6)
        lay.addWidget(QLabel("Switch between keyboards"))
        self.switch = controls.Combo()
        self.switch.setStyleSheet("QComboBox { min-width:380px; max-width:380px; }")
        self.switch.activated.connect(self.changed)
        lay.addWidget(self.switch, 0, Qt.AlignmentFlag.AlignLeft)
        self.switch_note = tw.label("", "dim")
        lay.addWidget(self.switch_note)

        lay.addSpacing(10)
        self.system = QCheckBox("Also the system default (sign-in screen and new users; asks for the administrator "
                                "password)")
        self.system.toggled.connect(self.changed)
        lay.addWidget(self.system)
        row = QHBoxLayout()
        row.setContentsMargins(0, 8, 0, 0)
        self.apply_btn = QPushButton("Apply…")
        self.apply_btn.clicked.connect(self.ask_apply)
        self.reset = QPushButton("Cancel")
        self.reset.clicked.connect(self.fill)
        self.undo_btn = QPushButton("Undo the last change")
        self.undo_btn.clicked.connect(self.ask_undo)
        for b in (self.apply_btn, self.reset, self.undo_btn):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.confirm = tw.Confirm()
        lay.addWidget(self.confirm)
        self.note = tw.label("", "dim")
        lay.addWidget(self.note)
        self.tools = tw.label("", "warn")
        lay.addWidget(self.tools)
        lay.addWidget(tw.label("Stored in: xfconf channel keyboard-layout (XkbLayout, XkbVariant, XkbOptions/Group, "
                               "XkbOptions/Compose)  ·  now: setxkbmap  ·  system default: localectl  ·  backup: %s"
                               % store.tilde(keyboard.backup_file()), "stored"))
        self.entries = keyboard.all_entries()
        self.fill()

    # ---- reading
    def fill(self):
        self.confirm.cancel()
        self.st = keyboard.now()
        s = self.st["session"]
        self.pending = list(zip(s["layouts"], s["variants"]))
        self.fill_rows()
        cat = keyboard.catalog()
        for box, group, cur in ((self.lv3, "lv3", self.st["lv3"]), (self.compose, "compose", self.st["compose"])):
            box.clear()
            box.addItem("Keep as it is (%s)" % ("from the layout" if not cur and group == "lv3" else
                                                 keyboard.option_name(cur)), keyboard.KEEP)
            box.addItem("None" if group == "compose" else "None of its own (the layout decides)", keyboard.NONE)
            for o, t in cat[group]:
                box.addItem(t, o)
            box.setCurrentIndex(0)
        self.switch.clear()
        others = self.st["other_switcher"]
        self.switch.addItem("Keep as it is (%s)" % (
            ", ".join(o["name"] for o in others) if others else keyboard.option_name(self.st["switch"])), keyboard.KEEP)
        if not others:
            self.switch.addItem("None", keyboard.NONE)
            for o, t in cat["grp"]:
                self.switch.addItem(t, o)
        self.switch.setEnabled(not others)
        tw.say(self.switch_note, ("%s already switches keyboards, so Settings adds no switch key of its own." %
                                  ", ".join(o["name"] for o in others)) if others else "", "dim")
        self.system.blockSignals(True)
        self.system.setChecked(False)
        self.system.blockSignals(False)
        tools = self.st["tools"]
        tw.say(self.tools, ("Also set at sign-in by: %s." % ", ".join(t["name"] for t in tools)) if tools else "", "warn")
        self.undo_btn.setEnabled(keyboard.previous() is not None)
        if not s["ok"]:
            tw.say(self.rows_note, "The keyboards of this session cannot be read: %s" % (s["error"] or "setxkbmap"), "err")
        self.changed()

    def fill_rows(self):
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, (lid, var) in enumerate(self.pending):
            self.rows.addWidget(self._row(i, lid, var))
        self.add_btn.setEnabled(len(self.pending) < 4)

    def _row(self, i, lid, var):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 2, 0, 2)
        name = QLabel(keyboard.name(lid, var))
        name.setMinimumWidth(360)
        h.addWidget(name)
        hint = keyboard.dead_keys(lid, var)
        tag = QLabel("" if hint.lower() in keyboard.name(lid, var).lower() else hint)
        tag.setObjectName("dim")
        tag.setMinimumWidth(130)
        h.addWidget(tag)
        n = len(self.pending)
        for text, tip, fn, ok in (("↑", "Move up", lambda _c=False, i=i: self.move(i, -1), i > 0),
                                  ("↓", "Move down", lambda _c=False, i=i: self.move(i, 1), i < n - 1),
                                  ("Remove", "Remove", lambda _c=False, i=i: self.remove(i), n > 1)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setAccessibleName("%s %s" % (tip, keyboard.name(lid, var)))
            b.setEnabled(ok)
            b.clicked.connect(fn)
            h.addWidget(b)
        h.addStretch(1)
        return w

    def move(self, i, d):
        self.pending[i], self.pending[i + d] = self.pending[i + d], self.pending[i]
        self.fill_rows()
        self.changed()

    def remove(self, i):
        del self.pending[i]
        self.fill_rows()
        self.changed()

    # ---- adding
    def toggle_add(self):
        self.add.setVisible(not self.add.isVisible())
        if self.add.isVisible():
            if not self.list.count():
                self.filter_add(self.search.text())
            self.search.setFocus()

    def offer_language(self, locale):
        """From the Language page: show the keyboards of that language first."""
        self.lang = locale
        self.add.show()
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.filter_add("")

    def filter_add(self, text):
        self.list.clear()
        lang = getattr(self, "lang", None)
        pool = keyboard.for_language(lang, limit=200) if lang and not text else self.entries
        tw.say(self.offer, ("Keyboards for %s (type to search all of them):" % langdata.language_english(lang))
               if lang and not text else "", "dim")
        for x in keyboard.search(text, pool):
            extra = x["dead"] and x["dead"].lower() not in x["name"].lower()
            it = QListWidgetItem(x["name"] + ("   — " + x["dead"] if extra else ""))
            it.setData(Qt.ItemDataRole.UserRole, (x["layout"], x["variant"]))
            it.setToolTip("%s%s" % (x["layout"], ("(%s)" % x["variant"]) if x["variant"] else ""))
            self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)
        self.picked()

    def picked(self):
        it = self.list.currentItem()
        v = it.data(Qt.ItemDataRole.UserRole) if it else None
        self.add_ok.setEnabled(bool(v) and tuple(v) not in self.pending and len(self.pending) < 4)

    def add_one(self):
        it = self.list.currentItem()
        if not it:
            return
        v = tuple(it.data(Qt.ItemDataRole.UserRole))
        if v in self.pending or len(self.pending) >= 4:
            return
        self.pending.append(v)
        self.fill_rows()
        self.picked()
        self.changed()

    # ---- the plan
    def choice(self):
        return {"layouts": [a for a, _b in self.pending], "variants": [b for _a, b in self.pending],
                "lv3": self.lv3.currentData(), "compose": self.compose.currentData(),
                "switch": self.switch.currentData(), "system": self.system.isChecked()}

    def changed(self, *_a):
        try:
            p = keyboard.plan(self.choice(), self.st)
        except keyboard.KeyboardError as e:
            self.apply_btn.setEnabled(False)
            tw.say(self.note, str(e), "err")
            return
        dirty = bool(p["changes"]) or p["system"]
        self.apply_btn.setEnabled(dirty and self.st["session"]["ok"])
        self.reset.setVisible(dirty)
        tw.say(self.note, "\n".join(p["notes"]) if dirty else "", "dim")
        return p

    def ask_apply(self):
        p = self.changed()
        if not p:
            return
        self.confirm.ask("Change the keyboards?\n%s\n\nSteps:\n%s" % (
            "\n".join(p["changes"]) or "(the same keyboards, as the system default)",
            "\n".join("• " + s["what"] for s in p["steps"])), self.do_apply, yes="Apply", red="\n".join(p["red"]))

    def do_apply(self):
        tw.say(self.note, "Applying…", "dim")
        self.apply_btn.setEnabled(False)
        self.job = tw.Job(keyboard.apply, self.choice(), self.st, done=self._applied,
                          failed=lambda t: self._applied({"ok": False, "done": [], "failed": [{"what": "", "error": t}]}))

    def _applied(self, res):
        self.fill()
        if res["ok"]:
            tw.say(self.note, "Done: %s." % "; ".join(res["done"]), "ok")
        else:
            f = res["failed"][0]
            tw.say(self.note, "Not finished: %s%s%s" % (f["what"], ": " if f["what"] else "", f["error"]), "err")
        self.done.emit()

    def ask_undo(self):
        self.confirm.ask("Put the keyboards back as they were before the last change?", self.do_undo, yes="Undo")

    def do_undo(self):
        self.job = tw.Job(keyboard.undo, done=self._applied,
                          failed=lambda t: self._applied({"ok": False, "done": [], "failed": [{"what": "", "error": t}]}))
