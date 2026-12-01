"""The root service's logic (fwservice.Firewall) against REAL ufw in the unshare sandbox.
No D-Bus here (test_bus.py does that); no screen."""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "service"))
sys.path.insert(0, ROOT)
import wire                                            # noqa: E402,F401  (finds the library)
from nfua_common.testing.check import Checks          # noqa: E402

import fwservice as fs                                 # noqa: E402
import sandbox                                         # noqa: E402

t = Checks("firewall")
before = sandbox.host_checks()
work = tempfile.mkdtemp(prefix="nfua-fw-", dir=os.environ.get("W") or None)
sb = sandbox.Sandbox(work)
sandbox.fake_ifaces(work)
paths = sb.paths()
fw = fs.Firewall(paths, runner=sb.run, subnets=lambda: {"enp1s0": ["10.1.2.0/24"]})


def tuples():
    out = []
    for n in ("user.rules", "user6.rules"):
        with open(os.path.join(paths.etc_ufw, n)) as f:
            out += [x for x in f.read().splitlines() if x.startswith("### tuple ###")]
    return out


def rule(st, name):
    return next((r for r in st["rules"] if r["name"] == name), None)


def first_state():
    t.ok(sb.netns != sandbox.host_checks()["netns"], "ufw runs in its own network namespace", sb.netns)
    st = fw.state()
    t.eq(st["enabled"], False, "starts off (ENABLED=no)")
    t.eq(st["status"], "inactive", "ufw status: inactive")
    t.eq(st["rules"], [], "no rules")
    t.eq(st["defaults"], {"incoming": "drop", "outgoing": "accept", "routed": "drop"}, "default policies")
    names = [b["name"] for b in st["builtin"]]
    for want in ("DHCP client (DHCP-In)", "mDNS (UDP-In)", "Loopback (this PC to itself)",
                 "Replies to connections this PC started", "File and Printer Sharing (Echo Request - ICMPv4-In)",
                 "SSDP / UPnP discovery (UDP-In)"):
        t.ok(want in names, "built-in rule listed: " + want, names)
    profs = {p["name"]: p for p in st["profiles"]}
    t.ok("Torrent Client" in profs and profs["Torrent Client"]["ours"], "our Torrent Client profile is read", list(profs))
    t.ok("CUPS" in profs and not profs["CUPS"]["ours"], "the package's CUPS profile is read (not ours)")
    t.eq(profs.get("Game Store Streaming", {}).get("ports"), "27031:27036/udp|27036,27037/tcp", "game store profile ports")
    t.eq([(n["name"], n["category"], n["state"]) for n in st["networks"]],
         [("enp1s0", "public", "up"), ("enp2s0", "public", "down")], "interfaces default to public")
    t.eq(st["block_all"], {"private": False, "public": False}, "no block-all")


def networks():
    t.raises(fs.Invalid, lambda: fw.set_file_sharing(True), "file sharing refused while no network is private")
    fw.set_network_category("enp1s0", "private")
    st = fw.state()
    t.eq(st["categories"].get("enp1s0"), "private", "enp1s0 is private now")
    t.raises(fs.Invalid, lambda: fw.set_network_category("enp1s0", "domain"), "domain category refused")
    t.raises(fs.Invalid, lambda: fw.set_network_category("bad name!", "private"), "bad interface name refused")


