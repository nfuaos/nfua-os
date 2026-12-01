"""Opening the panel: hand over to a running panel process, or become it."""
import os
import subprocess
import sys

from nfua_common import instance, lockwatch

from . import hotkeys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def main(args, what="SHOW"):
    if lockwatch.is_session_locked():
        return 1
    r = instance.ask(hotkeys.panel_sock(), what, timeout=5)
    if r:
        return 0
    if r == "":
        print("nfua-overlay: the open panel does not answer", file=sys.stderr)
        return 1
    sys.argv[0] = "nfua-overlay"
    from .ui import app
    return app.main(what)


def toggle():
    """The panel hotkey: toggle a running panel, or start one (detached) that opens at once."""
    if lockwatch.is_session_locked():
        return 1
    r = instance.ask(hotkeys.panel_sock(), "TOGGLE", timeout=3)
    if r:
        return 0
    subprocess.Popen([sys.executable, os.path.join(HERE, "run.py")], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
    return 0
