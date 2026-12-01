"""The data layer on a stand-in /proc tree with known numbers (no screen, no real process touched)."""
import os
import shutil
import socket
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_resmon import wire   # noqa: E402,F401
from nfua_common.testing.check import Checks   # noqa: E402

import fakeproc as fp   # noqa: E402
from nfua_resmon import details, firewall, procfs, sampler, sockets   # noqa: E402

t = Checks("sampler")
base = tempfile.mkdtemp(prefix="resmon-fake-", dir=os.environ.get("W") or None)
P = os.path.join(base, "proc")
S = os.path.join(base, "sys")
GiB = 1 << 30
MEM = {"MemTotal": 16 * GiB, "MemFree": 4 * GiB, "MemAvailable": 10 * GiB, "Buffers": 1 * GiB,
       "Cached": 5 * GiB, "SReclaimable": 1 * GiB, "Shmem": 512 << 20, "Dirty": 256 << 20,
       "Writeback": 0, "Committed_AS": 8 * GiB, "CommitLimit": 16 * GiB, "SwapTotal": 0, "SwapFree": 0}
TCK = fp.TCK


def tick1():
    fp.system(P, S, cpu=(100, 0, 100, 800, 0, 0, 0, 0), cores=[(50, 0, 50, 400, 0, 0, 0, 0)] * 2,
              mem=MEM, majfault=100, disk={"sda": (10, 100, 10, 100, 0, 0, 0)},
              net={"lo": (0, 0), "eth0": (1000, 2000)})
    fp.proc(P, 10, "busy", utime=0, majflt=5, start=500, io=(0, 0), cmdline=["/usr/bin/busy", "-x"],
            cgroup="0::/system.slice/demo.service\n")
    fp.proc(P, 11, "idle", start=600, io=None)
    fp.proc(P, 12, "kworker", start=1, flags=0x00200000)
    fp.proc(P, 13, "python3", start=700, cmdline=["python3", "/opt/tool/run.py", "--x"])


def tick2():
    # 2 s later: cpu line +1000 jiffies, 400 busy (40 %); core0 60 %, core1 2 %
    fp.system(P, S, cpu=(300, 0, 300, 1400, 0, 0, 0, 0),
              cores=[(200, 0, 200, 600, 0, 0, 0, 0), (55, 0, 55, 890, 0, 0, 0, 0)],
              mem=MEM, majfault=140, disk={"sda": (30, 2148, 10, 100, 1, 1000, 3000)},
              net={"lo": (999999, 999999), "eth0": (3000, 6000)})
    # busy used 2 * TCK ticks in 2 s on 2 cpus = 50 % of the machine
    fp.proc(P, 10, "busy", utime=TCK * 2, majflt=9, start=500, io=(4096 * 10, 2048),
            cmdline=["/usr/bin/busy", "-x"], cgroup="0::/system.slice/demo.service\n",
            statm=(1000, 300, 100, 1, 0, 400, 0), state="R", threads=3)
    fp.proc(P, 13, "python3", start=700, cmdline=["python3", "/opt/tool/run.py", "--x"], state="T")
    shutil.rmtree(os.path.join(P, "11"))                                   # pid 11 ended


tick1()
s = sampler.Sampler(root=P, sys_root=S, ncpu=2)
s.tick(("procs", "io", "freq"), now=100.0)
t.eq(sorted(s.procs), [10, 11, 13], "kernel threads are left out, other processes listed")
tick2()
s.tick(("procs", "io", "freq"), now=102.0)
t.eq(round(s.cpu_total, 3), 40.0, "CPU usage from /proc/stat deltas")
t.eq(round(s.cpu_kernel, 3), 20.0, "kernel time share")
t.eq([round(c, 3) for c in s.cpu_cores], [60.0, 2.0], "per-core usage")
p = s.procs[10]
t.eq(round(p.cpu, 3), 50.0, "process CPU = ticks / clock / seconds / cores")
t.eq(round(p.cpu_avg, 3), 50.0, "average CPU over the kept history")
t.eq(round(p.faults, 3), 2.0, "hard faults per second")
t.eq((p.ws, p.share, p.priv, p.commit), (300 * fp.PAGE, 100 * fp.PAGE, 200 * fp.PAGE, 400 * fp.PAGE),
     "working set, shareable, private, commit from statm")
