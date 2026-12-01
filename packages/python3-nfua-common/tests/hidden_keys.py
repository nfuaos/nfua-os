#!/usr/bin/python3
"""Runs INSIDE a hidden session (tests/test_hidden.sh): nfua_common.testing.keys under xfwm4."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702 (0.1.23: never by hand)
import os
import subprocess
import sys
import time

from nfua_common import x11
from nfua_common.testing import keys
from nfua_common.testing.check import Checks

t = Checks("hidden keys")
if os.environ["DISPLAY"] in (":0", ":0.0") or not os.environ.get("W"):
    sys.exit("refusing: not inside a hidden session")

from PyQt6.QtCore import QEventLoop, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget

from nfua_common.qt import widgets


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
    """Records every key press as (key name, modifiers)."""

    def __init__(self, title):
        super().__init__()
        self.setWindowTitle(title)
        self.seen = []
        self.edit = QLineEdit()
        QVBoxLayout(self).addWidget(self.edit)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.resize(400, 120)

    def keyPressEvent(self, ev):
        if not ev.isAutoRepeat():
            mods = ev.modifiers()
            names = [n for n, m in (("ctrl", Qt.KeyboardModifier.ControlModifier), ("shift", Qt.KeyboardModifier.ShiftModifier),
                                    ("alt", Qt.KeyboardModifier.AltModifier), ("super", Qt.KeyboardModifier.MetaModifier)) if mods & m]
            self.seen.append((Qt.Key(ev.key()).name.replace("Key_", ""), "+".join(names)))


app = QApplication(["hidden-keys"])
a, b = Pad("Pad A"), Pad("Pad B")
a.show(); spin(300)
b.show(); spin(300)
widgets.raise_window(a)
ida, idb = int(a.winId()), int(b.winId())
t.ok(until(lambda: x11.active_window() == ida), "(Pad A is active)")
a.setFocus(); spin(100)

# ---------------------------------------------------------------- the guard
t.eq(keys.check_display(), os.environ["DISPLAY"], "the harness's own display is accepted")
for d, why in ((":0", "the real desktop"), (":0.0", "the real desktop"), ("", "no display"), (":77", "another display")):
    t.raises(keys.Refused, lambda d=d: keys.check_display(d), "check_display() refuses %s (%r)" % (why, d))
t.raises(keys.Refused, lambda: keys.check_display(env={"DISPLAY": os.environ["DISPLAY"]}),
         "...and this display too when the harness marker is missing")
t.eq(keys._server_comm(os.environ["DISPLAY"]), "Xvfb", "the X server behind the display is an Xvfb process")

# ---------------------------------------------------------------- single keys
keys.target(ida)
for name, want in (("F11", "F11"), ("F5", "F5"), ("F10", "F10"), ("F12", "F12"), ("Escape", "Escape"), ("esc", "Escape"),
                   ("Menu", "Menu"), ("Left", "Left"), ("pgdn", "PageDown"), ("d", "D"), ("7", "7")):
    del a.seen[:]
    keys.press(name)
    spin(120)
    t.eq(a.seen, [(want, "")], "press(%r) arrives as that key alone, no modifier" % name)
for combo, want in (("alt+d", [("Alt", "alt"), ("D", "alt")]), ("ctrl+shift+Escape", [("Control", "ctrl"), ("Shift", "ctrl+shift"), ("Escape", "ctrl+shift")]),
                    ("alt+F11", [("Alt", "alt"), ("F11", "alt")]), ("D", [("Shift", "shift"), ("D", "shift")]),
                    ("ctrl+plus", [("Control", "ctrl"), ("Shift", "ctrl+shift"), ("Plus", "ctrl+shift")])):
    del a.seen[:]
    keys.press(combo)
    spin(120)
    t.eq(a.seen, want, "press(%r)" % combo)
t.raises(KeyError, lambda: keys.press("NoSuchKeyName"), "an unknown key name is an error")

# ---------------------------------------------------------------- hold / release
del a.seen[:]
keys.hold("alt"); spin(80)
keys.press("x"); spin(80)
keys.press("y"); spin(80)
keys.release("alt"); spin(80)
keys.press("z"); spin(120)
t.eq(a.seen, [("Alt", "alt"), ("X", "alt"), ("Y", "alt"), ("Z", "")], "hold('alt') stays down over several presses, release() ends it")
del a.seen[:]
with keys.held("ctrl", "shift"):
    keys.press("s")
spin(80)
keys.press("q"); spin(120)
t.eq(a.seen[2:], [("S", "ctrl+shift"), ("Q", "")], "with keys.held(...): released at the end of the block")

# ---------------------------------------------------------------- typing
a.edit.setFocus(); spin(100)
keys.type_text("Hello, World 123! a_b+c=d?")
spin(200)
t.eq(a.edit.text(), "Hello, World 123! a_b+c=d?", "type_text(): capitals and punctuation with Shift")

# ---------------------------------------------------------------- layouts
t.eq(keys.current_layouts(), ["us"], "a fresh hidden screen has the us layout only")
a.edit.clear()
keys.type_text("x і"); spin(250)
t.eq(a.edit.text(), "x і", "type_text() with Ukrainian text and no layouts() call: ua is added on demand")
t.eq(keys.current_layouts(), ["us", "ua"], "...behind the layouts the screen had")
t.eq(keys.group(), 0, "...and the active group is the first again")
a.edit.clear()
t.ok(keys.layouts("us,ua"), "layouts('us,ua') on the hidden screen")
t.eq(keys.group(), 0, "the first layout is active")
a.edit.clear()
keys.press("d"); spin(100)
t.eq(a.edit.text(), "d", "US group: the D key types d")
t.eq(keys.group(1), 1, "group(1) switches to the second layout")
a.edit.clear()
keys.press("d"); spin(100)
t.eq(a.edit.text(), "в", "Ukrainian group: the same D KEY types в (keys go by position)")
a.setFocus(); spin(80)
del a.seen[:]
keys.press("alt+d"); spin(120)
t.ok(len(a.seen) == 2 and a.seen[0] == ("Alt", "alt") and a.seen[1][1] == "alt", "alt+d under the Ukrainian layout is Alt + that key", a.seen)
a.edit.setFocus(); spin(80)
a.edit.clear()
keys.type_text("привіт, d Їжак"); spin(250)
t.eq(a.edit.text(), "привіт, d Їжак", "type_text() mixes both layouts, switching the group as needed")
t.eq(keys.group(), 1, "...and puts the group back")
keys.group(0)
a.edit.clear()
keys.type_text("ok я"); spin(200)
t.eq((a.edit.text(), keys.group()), ("ok я", 0), "the same from the US group")
t.raises(KeyError, lambda: keys.type_text("漢"), "a character no layout has is an error")

# ---------------------------------------------------------------- the focus race
a.setFocus(); spin(80)
del a.seen[:], b.seen[:]
t0 = time.monotonic()
try:
    keys.press("F2", window=idb)
    raised = False
except RuntimeError as e:
    raised = "not active" in str(e)
t.ok(raised and time.monotonic() - t0 >= 2.5 and not a.seen and not b.seen,
     "a press for a window that is not active is refused after the wait, nothing pressed", (raised, a.seen, b.seen))
QTimer.singleShot(400, lambda: widgets.raise_window(b))       # the window becomes active a little later
keys.target(idb)
import threading
th = threading.Thread(target=lambda: keys.press("F3"))
th.start()
t.ok(until(lambda: b.seen == [("F3", "")], 5), "press() waits for its target window to become active, then presses", (a.seen, b.seen))
th.join(3)
t.eq(a.seen, [], "...and the other window saw nothing")

# ---------------------------------------------------------------- bare key events (timing tests)
widgets.raise_window(b); until(lambda: x11.active_window() == idb)
b.setFocus(); spin(100)
del b.seen[:]
t0 = time.monotonic()
keys.down("alt"); keys.down("j"); keys.up("j"); keys.up("alt")
took = time.monotonic() - t0
spin(150)
t.ok(b.seen == [("Alt", "alt"), ("J", "alt")] and took < 0.02, "keys.down / keys.up: the bare events, no pause (%.1f ms for four)" % (took * 1000), b.seen)
t0 = time.monotonic()
keys.hold("shift", settle=0); keys.release("shift", settle=0)
t.ok(time.monotonic() - t0 < 0.02, "hold(settle=0) / release(settle=0) do not pause either")
spin(100)

# ---------------------------------------------------------------- the mouse
from nfua_common.testing import mouse


class Board(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Board")
        self.setMouseTracking(True)
        self.ev = []
        self.resize(500, 300)

    def mousePressEvent(self, e):
        self.ev.append(("press", e.button().name, int(e.position().x()), int(e.position().y()), bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)))

    def mouseReleaseEvent(self, e):
        self.ev.append(("release", e.button().name, int(e.position().x()), int(e.position().y())))

    def mouseDoubleClickEvent(self, e):
        self.ev.append(("double", e.button().name))

    def mouseMoveEvent(self, e):
        self.ev.append(("move", int(e.position().x()), int(e.position().y())))

    def wheelEvent(self, e):
        self.ev.append(("wheel", 1 if e.angleDelta().y() > 0 else -1))


board = Board()
board.show(); spin(400)
widgets.raise_window(board)
idc = int(board.winId())
t.ok(until(lambda: x11.active_window() == idc), "(the board is active)")
r = board.devicePixelRatioF()


def at(x, y):                                  # widget position (logical) -> screen position (device pixels)
    g = board.mapToGlobal(board.rect().topLeft())
    return int((g.x() + x) * r), int((g.y() + y) * r)


mouse.move(*at(50, 40)); spin(150)
t.eq(mouse.position(), at(50, 40), "mouse.move() puts the pointer there, position() reads it back (device pixels)")
t.ok(("move", 50, 40) in board.ev, "the widget sees the pointer move (hover)", board.ev[-3:])
del board.ev[:]
mouse.click(*at(120, 80), window=idc); spin(150)
t.eq([e for e in board.ev if e[0] != "move"], [("press", "LeftButton", 120, 80, False), ("release", "LeftButton", 120, 80)], "mouse.click(x, y): left press and release at that point")
del board.ev[:]
mouse.click(*at(200, 100), button=3); spin(150)
t.eq([e[:2] for e in board.ev if e[0] in ("press", "release")], [("press", "RightButton"), ("release", "RightButton")], "button=3 is the right button")
del board.ev[:]
mouse.click(*at(200, 100), count=2); spin(200)
t.ok(("double", "LeftButton") in board.ev, "count=2 is a double click", board.ev)
del board.ev[:]
mouse.drag(at(60, 60), at(300, 200)); spin(200)
kinds = [e[0] for e in board.ev]
moves = [e for e in board.ev if e[0] == "move"]
i = kinds.index("press") if "press" in kinds else -1
# (this test process is the app and sleeps during the drag, so Qt merges the moves it finds queued)
t.ok(i >= 0 and board.ev[i][:4] == ("press", "LeftButton", 60, 60) and board.ev[-1] == ("release", "LeftButton", 300, 200)
     and "move" in kinds[i + 1:-1], "mouse.drag(): press at the start, moves with the button down, release at the end", board.ev)
del board.ev[:]
keys.target(idc)
keys.hold("ctrl")
mouse.drag(at(60, 60), at(120, 120))
time.sleep(0.3)
keys.release("ctrl"); spin(200)
keys.target(idb)
press = [e for e in board.ev if e[0] == "press"]
t.ok(press and press[0][4] is True, "a drag with Ctrl held (keys.hold) arrives with the modifier", board.ev[:3])
del board.ev[:]
mouse.scroll(-3, *at(100, 100)); spin(150)
mouse.scroll(2); spin(150)
t.eq([e for e in board.ev if e[0] == "wheel"], [("wheel", -1)] * 3 + [("wheel", 1)] * 2, "mouse.scroll(-3) is three notches down, scroll(2) two up")
del board.ev[:]
x1, y1 = at(250, 150)
p = subprocess.run(["bash", "-c", '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_mouse click %d %d --button 3; nfua_mouse position' % (x1, y1)],
                   capture_output=True, text=True)
spin(200)
t.ok(p.returncode == 0 and p.stdout.strip() == "%d %d" % (x1, y1) and ("press", "RightButton", 250, 150, False) in board.ev,
     "nfua_mouse click X Y --button 3 and nfua_mouse position from bash", (p.stdout, p.stderr, board.ev))
p = subprocess.run(["bash", "-c", '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_mouse wiggle'], capture_output=True, text=True)
t.eq(p.returncode, 2, "nfua_mouse with a wrong word: usage, exit 2")
board.close()
widgets.raise_window(b); until(lambda: x11.active_window() == idb)

# ---------------------------------------------------------------- bash form
env = dict(os.environ)
sh = '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_key "$@"'
del b.seen[:]
p = subprocess.Popen(["bash", "-c", sh, "x", "--title", "Pad B", "press", "ctrl+F4", "F6"], env=env, stderr=subprocess.PIPE, text=True)
until(lambda: p.poll() is not None, 10)
spin(150)
t.eq((p.returncode, b.seen), (0, [("Control", "ctrl"), ("F4", "ctrl"), ("F6", "")]), "nfua_key --title T press A B", p.stderr.read())
b.edit.setFocus(); spin(80)
p = subprocess.Popen(["bash", "-c", sh, "x", "--window", hex(idb), "type", "from bash"], env=env)
until(lambda: p.poll() is not None, 10); spin(200)
t.eq((p.returncode, b.edit.text()), (0, "from bash"), "nfua_key --window ID type TEXT")
p = subprocess.run(["bash", "-c", sh, "x", "press", "F7"], env=dict(env, DISPLAY=":0"), capture_output=True, text=True)
t.ok(p.returncode == 3 and "never the real desktop" in p.stderr, "nfua_key refuses DISPLAY=:0 (exit 3)", (p.returncode, p.stderr))
p = subprocess.run(["bash", "-c", sh, "x", "press", "F7"], env={k: v for k, v in env.items() if k != "NFUA_HIDDEN_DISPLAY"},
                   capture_output=True, text=True)
t.ok(p.returncode == 3 and "not this harness session" in p.stderr, "...and a display without the harness marker", p.stderr)
p = subprocess.run(["bash", "-c", sh, "x", "frobnicate"], env=env, capture_output=True, text=True)
t.eq(p.returncode, 2, "nfua_key with a wrong word: usage, exit 2")
p = subprocess.run(["bash", "-c", sh, "x", "active"], env=env, capture_output=True, text=True)
t.eq(p.stdout.strip(), hex(idb), "nfua_key active prints the active window")
a.close(); b.close()
keys.close()
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
