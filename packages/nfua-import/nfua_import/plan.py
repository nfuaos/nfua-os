"""From a device's bundles to what an import would do: groups by date, which bundles are new,
the folder each group goes to and where every file lands."""
import os
import re
import time

from . import media, settings, state as statemod


def is_new(b, imported):
    return not all(statemod.key(f["rel"], f["size"]) in imported for f in b["files"])


def make_groups(bundles, gap_hours):
    """Oldest first in time, newest group first in the list. gap_hours 0: one group per day."""
    seq = sorted(bundles, key=lambda b: (b["time"], b["key"]))
    groups, cur = [], None
    for b in seq:
        if cur is not None:
            if gap_hours and gap_hours > 0:
                split = b["time"] - cur["end"] > gap_hours * 3600
            else:
                split = time.localtime(b["time"])[:3] != time.localtime(cur["end"])[:3]
            if split:
                cur = None
        if cur is None:
            cur = {"start": b["time"], "end": b["time"], "bundles": [], "name": ""}
            groups.append(cur)
        cur["bundles"].append(b)
        cur["end"] = b["time"]
    groups.reverse()
    for i, g in enumerate(groups):
        g["index"] = i + 1
        g["bundles"].sort(key=lambda b: (b["time"], b["key"]), reverse=True)
    return groups


def _clean_part(p):
    p = re.sub(r"\s{2,}", " ", p)
    p = re.sub(r"[ _\-.,]+$", "", p)
    p = re.sub(r"^[ _\-.,]+", "", p)
    return p.strip()


def folder_name(pattern, start, name=""):
    """'YYYY-MM-DD Name' -> '2026-11-19 Trip'; without a name the name part goes ('2026-11-19')."""
    lt = time.localtime(start)
    name = re.sub(r'[\x00-\x1f/\\:*?"<>|]', "_", (name or "").strip())
    vals = {"YYYY": "%04d" % lt.tm_year, "YY": "%02d" % (lt.tm_year % 100), "MM": "%02d" % lt.tm_mon,
            "DD": "%02d" % lt.tm_mday, "Name": name}
    out = re.sub(r"YYYY|YY|MM|DD|Name", lambda m: vals[m.group(0)], pattern)
    parts = [_clean_part(p) for p in out.split("/")]
    parts = [p for p in parts if p and p not in (".", "..")]
    return "/".join(parts) or vals["YYYY"] + "-" + vals["MM"] + "-" + vals["DD"]


def targets(group, s, dest=None):
    """{kind: folder} for the group (photos and their Live Photo videos go to Pictures,
    plain videos to Videos)."""
    dest = dest or settings.destinations(s)
    sub = folder_name(s.get("pattern") or settings.DEFAULT_PATTERN, group["start"], group.get("name", ""))
    return {k: os.path.join(dest[k], *sub.split("/")) for k in ("photo", "video")}


def build(dev, files, s=None, st=None, all_items=False):
    """The plan of one device: {device, groups: [{index, start, end, name, count, new, size,
    folder_photo, folder_video, bundles:[...]}], totals}."""
    s = settings.load() if s is None else s
    st = statemod.State() if st is None else st
    imported = st.imported_keys(dev["id"])
    bl = media.bundles(files)
    for b in bl:
        b["new"] = is_new(b, imported)
        b["selected"] = b["new"] or all_items or not s.get("only_new", True)
    groups = make_groups(bl, s.get("gap_hours", 4))
    return {"device": dev, "groups": groups, "last_import": st.last_import(dev["id"]),
            "dest": settings.destinations(s)}


def selected(plan):
    return [b for g in plan["groups"] for b in g["bundles"] if b.get("selected")]


def summary(plan, s=None):
    """JSON-ready form of a plan (for --plan and the tests)."""
    s = settings.load() if s is None else s
    gs = []
    for g in plan["groups"]:
        tg = targets(g, s, plan["dest"])
        bs = g["bundles"]
        gs.append({"index": g["index"], "start": g["start"], "end": g["end"], "name": g.get("name", ""),
                   "items": len(bs), "new": sum(1 for b in bs if b["new"]),
                   "selected": sum(1 for b in bs if b.get("selected")),
                   "photos": sum(1 for b in bs if b["kind"] == "photo"),
                   "videos": sum(1 for b in bs if b["kind"] == "video"),
                   "size": sum(b["size"] for b in bs),
                   "folder_photo": tg["photo"], "folder_video": tg["video"],
                   "bundles": [{"key": b["key"], "kind": b["kind"], "new": b["new"], "selected": bool(b.get("selected")),
                                "time": b["time"], "time_from": b["time_src"], "live": b["live"],
                                "files": [f["rel"] for f in b["files"]], "size": b["size"]} for b in bs]})
    sel = selected(plan)
    return {"device": {k: plan["device"].get(k) for k in ("id", "name", "kind", "uri", "path", "locked")},
            "last_import": plan["last_import"], "destinations": plan["dest"],
            "pattern": s.get("pattern"), "gap_hours": s.get("gap_hours"),
            "delete_after": bool(s.get("delete_after")),
            "items": sum(len(g["bundles"]) for g in plan["groups"]),
            "new": sum(1 for g in plan["groups"] for b in g["bundles"] if b["new"]),
            "selected": len(sel), "selected_size": sum(b["size"] for b in sel),
            "groups": gs}
