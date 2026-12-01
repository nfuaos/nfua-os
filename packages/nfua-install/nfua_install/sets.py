"""Update sets on the user side: the list for the page, Undo (plan, confirm, helper), the after-change hooks an
automatic run left pending. The store itself is root's (rollback.py); this only reads it."""

import json
import os

from nfua_common import paths
from nfua_install import aptplan, aptread, names, rollback


def root():
    return paths.test_env("NFUA_INSTALL_ROOT")


def summary():
    return rollback.summary(root(), aptread.installed())


def _ack_path():
    try:
        from nfua_common import paths
        d = paths.state_dir("install")
    except Exception:
        d = os.path.join(os.path.expanduser("~"), ".local", "state", "nfua", "install")
    return os.path.join(d, "hooks-done.json")


def _acked():
    try:
        with open(_ack_path(), encoding="utf-8") as f:
            return set(json.load(f))
    except (OSError, ValueError, TypeError):
        return set()


def hooks_pending():
    """Ids of automatic sets whose after-change hooks have not run as the user yet."""
    done = _acked()
    return [s["id"] for s in rollback.all_sets(root()) if s.get("hooks_pending") and s["id"] not in done
            and s.get("state") in ("installed", "failed")]


def hooks_done():
    p = _ack_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    ids = sorted(_acked() | set(hooks_pending()))[-200:]
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(ids, f)
    os.replace(p + ".tmp", p)


def undo(out, sid, accept_remove=(), accept_downgrade=(), plan_only=False, address=None):
    from nfua_install import client, updates
    if not rollback.valid_id(sid):
        out("error", "", None, "not an update set id: %s" % sid, kind="Invalid")
        return updates.EXIT_USAGE
    s = rollback.read(sid, root())
    inst = aptread.installed()
    ok, why = rollback.undo_check(s, inst)
    if not ok:
        out("error", "", None, "This update cannot be undone: %s" % why, kind="NotUndoable")
        return updates.EXIT_FAILED
    debs, drop = rollback.undo_parts(s, inst, root())
    req = {"op": "undo", "packages": [], "accept": {"remove": list(accept_remove), "downgrade": list(accept_downgrade)},
           "_debs": debs, "_drop": drop}
    out("plan", "", 0, "Checking what Undo will change")
    plan = aptplan.simulate(req)
    red = aptplan.red_lines(plan)
    summ = {"downgrade": [updates._row(e) for e in plan["downgrade"]], "remove": plan["remove"],
            "install": [updates._row(e, True) for e in plan["install"]], "upgrade": [updates._row(e) for e in plan["upgrade"]],
            "red": red, "errors": plan["errors"], "set": sid}
    if not plan["ok"]:
        out("error", "", None, "; ".join(plan["errors"]) or "apt-get could not plan this", kind="Failed", plan=summ)
        return updates.EXIT_FAILED
    out("plan", "", 100, "%d to go back, %d to remove" % (len(plan["downgrade"]), len(plan["remove"])), plan=summ)
    if plan_only:
        out("done", "", 100, "Plan only: nothing was changed", ok=True, plan=summ)
        return updates.EXIT_OK
    bad = aptplan.unaccepted(plan, req)
    if bad["remove"] or bad["downgrade"]:
        out("confirm", "", None, "Undo goes back to older versions and removes what the update added; confirm it "
            "first", kind="NeedsConfirmation", unaccepted=bad, red=red, plan=summ)
        return updates.EXIT_CONFIRM
    rc = updates.refused_here(out, address)
    if rc is not None:
        return rc
    if not client.at_least(client.helper_version(), names.HELPER_FOR["undo"]):
        out("error", "", None, client.WORDS["Outdated"], kind="Outdated")
        return updates.EXIT_REFUSED
    r = updates.Runner(out, address)
    out("start", "", None, "Undoing update %s" % sid)
    try:
        res = r.run("Undo", {"set": sid, "accept": req["accept"]})
    except Exception as e:
        return updates._error(out, e)
    return updates.finish(out, "undo", [c["name"] for c in s["changes"]], res, r.installing, {"undo_of": sid},
                          runner=r)
