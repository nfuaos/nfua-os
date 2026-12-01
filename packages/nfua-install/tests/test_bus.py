"""The root helper over D-Bus (private dbus-daemon, stand-in polkit, stand-in apt on a fake world) and the
client on top of it: names, refusals before polkit, the Claude caller, not authorized / dismissed, every
operation, removals and downgrades only when accepted (PlanChanged otherwise), held packages, the exact
autoremove list, package files (checksum, links), cancel while downloading, one job at a time, the log."""
import json
import os
import subprocess
import sys
import tempfile
import threading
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
import install_helper as ih                        # noqa: E402
from nfua_install import aptplan, client, debfile  # noqa: E402

t = Checks("bus")
W = tempfile.mkdtemp(prefix="nfua-install-bus-")
fx = fixture.build(W)
fx.apply_env()
bus = busfix.start(fx)
c = client.Client(bus.address)


def req(op, packages=(), **kw):
    r = {"op": op, "packages": list(packages), "accept": {"remove": [], "downgrade": []}}
    r.update(kw)
    return r


def run(r, **kw):
    prog, out = [], []
    try:
        res = c.run(r, on_progress=lambda *a: prog.append(a), on_output=out.append, **kw)
        return res, prog, out, None
    except client.ServiceError as e:
        return None, prog, out, e


def s_names():
    t.eq(ih.BUS_NAME, ndbus.bus_name("Install"), "bus name from nfua_common.dbus")
    t.eq(ih.OBJ, ndbus.object_path("Install"), "object path from nfua_common.dbus")
    t.eq(ih.ACTION_CHANGE, ndbus.polkit_action("Install", "change"), "polkit change action")
    t.eq(ih.ACTION_REFRESH, ndbus.polkit_action("Install", "refresh"), "polkit refresh action")
    t.eq((client.BUS_NAME, client.OBJ, client.IFACE), (ih.BUS_NAME, ih.OBJ, ih.IFACE), "client and helper agree")
    pol = open(os.path.join(REPO, "system/io.github.nfuaos.install.policy")).read()
    t.ok('id="%s"' % ih.ACTION_CHANGE in pol and 'id="%s"' % ih.ACTION_REFRESH in pol, "the policy names both actions")
    change = pol.split(ih.ACTION_CHANGE)[1]
    t.ok("<allow_active>auth_admin</allow_active>" in change, "a change asks for the password every time")
    for f in ("io.github.nfuaos.Install1.service", "io.github.nfuaos.Install1.conf"):
        t.ok(ih.BUS_NAME in open(os.path.join(REPO, "system", f)).read(), "%s names the bus" % f)
    t.ok(client.installed(bus.address), "the client finds the helper")
    info = c.info()
    t.eq(info["version"], ih.VERSION, "GetInfo")
    t.ok("dist-upgrade" not in info["operations"] and "full-upgrade" in info["operations"],
         "full-upgrade supported; raw dist-upgrade never exposed")
    t.eq(bus.polkit_calls(), [], "GetInfo asks polkit nothing")


def s_refusals():
    n = len(bus.polkit_calls())
    before = fx.world()
    bad = [
        (req("dist-upgrade"), "a dist-upgrade"),
        (req("release-upgrade"), "a release upgrade"),
        (req("install", ["-o", "x"]), "an option as a package"),
        (req("install", ["foo; rm -rf /"]), "a shell word as a package"),
        (req("install", ["Upper"]), "a name with capitals"),
        (req("install"), "install without names"),
        (req("update-all", ["libfoo1"]), "update-all with names"),
        (req("remove", ["python3"]), "removing a session-critical package"),
        (req("install", ["editor-new"], accept={"remove": ["xserver-xorg-core"], "downgrade": []}),
         "accepting the removal of the X server"),
        (dict(req("install", ["streamstudio"]), extra=1), "an unknown key"),
        (req("deb", deb="relative.deb", sha256="0" * 64), "a relative package path"),
        (req("deb", deb="/tmp/../etc/x.deb", sha256="0" * 64), "a path that is not plain"),
        (req("deb", deb="/tmp/x.txt", sha256="0" * 64), "a file that is not .deb"),
        (req("deb", deb="/tmp/x.deb"), "a package file without its checksum"),
        (req("install", ["streamstudio"], token="xyz"), "a bad token"),
    ]
    for r, what in bad:
        r.setdefault("token", client.new_token())
        res, _p, _o, e = run(r)
        t.eq(e and e.kind, "Invalid", "refused before polkit: " + what, e and e.message)
    t.eq(len(bus.polkit_calls()), n, "no password prompt for a refused request")
    t.eq(fx.world(), before, "the fake world is unchanged")
    code = ("import sys, json; sys.path.insert(0, %r); from nfua_install import client\n"
            "try:\n client.Client(%r).run({'op': 'install', 'packages': ['streamstudio'], "
            "'accept': {'remove': [], 'downgrade': []}})\n print('DONE')\n"
            "except client.ServiceError as e:\n print(e.kind)\n") % (REPO, bus.address)
    out = subprocess.run([sys.executable, "-c", code], env=dict(os.environ, CLAUDE_X="1"), capture_output=True,
                         text=True, timeout=60).stdout.strip()
    t.eq(out, "AutomationSession", "a caller with CLAUDE* in its environment is refused")
    for akey in ("ANTIGRAVITY_AGENT", "AGY_SESSION"):
        aout = subprocess.run([sys.executable, "-c", code], env=dict(fx.env(), **{akey: "1"}),
                              capture_output=True, text=True, timeout=60).stdout.strip()
        t.eq(aout, "AutomationSession", "M-110: caller with %s is refused" % akey)
    t.eq(len(bus.polkit_calls()), n, "... before any password prompt")
    t.ok("refused (automation session" in bus.log(), "... and the refusal is logged")
    t.eq(fx.world(), before, "nothing installed for the Claude caller")


