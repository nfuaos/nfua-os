"""The file dialog's logic without Qt or D-Bus: what a portal request asks for, the type filters
(globs and MIME types), the "File name" box as the classic dialog reads it, and the answer.

Portal options (org.freedesktop.impl.portal.FileChooser, version 4) arrive here already turned
into plain Python values (str, bool, int, list, tuple, bytes); `portal.py` does that.
"""
import fnmatch
import os
import shlex
from urllib.parse import quote_from_bytes, unquote_to_bytes, urlparse

OPEN, SAVE, SAVE_FILES, FOLDER = "open", "save", "savefiles", "folder"


# ------------------------------------------------------------------ small helpers
def _strip_unsafe_chars(text):
    """Strip ASCII control chars (< 0x20, 0x7f) and Unicode bidi overrides."""
    return "".join(
        c for c in text
        if ord(c) >= 0x20 and ord(c) != 0x7f
        and not ("\u202a" <= c <= "\u202e")
        and not ("\u2066" <= c <= "\u2069")
    )


def sanitize_name(name):
    """Sanitize an untrusted portal-supplied file name (`current_name` / `current_file` basename).

    Strips any directory prefix (including backslashes), control chars, and Unicode bidi
    overrides, and rejects empty, `.`, `..`, or leading `~` so untrusted portal values never
    escape the chosen folder.
    """
    raw = _strip_unsafe_chars(path_of(name))
    if not raw:
        return ""
    base = os.path.basename(raw.replace("\\", "/"))
    if not base or base in (".", "..") or base.startswith("~"):
        return ""
    return base


def path_of(value):
    """A portal path option (bytes, NUL-terminated `ay`) or a str -> str, '' when missing."""
    if value is None:
        return ""
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value).split(b"\0", 1)[0]
        return os.fsdecode(value)
    if isinstance(value, (list, tuple)) and all(isinstance(x, int) for x in value):
        return path_of(bytes(value))
    return str(value).split("\0", 1)[0]


def mnemonic(label):
    """GTK's `_Open` (and `__` for a real underscore) -> Qt's `&Open` (`&&` for a real &)."""
    out, i = [], 0
    while i < len(label):
        c = label[i]
        if c == "_":
            if label[i + 1:i + 2] == "_":
                out.append("_")
                i += 2
                continue
            out.append("&")
        elif c == "&":
            out.append("&&")
        else:
            out.append(c)
        i += 1
    return "".join(out)


def plain_text(text):
    """A caller's text shown on a label, button or check box: an & in it is a real & (Qt's &&),
    never an access key."""
    return str(text).replace("&", "&&")


def access_key(label):
    """The access-key letter of a Qt label ('File &name:' -> 'n'); '' when it has none."""
    i = 0
    while i < len(label):
        if label[i] == "&":
            nxt = label[i + 1:i + 2]
            if nxt == "&":
                i += 2
                continue
            return nxt.lower()
        i += 1
    return ""


def drop_access_key(label):
    """'&New' -> 'New'; a real '&&' stays."""
    out, i = [], 0
    while i < len(label):
        if label[i] == "&":
            if label[i + 1:i + 2] == "&":
                out.append("&&")
                i += 2
                continue
            i += 1
            continue
        out.append(label[i])
        i += 1
    return "".join(out)


def uri(path):
    return "file://" + quote_from_bytes(os.fsencode(os.path.abspath(path)), safe=b"/")


def path_from_uri(text):
    u = urlparse(text)
    return os.fsdecode(unquote_to_bytes(u.path)) if u.scheme == "file" else None


# ------------------------------------------------------------------ MIME globs
_MIME = None
MIME_DIRS = None      # tests: a list of folders holding globs2 / subclasses


def _mime_db():
    """{mime: [glob, ...]}, {parent: {child, ...}} from the shared MIME database (user folder
    first, then the system ones). Read once."""
    global _MIME
    if _MIME is not None:
        return _MIME
    dirs = MIME_DIRS
    if dirs is None:
        data_home = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
        sys_dirs = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
        dirs = [os.path.join(d, "mime") for d in [data_home] + sys_dirs if d]
    globs, children = {}, {}
    for d in dirs:
        try:
            with open(os.path.join(d, "globs2"), encoding="utf-8") as f:
                for line in f:
                    if line.startswith("#"):
                        continue
                    parts = line.rstrip("\n").split(":")
                    if len(parts) >= 3 and parts[2]:
                        lst = globs.setdefault(parts[1], [])
                        if parts[2] not in lst:
                            lst.append(parts[2])
        except OSError:
            pass
        try:
            with open(os.path.join(d, "subclasses"), encoding="utf-8") as f:
                for line in f:
                    a = line.split()
                    if len(a) == 2:
                        children.setdefault(a[1], set()).add(a[0])
        except OSError:
            pass
    _MIME = (globs, children)
    return _MIME


