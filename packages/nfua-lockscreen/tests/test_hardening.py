#!/usr/bin/env python3
"""Unit tests for Wave 3A hardening:
- locker.py: XSECURELOCK_FORCE_GRAB="1" on attempt 1, escalating to "2" on retry when must=True
- main.py: Daemon.idle_tick() passes must=True to self.lock(...) and writes the must-lock flag
"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

W = tempfile.mkdtemp(prefix="nfua-lockscreen-hardening-")
os.environ["XDG_CONFIG_HOME"] = os.path.join(W, "xdg_cfg")
os.environ["XDG_STATE_HOME"] = os.path.join(W, "xdg_state")
os.environ["XDG_RUNTIME_DIR"] = os.path.join(W, "xdg_rt")
os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o700, exist_ok=True)
os.environ["DISPLAY"] = ":199"

import lockscreen  # noqa: E402,F401
from lockscreen import locker, main, settings as S  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("nfua-lockscreen hardening")


class FakePopen:
    def __init__(self, rc):
        self.pid = 999999
        self.returncode = rc

    def poll(self):
        return self.returncode

    def terminate(self):
        pass


def test_force_grab_escalation():
    t.ok(locker.FORCE_TRIES >= 2, "FORCE_TRIES >= 2 (%d)" % locker.FORCE_TRIES)

    saved = (
        locker.ensure_built,
        locker.L.take,
        locker.Announcer,
        locker.locked_hint,
        locker.notify,
        locker.time.sleep,
        locker.must_lock,
        locker.subprocess.Popen,
    )
    try:
        locker.ensure_built = lambda: None
        locker.L.take = lambda suffix="": []
        locker.Announcer = lambda: type("A", (), {"send": lambda self: None, "close": lambda self: None})()
        locker.locked_hint = lambda on: None
        locker.notify = lambda msg: None
        locker.time.sleep = lambda sec: None

        # must=True: attempt 1 -> "1", attempt 2 -> "2", attempts 3+ -> None, then rc=0 unlocks
        seen_must = []
        rcs = iter([1, 1, 1, 0])

        def fake_popen(cmd, env=None, stdin=None):
            seen_must.append((env or {}).get("XSECURELOCK_FORCE_GRAB"))
            return FakePopen(next(rcs))

        locker.must_lock = lambda started: True
        locker.subprocess.Popen = fake_popen
        rc = locker.run(test=True, max_wait=0.5)
        t.eq(rc, 0, "must=True run unlocks once grab succeeds")
        t.eq(seen_must, ["1", "2", None, None],
             "must=True escalates XSECURELOCK_FORCE_GRAB: 1 -> 2 -> unset", seen_must)

        # must=False: XSECURELOCK_FORCE_GRAB is never set
        seen_normal = []
        rcs2 = iter([1, 0])

        def fake_popen2(cmd, env=None, stdin=None):
            seen_normal.append((env or {}).get("XSECURELOCK_FORCE_GRAB"))
            return FakePopen(next(rcs2))

        locker.must_lock = lambda started: False
        locker.subprocess.Popen = fake_popen2
        rc2 = locker.run(test=True, max_wait=5.0)
        t.eq(rc2, 0, "must=False run unlocks once grab succeeds")
        t.eq(seen_normal, [None, None],
             "must=False does not set XSECURELOCK_FORCE_GRAB", seen_normal)
    finally:
        (locker.ensure_built, locker.L.take, locker.Announcer, locker.locked_hint,
         locker.notify, locker.time.sleep, locker.must_lock, locker.subprocess.Popen) = saved


def test_idle_tick_must_lock():
    calls = []
    d = main.Daemon.__new__(main.Daemon)
    d.sleep_fd = object()
    d.sleeping = False
    d.session_path = None
    d.idle_unit = 60000
    d.idle_ms = lambda: 10 * 60000
    d.log = lambda msg: None
    d.lock = lambda why, must=False: calls.append((why, must))

    saved_load = S.load
    saved_lpid = main.locker_pid
    try:
        S.load = lambda: {"idle_minutes": 5}
        main.locker_pid = lambda: None
        ret = d.idle_tick()
        t.eq(ret, True, "idle_tick returns True to keep timer active")
        t.eq(calls, [("idle 5 min", True)],
             "idle_tick passes must=True to Daemon.lock", calls)

        # Below idle threshold: no lock call
        calls.clear()
        d.idle_ms = lambda: 4 * 60000
        d.idle_tick()
        t.eq(calls, [], "idle_tick does not lock below idle threshold")

        # Also verify Daemon.lock(..., must=True) writes the must-lock flag
        flag = locker.until_locked_flag()
        if os.path.exists(flag):
            os.unlink(flag)
        d2 = main.Daemon.__new__(main.Daemon)
        d2.session_path = None
        d2.log = lambda msg: None
        saved_start = main.start_locker
        started = []
        main.start_locker = lambda env=None: (started.append(env), (True, "stub"))[1]
        try:
            main.Daemon.lock(d2, "idle 5 min", must=True)
        finally:
            main.start_locker = saved_start
        t.ok(os.path.exists(flag), "Daemon.lock(..., must=True) creates until_locked_flag")
        t.eq(len(started), 1, "Daemon.lock(..., must=True) calls start_locker")
    finally:
        S.load = saved_load
        main.locker_pid = saved_lpid


try:
    t.section(test_force_grab_escalation, "force_grab_escalation")
    t.section(test_idle_tick_must_lock, "idle_tick_must_lock")
    sys.exit(t.finish())
finally:
    shutil.rmtree(W, ignore_errors=True)
