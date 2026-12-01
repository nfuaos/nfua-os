#!/usr/bin/python3 -I
"""nfua-firewall's root service: the one place where the firewall (ufw) is changed.

Bus-activated as root on the system bus (io.github.nfuaos.Firewall1), started by dbus-daemon when
the window calls it, gone again after 60 s without calls. Nothing resident.

Every call is decided by polkit for the caller (the admin shield):
  io.github.nfuaos.firewall.read    GetState, GetRuleset, ExportPolicy        (no prompt for the active user)
  io.github.nfuaos.firewall.change  rules, allowed apps, networks, logging    (admin password, kept 5 min)
  io.github.nfuaos.firewall.switch  on / off, block all, restore, import      (admin password every time)

The old bus name, object path, interface and polkit action ids from before the rename are retired
(audit H-02, 2026-11-26): the service owns and answers only io.github.nfuaos.Firewall1 and asks polkit
only for the io.github.nfuaos.firewall.* ids (install.py --retire-old-names removes the old bus files).
Still read: any legacy ufw profile files as its own, the legacy state folder as its start
(copied once; the old folder stays), and policy files exported under the legacy format name.
A change is also refused when the calling process or one of its parents runs with an automation
marker in its environment: an automation session may read, never change.

Requests are typed D-Bus values. Every field is checked here, the ufw argv is built here and
/usr/sbin/ufw runs with a fixed environment and no shell. The installed copy lives in
/usr/local/libexec/nfua-firewall/ (root-owned); root never runs the copy in the user's app folder.
Standard library + Gio only, so it runs as `python3 -I`.
"""

import configparser
import glob
import hashlib
import ipaddress
import json
import os
import re
import subprocess
import sys
import threading
import time

VERSION = "1.0"
BUS_NAME = "io.github.nfuaos.Firewall1"
OBJ = "/io/github/nfuaos/Firewall1"
IFACE = BUS_NAME
ERR = BUS_NAME + ".Error."
ACTION_READ = "io.github.nfuaos.firewall.read"
ACTION_CHANGE = "io.github.nfuaos.firewall.change"
ACTION_SWITCH = "io.github.nfuaos.firewall.switch"
STATE_DIR = "/var/lib/nfua-firewall"
POLICY_FORMAT = "nfua-firewall-policy"

def _load_automation():
    """Load automation-session env prefixes from automation.txt (fail closed if absent)."""
    candidates = [
        os.path.join(os.path.dirname(os.path.realpath(__file__)), "automation.txt"),
        "/usr/lib/python3/dist-packages/nfua_common/data/automation.txt",
        "/usr/local/lib/python3/dist-packages/nfua_common/data/automation.txt",
        "/usr/share/nfua/automation.txt",
    ]
    if os.geteuid() != 0:
        env_lib = os.environ.get("NFUA_COMMON")
        if env_lib:
            candidates.insert(0, os.path.join(env_lib, "nfua_common", "data", "automation.txt"))
        for p in sys.path:
            if p:
                candidates.append(os.path.join(p, "nfua_common", "data", "automation.txt"))
        repo = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
        apps_dir = os.path.dirname(repo)
        for sub in ("nfua-common", "nfua-common-dev"):
            candidates.append(os.path.join(apps_dir, sub, "nfua_common", "data", "automation.txt"))
    for p in candidates:
        if not os.path.isfile(p):
            continue
        prefixes, label = [], ""
        try:
            with open(p, encoding="utf-8") as f:
                for line in f:
                    body = line.split("#", 1)[0].strip()
                    word, _sep, rest = body.partition(" ")
                    if word == "prefix" and rest.strip():
                        prefixes.append(rest.strip().encode())
                    elif word == "label" and rest.strip():
                        label = rest.strip()
        except OSError:
            continue
        if prefixes:
            return tuple(prefixes), label or "automation session"
    return (), "automation session"


def _legacy_app_name(new_name):
    cands = []
    env_lib = os.environ.get("NFUA_COMMON")
    if env_lib:
        cands.append(os.path.join(os.path.dirname(env_lib), "nfua-shell", "legacy-names.txt"))
    repo = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    cands.append(os.path.join(os.path.dirname(repo), "nfua-shell", "legacy-names.txt"))
    for p in sys.path:
        if p:
            cands.append(os.path.join(os.path.dirname(p), "nfua-shell", "legacy-names.txt"))
    for path in cands:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    words = line.split("#", 1)[0].split()
                    if len(words) >= 3 and words[0] == "folder" and words[1] == new_name:
                        return words[2]
        except OSError:
            continue
    return ""


# The names before the rename. The old bus name and polkit ids are RETIRED (H-02): never owned, never
# answered, never asked for; the legacy state folder, profile files and export format are still read
# when the transition table lists a former name.
OLD_APP = _legacy_app_name("nfua-firewall")
OLD_STATE_DIR = ("/var/lib/" + OLD_APP) if OLD_APP else ""
OLD_POLICY_FORMAT = (OLD_APP + "-policy") if OLD_APP else ""
NAMES = ((BUS_NAME, OBJ, IFACE, ERR),)    # bus name, path, interface, error: the new names only (H-02)
UFW = "/usr/sbin/ufw"
OUR_PROFILE_PREFIX = "nfua-fw-"              # ufw profile files this app installs
OLD_PROFILE_PREFIX = (OLD_APP[:-len("firewall")] + "fw-") if OLD_APP.endswith("firewall") else ""
OUR_PROFILE_PREFIXES = (OUR_PROFILE_PREFIX,) + ((OLD_PROFILE_PREFIX,) if OLD_PROFILE_PREFIX else ())
IDLE_SECONDS = 60
MAX_CALLS = 16           # calls in flight at once (one thread each); more get ...Error.Busy at once (audit H5)
MAX_DEPTH = 128          # parents agent_in_tree reads; a deeper chain is refused (fail closed)
LOG_MAX_BYTES = 1024 * 1024
PROTECTED_PREFIXES = ("block-all-", "killswitch-")
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
PROFILES = ("private", "public")
# Application profiles that are only ever allowed from the networks' own subnets (the
# "Local subnet"): the sharing groups (nfua-sharing), the game store client's LAN features and NFUA Phone Link.
# ufw application profile names of older versions that carried other products' names (kept here only to
# recognise them), and the generic names that replace them (Wave B1). install.py renames the user's own
# profile files; rename_apps() renames every ufw rule and this service's record that used an old name,
# so allowed apps stay allowed.
APP_RENAMES = (("qBittorrent", "Torrent Client"),
               ("Steam Remote Play", "Game Store Streaming"),
               ("Steam LAN Transfers", "Game Store LAN Transfers"))
# The old profiles' titles that differ from their section: Allowed apps names a rule (and its ufw comment)
# by the profile's title.
TITLE_RENAMES = (("Steam Local Network Game Transfers", "Game Store Local Network Transfers"),)
LAN_ONLY = ("File and Printer Sharing", "Network Discovery", "Game Store Streaming", "Game Store LAN Transfers",
            "NFUA Phone Link")
LAN_ONLY += tuple(o for o, n in APP_RENAMES if n in LAN_ONLY)   # an old profile not renamed yet stays LAN only
SHARING = ("File and Printer Sharing", "Network Discovery")
IP = "/usr/bin/ip"
LOG_LEVELS = ("off", "low", "medium", "high", "full")

XML = """
<node>
 <interface name="@IFACE@">
  <method name="GetState"><arg type="s" name="state" direction="out"/></method>
  <method name="GetRuleset"><arg type="s" name="text" direction="out"/></method>
  <method name="ExportPolicy"><arg type="s" name="policy" direction="out"/></method>
  <method name="AddRule"><arg type="a{sv}" name="rule" direction="in"/><arg type="s" name="id" direction="out"/></method>
  <method name="UpdateRule"><arg type="s" name="id" direction="in"/><arg type="a{sv}" name="rule" direction="in"/>
   <arg type="s" name="new_id" direction="out"/></method>
  <method name="SetRulesEnabled"><arg type="as" name="ids" direction="in"/><arg type="b" name="enabled" direction="in"/></method>
  <method name="DeleteRules"><arg type="as" name="ids" direction="in"/></method>
  <method name="SetAllowedApp"><arg type="s" name="key" direction="in"/><arg type="b" name="private" direction="in"/>
   <arg type="b" name="public" direction="in"/></method>
  <method name="SetEnabled"><arg type="b" name="on" direction="in"/><arg type="aa{sv}" name="add_first" direction="in"/></method>
  <method name="SetBlockAll"><arg type="s" name="profile" direction="in"/><arg type="b" name="on" direction="in"/></method>
  <method name="SetNetworkCategory"><arg type="s" name="iface" direction="in"/><arg type="s" name="category" direction="in"/></method>
  <method name="SetLogging"><arg type="s" name="level" direction="in"/></method>
  <method name="UpdateAppProfile"><arg type="s" name="name" direction="in"/><arg type="s" name="ports" direction="in"/></method>
  <method name="SetFileSharing"><arg type="b" name="on" direction="in"/></method>
  <method name="GetFileSharing"><arg type="b" name="allowed" direction="out"/></method>
  <method name="SetVpnKillSwitch"><arg type="b" name="on" direction="in"/><arg type="a{sv}" name="options" direction="in"/></method>
  <method name="GetVpnKillSwitch"><arg type="s" name="state" direction="out"/></method>
  <method name="RestoreDefaults"><arg type="s" name="backup" direction="out"/></method>
  <method name="ImportPolicy"><arg type="s" name="policy" direction="in"/><arg type="s" name="backup" direction="out"/></method>
  <signal name="Changed"><arg type="s" name="what"/></signal>
 </interface>
</node>
"""

AGENT_ENV_BPREFIXES, AGENT_LABEL = _load_automation()
AGENT_WORDS = ("changes are refused from a %s (process %%s); open NFUA Firewall from the Start menu, "
               "the Control Panel or the Run box (firewall.cpl) to change something" % AGENT_LABEL)

METHOD_ACTIONS = {
    "GetState": ACTION_READ, "GetRuleset": ACTION_READ, "ExportPolicy": ACTION_READ,
    "AddRule": ACTION_CHANGE, "UpdateRule": ACTION_CHANGE, "SetRulesEnabled": ACTION_CHANGE,
    "DeleteRules": ACTION_CHANGE, "SetAllowedApp": ACTION_CHANGE, "SetNetworkCategory": ACTION_CHANGE,
    "SetLogging": ACTION_CHANGE, "UpdateAppProfile": ACTION_CHANGE, "SetFileSharing": ACTION_CHANGE,
    "GetFileSharing": ACTION_READ,
    "SetVpnKillSwitch": ACTION_SWITCH, "GetVpnKillSwitch": ACTION_READ,
    "SetEnabled": ACTION_SWITCH, "SetBlockAll": ACTION_SWITCH, "RestoreDefaults": ACTION_SWITCH,
    "ImportPolicy": ACTION_SWITCH,
}


class Invalid(Exception):
    """A request field that is not allowed (D-Bus error ...Error.Invalid)."""


class Failed(Exception):
    """ufw refused or failed (D-Bus error ...Error.Failed)."""


