"""Icon packs: a folder (or a .zip of one) with `nfua-icon-pack.json` and the pictures.

    export_pack(dest, name, author, choices=None)   the user's chosen icons as a pack
    plan_import(path, cat)    what a pack would set, slot by slot, with the picture checks
    apply_import(plan)        copies the usable icons into the Studio's store and saves them
                              all at once (one backup: one undo puts everything back)

A pack never reaches outside its own folder: names with "..", absolute names, links that
point out, and oversized zips are refused."""
import datetime
import json
import os
import re
import shutil
import tempfile
import time
import zipfile

from nfua_common import assets

from . import picture, store, userlayer

LIST_NAME = "nfua-icon-pack.json"
KIND = "nfua-icon-pack"
FORMAT = 1
ZIP_MAX_BYTES = 200 * 1024 * 1024
ZIP_MAX_FILES = 20000


class PackError(ValueError):
    pass


def icon_of_source(source, environ=None):
    """The Icon a saved source text stands for (None when it is not found)."""
    for cand in assets.source_candidates(source, environ):
        if os.path.isfile(cand):
            return picture.locate(cand)
        folder, name = os.path.dirname(cand), os.path.basename(cand)
        if not os.path.isdir(folder):
            continue
        layout = "set" if any(os.path.isdir(os.path.join(folder, s)) for s in picture.SET_SUBS) else "plain"
        ic = picture.Icon(folder, name, layout)
        if ic.files():
            return ic
    return None


def _safe(text):
    return re.sub(r"[^A-Za-z0-9._-]", "_", text)


def export_pack(dest, name, author="", choices=None, environ=None):
    """Write the user's chosen icons (or CHOICES) as a pack: a folder, or a .zip when DEST ends in
    .zip. Returns {"path", "slots": n, "missing": [slot ids whose picture is gone]}."""
    choices = userlayer.user_choices(environ) if choices is None else choices
    as_zip = dest.lower().endswith(".zip")
    work = tempfile.mkdtemp(prefix=".pack-", dir=os.path.dirname(os.path.abspath(dest)) or ".")
    try:
        listing, missing = {}, []
        for sid in sorted(choices):
            ch = choices[sid]
            ic = icon_of_source(ch["source"], environ)
            if ic is None:
                missing.append(sid)
                continue
            sub = os.path.join("icons", _safe(sid))
            for kind, _z, p in ic.files():
                rel = os.path.join(sub, kind if (ic.layout == "set" and kind != "png") else "", os.path.basename(p))
                if ic.layout == "set" and kind == "png":
                    rel = os.path.join(sub, os.path.basename(os.path.dirname(p)), os.path.basename(p))
                t = os.path.join(work, rel)
                os.makedirs(os.path.dirname(t), exist_ok=True)
                shutil.copyfile(p, t)
            entry = {"icon": "%s/%s" % (sub.replace(os.sep, "/"), ic.name)}
            if "tint" in ch:
                entry["tint"] = ch["tint"]
            listing[sid] = entry
        data = {"format": FORMAT, "kind": KIND, "name": name, "author": author,
                "made": datetime.date.today().isoformat(), "slots": listing}
        with open(os.path.join(work, LIST_NAME), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, ensure_ascii=False)
            f.write("\n")
        if as_zip:
            tmpzip = dest + ".tmp%d" % os.getpid()
            with zipfile.ZipFile(tmpzip, "w", zipfile.ZIP_DEFLATED) as z:
                for root, _dirs, files in os.walk(work):
                    for fn in sorted(files):
                        full = os.path.join(root, fn)
                        z.write(full, os.path.relpath(full, work))
            os.replace(tmpzip, dest)
        else:
            if os.path.exists(dest):
                if not os.path.isdir(dest) or os.listdir(dest):
                    raise PackError("%s already exists and is not an empty folder" % dest)
                os.rmdir(dest)
            os.rename(work, dest)
            work = None
        return {"path": dest, "slots": len(listing), "missing": missing}
    finally:
        if work and os.path.isdir(work):
            shutil.rmtree(work, ignore_errors=True)


def _unzip(path, into):
    return _unzip_any(path, into, LIST_NAME)


def _unzip_any(path, into, list_name):
    """Unpack a zip safely into INTO; returns the folder that holds LIST_NAME (a zip of the
    folder itself is stepped into)."""
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        if len(infos) > ZIP_MAX_FILES:
            raise PackError("the zip holds more than %d files" % ZIP_MAX_FILES)
        if sum(i.file_size for i in infos) > ZIP_MAX_BYTES:
            raise PackError("the zip unpacks to more than 200 MB")
        for i in infos:
            n = i.filename
            if n.startswith(("/", "\\")) or ".." in re.split(r"[\\/]", n) or re.match(r"^[A-Za-z]:", n):
                raise PackError("the zip has an unsafe name: %s" % n)
            if (i.external_attr >> 16) & 0o170000 == 0o120000:
                raise PackError("the zip holds a link: %s" % n)
        z.extractall(into)
    # a zip of the folder itself: step into it
    names = [n for n in os.listdir(into) if not n.startswith("__MACOSX")]
    if list_name not in names and len(names) == 1 and os.path.isdir(os.path.join(into, names[0])):
        return os.path.join(into, names[0])
    return into


def _inside(path, root):
    rp, rr = os.path.realpath(path), os.path.realpath(root)
    return rp == rr or rp.startswith(rr.rstrip(os.sep) + os.sep)


