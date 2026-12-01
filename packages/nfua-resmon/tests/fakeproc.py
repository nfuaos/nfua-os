"""A stand-in /proc and /sys tree with known numbers, written twice (tick 1, tick 2) so the
sampler's arithmetic can be checked exactly. Only under the test's own folder."""
import os

PAGE = os.sysconf("SC_PAGE_SIZE")
TCK = os.sysconf("SC_CLK_TCK")


def w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def stat_line(pid, comm, state, ppid, majflt, utime, stime, threads, start, rss_pages, flags=0):
    f = [state, ppid, pid, pid, 0, -1, flags, 0, 0, majflt, 0, utime, stime, 0, 0, 20, 0, threads, 0, start,
         100000, rss_pages] + [0] * 30
    return "%d (%s) %s\n" % (pid, comm, " ".join(str(x) for x in f))


def proc(root, pid, comm, *, state="S", ppid=1, majflt=0, utime=0, stime=0, threads=1, start=1000,
         statm=(100, 50, 20, 1, 0, 30, 0), io=(0, 0), cmdline=None, cgroup="0::/user.slice/x.scope\n",
         flags=0):
    d = os.path.join(root, str(pid))
    w(os.path.join(d, "stat"), stat_line(pid, comm, state, ppid, majflt, utime, stime, threads, start,
                                         statm[1], flags))
    w(os.path.join(d, "statm"), " ".join(str(x) for x in statm) + "\n")
    if io is not None:
        w(os.path.join(d, "io"), "rchar: 0\nwchar: 0\nsyscr: 0\nsyscw: 0\nread_bytes: %d\nwrite_bytes: %d\n"
                                 "cancelled_write_bytes: 0\n" % io)
    elif os.path.exists(os.path.join(d, "io")):
        os.remove(os.path.join(d, "io"))
    w(os.path.join(d, "cmdline"), "\0".join(cmdline or [comm]) + "\0")
    w(os.path.join(d, "cgroup"), cgroup)
    os.makedirs(os.path.join(d, "fd"), exist_ok=True)


def system(root, sysr, *, cpu, cores, mem, majfault, disk, net):
    """cpu/cores: (user, nice, system, idle, iowait, irq, softirq, steal) tuples."""
    lines = ["cpu  " + " ".join(str(x) for x in cpu)]
    for i, c in enumerate(cores):
        lines.append("cpu%d " % i + " ".join(str(x) for x in c))
    w(os.path.join(root, "stat"), "\n".join(lines) + "\nintr 0\n")
    w(os.path.join(root, "meminfo"), "".join("%s: %d kB\n" % (k, v // 1024) for k, v in mem.items()))
    w(os.path.join(root, "vmstat"), "pgfault 10\npgmajfault %d\n" % majfault)
    # disk: (reads, rd_sectors, writes, wr_sectors, in_flight, io_ticks, weighted)
    w(os.path.join(root, "diskstats"), "".join(
        "   8  0 %s %d 0 %d 0 %d 0 %d 0 %d %d %d 0 0 0 0\n" % ((n,) + v) for n, v in disk.items()))
    w(os.path.join(root, "net", "dev"), "Inter-|   Receive\n face |bytes\n" + "".join(
        "%6s: %d 0 0 0 0 0 0 0 %d 0 0 0 0 0 0 0\n" % (n, rx, tx) for n, (rx, tx) in net.items()))
    for n in disk:
        os.makedirs(os.path.join(sysr, "block", n), exist_ok=True)
    w(os.path.join(sysr, "class", "net", "eth0", "speed"), "1000\n")
    mdir = os.path.join(sysr, "devices", "system", "memory")
    w(os.path.join(mdir, "block_size_bytes"), "8000000\n")         # 128 MiB
    for i in range(130):                                            # 16.25 GiB installed
        w(os.path.join(mdir, "memory%d" % i, "online"), "1\n")
