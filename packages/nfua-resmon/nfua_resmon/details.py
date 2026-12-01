"""What the CPU tab shows below the processes: services, associated handles, associated modules,
and the wait chain of a process. Read on demand (ticked processes, a search), never per tick for
every process.
"""
import collections
import os
import re

from . import procfs

ACCESS_DENIED = "Access denied"

# ------------------------------------------------------------------ services
UNIT_DIRS_SYSTEM = ("/etc/systemd/system", "/run/systemd/system", "/run/systemd/transient",
                    "/usr/local/lib/systemd/system", "/usr/lib/systemd/system", "/lib/systemd/system")
UNIT_DIRS_USER = ("~/.config/systemd/user", "/etc/systemd/user", "/run/user/%d/systemd/transient",
                  "/usr/local/lib/systemd/user", "/usr/lib/systemd/user")
_desc_cache = {}


def unit_description(unit):
    """Description= of a unit file (template file for foo@x.service); '' when not found."""
    if unit in _desc_cache:
        return _desc_cache[unit]
    names = [unit]
    if "@" in unit:
        names.append(unit.split("@", 1)[0] + "@.service")
    dirs = [d.replace("~", os.path.expanduser("~"), 1) if d.startswith("~") else
            (d % os.getuid() if "%d" in d else d) for d in UNIT_DIRS_USER + UNIT_DIRS_SYSTEM]
    desc = ""
    for d in dirs:
        for n in names:
            text = procfs.read_text(os.path.join(d, n))
            if text:
                m = re.search(r"^Description=(.*)$", text, re.M)
                if m:
                    desc = m.group(1).strip()
                    break
        if desc:
            break
    _desc_cache[unit] = desc
    return desc


def services(procs):
    """Rows of the Services table from the processes' cgroups: one row per (unit, pid)."""
    rows = []
    for pr in procs:
        if pr.unit:
            rows.append({"name": pr.unit[:-8] if pr.unit.endswith(".service") else pr.unit,
                         "unit": pr.unit, "pid": pr.pid, "description": unit_description(pr.unit),
                         "status": "Running" if pr.status != "Terminated" else "Stopped",
                         "group": "user" if pr.uid == os.getuid() and pr.uid != 0 else "system",
                         "cpu": pr.cpu, "cpu_avg": pr.cpu_avg, "image": pr.image})
    return rows


# ------------------------------------------------------------------ handles
def handle_kind(target):
    if target.startswith("socket:["):
        return "Socket"
    if target.startswith("pipe:["):
        return "Pipe"
    if target.startswith("anon_inode:"):
        return "Event" if "event" in target else "Anonymous"
    if target.startswith("/dev/"):
        return "Device"
    if target.startswith("/"):
        return "Directory" if os.path.isdir(target) else "File"
    return "Other"


def handles(pid, image="", root=None):
    """(rows, denied) for one process: every open file descriptor."""
    root = root or procfs.proc_root()
    fdd = os.path.join(root, str(pid), "fd")
    try:
        names = os.listdir(fdd)
    except OSError:
        return [], True
    rows = []
    for n in sorted(names, key=lambda x: int(x) if x.isdigit() else 0):
        try:
            t = os.readlink(os.path.join(fdd, n))
        except OSError:
            continue
        rows.append({"pid": pid, "image": image, "fd": int(n), "type": handle_kind(t), "name": t})
    return rows, False


def find_handles(text, procs, root=None, limit=2000):
    """Every readable process holding an open handle whose name contains TEXT (case-insensitive):
    "which process holds this file". (rows, denied process count)."""
    root = root or procfs.proc_root()
    needle = text.lower()
    rows = []
    denied = 0
    for pr in procs:
        fdd = os.path.join(root, str(pr.pid), "fd")
        try:
            names = os.listdir(fdd)
        except OSError:
            denied += 1
            continue
        for n in names:
            try:
                t = os.readlink(os.path.join(fdd, n))
            except OSError:
                continue
            if needle in t.lower():
                rows.append({"pid": pr.pid, "image": pr.image, "fd": int(n), "type": handle_kind(t), "name": t})
                if len(rows) >= limit:
                    return rows, denied
    return rows, denied


# ------------------------------------------------------------------ modules
_VER = re.compile(r"\.so((?:\.\d+)+)$")
_VER2 = re.compile(r"-(\d+(?:\.\d+)+)\.so")


def module_version(path):
    base = os.path.basename(path)
    m = _VER.search(base)
    if m:
        return m.group(1)[1:]
    m = _VER2.search(base)
    return m.group(1) if m else ""


def modules(pid, image="", root=None):
    """(rows, denied): shared libraries and the program file mapped by the process."""
    root = root or procfs.proc_root()
    b = procfs.read_all(os.path.join(root, str(pid), "maps"))
    if b is None:
        return [], True
    seen = collections.OrderedDict()
    for line in b.split(b"\n"):
        p = line.split(None, 5)
        if len(p) < 6:
            continue
        path = p[5].decode("utf-8", "replace").strip()
        if not path.startswith("/") or path.startswith(("/dev/", "/memfd:")):
            continue
        deleted = path.endswith(" (deleted)")
        if deleted:
            path = path[:-10]
        if ".so" not in os.path.basename(path) and b"x" not in p[1]:
            continue
        if path not in seen:
            seen[path] = deleted
    rows = []
    for path, deleted in seen.items():
        try:
            size = os.stat(path).st_size
        except OSError:
            size = None
        rows.append({"pid": pid, "image": image, "name": os.path.basename(path),
                     "version": module_version(path), "path": path + (" (deleted)" if deleted else ""),
                     "size": size})
    return rows, False


