"""What a page is made of. Pages are plain data + small get/set functions (pages/*.py);
app.py draws them. No Qt here, so the tests can check every page without a window.

An Item's `get` returns the TRUE current value read from the owning app's storage each time
the page is shown; it may raise store.Missing (the item is then shown as "not available").
`set` changes the real setting through the owning app's documented way and raises
SetError (with a message for the user) when that fails; it may return a line to show instead
of "Saved.".  Items without a safe way to change
carry `readonly="why"` and are drawn locked.
"""
import json


class SetError(Exception):
    pass


class Job:
    """Returned by a button's action: a command for the window to run without blocking."""

    def __init__(self, cmd, timeout=120, done=None):
        self.cmd, self.timeout, self.done = cmd, timeout, done


class Item:
    def __init__(self, kind, label="", desc="", get=None, set=None, options=None, stored="",
                 reload="", readonly=None, keywords="", action=None, key=None, minmax=None,
                 suffix="", button="", norm=None, screen=False, faded=False, slider=False, follows=(),
                 compact=False, shown_if=None, under=None, auto=None, tip="", placeholder="", swatches=None, fit=False):
        self.kind = kind            # header | note | toggle | choice | number | text | value | button | link | custom
        self.label = label
        self.desc = desc
        self.screen = screen        # read from the X display's driver (NV-CONTROL): absent without that display
        self.faded = faded          # label drawn greyed (e.g. an app that is not installed); the control stays usable
        self.get = get
        self.set = set
        self.options = options      # choice: [(value, text), ...]
        self.stored = stored        # where the setting lives (shown on the page)
        self.reload = reload        # how the owning app picks the change up (shown on the page)
        self.readonly = readonly    # None = writable; text = why it is locked / which hook is missing
        self.keywords = keywords
        self.action = action        # button / link: callable -> None | text | Job | ("page", id)
        self.key = key or label     # stable id for tests and search jumps
        self.minmax = minmax        # number: (min, max, step)
        self.suffix = suffix        # number: unit text
        self.button = button        # button caption
        self.norm = norm            # text: how the app will store what was typed (for "did it stick")
        self.slider = slider        # number: drawn as a slider with its value beside it
        self.follows = tuple(follows)   # keys of other items: after one of them changed, read this one again
        # the tidy row (Taskbar page, 2026-11-20): no "Stored in · Applied by" line and no "Saved." after a change;
        # where it is stored / how it applies (and `tip`) go into the label's tooltip
        self.compact = compact
        self.tip = tip
        self.shown_if = shown_if        # callable -> bool: the row shows only while it is true (checked again after
                                        # a change of a key in `follows`)
        self.under = under              # key of an expander item: the row shows only while that expander is open
        self.auto = auto                # number: the word stored for "Automatic" (a check box beside the spin box)
        self.placeholder = placeholder  # text: grey text of the empty box (empty = `None` is written)
        self.swatches = swatches        # choice: {value: [colours]} drawn as a small picture before the option text
        self.fit = fit                  # choice: widen dropdown to its contents (AdjustToContents)
        self.other_text = None          # choice: fn(value) -> the words for a value that is none of the options

    @property
    def writable(self):
        return self.kind in ("toggle", "choice", "number", "text") and self.set is not None and not self.readonly


def header(text, desc=""):
    return Item("header", text, desc)


def note(text, key=None, tone=None, **kw):
    """A line of text; tone "err" (red) or "warn" (amber) for a caution, else dim."""
    it = Item("note", text, key=key, **kw)
    it.tone = tone
    return it


def toggle(label, get, set=None, **kw):
    return Item("toggle", label, get=get, set=set, **kw)


def choice(label, options, get, set=None, **kw):
    return Item("choice", label, options=options, get=get, set=set, **kw)


def number(label, get, set=None, minmax=(0, 100, 1), **kw):
    return Item("number", label, get=get, set=set, minmax=minmax, **kw)


def text(label, get, set=None, **kw):
    """A line of text, written when Enter is pressed or the box is left."""
    return Item("text", label, get=get, set=set, **kw)


def value(label, get, **kw):
    """Shown only. `get` returns text (or a list of lines)."""
    return Item("value", label, get=get, **kw)


def expander(label, key, desc=""):
    """A collapsed section: the rows whose `under` is this key show only while it is open."""
    return Item("expander", label, desc, key=key)


def button(label, caption, action, **kw):
    return Item("button", label, action=action, button=caption, **kw)


