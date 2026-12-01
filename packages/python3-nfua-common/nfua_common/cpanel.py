"""The Control Panel tree and the address bar's logic, without a toolkit (0.2.3).

Every Control Panel app shows the same path for its page because the tree is ONE table:
`nfua_common/data/cpanel.json` (root "Control Panel" -> categories -> pages, each with the target
that opens it). The Qt bar is `nfua_common.qt.cpanel.NavBar`; this module is what it (and a GTK
or C++ app) needs underneath:

    from nfua_common import cpanel
    cpanel.path("fonts")              # [Place home, Place appearance, Place fonts]
    cpanel.children("appearance")     # the pages of a category (sorted by title)
    cpanel.find("Control Panel\\\\Programs\\\\Installed Programs")   # -> Place programs
    cpanel.argv("fonts")              # the command that opens a place now (apps.run_args), or None
    cpanel.open_place("fonts")        # start it with the session's environment (restart.launch)
    h = cpanel.History(); h.visit(cpanel.Location("fonts")); h.back() ...

Place ids: "home" (Control Panel), "all" (All Control Panel Items), "cat:<id>" for a category,
the page id for a page. A Location is a place plus the app's own deeper levels (`extra`: a tuple
of (title, key) pairs below the page, e.g. Installed Programs > Installed Updates).

A target (data file) is one of
    {"app": NEW-NAME, "args": [...]}          apps.run_args(NEW-NAME, *args)
    {"settings": PAGE}                        the Settings app's page:  nfua-settings --page PAGE
    {"control": WHERE}                        the Control Panel window: nfua-settings --control WHERE
    {"script": [FOLDER, FILE, ARG...]}        python3 apps.folder(FOLDER)/FILE ARG...
    {"first": [TARGET, ...]}                  the first of them that works here
Text typed into the address bar (`find`): a path with \\, /, > or › between the parts ("Control
Panel" in front may be left out), or one part alone: a page or category title, a page id, an
alias. `command(text)`: anything else whose first word is a program on PATH (or an app's new
name) is run as a command.
"""
import json
import os
import shlex
import shutil
import sys

from nfua_common import apps

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "cpanel.json")
SEPARATORS = ("\\", "/", "›", ">", "▸")
_tree = None


class Place:
    """One node of the tree: id, title, kind ("root" | "all" | "category" | "page"), parent id,
    target, aliases, category (pages)."""
    __slots__ = ("id", "title", "kind", "parent", "target", "aliases", "category")

    def __init__(self, pid, title, kind, parent, target, aliases=(), category=None):
        self.id, self.title, self.kind, self.parent = pid, title, kind, parent
        self.target, self.aliases, self.category = target, tuple(aliases), category

    def __repr__(self):
        return "Place(%r)" % self.id

    def __eq__(self, other):
        return isinstance(other, Place) and other.id == self.id

    def __hash__(self):
        return hash(self.id)


class Location:
    """A place plus the app's own levels below it: extra = ((title, key), ...)."""
    __slots__ = ("place", "extra")

    def __init__(self, place, extra=()):
        self.place = place.id if isinstance(place, Place) else place
        self.extra = tuple((str(t), k) for t, k in extra)

    @property
    def keys(self):
        return tuple(k for _t, k in self.extra)

    def title(self):
        return self.extra[-1][0] if self.extra else get(self.place).title

    def __eq__(self, other):
        return isinstance(other, Location) and (other.place, other.extra) == (self.place, self.extra)

    def __hash__(self):
        return hash((self.place, self.extra))

    def __repr__(self):
        return "Location(%r, %r)" % (self.place, self.extra)


def load(path=None):
    """{id: Place} from the data file (cached for the default file)."""
    global _tree
    if path is None and _tree is not None:
        return _tree
    with open(path or DATA, encoding="utf-8") as f:
        d = json.load(f)
    r, a = d["root"], d["all"]
    tree = {r["id"]: Place(r["id"], r["title"], "root", None, r["target"], r.get("aliases", ())),
            a["id"]: Place(a["id"], a["title"], "all", r["id"], a["target"], a.get("aliases", ()))}
    for c in d["categories"]:
        cid = "cat:" + c["id"]
        tree[cid] = Place(cid, c["title"], "category", r["id"], c["target"], c.get("aliases", ()))
    for p in d["pages"]:
        cat = "cat:" + p["category"]
        if cat not in tree or p["id"] in tree:
            raise ValueError("cpanel: page %r: unknown category or id twice" % p["id"])
        tree[p["id"]] = Place(p["id"], p["title"], "page", cat, p["target"], p.get("aliases", ()), p["category"])
    if path is None:
        _tree = tree
    return tree


def get(pid):
    """The Place of PID (KeyError for an unknown id)."""
    try:
        return load()[pid]
    except KeyError:
        raise KeyError("cpanel: no place %r" % (pid,)) from None


def root():
    return get("home")


def categories():
    return [p for p in load().values() if p.kind == "category"]


def available(place, environ=None):
    """True when what opens PLACE (a Place or an id) is installed here (0.2.13): a page whose app,
    settings page or script is missing is False; categories and the root are always True."""
    p = get(place) if isinstance(place, str) else place
    if p.kind != "page":
        return True
    return argv(p.target, environ) is not None


def pages(category=None, only_available=False, environ=None):
    """Every page (or those of CATEGORY: "system" or "cat:system"), sorted by title.
    ONLY_AVAILABLE (0.2.13): leave out pages whose app is not installed here (`available()`)."""
    cat = None if category is None else (category if category.startswith("cat:") else "cat:" + category)
    out = sorted((p for p in load().values() if p.kind == "page" and (cat is None or p.parent == cat)),
                 key=lambda p: p.title.lower())
    return [p for p in out if available(p, environ)] if only_available else out