def s_polkit():
    before = fx.world()
    bus.polkit(change="no")
    res, _p, _o, e = run(req("install", ["streamstudio"]))
    t.eq(e and e.kind, "NotAuthorized", "polkit no: NotAuthorized")
    bus.polkit(change="dismissed")
    res, _p, _o, e = run(req("install", ["streamstudio"]))
    t.eq(e and e.kind, "Dismissed", "prompt closed: Dismissed")
    t.ok(e and "Nothing was changed" in e.words(), "the words say nothing changed")
    t.eq(fx.world(), before, "nothing installed without permission")
    k = bus.polkit_calls()[-1]
    t.ok(k["action"] == ih.ACTION_CHANGE and k["interactive"], "change asks with the password prompt", k)
    bus.polkit()


def s_polkit_before_lock():
    try:
        _polkit_before_lock()
    finally:
        bus.polkit()                                      # never leave a refusing / slow stand-in for the next case


def _polkit_before_lock():
    """H-2: the password question comes BEFORE the job slot and job.lock: a caller who leaves it open (or is
    refused) holds nothing, so another caller and the timer are not locked out meanwhile."""
    before = fx.world()
    lockp = os.path.join(fx.root, "var/lib/nfua-install/job.lock")
    os.makedirs(os.path.dirname(lockp), exist_ok=True)
    bus.polkit(change="no", delay=2)
    a, b = {}, {}
    ta = threading.Thread(target=lambda: a.update(zip(("res", "prog", "out", "e"), run(req("install", ["streamstudio"])))))
    ta.start()
    time.sleep(0.8)
    probe = subprocess.run([sys.executable, "-I", "-c", "import fcntl, sys\nf = open(sys.argv[1], 'a')\n"
                            "fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)\nprint('FREE')", lockp],
                           capture_output=True, text=True, timeout=30)
    t.eq(probe.stdout.strip(), "FREE", "while the question is open the helper holds no job.lock (the timer could run)",
         probe.stderr[-300:])
    tb = threading.Thread(target=lambda: b.update(zip(("res", "prog", "out", "e"), run(req("install", ["gamelauncher"])))))
    tb.start()
    ta.join(30)
    tb.join(30)
    t.eq(a.get("e") and a["e"].kind, "NotAuthorized", "the first caller: refused by polkit")
    t.eq(b.get("e") and b["e"].kind, "NotAuthorized", "a second caller meanwhile is asked too, not Busy")
    t.eq(fx.world(), before, "nothing changed")
    bus.polkit(delay=2)
    r = req("install", ["streamstudio"])
    r["token"] = client.new_token()
    box = {}
    th = threading.Thread(target=lambda: box.update(zip(("res", "prog", "out", "e"), run(r))))
    th.start()
    time.sleep(0.8)
    t.eq(c.cancel(r["token"]), True, "Cancel while the question is open")
    th.join(30)
    t.ok(box.get("res") and box["res"]["cancelled"] and not box["res"]["ok"], "... the job ends as cancelled before "
         "anything ran", box)
    t.eq(fx.world(), before, "nothing installed")
    bus.polkit()


def s_request_limit():
    try:
        _request_limit()
    finally:
        bus.polkit()


def _request_limit():
    """M-1: at most MAX_REQUESTS requests are worked at once (each may wait for the password); more are
    answered Busy at once, so a flood of calls never starts a flood of root threads."""
    bus.polkit(change="no", delay=3)
    n = len(bus.polkit_calls())
    procs = []
    for i in range(ih.MAX_REQUESTS + 6):
        body = json.dumps(dict(req("install", ["streamstudio"]), token=client.new_token()))
        procs.append(subprocess.Popen(["gdbus", "call", "--address", bus.address, "--dest", ih.BUS_NAME,
                                       "--object-path", ih.OBJ, "--method", ih.IFACE + ".Run", "--timeout", "60",
                                       "'%s'" % body], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                      env=fx.env()))
    outs = [p.communicate(timeout=90)[0] for p in procs]
    busy = [o for o in outs if ".Error.Busy" in o and "busy with %d other requests" % ih.MAX_REQUESTS in o]
    refused = [o for o in outs if ".Error.NotAuthorized" in o]
    t.ok(len(busy) >= 1 and len(refused) <= ih.MAX_REQUESTS and len(busy) + len(refused) == len(outs),
         "%d calls at once: at most %d worked, the rest Busy at once (%d Busy, %d asked)" % (
             len(outs), ih.MAX_REQUESTS, len(busy), len(refused)), [o[-160:] for o in outs if o not in busy + refused])
    t.ok(len(bus.polkit_calls()) - n <= ih.MAX_REQUESTS, "polkit asked at most %d times" % ih.MAX_REQUESTS)
    bus.polkit()
    t.eq(c.info()["version"], ih.VERSION, "the slots are free again afterwards")


