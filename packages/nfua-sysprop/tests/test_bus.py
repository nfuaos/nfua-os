"""The helper over D-Bus (private dbus-daemon, stand-in polkit, throwaway root) and the window's
client on top of it: polkit action per method and its interaction flag, refusals, the Claude
gate, the Changed signal, the log without values, idle exit; the hostnamed and systemd stand-ins
through the same client."""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
import wire                                            # noqa: E402,F401  (finds nfua_common)
from nfua_common import testing                       # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks          # noqa: E402

import fixture                                         # noqa: E402

t = Checks("bus")
before = fixture.host_checks()
work = tempfile.mkdtemp(prefix="nfua-sp-bus-", dir=os.environ.get("W") or None)
fx = fixture.start(os.path.join(work, "sp"))
os.environ.update(fx.env)
import sysbus                                          # noqa: E402
import spservice as sp                                 # noqa: E402
from gi.repository import GLib, Gio                    # noqa: E402

h = sysbus.Helper()
R = fx.root


def rd(p):
    with open(os.path.join(R, p.lstrip("/"))) as f:
        return f.read()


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


def since(n):
    return fx.polkit_calls()[n:]


def reads():
    t.ok(h.installed(), "helper found on the bus")
    n = len(fx.polkit_calls())
    st = h.boot_state()
    t.eq(st["service"], sp.VERSION, "GetBootEntries over D-Bus")
    t.ok(any(e["title"].startswith("Windows") for e in st["entries"]), "entries over D-Bus")
    k = since(n)
    t.ok(len(k) == 1 and k[0]["action"] == sp.ACTION_READ and k[0]["interactive"] is False,
         "a read asks polkit for .read without interaction", k)
    t.ok("+GRUB_TIMEOUT=9" in h.preview_boot({"timeout": 9, "menu": True}), "PreviewBootSettings")
    t.eq(sorted(h.list_backups()), ["boot", "environment", "hostname"], "ListBackups")


