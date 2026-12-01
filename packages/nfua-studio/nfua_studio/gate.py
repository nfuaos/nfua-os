"""Who may change things: an AI coding-agent session only reads."""
import os

from nfua_common import automation

AUTOMATION_GATE = ("Read-only in an automation session: the icon choices are changed only by the user "
                   "(nothing was saved).")


def gate(env=None):
    """None when changes may be saved, else the plain reason they are refused."""
    env = os.environ if env is None else env
    if automation.in_environ(env):
        return AUTOMATION_GATE
    if env.get("NFUA_STUDIO_READONLY"):
        return "Read-only mode ($NFUA_STUDIO_READONLY): nothing is saved."
    return None


class Refused(Exception):
    pass


def check(env=None):
    why = gate(env)
    if why:
        raise Refused(why)
