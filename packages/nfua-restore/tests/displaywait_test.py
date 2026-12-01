"""`--after-sign-in` when the X display is not there (yet) (library 0.2.38, nfua_common.x11.require_display),
on the fake root of tests/fixture.py with a new restore result waiting:
- on the xcb platform with a display that never answers (DISPLAY=:987, a number no harness hands out) it
  waits briefly (NFUA_DISPLAY_WAIT=1 here) and exits 75 (EX_TEMPFAIL) with one clear line: no Qt abort, no
  core (RLIMIT_CORE 0), and the result stays unseen (the next sign-in shows it);
- with nothing new it still ends at once with 0 and never waits for a display;
- on a private hidden screen (nfua_common.testing.hidden, :100 and up) it starts as before: the result
  window opens, the result is marked seen, no wait line.
    python3 tests/displaywait_test.py"""
import json
import os
import resource
import signal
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
INNER = sys.argv[1:2] == ["--inner"]
if not INNER:
    from nfua_common.testing import offscreen      # noqa: E402
    offscreen.setup(app="nfua-restore")              # throwaway HOME, no DISPLAY, no core dumps, NFUA_HARNESS
from nfua_common import testing                    # noqa: E402
testing.require_harness()
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    del os.environ[k]
from nfua_common.testing.check import Checks       # noqa: E402

import fixture                                     # noqa: E402
from nfua_restore import engine, info              # noqa: E402

t = Checks("displaywait" + (" inner" if INNER else ""))
W = tempfile.mkdtemp(prefix="nfua-restore-dispwait-", dir=os.environ.get("W"))
fx = fixture.build(os.path.join(W, "w"))
ENV = fx.env(NFUA_RESTORE_ROOT=fx.root, NFUA_RESTORE_PROC=fx.proc, NFUA_RESTORE_UNAME="6.8.0-50-generic",
             NFUA_RESTORE_BUS_ADDRESS="unix:path=" + os.path.join(W, "no-bus"))
ENV.pop("WAYLAND_DISPLAY", None)
for k, v in ENV.items():
    os.environ[k] = v
RESULT = {"id": "20260101-000000", "ok": True, "changed": True, "message": "Restored.", "result_id": "20260101-000000@1"}


def no_core():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def run(args, env, timeout=60):
    t0 = time.monotonic()
    p = subprocess.run(RUN + list(args), env=env, capture_output=True, text=True, timeout=timeout, preexec_fn=no_core)
    return p.returncode, p.stdout, p.stderr, time.monotonic() - t0


def unseen():
    return info.unseen_result(info.user_ctx()) is not None


def windows(display):
    try:
        out = subprocess.run(["xwininfo", "-display", display, "-root", "-tree"], capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    return "\n".join(ln for ln in out.splitlines() if '"nfua-restore"' in ln)


if INNER:
    # ------------------------------------------------------------------ the harness display
    engine.write_json(fx.r("/var/lib/nfua-restore/last-result.json"), RESULT)
    env = dict(ENV, QT_QPA_PLATFORM="xcb")
    env.pop("NFUA_DISPLAY_WAIT", None)
    p = subprocess.Popen(RUN + ["--after-sign-in"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                         text=True, preexec_fn=no_core)
    end = time.monotonic() + 20
    while time.monotonic() < end and p.poll() is None and not windows(env["DISPLAY"]):
        time.sleep(0.2)
    t.ok(p.poll() is None and windows(env["DISPLAY"]),
         "harness display %s: --after-sign-in opens the result window as before" % env["DISPLAY"], p.poll())
    t.ok(not unseen(), "harness display: the result is marked seen")
    p.send_signal(signal.SIGTERM)                  # our own child, by pid
    try:
        p.wait(15)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait(5)
    err = p.stderr.read()
    t.ok("does not answer" not in err and "no X display" not in err, "harness display: no display wait was needed",
         err[-400:])
else:
    # ------------------------------------------------------------------ a display that never answers
    dead = dict(ENV, QT_QPA_PLATFORM="xcb", DISPLAY=DEAD, NFUA_DISPLAY_WAIT="5",
            NFUA_RESTORE_DISPLAY_TRIES="0")       # one start here; the starts again: tests/displayretry_test.py
    rc, out, err, took = run(["--after-sign-in"], dead)
    t.ok(rc == 0 and took < 4 and not err.strip(), "nothing new: ends at once with 0, no display wait", (rc, took, err[-300:]))

    engine.write_json(fx.r("/var/lib/nfua-restore/last-result.json"), RESULT)
    t.ok(unseen(), "a new result waits")
    dead["NFUA_DISPLAY_WAIT"] = "1"
    rc, out, err, took = run(["--after-sign-in"], dead)
    t.eq(rc, 75, "no display: exits 75 (EX_TEMPFAIL), not a Qt abort", err[-500:])
    t.ok("nfua-restore: no X display %s" % DEAD in err and "exit 75" in err,
         "no display: one clear line names the app and the display", err[-500:])
    t.ok("could not connect to display" not in err, "no display: Qt never tried to connect", err[-500:])
    t.ok(0.8 <= took < 20, "no display: it waited about NFUA_DISPLAY_WAIT (1 s), not for ever", took)
    t.ok(rc >= 0, "no display: no signal, no core", rc)
    t.ok(unseen(), "no display: the result stays unseen (the next sign-in shows it)")

    from nfua_common.testing import hidden         # noqa: E402
    with hidden.Session(app="nfua-restore", wm=False, quiet=True, look=("fonts",)) as s:
        rc = s.run([sys.executable, os.path.abspath(__file__), "--inner"], timeout=120)
    t.eq(rc, 0, "harness display part passed")

import shutil                                      # noqa: E402
shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