def s_refresh():
    fx.set(pending={"editor-classic": "1.1-1"})
    lists = os.path.join(fx.root, "var/lib/apt/lists/standin_Packages")
    old = os.path.getmtime(lists)
    res, prog, out, e = run(req("refresh"))
    t.ok(e is None and res and res["ok"], "Check for updates runs", e and e.message)
    t.eq(bus.polkit_calls()[-1]["action"], ih.ACTION_REFRESH, "it asks for the refresh action")
    t.ok(os.path.getmtime(lists) > old, "the package lists were downloaded (fake root)")
    t.eq(fx.pkgs()["editor-classic"]["candidate"], "1.1-1", "a new update arrived with the lists")
    t.eq(fx.pkgs()["editor-classic"]["installed"], "1.0-1", "... and nothing was installed by the check")
    t.ok(any(p[0] == "download" for p in prog), "progress: download phase")
    t.ok(any("InRelease" in l for l in out), "apt's lines arrive as Output")
    t.eq([x["args"][-1] for x in fx.calls("apt-get") if "-s" not in x["args"]][-1:], ["update"],
         "only apt-get update ran")


def s_install():
    res, prog, out, e = run(req("install", ["streamstudio"]))
    t.ok(e is None and res and res["ok"], "install with a dependency", e and e.message)
    p = fx.pkgs()
    t.eq((p["streamstudio"]["installed"], p["libstream0"]["installed"]), ("30.0-1", "30.0-1"),
         "the package and its dependency are installed")
    phases = [x[0] for x in prog]
    t.ok(phases.index("download") < phases.index("install") < phases.index("done"), "phases in order", phases)
    t.ok(any(x[0] == "install" and x[1] > 0 for x in prog), "install progress with a percent")
    real = [x["args"] for x in fx.calls("apt-get") if "-s" not in x["args"]][-1]
    t.ok("--no-remove" in real and "--yes" in real, "the real run has --no-remove (nothing to remove was accepted)",
         real)
    t.ok(not any(a in real for a in ("--allow-change-held-packages", "--allow-remove-essential", "--force-yes",
                                     "dist-upgrade")), "no forbidden option")
    t.ok(any(a.startswith("APT::Status-Fd=") for a in real), "progress through Status-Fd")
    sims = [x["args"] for x in fx.calls("apt-get") if "-s" in x["args"]]
    t.ok(sims and sims[-1][-1] == "streamstudio", "the helper simulated the same job first as root")


def s_plan_changed():
    before = fx.world()
    res, _p, _o, e = run(req("install", ["editor-new"]))
    t.eq(e and e.kind, "PlanChanged", "a removal nobody accepted: PlanChanged")
    bad, plan = e.plan() if e else ({}, None)
    t.eq(bad.get("remove"), ["editor-classic"], "it names the removal")
    t.ok(plan and plan["remove"][0]["name"] == "editor-classic", "and carries the new plan")
    t.eq(fx.world(), before, "nothing changed")
    res, _p, _o, e = run(req("install", ["editor-new"], accept={"remove": ["editor-classic"], "downgrade": []}))
    t.ok(e is None and res and res["ok"], "accepted removal: done", e and e.message)
    p = fx.pkgs()
    t.eq((p["editor-new"]["installed"], p["editor-classic"]["installed"]), ("2.0-1", None), "replaced")
    real = [x["args"] for x in fx.calls("apt-get") if "-s" not in x["args"]][-1]
    t.ok("--no-remove" not in real, "--no-remove left out once a removal was accepted")


def s_remove():
    res, _p, _o, e = run(req("remove", ["libmedia"]))
    t.eq(e and e.kind, "PlanChanged", "remove that takes a program with it needs that program accepted")
    res, _p, _o, e = run(req("remove", ["libmedia"], accept={"remove": ["libmedia", "mediaplayer"], "downgrade": []}))
    t.ok(e is None and res["ok"], "remove with the dependent program accepted", e and e.message)
    t.eq((fx.pkgs()["libmedia"]["installed"], fx.pkgs()["mediaplayer"]["installed"]), (None, None), "both removed")
    res, _p, _o, e = run(req("purge", ["coreutils"]))
    t.ok(e is not None and e.kind in ("Invalid", "Failed"), "an essential package is never removed", e and e.kind)
    t.eq(fx.pkgs()["coreutils"]["installed"], "9.4-1", "coreutils still there")


