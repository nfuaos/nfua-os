"""The registry the editor shows (no Qt): regedit's hive tree over the real settings stores,
every change through one path that checks guards, writes the undo journal first and then
applies. Paths are tuples of key names starting with the hive name:

    ("HKEY_CURRENT_USER", "Software", "Xfce", "xfwm4", "general")

Export / Import text (`.reg`-like, one value per line, round-trips exactly):

    NFUA Registry Editor Version 1.0

    [HKEY_CURRENT_USER\\Software\\Xfce\\xfwm4\\general]
    "workspace_count"=i:4
    "title_font"=s:'Sans Bold 9'
    "button_layout"=s:'O|HMC'
    "old_value"=-                       (Import: delete this value)
    [-HKEY_CURRENT_USER\\Software\\Xfce\\scratch]   (Import: delete this key)

A value is "NAME"=TYPE:TEXT: NAME a JSON string, TYPE the GVariant type string (s, i, u, b, d,
x, t, av, as, ...) or json, TEXT the GVariant / JSON text of the value. Lines starting with ";"
are comments. Import also takes the header of the editor's old name (OLD_HEADERS)."""

import datetime
import json
import os
import time

import guards
import stores
import wire
from nfua_common import automation, legacy
from stores import StoreError
from values import Val, Bad

HKCU, HKLM = "HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE"
HIVES = (HKCU, HKLM)
COMPUTER = "Computer"
ABBREV = {"HKCU": HKCU, "HKLM": HKLM}
HEADER = "NFUA Registry Editor Version 1.0"
SHELL_KEY = "NFUA"                                          # HKCU\Software\NFUA = the shell apps' options


def _old_headers():
    out = []
    for old in wire.old_names():
        if old.endswith("regedit") and len(old) > len("regedit"):
            out.append("%s Registry Editor Version 1.0" % old[:-len("regedit")].capitalize())
    return tuple(out)


OLD_HEADERS = _old_headers()
OLD_SHELL_KEYS = tuple(o.lower() for o in legacy.old("name", "nfua-shell"))


class Refused(Exception):
    """A change the editor will not make (guarded, read-only); .rule may hold the guard."""

    def __init__(self, text, rule=None):
        super().__init__(text)
        self.rule = rule


class NeedsConfirm(Refused):
    """A red-guarded change the caller did not confirm (force_red): show the red warning first."""


def data_home():
    return os.environ.get("XDG_DATA_HOME") or os.path.join(stores.home(), ".local", "share")


def journal_path():
    """~/.local/share/nfua/regedit/changes.jsonl ($NFUA_REGEDIT_JOURNAL overrides). The old folder
    (~/.local/share/<old name>) is copied there once at the start (wire.migrate)."""
    from nfua_common import paths
    return wire.env("JOURNAL") or paths.data_dir(wire.FILES, "changes.jsonl")


def path_text(path):
    return "\\".join(path)


def parse_path(text):
    """'Computer\\HKCU\\Software/Xfce' -> ('HKEY_CURRENT_USER', 'Software', 'Xfce'). Separators \\ or /,
    hive abbreviations, an optional leading Computer\\, surrounding quotes and blanks are accepted."""
    t = text.strip().strip('"').strip()
    parts = [p for p in t.replace("/", "\\").split("\\") if p != ""]
    if parts and parts[0].lower() == COMPUTER.lower():
        parts = parts[1:]
    if parts:
        up = parts[0].upper()
        parts[0] = ABBREV.get(up, up if up in HIVES else parts[0])
    if len(parts) >= 3 and parts[0] == HKCU and parts[2].lower() in OLD_SHELL_KEYS:
        parts[2] = SHELL_KEY                    # a path saved before the rename
    return tuple(parts)


def session_guard():
    """Why everything is read-only in this process, or None. An AI coding-agent session never edits
    real values: when started from one (any marker variable in THIS process's own environment,
    nfua_common.automation) on the real session bus, the editor only reads. A private test bus is
    fine. Only the own environment counts, never a parent's: the user's own window stays writable."""
    if wire.env("READONLY"):
        return "Started read-only (NFUA_REGEDIT_READONLY)."
    if not automation.in_environ():
        return None
    addr = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
    real = "/run/user/%d/bus" % os.getuid()
    if not addr or real in addr:
        return ("Started from an %s on the real desktop: read-only. An automation session "
                "never edits real settings; changes are the user's own." % automation.label())
    return None


