"""The Registry Editor's dialogs, after the classic regedit: Edit String / Edit DWORD (32-bit)
Value / Edit QWORD (64-bit) Value / Edit Multi-String, Find, Add to Favorites, Remove Favorites,
the message boxes (with the guard reasons), the Changes list and the Import preview."""

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFontMetrics
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QDialog, QGroupBox, QHBoxLayout,
                             QLabel, QLineEdit, QListWidget, QPlainTextEdit, QPushButton, QRadioButton,
                             QStyle, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

import values as V
from values import Bad, Val


class Base(QDialog):
    def __init__(self, parent, title, look):
        super().__init__(parent)
        self.look = look
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.lay = QVBoxLayout(self)
        px = look.px
        self.lay.setContentsMargins(px(11), px(11), px(11), px(11))
        self.lay.setSpacing(px(6))

    def buttons(self, *specs):
        """specs: (text, role) role 'ok', 'cancel' or a callable. Returns the buttons."""
        row = QHBoxLayout()
        row.addStretch(1)
        out = []
        for text, role in specs:
            b = QPushButton(text)
            b.setMinimumWidth(self.look.px(75))
            if role == "ok":
                b.setDefault(True)
                b.clicked.connect(self.ok)
            elif role == "cancel":
                b.clicked.connect(self.reject)
            else:
                b.clicked.connect(role)
            row.addWidget(b)
            out.append(b)
        self.lay.addSpacing(self.look.px(4))
        self.lay.addLayout(row)
        return out

    def ok(self):
        self.accept()

    def error(self, text):
        message(self, self.windowTitle(), text, "warning", self.look)


# ------------------------------------------------------------------ message boxes
ICONS = {"warning": QStyle.StandardPixmap.SP_MessageBoxWarning, "error": QStyle.StandardPixmap.SP_MessageBoxCritical,
         "info": QStyle.StandardPixmap.SP_MessageBoxInformation, "question": QStyle.StandardPixmap.SP_MessageBoxQuestion}


class Message(Base):
    """A message box. kind "danger" = the red warning of a protected setting (red band and text,
    the error icon); confirm_word = the user must type that word before Yes works."""

    def __init__(self, parent, title, text, kind, look, buttons=(("OK", "ok"),), detail=None, default=None,
                 confirm_word=None):
        super().__init__(parent, title, look)
        px = look.px
        self.kind = kind
        if kind == "danger":
            band = QLabel("WARNING: this is a protected setting of this PC")
            band.setObjectName("dangerband")
            self.lay.addWidget(band)
            self.lay.addSpacing(px(4))
            kind = "error"
        row = QHBoxLayout()
        row.setSpacing(px(12))
        ic = QLabel()
        ic.setObjectName("msgicon")
        ic.setPixmap(QApplication.style().standardIcon(ICONS.get(kind, ICONS["info"])).pixmap(px(32), px(32)))
        row.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        t = QLabel(text)
        t.setObjectName("dangertext" if self.kind == "danger" else "msgtext")
        t.setTextFormat(Qt.TextFormat.PlainText)
        t.setWordWrap(True)
        t.setMinimumWidth(px(330))
        t.setMaximumWidth(px(460))
        t.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        col.addWidget(t)
        if detail:
            d = QLabel(detail)
            d.setObjectName("detail")
            d.setTextFormat(Qt.TextFormat.PlainText)     # value names like <Super>r are text, never markup
            d.setWordWrap(True)
            d.setMaximumWidth(px(460))
            col.addWidget(d)
        self.typed = None
        if confirm_word:
            col.addSpacing(px(6))
            ask = QLabel("To go on, type <b>%s</b> below:" % confirm_word.replace("&", "&amp;").replace("<", "&lt;"))
            ask.setTextFormat(Qt.TextFormat.RichText)
            col.addWidget(ask)
            self.typed = QLineEdit()
            self.typed.setObjectName("typed")
            col.addWidget(self.typed)
        self.confirm_word = confirm_word
        row.addLayout(col, 1)
        self.lay.addLayout(row)
        self.answer = None
        specs = []
        for label, ans in buttons:
            # clicked(bool) hands its `checked` flag to the first parameter: keep it out of `a`, or a real
            # click / Enter answers False instead of the button's word (only tests calling _done() worked)
            specs.append((label, (lambda _checked=False, a=ans: self._done(a))))
        bs = self.buttons(*specs)
        self.button = {}
        for (label, ans), b in zip(buttons, bs):
            self.button[ans] = b
            b.setDefault(ans == default if default else ans in ("ok", "yes"))
            if b.isDefault():
                b.setFocus()
        self.text = text
        if self.typed is not None:
            yes = self.button.get("yes")
            if yes is not None:
                yes.setEnabled(False)
                self.typed.textChanged.connect(lambda txt: yes.setEnabled(txt.strip() == confirm_word))
            self.typed.setFocus()

    def _done(self, ans):
        b = getattr(self, "button", {}).get(ans)
        if b is not None and not b.isEnabled():
            return                      # Yes before the confirmation word is typed
        self.answer = ans
        self.accept() if ans not in ("no", "cancel") else self.reject()


