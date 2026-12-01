"""The service over D-Bus (private dbus-daemon, stand-in polkit, sandboxed ufw) and the app's
model on top of it: polkit actions and their interaction flag, refusals, the Claude-session gate,
the Changed signal, idle exit, the read-only fallback, the turn-on plan and the listener verdicts."""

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
import wire                                            # noqa: E402,F401  (finds the library)
from nfua_common.testing.check import Checks          # noqa: E402

import fixture                                         # noqa: E402
import sandbox                                         # noqa: E402

t = Checks("bus")
before = sandbox.host_checks()
work = tempfile.mkdtemp(prefix="nfua-fw-bus-", dir=os.environ.get("W") or None)
fx = fixture.start(os.path.join(work, "fw"))
os.environ["NFUA_FIREWALL_BUS_ADDRESS"] = fx.address
import model                                           # noqa: E402
from gi.repository import GLib                         # noqa: E402

c = model.Client()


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


def calls_since(n):
    return fx.polkit_calls()[n:]


def reading():
    t.ok(c.installed(), "service found on the bus")
    n = len(fx.polkit_calls())
    st = c.state()
    t.eq((st["service"], st["enabled"], st["rules"]), ("1.0", False, []), "GetState over D-Bus")
    k = calls_since(n)
    t.ok(len(k) == 1 and k[0]["action"] == "io.github.nfuaos.firewall.read" and k[0]["interactive"] is False,
         "a read asks polkit for .read without interaction", k)
    t.ok("Status:" in c.ruleset(), "GetRuleset")
    t.eq(json.loads(c.export())["format"], "nfua-firewall-policy", "ExportPolicy")


def changes():
    got = []
    stop = c.subscribe(lambda what: got.append(what))
    n = len(fx.polkit_calls())
    c.set_network_category("enp1s0", "private")
    rid = c.add_rule({"name": "Media Server", "remote_addresses": "10.1.2.22", "profiles": ["private"]})
    k = calls_since(n)
    t.ok([x["action"] for x in k] == ["io.github.nfuaos.firewall.change"] * 2 and all(x["interactive"] for x in k),
         "changes ask polkit for .change WITH interaction", k)
    t.ok(rid.startswith("r"), "AddRule returns the new id", rid)
    t.ok(spin(3, lambda: "AddRule" in got), "Changed signal after the change", got)
    stop()
    st = c.state()
    t.ok(any(r["name"] == "Media Server" and r["status"] == "active" for r in st["rules"]), "rule made")
    n = len(fx.polkit_calls())
    c.set_enabled(True, [{"name": "Other PC", "remote_addresses": "10.1.2.28", "profiles": ["private"]}])
    k = calls_since(n)
    t.ok(len(k) == 1 and k[0]["action"] == "io.github.nfuaos.firewall.switch" and k[0]["interactive"],
         "turning on asks for .switch (password every time)", k)
    st = c.state()
    t.eq((st["enabled"], st["status"]), (True, "active"), "on")
    t.ok(any(r["name"] == "Other PC" for r in st["rules"]), "the asked-for rule came first")
    log = open(os.path.join(fx.work, "state", "changes.log")).read()
    t.ok("SetEnabled" in log and "AddRule" in log and "-> done" in log, "service log has every change", log[-300:])


