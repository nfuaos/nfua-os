#!/usr/bin/python3
"""Runs INSIDE a hidden session (tests/test_hidden.sh): nfua_common.qt.quit_on_signals (0.2.5).
An idle window (a label, no blinking cursor: the loop sleeps in poll) must quit in < 2 s on
SIGTERM, SIGINT and SIGHUP; a control child with a plain signal.signal handler shows the old
hang. Every child is this test's own process, killed by pid."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import os
import select
import signal
import subprocess
import sys
import time

from nfua_common.testing.check import Checks

t = Checks("hidden signals")
if os.environ["DISPLAY"] in (":0", ":0.0") or not os.environ.get("W"):
    sys.exit("refusing: not inside a hidden session")
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

CHILD = r'''
import sys, signal, threading
sys.path.insert(0, %r)
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QLabel
app = QApplication(["sig-child"])
w = QLabel("idle"); w.resize(200, 80); w.show()
calls = []
def quit_path():
    calls.append(threading.current_thread() is threading.main_thread())
    QTimer.singleShot(300, app.quit)          # a quit path that takes a moment: a 2nd signal lands in it
if sys.argv[1] == "helper":
    from nfua_common import qt
    h = qt.quit_on_signals(app, quit_path)
else:
    signal.signal(signal.SIGTERM, lambda *_: QTimer.singleShot(0, quit_path))
QTimer.singleShot(200, lambda: print("ready", flush=True))
app.exec()
print("calls", len(calls), "main" if all(calls) else "other", "fired", getattr(h, "fired", None) if sys.argv[1] == "helper" else "-", flush=True)
''' % ROOT


def start(kind):
    p = subprocess.Popen([sys.executable, "-c", CHILD, kind], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    r, _, _ = select.select([p.stdout], [], [], 15)
    ok = bool(r) and p.stdout.readline().strip() == "ready"
    time.sleep(1.5)                           # let the loop fall asleep
    return p, ok


def wait_exit(p, limit):
    t0 = time.monotonic()
    try:
        p.wait(limit)
    except subprocess.TimeoutExpired:
        return None
    return time.monotonic() - t0


children = []
try:
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        name = signal.Signals(sig).name
        p, ok = start("helper")
        children.append(p)
        t.ok(ok, "(%s child is up and idle)" % name)
        p.send_signal(sig)
        took = wait_exit(p, 5)
        t.ok(took is not None and took < 2.0, "%s: the idle window quits in < 2 s" % name, took)
        out = p.stdout.read()
        t.eq(out.split()[:3], ["calls", "1", "main"], "...through the callback, once, in the GUI thread", out)
        t.eq(p.returncode, 0, "...a clean exit (the app's own quit path)")

    p, ok = start("helper")
    children.append(p)
    p.send_signal(signal.SIGTERM)
    time.sleep(0.05)
    p.send_signal(signal.SIGTERM)
    took = wait_exit(p, 5)
    out = p.stdout.read() if took is not None else ""
    t.eq(out.split()[:2], ["calls", "1"], "two SIGTERMs: the callback still runs once", out)
    t.eq(out.split()[-1:], [str(int(signal.SIGTERM))], "...fired holds the signal that ran it")

    p, ok = start("plain")
    children.append(p)
    p.send_signal(signal.SIGTERM)
    t.ok(wait_exit(p, 2.5) is None, "control: a plain signal.signal handler leaves the idle loop asleep (the old hang)")
finally:
    for p in children:
        if p.poll() is None:
            p.kill()
            p.wait(5)
sys.exit(t.finish())
