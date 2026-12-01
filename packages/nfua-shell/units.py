"""The shell's resident user units under ONE fixed name each (units.toml) and the one restart helper.

restart(u, env, argv_of, …): stop + reset-failed the unit's fixed name and every OLD name of it that the
user manager has now (a glob ending in "-*" matches only a numbered leftover: nfua-explorer-1795119022),
then start the fixed name:
    systemd-run --user --collect --quiet -p KillMode=process --unit=NAME --description=DESC -E … EXEC
KillMode=process keeps the programs the app started (a copy dialog, a settings helper, `udevadm monitor`,
`pactl subscribe`) when its main process stops, but they stay in the old unit's control group, so the user
manager keeps the unit loaded and `systemd-run --unit=NAME` fails with "Unit NAME.service was already
loaded" (nfua-explorer, 2026-11-27). keep_leftovers() moves them, without killing any, into a transient
scope `<unit>-leftovers-<time>.scope` ("Programs started from the old <app> (kept running)") through the
user manager's StartTransientUnit (PIDs), then the start goes on.
The commands come from `systemctl` / `systemd_run` / `busctl` arguments, so tests give stand-ins and never
touch the real session's units.
"""
import fnmatch
import json
import os
import re
import subprocess
import time
import tomllib

HERE = os.path.dirname(os.path.realpath(__file__))
NAME_RX = re.compile(r"^nfua-[a-z0-9]+(-[a-z][a-z0-9]*)*$")        # no numbered part, ever
BAD_DESC = re.compile(r"systemd-run|\[|/home/|/usr/|\.py\b", re.I)


def _lib_data(rel):
    """Path to a file under nfua_common/data/ from $NFUA_COMMON, a sibling checkout, or an installed module."""
    roots = [os.environ.get("NFUA_COMMON"), os.path.join(os.path.dirname(HERE), "nfua-common")]
    try:
        import nfua_common
        roots.append(os.path.dirname(os.path.dirname(os.path.realpath(nfua_common.__file__))))
    except ImportError:
        pass
    for d in roots:
        if d:
            p = os.path.join(os.path.expanduser(d), "nfua_common", "data", rel)
            if os.path.isfile(p):
                return p
    return None


def _legacy_old_map():
    """{unit name: [old glob, ...]} from nfua_common/data/units.json and legacy-names.txt when present, else {}."""
    out = {}
    p = _lib_data("units.json")
    if p:
        try:
            with open(p, "rb") as f:
                rows = json.load(f).get("units", [])
            out = {u["name"]: list(u.get("old") or []) for u in rows if u.get("name")}
        except (OSError, ValueError):
            out = {}
    lp = os.path.join(os.path.dirname(p), "legacy-names.txt") if p else _lib_data("legacy-names.txt")
    if lp and os.path.isfile(lp):
        known = set(out)
        try:
            with open(lp, encoding="utf-8") as f:
                for line in f:
                    words = line.split("#", 1)[0].split()
                    if len(words) < 3 or words[0] != "name":
                        continue
                    new = words[1]
                    if known and new not in known:
                        continue
                    olds = out.setdefault(new, [])
                    for old in words[2:]:
                        for g in (old, old + "-*"):
                            if g not in olds:
                                olds.append(g)
        except OSError:
            pass
    return out
SYSTEMCTL = ("systemctl", "--user")
SYSTEMD_RUN = ("systemd-run", "--user")
BUSCTL = ("busctl", "--user")
MANAGER = ("org.freedesktop.systemd1", "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager")
ALREADY = re.compile(r"already (loaded|exists|active)|fragment file", re.I)


def load(path=None):
    """[unit dict] from units.toml, checked: fixed names, plain descriptions, an exec each."""
    with open(path or os.path.join(HERE, "units.toml"), "rb") as f:
        units = tomllib.load(f).get("unit", [])
    extra_old = _legacy_old_map() if path is None else {}
    seen = set()
    for u in units:
        for k in ("name", "description", "exec"):
            if not u.get(k):
                raise SystemExit("units.toml: an entry lacks %r: %r" % (k, u.get("name")))
        if not NAME_RX.match(u["name"]):
            raise SystemExit("units.toml: %r is not a fixed nfua-<app> name (no numbers)" % u["name"])
        if BAD_DESC.search(u["description"]):
            raise SystemExit("units.toml: description of %s is not plain words: %r" % (u["name"], u["description"]))
        if u["name"] in seen:
            raise SystemExit("units.toml: %s twice" % u["name"])
        seen.add(u["name"])
        u.setdefault("app", "")
        u_old = list(u.get("old") or [])
        from_lib = extra_old.get(u["name"], ())
        u["old"] = list(from_lib) + [g for g in u_old if g not in from_lib]
        u.setdefault("main", False)
    return units