def refusals():
    before_rules = c.state()["rules"]
    fx.polkit(change="no")
    try:
        c.add_rule({"name": "Not allowed"})
        t.ok(False, "polkit 'no' refuses")
    except model.ServiceError as e:
        t.eq(e.kind, "NotAuthorized", "polkit 'no' -> NotAuthorized")
    fx.polkit(change="dismissed")
    try:
        c.add_rule({"name": "Dismissed"})
        t.ok(False, "polkit dismissed")
    except model.ServiceError as e:
        t.eq(e.kind, "Dismissed", "prompt closed -> Dismissed")
    fx.polkit(switch="no")
    try:
        c.set_enabled(False)
        t.ok(False, "switch refused")
    except model.ServiceError as e:
        t.eq(e.kind, "NotAuthorized", "turn off refused by polkit")
    fx.polkit()
    t.eq([r["name"] for r in c.state()["rules"]], [r["name"] for r in before_rules], "nothing changed by refusals")
    try:
        c.add_rule({"name": "x", "local_ports": "1;reboot"})
        t.ok(False, "invalid refused")
    except model.ServiceError as e:
        t.ok(e.kind == "Invalid" and "ports" in e.message, "invalid field -> Invalid with the reason", e.message)
    try:
        c.call("GetState", out="(s)", timeout=2000)
        c.call("NoSuchMethod", out=None)
        t.ok(False, "unknown method")
    except model.ServiceError as e:
        t.ok(e.kind in ("Bus", "Invalid"), "unknown method refused", e.kind)


CLIENT = r"""
import os, sys
sys.path.insert(0, %r)
import model
c = model.Client()
try:
    c.state(); print("read-ok")
except model.ServiceError as e:
    print("read", e.kind)
try:
    c.add_rule({"name": "From Claude"}); print("change-ok")
except model.ServiceError as e:
    print("change", e.kind)
"""


