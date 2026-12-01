"""The agent-session guard (0.2.42, plan Q7 / contract K5; standard library only).

An AI coding agent that works on this desktop starts its programs with a few marker variables in
their environment. Shell apps must not change the user's real system from such a session: they
show, plan, dry-run, and refuse the change itself (installers exit 3, root helpers answer
"refused"). This module is the ONE implementation of that check; which variables mark a session
(and how messages name it) is data, in `data/automation.txt`, never spelled in code.

    from nfua_common import automation
    automation.in_environ()                 # this process was started from an agent session
    automation.keys(os.environ)             # ["<marker>", ...] (sorted)
    automation.env_keys(raw_environ_bytes)  # the same for /proc/<pid>/environ contents
    automation.in_tree(pid, stop_pid=1)     # root helper: pid of the first marked caller up the
                                            # parent chain, -1 = cannot tell (fail closed), None = clean
    automation.session_problem()            # installer rule: why an install / undo must not run, or ""
    automation.refuse("nfua-x install.py")  # raise Refused (exit 3) with that reason

Behaviour is consistent across installers, daemons, and root helpers (`session_problem`,
`refuse`, `Refused`, `in_tree`).
"""
import os
import sys

DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "automation.txt")
MAX_DEPTH = 128               # parents in_tree() reads; a deeper chain cannot be told: fail closed
_data = {}


def _load():
    if not _data:
        prefixes, label = [], ""
        try:
            with open(DATA_FILE, encoding="utf-8") as f:
                for line in f:
                    body = line.split("#", 1)[0].strip()
                    word, _sep, rest = body.partition(" ")
                    if word == "prefix" and rest.strip():
                        prefixes.append(rest.strip())
                    elif word == "label" and rest.strip():
                        label = rest.strip()
        except OSError:
            pass
        if not prefixes:
            # the data file is part of the library: a missing / empty one must never turn the guard
            # off silently, so every check fails loudly instead (fail closed)
            raise RuntimeError("nfua_common.automation: no 'prefix' line in %s" % DATA_FILE)
        _data.update(prefixes=tuple(prefixes), label=label or "agent session",
                     bprefixes=tuple(p.encode() for p in prefixes))
    return _data


def prefixes():
    """The variable-name prefixes that mark an agent session (from the data file)."""
    return _load()["prefixes"]


def label():
    """How messages name such a session (e.g. "... from a <label> ...")."""
    return _load()["label"]


def is_marker(name):
    """True when the variable NAME marks an agent session."""
    return isinstance(name, str) and name.startswith(prefixes())


def is_agent_env_key(name):
    """True when the environment variable NAME belongs to an AI agent session."""
    return is_marker(name)


def keys(environ=None):
    """Sorted marker variable names in ENVIRON (default: this process's environment)."""
    env = os.environ if environ is None else environ
    return sorted(k for k in env if is_marker(k))


def agent_env_vars(env=None):
    """Sorted agent-session marker variable names in ENV (default: os.environ)."""
    return keys(env)


def in_environ(environ=None):
    """True when ENVIRON (default: this process's) has a marker variable."""
    return bool(keys(environ))


def env_keys(data):
    """Marker names in the raw contents of a /proc/<pid>/environ file (bytes, NUL separated)."""
    bp = _load()["bprefixes"]
    return [k.decode(errors="replace") for k in (e.split(b"=", 1)[0] for e in data.split(b"\0") if e)
            if k.startswith(bp)]


def _bytes_marked(data):
    bp = _load()["bprefixes"]
    return any(item.startswith(bp) for item in data.split(b"\0"))


_USER_SYSTEMD_BINS = (b"/usr/lib/systemd/systemd", b"/lib/systemd/systemd")


def _parse_stat(stat_bytes):
    """Return (comm_bytes, ppid_int) from /proc/<pid>/stat, using the rightmost ')'."""
    lp = stat_bytes.index(b"(")
    rp = stat_bytes.rindex(b")")
    if rp < lp:
        raise ValueError("malformed stat")
    comm = stat_bytes[lp + 1:rp]
    ppid = int(stat_bytes[rp + 1:].split()[1])
    return comm, ppid


def _is_user_systemd(base):
    """True only for the PID-1-parented `systemd --user` manager of this user session."""
    with open(base + "/stat", "rb") as f:
        comm, ppid = _parse_stat(f.read())
    if ppid != 1 or comm != b"systemd":
        return False
    with open(base + "/cmdline", "rb") as f:
        args = f.read().split(b"\0")
    return len(args) >= 2 and args[0] in _USER_SYSTEMD_BINS and args[1] == b"--user"


