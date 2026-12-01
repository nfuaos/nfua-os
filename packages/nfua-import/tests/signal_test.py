"""The real program (run.py) on a private hidden screen in the fake world: it opens on the device
named with --device, a second start with another --device hands it over to the open window, and
an IDLE window quits at once on SIGTERM / SIGINT / SIGHUP (under 2 s, socket gone)."""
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
from nfua_import import wire   # noqa: E402,F401
from nfua_common import testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402
import sandbox   # noqa: E402

testing.require_harness()
t = Checks("signals")
before = sandbox.fingerprint()
w = sandbox.World()
RUN = [sys.executable, os.path.join(HERE, "run.py")]
ENV = w.env()


def status():
    r = subprocess.run(RUN + ["--status"], capture_output=True, text=True, env=ENV, timeout=20)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {}


def until(cond, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.2)
    return bool(cond())


def sock_path():
    return os.path.join(ENV["XDG_RUNTIME_DIR"], "nfua-import-%d.sock" % os.getuid())


try:
    for n, sig in enumerate((signal.SIGTERM, signal.SIGINT, signal.SIGHUP)):
        p = subprocess.Popen(RUN + ["--device", w.card], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        ok = until(lambda: status().get("page") == "review" and status().get("painted"))
        t.ok(ok, "%s: opens on the card's review page" % sig.name, status())
        t.ok(os.path.exists(sock_path()), "%s: its command socket is there" % sig.name)
        if n == 0:
            st = status()
            t.eq((st.get("device"), st.get("items")), ("uuid:" + sandbox.CARD_UUID, 3), "the card, 3 items")
            r = subprocess.run(RUN + ["--device", sandbox.PIXEL], env=ENV, capture_output=True, timeout=20)
            t.eq(r.returncode, 0, "a second start hands --device over")
            t.ok(until(lambda: status().get("device") == "mtp:Google_Pixel_7_ABC123" and
                       status().get("page") == "review"), "the open window switched to the phone", status())
        time.sleep(1.0)                                     # idle: no job, no typing
        t0 = time.monotonic()
        p.send_signal(sig)
        try:
            rc = p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            rc = p.wait()
        dt = time.monotonic() - t0
        err = p.stderr.read().decode("utf-8", "replace")
        t.ok(dt < 2.0, "%s: idle window quits in %.2f s" % (sig.name, dt))
        t.eq(rc, 0, "%s: exit code 0" % sig.name, err[-400:])
        t.ok("Traceback" not in err, "%s: no traceback" % sig.name, err[-400:])
        t.ok(not os.path.exists(sock_path()), "%s: socket removed" % sig.name)
finally:
    w.close()
t.eq(sandbox.fingerprint(), before, "the real state, Pictures and Videos are unchanged")
sys.exit(t.finish())
