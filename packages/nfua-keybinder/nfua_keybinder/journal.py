"""The undo journal: `~/.config/nfua/keybinder/changes.jsonl`, one JSON entry per change, never
rewritten. An entry: {id, time, what, ops: [...], backup, safety, undo_of?}. An undo is a new
entry with `undo_of`; an entry is undone when such an entry names it.

op kinds: {"kind": "xfconf", "path", "type", "before", "after"} (None = no property),
{"kind": "remaps", "before": {...}, "after": {...}}, {"kind": "file", "path", "before", "after"}.

The shell reads it too: `nfua-keybinder --changed-keys` lists the shortcut properties the user
changed through Key Binder (net of undos), so a replay of the old hotkey list can skip them."""
import json
import os

from . import store


def path():
    return os.path.join(store.folder(), "changes.jsonl")


def entries():
    out = []
    try:
        with open(path(), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def add(entry):
    es = entries()
    entry = dict(entry)
    entry["id"] = (max((e.get("id", 0) for e in es), default=0) + 1)
    entry.setdefault("time", store.now_iso())
    os.makedirs(store.folder(), exist_ok=True)
    with open(path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())
    return entry


def undone_ids(es=None):
    es = entries() if es is None else es
    return {e["undo_of"] for e in es if e.get("undo_of")}


def effective(es=None):
    """Entries that still count: not undos themselves and not undone."""
    es = entries() if es is None else es
    gone = undone_ids(es)
    return [e for e in es
            if not e.get("undo_of") and e["id"] not in gone and e.get("partial_undo_of") not in gone]


def last_undoable():
    eff = [e for e in effective() if not e.get("partial_undo_of")]
    return eff[-1] if eff else None


def changed_keys():
    """Shortcut properties whose value Key Binder changed (first before != last after), sorted."""
    first, last = {}, {}
    for e in effective():
        for op in e.get("ops", []):
            if op.get("kind") != "xfconf":
                continue
            p = op["path"]
            if p.endswith("/override") or p.endswith("/startup-notify"):
                continue
            first.setdefault(p, op.get("before"))
            last[p] = op.get("after")
    return sorted(p for p in last if first.get(p) != last[p])
