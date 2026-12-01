"""Planning and applying a preset; the snapshot that Normal puts back.

The snapshot holds the value from BEFORE the first preset of everything a preset changed since
the last restore: per file and key (or "the key was not there", "the file was not there"), and
per command-backed setting (Game Mode, power plan, GPU limit). A restore preset writes those
values back, deletes files that only exist because of a preset, and forgets the snapshot.
"""
import os
import time

from nfua_presets import fence, kvfile, levers, store
from nfua_presets.levers import SETTINGS, TITLES

FILE_SETTINGS = ("fps_cap", "vsync")
LOGO_APP = "nfua-taskbar"


def logo_state(pid):
    """The taskbar's logo state for preset PID (the Start logo glows in its colour)."""
    return "preset-%s" % pid


REFUSED_GM = "Game Mode is on and was not started by a preset: the compositor stays off while it is on"
REFUSED_GAME = "a game is running: the compositor stays off while it runs"
REFUSED_RESTORE_GAME = "a game is running: settings cannot be reverted while a game is still running"


def gamemode_check(preset, ctx, state, force=False):
    """(refused, ends) for a preset that turns the compositor / window effects on, or restores
    saved settings while a game is running (P0-7)."""
    if preset.get("restore"):
        if not force and state.get("snapshot") and levers.game_running(ctx, state):
            return REFUSED_RESTORE_GAME, None
        return None, None
    st = preset.get("settings") or {}
    turns_on = st.get("compositor") is True or (levers.beauty and st.get(levers.beauty.SETTING))
    if not turns_on:
        return None, None
    b = levers.beauty
    if not force and levers.game_running(ctx, state):
        return (b.REFUSED_GAME if b else REFUSED_GAME), None
    gs = levers.gamemode_status(ctx)
    if not gs or not gs.get("on"):
        return None, None
    if st.get("gamemode") is False:
        return None, None
    own = state.get("gamemode_owner") or {}
    if own.get("since") is not None and own.get("since") == gs.get("since"):
        return None, own.get("name") or own.get("preset")
    return (b.REFUSED_GAMEMODE if b else REFUSED_GM), None


def refusal(preset, ctx, state=None):
    """Why PRESET may not be applied now, or None."""
    return gamemode_check(preset, ctx, store.read_state() if state is None else state)[0]


def _ends_text(owner):
    return "ends Game Mode (started by the %s preset)" % owner


def _settings(preset):
    return [(k, preset["settings"].get(k)) for k in SETTINGS if preset["settings"].get(k) is not None]


def plan(preset, ctx=None, state=None):
    ctx = ctx or levers.Ctx()
    state = store.read_state() if state is None else state
    out = {"preset": preset["name"], "id": preset["id"], "restore": preset["restore"],
           "gate": fence.gate(ctx.env), "steps": []}
    snap = state.get("snapshot")
    if preset["restore"]:
        why, _ends = gamemode_check(preset, ctx, state)
        if why:
            out["refused"] = why
        if not snap:
            out["steps"].append({"setting": None, "title": "Nothing to put back",
                                 "text": "no preset has changed anything yet", "when": [], "available": True,
                                 "notes": []})
            return out
        files = snap.get("files") or {}
        if files:
            out["steps"].append({"setting": "files", "title": "Frame cap / V-Sync files",
                                 "text": "back to the values from %s" % _when_taken(snap),
                                 "files": sorted(files), "when": [levers.WHEN_GAMES], "available": True,
                                 "notes": []})
        for k, old in _command_order(snap.get("commands") or {}):
            p = levers.plan(k, old, ctx)
            p["text"] = "back to " + levers.describe(k, old, ctx)
            out["steps"].append(p)
        return out
    why, ends = gamemode_check(preset, ctx, state)
    if why:
        out["refused"] = why
    if ends:
        out["steps"].append({"setting": "gamemode", "value": False, "title": TITLES["gamemode"],
                             "text": _ends_text(ends), "when": [levers.WHEN_NOW], "available": True, "notes": []})
    for k, v in _settings(preset):
        out["steps"].append(levers.plan(k, v, ctx))
    for k, old in _leaving(preset, state, snap):
        p = levers.plan(k, old, ctx)
        p["text"] = "back to " + levers.describe(k, old, ctx)
        p["notes"].append("the preset in force set it; this one leaves it as is")
        out["steps"].append(p)
    return out


