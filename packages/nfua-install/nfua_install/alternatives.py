"""Smart search: well-known programs that are not made for Linux, and what to use here instead
(catalog/alternatives.json; extend it freely). A search that matches one shows a short card above the normal
results; a name that is itself a package (e.g. "blender") shows none.

Items: "package" (the distribution's package; its Flathub id only when the archive lacks it and Flatpak is on),
"web" (the maker's own address: Open in browser, Pin as app = a desktop entry opening it in an app window),
"maker" (the maker's download page and a one-line how-to; App Installer never hosts or copies installers),
"entry" (one of App Installer's curated entries, e.g. the classic web fonts).
"""

import errno
import json
import os
import re
import shutil
from urllib.parse import urlparse

from nfua_common import paths

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
FILE = os.path.join(REPO, "catalog", "alternatives.json")
PRICES = {"free": "Free", "account": "Account", "paid": "Paid plan"}
KINDS = ("package", "web", "maker", "entry")
_URL = re.compile(r"^https://[a-z0-9.-]+\.[a-z]{2,}(/[A-Za-z0-9._~/%-]*)?$")
_INSTALLER = re.compile(r"\.(exe|msi|dmg|pkg|deb|rpm|run|appimage|zip|tar|gz|xz|7z|sh)$", re.I)
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
APP_BROWSERS = ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser", "brave-browser",
                "vivaldi-stable")


def load(path=None):
    with open(path or paths.test_env("NFUA_INSTALL_ALTERNATIVES") or FILE, encoding="utf-8") as f:
        return json.load(f)


def problems(data):
    """What is wrong with a table (the tests run it on the real one): kinds, https addresses of the maker,
    never an installer file, prices, alternatives that exist."""
    out = []
    items = data.get("items", {})
    for k, it in items.items():
        if not _ID.match(k) or it.get("kind") not in KINDS:
            out.append("%s: bad id or kind" % k)
            continue
        if it["kind"] in ("web", "maker"):
            u = it.get("url", "")
            if not _URL.match(u) or _INSTALLER.search(urlparse(u).path):
                out.append("%s: not a plain https page: %s" % (k, u))
            if not it.get("title") or not it.get("about"):
                out.append("%s: title and about needed" % k)
            if it.get("price") not in PRICES:
                out.append("%s: price is free, account or paid" % k)
        if it["kind"] == "maker" and not it.get("howto"):
            out.append("%s: a maker item needs its how-to line" % k)
        if it["kind"] == "package" and not it.get("package"):
            out.append("%s: package name needed" % k)
    for n in data.get("names", []):
        if not n.get("title") or not n.get("names"):
            out.append("a record without title or names")
        for a in n.get("alternatives", []):
            if a not in items:
                out.append("%s: unknown alternative %s" % (n.get("title"), a))
    return out


def norm(text):
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _close(a, b):
    """Levenshtein distance <= 1 (<= 2 for longer words), cheaply."""
    if abs(len(a) - len(b)) > 2:
        return False
    limit = 1 if len(b) < 8 else 2
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        prev = cur
    return prev[-1] <= limit


def match(text, data=None):
    """The record a search text means, or None: a key inside the text, the text covering most of a key
    (a partly typed name), or a key with a small typo."""
    data = data or load()
    q = norm(text)
    if len(q) < 3:
        return None
    best = None
    for rec in data.get("names", []):
        for key in rec["names"]:
            k = norm(key)
            if not k:
                continue
            score = None
            if k == q:
                score = 3
            elif k in q and len(k) >= 4:
                score = 2
            elif q in k and len(q) >= 4 and len(q) >= 0.7 * len(k):
                score = 2
            elif len(q) >= 5 and len(k) >= 5 and _close(q, k):
                score = 1
            if score is not None and (best is None or score > best[0]):
                best = (score, rec)
    return best[1] if best else None


