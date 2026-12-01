"""apt-get command lines and the plan read from a simulation (`apt-get -s`).

Standard library only: the root helper loads a root-owned copy of this file and builds the real command
line with the SAME function the window uses for its simulation, so the plan the user saw and the command
that runs differ only in `-s` / `--yes`.

Never built here: dist-upgrade / a release upgrade, --allow-change-held-packages,
--allow-remove-essential, --allow-unauthenticated, --force-yes. `--no-remove` is added whenever the user
accepted no removal, so apt itself stops instead of removing something nobody saw.
"""

import os
import re
import subprocess

APT_ENV = {"LC_ALL": "C.UTF-8", "LANG": "C.UTF-8", "LANGUAGE": "C", "DEBIAN_FRONTEND": "noninteractive",
           "APT_LISTCHANGES_FRONTEND": "none", "APT_LISTBUGS_FRONTEND": "none", "NEEDRESTART_MODE": "l"}
REAL_OPTIONS = ["--yes", "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold",
                "-o", "Dpkg::Use-Pty=0", "-o", "APT::Color=0"]
FORBIDDEN = ("dist-upgrade", "--allow-change-held-packages", "--allow-remove-essential",
             "--allow-unauthenticated", "--force-yes", "do-release-upgrade", "--allow-insecure-repositories")


def command(req, simulate, deb_path=None, status_fd=None):
    """The apt-get argv for a checked request (names.check_request). `deb_path`: the file to install for
    the deb operation (the helper passes its own root-owned copy)."""
    op, pkgs, acc = req["op"], list(req.get("packages", [])), req.get("accept", {})
    argv = ["apt-get"]
    argv += ["-s"] if simulate else list(REAL_OPTIONS)
    if status_fd is not None:
        argv += ["-o", "APT::Status-Fd=%d" % int(status_fd)]
    if op == "refresh":
        return argv + ["update"]
    if op == "undo":                                    # the set's own files and names (never the request's)
        debs, drop = req["_debs"], req["_drop"]
        if any(not d.startswith("/") or not d.endswith(".deb") for d in debs):
            raise ValueError("undo installs absolute .deb paths only")
        if not simulate and not acc.get("remove"):
            argv.append("--no-remove")
        if acc.get("downgrade"):
            argv.append("--allow-downgrades")
        return argv + ["install"] + list(debs) + ["%s-" % n for n in drop]
    if not simulate and op not in ("remove", "purge", "autoremove") and not acc.get("remove"):
        argv.append("--no-remove")                      # the simulation shows removals; the real run refuses them
    if acc.get("downgrade"):
        argv.append("--allow-downgrades")
    if op == "install":
        argv += ["install"] + pkgs
    elif op == "remove":
        argv += ["remove"] + pkgs
    elif op == "purge":
        argv += ["purge"] + pkgs
    elif op == "update":
        argv += ["install", "--only-upgrade"] + pkgs
    elif op == "reinstall":
        argv += ["install", "--reinstall"] + pkgs
    elif op == "change":                                 # apt's own "name-": removed in the same run
        argv += ["install"] + pkgs + ["%s-" % n for n in req.get("remove", [])]
    elif op == "update-all":
        argv += ["upgrade", "--with-new-pkgs"]
    elif op == "full-upgrade":
        argv += ["full-upgrade"]
    elif op == "deb":
        path = deb_path or req["deb"]
        if not path.startswith("/"):
            raise ValueError("a package file must be an absolute path")
        argv += ["install", path]
    elif op == "autoremove":
        argv += ["autoremove"]
    else:
        raise ValueError("unknown operation %r" % op)
    bad = [a for a in argv if a in FORBIDDEN]
    if bad:
        raise ValueError("forbidden apt argument %s" % bad)
    return argv


def env(base=None):
    e = dict(os.environ if base is None else base)
    e.update(APT_ENV)
    return e