def add_rules():
    rid = fw.add_rule({"name": "Media Server", "remote_addresses": "10.1.2.22", "profiles": ["private"],
                       "group": "Trusted LAN hosts"})
    tp = tuples()
    t.ok(any("allow any any 0.0.0.0/0 any 10.1.2.22 in_enp1s0 comment=" in x for x in tp),
         "host rule: all from 10.1.2.22 on enp1s0", tp)
    t.eq(len(tp), 1, "an IPv4 address makes an IPv4 rule only")
    st = fw.state()
    r = rule(st, "Media Server")
    t.ok(r and r["status"] == "active" and r["id"] == rid and r["origin"] == "nfua-firewall", "host rule active, ours", r)
    t.eq(r["profiles"], ["private"], "host rule profile private")
    fw.add_rule({"name": "UPnP discovery replies", "protocol": "udp", "remote_ports": "1900",
                 "remote_addresses": "10.1.2.0/24", "profiles": ["private"]})
    t.ok(any("allow udp any 0.0.0.0/0 1900 10.1.2.0/24 in_enp1s0" in x for x in tuples()),
         "UPnP replies: udp from LAN source port 1900", tuples())
    fw.add_rule({"name": "Game ports", "protocol": "any", "local_ports": "27031:27036,27040"})
    tp = tuples()
    t.ok(any("allow tcp 27031:27036,27040 0.0.0.0/0 any 0.0.0.0/0 in" in x for x in tp) and
         any("allow udp 27031:27036,27040 0.0.0.0/0 any 0.0.0.0/0 in" in x for x in tp),
         "any protocol + several ports = a TCP and a UDP rule", tp)
    t.ok(any("::/0" in x and "27031" in x for x in tp), "rule without address covers IPv6 too")
    fw.add_rule({"name": "Block telnet", "action": "deny", "protocol": "tcp", "local_ports": "23"})
    st = fw.state()
    t.eq(rule(st, "Block telnet")["position"], 0, "a block rule goes on top (block beats allow)")
    r = rule(st, "Game ports")
    t.eq(r["ufw_count"], 2, "Game ports = 2 ufw rules")
    t.eq(r["protocol"], "any", "Game ports shown as Any protocol")
    fw.add_rule({"name": "Public only web", "protocol": "tcp", "local_ports": "8443", "profiles": ["public"]})
    t.ok(any("allow tcp 8443 0.0.0.0/0 any 0.0.0.0/0 in_enp2s0" in x for x in tuples()),
         "public-only rule lands on the public interface (enp2s0)", tuples())
    t.ok(not any("8443" in x and "enp1s0" in x for x in tuples()), "public-only rule not on the private LAN")
    fw.add_rule({"name": "Out block", "direction": "out", "action": "reject", "protocol": "tcp",
                 "remote_ports": "25", "remote_addresses": "203.0.113.5"})
    t.ok(any("reject tcp 25 203.0.113.5 any 0.0.0.0/0 out" in x for x in tuples()), "outbound reject rule", tuples())
    fw.add_rule({"name": "Rate limited ssh", "action": "limit", "protocol": "tcp", "local_ports": "2222"})
    t.ok(any(x.startswith("### tuple ### limit tcp 2222") for x in tuples()), "limit rule")


def validation():
    bad = [({"name": ""}, "empty name"), ({"name": "x\x07"}, "control character in the name"),
           ({"name": "-evil"}, "leading dash in rule name"),
           ({"name": "--datadir=/tmp"}, "option-like rule name"),
           ({"name": "x", "local_ports": "70000"}, "port over 65535"),
           ({"name": "x", "local_ports": "20:10"}, "range going down"),
           ({"name": "x", "local_ports": "1;rm -rf /"}, "shell text in ports"),
           ({"name": "x", "local_ports": ",".join(str(p) for p in range(100, 116))}, "16 ports"),
           ({"name": "x", "remote_addresses": "300.1.1.1"}, "bad address"),
           ({"name": "x", "remote_addresses": "evil.example.com"}, "host names are not addresses"),
           ({"name": "x", "action": "accept"}, "unknown action word"),
           ({"name": "x", "protocol": "icmp"}, "protocol outside the list"),
           ({"name": "x", "direction": "forward"}, "routed direction"),
           ({"name": "x", "app": "NoSuchApp"}, "unknown app profile"),
           ({"name": "x", "app": "Torrent Client", "local_ports": "80"}, "app rule with ports"),
           ({"name": "x", "profiles": []}, "no profile"),
           ({"name": "x", "profiles": ["domain"]}, "only the domain profile"),
           ({"name": "x", "evil": "1"}, "unknown field"),
           ({"name": 5}, "wrong type"),
           ({"name": "x", "interface": "eth0; ls"}, "bad interface"),
           ({"name": "x", "action": "limit", "direction": "out"}, "limit outbound"),
           ({"name": "x", "local_addresses": "10.1.2.1", "remote_addresses": "fe80::1"}, "mixed IP versions"),
           ({"name": "x", "program": "relative/path"}, "program without a full path")]
    n = len(tuples())
    for fields, what in bad:
        t.raises(fs.Invalid, lambda f=fields: fw.add_rule(f), "refused: " + what)
    t.eq(len(tuples()), n, "nothing reached ufw from the refused requests")
    t.eq(fs.argv_for({"action": "allow", "direction": "in", "iface": "enp1s0", "proto": "tcp", "src": "any",
                      "sport": "", "dst": "any", "dport": "51413", "comment": "a b", "app": ""}),
         ["/usr/sbin/ufw", "allow", "in", "on", "enp1s0", "proto", "tcp", "from", "any", "to", "any", "port",
          "51413", "comment", "a b"], "argv is a list, the name one argument")