def mime_globs(mime):
    """Globs of a MIME type, its sub-types (text/plain also takes text/x-python …) and of a
    `type/*` family, in a stable order."""
    globs, children = _mime_db()
    mime = mime.strip().lower()
    if mime in ("*", "*/*", "application/octet-stream"):
        return ["*"]
    if mime.endswith("/*"):
        family = mime[:-1]
        types = sorted(m for m in globs if m.startswith(family))
    else:
        types, todo, seen = [], [mime], set()
        while todo:
            m = todo.pop(0)
            if m in seen:
                continue
            seen.add(m)
            types.append(m)
            todo += sorted(children.get(m, ()))
    out = []
    for m in types:
        for g in globs.get(m, ()):
            if g not in out:
                out.append(g)
    return out


# ------------------------------------------------------------------ filters
class Filter:
    """One entry of the type drop-down: the portal's (name, [(kind, pattern)]) with kind 0 =
    glob, 1 = MIME type."""

    def __init__(self, name, rules, raw=None):
        self.name = str(name)
        self.rules = [(int(k), str(p)) for k, p in rules]
        self.raw = raw if raw is not None else (self.name, list(self.rules))
        self.globs = []
        for kind, pattern in self.rules:
            for g in ([pattern] if kind == 0 else mime_globs(pattern)):
                if g not in self.globs:
                    self.globs.append(g)

    def label(self):
        """'Text files (*.txt)' as the classic dialog shows it; a name that already shows its patterns
        stays as it is."""
        if "(" in self.name or not self.globs:
            return self.name
        shown = self.globs[:6]
        more = ";..." if len(self.globs) > 6 else ""
        return "%s (%s%s)" % (self.name, ";".join(shown), more)

    def matches(self, name):
        low = name.lower()
        return any(g == "*" or fnmatch.fnmatchcase(low, g.lower()) for g in self.globs)

    def default_ext(self):
        """'.txt' when the first glob is a plain `*.ext`, else ''."""
        for g in self.globs:
            if g.startswith("*.") and not any(c in g[2:] for c in "*?[]/\\\0"):
                return g[1:]
            break
        return ""

    def has_ext(self, name):
        """The name ends with one of this filter's `*.ext` globs."""
        low = name.lower()
        return any(
            g.startswith("*.") and not any(c in g[2:] for c in "/\\\0") and low.endswith(g[1:].lower())
            for g in self.globs
        )


def make_filters(option):
    """The portal `filters` option -> [Filter]; an empty or broken option gives []."""
    out = []
    for item in option or ():
        try:
            name, rules = item[0], item[1]
            out.append(Filter(name, rules, raw=(str(name), [(int(k), str(p)) for k, p in rules])))
        except (TypeError, ValueError, IndexError):
            continue
    return out


def find_filter(filters, current):
    """Index of `current_filter` among `filters` (same name and rules, else same name), or -1.
    The portal says current_filter may also be a filter that is not in the list."""
    if not current:
        return -1
    try:
        name, rules = str(current[0]), [(int(k), str(p)) for k, p in current[1]]
    except (TypeError, ValueError, IndexError):
        return -1
    for i, f in enumerate(filters):
        if f.name == name and f.rules == rules:
            return i
    for i, f in enumerate(filters):
        if f.name == name:
            return i
    return -1


# ------------------------------------------------------------------ choices
class Choice:
    """One portal choice: (id, label, [(value id, value label)], initial). No values = a check
    box whose value is "true" / "false"."""

    def __init__(self, item):
        self.id, self.label = str(item[0]), str(item[1])
        self.values = [(str(a), str(b)) for a, b in (item[2] or ())]
        initial = str(item[3]) if len(item) > 3 else ""
        if self.values:
            ids = [a for a, _ in self.values]
            self.value = initial if initial in ids else ids[0]
        else:
            self.value = "true" if initial == "true" else "false"

    @property
    def is_check(self):
        return not self.values