# --------------------------------------------------------------------------- paths
class Paths:
    """Where ufw and this service keep their files. The installed service always uses the
    defaults; tests construct their own (the same layout in a throwaway folder)."""

    def __init__(self, etc_ufw="/etc/ufw", default_ufw="/etc/default/ufw", state_dir=STATE_DIR,
                 sys_net="/sys/class/net"):
        self.etc_ufw = etc_ufw
        self.default_ufw = default_ufw
        self.state_dir = state_dir
        self.sys_net = sys_net

    @property
    def apps_dir(self):
        return os.path.join(self.etc_ufw, "applications.d")

    @property
    def state_file(self):
        return os.path.join(self.state_dir, "state.json")

    @property
    def backups(self):
        return os.path.join(self.state_dir, "backups")

    @property
    def log_file(self):
        return os.path.join(self.state_dir, "changes.log")


# --------------------------------------------------------------------------- reading ufw's files
def read_kv(path):
    """KEY=VALUE files (ufw.conf, /etc/default/ufw): quotes removed, comments skipped."""
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def is_any(addr):
    return addr in ("any", "0.0.0.0/0", "::/0", "")


def norm_addr(a):
    """ufw's form of an address: 'any', a host without /32 or /128, a network by its start."""
    a = (a or "").strip()
    if is_any(a):
        return "any"
    if "/" in a:
        n = ipaddress.ip_network(a, strict=False)
        if n.prefixlen == n.max_prefixlen:
            return str(n.network_address)
        return str(n)
    return str(ipaddress.ip_address(a))


def addr_family(a):
    if is_any(a):
        return 0
    return ipaddress.ip_network(a, strict=False).version


def parse_tuples(text, v6=False):
    """The '### tuple ###' lines of user.rules / user6.rules (ufw's own record of every rule)."""
    rules = []
    for line in text.splitlines():
        if not line.startswith("### tuple ###"):
            continue
        comment = ""
        body = line[len("### tuple ###"):]
        if " comment=" in body:
            body, hexs = body.split(" comment=", 1)
            try:
                comment = bytes.fromhex(hexs.strip()).decode("utf-8", "replace")
            except ValueError:
                comment = ""
        f = body.split()
        if len(f) not in (7, 9):
            continue
        action, proto, dport, dst, sport, src = f[:6]
        dapp = sapp = ""
        if len(f) == 9:
            dapp = "" if f[6] == "-" else f[6].replace("%20", " ")
            sapp = "" if f[7] == "-" else f[7].replace("%20", " ")
        last = f[-1]
        direction, _, iface = last.partition("_")
        if "!" in last:                       # route rules in_x!out_y: not made by this app; keep raw
            iface = last
        route = action.startswith("route:")
        rules.append({"action": action.split(":")[-1], "route": route, "proto": proto, "dport": dport,
                      "dst": dst, "sport": sport, "src": src, "dapp": dapp, "sapp": sapp,
                      "direction": direction, "iface": iface, "comment": comment, "v6": v6})
    return rules


def tuple_key(t):
    """One key for a ufw rule as the user sees it: the IPv4 and IPv6 twins of a rule without an
    address get the same key, and the per-protocol tuples of an app rule get one key."""
    if t.get("dapp") or t.get("sapp"):
        proto = "app"
        dport = t.get("dapp") or t.get("dport") or "any"
        sport = t.get("sapp") or t.get("sport") or "any"
    else:
        proto, dport, sport = t.get("proto") or "any", t.get("dport") or "any", t.get("sport") or "any"
    return "|".join([("route:" if t.get("route") else "") + t["action"], t["direction"], t.get("iface", ""),
                     proto, "any" if is_any(t.get("src")) else t["src"], sport,
                     "any" if is_any(t.get("dst")) else t["dst"], dport])


def ufw_rules(paths):
    """The rules in ufw's files, in ufw's order, one entry per rule the user sees."""
    out = []
    by_key = {}
    for name, v6 in (("user.rules", False), ("user6.rules", True)):
        try:
            with open(os.path.join(paths.etc_ufw, name), encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        for t in parse_tuples(text, v6):
            k = tuple_key(t)
            if k in by_key:
                e = by_key[k]
                e["families"] = sorted(set(e["families"]) | {6 if v6 else 4})
                if t["proto"] not in e["protos"]:
                    e["protos"].append(t["proto"])
                if t["dport"] not in e["app_ports"] and t["dapp"]:
                    e["app_ports"].append(t["dport"])
                continue
            e = dict(t, key=k, families=[6 if v6 else 4], protos=[t["proto"]],
                     app_ports=[t["dport"]] if t["dapp"] else [])
            by_key[k] = e
            out.append(e)
    return out


def read_profiles(paths):
    """ufw's application profiles (applications.d), with the file each came from."""
    out = []
    for fn in sorted(glob.glob(os.path.join(paths.apps_dir, "*"))):
        if not os.path.isfile(fn):
            continue
        cp = configparser.RawConfigParser(strict=False, interpolation=None)
        try:
            cp.read(fn, encoding="utf-8")
        except (configparser.Error, OSError, UnicodeDecodeError):
            continue
        for sec in cp.sections():
            out.append({"name": sec, "title": cp.get(sec, "title", fallback=sec),
                        "description": cp.get(sec, "description", fallback=""),
                        "ports": cp.get(sec, "ports", fallback=""), "file": os.path.basename(fn),
                        "ours": os.path.basename(fn).startswith(OUR_PROFILE_PREFIXES), "lan_only": sec in LAN_ONLY})
    return out


BUILTIN_PATTERNS = (
    (r"-i lo -j ACCEPT", "Loopback (this PC to itself)", "any", "", ""),
    (r"--ctstate RELATED,ESTABLISHED -j ACCEPT", "Replies to connections this PC started", "any", "", ""),
    (r"--icmp-type destination-unreachable -j ACCEPT", "ICMP Destination Unreachable", "ICMPv4", "", ""),
    (r"--icmp-type time-exceeded -j ACCEPT", "ICMP Time Exceeded", "ICMPv4", "", ""),
    (r"--icmp-type parameter-problem -j ACCEPT", "ICMP Parameter Problem", "ICMPv4", "", ""),
    (r"--icmp-type echo-request -j ACCEPT", "File and Printer Sharing (Echo Request - ICMPv4-In)", "ICMPv4", "", ""),
    (r"-p udp --sport 67 --dport 68 -j ACCEPT", "DHCP client (DHCP-In)", "UDP", "68", "67"),
    (r"-d 224.0.0.251 --dport 5353 -j ACCEPT", "mDNS (UDP-In)", "UDP", "5353", ""),
    (r"-d 239.255.255.250 --dport 1900 -j ACCEPT", "SSDP / UPnP discovery (UDP-In)", "UDP", "1900", ""),
    (r"--icmpv6-type (\S+) .*-j ACCEPT", "ICMPv6 %s", "ICMPv6", "", ""),
    (r"--sport 547 .*--dport 546 -j ACCEPT", "DHCPv6 client (DHCPV6-In)", "UDP", "546", "547"),
    (r"-d ff02::fb --dport 5353 -j ACCEPT", "mDNS (UDP-In, IPv6)", "UDP", "5353", ""),
    (r"-d ff02::f --dport 1900 -j ACCEPT", "SSDP / UPnP discovery (UDP-In, IPv6)", "UDP", "1900", ""),
)


def builtin_rules(paths):
    """What ufw's before.rules / before6.rules always let in (read-only 'Core Networking')."""
    out = []
    seen = set()
    for name, fam in (("before.rules", 4), ("before6.rules", 6)):
        try:
            with open(os.path.join(paths.etc_ufw, name), encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        for line in lines:
            if not line.startswith("-A ufw-before-input") or "-j ACCEPT" not in line:
                continue
            title = None
            for pat, t, proto, lport, rport in BUILTIN_PATTERNS:
                m = re.search(pat, line)
                if m:
                    title = t % m.group(1).replace("-", " ").title() if "%s" in t else t
                    break
            if title is None:
                title, proto, lport, rport = "before.rules: " + line[len("-A ufw-before-input "):], "any", "", ""
            k = (title, fam if "ICMP" in proto or "IPv6" in title else 0)
            if k in seen:
                continue
            seen.add(k)
            out.append({"name": title, "protocol": proto, "local_ports": lport, "remote_ports": rport,
                        "family": fam, "file": name, "raw": line})
    return out


def ip_subnets():
    """{interface: [IPv4 networks]} from `ip -j -4 addr` (read-only)."""
    try:
        p = subprocess.run([IP, "-j", "-4", "addr"], env=ENV, stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=10, close_fds=True)
        links = json.loads(p.stdout.decode("utf-8", "replace") or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}
    out = {}
    for link in links:
        for a in link.get("addr_info", []):
            try:
                net = str(ipaddress.ip_interface("%s/%s" % (a["local"], a["prefixlen"])).network)
            except (KeyError, ValueError):
                continue
            out.setdefault(link.get("ifname", ""), [])
            if net not in out[link.get("ifname", "")]:
                out[link.get("ifname", "")].append(net)
    return out


def is_private_net(a):
    try:
        return ipaddress.ip_network(a, strict=False).is_private
    except ValueError:
        return False


def interfaces(paths):
    """Network interfaces present (not loopback), with their operational state."""
    out = []
    try:
        names = sorted(os.listdir(paths.sys_net))
    except OSError:
        names = []
    for n in names:
        if n == "lo":
            continue
        try:
            with open(os.path.join(paths.sys_net, n, "operstate")) as f:
                state = f.read().strip()
        except OSError:
            state = "unknown"
        out.append({"name": n, "state": state})
    return out


# --------------------------------------------------------------------------- validation
NAME_RE = re.compile(r"^(?!-)[^\x00-\x1f\x7f']{1,80}$")  # ufw refuses ' in a comment; leading - looks like an option
TEXT_RE = re.compile(r"^[^\x00-\x08\x0b-\x1f\x7f]{0,400}$")
IFACE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}$")
TUN_IFACE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,13}\+?$")
UFW_WORDS = {"comment", "app", "port", "proto", "from", "to", "on", "in", "out", "any", "allow", "deny", "reject",
             "limit", "route", "log", "log-all", "delete", "insert", "prepend"}
PROFILE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._+-]{0,63}$")
PORTS_RE = re.compile(r"^\d{1,5}(:\d{1,5})?(,\d{1,5}(:\d{1,5})?)*$")
PROGRAM_RE = re.compile(r"^/[^\x00-\x1f\x7f]{0,4095}$")
ACTIONS = ("allow", "deny", "reject", "limit")
PROTOCOLS = ("any", "tcp", "udp")
DIRECTIONS = ("in", "out")
FIELDS = {"name": str, "description": str, "group": str, "direction": str, "action": str, "protocol": str,
          "local_ports": str, "remote_ports": str, "local_addresses": str, "remote_addresses": str,
          "profiles": list, "app": str, "program": str, "interface": str, "enabled": bool}


def _short(v, limit=40):
    """Truncate and sanitize caller-supplied values before formatting."""
    if isinstance(v, str):
        s = v[:limit] + ("..." if len(v) > limit else "")
    elif isinstance(v, (int, float, bool)) or v is None:
        s = str(v)
    elif isinstance(v, BaseException):
        raw = str(v)
        s = raw[:limit] + ("..." if len(raw) > limit else "")
    else:
        s = "<%s>" % type(v).__name__
    return s.replace("\r", " ").replace("\n", " ")


