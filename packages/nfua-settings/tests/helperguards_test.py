#!/usr/bin/env python3
"""Round 2 guards of Settings' three root helpers (charge limit, GPU power cap, formats) and their installer step:

- automation_in_tree fails closed (-1) when a caller's parent chain is deeper than 128 (stand-in /proc chains);
- at most MAX_REQUESTS requests are worked at once, one more is answered Busy at once (stand-in bus objects in
  this process, and the charge-limit helper on a private bus with a stand-in polkit that takes its time);
- two SetChargeLimit calls at once never interleave their writes (private bus, slow fake sysfs);
- a battery whose end threshold fails after its start threshold was lowered gets the start back (fake sysfs);
- the root environment scrub keeps only the real prefixes (no old name);
- install.py --helper and its undo reload the system bus through sudo (stand-in sudo / busctl / install / rm /
  systemctl as the ONLY programs on PATH; the stand-in sudo only logs, nothing real is ever run or changed).
Never the system bus, never the real /, never the real sudo (run by tests/all.sh, no screen)."""
import ast
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(1, os.path.join(ROOT, "service"))
sys.path.insert(0, HERE)
assert os.environ.get("NFUA_HARNESS") or os.environ.get("W10_HARNESS"), "run through tests/all.sh"
os.environ.pop("NFUA_SETTINGS_INSTALL_ROOT", None)
import wire  # noqa: E402,F401
import gi  # noqa: E402
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402
import chargefix  # noqa: E402
import chargelimit_helper as ch  # noqa: E402
import gpu_helper as gh  # noqa: E402
import locale_helper as lh  # noqa: E402

HELPERS = (("chargelimit", ch, "SetChargeLimit", GLib.Variant("(u)", (80,))),
           ("gpu", gh, "SetPowerLimit", GLib.Variant("(u)", (200,))),
           ("locale", lh, "AddLocale", GLib.Variant("(s)", ("de_AT",))))
fails = checks = 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


T = tempfile.mkdtemp(prefix="nfua-settings-guards-")


# ---- claude_in_tree: a stand-in /proc chain
def proc_chain(base, n, claude_at=None, top=1):
    """pids 5000 ... 5000+n-1: 5000 asks, each one's parent is the next, the last one's parent is `top`."""
    os.makedirs(base)
    for i in range(n):
        pid = 5000 + i
        d = os.path.join(base, str(pid))
        os.makedirs(d)
        with open(os.path.join(d, "environ"), "wb") as f:
            f.write(b"PATH=/usr/bin\0HOME=/home/someone\0" + (b"CLAUDE_MARK=1\0" if claude_at == i else b""))
        with open(os.path.join(d, "stat"), "wb") as f:
            f.write(b"%d (a) b) S %d 0 0 0\n" % (pid, pid + 1 if i < n - 1 else top))
    return base


P200 = proc_chain(os.path.join(T, "proc200"), 200)
P128 = proc_chain(os.path.join(T, "proc128"), 128)
P129 = proc_chain(os.path.join(T, "proc129"), 129)
PC = proc_chain(os.path.join(T, "procclaude"), 200, claude_at=100)
for name, mod, _m, _a in HELPERS:
    check("%s: a chain of 200 parents (deeper than 128): fail closed (-1)" % name,
          mod.automation_in_tree(5000, 1, proc=P200) == -1, str(mod.automation_in_tree(5000, 1, proc=P200)))
    check("%s: 129 parents: -1; 128 that end at pid 1: checked to the end, clean (None)" % name,
          mod.automation_in_tree(5000, 1, proc=P129) == -1 and mod.automation_in_tree(5000, 1, proc=P128) is None)
    check("%s: CLAUDE* at the 101st parent: that pid" % name, mod.automation_in_tree(5000, 1, proc=PC) == 5100)
    check("%s: the walk stops at stop_pid (the stand-in bus's own parent)" % name,
          mod.automation_in_tree(5000, 5050, proc=P200) is None)
    check("%s: an unreadable process: -1" % name, mod.automation_in_tree(4999, 1, proc=P200) == -1)
    check("%s: pid <= 0 fails closed (-1)" % name,
          mod.automation_in_tree(0, 1, proc=P200) == -1 and mod.automation_in_tree(-5, 1, proc=P200) == -1)
    pp0 = os.path.join(T, "pp0_" + name)
    os.makedirs(os.path.join(pp0, "42"), exist_ok=True)
    with open(os.path.join(pp0, "42", "environ"), "wb") as f:
        f.write(b"HOME=/x\0")
    with open(os.path.join(pp0, "42", "stat"), "wb") as f:
        f.write(b"42 (x) S 0 42 42\n")
    check("%s: ppid <= 0 fails closed (-1)" % name, mod.automation_in_tree(42, 1, proc=pp0) == -1)

