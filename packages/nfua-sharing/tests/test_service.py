"""The root service: its logic on a fake root with stand-in programs (systemctl, smbpasswd, pdbedit,
smbcontrol; the real testparm), the Claude gate on a fake /proc, and the D-Bus service on a private
dbus-daemon (as this user, stand-in polkit) through the app's client. No screen, never the system bus."""

import json
import os
import subprocess
import sys
import tempfile
import time

# The service's Claude gate reads /proc/<pid>/environ (the environment at exec): start again without
# CLAUDE* so this process is a plain caller; the walk stops at our parent (--stop-pid).
if any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for k in os.environ):
    os.execve(sys.executable, [sys.executable] + sys.argv,
              {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))})

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
OLD_PREFIX = "org.win10shell"          # the retired names (checked to be gone)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "service"))
import sharenames                                      # noqa: E402
sharenames.use_library()
from nfua_common.testing.check import Checks          # noqa: E402

import fixture                                         # noqa: E402
import sharingservice as ss                            # noqa: E402

t = Checks("service")
work = tempfile.mkdtemp(prefix="nfsh-svc-", dir=os.environ.get("W") or None)
HOME = os.path.join(work, "home")
os.makedirs(HOME, exist_ok=True)
os.environ["HOME"] = HOME
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    del os.environ[k]
env = fixture.setup(work)
fixture.apply(env)
FROOT = os.path.join(work, "root")
ME = __import__("pwd").getpwuid(os.getuid()).pw_name


def sharing():
    return ss.Sharing(ss.Paths(FROOT))


