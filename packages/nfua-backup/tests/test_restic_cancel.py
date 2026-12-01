"""Cancel of an encrypted backup (H-35) and the preview with restic missing, in the fenced fake world with
a stand-in restic that counts the signals it gets:
- restic that cleans up for a while after Ctrl+C: the backup loop goes on turning (and calling cancel())
  but restic gets exactly ONE SIGINT (a second one makes restic quit at once and leave a stale lock);
- restic that ignores it: SIGTERM only after the grace period, then SIGKILL, and the backup still ends;
- head() (the preview) with no restic, or a restic path that cannot start: engine.Failed, not a TypeError."""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_backup import wire   # noqa: E402,F401
from nfua_common import testing   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

import sandbox   # noqa: E402

testing.require_harness()
t = Checks("restic-cancel")
before = sandbox.fingerprint()
w = sandbox.World()
w.apply()
import tempfile   # noqa: E402
tempfile.tempdir = None

RUN = [sys.executable, os.path.join(HERE, "run.py")]
STANDIN = os.path.join(w.root, "bin", "restic-standin")
SIGLOG = os.path.join(w.root, "restic-signals.log")
READY = os.path.join(w.root, "restic-ready")
sandbox.write(STANDIN, """#!%s
# stand-in restic: init / unlock succeed; backup prints status lines and logs every SIGINT / SIGTERM it gets
import json, os, signal, sys, time
cmd = sys.argv[1] if len(sys.argv) > 1 else ""
if cmd == "init":
    os.makedirs(os.environ["RESTIC_REPOSITORY"], exist_ok=True)
    open(os.path.join(os.environ["RESTIC_REPOSITORY"], "config"), "w").write("stand-in")
    sys.exit(0)
if cmd != "backup":
    sys.exit(0)
mode = os.environ.get("STANDIN_MODE", "graceful")
got = []
def on_sig(n, _f):
    got.append(n)
    with open(%r, "a") as f:
        f.write("%%s %%.3f\\n" %% ("INT" if n == signal.SIGINT else "TERM", time.monotonic()))
signal.signal(signal.SIGINT, on_sig)
signal.signal(signal.SIGTERM, on_sig)
open(%r, "w").write("ready")
end = time.monotonic() + 20                      # never outlives the test
quit_at = None
while time.monotonic() < end:
    if got and quit_at is None and mode == "graceful":
        quit_at = time.monotonic() + 2.0         # cleaning up: removing the lock takes a while
    if quit_at and time.monotonic() >= quit_at:
        sys.exit(130)
    print(json.dumps({"message_type": "status", "percent_done": 0.1}), flush=True)
    time.sleep(0.05)
sys.exit(1)
""" % (sys.executable, SIGLOG, READY))
os.chmod(STANDIN, 0o755)


def cli(*args, env=None):
    r = subprocess.run(RUN + [str(a) for a in args], capture_output=True, text=True, timeout=120, env=env or w.env())
    try:
        return r.returncode, json.loads(r.stdout)
    except ValueError:
        return r.returncode, {"raw": r.stdout + r.stderr}


def signals():
    try:
        with open(SIGLOG) as f:
            return [(a, float(b)) for a, b in (ln.split() for ln in f if ln.strip())]
    except OSError:
        return []


def fresh():
    for p in (SIGLOG, READY):
        if os.path.exists(p):
            os.unlink(p)


try:
    rc, _ = cli("--target", w.usb)
    t.eq(rc, 0, "a target")
    from nfua_backup import engine, repo, settings   # noqa: E402
    os.environ["NFUA_BACKUP_RESTIC"] = STANDIN
    s = settings.load()

    def backup(r):
        calls = []
        real = r.cancel

        def counted():
            calls.append(time.monotonic())
            real()
        r.cancel = counted
        start = time.monotonic()
        try:
            r.backup({}, lambda _d: None, lambda: os.path.exists(READY))
            why = "finished"
        except engine.Failed as e:
            why = str(e)
        return why, calls, time.monotonic() - start

    print("-- restic cleans up after the first Ctrl+C")
    fresh()
    os.environ["STANDIN_MODE"] = "graceful"
    r = repo.ResticRepo(s, w.usb, password="pw")
    why, calls, took = backup(r)
    sig = signals()
    t.eq(why, "cancelled", "the run ends as cancelled")
    t.ok(len(calls) >= 3, "the loop called cancel() on many turns while restic cleaned up", len(calls))
    t.eq([a for a, _ in sig], ["INT"], "restic got exactly one SIGINT (no second one, which would leave its lock)")
    t.ok(r.proc is None and took < 15, "the backup returned once restic quit", took)

    print("-- restic ignores Ctrl+C: SIGTERM only after the grace period, then SIGKILL")
    fresh()
    os.environ["STANDIN_MODE"] = "stubborn"
    r = repo.ResticRepo(s, w.usb, password="pw")
    r.CANCEL_GRACE = 1.0
    r.KILL_GRACE = 1.0
    why, calls, took = backup(r)
    sig = signals()
    t.eq(why, "cancelled", "the stubborn run still ends as cancelled")
    t.eq([a for a, _ in sig], ["INT", "TERM"], "one SIGINT, then one SIGTERM (then SIGKILL, which it cannot log)", sig)
    if len(sig) == 2:
        t.ok(sig[1][1] - sig[0][1] >= 0.95, "SIGTERM came after the grace period", sig[1][1] - sig[0][1])
    t.ok(took < 15, "and the backup did not hang", took)

    print("-- cancel() when nothing runs")
    r = repo.ResticRepo(s, w.usb, password="pw")
    r.cancel()
    t.eq(getattr(r, "_cancel_sent", None), None, "no process: nothing sent")

    print("-- head() without restic")
    v = {"id": "0123abcd", "home": w.home}
    keep_path = os.environ.get("PATH", "")
    empty = os.path.join(w.root, "empty-bin")
    os.makedirs(empty, exist_ok=True)
    os.environ["NFUA_BACKUP_RESTIC"] = ""
    os.environ["PATH"] = empty
    try:
        t.eq(repo.restic_bin(), None, "restic is not found")
        try:
            repo.ResticRepo(s, w.usb, password="pw").head(v, "home/Documents/report.txt")
            t.ok(False, "head() without restic fails")
        except engine.Failed as e:
            t.ok("not installed" in str(e), "head() without restic: engine.Failed 'restic is not installed'", e)
        except Exception as e:                       # noqa: BLE001  (the bug: a TypeError from Popen([None, ...]))
            t.ok(False, "head() without restic: engine.Failed, not %s" % type(e).__name__, e)
    finally:
        os.environ["PATH"] = keep_path
    os.environ["NFUA_BACKUP_RESTIC"] = os.path.join(w.root, "bin", "no-such-restic")
    try:
        repo.ResticRepo(s, w.usb, password="pw").head(v, "home/Documents/report.txt")
        t.ok(False, "head() with a restic path that cannot start fails")
    except engine.Failed as e:
        t.ok("could not be started" in str(e), "head() with a missing restic file: engine.Failed", e)
    except Exception as e:                           # noqa: BLE001
        t.ok(False, "head() with a missing restic file: engine.Failed, not %s" % type(e).__name__, e)
finally:
    w.close()
    t.eq(sandbox.fingerprint(), before, "the real settings / state / timer files are unchanged")
sys.exit(t.finish())