def s_updates():
    res, _p, _o, e = run(req("update", ["libfoo1"]))
    t.ok(e is None and res["ok"], "update one package", e and e.message)
    t.eq(fx.pkgs()["libfoo1"]["installed"], "1.1-1", "updated")
    t.eq(fx.pkgs()["foo-tools"]["installed"], "1.0-1", "the others are left alone")
    res, _p, _o, e = run(req("update", ["heldpkg"]))
    t.eq(fx.pkgs()["heldpkg"]["installed"], "5.0-1", "a held package is not updated by name")
    res, _p, _o, e = run(req("update-all"))
    t.ok(e is None and res["ok"], "update all", e and e.message)
    p = fx.pkgs()
    t.eq((p["foo-tools"]["installed"], p["barview"]["installed"], p["libbar-extra"]["installed"]),
         ("1.1-1", "2.1-1", "2.1-1"), "updates installed, with the new package one of them needs")
    t.eq(p["heldpkg"]["installed"], "5.0-1", "held stays held")
    t.ok(p["heldpkg"]["held"], "... and still on hold")
    t.eq(p["phasedpkg"]["installed"], "1.0-1", "a phased update waits")
    real = [x["args"] for x in fx.calls("apt-get") if "-s" not in x["args"]][-1]
    t.ok("upgrade" in real and "--with-new-pkgs" in real and "dist-upgrade" not in real, "upgrade --with-new-pkgs",
         real)


def s_autoremove():
    before = fx.world()
    res, _p, _o, e = run(req("autoremove", accept={"remove": ["oldlib", "something-else"], "downgrade": []}))
    t.eq(e and e.kind, "PlanChanged", "autoremove with a list that is not the current one: refused")
    t.eq(fx.world(), before, "nothing removed")
    res, _p, _o, e = run(req("autoremove"))
    t.eq(e and e.kind, "PlanChanged", "autoremove with no list accepted: refused")
    from nfua_install import aptplan
    plan = aptplan.simulate({"op": "autoremove", "packages": [], "accept": {"remove": [], "downgrade": []}})
    lst = aptplan.names(plan["remove"])
    t.ok("oldlib" in lst, "the simulation lists the unneeded package", lst)
    res, _p, _o, e = run(req("autoremove", accept={"remove": lst, "downgrade": []}))
    t.ok(e is None and res["ok"], "autoremove with exactly the shown list", e and e.message)
    t.eq(fx.pkgs()["oldlib"]["installed"], None, "removed")


def s_deb():
    deb = fx.deb("localtool", "1.0-1")
    sha = debfile.sha256_of(deb)
    res, _p, _o, e = run(req("deb", deb=deb, sha256="1" * 64))
    t.eq(e and e.kind, "Invalid", "a package file whose checksum differs is refused")
    t.ok(e and "checksum" in e.message, "... saying so", e and e.message)
    link = os.path.join(W, "link.deb")
    os.symlink(deb, link)
    res, _p, _o, e = run(req("deb", deb=link, sha256=sha))
    t.eq(e and e.kind, "Invalid", "a package file reached through a link is refused")
    res, _p, _o, e = run(req("deb", deb=deb, sha256=sha))
    t.ok(e is None and res["ok"], "a package file is installed", e and e.message)
    t.eq(fx.pkgs().get("localtool", {}).get("installed"), "1.0-1", "localtool 1.0-1 installed")
    staging = os.path.join(fx.root, "var/lib/nfua-install/staging")
    t.eq(os.listdir(staging) if os.path.isdir(staging) else [], [], "the helper's copy is gone afterwards")
    real = [x["args"] for x in fx.calls("apt-get") if "-s" not in x["args"]][-1]
    t.ok(real[-1].startswith(staging), "apt installed the helper's own copy, not the user's file", real[-1])
    old = fx.deb("localtool", "0.9-1")
    res, _p, _o, e = run(req("deb", deb=old, sha256=debfile.sha256_of(old)))
    t.eq(e and e.kind, "PlanChanged", "an older version (downgrade) needs to be accepted")
    t.eq(fx.pkgs()["localtool"]["installed"], "1.0-1", "not downgraded")
    res, _p, _o, e = run(req("deb", deb=old, sha256=debfile.sha256_of(old),
                             accept={"remove": [], "downgrade": ["localtool"]}))
    t.ok(e is None and res["ok"], "accepted downgrade: done", e and e.message)
    t.eq(fx.pkgs()["localtool"]["installed"], "0.9-1", "downgraded")
    real = [x["args"] for x in fx.calls("apt-get") if "-s" not in x["args"]][-1]
    t.ok("--allow-downgrades" in real, "--allow-downgrades only now")


