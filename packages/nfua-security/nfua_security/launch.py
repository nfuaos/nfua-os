"""Opening the app that owns a fix (a tile's button). The only thing Security starts.

`plan(tile)` says what a button would run (the `--plan open AREA` dry run); `open_action`
starts it detached with the session's environment (`restart.launch`), refused from an automation
session. Inside the test harness (`$NFUA_COMMON_RESTART_TEST`) nothing is started: the call
is written to `$NFUA_SECURITY_OPENED` (one JSON line each) so a test can see it.
"""
import json
import os

from nfua_common import restart

from . import probes, safety


def argv_of(act, probe=None):
    """[command, args...] of an action, or None when its app is not installed."""
    if not act:
        return None
    p = probe or probes.Probe()
    return p.app_argv(act["app"], *act.get("args") or [])


def plan(tile, probe=None):
    out = {"area": tile["id"], "state": tile["state"], "buttons": []}
    for kind, act in [("fix", tile.get("fix"))] + [("more", m) for m in tile.get("more") or []]:
        if not act:
            continue
        argv = argv_of(act, probe)
        out["buttons"].append({"kind": kind, "label": act["label"], "app": act["app"], "argv": argv,
                               "installed": bool(argv)})
    why = safety.gate()
    out["would_open"] = not why
    if why:
        out["why"] = why
    return out


def open_action(act, probe=None):
    """Start the app of an action. Returns (ok, text)."""
    why = safety.gate()
    if why:
        return False, why
    argv = argv_of(act, probe)
    if not argv:
        return False, "%s is not installed." % act.get("app")
    rec = os.environ.get("NFUA_SECURITY_OPENED")
    if safety.in_harness() or rec:
        if not rec:
            return False, "test harness without $NFUA_SECURITY_OPENED: nothing is started"
        with open(rec, "a", encoding="utf-8") as f:
            f.write(json.dumps({"argv": argv, "label": act.get("label")}) + "\n")
        return True, "recorded"
    try:
        restart.launch(argv, drop_prefixes=("NFUA_SECURITY_",))
    except OSError as e:
        return False, "Could not start %s: %s" % (os.path.basename(argv[0]), e.strerror or e)
    return True, "started"