def allowed_apps():
    fw.set_allowed_app("app:Torrent Client", True, False)
    tp = tuples()
    t.ok(any("Torrent%20Client - in_enp1s0" in x and x.split()[4] == "tcp" for x in tp) and
         any("Torrent%20Client - in_enp1s0" in x and x.split()[4] == "udp" for x in tp),
         "Torrent Client allowed on Private = app rule on enp1s0 (tcp + udp)", tp)
    st = fw.state()
    r = [x for x in st["rules"] if x.get("app") == "Torrent Client"]
    t.ok(len(r) == 1 and r[0]["profiles"] == ["private"] and r[0]["status"] == "active" and
         r[0]["group"] == "Allowed apps", "one Allowed apps rule for Torrent Client", r)
    fw.set_allowed_app("app:Torrent Client", True, True)
    tp = tuples()
    t.ok(any("Torrent%20Client - in comment" in x or x.endswith("Torrent%20Client - in") for x in tp) and
         not any("Torrent%20Client - in_enp1s0" in x for x in tp), "Private + Public = no interface", tp)
    fw.set_allowed_app("app:Torrent Client", False, False)
    t.ok(not any("Torrent%20Client" in x for x in tuples()), "both boxes off = no ufw rule")
    r = [x for x in fw.state()["rules"] if x.get("app") == "Torrent Client"][0]
    t.eq((r["enabled"], r["status"]), (False, "disabled"), "kept in the list, disabled")
    fw.set_allowed_app("app:Torrent Client", True, False)
    t.raises(fs.Invalid, lambda: fw.set_allowed_app("app:Nope", True, False), "unknown app refused")
    # an app rule made with the ufw command is taken over
    sb.run(["/usr/sbin/ufw", "allow", "CUPS"])
    st = fw.state()
    t.ok(any(x["origin"] == "ufw" and x.get("app") == "CUPS" for x in st["rules"]), "ufw-made CUPS rule shown as ufw's")
    fw.set_allowed_app("app:CUPS", True, False)
    tp = tuples()
    t.ok(any("CUPS - in_enp1s0" in x for x in tp) and not any(x.endswith("CUPS - in") for x in tp),
         "the ufw-made CUPS rule became ours, Private only", tp)
    fw.set_allowed_app("app:CUPS", False, False)


def file_sharing():
    profs = {p["name"]: p for p in fw.state()["profiles"]}
    t.ok(profs["File and Printer Sharing"]["lan_only"] and profs["Network Discovery"]["lan_only"] and
         profs["Game Store Streaming"]["lan_only"] and not profs["Torrent Client"]["lan_only"], "LAN-only profiles marked")
    t.eq(fw.get_file_sharing(), False, "file sharing starts closed")
    fw.set_file_sharing(True)
    tp = tuples()
    for want in ("allow tcp 445 0.0.0.0/0 any 10.1.2.0/24 File%20and%20Printer%20Sharing - in_enp1s0",
                 "allow udp 3702 0.0.0.0/0 any 10.1.2.0/24 Network%20Discovery - in_enp1s0",
                 "allow tcp 5357 0.0.0.0/0 any 10.1.2.0/24 Network%20Discovery - in_enp1s0"):
        t.ok(any(want in x for x in tp), "sharing opens: " + want.split(" 0.0.0.0")[0], tp)
    t.ok(not any(p in x for x in tp for p in (" 137 ", " 138 ", " 139 ")), "no NetBIOS ports")
    t.ok(not any("Sharing" in x and "::/0" in x for x in tp), "LAN only: no IPv6-anywhere rule")
    t.eq(fw.get_file_sharing(), True, "GetFileSharing true")
    fw.set_file_sharing(True)
    t.eq(len([x for x in tuples() if "Sharing" in x or "Discovery" in x]), 3, "a second 'on' adds nothing")
    fw.set_allowed_app("app:Network Discovery", False, False)
    t.eq(fw.get_file_sharing(), False, "one group unticked: not fully open")
    fw.set_file_sharing(False)
    t.ok(not any("Sharing" in x or "Discovery" in x for x in tuples()), "sharing off: both groups closed")
    rows = [r for r in fw.state()["rules"] if r.get("app") in fs.SHARING]
    t.ok(len(rows) == 2 and all(not r["enabled"] for r in rows), "both kept in the list, unticked", rows)
    fw.set_allowed_app("app:Game Store LAN Transfers", True, False)
    t.ok(any("allow tcp 27040 0.0.0.0/0 any 10.1.2.0/24 Game%20Store%20LAN%20Transfers" in x for x in tuples()),
         "the game store's LAN features are allowed from the local subnet only", tuples())
    t.raises(fs.Invalid, lambda: fw.set_allowed_app("app:Game Store LAN Transfers", False, True),
             "LAN-only app on Public refused while no public network is connected")
    fw.set_allowed_app("app:Game Store LAN Transfers", False, False)