def changes():
    got = []
    stop = h.subscribe(lambda what: got.append(what))
    base = sp.sha256_file(os.path.join(R, "etc/environment"))
    n = len(fx.polkit_calls())
    bk = h.set_system_env({"EDITOR": "nano"}, [], [], base)
    k = since(n)
    t.ok(bk.startswith("environment/"), "SetSystemEnvironment returns the backup", bk)
    t.ok(len(k) == 1 and k[0]["action"] == sp.ACTION_ENV and k[0]["interactive"], "plain change: .system-env with interaction", k)
    t.ok(spin(3, lambda: "SetSystemEnvironment" in got), "Changed signal after the change", got)
    base = sp.sha256_file(os.path.join(R, "etc/environment"))
    n = len(fx.polkit_calls())
    try:
        h.set_system_env({"LD_PRELOAD": "/x.so"}, [], [], base)
        t.ok(False, "risky without confirmation refused")
    except sysbus.ServiceError as e:
        t.ok(e.kind == "Invalid" and "typed confirmation" in e.message, "risky without confirmation: Invalid", e.message)
    t.eq(since(n), [], "an unconfirmed risky change never reaches polkit")
    h.set_system_env({"LD_PRELOAD": "/x.so"}, [], ["LD_PRELOAD"], base)
    k = since(n)
    t.ok(len(k) == 1 and k[0]["action"] == sp.ACTION_ENV_RISKY, "confirmed risky change: .system-env-risky", k)
    # H-32: interpreter / toolkit injection names take the same tier as LD_PRELOAD (password every time)
    base = sp.sha256_file(os.path.join(R, "etc/environment"))
    n = len(fx.polkit_calls())
    try:
        h.set_system_env({"PYTHONPATH": "/tmp/x"}, [], [], base)
        t.ok(False, "PYTHONPATH without confirmation refused")
    except sysbus.ServiceError as e:
        t.ok(e.kind == "Invalid" and "PYTHONPATH" in e.message, "PYTHONPATH without confirmation: Invalid", e.message)
    t.eq(since(n), [], "an unconfirmed PYTHONPATH never reaches polkit")
    h.set_system_env({"PYTHONPATH": "/tmp/x"}, [], ["PYTHONPATH"], base)
    k = since(n)
    t.ok(len(k) == 1 and k[0]["action"] == sp.ACTION_ENV_RISKY, "confirmed PYTHONPATH: .system-env-risky, not the cached .system-env", k)
    # C-3: only the safe data-only allow-list uses cached .system-env; all other names use .system-env-risky
    for safe_name in ("LANG", "LC_ALL", "LC_CTYPE", "TZ", "JAVA_HOME", "EDITOR", "VISUAL", "PAGER", "TERM",
                      "COLORTERM", "NO_COLOR"):
        b_now = sp.sha256_file(os.path.join(R, "etc/environment"))
        n = len(fx.polkit_calls())
        h.set_system_env({safe_name: "v"}, [], [], b_now)
        k = since(n)
        t.ok(len(k) == 1 and k[0]["action"] == sp.ACTION_ENV, "safe allow-listed %s asks .system-env" % safe_name, k)
    for prot_name, val in (("FOO", "bar"), ("CUSTOM_VAR", "1"), ("PROMPT_COMMAND", "id"),
                           ("PATH", "/usr/local/bin:/usr/bin:/bin:/opt/x")):
        b_now = sp.sha256_file(os.path.join(R, "etc/environment"))
        n = len(fx.polkit_calls())
        h.set_system_env({prot_name: val}, [], [], b_now)
        k = since(n)
        t.ok(len(k) == 1 and k[0]["action"] == sp.ACTION_ENV_RISKY,
             "non-allow-listed %s requires .system-env-risky" % prot_name, k)
    try:
        h.set_system_env({"A": "1"}, [], [], base)
        t.ok(False, "stale base")
    except sysbus.ServiceError as e:
        t.eq(e.kind, "Changed", "a file changed meanwhile: Changed")
    st = h.boot_state()
    win = [e for e in st["entries"] if e["title"].startswith("Windows")][0]
    n = len(fx.polkit_calls())
    r = h.set_boot({"default": win["value"], "timeout": 4, "menu": True, "base": st["base"]})
    k = since(n)
    t.ok(r["changed"] and len(k) == 1 and k[0]["action"] == sp.ACTION_BOOT, "SetBootSettings asks .boot", k)
    t.ok('set default="osprober-efi-0000-3846"' in rd("boot/grub/grub.cfg"), "the stand-in update-grub ran")
    hb = sp.SysProp(fixture.paths(R)).host_base()
    n = len(fx.polkit_calls())
    r = h.set_computer_name("gamer-pc", hb)
    t.ok(r["pending"] and since(n)[0]["action"] == sp.ACTION_HOST, "SetComputerName asks .hostname", r)
    t.eq(rd("etc/hostname"), "gamer-pc\n", "/etc/hostname written")
    with open(os.path.join(R, "proc/sys/kernel/hostname"), "w") as f:
        f.write("gamer-pc\n")
    n = len(fx.polkit_calls())
    t.eq(h.tidy_hosts(), True, "TidyHosts after the 'restart'")
    t.eq(since(n)[0]["action"], sp.ACTION_TIDY, "TidyHosts asks .hostname-tidy")
    first = h.list_backups()["environment"][0]["name"]
    n = len(fx.polkit_calls())
    h.restore_backup("environment", first)
    t.eq(since(n)[0]["action"], sp.ACTION_RESTORE, "RestoreBackup asks .restore")
    t.ok("EDITOR" not in rd("etc/environment"), "the first backup is back")
    n = len(fx.polkit_calls())
    r = h.set_boot({"os_prober": False, "base": h.boot_state()["base"]})
    t.ok(r["changed"] and since(n)[-1]["action"] == sp.ACTION_BOOT and not h.boot_state()["os_prober"]["in_menu"],
         "os-prober off over D-Bus: .boot, the other systems leave the menu", r["entries_after"])
    h.set_boot({"os_prober": True, "base": h.boot_state()["base"]})
    n = len(fx.polkit_calls())
    found = h.probe_others()
    k = since(n)
    t.ok([f["name"] for f in found] == ["Windows Boot Manager", "Ubuntu 26.04 LTS"] and len(k) == 1 and
         k[0]["action"] == sp.ACTION_PROBE and k[0]["interactive"], "ProbeOtherSystems asks .probe, interactive", k)
    stop()
    log = rd("var/lib/nfua-sysprop/changes.log")
    t.ok("SetSystemEnvironment" in log and "SetBootSettings" in log and "-> done" in log, "the helper logs every change")
    t.ok("/x.so" not in log and "nano" not in log, "the log has no values", log[-400:])
    t.ok('"LD_PRELOAD"' in log, "the log has the names")


