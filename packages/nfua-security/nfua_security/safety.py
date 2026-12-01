"""Who may do what.

Security only reads. The two things it does besides reading are opening another app (a tile's
button) and writing its own settings file (dismissed warnings, the look). From an automation
session both are refused: an app started from here would lose the automation marker variables
on the way (`scale.child_env()` drops them) and with them its own gate, so
the button only says what it would open (`--plan open ID`).
"""
import os

from nfua_common import automation

AGENT_GATE = ("Started from an automation session: Security only shows here. "
              "Open the app yourself to fix this.")


class Refused(Exception):
    pass


def in_harness(env=None):
    env = os.environ if env is None else env
    return any(env.get(k) for k in ("NFUA_HIDDEN_DISPLAY", "NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST",
                                     "NFUA_SECURITY_TEST"))


def gate(env=None):
    """None when opening apps and saving settings may run, else the reason they are refused."""
    env = os.environ if env is None else env
    if automation.in_environ(env):
        return AGENT_GATE
    if env.get("NFUA_SECURITY_READONLY"):
        return "Read-only mode ($NFUA_SECURITY_READONLY): nothing is opened or saved."
    return None


def gate_pid(pid):
    """The gate for a caller of the window's socket (its process environment, read from /proc):
    a `--set` sent from an agent session to a window the user opened is refused too. A caller
    whose pid or environment cannot be read counts as gated (fail closed)."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return "Could not tell who asked (process %s): nothing is changed." % pid
    try:
        with open("/proc/%d/environ" % pid, "rb") as f:
            raw = f.read()
    except (OSError, ValueError):
        return "Could not tell who asked (process %s): nothing is changed." % pid
    if automation.env_keys(raw):
        return AGENT_GATE
    if os.environ.get("NFUA_SECURITY_READONLY"):
        return "Read-only mode ($NFUA_SECURITY_READONLY): nothing is opened or saved."
    return None


def require():
    why = gate()
    if why:
        raise Refused(why)
