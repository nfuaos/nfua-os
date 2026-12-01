"""The status pill (osd.py) offscreen: `done` hides it, but never an error / quiet-mic hint that is
still in its read time (the daemon sends `done` right after the empty-result error)."""
import io
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import wire  # noqa: E402,F401  (finds the library)
from nfua_common import testing  # noqa: E402
from nfua_common.testing import offscreen  # noqa: E402
offscreen.setup("nfua-dictate")           # offscreen platform, no DISPLAY, a throwaway HOME
assert os.environ.get("QT_QPA_PLATFORM") == "offscreen" and not os.environ.get("DISPLAY"), "offscreen only"

import osd  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("osd")
app = QApplication([])
pill = osd.DictatePill()


def send(*lines):
    for line in lines:
        sys.stdin = io.StringIO(line + "\n")
        pill._on_stdin()
        app.processEvents()


def spin(secs):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)


send("listening", "transcribing", "done")
t.ok(not pill.isVisible(), "a normal session: done hides the pill")
quiet = "error The microphone gave almost nothing (loudest -70 dB): is it muted? nfua-dictate --again tries once more."
send("listening", "transcribing", quiet, "done")
t.ok(pill.isVisible() and "muted" in pill.label.text(), "done right after the quiet-mic error keeps the hint up",
     pill.label.text())
t.ok(pill.hide_timer.isActive() and pill.hide_timer.interval() == min(9000, 2500 + 40 * len(quiet)),
     "... for its read time (2.5 s + 40 ms a letter, at most 9 s)", pill.hide_timer.interval())
pill.hide_timer.setInterval(300)          # its own timer still hides it (shortened for the test)
pill.hide_timer.start()
spin(0.8)
t.ok(not pill.isVisible(), "... and its own timer hides it afterwards")
send("error Audio capture failed: x")
pill.hide_timer.stop()                    # the read time is over
send("done")
t.ok(not pill.isVisible(), "an error pill whose read time is over: done hides it")
send("error Still nothing recognised", "listening")
t.ok(pill.isVisible() and pill.label.text().startswith("Listening") and not pill.hide_timer.isActive(),
     "a new session replaces the error pill", pill.label.text())
send("done")
t.ok(not pill.isVisible(), "... and its done hides it")
# X3: a window title / heard words are shown as typed, never as markup or a mnemonic
send("listening R&D <b>notes</b>")
t.ok(pill.label.textFormat() == osd.Qt.TextFormat.PlainText and "R&D <b>notes</b>" in pill.label.text(),
     "a window title with & and <b> is plain text", pill.label.text())
send("done")
# X5: a long error wraps inside the screen's width instead of running off both edges
geo = app.primaryScreen().availableGeometry()
send("error " + "Transcription error: " + "a long message from the speech engine " * 12)
t.ok(pill.isVisible() and pill.width() <= geo.width() and pill.x() >= geo.x() and pill.label.wordWrap(),
     "a long error fits the screen (wrapped)", "%d px on a %d px screen" % (pill.width(), geo.width()))
t.ok(pill.height() > pill.label.fontMetrics().height() * 2, "... on several lines", pill.height())
pill.hide_timer.stop()
send("done", "transcribing")
t.ok(not pill.label.wordWrap() and pill.width() < geo.width(), "a short text again: one line", "%d px, wrap %s, screen %s" % (pill.width(), pill.label.wordWrap(), geo))
send("done")
testing.qt_exit(t)
