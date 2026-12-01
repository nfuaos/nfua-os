"""NFUA Firewall state, rules, and command-line summary (no Qt).

The state comes from the root service (io.github.nfuaos.Firewall1 on the system bus, read action:
no prompt; the old bus name is retired, H-02: never called). Before the service is installed, what any user may read is shown (ufw.conf,
/etc/default/ufw, the application profiles); ufw's rules files are root-only.

Stand-in (tests): $NFUA_FIREWALL_BUS_ADDRESS names a private bus with the stand-in service.
Inside a test harness without it the system bus is refused outright."""

import configparser
import ipaddress
import json
import os
import re
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "service"))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import wire                                  # noqa: E402  (the app's names, the library)
import fwservice as fs                       # noqa: E402  (pure parts only; nothing here runs as root)

import gi                                    # noqa: E402
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib          # noqa: E402

READ_TIMEOUT = 30000
AUTH_TIMEOUT = 10 * 60 * 1000                # polkit's dialog waits for the user
PROFILE_WORDS = {"private": "Private", "public": "Public"}
ACTION_WORDS = {"allow": "Allow", "deny": "Block", "reject": "Block (reject)", "limit": "Allow (rate-limited)"}
STATUS_WORDS = {"active": "", "disabled": "", "waiting": "no network of this type is connected",
                "missing": "removed outside this window: Disable and Enable it to make it again",
                "stale": "the networks changed: Disable and Enable it to apply it again"}
DEFAULT_TRUSTED = ()           # (name, address) pairs the Turn on dialog offers to trust: settings "trusted_hosts"


class BusRefused(Exception):
    pass


class ServiceError(Exception):
    """kind: NotInstalled, NotAuthorized, Dismissed, AutomationSession, Invalid, Failed, NoReply, Bus, Refused."""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
        self.message = message


def stand_in():
    return wire.env("BUS_ADDRESS") or None


def in_harness():
    return bool(wire.harness_markers())


def gate():
    """None when the window may send a change, else the reason. The stand-in service (tests)
    always may. The real one: never from an automation session (marker variables), never with
    $NFUA_FIREWALL_READONLY, never inside a test harness. The service checks the tree again."""
    if stand_in():
        return None
    if wire.env("READONLY"):
        return "read-only mode ($NFUA_FIREWALL_READONLY): nothing is changed"
    if in_harness():
        return "inside a test harness only the stand-in service may be changed"
    if automation.in_environ():
        return AUTOMATION_GATE
    return None


from nfua_common import automation, paths as _paths      # noqa: E402
AUTOMATION_GATE = ("Started from a %s: this window only "
                   "shows the firewall. To change something, open NFUA Firewall from the Start menu, the "
                   "Control Panel or the Run box (firewall.cpl, or wf.msc for the advanced settings)."
                   % automation.label())
SERVICE_NAME = "nfua-firewall-service"
# the installed root service: this PC's copy (/usr/local/libexec/nfua-firewall/, install.py --helper) or the
# package's (/usr/libexec/nfua/) on NFUA OS; the library tells which layout this is (plan 3.3, blocker 5)
SERVICE_COPY = _paths.helper_path("firewall", SERVICE_NAME)


def service_outdated(installed=SERVICE_COPY, repo=os.path.join(HERE, "service", "fwservice.py")):
    """True when the installed root service differs from this folder's copy (install.py --helper refreshes it;
    nothing is ever loaded from the app folder by root). None when it is not installed (a copy under
    the old name only is not installed: its bus name is retired)."""
    import hashlib
    try:
        with open(installed, "rb") as a, open(repo, "rb") as b:
            return hashlib.sha256(a.read()).digest() != hashlib.sha256(b.read()).digest()
    except OSError:
        return None


def _v(value):
    if isinstance(value, bool):
        return GLib.Variant("b", value)
    if isinstance(value, (list, tuple)):
        return GLib.Variant("as", [str(x) for x in value])
    return GLib.Variant("s", str(value))


def rule_variant(fields):
    return {k: _v(v) for k, v in fields.items()}