def phone_link():
    """NFUA Phone Link (KDE Connect protocol): TCP + UDP 1714-1764, from the local subnet only."""
    profs = {p["name"]: p for p in fw.state()["profiles"]}
    p = profs.get("NFUA Phone Link")
    t.ok(p and p["lan_only"] and p["ours"] and p["ports"] == "1714:1764/tcp|1714:1764/udp" and
         p["file"] == "nfua-fw-phonelink", "NFUA Phone Link profile shipped, LAN only", p)
    t.ok(not any("1714" in x for x in tuples()), "Phone Link starts closed")
    fw.set_allowed_app("app:NFUA Phone Link", True, False)
    tp = [x for x in tuples() if "1714" in x]
    for want in ("allow tcp 1714:1764 0.0.0.0/0 any 10.1.2.0/24 NFUA%20Phone%20Link - in_enp1s0",
                 "allow udp 1714:1764 0.0.0.0/0 any 10.1.2.0/24 NFUA%20Phone%20Link - in_enp1s0"):
        t.ok(any(want in x for x in tp), "Phone Link opens: " + want.split(" 0.0.0.0")[0], tp)
    t.ok(tp and all("10.1.2.0/24" in x and "::/0" not in x for x in tp),
         "Phone Link: only from the local subnet, never from anywhere", tp)
    row = [r for r in fw.state()["rules"] if r.get("app") == "NFUA Phone Link"]
    t.ok(len(row) == 1 and row[0]["name"] == "NFUA Phone Link" and row[0]["remote_addresses"] == ["10.1.2.0/24"],
         "one rule named NFUA Phone Link, scope = the subnet", row)
    t.raises(fs.Invalid, lambda: fw.set_allowed_app("app:NFUA Phone Link", False, True),
             "Phone Link on Public refused while no public network is connected")
    fw.set_allowed_app("app:NFUA Phone Link", False, False)
    t.ok(not any("1714" in x for x in tuples()), "unticked: Phone Link closed again")


def enable_disable_update_delete():
    st = fw.state()
    gid = rule(st, "Game ports")["id"]
    fw.set_rules_enabled([gid], False)
    t.ok(not any("27031" in x for x in tuples()), "disabled rule leaves ufw")
    st = fw.state()
    t.eq(rule(st, "Game ports")["status"], "disabled", "disabled rule kept with its name")
    fw.set_rules_enabled([gid], True)
    t.ok(any("27031" in x for x in tuples()), "enabled again")
    fw.update_rule(gid, {"name": "Game ports", "protocol": "udp", "local_ports": "27036", "profiles": ["private"]})
    tp = tuples()
    t.ok(any("allow udp 27036 0.0.0.0/0 any 0.0.0.0/0 in_enp1s0" in x for x in tp) and
         not any("27031" in x for x in tp), "Properties change replaced the ufw rules", tp)
    t.eq(rule(fw.state(), "Game ports")["id"], gid, "same rule id after a change")
    fw.delete_rules([gid])
    t.ok(not any("27036" in x for x in tuples()) and rule(fw.state(), "Game ports") is None, "deleted")
    t.raises(fs.Invalid, lambda: fw.delete_rules(["nope"]), "deleting an unknown id refused")


def foreign_rules():
    sb.run(["/usr/sbin/ufw", "allow", "8080/tcp"])
    sb.run(["/usr/sbin/ufw", "deny", "from", "198.51.100.7", "comment", "bad host"])
    st = fw.state()
    f1 = rule(st, "ufw: allow TCP 8080")
    f2 = rule(st, "bad host")
    t.ok(f1 and f1["origin"] == "ufw" and f1["profiles"] == ["private", "public"], "ufw-made rule shown, all profiles", f1)
    t.ok(f2 and f2["action"] == "deny" and f2["remote_addresses"] == ["198.51.100.7"], "ufw-made block with its comment", f2)
    fw.set_rules_enabled([f1["id"]], False)
    st = fw.state()
    r = [x for x in st["rules"] if x["local_ports"] == "8080"]
    t.ok(len(r) == 1 and r[0]["origin"] == "nfua-firewall" and r[0]["status"] == "disabled",
         "disabling a ufw-made rule takes it over (kept disabled)", r)
    t.ok(not any("8080" in x for x in tuples()), "and removes it from ufw")
    fw.delete_rules([f2["id"]])
    t.ok(not any("198.51.100.7" in x for x in tuples()), "a ufw-made rule can be deleted")
    fw.delete_rules([r[0]["id"]])


