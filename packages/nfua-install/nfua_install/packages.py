"""`nfua-install --packages ...`: one headless package job for other NFUA programs (Device Manager's driver
switch): install some packages and remove others in ONE helper Run (one password, removals in red, its own
update set with Undo, the after-change hooks). Same JSON lines and exit codes as `--updates install`.

    nfua-install --packages --install A,B[:i386] --remove C,D [--accept-remove LIST] [--accept-downgrade LIST]
                 --reason TEXT --from APP [--restore-type driver|install] [--skip-restore] [--plan]
                 [--json-progress]

--plan only simulates (allowed from an automation session); everything else is refused there. Every removal and
downgrade, the named --remove packages included, must be accepted (--accept-remove / --accept-downgrade, after
the user saw them in red): else the job stops at a "confirm" line with exit 3 before any password.
The restore point: when nfua-restore is installed, its apt hook makes one before dpkg changes anything (no
second password); the helper labels it with --reason and the type (Driver when --from is Device Manager, else
Install; --restore-type to choose). --skip-restore: no point for this run (NFUA_RESTORE_SKIP=1). Without
nfua-restore nothing of this happens. A package's own questions (licences) come as "question" lines, answered on
stdin, as with --updates.
"""

import re
import sys

from nfua_install import aptplan, names

_FROM = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


def _list(v):
    return [x for x in re.split(r"[,\s]+", v or "") if x]


def parse(argv):
    o = {"install": [], "remove": [], "accept_remove": [], "accept_downgrade": [], "reason": "", "from": "",
         "restore_type": None, "skip_restore": False, "plan": False}
    it = iter(argv)
    for x in it:
        if x in ("--install", "--remove", "--accept-remove", "--accept-downgrade"):
            o[x[2:].replace("-", "_")] += _list(next(it, ""))
        elif x == "--reason":
            o["reason"] = next(it, "")
        elif x == "--from":
            o["from"] = next(it, "")
        elif x == "--restore-type":
            o["restore_type"] = next(it, "")
        elif x == "--skip-restore":
            o["skip_restore"] = True
        elif x == "--plan":
            o["plan"] = True
        else:
            raise ValueError("unknown argument %r" % x)
    if not (o["install"] or o["remove"]):
        raise ValueError("--install or --remove is needed")
    if not o["reason"].strip() or not _FROM.match(o["from"] or ""):
        raise ValueError("--reason TEXT and --from APP are needed")
    if o["restore_type"] is None:
        o["restore_type"] = "driver" if o["from"] == "nfua-devmgr" else "install"
    if o["restore_type"] not in ("driver", "install"):
        raise ValueError("--restore-type is driver or install")
    return o


def main(argv):
    from nfua_install import aptread, client, updates
    js = "--json-progress" in argv or "--json" in argv
    argv = [a for a in argv if a not in ("--json-progress", "--json")]
    out = updates.Out(js)
    try:
        o = parse(argv)
        req = names.check_request({"op": "change", "packages": o["install"], "remove": o["remove"],
                                   "accept": {"remove": o["accept_remove"], "downgrade": o["accept_downgrade"]},
                                   "note": ("%s (from %s)" % (o["reason"].strip(), o["from"]))[:300],
                                   "restore": {"type": o["restore_type"].capitalize(), "skip": o["skip_restore"]},
                                   "token": "0" * 32})
    except (ValueError, names.Invalid) as e:
        out("error", "", None, str(e), kind="Invalid")
        if not js:
            print(__doc__, file=sys.stderr)
        return updates.EXIT_USAGE
    did_update_once = False
    if not o["plan"] and aptread.lists_empty():
        rc = updates.refused_here(out)
        if rc is not None:
            return rc
        if not client.at_least(client.helper_version(), names.HELPER_FOR["packages"]):
            out("error", "", None, client.WORDS["Outdated"], kind="Outdated")
            return updates.EXIT_REFUSED
        ok, err_rc = updates._refresh_once(out)
        if not ok:
            return err_rc
        did_update_once = True
    out("plan", "", 0, "Checking what will change")
    plan = aptplan.simulate(req)
    if not plan["ok"] and not o["plan"] and not did_update_once and aptplan.has_missing_candidate(plan):
        rc = updates.refused_here(out)
        if rc is not None:
            return rc
        if not client.at_least(client.helper_version(), names.HELPER_FOR["packages"]):
            out("error", "", None, client.WORDS["Outdated"], kind="Outdated")
            return updates.EXIT_REFUSED
        ok, err_rc = updates._refresh_once(out)
        if not ok:
            return err_rc
        did_update_once = True
        out("plan", "", 0, "Checking what will change")
        plan = aptplan.simulate(req)
    red = aptplan.red_lines(plan)
    summary = {"install": [updates._row(e, True) for e in plan["install"]],
               "upgrade": [updates._row(e) for e in plan["upgrade"]],
               "downgrade": [updates._row(e) for e in plan["downgrade"]], "remove": plan["remove"], "red": red,
               "errors": plan["errors"], "command": plan["command"], "reason": o["reason"], "from": o["from"]}
    if not plan["ok"]:
        out("error", "", None, "; ".join(plan["errors"]) or "apt-get could not plan this", kind="Failed", plan=summary)
        return updates.EXIT_FAILED
    out("plan", "", 100, "%d to install, %d to update, %d to remove" % (len(plan["install"]), len(plan["upgrade"]),
                                                                      len(plan["remove"])), plan=summary)
    if o["plan"]:
        out("done", "", 100, "Plan only: nothing was changed", ok=True, plan=summary)
        return updates.EXIT_OK
    if not (plan["install"] or plan["upgrade"] or plan["remove"] or plan["downgrade"]):
        out("done", "", 100, "Nothing to do: everything is already as asked", ok=True, nothing=True)
        return updates.EXIT_OK
    hit = names.critical(aptplan.names(plan["remove"]))
    if hit:
        out("error", "", None, "This would remove %s, which the running desktop needs" % ", ".join(hit),
            kind="Invalid", plan=summary)
        return updates.EXIT_REFUSED
    bad = aptplan.unaccepted(plan, req)
    if bad["remove"] or bad["downgrade"]:
        out("confirm", "", None, "These changes remove or downgrade packages; confirm them first",
            kind="NeedsConfirmation", unaccepted=bad, red=red, plan=summary)
        return updates.EXIT_CONFIRM
    rc = updates.refused_here(out)
    if rc is not None:
        return rc
    if not client.at_least(client.helper_version(), names.HELPER_FOR["packages"]):
        out("error", "", None, client.WORDS["Outdated"], kind="Outdated")
        return updates.EXIT_REFUSED
    req.pop("token", None)
    r = updates.Runner(out)
    r.ask = updates.stdin_answers(out)
    out("start", "", None, o["reason"])
    try:
        res = r.run("Run", req)
    except Exception as e:
        return updates._error(out, e)
    return updates.finish(out, "change", o["install"] + ["-" + n for n in o["remove"]], res, r.installing,
                          {"reason": o["reason"], "from": o["from"]}, runner=r)
