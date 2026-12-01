#!/usr/bin/python3
"""Stand-in for the start-and-quit check (tests/test_hidden.sh, 1i), shaped like Twin Commander:
a big window tree of Python subclasses, table and tree models, 40 actions, menus, QSettings,
timers, a daemon thread, thread-pool jobs that carry signal objects, QThreads that are still
running at the end, no socket. What makes PyQt's exit hook crash here (found 2026-11-15): the
thread-pool jobs with their signal objects (SIGSEGV, some of the time) and the running QThreads
(SIGABRT, every time).

argv[1] = how it leaves after the window was closed:
  old     return through the interpreter (sys.exit(main()))          crashes
  hook    what leave() did in 0.1.14 to 0.1.16: atexit._run_exitfuncs(), then os._exit   crashes
  leave   nfua_common.qt.leave.leave(rc)                              must never crash
further words: noworkers (no running QThreads), pool (thread-pool jobs), tick (a timer without parent)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import os, sys, threading, time
from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QObject, QSettings, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QIcon, QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPushButton,
                             QSplitter, QTableView, QTabWidget, QToolBar, QTreeView, QVBoxLayout, QWidget)

class Model(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = [("file%04d.txt" % i, i * 37, "2026-11-15") for i in range(2000)]
    def rowCount(self, p=QModelIndex()): return 0 if p.isValid() else len(self.rows)
    def columnCount(self, p=QModelIndex()): return 3
    def data(self, i, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            return str(self.rows[i.row()][i.column()])

class Scanner(QThread):
    found = pyqtSignal(str)
    def run(self):
        n = 0
        while not self.isInterruptionRequested():
            n += 1
            self.found.emit("item %d" % n)
            self.msleep(2)

class Panel(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        self.path = QLineEdit("/home", self)
        self.tabs = QTabWidget(self)
        self.views = []
        for t in range(3):
            v = QTableView(self.tabs); m = Model(v); v.setModel(m)
            v.selectionModel().currentChanged.connect(lambda *a, s=self: s.path.setText("x"))
            self.tabs.addTab(v, "tab %d" % t); self.views.append(v)
        self.status = QLabel("0 of 2000 files", self)
        for w in (self.path, self.tabs, self.status):
            lay.addWidget(w)
        self.scanner = Scanner(self)
        self.scanner.found.connect(self.status.setText)
        self.scanner.start() if "noworkers" not in sys.argv else None

class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Big Commander")
        self.settings = QSettings(os.path.join(os.environ.get("HOME", "/tmp"), "bigapp.ini"), QSettings.Format.IniFormat)
        split = QSplitter(self)
        self.panels = [Panel(split), Panel(split)]
        for p in self.panels: split.addWidget(p)
        tree = QTreeView(split); sm = QStandardItemModel(tree)
        for i in range(200):
            it = QStandardItem("dir %d" % i)
            for j in range(10): it.appendRow(QStandardItem("sub %d" % j))
            sm.appendRow(it)
        tree.setModel(sm); split.addWidget(tree)
        self.setCentralWidget(split)
        bar = QToolBar(self); self.addToolBar(bar)
        self.actions_ = []
        for i in range(40):
            a = QAction("F%d" % i, self); a.triggered.connect(lambda *x, s=self: s.statusBar().showMessage("x"))
            bar.addAction(a); self.actions_.append(a)
        menu = self.menuBar()
        for name in ("Files", "Mark", "Commands", "Net", "Show", "Configuration", "Start"):
            m = menu.addMenu(name)
            for i in range(25):
                m.addAction("%s %d" % (name, i)).triggered.connect(lambda *x, s=self: None)
        row = QWidget(self); h = QHBoxLayout(row)
        self.buttons = [QPushButton("F%d" % i, row) for i in range(3, 9)]
        for b in self.buttons: h.addWidget(b)
        self.statusBar().addPermanentWidget(row)
        self.timer = QTimer(self); self.timer.timeout.connect(lambda: self.settings.setValue("tick", time.time())); self.timer.start(5)
        self.bg = threading.Thread(target=self._bg, daemon=True); self.bg.start()
        self.resize(1600, 900)
    def _bg(self):
        while True:
            os.listdir("/usr/bin"); time.sleep(0.002)
    def closeEvent(self, e):
        self.settings.setValue("geometry", self.saveGeometry()); self.settings.sync()
        e.accept()

def main():
    how = sys.argv[1] if len(sys.argv) > 1 else "old"
    app = QApplication(sys.argv[:1])
    win = Main(); win.show()
    if "tick" in sys.argv:
        tick = QTimer(); tick.timeout.connect(lambda: None); tick.start(300)
    if "pool" in sys.argv:
        from PyQt6.QtCore import QRunnable, QThreadPool
        class Sig(QObject):
            done = pyqtSignal(object)
        class Job(QRunnable):
            def __init__(self):
                super().__init__(); self.sig = Sig()
            def run(self):
                time.sleep(0.05); self.sig.done.emit(os.listdir("/usr/bin"))
        jobs = []
        for i in range(4):
            j = Job(); j.sig.done.connect(lambda *_: None); jobs.append(j); QThreadPool.globalInstance().start(j)
    rc = app.exec()
    if how == "old":
        return rc
    if how == "hook":
        import atexit
        atexit._run_exitfuncs()
        sys.stdout.flush(); sys.stderr.flush(); os._exit(rc)
    from nfua_common.qt import leave
    mark = os.environ.get("BIGAPP_MARK")
    if mark:
        leave.at_exit(lambda: open(mark, "a").write("x"))
    return leave.leave(rc)

if __name__ == "__main__":
    sys.exit(main())