# ---- _automation_prefixes: /usr/bin/python3 -I -B corrupt UTF-8 / non-ASCII / euid=0 skips NFUA_COMMON + dev parent
import subprocess  # noqa: E402
_pkg_auto = os.path.isfile("/usr/lib/python3/dist-packages/nfua_common/data/automation.txt")
for name, mod, _m, _a in HELPERS:
    iso = os.path.join(T, "iso_" + name, "sub")
    os.makedirs(iso)
    hcopy = os.path.join(iso, os.path.basename(mod.__file__))
    shutil.copyfile(mod.__file__, hcopy)
    env_clean = {k: v for k, v in os.environ.items() if k != "NFUA_COMMON"}
    with open(os.path.join(iso, "automation.txt"), "wb") as f:
        f.write(b"\xff\xfe\xfd\n")
    r_bad = subprocess.run(
        ["/usr/bin/python3", "-I", "-B", "-c",
         "import importlib.util, os; os.geteuid = lambda: 0; "
         "s = importlib.util.spec_from_file_location('h', %r); m = importlib.util.module_from_spec(s); "
         "s.loader.exec_module(m); print(m._automation_prefixes(), m.automation_in_tree(os.getpid()))" % hcopy],
        env=env_clean, capture_output=True, text=True, timeout=15)
    check("%s: -I -B corrupt UTF-8 automation.txt fails closed (no exception)" % name,
          r_bad.returncode == 0 and (_pkg_auto or r_bad.stdout.strip() == "() -1"), r_bad.stdout + r_bad.stderr)
    with open(os.path.join(iso, "automation.txt"), "wb") as f:
        f.write("prefix caf\u00e9\n".encode("utf-8"))
    r_na = subprocess.run(
        ["/usr/bin/python3", "-I", "-B", "-c",
         "import importlib.util, os; os.geteuid = lambda: 0; "
         "s = importlib.util.spec_from_file_location('h', %r); m = importlib.util.module_from_spec(s); "
         "s.loader.exec_module(m); print(m._automation_prefixes(), m.automation_in_tree(os.getpid()))" % hcopy],
        env=dict(env_clean, NFUA_COMMON=wire.LIB or ""), capture_output=True, text=True, timeout=15)
    check("%s: -I -B non-ASCII prefix & euid=0 skips NFUA_COMMON -> fails closed" % name,
          r_na.returncode == 0 and (_pkg_auto or r_na.stdout.strip() == "() -1"), r_na.stdout + r_na.stderr)


# ---- the root environment scrub: the real prefixes, no old name
for name, mod, _m, _a in HELPERS:
    src = open(mod.__file__).read()
    tup = None
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "startswith" and isinstance(n.args[0], ast.Tuple) \
                and any(isinstance(e, ast.Constant) and e.value == "LD_" for e in n.args[0].elts):
            tup = tuple(e.value for e in n.args[0].elts)
    check("%s: main() strips NFUA_, LD_, PYTHON from root's environment, no old name" % name,
          tup == ("NFUA_", "LD_", "PYTHON"), str(tup))


# ---- at most MAX_REQUESTS at once: the services in this process on a stand-in bus connection
class Gate(threading.Event):
    pass


class FakeConn:
    """register_object only; call_sync (the caller lookup, each request's first bus call) waits for the gate and then
    fails, so nothing after it runs (no card, no file, no locale-gen)."""

    def __init__(self, gate):
        self.gate = gate
        self.waiting = 0

    def register_object(self, *a):
        return 1

    def call_sync(self, *a):
        self.waiting += 1
        self.gate.wait(20)
        raise RuntimeError("stand-in bus: no caller information")


class FakeInvocation:
    def __init__(self):
        self.reply = None

    def return_dbus_error(self, name, message):
        self.reply = ("error", name, message)

    def return_value(self, value):
        self.reply = ("value", value)


