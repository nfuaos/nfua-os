"""Which packages are programs: the distribution's own AppStream data (the dep11 Components files apt already
keeps in its list folder, with their icons in the AppStream icon cache). Read only, no network.

    index()            {package: {"id", "type", "title", "summary", "icon"}} for every component
    classify(name, ix) "app" | "other" | "developer"
    group(rows, ix)    search rows split into apps (best first), other packages, developer packages

The files are big (the universe one is ~7 MB gzipped); a small line reader takes only what search needs and
keeps it in ~/.cache/nfua/install/appstream.json, rebuilt when a list file changes (Check for updates)."""

import glob
import gzip
import json
import os
import re

from nfua_install import aptread

LISTS = "/var/lib/apt/lists"
ICON_DIRS = ("/var/cache/swcatalog/icons", "/var/lib/swcatalog/icons", "/var/lib/app-info/icons")
APP_TYPES = ("desktop-application", "console-application", "web-application")
FORMAT = 2

# libraries, headers, documentation, debug symbols, plugins and language bindings: what a normal user does not
# look for when typing a program's name
_DEV_PREFIX = ("lib", "python3-", "python-", "ruby-", "node-", "golang-", "r-cran-", "r-bioc-", "php-", "elpa-",
               "gir1.2-", "librust-", "libghc-", "ocaml-", "perl-", "lua-", "haskell-", "cl-", "fonts-texgyre-math",
               "purple-", "pidgin-", "gstreamer1.0-", "texlive-", "julia-", "octave-", "coq-", "jupyter-",
               "nodejs-", "dh-", "erlang-", "elixir-", "tcl-", "tk-", "guile-", "racket-", "sbcl-")
_DEV_SUFFIX = ("-dev", "-doc", "-docs", "-dbg", "-dbgsym", "-perl", "-java", "-headers", "-examples", "-tests",
               "-source", "-ocaml", "-el", "-cil")
_DEV_PART = re.compile(r"(^|-)(plugins?|addons?|bindings?|binding|module|modules|bridge|devtools?|sdk)(-|$)")


def _cache_file():
    try:
        from nfua_common import paths
        d = paths.cache_dir("install")
    except Exception:
        d = os.path.join(os.path.expanduser("~"), ".cache", "nfua", "install")
    return os.path.join(d, "appstream.json")


def files():
    return sorted(glob.glob(aptread.root() + LISTS + "/*_dep11_Components-*.yml*"))


def _stamp(paths):
    out = []
    for p in paths:
        try:
            st = os.stat(p)
            out.append([os.path.basename(p), int(st.st_mtime), st.st_size])
        except OSError:
            pass
    return out


