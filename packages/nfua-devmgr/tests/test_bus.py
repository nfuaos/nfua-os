"""The helper over D-Bus (private dbus-daemon, stand-in polkit, stand-in kernel, fake machine) and
the window's client on top of it: polkit actions and the interaction flag, refusals (not
authorized, dismissed, Claude session, hard block), keep-or-revert from the same caller only,
the Changed signal, idle exit (never during a countdown)."""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT_DIR = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT_DIR)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
import wire  # noqa: E402,F401  (finds the library)
from nfua_common.testing.check import Checks     # noqa: E402

import busfix                                    # noqa: E402
import fixture                                   # noqa: E402

t = Checks("bus")
W = os.environ.get("W") or tempfile.mkdtemp(prefix="nfua-dm-bus-")
R = fixture.build(os.path.join(W, "root-bus"))
os.environ["NFUA_DEVMGR_ROOT"] = R
fx = busfix.start(R)
os.environ["NFUA_DEVMGR_BUS_ADDRESS"] = fx.address
import devctl                                    # noqa: E402
from gi.repository import GLib                   # noqa: E402

P = "/devices/pci0000:00"
NET, GPU, GADGET, COMBO = (P + "/0000:00:05.0", P + "/0000:00:01.0/0000:01:00.0",
                           P + "/0000:00:02.0/usb1/1-1/1-1.2", P + "/0000:00:02.0/usb1/1-1/1-1.1")
c = devctl.Client()
signals = []
stop = c.subscribe(signals.append)


def spin(sec, until=None):
    end = time.time() + sec
    ctx = GLib.MainContext.default()
    while time.time() < end:
        while ctx.pending():
            ctx.iteration(False)
        if until and until():
            return True
        time.sleep(0.02)
    return bool(until and until())


def err(fn, *a):
    try:
        fn(*a)
        return None
    except devctl.ServiceError as e:
        return e


def s_read():
    t.ok(c.installed(), "helper found on the bus")
    n = len(fx.polkit_calls())
    st = c.state()
    t.eq((st["version"], st["disabled"], st["pending"]), ("1.0", {}, {}), "GetState")
    k = fx.polkit_calls()[n:]
    t.ok(len(k) == 1 and k[0]["action"] == devctl.ds.ACTION_READ and not k[0]["interactive"],
         "a read asks polkit for .read without interaction", k)
    t.eq(devctl.gate(), None, "the stand-in may be changed")


def s_change():
    n = len(fx.polkit_calls())
    t.eq(c.set_enabled(NET, False, name="Realtek"), "", "disable the network card")
    k = fx.polkit_calls()[n:]
    t.ok(len(k) == 1 and k[0]["action"] == devctl.ds.ACTION_CHANGE and k[0]["interactive"],
         "a change asks polkit for .change WITH interaction (the password prompt)", k)
    t.ok(spin(3, lambda: "Disabled" in signals), "Changed signal: Disabled", signals)
    t.ok(NET in c.state()["disabled"] and NET in devctl.disabled_now(), "the state shows it (bus and file)")
    t.ok(devctl.assess(NET)["disabled"], "the window's verdict: disabled")
    c.set_enabled(NET, True)
    t.ok(NET not in c.state()["disabled"], "enabled again")


