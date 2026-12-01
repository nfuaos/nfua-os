"""The clean step: the user's own categories here, the system ones through the root helper.

    results = clean.run(ctx, ["thumbnails", "apt"], options={"journal": {...}}, helper=client)

Refused as a whole from an automation session (gate). Each category walks its folders again and removes
through its own Fence; a stale list from the scan is never used as what to delete.
"""

from nfua_cleanup import gate, scan


class Refused(Exception):
    pass


def plan(ctx, ids, drive=None, options=None):
    """What a clean of `ids` would do now (read only): the scan of exactly those categories."""
    rep = scan.run(ctx, drive=drive, system_too=True, only=set(ids))
    out = []
    for e in rep["categories"]:
        o = (options or {}).get(e["id"])
        if e["id"] == "journal":
            from nfua_cleanup.system import Journal
            Journal.option_args(o)                       # ValueError for a choice that is not offered
            o = o or Journal.DEFAULT
            key = o.get("vacuum_size")
            e["size"] = e["options"]["estimates"].get(key, e["size"]) if key else e["size"]
        if e["id"] == "kernels":
            vs = (o or {}).get("versions") or []
            rows = {r["version"]: r for r in e["options"]["kernels"]}
            e["chosen"] = [rows[v] for v in vs if v in rows and not rows[v]["blocked"]]
            e["refused"] = [v for v in vs if v not in rows or rows[v]["blocked"]]
            e["size"] = sum(r["size"] for r in e["chosen"])
        e["option"] = o
        out.append(e)
    missing = sorted(set(ids) - {e["id"] for e in out})
    return {"drive": rep["drive"], "categories": out, "unknown_or_other_drive": missing,
            "total": sum(e["size"] for e in out if e["available"]), "deletes_nothing": True}


def run(ctx, ids, options=None, helper=None, report=None, env=None):
    """Clean the categories `ids`; [{"id", "freed", "files", "problems", ...}]. `report(id, freed)` is
    called as work goes on. System ids need `helper` (client.Client)."""
    why = gate.refusal(env)
    if why:
        raise Refused(why)
    options = options or {}
    out = []
    for cid in ids:
        cat = scan.by_id(cid)
        if cat is None:
            out.append({"id": cid, "freed": 0, "files": 0, "problems": ["unknown category"]})
            continue
        if cat.system:
            if helper is None:
                out.append({"id": cid, "freed": 0, "files": 0, "problems": ["the system part is not installed"]})
                continue
            try:
                r = helper.clean(cid, options.get(cid) or {})
            except Exception as e:
                r = {"freed": 0, "files": 0, "problems": [getattr(e, "words", lambda: str(e))()]}
            out.append(dict(r, id=cid))
        else:
            r = cat.clean(ctx, options.get(cid), report=(lambda f, c=cid: report and report(c, f)))
            out.append(dict(r.json(), id=cid))
        if report:
            report(cid, out[-1].get("freed", 0))
    return out