class Client:
    """The root service, over D-Bus. Thread-safe (Gio connections are); connects lazily."""

    def __init__(self, address=None):
        self.address = address or stand_in()
        self._conn = None
        self._lock = threading.Lock()

    def names(self):
        """The service's names (bus name, object, interface, error prefix): always the new ones (the
        old bus name is retired, H-02: never called, never a fallback)."""
        return fs.BUS_NAME, fs.OBJ, fs.IFACE, fs.ERR

    @property
    def fake(self):
        return self.address is not None

    def conn(self):
        with self._lock:
            if self._conn is not None and not self._conn.is_closed():
                return self._conn
            if self.address:
                self._conn = Gio.DBusConnection.new_for_address_sync(
                    self.address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                    Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
            else:
                if in_harness():
                    raise BusRefused("inside a test harness the real system bus is not used")
                self._conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            return self._conn

    def _bus(self, method, args, out):
        c = self.conn()
        r = c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", method,
                        args, GLib.VariantType(out), Gio.DBusCallFlags.NONE, 5000, None)
        return r.unpack()[0]

    def installed(self):
        """True when the service runs or the bus can start it."""
        try:
            if self._bus("NameHasOwner", GLib.Variant("(s)", (fs.BUS_NAME,)), "(b)"):
                return True
            return fs.BUS_NAME in self._bus("ListActivatableNames", None, "(as)")
        except (GLib.Error, BusRefused):
            return False

    def call(self, method, params=None, out="(s)", timeout=None, interactive=False):
        try:
            c = self.conn()
        except BusRefused as e:
            raise ServiceError("Refused", str(e))
        except GLib.Error as e:
            raise ServiceError("Bus", e.message)
        flags = Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION if interactive else Gio.DBusCallFlags.NONE
        bus_name, obj, iface, _err = self.names()
        try:
            r = c.call_sync(bus_name, obj, iface, method, params,
                            GLib.VariantType(out) if out else None, flags,
                            timeout or (AUTH_TIMEOUT if interactive else READ_TIMEOUT), None)
        except GLib.Error as e:
            name = Gio.DBusError.get_remote_error(e) or ""
            Gio.DBusError.strip_remote_error(e)
            msg = e.message
            if name.startswith(fs.ERR):
                raise ServiceError(name[len(fs.ERR):], msg)
            if name in ("org.freedesktop.DBus.Error.ServiceUnknown", "org.freedesktop.DBus.Error.NameHasNoOwner"):
                raise ServiceError("NotInstalled", "the firewall service is not installed (install.py --helper)")
            if name == "org.freedesktop.DBus.Error.NoReply" or "Timeout" in name:
                raise ServiceError("NoReply", msg)
            raise ServiceError("Bus", msg)
        return r.unpack()[0] if (r is not None and out) else None

    # reads
    def state(self):
        return json.loads(self.call("GetState"))

    def ruleset(self):
        return self.call("GetRuleset")

    def export(self):
        return self.call("ExportPolicy")

    # changes (each one: polkit asks the user)
    def add_rule(self, fields):
        return self.call("AddRule", GLib.Variant("(a{sv})", (rule_variant(fields),)), interactive=True)

    def update_rule(self, rid, fields):
        return self.call("UpdateRule", GLib.Variant("(sa{sv})", (rid, rule_variant(fields))), interactive=True)

    def set_rules_enabled(self, ids, on):
        return self.call("SetRulesEnabled", GLib.Variant("(asb)", (list(ids), bool(on))), out=None, interactive=True)

    def delete_rules(self, ids):
        return self.call("DeleteRules", GLib.Variant("(as)", (list(ids),)), out=None, interactive=True)

    def set_allowed_app(self, key, private, public):
        return self.call("SetAllowedApp", GLib.Variant("(sbb)", (key, bool(private), bool(public))), out=None,
                         interactive=True)

    def set_enabled(self, on, add_first=()):
        return self.call("SetEnabled", GLib.Variant("(baa{sv})", (bool(on), [rule_variant(f) for f in add_first])),
                         out=None, interactive=True)

    def set_block_all(self, profile, on):
        return self.call("SetBlockAll", GLib.Variant("(sb)", (profile, bool(on))), out=None, interactive=True)

    def set_network_category(self, iface, category):
        return self.call("SetNetworkCategory", GLib.Variant("(ss)", (iface, category)), out=None, interactive=True)

    def set_logging(self, level):
        return self.call("SetLogging", GLib.Variant("(s)", (level,)), out=None, interactive=True)

    def set_file_sharing(self, on):
        return self.call("SetFileSharing", GLib.Variant("(b)", (bool(on),)), out=None, interactive=True)

    def get_file_sharing(self):
        return self.call("GetFileSharing", out="(b)")

    def set_vpn_kill_switch(self, on, options=None):
        opts = rule_variant(options or {})
        return self.call("SetVpnKillSwitch", GLib.Variant("(ba{sv})", (bool(on), opts)), out=None, interactive=True)

    def get_vpn_kill_switch(self):
        return json.loads(self.call("GetVpnKillSwitch"))

    def update_app_profile(self, name, ports):
        return self.call("UpdateAppProfile", GLib.Variant("(ss)", (name, ports)), out=None, interactive=True)

    def restore_defaults(self):
        return self.call("RestoreDefaults", None, interactive=True)

    def import_policy(self, text):
        return self.call("ImportPolicy", GLib.Variant("(s)", (text,)), interactive=True)

    def subscribe(self, fn):
        """fn(what) on every Changed signal (the GLib main context Qt runs). Returns a stop function."""
        try:
            c = self.conn()
        except (BusRefused, GLib.Error):
            return lambda: None
        _bus_name, obj, iface, _err = self.names()
        sid = c.signal_subscribe(None, iface, "Changed", obj, None, Gio.DBusSignalFlags.NONE,
                                 lambda *a: fn(a[5].unpack()[0]))

        def stop():
            try:
                c.signal_unsubscribe(sid)
            except Exception:
                pass
        return stop


