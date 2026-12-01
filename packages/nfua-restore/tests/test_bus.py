"""The root helper's D-Bus face on a private bus, on a fake root, with a stand-in polkit: every method, the
Claude gate (a CLAUDE* client is refused before polkit is asked), polkit answers, Busy, Cancel, the slot taken only after polkit (H-13), Configure's
timer, the boot step's restart, and the log.     python3 tests/test_bus.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, REPO)
sys.path.insert(0, os.path.join(REPO, "service"))
import libpath                                        # noqa: E402,F401
from nfua_common.testing import require_harness     # noqa: E402
require_harness()
from nfua_common.testing.check import Checks          # noqa: E402

import busfix                                         # noqa: E402
import fixture                                        # noqa: E402
from fixture import put, read                         # noqa: E402
from nfua_restore import boot, client, engine         # noqa: E402

t = Checks("bus")
BASE = tempfile.mkdtemp(prefix="nfua-restore-bus-")
fx = fixture.build(os.path.join(BASE, "w"))
bus = busfix.start(fx)
c = client.Client(bus.address)
GB = engine.GB


def err(fn):
    try:
        fn()
    except client.ServiceError as e:
        return e.kind
    return None


def index():
    return engine.Index(fx.ctx()).all()


try:
    i = c.info()
    t.ok(i["version"] == "1.0" and i["engine"] == "rsync" and not i["busy"], "GetInfo without polkit", i)
    t.eq(bus.polkit_calls(), [], "GetInfo asked polkit nothing")

    # Create
    seen = []
    m = c.create("Before testing", on_progress=lambda ph, pc, tx: seen.append((ph, pc)))
    t.ok(m["id"] and m["description"] == "Before testing" and m["type"] == "Manual", "Create made a point", m)
    t.ok(any(p == "copy" for p, _ in seen) and seen[-1] == ("done", 100), "Progress signals came", seen[-5:])
    t.eq([x["action"] for x in bus.polkit_calls()], ["io.github.nfuaos.restore.create"], "Create asked polkit (create)")
    t.ok(os.path.isfile(os.path.join(fx.root, "var/lib/nfua-restore/snapshots", m["id"], "root/etc/app.conf")),
         "the copy is on the fake root")
    t.eq(len(index()), 1, "the index lists it")

    # refusals
    bus.polkit(create="no")
    t.eq(err(lambda: c.create("x")), "NotAuthorized", "polkit no -> NotAuthorized")
    bus.polkit(create="dismissed")
    t.eq(err(lambda: c.create("x")), "Dismissed", "polkit dismissed -> Dismissed")
    bus.polkit()
    t.eq(len(index()), 1, "nothing made when refused")
    t.eq(err(lambda: c.job("Create", {"description": "", "type": "Manual"})), "Invalid", "empty description: Invalid")
    t.eq(err(lambda: c.job("Restore", {"id": "../../etc"})), "Invalid", "a bad id: Invalid")
    t.eq(err(lambda: c.job("Create", {"description": "x", "type": "Undo"})), "Invalid", "Undo on request: Invalid")
    n_calls = len(bus.polkit_calls())
    # The probe prints how many CLAUDE* variables it and its parent have, its parent's pid, then the answer.
    # Its environment is built here, never taken over from the run's own: started from a Claude session the
    # test inherits many CLAUDE_* variables, started through a stripped session environment none, and the
    # helper must give the same answers either way (the helper walks from the caller up to the test, its
    # stop pid).
    probe = ("import os, sys; sys.path.insert(0, %r); from nfua_restore import client; c = client.Client(%r)\n"
             "n = lambda pid: sum(x.startswith((b'CLAUDE', b'ANTIGRAVITY_', b'AGY_')) "
             "for x in open('/proc/%%d/environ' %% pid, 'rb').read().split(b'\\0'))\n"
             "print(n(os.getpid()), os.getppid(), n(os.getppid()))\n"
             "try:\n    c.create('from claude')\n    print('made')\nexcept client.ServiceError as e:\n    print(e.kind)"
             % (REPO, bus.address))
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))}

    def ask(argv, env):
        out = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=60)
        lines = out.stdout.split()
        return lines[-1] if lines else "", [int(x) for x in lines[:3]] if len(lines) >= 4 else None, out.stderr[-300:]

    kind, seen, e = ask([sys.executable, "-c", probe], dict(clean, CLAUDECODE="1"))
    t.eq(kind, "AutomationSession", "a CLAUDE* client is refused", (seen, e))
    t.eq(len(bus.polkit_calls()), n_calls, "... before polkit is asked")
    # its own CLAUDE* parent: a process that stays between the probe and the test, has CLAUDECODE=1 in its
    # own environment and starts the probe with every CLAUDE* variable taken out
    parent = ("import os, subprocess, sys\n"
              "e = {k: v for k, v in os.environ.items() if not k.startswith(('CLAUDE', 'ANTIGRAVITY_', 'AGY_'))}\n"
              "sys.exit(subprocess.run(sys.argv[1:], env=e).returncode)")
    kind, seen, e = ask([sys.executable, "-c", parent, sys.executable, "-c", probe], dict(clean, CLAUDECODE="1"))
    t.ok(seen is not None and seen[0] == 0 and seen[1] != os.getpid() and seen[2] >= 1,
         "the clean child has no CLAUDE* variable, its parent (not the test) has one", (seen, e))
    t.eq(kind, "AutomationSession", "... also a clean child of a CLAUDE* parent", (seen, e))
    for akey in ("ANTIGRAVITY_AGENT", "AGY_SESSION"):
        kind, seen, e = ask([sys.executable, "-c", probe], dict(clean, **{akey: "1"}))
        t.eq(kind, "AutomationSession", "M-110: %s client is refused" % akey, (seen, e))
        kind, seen, e = ask([sys.executable, "-c", parent, sys.executable, "-c", probe], dict(clean, **{akey: "1"}))
        t.eq(kind, "AutomationSession", "M-110: clean child of %s parent is refused" % akey, (seen, e))
    t.eq(len(bus.polkit_calls()), n_calls, "M-110: none of the agent sessions asked polkit")
    bus.polkit(create="no")                           # the control must not make a point either
    kind, seen, e = ask([sys.executable, "-c", parent, sys.executable, "-c", probe], dict(clean))
    bus.polkit()
    t.ok(seen is not None and seen[0] == 0 and seen[2] == 0, "a control run without CLAUDE*: probe and parent clean",
         (seen, e))
    t.eq(kind, "NotAuthorized", "... is not refused as a Claude session (polkit answers)", (seen, e))
    t.eq(len(index()), 1, "nothing made by the probes")
    fx.set_config(enabled=False)
    t.eq(err(lambda: c.create("x")), "ProtectionOff", "protection off -> ProtectionOff")
    fx.set_config(enabled=True)

    # Pin
    p = c.pin(m["id"], True)
    t.ok(p["pinned"] and engine.Index(fx.ctx()).get(m["id"])["pinned"], "Pin")
    t.eq(bus.polkit_calls()[-1]["action"], "io.github.nfuaos.restore.configure", "Pin asks polkit (configure)")

    # Restore schedules; CancelRestore
    r = c.restore(m["id"])
    t.ok(r["restart_needed"] and boot.pending(fx.ctx())["id"] == m["id"], "Restore schedules for the next start", r)
    t.eq(bus.polkit_calls()[-1]["action"], "io.github.nfuaos.restore.restore", "Restore asks polkit (restore)")
    t.eq(c.info()["pending"]["id"], m["id"], "GetInfo shows the scheduled restore")
    t.ok(c.cancel_restore() and boot.pending(fx.ctx()) is None, "CancelRestore")
    t.ok(not c.cancel_restore(), "CancelRestore with nothing pending answers false")
    bus.polkit(restore="no")
    t.eq(err(lambda: c.restore(m["id"])), "NotAuthorized", "Restore refused by polkit")
    t.ok(boot.pending(fx.ctx()) is None, "... and nothing is scheduled")
    bus.polkit()
    t.eq(err(lambda: c.restore("20000101-000000")), "NotFound", "Restore of an unknown point: NotFound")

    # Configure
    res = c.configure({"schedule": "weekly", "keep_count": 5})
    t.ok(res["settings"]["schedule"] == "weekly" and res["timer"]["enabled"], "Configure: weekly schedule", res)
    t.ok("OnCalendar=weekly" in (read(fx.r("/etc/systemd/system/nfua-restore-scheduled.timer.d/10-schedule.conf"))
                                 or ""), "the timer's drop-in is written")
    sc = [x["args"] for x in fx.calls() if x["cmd"] == "systemctl"]
    t.ok(["enable", "--now", "nfua-restore-scheduled.timer"] in sc and ["daemon-reload"] in sc,
         "the timer is enabled (stand-in systemctl)", sc)
    t.eq(json.loads(read(fx.r("/etc/nfua-restore/restore.json")))["keep_count"], 5, "settings file written")
    res = c.configure({"schedule": "none"})
    t.ok(not res["timer"]["enabled"] and ["disable", "--now", "nfua-restore-scheduled.timer"] in
         [x["args"] for x in fx.calls() if x["cmd"] == "systemctl"], "schedule none disables the timer")
    t.eq(err(lambda: c.configure({"nope": 1})), "Invalid", "unknown setting: Invalid")
    t.eq(err(lambda: c.configure({"extra_excludes": ["/usr"]})), "Invalid", "/usr cannot be left out: Invalid")

    # Busy and Cancel
    bus.stop()
    bus = busfix.start(fx, env={"STANDIN_RSYNC_SLOW": "1.5"})
    c = client.Client(bus.address)
    box = {}
    tok = client.new_token()

    def long():
        try:
            box["r"] = c.create("slow one", token=tok)
        except client.ServiceError as e:
            box["e"] = e.kind
    th = threading.Thread(target=long)
    th.start()
    end = time.time() + 10
    while time.time() < end and not c.info()["busy"]:
        time.sleep(0.05)
    t.ok(c.info()["busy"] and c.info()["job"]["op"] == "Create", "GetInfo shows the running job")
    n_calls = len(bus.polkit_calls())
    t.eq(err(lambda: client.Client(bus.address).create("second")), "Busy", "a second job: Busy")
    t.eq(len(bus.polkit_calls()), n_calls, "... answered before polkit is asked (no password for nothing)")
    t.ok(client.Client(bus.address).cancel(tok), "Cancel accepted")
    th.join(30)
    t.eq(box.get("e"), "Cancelled", "the cancelled Create says so")
    t.ok(not [n for n in os.listdir(fx.r("/var/lib/nfua-restore/snapshots")) if n.startswith(".")],
         "nothing half-made after Cancel")
    t.eq(len(index()), 1, "still one point")

    # H-13: the job slot is taken only after polkit's yes; an open question holds nothing
    def asked(n, seconds=10):
        end = time.time() + seconds
        while time.time() < end and len(bus.polkit_calls()) <= n:
            time.sleep(0.05)
        return len(bus.polkit_calls()) > n

    bus.polkit(create="no", delay=8)
    stalled = {}

    def never_answered():
        try:
            client.Client(bus.address).create("never answered")
        except client.ServiceError as e:
            stalled["e"] = e.kind
    n_calls = len(bus.polkit_calls())
    th = threading.Thread(target=never_answered)
    th.start()
    t.ok(asked(n_calls), "the first caller's polkit question is open")
    t.ok(not c.info()["busy"], "an open polkit question is not a running job")
    bus.polkit()
    try:
        meanwhile = client.Client(bus.address).create("made while another caller is asked")
    except client.ServiceError as e:
        meanwhile = {"error": e.kind}
    first_open = th.is_alive()
    t.ok(meanwhile.get("id"), "another caller's Create runs meanwhile, not Busy", meanwhile)
    t.ok(first_open, "... while the first question was still open")
    th.join(30)
    t.eq(stalled.get("e"), "NotAuthorized", "the unanswered caller gets its own refusal, nothing else")
    if meanwhile.get("id"):
        c.delete([meanwhile["id"]])
    t.eq(len(index()), 1, "still one point after the H-13 check")

    bus.polkit(create="yes", delay=2)
    tok2 = client.new_token()
    box2 = {}

    def waits():
        try:
            box2["r"] = client.Client(bus.address).create("cancelled while asked", token=tok2)
        except client.ServiceError as e:
            box2["e"] = e.kind
    n_calls = len(bus.polkit_calls())
    th = threading.Thread(target=waits)
    th.start()
    t.ok(asked(n_calls), "polkit is asked")
    t.ok(client.Client(bus.address).cancel(tok2), "Cancel accepted while polkit is asked")
    th.join(30)
    t.eq(box2.get("e"), "Cancelled", "a Create cancelled during the question never starts")
    t.eq(len(index()), 1, "nothing made")
    bus.polkit()

    # Delete (a pinned point too: full control); a pending restore of it goes with it
    m2 = client.Client(bus.address).create("second point")
    c.restore(m2["id"])
    d = c.delete([m2["id"], "20000101-000000"])
    t.ok(d["deleted"] == [m2["id"]] and d["missing"] == ["20000101-000000"], "Delete", d)
    t.ok(boot.pending(fx.ctx()) is None, "deleting the scheduled point cancels its restore")
    d = c.delete([m["id"]])
    t.ok(d["deleted"] == [m["id"]] and index() == [], "a pinned point can be deleted too")
    t.eq(bus.polkit_calls()[-1]["action"], "io.github.nfuaos.restore.delete", "Delete asks polkit (delete)")
    log = bus.log()
    t.ok("Create" in log and "Delete" in log, "changes.log records authorized calls")
    t.ok("refused (automation session" not in log and "NotAuthorized" not in log and "Dismissed" not in log
         and "Invalid" not in log, "X-2: pre-auth refusals are not written to changes.log", log)

    # X-2: long caller-supplied values truncated (<= 40 chars) and pre-auth refusals rate-limited to stderr
    long_tok = "T" * 120
    long_id = "X" * 120
    t.eq(err(lambda: c.job("Restore", {"token": long_tok, "id": long_id})), "Invalid",
         "X-2: oversized invalid id refused")
    t.eq(err(lambda: c.job("Create", {"token": "a", "description": "D" * 120, "type": "B" * 120})), "Invalid",
         "X-2: oversized invalid type refused")
    t.eq(err(lambda: c.job("Restore", {"token": "a", "id": "20261201-050000\n"})), "Invalid",
         "X-3: D-Bus Restore rejects trailing newline in id")
    from gi.repository import GLib
    t.eq(err(lambda: c._small("CancelRestore", GLib.Variant("(s)", ("tok\n",)), "(b)")), "Invalid",
         "X-3: D-Bus CancelRestore rejects trailing newline in token")
    log_after = bus.log()
    t.eq(log_after, log, "X-2: pre-auth invalid calls do not append to changes.log")
    errlog_path = os.path.join(fx.folder, "bus-stderr.log")
    err_before = read(errlog_path) or ""
    for _ in range(15):
        err(lambda: c.job("Restore", {"token": "a", "id": "Z" * 120}))
    err_after = (read(errlog_path) or "")[len(err_before):]
    t.ok("Z" * 41 not in err_after and "X" * 41 not in (read(errlog_path) or ""),
         "X-2: caller-supplied values truncated to <= 40 chars in helper logs")
    t.ok(err_after.count("nfua-restore-helper:") <= 10,
         "X-2: pre-auth refusal logs to stderr are rate-limited", err_after.count("nfua-restore-helper:"))
    long_created = c.create("Q" * 100)
    log_created = bus.log()
    t.ok("Q" * 40 in log_created and "Q" * 41 not in log_created,
         "X-2: post-auth Create truncates caller description to 40 chars in changes.log")
    c.delete([long_created["id"]])

    # M-117 regression: 2 sequential jobs on the shared Gio.bus_get_sync(SYSTEM) singleton (no NFUA_RESTORE_BUS_ADDRESS)
    seq_script = (
        "import json, sys; sys.path.insert(0, %r)\n"
        "from gi.repository import Gio, GLib\n"
        "from nfua_restore import client\n"
        "singleton = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)\n"
        "c = client.Client()\n"
        "r1 = c.create('seq one')\n"
        "assert not singleton.is_closed(), 'singleton closed after job 1'\n"
        "i1 = c.info()\n"
        "r2 = c.create('seq two')\n"
        "assert not singleton.is_closed(), 'singleton closed after job 2'\n"
        "# Also verify the owns=False singleton fallback path never closes bus_get_sync\n"
        "orig_addr = Gio.dbus_address_get_for_bus_sync\n"
        "def boom(*_a): raise GLib.Error('no bus')\n"
        "Gio.dbus_address_get_for_bus_sync = boom\n"
        "try:\n"
        "    r3 = c.create('seq fallback 1')\n"
        "    r4 = c.create('seq fallback 2')\n"
        "    assert not singleton.is_closed(), 'singleton closed on fallback'\n"
        "finally:\n"
        "    Gio.dbus_address_get_for_bus_sync = orig_addr\n"
        "c.delete([r1['id'], r2['id'], r3['id'], r4['id']])\n"
        "print(json.dumps({'ids': [r1['id'], r2['id'], r3['id'], r4['id']], 'closed': singleton.is_closed(), 'ok': True}))\n"
        % REPO
    )
    seq_env = dict(clean, DBUS_SYSTEM_BUS_ADDRESS=bus.address)
    seq_env.pop("NFUA_RESTORE_BUS_ADDRESS", None)
    seq_r = subprocess.run([sys.executable, "-c", seq_script], env=seq_env, capture_output=True, text=True, timeout=60)
    t.ok(seq_r.returncode == 0 and '"ok": true' in seq_r.stdout,
         "M-117: 2+ sequential jobs keep shared bus_get_sync singleton open", (seq_r.returncode, seq_r.stdout, seq_r.stderr[-300:]))

    # the boot step: restore, undo point, restart (stand-in systemctl), plymouth messages
    import restore_helper as rh
    bus.stop()
    ctx = fx.ctx()
    e = engine.engine_for(ctx)
    base = e.create("base", "Manual", log=lambda s: None)
    fx.tick()
    fx.install("tool-q", "1")
    with engine.Lock(ctx):
        boot.schedule(ctx, e, base["id"], 1000)
    out = []
    old = rh.say
    rh.say = out.append
    try:
        rc = rh.boot_mode(ctx)
    finally:
        rh.say = old
    t.eq(rc, 0, "boot step ran")
    t.ok(not os.path.exists(fx.r("/usr/bin/tool-q")), "boot step restored the point")
    t.ok(["--no-block", "reboot"] in [x["args"] for x in fx.calls() if x["cmd"] == "systemctl"],
         "boot step restarts the computer after a change")
    t.ok(any(x["cmd"] == "plymouth" for x in fx.calls()), "boot step shows progress on the boot splash")
    t.ok(any("undo point" in s for s in out), "boot step says the undo point was made", out[-5:])
    t.eq(rh.boot_mode(ctx), 0, "nothing pending: the boot step does nothing")
finally:
    bus.stop()
    shutil.rmtree(BASE, ignore_errors=True)
sys.exit(t.finish())
