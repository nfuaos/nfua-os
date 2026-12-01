"""System > Sound: Output and Input parts (sound.py does the talking).

Output: the device drop-down (the real sinks), master volume with the speaker icon (a click
mutes) and the number. Input: the device drop-down (the real sources, monitors left out), the
live level meter "Test your microphone", the input volume (a click on the microphone mutes).

Nothing blocks the window: one worker at a time runs pactl; while a slider moves only the newest
value is sent, the value it ends on is always sent. Changes made elsewhere (taskbar, keys, a
device plugged in) arrive as events of `pactl subscribe`, which runs only while the page is
shown, as does the meter's `parec`; nothing is polled and no timer runs. With the page closed
or hidden there is no process and no wake-up. A change is made only when the user moves a control.
"""
from PyQt6.QtCore import QEvent, QProcess, QThread, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

import controls
import look
import sound
import store
from look import K
from model import SetError

SLIDER_W = 300                  # logical pixels, the width of a Settings slider
G_MUTE, G_VOL = 0xE74F, (0xE992, 0xE993, 0xE994, 0xE995)      # speaker: muted, 0, low, middle, high
G_MIC = 0xE720
_threads = set()


def speaker_glyph(volume, mute):
    if mute:
        return G_MUTE
    return G_VOL[0 if volume <= 0 else 1 if volume < 34 else 2 if volume < 67 else 3]


def start(cmd):
    """Start the classic Sound dialog (nfua-sound) with the session's environment. True when started."""
    import subprocess
    from nfua_common import scale
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env=scale.child_env())
        return True
    except OSError:
        return False


def dialog(*args):
    """nfua-sound with arguments, or None when it is not installed."""
    exe = store.tool("nfua-sound")
    return [exe] + list(args) if exe else None


class TextLink(QLabel):
    """A blue link line (Device properties, Recording devices)."""
    clicked = pyqtSignal()

    def __init__(self, text):
        super().__init__(text)
        self.setObjectName("soundlink")
        look.styled(self, "QLabel#soundlink { color:%(s_link)s; font-size:14px; }")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enterEvent(self, e):
        f = self.font()
        f.setUnderline(True)
        self.setFont(f)

    def leaveEvent(self, e):
        f = self.font()
        f.setUnderline(False)
        self.setFont(f)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()


def _later(proc):
    try:
        if proc is not None:
            proc.deleteLater()
    except RuntimeError:                              # Qt has deleted it already
        pass


class Job(QThread):
    done = pyqtSignal(object, object, object)       # tag, result, error text or None

    def __init__(self, tag, fn):
        super().__init__()
        self.tag, self.fn = tag, fn

    def run(self):
        try:
            self.done.emit(self.tag, self.fn(), None)
        except (store.Missing, SetError) as e:
            self.done.emit(self.tag, None, str(e))
        except Exception as e:                      # the page must survive anything a tool does
            self.done.emit(self.tag, None, "failed: %s" % e)


class GlyphButton(QWidget):
    """An icon that can be clicked (mute)."""
    clicked = pyqtSignal()

    def __init__(self, code, tip):
        super().__init__()
        self.setFixedSize(28, 30)
        self.glyph = controls.Glyph(code, 18, "s_text", (24, 24), self)
        self.glyph.move(0, 3)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setToolTip(tip)

    def show_glyph(self, code, colour="s_text"):
        if (code, colour) != (self.glyph.code, self.glyph.colour):
            self.glyph.code, self.glyph.colour = code, colour
            self.glyph.update()

    def changeEvent(self, e):
        if e.type() == QEvent.Type.EnabledChange:
            self.glyph.colour = "s_text" if self.isEnabled() else "s_disabled"
            self.glyph.update()
        super().changeEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return):
            self.clicked.emit()
        else:
            super().keyPressEvent(e)


class Meter(QWidget):
    """The level bar of "Test your microphone"."""

    def __init__(self):
        super().__init__()
        self.level = 0.0
        self.setFixedSize(SLIDER_W, 14)

    def set_level(self, v):
        v = max(0.0, min(1.0, v))
        if abs(v - self.level) >= 0.004 or (v == 0.0) != (self.level == 0.0):
            self.level = v
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        y, h = (self.height() - 4) // 2, 4
        p.fillRect(0, y, self.width(), h, QColor(K["s_bar_bg"]))
        if self.level > 0 and self.isEnabled():
            p.fillRect(0, y, max(1, int(self.width() * self.level ** 0.5)), h, QColor(K["s_accent"]))