def _leaving(preset, state, snap):
    """[(setting, Normal's value)] the preset in force had set (compositor, window effects) and
    PRESET leaves as is: they go back to what Normal holds."""
    prev = state.get("active_settings") or {}
    cmds = (snap or {}).get("commands") or {}
    out = []
    for k in levers.LEAVE_RESTORES:
        if prev.get(k) is not None and (preset.get("settings") or {}).get(k) is None and k in cmds:
            out.append((k, cmds[k]))
    return out


def _record_all(snap, presets, ctx):
    """The first snapshot holds everything any preset can change (Normal = exactly what was there)."""
    seen = set()
    for pr in presets:
        if pr.get("restore"):
            continue
        for k, v in _settings(pr):
            if k in seen:
                continue
            seen.add(k)
            if k in FILE_SETTINGS:
                _record_files(snap, k, 0 if k == "fps_cap" else True, ctx)
            elif k not in snap["commands"]:
                old = levers.now(k, ctx)
                if old is not None:
                    snap["commands"][k] = old


def _when_taken(snap):
    from nfua_common import fmt
    t = snap.get("taken_at")
    return fmt.datetime(t) if t else "before the first preset"


def _record_files(snap, setting, value, ctx):
    """Record the old values of every key SETTING=VALUE will write; returns [(path, form, keys)]."""
    work = []
    files = snap.setdefault("files", {})
    for path, form, kind in ctx.file_targets():
        if form == "py" and not os.path.isfile(path):
            continue
        cur = kvfile.read(path, form)
        keys = levers.file_keys(setting, value, kind, cur, ctx)
        rec = files.get(path)
        if rec is None:
            rec = files[path] = {"form": form, "kind": kind, "existed": os.path.isfile(path), "keys": {}}
        for k in keys:
            if k not in rec["keys"]:
                rec["keys"][k] = cur.get(k)
        work.append((path, form, kind, keys))
    return work