def children(pid, only_available=False, environ=None):
    """What the drop-down after a crumb lists: Control Panel -> All items + categories, a category
    -> its pages, All items -> every page, a page -> nothing. ONLY_AVAILABLE: see pages()."""
    p = get(pid)
    if p.kind == "root":
        return [get("all")] + categories()
    if p.kind == "category":
        return pages(pid, only_available, environ)
    if p.kind == "all":
        return pages(None, only_available, environ)
    return []


def path(pid):
    """[root, ..., the place] (a page: Control Panel > its category > the page)."""
    out = []
    p = get(pid)
    while p is not None:
        out.insert(0, p)
        p = get(p.parent) if p.parent else None
    return out


def path_text(location, sep="\\"):
    """The path as one line ("Control Panel\\Appearance and Personalization\\Fonts\\…")."""
    loc = location if isinstance(location, Location) else Location(location)
    return sep.join([p.title for p in path(loc.place)] + [t for t, _k in loc.extra])


def up(location):
    """The Location one level up, or None at Control Panel."""
    loc = location if isinstance(location, Location) else Location(location)
    if loc.extra:
        return Location(loc.place, loc.extra[:-1])
    parent = get(loc.place).parent
    return Location(parent) if parent else None


def _norm(text):
    return " ".join(text.replace(" ", " ").split()).strip().lower()


def find(text):
    """The Place TEXT names (see the module text), or None."""
    t = text.strip().strip('"')
    if not t:
        return None
    parts = [t]
    for s in SEPARATORS:
        parts = [x for p in parts for x in p.split(s)]
    parts = [_norm(p) for p in parts if _norm(p)]
    if not parts:
        return None
    names = {}
    for p in load().values():
        for n in (p.title, p.id, *p.aliases):
            names.setdefault(_norm(n), p)
    if len(parts) == 1:
        return names.get(parts[0])
    # a path: every part must follow its parent
    if parts[0] == _norm(root().title) or parts[0] == "control":
        parts = parts[1:]
    node = root()
    for part in parts:
        nxt = next((c for c in children(node.id) if part in (_norm(c.title), c.id, *(_norm(a) for a in c.aliases))), None)
        if nxt is None and node.kind == "root":          # a page named right under Control Panel
            cand = names.get(part)
            nxt = cand if cand is not None and cand.kind == "page" else None
        if nxt is None:
            return None
        node = nxt
    return node


def command(text, environ=None):
    """argv for TEXT run as a command (its first word on PATH, or an app's new name installed),
    or None."""
    try:
        argv = shlex.split(text)
    except ValueError:
        return None
    if not argv:
        return None
    env = os.environ if environ is None else environ
    if os.sep in argv[0]:
        return argv if os.path.isfile(argv[0]) and os.access(argv[0], os.X_OK) else None
    hit = apps.command(argv[0], env) or shutil.which(argv[0], path=env.get("PATH"))
    return [hit] + argv[1:] if hit else None


def argv(target, environ=None):
    """The command that opens TARGET (a target dict, a Place or a place id) now, or None."""
    if isinstance(target, str):
        target = get(target).target
    elif isinstance(target, Place):
        target = target.target
    if "first" in target:
        for t in target["first"]:
            a = argv(t, environ)
            if a:
                return a
        return None
    if "app" in target:
        return apps.run_args(target["app"], *target.get("args", ()), environ=environ)
    if "settings" in target:
        return apps.run_args("nfua-settings", "--page", target["settings"], environ=environ)
    if "control" in target:
        return apps.run_args("nfua-settings", "--control", target["control"], environ=environ)
    if "script" in target:
        folder, script, *rest = target["script"]
        base = apps.folder(folder)
        f = os.path.join(base, script) if base else None
        return [sys.executable or "/usr/bin/python3", f, *rest] if f and os.path.isfile(f) else None
    raise ValueError("cpanel: unknown target %r" % (target,))


def open_place(target, launch=None):
    """Start what opens TARGET with the session's environment (`restart.launch`; `launch` = your
    own callable taking the argv). Returns the argv started, or None when nothing is installed."""
    a = argv(target)
    if a is None:
        return None
    if launch is None:
        from nfua_common import restart
        launch = restart.launch
    launch(a)
    return a


class History:
    """Back / forward / recent of one window. `visit` adds a location (dropping the forward part,
    as a browser does); `back` / `forward` move and return the new current one (None at an end);
    `recent()` = the entries newest first, each once, for the drop-down next to Forward."""

    def __init__(self, limit=50):
        self.items, self.index, self.limit = [], -1, limit

    @property
    def current(self):
        return self.items[self.index] if self.index >= 0 else None

    def visit(self, loc):
        if self.current == loc:
            return loc
        del self.items[self.index + 1:]
        self.items.append(loc)
        if len(self.items) > self.limit:
            del self.items[0]
        self.index = len(self.items) - 1
        return loc

    def can_back(self):
        return self.index > 0

    def can_forward(self):
        return self.index < len(self.items) - 1

    def back(self):
        if not self.can_back():
            return None
        self.index -= 1
        return self.current

    def forward(self):
        if not self.can_forward():
            return None
        self.index += 1
        return self.current

    def jump(self, i):
        """Go to entry I of `items` (the recent list knows it)."""
        if not 0 <= i < len(self.items):
            return None
        self.index = i
        return self.current

    def recent(self, limit=10):
        """[(index into items, Location)] newest first, each location once."""
        out, seen = [], set()
        for i in range(len(self.items) - 1, -1, -1):
            if self.items[i] not in seen:
                seen.add(self.items[i])
                out.append((i, self.items[i]))
        return out[:limit]
