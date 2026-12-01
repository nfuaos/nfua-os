"""Personalisation > Fonts: the "Choose your fonts" rows (fontroles.py does the reading and the writing)."""
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

import controls
import fontroles

PREVIEW = "The quick brown fox jumps over the lazy dog  0123456789"
DEFAULT = "(default)"


def show_preview(label, family, points):
    """The sample line in the role's font. The window's sheet sets every widget's family and size (`* { … }`), which
    wins over setFont(), so the preview carries its own sheet with the role's family and size."""
    f = QFont(family)
    f.setPointSizeF(float(points))
    label.setFont(f)
    label.setStyleSheet("font-family:'%s'; font-size:%gpt;" % (str(family).replace("\\", "").replace("'", ""),
                                                               float(points)))


class FontRolesWidget(QWidget):
    changed = pyqtSignal(str)                    # a role was written (tests)

    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 14, 0, 0)
        lay.setSpacing(6)
        head = QLabel("Choose your fonts")
        head.setObjectName("header")
        lay.addWidget(head)
        self.note = QLabel("")
        self.note.setObjectName("dim")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(4)
        self.rows = {}
        families = sorted(set(QFontDatabase.families()), key=str.lower)
        r = 0
        for role, title, what in fontroles.ROLES:
            t = QLabel(title)
            fam = controls.Combo()
            fam.setObjectName("font-family-" + role)
            fam.setProperty("data", True)            # the installed families: names of real fonts, not our words
            fam.addItem(DEFAULT, None)
            for f in families:
                fam.addItem(f, f)
            size = controls.Combo()
            size.setObjectName("font-size-" + role)
            size.addItem("Default size", None)
            for z in fontroles.SIZES:
                size.addItem("%g pt" % z, z)
            prev = QLabel(PREVIEW)
            prev.setObjectName("font-preview-" + role)
            d = QLabel(what)
            d.setObjectName("dim")
            self.grid.addWidget(t, r, 0)
            self.grid.addWidget(fam, r, 1)
            self.grid.addWidget(size, r, 2)
            self.grid.addWidget(prev, r + 1, 1, 1, 2)
            self.grid.addWidget(d, r + 2, 1, 1, 2)
            r += 3
            fam.activated.connect(lambda _i, role=role: self.pick(role))
            size.activated.connect(lambda _i, role=role: self.pick(role))
            self.rows[role] = (fam, size, prev)
        lay.addLayout(self.grid)
        row = QHBoxLayout()
        self.reset = QPushButton("Reset to default")
        self.reset.clicked.connect(self.do_reset)
        row.addWidget(self.reset)
        row.addStretch(1)
        lay.addLayout(row)
        self.follows = QLabel(fontroles.FOLLOWS)
        self.follows.setObjectName("dim")
        self.follows.setWordWrap(True)
        lay.addWidget(self.follows)
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        self.msg.hide()
        lay.addWidget(self.msg)
        self.fill()

    def fill(self):
        waiting = not fontroles.supported()
        why = fontroles.WAITING if waiting else fontroles.gate()
        self.note.setText(why or "")
        self.note.setVisible(bool(why))
        for role, (fam, size, prev) in self.rows.items():
            for w in (fam, size, prev):
                w.setVisible(not waiting)
            if waiting:
                continue
            cur = fontroles.current(role)
            fam.setCurrentIndex(max(0, fam.findData(cur["chosen"])) if cur["chosen"] else 0)
            size.setCurrentIndex(max(0, size.findData(cur["size"])) if cur["size"] else 0)
            show_preview(prev, cur["family"] or self.font().family(), cur["size"] or 11)
            fam.setEnabled(why is None)
            # the library keeps a size only with a chosen family ((default) removes the role): no size choice that
            # would be dropped without a word
            size.setEnabled(why is None and bool(cur["chosen"]))
            size.setToolTip("" if cur["chosen"] else "Choose a font first: the default font keeps each app's own size.")
        for w in (self.reset, self.follows):
            w.setVisible(not waiting)
        self.reset.setEnabled(not waiting and why is None)

    def say(self, text, err=True):
        self.msg.setText(text)
        self.msg.setObjectName("err" if err else "ok")
        self.msg.style().unpolish(self.msg)
        self.msg.style().polish(self.msg)
        self.msg.setVisible(bool(text))

    def pick(self, role):
        fam, size, _p = self.rows[role]
        family, z = fam.currentData(), size.currentData()
        if family is None and z is not None and not fontroles.current(role)["chosen"]:
            self.say("Choose a font first: the default font keeps each app's own size.")
            self.fill()
            return
        try:
            fontroles.set(role, family, z if family else None)
        except Exception as e:
            self.say("Not changed: %s" % e)
            self.fill()
            return
        self.say(("Saved. " if __import__("tidy").details() else "") + fontroles.FOLLOWS, err=False)
        self.fill()
        self.changed.emit(role)

    def do_reset(self):
        try:
            fontroles.reset()
        except Exception as e:
            self.say("Not changed: %s" % e)
            return
        self.say("Back to the default fonts.", err=False)
        self.fill()
        self.changed.emit("reset")
