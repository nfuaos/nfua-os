"""Restore points (nfua-restore) as seen from the System Protection tab.

System Properties only reads `nfua-restore --status --json` and starts nfua-restore's own windows
(--wizard, --configure-dialog, --create-dialog). It imports none of nfua-restore's code, and every
change (and the automation gate) stays in nfua-restore and its root helper."""

import json
import os
import subprocess

from nfua_common import automation, fmt, scale

import sysinfo

NAME = "nfua-restore"
ROW_TITLE = "System disk (system)"
MISSING = "Restore points (nfua-restore) is not installed."
NO_HELPER = ("The Restore points helper is not installed yet: run its installer from the Desktop "
             "(it asks for your password once).")
TURN_ON = "Turn on protection with Configure first."


def command():
    return sysinfo.tool(NAME)


def status():
    """The status dict, None when nfua-restore is missing, {"error": TEXT} when it does not answer."""
    path = command()
    if not path:
        return None
    rc, out, err = sysinfo.run([path, "--status", "--json"], timeout=15)
    if rc != 0:
        return {"error": (err or out).strip().splitlines()[-1:][0] if (err or out).strip() else "exit %d" % rc}
    try:
        st = json.loads(out)
    except ValueError:
        return {"error": "unreadable answer from %s --status --json" % NAME}
    return st if isinstance(st, dict) else {"error": "unreadable answer from %s --status --json" % NAME}


def helper_ok(st):
    h = (st or {}).get("helper")
    return isinstance(h, dict) and bool(h.get("installed"))


def state_text(st):
    if st is None:
        return ""
    if st.get("error"):
        return "Unknown"
    if st.get("running"):
        return "Running"
    return "On" if st.get("protection") else "Off"


def detail(st):
    """The line under the list for the System disk row."""
    if st.get("error"):
        return "Restore points do not answer: %s" % st["error"]
    n = st.get("points") or 0
    if not st.get("protection") and not n:
        text = "Protection is off: no restore points are made."
    elif not n:
        text = "No restore points yet."
    else:
        used = st.get("used_bytes")
        text = "%d restore point%s, using %s" % (n, "" if n == 1 else "s",
                                                 fmt.size(used) if used is not None else "space not measured yet")
        new = st.get("newest") or {}
        if new:
            when = fmt.datetime(new["time"]) if new.get("time") else (new.get("created") or "")
            text += "; newest: %s %s" % (when, new.get("description") or "")
        text = text.rstrip() + "."
    pend = st.get("pending")
    if isinstance(pend, dict) and pend.get("id"):
        text += "\nA restore to %s runs at the next start." % pend["id"]
    if not helper_ok(st):
        text += "\n" + NO_HELPER
    return text


def child_env():
    """The session environment for nfua-restore's windows. Agent markers stay in: nfua-restore's own
    gate then keeps a window started from an automation session read-only."""
    env = scale.child_env()
    env.update({k: os.environ[k] for k in automation.keys()})
    return env


def start(args):
    """Start nfua-restore detached (it outlives System Properties); returns the Popen (to wait on)."""
    path = command()
    if not path:
        raise OSError(MISSING)
    return subprocess.Popen([path] + list(args), env=child_env(), stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                            cwd=os.path.expanduser("~"))
