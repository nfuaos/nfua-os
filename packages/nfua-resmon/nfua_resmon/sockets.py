"""TCP / UDP sockets: the tables, which process holds which socket, and per-socket byte counts.

* `tables()` reads /proc/net/tcp, tcp6, udp, udp6 (about 5 ms for both TCP families on a big
  machine: the kernel walks its hash table, so callers ration it).
* `InodeMap` finds the process of a socket inode through /proc/<pid>/fd. A full scan costs
  ~14 ms for 400 processes, so only processes that used CPU since the last scan (opening a
  socket takes CPU) and new processes are scanned again; idle ones keep their cached set.
* `Diag.query(socks)` asks the kernel for tcp_info of exactly these sockets (sock_diag exact
  lookups, batched in one netlink send): bytes acked / received, rtt, retransmits. A full
  sock_diag dump walks the whole table (~19 ms measured) and is never used.
Only what a normal user may read: other users' /proc/<pid>/fd is "Access denied".
"""
import os
import socket
import struct

from . import procfs

TCP_STATES = {1: "Established", 2: "Syn sent", 3: "Syn received", 4: "Fin wait 1", 5: "Fin wait 2",
              6: "Time wait", 7: "Closed", 8: "Close wait", 9: "Last ack", 10: "Listening", 11: "Closing",
              12: "New syn received"}
LISTEN = 10
ESTABLISHED = 1


def _addr4(h):
    return socket.inet_ntop(socket.AF_INET, struct.pack("<I", int(h, 16)))


def _raw4(h):
    return struct.pack("<I", int(h, 16))


def _raw6(h):
    return b"".join(struct.pack("<I", int(h[i:i + 8], 16)) for i in range(0, 32, 8))


def _addr6(h):
    raw = _raw6(h)
    if raw[:12] == b"\0" * 10 + b"\xff\xff":
        return socket.inet_ntop(socket.AF_INET, raw[12:])
    return socket.inet_ntop(socket.AF_INET6, raw)


def parse_table(b, proto, v6):
    """Rows of one /proc/net table: dict(proto, family, local, lport, remote, rport, state, inode, uid, raw...)."""
    out = []
    if not b:
        return out
    conv = _addr6 if v6 else _addr4
    raw = _raw6 if v6 else _raw4
    for line in b.split(b"\n")[1:]:
        p = line.split()
        if len(p) < 10:
            continue
        try:
            la, lp = p[1].decode().split(":")
            ra, rp = p[2].decode().split(":")
            out.append({"proto": proto, "family": socket.AF_INET6 if v6 else socket.AF_INET,
                        "local": conv(la), "lport": int(lp, 16), "remote": conv(ra), "rport": int(rp, 16),
                        "state": int(p[3], 16), "uid": int(p[7]), "inode": int(p[9]),
                        "lraw": raw(la), "rraw": raw(ra)})
        except (ValueError, OSError):
            continue
    return out


def tables(root=None, which=("tcp", "tcp6", "udp", "udp6")):
    root = root or procfs.proc_root()
    rows = []
    for name in which:
        rows += parse_table(procfs.read_all(os.path.join(root, "net", name)), name.rstrip("6").upper(),
                            name.endswith("6"))
    return rows


class InodeMap:
    """socket inode -> pid, kept up to date cheaply (see the module text)."""

    def __init__(self, root=None):
        self.root = root or procfs.proc_root()
        self.per_pid = {}          # pid -> (start, cpu ticks at the scan, frozenset of inodes) or None (denied)
        self.inode_pid = {}

    def scan_pid(self, pid):
        fdd = os.path.join(self.root, str(pid), "fd")
        out = set()
        try:
            names = os.listdir(fdd)
        except OSError:
            return None
        for n in names:
            try:
                t = os.readlink(os.path.join(fdd, n))
            except OSError:
                continue
            if t.startswith("socket:["):
                out.add(int(t[8:-1]))
        return frozenset(out)

    def update(self, procs, force=False):
        """procs: {pid: (start, cpu_ticks)}. Returns the number of processes scanned."""
        n = 0
        for pid in list(self.per_pid):
            if pid not in procs or procs[pid][0] != self.per_pid[pid][0]:
                del self.per_pid[pid]
        for pid, (start, ticks) in procs.items():
            old = self.per_pid.get(pid)
            if old is not None and not force and old[1] == ticks:
                continue
            if old is not None and old[2] is None and not force:
                continue                     # access denied stays denied
            self.per_pid[pid] = (start, ticks, self.scan_pid(pid))
            n += 1
        m = {}
        for pid, (_s, _t, inodes) in self.per_pid.items():
            if inodes:
                for i in inodes:
                    m.setdefault(i, pid)
        self.inode_pid = m
        return n

    def denied(self, pid):
        v = self.per_pid.get(pid)
        return v is not None and v[2] is None


