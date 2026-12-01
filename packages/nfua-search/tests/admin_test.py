#!/usr/bin/env python3
"""Run as administrator through polkit (Wave B2 X1): launch.run_as_admin starts the program with
pkexec (the display environment passed on through /usr/bin/env), never `sudo -n` (which fails without
a word on a normal install with password sudo); a Claude session never reaches pkexec; no pkexec, a
dismissed / refused prompt (pkexec 126) and no polkit agent (127) each give a clear message; the
program's own exit code gives none.

Only a STAND-IN pkexec runs (a script in a throwaway folder that records its arguments and exits with
the code the test asks for); PATH holds that folder first, so the real pkexec / polkit is never
reached. No display (QCoreApplication: the exit is seen by the same pidfd notifier the flyout uses).

    python3 tests/admin_test.py        (tests/all.sh install, through nfua_noscreen)
"""
import os
import shutil
import sys
import tempfile
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
W = os.path.dirname(TESTS)
sys.path.insert(0, TESTS)
sys.path.insert(0, W)
from harness import Check   # noqa: E402

check = Check()
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:       # this process stands in for the user's flyout
    del os.environ[k]
os.environ.pop("NFUA_SEARCH_DRYRUN", None)
TMP = tempfile.mkdtemp(prefix="nfua-search-admin.")
BIN = os.path.join(TMP, "bin")
os.makedirs(BIN)
LOG = os.path.join(TMP, "pkexec.log")
STAND_IN = os.path.join(BIN, "pkexec")
with open(STAND_IN, "w") as f:
    f.write('#!/bin/sh\nprintf "%%s\\n" "$@" > "%s"\nexit "$(cat "%s/rc" 2>/dev/null || echo 0)"\n' % (LOG, TMP))
os.chmod(STAND_IN, 0o755)
os.environ["PATH"] = BIN + ":/usr/bin:/bin"
os.environ["NFUA_SEARCH_PKEXEC"] = STAND_IN
os.environ["DISPLAY"] = ":123"
os.environ["XAUTHORITY"] = os.path.join(TMP, "xauth")

import launch   # noqa: E402
from PyQt6.QtCore import QCoreApplication   # noqa: E402

launch._in_service = False            # never wrapped in systemd-run here (no real user manager)
app = QCoreApplication(sys.argv[:1])
ITEM = {"type": "app", "name": "Stand-in Tool", "argv": ["/bin/true", "--probe"]}


def attempt(rc, item=ITEM, secs=5):
    """Run as administrator with the stand-in exiting RC; (started, [messages], logged argv or None)."""
    for f in (LOG, os.path.join(TMP, "rc")):
        if os.path.exists(f):
            os.unlink(f)
    with open(os.path.join(TMP, "rc"), "w") as f:
        f.write(str(rc))
    msgs = []
    ok = launch.run_as_admin(dict(item), on_fail=msgs.append)
    end = time.monotonic() + secs
    while ok and time.monotonic() < end and not (os.path.exists(LOG) and not launch._children):
        app.processEvents()
        time.sleep(0.02)
    app.processEvents()
    logged = open(LOG).read().splitlines() if os.path.exists(LOG) else None
    return ok, msgs, logged


check.section("the command")
src = open(os.path.join(W, "launch.py")).read()
check('"sudo"' not in src and "'sudo'" not in src, "launch.py has no sudo call left")
check(launch.pkexec_path() == STAND_IN, "the stand-in pkexec is the one used", launch.pkexec_path())
ok, msgs, logged = attempt(0)
check(ok and not msgs, "started; no message", (ok, msgs))
check(logged is not None and logged[:2] == ["--disable-internal-agent", "/usr/bin/env"],
      "pkexec --disable-internal-agent /usr/bin/env ... (the graphical agent asks; no hidden text prompt)", logged)
check(logged is not None and "DISPLAY=:123" in logged and "XAUTHORITY=%s" % os.environ["XAUTHORITY"] in logged,
      "the display and its authority go along (pkexec clears the environment)", logged)
