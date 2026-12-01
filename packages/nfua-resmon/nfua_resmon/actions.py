"""End process, End process tree, Suspend, Resume: signals by pid, never by name.

Rules (notes/full-control-rule.md):
* The USER may end any process a normal user may signal. Protected names (the shared list,
  nfua_common.protected) and the own session's parts get a red warning first (the window asks);
  hard blocks only for pid 1 and kernel threads (ending them is impossible or ends the system).
* A window or command started from an automation session (agent-session variables) changes nothing:
  `gate()` gives the reason, every action refuses.
* Inside a test harness only the test's own stand-in processes may be signalled: their
  environment must hold NFUA_RESMON_STANDIN (checked in /proc/<pid>/environ before sending).
* The pid is checked against its start time right before the signal: a pid used again by
  another program is never hit.
"""
import os
import signal

from . import procfs, wire  # noqa: F401
from nfua_common import automation

AUTOMATION_GATE = ("Started from an automation session (agent-session variables): Resource Monitor only shows "
                   "here. To end, suspend or resume a process, open Resource Monitor yourself.")
STANDIN_MARK = b"NFUA_RESMON_STANDIN="
PF_KTHREAD = 0x00200000
COMM_LEN = 15

# Desktop shell, window manager, polkit, portal, and audio daemons whose suspension with SIGSTOP
# would deadlock the desktop session or freeze every audio/video client.
SUSPEND_BLOCKED_NAMES = frozenset({
    "pipewire",
    "pipewire-pulse",
    "wireplumber",
    "pulseaudio",
    "nfua-taskbar",
    "nfua-desktop",
    "nfua-lockscreen",
    "nfua-polkit-agent",
    "nfua-actioncenter",
    "nfua-alttab",
    "nfua-cad",
    "nfua-clipboard",
    "nfua-edge-grab",
    "nfua-filedialog",
    "nfua-greeter",
    "nfua-keys",
    "nfua-keys-watch",
    "nfua-osd",
    "nfua-power",
    "nfua-scroll",
    "nfua-scroll-watch",
    "nfua-search",
    "nfua-startmenu",
    "nfua-tray",
    "nfua-window-memory",
    "nfua-overlay",
    "nfua-dictate",
    "nfua-voice",
    "nfua-session",
    "nfua-shell",
    "xfwm4",
    "xfce4-session",
    "xfsettingsd",
    "xfdesktop",
    "xfce4-panel",
    "mate-polkit",
    "polkitd",
    "gnome-keyring-daemon",
    "xdg-desktop-portal",
    "at-spi-bus-launcher",
})


def in_harness(env=None):
    env = os.environ if env is None else env
    return any(env.get(k) for k in ("NFUA_HIDDEN_DISPLAY", "NFUA_COMMON_RESTART_TEST", "NFUA_RESMON_TEST"))


def gate(env=None):
    """None when actions may run, else the reason they are refused."""
    env = os.environ if env is None else env
    if automation.in_environ(env):
        return AUTOMATION_GATE
    if env.get("NFUA_RESMON_READONLY"):
        return "Read-only mode ($NFUA_RESMON_READONLY): nothing is changed."
    return None


class Refused(Exception):
    pass


def identity(pid, root=None):
    """(start time, comm, argv, flags) of a live pid, or None."""
    root = root or procfs.proc_root()
    st = procfs.parse_stat(procfs.read(os.path.join(root, str(pid), "stat")))
    if st is None:
        return None
    argv = procfs.parse_cmdline(procfs.read(os.path.join(root, str(pid), "cmdline"), 1 << 15))
    return st["start"], st["comm"], argv, st["flags"]


def is_standin(pid, root=None):
    root = root or procfs.proc_root()
    b = procfs.read_all(os.path.join(root, str(pid), "environ"))
    return bool(b) and any(e.startswith(STANDIN_MARK) for e in b.split(b"\0"))


def protected_reason(pid, comm, argv):
    """Why ending this process is dangerous (red warning), or None."""
    try:
        from nfua_common import protected
        if protected.matches(comm, argv):
            return ("%s is a part of the running session or the system. Ending it can close your "
                    "programs, sign you out or leave the desktop unusable." % comm)
    except ImportError:
        pass
    if pid == os.getpid():
        return "This is Resource Monitor itself."
    return None