def refusals():
    p = os.path.join(R, "etc/environment")
    keep = rd("etc/environment")
    log_before = rd("var/lib/nfua-sysprop/changes.log")
    for verdict, kind in (("no", "NotAuthorized"), ("dismissed", "Dismissed")):
        fx.polkit(**{"system-env": verdict})
        try:
            h.set_system_env({"TZ": "UTC"}, [], [], sp.sha256_file(p))
            t.ok(False, "polkit %s refuses safe env" % verdict)
        except sysbus.ServiceError as e:
            t.eq(e.kind, kind, "polkit %s on system-env -> %s" % (verdict, kind))
        fx.polkit(**{"system-env-risky": verdict})
        try:
            h.set_system_env({"X": "1"}, [], [], sp.sha256_file(p))
            t.ok(False, "polkit %s refuses non-allow-listed env" % verdict)
        except sysbus.ServiceError as e:
            t.eq(e.kind, kind, "polkit %s on system-env-risky -> %s" % (verdict, kind))
    fx.polkit(boot="no")
    try:
        h.set_boot({"timeout": 5, "menu": True, "base": h.boot_state()["base"]})
        t.ok(False, "boot refused")
    except sysbus.ServiceError as e:
        t.eq(e.kind, "NotAuthorized", "boot refused by polkit")
    fx.polkit()
    t.eq(rd("etc/environment"), keep, "nothing changed by refusals")
    try:
        h.set_system_env({"BAD NAME": "1"}, [], [], sp.sha256_file(p))
        t.ok(False, "bad name")
    except sysbus.ServiceError as e:
        t.ok(e.kind == "Invalid" and "not allowed" in e.message, "bad name -> Invalid with the reason", e.message)
    try:
        h.set_system_env({"PATH\n": "/usr/bin:/bin"}, [], [], sp.sha256_file(p))
        t.ok(False, "newline in name")
    except sysbus.ServiceError as e:
        t.eq(e.kind, "Invalid", "trailing newline in env name refused over D-Bus")
    try:
        h.call("NoSuchMethod")
        t.ok(False, "unknown method")
    except sysbus.ServiceError as e:
        t.ok(e.kind in ("Bus", "Invalid"), "unknown method refused", e.kind)
    t.eq(rd("var/lib/nfua-sysprop/changes.log"), log_before,
         "X-2: pre-auth refusals (polkit/invalid) are not appended to changes.log")


CLIENT = r"""
import os, sys
sys.path.insert(0, %r)
import sysbus, spservice as sp
h = sysbus.Helper()
try:
    h.boot_state(); print("read-ok")
except sysbus.ServiceError as e:
    print("read", e.kind)
try:
    h.probe_others(); print("probe-ok")
except sysbus.ServiceError as e:
    print("probe", e.kind)
try:
    h.set_system_env({"FROM_CLAUDE": "1"}, [], [], sp.sha256_file(os.path.join(os.environ["NFUA_SYSPROP_ROOT"], "etc/environment")))
    print("change-ok")
except sysbus.ServiceError as e:
    print("change", e.kind)
"""


