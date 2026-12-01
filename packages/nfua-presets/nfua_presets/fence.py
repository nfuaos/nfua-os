"""Who may change what.

* gate(): an automation session (any marker variable) changes nothing; it may list and plan.
* Inside a test harness ($NFUA_HARNESS / $NFUA_COMMON_HIDDEN) every file written and every
  command run must lie inside $NFUA_PRESETS_FENCE (the test's own folder). No fence there =
  nothing is written and nothing is run. Outside a harness the fence is not used.
"""
import os

from nfua_common import automation

AGENT_GATE = ("started from an %s (agent-session variables): Performance Presets only lists "
              "and plans here (--list --json, --apply NAME --plan); the user applies presets"
              % automation.label())


class Refused(Exception):
    pass


def in_automation(env=None):
    env = os.environ if env is None else env
    return automation.in_environ(env)


def gate(env=None):
    """None when changes are allowed, else the reason."""
    return AGENT_GATE if in_automation(env) else None


def in_harness(env=None):
    env = os.environ if env is None else env
    return bool(env.get("NFUA_HARNESS") or env.get("NFUA_COMMON_HIDDEN"))


def root(env=None):
    env = os.environ if env is None else env
    f = env.get("NFUA_PRESETS_FENCE")
    return os.path.realpath(f) if f else None


def _inside(path, top):
    p = os.path.realpath(path)
    return p == top or p.startswith(top.rstrip("/") + "/")


def check_path(path, env=None):
    """Raise Refused when PATH may not be written (test harness without the path in the fence)."""
    if not in_harness(env):
        return path
    top = root(env)
    if not top:
        raise Refused("test harness without NFUA_PRESETS_FENCE: nothing is written (%s)" % path)
    if not _inside(path, top):
        raise Refused("outside the test fence: %s" % path)
    return path


def check_command(path, env=None):
    """Raise Refused when the program at PATH may not be run (in a harness: stand-ins only)."""
    if not in_harness(env):
        return path
    top = root(env)
    if not top or not path or not _inside(path, top):
        raise Refused("test harness: %s is not a stand-in inside the fence" % path)
    return path