def i386_enabled(base_env=None):
    """True when i386 is already in `dpkg --print-foreign-architectures` (fallback True if dpkg fails)."""
    try:
        r = subprocess.run(["dpkg", "--print-foreign-architectures"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                           env=env(base_env), timeout=10)
    except (OSError, subprocess.SubprocessError):
        return True
    if r.returncode != 0:
        return True
    return "i386" in [l.strip() for l in (r.stdout or "").splitlines() if l.strip()]


_INST = re.compile(r"^Inst (\S+) (?:\[(\S*)\] )?\((\S+) (.*?) ?\[([^\]]*)\]\)")
_REMV = re.compile(r"^(Remv|Purg) (\S+)(?: \[(\S*)\])?")
_COUNTS = re.compile(r"^(\d+) upgraded, (\d+) newly installed, (?:(\d+) downgraded, )?(\d+) to remove and "
                     r"(\d+) not upgraded\.")
_ALREADY = re.compile(r"^(\S+) is already the newest version \((\S+)\)\.")
SECTIONS = (  # (words in the header, key)
    ("will be REMOVED", "removed_names"),
    ("will be DOWNGRADED", "downgraded_names"),
    ("have been kept back", "kept_back"),
    ("deferred due to phasing", "phased"),
    ("no longer required", "autoremovable"),
    ("NEW packages will be installed", "new_names"),
    ("additional packages will be installed", "additional"),
    ("will be upgraded", "upgraded_names"),
    ("held packages will be changed", "held_changed"),
    ("essential packages will be removed", "essential_removed"),
    ("Suggested packages", "suggested"),
    ("Recommended packages", "recommended"),
)


def empty():
    return {"ok": False, "rc": None, "install": [], "upgrade": [], "downgrade": [], "reinstall": [], "remove": [],
            "kept_back": [], "phased": [], "autoremovable": [], "held_changed": [], "essential_removed": [],
            "already": [], "suggested": [], "recommended": [], "errors": [], "warnings": [], "counts": {}}


def _security(origin):
    return "-security" in origin


def parse(text, rc=0):
    """The plan of an `apt-get -s` output (LC_ALL=C)."""
    p = empty()
    sect = {}
    cur = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if cur is not None and raw.startswith("  ") and not raw.startswith("   "):
            sect.setdefault(cur, []).extend(line.split())
            continue
        cur = None
        if line.startswith("The following") and line.endswith(":") or line.endswith("packages:"):
            for words, key in SECTIONS:
                if words in line:
                    cur = key
                    sect.setdefault(key, [])
                    break
            continue
        m = _INST.match(line)
        if m:
            name, old, new, origin, arch = m.groups()
            entry = {"name": name, "version": new, "arch": arch.split(":")[0].strip(), "origin": origin.strip(),
                     "security": _security(origin)}
            if old is None:
                p["install"].append(entry)
            else:
                entry["from"] = old
                p["upgrade"].append(entry)          # sorted into downgrade / reinstall below
            continue
        m = _REMV.match(line)
        if m:
            p["remove"].append({"name": m.group(2), "version": m.group(3) or "", "purge": m.group(1) == "Purg"})
            continue
        m = _COUNTS.match(line)
        if m:
            u, n, d, r, k = m.groups()
            p["counts"] = {"upgraded": int(u), "new": int(n), "downgraded": int(d or 0), "remove": int(r),
                           "not_upgraded": int(k)}
            continue
        m = _ALREADY.match(line)
        if m:
            p["already"].append({"name": m.group(1), "version": m.group(2)})
            continue
        if line.startswith("E: "):
            p["errors"].append(line[3:])
        elif line.startswith("W: "):
            p["warnings"].append(line[3:])
    down = set(sect.get("downgraded_names", []))
    ups = []
    for e in p["upgrade"]:
        if e["name"] in down:
            p["downgrade"].append(e)
        elif e["from"] == e["version"]:
            p["reinstall"].append(e)
        else:
            ups.append(e)
    p["upgrade"] = ups
    for key in ("kept_back", "phased", "autoremovable", "held_changed", "essential_removed", "suggested",
                "recommended"):
        p[key] = sorted(set(n for n in sect.get(key, []) if not n.startswith("(")))
    p["rc"] = rc
    p["ok"] = rc == 0 and not p["errors"]
    return p


def names(entries):
    return [e["name"].split(":", 1)[0] if isinstance(e, dict) else e.split(":", 1)[0] for e in entries]


def unaccepted(plan, req):
    """What the plan would do that the request did not accept: {"remove": [...], "downgrade": [...]}.
    For remove / purge the named packages count as accepted; autoremove must match its list exactly."""
    acc = req.get("accept", {})
    allowed_rm = set(n.split(":", 1)[0] for n in acc.get("remove", []))
    if req["op"] in ("remove", "purge"):
        allowed_rm |= set(req["packages"])
    rm = [n for n in names(plan["remove"]) if n not in allowed_rm]
    dn = [n for n in names(plan["downgrade"]) if n not in set(acc.get("downgrade", []))]
    out = {"remove": rm, "downgrade": dn}
    if req["op"] == "autoremove" and sorted(names(plan["remove"])) != sorted(acc.get("remove", [])):
        out["autoremove_list_differs"] = True
    return out


def simulate(req, deb_path=None, run=None, base_env=None, timeout=600):
    """Run the simulation (`apt-get -s`, read only, as whoever calls it) and parse it."""
    argv = command(req, simulate=True, deb_path=deb_path)
    try:
        r = (run or subprocess.run)(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    env=env(base_env), timeout=timeout)
        out, rc = r.stdout or "", r.returncode
    except FileNotFoundError:
        out, rc = "E: apt-get was not found", 127
    except subprocess.TimeoutExpired:
        out, rc = "E: the simulation did not finish in time", 124
    plan = parse(out, rc)
    plan["op"] = req["op"]
    plan["packages"] = list(req.get("packages", []))
    plan["command"] = command(req, simulate=False, deb_path=deb_path)
    if not plan["ok"] and not plan["errors"]:
        plan["errors"] = [l for l in out.splitlines() if l.strip()][-3:] or ["apt-get ended with code %s" % rc]
    return plan


def has_missing_candidate(plan):
    """True when simulation failed due to missing installation candidate or unlocated package."""
    if not plan or plan.get("ok"):
        return False
    for err in plan.get("errors") or ():
        low = err.lower()
        if "has no installation candidate" in low or "unable to locate package" in low:
            return True
    return False


def red_lines(plan):
    """Every change that is shown in red before the user confirms: removals and downgrades."""
    out = []
    for e in plan["remove"]:
        out.append(("purge" if e["purge"] else "remove", e["name"], e.get("version", "")))
    for e in plan["downgrade"]:
        out.append(("downgrade", e["name"], "%s -> %s" % (e["from"], e["version"])))
    return out
