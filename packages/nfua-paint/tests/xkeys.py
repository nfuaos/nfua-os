"""Real key presses for the hidden-screen tests: the common library's shared sender
(never `xdotool key`, never `xdotool type`).  Mouse calls stay on xdotool."""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # noqa: E402
import wire  # noqa: E402,F401  (puts the library on sys.path)
from nfua_common.testing import keys as _keys  # noqa: E402


DISPLAY = None        # the test's private screen; set by use() (the tests drop $DISPLAY from their own env)


def use(display):
    global DISPLAY
    DISPLAY = display


class _on_screen:
    """$DISPLAY is set only while the sender runs, so the test process never has it otherwise."""
    def __enter__(self):
        self.old = os.environ.get("DISPLAY")
        os.environ["DISPLAY"] = DISPLAY

    def __exit__(self, *a):
        if self.old is None:
            os.environ.pop("DISPLAY", None)
        else:
            os.environ["DISPLAY"] = self.old


def _aim(wid):
    """Focus `wid` (xdotool windowfocus, no key) and make the sender check that it is the active
    window.  A bare X screen (`--no-wm`) has no active-window property: nothing to check there."""
    subprocess.run(["xdotool", "windowfocus", "--sync", str(wid)], capture_output=True, timeout=20,
                   env=dict(os.environ, DISPLAY=DISPLAY, HOME=os.environ.get("REAL_HOME") or os.path.expanduser("~")))
    _keys.target(int(wid) if _keys.active_window() else 0)


def press(wid, *combos, pause=0.15):
    """Each combo is pressed once the window `wid` is the active one."""
    with _on_screen():
        _aim(wid)
        for c in combos:
            _keys.press(c)
            time.sleep(pause)


def type_text(wid, text):
    with _on_screen():
        _aim(wid)
        _keys.type_text(text)