def pump(cond, timeout=10):
    ctx = GLib.MainContext.default()
    end = time.monotonic() + timeout
    while not cond() and time.monotonic() < end:
        while ctx.iteration(False):
            pass
        time.sleep(0.01)
    return cond()


for name, mod, method, args in HELPERS:
    gate = Gate()
    conn = FakeConn(gate)
    fr = os.path.join(T, "svc-" + name)
    os.makedirs(fr)
    svc = mod.Service(conn, mod.Ctx(fr), authority=None, stop_pid=os.getpid())
    m = getattr(mod, "MAX_REQUESTS", None)
    check("%s: a bound on requests at once (MAX_REQUESTS 2..16)" % name, isinstance(m, int) and 2 <= m <= 16, str(m))
    m = m if isinstance(m, int) else 4
    inv = [FakeInvocation() for _ in range(m + 2)]
    for i in inv:
        svc._call(None, ":1.%d" % id(i), mod.OBJ, mod.IFACE, method, args, i)
    t0 = time.monotonic()
    pump(lambda: conn.waiting >= m, timeout=5)
    busy = [i for i in inv if i.reply and i.reply[1] == mod.ERR + "Busy"]
    check("%s: %d requests at once: %d worked, the 2 more answered Busy at once (no thread for them)" % (name, m + 2, m),
          len(busy) == 2 and busy == inv[m:] and all(i.reply is None for i in inv[:m]) and conn.waiting == m
          and time.monotonic() - t0 < 4, str([i.reply for i in inv]) + " waiting %d" % conn.waiting)
    check("%s: the Busy reply says to try again" % name, busy and "try again" in busy[0].reply[2])
    gate.set()
    check("%s: the worked ones are all answered (Failed, the stand-in bus has no caller)" % name,
          pump(lambda: all(i.reply for i in inv)) and all(i.reply[1] == mod.ERR + "Failed" for i in inv[:m]),
          str([i.reply for i in inv]))
    check("%s: every slot back, nothing busy (the idle exit still works)" % name,
          pump(lambda: getattr(getattr(svc, "slots", None), "_value", None) == m and svc.busy == 0, timeout=5), "slots %s busy %s"
          % (getattr(getattr(svc, "slots", None), "_value", "-"), svc.busy))
    again = FakeInvocation()
    svc._call(None, ":1.99", mod.OBJ, mod.IFACE, method, args, again)
    check("%s: a later request is worked again" % name, pump(lambda: again.reply is not None)
          and again.reply[1] == mod.ERR + "Failed", str(again.reply))


# ---- a battery whose end threshold fails after its start was lowered: the start back (fake sysfs, no bus)
def start_file(root, n=0):
    return os.path.join(root, ch.PS.lstrip("/"), "BAT%d" % n, ch.START)


RB = chargefix.world(os.path.join(T, "roll1"), kind="standard", start=95)
os.chmod(chargefix.end_file(RB), 0o444)
if not os.access(chargefix.end_file(RB), os.W_OK):           # (never root here)
    try:
        ch.apply(ch.Ctx(RB), 70)
        got = "applied"
    except ch.Failed as e:
        got = str(e)
    check("the driver refuses the end threshold after the start was lowered: Failed, the start put back to 95",
          "refused 70" in got and chargefix.read(start_file(RB)) == "95" and chargefix.read(chargefix.end_file(RB)) == "100",
          (got, chargefix.read(start_file(RB))))
os.chmod(chargefix.end_file(RB), 0o644)

RV = chargefix.world(os.path.join(T, "roll2"), kind="standard", batteries=2, start=95)
real_put = ch._put


def clamping_put(path, value):                    # BAT1's driver keeps 80 when asked for 70 (the read back differs)
    real_put(path, 80 if path == chargefix.end_file(RV, 1) and value == 70 else value)


ch._put = clamping_put
try:
    try:
        ch.apply(ch.Ctx(RV), 70)
        got = "applied"
    except ch.Failed as e:
        got = str(e)
finally:
    ch._put = real_put
check("the second battery reads back another value: both ends AND both starts put back (100 / 95)",
      "reads 80 after writing 70" in got and [chargefix.read(chargefix.end_file(RV, n)) for n in (0, 1)] == ["100", "100"]
      and [chargefix.read(start_file(RV, n)) for n in (0, 1)] == ["95", "95"],
      (got, [chargefix.read(chargefix.end_file(RV, n)) for n in (0, 1)], [chargefix.read(start_file(RV, n)) for n in (0, 1)]))
