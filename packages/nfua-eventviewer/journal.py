"""Journal side of the Event Viewer: log definitions, the columnar event store, loading
(C helper `evtread`, python-systemd as fallback), filtering, sorting, details and export.

No Qt in here, so it can be tested and benchmarked on its own.
"""

import bisect
import csv
import glob
import gzip
import io
import json
import os
import pwd
import queue
import re
import shutil
import signal
import struct
import subprocess
import threading
import time

import libpath  # noqa: E402,F401  (the common library)
from nfua_common import automation, fmt  # noqa: E402  (agent markers; Region numbers/dates)
from array import array
from itertools import compress, repeat

HERE = os.path.dirname(os.path.abspath(__file__))


def _allow_test_env():
    """Allow test-only env overrides only when non-root and not setuid/setgid."""
    return os.getuid() == os.geteuid() and os.getgid() == os.getegid() and os.geteuid() != 0


def _test_env_path(name):
    """Return a clean absolute path from test-only env var NAME, or None."""
    if not _allow_test_env():
        return None
    val = os.environ.get(name, "").strip()
    if not val or "\0" in val or not os.path.isabs(val) or ".." in val.split(os.sep):
        return None
    return val


HELPER = _test_env_path("EVENTVIEWER_EVTREAD") or os.path.join(HERE, "evtread")

# sd_journal_open flags
LOCAL_ONLY, RUNTIME_ONLY, SYSTEM, CURRENT_USER = 1, 2, 4, 8

# ---------------------------------------------------------------- levels and categories
CRITICAL, ERROR, WARNING, INFORMATION = 1, 2, 3, 4
LEVEL_NAMES = {CRITICAL: "Critical", ERROR: "Error", WARNING: "Warning", INFORMATION: "Information"}
# journal PRIORITY 0..7 -> level
PRIO_LEVEL = [CRITICAL, CRITICAL, CRITICAL, ERROR, WARNING, INFORMATION, INFORMATION, INFORMATION]
PRIO_NAMES = ["emerg", "alert", "crit", "err", "warning", "notice", "info", "debug"]

# index = category byte from evtread (0..23 syslog facility, then by transport)
CATEGORIES = ["Kernel", "User", "Mail", "Daemon", "Security", "Syslog", "Printing", "News", "UUCP", "Cron",
              "Security", "FTP", "NTP", "Audit", "Alert", "Clock",
              "Local0", "Local1", "Local2", "Local3", "Local4", "Local5", "Local6", "Local7",
              "None", "Kernel", "Audit", "Console", "Journal",
              # Setup log (apt / dpkg)
              "Install", "Upgrade", "Remove", "Purge", "Downgrade", "Reinstall", "Configure",
              # System Crashes (coredump)
              "Coredump"]
CAT_NONE, CAT_KERNEL, CAT_AUDIT, CAT_CONSOLE, CAT_JOURNAL = 24, 25, 26, 27, 28
CAT_INSTALL = 29
CAT_COREDUMP = 36
SETUP_CATS = {"Install": 29, "Upgrade": 30, "Remove": 31, "Purge": 32, "Downgrade": 33, "Reinstall": 34,
              "Configure": 35}

FLAG_MULTILINE, FLAG_TRUNCATED, FLAG_AUTOMATION = 1, 2, 4


def automation_scope_tokens():
    """Lowercased scope tokens derived from nfua_common.automation prefixes (no hardcoded names)."""
    return tuple(p.rstrip("_").lower() for p in automation.prefixes() if len(p.rstrip("_")) >= 5)


def _helper_env():
    """Environment for evtread subprocesses with automation-session markers."""
    env = dict(os.environ)
    env["NFUA_AUTOMATION_PREFIXES"] = ",".join(automation.prefixes())
    env["NFUA_AUTOMATION_SCOPES"] = ",".join(automation_scope_tokens())
    return env


def _has_agent_scope(text, tokens):
    if not text or not tokens:
        return False
    low = text.lower()
    return "app-" in low and ".scope" in low and any(tok in low for tok in tokens)


def _is_agent_own_exe(exe, tokens):
    if not exe or not tokens:
        return False
    low = exe.lower()
    base = os.path.basename(low)
    return any(base == tok or base == f"{tok}-desktop" or f"/{tok}-desktop/" in low or f"/{tok}-code/" in low
               for tok in tokens)


def automation_session(fields, live=False):
    """True for events of processes that automation sessions run (tests, hidden-screen apps):
    the process sits in an automation cgroup scope, or a core dump's environment has active
    automation markers (`nfua_common.automation`).  The agent's own programs never count.
    Same rule as evtread.c from_automation_session() (FLAG_AUTOMATION); fields = [(name, bytes|str)]."""
    f = {}
    for k, v in fields or []:
        f.setdefault(k, v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v))
    tokens = automation_scope_tokens()
    exe = f.get("COREDUMP_EXE") or f.get("_EXE") or ""
    if _is_agent_own_exe(exe, tokens):
        return False
    if any(_has_agent_scope(f.get(k, ""), tokens) for k in
           ("_SYSTEMD_USER_UNIT", "_SYSTEMD_CGROUP", "COREDUMP_USER_UNIT", "COREDUMP_CGROUP")):
        return True
    for line in f.get("COREDUMP_ENVIRON", "").splitlines():
        k, sep, v = line.partition("=")
        if sep and automation.is_marker(k) and v not in ("", "0"):
            return True
    pid = f.get("_PID", "")
    # /proc only means something for an event that just happened: for older entries the PID
    # belongs to some other process by now
    if live and pid.isdigit() and len(pid) < 12 and not any(k in f for k in
                                                   ("_SYSTEMD_CGROUP", "COREDUMP_CGROUP", "COREDUMP_USER_UNIT")):
        try:                          # journald missed a short-lived sender's cgroup: ask /proc while it lives
            with open(f"/proc/{pid}/cgroup", encoding="utf-8", errors="replace") as fh:
                cg = fh.read()
                return _has_agent_scope(cg, tokens)
        except OSError:
            pass
    return False
NO_UID = 0xFFFFFFFF


# ---------------------------------------------------------------- event IDs (same as evtread.c)
def _fnv(data, h=2166136261):
    for c in data:
        h = ((h ^ c) * 16777619) & 0xFFFFFFFF
    return h


def _fold16(h):
    v = ((h >> 16) ^ (h & 0xFFFF)) & 0xFFFF
    return v or 1


_WORD = re.compile(rb"[0-9A-Za-z_]+")
_DIGIT = re.compile(rb"[0-9]")


def template_hash(msg, h):
    msg = msg[:256]
    pos = 0
    for m in _WORD.finditer(msg):
        h = _fnv(msg[pos:m.start()], h)
        w = m.group()
        h = _fnv(b"#", h) if _DIGIT.search(w) else _fnv(w, h)
        pos = m.end()
    return _fnv(msg[pos:], h)


def event_id(source_bytes, message_bytes, message_id=None):
    if message_id:
        return _fold16(_fnv(message_id))
    return _fold16(template_hash(message_bytes, (_fnv(source_bytes) * 16777619) & 0xFFFFFFFF))


def template_text(message):
    """The message with its variable words as '#' (what the event ID is made from)."""
    return re.sub(r"\w*\d\w*", "#", message[:256], flags=re.ASCII)


# ---------------------------------------------------------------- log definitions
_SECURITY_TERMS = [
    ("SYSLOG_FACILITY", ["4", "10"]),
    ("_TRANSPORT", ["audit"]),
    ("_COMM", ["sudo", "su", "sshd", "sshd-session", "polkitd", "pkexec", "login", "lightdm", "passwd",
               "chpasswd", "chsh", "useradd", "userdel", "usermod", "groupadd", "unix_chkpwd", "systemd-logind"]),
    ("_SYSTEMD_UNIT", ["systemd-logind.service", "polkit.service", "ssh.service", "sshd.service",
                       "ssh.socket"]),
]


