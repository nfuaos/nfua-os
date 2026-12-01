"""May this process change the system? (the shell's full-control rule: the USER may; an agent
session never; a test only its stand-ins).

    gate.check(fake)     None = allowed, else the reason (a sentence)

`fake` is True when the change goes to a stand-in (a private bus, stand-in print commands):
always allowed. A real change is refused when this process or a parent carries an agent-session
marker variable, inside a test harness, or with $NFUA_DEVICES_READONLY."""

import os

from nfua_common import automation


def automation_in_chain(pid=None, proc="/proc"):
    """The first process (this one or a parent) with an agent-session marker variable as
    "pid (name)", else None. A program started from an agent session through `env -i` or setsid
    still has such a parent. Fails closed on unreadable or malformed own-user process-tree entries."""
    if pid is None:
        if automation.in_environ():
            return "%d (this process)" % os.getpid()
        pid = os.getppid()
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return "%r (invalid pid)" % (pid,)
    uid = os.geteuid()
    seen = set()
    while pid > 1:
        if pid in seen or len(seen) >= 64:
            return "%d (unreadable process tree)" % pid
        seen.add(pid)
        base = os.path.join(proc, str(pid))
        try:
            with open(os.path.join(base, "environ"), "rb") as f:
                raw = f.read()
        except OSError:
            try:
                st = os.stat(base)
            except OSError:
                return "%d (unreadable environ)" % pid
            if uid == 0 or st.st_uid == uid:
                return "%d (unreadable environ)" % pid
        else:
            if automation.env_keys(raw):
                try:
                    with open(os.path.join(base, "comm")) as f:
                        comm = f.read().strip() or "?"
                except OSError:
                    comm = "?"
                return "%d (%s)" % (pid, comm)
        try:
            with open(os.path.join(base, "stat")) as f:
                ppid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            return "%d (unreadable stat)" % pid
        if ppid <= 0:
            return "%d (invalid ppid)" % pid
        pid = ppid
    return None


HARNESS_VARS = ("NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST", "NFUA_HIDDEN_DISPLAY", "NFUA_TEST_NO_ROOT")


def in_harness():
    try:
        from nfua_common import legacy
        return any(legacy.hasenv(v) for v in HARNESS_VARS)
    except ImportError:
        return any(os.environ.get(v) for v in HARNESS_VARS)


def check(fake=False):
    if fake:
        return None
    if os.environ.get("NFUA_DEVICES_READONLY"):
        return "read-only mode ($NFUA_DEVICES_READONLY): nothing is changed"
    who = automation_in_chain()
    if who:
        return ("started from an %s (%s variables in process %s): this window only shows "
                "devices there; open Devices and Printers from the desktop to change something"
                % (automation.label(), "/".join(automation.prefixes()), who))
    if in_harness():
        return "inside a test harness only stand-ins may be changed"
    return None
