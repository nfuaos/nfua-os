"""Well-known programs on top of the search (catalog/programs.json): Discord, Chrome, Spotify, Steam... found by
name (also partly typed or with a small typo), each with one route:

  archive   the distribution's package (the usual plan + password)
  flathub   Flatpak (turned on by the user: the flatpak package through the system part, Flathub added on a
            click); installed for the user only, its permissions shown first
  deb       the maker's own package file from its official https address

Nothing here reaches the network by itself: probe() (the size before the download) and download() run only
from the user's click, and both are refused from an automation session. A download only follows redirects to the
entry's own hosts, keeps to https, stops at the size limit, checks the maker's published digest when the entry
has one (else says that none is published), then checks that the file is a package of the expected name for
this computer. Installing it is the normal package-file install (plan, red lines, password)."""

import hashlib
import json
import os
import re
import ssl
import urllib.error
import urllib.request
from urllib.parse import urlparse

from nfua_common import paths
from nfua_install import alternatives, gate, names

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
FILE = os.path.join(REPO, "catalog", "programs.json")
ROUTES = ("archive", "flathub", "deb")
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
_HOST = re.compile(r"^[a-z0-9.-]+$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
UA = "nfua-install"
TIMEOUT = 30
BADGE = {"archive": "Package · installs here", "flathub": "Flathub · for you only", "deb": "Maker's package"}


class Problem(Exception):
    pass


def load(path=None):
    with open(path or paths.test_env("NFUA_INSTALL_PROGRAMS") or FILE, encoding="utf-8") as f:
        return json.load(f)


def problems(data):
    """What is wrong with a table (the tests run it on the real one)."""
    out = []
    seen = set()
    for p in data.get("programs", []):
        i = p.get("id", "")
        if not _ID.match(i) or i in seen:
            out.append("%r: bad or repeated id" % i)
        seen.add(i)
        for k in ("title", "names", "publisher", "about"):
            if not p.get(k):
                out.append("%s: %s needed" % (i, k))
        r = p.get("route") or {}
        via = r.get("via")
        if via not in ROUTES:
            out.append("%s: route is archive, flathub or deb" % i)
        elif via == "archive" and not names.valid_package(r.get("package", "")):
            out.append("%s: archive route needs a package name" % i)
        elif via == "flathub":
            from nfua_install import flatpak
            if not flatpak.valid_appid(r.get("id")):
                out.append("%s: flathub route needs an app id" % i)
            if r.get("package") is not None and not names.valid_package(r.get("package", "")):
                out.append("%s: flathub package must be a valid package name" % i)
            bf = r.get("browser_flags")
            if bf is not None and not re.match(r"^[a-z][a-z0-9-]{0,40}-flags\.conf$", bf or ""):
                out.append("%s: browser_flags is the name of the browser's flags file (NAME-flags.conf)" % i)
        elif via == "deb":
            hosts = r.get("hosts") or []
            if not hosts or not all(_HOST.match(h or "") for h in hosts):
                out.append("%s: deb route needs its hosts" % i)
            for u in [r.get("url", "")] + ([r["digest"].get("api", "")] if r.get("digest") else []):
                pu = urlparse(u)
                if pu.scheme != "https" or pu.hostname not in hosts:
                    out.append("%s: %s is not https on its own hosts" % (i, u))
            if not names.valid_package(r.get("package", "")):
                out.append("%s: deb route needs the package name inside the file" % i)
            if not r.get("source"):
                out.append("%s: say whether it adds an update source" % i)
            v = r.get("version")
            if v is not None and not (v.get("from") == "json" and v.get("key") and r.get("digest") or
                                      v.get("from") == "redirect" and "(" in v.get("pattern", "")):
                out.append("%s: version is json (with a digest api) or redirect with a pattern" % i)
            d = r.get("digest")
            sg = r.get("signature")
            if sg is not None and (sg.get("kind") != "dpkg-sig" or urlparse(sg.get("key_url", "")).scheme != "https"
                                   or urlparse(sg.get("key_url", "")).hostname not in hosts or
                                   not re.match(r"^[0-9A-F]{40}$", re.sub(r"\s+", "", sg.get("fingerprint", "")))):
                out.append("%s: signature is dpkg-sig with an https key_url on its hosts and a 40-hex fingerprint" % i)
            if d is not None and (d.get("kind") != "json-sha256" or not d.get("url_key") or not d.get("sha_key")):
                out.append("%s: digest is null or json-sha256 with url_key and sha_key" % i)
        if p.get("checked") is not None and not re.match(r"^20[0-9]{2}-[01][0-9]-[0-3][0-9]$", p["checked"]):
            out.append("%s: checked is a date YYYY-MM-DD" % i)
    return out


GAMING = os.path.join(REPO, "catalog", "gaming.json")


def gaming(path=None):
    """The Gaming tab's sections: [{"id", "name", "programs": [ids]}]."""
    with open(path or paths.test_env("NFUA_INSTALL_GAMING") or GAMING, encoding="utf-8") as f:
        return json.load(f)["sections"]


def gaming_problems(sections, data):
    known = {p["id"]: p for p in data.get("programs", [])}
    out = []
    for s in sections:
        for i in s["programs"]:
            if i not in known:
                out.append("%s: unknown program %s" % (s["id"], i))
            elif not known[i].get("checked"):
                out.append("%s: no checked date" % i)
    return out


def browser_flags(appid, data=None):
    """The flags file name of a Chromium-based browser the catalog lists under Flathub id APPID (the file its
    launcher reads in its own config folder), else None."""
    try:
        data = data or load()
    except (OSError, ValueError):
        return None
    for p in data.get("programs", []):
        r = p.get("route") or {}
        if r.get("via") == "flathub" and r.get("id") == appid and r.get("browser_flags"):
            return r["browser_flags"]
    return None


def entry(pid, data=None):
    data = data or load()
    return next((p for p in data.get("programs", []) if p["id"] == pid), None)


def match(text, data=None):
    """Entries a search text means, best first: an exact name, a name inside the text, a partly typed name, a
    small typo."""
    data = data or load()
    q = alternatives.norm(text)
    if len(q) < 3:
        return []
    found = []
    for p in data.get("programs", []):
        best = None
        for key in p["names"] + [p["title"]]:
            k = alternatives.norm(key)
            if not k:
                continue
            if k == q:
                s = 3
            elif (k in q and len(k) >= 4) or (q in k and len(q) >= 4 and k.startswith(q)):
                s = 2
            elif len(q) >= 4 and len(k) >= 4 and alternatives._close(q, k):
                s = 1
            else:
                continue
            best = s if best is None else max(best, s)
        if best is not None:
            found.append((-best, len(found), p))
    found.sort(key=lambda f: f[:2])
    return [f[2] for f in found]


def state(p, show=None, installed=None, flatpak_state=None):
    """What the card and the details show for one entry: {"id", "title", "about", "publisher", "via",
    "badge", "where", "available", "installed", "how", ...}. flatpak_state() -> (on, flathub, installed ids)."""
    from nfua_install import aptread
    show = show or aptread.show
    r = p["route"]
    st = {"id": p["id"], "title": p["title"], "about": p["about"], "publisher": p["publisher"], "via": r["via"],
          "badge": BADGE[r["via"]], "available": False, "installed": None, "how": "", "note": p.get("note", ""),
          "checked": p.get("checked")}
    if r["via"] in ("archive", "deb"):
        d = show([r["package"]]).get(r["package"])
        if d is not None and d.get("installed"):
            st["installed"] = d["installed"]
        elif installed is not None and r["package"] in installed:
            st["installed"] = installed[r["package"]].get("version")
    if r["via"] == "archive":
        st["package"] = r["package"]
        st["where"] = "From the distribution's archive (package %s)" % r["package"]
        st["available"] = d is not None and not d.get("snap_wrapper")
        st["how"] = "" if st["available"] else "Not in the package lists here: Check for updates first."
    elif r["via"] == "flathub":
        st["flatpak"] = r["id"]
        st["where"] = "From Flathub (%s, %s), installed for you only" % (
            r["id"], "published there by its developer" if r.get("verified", True) else "a community package")
        on, hub, have = flatpak_state() if flatpak_state else (False, False, set())
        st["flatpak_on"], st["flathub"] = on, hub
        if r["id"] in have:
            st["installed"] = "Flathub"
        elif r.get("package"):
            d = show([r["package"]]).get(r["package"])
            if d is not None:
                if d.get("installed") and not d.get("snap_wrapper"):
                    st["installed"] = d["installed"]
                    st["package"] = r["package"]
            else:
                inst_map = installed if installed is not None else aptread.installed()
                if r["package"] in inst_map:
                    st["installed"] = inst_map[r["package"]].get("version")
                    st["package"] = r["package"]
        if st["installed"] and st["installed"] != "Flathub" and st.get("package"):
            st["where"] = "Preinstalled system package (%s)" % st["package"]
            st["available"] = True
            st["how"] = ""
        else:
            st["available"] = on and hub
            st["how"] = ("" if st["available"] else
                         "Turn on Flatpak first (Set up Flatpak... -> Sources & History: the flatpak package, then Add Flathub)."
                         if not on else "Add Flathub first (Set up Flatpak... -> Sources & History).")
    else:
        st["package"] = r["package"]
        host = urlparse(r["url"]).hostname
        st["where"] = "The maker's own package from %s" % host
        st["url"] = r["url"]
        st["digest"] = bool(r.get("digest"))
        st["signature"] = bool(r.get("signature"))
        st["source"] = r["source"]
        if d is not None and not st["installed"]:
            st["where"] = "From the maker's update source already set up here (package %s)" % r["package"]
            st["via_apt"] = True                          # the maker's own repository is there: plain apt install
        st["available"] = True
        st["how"] = ("The maker signs its package; after the download the signature is checked against the key "
                     "fingerprint the maker publishes." if st["signature"] else
                     "The maker publishes a checksum; it is checked after the download." if st["digest"] else
                     "The maker publishes no checksum for this file: the download comes only over https from "
                     "the maker's own address, and the file's package name is checked.")
    return st


def flatpak_state():
    from nfua_install import flatpak
    try:
        if not flatpak.available():
            return False, False, set()
        hub = flatpak.has_flathub()
        try:
            have = {r["id"] for r in flatpak.installed()}
        except Exception:
            have = set()
        return True, hub, have
    except Exception:
        return False, False, set()


def card(text, data=None, show=None, flatpak_state_=None):
    """[state, ...] for the programs a search means (best first); [] when none."""
    ms = match(text, data)
    if not ms:
        return []
    return [state(p, show=show, flatpak_state=flatpak_state_ or flatpak_state) for p in ms]


# --------------------------------------------------------------------------- network, only on the user's click
class _Stay(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to https on the entry's own hosts."""

    def __init__(self, hosts):
        super().__init__()
        self.hosts = set(hosts)

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urlparse(newurl)
        if u.scheme != "https" or u.hostname not in self.hosts:
            raise Problem("the download moved to %s, which is not one of the maker's own addresses" %
                          (u.hostname or newurl))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener(hosts):
    ctx = ssl.create_default_context()
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), _Stay(hosts))


