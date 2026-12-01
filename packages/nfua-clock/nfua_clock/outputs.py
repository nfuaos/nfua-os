"""What Clock does outside itself: the gate, the end sound, notifications, Do not disturb, voice.

Standard library only (the Qt holder runs the player and listens for notification clicks).

* Gate: a process with an agent-session variable (or a client whose environment has one) changes
  nothing: no timer starts, no sound plays, no notification is sent. Read-only answers stay.
* Sound: a name of the freedesktop sound theme (`alarm-clock-elapsed`), or a file. Player:
  `$NFUA_CLOCK_PLAYER` (inside a test harness only), else pw-play, else paplay.
* Notifications: org.freedesktop.Notifications through `gdbus call` (the types come from the
  server's own description, so the call is right whatever server answers).
* Do not disturb: the Notification Center's own command (`--set focus_assist=+MIN` / `=off`).
* Voice: one listen of Voice Commands (`nfua-voice --listen-once`).
"""
import json
import os
import re
import shlex
import shutil
import subprocess

from nfua_common import automation

from . import APP, DISPLAY_NAME

GATE_TEXT = ("Started from an automation session (agent-session variables): Clock only shows here. To start "
             "timers, the stopwatch or focus rounds, open Clock yourself.")
HARNESS_VARS = ("NFUA_HIDDEN_DISPLAY", "NFUA_COMMON_RESTART_TEST", "NFUA_CLOCK_TEST")


def in_harness(env=None):
    env = os.environ if env is None else env
    return any(env.get(k) for k in HARNESS_VARS)


def gate(env=None):
    """None when actions may run, else the reason they are refused."""
    env = os.environ if env is None else env
    if automation.in_environ(env):
        return GATE_TEXT
    if env.get("NFUA_CLOCK_READONLY"):
        return "Read-only mode ($NFUA_CLOCK_READONLY): nothing is changed."
    return None


def peer_gate(pid):
    """The gate for a client on the command socket, read from its own environment (fail closed)."""
    if isinstance(pid, bool):
        return GATE_TEXT
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return GATE_TEXT
    if pid == os.getpid():
        return None
    if pid <= 0:
        return GATE_TEXT
    try:
        with open("/proc/%d/environ" % pid, "rb") as f:
            raw = f.read()
    except OSError:
        return GATE_TEXT
    return GATE_TEXT if automation.env_keys(raw) else None


# ---- sound -------------------------------------------------------------------------------
def data_dirs(env=None):
    env = os.environ if env is None else env
    home = env.get("XDG_DATA_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".local", "share")
    rest = [d for d in (env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    return [home] + rest


def find_sound(name, env=None):
    """Path of a sound by theme name or file, or None."""
    if not name or name == "off":
        return None
    if os.path.isabs(name) or name.startswith("~"):
        p = os.path.expanduser(name)
        return p if os.path.isfile(p) else None
    for d in data_dirs(env):
        for theme in ("freedesktop",):
            for sub in ("stereo", ""):
                for ext in (".oga", ".ogg", ".wav"):
                    p = os.path.join(d, "sounds", theme, sub, name + ext)
                    if os.path.isfile(p):
                        return p
    return None


def player_argv(path, env=None):
    env = os.environ if env is None else env
    own = env.get("NFUA_CLOCK_PLAYER")
    if own and in_harness(env):
        return shlex.split(own) + [path]
    for prog in ("pw-play", "paplay"):
        p = shutil.which(prog, path=env.get("PATH"))
        if p:
            return [p, path]
    return None


# ---- notifications -----------------------------------------------------------------------
BUS = ["--session", "--dest", "org.freedesktop.Notifications",
       "--object-path", "/org/freedesktop/Notifications"]


def _gv_str(s):
    return json.dumps(str(s))


def notify_argv(summary, body, actions=(), urgency=1, replaces=0, icon=""):
    """The gdbus command line of one Notify call (actions: [(key, text)])."""
    acts = []
    for k, t in actions:
        acts += [k, t]
    hints = "{%s}" % ", ".join([
        '"urgency": <byte %d>' % int(urgency),
        '"category": <"x-nfua.clock">',
        '"desktop-entry": <%s>' % _gv_str(APP),
        '"suppress-sound": <true>',
        '"resident": <true>',
    ])
    return ["gdbus", "call"] + BUS + ["--timeout", "4", "--method", "org.freedesktop.Notifications.Notify",
                                      _gv_str(DISPLAY_NAME), "uint32 %d" % int(replaces), _gv_str(icon),
                                      _gv_str(summary), _gv_str(body), json.dumps(acts), hints, "int32 0"]


def notify(summary, body, actions=(), urgency=1, replaces=0, icon=""):
    """Send one notification; its id, or 0 when no server took it."""
    try:
        r = subprocess.run(notify_argv(summary, body, actions, urgency, replaces, icon),
                           capture_output=True, text=True, timeout=6)
    except (OSError, subprocess.TimeoutExpired):
        return 0
    m = re.search(r"uint32 (\d+)", r.stdout or "")
    return int(m.group(1)) if (r.returncode == 0 and m) else 0


def close_notification(nid):
    if not nid:
        return
    try:
        subprocess.run(["gdbus", "call"] + BUS + ["--timeout", "3", "--method",
                       "org.freedesktop.Notifications.CloseNotification", "uint32 %d" % int(nid)],
                       capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass


# ---- Do not disturb (the Notification Center's focus assist) -----------------------------
def dnd_argv(minutes=None):
    """The command that turns focus assist on for MINUTES (None: off), or None when the
    Notification Center is not there."""
    from nfua_common import apps
    try:
        cmd = apps.command("nfua-actioncenter")
    except Exception:
        cmd = None
    if not cmd:
        return None
    return [cmd, "--set", "focus_assist=%s" % ("off" if minutes is None else "+%d" % max(1, int(minutes)))]


def dnd(minutes=None):
    argv = dnd_argv(minutes)
    if not argv:
        return False
    try:
        return subprocess.run(argv, capture_output=True, timeout=6).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


# ---- voice -------------------------------------------------------------------------------
VOICE_ARGS = ("--listen-once", "--for", "clock")


def voice_argv():
    from nfua_common import apps
    try:
        return apps.run_args("nfua-voice", *VOICE_ARGS)
    except Exception:
        return None
