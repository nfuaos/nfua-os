"""Who may change what.

* Started from an automation session: nothing is paired, unpaired, sent, rung
  or opened, and the clipboard is never written. Listing (`--list --json`, `--status`) works.
* Inside a test harness every file write must land inside $NFUA_PHONELINK_FENCE, and the network
  side must run in the test's own network namespace (tests/netns.py): a test can never reach a
  real phone, the real Downloads folder or the real settings.
"""
import os

from nfua_common import automation

AGENT_GATE = ("Started from an automation session: Phone Link only looks here. "
              "To pair or send, open it yourself.")


class Refused(Exception):
    pass


def in_harness(env=None):
    env = os.environ if env is None else env
    return any(env.get(k) for k in ("NFUA_HIDDEN_DISPLAY", "NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST",
                                     "NFUA_PHONELINK_TEST"))


def gate(env=None, proc="/proc"):
    """None when changes may run, else the reason they are refused."""
    e = os.environ if env is None else env
    if automation.in_environ(e):
        return AGENT_GATE
    if e.get("NFUA_PHONELINK_READONLY"):
        return "Read-only mode ($NFUA_PHONELINK_READONLY): nothing is changed."
    if env is None and not in_harness(e):
        hit = automation.in_tree(os.getpid(), proc=proc)
        if hit is not None:
            return AGENT_GATE if hit > 0 else ("Could not verify process ancestor chain (/proc): "
                                                "refused (fail closed).")
    return None


def require():
    why = gate()
    if why:
        raise Refused(why)


def fence():
    f = os.environ.get("NFUA_PHONELINK_FENCE")
    return os.path.realpath(f) if f else None


def check_write(path):
    """Return `path`, or raise Refused when a test would write outside its fence."""
    if not in_harness():
        return path
    f = fence()
    if not f:
        raise Refused("test harness without $NFUA_PHONELINK_FENCE: nothing is written")
    real = os.path.realpath(path)
    if real != f and not real.startswith(f + os.sep):
        raise Refused("outside the test fence: %s" % path)
    return path
