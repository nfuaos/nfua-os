"""Read-only questions to apt and dpkg (as the user, never root): the updates waiting, search, details,
installed packages, holds, the time of the last check. Nothing here changes anything.

Tests put stand-in apt-get / apt-cache / dpkg-query first on PATH and give a fake root in
$NFUA_INSTALL_ROOT (only used for the package-list folder's time)."""

import os
import re
import subprocess
import sys

from nfua_install import aptplan

LISTS = "/var/lib/apt/lists"
_TEST_MARKERS = ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY")


def _allow_test_switches():
    if not any(os.environ.get(m) for m in _TEST_MARKERS):
        return False
    raw = (sys.argv[0] if sys.argv else "") or ""
    if not raw or raw in ("-c", "-m", "-"):
        main = sys.modules.get("__main__")
        raw = getattr(main, "__file__", "") or ""
    return not (raw and os.path.realpath(raw).startswith("/usr/"))


def root():
    return os.environ.get("NFUA_INSTALL_ROOT", "") if _allow_test_switches() else ""


def _run(argv, timeout=120):
    try:
        r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=aptplan.env(),
                           timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return 127, "", "%s was not found" % argv[0]
    except subprocess.TimeoutExpired:
        return 124, "", "%s did not answer in time" % argv[0]


def lists_empty(root_=None):
    """True when /var/lib/apt/lists/ is missing or has no *_Packages* index files."""
    folder = (root() if root_ is None else root_) + LISTS
    try:
        with os.scandir(folder) as it:
            for e in it:
                if e.name in ("lock", "partial", "auxfiles") or e.name.startswith("."):
                    continue
                if "_Packages" in e.name and e.is_file(follow_symlinks=False):
                    return False
    except OSError:
        return True
    return True


def last_checked():
    """Seconds since the epoch of the newest package list (the last "Check for updates"), or None."""
    folder = root() + LISTS
    best = None
    try:
        with os.scandir(folder) as it:
            for e in it:
                if e.name in ("lock", "partial", "auxfiles") or not e.is_file(follow_symlinks=False):
                    continue
                t = e.stat(follow_symlinks=False).st_mtime
                best = t if best is None or t > best else best
    except OSError:
        return None
    return best


def installed():
    """{name: {"version", "arch", "held", "status", "size" (bytes)}} of every installed package (one dpkg-query
    call). Standard library only: the root helper loads a root-owned copy of this module too."""
    rc, out, _err = _run(["dpkg-query", "-W", "-f", "${Package}\t${Architecture}\t${Version}\t${db:Status-Want}\t"
                                                  "${db:Status-Status}\t${Installed-Size}\n"])
    pk = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) != 6 or parts[4] not in ("installed", "half-configured", "unpacked", "triggers-awaited",
                                               "triggers-pending"):
            continue
        name, arch, ver, want, status, size = parts
        try:
            size = int(size or 0) * 1024
        except ValueError:
            size = 0
        rec = {"version": ver, "arch": arch, "held": want == "hold", "status": status, "size": size}
        pk["%s:%s" % (name, arch)] = rec                  # every architecture by its own key (name:i386 too)
        if name not in pk or arch in ("amd64", "all", "arm64") or pk[name]["arch"] not in ("amd64", "all", "arm64"):
            pk[name] = rec                                # the plain name: the native one when there are two
    return pk


def held():
    return sorted(n for n, v in installed().items() if v["held"] and ":" not in n)


def updates():
    """What "Update all" would do now, from the lists of the last check (no download):
    {"plan": <simulation of update-all>, "held": [...], "last_checked": t}."""
    req = {"op": "update-all", "packages": [], "accept": {"remove": [], "downgrade": []}}
    plan = aptplan.simulate(req)
    return {"plan": plan, "held": held(), "last_checked": last_checked()}


