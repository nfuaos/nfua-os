"""Who may change what.

* Started from an automation session (`nfua_common.automation`) Welcome changes nothing: no keyboard
  setting, no look, no App Installer start, no marker. The window opens as a preview with a
  banner; `--plan` prints what Finish would do.
* Inside a test harness every program Welcome runs must be a stand-in from
  $NFUA_WELCOME_STANDINS (xfconf-query, setxkbmap, nfua-studio, nfua-install), the system bus
  must be a stand-in ($DBUS_SYSTEM_BUS_ADDRESS, locale1.check_bus), and every file it writes
  must be inside $NFUA_WELCOME_FENCE. Without them nothing runs and nothing
  is written, so a test can never reach the real keyboard, the real look or the real home.
"""
import os
import shutil
import subprocess

from nfua_common import automation

AGENT_GATE = ("Started from an %s: Welcome only shows what it would "
              "do. Nothing is changed. To set things up, open Welcome yourself." % automation.label())


class Refused(Exception):
    pass


def in_harness(env=None):
    env = os.environ if env is None else env
    return any(env.get(k) for k in ("NFUA_HIDDEN_DISPLAY", "NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST",
                                     "NFUA_WELCOME_TEST"))


def gate(env=None):
    """None when changes may run, else the reason they are refused."""
    env = os.environ if env is None else env
    if automation.in_environ(env):
        return AGENT_GATE
    if env.get("NFUA_WELCOME_READONLY"):
        return "Read-only mode ($NFUA_WELCOME_READONLY): nothing is changed."
    return None


def require():
    why = gate()
    if why:
        raise Refused(why)


def _inside(path, folder):
    real = os.path.realpath(path)
    f = os.path.realpath(folder)
    return real == f or real.startswith(f + os.sep)


def check_write(path):
    """Raise Refused unless writing at `path` is allowed (the harness fence)."""
    if not in_harness():
        return path
    f = os.environ.get("NFUA_WELCOME_FENCE")
    if not f:
        raise Refused("test harness without $NFUA_WELCOME_FENCE: nothing is written")
    if not _inside(path, f):
        raise Refused("outside the test fence: %s" % path)
    return path


def check_program(path):
    """Raise Refused unless `path` may be started (in a harness: stand-ins only)."""
    if not in_harness():
        return path
    s = os.environ.get("NFUA_WELCOME_STANDINS")
    if not s:
        raise Refused("test harness without $NFUA_WELCOME_STANDINS: no program is started")
    if not _inside(path, s):
        raise Refused("not a stand-in inside a test harness: %s" % path)
    return path


def which(name):
    """A program on PATH, absolute, or None."""
    return shutil.which(name)


def run(argv, timeout=20, read_only=False, env=None):
    """Run a program and return (exit code, stdout, stderr). argv[0] is resolved on PATH; changes
    (read_only=False) pass the automation gate first (Refused). In a harness a program that is not a
    stand-in is never started: exit 126 with the reason."""
    if not read_only:
        require()
    prog = argv[0] if os.path.isabs(argv[0]) else which(argv[0])
    if not prog:
        return 127, "", "%s: not found" % argv[0]
    try:
        check_program(prog)
    except Refused as e:
        return 126, "", str(e)
    try:
        p = subprocess.run([prog] + list(argv[1:]), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=timeout, env=env)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "%s: no answer after %d s" % (argv[0], timeout)
    except OSError as e:
        return 126, "", "%s: %s" % (argv[0], e)