def claude_gate():
    n = len(fx.polkit_calls())
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))}
    for k, v in (("CLAUDE_AGENT_SDK_VERSION", "1.0"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
        env = dict(clean, **{k: v})
        out = subprocess.run([sys.executable, "-c", CLIENT % ROOT], env=env, capture_output=True, text=True, timeout=30).stdout
        t.ok("read-ok" in out, "an agent process (%s) may read" % k, out)
        t.ok("change AutomationSession" in out, "an agent process (%s) may not change" % k, out)
        t.ok("probe AutomationSession" in out, "an agent process (%s) may not run os-prober either" % k, out)
    t.ok(all(x["action"] == sp.ACTION_READ for x in since(n)), "polkit never asked for the refused change", since(n))
    wrapper = "import os, subprocess, sys; env = {k: v for k, v in os.environ.items() if not k.startswith(('CLAUDE', 'ANTIGRAVITY_', 'AGY_'))}; " \
              "print(subprocess.run([sys.executable, '-c', %r], env=env, capture_output=True, text=True).stdout)" % (CLIENT % ROOT)
    out = subprocess.run([sys.executable, "-c", wrapper], env=dict(clean, CLAUDECODE="1"), capture_output=True,
                         text=True, timeout=30).stdout
    t.ok("change AutomationSession" in out, "a clean child of a Claude process may not change either", out)
    t.ok("FROM_CLAUDE" not in rd("etc/environment"), "nothing written from a Claude process")
    t.ok("refused (automation session" not in rd("var/lib/nfua-sysprop/changes.log"),
         "X-2: pre-auth automation refusal is not appended to changes.log")
    # the window's own gate
    probe = "import sysbus; print(repr(sysbus.gate()))"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_", "NFUA_SYSPROP_"))}
    out = subprocess.run([sys.executable, "-c", probe], env=dict(env, CLAUDE_X="1"), cwd=ROOT, capture_output=True,
                         text=True).stdout
    t.ok("harness" in out, "window gate inside the harness without stand-ins", out)
    env2 = {k: v for k, v in env.items() if k not in ("NFUA_NO_BUS", "NFUA_HIDDEN_DISPLAY", "NFUA_COMMON_RESTART_TEST",
                                                      "NFUA_HARNESS")}
    for k, v in (("CLAUDE_X", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
        out = subprocess.run([sys.executable, "-c", probe], env=dict(env2, **{k: v}), cwd=ROOT, capture_output=True,
                             text=True).stdout
        t.ok("automation session" in out, "window gate with %s variable" % k, out)
    out = subprocess.run([sys.executable, "-c", probe], env=dict(env2, NFUA_SYSPROP_READONLY="1"), cwd=ROOT,
                         capture_output=True, text=True).stdout
    t.ok("Read-only" in out, "window gate with $NFUA_SYSPROP_READONLY", out)
    out = subprocess.run([sys.executable, "-c", "import sysbus; print(sysbus.Helper().installed())"], env=env,
                         cwd=ROOT, capture_output=True, text=True).stdout
    t.eq(out.strip(), "False", "inside the harness the real system bus is never asked")


def stand_ins():
    hn = sysbus.Hostnamed()
    t.eq(hn.pretty(), "", "pretty hostname read (empty)")
    hn.set_pretty("Alice's PC")
    t.eq(hn.pretty(), "Alice's PC", "SetPrettyHostname")
    c = [x for x in fx.stand_in_calls() if x["service"] == "hostnamed"][-1]
    t.ok(c["interactive"] is True, "hostnamed asked with interaction allowed", c)
    td = sysbus.Timedated()
    st = td.state()
    t.eq((st["LocalRTC"], st["NTP"], st["Timezone"]), (True, True, "Europe/Example"), "timedated read (local RTC)")
    td.set_local_rtc(False)
    c = [x for x in fx.stand_in_calls() if x["service"] == "timedated"][-1]
    t.ok(c["local_rtc"] is False and c["fix_system"] is False and c["interactive"] is True,
         "SetLocalRTC(false, keep the system clock, interactive)", c)
    t.eq(td.state()["LocalRTC"], False, "the clock now keeps UTC")
    fx.polkit(**{"set-local-rtc": "no"})
    try:
        td.set_local_rtc(True)
        t.ok(False, "refused SetLocalRTC")
    except sysbus.ServiceError as e:
        t.eq(e.kind, "NotAuthorized", "a refused SetLocalRTC -> NotAuthorized")
    fx.polkit()
    td.set_local_rtc(True)
    s = sysbus.Systemd()
    p = s.props("nightly-backup.timer", ("Unit", "Timer"))
    t.ok(p["ActiveState"] == "active" and p["NextElapseUSecRealtime"] > 0, "system timer properties", p)
    u = sysbus.Systemd(user=True)
    q = u.props("cloud-backup.service", ("Unit", "Service"))
    t.eq((q["ActiveState"], q["Result"]), ("inactive", "success"), "user service properties")
    s.start("nightly-backup.service")
    c = [x for x in fx.stand_in_calls() if x.get("method") == "StartUnit"][-1]
    t.ok(c["service"] == "systemd-system" and c["interactive"], "StartUnit on the system manager, interactive", c)
    t.ok(spin(3, lambda: s.props("nightly-backup.service")["ActiveState"] == "inactive"), "the run ends")
    fx.polkit(**{"manage-units": "no"})
    try:
        s.start("nightly-backup.service")
        t.ok(False, "refused StartUnit")
    except sysbus.ServiceError as e:
        t.eq(e.kind, "NotAuthorized", "a refused StartUnit -> NotAuthorized")
    fx.polkit()
    try:
        s.props("no-such.service")
        t.ok(False, "no such unit")
    except sysbus.ServiceError as e:
        t.eq(e.kind, "Bus", "an unknown unit is an error")


def names():
    """H-02: the helper owns, serves and asks polkit only for the new name / ids; the old name, object
    path and error prefix are retired; the client calls only the new name; main() asks the bus for the
    new name only."""
    c = h.bus.conn()
    old = "org." + "win10shell"

    def owned(name):
        return c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                           GLib.Variant("(s)", (name,)), GLib.VariantType("(b)"), 0, 5000, None).unpack()[0]
    t.ok(owned(sp.BUS_NAME) and not owned(old + ".SysProp1"), "the helper owns io.github.nfuaos.SysProp1 only")
    t.eq(h.target(again=True), sysbus.Helper.NEW, "the client calls the new name")
    t.ok(not hasattr(sysbus.Helper, "OLD") and not any(k.startswith("OLD_") for k in vars(sp)),
         "no old-name fallback in the client, no old names in the helper")
    try:
        h.bus.call(sp.BUS_NAME, "/org/win10shell/SysProp1", old + ".SysProp1", "GetBootEntries", None, "(s)", errors=sp.ERR)
        t.ok(False, "the old object path / interface is not served")
    except sysbus.ServiceError:
        t.ok(True, "the old object path / interface is not served")

    class OldOnly:                                   # a bus where only the old name is there
        calls = []

        def has(self, name):
            return name == old + ".SysProp1"

        def call(self, *a, **kw):
            self.calls.append(a[:3] + (kw.get("errors"),))
            return ('{"service": "1.0"}',)
    helper = sysbus.Helper(OldOnly())
    t.ok(not helper.installed(), "an old-name-only helper does not count as installed (no fallback)")
    helper.call("GetBootEntries")
    t.eq(OldOnly.calls[-1], sysbus.Helper.NEW, "... and the client still calls only the new name")
    src = open(os.path.join(ROOT, "service", "spservice.py")).read()
    t.ok(old not in src, "the helper's source names no old bus name, path, interface or action id")
    asked = []
    real = (Gio.bus_own_name_on_connection, Gio.bus_get_sync, GLib.MainLoop, GLib.timeout_add_seconds,
            sp.Service, sp.SysProp, sp.PolkitAuthority, sp.os.geteuid)

    class Loop:
        def run(self):
            pass

        def quit(self):
            pass
    try:
        Gio.bus_own_name_on_connection = lambda conn, name, *a: asked.append(name) or len(asked)
        Gio.bus_get_sync = lambda *a: object()
        GLib.MainLoop = Loop
        GLib.timeout_add_seconds = lambda *a: 1
        sp.Service = lambda *a, **k: type("S", (), {"idle_check": lambda self: False})()
        sp.SysProp = sp.PolkitAuthority = lambda *a, **k: None
        sp.os.geteuid = lambda: 0
        rc = sp.main()
    finally:
        (Gio.bus_own_name_on_connection, Gio.bus_get_sync, GLib.MainLoop, GLib.timeout_add_seconds,
         sp.Service, sp.SysProp, sp.PolkitAuthority, sp.os.geteuid) = real
    t.eq((rc, asked), (0, [sp.BUS_NAME]), "the helper's main() requests only the new bus name")


def recovers():
    """H-28: nothing about the helper is kept for good. A no from installed() is asked again (a window
    opened before the install or during the root step's bus reload sees the helper later), a yes is
    dropped when a call finds the name gone, the same client works again after the helper left and a
    new one owns the name (idle exit, retire step), and a closed connection is made again."""
    import types

    class Flaky:                                     # a bus whose helper comes and goes
        def __init__(self):
            self.there = False
            self.asked = 0

        def has(self, name):
            self.asked += 1
            return self.there and name == sp.BUS_NAME

        def call(self, *a, **kw):
            if not self.there:
                raise sysbus.ServiceError("NotInstalled", "org.freedesktop.DBus.Error.ServiceUnknown")
            return ('{"service": "1.0"}',)
    fb = Flaky()
    hh = sysbus.Helper(fb)
    t.ok(not hh.installed(), "not there yet: no")
    fb.there = True
    t.ok(hh.installed(), "installed later: the next ask says yes (a no is never kept)")
    n = fb.asked
    t.ok(hh.installed() and fb.asked == n, "a yes is kept (no bus round trip per ask)")
    fb.there = False
    try:
        hh.call("GetBootEntries")
        t.ok(False, "a call to a vanished helper fails")
    except sysbus.ServiceError as e:
        t.eq(e.kind, "NotInstalled", "a call to a vanished helper: NotInstalled")
    t.ok(not hh.installed() and fb.asked == n + 1, "... and the kept yes is dropped: installed() asks the bus again")
    fb.there = True
    t.ok(hh.installed(), "... and finds it once it is back")
    import app
    fb2 = Flaky()
    win = types.SimpleNamespace(helper=sysbus.Helper(fb2), _helper=None)       # _helper: the old cache
    t.ok(not app.App.helper_installed(win), "window: not installed at first")
    fb2.there = True
    t.ok(app.App.helper_installed(win), "window: the helper installed meanwhile is seen without a restart")
    # for real on the private bus: the helper leaves, the same client fails cleanly, a new owner serves it
    c = sysbus.Helper()
    t.ok(c.installed() and c.boot_state()["service"] == sp.VERSION, "a client talks to the first helper")
    fx.svc.terminate()
    fx.svc.wait(10)
    try:
        c.boot_state()
        t.ok(False, "the helper left: the call fails")
    except sysbus.ServiceError as e:
        t.eq(e.kind, "NotInstalled", "the helper left: NotInstalled (ServiceUnknown / NameHasNoOwner)")
    t.ok(not c.installed(), "the helper left: installed() says no")
    fx.start_service()
    t.ok(c.installed(), "a new helper owns the name: the same client sees it")
    t.eq(c.boot_state()["service"], sp.VERSION, "... and its next call reaches the new owner")
    got = []
    stop = c.subscribe(lambda what: got.append(what))
    base = sp.sha256_file(os.path.join(R, "etc/environment"))
    c.set_system_env({"PAGER": "less"}, [], [], base)
    t.ok(spin(3, lambda: "SetSystemEnvironment" in got), "the Changed signal comes from the new owner", got)
    stop()
    # the connection itself: closed (the bus went away) -> made again on the next call
    old = c.bus.conn()
    old.close_sync(None)
    t.eq(c.boot_state()["service"], sp.VERSION, "a closed connection is made again on the next call")
    t.ok(c.bus.conn() is not old and not c.bus.conn().is_closed(), "... a new, open connection")


def idle():
    f2 = fixture.start(os.path.join(work, "idle"), idle=1, extra_services=False)
    try:
        f2.svc.wait(8)
        t.ok(True, "the helper leaves after its idle time")
    except subprocess.TimeoutExpired:
        t.ok(False, "the helper leaves after its idle time")
    f2.stop()


def busy():
    """Audit H5: at most sp.MAX_CALLS calls at once (one thread each); the rest get ...Error.Busy at once,
    and the slots come back when the calls end."""
    conn = Gio.DBusConnection.new_for_address_sync(
        fx.address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)
    fx.polkit(delay=2.0)
    got = []

    def done(c, res, _d):
        try:
            c.call_finish(res)
            got.append("ok")
        except GLib.Error as e:
            got.append(Gio.DBusError.get_remote_error(e) or e.message)
    n = sp.MAX_CALLS + 4
    for _ in range(n):
        conn.call(sp.BUS_NAME, sp.OBJ, sp.IFACE, "GetBootEntries", None, GLib.VariantType("(s)"),
                  Gio.DBusCallFlags.NONE, 30000, None, done, None)
    spin(1.0, lambda: len(got) >= 4)
    early = list(got)
    t.eq(early, [sp.ERR + "Busy"] * 4, "%d calls at once: the 4 beyond %d get Busy at once" % (n, sp.MAX_CALLS), early)
    spin(15, lambda: len(got) >= n)
    t.eq(got.count("ok"), sp.MAX_CALLS, "the first %d calls finish normally" % sp.MAX_CALLS, got)
    fx.polkit()
    t.eq(h.boot_state()["service"], sp.VERSION, "after they end the helper takes calls again (slots released)")
    conn.close_sync(None)


def mitigations_bus():
    gpath = os.path.join(R, "etc/default/grub")
    with open(gpath, "w") as f:
        f.write(rd("etc/default/grub").replace(" mitigations=off", ""))
    n = len(fx.polkit_calls())
    st = h.mitigations()
    t.eq((st["service"], st["current_boot"], st["next_boot"]), (sp.VERSION, True, True), "GetMitigations over D-Bus")
    t.eq(since(n)[0]["action"], sp.ACTION_READ, "GetMitigations asks .read without interaction")
    got = []
    stop = h.subscribe(lambda what: got.append(what))
    n = len(fx.polkit_calls())
    res = h.set_mitigations(False, st["base"])
    k = since(n)
    t.ok(res["changed"] and k[-1]["action"] == sp.ACTION_MITIGATIONS and k[-1]["interactive"],
         "SetMitigations asks .mitigations interactively", k)
    t.ok(spin(3, lambda: "SetMitigations" in got), "Changed signal emitted for SetMitigations", got)
    t.ok(os.path.exists(os.path.join(R, "etc/default/grub.d/60-nfua-mitigations.cfg")), "60-nfua-mitigations.cfg exists")
    fx.polkit(mitigations="no")
    try:
        h.set_mitigations(True, res["state"]["base"])
        t.ok(False, "refused SetMitigations")
    except sysbus.ServiceError as e:
        t.eq(e.kind, "NotAuthorized", "polkit refusal -> NotAuthorized")
    fx.polkit()
    # CLI --mitigations --json and --set-mitigations on/off
    env_ok = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))}
    out = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--mitigations", "--json"],
                         env=env_ok, capture_output=True, text=True, timeout=15)
    t.eq((out.returncode, json.loads(out.stdout)["next_boot"]), (0, False), "CLI --mitigations --json reads next_boot=False")
    out2 = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--set-mitigations", "on"],
                          env=env_ok, capture_output=True, text=True, timeout=15)
    t.eq(out2.returncode, 0, "CLI --set-mitigations on succeeds outside Claude session", out2.stderr)
    t.ok(not os.path.exists(os.path.join(R, "etc/default/grub.d/60-nfua-mitigations.cfg")), "CLI removed 60-nfua-mitigations.cfg")
    for k, v in (("CLAUDECODE", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
        out_claude = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--set-mitigations", "off"],
                                    env=dict(env_ok, **{k: v}), capture_output=True, text=True, timeout=15)
        t.ok(out_claude.returncode == 1 and "automation" in out_claude.stderr,
             "CLI --set-mitigations refused in agent session (%s)" % k)
    stop()


for fn in (reads, changes, refusals, claude_gate, stand_ins, names, recovers, mitigations_bus, busy, idle):
    t.section(fn)
fx.stop()
t.eq(fixture.host_checks(), before, "the real files did not change")
sys.exit(t.finish())
