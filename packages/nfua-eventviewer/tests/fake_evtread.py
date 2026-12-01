#!/usr/bin/env python3
"""Stand-in evtread helper for tests: streams synthetic JSONL entries ($EVENTVIEWER_FAKE_JOURNAL)
using the exact binary wire format of evtread.c, without touching the real systemd journal."""
import json
import os
import signal
import struct
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import journal as J  # noqa: E402


def _parse_args(argv):
    opts = {"follow": False, "since": None, "until": None, "first": None, "block": 256,
            "excludes": [], "terms": [], "unique": None, "plan": False}
    cur_term = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--follow":
            opts["follow"] = True
        elif a == "--plan" and i + 1 < len(argv):
            i += 1
            opts["plan"] = True
        elif a in ("--flags", "--boot", "--start-cursor", "--stop-seqnum", "--file"):
            i += 1
        elif a == "--unique" and i + 1 < len(argv):
            i += 1
            opts["unique"] = argv[i]
        elif a == "--since" and i + 1 < len(argv):
            i += 1
            opts["since"] = int(argv[i])
        elif a == "--until" and i + 1 < len(argv):
            i += 1
            opts["until"] = int(argv[i])
        elif a == "--first" and i + 1 < len(argv):
            i += 1
            opts["first"] = int(argv[i])
        elif a == "--block" and i + 1 < len(argv):
            i += 1
            opts["block"] = max(1, int(argv[i]))
        elif a == "--exclude" and i + 1 < len(argv):
            i += 1
            k, _, v = argv[i].partition("=")
            opts["excludes"].append((k, v))
        elif a == "+":
            if cur_term:
                opts["terms"].append(cur_term)
                cur_term = {}
        elif "=" in a:
            k, _, v = a.partition("=")
            cur_term.setdefault(k, set()).add(v)
        i += 1
    if cur_term:
        opts["terms"].append(cur_term)
    return opts


def _entry_fields(ev):
    f = {
        "PRIORITY": str(ev.get("prio", 6)),
        "SYSLOG_IDENTIFIER": str(ev.get("source", "")),
        "MESSAGE": str(ev.get("message", "")),
        "_BOOT_ID": str(ev.get("boot_id", "test-boot-1")),
        "_UID": str(ev.get("uid", os.getuid())),
        "_PID": str(ev.get("pid", 1000)),
        "_COMM": str(ev.get("comm", ev.get("source", "test"))),
        "_EXE": str(ev.get("exe", "/usr/bin/test")),
    }
    for k, v in (ev.get("fields") or {}).items():
        f[k] = str(v)
    return f


def _matches(ev, opts):
    rt = int(ev.get("rt", 0))
    if opts["since"] is not None and rt < opts["since"]:
        return False
    if opts["until"] is not None and rt >= opts["until"]:
        return False
    f = _entry_fields(ev)
    for k, v in opts["excludes"]:
        if f.get(k) == v:
            return False
    if not opts["terms"]:
        return True
    for term in opts["terms"]:
        if all(f.get(k) in vals for k, vals in term.items()):
            return True
    return False


def _send_record(kind, count, payload=b""):
    hdr = struct.pack("<B3xII", ord(kind), count, len(payload))
    out = sys.stdout.buffer
    out.write(hdr)
    if payload:
        out.write(payload)


def _flush():
    sys.stdout.buffer.flush()


class Streamer:
    def __init__(self, opts):
        self.opts = opts
        self.sids = {}
        self.enc = J.PyBlockEncoder()

    def _sid(self, src):
        sid = self.sids.get(src)
        if sid is None:
            sid = len(self.sids)
            self.sids[src] = sid
            _send_record("S", 0, struct.pack("<I", sid) + src.encode("utf-8", "replace"))
        return sid

    def emit(self, rows, live):
        if not rows:
            return 0
        sent = 0
        bsize = self.opts["block"]
        for ev in rows:
            src = str(ev.get("source") or "test")
            msg = str(ev.get("message") or "")
            msg_b = msg.encode("utf-8", "replace")[:65536]
            prio = int(ev.get("prio", 6))
            uid = int(ev.get("uid", os.getuid()))
            cat = int(ev.get("cat", 1))
            mid = ev.get("message_id")
            eid = int(ev["eid"]) if "eid" in ev else J.event_id(
                src.encode("utf-8", "replace"), msg_b, mid.encode() if mid else None)
            fields = list(_entry_fields(ev).items())
            flags = int(ev.get("flags", 0))
            if b"\n" in msg_b:
                flags |= J.FLAG_MULTILINE
            if J.automation_session([(k, v.encode("utf-8", "replace")) for k, v in fields], live=True):
                flags |= J.FLAG_AUTOMATION
            self.enc.add(int(ev.get("rt", 0)), self._sid(src), uid, msg_b, eid, prio, cat, flags)
            sent += 1
            if self.enc.n >= bsize:
                cnt, payload, is_live = self.enc.take(live)
                _send_record("L" if is_live else "H", cnt, payload)
        if self.enc.n:
            cnt, payload, is_live = self.enc.take(live)
            _send_record("L" if is_live else "H", cnt, payload)
        _flush()
        return sent


def _read_from(path, offset):
    rows = []
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            data = f.read()
    except OSError:
        return rows, offset
    last_nl = data.rfind(b"\n")
    if last_nl < 0:
        return rows, offset
    chunk = data[:last_nl + 1]
    new_offset = offset + len(chunk)
    for line in chunk.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows, new_offset


def main():
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    opts = _parse_args(sys.argv[1:])
    if opts["plan"]:
        return 0
    path = os.environ.get("EVENTVIEWER_FAKE_JOURNAL", "")
    if opts["unique"]:
        if path:
            rows, _ = _read_from(path, 0)
            vals = sorted({str(_entry_fields(ev).get(opts["unique"], "")) for ev in rows if _entry_fields(ev).get(opts["unique"])})
            for v in vals:
                print(v)
        return 0
    rows, offset = _read_from(path, 0) if path else ([], 0)
    hist = [ev for ev in rows if _matches(ev, opts)]
    hist.sort(key=lambda e: int(e.get("rt", 0)), reverse=True)
    if opts["first"] is not None:
        hist = hist[:opts["first"]]
    st = Streamer(opts)
    total = st.emit(hist, live=False)
    _send_record("E", total)
    _flush()
    if not opts["follow"]:
        return 0
    while True:
        time.sleep(0.02)
        if not path:
            continue
        new_rows, offset = _read_from(path, offset)
        if new_rows:
            live = [ev for ev in new_rows if _matches(ev, opts)]
            if live:
                st.emit(live, live=True)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        os._exit(0)