RK = chargefix.world(os.path.join(T, "roll3"), kind="standard", start=95)
kind, files, prev, notes = ch.apply(ch.Ctx(RK), 70)
check("a good change still lowers the start and keeps it (no rollback on success)", chargefix.read(start_file(RK)) == "65"
      and chargefix.read(chargefix.end_file(RK)) == "70" and prev == 100 and notes, str(notes))


# ---- over a private bus: two changes at once never interleave; one more than the bound is Busy
R = chargefix.world(os.path.join(T, "bus"), kind="standard", batteries=2)
bus = chargefix.start(R)
try:
    conn = Gio.DBusConnection.new_for_address_sync(
        bus.address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)

    def fire(values):
        out = {}

        def done(c, res, k):
            try:
                out[k] = ("ok", json.loads(c.call_finish(res).unpack()[0]), time.monotonic())
            except GLib.Error as e:
                out[k] = ("error", Gio.DBusError.get_remote_error(e) or e.message, time.monotonic())
        for k, v in enumerate(values):
            conn.call(ch.BUS_NAME, ch.OBJ, ch.IFACE, "SetChargeLimit", GLib.Variant("(u)", (v,)), GLib.VariantType("(s)"),
                      Gio.DBusCallFlags.NONE, 60000, None, done, k)
        return out

    bus.polkit("yes")
    with open(os.path.join(R, "slow-writes"), "w") as f:
        f.write("0.3")
    t0 = time.monotonic()
    out = fire([80, 60])
    pump(lambda: len(out) == 2, timeout=30)
    os.unlink(os.path.join(R, "slow-writes"))
    log = [x.split() for x in open(os.path.join(R, "writes.log")).read().splitlines()]
    vals = [int(x[2]) for x in log if x[0] == "begin"]
    pairs = all(log[i][0] == "begin" and log[i + 1][0] == "end" and log[i][1:] == log[i + 1][1:]
                for i in range(0, len(log) - 1, 2))
    changes = sum(1 for a, b in zip(vals, vals[1:]) if a != b)
    ends = [chargefix.read(chargefix.end_file(R, n)) for n in (0, 1)]
    check("two SetChargeLimit at once on a slow sysfs: both done, each write finished before the next began, one "
          "change's writes all before the other's", len(out) == 2 and all(o[0] == "ok" for o in out.values())
          and len(log) == 8 and pairs and sorted(vals) == [60, 60, 80, 80] and changes == 1, str((out, log)))
    check("... both batteries end at the same value (the later change's)", ends[0] == ends[1] == str(vals[-1]), str(ends))

    bus.polkit("yes", wait=2.0)
    m = getattr(ch, "MAX_REQUESTS", 4)
    t0 = time.monotonic()
    out = fire([80] * (m + 2))
    pump(lambda: len(out) == m + 2, timeout=60)
    busy = [o for o in out.values() if o[0] == "error" and o[1] == ch.ERR + "Busy"]
    ok = [o for o in out.values() if o[0] == "ok"]
    check("%d SetChargeLimit at once while the password prompt waits: %d worked, 2 answered Busy at once"
          % (m + 2, m), len(busy) == 2 and len(ok) == m and all(o[2] - t0 < 1.5 for o in busy)
          and all(o[2] - t0 >= 1.9 for o in ok), str(sorted((o[0], o[1] if o[0] == "error" else "", round(o[2] - t0, 2))
                                                           for o in out.values())))
    bus.polkit("yes")
    out = fire([90])
    pump(lambda: len(out) == 1, timeout=20)
    check("... the slots are back: the next change works", out.get(0, ("",))[0] == "ok"
          and chargefix.read(chargefix.end_file(R, 0)) == "90", str(out))
finally:
    bus.stop()


# ---- install.py: the system bus reload through sudo (stand-ins are the only programs on PATH)
import install  # noqa: E402
B = os.path.join(T, "bin")
os.makedirs(B)
CALLS = os.path.join(T, "root-calls.log")
for tool in ("sudo", "busctl", "install", "rm", "systemctl"):
    with open(os.path.join(B, tool), "w") as f:     # every stand-in only logs: nothing is run, nothing changes
        f.write('#!/bin/sh\necho "%s $*" >> "%s"\nexit 0\n' % (tool, CALLS))
    os.chmod(os.path.join(B, tool), 0o755)