class ListSpec:
    """What a list editor (listedit.ListEditor) edits. Values are JSON values: names, paths,
    [key, name] pairs, rule objects.

    get() -> the list in force;  set(list) writes the whole list through the owning app's setter
    (None = read-only, with `readonly` saying where it is edited instead).
    known() -> every value of a FIXED set, in its natural order: the editor then shows all of
    them with a tick (shown / hidden) and never offers Add / Remove.
    free=True: Add (typed text -> make(text) -> value, SetError to refuse) and Remove.
    order=True: the order matters (drag, Move up / Move down, Alt+Up / Alt+Down).
    label(value) -> the text of a row;  glyph(value) -> an old icon-font code point (drawn as its shared slot) or None;
    ident(value) -> what makes two values the same row (default: the value itself).
    defaults: the list "Restore defaults" writes (a list or a function), None = no such link."""

    def __init__(self, get, set=None, known=None, free=False, order=True, label=None, glyph=None, ident=None,
                 make=None, defaults=None, stored="", reload="", readonly="", add_hint="", empty="(none)", add=True,
                 limit=None, repeats=None):
        self.get, self.set, self.known, self.free, self.order = get, set, known, free, order
        self.label = label or (lambda v: str(v))
        self.glyph = glyph or (lambda v: None)
        self.ident = ident or (lambda v: json.dumps(v, sort_keys=True))
        self.make = make or (lambda text: text)
        self.defaults, self.stored, self.reload, self.readonly = defaults, stored, reload, readonly
        self.add_hint, self.empty = add_hint, empty
        self.add = add                  # free list: False = rows can be removed, none typed in
        self.limit = limit              # free list: the most entries the owner keeps (None = no limit)
        self.repeats = repeats or (lambda v: False)     # values that may stand in the list more than once (a separator line)

    def default_list(self):
        d = self.defaults() if callable(self.defaults) else self.defaults
        return None if d is None else list(d)


def list_item(label, spec, key, keywords="", desc=""):
    """A list with its editor (rows, tick or Add / Remove, reorder, Restore defaults)."""
    def factory(win):
        import listedit
        return listedit.ListEditor(win, label, spec, key, desc)
    it = custom(label, factory, key=key, keywords=keywords, desc=desc)
    it.spec = spec
    return it


def custom(label, factory, **kw):
    """A page part with its own widget: factory(window) -> QWidget (imported only when shown)."""
    return Item("custom", label, action=factory, **kw)


def link(label, action, **kw):
    return Item("link", label, action=action, **kw)


class Page:
    def __init__(self, id, title, icon, build, keywords="", aliases=(), shown=None, parent=None):
        self.shown = shown          # None, or a cheap callable: False = the page is left out here (no touchpad …)
        self.parent = parent        # a sub-page (no row of its own in the side bar; that page's row stays lit)
        self.id = id
        self.title = title
        self.icon = icon            # an old icon-font code point (the library's shared slot: slot_for_code)
        self.build = build          # callable -> [Item]
        self.keywords = keywords
        self.aliases = tuple(aliases)
        self.category = None


class Category:
    def __init__(self, id, title, desc, icon, pages):
        self.id, self.title, self.desc, self.icon, self.pages = id, title, desc, icon, pages
        for p in pages:
            p.category = self


class Registry:
    def __init__(self, categories):
        self.categories = categories
        self.pages = {}
        self.alias = {}
        for c in categories:
            for p in c.pages:
                self.pages[p.id] = p
                for a in (p.id,) + p.aliases:
                    self.alias[a.lower()] = p
            self.alias.setdefault(c.id.lower(), c.pages[0])

    def find(self, name):
        """Page for a deep-link name ('notifications', 'ms-settings:notifications', a category id)."""
        name = (name or "").strip().lower()
        if name.startswith("ms-settings:"):
            name = name[len("ms-settings:"):]
        return self.alias.get(name)

    def build_index(self):
        """Every page and item as (rank, page, item or None, shown text, lowercase words), built ONCE (the pages'
        build() can ask other programs: never per keystroke). Safe to call from a worker thread."""
        if getattr(self, "_index", None) is not None:
            return self._index
        out = []
        for c in self.categories:
            for p in c.pages:
                out.append((None, p, None, p.title, " ".join((p.title, p.keywords, c.title)).lower()))
                try:
                    items = p.build()
                except Exception:
                    items = []
                for it in items:
                    if it.kind in ("note", "expander") or not it.label or (it.kind == "custom" and not getattr(it, "spec", None)):
                        continue
                    out.append((2 if it.kind != "header" else 3, p, it, it.label,
                                " ".join((it.label, it.keywords, it.desc)).lower()))
        self._index = out
        return out

    def page_index(self):
        """Pages only (no build(): instant), for a search before the full index is ready."""
        return [(None, p, None, p.title, " ".join((p.title, p.keywords, c.title)).lower())
                for c in self.categories for p in c.pages]

    def search(self, text, limit=12, wait=True):
        """[(page, item or None, shown text)] for the search box: every word must match. wait=False: pages only
        until build_index() has run (the window builds it in the background)."""
        words = [w for w in text.lower().split() if w]
        if not words:
            return []
        index = getattr(self, "_index", None)
        if index is None:
            index = self.build_index() if wait else self.page_index()
        hits = []
        for rank, p, it, label, hay in index:
            if all(w in hay for w in words):
                if rank is None:
                    rank = 0 if p.title.lower().startswith(words[0]) else 1
                hits.append((rank, p, it, label))
        hits.sort(key=lambda h: h[0])
        seen, out = set(), []
        for _, p, it, text_ in hits:
            k = (p.id, text_)
            if k in seen:
                continue
            seen.add(k)
            out.append((p, it, text_))
            if len(out) >= limit:
                break
        return out