def block_all_and_enable():
    fw.set_block_all("private", True)
    tp = tuples()
    st = fw.state()
    t.eq(st["block_all"]["private"], True, "block all (private) on")
    t.ok(tp[0].startswith("### tuple ### deny any any 0.0.0.0/0 any 0.0.0.0/0 in_enp1s0"), "block-all is ufw's first rule", tp[:2])
    t.raises(fs.Invalid, lambda: fw.update_rule("block-all-private", {"name": "x"}), "block-all rule not editable")
    fw.set_block_all("private", False)
    t.ok(not any("deny any any 0.0.0.0/0 any 0.0.0.0/0 in_enp1s0" in x for x in tuples()), "block all off again")
    t.eq(fw.state()["block_all"]["private"], False, "flag off")
    t.ok(not any(r["id"].startswith("block-all") for r in fw.state()["rules"]), "no leftover block-all rule when off")
    t.raises(fs.Invalid, lambda: fw.set_block_all("domain", True), "domain profile refused")
    t.raises(fs.Invalid, lambda: fw.set_enabled(True, [{"name": "ok"}, {"name": "x", "local_ports": "0"}]),
             "turn on with one bad rule: refused before anything")
    t.eq(fw.state()["status"], "inactive", "still off after the refused turn-on")
    fw.set_enabled(True, [{"name": "Other PC", "remote_addresses": "10.1.2.28", "profiles": ["private"]}])
    st = fw.state()
    t.eq((st["enabled"], st["status"]), (True, "active"), "turned on")
    t.ok(rule(st, "Other PC") is not None, "the allow rule asked for was added first")
    rc, out, _ = sb.run(["/usr/sbin/iptables-save"])
    t.ok("-A ufw-user-input -s 10.1.2.28/32 -i enp1s0 -j ACCEPT" in out, "netfilter (sandbox) has the rule", out[-800:])
    t.ok(":ufw-user-input" in out and "INPUT DROP" in out.replace(":INPUT DROP", "INPUT DROP"), "INPUT policy DROP in the sandbox")
    with open(os.path.join(paths.etc_ufw, "ufw.conf")) as f:
        t.ok("ENABLED=yes" in f.read(), "throwaway ufw.conf says ENABLED=yes")
    with open("/etc/ufw/ufw.conf") as f:
        t.ok("ENABLED=no" in f.read(), "the host's /etc/ufw/ufw.conf still says ENABLED=no")
    text = fw.ruleset()
    t.ok("Status: active" in text and "ufw-user-input" in text, "ruleset text for Monitoring")
    fw.set_logging("medium")
    with open(os.path.join(paths.etc_ufw, "ufw.conf")) as f:
        t.ok("LOGLEVEL=medium" in f.read(), "logging medium")
    t.raises(fs.Invalid, lambda: fw.set_logging("loud"), "bad logging level refused")
    fw.set_logging("low")


def app_profile_update():
    fw.update_app_profile("Torrent Client", "52146/tcp|52146/udp")
    tp = tuples()
    t.ok(any("allow tcp 52146 0.0.0.0/0 any 0.0.0.0/0 Torrent%20Client - in_enp1s0" in x for x in tp),
         "profile port change reaches the rules (ufw app update)", tp)
    t.raises(fs.Invalid, lambda: fw.update_app_profile("CUPS", "1/tcp"), "a package's profile is not changed")
    t.raises(fs.Invalid, lambda: fw.update_app_profile("Torrent Client", "52146"), "profile ports need /tcp or /udp")
    fw.update_app_profile("Torrent Client", "51413/tcp|51413/udp")


def export_restore_import():
    exp = fw.export()
    t.eq(exp["format"], "nfua-firewall-policy", "export format")
    names = sorted(r["name"] for r in exp["rules"])
    t.ok("Media Server" in names and "Other PC" in names, "export has the rules", names)
    text = json.dumps(exp)
    backup = fw.restore_defaults()
    st = fw.state()
    t.eq((st["enabled"], st["status"], st["rules"]), (False, "inactive", []), "restore defaults: off, no rules")
    t.ok(os.path.exists(backup) and json.load(open(backup))["rules"], "backup written before the reset", backup)
    t.ok(any(".rules.20" in n for n in os.listdir(paths.etc_ufw)), "ufw's own copies of the old rules files")
    t.raises(fs.Invalid, lambda: fw.import_policy("{}"), "not a policy refused")
    bad = dict(exp, rules=exp["rules"] + [{"name": "x", "local_ports": "99999"}])
    t.raises(fs.Invalid, lambda: fw.import_policy(json.dumps(bad)), "a policy with a bad rule refused whole")
    t.eq(fw.state()["rules"], [], "nothing imported from the refused policy")
    fw.import_policy(text)
    st = fw.state()
    t.eq(sorted(r["name"] for r in st["rules"]), names, "import brings every rule back")
    t.eq((st["enabled"], st["status"]), (True, "active"), "import turns it on as exported")
    t.ok(rule(st, "Media Server")["profiles"] == ["private"] and rule(st, "Media Server")["status"] == "active",
         "imported rule active with its profile")
    fw.restore_defaults()
    fw.restore_defaults()
    t.eq(fw.state()["rules"], [], "two resets in the same second both work (ufw's backup names)")