def apply(preset, ctx=None, presets=None, force=False):
    """Apply PRESET now (PRESETS: the whole list, for the first snapshot and the logo). Returns the
    result dict (also kept in state.json as "last")."""
    ctx = ctx or levers.Ctx()
    res = {"preset": preset["name"], "id": preset["id"], "restore": preset["restore"], "at": time.time(),
           "steps": [], "ok": True}
    why = fence.gate(ctx.env)
    if why:
        res.update(ok=False, refused=why)
        return res
    state = store.read_state()
    why, ends = gamemode_check(preset, ctx, state, force=force)
    if why:
        res.update(ok=False, refused=why)
        return res
    try:
        store.write_state(state)                  # the state file must be writable before anything changes
    except (OSError, fence.Refused) as e:
        res.update(ok=False, refused=str(e))
        return res
    before = state.get("active")
    if preset["restore"]:
        _restore(state, ctx, res)
    else:
        snap = state.get("snapshot")
        if not snap:
            snap = {"taken_at": time.time(), "files": {}, "commands": {}}
            _record_all(snap, list(presets or []) + [preset], ctx)
        todo = []
        if ends:                                  # a Game Mode a preset started: end it first
            if "gamemode" not in snap["commands"]:
                snap["commands"]["gamemode"] = False      # the owner preset turned it on from off
            todo.append(("gamemode", {"text": _ends_text(ends), "when": [levers.WHEN_NOW], "notes": []},
                         ("command", False)))
        for k, old in _leaving(preset, state, snap):
            todo.append((k, {"text": "back to " + levers.describe(k, old, ctx), "when": [levers.WHEN_NOW],
                             "notes": []}, ("command", old)))
        for k, v in _settings(preset):
            p = levers.plan(k, v, ctx)
            if not p["available"]:
                res["steps"].append({"setting": k, "title": TITLES[k], "text": p["text"], "ok": None,
                                     "detail": "; ".join(p["notes"]) or "not available", "when": []})
                continue
            if k in FILE_SETTINGS:
                val = levers.cap_value(v, ctx) if k == "fps_cap" else v
                todo.append((k, p, ("files", _record_files(snap, k, val, ctx))))
            else:
                if k not in snap["commands"]:
                    old = levers.now(k, ctx)
                    if old is not None:
                        snap["commands"][k] = old
                todo.append((k, p, ("command", v)))
        state["snapshot"] = snap
        store.write_state(state)                  # the old values are safe before anything changes
        for k, p, (how, what) in todo:
            step = {"setting": k, "title": TITLES[k], "text": p["text"], "when": p["when"], "notes": p["notes"]}
            try:
                if how == "files":
                    changed = []
                    for path, form, kind, keys in what:
                        if kvfile.update(path, form, keys):
                            changed.append(path)
                    step.update(ok=True, detail="%d file(s) changed" % len(changed), files=changed)
                    if p.get("override"):
                        step.update(warning=p["override"], detail=p["override"] + " (%s)" % step["detail"])
                else:
                    was_on = levers.gamemode_now(ctx) if k == "gamemode" else None
                    ok, detail = levers.set_command(k, what, ctx)
                    step.update(ok=ok, detail=detail)
                    if k == "gamemode" and ok and what is True and was_on is False:
                        gs = levers.gamemode_status(ctx) or {}
                        state["gamemode_owner"] = {"preset": preset["id"], "name": preset["name"],
                                                   "since": gs.get("since")}
            except (OSError, ValueError, fence.Refused) as e:
                step.update(ok=False, detail=str(e))
            res["steps"].append(step)
    res["ok"] = all(s.get("ok") is not False for s in res["steps"])
    if state.get("gamemode_owner"):
        ctx.forget()
        if levers.gamemode_now(ctx) is False:     # Game Mode went off: the marker goes with it
            state.pop("gamemode_owner", None)
    res["logo"] = _logo(ctx, before, preset, presets)
    state.update(active=preset["id"], active_name=preset["name"], active_colour=store.glow_colour(preset),
                 applied_at=res["at"], last=res,
                 active_settings=None if preset["restore"] else
                 {k: v for k, v in _settings(preset)})
    store.write_state(state)
    return res


def _logo(ctx, before, preset, presets):
    """Tell the taskbar which preset is in force: `--logo-state preset-<id> on|off` (none for Normal).
    Never fails the preset; the answers are kept in the result."""
    restore_ids = {p["id"] for p in (presets or []) if p.get("restore")}
    if preset["restore"]:
        restore_ids.add(preset["id"])
    calls = []
    if before and before != preset["id"] and before not in restore_ids:
        calls.append((before, "off"))
    if not preset["restore"]:
        calls.append((preset["id"], "on"))
    if not calls:
        return []
    cmd = ctx.command(LOGO_APP)
    out = []
    for pid, word in calls:
        item = {"state": logo_state(pid), "word": word}
        if not cmd:
            item.update(ok=False, detail="the taskbar is not installed")
        else:
            try:
                rc, o, e = ctx.run([cmd, "--logo-state", logo_state(pid), word], timeout=10)
                item.update(ok=rc == 0, detail=(e or o).strip()[-200:])
            except fence.Refused as ex:
                item.update(ok=False, detail=str(ex))
        out.append(item)
    return out


