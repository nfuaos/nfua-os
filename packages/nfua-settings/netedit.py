"""The change gate Settings' system-changing paths share (the sign-in switch, the GPU power limit; no Qt).

    gate()             None, or why no change may be sent (an automation session, here or in a parent; a test that is not
                       on its own private bus). The full-control rule (notes/full-control-rule.md).

Network settings themselves are no longer edited here (since 2026-11-19): every editing control of
Network & Internet opens the Network Settings app (nfua-network: --page, --properties, --details);
Settings keeps only its read-only status summary (networkpage.py, netinfo.py).
"""
import os

import wire  # noqa: F401
from nfua_common import automation


class NetError(Exception):
    pass


def _ancestors_env_automation(pid=None, proc="/proc", stat_fn=os.stat, open_fn=open):
    pid = os.getpid() if pid is None else pid
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return True
    uid = os.getuid()
    seen = set()
    for _ in range(128):
        if pid in seen:
            return True
        seen.add(pid)
        base = "%s/%d" % (proc, pid)
        try:
            with open_fn(base + "/environ", "rb") as f:
                env = f.read()
        except PermissionError:
            try:
                if stat_fn(base).st_uid != uid and uid != 0:
                    return False    # different-UID (root / lightdm / system) boundary (all user-owned ancestors were clean)
                with open_fn(base + "/stat", "rb") as f:
                    raw = f.read()
                lp = raw.find(b"(")
                rp = raw.rfind(b")")
                if lp != -1 and rp > lp:
                    comm = raw[lp + 1:rp]
                    ppid = int(raw[rp + 1:].split()[1])
                    if comm == b"systemd" and ppid == 1:
                        return False  # systemd --user boundary (PR_SET_DUMPABLE=0, init-spawned)
            except (OSError, ValueError, IndexError):
                return True
            return True
        except (OSError, ValueError, IndexError):
            return True
        if automation.env_keys(env):
            return True
        try:
            with open_fn(base + "/stat") as f:
                ppid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            return True
        if ppid <= 0:
            return True
        if ppid == 1:
            return False
        pid = ppid
    return True


def test_bus():
    """True when this process talks to a test's private system bus (stand-ins only)."""
    w = os.environ.get("W", "")
    return bool(os.environ.get("NFUA_SETTINGS_CALLS") and w and w in os.environ.get("DBUS_SYSTEM_BUS_ADDRESS", ""))


def gate():
    if test_bus():
        return None
    if os.environ.get("NFUA_SETTINGS_CALLS"):
        return "a test run changes only its own stand-in NetworkManager"
    if automation.in_environ() or _ancestors_env_automation():
        return ("started from an automation session: Settings only shows the network settings there; open Settings from "
                "the desktop to change them")
    return None


def sandboxed(*paths):
    """True in a test run (NFUA_SETTINGS_CALLS + $W) whose writes all go to its own sandbox: every path given (a
    stand-in tool, a sandbox file) lies under $W. With no path: the run's tools are already held to the sandbox
    elsewhere (mouse._tool refuses a real one in a test run)."""
    w = os.environ.get("W", "")
    if not (w and os.environ.get("NFUA_SETTINGS_CALLS")):
        return False
    base = os.path.realpath(w) + os.sep
    return all(p and os.path.realpath(p).startswith(base) for p in paths)


def session_gate(what, sandbox=False):
    """None, or why this process may not change `what` on this PC (full-control rule: an agent session only reads,
    here or in a parent; the page still shows every value). `sandbox`: this test run writes only its own stand-ins
    (sandboxed()), which its process may do when it carries no agent marker itself."""
    why = "started from an automation session: %s only from Settings opened on the desktop" % what
    if automation.in_environ():
        return why
    if sandbox:
        return None
    if _ancestors_env_automation():
        return why
    return None