def _patterns(text):
    words = [w for w in re.split(r"\s+", text.strip()) if w][:6]
    return [re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", w.lower()) for w in words]


def search(text, limit=300, names_only=False):
    """[{"name", "summary", "installed": version or None}] best first: exact name, name start, name part,
    then the rest (apt-cache search, every word must match)."""
    pats = _patterns(text)
    if not pats:
        return []
    argv = ["apt-cache", "search"] + (["--names-only"] if names_only else []) + ["--"] + pats
    rc, out, _err = _run(argv)
    inst = installed()
    words = [w.lower() for w in text.split()]
    rows = []
    for line in out.splitlines():
        if " - " not in line:
            continue
        name, summary = line.split(" - ", 1)
        name = name.strip()
        q = text.strip().lower()
        if name == q:
            rank = 0
        elif name.startswith(q):
            rank = 1
        elif all(w in name for w in words):
            rank = 2
        else:
            rank = 3
        rows.append((rank, len(name), name, {"name": name, "summary": summary.strip(),
                                            "installed": (inst.get(name) or {}).get("version")}))
    rows.sort(key=lambda r: r[:3])
    return [r[3] for r in rows[:limit]]


def _stanzas(text):
    out, cur, last = [], {}, None
    for line in text.splitlines():
        if not line.strip():
            if cur:
                out.append(cur)
            cur, last = {}, None
            continue
        if line[0] in " \t" and last:
            cur[last] += "\n" + line[1:]
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            last = k.strip()
            cur[last] = v.strip()
    if cur:
        out.append(cur)
    return out


def _deps(text):
    return [d.strip() for d in (text or "").split(",") if d.strip()]


def show(names, inst=None):
    """{name: details} for the candidate version of each package (apt-cache show --no-all-versions)."""
    names = [n for n in names if n]
    if not names:
        return {}
    rc, out, _err = _run(["apt-cache", "show", "--no-all-versions", "--"] + list(names))
    inst = installed() if inst is None else inst
    res = {}
    for st in _stanzas(out):
        n = st.get("Package")
        if not n or n in res:
            continue
        desc = st.get("Description", st.get("Description-en", ""))
        summary, _nl, long_ = desc.partition("\n")
        long_ = "\n".join("" if l.strip() == "." else l.strip() for l in long_.splitlines())
        deps = _deps(st.get("Depends")) + _deps(st.get("Pre-Depends"))
        res[n] = {
            "name": n, "version": st.get("Version", ""), "summary": summary.strip(), "description": long_.strip(),
            "section": st.get("Section", ""), "homepage": st.get("Homepage", ""),
            "size": int(st.get("Size", "0") or 0), "installed_size": int(st.get("Installed-Size", "0") or 0) * 1024,
            "depends": deps, "maintainer": st.get("Maintainer", ""), "architecture": st.get("Architecture", ""),
            "snap_wrapper": any(d.split()[0] == "snapd" for d in deps if d),
            "installed": (inst.get(n) or {}).get("version"), "held": (inst.get(n) or {}).get("held", False),
            "essential": st.get("Essential", "no") == "yes", "priority": st.get("Priority", ""),
        }
    return res


def download_size(plan):
    """(bytes to download, bytes the new packages take minus what the removed ones took), from the
    candidates' records; upgrades count for the download only."""
    get = [e["name"].split(":", 1)[0] for e in plan["install"] + plan["upgrade"] + plan["downgrade"]
           if e.get("origin") != "local-deb"]
    new = [e["name"].split(":", 1)[0] for e in plan["install"]]
    gone = aptplan.names(plan["remove"])
    info = show(sorted(set(get + new + gone)))
    dl = sum(info[n]["size"] for n in get if n in info)
    disk = sum(info[n]["installed_size"] for n in new if n in info) - \
        sum(info[n]["installed_size"] for n in gone if n in info)
    return dl, disk


# --------------------------------------------------------------------------- archive components (universe, ...)
SOURCES_DIR = "/etc/apt/sources.list.d"
SOURCES_LIST = "/etc/apt/sources.list"
_ARCHIVE = re.compile(r"https?://([a-z0-9.-]+\.)?(archive|security|ports)\.ubuntu\.com/(ubuntu|ubuntu-ports)/?$")


def _archive_uri(uri):
    return bool(_ARCHIVE.match(uri.strip()))


def _archive_entry(f):
    """A deb822 entry of the distribution's own archive: its hosts, or signed with the archive's key (a mirror)."""
    return any(_archive_uri(u) for u in f.get("URIs", "").split()) or \
        "ubuntu-archive-keyring" in f.get("Signed-By", "")


def components(root_=None):
    """The components the distribution's own archive entries have on (deb822 .sources and sources.list)."""
    r = root() if root_ is None else root_
    on = set()
    for path, text in _source_files(r):
        if path.endswith(".sources"):
            for para in text.split("\n\n"):
                f = _fields(para)
                if "deb" in f.get("Types", "").split() and _archive_entry(f) and f.get("Enabled", "yes").lower() != "no":
                    on |= set(f.get("Components", "").split())
        else:
            for line in text.splitlines():
                parts = line.split("#", 1)[0].split()
                if len(parts) >= 4 and parts[0] == "deb":
                    uri = [p for p in parts[1:] if not p.startswith("[")]
                    if uri and _archive_uri(uri[0]):
                        on |= set(uri[2:])
    return on


def _fields(para):
    out, last = {}, None
    for line in para.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        if line[0] in " \t" and last:
            out[last] += " " + line.strip()
            continue
        k, _c, v = line.partition(":")
        last = k.strip()
        out[last] = v.strip()
    return out


def _source_files(r):
    out = []
    try:
        names_ = sorted(os.listdir(r + SOURCES_DIR))
    except OSError:
        names_ = []
    for n in names_:
        if n.endswith(".sources") or n.endswith(".list"):
            try:
                with open(os.path.join(r + SOURCES_DIR, n), encoding="utf-8") as f:
                    out.append((os.path.join(r + SOURCES_DIR, n), f.read()))
            except OSError:
                pass
    try:
        with open(r + SOURCES_LIST, encoding="utf-8") as f:
            out.append((r + SOURCES_LIST, f.read()))
    except OSError:
        pass
    return out


def add_component(text, comp, deb822):
    """The source file's text with `comp` added to every enabled archive entry that has "main"; (text, changed)."""
    changed = False
    if deb822:
        paras = text.split("\n\n")
        for i, para in enumerate(paras):
            f = _fields(para)
            comps = f.get("Components", "").split()
            if "deb" in f.get("Types", "").split() and _archive_entry(f) and "main" in comps and comp not in comps \
                    and f.get("Enabled", "yes").lower() != "no":
                lines = para.splitlines()
                for j, l in enumerate(lines):
                    if l.startswith("Components:"):
                        lines[j] = l.rstrip() + " " + comp
                paras[i] = "\n".join(lines)
                changed = True
        return "\n\n".join(paras), changed
    out = []
    for line in text.splitlines(True):
        parts = line.split("#", 1)[0].split()
        uri = [p for p in parts[1:] if not p.startswith("[")] if parts else []
        if parts and parts[0] == "deb" and uri and _archive_uri(uri[0]) and "main" in uri[2:] and comp not in uri[2:]:
            code, hash_, comment = line.rstrip("\n").partition("#")
            line = code.rstrip() + " " + comp + ((" " + hash_ + comment) if hash_ else "") + "\n"
            changed = True
        out.append(line)
    return "".join(out), changed
