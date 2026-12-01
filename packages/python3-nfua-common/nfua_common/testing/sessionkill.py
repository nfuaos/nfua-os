"""Killing by name inside a hidden session, without reaching anything outside it.

`pkill` and `killall` reach every display: on 2026-11-15 a probe inside a hidden session ran
`pkill -9 -f "^xfce4-session"` meaning its own test session and killed the user's real
desktop session. So inside `nfua_hidden` the names `pkill` and `killall` are stand-ins (first on
PATH, `$W/guard`) that end here. They signal ONLY processes of this hidden session and say so
when they left others alone:

    pkill: nfua_hidden: left 2 matching process(es) outside this hidden session alone (pid 1234 xfce4-session, …)

A process belongs to the session when its environment (`/proc/<pid>/environ`) carries this
session's DISPLAY or its work folder ($W), or when it descends from the harness process. The
session's X server and the harness itself are never signalled, nor the caller's own parents.

The documented way, which needs no pattern at all:

    nfua_kill_session_procs xfce4-session explorer.py        # bash, inside nfua_hidden
    sessionkill.kill_session_procs("xfce4-session")         # Python

It takes exact names (the process name, or the file name of the program or of the script it
runs), sends TERM, waits up to 2 s and sends KILL to what is left.

What this cannot stop: `/usr/bin/pkill` called by its full path, or a kill by pid of a
process that is not the test's own. The rule stays: NEVER kill by name; kill by pid.
"""

import os
import re
import signal
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
if _ROOT not in sys.path:                                 # this file also runs as a script
    sys.path.insert(0, _ROOT)
from nfua_common import legacy  # noqa: E402


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def _stat(pid):
    """(comm, ppid) or None."""
    raw = _read("/proc/%d/stat" % pid)
    if not raw:
        return None
    try:
        a, b = raw.index(b"("), raw.rindex(b")")
        return raw[a + 1:b].decode("utf-8", "replace"), int(raw[b + 2:].split()[1])
    except (ValueError, IndexError):
        return None


class Proc:
    def __init__(self, pid, comm, ppid):
        self.pid, self.comm, self.ppid = pid, comm, ppid
        raw = _read("/proc/%d/cmdline" % pid) or b""
        self.argv = [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a]
        self.cmdline = " ".join(self.argv)
        self.env = None

    def environ(self):
        if self.env is None:
            raw = _read("/proc/%d/environ" % self.pid)
            self.env = {} if raw is None else dict(
                x.decode("utf-8", "replace").partition("=")[::2] for x in raw.split(b"\0") if b"=" in x)
        return self.env

    def names(self):
        """Exact names this process answers to: its name, the program's file name, and the
        file name of the script an interpreter runs."""
        out = {self.comm}
        for a in self.argv[:3]:
            if a and not a.startswith("-"):
                out.add(os.path.basename(a))
        return out

    def label(self):
        return "pid %d %s" % (self.pid, self.comm)


def processes():
    out = {}
    uid = os.getuid()
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        pid = int(name)
        try:
            if os.stat("/proc/%d" % pid).st_uid != uid:
                continue
        except OSError:
            continue
        st = _stat(pid)
        if st:
            out[pid] = Proc(pid, *st)
    return out


class Session:
    """This hidden session, from the environment the harness gave ($NFUA_HIDDEN_DISPLAY, $W,
    $NFUA_HIDDEN_PID)."""

    def __init__(self, env=None):
        e = os.environ if env is None else env
        self.display = (legacy.getenv("NFUA_HIDDEN_DISPLAY", None, e) or "").split(".")[0]
        self.work = e.get("W") or ""
        try:
            self.root = int(legacy.getenv("NFUA_HIDDEN_PID", None, e) or 0)
        except ValueError:
            self.root = 0
        if not (self.display.startswith(":") and self.display[1:].isdigit()) or self.display == ":0":
            raise SystemExit("sessionkill: not inside a hidden session (no $NFUA_HIDDEN_DISPLAY): nothing signalled")
        self.procs = processes()
        me, self.parents = os.getpid(), set()
        while me in self.procs and me > 1:                      # the caller and its parents
            self.parents.add(me)
            me = self.procs[me].ppid

    def _descends(self, p):
        seen, pid = 0, p.ppid
        while self.root and pid > 1 and seen < 64:
            if pid == self.root:
                return True
            q = self.procs.get(pid)
            if q is None:
                return False
            pid, seen = q.ppid, seen + 1
        return False

    def has(self, p):
        """True when the process belongs to this session and may be signalled."""
        if p.pid in self.parents or p.pid == self.root or p.pid <= 1 or p.comm == "Xvfb":
            return False
        e = p.environ()
        if e.get("DISPLAY", "").split(".")[0] == self.display or legacy.getenv("NFUA_HIDDEN_DISPLAY", "", e).split(".")[0] == self.display:
            return True
        if self.work and e.get("W") == self.work:
            return True
        return self._descends(p)

    def split(self, matching):
        inside = [p for p in matching if self.has(p)]
        outside = [p for p in matching if not self.has(p) and p.pid not in self.parents]
        return inside, outside