class Registry:
    def __init__(self):
        self.xfconf = stores.XfconfStore()
        self.xfdefaults = stores.XfconfDefaults()
        self.dconf = stores.DconfStore()
        self.dconf_sys = stores.DconfSystem()
        self.apps = stores.AppsStore()
        self.mounts = {
            (HKCU, "Software", "Xfce"): self.xfconf,
            (HKCU, "Software", "dconf"): self.dconf,
            (HKCU, "Software", SHELL_KEY): self.apps,
            (HKLM, "SOFTWARE", "Xfce"): self.xfdefaults,
            (HKLM, "SOFTWARE", "dconf"): self.dconf_sys,
        }
        self.fixed = {(): list(HIVES), (HKCU,): ["Software"], (HKCU, "Software"): sorted(["dconf", SHELL_KEY, "Xfce"], key=str.lower),
                      (HKLM,): ["SOFTWARE"], (HKLM, "SOFTWARE"): ["dconf", "Xfce"]}
        self.pending = set()            # keys made with New Key that hold no value yet
        self.readonly = session_guard()

    # ------------------------------------------------------------ reading
    def resolve(self, path):
        path = tuple(path)
        for mount, store in self.mounts.items():
            if path[:len(mount)] == mount:
                return store, path[len(mount):]
        return None, None

    def refresh(self):
        for s in self.mounts.values():
            s.refresh()

    def keys(self, path):
        path = tuple(path)
        if path in self.fixed:
            return list(self.fixed[path])
        store, sub = self.resolve(path)
        names = list(store.keys(sub)) if store else []
        for p in self.pending:
            if len(p) == len(path) + 1 and p[:len(path)] == path and p[-1] not in names:
                names.append(p[-1])
        return sorted(names, key=str.lower)

    def has_children(self, path):
        return bool(self.keys(path))

    def values(self, path):
        store, sub = self.resolve(path)
        return store.values(sub) if store else {}

    def get(self, path, name):
        return self.values(path).get(name)

    def exists(self, path):
        path = tuple(path)
        if path in self.fixed or path in self.pending:
            return True
        store, sub = self.resolve(path)
        return bool(store) and store.has_key(sub)

    def find_path(self, path):
        """The existing key for a typed path: exact names first, then ignoring case (as regedit).
        Returns (path, None) or (longest existing prefix, first missing name)."""
        out = ()
        for name in path:
            if self.exists(out + (name,)):
                out += (name,)
                continue
            low = [k for k in self.keys(out) if k.lower() == name.lower()]
            if low:
                out += (low[0],)
                continue
            return out, name
        return out, None

    def note(self, path):
        store, _sub = self.resolve(path)
        return store.note if store else ""

    def store_error(self, path):
        store, _sub = self.resolve(path)
        return store.error if store else None

    # ------------------------------------------------------------ may we change it
    def readonly_reason(self, path):
        """None when values in this key may be changed, else the sentence why not."""
        if self.readonly:
            return self.readonly
        path = tuple(path)
        store, sub = self.resolve(path)
        if store is None:
            if path[:1] == (HKLM,):
                return self.xfdefaults.why_readonly
            return "This key is part of the registry's own layout; open one of the keys below it."
        if not store.writable:
            return store.why_readonly
        if store is self.apps and len(sub) != 1:
            return "Open one app's key to change its options."
        if store is self.dconf and not stores.dconf_writer_ok():
            return "dconf-service is not installed: dconf is read-only here."
        return None

    def canonical(self, path, name=None):
        store, sub = self.resolve(path)
        return store.canonical(sub, name) if store else "registry:" + "/".join(path)

    def guard_value(self, path, name):
        return guards.rule_for(self.canonical(path, name))

    def subtree_values(self, path):
        """[(key path, name, Val)] of every value in the key and below it."""
        path = tuple(path)
        out = [(path, n, v) for n, v in sorted(self.values(path).items())]
        for k in self.keys(path):
            out += self.subtree_values(path + (k,))
        return out

    def guard_key(self, path):
        vals = [self.canonical(p, n) for p, n, _v in self.subtree_values(path)]
        return guards.rule_for_key(self.canonical(path), vals)

    # ------------------------------------------------------------ the one way to change things
    def check(self, ops, force_warn=False):
        """Refused for read-only places (and a refuse rule, none today); returns the guard rules
        that apply, most severe first (the caller shows the red warning / asks "Are you sure?")."""
        warns = []
        for path, name, _val in ops:
            why = self.readonly_reason(path)
            if why:
                raise Refused(why)
            r = self.guard_value(path, name)
            if r is not None and r.level == guards.REFUSE:
                raise Refused(r.text(), r)
            if r is not None and r not in warns:
                warns.append(r)
        warns.sort(key=lambda r: -guards.RANK[r.level])
        return warns

    def apply(self, ops, what, force_warn=True, force_red=False):
        """ops: [(key path, name, Val or None)], None = delete. Writes the journal entry first
        (old and new value of each), then applies them step by step, recording progress. If any
        step fails, already-applied ops are rolled back in reverse order and the journal records
        whether the entry failed cleanly, rolled back, or stayed partial. Raises Refused /
        StoreError (or the unexpected error). A red guard (critical / danger) needs force_red; a
        yellow one needs force_warn (the default, as before)."""
        ops = [(tuple(p), n, v) for p, n, v in ops]
        warns = self.check(ops)
        red = [r for r in warns if guards.is_red(r)]
        if red and not force_red:
            raise NeedsConfirm(red[0].text(), red[0])
        yellow = [r for r in warns if not guards.is_red(r)]
        if yellow and not force_warn:
            raise Refused(yellow[0].text(), yellow[0])
        rows, seen, old_vals = [], {}, []
        for path, name, val in ops:
            key = (path, name)
            old = seen[key] if key in seen else self.get(path, name)
            old_vals.append(old)
            rows.append({"path": path_text(path), "name": name, "store": self.canonical(path, name),
                         "old": old.to_text() if old is not None else None,
                         "new": val.to_text() if val is not None else None})
            seen[key] = val
        entry = journal_add(what, rows)
        steps = []
        for idx, (path, name, val) in enumerate(ops):
            store, sub = self.resolve(path)
            item = (idx, sub, name, old_vals[idx], val)
            if getattr(store, "atomic_many", False) and steps and steps[-1][0] is store:
                steps[-1][1].append(item)
            else:
                steps.append((store, [item]))
        applied_steps = []
        applied_indices = []
        try:
            for store, items in steps:
                store.set_many([(sub, name, val) for _idx, sub, name, _old, val in items])
                applied_steps.append((store, items))
                applied_indices.extend(it[0] for it in items)
                if len(steps) > 1:
                    journal_progress(entry["id"], applied_indices)
        except Exception as e:
            remaining = list(applied_indices)
            rb_errors = []
            for store, items in reversed(applied_steps):
                if getattr(store, "atomic_many", False) and len(items) > 1:
                    try:
                        store.set_many([(sub, name, old) for _idx, sub, name, old, _val in reversed(items)])
                        for idx, *_rest in items:
                            if idx in remaining:
                                remaining.remove(idx)
                        continue
                    except Exception:
                        pass
                for idx, sub, name, old, _val in reversed(items):
                    try:
                        store.set_many([(sub, name, old)])
                        if idx in remaining:
                            remaining.remove(idx)
                    except Exception as rbe:
                        rb_errors.append("%s: %s" % (rows[idx]["name"], rbe))
            if not applied_indices:
                journal_mark(entry["id"], False, str(e), state="failed", applied=[])
            elif not remaining:
                journal_mark(entry["id"], False, str(e), state="rolled_back", applied=[])
            else:
                err = "%s (rollback failed: %s)" % (e, "; ".join(rb_errors))
                journal_mark(entry["id"], False, err, state="partial", applied=remaining)
            self.refresh()
            raise
        all_idx = list(range(len(rows)))
        journal_mark(entry["id"], True, state="done", applied=all_idx)
        entry["done"] = True
        entry["state"] = "done"
        entry["applied"] = all_idx
        for path, name, val in ops:
            if val is not None:
                for p in list(self.pending):
                    if path[:len(p)] == p:
                        self.pending.discard(p)
        return entry

    # ------------------------------------------------------------ edits
    def set_value(self, path, name, val, what="Modify", force_warn=True, force_red=False):
        return self.apply([(path, name, val)], what, force_warn, force_red)

    def check_name(self, path, name):
        store, _sub = self.resolve(path)
        why = store.check_name(name) if store else None
        if why:
            raise Refused(why)

    def next_value_name(self, path):
        """The name Edit > New > ... Value gives: 'New Value #1', '#2'... (New_Value_1 in xfconf)."""
        have = self.values(path)
        store, _sub = self.resolve(path)
        pattern = store.new_value_name if store else "New Value #%d"
        n = 1
        while pattern % n in have:
            n += 1
        return pattern % n

    def new_value(self, path, name_hint, val, force_red=False):
        """Edit > New > ... Value (named by next_value_name)."""
        name = self.next_value_name(path)
        self.apply([(path, name, val)], "New value", force_red=force_red)
        return name

    def delete_value(self, path, name, force_red=False):
        return self.apply([(path, name, None)], "Delete value", force_red=force_red)

    def rename_value(self, path, old, new, force_red=False):
        if old == new:
            return None
        if not new:
            raise Refused("The Registry Editor cannot rename %s. Specify a value name that is not empty." % old)
        self.check_name(path, new)
        if new in self.values(path):
            raise Refused("The Registry Editor cannot rename %s. The specified value name already exists. "
                          "Type another name and try again." % old)
        val = self.get(path, old)
        if val is None:
            raise Refused("The value %s no longer exists (View > Refresh)." % old)
        return self.apply([(path, new, val), (path, old, None)], "Rename value", force_red=force_red)

    def new_key(self, path, name=None):
        """Edit > New > Key. Settings stores keep no empty keys: the key exists here until a value
        is put in it (then it is real) or the editor closes."""
        why = self.readonly_reason(path)
        if why and not (self.resolve(path)[0] is self.xfconf and tuple(path) == (HKCU, "Software", "Xfce")):
            raise Refused(why)
        if self.resolve(path)[0] is self.apps:
            raise Refused("The shell apps' keys are their own: new keys cannot be made here.")
        if name is None:
            store, _sub = self.resolve(path)
            pattern = store.new_key_name if store else "New Key #%d"
            n = 1
            while pattern % n in self.keys(path):
                n += 1
            name = pattern % n
        self.check_name(path, name)
        if name in self.keys(path):
            raise Refused("The Registry Editor cannot create the key: the key name already exists.")
        self.pending.add(tuple(path) + (name,))
        return tuple(path) + (name,)

    def key_ops_delete(self, path):
        return [(p, n, None) for p, n, _v in self.subtree_values(path)]

    def delete_key(self, path, force_red=False):
        path = tuple(path)
        if path in self.fixed or path in self.mounts:
            raise Refused("This key is part of the registry's own layout and cannot be deleted.")
        if self.resolve(path)[0] is self.apps:
            raise Refused("The shell apps' keys are their own: they cannot be deleted here.")
        ops = self.key_ops_delete(path)
        self._key_check(path)
        for p in list(self.pending):
            if p[:len(path)] == path:
                self.pending.discard(p)
        if not ops:
            return None
        return self.apply(ops, "Delete key", force_red=force_red)

    def _key_check(self, path):
        why = self.readonly_reason(path)
        if why:
            raise Refused(why)
        r = self.guard_key(path)
        if r is not None and r.level == guards.REFUSE:
            raise Refused(r.text(), r)
        return r

    def rename_key(self, path, new, force_red=False):
        path = tuple(path)
        if path in self.fixed or path in self.mounts or len(path) <= 3:
            raise Refused("This key is part of the registry's own layout and cannot be renamed.")
        if self.resolve(path)[0] is self.apps:
            raise Refused("The shell apps' keys are their own: they cannot be renamed here.")
        if new == path[-1]:
            return None
        parent = path[:-1]
        self.check_name(parent, new)
        if new in self.keys(parent):
            raise Refused("The Registry Editor cannot rename %s. The specified key name already exists. "
                          "Type another name and try again." % path[-1])
        self._key_check(path)
        self._key_check(parent + (new,))
        vals = self.subtree_values(path)
        if path in self.pending:
            self.pending.discard(path)
            self.pending.add(parent + (new,))
        if not vals:
            return None
        ops = [(parent + (new,) + p[len(path):], n, v) for p, n, v in vals] + [(p, n, None) for p, n, _v in vals]
        return self.apply(ops, "Rename key", force_red=force_red)

    # ------------------------------------------------------------ undo
    def undo_plan(self, entry=None):
        """(entry, ops, changed_since) to undo the newest change that is not undone yet."""
        entry = entry or journal_last_undoable()
        if entry is None:
            return None, [], []
        rows = entry["rows"]
        applied = entry.get("applied")
        if applied is not None:
            rows = [rows[i] for i in applied if 0 <= i < len(rows)]
        ops, changed = [], []
        for row in reversed(rows):
            path = parse_path(row["path"])
            cur = self.get(path, row["name"])
            cur_t = cur.to_text() if cur is not None else None
            if cur_t != row["new"] and not (self.resolve(path)[0] is self.xfconf and row["new"] is None):
                changed.append(row)
            ops.append((path, row["name"], Val.from_text(row["old"]) if row["old"] is not None else None))
        return entry, ops, changed

    def undo(self, entry=None, force_red=False):
        if entry is None:
            entry = journal_last_undoable()
            if entry is None:
                bad = journal_incomplete_entry()
                if bad is not None:
                    raise Refused("Cannot undo an earlier change because change #%d (%s) did not finish cleanly."
                                  % (bad["id"], bad["what"]))
                raise Refused("There is no change to undo.")
        entry, ops, _changed = self.undo_plan(entry)
        e = self.apply(ops, "Undo", force_warn=True, force_red=force_red)
        journal_note_undo(entry["id"], e["id"])
        return e

    # ------------------------------------------------------------ export / import
    def export_text(self, path, now=None):
        path = tuple(path)
        lines = [HEADER, "; Exported %s from %s" % ((now or datetime.datetime.now()).strftime("%Y-%m-%d %H:%M:%S"),
                                                    path_text((COMPUTER,) + path) if path else COMPUTER),
                 "; One value per line: \"name\"=TYPE:VALUE (TYPE = GVariant type or json). "
                 "Import with File > Import or nfua-regedit --import FILE.", ""]

        def walk(p):
            vals = self.values(p) if p else {}
            if p and p not in self.fixed:
                lines.append("[%s]" % path_text(p))
                for name in sorted(vals, key=str.lower):
                    lines.append("%s=%s" % (json.dumps(name, ensure_ascii=False), vals[name].to_text()))
                lines.append("")
            for k in self.keys(p):
                walk(p + (k,))
        walk(path)
        return "\n".join(lines).rstrip("\n") + "\n"

    def import_plan(self, text):
        """Parse an exported text into ops [(path, name, Val or None)] + problems [line texts].
        Values equal to what is there now are left out."""
        ops, problems, cur = [], [], None
        lines = text.splitlines()
        if not lines or lines[0].strip().lstrip("﻿") not in (HEADER,) + OLD_HEADERS:
            raise Bad("This is not a Registry Editor export (the first line must be \"%s\")." % HEADER)
        for no, raw in enumerate(lines[1:], 2):
            line = raw.strip()
            if not line or line.startswith(";"):
                continue
            if line.startswith("[") and line.endswith("]"):
                inner = line[1:-1]
                if inner.startswith("-"):
                    p = parse_path(inner[1:])
                    ops += self.key_ops_delete(p) if self.exists(p) else []
                    cur = None
                else:
                    cur = parse_path(inner)
                    if not cur or cur[0] not in HIVES:
                        problems.append("line %d: unknown key %s" % (no, inner))
                        cur = None
                continue
            if cur is None:
                problems.append("line %d: a value outside a key" % no)
                continue
            try:
                name, end = json.JSONDecoder().raw_decode(line)
                if not isinstance(name, str) or line[end:end + 1] != "=":
                    raise ValueError
            except ValueError:
                problems.append("line %d: expected \"name\"=TYPE:VALUE" % no)
                continue
            rest = line[end + 1:]
            try:
                val = None if rest == "-" else Val.from_text(rest)
            except Bad as e:
                problems.append("line %d: %s" % (no, e))
                continue
            old = self.get(cur, name)
            if (val is None and old is None) or (val is not None and old is not None and old == val):
                continue
            ops.append((cur, name, val))
        return ops, problems

    def import_text(self, text, what="Import", force_red=False):
        ops, problems = self.import_plan(text)
        if problems:
            raise Bad("\n".join(problems))
        if not ops:
            return None
        return self.apply(ops, what, force_red=force_red)

    # ------------------------------------------------------------ find
    def walk(self, start=()):
        """Depth-first (path) of every key from start on (start included)."""
        stack = [tuple(start)]
        while stack:
            p = stack.pop()
            yield p
            stack.extend(reversed([p + (k,) for k in self.keys(p)]))

    def items(self, start=()):
        """Keys and values in tree order: ('key', path, None) then ('value', path, name)."""
        start = tuple(start)
        for p in self.walk(start):
            if p != start:
                yield ("key", p, None)
            vals = self.values(p) if p else {}
            for n in sorted(vals, key=str.lower):
                yield ("value", p, n)

    def find(self, text, start, after=None, look_keys=True, look_values=True, look_data=True, whole=False):
        """Next match after `after` (a (path, name) pair; name None for a key) in tree order from
        the start key on: ('key', path, None) or ('value', path, name); None when nothing more
        matches. Case-insensitive, as regedit."""
        t = text.lower()

        def hit(s):
            return s.lower() == t if whole else t in s.lower()
        passed = after is None or (tuple(after[0]) == tuple(start) and after[1] is None)
        for kind, p, n in self.items(start):
            if not passed:
                passed = (p, n) == (tuple(after[0]), after[1])
                continue
            if kind == "key":
                if look_keys and hit(p[-1]):
                    return (kind, p, None)
                continue
            if look_values and hit(n):
                return (kind, p, n)
            if look_data:
                v = self.values(p).get(n)
                if v is not None and hit(v.data_text()):
                    return (kind, p, n)
        return None