def _check_url(u, hosts):
    pu = urlparse(u or "")
    if pu.scheme != "https" or pu.hostname not in hosts:
        raise Problem("%s is not one of the maker's own https addresses" % u)
    return u


def _refuse_here():
    why = gate.refusal()
    if why:
        raise Problem(why)


def _get(url, hosts, method="GET"):
    _check_url(url, hosts)
    req = urllib.request.Request(url, method=method, headers={"User-Agent": UA})
    try:
        return _opener(hosts).open(req, timeout=TIMEOUT)
    except Problem:
        raise
    except urllib.error.HTTPError as e:
        raise Problem("the maker's server answered %d %s" % (e.code, e.reason))
    except (urllib.error.URLError, OSError, ssl.SSLError) as e:
        raise Problem("the maker's server could not be reached (%s)" % getattr(e, "reason", e))


def _digest(r):
    """(download url, sha256 or None): the maker's JSON names both when the entry has a digest."""
    d = r.get("digest")
    if not d:
        return r["url"], None
    with _get(d["api"], r["hosts"]) as resp:
        try:
            info = json.loads(resp.read(1 << 20).decode("utf-8"))
        except ValueError:
            raise Problem("the maker's version information could not be read")
    url = _check_url(info.get(d["url_key"]), r["hosts"])
    sha = str(info.get(d["sha_key"], "")).lower()
    if not _SHA.match(sha):
        raise Problem("the maker's version information has no checksum")
    return url, sha