OPEN = []      # the message box shown now (tests read and answer it)


def message(parent, title, text, kind, look, buttons=(("OK", "ok"),), detail=None, default=None, confirm_word=None):
    """Show a message box; returns the chosen answer word ('ok', 'yes', 'no', 'export'...)."""
    m = Message(parent, title, text, kind, look, buttons, detail, default, confirm_word)
    OPEN.append(m)
    try:
        m.exec()
    finally:
        OPEN.remove(m)
    return m.answer


# ------------------------------------------------------------------ edit boxes
class EditValue(Base):
    """Edit String / Edit DWORD (32-bit) Value / Edit QWORD (64-bit) Value / Edit Multi-String.
    result: the new Val after OK."""

    TITLES = {"string": "Edit String", "double": "Edit String", "gvariant": "Edit String", "bool": "Edit DWORD (32-bit) Value",
              "dword": "Edit DWORD (32-bit) Value", "qword": "Edit QWORD (64-bit) Value", "multi": "Edit Multi-String"}

    def __init__(self, parent, look, name, val, note=None):
        self.kind = val.dialog()
        super().__init__(parent, self.TITLES[self.kind], look)
        px = look.px
        self.val = val
        self.result = None
        name_lab = QLabel("Value &name:")
        self.lay.addWidget(name_lab)
        self.name_edit = QLineEdit(name if name else "(Default)")
        name_lab.setBuddy(self.name_edit)          # X3: the & is a mnemonic, not a shown "&"
        self.name_edit.setReadOnly(True)
        self.lay.addWidget(self.name_edit)
        lab = QLabel("&Value data:")
        self.base = None
        if self.kind in ("dword", "qword", "bool"):
            row = QHBoxLayout()
            left = QVBoxLayout()
            left.addWidget(lab)
            self.data = QLineEdit()
            left.addWidget(self.data)
            left.addStretch(1)
            row.addLayout(left, 1)
            grp = QGroupBox("Base")
            g = QVBoxLayout(grp)
            self.hex = QRadioButton("&Hexadecimal")
            self.dec = QRadioButton("&Decimal")
            g.addWidget(self.hex)
            g.addWidget(self.dec)
            row.addSpacing(px(12))
            row.addWidget(grp)
            self.lay.addLayout(row)
            n = val.number()
            if self.kind == "bool":
                self.dec.setChecked(True)
                self.data.setText(str(n))
            else:
                self.hex.setChecked(True)
                bits = 32 if self.kind == "dword" else 64
                self.data.setText("%x" % (n & ((1 << bits) - 1)))
            self.hex.toggled.connect(self._base_changed)
            self.base = "hex" if self.hex.isChecked() else "dec"
            self.data.setMinimumWidth(px(200))
        elif self.kind == "multi":
            self.lay.addWidget(lab)
            self.data = QPlainTextEdit()
            self.data.setPlainText("\n".join(V.item_text(x) for x in val.items()))
            self.data.setMinimumSize(px(340), px(220))
            self.lay.addWidget(self.data, 1)
        else:
            self.lay.addWidget(lab)
            self.data = QLineEdit(V.item_text(val.v) if self.kind == "double" else
                                  (val.py() if self.kind == "string" else val.v.print_(False)))
            self.data.setMinimumWidth(px(340))
            self.lay.addWidget(self.data)
        lab.setBuddy(self.data)
        hint = val.tooltip()
        if self.kind == "bool":
            hint = "This is a boolean: 1 = true, 0 = false."
        if hint or note:
            n = QLabel("\n".join(x for x in (hint, note) if x))
            n.setObjectName("note")
            n.setWordWrap(True)
            n.setMaximumWidth(px(420))
            self.lay.addWidget(n)
        self.buttons(("OK", "ok"), ("Cancel", "cancel"))
        self.data.setFocus()
        if isinstance(self.data, QLineEdit):
            self.data.selectAll()

    def _base_changed(self, hex_on):
        new = "hex" if hex_on else "dec"
        if new == self.base:
            return
        sig = self.val.sig if self.kind != "bool" else "u"
        try:
            n = V.parse_int(self.data.text(), sig, 16 if self.base == "hex" else 10) if self.data.text().strip() else 0
        except Bad:
            n = None
        if n is not None:
            bits = 32 if self.kind in ("dword", "bool") else 64
            self.data.setText(("%x" % (n & ((1 << bits) - 1))) if new == "hex" else str(n))
        self.base = new

    def parse(self):
        k, v = self.kind, self.val
        if k == "string":
            return Val.new("s", self.data.text())
        if k == "double":
            return Val.new("d", V.parse_double(self.data.text()))
        if k == "bool":
            n = V.parse_int(self.data.text(), "u", 16 if self.hex.isChecked() else 10)
            if n not in (0, 1):
                raise Bad("This value is a boolean: type 1 (true) or 0 (false).")
            return Val.new("b", bool(n))
        if k in ("dword", "qword"):
            return Val.new(v.sig, V.parse_int(self.data.text(), v.sig, 16 if self.hex.isChecked() else 10))
        if k == "multi":
            text = self.data.toPlainText()
            lines = text.split("\n") if text else []
            return V.multi_from_lines(lines, v)
        return V.gvariant_from_text(self.data.text(), v.sig)

    def ok(self):
        try:
            self.result = self.parse()
        except Bad as e:
            self.error(str(e))
            return
        self.accept()


