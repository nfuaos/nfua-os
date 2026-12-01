"""The root helper's two limits (hardening H5), without a bus: a stand-in connection whose caller lookup
waits, so requests stay in work.
- at most MAX_REQUESTS (16) requests are worked at once: one more is answered Busy at once, in the main
  loop's thread, with no new thread; when the requests end the slots come back;
- the Claude gate's parent walk stops at ANCESTOR_DEPTH (128) levels and then refuses (-1, fail closed)
  instead of letting the caller through; a shorter chain up to pid 1 still passes, a CLAUDE* parent is named.
    python3 tests/test_limits.py"""
import os
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, REPO)
sys.path.insert(0, os.path.join(REPO, "service"))
import libpath                                     # noqa: E402,F401
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import gi                                          # noqa: E402
gi.require_version("Gio", "2.0")
from gi.repository import GLib                     # noqa: E402
import restore_helper as ch                        # noqa: E402
import fixture                                     # noqa: E402

t = Checks("limits")
W = tempfile.mkdtemp(prefix="nfua-restore-limits-")


class Conn:
    """register_object / call_sync only; the caller lookup waits until `go` is set."""
    def __init__(self):
        self.go = threading.Event()
        self.waiting = 0
        self.lock = threading.Lock()

    def register_object(self, *a):
        return 1

    def call_sync(self, dest, path, iface, method, params, rtype, flags, timeout, cancel):
        with self.lock:
            self.waiting += 1
        self.go.wait(30)
        return GLib.Variant("(u)", (os.getpid() if method == "GetConnectionUnixProcessID" else os.getuid(),))


class Authority:
    def check(self, sender, action, interactive):
        return "no", "not authorized"


class Invocation:
    def __init__(self):
        self.errors, self.values = [], []

    def return_dbus_error(self, name, text):
        self.errors.append((name, text))

    def return_value(self, v):
        self.values.append(v)


def s_slots():
    conn = Conn()
    fx = fixture.build(os.path.join(W, "w"))
    svc = ch.Service(conn, Authority(), ctx=fx.ctx(), stop_pid=os.getpid())
    t.eq(ch.MAX_REQUESTS, 16, "16 requests at once")
    before = threading.active_count()
    invs = [Invocation() for _ in range(ch.MAX_REQUESTS)]
    for inv in invs:
        svc._call(conn, ":1.5", ch.OBJ, ch.IFACE, "CancelRestore", GLib.Variant("(s)", ("not-a-token",)), inv)
    deadline = time.monotonic() + 10
    while conn.waiting < ch.MAX_REQUESTS and time.monotonic() < deadline:
        time.sleep(0.02)
    t.eq(conn.waiting, ch.MAX_REQUESTS, "16 requests in work (each waits for its caller lookup)")
    t.ok(all(not i.errors for i in invs), "none of them answered Busy")
    extra = Invocation()
    threads = threading.active_count()
    svc._call(conn, ":1.6", ch.OBJ, ch.IFACE, "CancelRestore", GLib.Variant("(s)", ("not-a-token",)), extra)
    t.eq([e[0] for e in extra.errors], [ch.ERR + "Busy"], "the 17th is answered Busy at once", extra.errors)
    t.ok(extra.errors and "16" in extra.errors[0][1], "its text names the limit", extra.errors)
    t.eq(threading.active_count(), threads, "no thread was started for it")
    t.eq(svc.busy, ch.MAX_REQUESTS, "the idle counter counts only the 16 in work")
    conn.go.set()
    deadline = time.monotonic() + 10
    while threading.active_count() > before and time.monotonic() < deadline:
        time.sleep(0.02)
    t.eq(threading.active_count(), before, "the 16 requests ended")
    again = Invocation()
    svc._call(conn, ":1.7", ch.OBJ, ch.IFACE, "CancelRestore", GLib.Variant("(s)", ("not-a-token",)), again)
    deadline = time.monotonic() + 10
    while threading.active_count() > before and time.monotonic() < deadline:
        time.sleep(0.02)
    t.ok(not again.errors, "after they ended a new request is taken again (the slots came back)", again.errors)
    conn.go.clear()
    flood = []
    for _ in range(200):
        inv = Invocation()
        svc._call(conn, ":1.8", ch.OBJ, ch.IFACE, "CancelRestore", GLib.Variant("(s)", ("not-a-token",)), inv)
        flood.append(inv)
    busy = sum(1 for i in flood if i.errors and i.errors[0][0] == ch.ERR + "Busy")
    t.eq(busy, 200 - ch.MAX_REQUESTS, "200 calls at once: 16 in work, the other 184 answered Busy", busy)
    t.ok(threading.active_count() <= before + ch.MAX_REQUESTS, "never more than 16 worker threads",
         threading.active_count() - before)
    conn.go.set()
    deadline = time.monotonic() + 10
    while threading.active_count() > before and time.monotonic() < deadline:
        time.sleep(0.02)


