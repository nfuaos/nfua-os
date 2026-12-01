"""Start what the resolver found: detached, in the session's environment, home as working folder
(standard library only).

Stand-in for tests: with NFUA_RUN_DRYRUN set nothing is ever started; each launch is appended
as one JSON line to the file it names (or only counted when the value is "1").
"""

import json
import os
import time

import wire
from nfua_common import restart, scale

launches = 0


def child_env():
    """The session's environment, as before the box turned Qt's scaling off (library 0.1.3), so a
    Qt app started from here scales like one started from the start menu; none of the box's own variables,
    no startup ids, no agent-session / per-unit variables."""
    return scale.child_env(drop_prefixes=tuple(wire.env_names("")))


def dry_run():
    return wire.env("DRYRUN")


def start(result):
    """Run a resolver result. Returns (ok, error text)."""
    global launches
    argv, cwd = result.get("argv") or [], result.get("cwd") or os.path.expanduser("~")
    if not argv:
        return False, "nothing to run"
    if not os.path.isdir(cwd):
        cwd = os.path.expanduser("~")
    target = dry_run()
    if target:
        launches += 1
        if target != "1":
            with open(target, "a", encoding="utf-8") as f:
                f.write(json.dumps({"argv": argv, "cwd": cwd, "kind": result.get("kind"),
                                    "text": result.get("text"), "time": time.time(),
                                    "env_has_qt_scale": "QT_SCREEN_SCALE_FACTORS" in child_env(),
                                    "env_has_highdpi_off": "QT_ENABLE_HIGHDPI_SCALING" in child_env()},
                                   ensure_ascii=False) + "\n")
        return True, ""
    try:
        restart.start_detached(argv, child_env(), cwd=cwd)
    except OSError as e:
        return False, "%s: %s" % (argv[0], e.strerror or e)
    launches += 1
    return True, ""