def resolve(rec, data=None, show=None, flatpak_on=None):
    """The card's rows: [{"id", "kind", "title", "about", "badge", ...}]; packages apt does not know are left
    out (or offered from Flathub when it is on)."""
    data = data or load()
    items = data["items"]
    if show is None:
        from nfua_install import aptread
        show = aptread.show
    pk = [items[a]["package"] for a in rec.get("alternatives", []) if items[a]["kind"] == "package"]
    info = show(pk) if pk else {}
    out = []
    for a in rec.get("alternatives", []):
        it = dict(items[a], id=a)
        if it["kind"] == "package":
            d = info.get(it["package"])
            if d is not None and not d.get("snap_wrapper"):
                it.update(title=it["package"], about=d["summary"], installed=d["installed"], badge="Free · installs here")
            elif it.get("flatpak") and (flatpak_on() if flatpak_on else False):
                it.update(title=it["package"], about="from Flathub (%s)" % it["flatpak"], installed=None,
                          kind="flatpak", badge="Free · Flathub")
            else:
                continue
        elif it["kind"] == "web":
            it["badge"] = "Web · %s" % PRICES[it["price"]]
        elif it["kind"] == "maker":
            it["badge"] = "Maker's site · %s" % PRICES[it["price"]]
        elif it["kind"] == "entry":
            from nfua_install import catalog
            e = catalog.entry(it["entry"])
            if not e:
                continue
            it.update(title=e["title"], about=e.get("subtitle", ""), badge="Package")
        out.append(it)
    return out


def card(text, packaged=(), data=None, show=None, flatpak_on=None):
    """{"title", "text", "items"} for a search, or None (no match, the name is itself a package, nothing to
    offer)."""
    data = data or load()
    if norm(text) in {norm(p) for p in packaged}:
        return None
    rec = match(text, data)
    if rec is None:
        return None
    items = resolve(rec, data, show, flatpak_on)
    if not items:
        return None
    return {"title": rec["title"], "text": rec.get("text") or "%s isn't made for Linux. Similar:" % rec["title"],
            "items": items}


def item(iid, data=None):
    data = data or load()
    it = data["items"].get(iid)
    return dict(it, id=iid) if it else None


# --------------------------------------------------------------------------- open, pin as app
def _checked_url(it):
    u = it.get("url", "")
    if it.get("kind") not in ("web", "maker") or not _URL.match(u) or _INSTALLER.search(urlparse(u).path):
        raise ValueError("not an address App Installer opens: %r" % u)
    return u


def open_url(it):
    """The item's own address in the user's browser (xdg-open)."""
    u = _checked_url(it)
    from nfua_install import applaunch
    env = applaunch._child_env()
    xdg_open = shutil.which("xdg-open", path=env.get("PATH"))
    if not xdg_open:
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), "xdg-open")
    if not applaunch.spawn_detached([xdg_open, u], env=env):
        raise OSError("could not launch xdg-open")
    return u


def app_browser():
    """A browser that opens an address in an app window (--app=URL), or None (then xdg-open)."""
    want = paths.test_env("NFUA_INSTALL_APP_BROWSER", None)
    if want is not None:
        return shutil.which(want) if want else None
    for b in APP_BROWSERS:
        p = shutil.which(b)
        if p:
            return p
    return None


def desktop_dir():
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "applications")


def desktop_file(iid):
    if not _ID.match(iid):
        raise ValueError("not an item id")
    return os.path.join(desktop_dir(), "nfua-webapp-%s.desktop" % iid)


def pinned(iid):
    return os.path.isfile(desktop_file(iid))


def pin(it):
    """A menu entry that opens the web app in an app window; returns the file."""
    if it.get("kind") != "web":
        raise ValueError("only web apps are pinned")
    u = _checked_url(it)
    b = app_browser()
    exec_ = "%s --app=%s" % (b, u) if b else "xdg-open %s" % u
    text = ("[Desktop Entry]\nType=Application\nName=%s\nComment=%s\nExec=%s\nIcon=web-browser\n"
            "Categories=%sNetwork;\nTerminal=false\nX-NFUA-WebApp=%s\n" %
            (it["title"].replace("\n", " "), it.get("about", "").replace("\n", " "), exec_,
             it.get("categories", ""), it["id"]))
    path = desktop_file(it["id"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(path + ".tmp", path)
    return path


def unpin(iid):
    try:
        os.unlink(desktop_file(iid))
        return True
    except OSError:
        return False
