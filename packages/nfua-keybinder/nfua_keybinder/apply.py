"""Turning a plan into writes: ops, the gate, the automatic backup, the journal and undo.

Every write path of the program ends in `run(ops, what)`. It refuses in an automation session (the
gate), makes the session's backup before the first write, applies the ops in order (reading
each "before" right when it writes), and journals the whole change as ONE entry, so one undo
brings it all back. A failing op stops the change and puts back what was already done."""
import json
import os
import shlex

from . import catalog, combo, gate, journal, names, store, xkbapply

_backup_made = None


# ------------------------------------------------------------------ backup / profiles

def snapshot(kind="profile"):
    """Everything Key Binder may touch: the own shortcut lists of both groups (with their
    override switches), the keyboard map's names and the own remaps."""
    vals = store.xf_all()
    xf = {p: {"type": store.prop_type(p), "value": v} for p, v in sorted(vals.items())
          if any(p == r or p.startswith(r + "/") for r in store.GROUP_ROOTS)}
    query = None
    if os.environ.get("DISPLAY"):
        try:
            query = xkbapply.current_spec(os.environ["DISPLAY"]).as_dict()
        except store.WriteError:
            query = None
    return {"format": 1, "app": "nfua-keybinder", "kind": kind, "made": store.now_iso(),
            "xfconf": xf, "xkb": {"query": query, "remaps": store.read_remaps()}}


