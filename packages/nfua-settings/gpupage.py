"""Display > Graphics: the power limit of the graphics card (gpu.py does the reading and asks the helper)."""
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

import controls
import look
import gpu
from displaypage import Job, _threads

NO_HELPER = ("Changing it needs Settings' system part (the root helper, installed once with your password: "
             "install.py --helper). Until then the limit is only shown.")


class GpuPowerWidget(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.data, self.busy, self.jobs = win, None, False, 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 8)
        lay.setSpacing(5)
        lay.addWidget(QLabel("Power limit of the graphics card"))
        row = QHBoxLayout()
        self.slider = controls.Slider(Qt.Orientation.Horizontal)
        self.slider.setMinimumWidth(320)
        look.styled(self.slider, controls.SLIDER)                 # the Settings slider, both modes (Wave B2)
        self.slider.setPageStep(5)
        self.slider.setEnabled(False)
        self.slider.installEventFilter(self)
        self.watts = QLabel("")
        self.watts.setMinimumWidth(70)
        row.addWidget(self.slider)
        row.addWidget(self.watts)
        row.addStretch(1)
        lay.addLayout(row)
        self.facts = QLabel("Reading the card…")
        self.facts.setObjectName("dim")
        self.facts.setWordWrap(True)
        controls.selectable(self.facts)
        lay.addWidget(self.facts)
        bar = QHBoxLayout()
        self.apply, self.default = QPushButton("Apply"), QPushButton("Restore default")
        for b in (self.apply, self.default):
            b.setEnabled(False)
            bar.addWidget(b)
        bar.addStretch(1)
        lay.addLayout(bar)
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        self.msg.hide()
        lay.addWidget(self.msg)
        stored = QLabel("Stored: the driver (nvidia-smi -pl, at once) and the boot setter "
                        "%s (its one number is replaced, nothing is added), through the root helper "
                        "io.github.nfuaos.Gpu1 after your password. Clocks and variable refresh are not touched." % gpu.UNIT)
        stored.setObjectName("stored")
        stored.setWordWrap(True)
        controls.selectable(stored)
        lay.addWidget(stored)
        self.slider.valueChanged.connect(self._moved)
        self.apply.clicked.connect(lambda: self._set(self.slider.value()))
        self.default.clicked.connect(lambda: self.data and self._set(int(round(self.data["limits"]["default"]))))
        self.reread()

    # ---- reading
    @staticmethod
    def read():
        d = {"limits": gpu.limits()}
        d["boot"], d["boot_state"] = gpu.boot_value()
        d["helper"] = gpu.helper_ready()
        d["gate"] = gpu.gate()
        return d

    def _run(self, tag, fn):
        self.busy = True
        self.jobs += 1
        job = Job(tag, fn)
        _threads.add(job)
        job.done.connect(self._done)
        job.finished.connect(lambda job=job: _threads.discard(job))
        job.start()

    def reread(self):
        if not self.busy:
            self._run("read", self.read)

    def _done(self, tag, result, error):
        self.busy = False
        if tag == "read":
            if error is not None:
                self.data = None
                self.facts.setText("The card's power limit cannot be read: %s" % error)
                self._buttons()
                return
            self._show(result)
        else:
            if error is not None:
                self.say(error)
            else:
                self.say("Saved: %d W now%s." % (result["applied"], "" if result.get("persisted") else
                                                  " (for this boot only: %s)" % result.get("detail", "")), ok=True)
            self._run("read", self.read)

    def _show(self, d):
        self.data = d
        lim = d["limits"]
        self.slider.blockSignals(True)
        self.slider.setRange(int(lim["min"]), int(lim["max"]))
        self.slider.setValue(int(round(lim["current"])))
        self.slider.blockSignals(False)
        boot = {"ours": "%s W at boot" % ("%d" % d["boot"] if d["boot"] is not None else "?"),
                "missing": "no boot setter yet (the card starts at its default)",
                "foreign": "the boot setter has another form: a change lasts until the next restart"}[d["boot_state"]]
        self.facts.setText("Now %d W   ·   default %d W   ·   the card allows %d to %d W   ·   %s" % (
            lim["current"], lim["default"], lim["min"], lim["max"], boot))
        if d["gate"]:
            self.say(d["gate"])
        elif not d["helper"]:
            self.say(NO_HELPER)
        self._moved()

    def _moved(self, *_a):
        self.watts.setText("%d W" % self.slider.value())
        self._buttons()

    def _buttons(self):
        ok = self.data is not None and self.data["helper"] and not self.data["gate"] and not self.busy
        self.slider.setEnabled(self.data is not None and ok)
        cur = int(round(self.data["limits"]["current"])) if self.data else None
        self.apply.setEnabled(ok and self.slider.value() != cur)
        self.default.setEnabled(ok and cur != int(round(self.data["limits"]["default"])))

    def say(self, text, ok=False):
        self.msg.setObjectName("ok" if ok else "err")
        self.msg.style().unpolish(self.msg)
        self.msg.style().polish(self.msg)
        self.msg.setText(text)
        self.msg.setVisible(bool(text))

    # ---- the change
    def _set(self, watts):
        if self.busy or not self.data:
            return
        self.say("Asking for your password…", ok=True)
        self._buttons()
        self._run("set", lambda: gpu.set_limit(watts))
        self._buttons()

    def showEvent(self, e):
        super().showEvent(e)
        self.reread()

    def eventFilter(self, obj, e):
        if obj is self.slider and e.type() == QEvent.Type.Wheel and not obj.hasFocus():
            e.ignore()
            return True
        return False