def _restore(state, ctx, res):
    snap = state.get("snapshot")
    if not snap:
        res["steps"].append({"setting": None, "title": "Nothing to put back", "ok": None,
                             "detail": "no preset has changed anything yet", "when": []})
        return
    files = snap.get("files") or {}
    if files:
        step = {"setting": "files", "title": "Frame cap / V-Sync", "text": "put back", "when": [levers.WHEN_GAMES]}
        errors, changed = [], []
        for path, rec in sorted(list(files.items())):
            try:
                if rec["form"] == "py" and not os.path.isfile(path):
                    files.pop(path, None)
                    continue
                if not rec.get("existed") and not os.path.isfile(path):
                    files.pop(path, None)
                    continue
                keys = rec["keys"]
                if rec.get("kind") == "envd":     # never put back into environment.d (levers notes, P1-28)
                    keys = {k: (None if k in levers.ENVD_RETIRE else v) for k, v in keys.items()}
                if kvfile.update(path, rec["form"], keys):
                    changed.append(path)
                if not rec.get("existed") and kvfile.only_header_left(path):
                    kvfile.remove(path)
                    changed.append(path)
                files.pop(path, None)
            except (OSError, ValueError, fence.Refused) as e:
                errors.append("%s: %s" % (os.path.basename(path), e))
        step.update(ok=not errors, detail="; ".join(errors) or "%d file(s) put back" % len(set(changed)))
        res["steps"].append(step)
    commands = snap.get("commands") or {}
    for k, old in _command_order(commands):
        step = {"setting": k, "title": TITLES[k], "text": "back to " + levers.describe(k, old, ctx), "when": [levers.WHEN_NOW]}
        try:
            if levers.now(k, ctx) == old:
                step.update(ok=True, detail="already %s" % levers.describe(k, old, ctx))
                commands.pop(k, None)
            else:
                ok, detail = levers.set_command(k, old, ctx)
                step.update(ok=ok, detail=detail)
                if ok:
                    commands.pop(k, None)
        except fence.Refused as e:
            step.update(ok=False, detail=str(e))
        res["steps"].append(step)
    if not files and not commands:
        state["snapshot"] = None


def recover(ctx=None, presets=None):
    """Prune dead tracked game sessions; if a snapshot remains and no game is running, restore Normal."""
    ctx = ctx or levers.Ctx()
    why = fence.gate(ctx.env)
    if why:
        return {"ok": False, "recovered": False, "refused": why}
    state = store.read_state()
    proc_root = ctx.env.get("NFUA_PRESETS_PROC") or "/proc"
    sessions, pruned = store.prune_dead_sessions(state, proc_root=proc_root)
    if pruned:
        state["active_sessions"] = sessions
        store.write_state(state)
    if not state.get("snapshot"):
        return {"ok": True, "recovered": False, "reason": "no pending snapshot"}
    if levers.game_running(ctx, state):
        return {"ok": True, "recovered": False, "reason": "game still running"}
    items = list(presets) if presets is not None else store.load()[0]
    norm = next((x for x in items if x.get("restore")), None)
    if norm is None:
        return {"ok": False, "recovered": False, "reason": "no restore preset"}
    res = apply(norm, ctx=ctx, presets=items)
    res["recovered"] = bool(res.get("ok"))
    return res


def _command_order(cmds):
    """Snapshot commands in SETTINGS order (window effects before the compositor goes off, ...)."""
    order = [k for k in levers.SETTINGS if k in cmds] + [k for k in cmds if k not in levers.SETTINGS]
    return [(k, cmds[k]) for k in order if k in levers.TITLES]


def summary(res):
    """(title, one line) for the on-screen confirmation."""
    if res.get("refused"):
        return res["preset"], "not applied: " + res["refused"].split(":")[0]
    parts, later = [], False
    for s in res["steps"]:
        if s.get("setting") is None:
            parts.append(s["detail"])
            continue
        if s.get("ok") is None:
            parts.append("%s %s" % (s["title"], levers.NOT_GPU if levers.NOT_GPU in (s.get("detail") or "")
                                    else "not available"))
        elif s.get("ok") is False:
            parts.append("%s failed" % s["title"])
        else:
            parts.append("%s %s" % (s["title"], s["text"]) if s["setting"] != "files" else "frame cap / V-Sync put back")
        if s.get("setting") in ("fps_cap", "vsync", "files") and s.get("ok"):
            later = True
    line = " · ".join(parts) if parts else "nothing to change"
    if later:
        line += " · games: from the next start"
    warn = next((s["warning"] for s in res["steps"] if s.get("warning")), None)
    if warn:
        line += " · " + warn
    return res["preset"], line