def _clip_log_value(v, limit=80, depth=0):
    """Bound caller-supplied argument structures before serializing to changes.log."""
    if depth >= 4:
        return "..."
    if isinstance(v, str):
        return _short(v, limit)
    if isinstance(v, (list, tuple)):
        out = [_clip_log_value(x, limit, depth + 1) for x in v[:16]]
        if len(v) > 16:
            out.append("...(%d more)" % len(v))
        return out
    if isinstance(v, dict):
        out = {}
        for i, (k, val) in enumerate(v.items()):
            if i >= 16:
                out["..."] = "(%d more)" % len(v)
                break
            out[_short(k, 40)] = _clip_log_value(val, limit, depth + 1)
        return out
    if isinstance(v, (int, float, bool)) or v is None:
        return v
    return _short(v, limit)


def check_ports(s):
    s = (s or "").replace(" ", "")
    if s in ("", "any"):
        return ""
    if not PORTS_RE.match(s):
        raise Invalid("ports must be numbers, ranges like 27031:27036 and commas: %r" % (_short(s),))
    count = 0
    norm = []
    for part in s.split(","):
        a, _, b = part.partition(":")
        lo, hi = int(a), int(b or a)
        if not (1 <= lo <= 65535 and 1 <= hi <= 65535):
            raise Invalid("ports run from 1 to 65535: %r" % (_short(part),))
        if b and lo >= hi:
            raise Invalid("a range must go up: %r" % (_short(part),))
        count += 2 if b else 1
        norm.append("%d:%d" % (lo, hi) if b else str(lo))
    if count > 15:
        raise Invalid("ufw takes at most 15 ports in one rule (a range counts as 2)")
    return ",".join(norm)


def check_addresses(s):
    s = (s or "").replace(" ", "")
    if s in ("", "any", "Any"):
        return []
    out = []
    for part in s.split(","):
        try:
            a = norm_addr(part)
        except ValueError:
            raise Invalid("not an IP address or network: %r" % (_short(part),))
        if a != "any" and a not in out:
            out.append(a)
    if len(out) > 10:
        raise Invalid("at most 10 addresses in one rule")
    return out


def multi(ports):
    return "," in ports or ":" in ports


def validate_rule(fields, profiles_known):
    """A request (dict from a{sv}) -> a clean rule dict, or Invalid."""
    if not isinstance(fields, dict):
        raise Invalid("a rule is a dictionary")
    for k, v in fields.items():
        if k not in FIELDS:
            raise Invalid("unknown field %r" % (_short(k),))
        if not isinstance(v, FIELDS[k]):
            raise Invalid("field %r has the wrong type" % (_short(k),))
    r = {}
    r["name"] = fields.get("name", "").strip()
    if not NAME_RE.match(r["name"]):
        raise Invalid("a rule needs a name (up to 80 characters, no control characters, no ', not starting with -)")
    for k in ("description", "group"):
        r[k] = fields.get(k, "").strip()
        if not TEXT_RE.match(r[k]) or (k == "group" and len(r[k]) > 80):
            raise Invalid("%s is too long or has control characters" % k)
    r["direction"] = fields.get("direction", "in")
    if r["direction"] not in DIRECTIONS:
        raise Invalid("direction is in or out")
    r["action"] = fields.get("action", "allow")
    if r["action"] not in ACTIONS:
        raise Invalid("action is one of %s" % ", ".join(ACTIONS))
    r["app"] = fields.get("app", "").strip()
    if r["app"]:
        if not PROFILE_NAME_RE.match(r["app"]) or r["app"] not in profiles_known:
            raise Invalid("no ufw application profile is called %r" % (_short(r["app"]),))
    r["protocol"] = fields.get("protocol", "any")
    if r["protocol"] not in PROTOCOLS:
        raise Invalid("protocol is any, tcp or udp")
    r["local_ports"] = check_ports(fields.get("local_ports", ""))
    r["remote_ports"] = check_ports(fields.get("remote_ports", ""))
    if r["app"]:
        if r["local_ports"] or r["remote_ports"] or r["protocol"] != "any":
            raise Invalid("a rule for an application profile takes its ports from the profile")
    r["local_addresses"] = check_addresses(fields.get("local_addresses", ""))
    r["remote_addresses"] = check_addresses(fields.get("remote_addresses", ""))
    fams = {addr_family(a) for a in r["local_addresses"] + r["remote_addresses"]} - {0}
    if r["local_addresses"] and r["remote_addresses"] and len(fams) > 1:
        loc = {addr_family(a) for a in r["local_addresses"]}
        rem = {addr_family(a) for a in r["remote_addresses"]}
        if not loc & rem:
            raise Invalid("local and remote addresses are of different IP versions")
    profs = fields.get("profiles", list(PROFILES))
    if not all(isinstance(p, str) for p in profs):
        raise Invalid("profiles are names")
    profs = [p for p in PROFILES if p in profs]
    if not profs:
        raise Invalid("a rule needs at least one network type (private, public)")
    r["profiles"] = profs
    r["program"] = fields.get("program", "").strip()
    if r["program"] and not PROGRAM_RE.match(r["program"]):
        raise Invalid("a program is a full path")
    r["interface"] = fields.get("interface", "").strip()
    if r["interface"] and (not IFACE_RE.match(r["interface"]) or r["interface"].lower() in UFW_WORDS):
        raise Invalid("not an interface name: %r" % (_short(r["interface"]),))
    r["enabled"] = bool(fields.get("enabled", True))
    if r["action"] == "limit" and r["direction"] != "in":
        raise Invalid("rate-limited rules are for incoming connections")
    return r


# --------------------------------------------------------------------------- rule -> ufw
def rule_ifaces(rule, categories, present):
    """The interfaces a rule's profiles stand for: [None] = every interface (no 'on' clause),
    [] = no network of that type is here (the rule waits)."""
    if rule.get("interface"):
        return [rule["interface"]]
    profs = set(rule["profiles"])
    if profs >= set(PROFILES):
        return [None]
    return [n for n in present if categories.get(n, "public") in profs]


def specs_for(rule, categories, present):
    """The ufw rules (specs) that make up one rule of the window."""
    out = []
    if rule["app"]:
        protos = [None]
    elif rule["protocol"] == "any" and (multi(rule["local_ports"]) or multi(rule["remote_ports"])):
        protos = ["tcp", "udp"]
    else:
        protos = [rule["protocol"]]
    locs = rule["local_addresses"] or ["any"]
    rems = rule["remote_addresses"] or ["any"]
    for iface in rule_ifaces(rule, categories, present):
        for proto in protos:
            for la in locs:
                for ra in rems:
                    if la != "any" and ra != "any" and addr_family(la) != addr_family(ra):
                        continue
                    s = {"action": rule["action"], "direction": rule["direction"], "iface": iface or "",
                         "proto": proto or "any", "comment": rule["name"], "app": rule["app"]}
                    if rule["direction"] == "in":
                        s.update(src=ra, sport=rule["remote_ports"], dst=la, dport=rule["local_ports"])
                    else:
                        s.update(src=la, sport=rule["local_ports"], dst=ra, dport=rule["remote_ports"])
                    out.append(s)
    return out


def spec_key(s):
    if s.get("app"):
        proto, dport, sport = "app", s["app"], "any"
    else:
        proto, dport, sport = s.get("proto") or "any", s.get("dport") or "any", s.get("sport") or "any"
    src = s.get("src") or "any"
    dst = s.get("dst") or "any"
    return "|".join([s["action"], s["direction"], s.get("iface", ""), proto,
                     "any" if is_any(src) else src, sport,
                     "any" if is_any(dst) else dst, dport])


def spec_from_tuple(t):
    """A rule found in ufw's files as a spec (to delete it exactly)."""
    s = {"action": t["action"], "direction": t["direction"], "iface": t["iface"] if "!" not in t["iface"] else "",
         "proto": t["proto"], "src": "any" if is_any(t["src"]) else t["src"], "sport": "" if t["sport"] == "any" else t["sport"],
         "dst": "any" if is_any(t["dst"]) else t["dst"], "dport": "" if t["dport"] == "any" else t["dport"],
         "comment": t.get("comment", ""), "app": t.get("dapp", "")}
    if s["app"]:
        s["proto"], s["dport"] = "any", ""
    return s


def argv_for(s, mode="add"):
    """The ufw command line for one spec. mode: add, prepend, delete."""
    a = [UFW]
    if mode == "delete":
        a.append("delete")
    elif mode == "prepend":
        a.append("prepend")
    a += [s["action"], s["direction"]]
    if s.get("iface"):
        a += ["on", s["iface"]]
    if not s.get("app") and s.get("proto", "any") != "any":
        a += ["proto", s["proto"]]
    a += ["from", s.get("src") or "any"]
    if s.get("sport"):
        a += ["port", s["sport"]]
    a += ["to", s.get("dst") or "any"]
    if s.get("app"):
        a += ["app", s["app"]]
    elif s.get("dport"):
        a += ["port", s["dport"]]
    if mode != "delete" and s.get("comment"):
        a += ["comment", s["comment"]]
    return a


def rule_from_tuple(t, categories):
    """A rule made outside this app (ufw command), in this app's words."""
    inbound = t["direction"] == "in"
    iface = t["iface"] if "!" not in t["iface"] else ""
    if not iface:
        profiles = list(PROFILES)
    else:
        profiles = ["private" if categories.get(iface) == "private" else "public"]
    src = "" if is_any(t["src"]) else t["src"]
    dst = "" if is_any(t["dst"]) else t["dst"]
    sport = "" if t["sport"] == "any" else t["sport"]
    dport = "" if t["dport"] == "any" else t["dport"]
    app = t.get("dapp") or ""
    proto = "any" if app else (t["proto"] if len(t.get("protos", [t["proto"]])) == 1 else "any")
    if app:
        dport = sport = ""
    return {"name": t.get("comment") or "", "description": "", "group": "", "direction": t["direction"],
            "action": t["action"], "protocol": proto, "app": app, "program": "", "interface": iface,
            "local_ports": dport if inbound else sport, "remote_ports": sport if inbound else dport,
            "local_addresses": [dst] if (inbound and dst) else ([src] if (not inbound and src) else []),
            "remote_addresses": [src] if (inbound and src) else ([dst] if (not inbound and dst) else []),
            "profiles": profiles, "enabled": True}


def describe(rule):
    """A name for a rule that has none (made with the ufw command without a comment)."""
    if rule.get("app"):
        what = rule["app"]
    else:
        port = rule["local_ports"] if rule["direction"] == "in" else rule["remote_ports"]
        proto = "" if rule["protocol"] == "any" else rule["protocol"].upper()
        what = ("%s %s" % (proto, port)).strip() or "all traffic"
    who = rule["remote_addresses"][0] if rule["remote_addresses"] else ""
    return "ufw: %s %s%s" % ({"allow": "allow", "deny": "block", "reject": "reject", "limit": "limit"}[rule["action"]],
                             what, (" from " if rule["direction"] == "in" else " to ") + who if who else "")


# --------------------------------------------------------------------------- the store
def new_id(rule, taken):
    base = hashlib.sha1(("%s|%s|%s" % (rule["name"], time.time(), os.getpid())).encode()).hexdigest()[:10]
    i = base
    n = 0
    while i in taken:
        n += 1
        i = "%s-%d" % (base, n)
    return "r" + i


