"""Frozen copies of the agent-session guard before 0.2.42 (test data of tests/test_packaging.py):
the installer rule of nfua_common 0.2.41 (installer.py at 0569353) and the root helpers' parent walk
(a Device Manager helper copy). The test compares the new nfua_common.automation with them."""
import os

def _real_home():
    import pwd
    return os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)


def _homes_of(*uids):
    import pwd
    out = set()
    for u in uids:
        try:
            out.add(os.path.realpath(pwd.getpwuid(int(u)).pw_dir))
        except (KeyError, ValueError, TypeError, OverflowError):
            pass
    return out


def _test_home(env, euid):
    """True when HOME is a test HOME (0.2.32): set, and none of the real homes of this process's
    users (real uid, effective uid, the sudo caller from SUDO_UID)."""
    home = env.get("HOME") or ""
    return bool(home) and os.path.realpath(home) not in _homes_of(os.getuid(), euid, env.get("SUDO_UID"))


def _claude_keys(data):
    return [k.decode(errors="replace") for k in (e.split(b"=", 1)[0] for e in data.split(b"\0") if e)
            if k.startswith(b"CLAUDE")]


def _ancestor_problem(env, euid, proc, pid):
    """0.2.32: the root walk. From `pid` (default: the parent) up to pid 1 through /proc/<pid>/status
    PPid, refuse when any ancestor's /proc/<pid>/environ has a CLAUDE* variable (sudo drops them from
    this process's own environment, its parents keep them). Fails closed: an ancestor whose environ or
    status cannot be read refuses too, except with a test HOME (the tests' fake roots)."""
    pid = os.getppid() if pid is None else pid
    lenient = _test_home(env, euid)
    seen = set()
    while pid and pid > 1:
        if pid in seen or len(seen) > 4096:
            return "the parent chain of this process loops at pid %d" % pid
        seen.add(pid)
        base = os.path.join(proc, str(pid))
        try:
            with open(os.path.join(base, "environ"), "rb") as f:
                hit = _claude_keys(f.read())
        except OSError as e:
            if lenient:
                hit = []
            else:
                return "cannot read %s/environ as root (%s): refusing (fail closed)" % (base, e.strerror or e)
        if hit:
            try:
                with open(os.path.join(base, "comm")) as f:
                    name = f.read().strip()
            except OSError:
                name = "?"
            return "parent %d (%s) has %s" % (pid, name, hit[0])
        try:
            with open(os.path.join(base, "status")) as f:
                pid = next(int(l.split()[1]) for l in f if l.startswith("PPid:"))
        except (OSError, ValueError, IndexError, StopIteration) as e:
            if lenient:
                break
            return "cannot read the parent of pid %d from %s/status as root (%s): refusing (fail closed)" % (
                pid, base, getattr(e, "strerror", None) or e.__class__.__name__)
    return ""


def claude_session_problem(environ=None, euid=None, proc="/proc", pid=None):
    """Why an install / undo must not run now, or "".

    User space (0.2.31, unchanged): THIS process's environment has a CLAUDE* variable and HOME is the
    user's real home (not a test HOME). Parents do not count: the coordinator's deploys start through
    `env -i` as children of its session and pass.

    As root (0.2.32, euid 0: sudo drops CLAUDE* from the environment): any CLAUDE* variable in this
    process's environment (whatever HOME says) OR in any ancestor's /proc/<pid>/environ, walking
    /proc/<pid>/status PPid up to pid 1 (`_ancestor_problem`). Unreadable /proc entries refuse (fail
    closed) unless HOME is a test HOME. `euid`, `proc` and `pid` are for tests (a fake proc tree)."""
    env = os.environ if environ is None else environ
    euid = os.geteuid() if euid is None else euid
    claude = sorted(k for k in env if k.startswith("CLAUDE"))
    home = env.get("HOME") or ""
    if euid == 0:
        if claude:
            return ("refusing to change the system as root from a Claude session (%s set): the user runs "
                    "root steps from their own session" % claude[0])
        why = _ancestor_problem(env, euid, proc, pid)
        if why:
            return ("refusing to change the system as root from a Claude session: %s. The user runs root "
                    "steps from their own session (a Desktop launcher)" % why)
        return ""
    if not claude:
        return ""
    if home and os.path.realpath(home) != _real_home():
        return ""
    return ("refusing to change the real home from a Claude session (%s set, HOME=%s): run it from the "
            "user's own session or the coordinator's deploy (env -i), or with a test HOME" % (claude[0], home or "unset"))



MAX_DEPTH = 128


def claude_in_tree(pid, stop_pid=1, proc="/proc"):
    """The pid of the first process from `pid` up to (not including) `stop_pid` whose environment
    has a CLAUDE* variable, or -1 when a process cannot be read or the chain is deeper than
    MAX_DEPTH (fail closed), else None."""
    seen = 0
    while pid and pid > 1 and pid != stop_pid:
        if seen >= MAX_DEPTH:                    # a chain this deep is not a real session: fail closed
            return -1
        seen += 1
        try:
            with open("%s/%d/environ" % (proc, pid), "rb") as f:
                env = f.read()
            with open("%s/%d/stat" % (proc, pid), "rb") as f:
                stat = f.read()
        except OSError:
            return -1
        for item in env.split(b"\0"):
            if item.startswith(b"CLAUDE"):
                return pid
        try:
            pid = int(stat[stat.rindex(b")") + 2:].split()[1])
        except (ValueError, IndexError):
            return -1
    return None
