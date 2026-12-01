"""System > Display: the "Change brightness" slider (0 to 100, live; 300 logical pixels,
left-aligned, with the number right after it).

DDC/CI is slow, so nothing here blocks the window: one worker at a time talks to the monitor.
While the slider moves only the newest value is sent (at most about five a second); the value
it ends on is always sent and read back. The real value is read when the page is shown and when
the window gets the focus again (external brightness changes show then); nothing is polled while idle. A monitor that does not answer greys the slider out with
one line.
"""
import time

from PyQt6.QtCore import QEvent, QThread, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

import brightness
import controls
import look
import store

SLIDER_W = 300                 # logical pixels: the width of a Settings slider (600 on a 200 % screen)
MIN_GAP = 0.2                  # seconds between two writes while moving
_threads = set()


class Op(QThread):
    done = pyqtSignal(str, int, object)

    def __init__(self, kind, value=0):
        super().__init__()
        self.kind, self.value = kind, value

    def run(self):
        try:
            if self.kind == "read":
                r = brightness.read_state()
            else:
                r = brightness.write(self.value, verify=self.kind == "final")
        except Exception:                             # the page must survive anything a tool does
            r = (None, None) if self.kind == "read" else False
        self.done.emit(self.kind, self.value, r)


class BrightnessWidget(QWidget):
    settled = pyqtSignal()            # nothing running and nothing waiting (tests wait on it)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.busy = False
        self.pending = None           # (value, final) waiting for the worker
        self.want_read = False
        self.last_write = 0.0
        self.writes = 0
        self.panel = None
        self._filling = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(QLabel("Change brightness"))
        row = QHBoxLayout()
        row.setSpacing(14)
        self.slider = controls.Slider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setSingleStep(1)
        self.slider.setPageStep(10)
        self.slider.setFixedWidth(SLIDER_W)
        self.slider.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        look.styled(self.slider, controls.SLIDER)
        self.slider.setAccessibleName("Change brightness")
        self.value = QLabel("")
        self.value.setMinimumWidth(34)
        row.addWidget(self.slider)
        row.addWidget(self.value)
        row.addStretch(1)
        lay.addLayout(row)
        self.note = QLabel("")
        self.note.setObjectName("err")
        self.note.setWordWrap(True)
        self.note.hide()
        lay.addWidget(self.note)
        self.stored = QLabel("Stored: the monitor itself (DDC/CI value 0x10)")
        self.stored.setObjectName("stored")
        self.stored.setWordWrap(True)
        lay.addWidget(self.stored)
        last = store.own_get("brightness_last")
        self._show(last if isinstance(last, int) and 0 <= last <= 100 else 100)
        self.slider.valueChanged.connect(self._moved)
        self.slider.sliderReleased.connect(self._released)
        self.gap = QTimer(self)
        self.gap.setSingleShot(True)
        self.gap.timeout.connect(self._kick)
        if win is not None:
            win.installEventFilter(self)
        self.reread()

    # ---- showing
    def _show(self, v):
        self._filling = True
        try:
            self.slider.setValue(int(v))
        finally:
            self._filling = False
        self.value.setText(str(self.slider.value()))

    def _available(self, ok):
        if self.panel is not None:
            ok = True
        self.slider.setEnabled(ok)
        self.value.setEnabled(ok)
        self.note.setText("" if ok else brightness.NO_ANSWER)
        self.note.setVisible(not ok)

    # ---- the user moves it
    def _moved(self, v):
        self.value.setText(str(v))
        if self._filling:
            return
        self.pending = (v, not self.slider.isSliderDown())     # keys and the wheel: each value is final
        self._kick()

    def _released(self):
        self.pending = (self.slider.value(), True)
        self._kick()

    # ---- one worker at a time
    def _kick(self):
        if self.busy:
            return
        if self.pending is not None:
            v, final = self.pending
            wait = MIN_GAP - (time.monotonic() - self.last_write)
            if wait > 0 and not final:
                if not self.gap.isActive():
                    self.gap.start(int(wait * 1000) + 1)
                return
            self.pending = None
            self.last_write = time.monotonic()
            self.writes += 1
            self._start(Op("final" if final else "write", v))
        elif self.want_read:
            self.want_read = False
            self._start(Op("read"))
        else:
            self.settled.emit()

    def _start(self, op):
        self.busy = True
        _threads.add(op)
        op.done.connect(self._done)
        op.finished.connect(lambda op=op: _threads.discard(op))
        op.start()

    def _done(self, kind, value, result):
        self.busy = False
        if kind == "read":
            level, panel_info = result if isinstance(result, tuple) else (result, None)
            self.panel = panel_info
            if panel_info is not None:
                min_pct = max(0, min(100, int(panel_info.get("min", brightness.PANEL_MIN))))
                if (self.slider.minimum(), self.slider.maximum()) != (min_pct, 100):
                    self._filling = True
                    try:
                        self.slider.setRange(min_pct, 100)
                    finally:
                        self._filling = False
                self.stored.setText("Stored: internal backlight (%s)   ·   set with nfua-osd" % panel_info["id"])
                self._available(True)
                if level is not None and self.pending is None and not self.slider.isSliderDown():
                    self._show(level)
                    self._remember(self.slider.value())
            elif level is None:
                self._available(False)
            else:
                self._available(True)
                if self.pending is None and not self.slider.isSliderDown():
                    self._show(level)
                    self._remember(level)
        elif result is False:
            if self.panel is not None:
                self._available(True)
                if kind == "final" and self.pending is None:
                    self.want_read = True
            else:
                self.pending = None
                self._available(False)
        elif kind == "final" and self.pending is None:
            self._remember(max(self.slider.minimum(), int(value)) if self.panel is not None else value)
        self._kick()

    def _remember(self, v):
        try:
            if store.own_get("brightness_last") != int(v):
                store.own_set("brightness_last", int(v))
        except OSError:
            pass

    # ---- follow changes made elsewhere: on show and on window focus, never by a timer
    def reread(self):
        if self.slider.isSliderDown() or self.pending is not None:
            return
        self.want_read = True
        self._kick()

    def showEvent(self, e):
        super().showEvent(e)
        self.reread()

    def eventFilter(self, obj, e):
        if obj is self.win and e.type() == QEvent.Type.WindowActivate and self.isVisible():
            self.reread()
        return False