def s_refusals():
    fx.polkit(change="no")
    e = err(c.set_enabled, GADGET, False)
    t.eq(e and e.kind, "NotAuthorized", "polkit says no")
    t.ok(e and "permission was not given" in e.words(), "in plain words", e and e.words())
    fx.polkit(change="dismissed")
    e = err(c.set_enabled, GADGET, False)
    t.eq(e and e.kind, "Dismissed", "the password prompt closed")
    fx.polkit(change="yes")
    t.ok(GADGET not in c.state()["disabled"], "nothing changed by the refusals")
    e = err(c.set_enabled, GPU, False)
    t.ok(e and e.kind == "Blocked" and "screen" in e.message, "the GPU is refused by the helper itself", e and e.message)
    e = err(c.set_enabled, "/devices/../etc", False)
    t.eq(e and e.kind, "Invalid", "a bad path is refused")
    # a client started with a CLAUDE* variable: the helper refuses before polkit
    n = len(fx.polkit_calls())
    code = ("import sys; sys.path.insert(0, %r); import devctl\n"
            "try:\n devctl.Client().set_enabled(%r, False); print('DONE')\n"
            "except devctl.ServiceError as e: print(e.kind)\n") % (ROOT_DIR, GADGET)
    for k, v in (("CLAUDE_TEST_MARK", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
        env = dict(os.environ, **{k: v})
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30)
        t.eq(out.stdout.strip(), "AutomationSession", "an agent caller (%s) is refused" % k, out.stderr[-300:])
        t.eq(len(fx.polkit_calls()), n, "polkit was not even asked (%s)" % k)
    log = open(os.path.join(R, devctl.ds.STATE_DIR.lstrip("/"), "changes.log")).read()
    t.ok("refused (automation session" in log and "NotAuthorized" not in log.split("refused (automation")[0][-10:],
         "the helper's changes.log records it")


def s_countdown():
    tok = c.set_enabled(COMBO, False, name="Acme", revert_after=30)
    t.ok(tok, "keyboard + mouse: a countdown token")
    st = c.state()
    t.ok(tok in st["pending"] and 25 <= st["pending"][tok]["seconds_left"] <= 30, "GetState shows the countdown",
         st["pending"])
    code = ("import sys; sys.path.insert(0, %r); import devctl\n"
            "try:\n devctl.Client().keep(%r); print('KEPT')\n"
            "except devctl.ServiceError as e: print(e.kind)\n") % (ROOT_DIR, tok)
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))}
    out = subprocess.run([sys.executable, "-c", code], env=clean, capture_output=True, text=True, timeout=30)
    t.eq(out.stdout.strip(), "Invalid", "another connection cannot keep it")
    c.keep(tok)
    t.ok(not c.state()["pending"] and COMBO in c.state()["disabled"], "kept by the same connection")
    c.set_enabled(COMBO, True)
    tok = c.set_enabled(COMBO, False, revert_after=1)
    signals.clear()
    t.ok(spin(5, lambda: "Reverted" in signals), "no answer: Changed Reverted", signals)
    t.ok(COMBO not in c.state()["disabled"], "enabled again by the helper")


def s_idle():
    fx2_root = fixture.build(os.path.join(W, "root-idle"))
    f2 = busfix.start(fx2_root, idle=1)
    c2 = devctl.Client(f2.address)
    tok = c2.set_enabled(COMBO, False, revert_after=3)
    time.sleep(2.0)
    t.ok(f2.svc.poll() is None, "no idle exit while a countdown runs")
    try:
        f2.svc.wait(8)
    except subprocess.TimeoutExpired:
        pass
    t.ok(f2.svc.poll() is not None, "idle exit after the countdown")
    st = json.load(open(os.path.join(fx2_root, devctl.ds.STATE_DIR.lstrip("/"), "disabled.json")))
    t.ok(COMBO not in st["disabled"], "reverted before it left", tok)
    f2.stop()


def s_old_name():
    """H-02: the old bus name is retired. The helper owns only io.github.nfuaos.DevMgr1 (two names let
    two activations race); a call to the old name finds nobody; the client never falls back to it;
    polkit is asked only for the new ids (an unregistered id is a refusal, not a retry under the old one)."""
    from gi.repository import Gio
    ds = devctl.ds
    conn = c.conn()

    def has_owner(name):
        return conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                              GLib.Variant("(s)", (name,)), GLib.VariantType("(b)"), 0, 5000, None).unpack()[0]
    t.ok(has_owner(ds.BUS_NAME), "the helper owns the new name")
    t.ok(not has_owner(ds.OLD_BUS_NAME), "the helper does not own the old name")
    try:
        conn.call_sync(ds.OLD_BUS_NAME, "/" + ds.OLD_BUS_NAME.replace(".", "/"), ds.OLD_BUS_NAME, "GetState", None,
                       GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE, 10000, None)
        name = "answered"
    except GLib.Error as e:
        name = Gio.DBusError.get_remote_error(e) or e.message
    t.ok(name in ("org.freedesktop.DBus.Error.ServiceUnknown", "org.freedesktop.DBus.Error.NameHasNoOwner"),
         "nobody answers on the old name", name)
    t.eq(c.target(), (ds.BUS_NAME, ds.OBJ, ds.IFACE), "the client calls the new name")
    saved = (ds.BUS_NAME, ds.OBJ, ds.IFACE)
    ds.BUS_NAME = "io.github.nfuaos.NotThere1"         # no helper under the new name: no fallback to the old one
    try:
        t.ok(not c.installed(), "installed() is False without the new name (the old one does not count)")
        e = err(c.state)
        t.eq(e and e.kind, "NotInstalled", "a call without the new name: not installed (never the old name)",
             e and e.message)
    finally:
        ds.BUS_NAME, ds.OBJ, ds.IFACE = saved

    class Conn:                                        # polkit answers "not registered"
        asked = []

        def call_sync(self, *a):
            Conn.asked.append(a[4].unpack()[1])
            raise GLib.Error("GDBus.Error:org.freedesktop.PolicyKit1.Error.Failed: Action %s is not registered"
                             % a[4].unpack()[1])
    verdict = ds.PolkitAuthority(Conn()).check(":1.1", ds.ACTION_CHANGE, True)
    t.eq(verdict[0], "no", "an unregistered action id is refused", verdict)
    t.eq(Conn.asked, [ds.ACTION_CHANGE], "polkit is asked only for the new id (no old-id fallback)", Conn.asked)