def is_old(unit, u):
    """True when `unit` (a name without .service) is one of u's old names (not the fixed one)."""
    if unit == u["name"]:
        return False
    for g in u["old"]:
        if g.endswith("-*"):
            base = g[:-2]
            if unit.startswith(base + "-") and unit[len(base) + 1:].isdigit():
                return True
        elif fnmatch.fnmatchcase(unit, g):
            return True
    return False


def run(cmd, timeout=20):
    try:
        p = subprocess.run(list(cmd), capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)


def list_units(systemctl=SYSTEMCTL):
    """{name without .service: (active, sub, description)} of every user service the manager knows."""
    rc, out, _ = run(list(systemctl) + ["list-units", "--all", "--plain", "--no-legend", "--type=service"])
    found = {}
    for line in out.splitlines() if rc == 0 else []:
        parts = line.split(None, 4)
        if len(parts) >= 4 and parts[0].endswith(".service"):
            found[parts[0][:-8]] = (parts[2], parts[3], parts[4] if len(parts) > 4 else "")
    return found


def state(u, table):
    """{"name", "app", "description", "state", "old": [(name, active)]} of one unit against a list_units() table."""
    me = table.get(u["name"])
    old = [(n, v[0]) for n, v in sorted(table.items()) if is_old(n, u)]
    return {"name": u["name"], "app": u["app"], "description": u["description"],
            "state": me[0] if me else "not loaded", "running_description": me[2] if me else "", "old": old}


def start_command(u, env, argv_of, systemd_run=SYSTEMD_RUN):
    cmd = list(systemd_run) + ["--collect", "--quiet", "-p", "KillMode=process", "--unit=" + u["name"],
                               "--description=" + u["description"]]
    for k, v in sorted(env.items()):
        cmd += ["-E", "%s=%s" % (k, v)]
    return cmd + argv_of(u["exec"])


def shown(cmd):
    """The command without its -E pairs (for printing) and how many there were."""
    out, n, skip = [], 0, False
    for c in cmd:
        if skip:
            skip = False
        elif c == "-E":
            n, skip = n + 1, True
        else:
            out.append(c)
    return out, n


def restart(u, env, argv_of, dry=False, say=print, systemctl=SYSTEMCTL, systemd_run=SYSTEMD_RUN,
            wait_gone=None, timeout=15, busctl=None, app_name=None):
    """Stop the fixed name and every old name of `u`, then start the fixed name. True when it is active.
    wait_gone(): called after the stops (the caller waits for / ends the app's processes); False = give up.
    Programs the old unit left behind (KillMode=process) are moved into a holding scope first
    (keep_leftovers; app_name names the app in its description, else the unit's description).
    busctl None = the real manager's bus only with the real systemctl: a stand-in systemctl never pairs
    with the real user manager (a test that gives no busctl stand-in asks no bus at all)."""
    if busctl is None:
        busctl = BUSCTL if tuple(systemctl) == SYSTEMCTL else ("false",)
    table = list_units(systemctl)
    targets = [n for n in sorted(table) if is_old(n, u)] + ([u["name"]] if u["name"] in table else [])
    cmd = start_command(u, env, argv_of, systemd_run)
    for n in targets:
        say("    run: %s stop %s.service; reset-failed%s" % (" ".join(systemctl), n, "  (old name)" if n != u["name"] else ""))
    if u["name"] in table:
        say("    then: programs still in %s.service's group move to a %s-leftovers-<time>.scope (kept running)"
            % (u["name"], u["name"]))
    words, n_env = shown(cmd)
    say("    run: %s   (+ %d session variables as -E)" % (" ".join(words), n_env))
    if dry:
        return True
    for n in targets:
        run(list(systemctl) + ["stop", n + ".service"], timeout=30)
        run(list(systemctl) + ["reset-failed", n + ".service"], timeout=10)
    if wait_gone is not None and not wait_gone():
        return False
    if u["name"] in table and not keep_leftovers(u["name"], app_name or u["description"], say=say,
                                                 systemctl=systemctl, busctl=busctl):
        return False
    rc, out, err = start_retry(cmd, u["name"], systemctl)
    if rc != 0:
        say("    FAILED: systemd-run exit %s: %s" % (rc, (out + err).strip()[:300]))
        return False
    end = time.time() + timeout
    while time.time() < end:
        rc, out, _ = run(list(systemctl) + ["is-active", u["name"] + ".service"], timeout=5)
        if out.strip() == "active":
            return True
        time.sleep(0.25)
    say("    FAILED: %s is not active after %d s" % (u["name"], timeout))
    return False


