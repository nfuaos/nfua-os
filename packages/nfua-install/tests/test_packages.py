"""`--packages` (Device Manager's driver switch): installs and removals in ONE helper Run, every removal red and
accepted first (exit 3), one password, its own update set (Undo goes back), hooks, history with the reason, the
restore point first (stand-in nfua-restore; failing stops unless --skip-restore; absent is said), --plan from a
Claude session, refusals. Stand-in apt / helper only.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import busfix                                      # noqa: E402
import fixture                                     # noqa: E402
from nfua_install import rollback                  # noqa: E402

t = Checks("packages")
W = tempfile.mkdtemp(prefix="nfua-install-pkg-")
fx = fixture.build(W)
fx.apply_env()
bus = busfix.start(fx)
R = fx.root
ENV = fx.env(NFUA_INSTALL_BUS_ADDRESS=bus.address, NFUA_INSTALL_DEV_INSTALL="0")
OLD = ["drv-595", "libdrv-595", "libdrv-595:i386"]
NEW = ["drv-615", "libdrv-615", "libdrv-615:i386"]
ARGS = ["--install", ",".join(NEW), "--remove", ",".join(OLD), "--reason", "Switch the driver to 615",
        "--from", "nfua-devmgr"]


def world(helper="1.2"):
    fx.reset()
    w = fx.world()
    for n in OLD:                                         # the archive has moved on: no 595 to download
        w["packages"][n] = fixture.pkg("595.1-1", None, "driver part " + n)
    for n in NEW:
        w["packages"][n] = fixture.pkg(None, "615.1-1", "driver part " + n)
    fx._write(w)
    d = os.path.join(R, "usr/local/libexec/nfua-install")
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "nfua-install-helper"), "w").write('VERSION = "%s"\n' % helper)
    cache = os.path.join(R, "var/cache/apt/archives")
    os.makedirs(cache, exist_ok=True)
    for n in ("drv-595", "libdrv-595"):
        shutil.copy(fx.deb(n, "595.1-1", arch="amd64"), os.path.join(cache, "%s_595.1-1_amd64.deb" % n))


def run(*args, **env):
    e = dict(ENV)
    e.update(env)
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--packages"] + list(args) + ["--json-progress"],
                       capture_output=True, text=True, env=e, timeout=180, stdin=subprocess.DEVNULL)
    rows = [json.loads(x) for x in r.stdout.splitlines() if x.startswith("{")]
    return r.returncode, rows


try:
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--help"], capture_output=True, text=True,
                       env=ENV, timeout=60)
    t.ok("--packages" in r.stdout, "--help mentions --packages (Device Manager looks for it)")

    world()
    rc, rows = run(*ARGS, "--plan", CLAUDE_X="1")
    p = rows[-1].get("plan", {})
    t.ok(rc == 0 and sorted(e["name"] for e in p["install"]) == sorted(n_.split(":")[0] for n_ in NEW) and
         sorted(e["name"] for e in p["remove"]) == sorted(OLD), "--plan (from a Claude session too): the whole "
         "switch, :i386 included", p)
    t.ok(p["command"][-6:] == NEW + [n + "-" for n in OLD], "one apt-get install with the removals as name-",
         p["command"])
    n = len(bus.polkit_calls())
    rc, rows = run(*ARGS)
    t.ok(rc == 3 and rows[-1]["phase"] == "confirm" and sorted(r_[1] for r_ in rows[-1]["red"]) == sorted(OLD),
         "the named removals are red, :i386 too: confirm first (exit 3)", rows[-1:])
    t.eq(len(bus.polkit_calls()), n, "no password before the confirm")
    rc, rows = run(*ARGS, CLAUDE_X="1")
    t.ok(rc in (3, 4), "a Claude session never gets further than the plan / confirm")
    rc, rows = run(*(ARGS + ["--accept-remove", ",".join(OLD)]), CLAUDE_X="1")
    t.ok(rc == 4 and rows[-1]["kind"] == "AutomationSession", "accepted, from an automation session: refused", rows[-1:])

    rc, rows = run(*(ARGS + ["--accept-remove", ",".join(OLD)]))
    t.eq(rc, 0, "accepted: the switch ran", rows[-2:])
    pk = fx.pkgs()
    t.eq(([(pk.get(n) or {}).get("installed") for n in OLD], [pk[n]["installed"] for n in NEW]),
         ([None] * 3, ["615.1-1"] * 3), "old branch gone, new branch in, :i386 too")
    t.eq(len([c for c in bus.polkit_calls()[n:] if c["action"].endswith("change")]), 1, "one password")
    real = [c["args"] for c in fx.calls("apt-get") if "-s" not in c["args"]]
    t.ok(real and real[-1][-6:] == NEW + [x + "-" for x in OLD] and "--no-remove" not in real[-1],
         "ONE real apt run with installs and removals", real[-1:])
    last = [c for c in fx.calls("apt-get") if "-s" not in c["args"]][-1]
    t.eq(last["restore"], {"NFUA_RESTORE_DESCRIPTION": "Switch the driver to 615", "NFUA_RESTORE_TYPE": "Driver"},
         "the real apt run carries the restore point's label for nfua-restore's hook (no second password)")
    sims = [c for c in fx.calls("apt-get") if "-s" in c["args"]]
    t.ok(all(not c["restore"] for c in sims), "simulations carry no label")
    ph = [r_["phase"] for r_ in rows]
    t.ok("restore" not in ph[:ph.index("authorize")] and "hooks" in ph, "no restore step before the job (nfua-restore's "
         "hook makes the point inside it); hooks after", ph)
    sid = rows[-1].get("set")
    st = rollback.read(sid, R)
    t.ok(st and st["op"] == "change" and st["reason"] == "Switch the driver to 615 (from nfua-devmgr)",
         "its own update set, with the reason", st and {k: st[k] for k in ("op", "reason")})
    from nfua_install import history
    os.environ["HOME"] = fx.home
    h = history.read()[-1]
    t.ok(h["op"] == "change" and h["reason"] == "Switch the driver to 615" and h["from"] == "nfua-devmgr",
         "history: the reason and who asked", h)

    # Undo goes back (old .debs kept: one from apt's cache... libdrv-595:i386 has none -> not undoable, said)
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--updates", "history", "--json"],
                       capture_output=True, text=True, env=ENV, timeout=60)
    s0 = [x for x in json.loads(r.stdout)["sets"] if x["id"] == sid][0]
    t.ok(not s0["undoable"] and "libdrv-595" in s0["why"], "an old part with no copy: Undo says why", s0["why"])

    # with every old part kept, Undo puts the old branch back
    world()
    w = fx.world()
    w["packages"]["libdrv-595:i386"]["archive"] = ["595.1-1"]
    fx._write(w)
    rc, rows = run(*(ARGS + ["--accept-remove", ",".join(OLD)]))
    sid = rows[-1].get("set")
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--updates", "undo", sid, "--accept-remove",
                        ",".join(NEW), "--json-progress"], capture_output=True, text=True, env=ENV, timeout=120)
    pk = fx.pkgs()
    t.ok(r.returncode == 0 and [(pk.get(n) or {}).get("installed") for n in OLD] == ["595.1-1"] * 3 and
         [pk[n]["installed"] for n in NEW] == [None] * 3, "Undo: the old branch back, the new one removed",
         ([(n, (pk.get(n) or {}).get("installed")) for n in OLD + NEW], r.stdout.splitlines()[-1:]))

    # nfua-restore installed: its hook makes the point; the job prints its id
    world()
    w = fx.world()
    w["restore_hook"] = True
    fx._write(w)
    rp = os.path.join(R, "standin/restore.json")
    if os.path.exists(rp):
        os.unlink(rp)
    rc, rows = run(*(ARGS + ["--accept-remove", ",".join(OLD)]))
    rl = [r_ for r_ in rows if r_["phase"] == "restore"]
    t.ok(rc == 0 and len(rl) == 1 and rl[0]["restore"] == "made" and rl[0]["id"] == "20261120-000001" and
         rl[0]["point"]["description"] == "Switch the driver to 615" and rl[0]["point"]["type"] == "Driver",
         "a restore line with the point's id, its label from the job", rl)
    ph = [r_["phase"] for r_ in rows]
    t.ok(ph.index("install") < ph.index("restore") < ph.index("done"), "after the job, before the end", ph)
    world()
    w = fx.world()
    w["restore_hook"] = True
    fx._write(w)
    rc, rows = run(*(ARGS + ["--accept-remove", ",".join(OLD)]))
    rl = [r_ for r_ in rows if r_["phase"] == "restore"]
    t.ok(rc == 0 and rl and rl[0]["restore"] == "none" and rl[0]["last_point"]["id"] == "20261120-000001",
         "a point made shortly before: restore none, the last point named", rl)
    world()
    rc, rows = run(*(ARGS + ["--accept-remove", ",".join(OLD)]), NFUA_INSTALL_RESTORE="nfua-restore-not-here")
    t.ok(rc == 0 and not any(r_["phase"] == "restore" for r_ in rows), "without nfua-restore: no restore line")
    t.eq([c["args"] for c in fx.calls("nfua-restore") if c["args"][:1] != ["--status"]], [],
         "nfua-restore is only asked for its status: never --create (no second password, no second point)")

    # --skip-restore: no point for this run
    world()
    rc, rows = run(*(ARGS + ["--accept-remove", ",".join(OLD), "--skip-restore"]))
    last = [c for c in fx.calls("apt-get") if "-s" not in c["args"]][-1]
    t.ok(rc == 0 and last["restore"].get("NFUA_RESTORE_SKIP") == "1", "--skip-restore: NFUA_RESTORE_SKIP=1", last)
    rc, rows = run("--install", "gamelauncher", "--reason", "x", "--from", "nfua-otherapp", "--plan")
    t.ok(rc == 0, "an install only")
    world()
    rc, rows = run("--install", "gamelauncher", "--reason", "app", "--from", "nfua-otherapp")
    last = [c for c in fx.calls("apt-get") if "-s" not in c["args"]][-1]
    t.ok(rc == 0 and last["restore"] == {"NFUA_RESTORE_DESCRIPTION": "app", "NFUA_RESTORE_TYPE": "Install"},
         "another program: type Install, its reason", last["restore"])

    # refusals
    for bad, what in ((["--remove", "python3", "--reason", "x", "--from", "nfua-devmgr"], "a session-critical removal"),
                      (["--install", "drv-615", "--remove", "drv-615", "--reason", "x", "--from", "nfua-devmgr"],
                       "the same package both ways"),
                      (["--install", "drv-615", "--from", "nfua-devmgr"], "no reason"),
                      (["--install", "drv-615", "--reason", "x"], "no --from"),
                      (["--install", "Bad Name", "--reason", "x", "--from", "a"], "a bad name"),
                      (["--reason", "x", "--from", "a"], "nothing to do"),
                      (["--install", "a", "--reason", "x", "--from", "a", "--frob"], "an unknown option")):
        rc, rows = run(*bad)
        t.eq(rc, 2, "refused: %s" % what)
    bus_old = busfix.start(fx, version="1.1", name="bus11")
    try:
        e_old = fx.env(NFUA_INSTALL_BUS_ADDRESS=bus_old.address, NFUA_INSTALL_RESTORE=fixture.STANDINS + "/nfua-restore")
        r_out = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--packages", "--json-progress"] +
                               ARGS + ["--accept-remove", ",".join(OLD)], capture_output=True, text=True, env=e_old, timeout=120)
        rows = [json.loads(x) for x in r_out.stdout.splitlines() if x.strip()]
        t.ok(r_out.returncode == 4 and rows[-1]["kind"] == "Outdated", "helper 1.1: Outdated", rows[-1:])
    finally:
        bus_old.stop()
finally:
    bus.stop()
    fixture.remove(W)
sys.exit(t.finish())