RELOAD = "busctl --system call org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus ReloadConfig"


def real_files():
    out = {}
    for dest, _s, _m in install.ROOT_FILES + install.CHARGE_FILES:
        try:
            with open(dest, "rb") as f:
                out[dest] = hashlib.sha256(f.read()).hexdigest()
        except OSError:
            out[dest] = None
    return out


before = real_files()
saved = (os.environ["PATH"], os.environ.get("XDG_DATA_HOME"), install.refusal, install.charge_limit_here,
         install.FAKE_ROOT, install.R)
AWAY = os.path.join(T, "away")                       # every path the steps name lies in here (a second fence)
os.environ["PATH"] = B
os.environ["XDG_DATA_HOME"] = os.path.join(T, "data")
ready = shutil.which("sudo") == os.path.join(B, "sudo") and shutil.which("busctl") == os.path.join(B, "busctl") \
    and install.FAKE_ROOT == ""
check("the stand-in sudo is the only sudo this part can reach", ready, str(shutil.which("sudo")))
if ready:
    install.refusal = lambda opts: None              # the real-root code path, but every program is a logging stand-in
    install.charge_limit_here = lambda: False
    install.R = lambda path: AWAY + path
    try:
        rc = install.helper(frozenset())
        calls = open(CALLS).read().splitlines()
        check("--helper: the bus reload runs as `sudo busctl --system call ... ReloadConfig`, never plain busctl",
              rc == 0 and ("sudo " + RELOAD) in calls and not any(c.startswith("busctl") for c in calls), str(calls))
        check("... after the files were written (sudo install)", calls.index("sudo " + RELOAD) >
              max(i for i, c in enumerate(calls) if c.startswith("sudo install")), str(calls))
        open(CALLS, "w").close()
        install.helper_undo(False)
        calls = open(CALLS).read().splitlines()
        check("undo: the bus reload through sudo too, after the files went", ("sudo " + RELOAD) in calls
              and ("sudo rm -rf %s/usr/local/libexec/nfua-settings" % AWAY) in calls
              and calls.index("sudo " + RELOAD) > max(i for i, c in enumerate(calls) if c.startswith("sudo rm"))
              and not any(c.startswith("busctl") for c in calls), str(calls))
    finally:
        os.environ["PATH"] = saved[0]
        if saved[1] is None:
            os.environ.pop("XDG_DATA_HOME", None)
        else:
            os.environ["XDG_DATA_HOME"] = saved[1]
        install.refusal, install.charge_limit_here, install.FAKE_ROOT, install.R = saved[2:]
check("the real system files are unchanged", real_files() == before)

import subprocess  # noqa: E402
inst = [sys.executable, os.path.join(ROOT, "install.py")]
home = os.path.join(T, "home")
os.makedirs(home)
env = dict(os.environ, HOME=home, XDG_DATA_HOME=home + "/.local/share", XDG_CONFIG_HOME=home + "/.config",
           PATH=B + ":" + os.environ["PATH"])
env.pop("NFUA_SETTINGS_INSTALL_ROOT", None)
open(CALLS, "w").close()
p = subprocess.run(inst + ["--helper", "--dry-run"], env=env, capture_output=True, text=True, timeout=60)
check("this PC, real /, --helper --dry-run: names the bus reload, runs nothing", p.returncode == 0
      and ("would run: " + RELOAD) in p.stdout and open(CALLS).read() == "", p.stdout + p.stderr)
FR = os.path.join(T, "fakeroot")
os.makedirs(FR)
p = subprocess.run(inst + ["--helper"], env=dict(env, NFUA_SETTINGS_INSTALL_ROOT=FR), capture_output=True, text=True,
                   timeout=60)
check("a fake root: no system bus is reloaded (said), no busctl at all", p.returncode == 0
      and "fake root: no system bus" in p.stdout and open(CALLS).read() == "", p.stdout + p.stderr)