def _app_field(f, enc):
    """One app field of a ufw tuple ('-' or the %20-encoded name) with the names in ENC renamed."""
    return enc.get(f, f)


def rename_app_lines(text, renames, names=None):
    """user.rules / user6.rules TEXT with the application names in RENAMES ({old: new}) renamed, as ufw
    itself writes them: the tuple's dapp / sapp fields (%20 for spaces), the tuple's comment of a renamed
    rule when it is an old name or title (NAMES, {old: new}; this app writes the rule's name there), and
    the iptables comment dapp_<name> / sapp_<name>. Every other byte stays. Returns (text, number of
    tuples renamed)."""
    names = dict(renames, **(names or {}))
    enc = {o.replace(" ", "%20"): n.replace(" ", "%20") for o, n in renames.items()}
    out, count = [], 0
    for line in text.split("\n"):
        if line.startswith("### tuple ###"):
            body, sep, hexs = line[len("### tuple ###"):].partition(" comment=")
            f = body.split()
            changed = False
            if len(f) == 9:
                for i in (6, 7):
                    nf = _app_field(f[i], enc)
                    if nf != f[i]:
                        f[i], changed = nf, True
            if changed and sep:
                try:
                    c = bytes.fromhex(hexs.strip()).decode("utf-8")
                except ValueError:
                    c = None
                if c in names:
                    hexs = names[c].encode("utf-8").hex()
            if changed:
                count += 1
                line = "### tuple ### " + " ".join(f) + ((sep + hexs) if sep else "")
        elif line.startswith("-A ") and "--comment '" in line:
            head, _, rest = line.partition("--comment '")
            val, q, tail = rest.partition("'")
            parts = []
            for part in val.split(","):
                kind, us, name = part.partition("_")
                if us and kind in ("dapp", "sapp") and name in enc:
                    part = kind + "_" + enc[name]
                parts.append(part)
            line = head + "--comment '" + ",".join(parts) + q + tail
        out.append(line)
    return "\n".join(out), count


def atomic_write(path, text, mode=0o644):
    atomic_write_bytes(path, text.encode("utf-8"), mode)


def atomic_write_bytes(path, data, mode=0o644):
    tmp = "%s.tmp-%d" % (path, os.getpid())
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)


class Store:
    """state.json: what ufw cannot hold (names, descriptions, groups, profiles, disabled rules,
    network categories) and which ufw rules each rule of the window was made of."""

    def __init__(self, paths):
        self.paths = paths
        self.data = {"version": 1, "networks": {}, "rules": {}, "order": []}
        try:
            with open(paths.state_file, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict) and isinstance(d.get("rules"), dict):
                self.data.update(d)
        except (OSError, ValueError):
            pass
        self.data.setdefault("order", [])
        for i in self.data["rules"]:
            if i not in self.data["order"]:
                self.data["order"].append(i)

    def save(self):
        os.makedirs(self.paths.state_dir, mode=0o755, exist_ok=True)
        self.data["order"] = [i for i in self.data["order"] if i in self.data["rules"]]
        atomic_write(self.paths.state_file, json.dumps(self.data, indent=1, sort_keys=True) + "\n")

    @property
    def rules(self):
        return self.data["rules"]

    @property
    def networks(self):
        return self.data["networks"]


# --------------------------------------------------------------------------- the firewall
def subprocess_runner(argv):
    p = subprocess.run(argv, env=ENV, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=120, close_fds=True)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def clean(text):
    """ufw's messages without the owner warnings a test sandbox causes."""
    return "\n".join(x for x in text.splitlines() if x.strip() and not x.startswith("WARN: uid is 0 but")).strip()


