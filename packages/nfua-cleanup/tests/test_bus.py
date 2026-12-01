"""The root helper over D-Bus (private dbus-daemon, stand-in polkit, stand-in commands, fake root) and the
clients on top of it (client.py, the command line): names, polkit, refusals before polkit (unknown or user
category, paths, foreign option keys, bad journal choice, Claude caller), not authorized / dismissed,
cleaning apt / journal / kernels, the log, idle exit."""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
sys.path.insert(1, os.path.join(REPO, "service"))
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402
from nfua_common import dbus as ndbus              # noqa: E402

import busfix                                      # noqa: E402
import fixture                                     # noqa: E402
import cleanup_helper as ch                        # noqa: E402
from nfua_cleanup import client                    # noqa: E402

t = Checks("bus")
W = tempfile.mkdtemp(prefix="nfua-cleanup-bus-")
fx = fixture.build(W)
R = fx.root
bus = busfix.start(fx)
c = client.Client(bus.address)


def err(fn, *a):
    try:
        fn(*a)
        return None
    except client.ServiceError as e:
        return e


def s_names():
    t.eq(ch.BUS_NAME, ndbus.bus_name("Cleanup"), "bus name from nfua_common.dbus")
    t.eq(ch.OBJ, ndbus.object_path("Cleanup"), "object path from nfua_common.dbus")
    t.eq(ch.ACTION, ndbus.polkit_action("Cleanup", "clean"), "polkit action from nfua_common.dbus")
    pol = open(os.path.join(REPO, "system/io.github.nfuaos.cleanup.policy")).read()
    t.ok('id="%s"' % ch.ACTION in pol and "auth_admin_keep" in pol, "the policy file names the action")
    for f in ("io.github.nfuaos.Cleanup1.service", "io.github.nfuaos.Cleanup1.conf"):
        t.ok(ch.BUS_NAME in open(os.path.join(REPO, "system", f)).read(), "%s names the bus" % f)
    t.ok(client.installed(bus.address), "the client finds the helper")
    t.eq(c.version()["version"], ch.VERSION, "GetInfo")
    t.eq(bus.polkit_calls(), [], "GetInfo asks polkit nothing")


def s_authorize():
    t.eq(c.authorize(), True, "Authorize: yes")
    k = bus.polkit_calls()[-1]
    t.ok(k["action"] == ch.ACTION and k["interactive"], "with the password prompt (interactive)", k)
    bus.polkit(clean="no")
    t.eq(c.authorize(), False, "Authorize: no")
    bus.polkit(clean="dismissed")
    e = err(c.authorize)
    t.eq(e and e.kind, "Dismissed", "Authorize: prompt closed")
    bus.polkit(clean="yes")


