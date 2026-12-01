"""Small, fast readers of /proc and /sys (standard library only).

Every reader takes paths under a ROOT so the tests can hand in a stand-in tree
($NFUA_RESMON_PROC / $NFUA_RESMON_SYS, default /proc and /sys). Reads go through os.open /
os.read (no buffered file objects: about a third of the cost per file).
"""
import os
import pwd

O_RDONLY = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
CLK_TCK = os.sysconf("SC_CLK_TCK")
PAGE = os.sysconf("SC_PAGE_SIZE")


def proc_root():
    return os.environ.get("NFUA_RESMON_PROC") or "/proc"


def sys_root():
    return os.environ.get("NFUA_RESMON_SYS") or "/sys"


def read(path, size=1 << 16):
    """bytes of a SMALL file in one read (stat, statm, io ...), or None (gone, access denied)."""
    try:
        fd = os.open(path, O_RDONLY)
    except OSError:
        return None
    try:
        return os.read(fd, size)
    except OSError:
        return None
    finally:
        os.close(fd)


def read_all(path, size=1 << 17):
    """bytes of a file of any length (maps, mounts, net tables), or None."""
    try:
        fd = os.open(path, O_RDONLY)
    except OSError:
        return None
    try:
        chunks = []
        while True:
            b = os.read(fd, size)
            if not b:
                break
            chunks.append(b)
        return b"".join(chunks)
    except OSError:
        return None
    finally:
        os.close(fd)


def read_text(path):
    b = read_all(path)
    return None if b is None else b.decode("utf-8", "replace")


def pids(root=None):
    root = root or proc_root()
    out = []
    try:
        with os.scandir(root) as it:
            for e in it:
                n = e.name
                if n[0] in "123456789" and n.isdigit():
                    out.append(int(n))
    except OSError:
        pass
    return out


def parse_stat(b):
    """/proc/<pid>/stat -> dict or None. comm may hold spaces and parentheses: cut at the LAST ')'."""
    if not b:
        return None
    l = b.find(b"(")
    r = b.rfind(b")")
    if l < 0 or r < 0:
        return None
    f = b[r + 2:].split()
    if len(f) < 22:
        return None
    return {"comm": b[l + 1:r].decode("utf-8", "replace"), "state": f[0].decode(), "ppid": int(f[1]),
            "minflt": int(f[7]), "majflt": int(f[9]), "utime": int(f[11]), "stime": int(f[12]),
            "nice": int(f[16]), "threads": int(f[17]), "start": int(f[19]), "vsize": int(f[20]),
            "rss": int(f[21]) * PAGE, "flags": int(f[6])}


def parse_statm(b):
    """size resident shared text lib data dt (pages) -> bytes dict (commit = data + stack)."""
    if not b:
        return None
    f = b.split()
    if len(f) < 6:
        return None
    res, shared, data = int(f[1]) * PAGE, int(f[2]) * PAGE, int(f[5]) * PAGE
    return {"ws": res, "share": shared, "priv": max(0, res - shared), "commit": data}


def parse_io(b):
    if not b:
        return None
    d = {}
    for line in b.split(b"\n"):
        k, _, v = line.partition(b":")
        if v:
            d[k.decode()] = int(v)
    return d


def parse_cmdline(b):
    if not b:
        return []
    return [a.decode("utf-8", "replace") for a in b.rstrip(b"\0").split(b"\0")]


def parse_kv(b, sep=b":"):
    """'Key:   123 kB' lines -> {Key: int bytes} (kB converted) or raw ints."""
    d = {}
    if not b:
        return d
    for line in b.split(b"\n"):
        k, _, v = line.partition(sep)
        if not v:
            continue
        p = v.split()
        if not p:
            continue
        try:
            n = int(p[0])
        except ValueError:
            continue
        if len(p) > 1 and p[1] == b"kB":
            n *= 1024
        d[k.decode().strip()] = n
    return d


def parse_cpu_lines(b):
    """/proc/stat -> {"cpu": [fields], "cpu0": [...], ...}"""
    out = {}
    if not b:
        return out
    for line in b.split(b"\n"):
        if line.startswith(b"cpu"):
            p = line.split()
            out[p[0].decode()] = [int(x) for x in p[1:]]
    return out


def cpu_busy_total(f):
    """(busy, total) jiffies of one cpu line: idle + iowait are idle; guest is inside user."""
    if not f:
        return 0, 0
    total = sum(f[:8])
    idle = f[3] + (f[4] if len(f) > 4 else 0)
    return total - idle, total


def parse_diskstats(b):
    """{name: (reads, rd_sectors, writes, wr_sectors, in_flight, io_ticks_ms, weighted_ms)}"""
    out = {}
    if not b:
        return out
    for line in b.split(b"\n"):
        p = line.split()
        if len(p) < 14:
            continue
        name = p[2].decode()
        out[name] = (int(p[3]), int(p[5]), int(p[7]), int(p[9]), int(p[11]), int(p[12]), int(p[13]))
    return out


def parse_netdev(b):
    """{iface: (rx_bytes, tx_bytes)}"""
    out = {}
    if not b:
        return out
    for line in b.split(b"\n")[2:]:
        name, _, rest = line.partition(b":")
        p = rest.split()
        if len(p) >= 9:
            out[name.strip().decode()] = (int(p[0]), int(p[8]))
    return out


_users = {}


def user_name(uid):
    if uid not in _users:
        try:
            _users[uid] = pwd.getpwuid(uid).pw_name
        except KeyError:
            _users[uid] = str(uid)
    return _users[uid]


def owner(path):
    try:
        return os.stat(path).st_uid
    except OSError:
        return None