class Firewall:
    """Everything the service does, without D-Bus (the tests drive it directly too)."""

    def __init__(self, paths=None, runner=None, ifaces=None, subnets=None):
        self.paths = paths or Paths()
        self.run_argv = runner or subprocess_runner
        self.ifaces_fn = ifaces or (lambda: interfaces(self.paths))
        self.subnets_fn = subnets or ip_subnets
        self.lock = threading.RLock()
        self.log_lines = []

    # ---- running ufw
    def ufw(self, *args, ok_texts=()):
        argv = [UFW] + list(args)
        return self.run(argv, ok_texts=ok_texts)

    def run(self, argv, ok_texts=()):
        if argv[0] != UFW:
            raise Failed("refused to run %s" % argv[0])
        rc, out, err = self.run_argv(argv)
        msg = clean(err) or clean(out)
        if rc != 0 and not any(t in msg for t in ok_texts):
            raise Failed(msg or "ufw failed (%d)" % rc)
        if msg.startswith("ERROR"):
            raise Failed(msg)
        return clean(out)

    def apply_spec(self, s, mode=None):
        if mode is None:
            mode = "prepend" if s["action"] in ("deny", "reject") and self._has_rules() else "add"
        try:
            out = self.run(argv_for(s, mode))
        except Failed as e:
            if mode != "prepend" or "position" not in str(e).lower():
                raise
            out = self.run(argv_for(s, "add"))        # nothing of this IP version yet: on top anyway
        if "Skipping" in out and "existing" not in out:
            raise Failed(out)

    def remove_spec(self, s):
        self.run(argv_for(s, "delete"), ok_texts=("non-existent", "Could not delete"))

    def _has_rules(self):
        return bool(ufw_rules(self.paths))

    # ---- reading
    def categories(self, store):
        cats = {}
        for i in self.ifaces_fn():
            cats[i["name"]] = store.networks.get(i["name"], "public")
        for n, c in store.networks.items():
            cats.setdefault(n, c)
        return cats

    def present(self):
        return [i["name"] for i in self.ifaces_fn()]

    def live_status(self):
        try:
            out = self.ufw("status")
        except Failed as e:
            return "unknown: %s" % e
        first = out.splitlines()[0] if out else ""
        return "active" if "Status: active" in first else ("inactive" if "inactive" in first else first)

    def state(self):
        with self.lock:
            store = Store(self.paths)
            conf = read_kv(os.path.join(self.paths.etc_ufw, "ufw.conf"))
            dflt = read_kv(self.paths.default_ufw)
            cats = self.categories(store)
            present = self.present()
            found = ufw_rules(self.paths)
            by_key = {t["key"]: t for t in found}
            owned = set()
            rules = []
            for rid in store.data["order"]:
                r = store.rules.get(rid)
                if r is None:
                    continue
                applied = [spec_key(s) for s in r.get("applied", [])]
                owned.update(applied)
                want = [spec_key(s) for s in specs_for(r, cats, present)] if r.get("enabled") else []
                missing = [k for k in applied if k not in by_key]
                if not r.get("enabled"):
                    st = "disabled"
                elif not want:
                    st = "waiting"         # no network of this type is here
                elif missing:
                    st = "missing"         # removed outside this app
                elif sorted(want) != sorted(applied):
                    st = "stale"           # the networks changed since: Apply again
                else:
                    st = "active"
                out = {k: v for k, v in r.items() if k != "applied"}
                out.update(id=rid, origin="nfua-firewall", status=st, ufw_count=len(applied),
                           position=min([i for i, t in enumerate(found) if t["key"] in applied] or [-1]))
                rules.append(out)
            for pos, t in enumerate(found):
                if t["key"] in owned:
                    continue
                r = rule_from_tuple(t, cats)
                r["name"] = r["name"] or describe(r)
                r.update(id="ufw-" + hashlib.sha1(t["key"].encode()).hexdigest()[:12], origin="ufw",
                         status="active", ufw_count=1, position=pos, families=t["families"], route=t["route"])
                rules.append(r)
            return {"service": VERSION, "enabled": conf.get("ENABLED", "no") == "yes", "status": self.live_status(),
                    "logging": conf.get("LOGLEVEL", "low"),
                    "defaults": {"incoming": dflt.get("DEFAULT_INPUT_POLICY", "DROP").lower(),
                                 "outgoing": dflt.get("DEFAULT_OUTPUT_POLICY", "ACCEPT").lower(),
                                 "routed": dflt.get("DEFAULT_FORWARD_POLICY", "DROP").lower()},
                    "ipv6": dflt.get("IPV6", "yes") == "yes",
                    "networks": [dict(i, category=cats.get(i["name"], "public")) for i in self.ifaces_fn()],
                    "categories": cats, "rules": rules, "builtin": builtin_rules(self.paths),
                    "profiles": read_profiles(self.paths),
                    "block_all": {p: ("block-all-" + p) in store.rules and store.rules["block-all-" + p].get("enabled", False)
                                  for p in PROFILES},
                    "kill_switch": self._kill_switch_info(store)}

    def ruleset(self):
        parts = []
        try:
            parts.append(self.ufw("status", "verbose"))
        except Failed as e:
            parts.append("ufw status: %s" % e)
        try:
            parts.append(self.ufw("show", "added"))
        except Failed as e:
            parts.append("ufw show added: %s" % e)
        try:
            raw = self.ufw("show", "raw")
            parts.append(raw)
        except Failed as e:
            parts.append("ufw show raw: %s" % e)
        return "\n\n".join(parts)

    def export(self):
        st = self.state()
        rules = []
        for r in st["rules"]:
            if r.get("route") or r["id"].startswith(("block-all-", "killswitch-")):
                continue
            rules.append({k: r[k] for k in FIELDS if k in r})
        return {"format": POLICY_FORMAT, "version": 1, "exported": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "enabled": st["enabled"], "logging": st["logging"], "defaults": st["defaults"],
                "networks": st["categories"], "block_all": st["block_all"], "rules": rules}

    # ---- changes
    def _apply_rule(self, store, rid, cats, present, mode=None):
        r = store.rules[rid]
        done = []
        try:
            if r.get("enabled"):
                for s in specs_for(r, cats, present):
                    self.apply_spec(s, mode=mode)
                    done.append(s)
        except Failed:
            for s in reversed(done):
                try:
                    self.remove_spec(s)
                except Failed:
                    pass
            r["applied"] = []
            raise
        r["applied"] = done

    def _unapply_rule(self, store, rid):
        r = store.rules[rid]
        still_owned = set()
        for other_id, other in store.rules.items():
            if other_id != rid and other.get("enabled"):
                for s in other.get("applied", []):
                    still_owned.add(spec_key(s))
        for s in list(r.get("applied", [])):
            if spec_key(s) not in still_owned:
                self.remove_spec(s)
        r["applied"] = []

    def _protected_spec_keys(self, store, cats, present):
        """Normalized UFW spec keys belonging to built-in protected switch rules."""
        keys = set()
        for pid, pr in store.rules.items():
            if not pid.startswith(PROTECTED_PREFIXES):
                continue
            for s in pr.get("applied", []):
                keys.add(spec_key(s))
            if pr.get("enabled"):
                for s in specs_for(pr, cats, present):
                    keys.add(spec_key(s))
        return keys

    def _check_protected_alias(self, store, rule, cats, present):
        """Refuse any user rule whose normalized UFW spec key aliases a protected rule."""
        prot = self._protected_spec_keys(store, cats, present)
        if not prot:
            return
        for s in specs_for(rule, cats, present):
            if spec_key(s) in prot:
                raise Invalid("this rule conflicts with a protected built-in switch rule (Block all or VPN Kill Switch)")

    def _known_profiles(self):
        return {p["name"] for p in read_profiles(self.paths)}

    def _adopt(self, store, rid, cats):
        """A rule made with the ufw command becomes this app's (it is deleted from ufw and made
        again from the store)."""
        st_rules = {r["id"]: r for r in self._foreign(cats, store)}
        t = st_rules.get(rid)
        if t is None:
            raise Invalid("no rule %s" % _short(rid))
        rule = rule_from_tuple(t["tuple"], cats)
        rule["name"] = rule["name"] or describe(rule)
        self.remove_spec(spec_from_tuple(t["tuple"]))
        nid = new_id(rule, store.rules)
        rule["applied"] = []
        store.rules[nid] = rule
        store.data["order"].append(nid)
        return nid

    def _foreign(self, cats, store):
        owned = set()
        for r in store.rules.values():
            owned.update(spec_key(s) for s in r.get("applied", []))
        out = []
        for t in ufw_rules(self.paths):
            if t["key"] in owned:
                continue
            out.append({"id": "ufw-" + hashlib.sha1(t["key"].encode()).hexdigest()[:12], "tuple": t})
        return out

    def _resolve(self, store, rid, cats):
        if rid in store.rules:
            return rid
        if rid.startswith("ufw-"):
            f = {r["id"]: r for r in self._foreign(cats, store)}.get(rid)
            if f is not None and f["tuple"].get("route"):
                raise Invalid("routed rules (ufw route) are shown only; change them with the ufw command")
            return self._adopt(store, rid, cats)
        raise Invalid("no rule %s" % _short(rid))

    def add_rule(self, fields):
        with self.lock:
            store = Store(self.paths)
            cats = self.categories(store)
            present = self.present()
            r = validate_rule(fields, self._known_profiles())
            self._check_protected_alias(store, r, cats, present)
            rid = new_id(r, store.rules)
            r["applied"] = []
            store.rules[rid] = r
            store.data["order"].append(rid)
            try:
                self._apply_rule(store, rid, cats, present)
            except Failed:
                store.rules.pop(rid, None)
                store.save()
                raise
            store.save()
            return rid

    def update_rule(self, rid, fields):
        with self.lock:
            store = Store(self.paths)
            cats = self.categories(store)
            present = self.present()
            r = validate_rule(fields, self._known_profiles())
            rid = self._resolve(store, rid, cats)
            if rid.startswith("block-all-"):
                raise Invalid("this rule belongs to 'Block all incoming connections' (Turn on or off)")
            if rid.startswith("killswitch-"):
                raise Invalid("this rule belongs to the VPN Kill Switch (use Turn off Kill Switch)")
            self._check_protected_alias(store, r, cats, present)
            old = store.rules[rid]
            self._unapply_rule(store, rid)
            r["applied"] = []
            store.rules[rid] = r
            try:
                self._apply_rule(store, rid, cats, present)
            except Failed:
                store.rules[rid] = old          # put the old one back as it was
                old["applied"] = []
                try:
                    self._apply_rule(store, rid, cats, present)
                finally:
                    store.save()
                raise
            store.save()
            return rid

    def set_rules_enabled(self, ids, on):
        with self.lock:
            store = Store(self.paths)
            cats = self.categories(store)
            present = self.present()
            for rid in ids:
                rid = self._resolve(store, rid, cats)
                if rid.startswith(PROTECTED_PREFIXES):
                    raise Invalid("built-in switch rules cannot be edited directly; use their switch instead")
                r = store.rules[rid]
                if on:
                    self._check_protected_alias(store, r, cats, present)
                if bool(r.get("enabled")) == bool(on) and (not on or r.get("applied")):
                    continue
                self._unapply_rule(store, rid)
                r["enabled"] = bool(on)
                self._apply_rule(store, rid, cats, present)
                store.save()
            store.save()

    def delete_rules(self, ids):
        with self.lock:
            store = Store(self.paths)
            cats = self.categories(store)
            foreign = {r["id"]: r for r in self._foreign(cats, store)}
            for rid in ids:
                if rid in store.rules:
                    if rid.startswith(PROTECTED_PREFIXES):
                        raise Invalid("built-in switch rules cannot be deleted directly; use their switch instead")
                    self._unapply_rule(store, rid)
                    del store.rules[rid]
                    store.save()
                elif rid in foreign:
                    if foreign[rid]["tuple"].get("route"):
                        raise Invalid("routed rules (ufw route) are shown only; change them with the ufw command")
                    self.remove_spec(spec_from_tuple(foreign[rid]["tuple"]))
                else:
                    raise Invalid("no rule %s" % _short(rid))
            store.save()

    def set_allowed_app(self, key, private, public):
        """Allowed apps: the Private / Public boxes of one row. key = 'app:<profile>' or 'rule:<id>'."""
        with self.lock:
            store = Store(self.paths)
            cats = self.categories(store)
            present = self.present()
            profs = [p for p, on in (("private", private), ("public", public)) if on]
            kind, _, name = key.partition(":")
            if kind == "rule":
                if name.startswith(PROTECTED_PREFIXES):
                    raise Invalid("built-in switch rules cannot be edited directly; use their switch instead")
                rid = self._resolve(store, name, cats)
                if rid.startswith(PROTECTED_PREFIXES):
                    raise Invalid("built-in switch rules cannot be edited directly; use their switch instead")
                r = store.rules[rid]
                if profs:
                    self._check_protected_alias(store, dict(r, profiles=profs, enabled=True), cats, present)
                self._unapply_rule(store, rid)
                if profs:
                    r["profiles"] = profs
                r["enabled"] = bool(profs)
                self._apply_rule(store, rid, cats, present)
                store.save()
                return
            if kind != "app" or name not in self._known_profiles():
                raise Invalid("no application profile %r" % (_short(name),))
            self._allow_app(store, cats, present, name, profs)
            store.save()

    def lan_subnets(self, profs, cats):
        """The IPv4 subnets of the connected interfaces whose network type is in profs."""
        up = {i["name"] for i in self.ifaces_fn() if i.get("state") == "up"}
        subs = self.subnets_fn()
        out = []
        for iface, c in sorted(cats.items()):
            if c in profs and iface in up:
                for n in subs.get(iface, []):
                    if n not in out:
                        out.append(n)
        return out

    def _app_rules(self, store, name):
        lan = name in LAN_ONLY
        return [rid for rid, r in store.rules.items() if r.get("app") == name and r["direction"] == "in"
                and r["action"] == "allow" and not r["local_addresses"] and not r.get("interface")
                and (not r["remote_addresses"] or (lan and all(is_private_net(a) for a in r["remote_addresses"])))]

    def _allow_app(self, store, cats, present, name, profs):
        """The Private / Public boxes of one application profile (all checks before any change)."""
        lan = name in LAN_ONLY
        subnets = self.lan_subnets(profs, cats) if (lan and profs) else []
        if lan and profs and not subnets:
            raise Invalid("%s is allowed only from the local network, and no %s network is connected" % (
                name, " or ".join({"private": "private", "public": "public"}[p] for p in profs)))
        # rules for this app made with the ufw command become this app's
        for f in self._foreign(cats, store):
            t = f["tuple"]
            if t.get("dapp") == name and t["direction"] == "in" and t["action"] == "allow" \
                    and is_any(t["src"]) and is_any(t["dst"]):
                self.remove_spec(spec_from_tuple(t))
        mine = self._app_rules(store, name)
        title = next((p["title"] for p in read_profiles(self.paths) if p["name"] == name), name)
        if not mine:
            if not profs:
                return
            r = validate_rule({"name": title, "group": "Allowed apps", "app": name, "profiles": profs,
                               "remote_addresses": ",".join(subnets)}, {name})
            rid = new_id(r, store.rules)
            r["applied"] = []
            store.rules[rid] = r
            store.data["order"].append(rid)
            mine = [rid]
        for i, rid in enumerate(mine):
            r = store.rules[rid]
            self._unapply_rule(store, rid)
            if i == 0:
                if profs:
                    r["profiles"] = profs
                    if lan:
                        r["remote_addresses"] = subnets
                r["enabled"] = bool(profs)
            else:
                r["enabled"] = False
            self._apply_rule(store, rid, cats, present)
            store.save()

    def set_file_sharing(self, on):
        """nfua-sharing's hook: File and Printer Sharing + Network Discovery on Private networks,
        local subnet only (on), or both unticked (off)."""
        with self.lock:
            known = self._known_profiles()
            missing = [n for n in SHARING if n not in known]
            if missing:
                raise Invalid("the sharing profiles are not installed (%s): run nfua-firewall's install.py --helper" %
                              ", ".join(missing))
            store = Store(self.paths)
            cats = self.categories(store)
            present = self.present()
            profs = ["private"] if on else []
            if on and not self.lan_subnets(profs, cats):
                raise Invalid("no private network is connected: file sharing is allowed only on the local network")
            for name in SHARING:
                self._allow_app(store, cats, present, name, profs)
            store.save()

    def get_file_sharing(self):
        store = Store(self.paths)
        for name in SHARING:
            ok = [rid for rid in self._app_rules(store, name)
                  if store.rules[rid].get("enabled") and "private" in store.rules[rid]["profiles"]
                  and store.rules[rid].get("applied")]
            if not ok:
                return False
        return True

    def set_enabled(self, on, add_first=()):
        with self.lock:
            if on:
                known = self._known_profiles()
                for f in add_first:                 # all checked before the first one is added
                    validate_rule(f, known)
                for f in add_first:
                    self.add_rule(f)
                self.ufw("--force", "enable")
            else:
                self.ufw("disable")

    def set_block_all(self, profile, on):
        if profile not in PROFILES:
            raise Invalid("profile is private or public")
        with self.lock:
            store = Store(self.paths)
            rid = "block-all-" + profile
            label = {"private": "Private networks", "public": "Guest or public networks"}[profile]
            if rid not in store.rules:
                if not on:
                    return
                r = validate_rule({"name": "Block all incoming connections (%s)" % label,
                                   "group": "NFUA Firewall", "action": "deny", "profiles": [profile],
                                   "description": "Turn on or off: block all incoming connections, including "
                                                  "those in the list of allowed apps."}, set())
                r["applied"] = []
                r["enabled"] = False
                store.rules[rid] = r
                store.data["order"].insert(0, rid)
            r = store.rules[rid]
            self._unapply_rule(store, rid)
            if not on:                       # a switch, not a rule: nothing is kept when it is off
                del store.rules[rid]
                store.save()
                return
            r["enabled"] = True
            self._apply_rule(store, rid, self.categories(store), self.present())
            store.save()

    def set_network_category(self, iface, category):
        if not IFACE_RE.match(iface or "") or iface.lower() in UFW_WORDS:
            raise Invalid("not an interface name")
        if category not in PROFILES:
            raise Invalid("category is private or public")
        with self.lock:
            store = Store(self.paths)
            store.networks[iface] = category
            store.save()
            self.reapply(store)

    def reapply(self, store=None):
        """Make every rule that depends on the network categories again."""
        with self.lock:
            store = store or Store(self.paths)
            cats = self.categories(store)
            present = self.present()
            for rid in list(store.data["order"]):
                if rid.startswith("killswitch-"):
                    continue
                r = store.rules.get(rid)
                if r is None or not r.get("enabled"):
                    continue
                if set(r["profiles"]) >= set(PROFILES) and r.get("applied") and not r.get("interface"):
                    continue
                self._unapply_rule(store, rid)
                self._apply_rule(store, rid, cats, present)
                store.save()
            store.save()

    def set_logging(self, level):
        if level not in LOG_LEVELS:
            raise Invalid("logging is one of %s" % ", ".join(LOG_LEVELS))
        with self.lock:
            self.ufw("logging", level)

    def update_app_profile(self, name, ports):
        """Change the ports of one of THIS app's profiles (files nfua-fw-*, or legacy app profiles) and the rules using it."""
        with self.lock:
            prof = next((p for p in read_profiles(self.paths) if p["name"] == name), None)
            if prof is None or not prof["ours"]:
                raise Invalid("only the profiles this app installed (nfua-fw-*) can be changed")
            parts = (ports or "").split("|")
            if len(parts) > 15:
                raise Invalid("at most 15 port entries in one profile")
            for i, p in enumerate(parts):
                num, _, proto = p.replace(" ", "").partition("/")
                if proto not in ("tcp", "udp"):
                    raise Invalid("profile ports look like 51413/tcp|51413/udp")
                # check_ports reads "" and "any" as "every port" (right for a rule); a profile always names
                # its ports: an empty or any entry would open every port of that protocol (audit H5)
                num = check_ports(num)
                if not num:
                    raise Invalid("a profile names its ports (51413/tcp): an empty or 'any' port is not allowed")
                parts[i] = "%s/%s" % (num, proto)
            path = os.path.join(self.paths.apps_dir, prof["file"])
            with open(path, "rb") as f:
                before = f.read()
            cp = configparser.RawConfigParser(strict=False, interpolation=None)
            cp.optionxform = str
            cp.read(path, encoding="utf-8")
            cp.set(name, "ports", "|".join(parts))
            tmp = []
            for sec in cp.sections():
                tmp.append("[%s]" % sec)
                for k, v in cp.items(sec):
                    tmp.append("%s=%s" % (k, v))
                tmp.append("")
            mode = os.stat(path).st_mode & 0o7777
            atomic_write(path, "\n".join(tmp), mode)
            try:
                self.ufw("app", "update", name, ok_texts=("Skipped",))
            except BaseException as e:
                atomic_write_bytes(path, before, mode)          # the profile as it was (its rules keep their ports)
                try:
                    self.ufw("app", "update", name, ok_texts=("Skipped",))
                except Failed:
                    pass
                if isinstance(e, Failed):
                    raise Failed("%s; the profile was put back as it was" % e)
                raise

    def backup(self, why):
        os.makedirs(self.paths.backups, mode=0o755, exist_ok=True)
        path = os.path.join(self.paths.backups, "%s-%s.json" % (time.strftime("%Y%m%d-%H%M%S"), why))
        atomic_write(path, json.dumps(self.export(), indent=1) + "\n")
        return path

    def raw_backup(self, why, files):
        """A byte copy of FILES (ufw's rules files, state.json) in backups/<time>-<why>/: putting them back
        (and `ufw reload`) is the exact undo of what follows."""
        d = os.path.join(self.paths.backups, "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), why))
        n, base = 1, d
        while os.path.exists(d):
            n += 1
            d = "%s-%d" % (base, n)
        os.makedirs(d, mode=0o700)
        for p in files:
            try:
                with open(p, "rb") as f:
                    data = f.read()
            except FileNotFoundError:
                continue
            atomic_write_bytes(os.path.join(d, os.path.basename(p)), data, 0o600)
        return d

    def ufw_reset(self):
        """ufw reset names its copies of the rules files by the second: a second reset in the same
        second refuses ('... already exists'), so wait for the next second and try once more."""
        try:
            self.ufw("--force", "reset")
        except Failed as e:
            if "already exists" not in str(e):
                raise
            time.sleep(1.1)
            self.ufw("--force", "reset")

    def _kill_switch_info(self, store):
        ks = store.data.get("kill_switch")
        if not isinstance(ks, dict) or not ks.get("active"):
            return {"active": False, "allow_lan": True, "vpn_name": "", "interfaces": [], "endpoints": [],
                    "was_enabled": False}
        return {"active": True, "allow_lan": bool(ks.get("allow_lan", True)),
                "vpn_name": str(ks.get("vpn_name") or ""),
                "interfaces": list(ks.get("interfaces") or []),
                "endpoints": list(ks.get("endpoints") or []),
                "was_enabled": bool(ks.get("was_enabled", False))}

    def get_vpn_kill_switch(self):
        with self.lock:
            return self._kill_switch_info(Store(self.paths))

    @staticmethod
    def _parse_kill_switch_endpoint(raw):
        s = (raw or "").strip()
        if not s:
            raise Invalid("empty VPN endpoint")
        proto = "any"
        if "/" in s:
            head, _, tail = s.rpartition("/")
            if tail.lower() in PROTOCOLS:
                proto = tail.lower()
                s = head
        port = ""
        if s.startswith("["):
            host, sep, rest = s[1:].partition("]")
            if not sep:
                raise Invalid("bad IPv6 endpoint: %r" % (_short(raw),))
            if rest.startswith(":"):
                port = check_ports(rest[1:])
            elif rest:
                raise Invalid("bad IPv6 endpoint: %r" % (_short(raw),))
        elif s.count(":") == 1:
            host, _, p = s.partition(":")
            port = check_ports(p)
        else:
            host = s
        try:
            addr = norm_addr(host)
        except ValueError:
            raise Invalid("not an IP address or network: %r" % (_short(host),))
        if addr == "any":
            raise Invalid("VPN endpoint cannot be 'any'")
        return addr, port, proto

    @staticmethod
    def _validate_kill_switch(options):
        if options is None:
            options = {}
        if not isinstance(options, dict):
            raise Invalid("kill switch options must be a dictionary")
        vpn_name = str(options.get("vpn_name") or "VPN").strip()
        if not NAME_RE.match(vpn_name):
            raise Invalid("invalid VPN name")
        allow_lan = bool(options.get("allow_lan", True))
        raw_ifaces = options.get("interfaces")
        if raw_ifaces is None:
            raw_ifaces = ["tun+", "wg+"]
        if not isinstance(raw_ifaces, (list, tuple)):
            raise Invalid("interfaces must be a list")
        ifaces = []
        for x in raw_ifaces:
            iface = str(x or "").strip()
            if not iface or not TUN_IFACE_RE.match(iface) or iface.lower() in UFW_WORDS:
                raise Invalid("invalid tunnel interface: %r" % (_short(x),))
            if iface not in ifaces:
                ifaces.append(iface)
        if not ifaces:
            ifaces = ["tun+", "wg+"]
        if len(ifaces) > 8:
            raise Invalid("at most 8 tunnel interfaces")
        raw_eps = options.get("endpoints") or []
        if not isinstance(raw_eps, (list, tuple)) or len(raw_eps) > 16:
            raise Invalid("endpoints must be a list of at most 16 items")
        endpoints = []
        ep_strs = []
        for x in raw_eps:
            addr, port, proto = Firewall._parse_kill_switch_endpoint(str(x))
            endpoints.append((addr, port, proto))
            ep_strs.append("%s%s%s" % (addr, (":" + port) if port else "", ("/" + proto) if proto != "any" else ""))
        return vpn_name, allow_lan, ifaces, endpoints, ep_strs

    def set_vpn_kill_switch(self, on, options=None):
        """Enable or disable the VPN Kill Switch (allow only tunnel interfaces, VPN endpoints, DHCP, and
        optionally LAN subnets; deny all other outgoing traffic). Turns ufw on if it was off and restores
        the previous on/off state when turned off."""
        with self.lock:
            if on:
                vpn_name, allow_lan, ifaces, endpoints, ep_strs = self._validate_kill_switch(options)
            store = Store(self.paths)
            snap = self.snapshot()
            try:
                for rid in [k for k in list(store.data["order"]) if k.startswith("killswitch-")]:
                    if rid in store.rules:
                        self._unapply_rule(store, rid)
                        store.rules.pop(rid, None)
                store.data["order"] = [k for k in store.data["order"] if k in store.rules]
                if not on:
                    ks = store.data.pop("kill_switch", None)
                    store.save()
                    if isinstance(ks, dict) and ks.get("was_enabled") is False:
                        self.ufw("disable")
                    return
                prev = store.data.get("kill_switch")
                if isinstance(prev, dict) and prev.get("active"):
                    was_enabled = bool(prev.get("was_enabled", False))
                else:
                    was_enabled = read_kv(os.path.join(self.paths.etc_ufw, "ufw.conf")).get("ENABLED", "no") == "yes"
                cats = self.categories(store)
                present = self.present()
                rules = []
                for idx, iface in enumerate(ifaces):
                    rules.append(("killswitch-iface-%d" % idx, {
                        "name": "VPN Kill Switch (%s): tunnel %s" % (vpn_name, iface),
                        "description": "Allow outgoing traffic through VPN tunnel interface.",
                        "group": "VPN Kill Switch", "direction": "out", "action": "allow", "protocol": "any",
                        "local_ports": "", "remote_ports": "", "local_addresses": [], "remote_addresses": [],
                        "profiles": list(PROFILES), "app": "", "program": "", "interface": iface, "enabled": True,
                    }))
                for idx, (addr, port, proto) in enumerate(endpoints):
                    rules.append(("killswitch-ep-%d" % idx, {
                        "name": "VPN Kill Switch (%s): server" % vpn_name,
                        "description": "Allow connecting to the VPN server endpoint.",
                        "group": "VPN Kill Switch", "direction": "out", "action": "allow", "protocol": proto,
                        "local_ports": "", "remote_ports": port, "local_addresses": [], "remote_addresses": [addr],
                        "profiles": list(PROFILES), "app": "", "program": "", "interface": "", "enabled": True,
                    }))
                rules.append(("killswitch-dhcp4", {
                    "name": "VPN Kill Switch (%s): DHCP" % vpn_name,
                    "description": "Allow DHCP lease requests.",
                    "group": "VPN Kill Switch", "direction": "out", "action": "allow", "protocol": "udp",
                    "local_ports": "68", "remote_ports": "67", "local_addresses": [], "remote_addresses": [],
                    "profiles": list(PROFILES), "app": "", "program": "", "interface": "", "enabled": True,
                }))
                if allow_lan:
                    rules.append(("killswitch-lan4", {
                        "name": "VPN Kill Switch (%s): local network" % vpn_name,
                        "description": "Allow local network, SMB file shares and printers.",
                        "group": "VPN Kill Switch", "direction": "out", "action": "allow", "protocol": "any",
                        "local_ports": "", "remote_ports": "", "local_addresses": [],
                        "remote_addresses": ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
                                             "224.0.0.0/24", "239.255.255.250"],
                        "profiles": list(PROFILES), "app": "", "program": "", "interface": "", "enabled": True,
                    }))
                    rules.append(("killswitch-lan6", {
                        "name": "VPN Kill Switch (%s): local network IPv6" % vpn_name,
                        "description": "Allow IPv6 local network discovery.",
                        "group": "VPN Kill Switch", "direction": "out", "action": "allow", "protocol": "any",
                        "local_ports": "", "remote_ports": "", "local_addresses": [],
                        "remote_addresses": ["fe80::/10", "fc00::/7", "ff02::/16"],
                        "profiles": list(PROFILES), "app": "", "program": "", "interface": "", "enabled": True,
                    }))
                deny_rule = ("killswitch-deny", {
                    "name": "VPN Kill Switch (%s): block outside VPN" % vpn_name,
                    "description": "Block all outgoing traffic outside the VPN tunnel.",
                    "group": "VPN Kill Switch", "direction": "out", "action": "deny", "protocol": "any",
                    "local_ports": "", "remote_ports": "", "local_addresses": [], "remote_addresses": [],
                    "profiles": list(PROFILES), "app": "", "program": "", "interface": "", "enabled": True,
                })
                # Prepend killswitch-deny first, then prepend allow rules in reverse order so allow rules
                # occupy positions 1..N, killswitch-deny sits at N+1, and all user rules sit below N+1.
                drid, dr = deny_rule
                dr["applied"] = []
                store.rules[drid] = dr
                if drid in store.data["order"]:
                    store.data["order"].remove(drid)
                store.data["order"].insert(0, drid)
                self._apply_rule(store, drid, cats, present, mode="prepend" if self._has_rules() else "add")
                for rid, r in reversed(rules):
                    r["applied"] = []
                    store.rules[rid] = r
                    if rid in store.data["order"]:
                        store.data["order"].remove(rid)
                    store.data["order"].insert(0, rid)
                    self._apply_rule(store, rid, cats, present, mode="prepend" if self._has_rules() else "add")
                store.data["kill_switch"] = {"active": True, "was_enabled": was_enabled, "vpn_name": vpn_name,
                                             "allow_lan": allow_lan, "interfaces": ifaces, "endpoints": ep_strs}
                store.save()
                if read_kv(os.path.join(self.paths.etc_ufw, "ufw.conf")).get("ENABLED", "no") != "yes":
                    self.ufw("--force", "enable")
            except BaseException:
                self.roll_back(snap)
                raise

    def restore_defaults(self):
        with self.lock:
            path = self.backup("before-restore-defaults")
            self.ufw_reset()
            store = Store(self.paths)
            store.data["rules"] = {}
            store.data["order"] = []
            store.data.pop("kill_switch", None)
            store.save()
            return path

    def import_policy(self, text):
        with self.lock:
            try:
                pol = json.loads(text)
            except ValueError:
                raise Invalid("not a policy file (JSON)")
            valid_formats = (POLICY_FORMAT,) + ((OLD_POLICY_FORMAT,) if OLD_POLICY_FORMAT else ())
            if not isinstance(pol, dict) or pol.get("format") not in valid_formats:
                raise Invalid("not an NFUA Firewall policy file")
            known = self._known_profiles()
            rules = pol.get("rules", [])
            if not isinstance(rules, list) or len(rules) > 500:
                raise Invalid("the policy has no rule list (or more than 500 rules)")
            clean_rules = []
            for f in rules:
                if not isinstance(f, dict):
                    raise Invalid("a rule is a dictionary")
                f = dict(f)
                for k in ("local_addresses", "remote_addresses"):
                    if isinstance(f.get(k), list):
                        f[k] = ",".join(f[k])
                clean_rules.append((f, validate_rule(f, known)))
            level = pol.get("logging", "low")
            if level not in LOG_LEVELS:
                raise Invalid("bad logging level in the policy")
            path = self.backup("before-import")
            snap = self.snapshot()
            try:
                self.ufw_reset()
                store = Store(self.paths)
                store.data["rules"] = {}
                store.data["order"] = []
                store.data.pop("kill_switch", None)
                store.save()
                for f, _r in clean_rules:
                    self.add_rule(f)
                for p, on in (pol.get("block_all") or {}).items():
                    if p in PROFILES and on is True:
                        self.set_block_all(p, True)
                self.ufw("logging", level)
                if pol.get("enabled"):
                    self.ufw("--force", "enable")
            except BaseException as e:
                undo = self.roll_back(snap)
                if isinstance(e, (Failed, Invalid)):
                    raise type(e)("%s; the import was undone: %s (backup %s)" % (e, undo, path))
                raise
            return path

    # ---- old application profile names (APP_RENAMES): ufw's rules and this service's record follow
    def rename_apps(self, renames=None, dry=False):
        """Rename the application names of ufw's rules and of state.json from old profile names to the
        new ones, for each pair whose NEW profile is installed (so a rule never points at a profile that
        is not there). Rule order, ports, interfaces, addresses and everything else stay; ufw reloads
        when it is on. A copy of the rules (the export) goes to backups/ first, and a failure puts ufw's
        files and state.json back. Returns the lines that say what was (or would be) renamed."""
        with self.lock:
            known = self._known_profiles()
            todo = {o: n for o, n in (renames or APP_RENAMES) if n in known and o != n}
            if not todo:
                return []
            names = dict(todo, **{o: n for o, n in TITLE_RENAMES})       # rule names / comments
            said, texts = [], {}
            for name in ("user.rules", "user6.rules"):
                p = os.path.join(self.paths.etc_ufw, name)
                try:
                    with open(p, encoding="utf-8") as f:
                        text = f.read()
                except OSError:
                    continue
                new, n = rename_app_lines(text, todo, names)
                if n:
                    texts[p] = new
                    said.append("%s: %d ufw rule line(s) renamed" % (name, n))
            store = Store(self.paths)
            moved = 0
            for r in store.rules.values():
                if r.get("app") not in todo and not any(sp.get("app") in todo for sp in r.get("applied", [])):
                    continue                              # only the rules of a renamed app
                hit = False
                if r.get("app") in todo:
                    r["app"], hit = todo[r["app"]], True
                if r.get("name") in names:
                    r["name"], hit = names[r["name"]], True
                if str(r.get("description", "")).startswith("Incoming BitTorrent peers"):
                    r["description"], hit = "Incoming torrent peers" + r["description"][len("Incoming BitTorrent peers"):], True
                for sp in r.get("applied", []):
                    if sp.get("app") in todo:
                        sp["app"], hit = todo[sp["app"]], True
                        if sp.get("comment") in names:
                            sp["comment"] = names[sp["comment"]]
                moved += hit
            if moved:
                said.append("state.json: %d rule(s) renamed" % moved)
            if not said:
                return []
            said = ["%s -> %s" % (o, n) for o, n in sorted(todo.items())] + said
            if dry:
                return said
            backup = self.raw_backup("before-app-rename", list(texts) + [self.paths.state_file])
            try:
                self.backup("before-app-rename")          # the policy export too (Import can load it)
            except Exception as e:                         # noqa: BLE001  (the byte copy above is the undo)
                said.append("no policy export: %s" % e)
            snap = self.snapshot()
            try:
                for p, text in texts.items():
                    atomic_write(p, text, os.stat(p).st_mode & 0o7777)
                if moved:
                    store.save()
                if read_kv(os.path.join(self.paths.etc_ufw, "ufw.conf")).get("ENABLED", "no") == "yes":
                    self.ufw("reload")
                left = [t for t in ufw_rules(self.paths) if t.get("dapp") in todo or t.get("sapp") in todo]
                if left:
                    raise Failed("%d rule(s) still use an old name" % len(left))
            except BaseException as e:
                undo = self.roll_back(snap)
                if isinstance(e, (Failed, Invalid)):
                    raise Failed("renaming the app profiles failed: %s; %s" % (e, undo))
                raise
            return said + ["backup: %s" % backup]

    # ---- a byte copy of ufw's files around a reset (import): put back when a later step fails
    def snapshot_files(self):
        """ufw's own files a reset or an import can change: every *.rules in /etc/ufw (reset moves them
        away and copies the templates in), ufw.conf (ENABLED, LOGLEVEL), /etc/default/ufw (block all's
        default policy) and this service's state.json."""
        top = self.paths.etc_ufw
        names = sorted(n for n in os.listdir(top) if n.endswith(".rules") and os.path.isfile(os.path.join(top, n)))
        return [os.path.join(top, n) for n in names] + [os.path.join(top, "ufw.conf"), self.paths.default_ufw,
                                                        self.paths.state_file]

    def snapshot(self):
        conf = read_kv(os.path.join(self.paths.etc_ufw, "ufw.conf"))
        files = {}
        for p in self.snapshot_files():
            try:
                with open(p, "rb") as f:
                    files[p] = (f.read(), os.stat(p).st_mode & 0o7777)
            except FileNotFoundError:
                files[p] = None
        return {"files": files, "enabled": conf.get("ENABLED", "no") == "yes"}

    def roll_back(self, snap):
        """Every snapshot file back byte for byte (one the step made is removed), then ufw loads them: enable
        when it was on (reset turned it off), disable when it was off (in case the step turned it on)."""
        bad = []
        for p in set(self.snapshot_files()) | set(snap["files"]):
            old = snap["files"].get(p)
            try:
                if old is None:
                    if os.path.exists(p):
                        os.unlink(p)
                else:
                    atomic_write_bytes(p, old[0], old[1])
            except OSError as e:
                bad.append("%s: %s" % (p, e))
        try:
            if snap["enabled"]:
                self.ufw("--force", "enable")
            else:
                self.ufw("disable")
        except Failed as e:
            bad.append("ufw %s: %s" % ("enable" if snap["enabled"] else "disable", e))
        return ("ufw's rules and settings are back as they were (firewall %s)" % ("on" if snap["enabled"] else "off")
                if not bad else "putting it back failed in part: " + "; ".join(bad))


