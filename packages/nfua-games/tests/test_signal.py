"""The real program on a hidden screen: it opens, answers on its socket, and quits at once on
SIGTERM / SIGINT / SIGHUP while idle (no focused text field), leaving its settings intact."""
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_games import wire  # noqa: E402,F401
from nfua_common import instance, testing  # noqa: E402

testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402
import fixtures  # noqa: E402

W = os.environ["W"]
P = fixtures.build(os.path.join(W, "lib-sig"), pictures=False)
fixtures.apply(P)
from nfua_games import APP  # noqa: E402

t = Checks("signal")
SOCK = instance.socket_path(APP)


def start():
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "run.py")], stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    end = time.monotonic() + 20
    while time.monotonic() < end and instance.ask(SOCK, "PING", timeout=1) != "OK":
        time.sleep(0.1)
    return p


for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
    p = start()
    t.eq(instance.ask(SOCK, "PING", timeout=2), "OK", "%s: running and answering" % sig.name)
    time.sleep(1.5)                      # idle: nothing wakes Qt's loop by itself
    t0 = time.monotonic()
    p.send_signal(sig)
    try:
        rc = p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
        rc = p.wait()
    took = time.monotonic() - t0
    out = p.stdout.read()
    t.ok(took < 2.0, "%s: gone in %.2f s (< 2 s)" % (sig.name, took))
    t.eq(rc, 0, "%s: clean exit code" % sig.name)
    t.ok("Traceback" not in out and "Segmentation" not in out, "%s: no traceback or crash" % sig.name)
p = start()
r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--game", "steam:300"], timeout=20)
t.eq(r.returncode, 0, "a second start hands over to the open window")
st = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--status"], capture_output=True, text=True, timeout=20)
t.ok('"selected": "steam:300"' in st.stdout, "the open window chose the game (--status)")
p.send_signal(signal.SIGTERM)
p.wait(timeout=10)
sys.exit(t.finish())