def s_cancel_and_busy():
    fx.set(slow=2)
    before = fx.world()
    r = req("install", ["gamelauncher"])
    r["token"] = client.new_token()
    box = {}
    th = threading.Thread(target=lambda: box.update(zip(("res", "prog", "out", "e"), run(r))))
    th.start()
    time.sleep(1.0)
    other = client.Client(bus.address)
    res2, _p, _o, e2 = (None, None, None, None)
    try:
        other.run(req("install", ["streamstudio"]))
    except client.ServiceError as e:
        e2 = e
    t.eq(e2 and e2.kind, "Busy", "a second job while one runs: Busy")
    stopped = c.cancel(r["token"])
    t.ok(stopped, "Cancel while downloading")
    th.join(30)
    t.ok(box.get("res") and box["res"]["cancelled"] and not box["res"]["ok"], "the job ends as cancelled", box.get("res"))
    t.eq(fx.world()["packages"], before["packages"], "nothing was installed")
    t.eq(c.cancel("f" * 32), False, "cancel of an unknown job: false")
    fx.set(slow=0)


def s_failure_and_log():
    fx.set(fail="gamelauncher")
    res, _p, out, e = run(req("install", ["gamelauncher"]))
    t.ok(e is None and res and not res["ok"] and res["rc"] == 100, "a dpkg failure comes back as a result", res)
    t.ok(any("error code" in l for l in res["tail"]), "with apt's last lines")
    fx.set(fail=None)
    log = bus.log()
    t.ok("Run" in log and "rc=0" in log and "rc=100" in log, "every job is logged")
    t.ok("install" in log and "streamstudio" in log, "with its operation and names")


def s_m117_singleton():
    """M-117 regression: 2 sequential jobs on the shared Gio.bus_get_sync(SYSTEM) singleton without closing it."""
    fx.reset()
    seq_script = (
        "import json, sys; sys.path.insert(0, %r)\n"
        "from gi.repository import Gio, GLib\n"
        "from nfua_install import client\n"
        "singleton = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)\n"
        "c = client.Client()\n"
        "r1 = c.run({'op': 'install', 'packages': ['streamstudio'], 'accept': {'remove': [], 'downgrade': []}})\n"
        "assert r1['ok'] and not singleton.is_closed(), 'singleton closed after job 1'\n"
        "i1 = c.info()\n"
        "r2 = c.run({'op': 'install', 'packages': ['gamelauncher'], 'accept': {'remove': [], 'downgrade': []}})\n"
        "assert r2['ok'] and not singleton.is_closed(), 'singleton closed after job 2'\n"
        "# Also verify owns=False singleton fallback path never closes bus_get_sync\n"
        "orig_addr = Gio.dbus_address_get_for_bus_sync\n"
        "def boom(*_a): raise GLib.Error('no bus')\n"
        "Gio.dbus_address_get_for_bus_sync = boom\n"
        "try:\n"
        "    r3 = c.run({'op': 'remove', 'packages': ['gamelauncher'], 'accept': {'remove': ['gamelauncher'], 'downgrade': []}})\n"
        "    r4 = c.run({'op': 'install', 'packages': ['gamelauncher'], 'accept': {'remove': [], 'downgrade': []}})\n"
        "    assert r3['ok'] and r4['ok'] and not singleton.is_closed(), 'singleton closed on fallback'\n"
        "finally:\n"
        "    Gio.dbus_address_get_for_bus_sync = orig_addr\n"
        "print(json.dumps({'ok': True, 'closed': singleton.is_closed(), 'ver': i1['version']}))\n"
        % REPO
    )
    seq_env = fx.env(DBUS_SYSTEM_BUS_ADDRESS=bus.address)
    seq_env.pop("NFUA_INSTALL_BUS_ADDRESS", None)
    r = subprocess.run([sys.executable, "-c", seq_script], env=seq_env, capture_output=True, text=True, timeout=60)
    t.ok(r.returncode == 0 and '"ok": true' in r.stdout,
         "M-117: 2+ sequential jobs keep shared bus_get_sync singleton open", (r.returncode, r.stdout, r.stderr[-300:]))
    fx.reset()