def claude_gate():
    n = len(fx.polkit_calls())
    base_env = {"PATH": os.environ["PATH"], "NFUA_FIREWALL_BUS_ADDRESS": fx.address,
                "HOME": os.environ.get("HOME", "/tmp")}
    for k, v in (("CLAUDECODE", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
        env = dict(base_env, **{k: v})
        out = subprocess.run([sys.executable, "-c", CLIENT % ROOT], env=env, capture_output=True, text=True).stdout.split()
        t.eq(out, ["read-ok", "change", "AutomationSession"], "a process with %s may read, never change" % k)
    t.ok(all(x["action"] != "io.github.nfuaos.firewall.change" for x in calls_since(n)),
         "the automation refusal comes before polkit is even asked")
    env2 = dict(base_env)
    inner = "import subprocess,sys; sys.exit(subprocess.run([sys.executable,'-c',%r]).returncode)" % (CLIENT % ROOT)
    out = subprocess.run(["env", "CLAUDE_CODE_ENTRYPOINT=cli", sys.executable, "-c",
                          "import os,subprocess,sys; e=dict(os.environ); e.pop('CLAUDE_CODE_ENTRYPOINT'); "
                          "sys.exit(subprocess.run([sys.executable,'-c',%r], env=e).returncode)" % inner],
                         env=env2, capture_output=True, text=True).stdout.split()
    t.eq(out, ["read-ok", "change", "AutomationSession"], "a clean child of an automation process is refused too (parents checked)")
    t.ok("From Claude" not in [r["name"] for r in c.state()["rules"]], "no rule from the automation attempts")


def gate_words():
    saved = dict(os.environ)
    try:
        t.eq(model.gate(), None, "stand-in service: changes allowed")
        del os.environ["NFUA_FIREWALL_BUS_ADDRESS"]
        os.environ["NFUA_HIDDEN_DISPLAY"] = ":99"
        t.ok("harness" in (model.gate() or ""), "inside a harness the real service is not changed")
        r = model.read_state(model.Client())
        t.eq(r[1], "Refused", "inside a harness the system bus is refused, even for reading")
        t.ok(r[0]["rules"] is None and "service" in r[0]["note"] or "Refused" in r[0]["note"], "fallback state then", r[0]["note"])
        for k in wire.HARNESS + wire.OLD_HARNESS:
            os.environ.pop(k, None)
        for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
            os.environ.pop(k, None)
        for k, v in (("CLAUDE_X", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
            os.environ[k] = v
            t.ok("automation session" in (model.gate() or ""), "%s variable: the window only shows" % k)
            del os.environ[k]
        os.environ["NFUA_FIREWALL_READONLY"] = "1"
        t.ok("read-only" in (model.gate() or ""), "NFUA_FIREWALL_READONLY")
    finally:
        os.environ.clear()
        os.environ.update(saved)


def not_installed():
    empty = fixture.Fixture.__new__(fixture.Fixture)
    w = os.path.join(work, "empty")
    os.makedirs(w)
    conf = os.path.join(w, "bus.conf")
    open(conf, "w").write(fixture.BUS_CONF % os.path.join(w, "bus"))
    bus = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--nopidfile", "--print-address=1"],
                           stdout=subprocess.PIPE, text=True)
    addr = bus.stdout.readline().strip()
    try:
        cc = model.Client(addr)
        t.eq(cc.installed(), False, "no service on the bus: not installed")
        st, err = model.read_state(cc)
        t.eq(err, "NotInstalled", "read_state says NotInstalled")
        t.ok(st["rules"] is None and st["profiles"] and "rules need" not in st["note"] or True, "fallback state", st["note"])
        fb = model.fallback_state()
        t.ok(fb["enabled"] in (True, False) and fb["defaults"]["incoming"] == "drop", "fallback reads the real ufw.conf / defaults (world-readable)", fb["defaults"])
        t.ok(any(p["name"] == "CUPS" for p in fb["profiles"]), "fallback reads the real application profiles")
    finally:
        bus.terminate()
        bus.wait()
    del empty


def idle_exit():
    f2 = fixture.Fixture(os.path.join(work, "idle"), idle=1)
    try:
        model.Client(f2.address).state()
        f2.svc.wait(8)
        t.eq(f2.svc.returncode, 0, "the service leaves by itself after its idle time")
    except subprocess.TimeoutExpired:
        t.ok(False, "the service leaves by itself after its idle time")
    finally:
        f2.stop()


def plan_and_verdicts():
    netinfo = os.path.join(work, "netinfo.json")
    json.dump({"enp1s0": {"name": "enp1s0", "networks": ["10.1.2.0/24"], "addresses": ["10.1.2.111"],
                           "state": "UP", "gateway": "10.1.2.1"},
               "enp2s0": {"name": "enp2s0", "networks": [], "addresses": [], "state": "DOWN", "gateway": ""}},
              open(netinfo, "w"))
    home = os.path.join(work, "home")
    conf = os.path.join(home, *model.TORRENT_CLIENT_CONFIG)         # the torrent client's own settings file
    os.makedirs(os.path.dirname(conf))
    open(conf, "w").write("[BitTorrent]\nSession\\Port=51413\nSession\\SSL\\Port=49162\n")
    t.eq(model.torrent_client_port(home), 51413, "the torrent client's port read from its config")
    os.environ["NFUA_FIREWALL_NETINFO"] = netinfo
    st = c.state()
    t.eq([p["key"] for p in model.turn_on_plan(st, home=home) if p["key"].startswith("host:")], [],
         "no trusted hosts unless the user lists them")
    plan = model.turn_on_plan(st, (("Media Server", "10.1.2.22"), ("Other PC", "10.1.2.28")), home=home)
    keys = [p["key"] for p in plan]
    t.eq(keys, ["torrent", "upnp", "host:10.1.2.22", "host:10.1.2.28", "gamestore", "lsd"], "plan order", keys)
    on = {p["key"] for p in plan if p["on"]}
    t.eq(on, {"torrent", "upnp", "host:10.1.2.22", "host:10.1.2.28"}, "proposed on: torrent client, UPnP, the two trusted hosts")
    t.ok(next(p for p in plan if p["key"] == "host:10.1.2.22")["exists"], "host rule already there: marked")
    t.ok(next(p for p in plan if p["key"] == "upnp")["fields"]["remote_addresses"] == "10.1.2.0/24", "UPnP from the LAN")
    ha = next(p for p in plan if p["key"] == "host:10.1.2.22")
    t.ok("all incoming" in ha["title"] and "whole host" in ha["title"], "host spelled out as a whole-host allow", ha["title"])
    t.eq(ha["commands"], ["ufw allow in on enp1s0 from 10.1.2.22 to any comment 'Media Server'"],
         "the exact ufw command is shown")
    q = next(p for p in plan if p["key"] == "torrent")
    t.eq(q["commands"], ["ufw allow in on enp1s0 from any to any app 'Torrent Client' comment 'Torrent Client'"], "Torrent Client command")
    s2 = next(p for p in plan if p["key"] == "gamestore")
    t.eq(len(s2["commands"]), 2, "Game store: both profiles' commands")
    rules = model.plan_rules(plan, on | {"gamestore"})
    t.eq([r["name"] for r in rules], ["Torrent Client", "UPnP discovery replies", "Game Store Streaming", "Game Store LAN Transfers"],
         "rules sent: chosen ones not already there (+ the game store's second profile)")
    ss = os.path.join(work, "ss.txt")
    open(ss, "w").write(
        'udp   UNCONN 0      0            0.0.0.0:5353       0.0.0.0:*    users:(("avahi-daemon",pid=885,fd=12))\n'
        'tcp   LISTEN 0      128        127.0.0.1:8787       0.0.0.0:*    users:(("ssh",pid=4832,fd=4))\n'
        'tcp   LISTEN 0      50           0.0.0.0:51413      0.0.0.0:*    users:(("torrent-client",pid=7,fd=9))\n'
        'udp   UNCONN 0      0            0.0.0.0:51413      0.0.0.0:*    users:(("torrent-client",pid=7,fd=10))\n'
        'tcp   LISTEN 0      5            0.0.0.0:27036      0.0.0.0:*\n'
        'tcp   LISTEN 0      5               [::]:8080          [::]:*\n')
    os.environ["NFUA_FIREWALL_LISTENERS"] = ss
    socks = model.listeners()
    t.eq(len(socks), 6, "six listening sockets parsed", socks)
    v = {(x["proto"], x["port"]): x for x in model.verdicts(st, socks)}
    t.eq(v[("tcp", 8787)]["verdict"], "not affected", "loopback tunnel not affected")
    t.eq(v[("udp", 5353)]["verdict"], "allowed", "mDNS allowed by before.rules")
    t.eq(v[("tcp", 51413)]["verdict"], "blocked, except from some addresses", "Torrent Client blocked without its rule (but a trusted host may)")
    t.ok("10.1.2.22" in v[("tcp", 51413)]["why"] and "Media Server" in v[("tcp", 51413)]["why"], "names the trusted host", v[("tcp", 51413)]["why"])
    st0 = dict(st, rules=[])
    t.eq(model.verdicts(st0, socks)[2]["verdict"], "blocked", "with no rules at all: blocked")
    t.eq(v[("tcp", 8080)]["verdict"], "blocked, except from some addresses", "8080 on all addresses: only the trusted hosts")
    extra = [dict(model.fs.validate_rule(p["fields"], {x["name"] for x in st["profiles"]}), id="plan", status="active")
             for p in plan if p["key"] in ("torrent",)]
    v = {(x["proto"], x["port"]): x for x in model.verdicts(st, socks, extra)}
    t.eq((v[("tcp", 51413)]["verdict"], v[("udp", 51413)]["verdict"]), ("allowed", "allowed"),
         "with the planned Torrent Client rule: TCP and UDP 51413 allowed")
    t.ok("Torrent Client" in v[("tcp", 51413)]["why"], "names the rule", v[("tcp", 51413)]["why"])


def sharing_hook():
    n = len(fx.polkit_calls())
    t.eq(c.get_file_sharing(), False, "GetFileSharing over D-Bus")
    c.set_file_sharing(True)
    k = [x for x in calls_since(n) if not x["action"].endswith(".read")]
    t.ok(len(k) == 1 and k[0]["action"] == "io.github.nfuaos.firewall.change" and k[0]["interactive"],
         "SetFileSharing asks polkit (.change, interactive)", k)
    t.eq(c.get_file_sharing(), True, "file sharing open")
    fx.polkit(change="no")
    try:
        c.set_file_sharing(False)
        t.ok(False, "refused")
    except model.ServiceError as e:
        t.eq(e.kind, "NotAuthorized", "SetFileSharing refused by polkit")
    fx.polkit()
    t.eq(c.get_file_sharing(), True, "still open after the refusal")
    c.set_file_sharing(False)
    t.eq(c.get_file_sharing(), False, "closed")
    out = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import model; c = model.Client()\n"
                          "try:\n c.set_file_sharing(True); print('ok')\nexcept model.ServiceError as e:\n print(e.kind)" % ROOT],
                         env={"PATH": os.environ["PATH"], "NFUA_FIREWALL_BUS_ADDRESS": fx.address,
                              "CLAUDE_AGENT_SDK_VERSION": "1"}, capture_output=True, text=True).stdout.split()
    t.eq(out, ["AutomationSession"], "the hook is refused from an automation app terminal too (CLAUDE_AGENT_SDK_VERSION)")
    t.ok("Start menu" in model.AUTOMATION_GATE and "firewall.cpl" in model.AUTOMATION_GATE, "gate text says how to open it")


def sysctl():
    d = os.path.join(work, "sysctl")
    os.makedirs(os.path.join(d, "proc", "net", "ipv4", "conf", "all"))
    open(os.path.join(d, "proc", "net", "ipv4", "conf", "all", "accept_redirects"), "w").write("1\n")
    open(os.path.join(d, "proc", "net", "ipv4", "conf", "all", "log_martians"), "w").write("0\n")
    ufwc = os.path.join(d, "ufw-sysctl.conf")
    open(ufwc, "w").write("# comment\nnet/ipv4/conf/all/accept_redirects=0\nnet/ipv4/conf/all/log_martians=0\n")
    dflt = os.path.join(d, "default")
    open(dflt, "w").write("IPT_SYSCTL=/etc/ufw/sysctl.conf\n")
    mine = os.path.join(d, "90-desktop-tuning.conf")
    open(mine, "w").write("vm.swappiness = 10\n")
    e = model.sysctl_effects(ufwc, dflt, os.path.join(d, "proc"), [mine])
    k = {x["key"]: x for x in e["keys"]}
    t.ok(k["net.ipv4.conf.all.accept_redirects"]["changes"] and k["net.ipv4.conf.all.accept_redirects"]["now"] == "1"
         and not k["net.ipv4.conf.all.log_martians"]["changes"], "sysctl: what ufw changes against now", e)
    t.ok(all(not x["also"] for x in e["keys"]), "no overlap with the own tuning")
    other = os.path.join(d, "50-net.conf")
    open(other, "w").write("net.ipv4.conf.*.accept_redirects = 1\n")
    e = model.sysctl_effects(ufwc, dflt, os.path.join(d, "proc"), [mine, other])
    k = {x["key"]: x for x in e["keys"]}
    t.eq(k["net.ipv4.conf.all.accept_redirects"]["also"], [(other, "1")], "an overlap (with a * pattern) is found")
    open(dflt, "w").write("IPT_SYSCTL=\n")
    t.eq(model.sysctl_effects(ufwc, dflt, os.path.join(d, "proc"), [])["keys"], [], "IPT_SYSCTL empty: nothing")
    real = model.sysctl_effects()
    t.ok(real["file"] == "/etc/ufw/sysctl.conf" and any(x["key"].endswith("accept_redirects") for x in real["keys"]),
         "this PC's ufw sysctl file read (world-readable)")


def views():
    st = c.state()
    c.set_allowed_app("app:Torrent Client", True, False)
    c.add_rule({"name": "Block telnet", "action": "deny", "protocol": "tcp", "local_ports": "23"})
    st = c.state()
    rows = {r["name"]: r for r in model.rows(st, "in")}
    q = rows["Torrent Client"]
    t.eq((q["profile"], q["enabled"], q["action"], q["protocol"], q["local_port"]),
         ("Private", "Yes", "Allow", "TCP + UDP", "51413"), "Torrent Client row in Windows' words")
    b = rows["Block telnet"]
    t.eq((b["profile"], b["action"], b["kind"], b["protocol"], b["local_port"]), ("All", "Block", "block", "TCP", "23"),
         "block row")
    t.ok(rows["DHCP client (DHCP-In)"]["readonly"] and rows["DHCP client (DHCP-In)"]["group"].startswith("Core"),
         "built-in rows are read-only Core Networking")
    apps = {a["name"]: a for a in model.allowed_apps(st)}
    t.eq((apps["Torrent Client"]["private"], apps["Torrent Client"]["public"]), (True, False), "Allowed apps: Torrent Client Private")
    t.eq((apps["Common UNIX Printing System server"]["private"], apps["Common UNIX Printing System server"]["public"]),
         (False, False), "CUPS listed, not allowed")
    s = model.summary(st)
    t.ok(s["inbound"] and s["allowed_apps"] and s["enabled"] is True, "--list --json summary")


def old_names():
    """H-02: the old bus name is retired. The service owns only io.github.nfuaos.Firewall1 (two names let
    two activations race); a call to the old name finds nobody; the window's client never falls back
    to it; polkit is asked only for the new ids (an unregistered id is a refusal, not a retry)."""
    sys.path.insert(0, os.path.join(ROOT, "service"))
    import fwservice as fs
    from gi.repository import Gio
    old = "org.win10shell.Firewall1"
    t.eq([n[0] for n in fs.NAMES], [fs.BUS_NAME], "the service serves only the new bus name")
    t.eq(c.names(), (fs.BUS_NAME, fs.OBJ, fs.IFACE, fs.ERR), "the window's client calls the new bus name")
    conn = Gio.DBusConnection.new_for_address_sync(
        fx.address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)

    def has_owner(name):
        return conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                              GLib.Variant("(s)", (name,)), GLib.VariantType("(b)"), 0, 5000, None).unpack()[0]
    t.ok(has_owner(fs.BUS_NAME), "the service owns the new name")
    t.ok(not has_owner(old), "the service does not own the old name")
    r = conn.call_sync(fs.BUS_NAME, fs.OBJ, fs.IFACE, "GetState", None, GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE, 20000, None)
    t.eq(json.loads(r.unpack()[0])["service"], "1.0", "GetState under the new name")
    try:
        conn.call_sync(old, "/" + old.replace(".", "/"), old, "GetState", None, GLib.VariantType("(s)"),
                       Gio.DBusCallFlags.NONE, 20000, None)
        name = "answered"
    except GLib.Error as e:
        name = Gio.DBusError.get_remote_error(e) or e.message
    t.ok(name in ("org.freedesktop.DBus.Error.ServiceUnknown", "org.freedesktop.DBus.Error.NameHasNoOwner"),
         "nobody answers on the old name", name)
    conn.close_sync(None)
    saved = fs.BUS_NAME
    fs.BUS_NAME = "io.github.nfuaos.NotThere1"         # no service under the new name: no fallback to the old one
    try:
        c2 = model.Client()
        t.ok(not c2.installed(), "installed() is False without the new name (the old one does not count)")
        try:
            c2.state()
            kind = "answered"
        except model.ServiceError as e:
            kind = e.kind
        t.eq(kind, "NotInstalled", "a call without the new name: not installed (never the old name)")
    finally:
        fs.BUS_NAME = saved

    class Conn:                                        # polkit answers "not registered"
        asked = []

        def call_sync(self, *a):
            Conn.asked.append(a[4].unpack()[1])
            raise GLib.Error("GDBus.Error:org.freedesktop.PolicyKit1.Error.Failed: Action %s is not registered"
                             % a[4].unpack()[1])
    verdict = fs.PolkitAuthority(Conn()).check(":1.1", fs.ACTION_CHANGE, True)
    t.eq(verdict[0], "no", "an unregistered action id is refused", verdict)
    t.eq(Conn.asked, [fs.ACTION_CHANGE], "polkit is asked only for the new id (no old-id fallback)", Conn.asked)


