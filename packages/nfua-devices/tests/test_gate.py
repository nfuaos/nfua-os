#!/usr/bin/env python3
"""The gate: a Claude session and a test without stand-ins never change the real system."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nfua_devices import wire  # noqa: E402,F401
from nfua_common import automation, testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_devices import actions, bluez, cups, gate, model, sysbus, udisks  # noqa: E402

t = Checks("gate")
t.eq(gate.check(True), None, "a stand-in may always be changed")
saved_markers = {k: os.environ.pop(k) for k in list(os.environ) if automation.is_marker(k)}
try:
    for var, val in (("CLAUDECODE_TEST", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "work")):
        os.environ[var] = val
        why = gate.check(False)
        t.ok(why and "automation session" in why, "a %s variable refuses real changes: %s" % (var, why))
        del os.environ[var]
    why = gate.check(False)
    t.ok(why and ("test harness" in why or "automation session" in why), "inside the harness real changes are refused: %s" % why)
    os.environ["NFUA_DEVICES_READONLY"] = "1"
    t.ok("read-only" in (gate.check(False) or ""), "$NFUA_DEVICES_READONLY refuses")
    del os.environ["NFUA_DEVICES_READONLY"]
    # a parent with CLAUDE*, ANTIGRAVITY_*, or AGY_* is found through /proc
    probe = os.path.join(os.environ.get("W", "/tmp"), "gate_probe.py")
    with open(probe, "w") as f:
        f.write("import sys\nsys.path.insert(0, %r)\nfrom nfua_devices import wire, gate\n"
                "print(gate.automation_in_chain())\n" % os.path.dirname(HERE))
    for var, val in (("CLAUDECODE_TEST", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "work")):
        r = subprocess.run(["bash", "-c", 'env -u %s "$0" "$1"; true' % var, sys.executable, probe],
                           capture_output=True, text=True, env=dict(os.environ, **{var: val}))
        t.ok("bash" in r.stdout, "a parent with %s is found: %s" % (var, (r.stdout + r.stderr).strip()[-200:]))

    # fail-closed process-tree edge cases
    import tempfile
    for bad_pid in (0, -1, False, "123"):
        t.ok(gate.automation_in_chain(bad_pid) is not None, "invalid pid %r fails closed" % (bad_pid,))

    with tempfile.TemporaryDirectory() as proc:
        def mkproc(p, ppid, env=b"PATH=/bin\0", comm="app\n", write_comm=True):
            d = os.path.join(proc, str(p))
            os.makedirs(d, exist_ok=True)
            if env is not None:
                with open(os.path.join(d, "environ"), "wb") as f:
                    f.write(env)
            if write_comm:
                with open(os.path.join(d, "comm"), "w") as f:
                    f.write(comm)
            if ppid is not None:
                with open(os.path.join(d, "stat"), "w") as f:
                    f.write("%d (app) S %d 1 1 0 -1 0\n" % (p, ppid))

        # clean chain to pid 1
        mkproc(100, 1)
        t.eq(gate.automation_in_chain(100, proc=proc), None, "clean fake proc chain passes")

        # ppid <= 0 fails closed
        mkproc(101, 0)
        t.ok("invalid ppid" in (gate.automation_in_chain(101, proc=proc) or ""), "ppid <= 0 fails closed")

        # cycle fails closed
        mkproc(102, 103)
        mkproc(103, 102)
        t.ok("unreadable process tree" in (gate.automation_in_chain(102, proc=proc) or ""), "cycle fails closed")

        # depth >= 64 fails closed
        for idx in range(200, 266):
            mkproc(idx, idx + 1)
        mkproc(266, 1)
        t.ok("unreadable process tree" in (gate.automation_in_chain(200, proc=proc) or ""), "depth >= 64 fails closed")

        # unreadable environ (same uid) fails closed
        mkproc(104, 1, env=None)
        t.ok("unreadable environ" in (gate.automation_in_chain(104, proc=proc) or ""), "missing/unreadable environ fails closed")

        # unreadable stat fails closed
        mkproc(105, None)
        t.ok("unreadable stat" in (gate.automation_in_chain(105, proc=proc) or ""), "unreadable stat fails closed")

        # comm OSError after env marker match must still refuse (not discard match)
        mkproc(106, 1, env=b"ANTIGRAVITY_AGENT=1\0", write_comm=False)
        t.eq(gate.automation_in_chain(106, proc=proc), "106 (?)", "comm OSError after match keeps refusal")
finally:
    os.environ.update(saved_markers)
# without stand-ins every change is refused before anything runs
for v in ("NFUA_DEVICES_SYSTEM_BUS", "NFUA_DEVICES_CUPS_BIN"):
    os.environ.pop(v, None)
sysbus.reset()
page = model.Page()
for action, fn in (("bluez remove", lambda: bluez.remove("/org/bluez/hci0", "/org/bluez/hci0/dev_X")),
                   ("bluez pair", lambda: bluez.pair("/org/bluez/hci0/dev_X")),
                   ("udisks eject", lambda: udisks.eject({"filesystems": [], "can_power_off": True, "path": "/x"})),
                   ("cups delete", lambda: cups.delete_printer("X")),
                   ("cups default", lambda: cups.set_default("X")),
                   ("print service", cups.start_service),
                   ("printing on", cups.printing_on), ("printing off", cups.printing_off),
                   ("test page", lambda: cups.test_page("X"))):
    try:
        fn()
        t.ok(False, "%s refused" % action)
    except (bluez.Refused, udisks.Refused, cups.Refused) as e:
        t.ok(True, "%s refused (%s)" % (action, str(e)[:60]))
p = actions.plan("start-print-service", None, "", page)
t.ok(not p["possible"] and p["gate"], "--plan says it may not")
sys.exit(t.finish())
