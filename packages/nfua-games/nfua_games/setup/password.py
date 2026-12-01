""""Ask for my password before installing or running programs" (setting `ask_password`, on by
default; the user can switch it off). The password only confirms that the person at the PC is the
user: nothing runs as root. It goes through polkit's own password window (pkcheck with user
interaction) for the action io.github.nfuaos.games.install, which needs one system file
(`data/io.github.nfuaos.games.policy` in /usr/share/polkit-1/actions, installed by the user).
Without that file only the "are you sure" confirmation is asked, and the settings say so.
"""
import os
import shutil
import subprocess

from .. import launch, store

ACTION = "io.github.nfuaos.games.install"
POLICY_FILE = ACTION.rsplit(".", 1)[0] + ".policy"          # io.github.nfuaos.games.policy
POLICY_SOURCE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
                             "data", POLICY_FILE)
SYSTEM_DIR = "/usr/share/polkit-1/actions"


def wanted():
    return bool(store.settings()["ask_password"])


def installed(environ=None):
    """True when polkit knows the action (pkaction answers for it)."""
    pk = shutil.which("pkaction")
    if not pk or launch.fenced([pk], environ):
        return False
    try:
        r = subprocess.run([pk, "--action-id", ACTION], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def state(environ=None):
    """{"on": setting, "installed": policy known, "active": the password is really asked, "text": plain words}"""
    on = wanted()
    inst = installed(environ)
    if not on:
        text = "Off: only the confirmation is asked."
    elif inst:
        text = "On: your password is asked before a program is installed or run."
    else:
        text = ("On, but it needs one system file that is not installed yet: until then only the confirmation "
                "is asked.")
    return {"on": on, "installed": inst, "active": on and inst, "text": text}


def check(pid=None, environ=None):
    """Ask polkit (its own password window). Returns ("ok" | "denied" | "dismissed" | "unavailable" |
    "refused", plain words). Never asks inside an automation session or outside the test fence."""
    why = launch.gate(environ)
    if why:
        return "refused", why
    pk = shutil.which("pkcheck")
    if not pk:
        return "unavailable", "polkit's pkcheck is not installed"
    argv = [pk, "--action-id", ACTION, "--process", str(pid or os.getpid()), "--allow-user-interaction"]
    f = launch.fenced(argv, environ)
    if f:
        return "refused", "refused in the test harness: %s" % f
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as e:
        return "unavailable", str(e)
    if r.returncode == 0:
        return "ok", "confirmed"
    if r.returncode == 3:
        return "dismissed", "The password window was closed."
    if r.returncode in (1, 2):
        return "denied", "The password was not confirmed."
    return "unavailable", (r.stderr or r.stdout or "pkcheck failed").strip()[-300:]