t.eq((round(p.rd), round(p.wr)), (20480, 1024), "disk read / write bytes per second from /proc/<pid>/io")
t.eq((p.threads, p.status, p.image, p.unit), (3, "Running", "busy", "demo.service"),
     "threads, status, image, service from the cgroup")
t.eq(s.procs[13].status, "Suspended", "a stopped process shows as Suspended")
t.eq(s.procs[13].desc, "tool/run.py", "an interpreter's description names its script")
t.eq(s.procs[11].status, "Terminated", "an ended process stays a moment as Terminated")
t.ok(s.procs[11].io_ok is False, "a process whose io file cannot be read is marked (Access denied)")
t.eq(round(s.hard_faults, 3), 20.0, "system hard faults per second (pgmajfault)")
s.tick(("procs",), now=106.0)
t.ok(11 not in s.procs, "and is dropped after a few seconds")
m = s.mem
t.eq(m["modified"], 256 << 20, "modified = dirty + writeback")
t.eq(m["standby"], 7 * GiB - (256 << 20) - (512 << 20), "standby = cache - modified - shared memory")
t.eq(m["free"], 4 * GiB, "free")
t.eq(m["in_use"] + m["modified"] + m["standby"] + m["free"], m["total"], "the bar's parts add up to the total")
t.eq((m["installed"], m["installed_source"], m["reserved"]), (16 * GiB, "estimate", 0),
     "installed: usable memory rounded up, never above the blocks (16 GiB usable, 16.25 GiB of blocks)")
# the real case: 64 GiB in two modules, 62.7 GiB usable, 33 blocks of 2 GiB (the remapped hole)
usable = 64220 * (1 << 20)
t.eq(sampler.round_installed(usable, 33 * 2 * GiB), 64 * GiB, "62.7 GiB usable, 66 GiB of blocks -> 64 GiB installed")
t.eq(sampler.round_installed(int(15.5 * GiB), 0), 16 * GiB, "15.5 GiB usable -> 16 GiB")
t.eq(sampler.round_installed(int(5.8 * GiB), 0), 6 * GiB, "5.8 GiB usable -> 6 GiB")
t.eq(sampler.round_installed(int(3.7 * GiB), 0), 4 * GiB, "3.7 GiB usable -> 4 GiB (512 MiB steps)")
t.eq(sampler.round_installed(int(15.5 * GiB), int(15.75 * GiB)), int(15.75 * GiB), "never above the memory blocks")
DMI = ("Memory Device\n\tSize: No Module Installed\nMemory Device\n\tSize: 32 GB\n"
       "Memory Device\n\tSize: No Module Installed\nMemory Device\n\tSize: 32 GB\n"
       "Memory Device\n\tSize: 512 MB\n")
t.eq(sampler.dmi_module_bytes(DMI), 64 * GiB + 512 * (1 << 20), "module sizes from a dmidecode -t 17 text")
dmi_file = os.path.join(base, "dmi.txt")
with open(dmi_file, "w") as f:
    f.write(DMI.replace("\tSize: 512 MB\n", ""))