# ------------------------------------------------------------------ wait chain
SYSCALLS = {0: "read", 1: "write", 7: "poll", 17: "pread64", 18: "pwrite64", 19: "readv", 20: "writev",
            23: "select", 34: "pause", 35: "nanosleep", 42: "connect", 43: "accept", 45: "recvfrom",
            47: "recvmsg", 61: "wait4", 72: "fcntl", 73: "flock", 128: "rt_sigtimedwait",
            202: "futex", 230: "clock_nanosleep", 232: "epoll_wait", 247: "waitid", 270: "pselect6",
            271: "ppoll", 281: "epoll_pwait", 288: "accept4", 435: "clone3", 441: "epoll_pwait2"}
FD_CALLS = {0, 1, 17, 18, 19, 20, 42, 43, 45, 47, 72, 73, 288}
STATES = {"R": "Running", "S": "Waiting (sleeping)", "D": "Waiting (disk / uninterruptible)",
          "T": "Suspended (stopped)", "t": "Stopped by a debugger", "Z": "Ended (zombie)",
          "X": "Ended", "I": "Idle", "P": "Parked"}


def pipe_holders(target, root, skip_pid):
    """Other processes that hold the same pipe / socket (the other end of a wait)."""
    out = []
    for pid in procfs.pids(root):
        if pid == skip_pid:
            continue
        fdd = os.path.join(root, str(pid), "fd")
        try:
            names = os.listdir(fdd)
        except OSError:
            continue
        for n in names:
            try:
                if os.readlink(os.path.join(fdd, n)) == target:
                    st = procfs.parse_stat(procfs.read(os.path.join(root, str(pid), "stat")))
                    out.append((pid, st["comm"] if st else "?"))
                    break
            except OSError:
                continue
    return out


def wait_chain(pid, root=None):
    """What each thread of PID waits for, as far as /proc tells a normal user:
    {pid, image, state, threads: [{tid, name, state, wchan, syscall, on, holders}], notes}."""
    root = root or procfs.proc_root()
    base = os.path.join(root, str(pid))
    st = procfs.parse_stat(procfs.read(os.path.join(base, "stat")))
    if st is None:
        return {"pid": pid, "error": "The process has ended."}
    out = {"pid": pid, "image": st["comm"], "state": STATES.get(st["state"], st["state"]),
           "threads": [], "notes": []}
    try:
        tids = sorted(int(t) for t in os.listdir(os.path.join(base, "task")))
    except OSError:
        tids = [pid]
    unreadable = 0
    for tid in tids[:256]:
        tb = os.path.join(base, "task", str(tid))
        ts = procfs.parse_stat(procfs.read(os.path.join(tb, "stat")))
        if ts is None:
            continue
        wchan = (procfs.read(os.path.join(tb, "wchan")) or b"").decode("utf-8", "replace").strip()
        row = {"tid": tid, "name": ts["comm"], "state": STATES.get(ts["state"], ts["state"]),
               "wchan": "" if wchan in ("0", "") else wchan, "syscall": None, "on": None, "holders": []}
        sc = procfs.read(os.path.join(tb, "syscall"))
        if sc is None:
            unreadable += 1
        else:
            p = sc.split()
            if p and p[0] not in (b"running", b"-1"):
                try:
                    nr = int(p[0])
                    row["syscall"] = SYSCALLS.get(nr, "syscall %d" % nr)
                    if nr in FD_CALLS and len(p) > 1:
                        fd = int(p[1], 16)
                        try:
                            target = os.readlink(os.path.join(base, "fd", str(fd)))
                        except OSError:
                            target = "fd %d" % fd
                        row["on"] = target
                        if target.startswith(("pipe:[", "socket:[")):
                            row["holders"] = pipe_holders(target, root, pid)
                    elif nr == 61 and len(p) > 1:
                        child = int(p[1], 16)
                        if child > 0 and child < (1 << 31):
                            row["on"] = "child process %d" % child
                        else:
                            row["on"] = "any child process"
                    elif nr == 202:
                        row["on"] = "a lock (futex)"
                except ValueError:
                    pass
        out["threads"].append(row)
    if unreadable:
        out["notes"].append("The system call of %d thread(s) is not readable for a normal user "
                            "(kernel ptrace rules): only the state and the kernel wait point are shown."
                            % unreadable)
    if st["state"] in ("T", "t"):
        out["notes"].append("The process is suspended: Resume it to let it run again.")
    return out


def children(procs_by_pid, pid):
    """Every descendant of PID (deepest first: the order to end a tree)."""
    kids = collections.defaultdict(list)
    for p in procs_by_pid.values():
        kids[p.ppid].append(p.pid)
    out = []

    def walk(x, depth=0):
        if depth > 64:
            return
        for c in kids.get(x, ()):
            walk(c, depth + 1)
            out.append(c)
    walk(pid)
    return out
