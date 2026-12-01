#!/usr/bin/env python3
"""The CPU layout from fake /sys trees (no screen; nothing is moved): AMD with one or two cache
groups, SMT on / off, an X3D chip with a bigger cache group, an Intel hybrid chip, offline
CPUs, a small machine; and this machine's real layout read as it is."""
import json, os, subprocess, sys, tempfile, shutil, atexit
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the shared library)
from nfua_common.testing import require_harness, check
require_harness()
import topo  # noqa: E402

t = check.Checks("topo")
ROOT = tempfile.mkdtemp(prefix="nfua-gamemode-topo-")
atexit.register(shutil.rmtree, ROOT, True)


def rng(cpus):
    return topo.span(cpus).replace("–", "-").replace(" ", "")


def make(name, n, l3_groups, smt=None, sizes=None, hybrid=None, online=None):
    """A fake /sys: n CPUs, L3 groups [set...], smt {cpu: sibling}, hybrid (P set, E set)."""
    base = os.path.join(ROOT, name)
    cpu = os.path.join(base, "devices", "system", "cpu")
    os.makedirs(cpu)
    with open(os.path.join(cpu, "online"), "w") as f:
        f.write(online or "0-%d\n" % (n - 1))
    for c in range(n):
        top = os.path.join(cpu, "cpu%d" % c, "topology")
        os.makedirs(top)
        sib = {c} | ({smt[c]} if smt and c in smt else set())
        with open(os.path.join(top, "thread_siblings_list"), "w") as f:
            f.write(rng(sib) + "\n")
        for gi, g in enumerate(l3_groups):
            if c in g:
                d = os.path.join(cpu, "cpu%d" % c, "cache", "index3")
                os.makedirs(d)
                for k, v in (("level", "3"), ("shared_cpu_list", rng(g)), ("size", (sizes or {}).get(gi, "32768K"))):
                    with open(os.path.join(d, k), "w") as f:
                        f.write(v + "\n")
                d1 = os.path.join(cpu, "cpu%d" % c, "cache", "index0")
                os.makedirs(d1)
                with open(os.path.join(d1, "level"), "w") as f:
                    f.write("1\n")
    if hybrid:
        for dev, cpus in (("cpu_core", hybrid[0]), ("cpu_atom", hybrid[1])):
            os.makedirs(os.path.join(base, "devices", dev))
            with open(os.path.join(base, "devices", dev, "cpus"), "w") as f:
                f.write(rng(cpus) + "\n")
    return base


def read(base):
    os.environ["NFUA_GAMEMODE_SYS"] = base
    try:
        return topo.read()
    finally:
        os.environ.pop("NFUA_GAMEMODE_SYS")


def make2(name, n, l3_groups, siblings=None, sizes=None, hybrid=None, online=None, capacity=None, freq=None, x3d=None):
    """Like make(), with siblings as a list of cpu sets (core_cpus_list), capacities, frequencies
    and the V-cache driver's mode."""
    base = make(name, n, l3_groups, sizes=sizes, hybrid=hybrid, online=online)
    cpu = os.path.join(base, "devices", "system", "cpu")
    for c in range(n):
        top = os.path.join(cpu, "cpu%d" % c, "topology")
        sib = next((set(x) for x in (siblings or []) if c in x), {c})
        with open(os.path.join(top, "core_cpus_list"), "w") as f:
            f.write(rng(sib) + "\n")
        if capacity:
            with open(os.path.join(cpu, "cpu%d" % c, "cpu_capacity"), "w") as f:
                f.write("%d\n" % capacity(c))
        if freq:
            d = os.path.join(cpu, "cpu%d" % c, "cpufreq")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "cpuinfo_max_freq"), "w") as f:
                f.write("%d\n" % freq(c))
    if x3d:
        d = os.path.join(base, "bus", "platform", "drivers", "amd_x3d_vcache", "AMDI0101:00")
        os.makedirs(d)
        with open(os.path.join(d, "amd_x3d_mode"), "w") as f:
            f.write(x3d + "\n")
    return base