# --------------------------------------------------------------------------- caller checks
def agent_in_tree(pid, stop_pid=1, proc="/proc"):
    """The pid of the first process from `pid` up to (not including) `stop_pid` whose environment
    has an agent-session marker variable, or -1 when `pid` is invalid, prefixes cannot be loaded,
    a process cannot be read, a cycle or `ppid <= 0` is hit, or the chain is deeper than MAX_DEPTH
    (fail closed), else None."""
    prefixes, _label = _load_automation()
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0 or not prefixes:
        return -1
    seen = set()
    while pid > 1 and pid != stop_pid:
        if pid in seen or len(seen) >= MAX_DEPTH:
            return -1
        seen.add(pid)
        try:
            with open("%s/%d/environ" % (proc, pid), "rb") as f:
                env = f.read()
            with open("%s/%d/stat" % (proc, pid), "rb") as f:
                stat = f.read()
        except OSError:
            return -1
        for item in env.split(b"\0"):
            if item.startswith(prefixes):
                return pid
        try:
            ppid = int(stat[stat.rindex(b")") + 2:].split()[1])
        except (ValueError, IndexError):
            return -1
        if ppid <= 0:
            return -1
        pid = ppid
    return None


class PolkitAuthority:
    """polkit on the system bus."""

    def __init__(self, conn):
        self.conn = conn

    def check(self, sender, action, interactive):
        from gi.repository import Gio, GLib
        subject = ("system-bus-name", {"name": GLib.Variant("s", sender)})
        try:
            r = self.conn.call_sync("org.freedesktop.PolicyKit1", "/org/freedesktop/PolicyKit1/Authority",
                                    "org.freedesktop.PolicyKit1.Authority", "CheckAuthorization",
                                    GLib.Variant("((sa{sv})sa{ss}us)", (subject, action, {}, 1 if interactive else 0, "")),
                                    GLib.VariantType("((bba{ss}))"), Gio.DBusCallFlags.NONE, 600000, None)
        except GLib.Error as e:                        # e.g. the action is not registered: refused
            return "no", "polkit: %s" % e.message
        ok, _challenge, details = r.unpack()[0]
        if ok:
            return "yes", ""
        if details.get("polkit.dismissed"):
            return "dismissed", "the request was dismissed"
        return "no", "not authorized"


