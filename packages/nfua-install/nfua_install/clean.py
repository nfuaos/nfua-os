"""`nfua-install --updates clean ...`: Remove old (user side).

    clean --plan [--json]              what can go: {"items": [{"kind", "name", "bytes", ...}], "bytes"}
    clean [KIND...]                    run it (KIND: kernel cache set autoremove; none = all). Unneeded packages
                                       (autoremove) only with --accept-remove naming exactly their list: without
                                       it the job stops first with exit 3 and a confirm line
kernel: old kernels (the running one and the newest other one always stay); cache: apt's cached .debs that are
not the installed version of an installed package (those stay: the next update's Undo needs them); set: update
sets that cannot be undone any more, and the older undoable ones (the newest undoable set stays); autoremove:
`apt-get autoremove`'s exact list.
"""

import json
import os

from nfua_common import paths
from nfua_install import aptplan, aptread, names, rollback

KINDS = ("kernel", "cache", "set", "autoremove")


def root():
    return paths.test_env("NFUA_INSTALL_ROOT")


def plan():
    inst = aptread.installed()
    k = rollback.kernels(inst, rollback.running_kernel(root()))
    items = []
    for abi in k["remove"]:
        pk = k["packages"].get(abi, [])
        items.append({"kind": "kernel", "name": abi, "packages": pk,
                      "bytes": sum((inst.get(n) or {}).get("size", 0) for n in pk)})
    for c in rollback.cache_plan(inst, root()):
        items.append({"kind": "cache", "name": c["file"], "package": c["name"], "version": c["version"],
                      "bytes": c["bytes"]})
    sets = rollback.summary(root(), inst)
    newest_ok = next((s["id"] for s in sets if s["undoable"]), None)
    for s in sets:
        if s["id"] != newest_ok:
            items.append({"kind": "set", "name": s["id"], "bytes": s["bytes"], "undoable": s["undoable"],
                          "why": s["why"], "time": s["time"]})
    ar = aptplan.simulate({"op": "autoremove", "packages": [], "accept": {"remove": [], "downgrade": []}})
    for e in ar["remove"]:
        n = e["name"].split(":", 1)[0]
        items.append({"kind": "autoremove", "name": n, "version": e.get("version", ""),
                      "bytes": (inst.get(n) or {}).get("size", 0)})
    by = {kd: sum(i["bytes"] for i in items if i["kind"] == kd) for kd in KINDS}
    return {"items": items, "bytes": sum(by.values()), "by_kind": by, "kernels": {"running": k["running"],
            "keep": k["keep"]}, "errors": ar["errors"]}


def main(pos, out, js, accept_remove=(), plan_only=False, address=None):
    from nfua_install import client, updates
    kinds = [x for x in pos if x != "--run"]
    if any(x not in KINDS for x in kinds):
        return updates._usage()
    kinds = kinds or list(KINDS)
    p = plan()
    if plan_only:
        if js:
            print(json.dumps(p, indent=1))
        else:
            for kd in KINDS:
                its = [i for i in p["items"] if i["kind"] == kd]
                if its:
                    print("%-10s %3d item(s)  %s" % (kd, len(its), updates.fmt_size(p["by_kind"][kd])))
            print("Space freed: %s" % updates.fmt_size(p["bytes"]))
        return updates.EXIT_OK
    items = [i for i in p["items"] if i["kind"] in kinds]
    if not items:
        out("done", "", 100, "Nothing to remove", ok=True, nothing=True, bytes=0)
        return updates.EXIT_OK
    ar = [i["name"] for i in items if i["kind"] == "autoremove"]
    if ar and sorted(accept_remove) != sorted(ar):
        out("confirm", "", None, "These packages are not needed by anything any more; only this exact list will be "
            "removed", kind="NeedsConfirmation", unaccepted={"remove": ar, "downgrade": []},
            red=[["remove", i["name"], i.get("version", "")] for i in items if i["kind"] == "autoremove"],
            plan=p)
        return updates.EXIT_CONFIRM
    rc = updates.refused_here(out, address)
    if rc is not None:
        return rc
    if not client.at_least(client.helper_version(), names.HELPER_FOR["clean"]):
        out("error", "", None, client.WORDS["Outdated"], kind="Outdated")
        return updates.EXIT_REFUSED
    req = {"kernels": sorted({n for i in items if i["kind"] == "kernel" for n in i["packages"]}),
           "cache": [i["name"] for i in items if i["kind"] == "cache"],
           "sets": [i["name"] for i in items if i["kind"] == "set"]}
    freed, changed, res = 0, False, {"ok": True, "rc": 0}
    r = updates.Runner(out, address)
    out("start", "", None, "Removing old files")
    if req["kernels"] or req["cache"] or req["sets"]:
        try:
            res = r.run("Clean", req)
        except Exception as e:
            return updates._error(out, e)
        freed += res.get("bytes", 0)
        changed = changed or bool(req["kernels"]) and r.installing
        if not res.get("ok"):
            return updates.finish(out, "clean", req["kernels"], res, changed, {"freed": freed})
    if ar:
        r2 = updates.Runner(out, address)
        try:
            res = r2.run("Run", {"op": "autoremove", "packages": [], "accept": {"remove": ar, "downgrade": []}})
        except Exception as e:
            return updates._error(out, e)
        changed = changed or r2.installing
        if res.get("ok"):
            freed += sum(i["bytes"] for i in items if i["kind"] == "autoremove")
    res = dict(res, bytes=freed)
    return updates.finish(out, "clean", req["kernels"] + ar, res, changed, {"freed": freed}, runner=r)
