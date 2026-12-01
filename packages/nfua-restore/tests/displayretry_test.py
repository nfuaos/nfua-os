"""`--after-sign-in` is started once by its autostart entry: after exit 75 (no X display within the wait)
it starts itself again, a bounded number of times (nfua_restore/displayretry.py, the taskbar launcher's rule).
- a stand-in program on displayretry.call: 75, 75, then on -> started again in the same process (same pid),
  the pause is kept, the count does not reach later programs; always 75 -> gives up after TRIES + 1 starts
  with a log line and exit 75; TRIES=0 -> no second start; other exit codes and a plain return are never
  retried; unreadable settings = 5 tries, 2 s;
- the real run.py --after-sign-in on the fake root of tests/fixture.py, display :987 (never answers),
  NFUA_DISPLAY_WAIT short: with nothing new it ends at once with 0 (no wait, no new start); with a new result
  it starts TRIES + 1 times, gives up with exit 75 and the line in its log, and the result stays unseen; a
  result seen meanwhile (another start showed it) makes the next start end with 0 at once; a window someone
  opened (--wizard) waits once and is not started again.
    python3 tests/displayretry_test.py"""
import json
import os
import resource
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
RUN = [sys.executable, os.path.join(REPO, "run.py")]
DEAD = ":987"                     # never :0-:99; nothing serves it
import libpath                                     # noqa: E402,F401  (finds nfua_common, as run.py does)
from nfua_common.testing import offscreen          # noqa: E402
offscreen.setup(app="nfua-restore")                # throwaway HOME, no DISPLAY, no core dumps, NFUA_HARNESS
from nfua_common import testing                    # noqa: E402
testing.require_harness()
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    del os.environ[k]
from nfua_common import paths                      # noqa: E402
from nfua_common.testing.check import Checks       # noqa: E402

import fixture                                     # noqa: E402
from nfua_restore import displayretry, engine, info  # noqa: E402

t = Checks("displayretry")
W = tempfile.mkdtemp(prefix="nfua-restore-dispretry-", dir=os.environ.get("W"))


def no_core():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


# ------------------------------------------------------------------ the stand-in program
STANDIN = os.path.join(W, "standin.py")
with open(STANDIN, "w") as f:
    f.write('''import json, os, sys, time
sys.path.insert(0, %r)
from nfua_restore import displayretry
starts, plan, log = sys.argv[1], sys.argv[2].split(","), sys.argv[3]

def step():
    with open(starts, "a") as f:
        f.write(json.dumps({"pid": os.getpid(), "t": time.monotonic(),
                            "count_env": [k for k in os.environ if k.endswith("_DISPLAY_RETRY")]}) + "\\n")
    n = sum(1 for _ in open(starts))
    code = plan[min(n, len(plan)) - 1]
    if code == "return":
        return "returned"
    raise SystemExit(int(code))

print("result", displayretry.call(step, "standin", "NFUA_STANDIN", log_path=log))
''' % REPO)


def standin(plan, tries=None, pause=None):
    d = tempfile.mkdtemp(dir=W)
    starts, log = os.path.join(d, "starts"), os.path.join(d, "log")
    env = dict(os.environ)
    for k, v in (("NFUA_STANDIN_DISPLAY_TRIES", tries), ("NFUA_STANDIN_DISPLAY_PAUSE", pause)):
        env.pop(k, None)
        if v is not None:
            env[k] = str(v)
    r = subprocess.run([sys.executable, STANDIN, starts, plan, log], env=env, capture_output=True, text=True,
                       timeout=60, preexec_fn=no_core)
    rows = [json.loads(ln) for ln in open(starts)] if os.path.exists(starts) else []
    return r, rows, (open(log).read() if os.path.exists(log) else "")


r, rows, log = standin("75,75,return", tries=5, pause=0.6)
t.ok(r.returncode == 0 and "result returned" in r.stdout, "stand-in 75, 75, then on: the third start goes on normally",
     (r.returncode, r.stdout, r.stderr[-400:]))
t.eq(len(rows), 3, "stand-in 75, 75, then on: three starts")
t.ok(len({x["pid"] for x in rows}) == 1, "stand-in: started again in the same process (same pid)", rows)
gaps = [b["t"] - a["t"] for a, b in zip(rows, rows[1:])]
t.ok(len(gaps) == 2 and all(0.6 <= g < 5 for g in gaps), "stand-in: the pause (0.6 s) is kept between starts", gaps)
t.ok(log.count("not there yet") == 2 and "start 3 of 6" in log and "giving up" not in log,
     "stand-in: one log line per new start, no give-up line", log)
t.ok(rows and rows[-1]["count_env"] == [], "stand-in: the start count is taken out of the environment again", rows)
r, rows, log = standin("75", tries=2, pause=0.2)
t.ok(r.returncode == 75 and len(rows) == 3, "stand-in always 75, TRIES=2: exit 75 after 3 starts (bounded)",
     (r.returncode, rows))
t.ok("after 3 start(s), giving up" in log and "giving up" in r.stderr, "stand-in always 75: the give-up line (log + stderr)",
     log)
