"""One read-only pass over the real machine plus the tests' own stand-in processes: every tab of
`--list --json`, and the stand-ins' disk, file, network, connection and listening rows."""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_resmon import wire   # noqa: E402,F401
from nfua_common.testing.check import Checks   # noqa: E402

import standins   # noqa: E402
from nfua_resmon import TABS, details, listing, sampler   # noqa: E402

t = Checks("live")
W = os.environ.get("W") or os.environ.get("TMPDIR") or "/tmp"
work = os.path.join(W, "resmon-live-%d" % os.getpid())
os.makedirs(work, exist_ok=True)
# disk bytes need a real disk (the harness folder may be in memory): a folder of our own in the cache
CACHE = os.path.join(os.path.expanduser("~/.cache"), "nfua-resmon-tests")
disk_dir = os.path.join(CACHE, "live-%d" % os.getpid())
os.makedirs(disk_dir, exist_ok=True)
fw = os.path.join(work, "fw.sh")
with open(fw, "w") as f:
    f.write('#!/bin/sh\necho \'{"enabled": true, "defaults": {"incoming": "drop"}, "inbound": '
            '[{"enabled": "Yes", "action": "Allow", "protocol": "TCP", "local_port": "Any"}]}\'\n')
os.chmod(fw, 0o755)
os.environ["NFUA_RESMON_FIREWALL"] = fw
try:
    # ---------------------------------------------------------- the command line, every tab
    env = dict(os.environ)
    r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--list", "--json", "--interval", "0.5"],
                       capture_output=True, text=True, timeout=60, env=env)
    t.eq(r.returncode, 0, "--list --json exits 0", r.stderr[-400:])
    d = json.loads(r.stdout or "{}")
    t.eq([k for k in TABS if k in d], list(TABS), "--list --json has every tab")
    t.ok(d.get("processes", 0) > 5, "processes listed", d.get("processes"))
    t.ok(any(p["pid"] == r.args and False or p["image"] for p in d["cpu"]["processes"]), "rows have images")
    t.ok(len(d["cpu"]["cores"]) == (os.cpu_count() or 1), "one value per core", len(d["cpu"]["cores"]))
    ph = d["memory"]["physical"]
    t.ok(ph["total"] > 0 and ph["in_use"] + ph["modified"] + ph["standby"] + ph["free"] == ph["total"],
         "physical memory parts add up", ph)
    t.ok(isinstance(d["disk"]["storage"], list) and isinstance(d["network"]["tcp"], list),
         "storage and TCP lists present")
    t.ok(d["cost_ms"]["procs_ms"] < 60, "one process pass stays cheap", d["cost_ms"])
    r2 = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--list", "--json", "--tab", "bogus"],
                        capture_output=True, text=True, timeout=30)
    t.eq(r2.returncode, 2, "an unknown tab is a usage error")
    r3 = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--list"], capture_output=True, text=True)
    t.eq(r3.returncode, 2, "--list without --json is refused")

    # ---------------------------------------------------------- stand-ins
    writer, _ = standins.start("writer", os.path.join(disk_dir, "data.bin"))
    net, info = standins.start("net")
    port, cport = int(info[0]), int(info[1])
    s = sampler.Sampler()
    want = ("procs", "io", "net", "listen", "files", "freq")
    s.tick(want)
    for _ in range(3):
        time.sleep(1.0)
        s.tick(want)
    pw = s.procs.get(writer.pid)
    t.ok(pw is not None and pw.wr > 100000, "the writer's disk writes per second",
         pw and (pw.rd, pw.wr, pw.io_ok))
    files = [f for f in s.file_activity if f["pid"] == writer.pid]
    t.ok(any(f["file"].endswith("data.bin") and f["write_bps"] > 0 for f in files),
         "per-file activity names the written file", files)
    pn = s.procs.get(net.pid)
    t.ok(pn is not None and pn.net_s > 10000 and pn.net_r > 10000, "the net stand-in's send / receive rate",
         pn and (pn.net_s, pn.net_r))
    mine = [c for c in s.conns if c["pid"] == net.pid]
    t.ok(any(c["lport"] == cport and c["rport"] == port and c["state"] == "Established" for c in mine),
         "its TCP connection with ports and state", mine[:3])
    t.ok(any(c["latency_ms"] is not None for c in mine), "latency from tcp_info")
    acts = [a for a in s.net_activity if a["pid"] == net.pid]
    t.ok(any(a["address"] == "127.0.0.1" for a in acts), "network activity per address", acts)
    lst = [x for x in s.listen if x["pid"] == net.pid]
    t.ok(any(x["port"] == port and x["protocol"] == "TCP" for x in lst), "its listening port", lst)
    snap = listing.snapshot(("network",), 0.3, {net.pid}, sampler=s,
                            fw={"enabled": True, "inbound": [], "defaults": {"incoming": "drop"}})
    t.ok(all(r.get("pid") == net.pid for r in snap["network"]["tcp"]), "the filter keeps only ticked processes")
    t.eq([x["firewall"] for x in snap["network"]["listening"] if x["port"] == port], ["Not allowed"],
         "firewall status column from the firewall's rules")
    hs, denied = details.handles(net.pid, "python3")
    t.ok(not denied and any(h["type"] == "Socket" for h in hs), "handles of a ticked process list its sockets")
    found, _den = details.find_handles("data.bin", [s.procs[writer.pid]])
    t.ok(any(h["pid"] == writer.pid for h in found), "handle search finds the process holding a file")
    ms, denied = details.modules(net.pid, "python3")
    t.ok(not denied and any(".so" in m["name"] for m in ms), "modules of a process (shared libraries)")
    svc = details.services([p for p in s.live() if p.unit][:5])
    t.ok(all(r["name"] and r["pid"] for r in svc), "services rows from cgroups", svc[:2])
    t.ok(s.storage() is not None, "storage list readable")
finally:
    standins.stop_all()
    if os.path.dirname(disk_dir) == CACHE and os.path.basename(disk_dir).startswith("live-"):
        shutil.rmtree(disk_dir, ignore_errors=True)
sys.exit(t.finish())
