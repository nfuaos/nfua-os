#!/usr/bin/python3
"""Runs INSIDE a hidden session (tests/test_hidden.sh): nfua_common.keys (0.2.2), the production
key sender: activate, type_text, paste, held modifiers, the spare keycode put back after an
error / SIGTERM / SIGKILL, the recorder."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import os
import signal
import subprocess
import sys
import tempfile
import time

from nfua_common import keys, x11
from nfua_common.testing import keys as tkeys
from nfua_common.testing.check import Checks

t = Checks("hidden send keys")
if os.environ["DISPLAY"] in (":0", ":0.0") or not os.environ.get("W"):
    sys.exit("refusing: not inside a hidden session")

from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget

DPY = os.environ["DISPLAY"]
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return bool(cond())


class Pad(QWidget):
    def __init__(self, title):
        super().__init__()
        self.setWindowTitle(title)
        self.edit = QLineEdit()
        self.returns = 0
        self.edit.returnPressed.connect(self._ret)
        QVBoxLayout(self).addWidget(self.edit)
        self.resize(500, 120)

    def _ret(self):
        self.returns += 1


def send(fn, *args, **kw):
    """Run a keys call in a thread while this Qt loop keeps handling events (a real sender is
    another process: the window must read the keymap while the keys come)."""
    import threading
    box = {}

    def run():
        try:
            box["v"] = fn(*args, **kw)
        except BaseException as e:      # noqa: BLE001
            box["e"] = e
    th = threading.Thread(target=run)
    th.start()
    while th.is_alive():
        spin(20)
    if "e" in box:
        raise box["e"]
    return box.get("v")


def state():
    """(marked keycodes, modifier keys down)."""
    with keys._Conn(DPY) as c:
        mods = {c.x.XStringToKeysym(n.encode()) for n in keys.MODIFIERS}
        down = [kc for kc in c.keys_down() if c.keysym(kc) in mods]
        return c.marked(), down


def mapped(kc):
    with keys._Conn(DPY) as c:
        return any(c.mapping(kc))


def spare():
    with keys._Conn(DPY) as c:
        return c.spares()[0]


app = QApplication(["hidden-sendkeys"])
a, b = Pad("Send A"), Pad("Send B")
a.show(); spin(300)
b.show(); spin(300)
ida, idb = int(a.winId()), int(b.winId())

# ---------------------------------------------------------------- guard + activate
t.eq(keys.check(), DPY, "check(): the harness's own hidden screen is accepted in a test run")
t.raises(keys.Refused, lambda: keys.check(":0"), "...a test run never reaches :0")
t.ok(keys.Refused is tkeys.Refused, "keys.Refused is the test helper's class")
t.ok(keys.activate(ida, 3.0) and x11.active_window(DPY) == ida, "activate(A): True once A really is active")
t.ok(keys.activate(idb, 3.0) and x11.active_window(DPY) == idb, "activate(B): switches to B")
t0 = time.monotonic()
t.eq(keys.activate(0x3ffff00, 0.6), False, "activate(no such window): False")
t.ok(time.monotonic() - t0 < 2.0, "...within its timeout")
keys.activate(ida, 3.0)
a.edit.setFocus(); spin(150)

# ---------------------------------------------------------------- type_text
free = spare()
text = "Hello, світ! € ✓ ÄÖü 123"
n = send(keys.type_text, text)
t.ok(until(lambda: a.edit.text() == text), "type_text: Latin, Cyrillic, symbols and Latin-1 arrive as typed", a.edit.text())
t.eq(n, len(text), "...it returns the number of characters sent")
t.eq((state()[0], mapped(free)), ([], False), "...the spare keycodes are empty again and no mark is left")
a.edit.clear()
send(keys.type_text, "a\n")
t.ok(until(lambda: a.returns == 1 and a.edit.text() == "a"), "newline = Return", (a.returns, a.edit.text()))
t.raises(ValueError, lambda: keys.type_text("x\x07y"), "a control character is refused")
t.eq(a.edit.text(), "a", "...before anything was sent")
a.edit.clear()
tkeys.layouts("us,ua")
tkeys.group(1)
send(keys.type_text, "abc ґ€")
t.ok(until(lambda: a.edit.text() == "abc ґ€"), "with the Ukrainian layout active: the same text (Latin by spare keycodes now)", a.edit.text())

a.edit.clear()
with keys._Conn(DPY) as c:
    nspare = len(c.spares())
many = "".join(chr(0x4E00 + i) for i in range(nspare + 5))
send(keys.type_text, many, settle=0.1)
t.ok(until(lambda: a.edit.text() == many), "more distinct characters (%d) than spare keycodes (%d): typed in parts" % (len(many), nspare),
     len(a.edit.text()))
t.eq(state()[0], [], "...no mark left")

# held modifiers (the user still holds Ctrl and the dictation key)
a.edit.clear()
tkeys.hold("ctrl"); tkeys.hold("Scroll_Lock"); tkeys.hold("alt")
t.ok(len(state()[1]) == 3, "(Ctrl, Scroll Lock and Alt are down)", state())
send(keys.type_text, "xy✓")
t.ok(until(lambda: a.edit.text() == "xy✓"), "type_text lets go of held modifiers first: text, not shortcuts", a.edit.text())
t.eq(state()[1], [], "...no modifier is down afterwards")

# ---------------------------------------------------------------- paste
QApplication.clipboard().setText("pasted ✓")
spin(100)
a.edit.clear()
t.eq(tkeys.group(), 1, "(the Ukrainian layout is still active)")
tkeys.hold("shift"); tkeys.hold("Scroll_Lock"); tkeys.hold("alt")
t.ok(send(keys.paste), "paste() sends")
t.ok(until(lambda: a.edit.text() == "pasted ✓"), "paste: Ctrl+V by key position arrives with Ukrainian active and Shift / Alt / Scroll Lock held",
     a.edit.text())
t.eq(state()[1], [], "...and nothing is left down")
tkeys.group(0)

# ---------------------------------------------------------------- nothing stays remapped
a.edit.clear()
real_key = keys._Conn.key
calls = []


def broken(self, kc, down):
    calls.append(kc)
    if len(calls) == 3:
        raise OSError("simulated failure")
    real_key(self, kc, down)


keys._Conn.key = broken
try:
    t.raises(OSError, lambda: send(keys.type_text, "ab€✓cd"), "an error during type_text goes on to the caller")
finally:
    keys._Conn.key = real_key
t.eq((state()[0], mapped(free)), ([], False), "...after the spare keycodes were emptied and the mark removed")

child = ("import sys; sys.path.insert(0, %r); from nfua_common import keys; print('go', flush=True); "
         "keys.type_text('\u2713' * 400, step=0.02, settle=0.1)" % ROOT)


def run_child(sig):
    a.edit.clear()
    p = subprocess.Popen([sys.executable, "-c", child], stdout=subprocess.PIPE, text=True)
    p.stdout.readline()
    until(lambda: len(a.edit.text()) >= 3, 5)
    p.send_signal(sig)
    p.wait(10)
    spin(150)
    return p.returncode


rc = run_child(signal.SIGTERM)
t.eq(rc, -signal.SIGTERM, "SIGTERM while typing: the sender still dies by SIGTERM")
t.eq((state()[0], mapped(free)), ([], False), "...after it emptied the spare keycode")
got = len(a.edit.text())
t.ok(0 < got < 400, "(it was stopped part-way: %d characters)" % got)
rc = run_child(signal.SIGKILL)
mark = state()[0]
t.ok(rc == -signal.SIGKILL and mark == [free] and mapped(free), "SIGKILL while typing: the keycode stays mapped, the root window marks it",
     (rc, mark, free))
t.eq(keys.repair(), [free], "repair() puts it back and names it")
t.eq((state()[0], mapped(free)), ([], False), "...empty and unmarked")
run_child(signal.SIGKILL)
a.edit.clear()
send(keys.type_text, "ok✓")
t.ok(until(lambda: a.edit.text() == "ok✓") and state()[0] == [] and not mapped(free),
     "the next type_text after a kill repairs first, then types", (a.edit.text(), state()))

# ---------------------------------------------------------------- recorder
rec = os.path.join(tempfile.mkdtemp(dir=os.environ["W"]), "keys.jsonl")
os.environ[keys.RECORD_ENV] = rec
a.edit.clear()
keys.activate(idb, 1)
keys.type_text("not sent")
keys.paste()
del os.environ[keys.RECORD_ENV]
spin(200)
t.eq(keys.recorded(rec), [{"op": "activate", "window": idb, "timeout": 1}, {"op": "type", "text": "not sent"}, {"op": "paste"}],
     "recorder: every call is written down")
t.eq((a.edit.text(), x11.active_window(DPY)), ("", ida), "...and nothing reached the screen")

a.close(); b.close()
tkeys.close()
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