check(logged is not None and logged[-2:] == ["/bin/true", "--probe"], "the program and its arguments last", logged)
term = launch.admin_argv(dict(ITEM, terminal=True))
check(term[0] == STAND_IN and "--disable-internal-agent" not in term,
      "a terminal program: pkexec may use its text prompt in the terminal", term)

check.section("polkit says no")
ok, msgs, logged = attempt(126)
check(logged is not None and len(msgs) == 1 and "Stand-in Tool was not started as administrator" in msgs[0]
      and "dismissed" in msgs[0], "prompt dismissed / refused (126): a clear message", msgs)
ok, msgs, logged = attempt(127)
check(len(msgs) == 1 and "polkit authentication agent" in msgs[0], "no polkit agent (127): a clear message", msgs)
ok, msgs, logged = attempt(1)
check(logged is not None and not msgs, "the program's own exit code (1): no message", msgs)

check.section("refused here, pkexec never reached")
for var in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_TOKEN"):
    os.environ[var] = "1"
    ok, msgs, logged = attempt(0)
    check(not ok and logged is None and len(msgs) == 1 and "automation session" in msgs[0],
          "agent session (%s): nothing started, the stand-in never ran, a message" % var, (ok, msgs, logged))
    del os.environ[var]
fake_proc = os.path.join(TMP, "proc")
for pid, ppid, env_b in ((100, 1, b"ANTIGRAVITY_AGENT=1\0PATH=/usr/bin\0"),
                         (200, 100, b"DISPLAY=:0\0")):
    d = os.path.join(fake_proc, str(pid))
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "environ"), "wb").write(env_b)
    open(os.path.join(d, "stat"), "wb").write(b"%d (bash) S %d 1 1 0\n" % (pid, ppid))
why_walk = launch.admin_problem(proc=fake_proc, pid=200)
check("ancestor pid 100" in why_walk, "parent-process walk catches ANTIGRAVITY_* ancestor", why_walk)
os.environ.pop("NFUA_SEARCH_PKEXEC")
empty = os.path.join(TMP, "empty")
os.makedirs(empty)
os.environ["PATH"] = empty
try:
    ok, msgs, logged = attempt(0)
finally:
    os.environ["PATH"] = BIN + ":/usr/bin:/bin"
check(not ok and logged is None and len(msgs) == 1 and "not installed" in msgs[0], "no pkexec: a clear message",
      (ok, msgs))
ok, msgs, logged = attempt(0, item={"type": "app", "name": "x", "argv": []})
check(not ok and logged is None, "no command: nothing started")

check.section("M-126: non-root desktop UID-0 ancestor boundary")
import builtins  # noqa: E402
import types     # noqa: E402

desktop_proc = os.path.join(TMP, "proc-m126")
for pid, ppid, comm, env_b in (
    (300, 1, "lightdm", b"HOME=/\0"),
    (301, 300, "xfce4-session", b"DISPLAY=:0\0"),
    (302, 301, "nfua-search", b"DISPLAY=:0\0"),
    (311, 301, "claude-shell", b"CLAUDECODE=1\0DISPLAY=:0\0"),
    (312, 311, "nfua-search", b"DISPLAY=:0\0"),
    (320, 301, "locked-same-uid", b"DISPLAY=:0\0"),
    (321, 320, "nfua-search", b"DISPLAY=:0\0"),
    (322, 1, "locked-same-uid-root", b"DISPLAY=:0\0"),
    (323, 322, "nfua-search", b"DISPLAY=:0\0"),
):
    d = os.path.join(desktop_proc, str(pid))
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "environ"), "wb").write(env_b)
    open(os.path.join(d, "stat"), "wb").write(b"%d (%s) S %d 1 1 0\n" % (pid, comm.encode(), ppid))