def pairs(ncores, nthreads_offset):
    """SMT siblings numbered like AMD / Intel Linux: core i = CPUs i and i + offset."""
    return [{i, i + nthreads_offset} for i in range(ncores)]


t.eq(topo.parse_list("0-3,8,10-11"), {0, 1, 2, 3, 8, 10, 11}, "CPU lists are read")
t.eq(topo.span({0, 1, 2, 3, 8}), "0–3, 8", "CPU sets are written short")

# 5950X, SMT off (this PC): exactly today's split
r = read(make2("5950x", 16, [set(range(8)), set(range(8, 16))]))
t.eq((sorted(r.game), sorted(r.rest), sorted(r.low), r.split, r.kind),
     (list(range(8)), list(range(8, 16)), [14, 15], True, "ccds"), "5950X, SMT off: game 0-7, background 8-15, low 14-15")
t.ok(r.reason.startswith("2 cache groups: game on the first (8 cores)"), "...in one plain line", r.reason)

# 5950X, SMT on: whole cores
r = read(make2("5950x-smt", 32, [set(range(8)) | set(range(16, 24)), set(range(8, 16)) | set(range(24, 32))],
               siblings=pairs(16, 16)))
t.eq(sorted(r.game), list(range(8)) + list(range(16, 24)), "5950X, SMT on: the game gets both threads of its cores")
t.eq(sorted(r.low), [14, 15, 30, 31], "SMT on: low = two whole cores")
t.ok(not (r.game & r.rest), "no core is split between game and background")

# 7950X3D: CCD0 has the V-cache (96 MB), CCD1 32 MB; SMT on; driver mode shown
r = read(make2("7950x3d", 32, [set(range(8)) | set(range(16, 24)), set(range(8, 16)) | set(range(24, 32))],
               siblings=pairs(16, 16), sizes={0: "98304K", 1: "32768K"}, x3d="frequency"))
t.eq((r.kind, sorted(r.game)), ("x3d", list(range(8)) + list(range(16, 24))), "7950X3D: game on the V-cache die")
t.ok("96 MB" in r.reason and "frequency" in r.reason and "root" in r.reason, "...says so, with the driver's mode (read only)", r.reason)
r = read(make2("7950x3d-b", 16, [set(range(8)), set(range(8, 16))], sizes={0: "32768K", 1: "98304K"}))
t.eq(sorted(r.game), list(range(8, 16)), "the V-cache die found wherever it is")

# 7800X3D: one CCD (one cache group), 8 cores with SMT
r = read(make2("7800x3d", 16, [set(range(16))], siblings=pairs(8, 8), sizes={0: "98304K"}))
t.eq((r.kind, r.split, sorted(r.rest)), ("single", True, [7, 15]), "7800X3D: one die: the last core (both threads) is the background")
t.eq(sorted(r.game), [0, 1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13, 14], "...the game gets the other 7 whole cores")

# Intel 8P (HT) + 16E: P-cores 0-15 (pairs 0/1 ...), E-cores 16-31
psib = [{2 * i, 2 * i + 1} for i in range(8)]
r = read(make2("intel-8p16e", 32, [set(range(32))], siblings=psib, hybrid=(set(range(16)), set(range(16, 32)))))
t.eq((r.kind, sorted(r.game), sorted(r.rest), sorted(r.low)), ("hybrid", list(range(16)), list(range(16, 32)), [30, 31]),
     "Intel 8P+16E: game on the P-cores, background on the E-cores")
t.ok("8 P-cores" in r.reason and "16 E-cores" in r.reason, "...in one plain line", r.reason)
# hybrid without the cpu_core / cpu_atom folders: cpu_capacity, then max frequency
r = read(make2("cap", 12, [set(range(12))], siblings=[{2 * i, 2 * i + 1} for i in range(4)],
               capacity=lambda c: 1024 if c < 8 else 600))
