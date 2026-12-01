"""The stand-in bus, udisks and helper die with their test however it ends: a test process that
raises, and one killed with SIGKILL (the harness's timeout), leave no stand-in behind."""
import os
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
import wire  # noqa: E402,F401
from nfua_common.testing.check import Checks   # noqa: E402

t = Checks("reap")
W = os.environ.get("W") or tempfile.mkdtemp(prefix="nfua-diskmgmt-reap-")
CHILD = r'''
import os, sys, time
sys.path[:0] = [%r]
import fixture
F = fixture.setup(os.path.join(%r, sys.argv[1]), "thispc")
b = fixture.Bus(F, helper=True)
print(" ".join(str(p) for p in b.pids), flush=True)
if sys.argv[2] == "raise":
    raise RuntimeError("a failing test")
time.sleep(60)
''' % (os.path.join(HERE, "tests"), W)


def alive(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().split()[2] != "Z"
    except OSError:
        return False


def gone(pids, seconds=6):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not any(alive(p) for p in pids):
            return True
        time.sleep(0.1)
    return not any(alive(p) for p in pids)


for how in ("kill", "raise"):
    p = subprocess.Popen([sys.executable, "-c", CHILD, how, how], stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True)
    pids = [int(x) for x in p.stdout.readline().split()]
    t.eq(len(pids), 3, "%s: bus, stand-in udisks and helper started" % how)
    if how == "kill":
        os.kill(p.pid, signal.SIGKILL)
    p.wait(15)
    ok = gone(pids)
    t.ok(ok, "%s: none of %s outlives the test process" % (how, pids))
    for q in pids:                          # this test's own children only, by pid
        if alive(q):
            os.kill(q, signal.SIGKILL)
sys.exit(t.finish())
