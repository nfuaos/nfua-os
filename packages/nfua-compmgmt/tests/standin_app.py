#!/usr/bin/python3
"""A stand-in for one of the shell's MMC apps (Services, Device Manager ...), with the proposed
embedding hook used exactly as a real app would use it (proposal/embed.py).

    standin_app.py NAME TITLE [--embed-into SLOT --embed-top TOP]

Environment: STANDIN_TREE=1 (a navigation tree, exported), STANDIN_PANE=1 (own Actions pane),
STANDIN_HOOK=0 (behave like an app without the hook: always its own window), STANDIN_MODE =
normal | slow (3 s before the window) | noshow (never shows) | crash (dies 1 s after showing),
STANDIN_LOG = a file that gets one line per start ("<name> embedded|window <pid>")."""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.environ["NFUA_COMMON"])          # the library (embed modules since 0.1.26)
from nfua_common import embed as embed_spec  # noqa: E402

name, title = sys.argv[1], sys.argv[2]
argv = sys.argv[3:]
spec = embed_spec.parse(argv) if os.environ.get("STANDIN_HOOK", "1") == "1" else None
mode = os.environ.get("STANDIN_MODE", "normal")
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"          # model B, like most of the admin apps
for k in ("QT_SCREEN_SCALE_FACTORS", "QT_SCALE_FACTOR"):
    os.environ.pop(k, None)
if os.environ.get("STANDIN_LOG"):
    with open(os.environ["STANDIN_LOG"], "a") as f:
        f.write("%s %s %d %s\n" % (name, "embedded" if spec else "window", os.getpid(), " ".join(argv)))

from PyQt6.QtCore import Qt, QTimer  # noqa: E402
from PyQt6.QtGui import QAction, QKeySequence  # noqa: E402
from PyQt6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QMainWindow,  # noqa: E402
                             QPushButton, QToolBar, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

app = QApplication([name])
app.setApplicationName(name)
app.setStyleSheet("QWidget { font: 24px sans-serif; } QMainWindow, QWidget#c { background:#202020; color:#fff; }"
                  " QTreeWidget, QLineEdit { background:#191919; color:#fff; }")
win = QMainWindow()
win.setWindowTitle(title)
counts = {"props": 0, "refresh": 0, "shortcut": 0, "selected": ""}
c = QWidget()
c.setObjectName("c")
row = QHBoxLayout(c)
nav = None
if os.environ.get("STANDIN_TREE") == "1":
    nav = QTreeWidget()
    nav.setHeaderHidden(True)
    root = QTreeWidgetItem(nav, ["%s (Local)" % title])
    lib = QTreeWidgetItem(root, ["%s Library" % title])
    QTreeWidgetItem(lib, ["Vendor"])
    QTreeWidgetItem(lib, ["Shell"])
    QTreeWidgetItem(root, ["Other"])
    nav.expandAll()
    nav.setCurrentItem(root)
    nav.currentItemChanged.connect(lambda cur, _p: counts.__setitem__("selected", cur.text(0) if cur else ""))
    row.addWidget(nav)
col = QVBoxLayout()
label = QLabel("%s (stand-in)" % title)
label.setObjectName("title")
edit = QLineEdit()
edit.setObjectName("edit")
items = QTreeWidget()
items.setHeaderLabels(["Name", "Status"])
for i in range(6):
    QTreeWidgetItem(items, ["%s item %d" % (title, i), "Running" if i % 2 else ""])
col.addWidget(label)
col.addWidget(edit)
col.addWidget(items, 1)
row.addLayout(col, 1)
pane = None
if os.environ.get("STANDIN_PANE") == "1":
    pane = QLabel("Actions\n%s\nMore Actions" % title)
    pane.setObjectName("pane")
    pane.setAlignment(Qt.AlignmentFlag.AlignTop)
    pane.setMinimumWidth(240)
    row.addWidget(pane)
win.setCentralWidget(c)

dialog = {}


def props():
    counts["props"] += 1
    d = dialog.get("d")
    if d is None:
        d = dialog["d"] = QDialog(win)
        d.setWindowTitle("%s Properties" % title)
        QVBoxLayout(d).addWidget(QLineEdit(objectName="dlg_edit"))
        d.resize(400, 200)
    d.show()
    d.raise_()