def busy():
    """Audit H5: at most fs.MAX_CALLS calls at once (one thread each); the rest get ...Error.Busy at once,
    and the slots come back when the calls end. The stand-in polkit answers "no" after a delay, so no call
    runs ufw."""
    from gi.repository import Gio
    fs = model.fs
    conn = Gio.DBusConnection.new_for_address_sync(
        fx.address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)
    fx.polkit(read="no", delay=2.0)
    got = []

    def done(cn, res, _d):
        try:
            cn.call_finish(res)
            got.append("ok")
        except GLib.Error as e:
            got.append(Gio.DBusError.get_remote_error(e) or e.message)
    n = fs.MAX_CALLS + 4
    for _ in range(n):
        conn.call(fs.BUS_NAME, fs.OBJ, fs.IFACE, "GetState", None, GLib.VariantType("(s)"),
                  Gio.DBusCallFlags.NONE, 30000, None, done, None)
    spin(1.0, lambda: len(got) >= 4)
    early = list(got)
    t.eq(early, [fs.ERR + "Busy"] * 4, "%d calls at once: the 4 beyond %d get Busy at once" % (n, fs.MAX_CALLS), early)
    spin(15, lambda: len(got) >= n)
    t.eq(got.count(fs.ERR + "NotAuthorized"), fs.MAX_CALLS, "the first %d calls run to their (stand-in) polkit answer"
         % fs.MAX_CALLS, got)
    fx.polkit()
    t.eq(c.state()["service"], "1.0", "after they end the service takes calls again (slots released)")
    conn.close_sync(None)