# --------------------------------------------------------------------------- D-Bus
class Service:
    def __init__(self, conn, firewall, authority, stop_pid=1, idle=IDLE_SECONDS, on_idle=None):
        from gi.repository import Gio
        self.conn = conn
        self.fw = firewall
        self.authority = authority
        self.stop_pid = stop_pid
        self.idle = idle
        self.on_idle = on_idle
        self.busy = 0
        self.last = time.monotonic()
        self.calls = 0
        self.slots = threading.BoundedSemaphore(MAX_CALLS)
        self.regs = []
        for _name, obj, iface, _err in NAMES:
            info = Gio.DBusNodeInfo.new_for_xml(XML.replace("@IFACE@", iface))
            self.regs.append(conn.register_object(obj, info.interfaces[0], self._call, None, None))
        self.reg = self.regs[0]

    def changed(self, method):
        from gi.repository import GLib
        for _name, obj, iface, _err in NAMES:
            self.conn.emit_signal(None, obj, iface, "Changed", GLib.Variant("(s)", (method,)))

    def _caller(self, sender):
        from gi.repository import GLib
        r = self.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                "GetConnectionUnixProcessID", GLib.Variant("(s)", (sender,)),
                                GLib.VariantType("(u)"), 0, 5000, None)
        pid = r.unpack()[0]
        r = self.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                "GetConnectionUnixUser", GLib.Variant("(s)", (sender,)),
                                GLib.VariantType("(u)"), 0, 5000, None)
        return pid, r.unpack()[0]

    def log(self, uid, pid, method, args, result):
        safe_args = json.dumps(_clip_log_value(args), default=str)[:400]
        line = "%s uid=%s pid=%s %s %s -> %s\n" % (
            time.strftime("%Y-%m-%dT%H:%M:%S"), uid, pid,
            _short(method, 64), safe_args, _short(result, 240))
        try:
            os.makedirs(self.fw.paths.state_dir, mode=0o755, exist_ok=True)
            log_path = self.fw.paths.log_file
            try:
                if os.path.getsize(log_path) >= LOG_MAX_BYTES:
                    os.replace(log_path, log_path + ".1")
            except OSError:
                pass
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            pass

    def _call(self, conn, sender, path, iface, method, params, invocation):
        if not self.slots.acquire(blocking=False):      # MAX_CALLS already running: no new thread
            invocation.return_dbus_error(ERR + "Busy", "the firewall service is busy with %d calls; try again"
                                         % MAX_CALLS)
            return
        try:
            args = params.unpack()
            threading.Thread(target=self._slot, args=(sender, method, args, invocation), daemon=True,
                             name="call-" + method).start()
        except BaseException:
            self.slots.release()
            raise
        self.busy += 1
        self.calls += 1
        self.last = time.monotonic()

    def _slot(self, sender, method, args, invocation):
        try:
            self._work(sender, method, args, invocation)
        finally:
            self.slots.release()

    def _finish(self, invocation, value=None, error=None):
        from gi.repository import GLib

        def done():
            if error:
                invocation.return_dbus_error(ERR + error[0], error[1])
            else:
                invocation.return_value(value)
            self.busy -= 1
            self.last = time.monotonic()
            return False
        GLib.idle_add(done)

    def _work(self, sender, method, args, invocation):
        action = METHOD_ACTIONS.get(method)
        uid = pid = "?"
        authorized = False
        try:
            pid, uid = self._caller(sender)
            if action != ACTION_READ:
                who = agent_in_tree(pid, self.stop_pid)
                if who is not None:
                    return self._finish(invocation, error=("AutomationSession", AGENT_WORDS % who))
            verdict, why = self.authority.check(sender, action, action != ACTION_READ)
            if verdict != "yes":
                return self._finish(invocation, error=("Dismissed" if verdict == "dismissed" else "NotAuthorized",
                                                       why or "not authorized"))
            authorized = True
            value = self._do(method, args)
            if action != ACTION_READ:
                self.log(uid, pid, method, args, "done")
                self.changed(method)
            return self._finish(invocation, value=value)
        except Invalid as e:
            if authorized and action != ACTION_READ:
                self.log(uid, pid, method, args, "invalid: %s" % _short(e, 160))
            return self._finish(invocation, error=("Invalid", str(e)))
        except Failed as e:
            if authorized and action != ACTION_READ:
                self.log(uid, pid, method, args, "failed: %s" % _short(e, 160))
            if authorized:
                self.changed(method)
            return self._finish(invocation, error=("Failed", str(e)))
        except Exception as e:                         # never leave a caller hanging
            if authorized and action != ACTION_READ:
                self.log(uid, pid, method, args, "error: %s: %s" % (type(e).__name__, _short(e, 120)))
            return self._finish(invocation, error=("Failed", "%s: %s" % (type(e).__name__, e)))

    def _do(self, method, a):
        from gi.repository import GLib
        fw = self.fw
        s = lambda v: GLib.Variant("(s)", (v,))          # noqa: E731
        if method == "GetState":
            return s(json.dumps(fw.state()))
        if method == "GetRuleset":
            return s(fw.ruleset())
        if method == "ExportPolicy":
            return s(json.dumps(fw.export(), indent=1))
        if method == "AddRule":
            return s(fw.add_rule(a[0]))
        if method == "UpdateRule":
            return s(fw.update_rule(a[0], a[1]))
        if method == "SetRulesEnabled":
            fw.set_rules_enabled(list(a[0]), a[1])
            return None
        if method == "DeleteRules":
            fw.delete_rules(list(a[0]))
            return None
        if method == "SetAllowedApp":
            fw.set_allowed_app(a[0], a[1], a[2])
            return None
        if method == "SetEnabled":
            fw.set_enabled(a[0], list(a[1]))
            return None
        if method == "SetBlockAll":
            fw.set_block_all(a[0], a[1])
            return None
        if method == "SetNetworkCategory":
            fw.set_network_category(a[0], a[1])
            return None
        if method == "SetLogging":
            fw.set_logging(a[0])
            return None
        if method == "UpdateAppProfile":
            fw.update_app_profile(a[0], a[1])
            return None
        if method == "SetFileSharing":
            fw.set_file_sharing(a[0])
            return None
        if method == "GetFileSharing":
            return GLib.Variant("(b)", (fw.get_file_sharing(),))
        if method == "SetVpnKillSwitch":
            fw.set_vpn_kill_switch(a[0], a[1])
            return None
        if method == "GetVpnKillSwitch":
            return s(json.dumps(fw.get_vpn_kill_switch()))
        if method == "RestoreDefaults":
            return s(fw.restore_defaults())
        if method == "ImportPolicy":
            return s(fw.import_policy(a[0]))
        raise Invalid("unknown method %s" % _short(method))

    def idle_check(self):
        if self.busy == 0 and time.monotonic() - self.last > self.idle:
            if self.on_idle:
                self.on_idle()
            return False
        return True


