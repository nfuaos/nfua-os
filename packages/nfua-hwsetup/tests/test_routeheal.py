"""The dispatcher script 90-nfua-route-heal with a stand-in `ip` (JSON answers, commands recorded) and a
fake sys/class/net: it re-adds a lost subnet route with the interface's own metric (the testing laptop's
incident: the cable's route gone, the wireless one left), and changes nothing otherwise."""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys

from common import REPO, check, summary, workdir
import fakesys

D = workdir("routeheal")
SCRIPT = os.path.join(REPO, "system", "90-nfua-route-heal")
loader = importlib.machinery.SourceFileLoader("routeheal", SCRIPT)
spec = importlib.util.spec_from_loader("routeheal", loader)
rh = importlib.util.module_from_spec(spec)
loader.exec_module(rh)

NET = os.path.join(D, "sys/class/net")
fakesys.nic(D, "eno1", "ethernet", "up")
fakesys.nic(D, "wlo1", "wireless", "up")
fakesys.nic(D, "tun0", "tunnel", "unknown", physical=False)
fakesys.nic(D, "lo", "loopback", "unknown", physical=False)


def link(name, addr, prefix=24, state="UP", scope="global"):
    return {"ifname": name, "operstate": state,
            "addr_info": [{"family": "inet", "local": addr, "prefixlen": prefix, "scope": scope}]}


ADDRS = [link("lo", "127.0.0.1", 8, "UNKNOWN", "host"), link("eno1", "198.51.100.50"), link("wlo1", "198.51.100.60"),
         link("tun0", "100.64.0.5", 32, "UNKNOWN")]
DEFAULTS = [{"dst": "default", "gateway": "198.51.100.1", "dev": "eno1", "protocol": "dhcp", "metric": 100},
            {"dst": "default", "gateway": "198.51.100.1", "dev": "wlo1", "protocol": "dhcp", "metric": 600}]
ENO = {"dst": "198.51.100.0/24", "dev": "eno1", "protocol": "kernel", "scope": "link", "prefsrc": "198.51.100.50", "metric": 100}
WLO = {"dst": "198.51.100.0/24", "dev": "wlo1", "protocol": "kernel", "scope": "link", "prefsrc": "198.51.100.60", "metric": 600}


def fake(addrs, routes):
    calls = []

    def run(argv):
        calls.append(argv)
        if argv[1:5] == ["-j", "-4", "addr", "show"]:
            return json.dumps(addrs)
        if argv[1:4] == ["-j", "-4", "route"]:
            return json.dumps(routes)
        return ""
    return run, calls


def adds(calls):
    return [c for c in calls if "add" in c]


logs = []
run, calls = fake(ADDRS, DEFAULTS + [ENO, WLO])
check(rh.heal(run, ip="ip", sys_net=NET, log=logs.append) == [] and not adds(calls),
      "both subnet routes in place: nothing added")

run, calls = fake(ADDRS, DEFAULTS + [WLO])                     # the incident: the cable's route is gone
done = rh.heal(run, ip="ip", sys_net=NET, log=logs.append)
check(done == [["ip", "-4", "route", "add", "198.51.100.0/24", "dev", "eno1", "proto", "kernel", "scope", "link",
                "src", "198.51.100.50", "metric", "100"]],
      "the cable's lost subnet route is added back with its own metric 100 (the lower one stays preferred)", done)
check(logs and "eno1" in logs[-1] and "metric 100" in logs[-1], "and logged", logs)

run, calls = fake(ADDRS, [DEFAULTS[0], ENO])                   # wireless lost its default and subnet route
done = rh.heal(run, ip="ip", sys_net=NET)
check(len(done) == 1 and done[0][done[0].index("dev") + 1] == "wlo1" and done[0][-1] == "600",
      "no default route to copy the metric from: the kind's default (wireless 600)", done)

run, calls = fake(ADDRS, DEFAULTS + [ENO, dict(WLO, table="200")])
check(rh.heal(run, ip="ip", sys_net=NET) == [], "a subnet route in another routing table counts: nothing added")

run, calls = fake([link("eno1", "198.51.100.50"), link("tun0", "100.64.0.5", 10, "UNKNOWN"),
                   link("wlo1", "10.0.0.9", 32)], [])
done = rh.heal(run, ip="ip", sys_net=NET)
check([c[c.index("dev") + 1] for c in done] == ["eno1"],
      "virtual interfaces and /32 addresses are never touched; a lone interface's lost route is restored", done)

run, calls = fake([link("eno1", "198.51.100.50", state="DOWN")], [])
check(rh.heal(run, ip="ip", sys_net=NET) == [], "an interface that is down: nothing")

