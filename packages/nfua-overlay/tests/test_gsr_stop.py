"""The live bug of 2026-11-19 on the stand-in gpu-screen-recorder: with backend B, "replay off"
must stop the capture AND the microphone loopback every time (also after a save that never
landed, and in an off/on/off burst); the daemon leaves within 3 s on SIGTERM, taking every child
down (also a capture program that ignores SIGINT); the watchdog stops a capture nobody needs
within about 2 s; a second toggle within 0.5 s is ignored. Processes are only looked at (pgrep);
signals go to our own daemon by pid."""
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
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("gsr stop")
W = os.environ["W"]
RUN = os.path.join(HERE, "run.py")
for k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[k]
FAKE = os.path.join(HERE, "tests", "fake_gsr.py")
LOOP = os.path.join(W, "standin-pw-loopback")
MARK = os.path.join(W, "nfua-test-loopback-marker")         # in the argv of this test's loopback only
with open(LOOP, "w") as f:
    f.write("#!/bin/sh\nexec python3 -c 'import time; time.sleep(600)' %s\n" % MARK)
os.chmod(LOOP, 0o755)
PACTL = os.path.join(W, "standin-pactl")
with open(PACTL, "w") as f:
    f.write("#!/bin/sh\nexit 0\n")
os.chmod(PACTL, 0o755)
os.environ.update({"NFUA_OVERLAY_GSR": FAKE, "FAKE_GSR_LOG": os.path.join(W, "gsr.log"), "NFUA_OVERLAY_IDLE_EXIT": "3",
                   "NFUA_OVERLAY_PW_LOOPBACK": LOOP, "NFUA_OVERLAY_PACTL": PACTL, "NFUA_OVERLAY_GSR_SETTLE": "0.6",
                   "NFUA_OVERLAY_RING": os.path.join(W, "ring")})


def run(*args, env=None):
    r = subprocess.run([sys.executable, RUN] + list(args), capture_output=True, text=True, timeout=90,
                       env=dict(os.environ, **(env or {})))
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def status():
    try:
        return json.loads(run("--status")[1])
    except ValueError:
        return {}


def wait(cond, limit=10.0):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.1)
    return cond()


def pids(pattern):
    r = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True)
    return [int(x) for x in r.stdout.split()]


def children_gone():
    return not pids(FAKE) and not pids(MARK)


def events():
    try:
        return json.loads(run("--events", "0")[1])
    except ValueError:
        return []


def daemon_pid():
    st = status()
    return st.get("pid") if st.get("running") else None


run("--set", "folder=" + os.path.join(W, "clips"), "replay_mode=always", "replay_mic=always", "fps=30", "resolution=720")

# ---------------------------------------------------------------- off stops everything
run("--replay", "on")
t.ok(wait(lambda: status().get("capturing") and pids(FAKE) and pids(MARK)), "replay on: capture + loopback run")
run("--replay", "off")
t.ok(wait(children_gone, 5), "replay off: the capture and the microphone loopback are gone", (pids(FAKE), pids(MARK)))
t.eq(status().get("capturing"), False, "status: not capturing")

# ---------------------------------------------------------------- a save that never lands
run("--quit")
wait(lambda: not status().get("running"), 15)
env = {"FAKE_GSR_IGNORE_SAVE": "1"}
run("--replay", "on", env=env)
wait(lambda: status().get("capturing"), 10)
rc, out, err = run("--save-replay", env=env)
t.ok(rc == 0 and status().get("busy"), "a save is on its way (and will never come)", out)
t0 = time.monotonic()
run("--replay", "off", env=env)
t.ok(wait(children_gone, 6), "replay off with a save pending: capture and loopback still stop", (pids(FAKE), pids(MARK)))
t.ok(time.monotonic() - t0 < 6, "within the 3 s grace for the save", round(time.monotonic() - t0, 1))
t.ok(wait(lambda: not status().get("busy") and any(e["text"].startswith("Not saved") for e in events()), 5),
     "the lost save is reported, nothing stays pending", [e["text"] for e in events()][-3:])

# ---------------------------------------------------------------- off / on / off burst
for how in ("on", "off", "on", "off"):
    run("--replay", how)
t.ok(wait(children_gone, 6), "after on/off/on/off: nothing left running", (pids(FAKE), pids(MARK)))
t.eq(status().get("replay"), False, "replay off")

# ---------------------------------------------------------------- toggle debounce in the daemon
run("--replay", "on")
wait(lambda: status().get("capturing"), 10)
r1 = run("--replay", "toggle")
r2 = run("--replay", "toggle")
t.ok(json.loads(r1[1]).get("replay") is False and json.loads(r2[1]).get("ignored"),
     "a second toggle within 0.5 s is ignored", (r1[1], r2[1]))
t.ok(wait(children_gone, 6), "and the first one turned it off for real")

# ---------------------------------------------------------------- watchdog
run("--replay", "on")
wait(lambda: status().get("capturing") and pids(MARK), 10)
subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); from nfua_overlay import wire; "
                "from nfua_common import instance; print(instance.ask(%r, 'TESTBREAK'))"
                % (HERE, __import__("nfua_common.instance", fromlist=["x"]).socket_path("nfua-overlay"))],
               capture_output=True, text=True)
t0 = time.monotonic()
t.ok(wait(children_gone, 6), "watchdog: a capture nobody needs is stopped", (pids(FAKE), pids(MARK)))
t.ok(time.monotonic() - t0 < 4.5, "within about 2 s", round(time.monotonic() - t0, 1))
t.ok(any("still running with the replay off" in e["text"] for e in events()), "and it is logged as an event")

# ---------------------------------------------------------------- SIGTERM: out within 3 s, children too
run("--quit")
wait(lambda: not status().get("running"), 15)
env = {"FAKE_GSR_IGNORE_INT": "1"}
run("--replay", "on", env=env)
wait(lambda: status().get("capturing") and pids(MARK), 10)
run("--record", "start", env=env)
dp = daemon_pid()
t.ok(dp, "daemon running with a capture that ignores SIGINT and a recording")
t0 = time.monotonic()
os.kill(dp, signal.SIGTERM)


def gone(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return True
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().split(")")[1].split()[0] == "Z"
    except OSError:
        return True


t.ok(wait(lambda: gone(dp), 5), "the daemon left after SIGTERM")
took = time.monotonic() - t0
t.ok(took <= 3.5, "within 3 s", round(took, 2))
t.ok(wait(children_gone, 3), "the capture and the loopback went with it", (pids(FAKE), pids(MARK)))
sys.exit(t.finish())