def claude_gate():
    p = subprocess.Popen(["env", "CLAUDE_TEST=1", "sleep", "20"])
    p2 = subprocess.Popen(["env", "ANTIGRAVITY_AGENT=1", "sleep", "20"])
    p3 = subprocess.Popen(["env", "AGY_ACCOUNT=x", "sleep", "20"])
    q = subprocess.Popen(["env", "-i", "sleep", "20"])
    time.sleep(0.2)
    try:
        t.eq(fs.agent_in_tree(p.pid, os.getpid()), p.pid, "a process with CLAUDE* in its environment is found")
        t.eq(fs.agent_in_tree(p2.pid, os.getpid()), p2.pid, "a process with ANTIGRAVITY_* in its environment is found")
        t.eq(fs.agent_in_tree(p3.pid, os.getpid()), p3.pid, "a process with AGY_* in its environment is found")
        t.eq(fs.agent_in_tree(q.pid, os.getpid()), None, "a clean process (up to the stop pid) passes")
        t.eq(fs.agent_in_tree(999999999, 1), -1, "an unreadable process counts as refused")
        t.eq(fs.agent_in_tree(0), -1, "pid=0 fails closed")
        t.eq(fs.agent_in_tree(-5), -1, "pid=-5 fails closed")
        t.eq(fs.agent_in_tree(True), -1, "pid=True fails closed")
        fp = os.path.join(work, "fakeproc-gate")
        for pid, ppid in ((10, 11), (11, 10), (12, 0), (13, -2)):
            os.makedirs(os.path.join(fp, str(pid)), exist_ok=True)
            open(os.path.join(fp, str(pid), "environ"), "wb").write(b"PATH=/bin\0")
            open(os.path.join(fp, str(pid), "stat"), "wb").write(b"%d (x) S %d 0" % (pid, ppid))
        t.eq(fs.agent_in_tree(10, proc=fp), -1, "cycle fails closed")
        t.eq(fs.agent_in_tree(12, proc=fp), -1, "ppid=0 fails closed")
        t.eq(fs.agent_in_tree(13, proc=fp), -1, "ppid=-2 fails closed")
    finally:
        for proc in (p, p2, p3, q):
            proc.kill()
            proc.wait()


def odd_names():
    names = ["x ; reboot", 'a"b\\c', "\u00dcn\u00efc\u00f6d\u00e9 \u2713", "to any port 22", "comment",
             "$(id)", "foo--bar"]
    n = len(tuples())
    for i, nm in enumerate(names):
        fw.add_rule({"name": nm, "protocol": "tcp", "local_ports": str(41000 + i)})
    tp = tuples()
    t.eq(len(tp), n + 2 * len(names), "one v4 + one v6 ufw rule per odd name, nothing more", len(tp) - n)
    got = {r["name"] for r in fw.state()["rules"]}
    t.ok(all(nm in got for nm in names), "every odd name comes back unchanged as the rule's name", sorted(got))
    t.ok(not any("reboot" in x and "comment=" not in x for x in tp), "no name leaked into a rule's fields")
    for nm in names:
        r = next(x for x in fw.state()["rules"] if x["name"] == nm)
        fw.delete_rules([r["id"]])
    t.eq(len(tuples()), n, "all removed again")
    for bad in ("-evil", "--datadir=/tmp", "--force", "-h", "  -leading-after-strip"):
        t.raises(fs.Invalid, lambda b=bad: fw.add_rule({"name": b, "protocol": "tcp", "local_ports": "41099"}),
                 "rule name %r starting with - refused" % bad)
        t.raises(fs.Invalid, lambda b=bad: fw.set_vpn_kill_switch(True, {"vpn_name": b}),
                 "VPN name %r starting with - refused" % bad)
    for bad in ("comment", "port", "-x", "a b", "x" * 16):
        t.raises(fs.Invalid, lambda b=bad: fw.add_rule({"name": "i", "interface": b}), "interface %r refused" % bad)
    t.raises(fs.Invalid, lambda: fw.set_network_category("from", "private"), "keyword as network name refused")
    t.raises(fs.Invalid, lambda: fw.add_rule({"name": "it's"}), "a ' in a name refused up front (ufw would refuse it)")


