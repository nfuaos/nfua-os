"""The sampler: one `tick()` a second reads what the visible tab needs and keeps the history.

Cost (measured 2026-11-19, 420 processes, see notes/nfua-resmon.md): the per-process pass
(stat + statm + io for every process) is about 5 ms of one core; the rest of a tick well under
1 ms. Parts are switched on by `want` so a hidden tab costs nothing:

    "procs"   every process: CPU, threads, memory, hard faults   (always while the window shows)
    "io"      /proc/<pid>/io for every process (Overview / Disk)
    "net"     TCP connections and per-process network bytes      (Overview / Network)
    "listen"  UDP tables + listening ports                       (Network)
    "files"   per-file disk activity of busy processes          (Disk)
    "freq"    CPU clock of every core                           (CPU / Overview)
The system totals (CPU, memory, disks, adapters) are always read: they feed the graphs and
cost a few hundred microseconds.

Averages are over the last 60 seconds like the familiar tool: "Average CPU", disk B/s and
network B/s per process. A process that ends stays a few seconds as "Terminated".
"""
import collections
import os
import time

from . import procfs, sockets

AVG_SPAN = 60.0
ENDED_KEEP = 3.0
HISTORY = 120                         # graph samples kept (the widest graph shows 60)
SECTOR = 512
FD_BATCH = 256                        # rolling FD scan batch size for high-FD processes
FD_ACTIVE_CAP = 128                   # max already-active FDs pinned per high-FD tick


class Proc:
    __slots__ = ("pid", "start", "comm", "image", "cmdline", "exe", "desc", "uid", "user", "unit",
                 "state", "ppid", "threads", "nice", "ticks", "cpu", "cpu_hist", "cpu_avg",
                 "majflt", "faults", "commit", "ws", "share", "priv", "io_ok", "io_r", "io_w",
                 "io_hist", "rd", "wr", "net_hist", "net_s", "net_r", "net_tot", "ended", "seen",
                 "statm_due", "io_moved", "idle", "t_read", "version")

    def __init__(self, pid, start):
        self.pid = pid
        self.start = start
        self.comm = self.image = self.desc = self.exe = ""
        self.cmdline = []
        self.uid = None
        self.user = ""
        self.unit = None
        self.state = "R"
        self.ppid = 0
        self.threads = 0
        self.nice = 0
        self.ticks = 0
        self.cpu = 0.0
        self.cpu_hist = collections.deque()
        self.cpu_avg = 0.0
        self.majflt = 0
        self.faults = 0.0
        self.commit = self.ws = self.share = self.priv = 0
        self.io_ok = None
        self.io_r = self.io_w = 0
        self.io_hist = collections.deque()
        self.rd = self.wr = 0.0
        self.net_hist = collections.deque()
        self.net_s = self.net_r = 0.0
        self.net_tot = [0, 0]
        self.ended = None
        self.seen = 0
        self.statm_due = 0
        self.io_moved = False
        self.idle = 0                 # ticks in a row without CPU time
        self.t_read = None            # when stat was last read
        self.version = 0              # +1 at every read: the window rebuilds a row only then

    @property
    def status(self):
        if self.ended is not None or self.state in ("Z", "X", "x"):
            return "Terminated"
        if self.state in ("T", "t"):
            return "Suspended"
        return "Running"

    def row(self):
        """Plain dict for listings and the tables."""
        return {"pid": self.pid, "image": self.image, "description": self.desc, "user": self.user,
                "status": self.status, "threads": self.threads, "cpu": round(self.cpu, 2),
                "cpu_avg": round(self.cpu_avg, 2), "hard_faults": round(self.faults, 2),
                "commit": self.commit, "working_set": self.ws, "shareable": self.share,
                "private": self.priv, "read_bps": round(self.rd, 1), "write_bps": round(self.wr, 1),
                "send_bps": round(self.net_s, 1), "receive_bps": round(self.net_r, 1),
                "service": self.unit, "ppid": self.ppid, "state": self.state,
                "io_readable": self.io_ok is not False}


def _avg_rate(hist, now, vals):
    """Append (now, *vals) to a history deque, drop entries older than AVG_SPAN, rate over it."""
    if hist and now - hist[-1][0] > 5.0:          # a gap (the part was off): start again
        hist.clear()
    hist.append((now,) + tuple(vals))
    while len(hist) > 2 and now - hist[1][0] >= AVG_SPAN:
        hist.popleft()
    t0 = hist[0]
    dt = now - t0[0]
    if dt <= 0:
        return tuple(0.0 for _ in vals)
    return tuple(max(0.0, (v - v0) / dt) for v, v0 in zip(vals, t0[1:]))


