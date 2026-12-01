"""The panel / settings process leaves within about 1 s on SIGTERM, SIGINT and SIGHUP: idle with
the panel hidden (no blinking text cursor that would wake Qt and hide the problem), with the panel
open, with the settings window open, and with the main thread stuck in a blocking call (the
signal watcher then ends it). The panel.open marker is gone every time. The panel process also
quits by itself after the idle time when the panel was closed with Esc. Signals go to our own
child by pid."""
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_overlay import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

testing.require_harness()
from nfua_common import instance  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("panel signals")
RUN = os.path.join(HERE, "run.py")
for k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[k]
os.environ["NFUA_OVERLAY_GSR"] = "/nonexistent/gpu-screen-recorder"
from nfua_overlay import hotkeys  # noqa: E402

PSOCK = hotkeys.panel_sock()


def state():
    r = instance.ask(PSOCK, "STATE", timeout=3)
    try:
        return json.loads(r) if r else {}
    except ValueError:
        return {}


def wait(cond, limit=10.0, step=0.05):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(step)
    return cond()


CASES = [(signal.SIGTERM, "hidden"), (signal.SIGTERM, "open"), (signal.SIGTERM, "settings"), (signal.SIGTERM, "stuck"),
         (signal.SIGINT, "hidden"), (signal.SIGINT, "open"), (signal.SIGINT, "settings"),
         (signal.SIGHUP, "hidden"), (signal.SIGHUP, "settings")]
for sig, how in CASES:
    p = subprocess.Popen([sys.executable, RUN] + (["--settings", "replay"] if how == "settings" else []),
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    what = "%s, %s" % (sig.name, {"hidden": "panel hidden and idle", "open": "panel open",
                                  "settings": "settings window open", "stuck": "main thread stuck"}[how])
    if not wait(lambda: state().get("open") or state().get("settings_open"), 20):
        t.ok(False, "started (%s)" % what)
        p.kill()
        p.wait()
        continue
    if how == "hidden":
        instance.ask(PSOCK, "KEY Escape", timeout=3)
        wait(lambda: state().get("open") is False, 3)
    if how == "stuck":
        instance.ask(PSOCK, "TESTBLOCK", timeout=3)
    time.sleep(2.5)                                      # let Qt fall asleep (or the main thread block)
    t0 = time.monotonic()
    p.send_signal(sig)
    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    took = time.monotonic() - t0
    limit = 1.6 if how == "stuck" else 1.2
    t.ok(p.poll() is not None and took < limit, "leaves within %.1f s on %s" % (limit, what), round(took, 2))
    if p.poll() is None:
        p.kill()
        p.wait()
    t.ok(not os.path.exists(hotkeys.panel_flag()), "no panel.open marker left (%s)" % what)

# ---------------------------------------------------------------- idle quit after Esc
p = subprocess.Popen([sys.executable, RUN], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                     env=dict(os.environ, NFUA_OVERLAY_PANEL_IDLE_MS="1500"))
t.ok(wait(lambda: state().get("open"), 20), "panel open (short idle time)")
instance.ask(PSOCK, "KEY Escape", timeout=3)
try:
    p.wait(timeout=6)
except subprocess.TimeoutExpired:
    pass
t.ok(p.poll() is not None, "closed with Esc, the process quits by itself after the idle time")
if p.poll() is None:
    p.kill()
    p.wait()
sys.exit(t.finish())