def probe(pid, data=None):
    """Before the download (the user clicked Install): {"size": bytes or None, "host", "digest": bool}."""
    _refuse_here()
    p = entry(pid, data)
    if not p or p["route"]["via"] != "deb":
        raise Problem("not a program with a package file")
    r = p["route"]
    url, sha = _digest(r)
    size = None
    try:
        with _get(url, r["hosts"], method="HEAD") as resp:
            final = resp.geturl()
            n = resp.headers.get("Content-Length")
            size = int(n) if n and n.isdigit() else None
    except Problem as e:
        if "not one of the maker's" in str(e):
            raise
        final = url                                       # some servers do not answer HEAD: size unknown
    return {"size": size, "host": urlparse(final).hostname, "digest": sha is not None, "url": url, "sha256": sha,
            "signature": bool(r.get("signature"))}


def downloads_dir():
    try:
        from nfua_common import paths
        d = paths.cache_dir("install")
    except Exception:
        d = os.path.join(os.path.expanduser("~"), ".cache", "nfua", "install")
    return os.path.join(d, "downloads")


def download(pid, data=None, on_progress=None, cancelled=None, folder=None):
    """Download the entry's package file (the user's click): {"path", "sha256", "size", "fields", "checked":
    "digest" | "none"}. Raises Problem on any check that fails; a half or refused file is removed."""
    _refuse_here()
    p = entry(pid, data)
    if not p or p["route"]["via"] != "deb":
        raise Problem("not a program with a package file")
    r = p["route"]
    url, want = _digest(r)
    folder = folder or downloads_dir()
    os.makedirs(folder, mode=0o700, exist_ok=True)
    path = os.path.join(folder, "%s.deb" % p["id"])
    part = path + ".part"
    h = hashlib.sha256()
    got = 0
    try:
        with _get(url, r["hosts"]) as resp, open(part, "wb") as out:
            total = resp.headers.get("Content-Length")
            total = int(total) if total and total.isdigit() else None
            if total and total > names.MAX_DEB_BYTES:
                raise Problem("the file is too large to be a package")
            while True:
                if cancelled and cancelled():
                    raise Problem("stopped")
                b = resp.read(1 << 16)
                if not b:
                    break
                got += len(b)
                if got > names.MAX_DEB_BYTES:
                    raise Problem("the file is too large to be a package")
                h.update(b)
                out.write(b)
                if on_progress:
                    on_progress(got, total)
        sha = h.hexdigest()
        if want and sha != want:
            raise Problem("the file's checksum does not match the one the maker publishes: it was not kept")
        sg = r.get("signature")
        if sg:
            from nfua_install import sigcheck
            with _get(sg["key_url"], r["hosts"]) as resp:
                key = resp.read(1 << 20)
            try:
                sigcheck.verify(part, key, sg["fingerprint"])
            except sigcheck.Bad as e:
                raise Problem("%s: it was not kept" % e)
        from nfua_install import debfile
        f = debfile.fields(part)
        if not f:
            raise Problem("the downloaded file is not a package")
        if f.get("Package") != r["package"]:
            raise Problem("the file is the package %r, not %r: it was not kept" % (f.get("Package"), r["package"]))
        if f.get("Architecture") not in ("all", _arch()):
            raise Problem("the package is for %s computers, not this one" % f.get("Architecture"))
        os.replace(part, path)
    except BaseException:
        try:
            os.unlink(part)
        except OSError:
            pass
        raise
    return {"path": path, "sha256": sha, "size": got, "fields": f,
            "checked": "signature" if r.get("signature") else "digest" if want else "none",
            "maintainer": f.get("Maintainer", ""), "version": f.get("Version", "")}


