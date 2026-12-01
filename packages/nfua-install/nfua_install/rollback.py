"""Update sets ("Undo this update") and what "Remove old" may delete. Standard library only: the root helper
loads a root-owned copy; the user side reads the same (world-readable) store to show sets and plans.

The root filesystem is ext4: no snapshots, so Undo works on packages. Before a job changes packages the helper
keeps the OLD version's .deb of every package it upgrades, downgrades or removes in a root-owned store
(/var/lib/nfua-install/rollback/<set id>/: a hard link to apt's cache copy, else `apt-get download
name=version`); Undo installs those files back (a downgrade, shown in red and confirmed) and removes the
packages the set newly installed. The last N sets are kept (auto settings `keep_sets`, default 3).

set.json: {"id", "time", "uid", "source": "manual"|"automatic", "op", "packages",
           "changes": [{"name", "arch", "from", "to", "action": "upgrade"|"downgrade"|"install"|"remove",
                        "deb", "sha256"}],
           "missing": [names without an old copy], "state": "prepared"|"installed"|"failed"|"undone",
           "rc", "undone": time, "hooks_pending": bool}
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import time

STORE = "/var/lib/nfua-install/rollback"
CACHE = "/var/cache/apt/archives"
_ID = re.compile(r"^\d{8}-\d{6}(-\d{1,3})?$")
_DEB = re.compile(r"^([a-z0-9][a-z0-9+.\-]*)_([A-Za-z0-9.+~%\-]+)_([a-z0-9\-]+)\.deb$")


# --------------------------------------------------------------------------- Debian versions
def _order(c):
    if c == "~":
        return -1
    if c.isdigit():
        return 0
    if c.isalpha():
        return ord(c)
    return ord(c) + 256


def _cmp_part(a, b):
    i = j = 0
    while i < len(a) or j < len(b):
        diff = 0
        while (i < len(a) and not a[i].isdigit()) or (j < len(b) and not b[j].isdigit()):
            ac = _order(a[i]) if i < len(a) else 0
            bc = _order(b[j]) if j < len(b) else 0
            if ac != bc:
                return ac - bc
            i += 1
            j += 1
        while i < len(a) and a[i] == "0":
            i += 1
        while j < len(b) and b[j] == "0":
            j += 1
        while i < len(a) and a[i].isdigit() and j < len(b) and b[j].isdigit():
            if not diff:
                diff = ord(a[i]) - ord(b[j])
            i += 1
            j += 1
        if i < len(a) and a[i].isdigit():
            return 1
        if j < len(b) and b[j].isdigit():
            return -1
        if diff:
            return diff
    return 0


def vercmp(a, b):
    """dpkg --compare-versions: <0, 0, >0."""
    def split(v):
        e, _c, rest = v.partition(":") if ":" in v else ("0", "", v)
        up, _d, rev = rest.rpartition("-") if "-" in rest else (rest, "", "")
        return int(e or 0), up, rev
    ea, ua, ra = split(a)
    eb, ub, rb = split(b)
    if ea != eb:
        return ea - eb
    return _cmp_part(ua, ub) or _cmp_part(ra, rb)


# --------------------------------------------------------------------------- the store
def store(root=""):
    return root + STORE


def valid_id(sid):
    return isinstance(sid, str) and bool(_ID.match(sid))


def set_dir(sid, root=""):
    if not valid_id(sid):
        raise ValueError("not an update set id: %r" % (sid,))
    return os.path.join(store(root), sid)


def read(sid, root=""):
    try:
        with open(os.path.join(set_dir(sid, root), "set.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) and d.get("id") == sid else None
    except (OSError, ValueError):
        return None


def write(s, root=""):
    d = set_dir(s["id"], root)
    tmp = os.path.join(d, ".set.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1)
    os.chmod(tmp, 0o644)
    os.replace(tmp, os.path.join(d, "set.json"))


def ids(root=""):
    """Every set id, oldest first."""
    try:
        return sorted(n for n in os.listdir(store(root)) if valid_id(n))
    except OSError:
        return []


def all_sets(root=""):
    return [s for s in (read(i, root) for i in ids(root)) if s]


def new_id(root=""):
    base = time.strftime("%Y%m%d-%H%M%S")
    sid, n = base, 1
    while os.path.exists(os.path.join(store(root), sid)):
        n += 1
        sid = "%s-%d" % (base, n)
    return sid


def deb_name(name, version, arch):
    return "%s_%s_%s.deb" % (name, version.replace(":", "%3a"), arch)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def deb_fields(path, run=subprocess.run):
    try:
        r = run(["dpkg-deb", "-f", path, "Package", "Version", "Architecture"], stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return dict(l.split(": ", 1) for l in r.stdout.splitlines() if ": " in l)


def find_cached(name, version, arch, root=""):
    """apt's cache copy of name=version (the archive name, checked by its own fields), or None."""
    cache = root + CACHE
    cands = [deb_name(name, version, a) for a in ([arch] if arch else []) + ["all", "amd64"]]
    try:
        listing = os.listdir(cache)
    except OSError:
        return None
    pref = "%s_%s_" % (name, version.replace(":", "%3a"))
    cands += [n for n in listing if n.startswith(pref) and n.endswith(".deb")]
    for c in cands:
        p = os.path.join(cache, c)
        if os.path.isfile(p) and not os.path.islink(p):
            f = deb_fields(p)
            if f.get("Package") == name and f.get("Version") == version and \
                    (not arch or f.get("Architecture") in (arch, "all")):
                return p
    return None