mb = win.menuBar()
mf = mb.addMenu("&File")
a_export = QAction("Export &List...", win)
mf.addAction(a_export)
mf.addSeparator()
a_exit = QAction("E&xit", win)
a_exit.triggered.connect(win.close)
mf.addAction(a_exit)
ma = mb.addMenu("&Action")
a_refresh = QAction("Re&fresh", win)
a_refresh.setShortcut(QKeySequence("F5"))
a_refresh.triggered.connect(lambda: counts.__setitem__("refresh", counts["refresh"] + 1))
a_props = QAction("P&roperties", win)
a_back = QAction("Back", win)
a_help = QAction("Help", win)
a_props.setShortcut(QKeySequence("Ctrl+P"))
a_props.triggered.connect(props)
a_greyed = QAction("&Delete", win)
a_greyed.setEnabled(False)
a_count = QAction("Count", win)
a_count.setShortcut(QKeySequence("Ctrl+K"))
a_count.triggered.connect(lambda: counts.__setitem__("shortcut", counts["shortcut"] + 1))
ma.addAction(a_refresh)
ma.addAction(a_props)
ma.addAction(a_greyed)
ma.addAction(a_count)
mv = mb.addMenu("&View")
a_detail = QAction("&Detail", win)
a_detail.setCheckable(True)
a_detail.setChecked(True)
mv.addAction(a_detail)
mh = mb.addMenu("&Help")
mh.addAction(QAction("&About %s" % title, win))
tb = QToolBar()
tb.addAction(a_back)
tb.addAction(a_refresh)
tb.addAction(a_props)
a_scan = QAction("Scan for changes", win)
a_scan.triggered.connect(lambda: counts.__setitem__("scan", counts.get("scan", 0) + 1))
tb.addAction(a_scan)
tb.addAction(a_help)
win.addToolBar(tb)
settings = {"actions_pane": True}


def command(line, pid):
    if line == "PING":
        return "OK"
    if line == "SHOW":
        return "OK"
    if line == "STATE":
        d = dialog.get("d")
        return "OK " + json.dumps(dict(counts, edit=edit.text(), edit_focus=edit.hasFocus(),
                                       items_focus=items.hasFocus(), pane=pane.isVisible() if pane else None,
                                       actions_pane=settings["actions_pane"],
                                       dialog=int(d.winId()) if d is not None and d.isVisible() else 0,
                                       dialog_text=d.findChild(QLineEdit).text() if d is not None else "",
                                       wid=int(win.winId()), edit_rect=rect(edit), items_rect=rect(items),
                                       nav=nav.currentItem().text(0) if nav and nav.currentItem() else None,
                                       nav_visible=nav.isVisible() if nav else None,
                                       menubar_visible=mb.isVisible(), toolbar_visible=tb.isVisible()))
    if line.startswith("SET actions_pane "):
        settings["actions_pane"] = json.loads(line.split(" ", 2)[2])
        if pane is not None:
            pane.setVisible(settings["actions_pane"])
        return "OK " + json.dumps(settings["actions_pane"])
    if line.startswith("NAVSELECT\t") and nav is not None:
        for it in nav.findItems(line.split("\t", 1)[1], Qt.MatchFlag.MatchRecursive | Qt.MatchFlag.MatchExactly):
            nav.setCurrentItem(it)
            return "OK"
        return "ERR no such item"
    if line in ("PROPS 0", "PROPS 1"):           # the app's own Properties greyed / enabled (its selection)
        a_props.setEnabled(line.endswith("1"))
        return "OK"
    if line == "QUIT":
        return "OK", win.close
    return "ERR unknown command"


def rect(w):
    p = w.mapTo(win, w.rect().topLeft())
    return [p.x(), p.y(), w.width(), w.height()]


def go():
    if spec is not None and mode != "noshow":
        from nfua_common.qt import embed
        embed.attach(win, spec, command=command, tree=nav, toolbar=tb, pane=pane)
    elif spec is None:
        win.resize(900, 600)
        win.show()
    if mode == "crash":
        QTimer.singleShot(1000, lambda: os.kill(os.getpid(), 9))


if mode == "slow":
    time.sleep(3)
QTimer.singleShot(0, go)
app.exec()
os._exit(0)