def _terms(terms):
    out = []
    for field, values in terms:
        if out:
            out.append("+")
        out += [f"{field}={v}" for v in values]
    return out


SECURITY_MATCHES = _terms(_SECURITY_TERMS)
SECURITY_EXCLUDES = [f"{f}={v}" for f, vs in _SECURITY_TERMS for v in vs]


class LogSpec:
    """One log in the tree.  kind: 'journal' (read by evtread), 'setup' (apt/dpkg files)."""

    def __init__(self, key, name, kind="journal", flags=0, matches=(), excludes=(), files=(), path=""):
        self.key, self.name, self.kind = key, name, kind
        self.flags, self.matches, self.excludes, self.files = flags, list(matches), list(excludes), list(files)
        self.path = path          # shown as "Full Name" in Properties

    def helper_args(self, boot=None):
        a = []
        if self.files:
            for f in self.files:
                a += ["--file", f]
        else:
            a += ["--flags", str(self.flags)]
        if boot:
            a += ["--boot", boot]
        for e in self.excludes:
            a += ["--exclude", e]
        return a + self.matches

    def to_dict(self):
        return {k: getattr(self, k) for k in ("key", "name", "kind", "flags", "matches", "excludes", "files", "path")}

    @classmethod
    def from_dict(cls, d):
        return cls(d["key"], d["name"], d.get("kind", "journal"), d.get("flags", 0), d.get("matches", ()),
                   d.get("excludes", ()), d.get("files", ()), d.get("path", ""))

    def __repr__(self):
        return f"LogSpec({self.key!r})"


def standard_logs():
    return {
        "application": LogSpec("application", "Application", flags=CURRENT_USER, path="Application"),
        "security": LogSpec("security", "Security", flags=0, matches=SECURITY_MATCHES, path="Security"),
        "setup": LogSpec("setup", "Setup", kind="setup", path="Setup"),
        "system": LogSpec("system", "System", flags=SYSTEM, excludes=SECURITY_EXCLUDES, path="System"),
        "crashes": LogSpec("crashes", "System Crashes", kind="crashes", path="System Crashes"),
        "admin": LogSpec("admin", "Administrative Events", flags=0,
                         matches=[f"PRIORITY={p}" for p in range(5)], path="Custom Views\\Administrative Events"),
        "kernel": LogSpec("kernel", "Kernel", flags=0, matches=["_TRANSPORT=kernel"],
                          path="Applications and Services Logs\\Kernel"),
    }


def unit_spec(key, label, system_units, user_units, folder):
    m = []
    if system_units:
        m += [f"_SYSTEMD_UNIT={u}" for u in system_units]
        m += ["+"] + [f"UNIT={u}" for u in system_units] + ["_PID=1"]
        m += ["+"] + [f"OBJECT_SYSTEMD_UNIT={u}" for u in system_units] + ["_UID=0"]
    if user_units:
        if m:
            m.append("+")
        m += [f"_SYSTEMD_USER_UNIT={u}" for u in user_units]
        m += ["+"] + [f"USER_UNIT={u}" for u in user_units]
    return LogSpec(key, label, flags=0, matches=m, path=f"Applications and Services Logs\\{folder}\\{label}")


def unescape_unit(s):
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), s)


_HEXID = re.compile(r"@[0-9a-f]{32}$|@\d+$")


def classify_unit(unit, user):
    """(folder, label) for a systemd unit name."""
    base, _, typ = unit.rpartition(".")
    if not base:
        base, typ = unit, ""
    name = unescape_unit(base)
    if user and name.startswith("app-"):
        name = name[4:].split("@", 1)[0]          # @<instance id> / @autostart
        name = re.sub(r"-\d+$", "", name)
        if name.startswith("flatpak-"):
            name = name[8:]
        if "/" in name:
            name = os.path.basename(name.rstrip("/")) or name
        return "Applications", name or unit
    if re.fullmatch(r"session-c?\d+", name):
        return ("User Services" if user else "System Services"), "Login sessions"
    if typ == "service":
        if "@" in name:
            name = name.split("@", 1)[0] + "@"
        return ("User Services" if user else "System Services"), name
    if "@" in name:
        name = name.split("@", 1)[0] + "@"
    return "Other Units", f"{name}.{typ}" if typ else name


def unit_groups():
    """{folder: {label: (system_units, user_units)}} from the journal's field indexes (~80 ms)."""
    values = {"_SYSTEMD_UNIT": [], "_SYSTEMD_USER_UNIT": []}
    if os.access(HELPER, os.X_OK):
        # in the helper: python-systemd's query_unique holds the GIL ~55 ms (the window stutters)
        out = subprocess.run([HELPER, "--flags", "0", "--unique", "_SYSTEMD_UNIT,_SYSTEMD_USER_UNIT"],
                             capture_output=True, timeout=20, env=_helper_env()).stdout
        for item in out.split(b"\0"):
            k, _, v = item.partition(b"=")
            if k.decode() in values:
                values[k.decode()].append(v)
    else:
        from systemd import _reader
        r = _reader._Reader(0)
        try:
            for k in values:
                values[k] = list(r.query_unique(k))
        finally:
            r.close()
    groups = {}
    if True:
        for user, field in ((False, "_SYSTEMD_UNIT"), (True, "_SYSTEMD_USER_UNIT")):
            for raw in values[field]:
                unit = raw.decode("utf-8", "replace")
                if not unit or (not user and unit.startswith("user@")) or (not user and unit == "init.scope"):
                    continue
                folder, label = classify_unit(unit, user)
                if not user and label.startswith("user-") and unit.endswith(".slice"):
                    continue
                sysu, useru = groups.setdefault(folder, {}).setdefault(label, ([], []))
                (useru if user else sysu).append(unit)
    return groups