def make_choices(option):
    out = []
    for item in option or ():
        try:
            out.append(Choice(item))
        except (TypeError, ValueError, IndexError):
            continue
    return out


# ------------------------------------------------------------------ the request
class Request:
    """What one portal call asks for, decoded once."""

    def __init__(self, kind, title="", options=None, app_id="", parent=""):
        o = dict(options or {})
        self.app_id, self.parent = str(app_id or ""), str(parent or "")
        self.multiple = bool(o.get("multiple", False)) and kind == "open"
        self.directory = bool(o.get("directory", False))
        self.mode = FOLDER if (kind == "open" and self.directory) else \
            SAVE_FILES if kind == "savefiles" else SAVE if kind == "save" else OPEN
        self.title = str(title or "") or {OPEN: "Open", SAVE: "Save As", FOLDER: "Select Folder",
                                          SAVE_FILES: "Select Folder"}[self.mode]
        self.modal = bool(o.get("modal", True))
        self.filters = make_filters(o.get("filters")) if self.mode in (OPEN, SAVE) else []
        cur = o.get("current_filter")
        i = find_filter(self.filters, cur)
        if i < 0 and cur and self.mode in (OPEN, SAVE):
            extra = make_filters([cur])
            if extra:                       # a filter that is not in the list: shown first
                self.filters.insert(0, extra[0])
                i = 0
        self.filter_index = max(i, 0) if self.filters else -1
        self.choices = make_choices(o.get("choices"))
        self.current_name = sanitize_name(o.get("current_name"))
        self.current_folder = path_of(o.get("current_folder"))
        self.current_file = path_of(o.get("current_file"))
        if self.current_file and self.mode == SAVE:
            self.current_folder = self.current_folder or os.path.dirname(self.current_file)
            self.current_name = self.current_name or sanitize_name(self.current_file)
        self.writable = bool(o.get("writable", False))
        self.files = [sanitize_name(f) or "untitled" for f in (o.get("files") or ())] if self.mode == SAVE_FILES else []
        label = str(o.get("accept_label") or "")
        self.accept_label = mnemonic(label) if label else {
            OPEN: "&Open", SAVE: "&Save", FOLDER: "Select Folder",
            SAVE_FILES: "&Save"}[self.mode]

    @property
    def current_filter(self):
        return self.filters[self.filter_index] if 0 <= self.filter_index < len(self.filters) else None


def answer(paths, req, filter_index=None):
    """The portal's results dict (plain values; portal.py gives them D-Bus types)."""
    res = {"uris": [uri(p) for p in paths]}
    if req.choices:
        res["choices"] = [(c.id, c.value) for c in req.choices]
    i = req.filter_index if filter_index is None else filter_index
    if req.filters and 0 <= i < len(req.filters):
        res["current_filter"] = req.filters[i].raw
    return res


# ------------------------------------------------------------------ the File name box
def format_names(names):
    """Quote multiple file names for the File name box so split_names() recovers them."""
    return " ".join('"%s"' % n.replace("\\", "\\\\").replace('"', '\\"') for n in names)


def split_names(text):
    """`"a.txt" "b.txt"` -> ['a.txt', 'b.txt']; a name without quotes -> [it]. The classic dialog's
    multi-select box writes names in double quotes, separated by spaces."""
    t = text.strip()
    if t.startswith('"') and t.count('"') >= 2:
        try:
            names = shlex.split(t, posix=True)
        except ValueError:
            names = [p for p in t.split('"') if p.strip()]
        return [n for n in names if n]
    return [t] if t else []


def is_pattern(text):
    return any(c in text for c in "*?") and "/" not in text


def resolve(text, folder, allow_path=True):
    """A typed name or path -> an absolute path (`~`, `..`, and file:// URLs only when allow_path=True)."""
    t = text.strip()
    if not allow_path:
        base = sanitize_name(t)
        return os.path.normpath(os.path.join(folder or "/", base))
    if t.startswith("file://"):
        t = path_from_uri(t) or t
    t = os.path.expanduser(t)
    return os.path.normpath(t if os.path.isabs(t) else os.path.join(folder or "/", t))


