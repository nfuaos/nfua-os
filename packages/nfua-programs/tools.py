"""Where the system's files and package tools are, and the fence around the test sandbox.

Production: fixed absolute tool paths (never $PATH), real system folders.
Sandbox:    $NFUA_PROGRAMS_ROOT prefixes every system path, and every tool comes from
            $NFUA_PROGRAMS_BIN (the stand-ins). In a sandbox a real package tool is NEVER run:
            a tool missing from the stand-in folder is an error.

`may_change()` is the last gate before anything that changes the system: False in a
read-only run ($NFUA_PROGRAMS_READONLY=1) and whenever the program was started from an automation
session against the real system: such a run only reads and simulates.
"""

import os
import pwd
import subprocess

import wire
from nfua_common import automation

ROOT = (os.environ.get("NFUA_PROGRAMS_ROOT") or "").rstrip("/")
BIN = os.environ.get("NFUA_PROGRAMS_BIN") or ""
SANDBOX = bool(ROOT)
HOME = os.environ.get("HOME") or pwd.getpwuid(os.getuid()).pw_dir
APP_DIR = os.path.dirname(os.path.realpath(__file__))
# The folder that holds the shell apps (this app's own folder sits in it); tests point it at
# their throwaway home with $NFUA_PROGRAMS_SHELL_DIR.
SHELL_DIR = os.path.realpath(os.environ.get("NFUA_PROGRAMS_SHELL_DIR") or os.path.dirname(APP_DIR))


def shell_label(sub=""):
    """The shell folder as the user reads it (~/... inside the home folder)."""
    p = os.path.join(SHELL_DIR, sub) if sub else SHELL_DIR
    return "~" + p[len(HOME):] if p.startswith(HOME + "/") else p

REAL = {
    "apt-get": "/usr/bin/apt-get", "apt-cache": "/usr/bin/apt-cache",
    "dpkg-query": "/usr/bin/dpkg-query", "snap": "/usr/bin/snap", "flatpak": "/usr/bin/flatpak",
    "pkexec": "/usr/bin/pkexec", "gio": "/usr/bin/gio", "steam": "/usr/games/steam",
    "check-patches": os.path.join(HOME, ".local", "bin", "check-patches"),
    "git": "/usr/bin/git", "xdg-open": "/usr/bin/xdg-open",
}
ENV_TOOL = "/usr/bin/env"            # harmless everywhere: only sets the variables of a command


class ToolMissing(Exception):
    pass


def sys_path(path):
    """A system path (/var/lib/dpkg, /usr/share/applications, /proc, /opt): inside the sandbox
    root when there is one. Paths in the home folder are never prefixed (HOME is the fence)."""
    return ROOT + path


def unroot(path):
    """The path as the system knows it (without the sandbox prefix)."""
    return path[len(ROOT):] if ROOT and path.startswith(ROOT + "/") else path


def tool(name):
    """Full path of a package tool, or None when it is not installed."""
    if SANDBOX:
        if not BIN:
            raise ToolMissing("sandbox without $NFUA_PROGRAMS_BIN: no tool may run")
        p = os.path.join(BIN, name)
        return p if os.access(p, os.X_OK) else None
    p = REAL.get(name)
    return p if p and os.access(p, os.X_OK) else None


def have(name):
    return tool(name) is not None


def read_env():
    """Environment of the read-only calls: fixed English output, no pager, no colours."""
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8",
           "HOME": HOME, "NO_COLOR": "1", "DEBIAN_FRONTEND": "noninteractive"}
    for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
              "NFUA_PROGRAMS_ROOT", "NFUA_PROGRAMS_BIN", "USER", "LOGNAME") + \
            (("FAKE_STEP_DELAY", "FAKE_HOLD", "REAL_HOME") if SANDBOX else ()):
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


def run(name, args, timeout=60):
    """Run a READ-ONLY tool call. -> (exit code, stdout, stderr); (127, "", reason) when the
    tool is not there. Never raises for a failing tool."""
    exe = tool(name)
    if exe is None:
        return 127, "", "%s is not installed" % name
    try:
        r = subprocess.run([exe] + list(args), stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=timeout, env=read_env())
    except subprocess.TimeoutExpired:
        return 124, "", "%s did not answer within %d s" % (name, timeout)
    except OSError as e:
        return 126, "", "%s: %s" % (name, e)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def may_change():
    """(allowed, reason). The gate in front of every real change."""
    if os.environ.get("NFUA_PROGRAMS_READONLY") == "1":
        return False, "this run is read-only (NFUA_PROGRAMS_READONLY=1)"
    if SANDBOX:
        return True, ""
    agent = automation.keys()
    if agent:
        return False, ("started from a %s (%s): such a run only reads and simulates; "
                       "start Uninstall a program from the desktop to uninstall" % (automation.label(), agent[0]))
    return True, ""
