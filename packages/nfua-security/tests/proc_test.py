"""The real program as its own process on the hidden screen (run through nfua_hidden), on the
stand-in machine: it opens and checks, a second start hands over (`--page firewall`), --status
/ --set through its socket, the gate of --set from a Claude session, and it quits at once on
SIGTERM while idle (< 2 s) and on --quit.

    proc_test.py
Never touches :0, the real home or the real system."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("FAIL not on a hidden screen (DISPLAY=%r)" % d)

from nfua_security import wire   # noqa: E402,F401
from nfua_common import automation, testing   # noqa: E402

testing.require_harness()
for k in automation.keys():
    del os.environ[k]
from nfua_common.testing.check import Checks   # noqa: E402
import standins   # noqa: E402

t = Checks("process")
WORK = tempfile.mkdtemp(prefix="nfua-security-proc-", dir=os.environ.get("W") or None)
w = standins.World(WORK)
env = w.env("mixed")
env["PATH"] = env["PATH"] + ":/usr/bin:/bin"
env.update(NFUA_SECURITY_TEST="1", NFUA_SECURITY_OPENED=os.path.join(WORK, "opened.jsonl"),
           NFUA_SECURITY_TIMEOUT="5")
RUN = [sys.executable, os.path.join(HERE, "run.py")]


def cli(*args, extra=None, timeout=30):
    e = dict(env, **(extra or {}))
    p = subprocess.run(RUN + list(args), env=e, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def status():
    rc, out, err = cli("--status")
    try:
        return json.loads(out)
    except ValueError:
        return {}


def until(cond, seconds=20.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.1)
    return bool(cond())


def start():
    return subprocess.Popen(RUN, env=env, stdout=subprocess.DEVNULL, stderr=open(os.path.join(WORK, "app.log"), "a"))


p = start()
try:
    t.ok(until(lambda: status().get("painted") is True, 30), "the window comes up and is painted")
    t.ok(until(lambda: status().get("checking") is False and len(status().get("tiles", {})) == 10, 30),
         "the checks come back")
    st = status()
    t.eq(st.get("running"), True, "--status: running")
    t.eq(st.get("summary"), "warn", "--status: summary")
    t.eq(st.get("tiles", {}).get("firewall"), "warn", "--status: firewall tile")
    t.eq(st.get("page"), "home", "starts on the home page")
    rc, out, err = cli("--page", "firewall")
    t.eq(rc, 0, "a second start hands over", err)
    t.ok(until(lambda: status().get("page") == "firewall", 5), "... and shows the firewall page")
    t.eq(p.poll(), None, "still one window")
    from nfua_common import instance   # noqa: E402
    sock = instance.socket_path("nfua-security")
    for marker in ("CLAUDE_TEST_GATE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        rc, out, err = cli("--set", "theme=light", extra={marker: "1"})
        t.ok(rc != 0, "--set through the socket from %s is refused" % marker, out + err)
        t.eq(status().get("theme"), "dark", "... the look is unchanged (%s)" % marker)
        gated = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); "
                                "from nfua_common import instance; print(instance.ask(%r, 'SET theme \"light\"'))"
                                % (os.environ["NFUA_COMMON"], sock)],
                               env=dict(env, **{marker: "1"}), capture_output=True, text=True, timeout=20)
        t.ok(gated.stdout.startswith("ERR") and "automation" in gated.stdout,
             "a raw SET on the socket from %s is refused by the window" % marker, gated.stdout + gated.stderr)
        t.eq(status().get("theme"), "dark", "... the look is still unchanged (%s)" % marker)
    rc, out, err = cli("--set", "theme=light")
    t.eq(rc, 0, "--set theme=light", out + err)
    t.ok(until(lambda: status().get("theme") == "light", 5), "the open window turns light at once")
    rc, out, err = cli("--set", "dismissed=encryption")
    t.eq(rc, 0, "--set dismissed=encryption", out + err)
    t.ok(until(lambda: status().get("tiles", {}).get("encryption") == "dismissed", 5),
         "the open window shows the warning dismissed")
    time.sleep(1.5)                                          # idle: nothing to wake Qt's loop
    t0 = time.monotonic()
    p.send_signal(signal.SIGTERM)
    try:
        rc = p.wait(10)
    except subprocess.TimeoutExpired:
        rc = None
    took = time.monotonic() - t0
    t.ok(rc is not None and took < 2.0, "SIGTERM while idle: gone in %.2f s (< 2 s)" % took)
    t.eq(rc, 0, "a clean exit code")
    p = start()
    t.ok(until(lambda: status().get("painted") is True, 30), "starts again")
    rc, out, err = cli("--quit")
    t.ok(until(lambda: p.poll() is not None, 5), "--quit closes it")
    t.ok(not status().get("running"), "--status: not running")
finally:
    if p.poll() is None:
        p.kill()
        p.wait(5)
log = open(os.path.join(WORK, "app.log")).read() if os.path.exists(os.path.join(WORK, "app.log")) else ""
t.ok("Traceback" not in log, "no traceback in the program's output", log[-1500:])
t.eq([c for c in w.calls() if not standins.is_read_only(c)], [], "only read-only commands were run")
sys.exit(t.finish())