# ------------------------------------------------------------------ find
class FindDialog(Base):
    def __init__(self, parent, look, opts):
        super().__init__(parent, "Find", look)
        px = look.px
        row = QHBoxLayout()
        col = QVBoxLayout()
        r = QHBoxLayout()
        lab = QLabel("Fi&nd what:")
        self.what = QLineEdit(opts.get("text", ""))
        self.what.setMinimumWidth(px(220))
        lab.setBuddy(self.what)
        r.addWidget(lab)
        r.addWidget(self.what, 1)
        col.addLayout(r)
        grp = QGroupBox("Look at")
        g = QVBoxLayout(grp)
        self.keys = QCheckBox("&Keys")
        self.values = QCheckBox("&Values")
        self.data = QCheckBox("&Data")
        for c, k in ((self.keys, "keys"), (self.values, "values"), (self.data, "data")):
            c.setChecked(opts.get(k, True))
            g.addWidget(c)
        col.addWidget(grp)
        self.whole = QCheckBox("&Match whole string only")
        self.whole.setChecked(opts.get("whole", False))
        col.addWidget(self.whole)
        row.addLayout(col, 1)
        bcol = QVBoxLayout()
        self.next_btn = QPushButton("&Find Next")
        self.next_btn.setDefault(True)
        self.next_btn.clicked.connect(self.ok)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        for b in (self.next_btn, cancel):
            b.setMinimumWidth(px(75))
            bcol.addWidget(b)
        bcol.addStretch(1)
        row.addSpacing(px(8))
        row.addLayout(bcol)
        self.lay.addLayout(row)
        self.what.textChanged.connect(self._enable)
        for c in (self.keys, self.values, self.data):
            c.toggled.connect(self._enable)
        self._enable()
        self.what.setFocus()
        self.what.selectAll()

    def _enable(self, *_a):
        self.next_btn.setEnabled(bool(self.what.text().strip()) and any(
            c.isChecked() for c in (self.keys, self.values, self.data)))

    def options(self):
        return {"text": self.what.text().strip(), "keys": self.keys.isChecked(), "values": self.values.isChecked(),
                "data": self.data.isChecked(), "whole": self.whole.isChecked()}


# ------------------------------------------------------------------ favorites
class AddFavorite(Base):
    def __init__(self, parent, look, name):
        super().__init__(parent, "Add to Favorites", look)
        lab = QLabel("&Favorite name:")
        self.lay.addWidget(lab)
        self.name = QLineEdit(name)
        lab.setBuddy(self.name)
        self.name.setMinimumWidth(look.px(300))
        self.lay.addWidget(self.name)
        self.buttons(("OK", "ok"), ("Cancel", "cancel"))
        self.name.selectAll()