class Plan:
    def __init__(self, path, root, data, rows, temp=None):
        self.path, self.root, self.data, self.rows, self.temp = path, root, data, rows, temp

    @property
    def name(self):
        return self.data.get("name") or os.path.basename(self.path.rstrip(os.sep))

    def usable(self):
        return [r for r in self.rows if r["known"] and r["level"] != "error"]

    def as_dict(self):
        return {"pack": self.name, "author": self.data.get("author", ""), "path": self.path,
                "slots": [{k: v for k, v in r.items() if k != "icon"} for r in self.rows],
                "usable": len(self.usable())}

    def close(self):
        if self.temp and os.path.isdir(self.temp):
            shutil.rmtree(self.temp, ignore_errors=True)
            self.temp = None


def plan_import(path, cat, environ=None):
    """Read a pack and check every icon in it. Raises PackError when it is not a usable pack."""
    path = os.path.abspath(os.path.expanduser(path))
    temp = None
    if os.path.isfile(path) and path.lower().endswith(".zip"):
        base = picture.store_dir(environ)
        os.makedirs(base, exist_ok=True)
        temp = tempfile.mkdtemp(prefix=".unzip-", dir=base)
        try:
            root = _unzip(path, temp)
        except (zipfile.BadZipFile, OSError) as e:
            shutil.rmtree(temp, ignore_errors=True)
            raise PackError("not a zip that can be read (%s)" % e) from None
        except PackError:
            shutil.rmtree(temp, ignore_errors=True)
            raise
    elif os.path.isdir(path):
        root = path
    else:
        raise PackError("pick a pack folder or a .zip of one")
    lp = os.path.join(root, LIST_NAME)
    try:
        with open(lp, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        if temp:
            shutil.rmtree(temp, ignore_errors=True)
        raise PackError("%s is missing or not JSON (%s)" % (LIST_NAME, e)) from None
    if not isinstance(data, dict) or data.get("kind") != KIND or data.get("format") != FORMAT \
            or not isinstance(data.get("slots"), dict):
        if temp:
            shutil.rmtree(temp, ignore_errors=True)
        raise PackError("%s is not an icon pack list of format %d" % (LIST_NAME, FORMAT))
    rows = []
    for sid in sorted(data["slots"]):
        e = data["slots"][sid]
        slot = cat.get(sid)
        row = {"slot": sid, "known": slot is not None, "level": "error", "messages": [], "tint": None, "icon": None}
        rows.append(row)
        if not isinstance(e, dict) or not isinstance(e.get("icon"), str):
            row["messages"] = ["the entry has no \"icon\""]
            continue
        if "tint" in e and isinstance(e["tint"], bool):
            row["tint"] = e["tint"]
        rel = e["icon"]
        full = os.path.normpath(os.path.join(root, rel))
        if os.path.isabs(rel) or ".." in re.split(r"[\\/]", rel) or not _inside(full, root):
            row["messages"] = ["the icon points outside the pack"]
            continue
        ic = picture.locate(full) if os.path.isfile(full) else icon_of_source(full, environ)
        if ic is None or not ic.files():
            row["messages"] = ["no picture found at %s" % rel]
            continue
        if any(not _inside(p, root) for _k, _z, p in ic.files()):
            row["messages"] = ["a picture of it links outside the pack"]
            continue
        if slot is None:
            row["messages"] = ["no such icon place on this system (skipped)"]
            row["level"] = "warn"
            row["icon"] = ic
            continue
        tint = row["tint"] if row["tint"] is not None else slot.tint
        msgs = picture.check(ic, slot.sizes, tint)
        row["messages"] = [m[1] for m in msgs if m[0] != "ok"]
        row["level"] = picture.worst(msgs)
        row["icon"] = ic
    return Plan(path, root, data, rows, temp)


def keep_icons(plan, environ=None, kind="packs"):
    """Copy every usable icon of PLAN into the store (a new folder); returns {slot: entry} with
    "source" entries pointing there. Nothing is saved as a choice here."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest_root = os.path.join(picture.store_dir(environ), kind, "%s-%s-%d" % (_safe(plan.name)[:40], stamp, os.getpid()))
    changes = {}
    try:
        for r in plan.usable():
            ic = r["icon"]
            sub = os.path.join(dest_root, _safe(r["slot"]))
            for _k, _z, p in ic.files():
                t = os.path.join(sub, os.path.relpath(p, ic.folder))
                os.makedirs(os.path.dirname(t), exist_ok=True)
                shutil.copyfile(p, t)
            e = {"source": os.path.join(sub, ic.name)}
            if r["tint"] is not None:
                e["tint"] = r["tint"]
            changes[r["slot"]] = e
    except BaseException:
        shutil.rmtree(dest_root, ignore_errors=True)
        raise
    return changes


def apply_import(plan, environ=None):
    """Copy every usable icon of the plan into the store and save them all at once."""
    from . import gate
    gate.check(environ)
    changes = {}
    try:
        changes = keep_icons(plan, environ)
        if changes:
            store.save(changes, "Import icon pack %s (%d icons)" % (plan.name, len(changes)), environ)
    finally:
        plan.close()
    folder = os.path.dirname(os.path.dirname(next(iter(changes.values()))["source"])) if changes else None
    return {"pack": plan.name, "set": sorted(changes), "folder": folder}