def tree(name, chain):
    """A stand-in proc/ tree: chain = [(pid, ppid, env bytes)]."""
    proc = os.path.join(W, name)
    for pid, ppid, env in chain:
        d = os.path.join(proc, str(pid))
        os.makedirs(d)
        with open(os.path.join(d, "environ"), "wb") as f:
            f.write(env)
        with open(os.path.join(d, "stat"), "w") as f:
            f.write("%d (prog x) S %d %d 0 0\n" % (pid, ppid, pid))
    return proc


def s_depth():
    t.eq(ch.ANCESTOR_DEPTH, 128, "the walk goes 128 levels up")
    deep = [(5000 + i, 5001 + i, b"PATH=/usr/bin\0") for i in range(130)]
    proc = tree("deep", deep)
    t.eq(ch.automation_in_tree(5000, 1, proc), -1, "a chain deeper than 128 levels is refused (fail closed, -1)")
    ok = [(6000 + i, 6001 + i, b"PATH=/usr/bin\0") for i in range(127)] + [(6127, 1, b"HOME=/root\0")]
    proc = tree("ok", ok)
    t.eq(ch.automation_in_tree(6000, 1, proc), None, "128 levels that reach pid 1 pass")
    proc = tree("stop", [(7000 + i, 7001 + i, b"") for i in range(200)])
    t.eq(ch.automation_in_tree(7000, 7050, proc), None, "a walk that reaches stop_pid before the limit passes")
    cl = [(8000 + i, 8001 + i, b"CLAUDECODE=1\0" if i == 60 else b"") for i in range(100)] + [(8100, 1, b"")]
    proc = tree("claude", cl)
    t.eq(ch.automation_in_tree(8000, 1, proc), 8060, "a CLAUDE* parent is still named")
    t.eq(ch.automation_words(-1), ch.UNREADABLE_WORDS, "-1 gets its own words (no 'process -1')")
    t.ok("128" in ch.UNREADABLE_WORDS, "they name the limit")
    t.ok("8060" in ch.automation_words(8060), "a pid gets the automation words")
    for label, var in (("ANTIGRAVITY_*", b"ANTIGRAVITY_AGENT=1\0"), ("AGY_*", b"AGY_TOKEN=tok\0")):
        chain = [(8200 + i, 8201 + i, var if i == 15 else b"") for i in range(30)] + [(8230, 1, b"")]
        p_ag = tree("agent_" + label.strip("*_"), chain)
        t.eq(ch.automation_in_tree(8200, 1, p_ag), 8215, "M-110: %s parent in tree is detected" % label)
    t.eq(ch.automation_in_tree(0, 1, proc), -1, "pid <= 0 fails closed (-1)")
    t.eq(ch.automation_in_tree(-5, 1, proc), -1, "negative pid fails closed (-1)")
    t.eq(ch.automation_in_tree(True, 1, proc), -1, "bool pid fails closed (-1)")
    p_zero = tree("ppid_zero", [(9000, 0, b"PATH=/usr/bin\0")])
    t.eq(ch.automation_in_tree(9000, 1, p_zero), -1, "ppid <= 0 before pid 1 fails closed (-1)")