def _matches_name_set(comm, argv, names):
    """True when `comm` (including 15-byte kernel truncation) or `argv` targets a name in `names`."""
    if comm in names or any(len(n) > COMM_LEN and n[:COMM_LEN] == comm for n in names):
        return True
    if argv and argv[0]:
        base0 = os.path.basename(argv[0])
        if base0 in names:
            return True
        if base0.startswith("python") and len(argv) > 1:
            if argv[1] == "-m" and len(argv) > 2:
                mod = argv[2].split(".")[0].replace("_", "-")
                if mod in names:
                    return True
            elif not argv[1].startswith("-"):
                script = argv[1]
                folder = os.path.basename(os.path.dirname(os.path.abspath(script)))
                stem = os.path.splitext(os.path.basename(script))[0]
                if folder in names or stem in names:
                    return True
    return False


def suspend_block_reason(pid, comm, argv):
    """Why suspending this process with SIGSTOP is hard-blocked, or None."""
    if pid == os.getpid():
        return "Resource Monitor cannot suspend itself (it would freeze and could not be resumed)."
    try:
        from nfua_common import protected
        if protected.matches(comm, argv):
            return "%s is a session-critical process and cannot be suspended." % (comm or "Process")
    except ImportError:
        pass
    if _matches_name_set(comm, argv, SUSPEND_BLOCKED_NAMES):
        return "%s is a desktop shell or audio daemon and cannot be suspended." % (comm or "Process")
    return None


def hard_block(pid, flags, action=None, comm=None, argv=None):
    if pid == 1:
        return "Process 1 starts and keeps the whole system: it cannot be ended."
    if flags & PF_KTHREAD:
        return "Kernel threads are part of the kernel: they cannot be ended."
    if action == "suspend":
        return suspend_block_reason(pid, comm or "", argv)
    return None


def check(pid, start=None, root=None, action=None):
    """The checks before a signal. Returns (comm, argv, warning or None); raises Refused."""
    why = gate()
    if why:
        raise Refused(why)
    ident = identity(pid, root)
    if ident is None:
        raise Refused("Process %d has already ended." % pid)
    st, comm, argv, flags = ident
    if start is not None and st != start:
        raise Refused("Process %d has ended; its number now belongs to another program (%s)." % (pid, comm))
    hb = hard_block(pid, flags, action=action, comm=comm, argv=argv)
    if hb:
        raise Refused(hb)
    if in_harness() and not is_standin(pid, root):
        raise Refused("Inside a test harness only the test's own stand-in processes may be signalled "
                      "(process %d is not one)." % pid)
    return comm, argv, protected_reason(pid, comm, argv)


def plan(action, pid, start=None, procs_by_pid=None):
    """What an action would do, without doing it (also from an automation session): a dict."""
    ident = identity(pid)
    if ident is None:
        return {"action": action, "pid": pid, "ok": False, "why": "no such process"}
    st, comm, argv, flags = ident
    targets = [pid]
    if action == "end-tree" and procs_by_pid is not None:
        from . import details
        targets = details.children(procs_by_pid, pid) + [pid]
    hb = hard_block(pid, flags, action=action, comm=comm, argv=argv)
    out = {"action": action, "pid": pid, "image": comm, "targets": targets,
           "signal": {"end": "SIGTERM, then SIGKILL after 2 s", "end-tree": "SIGTERM, then SIGKILL after 2 s",
                      "suspend": "SIGSTOP", "resume": "SIGCONT"}.get(action),
           "hard_block": hb, "warning": protected_reason(pid, comm, argv),
           "gate": gate(), "ok": hb is None}
    if start is not None and st != start:
        out.update(ok=False, why="the pid belongs to another program now")
    return out


def send(pid, sig, start=None, root=None):
    """Checks, then the signal. Returns '' or an error text (permission, gone)."""
    action = "suspend" if sig == signal.SIGSTOP else None
    check(pid, start, root, action=action)
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        return "Process %d has already ended." % pid
    except PermissionError:
        return "Access denied: process %d belongs to another user." % pid
    return ""


def end(pid, start=None, root=None):
    return send(pid, signal.SIGTERM, start, root)


def kill(pid, start=None, root=None):
    return send(pid, signal.SIGKILL, start, root)


def suspend(pid, start=None, root=None):
    return send(pid, signal.SIGSTOP, start, root)


def resume(pid, start=None, root=None):
    return send(pid, signal.SIGCONT, start, root)


def alive(pid, start, root=None):
    ident = identity(pid, root)
    if ident is None or ident[0] != start:
        return False
    st = procfs.parse_stat(procfs.read(os.path.join(root or procfs.proc_root(), str(pid), "stat")))
    return bool(st) and st["state"] not in ("Z", "X")