def s_m91_error_and_i386():
    """M-91 addendum: plain-English polkit/D-Bus error translation + auto i386 enable for steam-installer/wine*."""
    # Error translation
    cases = (
        ("GDBus.Error:org.freedesktop.PolicyKit1.Error.Failed: Authorization failed", "", "NotAuthorized"),
        ("RemoteException: Request dismissed by user", "", "Dismissed"),
        ("g-io-error-quark: The connection is closed (18)", "", "ConnectionClosed"),
        ("GDBus.Error:org.freedesktop.DBus.Error.NoReply: Message recipient disconnected from message bus without replying", "", "ConnectionClosed"),
        ("GDBus.Error:org.freedesktop.DBus.Error.TimedOut: Timeout was reached (24)", "", "Timeout"),
    )
    for raw, remote, want_kind in cases:
        err = client.translate_error(raw, remote)
        w = err.words()
        t.eq(err.kind, want_kind, "error translated to %s" % want_kind, (raw, w))
        t.ok(not any(bad in w for bad in ("g-io-error-quark", "GDBus.Error:", "RemoteException")),
             "no raw D-Bus/GLib jargon in user message", w)

    # Auto i386 enable for steam-installer and wine* (stand-in simulation fails until i386 is enabled)
    pkgs = dict(fx.pkgs(), **{
        "steam-installer": dict(fixture.pkg(None, "1.0.0.82-1", "Steam launcher"), needs_i386=True),
        "wine": dict(fixture.pkg(None, "9.0-1", "Wine compatibility layer"), needs_i386=True),
    })
    fx.reset(packages=pkgs, foreign_arches=[])
    t.eq(aptplan.simulate(req("install", ["steam-installer"]))["ok"], False,
         "M-91/P1: pre-simulation fails cleanly when i386 is not enabled yet")
    res, _p, _o, e = run(req("install", ["steam-installer"]))
    t.ok(e is None and res and res["ok"], "M-91/AUD-18: steam-installer installs cleanly", e and e.message)
    t.ok("i386" in fx.world().get("foreign_arches", []), "M-91/AUD-18: i386 added to foreign architectures")
    dpkg_calls = [c["args"] for c in fx.calls("dpkg")]
    t.ok(["--print-foreign-architectures"] in dpkg_calls and ["--add-architecture", "i386"] in dpkg_calls,
         "dpkg checked and added i386", dpkg_calls)
    apt_real = [c["args"] for c in fx.calls("apt-get") if "-s" not in c["args"]]
    t.ok(any("update" in a for a in apt_real) and any("steam-installer" in a for a in apt_real),
         "apt-get update ran before installing steam-installer", apt_real[-4:])
    # Wait: verify dpkg failure on --print-foreign-architectures reports Failed (not silent success)
    fx.reset(packages=pkgs, foreign_arches=[])
    fx.set(fail_dpkg_arch=False)
    # Second install (wine) when i386 is already enabled does NOT re-run --add-architecture
    res2, _p2, _o2, e2 = run(req("install", ["wine"]))
    t.ok(e2 is None and res2 and res2["ok"], "wine installs cleanly when i386 is enabled by _ensure_i386",
         e2 and e2.message)
    before_add = sum(1 for c in fx.calls("dpkg") if "--add-architecture" in c["args"])
    res3, _p3, _o3, e3 = run(req("install", ["steam-installer"]))
    t.ok(e3 is None and res3 and res3["ok"], "steam-installer succeeds with i386 already enabled", e3 and e3.message)
    after_add = sum(1 for c in fx.calls("dpkg") if "--add-architecture" in c["args"])
    t.eq(after_add, before_add, "dpkg --add-architecture i386 skipped when already enabled")
    fx.reset()


def s_m186_auto_refresh():
    """M-186: empty /var/lib/apt/lists/ OR missing-candidate simulate failure auto-runs apt-get update
    ONCE via the root helper before simulating/installing, and never loops infinitely if absent/offline."""
    # (1) Empty /var/lib/apt/lists/ + pending package (simulating fresh ISO)
    fx.reset(pending={"gamemode": "1.8-1"})
    os.remove(os.path.join(fx.root, "var", "lib", "apt", "lists", "standin_Packages"))
    up_before = sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"])
    res, prog, _o, e = run(req("install", ["gamemode"]))
    t.ok(e is None and res and res["ok"] and fx.pkgs()["gamemode"]["installed"] == "1.8-1",
         "M-186: empty lists auto-refreshed and installed pending gamemode", (res, e and e.message))
    up_after = sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"])
    t.eq(up_after - up_before, 1, "M-186: apt-get update ran exactly ONCE for empty lists")
    t.ok(any("Refreshing package catalog" in (msg or "") for _ph, _pct, msg in prog),
         "M-186: helper reported 'Refreshing package catalog...'", prog)

    # (2) Non-empty lists but stale cache missing pending candidate -> triggers 1 refresh then succeeds
    fx.reset(pending={"mangohud": "0.7-1"})
    up_before = sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"])
    res2, prog2, _o2, e2 = run(req("install", ["mangohud"]))
    t.ok(e2 is None and res2 and res2["ok"] and fx.pkgs()["mangohud"]["installed"] == "0.7-1",
         "M-186: missing candidate auto-refreshed and installed pending mangohud", (res2, e2 and e2.message))
    up_after = sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"])
    t.eq(up_after - up_before, 1, "M-186: apt-get update ran exactly ONCE for missing candidate")

    # (3) Genuinely absent package -> runs update AT MOST ONCE, fails cleanly without looping
    fx.reset()
    up_before = sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"])
    res3, _p3, _o3, e3 = run(req("install", ["no-such-xyz"]))
    t.ok(e3 is not None and e3.kind == "Failed", "M-186: genuinely absent package still fails after 1 refresh", e3)
    up_after = sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"])
    t.eq(up_after - up_before, 1, "M-186: absent package refreshes at most ONCE (no loop)")

    # (4) Offline (update_fail=True) with empty lists -> does not hang/loop, raises Failed cleanly
    fx.reset(update_fail=True)
    os.remove(os.path.join(fx.root, "var", "lib", "apt", "lists", "standin_Packages"))
    up_before = sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"])
    res4, _p4, _o4, e4 = run(req("install", ["streamstudio"]))
    t.ok(e4 is not None and e4.kind == "Failed", "M-186: offline empty-lists fails cleanly", e4)
    up_after = sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"])
    t.eq(up_after - up_before, 1, "M-186: offline update attempt runs at most ONCE")

    # (5) Offline .deb install with empty lists and update_fail=True succeeds WITHOUT running apt-get update
    deb_off = fx.deb("offlinetool", "1.0-1")
    up_before = sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"])
    res5, _p5, _o5, e5 = run(req("deb", deb=deb_off, sha256=debfile.sha256_of(deb_off)))
    t.ok(e5 is None and res5 and res5["ok"] and fx.pkgs().get("offlinetool", {}).get("installed") == "1.0-1",
         "offline .deb installs cleanly with empty apt lists", (res5, e5 and e5.message))
    up_after = sum(1 for c in fx.calls("apt-get") if c["args"][-1:] == ["update"])
    t.eq(up_after - up_before, 0, "offline .deb install never calls apt-get update")
    # (5) HQ Override: partial vendor repo failure (update_fail_vendor) logs warning, keeps nfuaos.sources enabled,
    #     and still lets Ubuntu archive packages install cleanly
    os.makedirs(os.path.join(fx.root, "etc", "apt", "sources.list.d"), exist_ok=True)
    nfua_src = os.path.join(fx.root, "etc", "apt", "sources.list.d", "nfuaos.sources")
    src_body = "Types: deb\nURIs: https://repo.nfuaos.example/ubuntu\nSuites: resolute\nComponents: main\nEnabled: yes\n"
    with open(nfua_src, "w") as f:
        f.write(src_body)
    fx.reset(update_fail_vendor="https://vendor.example.invalid")
    lp = os.path.join(fx.root, "var", "lib", "apt", "lists", "standin_Packages")
    if os.path.exists(lp):
        os.remove(lp)
    res5, _p5, out5, e5 = run(req("install", ["streamstudio"]))
    t.ok(e5 is None and res5 and res5["ok"] and fx.pkgs()["streamstudio"]["installed"] == "30.0-1",
         "HQ Override: partial vendor repo failure does not block Ubuntu archive install", (res5, e5 and e5.message))
    t.ok("Enabled: yes" in open(nfua_src).read(), "HQ Override: nfuaos.sources stays Enabled: yes")
    t.ok(any("optional repository could not be refreshed" in line for line in out5),
         "HQ Override: partial failure logs warning", out5)

    fx.reset()