def ensure_backup():
    """The backup of this run of the program, made once before its first write."""
    global _backup_made
    if _backup_made and os.path.isfile(_backup_made):
        return _backup_made
    d = store.folder("backups")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, store.now_stamp() + ".json")
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(snapshot("backup"), f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(p + ".tmp", p)
    _backup_made = p
    return p


def read_profile(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict) or d.get("format") != 1 or not isinstance(d.get("xfconf"), dict):
        raise ValueError("%s is not a Key Binder profile" % path)
    for p, v in d["xfconf"].items():
        if not any(p == r or p.startswith(r + "/") for r in store.GROUP_ROOTS):
            raise ValueError("%s: %s is outside the shortcut lists" % (path, p))
        if not isinstance(v, dict) or not isinstance(v.get("value"), str):
            raise ValueError("%s: bad value for %s" % (path, p))
    return d


def ops_for_profile(prof):
    """Ops that make the shortcut lists and the remaps equal to PROF."""
    now = store.xf_all()
    mine = {p for p in now if any(p == r or p.startswith(r + "/") for r in store.GROUP_ROOTS)}
    want = prof["xfconf"]
    ops = []
    for p in sorted(mine - set(want), key=lambda p: -p.count("/")):      # children first
        ops.append({"kind": "xfconf", "path": p, "type": store.prop_type(p), "after": None})
    for p in sorted(want, key=lambda p: p.count("/")):                     # parents first
        if now.get(p) != want[p]["value"]:
            ops.append({"kind": "xfconf", "path": p, "type": want[p].get("type") or store.prop_type(p),
                        "after": want[p]["value"]})
    rem = (prof.get("xkb") or {}).get("remaps") or {}
    if rem != store.read_remaps():
        ops.extend(remap_ops(rem))
    return ops


# ------------------------------------------------------------------ plan -> ops

def shell_command(aid):
    """(command line or None, how) of a shell action as it exists NOW."""
    a = catalog.action_by_id(aid)
    if not a:
        return None, "unknown action"
    path, how = names.command(a["program"])
    if not path:
        return None, "%s is not installed" % a["program"]
    return shlex.join([path] + a.get("args", [])), how


def _group_values(result, group):
    """(override on?, {accel: value} custom, {accel: value} default) from the readers' values."""
    vals = result.values or {}
    over = vals.get("/%s/custom/override" % group, "false").lower() == "true"
    cust, dflt = {}, {}
    for p, v in vals.items():
        parts = p.split("/")
        if len(parts) == 4 and parts[1] == group and parts[3] != "override":
            (cust if parts[2] == "custom" else dflt if parts[2] == "default" else {})[parts[3]] = v
    return over, cust, dflt


def _same_combo(accel, mods, keysym):
    p = combo.parse_accel(accel)
    if p is None:
        return False
    m, k = p
    norm = lambda s: s.lower() if len(s) == 1 else s
    return m == mods and norm(k) == norm(keysym)


def _ensure_override(ops, result, group):
    """When the own list of GROUP is off, Xfce's way: copy the defaults in and switch it on."""
    over, cust, dflt = _group_values(result, group)
    if over:
        return
    for accel, v in sorted(dflt.items()):
        if accel not in cust:
            ops.append({"kind": "xfconf", "path": "/%s/custom/%s" % (group, accel), "type": "string", "after": v})
    ops.append({"kind": "xfconf", "path": "/%s/custom/override" % group, "type": "bool", "after": "true"})


def remap_ops(new_remaps):
    """Ops for a new remap table: the table and the autostart entry that re-applies it."""
    return [{"kind": "remaps", "after": dict(new_remaps)},
            {"kind": "file", "path": store.autostart_path(),
             "after": store.autostart_text() if new_remaps else None}]


def ops_for_plan(p, result):
    """The ops of a plan from plan.make (raises ValueError when it cannot be done)."""
    a = p["action"]
    mods, keysym = combo.parse_accel(p["accel"])
    ops = []
    if a["type"] == "remap" or (a["type"] == "default" and p.get("own_remap")):
        keys = [k for k in p["keys"] if not k.startswith("sym:")]
        if len(keys) != 1:
            raise ValueError("a remap needs exactly one physical key (found %s)" % (keys or "none"))
        rem = store.read_remaps()
        if a["type"] == "remap":
            rem[keys[0]] = a["keysym"]
        else:
            rem.pop(keys[0], None)
        return remap_ops(rem)
    groups = {}
    for g in ("commands", "xfwm4"):
        over, cust, dflt = _group_values(result, g)
        groups[g] = ([acc for acc in cust if _same_combo(acc, mods, keysym)],
                     [acc for acc in dflt if _same_combo(acc, mods, keysym)], over, cust, dflt)

    def path(g, acc):
        return "/%s/custom/%s" % (g, acc)

    if a["type"] in ("program", "shell", "none"):
        if a["type"] == "program":
            value = a["command"]
        elif a["type"] == "shell":
            value, how = shell_command(a["id"])
            if value is None:
                raise ValueError("cannot bind %s: %s" % (a["label"], how))
        else:
            value = ""
        _ensure_override(ops, result, "commands")
        same = groups["commands"][0]
        acc = same[0] if same else p["accel"]
        for other in same[1:]:
            ops.append({"kind": "xfconf", "path": path("commands", other), "type": "string", "after": None})
        ops.append({"kind": "xfconf", "path": path("commands", acc), "type": "string", "after": value})
        for wacc in groups["xfwm4"][0]:
            ops.append({"kind": "xfconf", "path": path("xfwm4", wacc), "type": "string", "after": None})
    elif a["type"] == "wm":
        _ensure_override(ops, result, "xfwm4")
        same = groups["xfwm4"][0]
        acc = same[0] if same else p["accel"]
        for other in same[1:]:
            ops.append({"kind": "xfconf", "path": path("xfwm4", other), "type": "string", "after": None})
        ops.append({"kind": "xfconf", "path": path("xfwm4", acc), "type": "string", "after": a["action"]})
        for cacc in groups["commands"][0]:
            ops.append({"kind": "xfconf", "path": path("commands", cacc), "type": "string", "after": None})
    elif a["type"] == "default":
        for g in ("commands", "xfwm4"):
            same, dsame, over, cust, dflt = groups[g]
            if same or dsame:
                _ensure_override(ops, result, g)
            target = dsame[0] if dsame else None
            for acc in same:
                if target is not None and acc == target:
                    continue
                ops.append({"kind": "xfconf", "path": path(g, acc), "type": "string", "after": None})
            if target is not None:
                ops.append({"kind": "xfconf", "path": path(g, target), "type": "string", "after": dflt[target]})
    if not ops:
        raise ValueError("nothing to change")
    return ops


def ops_restore_all(result):
    """Both own shortcut lists = their defaults (Xfce's Reset), override on. Remaps stay."""
    ops = []
    vals = result.values or {}
    for g in ("commands", "xfwm4"):
        root = "/%s/custom" % g
        cur = sorted((p for p in vals if p.startswith(root + "/") and p != root + "/override"),
                     key=lambda p: -p.count("/"))
        for p in cur:
            ops.append({"kind": "xfconf", "path": p, "type": store.prop_type(p), "after": None})
        droot = "/%s/default" % g
        for p in sorted((p for p in vals if p.startswith(droot + "/")), key=lambda p: p.count("/")):
            ops.append({"kind": "xfconf", "path": root + p[len(droot):], "type": store.prop_type(p), "after": vals[p]})
        ops.append({"kind": "xfconf", "path": root + "/override", "type": "bool", "after": "true"})
    return ops


# ------------------------------------------------------------------ running ops

def _needs_display(ops):
    return any(o["kind"] == "remaps" for o in ops)


def _do(op):
    """Apply one op; returns it with its "before" filled in."""
    op = dict(op)
    if op["kind"] == "xfconf":
        op["before"] = store.xf_get(op["path"])
        if op["after"] is None:
            store.xf_remove(op["path"])
        else:
            store.xf_set(op["path"], op["after"], op.get("type"))
    elif op["kind"] == "remaps":
        op["before"] = store.read_remaps()
        store.write_remaps(op["after"])
        if op["after"] or os.environ.get("DISPLAY"):     # an empty table without X: next sign-in is clean
            try:
                xkbapply.apply(remaps=op["after"])
            except Exception as err:
                try:
                    store.write_remaps(op["before"])
                except Exception as rbe:
                    raise store.WriteError(
                        "%s; failed to restore remaps (%s) to prior state: %s"
                        % (err, store.remaps_file(), rbe)
                    ) from err
                raise
    elif op["kind"] == "file":
        op["before"] = store.read_file(op["path"])
        store.write_file(op["path"], op["after"])
    return op


def _inverse(op):
    inv = dict(op)
    inv["before"], inv["after"] = op.get("after"), op.get("before")
    return inv


def _op_desc(op):
    kind = op.get("kind")
    if kind == "remaps":
        return "remaps (%s)" % store.remaps_file()
    if kind in ("xfconf", "file"):
        return "%s %s" % (kind, op.get("path"))
    return str(kind or "op")


def run(ops, what, safety="normal", backup=True):
    """Apply OPS as one change; returns the journal entry."""
    ok, why = gate.writes_allowed(needs_display=_needs_display(ops))
    if not ok:
        raise PermissionError(why)
    bpath = ensure_backup() if backup else None
    done = []
    try:
        for op in ops:
            done.append(_do(op))
    except Exception as err:
        remained = []
        rb_errors = []
        for op in reversed(done):
            try:
                _do(_inverse(op))
            except Exception as rbe:
                desc = _op_desc(op)
                remained.append(desc)
                rb_errors.append("%s: %s" % (desc, rbe))
        if rb_errors:
            raise store.WriteError(
                "%s; rollback failed — remained changed: %s (%s)"
                % (err, ", ".join(remained), "; ".join(rb_errors))
            ) from err
        raise
    return journal.add({"what": what, "ops": done, "backup": bpath, "safety": safety})


def undo(entry_id=None):
    """Undo one change (default: the last one that still counts); a new journal entry."""
    es = journal.entries()
    gone = journal.undone_ids(es)
    if entry_id is None:
        eff = [x for x in journal.effective(es) if not x.get("partial_undo_of")]
        if not eff:
            raise ValueError("nothing to undo")
        e = eff[-1]
    else:
        e = next((x for x in es if x["id"] == entry_id), None)
        if e is None or e.get("undo_of") or e.get("partial_undo_of"):
            raise ValueError("no change %s to undo" % entry_id)
        if e["id"] in gone:
            raise ValueError("change %s is already undone" % entry_id)
    ops = [_inverse(op) for op in reversed(e.get("ops", []))]
    ok, why = gate.writes_allowed(needs_display=_needs_display(ops))
    if not ok:
        raise PermissionError(why)
    done = []
    try:
        for op in ops:
            done.append(_do(op))
    except Exception as err:
        if done:
            journal.add({"what": "partial undo: " + e.get("what", ""), "ops": done,
                         "partial_undo_of": e["id"], "error": str(err), "backup": _backup_made})
        raise
    return journal.add({"what": "undo: " + e.get("what", ""), "ops": done, "undo_of": e["id"],
                        "backup": _backup_made})


def reset_remaps():
    """No own remaps any more: empty table, no autostart entry, the plain keymap of the current
    names loaded again. One journal entry (so --undo puts them back)."""
    return run(remap_ops({}), "reset the key remaps", safety="red")