lightdm_env = os.path.join(desktop_proc, "300", "environ")
sameuid_env = os.path.join(desktop_proc, "320", "environ")
sameuid_root_env = os.path.join(desktop_proc, "322", "environ")
os.chmod(lightdm_env, 0o000)
os.chmod(sameuid_env, 0o000)
os.chmod(sameuid_root_env, 0o000)
uid_map = {
    os.path.realpath(os.path.join(desktop_proc, "300")): 0,
    os.path.realpath(os.path.join(desktop_proc, "301")): 1000,
    os.path.realpath(os.path.join(desktop_proc, "302")): 1000,
    os.path.realpath(os.path.join(desktop_proc, "311")): 1000,
    os.path.realpath(os.path.join(desktop_proc, "312")): 1000,
    os.path.realpath(os.path.join(desktop_proc, "320")): 1000,
    os.path.realpath(os.path.join(desktop_proc, "321")): 1000,
    os.path.realpath(os.path.join(desktop_proc, "322")): 1000,
    os.path.realpath(os.path.join(desktop_proc, "323")): 1000,
}
locked_real = {os.path.realpath(lightdm_env), os.path.realpath(sameuid_env), os.path.realpath(sameuid_root_env)}
orig_geteuid = os.geteuid
orig_stat = os.stat
orig_open = builtins.open
orig_admin_problem = launch.admin_problem


def _fake_stat(path, *a, **kw):
    real = os.path.realpath(path)
    if real in uid_map:
        return types.SimpleNamespace(st_uid=uid_map[real])
    return orig_stat(path, *a, **kw)


def _fake_open(path, *a, **kw):
    # Ensure chmod 000 still hits PermissionError if tests ever run as euid 0
    if isinstance(path, (str, bytes, os.PathLike)) and os.path.realpath(path) in locked_real and orig_geteuid() == 0:
        raise PermissionError(13, "Permission denied", path)
    return orig_open(path, *a, **kw)


try:
    os.geteuid = lambda: 1000
    os.stat = _fake_stat
    builtins.open = _fake_open

    why_clean = orig_admin_problem(proc=desktop_proc, pid=302)
    check(why_clean == "",
          "non-root desktop (app(1000) -> xfce4-session(1000) -> lightdm(0, chmod 000)): admin_problem allows",
          why_clean)

    launch.admin_problem = lambda environ=None: orig_admin_problem(environ=environ, proc=desktop_proc, pid=302)
    ok, msgs, logged = attempt(0)
    check(ok and not msgs and logged is not None and logged[-2:] == ["/bin/true", "--probe"],
          "non-root desktop: run_as_admin reaches stand-in pkexec", (ok, msgs, logged))

    open_ok = launch.open_item(dict(ITEM))
    end = time.monotonic() + 5
    while open_ok and time.monotonic() < end and launch._children:
        app.processEvents()
        time.sleep(0.02)
    app.processEvents()
    check(open_ok and not launch._children, "non-root desktop: open_item launch is allowed", open_ok)

    why_agent = orig_admin_problem(proc=desktop_proc, pid=312)
    check("ancestor pid 311" in why_agent,
          "same-UID agent ancestor before lightdm is still blocked", why_agent)

    launch.admin_problem = lambda environ=None: orig_admin_problem(environ=environ, proc=desktop_proc, pid=312)
    ok, msgs, logged = attempt(0)
    check(not ok and logged is None and len(msgs) == 1 and "ancestor pid 311" in msgs[0],
          "same-UID agent ancestor: run_as_admin is blocked and never reaches pkexec", (ok, msgs, logged))

    why_same_walk = orig_admin_problem(proc=desktop_proc, pid=321)
    check(why_same_walk == "",
          "same-UID chmod 000 environ with ppid>1 keeps walking up cleanly", why_same_walk)

    why_same_perm = orig_admin_problem(proc=desktop_proc, pid=323)
    check("ancestor pid -1" in why_same_perm,
          "same-UID chmod 000 environ with ppid<=1 fails closed (-1)", why_same_perm)
finally:
    launch.admin_problem = orig_admin_problem
    builtins.open = orig_open
    os.stat = orig_stat
    os.geteuid = orig_geteuid
    os.chmod(lightdm_env, 0o600)
    os.chmod(sameuid_env, 0o600)
    os.chmod(sameuid_root_env, 0o600)

shutil.rmtree(TMP)
import libpath  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.qt_exit(check.done(), app=app)