def logic():
    sh = sharing()
    st = sh.state(os.getuid())
    t.eq((st["service"], st["user"], st["has_password"]), (ss.VERSION, ME, False), "state: no password yet")
    t.eq((st["units"]["smbd"], st["units"]["wsdd"]["installed"]),
         ({"installed": True, "active": False, "enabled": False}, True), "state: units from systemctl")
    t.eq(st["password_protected"], True, "state: the include file says protected")
    sh.set_file_sharing(True)
    u = fixture.units(work)
    t.eq(u["smbd.service"], {"active": True, "enabled": True}, "SetFileSharing(True): enable --now smbd")
    t.ok("systemctl enable --now smbd.service" in fixture.calls(work), "exact systemctl argv", fixture.calls(work))
    sh.set_file_sharing(False)
    t.eq(fixture.units(work)["smbd.service"], {"active": False, "enabled": False}, "off: disable --now")
    sh.set_discovery(True)
    t.eq(fixture.units(work)["wsdd-server.service"]["active"], True, "SetDiscovery(True): wsdd-server on")
    sh.set_discovery(False)
    fixture.set_units(work, {"smbd.service": {"active": False, "enabled": False}})
    t.raises(ss.Failed, lambda: sh.set_discovery(True), "wsdd-server not installed: Failed")
    u = {"smbd.service": {"active": False, "enabled": False, "fail": True},
         "wsdd-server.service": {"active": False, "enabled": False}}
    fixture.set_units(work, u)
    t.raises(ss.Failed, lambda: sh.set_file_sharing(True), "systemctl failing: Failed")
    fixture.set_units(work, {"smbd.service": {"active": True, "enabled": True},
                             "wsdd-server.service": {"active": False, "enabled": False}})
    # password protected sharing: the include file, testparm, reload
    inc = os.path.join(FROOT, "etc/samba/nfua-sharing.conf")
    sh.set_password_protected(False)
    v = ss.read_include(inc)
    t.eq((v["usershare allow guests"], v["map to guest"], v["usershare max shares"]), ("yes", "bad user", "100"),
         "off: guests allowed, bad user, user shares still on")
    t.ok("unix password sync" in v and v["unix password sync"] == "no", "unix password sync = no")
    t.ok("/home/" in v["usershare prefix deny list"] or HOME in v["usershare prefix deny list"] or
         ".ssh" in v["usershare prefix deny list"], "deny list has the homes' secrets", v["usershare prefix deny list"])
    calls = fixture.calls(work)
    t.ok(any(c.startswith("testparm -s --suppress-prompt") for c in calls), "testparm checked it")
    t.ok("smbcontrol smbd reload-config" in calls, "smbd told to reload (it runs)")
    sh.set_password_protected(True)
    t.eq(ss.read_include(inc)["map to guest"], "never", "on again: map to guest = never")
    import sys as _s
    _s.path.insert(0, ROOT)
    import shares as S
    c = S.Conf(os.path.join(FROOT, "etc/samba/smb.conf"))
    t.eq((c.max_shares, c.password_protected), (100, True), "Samba reads it through smb.conf's include")
    # testparm refusing: the old file comes back
    old = open(inc).read()
    smb = os.path.join(FROOT, "etc/samba/smb.conf")
    good = open(smb).read()
    open(smb, "w").write(good + "\n[broken\n")
    real_tp = "/usr/bin/testparm"
    p = subprocess.run([real_tp, "-s", "--suppress-prompt", smb], capture_output=True, text=True)
    if p.returncode != 0:
        t.raises(ss.Failed, lambda: sh.set_password_protected(False), "testparm refusing: Failed")
        t.eq(open(inc).read(), old, "the include file is put back")
    else:
        t.ok(True, "testparm accepts a broken section here (skipped the put-back check)")
    open(smb, "w").write(good)
    os.unlink(inc)
    t.raises(ss.Failed, lambda: sh.set_password_protected(True), "no include file (not installed): Failed")
    open(inc, "w").write(old)
    # the password
    t.raises(ss.Invalid, lambda: sh.set_password(os.getuid(), ""), "empty password refused")
    t.raises(ss.Invalid, lambda: sh.set_password(os.getuid(), "a\nb"), "line break refused")
    t.raises(ss.Invalid, lambda: sh.set_password(os.getuid(), "x" * 128), "128 characters refused")
    t.raises(ss.Invalid, lambda: sh.set_password(0, "secret-pw-1"), "root refused")
    sh.set_password(os.getuid(), "Test-Only-pw1")
    rec = [json.loads(l) for l in open(os.path.join(work, "bin", "smbpasswd.log"))][-1]
    t.eq(rec["argv"], ["-s", "-a", ME], "smbpasswd -s -a <caller's user>: password not in argv")
    t.eq((rec["stdin_len"], rec["two_equal_lines"]), (len("Test-Only-pw1") * 2 + 2, True), "password twice on stdin")
    t.eq(sh.state(os.getuid())["has_password"], True, "has_password after SetPassword")
    # who is connected (Computer Management): smbstatus --json
    open(os.path.join(work, "bin", "smbstatus.json"), "w").write(json.dumps(
        {"sessions": {"1": {"username": ME, "remote_machine": "10.0.0.28"}}, "tcons": {}, "open_files": {}}))
    got = sh.sessions()
    t.eq(got["sessions"]["1"]["remote_machine"], "10.0.0.28", "GetSessions: smbstatus --json passed on")
    os.unlink(os.path.join(work, "bin", "smbstatus.json"))
    t.eq({k: sh.sessions()[k] for k in ("sessions", "tcons", "open_files")},
         {"sessions": {}, "tcons": {}, "open_files": {}}, "no one connected: empty sessions / tcons / open_files")
    open(os.path.join(work, "bin", "smbstatus.json"), "w").write("not json")
    t.raises(ss.Failed, sh.sessions, "smbstatus garbage: Failed")
    os.unlink(os.path.join(work, "bin", "smbstatus.json"))
    open(os.path.join(work, "bin", "smbpasswd.fail"), "w").write("1")
    t.raises(ss.Failed, lambda: sh.set_password(os.getuid(), "Test-Only-pw2"), "smbpasswd failing: Failed")
    os.unlink(os.path.join(work, "bin", "smbpasswd.fail"))


