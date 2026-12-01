#!/usr/bin/env python3
"""Regression tests for the crash / stability pass (2026-11-11), fast and offscreen.

    python3 tests/test_stability.py
Each test pins a bug found by tests/stress.py (the slow, real-process stress run).
"""

import os as _os
import pwd as _pwd
import sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
import libpath  # noqa: E402,F401  (the shared library)
from nfua_common.testing import offscreen as _offscreen  # noqa: E402
_offscreen.setup(app="nfua-eventviewer")   # Qt offscreen, forced; throwaway HOME: never :0
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="evtv-stab-", dir=os.environ.get("TMPDIR"))
os.environ["NFUA_EVENTVIEWER_DATA"] = os.path.join(TMP, "data")
os.environ["NFUA_EVENTVIEWER_WATCHER_CONFIG"] = os.path.join(TMP, "watcher.json")
os.environ["NFUA_EVENTVIEWER_CONFIG"] = os.path.join(TMP, "viewer.json")
sys.stdout.reconfigure(line_buffering=True)
with open(os.environ["NFUA_EVENTVIEWER_WATCHER_CONFIG"], "w") as f:
    json.dump({"inbox_levels": ["critical"], "ignore_selftest": False, "ignore_automation_sessions": False, "notify_critical": False,
               "inbox_per_hour": 1000, "context_delay_seconds": 30}, f)

from PyQt6.QtWidgets import QApplication  # noqa: E402
import journal as J  # noqa: E402
import errorwatch as W  # noqa: E402
import watcher as WT  # noqa: E402

FAILS, CHECKS = [], 0


def check(cond, what):
    global CHECKS
    CHECKS += 1
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


def pump(app, s):
    t = time.time()
    while time.time() - t < s:
        app.processEvents()
        time.sleep(0.005)


def ev(rt, i, prio=2):
    return {"rt": rt, "prio": prio, "level": J.PRIO_LEVEL[prio], "source": "stab-src", "eid": 1000 + i,
            "message": f"stability event {i}", "uid": 1000}


def test_same_timestamp(app):
    """journald gives every line it reads at once the same time: all of them must reach the inbox,
    and a restart must not queue them again."""
    w = WT.Watcher(state={})
    while not w.history_done:
        pump(app, 0.05)
    rt = int(time.time() * 1e6) + 5_000_000
    for i in range(20):
        w.handle(ev(rt, i), live=True)
    check(w.jobs.qsize() + (w._current is not None) == 20, f"20 events with one timestamp -> 20 inbox jobs "
                                                           f"({w.jobs.qsize() + (w._current is not None)})")
    # replay as catch-up history (what a restart reads): nothing is new any more
    w2_jobs = []
    w.jobs.put = lambda j: w2_jobs.append(j)
    for i in range(20):
        w.dedup.last.clear()
        w.handle(ev(rt, i), live=False)
    w.handle(ev(rt, 99), live=False)
    check(len(w2_jobs) == 1, f"catch-up after restart: only the one unseen event at that time is queued ({len(w2_jobs)})")
    w.stop()


def test_stop_keeps_waiting_job(app):
    """The job the writer waits on (context delay) used to be lost on quit."""
    w = WT.Watcher(state={})
    while not w.history_done:
        pump(app, 0.05)
    now = int(time.time() * 1e6)
    for i in range(12):
        w.handle(ev(now + i, 200 + i), live=True)
    t = time.time()
    while w._current is None and time.time() - t < 3:
        time.sleep(0.01)
    t = time.time()
    w.stop()
    took = time.time() - t
    check(len(w.pending_inbox) == 12 and took < 1.5,
          f"quit while the writer waits: all 12 jobs kept ({len(w.pending_inbox)}), stop took {took * 1000:.0f} ms")
    st = W.load_state()
    w3 = WT.Watcher(state=st)
    check(w3.jobs.qsize() + (w3._current is not None) == 12, "next start queues the kept jobs again")
    w3.stop()


