#!/usr/bin/python3
"""A stand-in app for tests/hidden_embed.py (0.1.26): a main window with a menu bar, a toolbar,
a navigation tree, an Actions pane and a line edit, embedded with nfua_common.qt.embed the way
an app's hook does it (run.py: embed.parse first; main: attach instead of show; leave at the end).

Commands it understands (its "socket dispatcher"): STATUS, BOOM (raises), PRINT (a stray print
to stdout), RENAME (changes a menu item: a MENUS push follows), SELECT <n> (the app moves its own
tree selection: a TREESEL line follows), DIALOG (opens a dialog; STATUS then names its window id).
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import json
import os
import sys

from nfua_common import embed

spec = embed.parse(sys.argv)

from PyQt6.QtGui import QAction, QKeySequence  # noqa: E402
from PyQt6.QtWidgets import (QApplication, QDialog, QLabel, QLineEdit, QMainWindow, QSplitter,  # noqa: E402
                             QToolBar, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)
from nfua_common.qt import embed as qembed, leave  # noqa: E402

app = QApplication(sys.argv)
app.setApplicationName("embedchild")
win = QMainWindow()
state = {"done": 0, "quit_called": 0, "dialog": 0, "argv": sys.argv[1:]}

m_file = win.menuBar().addMenu("&File")
a_open = m_file.addAction("&Open dialog")
a_open.setShortcut(QKeySequence("Ctrl+O"))
m_file.addSeparator()
m_file.addAction("E&xit")
m_act = win.menuBar().addMenu("&Action")
a_do = m_act.addAction("&Do it")
a_grey = m_act.addAction("Greyed")
a_grey.setEnabled(False)
a_chk = m_act.addAction("Checked one")
a_chk.setCheckable(True)
a_chk.setChecked(True)
sub = m_act.addMenu("More")
sub.addAction("Inner")

tb = QToolBar()
win.addToolBar(tb)
tb.addAction("Back")
tb.addAction("Refresh")
tb.addAction("Scan")

nav = QTreeWidget()
nav.setHeaderHidden(True)
root = QTreeWidgetItem(["Library"])
nav.addTopLevelItem(root)
for n in ("One", "Two", "Three"):
    root.addChild(QTreeWidgetItem([n]))
nav.addTopLevelItem(QTreeWidgetItem(["Other"]))
root.setExpanded(True)

edit = QLineEdit()
pane = QWidget()
QVBoxLayout(pane).addWidget(QLabel("Actions"))
split = QSplitter()
split.addWidget(nav)
split.addWidget(edit)
split.addWidget(pane)
win.setCentralWidget(split)

dialogs = []


def do_it():
    state["done"] += 1


def open_dialog():
    d = QDialog(win)
    d.setWindowTitle("embed-dialog")
    d.resize(300, 150)
    d.show()
    dialogs.append(d)
    state["dialog"] = int(d.winId())


a_do.triggered.connect(do_it)
a_open.triggered.connect(open_dialog)


def command(line, pid):
    verb, _, arg = line.partition(" ")
    if verb == "STATUS":
        return json.dumps(dict(state, current=nav.currentItem().text(0) if nav.currentItem() else None,
                               menubar=win.menuBar().isVisible(), toolbar=tb.isVisible(), tree=nav.isVisible(),
                               pane=pane.isVisible(), embedded=qembed.is_embedded(win)))
    if verb == "BOOM":
        raise ValueError("boom asked for")
    if verb == "PRINT":
        print("stray output of the app")
        sys.stdout.flush()
        return "OK printed"
    if verb == "RENAME":
        a_do.setText("&Do it now")
        return "OK"
    if verb == "SELECT":
        nav.setCurrentItem(root.child(int(arg)))
        return "OK"
    if verb == "DIALOG":
        return "OK", open_dialog
    return "ERR unknown"


def quit_now():
    state["quit_called"] += 1
    win.close()
    app.quit()                    # does NOT end the loop of an embedded window (module text)


if spec is None:
    print("not embedded", file=sys.stderr)
    sys.exit(2)
qembed.attach(win, spec, command=command, quit=quit_now, tree=nav, toolbar=tb, pane=pane)
rc = app.exec()
print("LOOP ENDED rc=%d quit_called=%d" % (rc, state["quit_called"]), file=sys.stderr)
leave.leave(rc)
