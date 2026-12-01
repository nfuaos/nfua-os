"""Devices > Keyboard shortcuts: every global key binding, reviewed and changed (shortcuts.py is the back end).

    list      four groups: shortcuts that start programs, window manager keys (both editable), keys our
              own programs hold (read-only, owner shown), bindings set in other programs (review only)
    edit      double-click / Enter / Change…: press the new keys (Esc cancels the recording), change the
              command or the window action, Remove; every combination is checked against everything,
              the program-held keys included, before it can be taken
    Apply     writes the live channel and ~/.config/nfua/settings/hotkeys.json together, only on the click;
              nothing is written before. Cancel drops what was not applied
    Restore   this shell's defaults (apply-hotkeys.sh), your changes kept in a backup
    Export    the whole list as text on the clipboard
"""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                             QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import look
import shortcuts
import store

GROUPS = (("commands", "Shortcuts that start programs"), ("wm", "Window manager keys"),
          ("held", "Keys held by the shell's own programs (read-only)"), ("review", "Set in other programs (review only)"))
QT_KEYS = {Qt.Key.Key_Escape: "Escape", Qt.Key.Key_Tab: "Tab", Qt.Key.Key_Backtab: "Tab", Qt.Key.Key_Return: "Return", Qt.Key.Key_Enter: "KP_Enter",
           Qt.Key.Key_Space: "space", Qt.Key.Key_Delete: "Delete", Qt.Key.Key_Insert: "Insert", Qt.Key.Key_Home: "Home",
           Qt.Key.Key_End: "End", Qt.Key.Key_PageUp: "Page_Up", Qt.Key.Key_PageDown: "Page_Down", Qt.Key.Key_Left: "Left",
           Qt.Key.Key_Right: "Right", Qt.Key.Key_Up: "Up", Qt.Key.Key_Down: "Down", Qt.Key.Key_Print: "Print",
           Qt.Key.Key_Pause: "Pause", Qt.Key.Key_ScrollLock: "Scroll_Lock", Qt.Key.Key_Menu: "Menu",
           Qt.Key.Key_Backspace: "BackSpace", Qt.Key.Key_QuoteLeft: "grave", Qt.Key.Key_Comma: "comma",
           Qt.Key.Key_Period: "period", Qt.Key.Key_Slash: "slash", Qt.Key.Key_Minus: "minus", Qt.Key.Key_Equal: "equal",
           Qt.Key.Key_Semicolon: "semicolon", Qt.Key.Key_Apostrophe: "apostrophe", Qt.Key.Key_BracketLeft: "bracketleft",
           Qt.Key.Key_BracketRight: "bracketright", Qt.Key.Key_Backslash: "backslash",
           Qt.Key.Key_VolumeUp: "XF86AudioRaiseVolume", Qt.Key.Key_VolumeDown: "XF86AudioLowerVolume",
           Qt.Key.Key_VolumeMute: "XF86AudioMute"}
MODIFIER_KEYS = (Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta, Qt.Key.Key_Super_L,
                 Qt.Key.Key_Super_R, Qt.Key.Key_AltGr)


def key_name(e):
    """The X key name of a key press ('a', 'F5', 'Page_Up'), or None for a modifier alone."""
    k = e.key()
    if k in MODIFIER_KEYS:
        return None
    if k in QT_KEYS:
        return QT_KEYS[k]
    if Qt.Key.Key_A <= k <= Qt.Key.Key_Z:
        return chr(ord("a") + k - Qt.Key.Key_A)
    if Qt.Key.Key_0 <= k <= Qt.Key.Key_9:
        return chr(ord("0") + k - Qt.Key.Key_0)
    if Qt.Key.Key_F1 <= k <= Qt.Key.Key_F35:
        return "F%d" % (k - Qt.Key.Key_F1 + 1)
    t = e.text()
    return t if t and t.isprintable() and not t.isspace() else None


def mods_of(e):
    m = e.modifiers()
    out = []
    if m & Qt.KeyboardModifier.ControlModifier:
        out.append("Ctrl")
    if m & Qt.KeyboardModifier.MetaModifier:
        out.append("Win")
    if m & Qt.KeyboardModifier.AltModifier:
        out.append("Alt")
    if m & Qt.KeyboardModifier.ShiftModifier:
        out.append("Shift")
    return out