def image_of(comm, cmdline, exe):
    """The name in the Image column: the program file's name (exe link), else argv[0]'s name,
    else comm. Interpreters stay what they are (python3); the script shows in the description."""
    base = os.path.basename(exe) if exe else ""
    if base.endswith(" (deleted)"):
        base = base[:-10]
    if not base and cmdline and cmdline[0]:
        base = os.path.basename(cmdline[0].split(" ")[0])
    return base or comm


INTERPRETERS = ("python", "perl", "ruby", "node", "bash", "sh", "dash", "java", "lua", "php")


def description_of(image, cmdline, desktop_names):
    """The Description column: an interpreter's script (folder/script), else the shown name of
    the program's .desktop file, else the command line."""
    if cmdline and len(cmdline) > 1 and image.startswith(INTERPRETERS):
        args = cmdline[1:]
        skip = False
        for i, a in enumerate(args):
            if skip:
                skip = False
                continue
            if a in ("-X", "-W", "-Q", "-c"):        # options that take a value
                skip = True
                continue
            if a == "-m" and i + 1 < len(args):
                return args[i + 1]
            if a and not a.startswith("-"):
                d = os.path.basename(os.path.dirname(a)) if "/" in a else ""
                return d + "/" + os.path.basename(a) if d else os.path.basename(a)
    name = desktop_names.get(image)
    if name and not image.startswith(INTERPRETERS):
        return name
    return " ".join(cmdline)[:120] if cmdline else ""


def unit_of(cgroup_bytes):
    """The systemd service of a process from /proc/<pid>/cgroup (v2 line '0::/...')."""
    if not cgroup_bytes:
        return None
    for line in cgroup_bytes.split(b"\n"):
        if line.startswith(b"0::"):
            parts = line[3:].decode("utf-8", "replace").strip("/").split("/")
            for p in reversed(parts):
                if p.endswith(".service") and not p.startswith("user@"):
                    return p
            return None
    return None


