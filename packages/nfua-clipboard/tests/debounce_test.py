#!/usr/bin/env python3
"""Driver of debounce.sh: the LAST copy of a quick series must always be recorded.

A second program (own process, own X window) copies N texts with a fixed gap between them, the
last one distinct, then makes no more input and keeps owning the clipboard.  The daemon must
end with that last text as its newest item, whatever the gap (0 ms .. above the 200 ms burst
limit) and whether one owner or two alternate.  Each case runs TRIALS times; the wait is on the
real condition (newest item == last text, up to WAIT seconds), and the time it took is shown."""
import json, os, subprocess, sys, time
OUT, HERE = sys.argv[1], sys.argv[2]
assert os.environ.get("DISPLAY") not in (":0", None)
sys.path.insert(0, HERE)
from PyQt6.QtWidgets import QApplication
import run
app = QApplication(sys.argv[:1])
res = []
TRIALS = int(os.environ.get("TRIALS", "12"))
WAIT = float(os.environ.get("WAIT", "3"))
ONLY = os.environ.get("ONLY", "")            # "inproc" = only the in-process owner cases

CHILD = r'''
import sys, time
from PyQt6.QtCore import QMimeData
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv[:1])
tag, n, gap_ms, hold = sys.argv[1], int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
def pump(sec):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.0005)
for i in range(n):
    md = QMimeData(); md.setText(f"{tag} #{i}" + ("" if i < n - 1 else " LAST"))
    app.clipboard().setMimeData(md)
    pump(gap_ms / 1000)
pump(hold)
'''


def check(name, ok, detail=""):
    res.append(bool(ok)); print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail != "" else ""), flush=True)


def pump(sec, until=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if until and until():
            return True
        time.sleep(0.002)
    return bool(until and until())


def ask(cmd):
    """One command to the daemon WITHOUT blocking this process's event loop: when this process
    owns the clipboard the daemon reads it from us while it answers, so we must keep serving."""
    import socket
    c = socket.socket(socket.AF_UNIX); c.settimeout(0.3); c.connect(run.server_path())
    c.sendall(cmd.encode() + b"\n"); c.setblocking(False)
    data, end = b"", time.time() + 30
    while not data.endswith(b"\n") and time.time() < end:
        try:
            d = c.recv(1 << 20)
            if not d:
                break
            data += d
        except BlockingIOError:
            app.processEvents(); time.sleep(0.001)
    c.close()
    return data.decode()


def stats():
    r = ask("STATS")
    return json.loads(r) if r else None


def newest():
    s = stats()
    return s["previews"][0][2] if s and s["previews"] else ""


def series(tag, n, gap_ms, owners=1):
    """Start `owners` programs one after the other (owner k copies texts k, k+owners, ...) is
    too clever; instead: every program makes a series of its own, one right after the other."""
    procs = []
    t0 = time.time()
    for k in range(owners):
        procs.append(subprocess.Popen([sys.executable, "-c", CHILD, f"{tag}{k}", str(n), str(gap_ms), "2.5"]))
        if k < owners - 1:
            procs[-1].wait() if False else pump(0.05 + n * gap_ms / 1000)
    last = f"{tag}{owners - 1} #{n - 1} LAST"
    ok = pump(WAIT + n * gap_ms / 1000 + 1.0, lambda: newest() == last)
    took = time.time() - t0
    for p in procs:
        p.terminate()
    for p in procs:
        p.wait()
    pump(0.3)
    return ok, last, newest(), took


def in_process(gap_ms, seconds=3.0):
    """What stress.sh does: THIS process is the owner and changes the clipboard every gap_ms
    for `seconds`, the last text is distinct.  Returns (recorded, latency after the last
    change in seconds)."""
    from PyQt6.QtCore import QMimeData
    t0, i = time.time(), 0
    while time.time() - t0 < seconds:
        md = QMimeData(); md.setText(f"inproc{gap_ms} {i}")
        app.clipboard().setMimeData(md)
        pump(gap_ms / 1000)
        i += 1
    md = QMimeData(); md.setText(f"inproc{gap_ms} LAST")
    app.clipboard().setMimeData(md)
    t1 = time.time()
    ok = pump(WAIT, lambda: newest() == f"inproc{gap_ms} LAST")
    return ok, time.time() - t1, newest()


for gap in (5, 20, 50):
    lost, lat = [], []
    for t in range(max(3, TRIALS // 2)):
        ok, took, got = in_process(gap)
        (lat if ok else lost).append(round(took, 3) if ok else got)
    check(f"in-process owner spamming every {gap} ms: the last text is recorded within {WAIT:g} s",
          not lost, f"max latency {max(lat) if lat else '-'} s; lost: {lost[:2]}")

total_bad = 0
for owners in (() if ONLY == "inproc" else (1, 2)):
    for gap in (0, 1, 3, 5, 10, 20, 39, 40, 41, 60, 100, 150, 199, 200, 201, 250):
        bad = []
        for t in range(TRIALS):
            ok, last, got, took = series(f"g{gap}o{owners}t{t}x", 6, gap, owners)
            if not ok:
                bad.append((t, last, got))
        total_bad += len(bad)
        check(f"last copy of a series is recorded: {owners} program(s), gap {gap} ms, {TRIALS} trials", not bad,
              bad[:2])
n_fail = sum(1 for r in res if not r)
print(f"\n{len(res) - n_fail}/{len(res)} passed", flush=True)
from nfua_common import testing
testing.qt_exit(1 if n_fail else 0)
