#!/usr/bin/python3
"""Voice Commands' own window: what you can say (the cheat sheet) and the recent commands.

    panel.py [--tab commands|history]

The cheat sheet comes from parse.HELP; the recent commands from the daemon's log
(history.read). "Run again" runs a recent command the way `nfua-voice --say` does (a dry run
inside an automation session or a test harness). Esc closes the window. Dark / light follows the shell.
"""
import os
import subprocess
import sys

import wire  # first: finds the library
from nfua_common import fonts, theme
from nfua_common.qt import mode as qmode
from nfua_common.qt import widgets
import json

from PyQt6.QtCore import QProcess, Qt
from PyQt6.QtGui import QFont, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QApplication, QComboBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QScrollArea, QTabWidget, QVBoxLayout, QWidget)

import catalog
import history
import hotkeys
import parse
import settings

CLASS = "nfua-voice-panel"          # actions.HELP_CLASS: brought to the front when open again
TITLE = "Voice Commands"


def commands_page():
    page = QWidget()
    grid = QGridLayout(page)
    grid.setContentsMargins(16, 12, 16, 12)
    grid.setHorizontalSpacing(24)
    grid.setVerticalSpacing(4)
    row = 0
    try:
        keys = hotkeys.labels(hotkeys.parse(settings.value("keys")), most=2)
    except ValueError:
        keys = []
    press = " or ".join(keys) or "the Voice Commands key"
    intro = QLabel("Press %s, say one of these, stop talking. Press it again to end at once." % press)
    intro.setWordWrap(True)
    grid.addWidget(intro, row, 0, 1, 2)
    row += 1
    for group, examples in parse.HELP:
        head = QLabel(group)
        f = head.font()
        f.setBold(True)
        head.setFont(f)
        head.setObjectName("group")
        grid.addWidget(head, row, 0, 1, 2)
        row += 1
        for i, ex in enumerate(examples):
            lab = QLabel("“%s”" % ex)
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(lab, row + i // 2, i % 2)
        row += (len(examples) + 1) // 2
    grid.setRowStretch(row, 1)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(page)
    return scroll


def run_again(text):
    client = os.path.join(wire.HERE, "nfua-voice")
    subprocess.Popen(["/usr/bin/python3", client, "--say", text], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def history_page():
    page = QWidget()
    box = QVBoxLayout(page)
    box.setContentsMargins(16, 12, 16, 12)
    box.setSpacing(4)
    entries = history.read(30)
    if not entries:
        box.addWidget(QLabel("No commands yet."))
    for e in entries:
        line = QHBoxLayout()
        when = QLabel(e["time"][5:16])
        when.setObjectName("dim")
        line.addWidget(when)
        mark = QLabel("✓" if e["ok"] else "✗")
        mark.setObjectName("ok" if e["ok"] else "no")
        line.addWidget(mark)
        what = QLabel("“%s”  →  %s" % (e["heard"].rstrip("."), e["say"]))
        what.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        line.addWidget(what, 1)
        if e["ok"]:
            again = QPushButton("Run again")
            again.clicked.connect(lambda _=False, text=e["heard"]: run_again(text))
            line.addWidget(again)
        box.addLayout(line)
    box.addStretch(1)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(page)
    return scroll


CLIENT = os.path.join(wire.HERE, "nfua-voice")


class NamesPage(QWidget):
    """Your spoken names (aliases.conf): the list with Remove, and Add with "Say it" (one listen
    that only writes down what was said) and the target (an app, url:..., folder:...)."""

    def __init__(self):
        super().__init__()
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(16, 12, 16, 12)
        intro = QLabel("Say a name of your own for an app, a site (url:https://...) or a folder (folder:~/Path).")
        intro.setWordWrap(True)
        self.box.addWidget(intro)
        self.rows = QVBoxLayout()
        self.box.addLayout(self.rows)
        add = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("spoken name")
        self.name.setObjectName("name")
        self.say = QPushButton("Say it")
        self.say.setObjectName("say")
        self.say.clicked.connect(self.listen)
        self.target = QComboBox()
        self.target.setEditable(True)
        self.target.setObjectName("target")
        try:
            for app in sorted(catalog.Catalog.load().apps, key=lambda a: a.name.lower()):
                self.target.addItem(app.name, app.id)
        except Exception:
            pass
        self.add_button = QPushButton("Add")
        self.add_button.clicked.connect(self.add)
        for w in (self.name, self.say, self.target, self.add_button):
            add.addWidget(w)
        self.box.addLayout(add)
        self.status = QLabel("")
        self.status.setObjectName("dim")
        self.box.addWidget(self.status)
        self.box.addStretch(1)
        self.proc = None
        self.refresh()

    def refresh(self):
        while self.rows.count():
            item = self.rows.takeAt(0)
            lay = item.layout()
            while lay is not None and lay.count():
                w = lay.takeAt(0).widget()
                if w:
                    w.deleteLater()
        for name, target in settings.aliases().items():
            line = QHBoxLayout()
            line.addWidget(QLabel("“%s”  →  %s" % (name, target)), 1)
            rm = QPushButton("Remove")
            rm.clicked.connect(lambda _=False, n=name: self.run(["--do", "remove_alias", n]))
            line.addWidget(rm)
            self.rows.addLayout(line)

    def run(self, args):
        p = subprocess.run(["/usr/bin/python3", CLIENT] + args, capture_output=True, text=True, timeout=30)
        self.status.setText((p.stderr or p.stdout).strip()[:200] if p.returncode else "Saved")
        self.refresh()

    def listen(self):
        self.say.setEnabled(False)
        self.status.setText("Listening… say the name")
        self.proc = QProcess(self)
        self.proc.finished.connect(self.heard)
        self.proc.start("/usr/bin/python3", [CLIENT, "--listen-once", "--for", "name"])

    def heard(self, *_):
        self.say.setEnabled(True)
        try:
            r = json.loads(bytes(self.proc.readAllStandardOutput()).decode() or "{}")
        except ValueError:
            r = {}
        if r.get("ok") and r.get("text"):
            self.name.setText(r["text"].lower())
            self.status.setText('Heard "%s"' % r["text"])
        else:
            self.status.setText(r.get("say") or "Nothing heard")

    def add(self):
        name = self.name.text().strip()
        i = self.target.currentIndex()
        target = (self.target.itemData(i) if i >= 0 and self.target.currentText() == self.target.itemText(i)
                  else self.target.currentText()).strip()
        if name and target:
            self.run(["--do", "add_alias", "%s=%s" % (name, target)])


class Panel(QWidget):
    def __init__(self, tab="commands"):
        super().__init__()
        self.setWindowTitle(TITLE)
        self.tabs = QTabWidget()
        self.tabs.addTab(commands_page(), "What you can say")
        self.tabs.addTab(history_page(), "Recent commands")
        self.tabs.addTab(NamesPage(), "Your names")
        self.tabs.setCurrentIndex({"history": 1, "names": 2}.get(tab, 0))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.tabs)
        QShortcut(QKeySequence("Esc"), self, activated=self.close)
        self.resize(640, 560)


def main(argv):
    tab = argv[argv.index("--tab") + 1] if "--tab" in argv[:-1] else "commands"
    with widgets.plain_platform_theme():
        app = QApplication([CLASS])
    app.setApplicationName(CLASS)
    app.setDesktopFileName(wire.APP)
    family = wire.env("FONT") or fonts.family("ui")
    app.setFont(QFont(family, 10))

    def restyle(c, m):
        app.setStyleSheet(theme.style_sheet(font=family, light=(m == "light")) +
                          "QLabel#group { margin-top: 8px; } QLabel#dim { color: %s; } "
                          "QLabel#ok { color: #6CCB5F; } QLabel#no { color: #FFB900; }" % c.get("dim_text", "#888"))

    qmode.follow(app, restyle, which="apps")
    win = Panel(tab)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