class Recorder(QLineEdit):
    """Press the keys: the field shows them; Esc alone cancels the recording (the old keys stay)."""
    recorded = pyqtSignal(str)          # GTK accel ('<Primary><Alt>t')

    def __init__(self, accel=""):
        super().__init__()
        self.setObjectName("textitem")
        self.setReadOnly(True)
        self.accel = accel
        self.setPlaceholderText("Click here, then press the keys")
        self.setText(shortcuts.shown(accel) if accel else "")

    def event(self, e):
        from PyQt6.QtCore import QEvent
        if e.type() == QEvent.Type.KeyPress and e.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            self.keyPressEvent(e)                       # Tab is a key to record here, not "next field"
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        name = key_name(e)
        mods = mods_of(e)
        if name == "Escape" and not mods:
            self.setText(shortcuts.shown(self.accel) if self.accel else "")
            self.clearFocus()
            return
        if name is None:
            self.setText("+".join(mods) + "+…" if mods else "")
            return
        self.accel = shortcuts.make_accel(mods, name)
        self.setText(shortcuts.shown(self.accel))
        self.recorded.emit(self.accel)

    def keyReleaseEvent(self, e):
        if not e.modifiers() and self.accel:
            self.setText(shortcuts.shown(self.accel))


class EditDialog(QDialog):
    """Change one shortcut (or add one): keys, what it runs, Remove."""

    def __init__(self, parent, row=None, pending=None):
        super().__init__(parent)
        self.row, self.pending, self.result_ = row, pending, None
        self.setWindowTitle("Change a shortcut" if row else "Add a shortcut")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.addWidget(QLabel("Keys"))
        self.rec = Recorder(row["accel"] if row else "")
        self.rec.recorded.connect(self.check)
        lay.addWidget(self.rec)
        self.kind = QComboBox()
        self.kind.addItem("Start a program", "commands")
        self.kind.addItem("A window manager action", "wm")
        if row:
            self.kind.setCurrentIndex(0 if row["group"] == "commands" else 1)
            self.kind.setEnabled(False)
        lay.addSpacing(8)
        lay.addWidget(QLabel("It does"))
        lay.addWidget(self.kind)
        self.command = QLineEdit(row["run"] if row and row["group"] == "commands" else "")
        self.command.setObjectName("textitem")
        self.command.setPlaceholderText("The command, e.g. /usr/bin/xdg-open https://example.org")
        self.action = QComboBox()
        for a in shortcuts.WM_ACTIONS:
            self.action.addItem(shortcuts.WM_WORDS[a], a)
        if row and row["group"] == "wm" and row["run"] in shortcuts.WM_ACTIONS:
            self.action.setCurrentIndex(shortcuts.WM_ACTIONS.index(row["run"]))
        lay.addWidget(self.command)
        lay.addWidget(self.action)
        self.kind.currentIndexChanged.connect(self._kind)
        self._kind()
        self.msg = QLabel("")
        self.msg.setObjectName("err")
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        row_ = QHBoxLayout()
        if row:
            self.remove = QPushButton("Remove")
            self.remove.clicked.connect(self._remove)
            row_.addWidget(self.remove)
        row_.addStretch(1)
        self.ok = QPushButton("OK")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._ok)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row_.addWidget(self.ok)
        row_.addWidget(cancel)
        lay.addLayout(row_)
        self.resize(560, 300)
        self.check(self.rec.accel)

    def _kind(self):
        cmd = self.kind.currentData() == "commands"
        self.command.setVisible(cmd)
        self.action.setVisible(not cmd)

    def path(self):
        root = shortcuts.CMD if self.kind.currentData() == "commands" else shortcuts.WM
        return root + self.rec.accel if self.rec.accel else ""

    def check(self, accel):
        """Who has these keys already (pending changes counted): the message, and OK only when free."""
        if not accel:
            self.msg.setText("")
            self.ok.setEnabled(False)
            return []
        mine = self.row["path"] if self.row else ""
        hits = [r for r in self.pending.conflicts(accel) if not (mine and r["path"] == mine)]
        self.msg.setText("" if not hits else "%s is already used: %s (%s). Choose other keys, or remove that "
                         "shortcut first." % (shortcuts.shown(accel), hits[0]["what"], hits[0]["source"]))
        self.ok.setEnabled(not hits)
        return hits

    def _ok(self):
        if self.kind.currentData() == "commands" and not self.command.text().strip():
            self.msg.setText("Type the command this shortcut runs.")
            return
        val = self.command.text().strip() if self.kind.currentData() == "commands" else self.action.currentData()
        self.result_ = ("set", self.row["path"] if self.row else "", self.path(), val)
        self.accept()

    def _remove(self):
        self.result_ = ("remove", self.row["path"], "", "")
        self.accept()


