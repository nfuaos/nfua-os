"""Icon look: one variant per icon FAMILY (the user's sets: Apps & Admin Tools base / Blue / Carbon
..., Folders Classic / Esports, Start menu categories, Settings line / sharp, Start button colours).

The families are DATA: `data/icon-families.json` (built in) plus the user's own file of the same
name in Studio's data folder (`~/.local/share/nfua/studio/icon-families.json`), which adds or
replaces families and named looks, so a new set is one more entry.

A family is applied in one of two ways:
  kind "slots"  the variant's pictures go into the user's icon file (icons.json, the library's
                user layer) for the mapped slots: {set name: slot id}; "default" (no folder) =
                those slots back to the apps' own pictures
  kind "key"    the owning app's own setting (`--set KEY=VALUE` through its documented hooks)

    load()                       {"families", "looks", "roots", "problems"}
    folder(data, fam, var)       the variant's set folder (or None)
    slot_changes(data, fam, var) ({slot: entry | None}, [missing set names])
    current_slots(data, fam, choices)   the variant in force, None = mixed / the user's own picks
    listing()                    for --icon-looks --json
"""
import json
import os

from nfua_common import assets, paths

from . import SHORT

FILE = "icon-families.json"
BUILTIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", FILE)
KIND = "nfua-icon-families"
PROBE = 48                               # a size to look for a variant's picture of a name


def user_file(environ=None):
    return os.path.join(paths.data_dir(SHORT, environ=environ), FILE)


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None, []
    except (OSError, ValueError) as e:
        return None, ["%s cannot be read (%s)" % (path, e)]
    if not isinstance(data, dict) or data.get("format") != 1 or not isinstance(data.get("families", {}), dict):
        return None, ["%s is not an icon families file of format 1" % path]
    return data, []


def check_family(fid, fam):
    """[] or plain sentences about what is wrong with family FID."""
    bad = []
    if not isinstance(fam, dict):
        return ["%s: must be an object" % fid]
    kind = fam.get("kind")
    vs = fam.get("variants")
    if kind not in ("slots", "key"):
        bad.append("%s: kind must be slots or key" % fid)
    if not isinstance(vs, dict) or not vs:
        bad.append("%s: needs variants" % fid)
        return bad
    if kind == "slots":
        if not isinstance(fam.get("map"), dict) or not fam["map"] or \
                not all(isinstance(k, str) and isinstance(v, str) for k, v in fam["map"].items()):
            bad.append("%s: needs a map of set names to slot ids" % fid)
        for vid, v in vs.items():
            if not isinstance(v, dict) or ("folder" in v and not isinstance(v["folder"], str)):
                bad.append("%s/%s: folder must be text" % (fid, vid))
    if kind == "key":
        if not isinstance(fam.get("app"), str) or not isinstance(fam.get("key"), str):
            bad.append("%s: needs app and key" % fid)
        for vid, v in vs.items():
            if not isinstance(v, dict) or "value" not in v:
                bad.append("%s/%s: needs a value" % (fid, vid))
    return bad


def load(environ=None):
    """The built-in families with the user's file on top."""
    base, problems = _read(BUILTIN)
    base = base or {"families": {}, "looks": {}, "roots": []}
    out = {"families": dict(base.get("families") or {}), "looks": dict(base.get("looks") or {}),
           "roots": list(base.get("roots") or []), "problems": problems}
    mine, more = _read(user_file(environ))
    out["problems"] += more
    if mine:
        out["families"].update(mine.get("families") or {})
        out["looks"].update(mine.get("looks") or {})
        out["roots"] = list(mine.get("roots") or []) + out["roots"]
    for fid in list(out["families"]):
        bad = check_family(fid, out["families"][fid])
        if bad:
            out["problems"] += bad
            del out["families"][fid]
    return out


def roots(data, environ=None):
    """The folders a variant's folder is looked up in: the families' roots, then the library's."""
    out = [os.path.expanduser(r) for r in data.get("roots") or [] if isinstance(r, str)]
    return out + assets.source_roots(environ)


def folder(data, fid, vid, environ=None):
    v = data["families"][fid]["variants"].get(vid) or {}
    f = v.get("folder")
    if not f:
        return None
    f = os.path.expanduser(f)
    if os.path.isabs(f):
        return f if os.path.isdir(f) else None
    for r in roots(data, environ):
        p = os.path.join(r, f)
        if os.path.isdir(p):
            return os.path.realpath(p)
    return None


def _source(folder_path, name, environ=None):
    """The icons.json source for NAME in FOLDER: relative to a library asset folder when it is in
    one (portable), else the full path."""
    for r in assets.source_roots(environ):
        r = os.path.realpath(r)
        if folder_path.startswith(r + os.sep):
            return os.path.join(os.path.relpath(folder_path, r), name)
    return os.path.join(folder_path, name)


def slot_changes(data, fid, vid, environ=None):
    """({slot: entry or None}, [set names with no picture in the variant]) for a slots family.
    Raises ValueError for an unknown variant or a folder that is not there."""
    fam = data["families"][fid]
    if vid not in fam["variants"]:
        raise ValueError("%s has no variant %r" % (fid, vid))
    if not fam["variants"][vid].get("folder"):
        return {sid: None for sid in fam["map"].values()}, []
    f = folder(data, fid, vid, environ)
    if f is None:
        raise ValueError("the set folder of %s / %s is not there (%s)" % (
            fam.get("title", fid), fam["variants"][vid].get("title", vid), fam["variants"][vid]["folder"]))
    out, missing = {}, []
    for name, sid in sorted(fam["map"].items()):
        if assets.find_in_source(os.path.join(f, name), PROBE):
            out[sid] = {"source": _source(f, name, environ)}
        else:
            missing.append(name)
            out[sid] = None
    return out, missing


def _source_folder(source, environ=None):
    for cand in assets.source_candidates(source, environ):
        d = os.path.dirname(cand)
        if os.path.isdir(d):
            return os.path.realpath(d)
    return None


def current_slots(data, fid, choices, environ=None):
    """The variant of a slots family in force: "default" when none of its slots is chosen, the
    variant whose folder holds every chosen picture, else None (mixed: the user's own picks)."""
    fam = data["families"][fid]
    chosen = {sid: choices[sid] for sid in fam["map"].values() if sid in choices}
    if not chosen:
        return "default" if any(not v.get("folder") for v in fam["variants"].values()) else None
    dirs = {_source_folder(e.get("source", ""), environ) for e in chosen.values()}
    if len(dirs) != 1 or None in dirs:
        return None
    d = dirs.pop()
    for vid, v in fam["variants"].items():
        if v.get("folder") and folder(data, fid, vid, environ) == d:
            return vid
    return None


def listing(environ=None, current=None):
    data = load(environ)
    fams = []
    for fid, fam in data["families"].items():
        vs = []
        for vid, v in fam["variants"].items():
            row = {"id": vid, "title": v.get("title", vid)}
            if fam["kind"] == "slots":
                row["available"] = (not v.get("folder")) or folder(data, fid, vid, environ) is not None
            else:
                row["value"] = v["value"]
            vs.append(row)
        f = {"id": fid, "title": fam.get("title", fid), "kind": fam["kind"], "variants": vs}
        if fam["kind"] == "key":
            f.update(app=fam["app"], key=fam["key"])
        else:
            f["slots"] = len(fam["map"])
        if current is not None:
            f["current"] = current.get(fid)
        fams.append(f)
    return {"families": fams, "looks": data["looks"], "file": user_file(environ), "problems": data["problems"]}