def gate():
    proc = os.path.join(work, "proc")
    for pid, ppid, env in ((300, 200, b"A=1\0"), (200, 100, b"CLAUDECODE=1\0B=2\0"), (100, 1, b""),
                           (301, 201, b"A=1\0"), (201, 1, b"ANTIGRAVITY_AGENT=1\0"),
                           (302, 202, b"A=1\0"), (202, 1, b"AGY_ACCOUNT=x\0")):
        os.makedirs(os.path.join(proc, str(pid)), exist_ok=True)
        open(os.path.join(proc, str(pid), "environ"), "wb").write(env)
        open(os.path.join(proc, str(pid), "stat"), "wb").write(b"%d (x y) S %d 0 0" % (pid, ppid))
    t.eq(ss.agent_in_tree(300, proc=proc), 200, "a CLAUDE* variable in a parent is found")
    t.eq(ss.agent_in_tree(301, proc=proc), 201, "an ANTIGRAVITY_* variable in a parent is found")
    t.eq(ss.agent_in_tree(302, proc=proc), 202, "an AGY_* variable in a parent is found")
    t.eq(ss.agent_in_tree(300, stop_pid=200, proc=proc), None, "the walk stops at stop_pid")
    t.eq(ss.agent_in_tree(100, proc=proc), None, "no marker anywhere: None")
    t.eq(ss.agent_in_tree(999, proc=proc), -1, "an unreadable process: -1 (fail closed)")
    t.eq(ss.agent_in_tree(0, proc=proc), -1, "pid=0 fails closed")
    t.eq(ss.agent_in_tree(-5, proc=proc), -1, "pid=-5 fails closed")
    t.eq(ss.agent_in_tree(True, proc=proc), -1, "pid=True fails closed")
    for pid, ppid in ((400, 401), (401, 400), (402, 0), (403, -2)):
        os.makedirs(os.path.join(proc, str(pid)), exist_ok=True)
        open(os.path.join(proc, str(pid), "environ"), "wb").write(b"A=1\0")
        open(os.path.join(proc, str(pid), "stat"), "wb").write(b"%d (x) S %d 0 0" % (pid, ppid))
    t.eq(ss.agent_in_tree(400, proc=proc), -1, "parent cycle fails closed")
    t.eq(ss.agent_in_tree(402, proc=proc), -1, "ppid=0 fails closed")
    t.eq(ss.agent_in_tree(403, proc=proc), -1, "ppid=-2 fails closed")


def depth():
    """H5: the walk fails closed when the parent chain is deeper than 128 (it used to say clean)."""
    proc = os.path.join(work, "deepproc")
    for pid in range(2, 400):                       # 399 -> 398 -> ... -> 2 -> 1, no marker anywhere
        os.makedirs(os.path.join(proc, str(pid)), exist_ok=True)
        open(os.path.join(proc, str(pid), "environ"), "wb").write(b"PATH=/bin\0")
        open(os.path.join(proc, str(pid), "stat"), "wb").write(b"%d (a b) S %d 0 0" % (pid, pid - 1))
    t.eq(ss.agent_in_tree(399, proc=proc), -1, "depth: a chain deeper than 128 refuses (-1)")
    t.eq(ss.agent_in_tree(129, proc=proc), None, "depth: 128 levels exactly is walked to the end")
    t.eq(ss.agent_in_tree(130, proc=proc), -1, "depth: 129 levels refuses")
    t.eq(ss.agent_in_tree(399, stop_pid=300, proc=proc), None, "depth: the walk stops at stop_pid (the test bus)")


def busy():
    """H5: at most MAX_REQUESTS calls are worked at once; one more is answered Busy at once (no flood of root
    threads), and every slot comes back."""
    import threading
    t.eq(ss.MAX_REQUESTS, 16, "busy: 16 calls in work at once")
    svc = ss.Service.__new__(ss.Service)
    svc.busy, svc.last, svc.slots = 0, time.monotonic(), threading.BoundedSemaphore(ss.MAX_REQUESTS)
    gate_ev, started = threading.Event(), []
    svc._work = lambda sender, method, args, inv: (started.append(method), gate_ev.wait(20))

    class Inv:
        def __init__(self):
            self.errors = []

        def return_dbus_error(self, name, text):
            self.errors.append((name, text))

    class Params:
        def unpack(self):
            return (True,)
    invs = [Inv() for _ in range(ss.MAX_REQUESTS + 3)]
    for inv in invs:
        svc._call(None, ":1.9", ss.OBJ, ss.IFACE, "SetFileSharing", Params(), inv)
    busy_ = [inv for inv in invs if inv.errors]
    t.ok(len(busy_) == 3 and all(b.errors[0][0] == ss.ERR + "Busy" for b in busy_),
         "busy: the calls past 16 are answered Busy at once", [i.errors for i in invs])
    t.ok(all(not inv.errors for inv in invs[:ss.MAX_REQUESTS]), "busy: the first 16 are worked")
    gate_ev.set()
    ok = False
    for _ in range(100):
        got = [svc.slots.acquire(blocking=False) for _ in range(ss.MAX_REQUESTS)]
        for g in got:
            if g:
                svc.slots.release()
        if all(got):
            ok = True
            break
        time.sleep(0.05)
    t.ok(ok and len(started) == ss.MAX_REQUESTS, "busy: every slot comes back when the work ends", len(started))