def list_boots():
    """[(index, boot_id, first_usec, last_usec)] newest first."""
    try:
        out = subprocess.run(["journalctl", "--list-boots", "-o", "json", "--no-pager"], capture_output=True,
                             timeout=10).stdout
        boots = json.loads(out or b"[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    res = [(b.get("index", 0), b.get("boot_id", ""), b.get("first_entry", 0), b.get("last_entry", 0)) for b in boots]
    res.sort(key=lambda b: -b[0])
    return res


# ---------------------------------------------------------------- the store
_U32 = array("I").itemsize == 4 and "I" or "L"


class Block:
    __slots__ = ("start", "blob", "off")

    def __init__(self, start, blob, off):
        self.start, self.blob, self.off = start, blob, off


class Store:
    """Events of one log, column by column.  Rows 0..hist_n-1 are history (newest first),
    later rows were appended live (oldest first)."""

    def __init__(self):
        self.rt = array("q")
        self.src = array(_U32)
        self.uid = array(_U32)
        self.eid = array("H")
        self.prio = bytearray()
        self.cat = bytearray()
        self.flg = bytearray()
        self.blocks = []
        self.starts = []
        self.strings = []
        self.extra = {}             # row -> dict (Setup log: everything shown in Details)
        self.n = 0
        self.hist_n = 0
        self.history_done = False
        self.bytes = 0

    def string(self, sid):
        try:
            return self.strings[sid]
        except IndexError:
            return "?"

    def add_string(self, sid, text):
        while len(self.strings) <= sid:
            self.strings.append("")
        self.strings[sid] = text

    def add_columns(self, n, rt, src, uid, off, eid, prio, cat, flg, blob, live):
        start = self.n
        self.rt.extend(rt)
        self.src.extend(src)
        self.uid.extend(uid)
        self.eid.extend(eid)
        self.prio += prio
        self.cat += cat
        self.flg += flg
        self.blocks.append(Block(start, blob, off))
        self.starts.append(start)
        self.n += n
        self.bytes += len(blob)
        if not live:
            self.hist_n = self.n
        return start, self.n

    def add_payload(self, n, payload, live):
        mv = memoryview(payload)
        p = 0

        def take(code, count, size):
            nonlocal p
            a = array(code)
            a.frombytes(mv[p:p + count * size])
            p += count * size
            return a

        rt = take("q", n, 8)
        src = take(_U32, n, 4)
        uid = take(_U32, n, 4)
        off = take(_U32, n + 1, 4)
        eid = take("H", n, 2)
        prio = bytes(mv[p:p + n]); p += n
        cat = bytes(mv[p:p + n]); p += n
        flg = bytes(mv[p:p + n]); p += n
        blob = bytes(mv[p:])
        return self.add_columns(n, rt, src, uid, off, eid, prio, cat, flg, blob, live)

    # -- per row
    def _block(self, i):
        return self.blocks[bisect.bisect_right(self.starts, i) - 1]

    def raw(self, i):
        b = self._block(i)
        k = i - b.start
        return b.blob[b.off[k]:b.off[k + 1]]

    def message(self, i):
        return self.raw(i).decode("utf-8", "replace")

    def first_line(self, i):
        m = self.raw(i)
        if self.flg[i] & FLAG_MULTILINE:
            m = m.strip(b"\n").split(b"\n", 1)[0]
        return m.decode("utf-8", "replace")

    def level(self, i):
        return PRIO_LEVEL[self.prio[i]] if self.prio[i] < 8 else INFORMATION

    def source(self, i):
        return self.string(self.src[i])

    def category(self, i):
        c = self.cat[i]
        return CATEGORIES[c] if c < len(CATEGORIES) else "None"

    # -- display orders
    def natural(self, start=0, newest_first=True):
        """Row numbers from `start` on, in journal order (newest first by default)."""
        h, n = self.hist_n, self.n
        live = range(max(start, h), n)
        hist = range(start, h) if start < h else range(0)
        if newest_first:
            return array(_U32, reversed(live)) + array(_U32, hist)
        return array(_U32, reversed(hist)) + array(_U32, live)


# ---------------------------------------------------------------- filtering
class Filter:
    """What "Filter Current Log" asks for; empty fields match everything."""

    def __init__(self):
        self.levels = set()        # level numbers; empty = all
        self.since = None          # realtime usec
        self.until = None
        self.range_name = "Any time"
        self.range_secs = None     # "Last N" ranges: recomputed when a saved filter is used again
        self.sources = set()       # source names
        self.ids_text = ""         # "1,3,5-99,-76"
        self.categories = set()    # category names
        self.keywords = ""         # words that must all appear in the message
        self.users = set()         # uids

    def active(self):
        return bool(self.levels or self.since is not None or self.until is not None or self.sources
                    or self.ids_text.strip() or self.categories or self.keywords.strip() or self.users)

    def to_dict(self):
        d = {k: (sorted(v) if isinstance(v, set) else v) for k, v in self.__dict__.items()}
        if self.range_secs:
            d["since"] = d["until"] = None
        return d

    @classmethod
    def from_dict(cls, d):
        f = cls()
        for k, v in (d or {}).items():
            if hasattr(f, k):
                setattr(f, k, set(v) if isinstance(getattr(f, k), set) else v)
        if f.range_secs:
            f.since = int((time.time() - f.range_secs) * 1_000_000)
        return f

    def copy(self):
        f = Filter()
        f.__dict__.update({k: (set(v) if isinstance(v, set) else v) for k, v in self.__dict__.items()})
        return f

    def describe(self, store=None):
        parts = []
        if self.levels:
            parts.append("Levels: " + ", ".join(LEVEL_NAMES[l] for l in sorted(self.levels)))
        if self.since is not None or self.until is not None:
            parts.append("Logged: " + self.range_name)
        if self.sources:
            parts.append("Source: " + ", ".join(sorted(self.sources)))
        if self.ids_text.strip():
            parts.append("Event ID: " + self.ids_text.strip())
        if self.categories:
            parts.append("Task Category: " + ", ".join(sorted(self.categories)))
        if self.keywords.strip():
            parts.append("Keywords: " + self.keywords.strip())
        if self.users:
            parts.append("User: " + ", ".join(user_name(u) for u in sorted(self.users)))
        return "; ".join(parts)


def parse_ids(text):
    """'1,3,5-99,-76' -> (include ranges, exclude set).  Raises ValueError on bad input."""
    inc, exc = [], set()
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        if part.startswith("-"):
            v = int(part[1:])
            if not 0 <= v <= 65535:
                raise ValueError(part)
            exc.add(v)
        elif "-" in part:
            a, b = part.split("-", 1)
            a, b = int(a), int(b)
            if not (0 <= a <= b <= 65535):
                raise ValueError(part)
            inc.append((a, b))
        else:
            v = int(part)
            if not 0 <= v <= 65535:
                raise ValueError(part)
            inc.append((v, v))
    return inc, exc


def _ci_pattern(text):
    """Case-insensitive bytes regex for a str, also for non-ASCII letters."""
    out = []
    for ch in text:
        lo, up = ch.lower(), ch.upper()
        if ch.isascii() or lo == up or len(lo) != 1 or len(up) != 1:
            out.append(re.escape(ch.encode("utf-8")))
        else:
            out.append(b"(?:" + re.escape(lo.encode()) + b"|" + re.escape(up.encode()) + b")")
    return re.compile(b"".join(out), re.IGNORECASE)      # bytes: IGNORECASE covers ASCII only


def text_mask(store, text, start=0, end=None):
    """bytearray over rows start..end-1: 1 where the message contains `text` (any case)."""
    pat = _ci_pattern(text)
    end = store.n if end is None else end
    mask = bytearray(max(end - start, 0))
    first = max(bisect.bisect_right(store.starts, start) - 1, 0)
    for b in store.blocks[first:]:
        if b.start >= end:
            break
        off, blob, base = b.off, b.blob, b.start
        k = max(start - base, 0)
        pos = off[k]
        search = pat.search
        while True:
            m = search(blob, pos)
            if m is None:
                break
            k = bisect.bisect_right(off, m.start(), k) - 1
            row = base + k
            if row >= end:
                break
            mask[row - start] = 1
            pos = off[k + 1]                    # one hit per row is enough
    return mask


def _and(mask, other):
    if mask is None:
        return other
    n = len(mask)
    return (int.from_bytes(mask, "little") & int.from_bytes(other, "little")).to_bytes(n, "little")


def select(store, flt, start=0):
    """Rows >= start matching the filter, in store order (array of row numbers)."""
    n = store.n
    if start >= n:
        return array(_U32)
    rows = range(start, n)
    if not flt.active():
        return array(_U32, rows)
    mask = None
    sl = slice(start, n)
    if flt.levels:
        table = bytes(1 if (p < 8 and PRIO_LEVEL[p] in flt.levels) or (p >= 8 and INFORMATION in flt.levels)
                      else 0 for p in range(256))
        mask = _and(mask, store.prio[sl].translate(table))
    if flt.categories:
        table = bytes(1 if c < len(CATEGORIES) and CATEGORIES[c] in flt.categories else 0 for c in range(256))
        mask = _and(mask, store.cat[sl].translate(table))
    if flt.since is not None:
        mask = _and(mask, bytes(map(flt.since.__le__, store.rt[sl])))
    if flt.until is not None:
        mask = _and(mask, bytes(map(flt.until.__ge__, store.rt[sl])))
    if flt.sources:
        ids = {i for i, s in enumerate(store.strings) if s in flt.sources}
        mask = _and(mask, bytes(map(ids.__contains__, store.src[sl])))
    if flt.users:
        mask = _and(mask, bytes(map(flt.users.__contains__, store.uid[sl])))
    if flt.ids_text.strip():
        inc, exc = parse_ids(flt.ids_text)
        ok = bytearray(65536)
        if inc:
            for a, b in inc:
                ok[a:b + 1] = b"\x01" * (b - a + 1)
        else:
            ok[:] = b"\x01" * 65536
        for v in exc:
            ok[v] = 0
        mask = _and(mask, bytes(map(ok.__getitem__, store.eid[sl])))
    for w in flt.keywords.split():
        mask = _and(mask, bytes(text_mask(store, w, start)))
    if mask is None:
        return array(_U32, rows)
    return array(_U32, compress(rows, mask))


# ---------------------------------------------------------------- sorting
COL_LEVEL, COL_DATE, COL_SOURCE, COL_ID, COL_CAT, COL_USER, COL_MESSAGE = range(7)


def sort_rows(store, rows, col, descending):
    """`rows` is in natural newest-first order; returns a new array.  Equal keys keep date order."""
    if col == COL_DATE:
        return rows if descending else array(_U32, reversed(rows))
    if col == COL_LEVEL:
        keyarr, rank = store.prio, [PRIO_LEVEL[p] if p < 8 else INFORMATION for p in range(256)]
    elif col == COL_SOURCE:
        low = [s.lower() for s in store.strings]
        dense = {name: r for r, name in enumerate(sorted(set(low)))}
        rank = [dense[name] for name in low]
        keyarr = store.src
    elif col == COL_ID:
        keyarr, rank = store.eid, None
    elif col == COL_USER:
        uids = sorted(set(store.uid), key=lambda u: user_name(u).lower())
        dense = {u: r for r, u in enumerate(uids)}
        get = lambda i, a=store.uid, d=dense: d[a[i]]
        return _bucket(rows, get, descending)
    elif col == COL_MESSAGE:
        keys = {i: store.first_line(i).lower() for i in rows}
        return array(_U32, sorted(rows, key=keys.__getitem__, reverse=descending))
    else:
        order = sorted(range(len(CATEGORIES)), key=lambda c: CATEGORIES[c])
        rank = [0] * 256
        for r, c in enumerate(order):
            rank[c] = r
        keyarr = store.cat
    # bucket by rank, so different raw values with the same rank (priorities 5..7, sources that
    # differ only in case) stay in date order together
    get = keyarr.__getitem__ if rank is None else (lambda i, k=keyarr, r=rank: r[k[i]])
    return _bucket(rows, get, descending)


def _bucket(rows, get, descending):
    # compact C arrays per bucket: a list per bucket held one Python int object per row
    # (1.15M rows = ~70 MB that fragmented the heap and stayed in RSS after the sort)
    buckets = {}
    for i in rows:
        k = get(i)
        b = buckets.get(k)
        if b is None:
            buckets[k] = b = array(_U32)
        b.append(i)
    out = array(_U32)
    for k in sorted(buckets, reverse=descending):
        out.extend(buckets[k])
    return out


# ---------------------------------------------------------------- loading
class Loader:
    """Streams one log into a Store from a background thread.

    on_strings(list[(id, text)]), on_block(store, start, end, live), on_done(total), on_error(text)
    are called from the loader thread; the GUI marshals them to its own thread.
    """

    def __init__(self, spec, boot=None, follow=True, use_helper=None, since=None):
        self.spec, self.boot, self.follow = spec, boot, follow
        self.since = since                # realtime usec: history only back to here
        if use_helper is None:
            use_helper = os.access(HELPER, os.X_OK) and not os.environ.get("EVENTVIEWER_PYTHON_READER")
        self.use_helper = use_helper
        self.no_split = bool(os.environ.get("EVENTVIEWER_NO_SPLIT"))
        self.procs = []
        self.stopped = False
        self.thread = None

    def start(self, sink):
        self.sink = sink
        target = {"setup": lambda: self._run_rows(setup_events),
                  "crashes": lambda: self._run_rows(crashes_events)}.get(self.spec.kind)
        if target is None:
            target = self._run_helper if self.use_helper else self._run_python
        self.thread = threading.Thread(target=self._guard, args=(target,), daemon=True)
        self.thread.start()

    def _guard(self, target):
        try:
            target()
        except Exception as e:           # reported in the window, never kills the app
            if not self.stopped:
                import traceback
                traceback.print_exc()
                self.sink("error", f"{type(e).__name__}: {e}")

    def stop(self):
        self.stopped = True
        for p in self.procs:
            if p.poll() is None:
                try:
                    p.kill()
                    p.wait(timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    pass

    @property
    def proc(self):
        return self.procs[0] if self.procs else None

    # -- C helper
    def _spawn(self, extra):
        if self.since:
            extra = extra + ["--since", str(int(self.since))]
        p = subprocess.Popen([HELPER] + extra + self.spec.helper_args(self.boot), stdout=subprocess.PIPE,
                             stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, bufsize=0, env=_helper_env())
        self.procs.append(p)
        return p

    @staticmethod
    def _records(proc):
        """(kind, count, payload) records from a helper until it ends."""
        f = proc.stdout

        def read(n):
            buf = bytearray(n)
            mv = memoryview(buf)
            got = 0
            while got < n:
                k = f.readinto(mv[got:])
                if not k:
                    return None
                got += k
            return buf

        while True:
            h = read(12)
            if h is None:
                return
            kind, count, nbytes = chr(h[0]), *struct.unpack_from("<II", h, 4)
            payload = read(nbytes) if nbytes else bytearray()
            if payload is None:
                return
            yield kind, count, payload

    def _run_helper(self):
        slices = None if self.no_split or self.since else plan_slices(self.spec, self.boot)
        if slices:
            return self._run_slices(slices)
        proc = self._spawn(["--follow"] if self.follow else [])
        strings = []
        for kind, count, payload in self._records(proc):
            if self.stopped:
                break
            if kind == "S":
                strings.append((struct.unpack_from("<I", payload)[0], bytes(payload[4:]).decode("utf-8", "replace")))
            elif kind in "HL":
                if strings:
                    self.sink("strings", strings)
                    strings = []
                self.sink("block", (count, payload, kind == "L"))
            elif kind == "E":
                if strings:
                    self.sink("strings", strings)
                    strings = []
                self.sink("done", count)
            elif kind == "X":
                self.sink("error", bytes(payload).decode("utf-8", "replace"))
        if not self.stopped and proc.wait() not in (0, -9, -15):
            self.sink("error", f"journal reader stopped (exit {proc.returncode})")

    def _run_slices(self, slices):
        """Big logs: several helpers read contiguous slices (by sequence number) at once; their
        blocks are passed on in journal order, live blocks only after the whole history."""
        q = queue.Queue()
        k_n = len(slices)

        def pump(k, proc):
            for rec in self._records(proc):
                q.put((k,) + rec)
            q.put((k, "eof", proc.wait(), None))

        for k, (start, stop) in enumerate(slices):
            extra = []
            if k == 0 and self.follow:
                extra.append("--follow")
            if k:
                extra += ["--first", "16384"]
            if start:
                extra += ["--start-cursor", start]
            if stop:
                extra += ["--stop-seqnum", str(stop)]
            threading.Thread(target=pump, args=(k, self._spawn(extra)), daemon=True).start()
        gids = {}
        maps = [[] for _ in slices]
        held = [[] for _ in slices]
        ended = [False] * k_n
        live_held = []
        cur, total, eofs = 0, 0, 0

        def forward(k, count, payload, live):
            m = maps[k]
            if k or any(i != g for i, g in enumerate(m)):     # local string ids -> shared ids
                a, b = 8 * count, 12 * count
                src = array(_U32)
                src.frombytes(payload[a:b])
                payload[a:b] = array(_U32, map(m.__getitem__, src)).tobytes()
            self.sink("block", (count, payload, live))

        while not self.stopped:
            k, kind, count, payload = q.get()
            if kind == "S":
                sid = struct.unpack_from("<I", payload)[0]
                text = bytes(payload[4:]).decode("utf-8", "replace")
                g = gids.get(text)
                if g is None:
                    g = gids[text] = len(gids)
                    self.sink("strings", [(g, text)])
                m = maps[k]
                while len(m) <= sid:
                    m.append(0)
                m[sid] = g
            elif kind == "H":
                if k == cur:
                    forward(k, count, payload, False)
                else:
                    held[k].append((count, payload))
            elif kind == "L":
                if cur < k_n:
                    live_held.append((count, payload))
                else:
                    forward(k, count, payload, True)
            elif kind == "E":
                ended[k] = True
                total += count
                while cur < k_n and ended[cur]:
                    cur += 1
                    if cur < k_n:
                        for c, p in held[cur]:
                            forward(cur, c, p, False)
                        held[cur] = []
                if cur == k_n:
                    self.sink("done", total)
                    for c, p in live_held:
                        forward(0, c, p, True)
                    live_held = []
            elif kind == "X":                   # one slice failed: say so, keep the others' rows
                self.sink("error", bytes(payload).decode("utf-8", "replace"))
            elif kind == "eof":
                if not ended[k] and not self.stopped:
                    self.sink("error", f"journal reader stopped (exit {count})")
                    q.put((k, "E", 0, None))    # count it as finished so later slices still flow
                eofs += 1
                if eofs == k_n:
                    return

    # -- python-systemd fallback: builds the same blocks as evtread
    def _run_python(self):
        from systemd import _reader
        spec = self.spec
        r = _reader._Reader(0, files=list(spec.files)) if spec.files else _reader._Reader(spec.flags)
        r.data_threshold = 65536
        boot = f"_BOOT_ID={self.boot}".encode() if self.boot else None
        term = False
        for m in spec.matches:
            if m == "+":
                if term:
                    if boot:
                        r.add_match(boot)
                    r.add_disjunction()
                term = False
                continue
            r.add_match(m.encode())
            term = True
        if boot and (term or not spec.matches):
            r.add_match(boot)
        excludes = {e.encode() for e in spec.excludes}
        strings = {}
        new_strings = []
        enc = PyBlockEncoder()

        def entry(live=False):
            try:
                d = r._get_all()
            except Exception:
                return False
            for k, v in d.items():
                vals = v if isinstance(v, list) else [v]
                for x in vals:
                    if excludes and (k.encode() + b"=" + x) in excludes:
                        return False
            g = lambda k: (d.get(k)[0] if isinstance(d.get(k), list) else d.get(k))
            msg = g("MESSAGE") or b""
            src = (g("SYSLOG_IDENTIFIER") or g("_COMM") or g("_SYSTEMD_USER_UNIT") or g("_SYSTEMD_UNIT")
                   or (b"kernel" if g("_TRANSPORT") == b"kernel" else b"journal"))
            sid = strings.get(src)
            if sid is None:
                sid = strings[src] = len(strings)
                new_strings.append((sid, src.decode("utf-8", "replace")))
            p = g("PRIORITY")
            prio = int(p) if p and len(p) == 1 and p.isdigit() and int(p) < 8 else 6
            fac = g("SYSLOG_FACILITY")
            tr = g("_TRANSPORT")
            if fac and fac.isdigit() and len(fac) < 4 and int(fac) < 24:
                cat = int(fac)
            else:
                cat = {b"kernel": CAT_KERNEL, b"audit": CAT_AUDIT, b"stdout": CAT_CONSOLE,
                       b"driver": CAT_JOURNAL}.get(tr, CAT_NONE)
            u = g("_UID")
            uid = int(u) if u and u.isdigit() and int(u) < NO_UID else NO_UID
            flags = 0
            if len(msg) >= 65536:
                msg, flags = msg[:65536], FLAG_TRUNCATED
            if b"\n" in msg:
                flags |= FLAG_MULTILINE
            eid = event_id(src, msg, g("MESSAGE_ID"))
            if automation_session([(k, (v[0] if isinstance(v, list) else v)) for k, v in d.items()], live):
                flags |= FLAG_AUTOMATION
            enc.add(r._get_realtime(), sid, uid, msg, eid, prio, cat, flags)
            return True

        def flush(live):
            if new_strings:
                self.sink("strings", list(new_strings))
                new_strings.clear()
            if enc.n:
                self.sink("block", enc.take(live))

        tail = None
        limit = 300
        r.seek_tail()
        while not self.stopped and r._previous():
            if tail is None:
                tail = r._get_cursor()
            if self.since and r._get_realtime() < self.since:
                break
            entry()
            if enc.n >= limit:
                flush(False)
                limit = min(limit * 4, 16384)
        flush(False)
        self.sink("done", None)
        if not self.follow:
            return
        if tail:
            r.seek_cursor(tail)
            r._next()
        else:
            r.seek_tail()
        while not self.stopped:
            while r._next():
                entry(live=True)
            flush(True)
            r.wait(1_000_000)

    # -- Static row logs (Setup, System Crashes)
    def _run_rows(self, rows_fn):
        rows = rows_fn()
        enc = PyBlockEncoder()
        strings = {}
        extra = []
        for ev in rows:
            sid = strings.setdefault(ev["source"], len(strings))
            enc.add(ev["rt"], sid, ev.get("uid", NO_UID), ev["message"].encode("utf-8", "replace"), ev["eid"],
                    ev["prio"], ev["cat"], FLAG_MULTILINE if "\n" in ev["message"] else 0)
            extra.append(ev["fields"])
        self.sink("strings", [(i, s) for s, i in strings.items()])
        if enc.n:
            self.sink("block", enc.take(False) + (extra,))
        self.sink("done", len(rows))


class PyBlockEncoder:
    """Builds evtread's block payload in Python."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.rt, self.src, self.uid = array("q"), array(_U32), array(_U32)
        self.off = array(_U32, [0])
        self.eid, self.prio, self.cat, self.flg = array("H"), bytearray(), bytearray(), bytearray()
        self.blob = bytearray()
        self.n = 0

    def add(self, rt, sid, uid, msg, eid, prio, cat, flags):
        self.rt.append(rt)
        self.src.append(sid)
        self.uid.append(uid)
        self.blob += msg
        self.off.append(len(self.blob))
        self.eid.append(eid)
        self.prio.append(prio)
        self.cat.append(cat)
        self.flg.append(flags)
        self.n += 1

    def take(self, live):
        payload = (self.rt.tobytes() + self.src.tobytes() + self.uid.tobytes() + self.off.tobytes()
                   + self.eid.tobytes() + bytes(self.prio) + bytes(self.cat) + bytes(self.flg) + bytes(self.blob))
        n = self.n
        self.reset()
        return (n, payload, live)


def _journal_files(spec):
    if spec.files:
        return list(spec.files)
    pats = []
    for base in ("/var/log/journal/*/", "/run/log/journal/*/"):
        if spec.flags & CURRENT_USER:
            pats.append(base + f"user-{os.getuid()}*.journal*")
        elif spec.flags & SYSTEM:
            pats.append(base + "system*.journal*")
        else:
            pats.append(base + "*.journal*")
    return [f for p in pats for f in glob.glob(p)]


SPLIT_MIN = 200_000          # events before a log is read by several helpers at once
SPLIT_PER = 150_000          # about this many per helper...
SPLIT_MAX = 6                # ...and at most this many helpers


def plan_slices(spec, boot=None):
    """[(start cursor | None, stop seqnum | None)] newest first, or None for one plain reader.

    The journal files' headers give entry counts and time spans; time quantiles of that become
    cursors (via evtread --plan), and slices run from one cursor back to the next by sequence
    number, which is exactly the journal's order when all files share one seqnum id."""
    if _test_env_path("EVENTVIEWER_FAKE_JOURNAL") or spec.kind != "journal" or spec.matches or boot:
        return None
    heads = []
    for path in _journal_files(spec):
        try:
            with open(path, "rb") as f:
                h = f.read(208)
        except OSError:
            continue
        if len(h) < 208 or h[:8] != b"LPKSHHRH":
            continue
        n, = struct.unpack_from("<Q", h, 152)
        head, tail = struct.unpack_from("<QQ", h, 184)
        if n and head and tail >= head:
            heads.append((n, head, tail, h[72:88]))
    if not heads or len({x[3] for x in heads}) != 1:
        return None
    total = sum(x[0] for x in heads)
    cpus = os.cpu_count() or 2
    k = min(SPLIT_MAX, max(2, total // SPLIT_PER), max(cpus // 2, 1))
    if total < SPLIT_MIN or k < 2:
        return None

    def newer_than(t):
        c = 0.0
        for n, a, b, _ in heads:
            if t <= a:
                c += n
            elif t < b:
                c += n * (b - t) / (b - a)
        return c

    lo, hi = min(x[1] for x in heads), max(x[2] for x in heads)
    times = []
    for i in range(1, k):
        want = total * i / k
        a, b = lo, hi
        for _ in range(60):
            mid = (a + b) // 2
            if newer_than(mid) > want:
                a = mid
            else:
                b = mid
        times.append(b)
    try:
        out = subprocess.run([HELPER, "--plan", ",".join(map(str, times))] + spec.helper_args(),
                             capture_output=True, timeout=10, env=_helper_env()).stdout.decode()
    except (OSError, subprocess.TimeoutExpired):
        return None
    cuts = {}
    sid = heads[0][3].hex()
    for line in out.split():
        f = dict(x.split("=", 1) for x in line.split(";") if "=" in x)
        if f.get("s") != sid or "i" not in f:
            continue
        cuts[int(f["i"], 16)] = line
    if not cuts:
        return None
    seqs = sorted(cuts, reverse=True)
    slices = [(None, seqs[0])]
    for i, q in enumerate(seqs):
        slices.append((cuts[q], seqs[i + 1] if i + 1 < len(seqs) else None))
    return slices


def load_sync(spec, boot=None, use_helper=None):
    """Whole log into a Store, blocking (tests, benchmarks, export from the command line)."""
    store = Store()
    done = threading.Event()
    err = []

    def sink(kind, data):
        if kind == "strings":
            for sid, s in data:
                store.add_string(sid, s)
        elif kind == "block":
            apply_block(store, data)
        elif kind == "done":
            store.history_done = True
            done.set()
        elif kind == "error":
            err.append(data)
            done.set()

    ld = Loader(spec, boot=boot, follow=False, use_helper=use_helper)
    ld.start(sink)
    ld.thread.join()
    if err:
        raise RuntimeError(err[0])
    return store


def apply_block(store, data):
    n, payload, live = data[:3]
    start, end = store.add_payload(n, payload, live)
    if len(data) > 3:
        for k, ex in enumerate(data[3]):
            store.extra[start + k] = ex
    return start, end


# ---------------------------------------------------------------- Setup log (apt / dpkg)
def _open_log(path):
    if path.endswith(".gz"):
        return io.TextIOWrapper(gzip.open(path), encoding="utf-8", errors="replace")
    return open(path, encoding="utf-8", errors="replace")


def _log_files(pattern):
    files = glob.glob(pattern) + glob.glob(pattern + ".*")
    return [f for f in files if os.access(f, os.R_OK)]


def _ts(text):
    try:
        return int(time.mktime(time.strptime(" ".join(text.split()), "%Y-%m-%d %H:%M:%S")) * 1_000_000)
    except ValueError:
        return 0


_APT_EIDS = {"Install": 1, "Upgrade": 2, "Remove": 3, "Purge": 4, "Downgrade": 5, "Reinstall": 6}
_DPKG_EIDS = {"install": 11, "upgrade": 12, "remove": 13, "purge": 14}


def _split_pkgs(text):
    # "a:amd64 (1.0), b:amd64 (2.0, 2.1)" -> ["a:amd64 (1.0)", ...]
    return [p.strip() for p in re.findall(r"[^,(]+\([^)]*\)|[^,]+", text) if p.strip()]


def setup_events(apt_glob="/var/log/apt/history.log", dpkg_glob="/var/log/dpkg.log"):
    events = []
    for path in _log_files(apt_glob):
        try:
            with _open_log(path) as f:
                cur = {}
                for line in f:
                    line = line.rstrip("\n")
                    if not line.strip():
                        if cur:
                            events.append(_apt_event(cur, path))
                        cur = {}
                        continue
                    k, _, v = line.partition(": ")
                    if k:
                        cur[k] = v
                if cur:
                    events.append(_apt_event(cur, path))
        except OSError:
            continue
    for path in _log_files(dpkg_glob):
        try:
            with _open_log(path) as f:
                for line in f:
                    parts = line.split()
                    if len(parts) >= 4 and parts[2] in _DPKG_EIDS:
                        events.append(_dpkg_event(parts, path, line.rstrip("\n")))
        except OSError:
            continue
    events = [e for e in events if e]
    events.sort(key=lambda e: -e["rt"])
    return events


def _apt_event(cur, path):
    if "Start-Date" not in cur:
        return None
    actions = [k for k in ("Install", "Upgrade", "Downgrade", "Reinstall", "Remove", "Purge") if k in cur]
    counts = [f"{k}: {len(_split_pkgs(cur[k]))}" for k in actions]
    cmd = cur.get("Commandline", "apt")
    head = cmd if len(cmd) <= 160 else cmd[:157] + "..."
    lines = [f"Package changes by \"{head}\" ({', '.join(counts) or 'no packages'})."]
    if "Error" in cur:
        lines.append(f"Error: {cur['Error']}")
    for k in actions:
        lines.append("")
        lines.append(f"{k}:")
        lines += ["    " + p for p in _split_pkgs(cur[k])]
    uid = NO_UID
    m = re.search(r"\((\d+)\)", cur.get("Requested-By", ""))
    if m:
        uid = int(m.group(1))
    main = actions[0] if actions else "Configure"
    fields = {"LOG_FILE": path}
    fields.update({k.upper().replace("-", "_"): v for k, v in cur.items()})
    return {"rt": _ts(cur["Start-Date"]), "source": "APT", "message": "\n".join(lines),
            "eid": 9 if "Error" in cur else _APT_EIDS.get(main, 7), "prio": 3 if "Error" in cur else 6,
            "cat": SETUP_CATS.get(main, SETUP_CATS["Configure"]), "uid": uid, "fields": fields}


def _dpkg_event(parts, path, line):
    action, pkg = parts[2], parts[3]
    old = parts[4] if len(parts) > 4 else ""
    new = parts[5] if len(parts) > 5 else ""
    if action == "install":
        msg = f"Package {pkg} version {new} was installed."
    elif action == "upgrade":
        msg = f"Package {pkg} was upgraded from version {old} to {new}."
    elif action == "remove":
        msg = f"Package {pkg} version {old} was removed."
    else:
        msg = f"Package {pkg} version {old} was purged."
    return {"rt": _ts(parts[0] + " " + parts[1]), "source": "dpkg", "message": msg, "eid": _DPKG_EIDS[action],
            "prio": 6, "cat": SETUP_CATS[action.capitalize()], "uid": NO_UID,
            "fields": {"LOG_FILE": path, "LINE": line, "ACTION": action, "PACKAGE": pkg,
                       "OLD_VERSION": old, "NEW_VERSION": new}}


# ---------------------------------------------------------------- System Crashes (coredump)
_CRASH_SIGNALS = {3: "SIGQUIT", 4: "SIGILL", 5: "SIGTRAP", 6: "SIGABRT", 7: "SIGBUS",
                  8: "SIGFPE", 11: "SIGSEGV", 31: "SIGSYS"}
_FATAL_CRASH_SIGNALS = {4, 6, 7, 8, 11, 31}
_CORE_EXTS = ("zst", "lz4", "xz", "gz", "bz2")


def _signal_name(sig):
    if sig is None:
        return "unknown"
    try:
        s = int(sig)
    except (TypeError, ValueError):
        return str(sig)
    if s in _CRASH_SIGNALS:
        return _CRASH_SIGNALS[s]
    try:
        name = signal.Signals(s).name
        return f"{name} ({s})"
    except ValueError:
        return str(s)


def _coredump_files(coredump_dir):
    try:
        names = sorted(os.listdir(coredump_dir))
    except OSError:
        return []
    return [os.path.join(coredump_dir, n) for n in names
            if n.startswith("core") and os.path.isfile(os.path.join(coredump_dir, n))]


def _parse_core_filename(path):
    """Parse systemd-coredump filename core.<comm>.<uid>.<boot>.<pid>.<usec>[.<ext>]."""
    name = os.path.basename(path)
    parts = name.split(".")
    if len(parts) >= 2 and parts[-1] in _CORE_EXTS:
        parts = parts[:-1]
    if len(parts) >= 6 and parts[0] == "core":
        usec_s, pid_s, boot_s, uid_s = parts[-1], parts[-2], parts[-3], parts[-4]
        comm = ".".join(parts[1:-4]) or "coredump"
        if uid_s.isdigit() and pid_s.isdigit() and usec_s.isdigit() and len(boot_s) >= 8:
            return {"comm": comm, "uid": int(uid_s), "boot": boot_s, "pid": int(pid_s), "rt": int(usec_s)}
    return None


def _crash_row(rt, pid, uid, gid, sig, exe, comm, corefile, size, filename="", boot=""):
    source = (os.path.basename(exe) if exe else "") or comm or "coredump"
    sig_int = None
    try:
        sig_int = int(sig) if sig is not None else None
    except (TypeError, ValueError):
        pass
    sig_label = _signal_name(sig) if sig is not None else ""
    prio = 2 if sig_int in _FATAL_CRASH_SIGNALS else 3
    head = (f"Process {pid} ({source}) dumped core with signal {sig_label}."
            if pid and sig_label else f"Core dump recorded for {source}.")
    lines = [head]
    if exe:
        lines.append(f"Executable: {exe}")
    if corefile:
        lines.append(f"Core file: {corefile}")
    if size is not None:
        lines.append(f"Size: {fmt.num(int(size))} bytes")
    if filename:
        lines.append(f"Path: {filename}")
    fields = {"COREDUMP_PID": str(pid or ""), "COREDUMP_UID": str(uid if uid != NO_UID else ""),
              "COREDUMP_GID": str(gid if gid is not None else ""),
              "COREDUMP_SIGNAL": str(sig if sig is not None else ""),
              "COREDUMP_SIGNAL_NAME": sig_label, "COREDUMP_EXE": exe,
              "COREDUMP_COREFILE": corefile, "COREDUMP_SIZE": "" if size is None else str(size),
              "COREDUMP_FILENAME": filename, "_PID": str(pid or ""), "_COMM": source, "_EXE": exe}
    if boot:
        fields["_BOOT_ID"] = boot
    return {"rt": int(rt), "source": source, "message": "\n".join(lines),
            "eid": event_id(source.encode("utf-8", "replace"), f"coredump:{sig_label}".encode("utf-8", "replace")),
            "prio": prio, "cat": CAT_COREDUMP, "uid": uid if uid is not None else NO_UID, "fields": fields}


def crashes_events(coredump_dir="/var/lib/systemd/coredump", coredumpctl=None):
    """Read-only list of system crashes from `coredumpctl list --json=short` and coredump files."""
    if coredump_dir == "/var/lib/systemd/coredump":
        coredump_dir = _test_env_path("EVENTVIEWER_COREDUMP_DIR") or coredump_dir
    if coredumpctl is None:
        coredumpctl = _test_env_path("EVENTVIEWER_COREDUMPCTL") or shutil.which("coredumpctl")
    events, seen = [], {}
    if coredumpctl:
        try:
            r = subprocess.run([coredumpctl, "list", "--no-pager", "--json=short"],
                               capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
            raw = r.stdout.strip()
            rows = json.loads(raw) if r.returncode == 0 and raw.startswith("[") else []
        except (OSError, subprocess.SubprocessError, ValueError):
            rows = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            rt = int(row.get("time") or 0)
            pid = row.get("pid") or 0
            uid = row.get("uid")
            uid = int(uid) if uid is not None and str(uid).isdigit() else NO_UID
            exe = str(row.get("exe") or "")
            ev = _crash_row(rt, pid, uid, row.get("gid"), row.get("sig"), exe,
                            os.path.basename(exe) if exe else "", str(row.get("corefile") or ""),
                            row.get("size"))
            events.append(ev)
            if pid and rt:
                seen[(int(pid), int(rt) // 1_000_000)] = ev
    for path in _coredump_files(coredump_dir):
        try:
            st = os.stat(path)
        except OSError:
            continue
        meta = _parse_core_filename(path)
        if meta:
            key = (meta["pid"], meta["rt"] // 1_000_000)
            if key in seen:
                seen[key]["fields"]["COREDUMP_FILENAME"] = path
                if not seen[key]["fields"]["COREDUMP_SIZE"]:
                    seen[key]["fields"]["COREDUMP_SIZE"] = str(st.st_size)
                continue
            events.append(_crash_row(meta["rt"], meta["pid"], meta["uid"], None, None, "", meta["comm"],
                                     "present", st.st_size, filename=path, boot=meta["boot"]))
        else:
            events.append(_crash_row(int(st.st_mtime * 1_000_000), 0, st.st_uid, st.st_gid, None, "",
                                     os.path.basename(path), "present", st.st_size, filename=path))
    events.sort(key=lambda e: -e["rt"])
    return events


# ---------------------------------------------------------------- details of one event
_user_cache = {}


def user_name(uid):
    if uid == NO_UID or uid is None:
        return "N/A"
    n = _user_cache.get(uid)
    if n is None:
        try:
            n = pwd.getpwuid(uid).pw_name
        except KeyError:
            n = str(uid)
        _user_cache[uid] = n
    return n


class DetailReader:
    """Finds a stored row again in the journal (by its time and message) and returns all fields."""

    def __init__(self):
        self.readers = {}

    def close(self):
        for r in self.readers.values():
            try:
                r.close()
            except Exception:
                pass
        self.readers.clear()

    def _reader(self, spec):
        key = tuple(spec.files) or spec.flags
        r = self.readers.get(key)
        if r is None:
            from systemd import _reader
            r = _reader._Reader(0, files=list(spec.files)) if spec.files else _reader._Reader(spec.flags)
            r.data_threshold = 0                # whole fields
            self.readers[key] = r
        return r

    def fields(self, spec, store, row):
        """[(name, value bytes)] of the entry, or None."""
        if row in store.extra:
            return [(k, str(v).encode()) for k, v in store.extra[row].items()]
        rt = store.rt[row]
        want = store.raw(row)
        fake = _test_env_path("EVENTVIEWER_FAKE_JOURNAL")
        if fake:
            return self._fake_fields(fake, rt, want)
        found = self._find(spec, rt, want)
        if found is None:
            # An open reader does not see journal files created after it opened: after a rotation
            # (journald starts a new user-1000.journal) new entries live in a file it doesn't know.
            # Reopen and look once more.
            self._drop(spec)
            found = self._find(spec, rt, want)
        return found

    @staticmethod
    def _fake_fields(path, rt, want):
        best = None
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if int(ev.get("rt", 0)) != rt:
                        continue
                    msg = str(ev.get("message", "")).encode("utf-8", "replace")[:65536]
                    if msg == want or best is None:
                        best = ev
                        if msg == want:
                            break
        except OSError:
            return None
        if not best:
            return None
        fields = {
            "MESSAGE": str(best.get("message", "")),
            "PRIORITY": str(best.get("prio", 6)),
            "SYSLOG_IDENTIFIER": str(best.get("source", "")),
            "_BOOT_ID": str(best.get("boot_id", "test-boot-1")),
            "_PID": str(best.get("pid", 1000)),
            "_COMM": str(best.get("comm", best.get("source", "test"))),
            "_EXE": str(best.get("exe", "/usr/bin/test")),
            "_UID": str(best.get("uid", os.getuid())),
            "__REALTIME_TIMESTAMP": str(rt),
        }
        for k, v in (best.get("fields") or {}).items():
            fields[k] = v
        return [(k, v if isinstance(v, bytes) else str(v).encode("utf-8", "replace")) for k, v in fields.items()]

    def _drop(self, spec):
        r = self.readers.pop(tuple(spec.files) or spec.flags, None)
        if r is not None:
            try:
                r.close()
            except Exception:
                pass

    def _find(self, spec, rt, want):
        try:
            r = self._reader(spec)
            r.flush_matches()
            r.seek_realtime(rt)
        except Exception:
            return None
        best = None
        # a burst shares one timestamp (journald stamps lines read in one go alike): keep looking
        # through all entries with that time, but give up 2 s past it
        for step in range(50_000):
            if not r._next():
                break
            t = r._get_realtime()
            if t > rt + 2_000_000:
                break
            if t != rt:
                continue
            try:
                m = r._get("MESSAGE")
            except KeyError:
                m = b""
            if m[:65536] == want:
                best = self._all(r)
                break
            if best is None:
                best = self._all(r)
        return best

    @staticmethod
    def _all(r):
        out = []
        for k, v in r._get_all().items():
            for x in (v if isinstance(v, list) else [v]):
                out.append((k, x))
        try:
            out.append(("__CURSOR", r._get_cursor().encode()))
        except Exception:
            pass
        mono = None
        try:
            mono = r._get_monotonic()
        except Exception:
            pass
        if mono is not None:
            out.append(("__MONOTONIC_TIMESTAMP", str(mono[0] if isinstance(mono, tuple) else mono).encode()))
        out.append(("__REALTIME_TIMESTAMP", str(r._get_realtime()).encode()))
        return out


def show_value(v):
    """Text for a field value; binary or non-UTF-8 values are shown safely."""
    if isinstance(v, str):
        return v
    try:
        s = v.decode("utf-8")
    except UnicodeDecodeError:
        s = None
    if s is not None and all(c >= " " or c in "\t\n\r" for c in s):
        return s
    if s is None:
        printable = sum(32 <= b < 127 or b in (9, 10, 13) for b in v)
        if v and printable / len(v) > 0.85:
            return v.decode("utf-8", "replace") + "   [not valid UTF-8]"
    hexs = v[:64].hex(" ")
    return f"[{len(v)} bytes of binary data] {hexs}{' ...' if len(v) > 64 else ''}"


def catalog_text(message_id):
    try:
        from systemd import id128
        return id128.get_catalog(message_id) if hasattr(id128, "get_catalog") else None
    except Exception:
        return None


# ---------------------------------------------------------------- export


def fmt_time(usec):
    """Short date + time with seconds in the Region's date format."""
    if not usec:
        return ""
    t = usec / 1e6
    return f"{fmt.date(t)} {fmt.time(t, long=True)}"


def fmt_short(usec):
    """Short date + time without seconds."""
    t = usec / 1e6
    return f"{fmt.date(t)} {fmt.time(t)}"


def export(store, rows, path, fmt, log_name=""):
    """Save rows (display order).  fmt 'csv' or 'txt' (tab separated, like Event Viewer's .txt)."""
    head = ["Level", "Date and Time", "Source", "Event ID", "Task Category", "User", "Message"]
    with open(path, "w", encoding="utf-8", newline="") as f:
        if fmt == "csv":
            w = csv.writer(f)
            w.writerow(head)
            for i in rows:
                w.writerow([LEVEL_NAMES[store.level(i)], fmt_time(store.rt[i]), store.source(i), store.eid[i],
                            store.category(i), user_name(store.uid[i]), store.message(i)])
        else:
            f.write("\t".join(head) + "\n")
            for i in rows:
                msg = store.message(i).replace("\r", "")
                f.write("\t".join([LEVEL_NAMES[store.level(i)], fmt_time(store.rt[i]), store.source(i),
                                   str(store.eid[i]), store.category(i), user_name(store.uid[i]),
                                   '"' + msg.replace('"', '""') + '"' if ("\n" in msg or "\t" in msg) else msg])
                        + "\n")
    return len(rows)


def journal_size(spec):
    """(bytes on disk, file count, newest mtime, oldest ctime) of the journal files a log reads."""
    if spec.kind == "setup":
        files = _log_files("/var/log/apt/history.log") + _log_files("/var/log/dpkg.log")
    elif spec.kind == "crashes":
        files = _coredump_files(_test_env_path("EVENTVIEWER_COREDUMP_DIR") or "/var/lib/systemd/coredump")
    elif spec.files:
        files = list(spec.files)
    else:
        pats = []
        for base in ("/var/log/journal/*/", "/run/log/journal/*/"):
            if spec.flags & CURRENT_USER:
                pats.append(base + f"user-{os.getuid()}*.journal*")
            elif spec.flags & SYSTEM:
                pats.append(base + "system*.journal*")
            else:
                pats.append(base + "*.journal*")
        files = [f for p in pats for f in glob.glob(p)]
    size, newest, oldest = 0, 0, 0
    for f in files:
        try:
            st = os.stat(f)
        except OSError:
            continue
        size += st.st_blocks * 512
        newest = max(newest, st.st_mtime)
        oldest = st.st_mtime if not oldest else min(oldest, st.st_mtime)
    return size, len(files), newest, oldest


def journald_max_use():
    val = None
    for path in ["/etc/systemd/journald.conf"] + sorted(glob.glob("/etc/systemd/journald.conf.d/*.conf")):
        try:
            for line in open(path, encoding="utf-8", errors="replace"):
                line = line.strip()
                if line.startswith("SystemMaxUse="):
                    val = line.split("=", 1)[1].strip()
        except OSError:
            pass
    return val or "default (10% of the file system, at most 4 GiB)"