def _signal(text):
    t = str(text).upper()
    if t.isdigit():
        return int(t)
    t = t if t.startswith("SIG") else "SIG" + t
    try:
        return int(getattr(signal, t))
    except (AttributeError, TypeError):
        raise SystemExit("sessionkill: unknown signal %r" % text)


def _send(procs, sig):
    n = 0
    for p in procs:
        try:
            os.kill(p.pid, sig)
            n += 1
        except OSError:
            pass
    return n


def _say(tool, outside):
    if outside:
        print("%s: nfua_hidden: left %d matching process(es) outside this hidden session alone (%s)" % (
            tool, len(outside), ", ".join(p.label() for p in outside[:8]) + (", …" if len(outside) > 8 else "")),
            file=sys.stderr)


def kill_session_procs(*names, sig=signal.SIGTERM, wait=2.0, env=None, quiet=False):
    """End this session's processes with one of the exact `names` (see the top): `sig`, then
    KILL for what is still there after `wait` seconds. Returns the pids that were signalled."""
    s = Session(env)
    want = set(names)
    inside, outside = s.split([p for p in s.procs.values() if p.names() & want])
    _send(inside, sig)
    end = time.monotonic() + wait
    left = inside
    while left and time.monotonic() < end:
        time.sleep(0.05)
        left = [p for p in left if _stat(p.pid) and _stat(p.pid)[0] == p.comm and (_read("/proc/%d/status" % p.pid) or b"").find(b"State:\tZ") < 0]
    if left and sig != signal.SIGKILL:
        _send(left, signal.SIGKILL)
    if not quiet:
        _say("nfua_kill_session_procs", outside)
    return [p.pid for p in inside]


# ------------------------------------------------------------------ the pkill / killall faces
PKILL_VALUE = {"-u", "-U", "-g", "-G", "-P", "-s", "-t", "-F", "--euid", "--uid", "--group", "--parent", "--session",
               "--terminal", "--pidfile", "--ns", "--nslist", "--cgroup", "-y", "-Z", "-r", "--runstates", "-O", "--older"}


def pkill(argv, env=None):
    sig, full, exact, icase, newest, oldest, count, echo, parent, pattern = signal.SIGTERM, False, False, False, False, False, False, False, None, None
    it = iter(argv)
    for a in it:
        if a == "--":
            pattern = next(it, None)
            break
        if a == "--signal":
            sig = _signal(next(it, ""))
        elif a.startswith("--signal="):
            sig = _signal(a.split("=", 1)[1])
        elif a in ("-P", "--parent"):
            parent = {int(x) for x in next(it, "").split(",") if x.strip().isdigit()}
        elif a in PKILL_VALUE:
            next(it, None)                                   # own user's processes only, in any case
        elif a in ("--full", "--exact", "--ignore-case", "--newest", "--oldest", "--count", "--echo"):
            full, exact, icase = full or a == "--full", exact or a == "--exact", icase or a == "--ignore-case"
            newest, oldest = newest or a == "--newest", oldest or a == "--oldest"
            count, echo = count or a == "--count", echo or a == "--echo"
        elif a.startswith("--"):
            print("pkill: nfua_hidden: option %s is not supported by the hidden session's pkill: nothing signalled" % a, file=sys.stderr)
            return 2
        elif a.startswith("-") and len(a) > 1 and (a[1:].isdigit() or a[1:].isupper()):
            sig = _signal(a[1:])
        elif a.startswith("-") and len(a) > 1:
            for c in a[1:]:
                if c not in "fxinoceql":
                    print("pkill: nfua_hidden: option -%s is not supported by the hidden session's pkill: nothing signalled" % c, file=sys.stderr)
                    return 2
            full, exact, icase = full or "f" in a, exact or "x" in a, icase or "i" in a
            newest, oldest, count, echo = newest or "n" in a, oldest or "o" in a, count or "c" in a, echo or "e" in a
        elif pattern is None:
            pattern = a
        else:
            print("pkill: only one pattern can be provided", file=sys.stderr)
            return 2
    if pattern is None and parent is None:
        print("pkill: no matching criteria specified", file=sys.stderr)
        return 2
    try:
        rx = re.compile(pattern or "", re.I if icase else 0)
    except re.error as e:
        print("pkill: bad pattern: %s" % e, file=sys.stderr)
        return 2
    s = Session(env)
    hits = []
    for p in s.procs.values():
        text = (p.cmdline or p.comm) if full else p.comm
        if not (rx.fullmatch(text) if exact else rx.search(text)):
            continue
        if parent is not None and p.ppid not in parent:
            continue
        hits.append(p)
    inside, outside = s.split(hits)
    inside.sort(key=lambda p: p.pid)
    if newest:
        inside = inside[-1:]
    elif oldest:
        inside = inside[:1]
    n = _send(inside, sig)
    if echo:
        for p in inside:
            print("%s killed (pid %d)" % (p.comm, p.pid))
    if count:
        print(n)
    _say("pkill", outside)                  # kill-by-name: reviewed, the tool's name in a message, not a call
    return 0 if n else 1


