"""The real window program (run.py) on a private hidden screen without a daemon (its offline
page): a second start hands over to the open window (SHOW), and an IDLE window quits at once on
SIGTERM / SIGINT / SIGHUP (under 2 s, socket gone). The reply box quits on SIGTERM too."""
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
from nfua_phonelink import wire   # noqa: E402,F401
from nfua_common import instance, testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
import sandbox   # noqa: E402

testing.require_harness()
t = Checks("signals")
before = sandbox.fingerprint()
w = sandbox.World().apply()
RUN = [sys.executable, os.path.join(HERE, "run.py")]
ENV = dict(os.environ, NFUA_PHONELINK_READONLY="1")   # the real window starts the daemon on open; not here (no network)
SOCK = instance.socket_path("nfua-phonelink")


def state():
    r = instance.ask(SOCK, "STATE")
    try:
        return json.loads(r) if r else {}
    except ValueError:
        return {}


def until(cond, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.1)
    return bool(cond())


for n, sig in enumerate((signal.SIGTERM, signal.SIGINT, signal.SIGHUP)):
    p = subprocess.Popen(RUN, env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    t.ok(until(lambda: state().get("painted") and state().get("page") == "offline"),
         "%s: window up on its offline page" % sig.name, state())
    if n == 0:
        r = subprocess.run(RUN + ["--settings"], env=ENV, capture_output=True, timeout=20)
        t.eq(r.returncode, 0, "a second start hands over")
        t.ok(until(lambda: p.poll() is None and state().get("page") == "offline"), "still one window, offline")
    time.sleep(1.0)                                       # idle: nothing typed, nothing moving
    t0 = time.monotonic()
    p.send_signal(sig)                                    # our own child, by pid
    try:
        rc = p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
        rc = None
    took = time.monotonic() - t0
    err = p.stderr.read().decode(errors="replace")
    t.ok(rc is not None and took < 2.0, "%s: idle window quits at once" % sig.name, "%.2fs rc %s" % (took, rc))
    t.ok("Traceback" not in err and "Segmentation" not in err, "%s: clean exit" % sig.name, err[-300:])
    t.ok(until(lambda: not instance.ask(SOCK, "PING"), 3), "%s: socket gone" % sig.name)

p = subprocess.Popen(RUN + ["--reply", "a" * 32, "--reply-id", "r1", "--title", "Bob", "--text", "hi"], env=ENV,
                     stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
time.sleep(2.0)
t0 = time.monotonic()
p.send_signal(signal.SIGTERM)
try:
    rc = p.wait(timeout=10)
except subprocess.TimeoutExpired:
    p.kill()
    rc = None
t.ok(rc is not None and time.monotonic() - t0 < 2.0, "the reply box quits at once on SIGTERM", rc)
t.eq(sandbox.fingerprint(), before, "real Phone Link folders unchanged")
w.remove()
sys.exit(t.finish())