def s_isolated_helper():
    """Dev-PC --helper under /usr/bin/python3 -I -B as root (euid == 0): finds sibling automation.txt,
    allows clean chains, catches marked ancestors, and fails closed if automation.txt is removed."""
    import json
    import subprocess
    fake = os.path.join(W, "isolated-root")
    home = os.path.join(W, "isolated-home")
    os.makedirs(fake, exist_ok=True)
    os.makedirs(home, exist_ok=True)
    clean_env = {k: v for k, v in os.environ.items()
                 if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_", "PYTHONPATH", "NFUA_COMMON"))}
    clean_env.update(HOME=home, XDG_CONFIG_HOME=home + "/.config", XDG_DATA_HOME=home + "/.local/share",
                     NFUA_RESTORE_INSTALL_ROOT=fake)
    r = subprocess.run([sys.executable, "-B", os.path.join(REPO, "install.py"), "--helper"],
                       env=clean_env, capture_output=True, text=True, timeout=60)
    t.eq(r.returncode, 0, "fake-root --helper installs cleanly", r.stdout + r.stderr)
    helper_copy = os.path.join(fake, "usr/local/libexec/nfua-restore/nfua-restore-helper")
    auto_copy = os.path.join(fake, "usr/local/libexec/nfua-restore/automation.txt")
    t.ok(os.path.isfile(helper_copy) and os.path.isfile(auto_copy),
         "fake-root --helper installs helper and automation.txt side by side")
    t.eq(os.stat(auto_copy).st_mode & 0o777, 0o644, "installed automation.txt mode is 0644")

    proc_dir = tree("isolated", [(10, 1, b"PATH=/bin\0"), (11, 10, b"LANG=C\0"),
                                 (20, 1, b"ANTIGRAVITY_AGENT=1\0"), (21, 20, b"PATH=/bin\0")])
    probe = (
        "import importlib.machinery, importlib.util, json\n"
        "loader = importlib.machinery.SourceFileLoader('installed_helper', %r)\n"
        "spec = importlib.util.spec_from_loader('installed_helper', loader)\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "loader.exec_module(mod)\n"
        "mod.os.geteuid = lambda: 0\n"
        "mod.names.os.geteuid = lambda: 0\n"
        "_real_isfile = mod.names.os.path.isfile\n"
        "mod.names.os.path.isfile = lambda p: False if p.startswith('/usr/') else _real_isfile(p)\n"
        "prefixes = list(mod.names.agent_prefixes())\n"
        "print(json.dumps({'prefixes': prefixes, "
        "'clean': mod.automation_in_tree(11, 1, %r), "
        "'marked': mod.automation_in_tree(21, 1, %r)}))\n"
    ) % (helper_copy, proc_dir, proc_dir)

    res1 = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", probe],
                          env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=30)
    t.eq(res1.returncode, 0, "python3 -I -B runs installed helper cleanly", res1.stderr)
    d1 = json.loads(res1.stdout.strip() or "{}")
    t.ok(bool(d1.get("prefixes")), "euid=0 under -I -B loads prefixes from sibling automation.txt", d1)
    t.eq(d1.get("clean"), None, "euid=0 allows clean process chain when automation.txt is present", d1)
    t.eq(d1.get("marked"), 20, "euid=0 catches marked ancestor when automation.txt is present", d1)

    with open(auto_copy, "wb") as f:
        f.write(b"\xff\xfe\xfd")
    res_corrupt = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", probe],
                                 env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=30)
    t.eq(res_corrupt.returncode, 0, "python3 -I -B runs when automation.txt has corrupt UTF-8", res_corrupt.stderr)
    d_bad = json.loads(res_corrupt.stdout.strip() or "{}")
    t.eq(d_bad.get("prefixes"), [], "corrupt UTF-8 automation.txt returns empty prefixes", d_bad)
    t.eq(d_bad.get("clean"), -1, "corrupt UTF-8 automation.txt fails closed (-1) even on clean chain", d_bad)

    os.remove(auto_copy)
    res2 = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", probe],
                          env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=30)
    t.eq(res2.returncode, 0, "python3 -I -B runs when automation.txt is missing", res2.stderr)
    d2 = json.loads(res2.stdout.strip() or "{}")
    t.eq(d2.get("prefixes"), [], "missing automation.txt returns empty prefixes", d2)
    t.eq(d2.get("clean"), -1, "missing automation.txt fails closed (-1) even on clean chain", d2)


try:
    for fn in (s_slots, s_depth, s_isolated_helper):
        t.section(fn, fn.__name__ + " ran to the end")
finally:
    import shutil
    if W.startswith(tempfile.gettempdir() + "/nfua-restore-limits-"):
        shutil.rmtree(W, ignore_errors=True)
sys.exit(t.finish())