# ====================================================================== the journal
def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def journal_read():
    """Entries (dict id, time, what, rows, done, error, undone_by, state, applied), oldest first."""
    entries, by_id = [], {}
    try:
        with open(journal_path(), encoding="utf-8") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if "rows" in d:
                    d.setdefault("done", None)
                    d.setdefault("undone_by", None)
                    d.setdefault("state", None)
                    d.setdefault("applied", None)
                    entries.append(d)
                    by_id[d["id"]] = d
                elif "progress" in d and d["progress"] in by_id:
                    by_id[d["progress"]]["applied"] = d.get("applied")
                elif "mark" in d and d["mark"] in by_id:
                    by_id[d["mark"]]["done"] = d.get("done")
                    by_id[d["mark"]]["error"] = d.get("error")
                    if "state" in d:
                        by_id[d["mark"]]["state"] = d["state"]
                    if "applied" in d:
                        by_id[d["mark"]]["applied"] = d["applied"]
                elif "undone" in d and d["undone"] in by_id:
                    by_id[d["undone"]]["undone_by"] = d.get("by")
    except OSError:
        pass
    return entries


def write_export_file(fn, text):
    """Write a .reg export file with owner-only (0o600) permissions without following symlinks."""
    fd = os.open(fn, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        os.fchmod(f.fileno(), 0o600)
        f.write(text)


def _append(d, sync=True):
    p = journal_path()
    parent = os.path.dirname(p)
    if parent:
        os.makedirs(parent, mode=0o700, exist_ok=True)
        dfd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fchmod(dfd, 0o700)
        finally:
            os.close(dfd)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        os.fchmod(f.fileno(), 0o600)
        f.write(json.dumps(d, ensure_ascii=False) + "\n")
        f.flush()
        if sync:
            os.fsync(f.fileno())


def journal_add(what, rows):
    ids = [e["id"] for e in journal_read()]
    entry = {"id": (max(ids) + 1) if ids else 1, "time": _now(), "what": what, "rows": rows, "pid": os.getpid()}
    _append(entry)
    entry["done"] = None
    entry["undone_by"] = None
    entry["state"] = None
    entry["applied"] = []
    return entry


def journal_progress(entry_id, applied):
    _append({"progress": entry_id, "applied": list(applied)}, sync=False)


def journal_mark(entry_id, done, error=None, state=None, applied=None):
    d = {"mark": entry_id, "done": done, "t": time.time()}
    if error:
        d["error"] = error
    if state is not None:
        d["state"] = state
    if applied is not None:
        d["applied"] = list(applied)
    _append(d)


def journal_note_undo(entry_id, by):
    _append({"undone": entry_id, "by": by})


def _is_clean_failure(e):
    if e.get("done") is not False:
        return False
    if e.get("applied"):
        return False
    st = e.get("state")
    if st in ("failed", "rolled_back"):
        return True
    if st is None and len(e.get("rows", ())) <= 1:
        return True
    return False


def journal_incomplete_entry():
    """Newest un-undone entry that did not finish cleanly before any complete undoable entry, or None."""
    for e in reversed(journal_read()):
        if e.get("undone_by"):
            continue
        if e.get("done") is True:
            if e["what"] == "Undo":
                continue
            return None
        if _is_clean_failure(e):
            continue
        return e
    return None


def journal_last_undoable():
    for e in reversed(journal_read()):
        if e.get("undone_by"):
            continue
        if e.get("done") is True:
            if e["what"] == "Undo":
                continue
            return e
        if _is_clean_failure(e):
            continue
        return None
    return None