# --------------------------------------------------------------------------- without the service
def fallback_state(paths=None, note=""):
    """What an ordinary user can read: on/off, defaults, application profiles, interfaces."""
    paths = paths or fs.Paths()
    conf = fs.read_kv(os.path.join(paths.etc_ufw, "ufw.conf"))
    dflt = fs.read_kv(paths.default_ufw)
    nets = fs.interfaces(paths)
    return {"service": None, "enabled": conf.get("ENABLED", "no") == "yes",
            "status": "active" if conf.get("ENABLED") == "yes" else "inactive", "logging": conf.get("LOGLEVEL", "low"),
            "defaults": {"incoming": dflt.get("DEFAULT_INPUT_POLICY", "DROP").lower(),
                         "outgoing": dflt.get("DEFAULT_OUTPUT_POLICY", "ACCEPT").lower(),
                         "routed": dflt.get("DEFAULT_FORWARD_POLICY", "DROP").lower()},
            "ipv6": dflt.get("IPV6", "yes") == "yes",
            "networks": [dict(n, category="public") for n in nets], "categories": {n["name"]: "public" for n in nets},
            "rules": None, "builtin": [], "profiles": fs.read_profiles(paths),
            "block_all": {"private": False, "public": False},
            "kill_switch": {"active": False, "allow_lan": True, "vpn_name": "", "interfaces": [], "endpoints": [],
                            "was_enabled": False},
            "note": note or "the rules need the firewall service (install.py --helper): /etc/ufw/user.rules is root-only"}


def read_state(client):
    """(state, error kind or None). Falls back to what a user can read when the service is not there."""
    try:
        return client.state(), None
    except ServiceError as e:
        return fallback_state(note="%s (%s)" % (e.message, e.kind)), e.kind


