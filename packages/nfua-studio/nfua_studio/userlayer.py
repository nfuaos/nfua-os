"""The user's icon choices: ONE user file the library reads on top of every manifest.

This is a STAND-IN of the library API requested on 2026-11-19 (notes/nfua-studio.md, "Library
API"): the same names, arguments and file. When `nfua_common.assets` has `user_choices`, every
call here goes to the library and this file only forwards.

    user_file()                       ~/.config/nfua/shell/icons.json ($NFUA_ICONS_FILE in tests)
    user_choices()                    {slot: {"source": str, "tint"?: bool}}
    user_problems()                   [] or plain sentences about a broken file
    write_user_choices({slot: entry | None})   atomic merge, all or nothing, unknown fields kept
    set_user_choice(slot, source, tint=None) / clear_user_choice(slot) / clear_user_choices()
    resolve(manifest, slot, size)     the library's lookup with the user's choice as step one

File: {"format": 1, "slots": {"taskbar.start": {"source": "Start Button/svg/logo"}, ...}}
"""
import json
import os

from nfua_common import assets, config, paths

FORMAT = 1
ENV_FILE = "NFUA_ICONS_FILE"
FILE_NAME = "icons.json"


def library_has_layer():
    """True once nfua_common.assets reads the user file itself."""
    return all(hasattr(assets, n) for n in ("user_choices", "write_user_choices", "user_file"))


def user_file(environ=None):
    if library_has_layer():
        return assets.user_file(environ=environ)
    env = os.environ if environ is None else environ
    given = env.get(ENV_FILE)
    if given:
        return os.path.abspath(os.path.expanduser(given))
    return paths.shell_file(FILE_NAME, environ=env)


def _read_raw(path):
    """(data, problems): data is the whole JSON object ({} when absent or broken)."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return {}, []
    except OSError as e:
        return {}, ["the icon choices file cannot be read (%s)" % e.strerror]
    if not text.strip():
        return {}, []
    try:
        data = json.loads(text)
    except ValueError as e:
        return {}, ["the icon choices file is not valid JSON (%s)" % e]
    if not isinstance(data, dict):
        return {}, ["the icon choices file is not a JSON object"]
    bad = []
    if data.get("format") != FORMAT:
        bad.append("the icon choices file has format %r (this version reads %d)" % (data.get("format"), FORMAT))
    if not isinstance(data.get("slots", {}), dict):
        bad.append("\"slots\" in the icon choices file is not an object")
    return (data if not bad else {}), bad


def _clean(slots):
    out = {}
    for sid, e in (slots or {}).items():
        if not isinstance(sid, str) or not isinstance(e, dict):
            continue
        src = e.get("source")
        if not isinstance(src, str) or not src.strip():
            continue
        item = {"source": src}
        if isinstance(e.get("tint"), bool):
            item["tint"] = e["tint"]
        out[sid] = item
    return out


_cache = {}


def user_choices(environ=None):
    if library_has_layer():
        return assets.user_choices(environ=environ)
    p = user_file(environ)
    try:
        st = os.stat(p)
        key = (p, st.st_mtime_ns, st.st_size)
    except OSError:
        return {}
    if _cache.get("key") != key:
        data, _bad = _read_raw(p)
        _cache.update(key=key, value=_clean(data.get("slots")))
    return {k: dict(v) for k, v in _cache["value"].items()}


def user_problems(environ=None):
    if library_has_layer() and hasattr(assets, "user_problems"):
        return assets.user_problems(environ=environ)
    return _read_raw(user_file(environ))[1]


def _check_entry(sid, entry):
    if not isinstance(sid, str) or not sid:
        raise ValueError("a slot id must be text")
    if entry is None:
        return None
    if not isinstance(entry, dict) or not isinstance(entry.get("source"), str) or not entry["source"].strip():
        raise ValueError("%s: a choice needs a \"source\"" % sid)
    if "tint" in entry and entry["tint"] is not None and not isinstance(entry["tint"], bool):
        raise ValueError("%s: \"tint\" must be true or false" % sid)
    return {k: v for k, v in entry.items() if v is not None}


def write_user_choices(changes, environ=None):
    """Apply {slot: entry | None} (None = back to the manifest) to the file at once: every entry
    is checked first (all or nothing), unknown fields are kept, the write is atomic. Returns the
    new {slot: entry}. A broken file is refused (ValueError), never overwritten silently."""
    if library_has_layer():
        return assets.write_user_choices(changes, environ=environ)
    checked = {sid: _check_entry(sid, e) for sid, e in (changes or {}).items()}
    p = user_file(environ)
    data, bad = _read_raw(p)
    if bad:
        raise ValueError("; ".join(bad))
    data = dict(data) if data else {}
    data["format"] = FORMAT
    slots = dict(data.get("slots") or {})
    for sid, e in checked.items():
        if e is None:
            slots.pop(sid, None)
        else:
            old = slots.get(sid) if isinstance(slots.get(sid), dict) else {}
            new = {k: v for k, v in old.items() if k not in ("source", "tint")}
            new.update(e)
            slots[sid] = new
    data["slots"] = {k: slots[k] for k in sorted(slots)}
    config.atomic_write(p, data)
    _cache.clear()
    return user_choices(environ)


def set_user_choice(slot, source, tint=None, environ=None):
    e = {"source": source}
    if tint is not None:
        e["tint"] = tint
    return write_user_choices({slot: e}, environ=environ)


def clear_user_choice(slot, environ=None):
    return write_user_choices({slot: None}, environ=environ)


def clear_user_choices(environ=None):
    return write_user_choices({s: None for s in user_choices(environ)}, environ=environ)


def resolve(manifest, sid, size=None, tint=None, environ=None):
    """manifest.resolve with the user's choice as step one (step "user")."""
    if library_has_layer():
        return manifest.resolve(sid, size, tint)
    s = manifest.slot(sid)
    size = size or max(s["sizes"])
    choice = user_choices(environ).get(sid)
    if choice:
        t = tint if tint is not None else choice.get("tint", s.get("tint", False))
        for cand in assets.source_candidates(choice["source"], environ):
            p = assets.find_in_source(cand, size, t)
            if p:
                return assets.Resolved(sid, "file", "user", path=p, tint=t, size=size)
    return manifest.resolve(sid, size, tint)