run, calls = fake(ADDRS, DEFAULTS + [ENO, WLO])
check(not [c for c in calls if c[1:3] == ["route", "del"]] and not [c for c in calls if "replace" in c],
      "it never deletes or replaces a route")

bad, calls = (lambda argv: "not json"), []
check(rh.heal(bad, ip="ip", sys_net=NET) == [], "unreadable ip output: nothing done, no crash")

# secondary IPv4 addresses on one subnet: the route is added once, the table counts what was just added
two = [{"ifname": "eno1", "operstate": "UP", "addr_info": [
    {"family": "inet", "local": "198.51.100.50", "prefixlen": 24, "scope": "global"},
    {"family": "inet", "local": "198.51.100.51", "prefixlen": 24, "scope": "global", "secondary": True}]}]
run, calls = fake(two, DEFAULTS + [WLO])
done = rh.heal(run, ip="ip", sys_net=NET)
check(len(done) == 1 and len(adds(calls)) == 1 and done[0][done[0].index("src") + 1] == "198.51.100.50",
      "two addresses on one subnet (a secondary IPv4): the lost route is added once, with the primary address", done)

# a failed query is not an empty table
for what, answer in (("fails", None), ("prints nothing", ""), ("prints no list", '{"error": 1}')):
    def flaky(argv, answer=answer, calls=[]):
        calls.append(argv)
        if argv[1:5] == ["-j", "-4", "addr", "show"]:
            return json.dumps(ADDRS)
        if argv[1:4] == ["-j", "-4", "route"]:
            if answer is None:
                raise subprocess.SubprocessError("RTNETLINK answers: stand-in failure")
            return answer
        calls.append(("add",))
        return ""
    logs = []
    done = rh.heal(flaky, ip="ip", sys_net=NET, log=logs.append)
    check(done == [] and logs and "nothing changed" in logs[-1],
          "the routing table query %s: nothing added (not read as an empty table), logged" % what, (done, logs))
run, calls = fake(None, DEFAULTS)
run2 = lambda argv: (_ for _ in ()).throw(subprocess.SubprocessError("x")) if argv[1:5] == ["-j", "-4", "addr", "show"] \
    else run(argv)
check(rh.heal(run2, ip="ip", sys_net=NET) == [], "the address query failing: nothing added")

# the real runner: an ip that exits with an error is a failure, never an empty answer
IPS = os.path.join(D, "ip-standin")
IPLOG = os.path.join(D, "ip-calls")
with open(IPS, "w") as fh:
    fh.write("#!/bin/sh\necho \"$*\" >> '%s'\ncase \"$*\" in\n  *addr*) cat '%s' ;;\n"
             "  *\"route show\"*) echo 'stand-in: cannot talk to the kernel' >&2; exit 1 ;;\nesac\nexit 0\n"
             % (IPLOG, os.path.join(D, "addrs.json")))
os.chmod(IPS, 0o755)
with open(os.path.join(D, "addrs.json"), "w") as fh:
    json.dump(ADDRS, fh)
check(rh.run_json(rh._run, [IPS, "-j", "-4", "route", "show", "table", "all"]) is None,
      "_run: ip exiting with an error (no output) is a failure, not []")
done = rh.heal(rh._run, ip=IPS, sys_net=NET)
ipcalls = open(IPLOG).read()
check(done == [] and "route add" not in ipcalls and "route show" in ipcalls,
      "with the real runner and a failing route query: no route add", ipcalls)

seen = []
orig = rh.heal
rh.heal = lambda *a, **k: seen.append(1) or []
try:
    for action in ("pre-up", "hostname", "vpn-up", ""):
        rh.main(["x", "eno1", action])
    check(seen == [], "other dispatcher actions (pre-up, hostname, vpn-up) do nothing", seen)
    for action in ("up", "down", "dhcp4-change", "connectivity-change"):
        rh.main(["x", "eno1", action])
    check(len(seen) == 4, "up / down / dhcp4-change / connectivity-change run the check", seen)
finally:
    rh.heal = orig

st = os.stat(SCRIPT)
check(st.st_mode & 0o111 and open(SCRIPT).readline().startswith("#!/usr/bin/python3 -I"),
      "the script is executable, isolated python3", oct(st.st_mode))
r = subprocess.run([sys.executable, "-I", "-c", "import ast,sys; ast.parse(open(sys.argv[1]).read())", SCRIPT])
check(r.returncode == 0, "the script parses")
src = open(SCRIPT).read()
check("shell=True" not in src and "os.system" not in src, "no shell in the root script")

raise SystemExit(summary())