# ---- userspace /proc walk in netedit._ancestors_env_claude (root-boundary PermissionError vs fail-closed)
import netedit  # noqa: E402
np_dir = os.path.join(T, "netproc")
for pnum, ppnum, envb in ((100, 90, b"HOME=/home/u\0"), (90, 10, b"PATH=/usr/bin\0"), (10, 1, b"ROOT=1\0")):
    os.makedirs(os.path.join(np_dir, str(pnum)), exist_ok=True)
    with open(os.path.join(np_dir, str(pnum), "environ"), "wb") as f:
        f.write(envb)
    with open(os.path.join(np_dir, str(pnum), "stat"), "w") as f:
        f.write("%d (x) S %d %d 1\n" % (pnum, ppnum, pnum))

class _St:
    def __init__(self, uid):
        self.st_uid = uid

_real_open = open


def _open_perm_at(deny_pid):
    def _op(path, mode="r", *a, **kw):
        if isinstance(path, str) and path.endswith("/%d/environ" % deny_pid):
            raise PermissionError("denied")
        return _real_open(path, mode, *a, **kw)
    return _op


check("netedit: root-boundary PermissionError (st_uid==0) allows desktop launch (False)",
      netedit._ancestors_env_automation(100, proc=np_dir, stat_fn=lambda p: _St(0), open_fn=_open_perm_at(10)) is False)
check("netedit: other-UID boundary PermissionError (st_uid==115 != uid) allows desktop launch (False)",
      netedit._ancestors_env_automation(100, proc=np_dir, stat_fn=lambda p: _St(115), open_fn=_open_perm_at(10)) is False)
from nfua_common import automation  # noqa: E402
_real_geteuid = os.geteuid
_real_stat = os.stat
try:
    os.geteuid = lambda: 1000
    os.stat = lambda p: _St(0) if p.endswith("/10") else _real_stat(p)
    import builtins
    builtins.open = _open_perm_at(10)
    check("automation.in_tree: UID-0 ancestor PermissionError returns None for non-root",
          automation.in_tree(100, proc=np_dir) is None)
finally:
    os.geteuid = _real_geteuid
    os.stat = _real_stat
    builtins.open = _real_open
with open(os.path.join(np_dir, "10", "stat"), "w") as f:
    f.write("10 (systemd) S 1 10 1\n")
check("netedit: systemd --user boundary PermissionError (st_uid==uid, comm=systemd, ppid=1) -> False",
      netedit._ancestors_env_automation(100, proc=np_dir, stat_fn=lambda p: _St(os.getuid()), open_fn=_open_perm_at(10)) is False)
with open(os.path.join(np_dir, "10", "stat"), "w") as f:
    f.write("10 (systemd) S 5 10 1\n")
check("netedit: same-UID comm=systemd with ppid!=1 PermissionError fails closed (True)",
      netedit._ancestors_env_automation(100, proc=np_dir, stat_fn=lambda p: _St(os.getuid()), open_fn=_open_perm_at(10)) is True)
with open(os.path.join(np_dir, "10", "stat"), "w") as f:
    f.write("10 (other) S 1 10 1\n")
check("netedit: same-UID non-systemd with ppid==1 PermissionError fails closed (True)",
      netedit._ancestors_env_automation(100, proc=np_dir, stat_fn=lambda p: _St(os.getuid()), open_fn=_open_perm_at(10)) is True)
check("netedit: same-UID PermissionError fails closed (True)",
      netedit._ancestors_env_automation(100, proc=np_dir, stat_fn=lambda p: _St(os.getuid()), open_fn=_open_perm_at(90)) is True)
check("netedit: real agent pid stays blocked (True)",
      netedit._ancestors_env_automation(os.getpid()) is True)
check("netedit: pid<=0 fails closed (True)", netedit._ancestors_env_automation(0, proc=np_dir) is True)
with open(os.path.join(np_dir, "90", "stat"), "w") as f:
    f.write("90 (x) S 0 90 1\n")
check("netedit: ppid<=0 fails closed (True)", netedit._ancestors_env_automation(100, proc=np_dir) is True)

# ---- X-2 + X-3: truncation before formatting, fullmatch against trailing newline, log cap/rotation, no pre-auth state logs
x_root = os.path.join(T, "x23")
os.makedirs(os.path.join(x_root, "usr/share/i18n"), exist_ok=True)
with open(os.path.join(x_root, "usr/share/i18n/SUPPORTED"), "w") as f:
    f.write("de_AT.UTF-8 UTF-8\n")