def vpn_kill_switch():
    import model as fwmodel
    fw.set_enabled(False)
    t.eq(fw.get_vpn_kill_switch()["active"], False, "kill switch starts inactive")
    # Pre-existing outbound allow rule MUST NOT bypass killswitch-deny
    user_out_id = fw.add_rule({"name": "User Out HTTPS", "direction": "out", "action": "allow",
                               "protocol": "tcp", "remote_ports": "443"})
    fw.set_vpn_kill_switch(True, {"vpn_name": "wg-office", "allow_lan": True,
                                  "interfaces": ["wg-office", "wg+", "tun+"],
                                  "endpoints": ["198.51.100.10:51820/udp"]})
    ks = fw.get_vpn_kill_switch()
    t.ok(ks["active"] and ks["allow_lan"] and not ks["was_enabled"] and ks["vpn_name"] == "wg-office",
         "kill switch active and recorded was_enabled=False", ks)
    st = fw.state()
    t.eq((st["enabled"], st["status"]), (True, "active"), "kill switch enables ufw when it was off")
    ks_rules = [r for r in st["rules"] if r["id"].startswith("killswitch-")]
    t.ok(ks_rules and all(r["status"] == "active" for r in ks_rules), "every kill switch rule is active", ks_rules)
    t.ok(all(fwmodel.row(r)["readonly"] for r in ks_rules), "kill switch rules are marked readonly in model.row")
    t.ok(any(r["id"] == "killswitch-lan4" for r in ks_rules), "allow_lan=True adds LAN allow rules")
    t.ok(not any(r["group"] == "VPN Kill Switch" for r in fw.export()["rules"]), "export skips temporary kill switch rules")
    t.raises(fs.Invalid, lambda: fw.update_rule("killswitch-deny", {"name": "x"}), "kill switch rules cannot be edited")
    t.raises(fs.Invalid, lambda: fw.set_rules_enabled(["killswitch-deny"], False), "kill switch rules cannot be disabled")
    t.raises(fs.Invalid, lambda: fw.delete_rules(["killswitch-deny"]), "kill switch rules cannot be deleted")
    status_out = fw.ufw("status", "numbered")
    idx_allow = status_out.find("ALLOW OUT")
    idx_deny = status_out.find("DENY OUT")
    idx_user_443 = status_out.find("443/tcp")
    t.ok(0 <= idx_allow < idx_deny < idx_user_443,
         "killswitch allow sits above killswitch deny, and killswitch deny sits above pre-existing user allow out",
         status_out)
    # Updating with allow_lan=False drops LAN rules and keeps was_enabled=False
    fw.set_vpn_kill_switch(True, {"vpn_name": "wg-office", "allow_lan": False,
                                  "interfaces": ["wg+"], "endpoints": ["198.51.100.10:51820/udp"]})
    ks2 = fw.get_vpn_kill_switch()
    t.ok(ks2["active"] and not ks2["allow_lan"] and not ks2["was_enabled"], "updated to allow_lan=False", ks2)
    t.ok(not any(r["id"] == "killswitch-lan4" for r in fw.state()["rules"]), "LAN rules removed when allow_lan=False")
    # Invalid inputs fail before changing anything
    t.raises(fs.Invalid, lambda: fw.set_vpn_kill_switch(True, {"interfaces": ["bad iface"]}), "invalid interface refused")
    t.raises(fs.Invalid, lambda: fw.set_vpn_kill_switch(True, {"endpoints": ["0.0.0.0/0"]}), "wildcard endpoint refused")
    t.raises(fs.Invalid, lambda: fw.set_vpn_kill_switch(True, {"endpoints": ["not-an-ip"]}), "non-IP endpoint refused")
    t.ok(fw.get_vpn_kill_switch()["active"], "invalid call left active kill switch intact")
    # 1-click off restores ufw back to off
    fw.set_vpn_kill_switch(False)
    t.eq(fw.get_vpn_kill_switch()["active"], False, "kill switch turned off")
    st2 = fw.state()
    t.eq((st2["enabled"], st2["status"]), (False, "inactive"), "1-click undo turns ufw off again when it was off")
    t.eq([r for r in st2["rules"] if r["id"].startswith("killswitch-")], [], "no kill switch rules left")
    # import_policy clears stale kill_switch state
    fw.delete_rules([user_out_id])
    fw.set_vpn_kill_switch(True, {"vpn_name": "wg-office", "allow_lan": True,
                                  "interfaces": ["wg+"], "endpoints": ["198.51.100.10:51820/udp"]})
    t.ok(fw.get_vpn_kill_switch()["active"], "kill switch active before import_policy")
    fw.import_policy(json.dumps({"format": "nfua-firewall-policy", "rules": [], "logging": "low", "enabled": False}))
    t.eq(fw.get_vpn_kill_switch()["active"], False, "import_policy clears kill_switch state")
    # When ufw was already ON, turning kill switch off leaves ufw ON
    fw.set_enabled(True)
    fw.set_vpn_kill_switch(True, {"vpn_name": "ovpn", "allow_lan": True,
                                  "interfaces": ["tun+"], "endpoints": ["203.0.113.5:1194/tcp"]})
    t.eq(fw.get_vpn_kill_switch()["was_enabled"], True, "records was_enabled=True when ufw was already on")
    fw.set_vpn_kill_switch(False)
    t.eq(fw.state()["enabled"], True, "1-click undo leaves ufw on when it was on before")
    fw.set_enabled(False)