def migrate_state(new=STATE_DIR, old=OLD_STATE_DIR):
    """Once: the old state folder (rule names, networks, backups, log) copied to the new one when the
    new one has no state yet. The old folder stays (install.py --root-rename --undo goes back to it).
    Returns True when it copied."""
    import shutil
    if not old or os.path.exists(os.path.join(new, "state.json")) or not os.path.isfile(os.path.join(old, "state.json")):
        return False
    tmp = new + ".migrating-%d" % os.getpid()
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(old, tmp, symlinks=True)
    if os.path.isdir(new):                        # an empty new folder (made before any state): replace it
        shutil.rmtree(new)
    os.rename(tmp, new)
    return True


def own_names(conn, quit, acquired=None):
    """Own the bus name io.github.nfuaos.Firewall1 and nothing else (H-02: owning a second, old name
    let two activations race, and the loser of the new name took a call down with it). Losing the
    name (or not getting it: another copy has it) ends this copy."""
    from gi.repository import Gio

    def got(_c, _n):
        if acquired:
            acquired()

    def lost(_c, _n):
        quit()
    return [Gio.bus_own_name_on_connection(conn, BUS_NAME, Gio.BusNameOwnerFlags.NONE, got, lost)]


def no_ufw(argv):
    """The runner of a fake-root run (tests): no ufw program ever runs there."""
    return 1, "", "no ufw in a fake root"


def rename_apps_cli(argv):
    """nfua-firewall-service --rename-apps [--dry-run] [--root DIR]: install.py --helper runs this (as
    root, the installed copy) after it installed the renamed app profiles and before it removes the old
    files. --root DIR = a fake root (tests; no ufw runs, no root needed)."""
    dry = "--dry-run" in argv
    root = ""
    if "--root" in argv:
        i = argv.index("--root")
        root = argv[i + 1] if i + 1 < len(argv) else ""
        if not root or not os.path.isabs(root) or root == "/":
            print("nfua-firewall-service: --root needs a fake root folder", file=sys.stderr)
            return 2
    elif os.geteuid() != 0 and not dry:
        print("nfua-firewall-service: --rename-apps runs as root", file=sys.stderr)
        return 2
    if root:
        fw = Firewall(Paths(etc_ufw=root + "/etc/ufw", default_ufw=root + "/etc/default/ufw",
                            state_dir=root + STATE_DIR, sys_net=root + "/sys/class/net"),
                      runner=no_ufw, subnets=lambda: {})
    else:
        os.umask(0o022)
        fw = Firewall()
    try:
        lines = fw.rename_apps(dry=dry)
    except (Failed, Invalid) as e:
        print("nfua-firewall-service: %s" % e, file=sys.stderr)
        return 1
    for ln in lines or ["no rule uses an old app profile name"]:
        print("  %s%s" % ("would rename: " if dry and lines else "", ln))
    return 0


def main():
    if "--rename-apps" in sys.argv[1:]:
        return rename_apps_cli(sys.argv[1:])
    if os.geteuid() != 0:
        print("nfua-firewall-service: runs as root, started by the system bus", file=sys.stderr)
        return 2
    os.umask(0o022)
    from gi.repository import Gio, GLib
    try:
        migrate_state()
    except Exception as e:                        # never keep the service from starting
        print("nfua-firewall-service: copying %s: %s" % (OLD_STATE_DIR, e), file=sys.stderr)
    try:
        for ln in Firewall().rename_apps():       # rules that still use an old app profile name
            print("nfua-firewall-service: %s" % ln, file=sys.stderr)
    except Exception as e:                        # never keep the service from starting
        print("nfua-firewall-service: renaming app profiles: %s" % e, file=sys.stderr)
    loop = GLib.MainLoop()
    conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    svc = Service(conn, Firewall(), PolkitAuthority(conn), on_idle=loop.quit)
    own_names(conn, loop.quit)
    GLib.timeout_add_seconds(10, svc.idle_check)
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