check("locale X-3: trailing newline is rejected by NAME_RX.fullmatch", lh.NAME_RX.fullmatch("de_AT\n") is None)
try:
    lh.check_name("de_AT\n", lh.Ctx(x_root))
    check("locale X-3: check_name rejects trailing newline", False)
except lh.Invalid as e:
    check("locale X-3: check_name rejects trailing newline", "de_AT\\n" in str(e), str(e))
try:
    lh.check_name("z" * 250, lh.Ctx(x_root))
    check("locale X-2: >200-char name raises Invalid", False)
except lh.Invalid as e:
    msg = str(e)
    check("locale X-2: >200-char name truncated to <=40 before %r formatting",
          "z" * 40 in msg and "z" * 41 not in msg, msg)
try:
    lh.check_name("\n" * 250, lh.Ctx(x_root))
    check("locale X-2: >200-char control chars raises Invalid", False)
except lh.Invalid as e:
    msg = str(e)
    check("locale X-2: >200-char control chars truncated to <=40 before %r", msg.count("\\n") == 40, msg)

LOG_FILES = {
    "chargelimit": "chargelimit-changes.log",
    "gpu": "gpu-changes.log",
    "locale": "locale-changes.log",
}


class _CallerConn:
    def __init__(self, pid=42, uid=1000):
        self.pid, self.uid = pid, uid

    def register_object(self, *a):
        return 1

    def call_sync(self, dest, path, iface, method, params, *a):
        if method == "GetConnectionUnixProcessID":
            return GLib.Variant("(u)", (self.pid,))
        if method == "GetConnectionUnixUser":
            return GLib.Variant("(u)", (self.uid,))
        raise RuntimeError("unexpected call: %s" % method)


class _NoPolkit:
    def __init__(self):
        self.calls = 0

    def check(self, *a):
        self.calls += 1
        return "yes", ""


for name, mod, method, _args in HELPERS:
    fr = os.path.join(x_root, "svc-" + name)
    os.makedirs(fr, exist_ok=True)
    log_path = os.path.join(fr, mod.STATE_DIR.lstrip("/"), LOG_FILES[name])
    # 1) Pre-auth refusals (unknown method, AutomationSession) must not write state log
    for pid_val in (999999, os.getpid()):
        conn = _CallerConn(pid=pid_val, uid=1000)
        auth = _NoPolkit()
        svc = mod.Service(conn, mod.Ctx(fr), authority=auth, stop_pid=os.getpid())
        for m_name, arg_tup in (("BadMethod", ("x" * 250,)), (method, ("q" * 250,))):
            inv = FakeInvocation()
            svc._work(":1.1", m_name, arg_tup, inv)
            pump(lambda: inv.reply is not None, timeout=5)
            check("%s X-2: pre-auth pid=%s %s does not write state log" % (name, pid_val, m_name),
                  inv.reply and inv.reply[0] == "error" and not os.path.exists(log_path) and auth.calls == 0,
                  str((inv.reply, os.path.exists(log_path), auth.calls)))
            if inv.reply and len(arg_tup[0]) > 200:
                check("%s X-2: pre-auth error truncates >200-char input (pid=%s)" % (name, pid_val),
                      "q" * 41 not in inv.reply[2] and "x" * 41 not in inv.reply[2], str(inv.reply))
    # Service.log truncates >200-char caller args to <=40 before formatting, sanitizes newlines, and rotates at MAX_LOG_BYTES
    svc.log(1000, 42, method, ("w" * 250,), "ok\nline2")
    content = open(log_path, encoding="utf-8").read()
    check("%s X-2: Service.log truncates >200-char arg to <=40 and strips newlines" % name,
          "w" * 40 in content and "w" * 41 not in content and content.count("\n") == 1, content)
    with open(log_path, "w", encoding="utf-8") as f:
        f.write("x" * mod.MAX_LOG_BYTES)
    svc.log(1000, 42, method, ("de_AT",), "rotated")
    check("%s X-2: log rotates to .1 when reaching MAX_LOG_BYTES" % name,
          os.path.isfile(log_path + ".1") and os.path.getsize(log_path) < mod.MAX_LOG_BYTES
          and "rotated" in open(log_path, encoding="utf-8").read(),
          str((os.path.isfile(log_path + ".1"), os.path.getsize(log_path))))

shutil.rmtree(T, ignore_errors=True)
print("helperguards: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.exit(1 if fails else 0)