def _arch():
    try:
        import subprocess
        return subprocess.run(["dpkg", "--print-architecture"], stdout=subprocess.PIPE, text=True,
                              timeout=10).stdout.strip() or "amd64"
    except Exception:
        return "amd64"


# --------------------------------------------------------------------------- the makers' updates (Check for updates)
def _no_redirect_opener():
    class _Keep(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None                                   # hand the 3xx back: its Location is what we read
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context()), _Keep())


def latest_version(pid, data=None):
    """The maker's current version without downloading the file (the user clicked Check for updates):
    "redirect" = the file name the official address points to (HEAD, redirects followed by hand, only on the
    entry's hosts); "json" = a field of the maker's update service. None when the entry has no way."""
    _refuse_here()
    p = entry(pid, data)
    r = (p or {}).get("route") or {}
    spec = r.get("version")
    if r.get("via") != "deb" or not spec:
        return None
    if spec["from"] == "json":
        with _get(r["digest"]["api"], r["hosts"]) as resp:
            try:
                v = json.loads(resp.read(1 << 20).decode("utf-8")).get(spec["key"])
            except ValueError:
                raise Problem("the maker's version information could not be read")
        return str(v) if v and re.match(r"^[0-9][0-9A-Za-z.+~-]{0,40}$", str(v)) else None
    pat = re.compile(spec["pattern"])
    url = r["url"]
    op = _no_redirect_opener()
    for _hop in range(6):
        _check_url(url, r["hosts"])
        m = pat.search(urlparse(url).path)
        if m:
            return m.group(1)
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
        try:
            resp = op.open(req, timeout=TIMEOUT)
            resp.close()
            return None                                   # no redirect and no version in the address
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                url = urllib.request.urljoin(url, e.headers["Location"])
                u = urlparse(url)
                if u.scheme != "https" or u.hostname not in r["hosts"]:
                    raise Problem("the download moved to %s, which is not one of the maker's own addresses" %
                                  (u.hostname or url))
                continue
            raise Problem("the maker's server answered %d %s" % (e.code, e.reason))
        except (urllib.error.URLError, OSError, ssl.SSLError) as e:
            raise Problem("the maker's server could not be reached (%s)" % getattr(e, "reason", e))
    return None


