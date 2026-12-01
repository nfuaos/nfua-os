"""Who may change what.

* Started from an agent session (any agent-session marker variable): nothing is imported, deleted or
  remembered. Listing devices and `--plan` dry runs work; the window shows and plans.
* Inside a test harness every write (copies, the remembered state) must land inside the folder
  named by $NFUA_IMPORT_FENCE, and the `gio` used must be a stand-in ($NFUA_IMPORT_GIO): a test
  can never reach a real phone, the real Pictures folder or the real state.
"""
import os

from nfua_common import automation

GATE_TEXT = ("Started from a %s (agent-session variables): Import photos and videos only "
             "looks and plans here. To import, open it yourself." % automation.label())


class Refused(Exception):
    pass


def in_harness(env=None):
    env = os.environ if env is None else env
    return any(env.get(k) for k in ("NFUA_HIDDEN_DISPLAY", "NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST",
                                     "NFUA_IMPORT_TEST"))


def gate(env=None):
    """None when changes may run, else the reason they are refused."""
    env = os.environ if env is None else env
    if automation.in_environ(env):
        return GATE_TEXT
    if env.get("NFUA_IMPORT_READONLY"):
        return "Read-only mode ($NFUA_IMPORT_READONLY): nothing is changed."
    return None


def require():
    why = gate()
    if why:
        raise Refused(why)


def fence():
    f = os.environ.get("NFUA_IMPORT_FENCE")
    return os.path.realpath(f) if f else None


def check_write(path):
    """Raise Refused unless writing at `path` is allowed (the harness fence)."""
    if not in_harness():
        return path
    f = fence()
    if not f:
        raise Refused("test harness without $NFUA_IMPORT_FENCE: nothing is written")
    real = os.path.realpath(path)
    if real != f and not real.startswith(f + os.sep):
        raise Refused("outside the test fence: %s" % path)
    return path