def with_ext(name, flt):
    """Save: the type's extension is added when the name has none of the type's own
    extensions and no extension at all (classic: "report" -> "report.txt"; "a.b" stays)."""
    if flt is None or not name or name.endswith("/"):
        return name
    ext = flt.default_ext()
    if not ext or flt.has_ext(name):
        return name
    base = os.path.basename(name)
    if "." in base.lstrip("."):
        return name
    return name + ext


def change_ext(name, old, new):
    """Save as type changed: 'notes.txt' with Text -> Markdown gives 'notes.md' (only when the
    name carries the old type's extension)."""
    if not name or old is None or new is None:
        return name
    old_ext, new_ext = old.default_ext(), new.default_ext()
    if not new_ext:
        return name
    if old_ext and name.lower().endswith(old_ext.lower()):
        return name[:-len(old_ext)] + new_ext
    if "." not in os.path.basename(name).lstrip("."):
        return name + new_ext
    return name


def interpret(text, folder, mode, flt=None, multiple=False, allow_path=True):
    """What the File name / Folder box asks for when Open / Save / Select Folder is pressed.

    Returns one of
      ("none",)                      nothing typed (use the selection)
      ("filter", [patterns])         `*.py` or `*.py;*.txt`: show only those
      ("navigate", folder)           a folder: go there
      ("accept", [paths])            done
      ("replace", path)              Save: exists, ask "Do you want to replace it?"
      ("error", title, text)         the classic message, nothing else happens
    """
    t = text.strip()
    if not t:
        return ("none",)
    if mode in (OPEN, SAVE) and is_pattern(t) and not t.startswith('"'):
        return ("filter", [p.strip() for p in t.split(";") if p.strip()])
    if mode == OPEN and multiple:
        names = split_names(t)
    elif t.startswith('"') and t.endswith('"') and t.count('"') >= 2:
        parsed = split_names(t)
        names = parsed if len(parsed) == 1 else [t[1:-1]]
    else:
        names = [t]
    if not names:
        return ("none",)
    if len(names) > 1:
        paths = [resolve(n, folder, allow_path=allow_path) for n in names]
        missing = [p for p in paths if not os.path.isfile(p)]
        if missing:
            return ("error", None, "%s\nFile not found.\nCheck the file name and try again." % os.path.basename(missing[0]))
        return ("accept", paths)
    if not allow_path and not sanitize_name(names[0]):
        return ("none",)
    p = resolve(names[0], folder, allow_path=allow_path)
    if mode == FOLDER or mode == SAVE_FILES:
        if os.path.isdir(p):
            return ("accept", [p])
        return ("error", None, "%s\nPath does not exist.\nCheck the path and try again." % p)
    if os.path.isdir(p):
        return ("navigate", p)
    parent = os.path.dirname(p)
    if not os.path.isdir(parent):
        return ("error", None, "%s\nPath does not exist.\nCheck the path and try again." % parent)
    if mode == OPEN:
        if os.path.isfile(p) or os.path.exists(p):
            return ("accept", [p])
        return ("error", None, "%s\nFile not found.\nCheck the file name and try again." % names[0])
    # SAVE
    p = resolve(with_ext(names[0], flt), folder, allow_path=allow_path)
    if os.path.isdir(p):
        return ("navigate", p)
    parent = os.path.dirname(p)
    if not os.path.isdir(parent):
        return ("error", None, "%s\nPath does not exist.\nCheck the path and try again." % parent)
    if not os.access(parent, os.W_OK | os.X_OK):
        return ("error", None, "%s\nYou can't save here. Please choose another location." % parent)
    if os.path.lexists(p):
        return ("replace", p)
    return ("accept", [p])


def replace_text(path):
    return "%s already exists.\nDo you want to replace it?" % os.path.basename(path)


def _dedup_name(base, seen):
    if base not in seen:
        seen.add(base)
        return base
    stem, ext = os.path.splitext(base)
    n = 2
    while True:
        cand = "%s (%d)%s" % (stem, n, ext)
        if cand not in seen:
            seen.add(cand)
            return cand
        n += 1


def save_files_targets(folder, names):
    """SaveFiles: the paths in `folder` for the app's names, and which of them exist."""
    seen = set()
    paths = []
    for n in names:
        base = _dedup_name(sanitize_name(n) or "untitled", seen)
        paths.append(os.path.join(folder, base))
    return paths, [p for p in paths if os.path.lexists(p)]