r, rows, log = standin("75", tries=0, pause=0.2)
t.ok(r.returncode == 75 and len(rows) == 1 and "giving up" in log, "stand-in TRIES=0: no second start", (r.returncode, rows))
for code in ("3", "1", "0", "return"):
    r, rows, log = standin(code, tries=5, pause=0.2)
    want = 0 if code == "return" else int(code)
    t.ok(r.returncode == want and len(rows) == 1 and log == "",
         "stand-in exit %s: passed through, never started again, no log line" % code, (r.returncode, rows, log))
t.eq(displayretry.settings("X", {}), (5, 2.0), "defaults: 5 tries, 2 s pause")
t.eq(displayretry.settings("X", {"X_DISPLAY_TRIES": "x", "X_DISPLAY_PAUSE": "-1"}), (5, 2.0),
     "unreadable or negative settings: the defaults")

# ------------------------------------------------------------------ the real --after-sign-in
fx = fixture.build(os.path.join(W, "w"))
ENV = fx.env(NFUA_RESTORE_ROOT=fx.root, NFUA_RESTORE_PROC=fx.proc, NFUA_RESTORE_UNAME="6.8.0-50-generic",
             NFUA_RESTORE_BUS_ADDRESS="unix:path=" + os.path.join(W, "no-bus"))
ENV.pop("WAYLAND_DISPLAY", None)
for k, v in ENV.items():
    os.environ[k] = v
RESULT = {"id": "20260101-000000", "ok": True, "changed": True, "message": "Restored.", "result_id": "20260101-000000@1"}
LOG = paths.cache_dir("restore", "after-sign-in.log")
dead = dict(ENV, QT_QPA_PLATFORM="xcb", DISPLAY=DEAD, NFUA_DISPLAY_WAIT="0.5", NFUA_RESTORE_DISPLAY_TRIES="2",
            NFUA_RESTORE_DISPLAY_PAUSE="0.3")


def run(args, env, timeout=90):
    t0 = time.monotonic()
    p = subprocess.run(RUN + list(args), env=env, capture_output=True, text=True, timeout=timeout, preexec_fn=no_core)
    return p.returncode, p.stderr, time.monotonic() - t0


def unseen():
    return info.unseen_result(info.user_ctx()) is not None


rc, err, took = run(["--after-sign-in"], dead)
t.ok(rc == 0 and took < 4 and not err.strip(), "nothing new: ends at once with 0, no wait, no new start",
     (rc, took, err[-300:]))

engine.write_json(fx.r("/var/lib/nfua-restore/last-result.json"), RESULT)
t.ok(unseen(), "a new result waits")
rc, err, took = run(["--after-sign-in"], dead)
t.eq(rc, 75, "no display, TRIES=2: exit 75 in the end", err[-700:])
t.eq(err.count("nfua-restore: no X display %s after 0.5 s" % DEAD), 3, "no display: three starts, each waited (bounded)",
     err[-1200:])
t.ok(err.count("not there yet") == 2 and "after 3 start(s), giving up" in err, "no display: a line per new start, "
     "then the give-up line", err[-1200:])
wlog = open(LOG).read() if os.path.exists(LOG) else ""
t.ok("nfua-restore: no X display %s after 3 start(s), giving up" % DEAD in wlog,
     "no display: the give-up line is in its log (cache folder after-sign-in.log)", wlog[-500:])
t.ok(1.5 + 0.6 <= took < 40 and rc >= 0 and "Traceback" not in err and "could not connect to display" not in err,
     "no display: 3 waits + 2 pauses, no traceback, no Qt abort, no core", (took, err[-500:]))
t.ok(unseen(), "no display: the result stays unseen after the last 75 (the next sign-in shows it)")

# the result is seen during the pause (another start showed it): the next start ends at once
env = dict(dead, NFUA_RESTORE_DISPLAY_TRIES="5", NFUA_RESTORE_DISPLAY_PAUSE="3")
errf = os.path.join(W, "stderr")
p = subprocess.Popen(RUN + ["--after-sign-in"], env=env, stdout=subprocess.DEVNULL, stderr=open(errf, "w"),
                     preexec_fn=no_core)
end = time.monotonic() + 20
while time.monotonic() < end and p.poll() is None and "not there yet" not in open(errf).read():
    time.sleep(0.05)
info.mark_seen(info.unseen_result(info.user_ctx()))
t0 = time.monotonic()
try:
    rc = p.wait(20)
except subprocess.TimeoutExpired:
    p.kill()
    rc = p.wait(5)
err = open(errf).read()
t.ok(rc == 0 and time.monotonic() - t0 < 3.5 + 2 and err.count("exit 75 so it can be started again") == 1,
     "result seen during the pause: the next start finds nothing new and ends with 0 (no second wait)",
     (rc, err[-600:]))

# a window someone opened: one wait, no new start
rc, err, took = run(["--wizard"], dict(dead, NFUA_RESTORE_DISPLAY_TRIES="5", NFUA_RESTORE_DISPLAY_PAUSE="0.3"))
t.ok(rc == 75 and err.count("exit 75 so it can be started again") == 1 and "not there yet" not in err,
     "--wizard on no display: waits once, exit 75, not started again", (rc, err[-500:]))

import shutil                                      # noqa: E402
shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