def protected_rule_guards():
    """B-1 & B-2: SetAllowedApp cannot touch block-all/killswitch rules, and AddRule/UpdateRule/
    SetRulesEnabled/DeleteRules cannot alias or tear down protected UFW rules."""
    fw.set_network_category("enp1s0", "private")
    fw.set_block_all("private", True)
    tp_before = tuples()
    t.raises(fs.Invalid, lambda: fw.set_allowed_app("rule:block-all-private", False, False),
             "B-1: SetAllowedApp cannot disable block-all-private")
    t.raises(fs.Invalid, lambda: fw.set_allowed_app("rule:block-all-private", False, True),
             "B-1: SetAllowedApp cannot move block-all-private to public")
    t.eq(fw.state()["block_all"]["private"], True, "block-all-private remains active")
    t.eq(tuples(), tp_before, "block-all-private UFW rule untouched")

    # B-2 against block-all-private (profile match and explicit interface match)
    for bad in (
        {"name": "dup-priv", "action": "deny", "direction": "in", "profiles": ["private"]},
        {"name": "dup-iface", "action": "deny", "direction": "in", "interface": "enp1s0"},
        {"name": "dup-disabled", "action": "deny", "direction": "in", "interface": "enp1s0",
         "local_addresses": "0.0.0.0/0", "remote_addresses": "::/0", "enabled": False},
    ):
        t.raises(fs.Invalid, lambda b=bad: fw.add_rule(b), "B-2: AddRule aliasing block-all refused (%s)" % bad["name"])

    # Enable kill switch and test B-1 + B-2 against all kill switch rules
    fw.set_vpn_kill_switch(True, {"vpn_name": "wg-guard", "allow_lan": True,
                                  "interfaces": ["wg0"], "endpoints": ["198.51.100.10:51820/udp"]})
    t.raises(fs.Invalid, lambda: fw.set_allowed_app("rule:killswitch-deny", False, False),
             "B-1: SetAllowedApp cannot disable killswitch-deny")
    t.raises(fs.Invalid, lambda: fw.set_allowed_app("rule:killswitch-lan4", True, False),
             "B-1: SetAllowedApp cannot edit killswitch-lan4")
    t.raises(fs.Invalid, lambda: fw.set_allowed_app("rule:killswitch-iface-0", False, False),
             "B-1: SetAllowedApp cannot edit killswitch-iface-0")

    for bad in (
        {"name": "ks-deny-1", "action": "deny", "direction": "out"},
        {"name": "ks-deny-2", "action": "deny", "direction": "out",
         "local_addresses": "0.0.0.0/0", "remote_addresses": "::/0", "local_ports": "any"},
        {"name": "ks-iface", "action": "allow", "direction": "out", "interface": "wg0"},
        {"name": "ks-ep", "action": "allow", "direction": "out", "protocol": "udp",
         "remote_ports": "051820", "remote_addresses": "198.51.100.10/32"},
        {"name": "ks-dhcp", "action": "allow", "direction": "out", "protocol": "udp",
         "local_ports": "068", "remote_ports": "67"},
        {"name": "ks-lan4", "action": "allow", "direction": "out", "remote_addresses": "10.1.2.3/8"},
        {"name": "ks-lan6", "action": "allow", "direction": "out", "remote_addresses": "FE80:0000::/10"},
    ):
        t.raises(fs.Invalid, lambda b=bad: fw.add_rule(b), "B-2: AddRule aliasing killswitch refused (%s)" % bad["name"])

    # UpdateRule cannot mutate a normal rule into an alias of a protected rule
    nrid = fw.add_rule({"name": "Normal out", "direction": "out", "action": "allow",
                        "protocol": "tcp", "remote_ports": "443"})
    t.raises(fs.Invalid, lambda: fw.update_rule(nrid, {"name": "Normal out", "action": "deny", "direction": "out"}),
             "B-2: UpdateRule cannot alias killswitch-deny")
    fw.delete_rules([nrid])

    # A non-aliasing rule (protocol=tcp vs killswitch-deny's any) is allowed and deleting it preserves killswitch-deny
    drid = fw.add_rule({"name": "Distinct tcp deny out", "action": "deny", "direction": "out", "protocol": "tcp"})
    fw.delete_rules([drid])
    t.ok(any("deny any any 0.0.0.0/0 any 0.0.0.0/0 out" in x for x in tuples()),
         "killswitch-deny UFW rule still present after deleting distinct tcp rule")

    fw.set_vpn_kill_switch(False)
    fw.set_block_all("private", False)

    # Pre-existing normal rule sharing a spec with a later-enabled block-all-private must not delete block-all's UFW rule
    pre_id = fw.add_rule({"name": "Pre-existing block", "action": "deny", "direction": "in", "profiles": ["private"]})
    fw.set_block_all("private", True)
    fw.delete_rules([pre_id])
    t.ok(any("deny any any 0.0.0.0/0 any 0.0.0.0/0 in_enp1s0" in x for x in tuples()),
         "B-2: deleting pre-existing overlapping rule leaves block-all-private UFW rule intact")
    fw.set_block_all("private", False)
    fw.set_enabled(False)


for fn in (first_state, networks, add_rules, validation, allowed_apps, enable_disable_update_delete, foreign_rules,
           odd_names, file_sharing, phone_link, block_all_and_enable, app_profile_update, export_restore_import,
           vpn_kill_switch, protected_rule_guards, claude_gate):
    t.section(fn)
sb.close()
after = sandbox.host_checks()
t.eq(after, before, "host untouched: /etc/ufw/ufw.conf, /etc/default/ufw, sysctl.conf, sysctls, netns")
sys.exit(t.finish())