def test_excepthook_no_abort():
    """PyQt6 aborts (qFatal, core dump) on an exception escaping a slot unless sys.excepthook is set."""
    code = r'''
import sys, os
sys.path.insert(0, %r)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import crashlog
crashlog.LOG_DIR = %r
crashlog.install("stab")
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication
app = QApplication([])
def boom(): raise ValueError("slot exploded on purpose")
QTimer.singleShot(10, boom)
QTimer.singleShot(200, lambda: (print("STILL-RUNNING", flush=True), app.quit()))
app.exec()
''' % (ROOT, TMP)
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
    log = open(os.path.join(TMP, "stab-error.log")).read() if os.path.exists(os.path.join(TMP, "stab-error.log")) else ""
    check(p.returncode == 0 and "STILL-RUNNING" in p.stdout and "slot exploded on purpose" in log,
          f"exception in a Qt slot is logged and the app goes on (rc {p.returncode})")


def test_sink_after_session_deleted(app):
    """A reader thread delivering into a log the window already dropped must not raise."""
    import eventviewer as EV
    s = EV.LogSession(J.LogSpec("x", "x", flags=0, matches=["PRIORITY=0"]))
    s.stop()
    from PyQt6 import sip
    sip.delete(s)                          # the Qt side is gone, the Python wrapper is left
    try:
        s._sink("strings", [(0, "x")])
        ok = True
    except Exception as e:                 # noqa: BLE001
        ok = False
        print("   ", type(e).__name__, e)
    check(ok, "late data for a dropped log is ignored")


def test_viewer_signal_and_autoclose():
    """SIGTERM right at start-up (during imports) and the clean close path: exit 0, no helper left."""
    import signal
    env = dict(os.environ)
    # (before ~30 ms the interpreter itself is still starting: no handler can exist yet, nothing to lose)
    for delay, sig in ((0.08, signal.SIGTERM), (0.12, signal.SIGINT), (None, None)):
        e = dict(env, EVENTVIEWER_AUTOCLOSE_MS="400")
        p = subprocess.Popen([sys.executable, "-X", "faulthandler", os.path.join(ROOT, "eventviewer.py"), "system"],
                             env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if delay:
            time.sleep(delay)
            p.send_signal(sig)
        out = p.communicate(timeout=30)[0]
        bad = [x for x in ("Traceback", "Fatal Python error", "Segmentation") if x in out]
        what = f"{signal.Signals(sig).name} after {int(delay * 1000)} ms" if sig else "auto-close while loading"
        check(p.returncode == 0 and not bad, f"viewer {what}: exit 0, no traceback (rc {p.returncode})")


def test_vacuum_follow():
    """Saved .journal files are not followed (they never change); deleting them mid-read is fine."""
    import glob
    import shutil
    src = sorted(glob.glob("/var/log/journal/*/user-1000@*.journal"), key=os.path.getsize)[:2]
    copies = []
    for f in src:
        c = os.path.join(TMP, os.path.basename(f))
        shutil.copy(f, c)
        copies.append(c)
    spec = J.LogSpec("saved", "saved", files=copies)
    st = J.load_sync(spec)
    for c in copies:
        os.remove(c)
    got = []
    ld = J.Loader(J.LogSpec("saved", "saved", files=copies), follow=False)
    ld.start(lambda k, d: got.append(k))
    ld.thread.join(10)
    check(st.n > 0 and "error" in got, f"reading deleted files reports an error instead of hanging ({st.n} read before)")


def main():
    app = QApplication(sys.argv[:1])
    test_same_timestamp(app)
    test_stop_keeps_waiting_job(app)
    test_sink_after_session_deleted(app)
    test_excepthook_no_abort()
    test_viewer_signal_and_autoclose()
    test_vacuum_follow()
    print(f"\n{CHECKS - len(FAILS)}/{CHECKS} checks passed  (temp: {TMP})")
    os._exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