def changes_of(plan, installed):
    """The set's changes from a (root) simulation plan and the installed packages before it ran. "name" keeps
    apt's architecture suffix (libfoo:i386: a second package beside libfoo), "base" is the plain name."""
    out = []

    def one(e, action, frm, to):
        name = e["name"]
        base, _c, sfx = name.partition(":")
        arch = sfx or e.get("arch") or (installed.get(name) or {}).get("arch", "")
        out.append({"name": name, "base": base, "arch": arch, "from": frm, "to": to, "action": action})
    for e in plan.get("upgrade", []):
        one(e, "upgrade", e.get("from"), e["version"])
    for e in plan.get("downgrade", []):
        one(e, "downgrade", e.get("from"), e["version"])
    for e in plan.get("install", []):
        one(e, "install", None, e["version"])
    for e in plan.get("remove", []):
        one(e, "remove", e.get("version") or (installed.get(e["name"]) or {}).get("version"), None)
    return out


def available_versions(pkg_names, env=None, run=subprocess.run):
    """{pkg_name: {version, ...}} present in apt's package indices (via `apt-cache madison`), or None if
    apt-cache madison cannot be queried. Used by prepare() to skip futile `apt-get download` calls for old
    package versions that are no longer published in any configured repository."""
    names_ = sorted({n for n in pkg_names if n})
    if not names_:
        return {}
    out = {}
    for i in range(0, len(names_), 200):
        chunk = names_[i:i + 200]
        try:
            r = run(["apt-cache", "madison", "--"] + chunk, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, text=True, env=env, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if r.returncode != 0:
            return None
        for line in (r.stdout or "").splitlines():
            parts = [p.strip() for p in line.split("|")]
            if len(parts) < 3 or not parts[0] or not parts[1]:
                continue
            if parts[2].endswith("Sources"):
                continue
            out.setdefault(parts[0], set()).add(parts[1])
    return out


def prepare(plan, installed, op, packages, uid, source, root="", env=None, progress=None):
    """Make a new set for a job about to run: copy (hard link) or download the old versions' .debs.
    Returns the set dict (state "prepared")."""
    sid = new_id(root)
    d = set_dir(sid, root)
    os.makedirs(d, mode=0o755)
    os.chmod(store(root), 0o755)
    changes = changes_of(plan, installed)
    missing = []
    olds = [c for c in changes if c["from"]]
    cached = {}
    uncached_names = []
    for c in olds:
        base = c.get("base", c["name"])
        src = find_cached(base, c["from"], c["arch"], root)
        cached[(c["name"], c["from"])] = src
        if not src:
            uncached_names.append(c["name"])
            if base != c["name"]:
                uncached_names.append(base)
    avail = available_versions(uncached_names, env=env) if uncached_names else {}
    for k, c in enumerate(olds):
        if progress:
            progress(100.0 * k / max(1, len(olds)), "Keeping %s %s for Undo" % (c["name"], c["from"]))
        base = c.get("base", c["name"])
        src = cached.get((c["name"], c["from"]))
        dest = os.path.join(d, deb_name(base, c["from"], c["arch"] or "amd64"))
        if src:
            try:
                os.link(src, dest)
            except OSError:
                shutil.copy2(src, dest)
        elif avail is not None and c["from"] not in avail.get(c["name"], ()) and \
                not (c["arch"] in ("", "all", "amd64") and c["from"] in avail.get(base, ())):
            dest = None
        else:
            got = download(c["name"], c["from"], d, env)
            if got:
                os.replace(got, dest) if got != dest else None
            else:
                dest = None
        if dest and os.path.isfile(dest):
            f = deb_fields(dest)
            if f.get("Package") == base and f.get("Version") == c["from"]:
                os.chmod(dest, 0o644)
                c["deb"] = os.path.basename(dest)
                c["sha256"] = sha256(dest)
                continue
            os.unlink(dest)
        c["deb"] = None
        missing.append(c["name"])
    s = {"id": sid, "time": time.time(), "uid": uid, "source": source, "op": op, "packages": list(packages),
         "changes": changes, "missing": missing, "state": "prepared", "rc": None, "hooks_pending": False}
    write(s, root)
    return s


def download(name, version, folder, env=None):
    """`apt-get download name=version` into `folder` (as root: no sandbox user needed for a local folder);
    the file path or None."""
    try:
        before = set(os.listdir(folder))
        r = subprocess.run(["apt-get", "-o", "APT::Sandbox::User=root", "download", "%s=%s" % (name, version)],
                           cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env,
                           timeout=1800)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    new = [n for n in set(os.listdir(folder)) - before if n.endswith(".deb")]
    return os.path.join(folder, new[0]) if len(new) == 1 else None


def finish(s, rc, root=""):
    s["rc"] = rc
    s["state"] = "installed" if rc == 0 else "failed"
    write(s, root)
    return s


def prune(keep, root="", protect=()):
    """Delete the oldest sets beyond `keep` (never one in `protect`); the ids deleted."""
    gone = []
    all_ids = ids(root)
    for sid in all_ids[:max(0, len(all_ids) - keep)]:
        if sid in protect:
            continue
        delete(sid, root)
        gone.append(sid)
    return gone


def delete(sid, root=""):
    d = set_dir(sid, root)
    if os.path.isdir(d) and not os.path.islink(d) and os.path.dirname(d) == store(root):
        shutil.rmtree(d)


def size(sid, root=""):
    total = 0
    try:
        with os.scandir(set_dir(sid, root)) as it:
            for e in it:
                if e.is_file(follow_symlinks=False):
                    total += e.stat(follow_symlinks=False).st_size
    except OSError:
        pass
    return total


def undo_check(s, installed, newest_id=None):
    """(undoable, why): every change still as the set left it and an old copy for each one."""
    if not s:
        return False, "no such update set"
    if s.get("state") == "undone":
        return False, "already undone"
    if s.get("state") not in ("installed", "failed"):
        return False, "the update did not run"
    if s.get("missing"):
        return False, "no copy of the old version of %s" % ", ".join(s["missing"][:5])
    for c in s.get("changes", []):
        now = (installed.get(c["name"]) or {}).get("version")
        if c["action"] == "remove":
            if now is not None:
                return False, "%s is installed again (%s)" % (c["name"], now)
        elif now != c["to"]:
            if s.get("state") == "failed" and now == c["from"]:
                continue                          # the failed job never got to it
            return False, "%s changed since (%s now)" % (c["name"], now or "not installed")
    return True, ""


def undo_parts(s, installed, root=""):
    """(the .deb paths to install, the package names to remove) that put the set back."""
    debs, drop = [], []
    d = set_dir(s["id"], root)
    for c in s["changes"]:
        now = (installed.get(c["name"]) or {}).get("version")
        if c["action"] == "install":
            if now is not None:
                drop.append(c["name"])
        elif c.get("deb") and now != c["from"]:
            debs.append(os.path.join(d, c["deb"]))
    return debs, drop


def summary(root="", installed=None):
    """The sets for a page, newest first: [{"id", "time", "source", "changes": [{"name", "from", "to"}],
    "undoable", "why", "state", "bytes"}]."""
    out = []
    sets = all_sets(root)
    for s in reversed(sets):
        ok, why = undo_check(s, installed or {}) if installed is not None else (s.get("state") in ("installed",
                                                                                                  "failed"), "")
        out.append({"id": s["id"], "time": s.get("time"), "source": s.get("source", "manual"), "op": s.get("op"),
                    "state": s.get("state"),
                    "changes": [{"name": c["name"], "from": c["from"], "to": c["to"], "action": c["action"]}
                                for c in s.get("changes", [])],
                    "undoable": ok, "why": why, "missing": s.get("missing", []), "bytes": size(s["id"], root),
                    "hooks_pending": bool(s.get("hooks_pending")), "reason": s.get("reason", "")})
    return out


# --------------------------------------------------------------------------- Remove old
_ABI = re.compile(r"^linux-image-(?:unsigned-)?(\d+\.\d+\.\d+-\d+)-([a-z0-9]+)$")


def kernels(installed, running):
    """{"running", "keep": [abi...], "remove": [abi...], "packages": {abi: [names]}} for the installed kernels
    (abi = "7.0.0-42-generic"): the running one and the newest other one stay."""
    abis = {}
    for n in installed:
        m = _ABI.match(n)
        if m:
            abis["%s-%s" % m.groups()] = m.group(1)
    order = sorted(abis, key=_KeyVer(abis))
    keep = [running] if running in abis else []
    others = [a for a in order if a != running]
    if others:
        keep.append(others[-1])                    # the newest other one is the fallback
    if running not in abis:
        keep = order[-2:]                          # not booted from a packaged kernel: keep the newest two
    remove = [a for a in order if a not in keep]
    pk = {}
    kept_bases = {abis[k] for k in keep}
    for a in remove:
        base = abis[a]
        pat = re.compile(r"^linux-.*-%s(-[a-z0-9]+)?$" % re.escape(base))
        names_ = []
        for n in installed:
            if not pat.match(n) or any(k in n for k in keep):
                continue
            if n.endswith("-" + a) or (n.endswith("-" + base) and base not in kept_bases):
                names_.append(n)                   # a flavourless package only when no kept kernel shares it
        pk[a] = sorted(names_)
    return {"running": running, "keep": keep, "remove": remove, "packages": pk}


class _KeyVer:
    def __init__(self, abis):
        self.abis = abis

    def __call__(self, a):
        import functools
        return functools.cmp_to_key(vercmp)(self.abis[a])


def cache_plan(installed, root=""):
    """Cached .debs that are not the installed version of an installed package (those stay: the next update's
    Undo needs them): [{"file", "name", "version", "bytes"}]."""
    out = []
    try:
        with os.scandir(root + CACHE) as it:
            entries = list(it)
    except OSError:
        return out
    for e in entries:
        m = _DEB.match(e.name)
        if not m or not e.is_file(follow_symlinks=False):
            continue
        name, ver = m.group(1), m.group(2).replace("%3a", ":").replace("%3A", ":")
        if (installed.get(name) or {}).get("version") == ver:
            continue
        out.append({"file": e.name, "name": name, "version": ver, "bytes": e.stat(follow_symlinks=False).st_size})
    return sorted(out, key=lambda x: x["file"])


def running_kernel(root=""):
    try:
        with open(root + "/proc/sys/kernel/osrelease", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return os.uname().release