def killall(argv, env=None):
    sig, exact, regex, icase, quiet, wait, names = signal.SIGTERM, False, False, False, False, False, []
    it = iter(argv)
    for a in it:
        if a == "--":
            names += list(it)
            break
        if a in ("-s", "--signal"):
            sig = _signal(next(it, ""))
        elif a in ("-u", "--user", "-o", "--older-than", "-y", "--younger-than", "-Z", "--context", "-n", "--ns"):
            next(it, None)
        elif a in ("--exact", "--regexp", "--ignore-case", "--quiet", "--wait", "--verbose", "--process-group", "--interactive"):
            exact, regex, icase = exact or a == "--exact", regex or a == "--regexp", icase or a == "--ignore-case"
            quiet, wait = quiet or a == "--quiet", wait or a == "--wait"
        elif a.startswith("--"):
            print("killall: nfua_hidden: option %s is not supported by the hidden session's killall: nothing signalled" % a, file=sys.stderr)
            return 2
        elif a.startswith("-") and len(a) > 1 and (a[1:].isdigit() or a[1:].isupper() and a[1:] != "I"):
            sig = _signal(a[1:])
        elif a.startswith("-") and len(a) > 1:
            for c in a[1:]:
                if c not in "erIqwvg":
                    print("killall: nfua_hidden: option -%s is not supported by the hidden session's killall: nothing signalled" % c, file=sys.stderr)
                    return 2
            exact, regex, icase = exact or "e" in a, regex or "r" in a, icase or "I" in a
            quiet, wait = quiet or "q" in a, wait or "w" in a
        else:
            names.append(a)
    if not names:
        print("killall: no process name given", file=sys.stderr)
        return 2
    s = Session(env)
    total, rc = 0, 0
    for name in names:
        hits = []
        for p in s.procs.values():
            own = p.names()
            if regex:
                ok = any(re.search(name, x, re.I if icase else 0) for x in own)
            elif icase:
                ok = name.lower() in {x.lower() for x in own}
            else:
                ok = name in own or (len(name) > 15 and not exact and p.comm == name[:15])
            if ok:
                hits.append(p)
        inside, outside = s.split(hits)
        n = _send(inside, sig)
        total += n
        if not n:
            rc = 1
            if not quiet:
                print("%s: no process found" % name, file=sys.stderr)
        _say("killall", outside)            # kill-by-name: reviewed, the tool's name in a message, not a call
        if wait:
            end = time.monotonic() + 10
            while time.monotonic() < end and any(_stat(p.pid) for p in inside):
                time.sleep(0.05)
    return rc


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    tool = argv.pop(0) if argv else ""
    if tool == "pkill":
        return pkill(argv)
    if tool == "killall":
        return killall(argv)
    if tool == "session":
        sig = signal.SIGTERM
        if argv[:1] == ["-s"] and len(argv) > 1:
            sig, argv = _signal(argv[1]), argv[2:]
        if not argv:
            print("usage: nfua_kill_session_procs [-s SIGNAL] NAME…", file=sys.stderr)
            return 2
        pids = kill_session_procs(*argv, sig=sig)
        print("%d process(es) of this hidden session ended" % len(pids))
        return 0
    print("usage: sessionkill.py pkill|killall|session …", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
