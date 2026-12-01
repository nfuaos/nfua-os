"""Small parts the Time & language pages share (Qt): a background job, labels, an inline confirm box.

    Job(fn, *args)       runs fn in a worker thread; .done(result) or .failed(text) on the main loop
                         (kept in _threads so the window's exit waits for it: app.page_workers)
    label(text, name)    a word-wrapped QLabel with an object name of the page style (dim, ok, err, warn, header…)
    say(label, text, tone)   set text + style (ok / err / warn / dim)
    Confirm              the question box the pages show before a change: text, a red line, Yes / Cancel
"""
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

_threads = set()


class Job(QThread):
    finished_ok = pyqtSignal(object)
    finished_err = pyqtSignal(str)

    def __init__(self, fn, *args, done=None, failed=None):
        super().__init__()
        self.fn, self.args = fn, args
        if done:
            self.finished_ok.connect(done)
        if failed:
            self.finished_err.connect(failed)
        _threads.add(self)
        self.finished.connect(lambda: _threads.discard(self))
        self.start()

    def run(self):
        try:
            self.finished_ok.emit(self.fn(*self.args))
        except Exception as e:                                          # noqa: BLE001 (shown on the page)
            self.finished_err.emit(str(e) or e.__class__.__name__)


def label(text="", name=None, wrap=True):
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def say(lab, text, tone="dim"):
    lab.setObjectName(tone or "dim")
    lab.setText(text)
    lab.style().unpolish(lab)
    lab.style().polish(lab)
    lab.setVisible(bool(text))


class Confirm(QWidget):
    """Inline question: text, an optional red line, [Yes] [Cancel]. ask(text, on_yes, yes=, red=)."""

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 4)
        lay.setSpacing(6)
        self.text = label("")
        self.red = label("", "err")
        lay.addWidget(self.text)
        lay.addWidget(self.red)
        row = QHBoxLayout()
        self.yes = QPushButton("Yes")
        self.no = QPushButton("Cancel")
        row.addWidget(self.yes)
        row.addWidget(self.no)
        row.addStretch(1)
        lay.addLayout(row)
        self.on_yes = None
        self.yes.clicked.connect(self._yes)
        self.no.clicked.connect(self.cancel)
        self.hide()

    def ask(self, text, on_yes, yes="Yes", red=""):
        self.on_yes = on_yes
        self.text.setText(text)
        self.red.setText(red)
        self.red.setVisible(bool(red))
        self.yes.setText(yes)
        self.show()
        self.yes.setFocus()

    def cancel(self):
        self.on_yes = None
        self.hide()

    def _yes(self):
        fn, self.on_yes = self.on_yes, None
        self.hide()
        if fn:
            fn()