def newer(a, b):
    """True when version b is newer than a (dpkg's own comparison)."""
    import subprocess
    try:
        return subprocess.run(["dpkg", "--compare-versions", a, "lt", b], timeout=10).returncode == 0
    except Exception:
        return False


def _state_file():
    try:
        from nfua_common import paths
        d = paths.state_dir("install")
    except Exception:
        d = os.path.join(os.path.expanduser("~"), ".local", "state", "nfua", "install")
    return os.path.join(d, "maker-updates.json")


def saved_updates():
    """What the last check found: {"checked": time or None, "rows": [...]} (no network)."""
    try:
        with open(_state_file(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {"checked": None, "rows": []}
    from nfua_install import aptread
    inst = aptread.installed()
    rows = []
    for r in d.get("rows", []):
        have = (inst.get(r["package"]) or {}).get("version")
        if not have:
            continue                                      # removed meanwhile
        if r.get("new") is None:
            rows.append(dict(r, installed=have))          # can't check: shown as such
        elif newer(have, r["new"]):
            rows.append(r)                                # an update installed meanwhile drops out
    return {"checked": d.get("checked"), "rows": rows, "problems": d.get("problems", [])}


def check_updates(data=None, latest=None):
    """For every installed program that came as the maker's package and has no update source here: its
    installed and current versions. Saves and returns {"checked", "rows": [{"id", "title", "package",
    "installed", "new"}], "problems": [...]}; "new" None = can't check (with "why"), never an update."""
    import time
    _refuse_here()
    from nfua_install import aptread
    data = data or load()
    inst = aptread.installed()
    latest = latest or (lambda pid: latest_version(pid, data))
    rows, probs = [], []
    for p in data.get("programs", []):
        r = p["route"]
        if r.get("via") != "deb" or not r.get("version"):
            continue
        have = (inst.get(r["package"]) or {}).get("version")
        if not have:
            continue
        d = aptread.show([r["package"]]).get(r["package"])
        if d and d.get("version") and d["version"] != have:
            continue                                      # apt knows a newer one: the normal updates list has it
        base = {"id": p["id"], "title": p["title"], "package": r["package"], "installed": have}
        try:
            v = latest(p["id"])
        except Problem as e:
            probs.append("%s: %s" % (p["title"], e))
            rows.append(dict(base, new=None, why=str(e)))     # can't check: never shown as an update
            continue
        if not v:
            rows.append(dict(base, new=None, why="the maker's answer did not show a version"))
        elif newer(have, v):
            rows.append(dict(base, new=v))
    out = {"checked": time.time(), "rows": rows, "problems": probs}
    f = _state_file()
    os.makedirs(os.path.dirname(f), exist_ok=True)
    with open(f + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(out, fh)
    os.replace(f + ".tmp", f)
    return out