class RemoveFavorites(Base):
    def __init__(self, parent, look, names):
        super().__init__(parent, "Remove Favorites", look)
        lab = QLabel("&Select Favorite(s):")
        self.lay.addWidget(lab)
        self.list = QListWidget()
        lab.setBuddy(self.list)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.addItems(names)
        self.list.setMinimumSize(look.px(300), look.px(160))
        self.lay.addWidget(self.list, 1)
        self.buttons(("OK", "ok"), ("Cancel", "cancel"))

    def chosen(self):
        return [i.text() for i in self.list.selectedItems()]


# ------------------------------------------------------------------ changes and import
def _short(text, n=80):
    if text is None:
        return "(none)"
    return text if len(text) <= n else text[:n - 1] + "…"


class ChangesDialog(Base):
    """Edit > Changes: every change made with the Registry Editor (the undo journal)."""

    def __init__(self, parent, look, entries, undo):
        super().__init__(parent, "Changes", look)
        px = look.px
        self.undo_fn = undo
        self.setMinimumSize(px(760), px(380))
        t = QLabel("Every change made with the Registry Editor, newest first. The old value was saved before "
                   "each change; Undo puts back the newest change that is not undone yet.")
        t.setWordWrap(True)
        self.lay.addWidget(t)
        self.tree = QTreeWidget()
        self.tree.setObjectName("changes")
        self.tree.setRootIsDecorated(True)
        self.tree.setHeaderLabels(["Time", "Change", "Key", "Name", "Old", "New"])
        self.lay.addWidget(self.tree, 1)
        self.fill(entries)
        self.undo_btn = self.buttons(("&Undo last change", self._undo), ("Close", "cancel"))[0]

    def fill(self, entries):
        self.tree.clear()
        for e in reversed(entries):
            if e.get("done"):
                state = ""
            elif e.get("done") is False:
                tag = ("rolled back" if e.get("state") == "rolled_back"
                       else ("partial" if e.get("state") == "partial" else "failed"))
                state = " (%s: %s)" % (tag, e.get("error"))
            else:
                state = " (not finished)"
            undone = " (undone)" if e.get("undone_by") else ""
            rows = e["rows"]
            first = rows[0] if rows else {"path": "", "name": "", "old": None, "new": None}
            top = QTreeWidgetItem([e["time"], e["what"] + undone + state, first["path"], first["name"],
                                   _short(first["old"]), _short(first["new"])])
            for r in rows[1:]:
                top.addChild(QTreeWidgetItem(["", "", r["path"], r["name"], _short(r["old"]), _short(r["new"])]))
            if len(rows) > 1:
                top.setText(3, "%s (+%d more)" % (first["name"], len(rows) - 1))
            self.tree.addTopLevelItem(top)
        for i in range(5):
            self.tree.resizeColumnToContents(i)
            self.tree.setColumnWidth(i, min(self.tree.columnWidth(i) + self.look.px(8), self.look.px(260)))

    def _undo(self):
        self.undo_fn(self)


class ImportPreview(Base):
    """File > Import: what would change, guarded rows marked, before anything is written."""

    def __init__(self, parent, look, rows, filename):
        super().__init__(parent, "Import Registry File", look)
        px = look.px
        self.setMinimumSize(px(720), px(360))
        t = QLabel("%s changes %d value%s. Nothing has been written yet; the old values go to the undo "
                   "journal first." % (filename, len(rows), "" if len(rows) == 1 else "s"))
        t.setWordWrap(True)
        self.lay.addWidget(t)
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(["Key", "Name", "Old", "New", "Note"])
        for r in rows:
            it = QTreeWidgetItem([r["path"], r["name"], _short(r["old"], 50), _short(r["new"], 50), r.get("note", "")])
            if r.get("note", "").startswith("PROTECTED"):
                it.setForeground(4, QColor(look.danger))
            self.tree.addTopLevelItem(it)
        for i in range(4):
            self.tree.resizeColumnToContents(i)
            self.tree.setColumnWidth(i, min(self.tree.columnWidth(i) + px(8), px(240)))
        self.lay.addWidget(self.tree, 1)
        self.buttons(("&Import", "ok"), ("Cancel", "cancel"))


def text_width(widget, text):
    return QFontMetrics(widget.font()).horizontalAdvance(text)