def in_tree(pid, stop_pid=1, proc="/proc", max_depth=MAX_DEPTH):
    """The root helpers' tree walk: the pid of the first process from PID up to
    (not including) STOP_PID or pid 1 whose environment has a marker variable; -1 when PID <= 0,
    a process cannot be read, PPid hits 0 before STOP_PID/1, or the chain is deeper than MAX_DEPTH
    (fail closed); None when the chain is clean.
    When non-root (`os.geteuid() != 0`) hits `PermissionError` reading `/proc/<pid>/environ`:
    stop cleanly and return None for a process owned by another UID (e.g. lightdm or root sshd)
    or the PID-1-parented `systemd --user` manager; for a non-dumpable same-UID ancestor with a
    valid parent (`ppid > 1`, e.g. `sshd-session`), keep walking up by `ppid` (a same-UID
    unreadable `ppid <= 1` or unreadable `/stat` still fails closed). Root (`euid == 0`) and
    other `OSError`s fail closed (-1).
    The parent comes from /proc/<pid>/stat (the field after the command name's ')')."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return -1
    seen = 0
    while pid > 1 and pid != stop_pid:
        if seen >= max_depth:
            return -1
        seen += 1
        base = "%s/%d" % (proc, pid)
        try:
            with open(base + "/environ", "rb") as f:
                env = f.read()
        except PermissionError:
            euid = os.geteuid()
            if euid != 0:
                try:
                    if os.stat(base).st_uid != euid or _is_user_systemd(base):
                        return None
                    with open(base + "/stat", "rb") as f:
                        _comm, ppid = _parse_stat(f.read())
                except (OSError, ValueError, IndexError):
                    return -1
                if ppid <= 1:
                    return -1
                pid = ppid
                continue
            return -1
        except OSError:
            return -1
        try:
            with open(base + "/stat", "rb") as f:
                _comm, ppid = _parse_stat(f.read())
        except (OSError, ValueError, IndexError):
            return -1
        if _bytes_marked(env):
            return pid
        if ppid <= 0:
            return -1
        pid = ppid
    return None


def agent_in_tree(pid=None, stop_pid=1, proc="/proc", max_depth=MAX_DEPTH):
    """Like `in_tree`, defaulting PID to the current process (`os.getpid()`)."""
    return in_tree(os.getpid() if pid is None else pid, stop_pid=stop_pid, proc=proc, max_depth=max_depth)


def __getattr__(name):
    if name == "AGENT_ENV_PREFIXES":
        return prefixes()
    raise AttributeError("module %r has no attribute %r" % (__name__, name))


# ----------------------------------------------------------------------------- the installer rule
class Refused(SystemExit):
    """Raised when a change from an automation session is refused (exit code 3)."""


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


def ancestor_problem(env, euid, proc, pid):
    """0.2.32: the root walk. From `pid` (default: the parent) up to pid 1 through /proc/<pid>/status
    PPid, refuse when any ancestor's /proc/<pid>/environ has a marker variable (sudo drops them from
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
                hit = env_keys(f.read())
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


def session_problem(environ=None, euid=None, proc="/proc", pid=None):
    """Why an install / undo must not run now, or "".

    User space (0.2.31): THIS process's environment has a marker variable and HOME is the user's
    real home (not a test HOME). Parents do not count: deployments started through
    `env -i` cleanly pass.

    As root (0.2.32, euid 0: sudo drops the markers from the environment): any marker in this
    process's environment (whatever HOME says) OR in any ancestor's /proc/<pid>/environ, walking
    /proc/<pid>/status PPid up to pid 1 (`ancestor_problem`). Unreadable /proc entries refuse (fail
    closed) unless HOME is a test HOME. `euid`, `proc` and `pid` are for tests (a fake proc tree)."""
    env = os.environ if environ is None else environ
    euid = os.geteuid() if euid is None else euid
    marked = keys(env)
    home = env.get("HOME") or ""
    lab = label()
    if euid == 0:
        if marked:
            return ("refusing to change the system as root from a %s (%s set): the user runs "
                    "root steps from their own session" % (lab, marked[0]))
        why = ancestor_problem(env, euid, proc, pid)
        if why:
            return ("refusing to change the system as root from a %s: %s. The user runs root "
                    "steps from their own session (a Desktop launcher)" % (lab, why))
        return ""
    if not marked:
        return ""
    if home and os.path.realpath(home) != _real_home():
        return ""
    return ("refusing to change the real home from a %s (%s set, HOME=%s): run it from the "
            "user's own session or the coordinator's deploy (env -i), or with a test HOME" % (lab, marked[0], home or "unset"))


def refuse(app="install.py", environ=None, **kw):
    """Raise Refused (exit code 3, the reason on stderr) when `session_problem` says so."""
    why = session_problem(environ, **kw)
    if why:
        print("%s: %s" % (app, why), file=sys.stderr)
        raise Refused(3)