t.eq((r.kind, sorted(r.game)), ("hybrid", list(range(8))), "hybrid found by core capacity")
r = read(make2("freq", 12, [set(range(12))], freq=lambda c: 5400000 if c < 6 else 4000000))
t.eq((r.kind, sorted(r.game)), ("hybrid", list(range(6))), "hybrid found by two clear frequency clusters")
r = read(make2("freq-close", 12, [set(range(12))], freq=lambda c: 4900000 if c < 2 else 4700000))
t.eq(r.kind, "single", "small boost differences (preferred cores) are not hybrid")

# 4 cores / 8 threads and 2 cores: no split in Auto
r = read(make2("4c8t", 8, [set(range(8))], siblings=pairs(4, 4)))
t.eq((r.split, r.kind), (False, "small"), "4 cores, 8 threads: no split in Auto")
t.ok("Manual" in r.reason, "...and the line says Manual can", r.reason)
r = read(make2("2c", 2, [set(range(2))]))
t.eq((r.split, r.kind), (False, "small"), "2 cores: no split")

# offline CPUs
r = read(make2("offline", 16, [set(range(8)), set(range(8, 16))], online="0-5,8-15\n"))
t.ok(6 not in r.cpus | r.game and 7 not in r.game, "offline CPUs are left out")

# Manual and Off
base = make2("manual", 32, [set(range(8)) | set(range(16, 24)), set(range(8, 16)) | set(range(24, 32))], siblings=pairs(16, 16))
os.environ["NFUA_GAMEMODE_SYS"] = base
lay = topo.Layout()
key = lay.machine_key()
m = topo.choose({"cpu_mode": "manual", "manual_game": {key: [0, 1, 2, 3]}}, layout=lay)
t.eq(sorted(m.game), [0, 1, 2, 3, 16, 17, 18, 19], "Manual: ticked CPUs widen to whole cores")
t.eq(m.kind, "manual", "Manual is used")
allm = {"cpu_mode": "manual", "manual_game": {key: sorted(lay.cpus)}}
m = topo.choose(allm, layout=lay)
t.eq((m.split, m.kind), (False, "manual"), "Manual with every core ticked: no split")
t.ok("every core is ticked" in m.reason, "...and the reason says so", m.reason)
t.eq(topo.manual_game(allm, lay), set(lay.cpus), "...the ticks themselves stay (the map shows them all)")
t.eq(topo.manual_game({"cpu_mode": "manual", "manual_game": {key: [0, 99]}}, lay), {0, 16},
     "manual_game: whole cores, CPUs this machine has")
m = topo.choose({"cpu_mode": "manual", "manual_game": {"another machine": [0]}}, layout=lay)
t.eq(m.split, False, "Manual with nothing chosen for this machine: no split")
o = topo.choose({"cpu_mode": "off"}, layout=lay)
t.eq((o.split, o.kind), (False, "off"), "Off: no split")
t.eq(len(lay.map()), 2, "the CPU map shows both cache groups")
t.ok(all(len(c) == 2 for _t, cs in lay.map() for c in cs), "...each core with both threads")
os.environ.pop("NFUA_GAMEMODE_SYS")

real = topo.read()
t.ok(real.game and real.rest and real.low <= (real.rest if real.split else real.cpus), "this machine's layout reads",
     real.as_dict())
# core uses the layout: a machine with too few cores is not split even in Auto
env = dict(os.environ, NFUA_GAMEMODE_SYS=os.path.join(ROOT, "4c8t"), NFUA_GAMEMODE_TEST_ROOT=str(os.getpid()))
code = "import core, json; print(json.dumps([core.cpu_choice(dict(core.DEFAULTS)).split, core.plan(dict(core.DEFAULTS))['split']]))"
p = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=env, capture_output=True, text=True, timeout=60)
t.eq(json.loads(p.stdout or "null"), [False, False], "core: a 4-core machine is not split in Auto", p.stderr[-300:])
sys.exit(t.finish())