def s_busy():
    """Audit H5: at most ds.MAX_CALLS calls are worked on at once; the next ones get Busy at once (no
    thread per call), and the helper answers again once the slots are free."""
    from gi.repository import Gio
    ds = devctl.ds
    conn = c.conn()
    fx.polkit(delay=2.0)                       # every call holds its slot for 2 s in the stand-in polkit
    n = ds.MAX_CALLS + 4
    replies = []

    def done(cn, res, _data):
        try:
            cn.call_finish(res)
            replies.append("ok")
        except GLib.Error as e:
            replies.append(Gio.DBusError.get_remote_error(e) or e.message)
    try:
        for _ in range(n):
            conn.call(ds.BUS_NAME, ds.OBJ, ds.IFACE, "GetState", None, GLib.VariantType("(s)"),
                      Gio.DBusCallFlags.NONE, 30000, None, done, None)
        spin(4, lambda: replies.count(ds.ERR + "Busy") >= 4 and len(replies) < n)
        t.eq(replies.count(ds.ERR + "Busy"), 4, "the calls over %d get Busy at once" % ds.MAX_CALLS, replies)
        t.ok(spin(20, lambda: len(replies) == n), "every call is answered", replies)
        t.eq(replies.count("ok"), ds.MAX_CALLS, "%d calls were worked on" % ds.MAX_CALLS, replies)
        fx.polkit(delay=0)
        t.eq(c.state()["version"], "1.0", "the helper answers again once the slots are free")
        e = devctl.ServiceError("Busy", "x")
        t.ok("busy" in devctl.RESULT_WORDS["Busy"], "the window has plain words for Busy", e.kind)
    finally:
        fx.polkit(delay=0)


def s_driver_files():
    """ApplyDriverSwitch over D-Bus: polkit .change, ClaudeSession refusal, Invalid, file moves."""
    ds = devctl.ds
    xconf = os.path.join(R, ds.HYBRID_XCONF.lstrip("/"))
    xbak = os.path.join(R, ds.HYBRID_XCONF_BACKUP.lstrip("/"))
    os.makedirs(os.path.dirname(xconf), exist_ok=True)
    with open(xconf, "w") as f:
        f.write(ds.HYBRID_XCONF_MARKER + "\nSection \"ServerFlags\"\nEndSection\n")
    n = len(fx.polkit_calls())
    signals.clear()
    res = c.apply_driver_switch("nvidia", hybrid=True)
    t.ok("31-nfua-hybrid-gpu-sleep.conf" in res, "ApplyDriverSwitch moved marked hybrid conf", res)
    k = fx.polkit_calls()[n:]
    t.ok(len(k) == 1 and k[0]["action"] == ds.ACTION_CHANGE and k[0]["interactive"],
         "ApplyDriverSwitch asks polkit for .change WITH interaction", k)
    t.ok(spin(3, lambda: "DriverFiles" in signals), "Changed signal: DriverFiles", signals)
    t.ok(not os.path.exists(xconf) and os.path.isfile(xbak), "conf moved to backup in fake root")
    t.eq(c.state().get("driver_backups"), {"hybrid_xconf": True, "power_limit": False},
         "GetState exposes driver_backups presence booleans")
    res2 = c.apply_driver_switch("nouveau")
    t.ok("restored 31-nfua-hybrid-gpu-sleep.conf" in res2, "ApplyDriverSwitch restored hybrid conf", res2)
    t.ok(os.path.isfile(xconf) and not os.path.exists(xbak), "conf restored from backup")
    e = err(c.apply_driver_switch, "other")
    t.eq(e and e.kind, "Invalid", "bad to_family refused")
    code = ("import sys; sys.path.insert(0, %r); import devctl\n"
            "try:\n devctl.Client().apply_driver_switch('nvidia', hybrid=True); print('DONE')\n"
            "except devctl.ServiceError as e: print(e.kind)\n") % ROOT_DIR
    out = subprocess.run([sys.executable, "-c", code], env=dict(os.environ, CLAUDE_TEST_MARK="1"),
                         capture_output=True, text=True, timeout=30)
    t.eq(out.stdout.strip(), "AutomationSession", "ApplyDriverSwitch refuses automation caller", out.stderr[-300:])


try:
    for f in (s_read, s_old_name, s_change, s_refusals, s_countdown, s_idle, s_busy, s_driver_files):
        t.section(f, "%s ran to the end" % f.__name__)
finally:
    stop()
    fx.stop()
sys.exit(t.finish())