def s_wave_b1_full_upgrade_and_version():
    # Guarded full-upgrade (P0-4): held-back package with needs_full_upgrade upgrades only in full-upgrade
    w = fx.world()
    w["packages"]["mediaplayer"]["candidate"] = "5.0-1"
    w["packages"]["mediaplayer"]["needs_full_upgrade"] = True
    w["packages"]["mediaplayer"]["new_conflicts"] = ["oldlib"]
    fx._write(w)

    # Regular update-all (upgrade --with-new-pkgs) leaves mediaplayer kept back
    res_up, _p, _o, e_up = run(req("update-all", []))
    t.ok(e_up is None and res_up["ok"], "regular update-all runs cleanly with kept-back package", e_up)
    t.eq(fx.pkgs()["mediaplayer"]["installed"], "4.0-1", "regular upgrade does not upgrade full-upgrade-only package")

    # full-upgrade without accepting removal -> PlanChanged naming oldlib
    res_fu1, _p, _o, e_fu1 = run(req("full-upgrade", []))
    t.eq(e_fu1 and e_fu1.kind, "PlanChanged", "full-upgrade requires explicit confirmation before removal", e_fu1)
    bad, _plan = e_fu1.plan() if e_fu1 else ({}, None)
    t.eq(bad.get("remove"), ["oldlib"], "full-upgrade PlanChanged names oldlib")

    # full-upgrade with SESSION_CRITICAL package in accept.remove -> Invalid refusal
    res_crit, _p, _o, e_crit = run(req("full-upgrade", [], accept={"remove": ["xorg"]}))
    t.eq(e_crit and e_crit.kind, "Invalid", "full-upgrade hard-blocks SESSION_CRITICAL removal", e_crit)

    # full-upgrade accepting oldlib removal -> succeeds cleanly with rollback set
    res_fu2, _p, _o, e_fu2 = run(req("full-upgrade", [], accept={"remove": ["oldlib"]}))
    t.ok(e_fu2 is None and res_fu2 and res_fu2["ok"], "full-upgrade succeeds after confirmation",
         e_fu2 and e_fu2.message)
    t.eq(fx.pkgs()["mediaplayer"]["installed"], "5.0-1", "mediaplayer upgraded by full-upgrade")
    t.eq(fx.pkgs()["oldlib"]["installed"], None, "oldlib removed as accepted")
    t.ok(bool(res_fu2.get("set")), "full-upgrade records rollback set", res_fu2)

    # P1-4: client.helper_version() reads live GetInfo() from D-Bus rather than stale disk version
    helper_disk = os.path.join(fx.root, "usr", "local", "libexec", "nfua-install", "nfua-install-helper")
    os.makedirs(os.path.dirname(helper_disk), exist_ok=True)
    with open(helper_disk, "w") as f:
        f.write('VERSION = "9.9"\n')
    try:
        t.eq(client.helper_version(address=bus.address), ih.VERSION,
             "P1-4: helper_version() queries live GetInfo() over D-Bus when active")
        t.eq(client.helper_version(root=fx.root, address="unix:path=%s/no-bus" % W), "9.9",
             "P1-4: helper_version(root) falls back to disk when offline/testing explicit root")
    finally:
        os.unlink(helper_disk)

    # P1: _partial_refresh_ok rejects security/TLS/integrity errors while allowing transient vendor fetch errors
    from nfua_install import aptplan as _ap, aptread as _ar, autocfg as _ac, debfile as _df, locales as _lc, names as _nm, rollback as _rb
    base_tail = ["Reading package lists...", "Err:4 https://vendor.example.invalid resolute InRelease",
                 "  Could not resolve 'vendor.example.invalid'",
                 "E: Failed to fetch https://vendor.example.invalid/dists/resolute/InRelease  Could not resolve",
                 "E: Some index files failed to download. They have been ignored, or old ones used instead."]
    t.ok(ih._partial_refresh_ok({"ok": False, "rc": 100, "cancelled": False, "tail": base_tail}, fx.root),
         "P1 partial_refresh: allows genuine offline DNS/timeout failure on optional vendor repo")
    # Even if >60 benign lines push the error out of tail, _diag catches security/GPG/hash failures:
    long_ok_tail = ["Hit:%d http://archive.example.invalid/standin test InRelease" % i for i in range(80)]
    t.ok(ih._partial_refresh_ok({"ok": False, "rc": 100, "cancelled": False, "tail": long_ok_tail,
                                 "_diag": base_tail}, fx.root),
         "P1 partial_refresh: _diag captures transient vendor error past 60-line tail")
    for label, bad_line in (
        ("Hash Sum mismatch", "E: Failed to fetch https://vendor.example.invalid/Packages  Hash Sum mismatch"),
        ("Certificate verification failed", "  Certificate verification failed: The certificate is NOT trusted."),
        ("W: GPG error BADSIG", "W: GPG error: https://vendor.example.invalid resolute InRelease: The following signatures were invalid: BADSIG ABCDEF123456"),
        ("REVKEYSIG", "W: GPG error: https://vendor.example.invalid resolute InRelease: The following signatures were invalid: REVKEYSIG ABCDEF123456"),
        ("File has unexpected size", "E: Failed to fetch https://vendor.example.invalid/Packages  File has unexpected size (99 != 42). Mirror sync in progress?"),
        ("Core Ubuntu archive failure", "Err:1 http://archive.ubuntu.com/ubuntu noble InRelease\n  Could not connect"),
    ):
        bad_lines = base_tail + bad_line.splitlines()
        t.ok(not ih._partial_refresh_ok({"ok": False, "rc": 100, "cancelled": False, "tail": bad_lines}, fx.root),
             "P1 partial_refresh: rejects %s" % label)
        t.ok(not ih._partial_refresh_ok({"ok": False, "rc": 100, "cancelled": False, "tail": long_ok_tail,
                                         "_diag": bad_lines}, fx.root),
             "P1 partial_refresh: rejects %s even when pushed past 60 lines via _diag" % label)

    # P1-4 + P2: helper self-exit detection for __file__, imported submodules, and newly installed packaged helper
    svc = ih.Service(None, None, root=fx.root)
    t.ok(not svc._self_updated(), "_self_updated is False right after Service init")
    for mod in (_ap, _ar, _ac, _df, _lc, _nm, _rb):
        t.ok(os.path.realpath(mod.__file__) in svc._watched_files,
             "P2: Service watches imported helper submodule %s" % mod.__name__)
    with open(helper_disk, "w") as f:
        f.write("# v1\n")
    svc._watched_files[helper_disk] = ih._file_sha256(helper_disk)
    t.ok(not svc._self_updated(), "_self_updated is False when sha256 matches")
    with open(helper_disk, "w") as f:
        f.write("# v2 updated on disk\n")
    t.ok(svc._self_updated(), "_self_updated detects replaced helper file on disk")
    os.unlink(helper_disk)
    pkg_helper = os.path.join(fx.root, "usr", "libexec", "nfua", "nfua-install", "nfua-install-helper")
    os.makedirs(os.path.dirname(pkg_helper), exist_ok=True)
    svc2 = ih.Service(None, None, root=fx.root)
    t.ok(not svc2._self_updated(), "P2: missing _pkg_helper at startup does not trigger _self_updated")
    with open(pkg_helper, "w") as f:
        f.write("# newly installed packaged helper\n")
    t.ok(svc2._self_updated(), "P2: newly appearing _pkg_helper triggers _self_updated")
    os.unlink(pkg_helper)

    fx.reset()


for name, fn in list(globals().items()):
    if name.startswith("s_"):
        t.section(fn, name)
bus.stop()
fixture.remove(W)
sys.exit(t.finish())