# --------------------------------------------------------------------------- networks
def ip_json(*args):
    try:
        p = subprocess.run(["ip", "-j"] + list(args), capture_output=True, text=True, timeout=5)
        return json.loads(p.stdout or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def network_info():
    """Interfaces with IPv4 networks and the default gateway (no root needed)."""
    if wire.env("NETINFO"):                              # tests: a stand-in
        with open(wire.env("NETINFO")) as f:
            return json.load(f)
    out = {}
    for link in ip_json("addr"):
        name = link.get("ifname")
        if not name or name == "lo":
            continue
        nets = []
        for a in link.get("addr_info", []):
            if a.get("family") == "inet":
                nets.append(str(ipaddress.ip_interface("%s/%s" % (a["local"], a["prefixlen"])).network))
        out[name] = {"name": name, "networks": nets, "addresses": [a["local"] for a in link.get("addr_info", [])
                                                                    if a.get("family") == "inet"],
                     "state": link.get("operstate", "")}
    gw = {}
    for r in ip_json("route", "show", "default"):
        if r.get("dev"):
            gw[r["dev"]] = r.get("gateway", "")
    for n, i in out.items():
        i["gateway"] = gw.get(n, "")
    return out


def private_lan(state, info=None):
    """(interface, network) of the first connected private network, else (None, None)."""
    info = info if info is not None else network_info()
    for n in state.get("networks", []):
        if n.get("category") == "private" and n.get("state") == "up":
            nets = info.get(n["name"], {}).get("networks", [])
            return n["name"], (nets[0] if nets else None)
    return None, None


# --------------------------------------------------------------------------- what listens
SS_RE = re.compile(r'^(\S+)\s+\S+\s+\d+\s+\d+\s+(\S+):(\d+|\*)\s+\S+(?:\s+users:\(\((.*)\)\))?')


def listeners():
    """Sockets that wait for incoming traffic: [{proto, address, port, process, pid, scope}]."""
    if wire.env("LISTENERS"):                            # tests: a stand-in file in ss's format
        with open(wire.env("LISTENERS")) as f:
            text = f.read()
    else:
        try:
            text = subprocess.run(["ss", "-H", "-l", "-n", "-t", "-u", "-p"], capture_output=True, text=True,
                                  timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            text = ""
    out = []
    seen = set()
    for line in text.splitlines():
        m = SS_RE.match(line.strip())
        if not m or m.group(3) == "*":
            continue
        proto, addr, port, users = m.group(1), m.group(2), int(m.group(3)), m.group(4) or ""
        addr = addr.strip("[]").split("%")[0]
        proc = re.findall(r'"([^"]+)",pid=(\d+)', users)
        name, pid = (proc[0][0], int(proc[0][1])) if proc else ("", None)
        try:
            ip = ipaddress.ip_address(addr) if addr not in ("*", "0.0.0.0", "::") else None
        except ValueError:
            ip = None
        if ip is not None and ip.is_loopback:
            scope = "loopback"
        elif ip is not None and ip.is_multicast:
            scope = "multicast"
        else:
            scope = "network"
        key = (proto, port, scope, name)
        if key in seen:
            continue
        seen.add(key)
        out.append({"proto": proto, "address": addr, "port": port, "process": name, "pid": pid, "scope": scope})
    return out


def ports_contain(spec, port):
    if not spec:
        return True
    for part in spec.split(","):
        a, _, b = part.partition(":")
        if int(a) <= port <= int(b or a):
            return True
    return False


def profile_ports(profiles, name):
    """[(ports, proto)] of an application profile ('51413/tcp|51413/udp')."""
    p = next((x for x in profiles if x["name"] == name), None)
    out = []
    for part in (p or {}).get("ports", "").split("|"):
        num, _, proto = part.partition("/")
        if num:
            out.append((num, proto or "any"))
    return out


def port_set(text, proto="any"):
    """Ports as a set of (proto, port or range): ufw profile ports ('1714:1764/tcp|1714:1764/udp',
    '80,443/tcp') or a rule's ports with its protocol ('1714:1764', 'any')."""
    out = set()
    for part in (text or "").split("|"):
        ports, _, pr = part.strip().partition("/")
        for pt in (pr or proto,) if (pr or proto) != "any" else ("tcp", "udp"):
            for one in ports.split(","):
                if one.strip():
                    out.add((pt.lower(), one.strip()))
    return out


def shipped_lan_profiles():
    """The LAN-only application profiles this app ships (profiles/ in the repo): {name: (title, ports)}."""
    out = {}
    for fn in sorted(os.listdir(os.path.join(HERE, "profiles"))):
        cp = configparser.RawConfigParser(strict=False, interpolation=None)
        try:
            cp.read(os.path.join(HERE, "profiles", fn), encoding="utf-8")
        except (configparser.Error, OSError, UnicodeDecodeError):
            continue
        for sec in cp.sections():
            if sec in fs.LAN_ONLY:
                out[sec] = (cp.get(sec, "title", fallback=sec), cp.get(sec, "ports", fallback=""))
    return out


def lan_profile_for(state, proto, port):
    """A request to allow exactly the ports of one of our LAN-only profiles (--allow-port any/1714-1764
    = NFUA Phone Link): ("installed", profile row) when the service lists it as LAN only,
    ("missing", title) when it is ours but not installed (or the installed service is older),
    (None, None) otherwise."""
    want = port_set(port, proto)
    if not want:
        return None, None
    for p in state.get("profiles") or []:
        if p.get("lan_only") and port_set(p.get("ports")) == want:
            return "installed", p
    for name, (title, ports) in shipped_lan_profiles().items():
        if port_set(ports) == want:
            return "missing", title
    return None, None


def rule_lets_in(rule, proto, port, profiles):
    """Does this inbound allow rule let new traffic to proto/port in (ignoring addresses)?"""
    if rule["direction"] != "in" or rule["action"] not in ("allow", "limit"):
        return False
    if rule.get("app"):
        return any(pp in (proto, "any") and ports_contain(num, port) for num, pp in profile_ports(profiles, rule["app"]))
    if rule["protocol"] not in ("any", proto):
        return False
    return ports_contain(rule.get("local_ports", ""), port)


BEFORE_RULES = {("udp", 5353): "mDNS (ufw's before.rules)", ("udp", 68): "DHCP client (ufw's before.rules)",
                ("udp", 1900): "SSDP multicast (ufw's before.rules)", ("udp", 546): "DHCPv6 client (ufw's before.rules)"}


def verdicts(state, socks, extra_rules=()):
    """For each listening socket: what turning on (or the firewall now) does to it."""
    rules = [r for r in (state.get("rules") or []) if r.get("enabled") and r.get("status") in ("active", "waiting", None)]
    rules += list(extra_rules)
    out = []
    for s in socks:
        v = dict(s)
        if s["scope"] == "loopback":
            v["verdict"], v["why"] = "not affected", "only this PC can reach it (loopback)"
        elif (s["proto"], s["port"]) in BEFORE_RULES:
            v["verdict"], v["why"] = "allowed", BEFORE_RULES[(s["proto"], s["port"])]
        else:
            hit = [r for r in rules if rule_lets_in(r, s["proto"], s["port"], state.get("profiles", []))]
            open_all = [r for r in hit if not r.get("remote_addresses")]
            if open_all:
                v["verdict"], v["why"] = "allowed", "by the rule “%s”" % open_all[0]["name"]
            elif hit:
                v["verdict"] = "blocked, except from some addresses"
                v["why"] = "allowed only from " + "; ".join(
                    "%s (“%s”)" % (", ".join(r["remote_addresses"]), r["name"]) for r in hit[:3])
            else:
                v["verdict"], v["why"] = "blocked", "no rule allows %s %d in" % (s["proto"].upper(), s["port"])
        out.append(v)
    return out


# --------------------------------------------------------------------------- Turn on: the allow list asked first
TORRENT = "Torrent Client"                         # the generic app profiles (Wave B1)
GAME_STREAMING = "Game Store Streaming"
GAME_LAN = "Game Store LAN Transfers"
TORRENT_CLIENT_CONFIG = (".config", "qBittorrent", "qBittorrent.conf")   # where the desktop's torrent client keeps its port


def torrent_client_port(home=None):
    """The listening port the desktop's torrent client is set to (its own settings file), or None."""
    home = home or os.path.expanduser("~")
    path = os.path.join(home, *TORRENT_CLIENT_CONFIG)
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    try:
        cp.read(path, encoding="utf-8")
        v = cp.get("BitTorrent", "Session\\Port", fallback="") or cp.get("Preferences", "Connection\\PortRangeMin",
                                                                          fallback="")
        return int(v) if v else None
    except (configparser.Error, ValueError, OSError):
        return None


def has_equivalent(state, fields):
    for r in state.get("rules") or []:
        if not r.get("enabled"):
            continue
        same = all(r.get(k) == fields.get(k, d) for k, d in (("direction", "in"), ("action", "allow"),
                                                              ("protocol", "any"), ("local_ports", ""),
                                                              ("remote_ports", ""), ("app", "")))
        ra = fields.get("remote_addresses", "")
        ra = [a for a in ra.split(",") if a] if isinstance(ra, str) else list(ra)
        if same and sorted(r.get("remote_addresses", [])) == sorted(ra):
            return True
    return False


def turn_on_plan(state, trusted=DEFAULT_TRUSTED, info=None, home=None):
    """The allow rules the user is asked about before the firewall turns on (design 4)."""
    iface, lan = private_lan(state, info)
    profs = {p["name"] for p in state.get("profiles", [])}
    lan_profile = ["private"] if iface else ["private", "public"]
    lan_net = None
    if lan:
        try:
            lan_net = ipaddress.ip_network(lan)
        except ValueError:
            lan_net = None
    plan = []
    port = torrent_client_port(home)
    if TORRENT in profs:
        f = {"name": TORRENT, "group": "Allowed apps", "app": TORRENT, "profiles": lan_profile,
             "description": "Incoming torrent peers (TCP and UDP %s)" % (port or "")}
        plan.append({"key": "torrent", "title": "Torrent client: incoming TCP and UDP %s from anywhere (its peers)" %
                     (port or "?"),
                     "why": "Without it other peers cannot connect to you; downloads still work, slower.",
                     "fields": f, "on": True})
    elif port:
        f = {"name": TORRENT, "group": "Allowed apps", "protocol": "any", "local_ports": str(port),
             "profiles": lan_profile}
        plan.append({"key": "torrent", "title": "Torrent client: incoming TCP and UDP %d from anywhere (its peers)" % port,
                     "why": "Without it other peers cannot connect to you.", "fields": f, "on": True})
    if lan:
        plan.append({"key": "upnp", "title": "UPnP discovery replies: incoming UDP from %s, source port 1900" % lan,
                     "why": "The torrent client's port mapping on the router and a browser's cast discovery need the "
                            "router's answers.",
                     "fields": {"name": "UPnP discovery replies", "group": "Network discovery", "protocol": "udp",
                                "remote_ports": "1900", "remote_addresses": lan, "profiles": lan_profile}, "on": True})
    for name, addr in trusted:
        try:
            inside = lan_net is not None and ipaddress.ip_address(addr) in lan_net
        except ValueError:
            inside = False
        if not inside:
            continue
        plan.append({"key": "host:" + addr, "title": "%s (%s): all incoming \u2014 the whole host, every port and "
                     "protocol" % (name, addr),
                     "why": "Everything %s starts towards this PC is let in. Nothing here waits for it today; this keeps "
                            "any future connection from it working." % name,
                     "fields": {"name": name, "group": "Trusted LAN hosts", "remote_addresses": addr,
                                "profiles": lan_profile}, "on": True})
    if GAME_STREAMING in profs and lan:
        plan.append({"key": "gamestore", "title": "Game store streaming and LAN game transfers: incoming TCP "
                     "27036-27037, 27040 and UDP 27031-27036 from %s only" % lan,
                     "why": "Only needed when another device streams games from, or copies games from, this PC.",
                     "fields": {"name": GAME_STREAMING, "group": "Allowed apps", "app": GAME_STREAMING,
                                "remote_addresses": lan, "profiles": lan_profile}, "on": False,
                     "also": {"name": GAME_LAN, "group": "Allowed apps", "app": GAME_LAN,
                              "remote_addresses": lan, "profiles": lan_profile} if GAME_LAN in profs else None})
    if lan:
        plan.append({"key": "lsd", "title": "Torrent client Local Service Discovery: incoming UDP 6771 to the multicast "
                     "group 239.192.152.143",
                     "why": "Finds peers on the same network; rarely matters at home.",
                     "fields": {"name": "Torrent Client Local Service Discovery", "group": "Allowed apps",
                                "protocol": "udp", "local_ports": "6771", "local_addresses": "239.192.152.143",
                                "profiles": lan_profile}, "on": False})
    for p in plan:
        p["exists"] = has_equivalent(state, p["fields"])
        p["commands"] = ufw_commands(state, [p["fields"]] + ([p["also"]] if p.get("also") else []))
    return plan


def ufw_commands(state, fields_list):
    """The exact ufw command lines the service will run for these rules (shown before Turn on)."""
    import shlex
    known = {x["name"] for x in state.get("profiles", [])}
    cats = state.get("categories") or {}
    present = [n["name"] for n in state.get("networks", [])]
    out = []
    for f in fields_list:
        try:
            r = fs.validate_rule(f, known)
        except fs.Invalid as e:
            out.append("(%s)" % e)
            continue
        for spec in fs.specs_for(r, cats, present):
            out.append("ufw " + " ".join(shlex.quote(a) for a in fs.argv_for(spec)[1:]))
    return out


SYSCTL_DIRS = ("/etc/sysctl.d", "/run/sysctl.d", "/usr/local/lib/sysctl.d", "/usr/lib/sysctl.d", "/lib/sysctl.d")


def _sysctl_lines(path):
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or line[0] in "#;" or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out.append((k.strip().lstrip("-").replace("/", "."), v.strip()))
    except OSError:
        pass
    return out


def sysctl_effects(ufw_conf="/etc/ufw/sysctl.conf", default_ufw="/etc/default/ufw", proc="/proc/sys",
                   sources=None):
    """What ufw's sysctl file sets whenever ufw starts (every boot while it is on, every turn on and
    reload), against the values now and every other sysctl file that names the same key."""
    import fnmatch
    import glob
    ipt = fs.read_kv(default_ufw).get("IPT_SYSCTL", ufw_conf)
    if not ipt:
        return {"file": "", "keys": []}
    if sources is None:
        sources = ["/etc/sysctl.conf"]
        for d in SYSCTL_DIRS:
            sources += sorted(glob.glob(os.path.join(d, "*.conf")))
    others = [(src, k, v) for src in sources for k, v in _sysctl_lines(src)]
    keys = []
    for k, v in _sysctl_lines(ufw_conf if ipt == "/etc/ufw/sysctl.conf" else ipt):
        try:
            with open(os.path.join(proc, k.replace(".", "/"))) as f:
                now = f.read().strip()
        except OSError:
            now = "?"
        also = [(src, ov) for src, ok, ov in others if fnmatch.fnmatchcase(k, ok)]
        keys.append({"key": k, "now": now, "ufw": v, "changes": now != v, "also": also})
    return {"file": ipt, "keys": keys}


def plan_rules(plan, chosen):
    out = []
    for p in plan:
        if p["key"] in chosen and not p.get("exists"):
            out.append(p["fields"])
            if p.get("also"):
                out.append(p["also"])
    return out


# --------------------------------------------------------------------------- rows in classic columns
def profile_text(profiles):
    if set(profiles or []) >= {"private", "public"}:
        return "All"
    return ", ".join(PROFILE_WORDS[p] for p in profiles or [])


def ports_text(rule, which, profiles=()):
    if rule.get("app") and which == "local":
        ps = profile_ports(profiles, rule["app"])
        return ", ".join(sorted({num for num, _ in ps})) or "Any"
    v = rule.get(which + "_ports", "")
    return v.replace(",", ", ") if v else "Any"


def protocol_text(rule, profiles=()):
    if rule.get("app"):
        ps = {pp.upper() for _, pp in profile_ports(profiles, rule["app"])}
        return " + ".join(sorted(ps)) or "Any"
    return {"any": "Any", "tcp": "TCP", "udp": "UDP"}.get(rule.get("protocol", "any"), rule.get("protocol", ""))


def row(rule, profiles=()):
    """One line of the Inbound / Outbound Rules list."""
    st = rule.get("status", "active")
    return {"id": rule["id"], "name": rule["name"], "group": rule.get("group", "") or "",
            "profile": profile_text(rule.get("profiles")), "enabled": "Yes" if rule.get("enabled") else "No",
            "action": ACTION_WORDS.get(rule["action"], rule["action"]),
            "program": rule.get("program") or ("Any" if not rule.get("app") else "(profile %s)" % rule["app"]),
            "local_address": ", ".join(rule.get("local_addresses") or []) or "Any",
            "remote_address": ", ".join(rule.get("remote_addresses") or []) or "Any",
            "protocol": protocol_text(rule, profiles), "local_port": ports_text(rule, "local", profiles),
            "remote_port": ports_text(rule, "remote", profiles),
            "interface": rule.get("interface") or "", "origin": rule.get("origin", ""), "status": st,
            "note": STATUS_WORDS.get(st, st), "kind": "block" if rule["action"] in ("deny", "reject") else "allow",
            "readonly": bool(rule.get("route")) or str(rule.get("id", "")).startswith(("block-all-", "killswitch-"))}


def builtin_row(b):
    return {"id": "builtin:" + b["name"], "name": b["name"], "group": "Core Networking (ufw before.rules)",
            "profile": "All", "enabled": "Yes", "action": "Allow", "program": "System",
            "local_address": "Any", "remote_address": "Any", "protocol": b["protocol"],
            "local_port": b["local_ports"] or "Any", "remote_port": b["remote_ports"] or "Any", "interface": "",
            "origin": "builtin", "status": "active", "note": "always allowed by %s (read-only)" % b["file"],
            "kind": "allow", "readonly": True}


def rows(state, direction):
    profiles = state.get("profiles", [])
    out = [row(r, profiles) for r in (state.get("rules") or []) if r["direction"] == direction]
    if direction == "in":
        out += [builtin_row(b) for b in state.get("builtin", [])]
    return out


def allowed_apps(state):
    """Allowed apps rows: every application profile, and the port rules of the group Allowed apps."""
    rules = state.get("rules") or []
    out = []
    for p in state.get("profiles", []):
        lan = p.get("lan_only", False)
        mine = [r for r in rules if r.get("app") == p["name"] and r["direction"] == "in"
                and r["action"] in ("allow", "limit") and (not r.get("remote_addresses") or
                                                           (lan and all(_private(a) for a in r["remote_addresses"])))]
        on = [r for r in mine if r.get("enabled")]
        prof = set()
        for r in on:
            prof |= set(r.get("profiles", []))
        restricted = [r for r in rules if r.get("app") == p["name"] and r.get("remote_addresses") and r.get("enabled")
                      and r not in mine]
        out.append({"key": "app:" + p["name"], "name": p["title"], "profile": p["name"], "lan_only": lan,
                    "private": "private" in prof, "public": "public" in prof, "description": p["description"],
                    "ports": p["ports"], "file": p["file"], "ours": p["ours"],
                    "restricted": [r["name"] for r in restricted], "rules": [r["id"] for r in mine]})
    for r in rules:
        if r.get("group") == "Allowed apps" and not r.get("app") and r["direction"] == "in":
            out.append({"key": "rule:" + r["id"], "name": r["name"], "profile": "",
                        "private": r.get("enabled") and "private" in r["profiles"],
                        "public": r.get("enabled") and "public" in r["profiles"],
                        "description": r.get("description") or "%s %s" % (protocol_text(r), r.get("local_ports") or ""),
                        "ports": r.get("local_ports", ""), "file": "", "ours": True, "restricted": [],
                        "rules": [r["id"]], "program": r.get("program", "")})
    out.sort(key=lambda x: x["name"].lower())
    return out


def _private(a):
    try:
        return ipaddress.ip_network(a, strict=False).is_private
    except ValueError:
        return False


def summary(state):
    """--list --json: status, profiles, networks, rules, app profiles (read-only)."""
    return {"service": state.get("service"), "enabled": state["enabled"], "status": state.get("status"),
            "logging": state.get("logging"), "defaults": state.get("defaults"), "networks": state.get("networks"),
            "block_all": state.get("block_all"), "kill_switch": state.get("kill_switch"), "note": state.get("note", ""),
            "inbound": rows(state, "in") if state.get("rules") is not None else None,
            "outbound": rows(state, "out") if state.get("rules") is not None else None,
            "allowed_apps": allowed_apps(state), "profiles": state.get("profiles")}