os.environ["NFUA_RESMON_DMI"] = dmi_file
s3 = sampler.Sampler(root=P, sys_root=S, ncpu=2)
s3.tick((), now=0.0)
del os.environ["NFUA_RESMON_DMI"]
t.eq((s3.mem["installed"], s3.mem["installed_source"]), (64 * GiB, "modules"), "installed from the module table when given")
t.eq(s3.mem["reserved"], 48 * GiB, "reserved = installed - usable (stand-in tree: 16 GiB usable)")
d = s.disks["sda"]
s2 = sampler.Sampler(root=P, sys_root=S, ncpu=2)
tick1()
s2.tick((), now=0.0)
tick2()
s2.tick((), now=2.0)
d = s2.disks["sda"]
t.eq((round(d["read_bps"]), round(d["write_bps"])), (2048 * 512 // 2, 0), "disk read / write rate")
t.eq((round(d["active"], 3), round(d["queue"], 3), round(d["resp_ms"], 3)), (50.0, 1.5, 150.0),
     "active time %, queue length, response time")
a = s2.adapters
t.ok("lo" not in a, "the loopback adapter is not listed")
t.eq((a["eth0"]["recv_bps"], a["eth0"]["send_bps"]), (1000.0, 2000.0), "adapter receive / send rate")
t.eq(round(a["eth0"]["util"], 6), round(100 * 3000 / 125000000, 6), "adapter use against its link speed")

# ---------------------------------------------------------------- helpers
t.eq(sampler.unit_of(b"0::/user.slice/user-1000.slice/user@1000.service/app.slice/foo.service\n"),
     "foo.service", "user service from the cgroup path")
t.eq(sampler.unit_of(b"0::/user.slice/user-1000.slice/session-2.scope\n"), None, "a session scope is no service")
t.eq(sampler.image_of("bash", ["/bin/bash"], "/usr/bin/bash"), "bash", "image from the program file")
t.eq(sampler.image_of("x", ["/opt/a/b"], ""), "b", "image from argv[0] when exe is not readable")
t.eq(sampler.image_of("kthreadd", [], ""), "kthreadd", "image from comm as the last way")
t.eq(details.module_version("/usr/lib/libssl.so.3.0.13"), "3.0.13", "module version from the file name")
t.eq(details.module_version("/usr/lib/libQt6Core.so.6"), "6", "short version")
t.eq(details.module_version("/usr/lib/libfoo-2.4.so"), "2.4", "version inside the name")
t.eq(details.handle_kind("socket:[123]"), "Socket", "handle kinds: socket")
t.eq(details.handle_kind("pipe:[9]"), "Pipe", "handle kinds: pipe")
t.eq(details.handle_kind("/dev/null"), "Device", "handle kinds: device")
t.eq(procfs.parse_stat(b"5 (a (b) c) S 1 5 5 0 -1 0 0 0 0 0 1 2 0 0 20 0 1 0 77 0 0" + b" 0" * 30)["comm"],
     "a (b) c", "a comm with spaces and parentheses")

rows = sockets.parse_table(
    b"  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
    b"   0: 0100007F:1F90 00000000:0000 0A 00000000:00000000 00:00000000 00000000  1000        0 4242 1\n"
    b"   1: 0200000A:D431 0100000A:01BB 01 00000000:00000000 00:00000000 00000000  1000        0 4343 1\n",
    "TCP", False)
t.eq([(r["local"], r["lport"], r["remote"], r["rport"], r["state"], r["inode"]) for r in rows],
     [("127.0.0.1", 8080, "0.0.0.0", 0, 10, 4242), ("10.0.0.2", 54321, "10.0.0.1", 443, 1, 4343)],
     "IPv4 table: addresses, ports, state, inode")
rows6 = sockets.parse_table(
    b"header\n   0: 0000000000000000FFFF00000100007F:0016 00000000000000000000000000000000:0000 0A "
    b"00000000:00000000 00:00000000 00000000     0        0 77 1\n", "TCP", True)
t.eq((rows6[0]["local"], rows6[0]["lport"]), ("127.0.0.1", 22), "IPv4-mapped IPv6 address shown as IPv4")
t.eq(sockets._req(1, rows[1])[:4], (16 + 56).to_bytes(4, "little"), "sock_diag request length")
t.eq(sockets.parse_tcp_info(b"\0" * 68 + (1500).to_bytes(4, "little") + b"\0" * 28 + (3).to_bytes(4, "little")
                            + b"\0" * 16 + (7000).to_bytes(8, "little") + (9000).to_bytes(8, "little")
                            + (30).to_bytes(4, "little")),
     {"sent": 7000, "received": 9000, "rtt_us": 1500, "retrans": 3, "segs_out": 30}, "tcp_info fields")

FW = {"enabled": True, "defaults": {"incoming": "drop"},
      "inbound": [{"enabled": "Yes", "action": "Allow", "protocol": "TCP", "local_port": "8080"},
                  {"enabled": "Yes", "action": "Allow", "protocol": "TCP + UDP", "local_port": "6000-6010"},
                  {"enabled": "No", "action": "Allow", "protocol": "Any", "local_port": "Any"},
                  {"enabled": "Yes", "action": "Block", "protocol": "UDP", "local_port": "53"}]}
t.eq(firewall.status_of(FW, 8080, "TCP"), "Allowed, not restricted", "firewall: an allow rule")
t.eq(firewall.status_of(FW, 6005, "UDP"), "Allowed, not restricted", "firewall: a port range, both protocols")
t.eq(firewall.status_of(FW, 22, "TCP"), "Not allowed", "firewall: no rule, incoming dropped")
t.eq(firewall.status_of(FW, 53, "UDP"), "Blocked", "firewall: a block rule")
t.eq(firewall.status_of(dict(FW, enabled=False), 22, "TCP"), "Firewall off", "firewall turned off")
t.eq(firewall.status_of({"error": "x"}, 22, "TCP"), "Unknown", "firewall not readable")
os.environ["NFUA_RESMON_FIREWALL"] = os.path.join(base, "no-such-command")
t.ok("error" in firewall.read(), "a missing firewall program is an error, not a crash")

# the firewall command through nfua_common.apps: old-only and new-only installs
def _fw_bin(*names):
    d = tempfile.mkdtemp(prefix="fwbin-", dir=base)
    for n in names:
        f = os.path.join(d, n)
        with open(f, "w") as fh:
            fh.write("#!/bin/sh\n")
        os.chmod(f, 0o755)
    return {"PATH": d, "HOME": os.path.join(base, "fw-home")}


from nfua_common import apps as napps   # noqa: E402
fw_names = napps.names("nfua-firewall", "command")
if len(fw_names) > 1:
    old_fw = fw_names[1]
    e = _fw_bin(old_fw)
    t.eq(firewall.command(e), os.path.join(e["PATH"], old_fw), "firewall command: old name only installed")
    e = _fw_bin("nfua-firewall", old_fw)
    t.eq(firewall.command(e), os.path.join(e["PATH"], "nfua-firewall"), "firewall command: the new name wins")
e = _fw_bin("nfua-firewall")
t.eq(firewall.command(e), os.path.join(e["PATH"], "nfua-firewall"), "firewall command: new name only installed")
t.eq(firewall.command(_fw_bin()), None, "firewall command: neither installed")
t.eq(firewall.command(dict(_fw_bin(fw_names[-1]), NFUA_RESMON_FIREWALL="/x/stand-in")), "/x/stand-in",
     "firewall command: the test seam wins")

# children order (end tree): deepest first
class _P:
    def __init__(self, pid, ppid):
        self.pid, self.ppid = pid, ppid
tree = {p: _P(p, pp) for p, pp in ((100, 1), (101, 100), (102, 101), (103, 100), (200, 1))}
ch = details.children(tree, 100)
t.eq(sorted(ch), [101, 102, 103], "end tree: every descendant")
t.ok(ch.index(102) < ch.index(101), "end tree: children before their parents")
t.eq(socket.AF_INET6, 10, "family number used for IPv6")

# high-FD rolling window in _files(): caps per-tick syscalls, discovers all FDs, pins active FDs
P2 = os.path.join(base, "proc_highfd")
S2 = os.path.join(base, "sys_highfd")
fp.system(P2, S2, cpu=(100, 0, 100, 800, 0, 0, 0, 0), cores=[(50, 0, 50, 400, 0, 0, 0, 0)] * 2,
          mem=MEM, majfault=0, disk={"sda": (0, 0, 0, 0, 0, 0, 0)}, net={"lo": (0, 0), "eth0": (0, 0)})
N_FDS = 600
fp.proc(P2, 20, "highfd", start=900, io=(0, 0))
fd_dir = os.path.join(P2, "20", "fd")
fdi_dir = os.path.join(P2, "20", "fdinfo")
os.makedirs(fdi_dir, exist_ok=True)
target_dir = os.path.join(base, "fd_targets")
os.makedirs(target_dir, exist_ok=True)
for i in range(N_FDS):
    os.symlink(os.path.join(target_dir, "f%d.dat" % i), os.path.join(fd_dir, str(i)))
    fp.w(os.path.join(fdi_dir, str(i)), "pos:\t0\nflags:\t0100000\n")

dir_order = os.listdir(fd_dir)
active_a, active_b = dir_order[5], dir_order[400]
active_paths = {os.path.join(target_dir, "f%s.dat" % active_a),
                os.path.join(target_dir, "f%s.dat" % active_b)}
idle_fd = dir_order[10]
idle_key = (20, 900, int(idle_fd), os.path.join(target_dir, "f%s.dat" % idle_fd))

s_fd = sampler.Sampler(root=P2, sys_root=S2, ncpu=2)
s_fd.tick(("procs", "io", "files"), now=100.0)

real_open = os.open
real_readlink = os.readlink
discovered = set()
max_readlinks = 0
max_opens = 0
active_always_probed = True
active_always_reported = True
idle_hist_fresh = True

for k in range(1, 9):
    fp.proc(P2, 20, "highfd", start=900, io=(k * 4096, 0))
    for afd in (active_a, active_b):
        fp.w(os.path.join(fdi_dir, afd), "pos:\t%d\nflags:\t0100000\n" % (k * 4096))
    probed = []
    dir_opens = [0]

    def _cnt_readlink(path, *args, **kwargs):
        if kwargs.get("dir_fd") is not None:
            probed.append(path)
        return real_readlink(path, *args, **kwargs)

    def _cnt_open(path, *args, **kwargs):
        if kwargs.get("dir_fd") is not None:
            dir_opens[0] += 1
        return real_open(path, *args, **kwargs)

    os.readlink = _cnt_readlink
    os.open = _cnt_open
    try:
        s_fd.tick(("procs", "io", "files"), now=100.0 + k)
    finally:
        os.readlink = real_readlink
        os.open = real_open

    max_readlinks = max(max_readlinks, len(probed))
    max_opens = max(max_opens, dir_opens[0])
    discovered.update(probed)
    if k == 3:
        t.eq(len(discovered), N_FDS, "high-FD rolling scan discovers all 600 FDs across 3 ticks")
        t.eq(sum(1 for key in s_fd._file_pos if key[0] == 20), N_FDS,
             "high-FD rolling scan keeps all 600 tracked positions across rotation")
        t.eq(sum(1 for key in s_fd.file_hist if key[0] == 20), N_FDS,
             "high-FD rolling scan keeps all 600 file_hist entries across rotation")
    if idle_key in s_fd.file_hist:
        if s_fd.file_hist[idle_key][-1][0] != 100.0 + k:
            idle_hist_fresh = False
    if k >= 6:
        if active_a not in probed or active_b not in probed:
            active_always_probed = False
        seen_files = {r["file"] for r in s_fd.file_activity if r["pid"] == 20 and r["read_bps"] > 0}
        if not active_paths.issubset(seen_files):
            active_always_reported = False

t.ok(max_readlinks <= sampler.FD_BATCH + 2,
     "high-FD per-tick readlink() calls capped (%d <= %d)" % (max_readlinks, sampler.FD_BATCH + 2))
t.ok(max_opens <= sampler.FD_BATCH + 2,
     "high-FD per-tick dir_fd open() calls capped (%d <= %d)" % (max_opens, sampler.FD_BATCH + 2))
t.ok(idle_hist_fresh, "carried-forward idle FDs keep file_hist timestamp fresh every tick")
t.ok(active_always_probed, "active FDs (>0 rate) are probed every tick regardless of rolling cursor")
t.ok(active_always_reported, "active FDs appear in file_activity with read_bps > 0 every tick")

shutil.rmtree(os.path.join(P2, "20"))
s_fd.tick(("procs", "io", "files"), now=120.0)
s_fd.tick(("procs", "io", "files"), now=125.0)
t.ok((20, 900) not in s_fd._fd_cursor, "_fd_cursor is pruned when process exits")
t.eq(sum(1 for key in s_fd.file_hist if key[0] == 20), 0, "file_hist pruned when process exits")

# <= 256 FDs: scans every FD every tick and stores no cursor
fp.proc(P2, 21, "smallfd", start=901, io=(0, 0))
fd21 = os.path.join(P2, "21", "fd")
fdi21 = os.path.join(P2, "21", "fdinfo")
os.makedirs(fdi21, exist_ok=True)
for i in range(16):
    os.symlink(os.path.join(target_dir, "s%d.dat" % i), os.path.join(fd21, str(i)))
    fp.w(os.path.join(fdi21, str(i)), "pos:\t0\nflags:\t0100000\n")
s_fd.tick(("procs", "io", "files"), now=130.0)
fp.proc(P2, 21, "smallfd", start=901, io=(4096, 0))
small_probed = []
small_opens = [0]
os.readlink = lambda path, *a, **kw: (small_probed.append(path) if kw.get("dir_fd") is not None else None,
                                      real_readlink(path, *a, **kw))[1]
os.open = lambda path, *a, **kw: (small_opens.__setitem__(0, small_opens[0] + 1)
                                  if kw.get("dir_fd") is not None else None,
                                  real_open(path, *a, **kw))[1]
try:
    s_fd.tick(("procs", "io", "files"), now=131.0)
finally:
    os.readlink = real_readlink
    os.open = real_open
t.eq(len(small_probed), 16, "<= 256 FDs scans all FDs every tick")
t.eq(small_opens[0], 16, "<= 256 FDs opens all fdinfo entries every tick")
t.ok((21, 901) not in s_fd._fd_cursor, "<= 256 FDs leaves no rolling cursor")

sys.exit(t.finish())