def s_refusals():
    log_file = os.path.join(R, "var/lib/nfua-cleanup/changes.log")
    before_log = open(log_file, encoding="utf-8").read() if os.path.exists(log_file) else ""
    n = len(bus.polkit_calls())
    for cat, opts, what in (("thumbnails", {}, "a user category"), ("../../etc", {}, "a path as category"),
                            ("/var/crash", {}, "a folder as category"), ("apt", {"path": "/etc"}, "a path option"),
                            ("crash-system", {"roots": ["/"]}, "roots option"),
                            ("journal", {"vacuum_size": "1K"}, "a journal size not offered"),
                            ("journal", {"vacuum_size": "100M --rotate"}, "an injected journal argument"),
                            ("kernels", {"versions": "6.8.0-40"}, "versions not a list"),
                            ("kernels", {"packages": ["bash"]}, "a package name")):
        e = err(c.clean, cat, opts)
        t.eq(e and e.kind, "Invalid", "refused: " + what)
    e_big_cat = err(c.clean, "x" * 2000, {})
    t.ok(e_big_cat and e_big_cat.kind == "Invalid" and len(e_big_cat.message) < 120,
         "oversized category is refused and truncated", e_big_cat and len(e_big_cat.message))
    e_big_opt = err(c.clean, "apt", {"k" * 2000: 1})
    t.ok(e_big_opt and e_big_opt.kind == "Invalid" and len(e_big_opt.message) < 120,
         "oversized option key is refused and truncated", e_big_opt and len(e_big_opt.message))
    e_big_j = err(c.clean, "journal", {"vacuum_size": "z" * 2000})
    t.ok(e_big_j and e_big_j.kind == "Invalid" and len(e_big_j.message) < 120,
         "oversized journal choice is refused and truncated", e_big_j and len(e_big_j.message))
    t.eq(len(bus.polkit_calls()), n, "no password prompt for a refused request")
    # the helper's own words reach the user (not "True", not the GDBus prefix)
    e = err(c.clean, "journal", {"vacuum_size": "1K"})
    t.ok(e and "not offered" in e.message and "1K" in e.message and "GDBus" not in e.message
         and e.message != "True", "the helper's error text reaches the client", e and e.message)
    t.eq(e and e.words(), e and client.WORDS["Invalid"] % e.message, "and its words for the window")
    from nfua_cleanup import clean as clean_mod
    res = clean_mod.run(None, ["journal"], options={"journal": {"vacuum_size": "1K"}}, helper=c,
                        env={k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")})
    probs = res[0]["problems"] if res else []
    t.ok(len(probs) == 1 and "not offered" in probs[0] and "True" not in probs[0] and "GDBus" not in probs[0],
         "the window's clean step shows the helper's text as the problem", probs)
    t.eq(client.remote_text("GDBus.Error:io.github.nfuaos.Cleanup1.Error.Invalid: bad thing"), "bad thing",
         "remote_text strips the GDBus prefix")
    t.eq(client.remote_text("plain words"), "plain words", "remote_text leaves other text alone")
    code = ("import sys; sys.path.insert(0, %r); from nfua_cleanup import client\n"
            "try:\n client.Client(%r).clean('apt'); print('DONE')\n"
            "except client.ServiceError as e: print(e.kind)\n") % (REPO, bus.address)
    out = subprocess.run([sys.executable, "-c", code], env=dict(fx.env(), CLAUDE_TEST_MARK="1"),
                         capture_output=True, text=True, timeout=30)
    t.eq(out.stdout.strip(), "AutomationSession", "a caller with CLAUDE* is refused", out.stderr[-300:])
    t.eq(len(bus.polkit_calls()), n, "polkit was not even asked")
    bus.polkit(clean="no")
    e = err(c.clean, "apt")
    t.eq(e and e.kind, "NotAuthorized", "polkit says no")
    bus.polkit(clean="dismissed")
    e = err(c.clean, "coredumps")
    t.eq(e and e.kind, "Dismissed", "the prompt closed")
    bus.polkit(clean="yes")
    t.ok(os.path.exists(R + "/var/cache/apt/archives/pkg_1.0_amd64.deb") and
         os.path.exists(R + "/var/lib/systemd/coredump/core.app.1000.zst"), "nothing cleaned by the refusals")
    after_log = open(log_file, encoding="utf-8").read() if os.path.exists(log_file) else ""
    t.eq(after_log, before_log,
         "pre-auth and unauthenticated refusals do not write to changes.log")


def s_clean():
    r = c.clean("apt")
    t.ok(r["freed"] > 0 and not os.path.exists(R + "/var/cache/apt/archives/pkg_1.0_amd64.deb"), "apt cleaned", r)
    r = c.clean("journal", {"vacuum_time": "1month"})
    t.ok(r["detail"] == "journalctl --vacuum-time=1month" and len(os.listdir(R + "/var/log/journal/abc")) == 3,
         "journal vacuumed by age", r)
    r = c.clean("kernels", {"versions": ["6.8.0-50", "6.8.0-45", "6.8.0-40"]})
    t.ok(r["files"] == 4 and any("running" in s for s in r["skipped"]), "kernels: 6.8.0-40 purged, running refused", r)
    t.ok(any(s.startswith("6.8.0-45: ") and "way back" in s for s in r["skipped"]),
         "the root helper refuses the newest fallback kernel too (H-36)", r)
    r = c.clean("coredumps")
    t.ok(r["files"] == 1, "coredumps", r)
    log = open(os.path.join(R, "var/lib/nfua-cleanup/changes.log")).read()
    t.ok("Clean" in log and "freed " in log and "refused (automation session" not in log and "invalid:" not in log,
         "changes.log records authenticated cleans only (no pre-auth refusals)")
    # the command line through the helper
    env = dict(fx.env(), NFUA_CLEANUP_BUS_ADDRESS=bus.address)
    p = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--clean", "crash-system", "--yes"], env=env,
                       capture_output=True, text=True, timeout=60)
    t.ok(p.returncode == 0 and not os.path.exists(R + "/var/crash/_usr_sbin_svc.0.crash"),
         "--clean crash-system goes through the helper", (p.stdout[-300:], p.stderr[-300:]))
    t.eq(fx.decoys_intact(), [], "every decoy is still there")


def s_idle():
    w2 = fixture.build(tempfile.mkdtemp(prefix="nfua-cleanup-idle-"))
    b2 = busfix.start(w2, idle=1)
    try:
        b2.svc.wait(8)
    except subprocess.TimeoutExpired:
        pass
    t.ok(b2.svc.poll() is not None, "the helper leaves when idle")
    b2.stop()


try:
    for fn in (s_names, s_authorize, s_refusals, s_clean, s_idle):
        t.section(fn, fn.__name__ + " ran to the end")
finally:
    bus.stop()
sys.exit(t.finish())
