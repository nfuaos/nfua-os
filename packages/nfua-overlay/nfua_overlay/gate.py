"""Who may capture.

* A process with any agent-session marker variable (or a socket client whose environment or
  ancestor chain has one) never starts a capture, saves, records or changes a setting: only
  `--status`, `--get`, `--keys`, `--plan`, `--hud*`, `--events`.
* Inside a test harness the capture source must be the harness's own hidden screen and every
  sound track a stand-in command: the real screen and the real microphone are never recorded.
"""
import os

from nfua_common import automation

GATE_TEXT = ("Started from a %s (agent-session variables): the overlay only reports here. "
             "To capture, start it yourself." % automation.label())


def in_harness(env=None):
    env = os.environ if env is None else env
    try:
        from nfua_common import testing
        return not testing.harness_problems(env)
    except Exception:                                   # noqa: BLE001  (no library: not a harness)
        return False


def gate(env=None, proc="/proc"):
    """None when capture actions may run, else the reason they are refused."""
    e = os.environ if env is None else env
    if automation.in_environ(e):
        return GATE_TEXT
    if e.get("NFUA_OVERLAY_READONLY"):
        return "Read-only mode ($NFUA_OVERLAY_READONLY): nothing is captured or changed."
    if env is None and not in_harness(e):
        hit = automation.in_tree(os.getpid(), proc=proc)
        if hit is not None:
            return GATE_TEXT if hit > 0 else ("Could not verify process ancestor chain (/proc): "
                                              "refused (fail closed).")
    return None


def peer_env(pid, proc="/proc"):
    """The environment of a socket client (empty when unreadable)."""
    out = {}
    try:
        with open("%s/%d/environ" % (proc, int(pid)), "rb") as f:
            raw = f.read()
    except (OSError, TypeError, ValueError):
        return out
    for e in raw.split(b"\0"):
        k, sep, v = e.partition(b"=")
        if sep:
            out[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
    return out


def peer_gate(pid, proc="/proc"):
    """The gate for a client on the command socket (fail closed on missing/unreadable pid)."""
    if pid == os.getpid():
        return None
    if not pid or not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return "Could not verify caller process (missing pid): refused."
    try:
        with open("%s/%d/environ" % (proc, int(pid)), "rb") as f:
            raw = f.read()
    except (OSError, TypeError, ValueError):
        return "Could not verify caller process %s: refused." % pid
    if automation.env_keys(raw):
        return GATE_TEXT
    if not in_harness(os.environ):
        hit = automation.in_tree(int(pid), proc=proc)
        if hit is not None:
            return GATE_TEXT if hit > 0 else ("Could not verify caller ancestor chain (/proc): "
                                              "refused (fail closed).")
    return None


def harness_problem(display, audio_cmds, env=None):
    """Inside a harness: why this capture would touch the real system (None = fine)."""
    env = os.environ if env is None else env
    if not in_harness(env):
        return None
    hidden = env.get("NFUA_HIDDEN_DISPLAY", "")
    if display and display.split(".")[0] != hidden.split(".")[0]:
        return "test harness: capture only from the hidden screen %r, not %r" % (hidden, display)
    for name, cmd in audio_cmds.items():
        if cmd is not None and not env.get("NFUA_OVERLAY_AUDIO_" + name.upper()):
            return "test harness: the %s track needs a stand-in ($NFUA_OVERLAY_AUDIO_%s)" % (name, name.upper())
    return None