class Pending:
    """The changes made in the window, not applied yet, laid over the live rows."""

    def __init__(self, page):
        self.page = page
        self.sets, self.removed = {}, []

    def any(self):
        return bool(self.sets or self.removed)

    def clear(self):
        self.sets, self.removed = {}, []

    def view(self):
        """The live values with the pending changes laid over them."""
        cur = dict(self.page.live)
        for p in self.removed:
            cur.pop(p, None)
        cur.update(self.sets)
        return cur

    def conflicts(self, accel):
        return shortcuts.conflicts(accel, cur=self.view())

    def take(self, res):
        kind, old, new, val = res
        if kind == "remove" or (old and new != old):
            self.sets.pop(old, None)
            if old in self.page.live and old not in self.removed:
                self.removed.append(old)
        if kind == "set":
            if new in self.removed:
                self.removed.remove(new)
            if self.page.live.get(new) != val:
                self.sets[new] = val
            else:
                self.sets.pop(new, None)


class ShortcutsWidget(QWidget):
    applied = pyqtSignal()              # after Apply / Restore wrote and the list was read again (tests)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.live = {}
        self.pending = Pending(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.search = QLineEdit()
        self.search.setObjectName("textitem")
        self.search.setPlaceholderText("Search by keys, program or action")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        lay.addWidget(self.search)
        bar = QHBoxLayout()
        self.add_btn = QPushButton("Add a shortcut")
        self.add_btn.clicked.connect(self.add)
        self.change_btn = QPushButton("Change…")
        self.change_btn.clicked.connect(lambda: self.edit(self.tree.currentItem()))
        self.export_btn = QPushButton("Export list")
        self.export_btn.clicked.connect(self.export)
        self.restore_btn = QPushButton("Restore defaults")
        self.restore_btn.clicked.connect(self.restore)
        for b in (self.add_btn, self.change_btn, self.export_btn, self.restore_btn):
            bar.addWidget(b)
        bar.addStretch(1)
        lay.addLayout(bar)
        self.tree = QTreeWidget()
        self.tree.setObjectName("shortcuts")
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Keys", "What it does", "Where it comes from"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setMinimumHeight(560)
        h = self.tree.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        h.resizeSection(0, 210)
        h.resizeSection(2, 250)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tree.itemActivated.connect(lambda it, _c: self.edit(it))
        self.tree.currentItemChanged.connect(lambda *_a: self._buttons())
        look.styled(self.tree, "QTreeWidget#shortcuts { background:%(s_bg)s; border:1px solid %(s_popup_border)s; outline:0; }"
                               "QTreeWidget#shortcuts::item { padding:5px 4px; }"
                               "QTreeWidget#shortcuts::item:selected { background:%(s_popup_hover)s; color:%(s_text)s; }"
                               "QHeaderView::section { background:%(s_nav)s; color:%(s_dim)s; border:none; padding:4px 6px; }")
        lay.addWidget(self.tree)
        self.message = QLabel("")
        self.message.setObjectName("ok")
        self.message.setWordWrap(True)
        lay.addWidget(self.message)
        bar2 = QHBoxLayout()
        bar2.addStretch(1)
        self.apply_btn = QPushButton("Apply")
        self.apply_btn.clicked.connect(self.apply)
        self.cancel_btn = QPushButton("Cancel changes")
        self.cancel_btn.clicked.connect(self.cancel)
        bar2.addWidget(self.apply_btn)
        bar2.addWidget(self.cancel_btn)
        lay.addLayout(bar2)
        stored = QLabel("Stored: the live Xfce channel xfce4-keyboard-shortcuts; your changes also in "
                        "~/.config/nfua/settings/hotkeys.json (replayed after %s, "
                        "this shell's defaults). Nothing is written before Apply." % store.tilde(shortcuts.SCRIPT()))
        stored.setObjectName("stored")
        stored.setWordWrap(True)
        lay.addWidget(stored)
        self.reload()

    # ---- the list
    def reload(self):
        try:
            self.live = shortcuts.live()
        except shortcuts.ShortcutError as e:
            self.live = {}
            self._say(str(e), False)
        self.fill()

    def fill(self):
        self.tree.clear()
        cur = self.pending.view()
        try:
            all_rows = shortcuts.rows(cur)
        except shortcuts.ShortcutError as e:
            self._say(str(e), False)
            all_rows = []
        self.rows = all_rows
        for g, title in GROUPS:
            mine = [r for r in all_rows if r["group"] == g]
            if not mine:
                continue
            head = QTreeWidgetItem([title, "", ""])
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            f = head.font(0)
            f.setBold(True)
            head.setFont(0, f)
            head.setFirstColumnSpanned(True)
            self.tree.addTopLevelItem(head)
            head.setFirstColumnSpanned(True)
            for r in mine:
                src = r["source"]
                if r["path"] in self.pending.sets:
                    src = "changed, not applied yet"
                it = QTreeWidgetItem([r["keys"], r["what"], src])
                it.setData(0, Qt.ItemDataRole.UserRole, r)
                tip = r["run"] or r.get("why", "")
                for c in range(3):
                    it.setToolTip(c, tip)
                if not r["editable"]:
                    for c in range(3):
                        it.setForeground(c, QColor(look.K["s_dim"]))
                if r["path"] in self.pending.sets:
                    it.setForeground(2, QColor(look.K["s_warn"]))
                self.tree.addTopLevelItem(it)
        for p in self.pending.removed:
            it = QTreeWidgetItem([shortcuts.shown(p.rsplit("/", 1)[1]), shortcuts.describe(p, self.live.get(p, "")),
                                  "removed, not applied yet"])
            it.setForeground(2, QColor(look.K["s_warn"]))
            self.tree.addTopLevelItem(it)
        self.filter(self.search.text())
        self._buttons()

    def filter(self, text):
        words = [w for w in text.lower().split() if w]
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            r = it.data(0, Qt.ItemDataRole.UserRole)
            if r is None:
                it.setHidden(bool(words))
                continue
            hay = " ".join((r["keys"], r["what"], r["run"], r["source"])).lower()
            it.setHidden(not all(w in hay for w in words))

    def _buttons(self):
        it = self.tree.currentItem()
        r = it.data(0, Qt.ItemDataRole.UserRole) if it else None
        self.change_btn.setEnabled(bool(r and r["editable"]))
        self.apply_btn.setEnabled(self.pending.any())
        self.cancel_btn.setEnabled(self.pending.any())

    def _say(self, text, ok=True):
        self.message.setObjectName("ok" if ok else "err")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.setText(text)

    # ---- editing (nothing is written here: only Apply writes)
    def edit(self, it):
        r = it.data(0, Qt.ItemDataRole.UserRole) if it else None
        if not r or not r["editable"]:
            if r:
                self._say("%s is held by %s (%s): it is changed there, not here." % (r["keys"], r["source"], r.get("why")), False)
            return None
        return self._dialog(r)

    def add(self):
        return self._dialog(None)

    def _dialog(self, row):
        dlg = EditDialog(self, row, self.pending)
        self._dlg = dlg

        def done(code):
            if code and dlg.result_:
                self.pending.take(dlg.result_)
                self._say("Not applied yet: press Apply to make the change.", True)
                self.fill()
        dlg.finished.connect(done)
        dlg.open()
        return dlg

    def apply(self):
        """Only from the user's click."""
        if not self.pending.any():
            return
        try:
            line = shortcuts.apply(self.pending.sets, self.pending.removed)
        except shortcuts.ShortcutError as e:
            self._say(str(e), False)
            return
        self.pending.clear()
        self._say(line, True)
        self.reload()
        self.applied.emit()

    def cancel(self):
        self.pending.clear()
        self._say("The changes that were not applied are dropped.", True)
        self.fill()

    def restore(self):
        """Only from the user's click (a question first)."""
        from PyQt6.QtWidgets import QMessageBox
        box = QMessageBox(QMessageBox.Icon.Question, "Restore defaults",
                          "Put back this shell's shortcuts (apply-hotkeys.sh)? Your own changes are kept in a backup "
                          "copy of hotkeys.json.", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        self._box = box

        def answer(btn):
            if box.standardButton(btn) == QMessageBox.StandardButton.Yes:
                try:
                    line = shortcuts.restore_defaults()
                except shortcuts.ShortcutError as e:
                    self._say(str(e), False)
                    return
                self.pending.clear()
                self._say(line, True)
                self.reload()
                self.applied.emit()
        box.buttonClicked.connect(answer)
        box.open()
        return box

    def export(self):
        text = shortcuts.export_text(self.rows)
        QApplication.clipboard().setText(text)
        self._say("The whole list (%d shortcuts) is on the clipboard as text." % sum(1 for r in self.rows), True)
        return text
