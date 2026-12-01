"""Who may change what.

* A window or command started from an agent session (any agent-session marker variable) changes nothing:
  backing up, restoring, deleting versions, the schedule and cancelling are refused; listing and
  `--plan` dry runs work.
* Inside a test harness every write (snapshot, restore, delete, unit files) must land inside the
  folder named by $NFUA_BACKUP_FENCE; without it nothing is written at all. So a test can never
  touch the real home, a real drive or the real systemd folder.
"""
import os

from nfua_common import automation

GATE_TEXT = ("Started from a %s (agent-session variables): Backup and Restore only shows "
             "and plans here. To back up, restore or change the schedule, open it yourself."
             % automation.label())


class Refused(Exception):
    pass


def in_harness(env=None):
    env = os.environ if env is None else env
    return any(env.get(k) for k in ("NFUA_HIDDEN_DISPLAY", "NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST",
                                     "NFUA_BACKUP_TEST"))


def gate(env=None):
    """None when changes may run, else the reason they are refused."""
    env = os.environ if env is None else env
    if automation.in_environ(env):
        return GATE_TEXT
    if env.get("NFUA_BACKUP_READONLY"):
        return "Read-only mode ($NFUA_BACKUP_READONLY): nothing is changed."
    return None


def require():
    why = gate()
    if why:
        raise Refused(why)


def fence():
    f = os.environ.get("NFUA_BACKUP_FENCE")
    return os.path.realpath(f) if f else None


def check_write(path):
    """Raise Refused unless writing at `path` is allowed (the harness fence)."""
    if not in_harness():
        return path
    f = fence()
    if not f:
        raise Refused("test harness without $NFUA_BACKUP_FENCE: nothing is written")
    real = os.path.realpath(path)
    if real != f and not real.startswith(f + os.sep):
        raise Refused("outside the test fence: %s" % path)
    return path