# ---------------------------------------------------------------- sock_diag exact lookups
NETLINK_SOCK_DIAG = 4
SOCK_DIAG_BY_FAMILY = 20
NLM_F_REQUEST = 1
NLMSG_ERROR = 2
NLMSG_DONE = 3
INET_DIAG_INFO = 2
NOCOOKIE = 0xFFFFFFFF


def _req(seq, row, ext=1 << (INET_DIAG_INFO - 1)):
    fam = row["family"]
    src = row["lraw"] + b"\0" * (16 - len(row["lraw"]))
    dst = row["rraw"] + b"\0" * (16 - len(row["rraw"]))
    body = struct.pack("=BBBBI", fam, socket.IPPROTO_TCP, ext, 0, 0xFFFFFFFF)
    body += struct.pack(">HH", row["lport"], row["rport"]) + src + dst
    body += struct.pack("=III", 0, NOCOOKIE, NOCOOKIE)
    return struct.pack("=IHHII", 16 + len(body), SOCK_DIAG_BY_FAMILY, NLM_F_REQUEST, seq, 0) + body


def parse_tcp_info(b):
    """The fields we show from struct tcp_info (stable kernel ABI offsets)."""
    if len(b) < 136:
        return None
    rtt = struct.unpack_from("=I", b, 68)[0]
    retrans = struct.unpack_from("=I", b, 100)[0]
    acked, received = struct.unpack_from("=QQ", b, 120)
    segs_out = struct.unpack_from("=I", b, 136)[0] if len(b) >= 140 else 0
    return {"sent": acked, "received": received, "rtt_us": rtt, "retrans": retrans, "segs_out": segs_out}


class Diag:
    def __init__(self):
        self.sock = None
        self.seq = 1
        self.failed = None

    def _open(self):
        if self.sock is None and self.failed is None:
            try:
                self.sock = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, NETLINK_SOCK_DIAG)
                self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
            except OSError as e:
                self.failed = str(e)
        return self.sock

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None

    def query(self, rows, batch=64):
        """{inode: info dict} for TCP rows (established ones are worth asking)."""
        s = self._open()
        out = {}
        if s is None or not rows:
            return out
        for i in range(0, len(rows), batch):
            part = rows[i:i + batch]
            want = {}
            msg = []
            for r in part:
                self.seq = (self.seq + 1) & 0x7FFFFFFF or 1
                want[self.seq] = r
                msg.append(_req(self.seq, r))
            try:
                s.send(b"".join(msg))
            except OSError:
                return out
            left = len(want)
            while left > 0:
                try:
                    data = s.recv(1 << 17)
                except OSError:
                    break
                off = 0
                while off + 16 <= len(data):
                    ln, typ, _fl, seq, _p = struct.unpack_from("=IHHII", data, off)
                    if ln < 16:
                        break
                    if seq in want:
                        left -= 1
                        if typ == SOCK_DIAG_BY_FAMILY:
                            body = off + 16
                            inode = struct.unpack_from("=I", data, body + 68)[0]
                            a = body + 72
                            while a + 4 <= off + ln:
                                alen, atyp = struct.unpack_from("=HH", data, a)
                                if alen < 4:
                                    break
                                if atyp == INET_DIAG_INFO:
                                    info = parse_tcp_info(data[a + 4:a + alen])
                                    if info:
                                        out[inode] = info
                                a += (alen + 3) & ~3
                        del want[seq]
                    off += (ln + 3) & ~3
        return out