class Part:
    """The widgets of one direction (output / input)."""

    def __init__(self, kind):
        self.kind = kind
        self.combo = controls.Combo()
        self.combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.slider = controls.Slider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, sound.MAX)
        self.slider.setSingleStep(1)
        self.slider.setPageStep(10)
        self.slider.setFixedWidth(SLIDER_W)
        self.slider.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        look.styled(self.slider, controls.SLIDER)
        self.value = QLabel("")
        self.value.setMinimumWidth(34)
        self.glyph = GlyphButton(G_VOL[3] if kind == "output" else G_MIC, "Mute" if kind == "output" else "Mute the microphone")
        self.none = QLabel("No %s devices found" % kind)
        self.none.setObjectName("dim")
        self.none.hide()
        self.device = None            # the device shown (dict of sound.read), or None


class SoundWidget(QWidget):
    settled = pyqtSignal()            # nothing running and nothing waiting (tests wait on it)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.busy = False
        self.want_read = False
        self.todo = []                # (tag, function) waiting: device and mute changes, in order
        self.pending = {}             # kind -> (name, value, final): the newest volume not yet sent
        self.reads = self.writes = 0
        self.started = []             # the classic dialog's command lines started from here (tests read it)
        self.data = None
        self._filling = False
        self.sub = None               # QProcess: pactl subscribe (only while shown)
        self.rec = None               # QProcess: parec of the input device (only while shown)
        self.rec_source = None
        self.out, self.inp = Part("output"), Part("input")
        self.parts = {"output": self.out, "input": self.inp}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        self.note = QLabel("")
        self.note.setObjectName("lock")
        self.note.setWordWrap(True)
        self.note.hide()
        lay.addWidget(self.note)
        self._section(lay, "Output", self.out, "Choose your output device", "Master volume")
        self._section(lay, "Input", self.inp, "Choose your input device", "Volume")
        self.stored = QLabel("")
        self.stored.setObjectName("stored")
        self.stored.setWordWrap(True)
        lay.addSpacing(6)
        lay.addWidget(self.stored)
        self.message = QLabel("")
        self.message.setObjectName("err")
        self.message.setWordWrap(True)
        self.message.hide()
        lay.addWidget(self.message)
        for part in self.parts.values():
            part.combo.activated.connect(lambda _i, k=part.kind: self._device_chosen(k))
            part.slider.valueChanged.connect(lambda v, k=part.kind: self._moved(k, v))
            part.slider.sliderReleased.connect(lambda k=part.kind: self._released(k))
            part.glyph.clicked.connect(lambda k=part.kind: self._mute_clicked(k))
            part.combo.installEventFilter(self)
            part.slider.installEventFilter(self)
        if win is not None:
            win.installEventFilter(self)
        self._live = []               # the running child processes: ended with the page, whatever way it goes
        self.destroyed.connect(lambda *_a, live=self._live: [(p.kill(), p.waitForFinished(500)) for p in list(live)])
        self._available(False, "")
        self.reread()

    def _child(self, cmd):
        proc = QProcess(self)
        self._live.append(proc)
        proc.finished.connect(lambda *_a, p=proc: self._live.remove(p) if p in self._live else None)
        return proc

    def _section(self, lay, title, part, choose, volume):
        head = QLabel(title)
        head.setObjectName("header")
        head.setContentsMargins(0, 14, 0, 2)
        lay.addWidget(head)
        lay.addWidget(QLabel(choose))
        lay.addWidget(part.combo, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(part.none)
        if dialog() is not None:                      # links under the drop-down: the classic dialog
            part.props = TextLink("Device properties")
            part.props.clicked.connect(lambda k=part.kind: self.open_dialog("--device", self.parts[k].device["name"])
                                       if self.parts[k].device else None)
            lay.addWidget(part.props, 0, Qt.AlignmentFlag.AlignLeft)
            if part.kind == "input":
                part.manage = TextLink("Recording devices")
                part.manage.clicked.connect(lambda: self.open_dialog("--tab", "recording"))
                lay.addWidget(part.manage, 0, Qt.AlignmentFlag.AlignLeft)
        if part.kind == "input":
            lay.addSpacing(10)
            lay.addWidget(QLabel("Test your microphone"))
            row = QHBoxLayout()
            row.setSpacing(8)
            self.meter_icon = controls.Glyph(G_MIC, 18, "s_text", (28, 24))
            row.addWidget(self.meter_icon)
            self.meter = Meter()
            self.meter.setAccessibleName("Test your microphone")
            row.addWidget(self.meter)
            row.addStretch(1)
            lay.addLayout(row)
        lay.addSpacing(10)
        lay.addWidget(QLabel(volume))
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(part.glyph)
        row.addWidget(part.slider)
        row.addSpacing(6)
        row.addWidget(part.value)
        row.addStretch(1)
        lay.addLayout(row)

    # ---- showing
    def _available(self, ok, why):
        for part in self.parts.values():
            have = ok and part.device is not None
            for w in (part.combo, part.slider, part.value, part.glyph) + tuple(
                    x for x in (getattr(part, "props", None),) if x is not None):
                w.setEnabled(have)
        self.meter.setEnabled(ok and self.inp.device is not None)
        self.note.setText("" if ok else ("Not available: " + why if why else "Reading the sound devices…"))
        self.note.setVisible(not ok)

    def _show(self, data):
        self.data = data
        self._filling = True
        try:
            for kind, devices in (("output", data["outputs"]), ("input", data["inputs"])):
                part = self.parts[kind]
                part.device = sound.current(devices)
                names = [d["name"] for d in devices]
                if [part.combo.itemData(i) for i in range(part.combo.count())] != names or \
                        [part.combo.itemText(i) for i in range(part.combo.count())] != [d["title"] for d in devices]:
                    part.combo.clear()
                    for d in devices:
                        part.combo.addItem(d["title"], d["name"])
                part.combo.setVisible(bool(devices))
                part.none.setVisible(not devices)
                d = part.device
                if d is None:
                    part.value.setText("")
                    continue
                if not part.combo.view().isVisible():
                    part.combo.setCurrentIndex(part.combo.findData(d["name"]))
                if not part.slider.isSliderDown() and kind not in self.pending:
                    part.slider.setValue(min(sound.MAX, d["volume"]))
                    part.value.setText(str(d["volume"]))
                if kind == "output":
                    part.glyph.show_glyph(speaker_glyph(d["volume"], d["mute"]))
                    part.glyph.setToolTip("Unmute" if d["mute"] else "Mute")
                else:
                    part.glyph.show_glyph(G_MIC, "s_disabled" if d["mute"] else "s_text")
                    part.glyph.setToolTip("Unmute the microphone" if d["mute"] else "Mute the microphone")
        finally:
            self._filling = False
        self._available(True, "")
        self.stored.setText("Stored: the sound server itself (%s), through pactl   ·   applied at once"
                            % (data["server"] or "PulseAudio / PipeWire"))
        self._listen()

    def say(self, text):
        self.message.setText(text)
        self.message.setVisible(bool(text))

    def open_dialog(self, *args):
        """The classic Sound dialog at a device's properties or a tab (it changes the server itself, when the user clicks there)."""
        cmd = dialog(*args)
        if cmd:
            self.started.append(cmd)
            start(cmd)

    # ---- the user moves a control
    def _device_chosen(self, kind):
        part = self.parts[kind]
        name = part.combo.currentData()
        old = part.device["name"] if part.device else ""
        if self._filling or not name or name == old:
            return
        self.todo.append(("default", lambda: sound.set_default(kind, name, old)))
        self._kick()

    def _mute_clicked(self, kind):
        d = self.parts[kind].device
        if d is None or not self.parts[kind].glyph.isEnabled():
            return
        name, on = d["name"], not d["mute"]
        d["mute"] = on                                    # a second click before the answer toggles back
        self.todo.append(("mute", lambda: sound.set_mute(kind, name, on)))
        self._kick()

    def _moved(self, kind, v):
        part = self.parts[kind]
        if self._filling or part.device is None:
            return
        part.value.setText(str(v))
        if kind == "output":
            part.glyph.show_glyph(speaker_glyph(v, part.device["mute"]))
        self.pending[kind] = (part.device["name"], v, not part.slider.isSliderDown())   # keys, wheel: final
        self._kick()

    def _released(self, kind):
        part = self.parts[kind]
        if part.device is not None:
            self.pending[kind] = (part.device["name"], part.slider.value(), True)
            self._kick()

    # ---- one worker at a time
    def _kick(self):
        if self.busy:
            return
        if self.todo:
            tag, fn = self.todo.pop(0)
            self.writes += 1
            self._start(Job(tag, fn))
        elif self.pending:
            kind = next(iter(self.pending))
            name, v, final = self.pending.pop(kind)
            old = self.parts[kind].device["volume"] if self.parts[kind].device else None
            self.writes += 1
            self._start(Job("final" if final else "volume",
                            lambda: sound.set_volume(kind, name, v, old=old, log=final and v != old)))
        elif self.want_read:
            self.want_read = False
            self.reads += 1
            self._start(Job("read", sound.read))
        else:
            self.settled.emit()

    def _start(self, job):
        self.busy = True
        _threads.add(job)
        job.done.connect(self._done)
        job.finished.connect(lambda job=job: _threads.discard(job))
        job.start()

    def _done(self, tag, result, error):
        self.busy = False
        if tag == "read":
            if error is None:
                self._show(result)
            else:
                self.data = None
                for part in self.parts.values():
                    part.device = None
                self._available(False, error)
                self._stop_meter()
        else:
            self.say(error or "")
            if tag != "volume":                       # show what is REALLY set now
                self.want_read = True
        self._kick()

    # ---- follow changes made elsewhere: by event, only while shown
    def reread(self):
        self.want_read = True
        self._kick()

    def _listen(self):
        """Start the event stream and the meter, when the page is shown and they are not running."""
        if not self.isVisible():
            return
        if self.sub is None:
            cmd = sound.subscribe_cmd()
            if cmd:
                self.sub = self._child(cmd)
                self.sub.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
                self.sub.readyReadStandardOutput.connect(self._event)
                self.sub.finished.connect(self._sub_ended)
                self.sub.start(cmd[0], cmd[1:])
        src = self.inp.device["name"] if self.inp.device else None
        if src != self.rec_source or (src and self.rec is None):
            self._stop_meter()
            cmd = sound.meter_cmd(src)
            if cmd:
                self.rec_source = src
                self.rec = self._child(cmd)
                self.rec.readyReadStandardOutput.connect(lambda p=self.rec: self._samples(p))
                self.rec.finished.connect(lambda *_a, p=self.rec: self._rec_ended(p))
                self.rec.start(cmd[0], cmd[1:])

    def _event(self):
        text = bytes(self.sub.readAllStandardOutput()).decode("utf-8", "replace")
        if any(sound.concerns_devices(line) for line in text.splitlines()):
            self.reread()

    def _sub_ended(self, *_a):
        ended, self.sub = self.sub, None
        _later(ended)
        if self.isVisible():                          # the server went away: show what is true now.
            self.reread()                             # (listening starts again when the page is shown or focused)

    def _samples(self, proc):
        if proc is not self.rec:                      # a block of a listener that was just stopped
            return
        data = bytes(proc.readAllStandardOutput())
        muted = bool(self.inp.device and self.inp.device["mute"])
        self.meter.set_level(0.0 if muted else sound.peak(data))

    def _rec_ended(self, proc):
        if proc is self.rec:
            self.rec = None
            self.meter.set_level(0.0)
        _later(proc)

    def _stop_meter(self):
        proc, self.rec, self.rec_source = self.rec, None, None
        if proc is not None:
            proc.finished.disconnect()
            if proc in self._live:
                self._live.remove(proc)
            proc.kill()
            proc.waitForFinished(500)
            _later(proc)
        self.meter.set_level(0.0)

    def _stop_listening(self):
        proc, self.sub = self.sub, None
        if proc is not None:
            proc.finished.disconnect()
            if proc in self._live:
                self._live.remove(proc)
            proc.kill()
            proc.waitForFinished(500)
            _later(proc)
        self._stop_meter()

    def showEvent(self, e):
        super().showEvent(e)
        self.reread()

    def hideEvent(self, e):
        self._stop_listening()
        super().hideEvent(e)

    def eventFilter(self, obj, e):
        t = e.type()
        if obj is self.win:
            if t == QEvent.Type.WindowActivate and self.isVisible():
                self.reread()
            elif t == QEvent.Type.Hide or (t == QEvent.Type.WindowStateChange and self.win.isMinimized()):
                self._stop_listening()                # a hidden or minimised window listens to nothing
            return False
        if t == QEvent.Type.Wheel and not obj.hasFocus():      # the wheel scrolls the page, never a value
            e.ignore()
            return True
        return False
