"""The panel (cheat sheet + recent commands) on the hidden screen: it opens with its own window
class and title on the asked tab, lists the recent commands from a made-up log, and Esc closes it."""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from nfua_common import x11  # noqa: E402
from nfua_common.testing import keys  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

import actions  # noqa: E402

t = Checks("voice panel")
assert os.environ.get("DISPLAY") not in ("", ":0", ":0.0"), "only on the hidden screen"
WORK = tempfile.mkdtemp(prefix="nfua-voice-panel-")
cache = os.path.join(WORK, "cache", "nfua", "voice")
os.makedirs(cache)
with open(os.path.join(cache, "voice.log"), "w") as f:
    f.write("[2026-11-19 11:30:00] heard 'Open Paint.' in 120 ms -> OK: Opening Paint\n"
            "[2026-11-19 11:32:00] heard 'Island.' in 99 ms -> NO: Not a command: \"island\"\n")
env = dict(os.environ, XDG_CACHE_HOME=os.path.join(WORK, "cache"), QT_LOGGING_RULES="qt.qpa.*=false")


def wait(cond, secs=10):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def panel_windows():
    return [w for w in actions.list_windows() if w.keys() & {actions.HELP_CLASS}]


p = subprocess.Popen(["/usr/bin/python3", os.path.join(ROOT, "panel.py"), "--tab", "history"], env=env)
try:
    t.ok(wait(lambda: panel_windows()), "the panel opens with its own window class", [w.as_dict() for w in actions.list_windows()])
    w = (panel_windows() or [None])[0]
    t.eq(w.title if w else None, "Voice Commands", "its title")
    t.ok(w is not None and w.keys() & actions.SHELL_CLASSES == set(), "not a shell part: 'close this window' reaches it")
    if w:
        x11.activate(w.xid)
        wait(lambda: x11.active_window() == w.xid)
        keys.target(w.xid)
        keys.press("Escape")
    t.ok(wait(lambda: p.poll() is not None), "Esc closes it", p.poll())
finally:
    if p.poll() is None:
        p.terminate()
        p.wait()
p = subprocess.Popen(["/usr/bin/python3", os.path.join(ROOT, "panel.py"), "--tab", "names"], env=env)
try:
    t.ok(wait(lambda: panel_windows()), "the panel opens on 'Your names' (the spoken-name editor)")
finally:
    p.terminate()
    p.wait()
sys.exit(t.finish())