def _unquote(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        v = v[1:-1]
        if v.startswith("'"):
            v = v.replace("''", "'")
    return v


def parse(fh, origin=None):
    """Components of one DEP-11 file (an open text stream): [{"package", "id", "type", "title", "summary",
    "icon": cached file name or None, "icon_size", "origin"}]."""
    out = []
    cur = None
    key = None                    # the top-level key we are inside
    icon_size = None
    for line in fh:
        line = line.rstrip("\n")
        if line == "---":
            if cur and cur.get("package"):
                out.append(cur)
            cur = {"origin": origin}
            key = None
            continue
        if cur is None:
            continue
        if not line or line[0] == "#":
            continue
        if line[0] not in " -":
            k, _, v = line.partition(":")
            key = k
            v = v.strip()
            if k == "Origin" and not cur.get("package"):
                origin = _unquote(v)
                cur["origin"] = origin
            elif k == "Type":
                cur["type"] = v
            elif k == "Package":
                cur["package"] = v
            elif k == "ID":
                cur["id"] = _unquote(v)
            continue
        s = line.strip()
        if key in ("Name", "Summary") and s.startswith("C:"):
            cur["title" if key == "Name" else "summary"] = _unquote(s[2:])
        elif key == "Icon":
            if s.startswith("- name:") and not cur.get("icon"):
                cur["icon"] = _unquote(s[len("- name:"):])
                icon_size = None
            elif s.startswith("width:") and cur.get("icon") and "icon_size" not in cur:
                try:
                    icon_size = int(s[6:].strip())
                except ValueError:
                    icon_size = None
                cur["icon_size"] = icon_size
    if cur and cur.get("package"):
        out.append(cur)
    return out


def _icon_path(origin, name, size):
    if not (origin and name) or "/" in name or "/" in origin:
        return None
    r = aptread.root()
    for d in ICON_DIRS:
        for s in ([size] if size else []) + [64, 128, 48]:
            p = "%s%s/%s/%dx%d/%s" % (r, d, origin, s, s, name)
            if os.path.isfile(p):
                return p
    return None


def build(paths=None):
    ix = {}
    for p in files() if paths is None else paths:
        try:
            op = gzip.open if p.endswith(".gz") else open
            with op(p, "rt", encoding="utf-8", errors="replace") as fh:
                comps = parse(fh)
        except (OSError, EOFError):
            continue
        for c in comps:
            pk = c["package"]
            old = ix.get(pk)
            app = c.get("type") in APP_TYPES
            if old and (old["type"] in APP_TYPES or not app):
                continue                                  # the first application of a package wins
            ix[pk] = {"id": c.get("id", ""), "type": c.get("type", ""), "title": c.get("title", pk),
                      "summary": c.get("summary", ""),
                      "icon": _icon_path(c.get("origin"), c.get("icon"), c.get("icon_size"))}
    return ix


def cached_index():
    """Return the cached AppStream index if already built and current, else {} (never parses DEP-11 files)."""
    paths = files()
    stamp = _stamp(paths)
    cf = _cache_file()
    try:
        with open(cf, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("format") == FORMAT and d.get("stamp") == stamp and d.get("root") == aptread.root():
            return d["index"]
    except (OSError, ValueError):
        pass
    return {}


def index(use_cache=True):
    """{package: component} for the current package lists (cached; rebuilt after a list changed)."""
    paths = files()
    stamp = _stamp(paths)
    cf = _cache_file()
    if use_cache:
        try:
            with open(cf, encoding="utf-8") as f:
                d = json.load(f)
            if d.get("format") == FORMAT and d.get("stamp") == stamp and d.get("root") == aptread.root():
                return d["index"]
        except (OSError, ValueError):
            pass
    ix = build(paths)
    if use_cache:
        try:
            os.makedirs(os.path.dirname(cf), exist_ok=True)
            with open(cf + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"format": FORMAT, "stamp": stamp, "root": aptread.root(), "index": ix}, f)
            os.replace(cf + ".tmp", cf)
        except OSError:
            pass
    return ix


def developer(name):
    n = name.lower()
    if n.startswith(_DEV_PREFIX) or n.endswith(_DEV_SUFFIX):
        return True
    return bool(_DEV_PART.search(n))


def classify(name, ix):
    c = ix.get(name)
    if c and c["type"] in APP_TYPES:
        return "app"
    if developer(name) or (c and c["type"] in ("addon", "codec", "inputmethod", "driver", "firmware")):
        return "developer"
    return "other"


def _rank(row, q):
    """Best first: display name or package equal to the text, then starting with it, then containing it."""
    t = (row.get("title") or row["name"]).lower()
    n = row["name"].lower()
    if q in (t, n):
        return 0
    if t.startswith(q) or n.startswith(q):
        return 1
    if q in t or q in n:
        return 2
    return 3


def group(rows, text="", ix=None):
    """{"apps": [...], "other": [...], "developer": [...]}: each search row gets "kind", and apps also
    "title" (AppStream display name), "app_summary" and "icon" (a file or None)."""
    ix = index() if ix is None else ix
    q = (text or "").strip().lower()
    out = {"apps": [], "other": [], "developer": []}
    for r in rows:
        r = dict(r)
        k = classify(r["name"], ix)
        r["kind"] = k
        if k == "app":
            c = ix[r["name"]]
            r["title"] = c["title"] or r["name"]
            r["app_summary"] = c["summary"] or r.get("summary", "")
            r["icon"] = c["icon"]
            out["apps"].append(r)
        else:
            out["developer" if k == "developer" else "other"].append(r)
    out["apps"] = [r for _k, r in sorted(enumerate(out["apps"]), key=lambda p: (_rank(p[1], q), p[0]))]
    return out
