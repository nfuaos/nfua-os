"""SIGTERM / SIGINT reach an IDLE window (monitoring stopped: no sampling timer, no focused
text field), as a logout or a unit stop sends them: the program must end at once (< 2 s),
cleanly, and save its place as the close button does. Runs on a hidden screen (nfua_hidden);
the window process is the test's own child, signalled by pid."""
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
if os.environ.get("DISPLAY", "") in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen")
from nfua_resmon import wire   # noqa: E402,F401
from nfua_common import automation, config, instance, testing   # noqa: E402
testing.require_harness()
from nfua_common.testing import keys   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

t = Checks("signals")
env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
SOCK = instance.socket_path("nfua-resmon")
STATE = config.path("nfua-resmon", "state.json")


def status():
    try:
        return json.loads(instance.ask(SOCK, "STATUS", timeout=5))
    except (TypeError, ValueError):
        return {}


def wait(cond, secs=15.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.1)
    return cond()


# --set theme= against the running window is saved too (it was applied only: forgotten at the next start)
SETTINGS = config.path("nfua-resmon", "settings.json")
p = subprocess.Popen([sys.executable, os.path.join(HERE, "run.py")], env=env,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    t.ok(wait(lambda: status().get("painted")), "window up (for --set theme)")
    r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--set", "theme=light"], env=env,
                       capture_output=True, text=True, timeout=20)
    t.eq(r.returncode, 0, "--set theme=light to the running window", r.stderr[-300:])
    t.ok(wait(lambda: status().get("settings", {}).get("theme") == "light", 5), "the window has it at once")
    t.eq(config.read(SETTINGS).get("theme"), "light", "... and it is in the settings file (kept for the next start)")
    r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--set", "theme=follow"], env=env,
                       capture_output=True, text=True, timeout=20)
    t.ok(wait(lambda: config.read(SETTINGS).get("theme") == "follow", 5), "--set theme=follow saved too")
finally:
    os.kill(p.pid, signal.SIGTERM)                # our own child, by pid
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        os.kill(p.pid, signal.SIGKILL)
        p.wait(5)

for sig, tab in ((signal.SIGTERM, "memory"), (signal.SIGINT, "disk")):
    if os.path.exists(STATE):
        os.remove(STATE)                         # only this run's save counts
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "run.py"), "--tab", tab], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        t.ok(wait(lambda: status().get("painted")), "window up on the %s tab (%s)" % (tab, sig.name))
        keys.press("alt+m")                      # Monitor > Stop Monitoring, as the user does
        keys.press("s")
        t.ok(wait(lambda: status().get("monitoring") is False, 5), "monitoring stopped: no timer left")
        time.sleep(3.0)                          # the loop falls asleep: nothing at all to do
        t0 = time.monotonic()
        os.kill(p.pid, sig)                      # our own child, by pid
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            pass
        took = time.monotonic() - t0
        t.ok(p.poll() is not None and took < 2.0, "%s on the idle window: ends in %.2f s (< 2 s)" % (sig.name, took))
        t.eq(p.returncode, 0, "cleanly")
        err = p.stderr.read() if p.poll() is not None else ""
        t.ok("Traceback" not in err, "no traceback", err[-800:])
        try:
            saved = json.load(open(STATE))
        except (OSError, ValueError):
            saved = {}
        t.ok(saved.get("geometry"), "the window place was saved")
        t.eq(saved.get("tab"), tab, "the tab was saved")
    finally:
        if p.poll() is None:
            os.kill(p.pid, signal.SIGKILL)
            p.wait(5)
sys.exit(t.finish())