def desktop_index():
    """{program file name: shown name} from the installed .desktop files (read once)."""
    out = {}
    dirs = [os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "applications")]
    dirs += [os.path.join(d, "applications") for d in
             (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    for d in reversed(dirs):
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            if not n.endswith(".desktop"):
                continue
            try:
                with open(os.path.join(d, n), encoding="utf-8", errors="replace") as f:
                    text = f.read(16384)
            except OSError:
                continue
            sec = text.split("\n[", 1)[0]
            name = exe = None
            for line in sec.splitlines():
                if line.startswith("Name=") and name is None:
                    name = line[5:].strip()
                elif line.startswith("Exec=") and exe is None:
                    w = line[5:].split()
                    if w and w[0] == "env":
                        w = [x for x in w[1:] if "=" not in x]
                    exe = os.path.basename(w[0]) if w else None
            if name and exe:
                out[exe] = name
    return out


GiB = 1 << 30


def round_installed(mem_total, blocks=0):
    """Usable memory rounded up to what is installed (see Sampler.installed_memory)."""
    step = 2 * GiB if mem_total >= 8 * GiB else GiB // 2
    est = -(-mem_total // step) * step
    if blocks and blocks >= mem_total:
        est = min(est, blocks)
    return est


def dmi_module_bytes(text):
    """Sum of the 'Size:' lines of `dmidecode -t 17` (MB / GB / TB; empty slots skipped)."""
    units = {"KB": 1 << 10, "MB": 1 << 20, "GB": 1 << 30, "TB": 1 << 40}
    total = 0
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("Size:"):
            continue
        p = line[5:].split()
        if len(p) >= 2 and p[1] in units:
            try:
                total += int(p[0]) * units[p[1]]
            except ValueError:
                continue
    return total


class Sampler:
    def __init__(self, root=None, sys_root=None, ncpu=None):
        self.root = root or procfs.proc_root()
        self.sys = sys_root or procfs.sys_root()
        self.procs = {}
        self.t = None
        self.tick_no = 0
        self.cpu_prev = {}
        self.cpu_total = 0.0
        self.cpu_cores = []
        self.cpu_kernel = 0.0
        self.freq = []                    # per core % of its top clock
        self.freq_pct = 0.0
        self.ncpu = ncpu or os.cpu_count() or 1
        self.mem = {}
        self.vm_prev = None
        self.hard_faults = 0.0
        self.disk_prev = {}
        self.disks = {}                   # name -> dict(read_bps, write_bps, active, queue, resp_ms)
        self.net_prev = {}
        self.adapters = {}                # name -> dict(send_bps, recv_bps, speed_bps, util)
        self.hist = collections.defaultdict(lambda: collections.deque(maxlen=HISTORY))
        self.conns = []                   # TCP rows with pid, image, sent / received rates
        self.listen = []
        self.net_activity = []            # per (pid, remote address)
        self.file_activity = []           # per (pid, file)
        self.inodes = sockets.InodeMap(self.root)
        self.diag = sockets.Diag()
        self.tables_at = -1e9
        self.tables = []
        self.sock_prev = {}               # inode -> (t, sent, received)
        self.sock_hist = {}               # inode -> deque for 60 s averages
        self.fd_prev = {}                 # (pid, fd) -> (path, pos, flags)
        self.file_hist = {}
        self._fd_cursor = {}              # (pid, start) -> rolling offset into /proc/<pid>/fd
        self._desktop = None
        self.my_uid = os.getuid()
        self.costs = {}
        self.mem_installed = None
        self.my_pid = os.getpid()

    # ------------------------------------------------------------ helpers
    def p(self, *parts):
        return os.path.join(self.root, *[str(x) for x in parts])

    def desktop_names(self):
        if self._desktop is None:
            try:
                self._desktop = desktop_index()
            except Exception:
                self._desktop = {}
        return self._desktop

    def _first_look(self, pr, pid):
        cmd = procfs.parse_cmdline(procfs.read(self.p(pid, "cmdline"), 1 << 15))
        try:
            exe = os.readlink(self.p(pid, "exe"))
        except OSError:
            exe = ""
        pr.cmdline = cmd
        pr.exe = exe
        pr.uid = procfs.owner(self.p(pid))
        pr.user = procfs.user_name(pr.uid) if pr.uid is not None else ""
        pr.image = image_of(pr.comm, cmd, exe)
        pr.desc = description_of(pr.image, cmd, self.desktop_names())
        pr.unit = unit_of(procfs.read(self.p(pid, "cgroup")))

    # ------------------------------------------------------------ the tick
    def tick(self, want=("procs",), now=None):
        now = time.monotonic() if now is None else now
        dt = (now - self.t) if self.t is not None else 0.0
        want = set(want)
        c0 = time.process_time()
        self._cpu(dt, "freq" in want)
        self._mem(dt)
        self._disks(dt)
        self._adapters(dt)
        c1 = time.process_time()
        if "procs" in want or "io" in want or "net" in want or "files" in want:
            self._procs(now, dt, "io" in want or "files" in want)
        c2 = time.process_time()
        if "net" in want or "listen" in want:
            self._net(now, "listen" in want)
        c3 = time.process_time()
        if "files" in want:
            self._files(now)
        c4 = time.process_time()
        self.costs = {"system_ms": (c1 - c0) * 1000, "procs_ms": (c2 - c1) * 1000,
                      "net_ms": (c3 - c2) * 1000, "files_ms": (c4 - c3) * 1000}
        self.t = now
        self.tick_no += 1
        return self

    # ------------------------------------------------------------ system
    def _cpu(self, dt, freq):
        lines = procfs.parse_cpu_lines(procfs.read(self.p("stat")))
        cores = []
        for name, f in lines.items():
            busy, total = procfs.cpu_busy_total(f)
            kern = f[2] + (f[5] if len(f) > 5 else 0) + (f[6] if len(f) > 6 else 0)
            prev = self.cpu_prev.get(name)
            self.cpu_prev[name] = (busy, total, kern)
            pct = kpct = 0.0
            if prev and total > prev[1]:
                pct = 100.0 * (busy - prev[0]) / (total - prev[1])
                kpct = 100.0 * (kern - prev[2]) / (total - prev[1])
            if name == "cpu":
                self.cpu_total = max(0.0, min(100.0, pct))
                self.cpu_kernel = max(0.0, min(100.0, kpct))
            else:
                cores.append((int(name[3:]), max(0.0, min(100.0, pct))))
        cores.sort()
        self.cpu_cores = [c for _i, c in cores]
        self.ncpu = len(self.cpu_cores) or self.ncpu
        if freq:
            fr = []
            for i in range(len(self.cpu_cores)):
                base = os.path.join(self.sys, "devices/system/cpu/cpu%d/cpufreq" % i)
                cur = procfs.read(os.path.join(base, "scaling_cur_freq"))
                top = procfs.read(os.path.join(base, "cpuinfo_max_freq"))
                try:
                    fr.append(100.0 * int(cur) / int(top))
                except (TypeError, ValueError, ZeroDivisionError):
                    fr.append(None)
            vals = [x for x in fr if x is not None]
            self.freq = fr if vals else []
            self.freq_pct = sum(vals) / len(vals) if vals else 0.0
        self.hist["cpu"].append(self.cpu_total)
        self.hist["cpu_kernel"].append(self.cpu_kernel)
        for i, c in enumerate(self.cpu_cores):
            self.hist["core%d" % i].append(c)

    def block_memory(self):
        """Bytes covered by online memory blocks. An upper bound only: the blocks span the
        address range, which includes the hole below 4 GiB that the firmware remaps above
        (2 GiB blocks: 33 blocks = 66 GiB on a 64 GiB machine)."""
        d = os.path.join(self.sys, "devices/system/memory")
        try:
            bs = int(procfs.read(os.path.join(d, "block_size_bytes")) or b"0", 16)
            n = 0
            for name in os.listdir(d):
                if name.startswith("memory"):
                    st = procfs.read(os.path.join(d, name, "online"))
                    if st and st.strip() == b"1":
                        n += 1
            return bs * n if bs and n else 0
        except (OSError, ValueError):
            return 0

    def installed_memory(self, mem_total=None):
        """(bytes of RAM the hardware has, how it was found). Sources, best first:
        "modules": the memory module sizes of a `dmidecode -t 17` text named by
          $NFUA_RESMON_DMI (the firmware table itself is root-only; a root helper could hand it in);
        "estimate": the usable memory rounded up to the next 2 GiB (512 MiB below 8 GiB): what
          firmware and devices keep is less than that on ordinary machines; never above the
          memory blocks' total."""
        if self.mem_installed is None:
            src = os.environ.get("NFUA_RESMON_DMI")
            if src:
                size = dmi_module_bytes(procfs.read_text(src) or "")
                if size:
                    self.mem_installed = (size, "modules")
            if self.mem_installed is None and mem_total:
                self.mem_installed = (round_installed(mem_total, self.block_memory()), "estimate")
        return self.mem_installed or (None, None)

    def _mem(self, dt):
        m = procfs.parse_kv(procfs.read(self.p("meminfo")))
        vm = procfs.parse_kv(procfs.read(self.p("vmstat")), sep=b" ")
        total = m.get("MemTotal", 0)
        free = m.get("MemFree", 0)
        dirty = m.get("Dirty", 0) + m.get("Writeback", 0)
        cache = m.get("Cached", 0) + m.get("Buffers", 0) + m.get("SReclaimable", 0)
        standby = max(0, cache - dirty - m.get("Shmem", 0))
        in_use = max(0, total - free - standby - dirty)
        inst, inst_src = self.installed_memory(total)
        reserved = max(0, inst - total) if inst and inst >= total else 0
        self.mem = {"total": total, "installed": inst or total, "installed_source": inst_src,
                    "reserved": reserved, "in_use": in_use,
                    "modified": dirty, "standby": standby, "free": free,
                    "available": m.get("MemAvailable", free + standby),
                    "cached": standby + dirty, "commit": m.get("Committed_AS", 0),
                    "commit_limit": m.get("CommitLimit", 0), "swap_total": m.get("SwapTotal", 0),
                    "swap_free": m.get("SwapFree", 0)}
        mf = vm.get("pgmajfault")
        if mf is not None and self.vm_prev is not None and dt > 0:
            self.hard_faults = max(0.0, (mf - self.vm_prev) / dt)
        self.vm_prev = mf
        used_pct = 100.0 * (total - m.get("MemAvailable", free)) / total if total else 0.0
        self.mem["used_pct"] = used_pct
        self.hist["mem"].append(used_pct)
        lim = self.mem["commit_limit"]
        self.hist["commit"].append(100.0 * self.mem["commit"] / lim if lim else 0.0)
        self.hist["faults"].append(self.hard_faults)

    def disk_names(self):
        """Whole disks (no partitions, loop or ram devices)."""
        out = []
        try:
            names = os.listdir(os.path.join(self.sys, "block"))
        except OSError:
            return out
        for n in sorted(names):
            if n.startswith(("loop", "ram", "fd", "sr")):
                continue
            out.append(n)
        return out

    def _disks(self, dt):
        st = procfs.parse_diskstats(procfs.read_all(self.p("diskstats")))
        names = self.disk_names()
        res = {}
        tot_r = tot_w = 0.0
        busiest = 0.0
        for n in names:
            v = st.get(n)
            if v is None:
                continue
            prev = self.disk_prev.get(n)
            self.disk_prev[n] = v
            d = {"read_bps": 0.0, "write_bps": 0.0, "active": 0.0, "queue": 0.0, "resp_ms": 0.0,
                 "in_flight": v[4]}
            if prev and dt > 0:
                d["read_bps"] = max(0, v[1] - prev[1]) * SECTOR / dt
                d["write_bps"] = max(0, v[3] - prev[3]) * SECTOR / dt
                d["active"] = min(100.0, max(0, v[5] - prev[5]) / (dt * 10.0))
                d["queue"] = max(0, v[6] - prev[6]) / (dt * 1000.0)
                ios = (v[0] - prev[0]) + (v[2] - prev[2])
                d["resp_ms"] = (v[6] - prev[6]) / ios if ios > 0 else 0.0
            res[n] = d
            tot_r += d["read_bps"]
            tot_w += d["write_bps"]
            busiest = max(busiest, d["active"])
            self.hist["disk_queue:" + n].append(d["queue"])
            self.hist["disk_active:" + n].append(d["active"])
        self.disks = res
        self.disk_total = (tot_r, tot_w)
        self.disk_busiest = busiest
        self.hist["disk_bps"].append(tot_r + tot_w)
        self.hist["disk_active"].append(busiest)

    def _adapters(self, dt):
        st = procfs.parse_netdev(procfs.read_all(self.p("net/dev")))
        res = {}
        tr = ts = 0.0
        for n, (rx, tx) in sorted(st.items()):
            if n == "lo":
                continue
            prev = self.net_prev.get(n)
            self.net_prev[n] = (rx, tx)
            r = s = 0.0
            if prev and dt > 0:
                r = max(0, rx - prev[0]) / dt
                s = max(0, tx - prev[1]) / dt
            spd = procfs.read(os.path.join(self.sys, "class/net", n, "speed"))
            try:
                speed = int(spd) * 1000000 // 8 if spd and int(spd) > 0 else 0
            except ValueError:
                speed = 0
            util = 100.0 * (r + s) / speed if speed else 0.0
            res[n] = {"send_bps": s, "recv_bps": r, "speed_Bps": speed, "util": min(100.0, util)}
            tr += r
            ts += s
            self.hist["net_util:" + n].append(min(100.0, util))
            self.hist["net_bps:" + n].append(r + s)
        self.adapters = res
        self.net_total = (ts, tr)
        self.hist["net_bps"].append(tr + ts)

    # ------------------------------------------------------------ processes
    def _procs(self, now, dt, io):
        seen = set()
        tick = self.tick_no
        rd = procfs.read
        root = self.root + "/"
        for pid in procfs.pids(self.root):
            old = self.procs.get(pid)
            if (old is not None and old.idle >= 3 and old.ended is None and (pid + tick) & 1
                    and old.state not in ("Z", "X") and not (old.rd or old.wr or old.io_moved)
                    and not (io and old.io_ok and not old.io_hist)):
                seen.add(pid)                           # idle a while: read every other tick
                old.io_moved = False
                continue
            base = root + str(pid) + "/"
            b = rd(base + "stat")
            s = procfs.parse_stat(b)
            if s is None:
                continue
            if s["flags"] & 0x00200000:             # kernel thread: not a process to show
                continue
            seen.add(pid)
            pr = self.procs.get(pid)
            if pr is not None and pr.start != s["start"]:
                pr = None                               # the pid was used again
            new = pr is None
            if new:
                pr = Proc(pid, s["start"])
                pr.comm = s["comm"]
                self._first_look(pr, pid)
                self.procs[pid] = pr
            elif pr.comm != s["comm"]:                  # exec() changed the program
                pr.comm = s["comm"]
                self._first_look(pr, pid)
            pr.ended = None
            pr.state = s["state"]
            pr.ppid = s["ppid"]
            pr.threads = s["threads"]
            pr.nice = s["nice"]
            ticks = s["utime"] + s["stime"]
            dtp = (now - pr.t_read) if pr.t_read is not None else dt
            if not new and dtp > 0:
                pr.cpu = max(0.0, 100.0 * (ticks - pr.ticks) / procfs.CLK_TCK / dtp / self.ncpu)
                pr.faults = max(0.0, (s["majflt"] - pr.majflt) / dtp)
            pr.t_read = now
            pr.version += 1
            changed = new or ticks != pr.ticks
            pr.idle = 0 if changed else pr.idle + 1
            pr.ticks = ticks
            pr.majflt = s["majflt"]
            (avg,) = _avg_rate(pr.cpu_hist, now, (ticks / procfs.CLK_TCK,))
            pr.cpu_avg = min(100.0, 100.0 * avg / self.ncpu)
            # memory: statm for busy processes every tick, idle ones every 4th tick
            if changed or tick >= pr.statm_due:
                m = procfs.parse_statm(rd(base + "statm"))
                if m:
                    pr.commit, pr.ws, pr.share, pr.priv = m["commit"], m["ws"], m["share"], m["priv"]
                pr.statm_due = tick + 6
            if io and pr.io_ok is not False:
                d = procfs.parse_io(rd(base + "io"))
                if d is None:
                    pr.io_ok = False
                else:
                    pr.io_ok = True
                    r_, w_ = d.get("read_bytes", 0), d.get("write_bytes", 0) - d.get("cancelled_write_bytes", 0)
                    pr.io_moved = (r_, w_) != (pr.io_r, pr.io_w) and not new
                    pr.io_r, pr.io_w = r_, w_
            else:
                pr.io_moved = False
            if io and pr.io_ok:
                pr.rd, pr.wr = _avg_rate(pr.io_hist, now, (pr.io_r, pr.io_w))
            pr.seen = tick
        for pid, pr in list(self.procs.items()):
            if pid not in seen:
                if pr.ended is None:
                    pr.ended = now
                    pr.cpu = 0.0
                elif now - pr.ended > ENDED_KEEP:
                    del self.procs[pid]

    def live(self):
        return [p for p in self.procs.values() if p.ended is None]

    # ------------------------------------------------------------ network
    def _net(self, now, listen):
        if now - self.tables_at >= 5.0 or (listen and not any(r["proto"] == "UDP" for r in self.tables)):
            which = ("tcp", "tcp6", "udp", "udp6") if listen else ("tcp", "tcp6")
            self.tables = sockets.tables(self.root, which)
            self.tables_at = now
            procs = {p.pid: (p.start, p.ticks) for p in self.live()}
            self.inodes.update(procs)
        tcp = [r for r in self.tables if r["proto"] == "TCP"]
        est = [r for r in tcp if r["state"] == sockets.ESTABLISHED]
        info = self.diag.query(est)
        imap = self.inodes.inode_pid
        conns = []
        per_pid = collections.defaultdict(lambda: [0.0, 0.0])
        per_addr = collections.defaultdict(lambda: [0.0, 0.0])
        alive = set()
        for r in tcp:
            if r["state"] == sockets.LISTEN:
                continue
            pid = imap.get(r["inode"])
            pr = self.procs.get(pid)
            i = info.get(r["inode"])
            s = rv = 0.0
            loss = lat = None
            if i is not None:
                alive.add(r["inode"])
                h = self.sock_hist.setdefault(r["inode"], collections.deque())
                s, rv = _avg_rate(h, now, (i["sent"], i["received"]))
                lat = i["rtt_us"] / 1000.0
                loss = 100.0 * i["retrans"] / i["segs_out"] if i["segs_out"] else 0.0
            row = {"pid": pid, "image": pr.image if pr else ("Access denied" if r["inode"] else "System"),
                   "local": r["local"], "lport": r["lport"], "remote": r["remote"], "rport": r["rport"],
                   "state": sockets.TCP_STATES.get(r["state"], str(r["state"])), "inode": r["inode"],
                   "send_bps": s, "receive_bps": rv, "loss": loss, "latency_ms": lat,
                   "total_sent": i["sent"] if i else None, "total_received": i["received"] if i else None}
            conns.append(row)
            if pid is not None:
                per_pid[pid][0] += s
                per_pid[pid][1] += rv
                per_addr[(pid, r["remote"])][0] += s
                per_addr[(pid, r["remote"])][1] += rv
        for ino in list(self.sock_hist):
            if ino not in alive:
                del self.sock_hist[ino]
        self.conns = conns
        for pr in self.procs.values():
            v = tuple(per_pid.get(pr.pid, (0.0, 0.0)))
            if v != (pr.net_s, pr.net_r):
                pr.net_s, pr.net_r = v
                pr.version += 1
        acts = []
        for (pid, addr), (s, rv) in per_addr.items():
            if s + rv > 0:
                pr = self.procs.get(pid)
                acts.append({"pid": pid, "image": pr.image if pr else "", "address": addr,
                             "send_bps": s, "receive_bps": rv, "total_bps": s + rv})
        self.net_activity = acts
        if listen:
            out = []
            for r in self.tables:
                is_listen = (r["proto"] == "TCP" and r["state"] == sockets.LISTEN) or \
                            (r["proto"] == "UDP" and r["rport"] == 0)
                if not is_listen:
                    continue
                pid = imap.get(r["inode"])
                pr = self.procs.get(pid)
                out.append({"pid": pid, "image": pr.image if pr else ("Access denied" if r["inode"] else "System"),
                            "address": r["local"], "port": r["lport"], "protocol": r["proto"],
                            "family": "IPv6" if r["family"] == 10 else "IPv4", "inode": r["inode"]})
            self.listen = out

    def _active_fds(self, proc_last, names_set):
        """Up to FD_ACTIVE_CAP active FD strings still in names_set and their set."""
        active_rates = []
        for key, _val in proc_last:
            fd_s = str(key[2])
            if fd_s not in names_set:
                continue
            h = self.file_hist.get(key)
            if h and len(h) >= 2 and h[-1][0] > h[0][0] and h[-1][1] > h[0][1]:
                rate = (h[-1][1] - h[0][1]) / (h[-1][0] - h[0][0])
                active_rates.append((rate, fd_s))
        if len(active_rates) > FD_ACTIVE_CAP:
            active_rates.sort(reverse=True)
        active = []
        active_set = set()
        for _rate, fd_s in active_rates:
            if fd_s not in active_set:
                active.append(fd_s)
                active_set.add(fd_s)
                if len(active) >= FD_ACTIVE_CAP:
                    break
        return active, active_set

    # ------------------------------------------------------------ files (Disk tab)
    def _files(self, now):
        """Per-file activity of processes that moved disk bytes in the last minute, from the
        position of their open regular files (fdinfo 'pos'). Seen: sequential reads / writes
        through a file descriptor. Not seen: positioned I/O (pread / pwrite), mapped files,
        other users' processes (their fd folder is not readable without root)."""
        live = self.live()
        live_keys = {(p.pid, p.start) for p in live}
        cursors = getattr(self, "_fd_cursor", None)
        if cursors is None:
            cursors = self._fd_cursor = {}
        for pk in list(cursors):
            if pk not in live_keys:
                del cursors[pk]
        busy = [p for p in live if (p.rd + p.wr) > 0 and p.io_ok]
        seen = set()
        acts = []
        last = getattr(self, "_file_pos", {})
        by_proc = collections.defaultdict(list)
        for item in last.items():
            k = item[0]
            by_proc[(k[0], k[1])].append(item)
        now_pos = {}
        cloexec = getattr(os, "O_CLOEXEC", 0)
        for pr in busy:
            proc_key = (pr.pid, pr.start)
            proc_last = by_proc.get(proc_key, ())
            if not pr.io_moved:                     # nothing read or written: positions unchanged
                for key, (pos, acc) in proc_last:
                    now_pos[key] = (pos, acc)
                    seen.add(key)
                    self._file_row(acts, pr, key, pos, acc, now)
                continue
            fdd = self.p(pr.pid, "fd")
            fdi = self.p(pr.pid, "fdinfo")
            df = di = -1
            try:
                try:
                    df = os.open(fdd, os.O_RDONLY | os.O_DIRECTORY | cloexec)
                    di = os.open(fdi, os.O_RDONLY | os.O_DIRECTORY | cloexec)
                    names = os.listdir(df)
                except OSError:
                    continue
                n_total = len(names)
                if n_total <= FD_BATCH:
                    cursors.pop(proc_key, None)
                    batch = names
                    carry = ()
                else:
                    names_set = set(names)
                    active, active_set = self._active_fds(proc_last, names_set)
                    cur = cursors.get(proc_key, 0) % n_total
                    end = cur + FD_BATCH
                    if end <= n_total:
                        rolling = names[cur:end]
                    else:
                        rolling = names[cur:] + names[:end - n_total]
                    cursors[proc_key] = end % n_total
                    batch = active + [n for n in rolling if n not in active_set]
                    probed = set(batch)
                    carry = [(key, val) for key, val in proc_last
                             if (fd_s := str(key[2])) in names_set and fd_s not in probed]
                for key, (pos, acc) in carry:
                    now_pos[key] = (pos, acc)
                    seen.add(key)
                    self._file_row(acts, pr, key, pos, acc, now)
                for n in batch:
                    try:
                        path = os.readlink(n, dir_fd=df)
                    except OSError:
                        continue
                    if not path.startswith("/") or path.startswith(("/dev/", "/proc/", "/sys/")):
                        continue
                    try:
                        fd = os.open(n, os.O_RDONLY | cloexec, dir_fd=di)
                    except OSError:
                        continue
                    try:
                        info = os.read(fd, 128)
                    except OSError:
                        continue
                    finally:
                        try:
                            os.close(fd)
                        except OSError:
                            pass
                    if not info:
                        continue
                    kv = {}
                    for line in info.split(b"\n")[:3]:
                        k, _, v = line.partition(b":")
                        kv[k] = v.strip()
                    try:
                        pos = int(kv.get(b"pos", b"0"))
                        flags = int(kv.get(b"flags", b"0"), 8)
                    except ValueError:
                        continue
                    key = (pr.pid, pr.start, int(n), path)
                    seen.add(key)
                    now_pos[key] = (pos, flags & 3)
                    self._file_row(acts, pr, key, pos, flags & 3, now)
            finally:
                for d_fd in (df, di):
                    if d_fd >= 0:
                        try:
                            os.close(d_fd)
                        except OSError:
                            pass
        for k in list(self.file_hist):
            if k not in seen:
                del self.file_hist[k]
        self._file_pos = now_pos
        self.file_activity = acts

    def _file_row(self, acts, pr, key, pos, acc, now):
        h = self.file_hist.setdefault(key, collections.deque())
        if h and pos < h[-1][1]:                     # the file position went back (seek): start again
            h.clear()
        (rate,) = _avg_rate(h, now, (pos,))
        if rate <= 0:
            return
        r = rate if acc == 0 else 0.0
        w = rate if acc == 1 else 0.0
        if acc == 2:                                 # opened read-write: the direction is not known
            r = w = rate / 2
        acts.append({"pid": pr.pid, "image": pr.image, "file": key[3], "read_bps": r,
                     "write_bps": w, "total_bps": r + w})

    # ------------------------------------------------------------ storage
    def storage(self):
        """Mounted file systems of real block devices: disk, mount point, free / total."""
        out = []
        b = procfs.read_all(self.p("self/mounts")) or procfs.read_all(self.p("mounts")) or b""
        done = set()
        for line in b.decode("utf-8", "replace").splitlines():
            p = line.split()
            if len(p) < 3 or not p[0].startswith("/dev/"):
                continue
            mnt = p[1].replace("\\040", " ")
            dev = os.path.realpath(p[0])
            if dev in done:
                continue
            done.add(dev)
            try:
                st = os.statvfs(mnt)
            except OSError:
                continue
            disk = self.disk_of(os.path.basename(dev))
            out.append({"device": os.path.basename(dev), "disk": disk, "mount": mnt, "fs": p[2],
                        "total": st.f_blocks * st.f_frsize, "free": st.f_bavail * st.f_frsize})
        return out

    def disk_of(self, part):
        """The whole disk a partition belongs to (sda1 -> sda, nvme0n1p2 -> nvme0n1)."""
        link = os.path.join(self.sys, "class/block", part)
        try:
            real = os.path.realpath(link)
        except OSError:
            return part
        parent = os.path.basename(os.path.dirname(real))
        if os.path.exists(os.path.join(os.path.dirname(real), "partition")) or \
                os.path.exists(os.path.join(real, "partition")):
            return parent
        return part
