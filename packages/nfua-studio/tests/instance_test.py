"""The running copy on a hidden screen: one instance, --status, --set, a second start with --slot
hands over to the open window, --quit. The window process is the test's own (ended by pid)."""
import json
import os
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)
import fixtures   # noqa: E402
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common import automation   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

W = fixtures.World()
RUN = os.path.join(fixtures.HERE, "run.py")
t = Checks("instance")
env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}


def run(*args):
    p = subprocess.run([sys.executable, RUN] + list(args), env=env, capture_output=True, text=True, timeout=30)
    try:
        return p.returncode, json.loads(p.stdout)
    except ValueError:
        return p.returncode, p.stdout + p.stderr


def status_until(cond, seconds=15):
    end = time.monotonic() + seconds
    last = None
    while time.monotonic() < end:
        rc, st = run("--status")
        last = st
        if rc == 0 and isinstance(st, dict) and cond(st):
            return st
        time.sleep(0.2)
    return last


proc = subprocess.Popen([sys.executable, RUN], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    st = status_until(lambda s: s.get("running") and s.get("painted"))
    t.ok(isinstance(st, dict) and st.get("running") and st.get("visible"), "the window runs and answers --status", st)
    t.eq(st.get("page"), "presets", "public launch opens on Themes & Presets", st)
    t.ok(isinstance(st, dict) and st.get("slots", 0) >= 39, "it lists the stand-in world's icons")
    rc, r = run("--set", "filter=user")
    t.eq(rc, 0, "--set filter=user", r)
    st = status_until(lambda s: s.get("filter") == "user", 5)
    t.eq(isinstance(st, dict) and st.get("shown"), 0, "the grid shows no icon (none chosen)")
    run("--set", "filter=all")
    p2 = subprocess.run([sys.executable, RUN, "--slot", "calc.old"], env=env, capture_output=True, timeout=30)
    t.eq(p2.returncode, 0, "a second start hands over")
    st = status_until(lambda s: s.get("selected") == "calc.old", 5)
    t.eq(isinstance(st, dict) and st.get("selected"), "calc.old", "--slot selects the icon in the open window")
    t.eq(proc.poll(), None, "still one window process")
    p3 = subprocess.run([sys.executable, RUN, "--page", "presets"], env=env, capture_output=True, timeout=30)
    st = status_until(lambda s: s.get("page") == "presets")
    t.ok(p3.returncode == 0 and isinstance(st, dict) and st.get("page") == "presets",
         "--page presets (the Settings deep link) opens that page in the open window", st)
    t.eq(run("--page", "nowhere")[0], 2, "an unknown page is a usage error")
    run("--quit")
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        pass
    t.ok(proc.poll() is not None, "--quit closes it")
    t.eq(proc.returncode, 0, "it ends cleanly")
finally:
    if proc.poll() is None:
        os.kill(proc.pid, signal.SIGTERM)
        proc.wait(5)


def state_path():
    from nfua_common import config
    return config.path("nfua-studio", "state.json")


def state_saved():
    try:
        p = state_path()
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


# signals: a logout / unit stop reaches an idle window (no focused text field: no blinking
# cursor wakes the loop); it must end at once and save its place as the close button does
for sig, sid in ((signal.SIGTERM, "calc.old"), (signal.SIGINT, None)):
    if os.path.exists(state_path()):
        os.remove(state_path())                  # only this run's save counts
    proc = subprocess.Popen([sys.executable, RUN] + (["--slot", sid] if sid else []), env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        st = status_until(lambda s: s.get("running") and s.get("painted"))
        t.ok(isinstance(st, dict) and st.get("running"), "window up for %s" % sig.name)
        want = st.get("selected") if isinstance(st, dict) else None
        time.sleep(3.0)                          # the loop falls asleep: nothing at all to do
        t0 = time.monotonic()
        os.kill(proc.pid, sig)                   # our own child, by pid
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            pass
        took = time.monotonic() - t0
        t.ok(proc.poll() is not None and took < 2.0, "%s on the idle window: ends in %.2f s (< 2 s)" % (sig.name, took))
        t.eq(proc.returncode, 0, "cleanly")
        err = proc.stderr.read() if proc.poll() is not None else ""
        t.ok("Traceback" not in err, "no traceback", err[-800:])
        saved = state_saved()
        t.ok(saved.get("geometry"), "the window place was saved")
        t.eq(saved.get("slot"), want, "the selected icon was saved")
    finally:
        if proc.poll() is None:
            os.kill(proc.pid, signal.SIGKILL)
            proc.wait(5)
t.eq(W.real_unchanged(), [], "the real user's icon files were not touched")
sys.exit(t.finish())