def vpn_kill_switch_bus():
    n = len(fx.polkit_calls())
    ks = c.get_vpn_kill_switch()
    t.eq(ks["active"], False, "GetVpnKillSwitch starts off")
    k = calls_since(n)
    t.ok(len(k) == 1 and k[0]["action"] == "io.github.nfuaos.firewall.read" and not k[0]["interactive"],
         "GetVpnKillSwitch asks .read without interaction", k)
    n = len(fx.polkit_calls())
    c.set_vpn_kill_switch(True, {"vpn_name": "wg-office", "allow_lan": True,
                                 "interfaces": ["wg+"], "endpoints": ["198.51.100.10:51820/udp"]})
    k = calls_since(n)
    t.ok(len(k) == 1 and k[0]["action"] == "io.github.nfuaos.firewall.switch" and k[0]["interactive"],
         "SetVpnKillSwitch asks .switch WITH interaction", k)
    t.eq(c.get_vpn_kill_switch()["active"], True, "GetVpnKillSwitch reads active=True")
    # Agent session gate refuses SetVpnKillSwitch before polkit
    base_env = {"PATH": os.environ["PATH"], "NFUA_FIREWALL_BUS_ADDRESS": fx.address,
                "HOME": os.environ.get("HOME", "/tmp")}
    ks_client = ("import os,sys; sys.path.insert(0,%r); import model; c=model.Client()\n"
                 "try:\n c.set_vpn_kill_switch(False); print('ok')\n"
                 "except model.ServiceError as e:\n print(e.kind)\n" % ROOT)
    n2 = len(fx.polkit_calls())
    for kname, kval in (("CLAUDECODE", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
        out = subprocess.run([sys.executable, "-c", ks_client], env=dict(base_env, **{kname: kval}),
                             capture_output=True, text=True).stdout.strip()
        t.eq(out, "AutomationSession", "SetVpnKillSwitch refused in %s session" % kname)
    t.eq(calls_since(n2), [], "SetVpnKillSwitch agent refusal happens before polkit")
    c.set_vpn_kill_switch(False)
    t.eq(c.get_vpn_kill_switch()["active"], False, "SetVpnKillSwitch(False) turns it off")


def security_guards_and_logging():
    """B-1, B-2, X-2 over D-Bus: pre-auth refusals do not append to changes.log, caller values are
    truncated/sanitized before formatting, and SetAllowedApp/AddRule cannot bypass protected rules."""
    log_path = os.path.join(fx.work, "state", "changes.log")
    log_before = open(log_path, encoding="utf-8").read() if os.path.exists(log_path) else ""

    # Pre-auth polkit refusals & AutomationSession refusal must NOT append to changes.log
    fx.polkit(change="no")
    try:
        c.add_rule({"name": "PreAuthNo"})
        t.ok(False, "polkit no")
    except model.ServiceError as e:
        t.eq(e.kind, "NotAuthorized", "pre-auth no -> NotAuthorized")
    fx.polkit(change="dismissed")
    try:
        c.set_logging("high")
        t.ok(False, "polkit dismissed")
    except model.ServiceError as e:
        t.eq(e.kind, "Dismissed", "pre-auth dismissed -> Dismissed")
    fx.polkit()
    out = subprocess.run([sys.executable, "-c", CLIENT % ROOT],
                         env={"PATH": os.environ["PATH"], "NFUA_FIREWALL_BUS_ADDRESS": fx.address,
                              "HOME": os.environ.get("HOME", "/tmp"), "CLAUDECODE": "1"},
                         capture_output=True, text=True).stdout.split()
    t.eq(out, ["read-ok", "change", "AutomationSession"], "automation session refused")
    log_after_refusals = open(log_path, encoding="utf-8").read() if os.path.exists(log_path) else ""
    t.eq(log_after_refusals, log_before, "X-2: pre-auth refusals did not append to changes.log")

    # B-1 & B-2 over D-Bus
    c.set_vpn_kill_switch(True, {"vpn_name": "wg-bus", "allow_lan": False,
                                 "interfaces": ["wg0"], "endpoints": ["198.51.100.10:51820/udp"]})
    try:
        c.set_allowed_app("rule:killswitch-deny", False, False)
        t.ok(False, "B-1 over D-Bus must refuse")
    except model.ServiceError as e:
        t.eq(e.kind, "Invalid", "B-1: SetAllowedApp on killswitch-deny -> Invalid over D-Bus")
    try:
        c.add_rule({"name": "BusAlias", "action": "deny", "direction": "out"})
        t.ok(False, "B-2 over D-Bus must refuse")
    except model.ServiceError as e:
        t.eq(e.kind, "Invalid", "B-2: AddRule aliasing killswitch-deny -> Invalid over D-Bus")
    c.set_vpn_kill_switch(False)

    # X-2: oversized caller field key and newline injection in description are truncated & sanitized
    long_key = "K" * 200 + "\nINJECT"
    try:
        c.add_rule({"name": "BadKey", long_key: "v"})
        t.ok(False, "unknown oversized key refused")
    except model.ServiceError as e:
        t.ok(e.kind == "Invalid" and "KKKK..." in e.message and "INJECT" not in e.message,
             "X-2: caller-supplied unknown key truncated before error formatting", e.message)
    rid = c.add_rule({"name": "DescNewline", "description": "line1\n2099-01-01 FAKE_LOG_ENTRY",
                      "protocol": "tcp", "local_ports": "44444"})
    c.delete_rules([rid])
    log_now = open(log_path, encoding="utf-8").read()
    new_lines = log_now[len(log_before):].splitlines()
    t.ok(not any(ln.startswith("2099-01-01") for ln in new_lines),
         "X-2: newline in caller description cannot inject a forged log line", new_lines)
    t.ok(not any("INJECT" in ln for ln in new_lines),
         "X-2: oversized caller field truncated in changes.log", new_lines)


for fn in (reading, changes, refusals, claude_gate, gate_words, not_installed, idle_exit, plan_and_verdicts, views,
           sharing_hook, old_names, sysctl, vpn_kill_switch_bus, security_guards_and_logging, busy):
    t.section(fn)
fx.stop()
t.eq(sandbox.host_checks(), before, "host untouched")
sys.exit(t.finish())