def start_retry(cmd, name, systemctl=SYSTEMCTL, seconds=3.0):
    """systemd-run `cmd`; while the manager still says the name is loaded (it drops an emptied unit a moment
    after its last process left), reset-failed and try again for up to `seconds`."""
    end = time.time() + seconds
    while True:
        rc, out, err = run(cmd, timeout=30)
        if rc == 0 or not ALREADY.search(out + err) or time.time() >= end:
            return rc, out, err
        run(list(systemctl) + ["reset-failed", name + ".service"], timeout=10)
        time.sleep(0.25)


def bus_call(busctl, method, signature, *args, timeout=10):
    """(rc, decoded JSON answer or None, error text) of one call to the user manager through busctl."""
    rc, out, err = run(list(busctl) + ["--json=short", "call", *MANAGER, method, signature] + [str(a) for a in args],
                       timeout=timeout)
    try:
        data = json.loads(out) if rc == 0 and out.strip() else None
    except ValueError:
        data = None
    return rc, data, (err or out).strip()


def unit_processes(name, busctl=BUSCTL):
    """[(pid, command)] still in the unit's control group (GetUnitProcesses); [] when it is not loaded."""
    rc, data, _ = bus_call(busctl, "GetUnitProcesses", "s", name + ".service")
    rows = (data or {}).get("data") or [[]]
    out = []
    for row in rows[0] if rows and isinstance(rows[0], list) else []:
        try:
            out.append((int(row[1]), str(row[2])))
        except (IndexError, TypeError, ValueError):
            pass
    return sorted(set(out))


def leftover_scope(name, when=None, n=0):
    return "%s-leftovers-%s%s.scope" % (name, time.strftime("%Y%m%d-%H%M%S", time.localtime(when)),
                                        "-%d" % n if n else "")


def keep_leftovers(name, app_name, say=print, systemctl=SYSTEMCTL, busctl=BUSCTL, wait=3.0):
    """Move the programs still in the stopped unit `name`'s control group, unkilled, into a new transient
    scope (StartTransientUnit with PIDs) so the fixed name can start again. True when nothing is left there
    (also when nothing was left at all); False (and said why) when they could not be moved."""
    procs = unit_processes(name, busctl)
    if not procs:
        return True
    pids = [p for p, _c in procs]
    desc = "Programs started from the old %s (kept running)" % app_name
    for n in range(3):
        scope = leftover_scope(name, n=n)
        rc, _data, err = bus_call(busctl, "StartTransientUnit", "ssa(sv)a(sa(sv))", scope, "fail", 3,
                                  "PIDs", "au", len(pids), *pids, "Description", "s", desc,
                                  "CollectMode", "s", "inactive-or-failed", 0)
        if rc == 0 or not ALREADY.search(err):
            break
    if rc != 0:
        say("    FAILED: %s.service still holds %d program%s it started (%s) and they could not be moved to a "
            "holding scope: %s; not started again (nothing was killed)" % (
                name, len(procs), "" if len(procs) == 1 else "s", ", ".join("%d %s" % p for p in procs), err[:200]))
        return False
    end = time.time() + wait
    while unit_processes(name, busctl) and time.time() < end:
        time.sleep(0.1)
    left = unit_processes(name, busctl)
    say("    moved %d program%s the old unit started into %s, kept running: %s" % (
        len(procs), "" if len(procs) == 1 else "s", scope, ", ".join("%d %s" % p for p in procs)))
    if left:
        say("    FAILED: still in %s.service after the move: %s" % (name, ", ".join("%d %s" % p for p in left)))
        return False
    run(list(systemctl) + ["reset-failed", name + ".service"], timeout=10)
    return True