def include_text():
    txt = ss.include_text(True, ["/home/alice", "/home/guest"])
    t.ok("usershare max shares = 100" in txt and "map to guest = never" in txt, "template: on")
    t.ok("/home/alice/.ssh" in txt and "/home/guest/.gnupg" in txt, "deny list per home")
    t.ok("hosts allow = " + ss.HOSTS_ALLOW in txt and ss.HOSTS_ALLOW.startswith("127. 10. 172.16.0.0/12 192" ".168. "),
         "private networks only")
    pw = os.path.join(work, "passwd")
    open(pw, "w").write("root:x:0:0::/root:/bin/bash\nalice:x:1000:1000::/home/alice:/bin/bash\n"
                        "svc:x:1001:1001::/var/svc:/usr/sbin/nologin\nodd:x:1002:1002::/home/o d:/bin/sh\n")
    p = ss.Paths(FROOT)
    p.passwd_file = pw
    t.eq(ss.login_homes(p), ["/home/alice"], "login homes: real shells, no spaces, no system users")


def bus():
    b = fixture.Bus(work)
    try:
        t.ok(b.start_service(stop_pid=os.getppid()), "service owns its name on the private bus")
        os.environ["NFUA_SHARING_BUS_ADDRESS"] = b.address
        import client
        c = client.Client()
        t.ok(c.available(), "client sees the service")
        n = len(b.polkit_calls())
        st = c.state()
        t.eq((st["service"], st["has_password"]), (ss.VERSION, True), "GetState over D-Bus")
        k = b.polkit_calls()[n:]
        t.ok(len(k) == 1 and k[0]["action"] == ss.ACTION_READ and k[0]["interactive"] is False,
             "a read asks polkit for .read without interaction", k)
        from gi.repository import GLib
        ctx = GLib.MainContext.default()

        def run(method, args):
            box = {}
            c.call(method, args, lambda err: box.__setitem__("err", err))
            end = time.time() + 15
            while "err" not in box and time.time() < end:
                ctx.iteration(False)
                time.sleep(0.01)
            return box.get("err", "timeout")
        got = []
        stop = c.subscribe(lambda what: got.append(what))
        fixture.set_units(work, {"smbd.service": {"active": False, "enabled": False},
                                 "wsdd-server.service": {"active": False, "enabled": False}})
        n = len(b.polkit_calls())
        t.eq(run("SetFileSharing", [True]), None, "SetFileSharing over D-Bus")
        k = b.polkit_calls()[n:]
        t.ok(len(k) == 1 and k[0]["action"] == ss.ACTION_CHANGE and k[0]["interactive"], "change: .change WITH "
             "interaction", k)
        t.eq(fixture.units(work)["smbd.service"]["active"], True, "smbd on")
        end = time.time() + 3
        while "SetFileSharing" not in got and time.time() < end:
            ctx.iteration(False)
            time.sleep(0.01)
        t.ok("SetFileSharing" in got, "Changed signal", got)
        stop()
        n = len(b.polkit_calls())
        got_sess = []
        stop_s = c.subscribe(lambda what: got_sess.append(what))
        ses = c.sessions()
        t.ok(ses is not None and set(ses) >= {"sessions", "tcons", "open_files"}, "GetSessions over D-Bus", c.error)
        k = b.polkit_calls()[n:]
        t.ok(len(k) == 1 and k[0]["action"] == ss.ACTION_SESSIONS and k[0]["interactive"] is True,
             "GetSessions: dedicated sessions action, interactive prompt", k)
        end_s = time.time() + 0.3
        while not got_sess and time.time() < end_s:
            ctx.iteration(False)
            time.sleep(0.01)
        stop_s()
        t.eq(got_sess, [], "GetSessions does not emit Changed")
        b.polkit(sessions="no")
        c.error = None
        t.ok(c.sessions() is None and c.error == client.FRIENDLY["NotAuthorized"],
             "GetSessions denied by polkit returns None + NotAuthorized", c.error)
        b.polkit()
        log = open(os.path.join(FROOT, "var/lib/nfua-sharing/changes.log")).read()
        t.ok(" GetSessions " in log, "GetSessions is logged")
        # the firewall's hook: the four answers of Firewall.state()
        t.eq(client.Firewall(c.conn).state(), client.NOT_INSTALLED, "firewall: nobody on the bus = not installed")
        b.start_firewall(allowed=True)
        t.eq(client.Firewall(c.conn).state(), "allowed", "firewall: allowed")
        b.set_firewall(allowed=False)
        t.eq(client.Firewall(c.conn).state(), "blocked", "firewall: blocked")
        b.set_firewall(get_answer="Failed")
        fw = client.Firewall(c.conn)
        t.ok(fw.state() == "unknown" and "cannot read ufw" in (fw.error or ""), "firewall: an error = unknown + why",
             fw.error)
        b.stop_firewall()
        os.environ.pop("NFUA_SHARING_BUS_ADDRESS")
        fw = client.Firewall(None)
        t.ok(fw.conn is None and fw.state() == "unknown", "firewall: no connection in a sandbox = unknown (never "
             "the real system bus)")
        os.environ["NFUA_SHARING_BUS_ADDRESS"] = b.address
        n = len(b.polkit_calls())
        t.eq(run("SetPassword", ["Test-Only-pw3"]), None, "SetPassword over D-Bus")
        k = b.polkit_calls()[n:]
        t.ok(len(k) == 1 and k[0]["action"] == ss.ACTION_PASSWORD, "password: .password action", k)
        log = open(os.path.join(FROOT, "var/lib/nfua-sharing/changes.log")).read()
        t.ok("Test-Only-pw3" not in log and "(password not logged)" in log, "the password is never in the log")
        b.polkit(change="no")
        t.eq(run("SetDiscovery", [True]), client.FRIENDLY["NotAuthorized"], "polkit says no: NotAuthorized text")
        t.eq(fixture.units(work)["wsdd-server.service"]["active"], False, "nothing changed")
        b.polkit(change="dismissed")
        t.eq(run("SetDiscovery", [True]), client.FRIENDLY["Dismissed"], "dismissed prompt: Dismissed text")
        b.polkit()
        fixture.set_units(work, {"smbd.service": {"active": False, "enabled": False}})
        err = run("SetDiscovery", [True])
        t.ok(err and "wsdd-server isn't installed" in err, "Failed carries the reason", err)
        err = run("SetPassword", [""])
        t.eq(err, "The password is empty.", "Invalid carries the reason")
        # the Claude gate: a caller with a CLAUDE* variable
        code = ("import os,sys; sys.path.insert(0,%r); import client\n"
                "from gi.repository import GLib\nc=client.Client(); box={}\n"
                "c.call('SetFileSharing',[False],lambda e: box.__setitem__('e',e))\n"
                "ctx=GLib.MainContext.default()\nimport time; end=time.time()+10\n"
                "while 'e' not in box and time.time()<end: ctx.iteration(True)\nprint(box.get('e'))") % ROOT
        for k, v in (("CLAUDE_TEST_MARK", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
            p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30,
                               env=dict(os.environ, **{k: v}))
            t.eq(p.stdout.strip(), client.FRIENDLY["AutomationSession"],
                 "an agent session's (%s) change is refused" % k, p.stderr)
        log = open(os.path.join(FROOT, "var/lib/nfua-sharing/changes.log")).read()
        t.ok("refused (automation session" in log, "the refusal is logged")
        # the old names are retired (H-02): only the new name is owned and served, the client calls only it
        t.eq(c.target, (client.BUS_NAME, client.OBJ, client.IFACE), "the client calls the new name")
        t.ok(not hasattr(client, "OLD") and len(client.TARGETS) == 1 and len(client.FW_TARGETS) == 1,
             "the client has no old-name fallback (sharing service and firewall)")
        p = subprocess.run(["dbus-send", "--bus=" + b.address, "--print-reply", "--dest=org.freedesktop.DBus",
                            "/org/freedesktop/DBus", "org.freedesktop.DBus.NameHasOwner", "string:" + OLD_PREFIX + ".Sharing1"],
                           capture_output=True, text=True, timeout=20, env={"PATH": "/usr/bin:/bin"})
        t.ok(p.returncode == 0 and "boolean false" in p.stdout, "nobody owns the old bus name", p.stdout + p.stderr)
        old_obj = "/" + OLD_PREFIX.replace(".", "/") + "/Sharing1"
        p = subprocess.run(["dbus-send", "--bus=" + b.address, "--print-reply", "--dest=" + ss.BUS_NAME,
                            old_obj, OLD_PREFIX + ".Sharing1.GetState"], capture_output=True, text=True, timeout=20,
                           env={"PATH": "/usr/bin:/bin"})
        t.ok(p.returncode != 0 and "has_password" not in p.stdout, "the old object path / interface is not served",
             (p.stdout[-200:], p.stderr[-200:]))
        del os.environ["NFUA_SHARING_BUS_ADDRESS"]
        b.stop()
        # idle exit
        b.stop()
        b2 = fixture.Bus(work)
        try:
            b2.start_service(idle=1, stop_pid=os.getppid())
            b2.service.wait(10)
            t.eq(b2.service.returncode, 0, "the service ends by itself when idle")
        except subprocess.TimeoutExpired:
            t.ok(False, "the service ends by itself when idle")
        finally:
            b2.stop()
    finally:
        b.stop()


def recovers():
    """H-28: the client keeps nothing about the service. The same Client works again after the service
    left and a new one owns the name (idle exit, the retire step's bus reload), the firewall hook too,
    and a closed connection (the bus went away) is made again on the next call."""
    import importlib
    import client
    importlib.reload(client)
    from gi.repository import GLib
    ctx = GLib.MainContext.default()

    def spin(sec, until):
        end = time.time() + sec
        while time.time() < end and not until():
            ctx.iteration(False)
            time.sleep(0.02)
        return until()
    b = fixture.Bus(work)
    b2 = None
    try:
        t.ok(b.start_service(stop_pid=os.getppid()), "first service on the private bus")
        os.environ["NFUA_SHARING_BUS_ADDRESS"] = b.address
        c = client.Client()
        t.eq((c.state() or {}).get("service"), ss.VERSION, "the client talks to the first service")
        b.service.terminate()
        b.service.wait(10)
        t.ok(c.state() is None and "isn't installed" in (c.error or ""),
             "the service left: no state, the not-installed message (ServiceUnknown)", c.error)
        t.ok(not c.available(), "the service left: not available")
        t.ok(b.start_service(stop_pid=os.getppid()), "a new service owns the name")
        t.ok(c.available(), "the same client sees the new owner")
        t.eq((c.state() or {}).get("service"), ss.VERSION, "... and its next call reaches it (nothing cached)")
        b.set_firewall(get_answer="yes")             # bus() left a failing answer behind
        b.start_firewall(allowed=True)
        t.eq(client.firewall(c).state(), "allowed", "the firewall hook on the same client answers")
        b.stop_firewall()
        t.eq(client.firewall(c).state(), client.NOT_INSTALLED, "the firewall left: not installed")
        b.start_firewall(allowed=False)
        t.eq(client.firewall(c).state(), "blocked", "a new firewall owner: answered again")
        # the bus itself goes away: the connection closes; a new bus is there -> the next call reconnects
        old = c.conn
        b.stop()
        t.ok(spin(5, old.is_closed), "the bus went away: the connection is closed")
        t.ok(c.state() is None, "no bus: no state")
        b2 = fixture.Bus(work)
        t.ok(b2.start_service(stop_pid=os.getppid()), "a new bus with the service")
        os.environ["NFUA_SHARING_BUS_ADDRESS"] = b2.address
        t.eq((c.state() or {}).get("service"), ss.VERSION, "the same client reconnects on its next call")
        t.ok(c.conn is not old and not c.conn.is_closed(), "... on a new, open connection")
        box = {}
        fixture.set_units(work, {"smbd.service": {"active": False, "enabled": False},
                                 "wsdd-server.service": {"active": False, "enabled": False}})
        got = []
        stop = c.subscribe(lambda what: got.append(what))
        c.call("SetFileSharing", [True], lambda err: box.__setitem__("err", err))
        t.ok(spin(15, lambda: "err" in box) and box["err"] is None, "a change after the reconnect", box)
        t.ok(spin(3, lambda: "SetFileSharing" in got), "the Changed signal after the reconnect", got)
        stop()
    finally:
        os.environ.pop("NFUA_SHARING_BUS_ADDRESS", None)
        b.stop()
        if b2 is not None:
            b2.stop()


def client_no_bus():
    import importlib
    import client
    importlib.reload(client)
    os.environ.pop("NFUA_SHARING_BUS_ADDRESS", None)
    c = client.Client()
    t.ok(c.conn is None and "sandbox" in (c.error or "") or c.conn is None, "in a sandbox the system bus is not used",
         c.error)
    box = {}
    c.call("SetFileSharing", [True], lambda e: box.__setitem__("e", e))
    t.ok("isn't reachable" in (box.get("e") or ""), "a call without a bus fails at once with a message", box)


def names_retired():
    """H-02: the service asks the bus for its new name only; no old name, path, interface or action id
    is left in the service, its bus policy or its polkit file."""
    from gi.repository import Gio
    asked = []
    real = Gio.bus_own_name_on_connection
    Gio.bus_own_name_on_connection = lambda conn, name, *a: asked.append(name) or len(asked)
    try:
        ss.own_names(object(), lambda *_: None)
    finally:
        Gio.bus_own_name_on_connection = real
    t.eq(asked, ["io.github.nfuaos.Sharing1"], "own_names() (main's name request) asks for the new name only")
    t.eq([n for n, _o, _i in ss.NAMES], ["io.github.nfuaos.Sharing1"], "objects are registered for the new name only")
    for rel in ("service/sharingservice.py", "system/io.github.nfuaos.Sharing1.conf",
                "system/io.github.nfuaos.sharing.policy", "system/io.github.nfuaos.Sharing1.service", "client.py"):
        t.ok(OLD_PREFIX not in open(os.path.join(ROOT, rel)).read(), "%s names no old bus name or action id" % rel)
    import xml.etree.ElementTree as ET
    pol = ET.parse(os.path.join(ROOT, "system/io.github.nfuaos.sharing.policy")).getroot()
    acts = {a.get("id"): a.find("defaults") for a in pol.findall("action")}
    t.ok(ss.ACTION_SESSIONS in acts, "policy defines dedicated sessions action")
    sd = acts.get(ss.ACTION_SESSIONS)
    t.eq({k: (sd.findtext(k) if sd is not None else None) for k in ("allow_any", "allow_inactive", "allow_active")},
         {"allow_any": "auth_admin", "allow_inactive": "auth_admin", "allow_active": "auth_admin_keep"},
         "sessions action defaults: auth_admin / auth_admin / auth_admin_keep")
    t.eq(ss.METHOD_ACTIONS.get("GetSessions"), ss.ACTION_SESSIONS, "GetSessions mapped to sharing.sessions")
    t.ok(not os.path.exists(os.path.join(ROOT, "system", "compat")), "no old name's activation file in the repo")


def packaged():
    """NFUA OS package (the service copy in /usr/libexec/nfua): no install.py runs there, so the first change call
    sets up install.py's Samba part once (the settings file, two lines in smb.conf, a backup, testparm) and
    nothing more on later calls; testparm refusing puts smb.conf back byte for byte and removes the new file. A
    copy outside /usr/libexec/nfua (this PC) does none of it (unchanged)."""
    import shutil
    t.ok(ss.packaged_copy("/usr/libexec/nfua/nfua-sharing-service") and not ss.packaged_copy(ss.__file__)
         and ss.Paths().packaged is False, "only the copy in /usr/libexec/nfua is the package's (this repo's: not)")
    pk = tempfile.mkdtemp(prefix="packaged-", dir=work)
    ubuntu = open(os.path.join(HERE, "data", "smb.conf.ubuntu")).read()
    pw = os.path.join(pk, "passwd")
    open(pw, "w").write("root:x:0:0::/root:/bin/bash\nalice:x:1000:1000::/home/alice:/bin/bash\n")

    def root(name, testparm_ok=True):
        r = os.path.join(pk, name)
        os.makedirs(r + "/etc/samba")
        open(r + "/etc/samba/smb.conf", "w").write(ubuntu)
        b = os.path.join(pk, name + "-bin")
        shutil.copytree(os.path.join(work, "bin"), b, symlinks=True)
        if not testparm_ok:
            open(b + "/testparm", "w").write("#!/bin/sh\necho \"testparm $*\" >> \"$(dirname \"$0\")/calls.log\"\n"
                                             "echo 'Unknown parameter' >&2\nexit 1\n")
            os.chmod(b + "/testparm", 0o755)
        json.dump({"smbd.service": {"active": False, "enabled": False},
                   "wsdd-server.service": {"active": False, "enabled": False}}, open(b + "/units.json", "w"))
        os.symlink(b, r + "/bin")
        return r, b

    r, b = root("ok")
    paths = ss.Paths(r, packaged=True)
    paths.passwd_file = pw
    sh = ss.Sharing(paths)
    sh.set_discovery(True)                   # any change call: here the first one
    conf = open(r + "/etc/samba/smb.conf").read()
    line = "   include = %s/etc/samba/nfua-sharing.conf" % r
    t.eq(conf.count(line), 1, "the first change adds the include line once")
    t.ok((ss.PACKAGED_MARK + "\n" + line + "\n") in conf, "under the package's own mark line (what postrm removes)")
    t.eq(conf, ss.with_include(ubuntu, line, ss.PACKAGED_MARK), "at the end of [global] (install.py's place)")
    v = ss.read_include(r + "/etc/samba/nfua-sharing.conf") or {}
    t.eq((v.get("usershare allow guests"), v.get("usershare max shares")), ("no", "100"),
         "the settings file: password protected sharing on, user shares on (install.py's default)")
    t.ok("/home/alice/.ssh" in v.get("usershare prefix deny list", ""), "deny list of the sign-in homes")
    t.eq(open(r + "/var/lib/nfua-sharing/smb.conf.before-nfua-sharing").read(), ubuntu, "smb.conf backed up first")
    t.ok("testparm -s --suppress-prompt %s/etc/samba/smb.conf" % r in open(b + "/calls.log").read(),
         "testparm checked the result")
    tp = subprocess.run(["/usr/bin/testparm", "-s", "--suppress-prompt", r + "/etc/samba/smb.conf"],
                        capture_output=True, text=True, timeout=60)
    t.ok(tp.returncode == 0 and "usershare allow guests = Yes" not in tp.stdout and "map to guest" not in tp.stdout
         and "usershare max shares = 100" in tp.stdout, "Samba reads it: user shares on, guests off (the defaults)",
         (tp.stdout + tp.stderr)[-400:])
    t.eq(json.load(open(b + "/units.json"))["wsdd-server.service"]["active"], True, "then the change itself was made")
    before = open(r + "/etc/samba/smb.conf").read(), open(r + "/etc/samba/nfua-sharing.conf").read()
    sh.set_file_sharing(True)
    sh.set_password_protected(False)
    t.eq(open(r + "/etc/samba/smb.conf").read(), before[0], "later calls add nothing to smb.conf")
    t.eq((ss.read_include(r + "/etc/samba/nfua-sharing.conf") or {}).get("usershare allow guests"), "yes",
         "SetPasswordProtected works on the file the setup made")

    r2, b2 = root("refused", testparm_ok=False)
    p2 = ss.Paths(r2, packaged=True)
    p2.passwd_file = pw
    t.raises(ss.Failed, lambda: ss.Sharing(p2).set_file_sharing(True), "testparm refusing: Failed")
    t.eq(open(r2 + "/etc/samba/smb.conf").read(), ubuntu, "... smb.conf back byte for byte")
    t.ok(not os.path.exists(r2 + "/etc/samba/nfua-sharing.conf"), "... the new settings file removed")
    t.eq(json.load(open(b2 + "/units.json"))["smbd.service"]["active"], False, "... and smbd not started")

    r3, b3 = root("thispc")
    p3 = ss.Paths(r3, packaged=False)        # a copy outside /usr/libexec/nfua: install.py's job
    t.raises(ss.Failed, lambda: ss.Sharing(p3).set_password_protected(True),
             "not the package's copy: no setup ('run its install.py once', as before)")
    ss.Sharing(p3).set_discovery(True)
    t.eq(open(r3 + "/etc/samba/smb.conf").read(), ubuntu, "... smb.conf untouched")
    t.ok(not os.path.exists(r3 + "/etc/samba/nfua-sharing.conf") and not os.path.exists(r3 + "/var/lib/nfua-sharing"),
         "... no settings file, no state folder")


t.section(names_retired)
t.section(include_text)
t.section(logic)
t.section(gate)
t.section(depth)
t.section(busy)
t.section(bus)
t.section(recovers)
t.section(client_no_bus)
t.section(packaged)
t.eq(fixture.trap_calls(work), [], "no trap was run")
if not os.environ.get("NFUA_SHARING_KEEP"):
    __import__("shutil").rmtree(work, ignore_errors=True)
sys.exit(t.finish())
