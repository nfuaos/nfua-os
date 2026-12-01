#!/usr/bin/env python3
"""Search's indexer: the low-priority worker process that keeps index.db / content.db true.

Started and supervised by searchd (never run by hand, except `indexer.py --once` in tests).
It only ever READS the indexed folders (listing, lstat, read-only opens); the only files it
writes are its own two databases and a status file.

Three threads, each with its own SQLite connection:
  main      inotify events (applied at once, even while paused) + scanning of local drives
  network   scanning of network shares (a hung server can only stall this thread)
  content   reads the text of documents, keeps the typo dictionary fresh

Scanning is "reconcile a folder": list it, compare with what the index holds for it, write the
difference.  A first scan, the catch-up after a start, the nightly re-check and the repair after
an event storm are all the same code, so an interrupted run is simply continued by the next one.
"""
import collections
import errno
import json
import os
import select
import signal
import socket
import sqlite3
import stat
import sys
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

import config as C          # noqa: E402
import db                   # noqa: E402
import extract              # noqa: E402
import inotify as ino       # noqa: E402
import jlog                 # noqa: E402
import sysmon               # noqa: E402
from textutil import name_text   # noqa: E402

F_DIR, F_HIDDEN, F_LINK, F_SECRET, F_SKIPPED = db.F_DIR, db.F_HIDDEN, db.F_LINK, db.F_SECRET, db.F_SKIPPED
F_PRIVATE = db.F_PRIVATE
GONE_ERRNOS = (errno.ENOENT, errno.ENOTDIR)
MARKERS = {"CACHEDIR.TAG", ".nosearch", ".noindex", "drive_c", "system.reg", "user.reg", "Cookies", "Local State",
           "Preferences", "cookies.sqlite", "Login Data"}
DENIED_ERRNOS = (errno.EACCES, errno.EPERM, errno.ELOOP, errno.ENAMETOOLONG)


def low_priority():
    """This thread: lowest CPU priority, batch scheduling, idle I/O class."""
    try:
        os.setpriority(os.PRIO_PROCESS, 0, 19)
    except OSError:
        pass
    try:
        os.sched_setscheduler(0, os.SCHED_BATCH, os.sched_param(0))
    except (OSError, AttributeError):
        pass
    try:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        libc.syscall(251, 1, 0, 3 << 13)          # ioprio_set(IOPRIO_WHO_PROCESS, this thread, IDLE)
    except Exception:
        pass


def trim_memory():
    """Give freed heap back to the system (glibc keeps it otherwise after reading many documents)."""
    try:
        import ctypes
        import gc
        gc.collect()
        ctypes.CDLL(None).malloc_trim(0)
    except Exception:
        pass


def encodable(name):
    if name.isascii():
        return True
    try:
        name.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


class RootGone(Exception):
    """The drive / share a scan was walking is no longer there."""


class Root:
    """One indexed location while the indexer runs."""

    def __init__(self, path):
        self.path = path
        self.prefix = path.rstrip("/") + "/"
        self.id = 0
        self.eid = 0
        self.fstype = ""
        self.network = False
        self.dev = None
        self.content = True
        self.online = False
        self.modes = True                # permission bits mean something on this file system
        self.state = db.R_NEW
        self.last_full = 0.0
        self.last_quick = 0.0
        self.errors = 0

    def holds(self, path):
        return path == self.path or path.startswith(self.prefix)


# ============================================================================================ store

class Store:
    """Write access to index.db for one thread."""

    def __init__(self, conn):
        self.c = conn
        self.paths = {}
        self.in_tx = False
        self.tx_started = 0.0
        self.changes = 0            # rows written since the counter was last read (status)
        self.names_added = 0
        self.entries_delta = 0
        self.pending_delta = 0
        self._tx_entries = 0
        self._tx_pending = 0
        self._tx_counted_entries = 0
        self._tx_counted_pending = 0

    # ---- transactions
    def begin(self):
        if not self.in_tx:
            self.c.execute("BEGIN IMMEDIATE")
            self.in_tx = True
            self.tx_started = time.monotonic()

    def mark_counted(self):
        """Record uncommitted deltas already observed by a direct SELECT count(*) on self.c."""
        if self.in_tx:
            self._tx_counted_entries = self._tx_entries
            self._tx_counted_pending = self._tx_pending

    def commit(self):
        if self.in_tx:
            self.c.execute("COMMIT")
            self.in_tx = False
            self.tx_started = 0.0
            self.entries_delta += self._tx_entries - self._tx_counted_entries
            self.pending_delta += self._tx_pending - self._tx_counted_pending
            self._tx_entries = 0
            self._tx_pending = 0
            self._tx_counted_entries = 0
            self._tx_counted_pending = 0

    def commit_if_due(self, interval=30.0):
        if self.in_tx and time.monotonic() - self.tx_started >= interval:
            self.commit()

    def rollback(self):
        if self.in_tx:
            try:
                self.c.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            self.in_tx = False
            self.tx_started = 0.0
            self._tx_entries = 0
            self._tx_pending = 0
            self._tx_counted_entries = 0
            self._tx_counted_pending = 0
            self.paths.clear()

    # ---- reading
    def path_of(self, eid):
        p = self.paths.get(eid)
        if p is None:
            row = self.c.execute("SELECT parent, name FROM entries WHERE id=?", (eid,)).fetchone()
            if row is None:
                return None
            parent, name = row
            if parent == 0:
                p = name
            else:
                pp = self.path_of(parent)
                if pp is None:
                    return None
                p = pp.rstrip("/") + "/" + name
            if len(self.paths) > 30000:
                self.paths.clear()
            self.paths[eid] = p
        return p

    def children(self, pid):
        return {r[1]: (r[0], r[2], r[3], r[4], r[5]) for r in self.c.execute(
            "SELECT id, name, flags, size, mtime, cstate FROM entries WHERE parent=?", (pid,))}

    def subdirs(self, pid):
        return self.c.execute("SELECT id, name, flags FROM entries WHERE parent=? AND (flags & 1)", (pid,)).fetchall()

    def lookup(self, pid, name):
        return self.c.execute("SELECT id, flags, size, mtime, cstate FROM entries WHERE parent=? AND name=?",
                              (pid, name)).fetchone()

    def row(self, eid):
        return self.c.execute("SELECT id, parent, name, flags, size, mtime, cstate FROM entries WHERE id=?",
                              (eid,)).fetchone()

    # ---- writing
    def _track_cstate(self, old_cstate, new_cstate):
        if old_cstate is None or old_cstate == new_cstate:
            return
        if old_cstate == db.C_PENDING:
            self._tx_pending -= 1
        elif new_cstate == db.C_PENDING:
            self._tx_pending += 1

    def insert(self, pid, name, flags, kind, size, mtime, cstate):
        cur = self.c.execute("INSERT INTO entries(parent, name, flags, kind, size, mtime, cstate) VALUES(?,?,?,?,?,?,?)",
                             (pid, name, flags, kind, size, mtime, cstate))
        eid = cur.lastrowid
        self.c.execute("INSERT INTO nfts(rowid, nm) VALUES(?,?)", (eid, name_text(name)))
        self.changes += 1
        self.names_added += 1
        self._tx_entries += 1
        if cstate == db.C_PENDING:
            self._tx_pending += 1
        return eid

    def update(self, eid, flags, kind, size, mtime, cstate, old_cstate=None):
        self.c.execute("UPDATE entries SET flags=?, kind=?, size=?, mtime=?, cstate=? WHERE id=?",
                       (flags, kind, size, mtime, cstate, eid))
        self.changes += 1
        self._track_cstate(old_cstate, cstate)

    def set_dir(self, eid, flags, mtime):
        self.c.execute("UPDATE entries SET flags=?, mtime=? WHERE id=?", (flags, mtime, eid))

    def rename(self, eid, pid, name, flags, kind, cstate, old_cstate=None):
        self.c.execute("UPDATE entries SET parent=?, name=?, flags=?, kind=?, cstate=? WHERE id=?",
                       (pid, name, flags, kind, cstate, eid))
        self.c.execute("INSERT OR REPLACE INTO nfts(rowid, nm) VALUES(?,?)", (eid, name_text(name)))
        self.changes += 1
        self.names_added += 1
        self._track_cstate(old_cstate, cstate)
        if flags & F_DIR:
            self.dirs_changed()

    def dirs_changed(self):
        """A folder was renamed, moved or removed: cached paths (here and in searchd) are stale."""
        self.paths.clear()
        self.c.execute("UPDATE meta SET v = v + 1 WHERE k='dirgen'")

    def gone(self, eid):
        self.c.execute("INSERT OR IGNORE INTO gone(id) VALUES(?)", (eid,))

    def delete_subtree(self, eid):
        """Remove an entry and everything below it.  Returns the ids of the folders removed."""
        rows = self.c.execute(
            "WITH RECURSIVE t(id, flags, cstate) AS (SELECT id, flags, cstate FROM entries WHERE id=? "
            "UNION ALL SELECT e.id, e.flags, e.cstate FROM entries e JOIN t ON e.parent = t.id WHERE t.flags & 1) "
            "SELECT id, flags, cstate FROM t", (eid,)).fetchall()
        if not rows:
            return []
        dirs = [r[0] for r in rows if r[1] & F_DIR]
        rows.reverse()                                       # children before their parents
        # a huge tree goes in pieces so other writers are never locked out for long; every piece
        # leaves a smaller but whole tree behind, so an interruption is continued by the next scan
        for i in range(0, len(rows), 8000):
            part = rows[i:i + 8000]
            ids = [(r[0],) for r in part]
            gone = [(r[0],) for r in part if r[2] == db.C_DONE]
            self.c.executemany("DELETE FROM entries WHERE id=?", ids)
            self.c.executemany("DELETE FROM nfts WHERE rowid=?", ids)
            if gone:
                self.c.executemany("INSERT OR IGNORE INTO gone(id) VALUES(?)", gone)
            self._tx_entries -= len(part)
            self._tx_pending -= sum(1 for r in part if r[2] == db.C_PENDING)
            if i + 8000 < len(rows) and self.in_tx:
                self.commit()
                self.begin()
        self.changes += len(rows)
        if dirs:
            self.dirs_changed()
        return dirs


# ============================================================================================ scanner

class Scanner:
    """Reconciles folders.  `watch(did, path)` is called for every folder walked (may be None)."""

    def __init__(self, store, app, watch=None, unwatch=None):
        self.st = store
        self.app = app
        self.watch = watch
        self.unwatch = unwatch

    # what an index row should hold for a file as it is on disk
    def file_fields(self, name, st, root, path=None, private=False):
        flags = 0
        if name.startswith("."):
            flags |= F_HIDDEN
        link_dir = False
        if stat.S_ISLNK(st.st_mode):
            flags |= F_LINK
            if path is not None and not root.network:
                try:
                    link_dir = os.path.isdir(path)      # a link to a folder is listed as a folder (never walked)
                except OSError:
                    pass
        secret = extract.secret_name(name)
        if not secret and root.modes and self.app.cfg["content"].get("skip_private", True) and \
                (private or not st.st_mode & 0o077):
            secret = True                               # only the owner may read it: never read here either
        if secret:
            flags |= F_SECRET
        size = st.st_size
        cstate = db.C_NONE
        if root.content and not flags & F_LINK:
            if secret:
                cstate = db.C_SECRET
            elif extract.content_type(name, self.app.cfg["content"], size) is not None:
                cstate = db.C_PENDING
        return flags, extract.kind_of(name, link_dir), size, int(st.st_mtime), cstate

    def remove(self, eid):
        dirs = self.st.delete_subtree(eid)
        if dirs and self.unwatch:
            self.unwatch(dirs)

    def root_alive(self, root):
        try:
            return os.stat(root.path).st_dev == root.dev
        except OSError:
            return False

    def collect(self, did, path, root, deep):
        """Read folder metadata and directory listing in memory without holding a SQLite write lock."""
        st = self.st
        try:
            dst = os.lstat(path)
        except OSError as e:
            return ("err", did, path, e)
        if not stat.S_ISDIR(dst.st_mode):
            return ("not_dir", did, path, None)
        if dst.st_dev != root.dev:
            if path == root.path:
                raise RootGone(root.path)
            return ("skip", did, path, None)          # another file system mounted here: not walked
        row = st.row(did)
        if row is None:
            return ("skip", did, path, None)
        dflags = row[3]
        dmtime = int(dst.st_mtime)
        # private = this folder (or one above it) may only be entered by its owner
        private = False
        if root.modes and row[1] != 0:
            prow = st.row(row[1])
            private = bool(prow is not None and prow[3] & F_PRIVATE) or not dst.st_mode & 0o077
        if bool(dflags & F_PRIVATE) != private:
            deep = True                                 # what may be read inside has changed
        if self.watch is not None:
            self.watch(did, path)                       # before listing, so nothing slips in between
        if not deep and row[5] == dmtime and dmtime != 0:
            if dflags & F_SKIPPED:
                return ("subs", did, path, [])
            base = path.rstrip("/") + "/"
            return ("subs", did, path, [(r[0], base + r[1], False) for r in st.subdirs(did) if not r[2] & F_SKIPPED])

        ex = self.app.ex
        base = path.rstrip("/") + "/"
        try:
            with os.scandir(path) as it:
                listing = list(it)
        except OSError as e:
            return ("err", did, path, e)
        names = {de.name for de in listing}
        skipped = ex.dir_marked(names)
        records = []
        if not skipped:
            for de in listing:
                name = de.name
                try:
                    is_dir = de.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if ex.name_excluded(name, is_dir) or ex.path_excluded(base + name) or not encodable(name):
                    continue
                if is_dir:
                    records.append((True, name, None))
                    continue
                try:
                    fst = de.stat(follow_symlinks=False)
                except OSError:
                    continue
                if not (stat.S_ISREG(fst.st_mode) or stat.S_ISLNK(fst.st_mode)):
                    continue                            # pipes, sockets, devices
                records.append((False, name, self.file_fields(name, fst, root, base + name, private)))
        empty_alive = True
        if not listing and not self.root_alive(root):
            empty_alive = False
        return ("dir", did, path, (bool(listing), empty_alive, dmtime, dflags, row[5], private, deep, skipped, records))

    def apply_collected(self, item, root):
        """Apply one collected folder snapshot to SQLite."""
        kind_tag, did, path, payload = item
        if kind_tag == "err":
            return self._failed(did, path, root, payload)
        if kind_tag == "not_dir":
            self.remove(did)
            return []
        if kind_tag == "skip":
            return []
        if kind_tag == "subs":
            return payload

        st = self.st
        has_listing, empty_alive, dmtime, dflags, old_mtime, private, deep, skipped, records = payload
        known = st.children(did)
        if not has_listing and known and not empty_alive:
            raise RootGone(root.path)                   # an unmounted mount point looks like an empty folder
        base = path.rstrip("/") + "/"
        subs = []
        if not skipped:
            for is_dir, name, ffields in records:
                old = known.pop(name, None)
                if is_dir:
                    if old is not None and not old[1] & F_DIR:
                        self.remove(old[0])
                        old = None
                    if old is None:
                        eid = st.insert(did, name, F_DIR | (F_HIDDEN if name.startswith(".") else 0) |
                                        (F_PRIVATE if private else 0), db.K_FOLDER, 0, 0, 0)
                        subs.append((eid, base + name, True))
                    elif not old[1] & F_SKIPPED or deep:
                        subs.append((old[0], base + name, False))
                    continue
                flags, kind, size, mtime, cstate = ffields
                if old is not None and old[1] & F_DIR:
                    self.remove(old[0])
                    old = None
                if old is None:
                    st.insert(did, name, flags, kind, size, mtime, cstate)
                elif old[2] != size or old[3] != mtime or old[1] != flags:
                    if old[4] == db.C_DONE and cstate != db.C_PENDING:
                        st.gone(old[0])
                    st.update(old[0], flags, kind, size, mtime, cstate, old_cstate=old[4])
                elif old[4] != cstate and (cstate in (db.C_NONE, db.C_SECRET) or old[4] in (db.C_NONE, db.C_SECRET)):
                    # same file, but whether its content may be read changed (settings, location switch)
                    if old[4] == db.C_DONE:
                        st.gone(old[0])
                    st.update(old[0], flags, kind, size, mtime, cstate, old_cstate=old[4])
        if known:
            if len(known) >= 50 and not self.root_alive(root):
                raise RootGone(root.path)
            for old in known.values():
                self.remove(old[0])
        # the folder's own time is stored only now that its inside is recorded; a time that is "this
        # very second" could still change without a new value, so it is stored as unknown (0)
        if dmtime >= int(time.time()) - 1:
            dmtime = 0
        nflags = (dflags | F_SKIPPED) if skipped else (dflags & ~F_SKIPPED)
        nflags = (nflags | F_PRIVATE) if private else (nflags & ~F_PRIVATE)
        if nflags != dflags or old_mtime != dmtime:
            st.set_dir(did, nflags, dmtime)
        subs.sort(key=lambda s: (os.path.basename(s[1]).startswith("."), os.path.basename(s[1]).lower()))
        return subs

    def visit(self, did, path, root, deep):
        """Bring folder `did` (at `path`) up to date.  Returns [(child dir id, path, force)] to walk next.
        deep=False: when the folder's own modification time is unchanged only its known sub-folders
        are returned (nothing inside is listed)."""
        return self.apply_collected(self.collect(did, path, root, deep), root)

    def _failed(self, did, path, root, e):
        if not self.root_alive(root):
            raise RootGone(root.path)
        if e.errno in GONE_ERRNOS:
            if path == root.path:
                raise RootGone(root.path)
            self.remove(did)
        elif e.errno in DENIED_ERRNOS:
            pass                                        # kept as a name; nothing inside can be seen
        else:
            root.errors += 1
            if root.errors > 20:
                raise RootGone(root.path)
        return []


class Job:
    def __init__(self, root, mode, why=""):
        self.root = root
        self.mode = mode                 # 'deep' or 'quick'
        self.why = why
        self.queue = collections.deque([(root.eid, root.path, mode == "deep")])
        self.started = time.time()
        self.busy_s = 0.0
        self.dirs = 0


# ============================================================================================ app


class IdSet:
    """A set of folder ids (SQLite row ids, small positive ints) as a bitmap: one bit per id, so even
    a few hundred thousand unwatched folders cost a few hundred KB (a Python set of ints: ~60 bytes
    each, megabytes; the memory cap is exactly when many folders go unwatched)."""
    __slots__ = ("bits", "n")

    def __init__(self):
        self.bits = bytearray()
        self.n = 0

    def add(self, i):
        i = int(i)
        if i < 0:
            return
        byte, bit = i >> 3, 1 << (i & 7)
        if byte >= len(self.bits):
            self.bits.extend(bytes(max(byte + 1 - len(self.bits), len(self.bits) // 2 + 64)))
        if not self.bits[byte] & bit:
            self.bits[byte] |= bit
            self.n += 1

    def discard(self, i):
        i = int(i)
        byte, bit = i >> 3, 1 << (i & 7)
        if 0 <= byte < len(self.bits) and self.bits[byte] & bit:
            self.bits[byte] &= ~bit & 0xff
            self.n -= 1

    def __contains__(self, i):
        byte = int(i) >> 3
        return 0 <= byte < len(self.bits) and bool(self.bits[byte] & (1 << (int(i) & 7)))

    def __len__(self):
        return self.n

    def clear(self):
        self.bits = bytearray()
        self.n = 0

class Indexer:
    CHURN_WINDOW_S = 60.0
    CHURN_THRESHOLD = 4
    CHURN_BACKOFF_MIN_S = 30.0
    CHURN_BACKOFF_MAX_S = 300.0
    COMMIT_INTERVAL_S = 30.0
    OVERFLOW_COOLDOWN_S = 120.0
    PAUSED_DEBOUNCE_S = 2.0

    def __init__(self):
        self.cfg = C.Config()
        jlog.setup(C.NAME + "-indexer", self.cfg["log_level"])
        self.stop = threading.Event()
        self.wake_content = threading.Event()
        self.wake_net = threading.Event()
        self.db_yield = threading.Event()
        self.lock = threading.Lock()                 # roots list / jobs shared between threads
        self.roots = {}                              # path -> Root
        self.ex = C.Excluder(self.cfg)
        self.manual_pause = False
        self.pause_reason = ""
        self.pause_until = 0.0
        self.cpu = sysmon.CpuMeter()
        self.fullscreen = sysmon.Fullscreen()
        self.conn = None
        self.store = None
        self.scanner = None
        self.inotify = None
        self.wd2dir = {}
        self.dir2wd = {}
        self.watch_full = False
        self.unwatched_ids = IdSet()                 # folders with no watch (budget used up), each once
        self.watch_budget = 0
        self.pending = {}                            # (dir id, name) -> first seen (monotonic)
        self.deferred_pending = {}                   # (dir id, name) -> ready_at (monotonic) for churning paths
        self.path_churn = {}                         # (dir id, name) -> (window_start, touch_count, cooldown_s)
        self.throttled_due = set()                   # keys flushed after backoff cooldown
        self.deferred_rescans = set()                # dir ids deferred while paused
        self.moved = {}                              # cookie -> (dir id, name, is_dir)
        self.overflow = False
        self.overflow_at = -1e9
        self.roots_dirty = True
        self.jobs = []                               # local scans, in order
        self.net_jobs = []
        self.events_applied = 0
        self.last_error = ""
        self.status_at = 0.0
        self.status_last = None
        self.entries = 0
        self.entries_at = 0.0
        self.counts_dirty = True
        self.full_count_due = True
        self.changes_seen = 0
        self.was_busy = False
        self.deferred_content = 0
        self.pending_content = 0
        self.content_state = "idle"
        self.started = time.time()
        self.names_dirty = 0
        self.terms_at = 0.0
        self.ctl_buf = b""
        self.maint_day = ""
        self.poke_r, self.poke_w = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        self.status_due = False
        self.hold_until = 0.0                            # work waits for a fresh CPU sample
        self.poll_unwatched_at = 0.0
        self.apply_limits()

    # ------------------------------------------------------------------------------ set-up
    def open(self):
        os.makedirs(C.CACHE_DIR, mode=0o700, exist_ok=True)
        for attempt in (1, 2):
            try:
                self.conn = db.open_index(C.INDEX_DB)
                dirty = db.meta_get(self.conn, "dirty", 0)
                # checked at every start, also after a clean stop: a file damaged while we were down
                # would otherwise be noticed only when something happens to read a broken page
                if not db.quick_check(self.conn, ("nfts",)):
                    raise db.Damaged("index.db failed its integrity check%s"
                                     % (" after an unclean stop" if dirty else ""))
                db.meta_set(self.conn, "dirty", 1)
                break
            except (db.Damaged, sqlite3.DatabaseError) as e:
                jlog.error("index database unusable (%s); moved aside, rebuilding from scratch" % e)
                try:
                    if self.conn is not None:
                        self.conn.close()
                except sqlite3.Error:
                    pass
                self.conn = None
                db.set_aside(C.INDEX_DB)
                db.set_aside(C.CONTENT_DB)          # its row ids belong to the old index
                if attempt == 2:
                    raise
        self.store = Store(self.conn)
        try:
            self.entries = self.conn.execute("SELECT count(*) FROM entries").fetchone()[0]
            self.pending_content = max(
                0, self.conn.execute("SELECT count(*) FROM entries WHERE cstate=1").fetchone()[0] - self.deferred_content
            )
            self.entries_at = time.monotonic()
            self.full_count_due = False
            self.counts_dirty = False
        except sqlite3.Error:
            pass
        if self.cfg["watch"]["enabled"]:
            try:
                self.inotify = ino.Inotify()
            except OSError as e:
                jlog.warning("inotify unavailable (%s): changes are picked up by periodic re-checks only" % e)
        self.watch_budget = min(int(self.cfg["watch"]["max_watches"]), int(ino.kernel_limit() * 0.8))
        self.scanner = Scanner(self.store, self, self.watch_dir if self.inotify else None, self.unwatch_dirs)

    # ------------------------------------------------------------------------------ watches
    @property
    def unwatched(self):
        """Folders the scans met that have no watch (the budget was used up): each counted once, however
        often the 15-minute re-check visits it (Wave B2: before, every visit added one, so the number
        grew by all unwatched folders at each re-check)."""
        return len(self.unwatched_ids)

    def watch_dir(self, did, path):
        if did in self.dir2wd:
            return
        if self.watch_full or len(self.wd2dir) >= self.watch_budget:
            if not self.watch_full:
                self.watch_full = True
                jlog.warning("inotify watch budget used up (%d folders watched); the remaining folders are "
                             "re-checked every 15 minutes instead of live. Raise watch.max_watches or "
                             "fs.inotify.max_user_watches to watch more." % len(self.wd2dir))
            self.unwatched_ids.add(did)
            return
        try:
            wd = self.inotify.add(path)
        except OSError as e:
            if e.errno == errno.ENOSPC:
                self.watch_full = True
                self.unwatched_ids.add(did)
                jlog.warning("the kernel's inotify watch limit is reached (%d watched here); the remaining "
                             "folders are re-checked every 15 minutes instead of live" % len(self.wd2dir))
            return
        old = self.wd2dir.get(wd)
        if old is not None and old != did:
            self.dir2wd.pop(old, None)
        self.wd2dir[wd] = did
        self.dir2wd[did] = wd
        self.unwatched_ids.discard(did)

    def fit_watches(self, budget):
        """A new watch budget from a settings reload (watch.max_watches, the memory cap): watches past
        a smaller budget are removed at once (the newest first: the folders near the top of each
        location keep theirs) and re-checked every 15 minutes like any unwatched folder; a larger
        budget after the old one was used up watches the rest again (a light re-check of the local
        locations sets the watches).  Before (Wave B1 G9) the old watches stayed until a restart and
        a budget once used up stayed "full" for good."""
        old, self.watch_budget = self.watch_budget, budget
        if len(self.wd2dir) > budget:
            drop = sorted(self.wd2dir)[budget:]
            for wd in drop:
                did = self.wd2dir.pop(wd)
                if self.dir2wd.get(did) == wd:
                    del self.dir2wd[did]
                if self.inotify is not None:
                    self.inotify.remove(wd)
                self.unwatched_ids.add(did)
            self.watch_full = True
            self.poll_unwatched_at = time.time()             # they were in step a moment ago (time.time, as the poll)
            jlog.info("watch budget lowered to %d: %d folder watches removed; those folders are re-checked "
                      "every 15 minutes instead of live" % (budget, len(drop)))
        elif self.watch_full and budget > old and len(self.wd2dir) < budget:
            self.watch_full = False
            self.unwatched_ids.clear()
            for r in list(self.roots.values()):
                if r.online and not r.network and r.state == db.R_COMPLETE:
                    self.schedule(r, "quick", "watch budget raised")
            jlog.info("watch budget raised to %d: the folders not watched yet get their watches" % budget)

    def unwatch_dirs(self, dirs):
        for did in dirs:
            self.unwatched_ids.discard(did)          # a folder gone from the index is no unwatched folder
            wd = self.dir2wd.pop(did, None)
            if wd is not None:
                self.wd2dir.pop(wd, None)
                if self.inotify is not None:
                    self.inotify.remove(wd)

    def drop_root_watches(self, root):
        """Forget every watch below an offline root (the kernel already dropped them on unmount)."""
        if not self.dir2wd:
            return
        gone = []
        for did in list(self.dir2wd):
            p = self.store.path_of(did)
            if p is None or root.holds(p):
                gone.append(did)
        self.unwatch_dirs(gone)

    # ------------------------------------------------------------------------------ roots
    def root_of(self, path):
        best = None
        for r in self.roots.values():
            if r.holds(path) and (best is None or len(r.path) > len(best.path)):
                best = r
        return best

    def refresh_roots(self):
        """Match the configured locations against what is mounted now.  Main thread only."""
        self.roots_dirty = False
        cfg, st = self.cfg, self.store
        mounts = sysmon.mounts()
        wanted = []
        for p in cfg.expand_locations():
            if not cfg.location_enabled(p):
                continue
            if any(p != w and (p.startswith(w.rstrip("/") + "/")) for w in wanted):
                continue                                 # inside a location that is already listed
            wanted.append(p)
        self.ex.set_roots(wanted)
        now = time.time()
        changed = False
        try:
            known = {r[1]: r for r in self.conn.execute(
                "SELECT id, path, eid, state, online, last_full, last_quick, last_seen, fstype, network, content, mountpoint "
                "FROM roots")}
            for p in wanted:
                fstype, src = self._fs_of(p, mounts)
                dormant = fstype == "autofs"
                network = fstype in C.NETWORK_FS or dormant or bool(
                    cfg["location_options"].get(p, {}).get("network"))
                is_mount = p in mounts
                row = known.get(p)
                # drives and shares only count while mounted (an unmounted mount point is an empty
                # folder that must not be mistaken for "everything was deleted"); a plain folder
                # such as home always counts
                needs_mount = p.startswith(("/run/media/", "/media/", "/mnt/")) or bool(row and row[11])
                online = (not needs_mount or is_mount) and not dormant
                try:
                    dev = os.stat(p).st_dev if online else None
                except OSError:
                    online, dev = False, None
                root = self.roots.get(p)
                if root is None:
                    root = self.roots[p] = Root(p)
                    changed = True
                if row is None:
                    st.begin()
                    cur = self.conn.execute("INSERT INTO roots(path, fstype, network, state, online, last_seen, mountpoint) "
                                            "VALUES(?,?,?,?,?,?,?)", (p, fstype, int(network), db.R_NEW, int(online), now,
                                                                      int(is_mount)))
                    root.id = cur.lastrowid
                    root.eid = st.insert(0, p, F_DIR, db.K_FOLDER, 0, 0, 0)
                    self.conn.execute("UPDATE roots SET eid=? WHERE id=?", (root.eid, root.id))
                    root.state = db.R_NEW
                else:
                    root.id, root.eid, root.state = row[0], row[2], row[3]
                    root.last_full, root.last_quick = row[5], row[6]
                    if is_mount and not row[11]:
                        st.begin()
                        self.conn.execute("UPDATE roots SET mountpoint=1 WHERE id=?", (root.id,))
                    if st.row(root.eid) is None:         # lost its top entry (should not happen): start over
                        st.begin()
                        root.eid = st.insert(0, p, F_DIR, db.K_FOLDER, 0, 0, 0)
                        self.conn.execute("UPDATE roots SET eid=?, state=? WHERE id=?", (root.eid, db.R_NEW, root.id))
                        root.state = db.R_NEW
                content = cfg.location_content(p, network)
                was_online = root.online
                if dormant and not online:
                    self.wake_net.set()                  # the network thread may wake the share
                root.fstype, root.network, root.content = fstype, network, content
                root.modes = fstype not in C.MODELESS_FS
                if online:
                    root.dev = dev
                root.online = online
                vals = (fstype, int(network), int(online), int(content))
                if row is None or (row[8], row[9], row[4], row[10]) != vals or (online and now - row[7] > 3600):
                    st.begin()
                    self.conn.execute("UPDATE roots SET fstype=?, network=?, online=?, content=?, last_seen=? WHERE id=?",
                                      vals + (now if online else (row[7] if row else now), root.id))
                if online and not was_online:
                    changed = True
                    self.schedule(root, "deep" if root.state != db.R_COMPLETE else "quick", "came online")
                elif not online and was_online:
                    changed = True
                    self._went_offline(root)
            # locations that are no longer wanted: removed from the settings or switched off
            for p, row in known.items():
                if p in wanted:
                    continue
                keep_days = cfg["offline_keep_days"]
                listed = cfg.location_listed(p)
                if listed and cfg.location_enabled(p) and now - row[7] < keep_days * 86400:
                    if row[4]:
                        st.begin()
                        self.conn.execute("UPDATE roots SET online=0 WHERE id=?", (row[0],))
                    r = self.roots.get(p)
                    if r is not None and r.online:
                        r.online = False
                        self._went_offline(r)
                    continue
                jlog.info("location %s is no longer indexed; removing its entries" % p)
                st.begin()
                self.cancel_jobs(p)
                self.scanner.remove(row[2])
                self.conn.execute("DELETE FROM roots WHERE id=?", (row[0],))
                self.roots.pop(p, None)
                changed = True
            if st.in_tx:
                st.commit()
        except BaseException:
            st.rollback()
            raise
        if changed:
            self.wake_net.set()

    def _fs_of(self, path, mounts):
        if path in mounts:
            return mounts[path]
        best = ""
        for mp in mounts:
            if (path == mp or path.startswith(mp.rstrip("/") + "/")) and len(mp) > len(best):
                best = mp
        return mounts.get(best, ("", ""))

    def _went_offline(self, root):
        jlog.info("location %s went offline; its entries are kept and hidden until it is back" % root.path)
        self.cancel_jobs(root.path)
        self.drop_root_watches(root)
        self.pending = {k: v for k, v in self.pending.items() if k[0] in self.dir2wd}

    def root_gone(self, root):
        """A scan found the drive missing."""
        self.store.rollback()
        root.online = False
        try:
            self.conn.execute("UPDATE roots SET online=0 WHERE id=?", (root.id,))
        except sqlite3.Error:
            pass
        self._went_offline(root)
        self.roots_dirty = True

    def cancel_jobs(self, path):
        with self.lock:
            self.jobs = [j for j in self.jobs if j.root.path != path]
            self.net_jobs = [j for j in self.net_jobs if j.root.path != path]

    def schedule(self, root, mode, why=""):
        """Queue a scan of a location unless one of at least that depth is queued already."""
        with self.lock:
            lst = self.net_jobs if root.network else self.jobs
            for j in lst:
                if j.root is root:
                    if mode == "deep" and j.mode != "deep":
                        lst.remove(j)
                        break
                    return
            lst.append(Job(root, mode, why))
            if mode == "deep" and root.state == db.R_NEW:
                root.state = db.R_SCANNING
        if root.network:
            self.wake_net.set()
        jlog.debug("scan queued: %s (%s) %s" % (root.path, mode, why))

    # ------------------------------------------------------------------------------ pause
    def check_pause(self):
        p = self.cfg["pause"]
        reason = ""
        if self.manual_pause:
            reason = "paused by you"
        elif sysmon._gameactive is not None and sysmon._gameactive.is_game_mode_active():
            reason = "a full-screen window is in front (Game Mode)"
        elif p["fullscreen"] and self.fullscreen.active():
            reason = "a full-screen window is in front"
        else:
            cpu = self.cpu.percent()
            if p["cpu_percent"] and cpu > p["cpu_percent"]:
                reason = "the CPU is busy (%d %%)" % cpu
        now = time.monotonic()
        if reason:
            self.pause_reason = reason
            self.pause_until = now + (0 if self.manual_pause else p["resume_after_s"])
            if self.store is not None and self.store.in_tx:
                self.store.commit()
        elif self.pause_reason and now >= self.pause_until:
            self.pause_reason = ""
            self.wake_content.set()                      # the readers sleep while paused: go on now
            self.wake_net.set()
            self._flush_deferred_rescans()

    def _flush_deferred_rescans(self):
        if not self.deferred_rescans:
            return
        dids, self.deferred_rescans = self.deferred_rescans, set()
        for did in dids:
            path = self.store.path_of(did)
            r = self.root_of(path) if path else None
            if r is not None and r.online:
                self.rescan_dir(did, path, r)

    def request_db_yield(self):
        if self.store is not None and self.store.in_tx:
            self.db_yield.set()
            self.poke()

    @property
    def paused(self):
        return bool(self.pause_reason) or time.monotonic() < self.hold_until

    # ------------------------------------------------------------------------------ live events
    def _record_touch(self, key, now, structural=False):
        """Track write frequency per (dir_id, name). Returns True when throttled into backoff."""
        if structural:
            self.path_churn.pop(key, None)
            self.deferred_pending.pop(key, None)
            self.throttled_due.discard(key)
            return False
        rec = self.path_churn.get(key)
        if rec is None or now - rec[0] > self.CHURN_WINDOW_S:
            if len(self.path_churn) > 4096:
                cutoff = now - max(self.CHURN_BACKOFF_MAX_S * 2.0, self.CHURN_WINDOW_S)
                self.path_churn = {k: v for k, v in self.path_churn.items() if v[0] >= cutoff}
            self.path_churn[key] = (now, 1, 0.0)
            self.deferred_pending.pop(key, None)
            self.throttled_due.discard(key)
            return False
        w0, count, cd = rec
        count += 1
        if count <= self.CHURN_THRESHOLD:
            self.path_churn[key] = (w0, count, 0.0)
            return False
        cd = min(self.CHURN_BACKOFF_MAX_S, cd * 2.0) if cd > 0 else self.CHURN_BACKOFF_MIN_S
        self.path_churn[key] = (now, count, cd)
        self.deferred_pending[key] = max(self.deferred_pending.get(key, 0.0), now + cd)
        self.pending.pop(key, None)
        return True

    def _queue_event(self, key, now, seen=None, structural=False):
        if structural:
            self._record_touch(key, now, structural=True)
            if seen is not None:
                seen.add(key)
            self.pending.setdefault(key, now)
            return
        if seen is not None:
            if key in seen:
                return
            seen.add(key)
        if not self._record_touch(key, now):
            self.pending.setdefault(key, now)

    def _drain_deferred(self, now):
        if not self.deferred_pending:
            return
        due = [k for k, ready_at in self.deferred_pending.items() if now >= ready_at]
        for k in due:
            self.deferred_pending.pop(k, None)
            self.throttled_due.add(k)
            self.pending.setdefault(k, now)

    def read_events(self):
        events = self.inotify.read()
        if not events:
            return
        now = time.monotonic()
        seen = set()
        I = ino
        for wd, mask, cookie, name in events:
            if mask & I.IN_Q_OVERFLOW:
                self.overflow = True
                continue
            did = self.wd2dir.get(wd)
            if mask & I.IN_IGNORED:
                if did is not None:
                    self.wd2dir.pop(wd, None)
                    if self.dir2wd.get(did) == wd:
                        del self.dir2wd[did]
                continue
            if did is None:
                continue
            if mask & I.IN_UNMOUNT:
                self.roots_dirty = True
                continue
            if mask & (I.IN_DELETE_SELF | I.IN_MOVE_SELF):
                p = self.store.path_of(did)
                if p is not None and p in self.roots:
                    self.roots_dirty = True
                elif mask & I.IN_MOVE_SELF and p is not None:
                    # moved somewhere we may not be watching: its old place will report the move too,
                    # but if the old parent is unwatched this is the only sign
                    row = self.store.row(did)
                    if row is not None:
                        self._queue_event((row[1], row[2]), now, seen, structural=True)
                continue
            if not name:
                continue
            structural = bool(mask & (I.IN_ISDIR | I.IN_DELETE))
            if mask & I.IN_MOVED_FROM:
                self.moved[cookie] = (did, name, now, structural)
                continue
            if mask & I.IN_MOVED_TO:
                src = self.moved.pop(cookie, None)
                if src is not None:
                    if not structural and (did, name) not in seen:
                        seen.add((did, name))
                        if self._record_touch((did, name), now):
                            self.pending.setdefault((src[0], src[1]), now)
                            continue
                    if self.pending:
                        self.apply_pending()
                    self.store.begin()
                    try:
                        self.apply_move(src[0], src[1], did, name)
                        self.store.commit()
                    except RootGone as e:
                        self._root_gone_path(str(e))
                    except BaseException:
                        self.store.rollback()
                        raise
                    continue
            self._queue_event((did, name), now, seen, structural=structural)
        # moves whose other half never came: the source left the watched area
        for cookie, (did, name, _t, structural) in list(self.moved.items()):
            self._queue_event((did, name), now, seen, structural=structural)
            del self.moved[cookie]

    def _root_gone_path(self, path):
        r = self.roots.get(path)
        if r is not None:
            self.root_gone(r)
        else:
            self.store.rollback()

    def apply_move(self, sdir, sname, ddir, dname):
        st, ex = self.store, self.ex
        row = st.lookup(sdir, sname) if encodable(sname) else None
        if not encodable(dname):
            if row is not None:
                self.scanner.remove(row[0])
            return
        dparent = st.path_of(ddir)
        if dparent is None:
            if row is not None:
                self.scanner.remove(row[0])
            return
        dpath = dparent.rstrip("/") + "/" + dname
        if row is None:                                  # the source was not indexed (temp name...): a new entry
            self.pending.setdefault((ddir, dname), time.monotonic())
            return
        eid, flags = row[0], row[1]
        is_dir = bool(flags & F_DIR)
        root = self.root_of(dpath)
        if root is None or ex.name_excluded(dname, is_dir) or ex.path_excluded(dpath) or not encodable(dname):
            self.scanner.remove(eid)
            return
        other = st.lookup(ddir, dname)
        if other is not None and other[0] != eid:
            self.scanner.remove(other[0])
        self.events_applied += 1
        if is_dir:
            nflags = (flags & ~F_HIDDEN) | (F_HIDDEN if dname.startswith(".") else 0)
            st.rename(eid, ddir, dname, nflags, db.K_FOLDER, 0)
            return
        try:
            fst = os.lstat(dpath)
        except OSError:
            self.scanner.remove(eid)
            return
        drow = st.row(ddir)
        nflags, kind, size, mtime, cstate = self.scanner.file_fields(dname, fst, root, dpath,
                                                                     bool(drow and drow[3] & F_PRIVATE))
        old_c = row[4]
        if cstate == db.C_PENDING and old_c == db.C_DONE and size == row[2] and mtime == row[3]:
            cstate = db.C_DONE                           # same content under a new name: keep its text
        elif old_c == db.C_DONE and cstate != db.C_PENDING:
            st.gone(eid)
        st.rename(eid, ddir, dname, nflags, kind, cstate)
        if size != row[2] or mtime != row[3]:
            st.update(eid, nflags, kind, size, mtime, cstate)
        if cstate == db.C_PENDING:
            self.wake_content.set()

    def apply_pending(self):
        """Bring every path that an event named into line with what is on disk now."""
        pending, self.pending = self.pending, {}
        throttled_due, self.throttled_due = self.throttled_due, set()
        if not pending:
            return
        st, ex, sc = self.store, self.ex, self.scanner
        if len(pending) > 4000:
            # a storm: cheaper and safer to re-list the touched folders than to stat every name
            dirs = {k[0] for k in pending}
            for did in dirs:
                p = st.path_of(did)
                r = self.root_of(p) if p else None
                if r is not None and r.online:
                    if self.pause_reason:
                        self.deferred_rescans.add(did)
                    else:
                        self.rescan_dir(did, p, r)
            return
        woke = False
        try:
            st.begin()
            for (did, name) in pending:
                if not encodable(name):                  # a name that is not valid UTF-8 is never indexed
                    continue
                parent = st.path_of(did)
                if parent is None:
                    continue
                prow = st.row(did)
                if prow is not None and (prow[3] & F_SKIPPED) and name not in MARKERS:
                    continue
                path = parent.rstrip("/") + "/" + name
                root = self.root_of(path)
                if root is None or not root.online:
                    continue
                if name in MARKERS:                      # the folder may have become (or stopped being) a skipped one
                    if self.pause_reason:
                        self.deferred_rescans.add(did)
                    else:
                        self.rescan_dir(did, parent, root)
                try:
                    fst = os.lstat(path)
                except OSError as e:
                    if e.errno not in GONE_ERRNOS:
                        continue
                    fst = None
                row = st.lookup(did, name)
                is_dir = fst is not None and stat.S_ISDIR(fst.st_mode)
                keep = fst is not None and (is_dir or stat.S_ISREG(fst.st_mode) or stat.S_ISLNK(fst.st_mode)) \
                    and not ex.name_excluded(name, is_dir) and not ex.path_excluded(path) and encodable(name)
                if keep and fst.st_dev != root.dev and not is_dir:
                    keep = False
                if not keep:
                    if row is not None:
                        if fst is None and not sc.root_alive(root):
                            raise RootGone(root.path)
                        sc.remove(row[0])
                        self.events_applied += 1
                    continue
                self.events_applied += 1
                if is_dir:
                    if row is not None and not row[1] & F_DIR:
                        sc.remove(row[0])
                        row = None
                    if row is None:
                        eid = st.insert(did, name, F_DIR | (F_HIDDEN if name.startswith(".") else 0), db.K_FOLDER, 0, 0, 0)
                    else:
                        eid = row[0]
                    if self.pause_reason:
                        self.deferred_rescans.add(eid)
                    else:
                        self.rescan_dir(eid, path, root)
                    continue
                flags, kind, size, mtime, cstate = sc.file_fields(name, fst, root, path,
                                                                  bool(prow and prow[3] & F_PRIVATE))
                if (did, name) in throttled_due and cstate == db.C_PENDING:
                    cstate = db.C_NONE
                if row is not None and row[1] & F_DIR:
                    sc.remove(row[0])
                    row = None
                if row is None:
                    st.insert(did, name, flags, kind, size, mtime, cstate)
                elif row[2] != size or row[3] != mtime or row[1] != flags:
                    if row[4] == db.C_DONE and cstate != db.C_PENDING:
                        st.gone(row[0])
                    st.update(row[0], flags, kind, size, mtime, cstate, old_cstate=row[4])
                else:
                    continue
                if cstate == db.C_PENDING:
                    woke = True
            st.commit()
        except RootGone as e:
            self._root_gone_path(str(e))
        except BaseException:
            st.rollback()
            for k, ts in pending.items():
                self.pending.setdefault(k, ts)
            self.throttled_due.update(throttled_due)
            raise
        if woke:
            self.wake_content.set()

    def rescan_dir(self, did, path, root):
        """Re-list one folder (and walk what is new below it) ahead of everything else that is queued."""
        with self.lock:
            for j in self.jobs:
                if j.why == "event" and len(j.queue) == 1 and j.queue[0][0] == did:
                    return
        job = Job(root, "quick", "event")
        job.queue = collections.deque([(did, path, True)])
        with self.lock:
            self.jobs.insert(0, job)

    # ------------------------------------------------------------------------------ scanning
    def next_job(self):
        """The first queued local scan that may run now.  While paused only the startup / mount
        quick catch-up runs (putting live watches in place and picking up offline edits)."""
        with self.lock:
            for j in self.jobs:
                if not self.paused or (j.mode == "quick" and j.why in ("start", "came online")):
                    return j
        return None

    def scan_slice(self, budget):
        """Walk folders of the first runnable local scan for about `budget` seconds."""
        job = self.next_job()
        if job is None:
            return False
        root, st = job.root, self.store
        if not root.online:
            self.cancel_jobs(root.path)
            return True
        t0 = time.monotonic()
        st.begin()
        try:
            if job.dirs == 0 and job.why != "event" and job.mode == "deep":
                self.conn.execute("UPDATE roots SET state=? WHERE id=? AND state<>?",
                                  (db.R_SCANNING, root.id, db.R_COMPLETE))
            event = job.why == "event"
            while job.queue and time.monotonic() - t0 < budget:
                did, path, force = job.queue.popleft()
                subs = self.scanner.visit(did, path, root, job.mode == "deep" or force)
                job.queue.extend([s for s in subs if s[2]] if event else subs)
                job.dirs += 1
            done = not job.queue
            if done and not event:
                self._finish(self.conn, job, root)
            if done or self.db_yield.is_set():
                self.db_yield.clear()
                st.commit()
            else:
                st.commit_if_due(self.COMMIT_INTERVAL_S)
        except RootGone:
            self.root_gone(root)
            return True
        except BaseException:
            st.rollback()
            raise
        job.busy_s += time.monotonic() - t0
        if done:
            with self.lock:
                if job in self.jobs:
                    self.jobs.remove(job)
            self._after_job(job)
        if st.names_added:
            self.names_dirty += st.names_added
            st.names_added = 0
            self.wake_content.set()
        return True

    def _finish(self, conn, job, root):
        now = time.time()
        if job.mode == "deep":
            root.last_full = root.last_quick = now
            root.state = db.R_COMPLETE
            conn.execute("UPDATE roots SET state=?, last_full=?, last_quick=?, scan_s=? WHERE id=?",
                         (db.R_COMPLETE, now, now, job.busy_s, root.id))
        else:
            root.last_quick = now
            conn.execute("UPDATE roots SET last_quick=? WHERE id=?", (now, root.id))

    def _after_job(self, job):
        if job.why == "event":
            return
        jlog.info("%s scan of %s finished: %d folders in %.1f s (%.1f s of work)%s" % (
            job.mode, job.root.path, job.dirs, time.time() - job.started, job.busy_s,
            " [%s]" % job.why if job.why else ""))
        self.full_count_due = True
        self.terms_at = 0                                # the dictionary is refreshed soon
        self.wake_content.set()

    # ------------------------------------------------------------------------------ schedule
    def nightly_due(self, root, now):
        t = self.cfg["nightly"]
        if not t:
            return False
        try:
            hh, mm = (int(x) for x in t.split(":"))
        except ValueError:
            return False
        lt = time.localtime(now)
        today = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hh, mm, 0, 0, 0, -1))
        last_slot = today if now >= today else today - 86400
        if root.network:
            deep_every = max(1, self.cfg["network_deep_days"]) * 86400
            if root.last_full and now - root.last_full < deep_every:
                return "quick" if root.last_quick < last_slot else False
        return "deep" if root.last_full < last_slot else False

    def tick_schedule(self):
        now = time.time()
        if now - self.started < 120:                     # let the login settle first
            return
        for root in list(self.roots.values()):
            if not root.online or root.state != db.R_COMPLETE:
                continue
            due = self.nightly_due(root, now)
            if due:
                self.schedule(root, due, "nightly re-check")
        if (self.watch_full or self.inotify is None) and now - self.poll_unwatched_at > 900:
            self.poll_unwatched_at = now
            for root in list(self.roots.values()):
                if root.online and not root.network and root.state == db.R_COMPLETE:
                    self.schedule(root, "quick", "unwatched folders")
        day = time.strftime("%Y-%m-%d")
        if self.maint_day != day and not self.jobs and not self.paused and time.localtime(now).tm_hour >= 4:
            self.maint_day = day
            self.maintenance()

    def maintenance(self):
        """Daily housekeeping of index.db (content.db is kept by the content thread)."""
        try:
            last = float(db.meta_get(self.conn, "maintained", 0) or 0)
            if time.time() - last < 20 * 3600:
                return
            t0 = time.monotonic()
            self.conn.execute("INSERT INTO nfts(nfts, rank) VALUES('merge', 200)")
            self.conn.execute("PRAGMA optimize")
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            week = float(db.meta_get(self.conn, "checked", 0) or 0)
            if time.time() - week > 7 * 86400:
                ok = db.quick_check(self.conn, ("nfts",))
                db.meta_set(self.conn, "checked", time.time())
                if not ok:
                    jlog.error("weekly integrity check of index.db failed; rebuilding the index")
                    self.rebuild()
                    return
            db.meta_set(self.conn, "maintained", time.time())
            jlog.info("index maintenance done in %.1f s" % (time.monotonic() - t0))
        except sqlite3.Error as e:
            jlog.warning("index maintenance failed: %s" % e)

    def rebuild(self):
        """Throw the index away and start again (exit code 75 asks searchd to restart us)."""
        self.stop.set()
        try:
            self.conn.close()
        except sqlite3.Error:
            pass
        db.set_aside(C.INDEX_DB)
        db.set_aside(C.CONTENT_DB)
        for p in (C.INDEX_DB + ".damaged", C.CONTENT_DB + ".damaged"):
            for s in ("", "-wal", "-shm"):
                try:
                    os.unlink(p + s)
                except OSError:
                    pass
        os._exit(75)

    # ------------------------------------------------------------------------------ control
    def read_control(self):
        try:
            data = os.read(0, 65536)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            self.stop.set()                              # searchd is gone
            return
        self.ctl_buf += data
        while b"\n" in self.ctl_buf:
            line, self.ctl_buf = self.ctl_buf.split(b"\n", 1)
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            cmd = msg.get("cmd")
            if cmd == "quit":
                self.stop.set()
            elif cmd == "pause":
                self.manual_pause = bool(msg.get("on"))
                self.check_pause()
            elif cmd == "rescan":
                path = msg.get("path")
                for r in list(self.roots.values()):
                    if r.online and (not path or r.holds(path) or path == r.path):
                        self.schedule(r, "deep" if msg.get("deep", True) else "quick", "asked")
            elif cmd == "check":
                self.check_path(msg.get("path") or "")
            elif cmd == "rebuild":
                jlog.info("rebuild of the index asked for")
                self.rebuild()
            elif cmd == "reload":
                self.reload_config()

    def check_path(self, path):
        """A client found `path` stale (or missing from results): re-list its folder now."""
        parent = os.path.dirname(path.rstrip("/"))
        root = self.root_of(parent)
        if root is None or not root.online:
            return
        did = self.dir_id(parent, root)
        if did is not None:
            self.rescan_dir(did, parent, root)

    def dir_id(self, path, root):
        """Index id of a folder path, or None when it is not indexed."""
        cur = root.eid
        rel = path[len(root.path):].strip("/")
        if rel:
            for part in rel.split("/"):
                row = self.store.lookup(cur, part)
                if row is None or not row[1] & F_DIR:
                    return None
                cur = row[0]
        return cur

    def apply_limits(self):
        """The memory limits in force (config.LIMITS: today's values unless the Low-RAM memory cap
        is on) for new database connections, the writer's page cache and the text extractors."""
        db.configure(self.cfg.limits)
        extract.configure(self.cfg.limits)
        if self.conn is not None:
            try:
                self.conn.execute("PRAGMA cache_size=%d" % -db.cache_kb(False, True))
            except sqlite3.Error:
                pass

    def reload_config(self):
        old = self.cfg.data
        was = self.cfg.cap["on"]
        self.cfg.load()
        if self.cfg.error:
            jlog.warning("config.json cannot be read, %s: %s" % (self.cfg.fallback, self.cfg.error))
        self.apply_limits()
        if self.cfg.cap["on"] != was:
            jlog.info("memory cap %s: %s" % ("on" if self.cfg.cap["on"] else "off", self.cfg.cap["why"]))
        new = self.cfg.data
        self.ex = C.Excluder(self.cfg, [r.path for r in self.roots.values()])
        self.fit_watches(min(int(new["watch"]["max_watches"]), int(ino.kernel_limit() * 0.8)))
        rules = ("exclude_names", "exclude_files", "exclude_paths", "skip_wine_prefixes", "skip_marked",
                 "skip_browser_profiles",
                 "index_hidden", "content", "location_options", "locations")
        self.roots_dirty = True
        if any(old.get(k) != new.get(k) for k in rules):
            self.refresh_roots()
            for r in list(self.roots.values()):
                if r.online:
                    self.schedule(r, "deep", "settings changed")
        jlog.info("settings reloaded")

    # ------------------------------------------------------------------------------ status
    def poke(self):
        """Wake the main loop (from another thread)."""
        try:
            os.write(self.poke_w, b"x")
        except OSError:
            pass

    def busy_elsewhere(self):
        """Work the main loop does not run itself but reports on: share scans, file contents."""
        return bool(self.net_jobs or (self.pending_content and self.cfg["content"]["enabled"]))

    def write_status(self, force=False):
        now = time.monotonic()
        busy = bool(self.jobs or self.net_jobs or self.pending or self.overflow)
        if busy != self.was_busy:
            self.was_busy = busy                         # going busy / idle is reported at once
            force = True
        if not force and now - self.status_at < 1.0:
            self.status_due = True                       # written at the next pass (within 1 s)
            return
        self.status_due = False
        self.status_at = now
        with self.lock:
            jobs = [(j.root.path, j.mode, len(j.queue), j.dirs) for j in self.jobs if j.why != "event"]
            jobs += [(j.root.path, j.mode, len(j.queue), j.dirs) for j in self.net_jobs]
        if self.store.entries_delta or self.store.pending_delta:
            self.entries = max(0, self.entries + self.store.entries_delta)
            self.pending_content = max(0, self.pending_content + self.store.pending_delta)
            self.store.entries_delta = 0
            self.store.pending_delta = 0
        if self.store.changes != self.changes_seen:
            self.changes_seen = self.store.changes
            self.counts_dirty = True
        need_periodic = now - self.entries_at > 60 and (
            self.counts_dirty or self.content_state != "idle" or self.pending_content > 0
        )
        if self.full_count_due or need_periodic:
            self.full_count_due = False
            self.counts_dirty = bool(jobs)
            self.entries_at = now
            try:
                self.entries = self.conn.execute("SELECT count(*) FROM entries").fetchone()[0]
                n = self.conn.execute("SELECT count(*) FROM entries WHERE cstate=1").fetchone()[0]
                self.pending_content = max(0, n - self.deferred_content)     # files of drives that are away wait
                self.store.mark_counted()
                self.store.entries_delta = 0
                self.store.pending_delta = 0
            except sqlite3.Error:
                pass
        else:
            self.counts_dirty = bool(jobs)
        if self.paused and (jobs or self.pending_content):
            state = "paused"
        elif jobs:
            state = "indexing"
        elif busy:
            state = "updating"                           # live changes are being applied
        elif self.pending_content and self.cfg["content"]["enabled"]:
            state = "reading contents"
        else:
            state = "idle"
        status = {
            "pid": os.getpid(), "state": state, "paused": self.pause_reason, "manual_pause": self.manual_pause,
            "entries": self.entries, "pending_content": self.pending_content,
            "jobs": [{"path": j[0], "mode": j[1], "left": j[2], "done": j[3]} for j in jobs],
            "roots": [{"path": r.path, "online": r.online, "network": r.network, "fstype": r.fstype,
                       "state": ["new", "scanning", "complete"][r.state], "content": r.content,
                       "last_full": r.last_full, "last_quick": r.last_quick} for r in self.roots.values()],
            "watches": len(self.wd2dir), "watch_budget": self.watch_budget, "unwatched": self.unwatched,
            "watch_full": self.watch_full, "events": self.events_applied, "started": self.started,
            "content": self.content_state, "error": self.last_error, "memory_cap": self.cfg.cap["on"],
        }
        key = json.dumps(status, sort_keys=True)
        if key == self.status_last:
            return
        self.status_last = key
        status["time"] = time.time()
        tmp = C.STATUS_FILE + ".tmp"
        try:
            with open(tmp, "w") as f:
                json.dump(status, f)
            os.replace(tmp, C.STATUS_FILE)
        except OSError:
            pass

    # ------------------------------------------------------------------------------ main loop
    def run(self):
        low_priority()
        self.open()
        os.set_blocking(0, False)
        self.refresh_roots()
        for r in self.roots.values():
            if r.online and not any(j.root is r for j in self.jobs + self.net_jobs):
                self.schedule(r, "deep" if r.state != db.R_COMPLETE else "quick", "start")
        threads = [NetworkThread(self), ContentThread(self)]
        for t in threads:
            t.start()
        poller = select.poll()
        poller.register(0, select.POLLIN | select.POLLHUP)
        if self.inotify is not None:
            poller.register(self.inotify.fileno(), select.POLLIN)
        try:
            mfd = os.open("/proc/self/mountinfo", os.O_RDONLY)
            poller.register(mfd, select.POLLPRI | select.POLLERR)
        except OSError:
            mfd = -1
        # other threads (content, network) and signals wake this loop through a pipe, so it can
        # sleep for a minute while nothing happens instead of ticking every second
        poller.register(self.poke_r, select.POLLIN)
        signal.set_wakeup_fd(self.poke_w)
        debounce = self.cfg["watch"]["debounce_ms"] / 1000.0
        t_pause = t_roots = t_sched = t_cfg = 0.0
        was_active = False
        jlog.info("indexer started: %d locations, %d watches allowed%s" % (
            len(self.roots), self.watch_budget, "; memory cap on: " + self.cfg.cap["why"] if self.cfg.cap["on"] else ""))
        while not self.stop.is_set():
            debounce = self.cfg["watch"]["debounce_ms"] / 1000.0     # also after a "reload"
            eff_debounce = max(debounce, self.PAUSED_DEBOUNCE_S) if self.paused else debounce
            work = self.next_job() is not None
            now_t = time.monotonic()
            next_def = min(self.deferred_pending.values()) if self.deferred_pending else None
            if self.pending:
                first = min(self.pending.values())
                timeout = max(0.0, first + eff_debounce - now_t)
                if work:
                    timeout = 0
            elif work:
                timeout = 0
            elif self.paused:
                timeout = 3.0
                if self.hold_until > now_t:
                    timeout = max(0.05, self.hold_until - now_t + 0.01)
            elif self.busy_elsewhere() or self.status_due or self.counts_dirty:
                timeout = 1.0                            # content / share scans run, a pause may end
                if next_def is not None:
                    timeout = min(timeout, max(0.05, next_def - now_t))
                if self.hold_until > now_t:
                    timeout = max(0.05, self.hold_until - now_t + 0.01)
            else:
                # idle: only the slow chores are due (locations 30 s, schedule and config fallback 60 s)
                next_due = min(t_sched + 60, t_roots + 30, t_cfg + 60)
                if next_def is not None:
                    next_due = min(next_due, next_def)
                timeout = max(0.05, next_due - now_t)
            if self.store.in_tx and (timeout > 0 or self.db_yield.is_set()):
                self.db_yield.clear()
                self.store.commit()
            try:
                ready = poller.poll(int(timeout * 1000))
            except InterruptedError:
                ready = []
            for fd, ev in ready:
                if fd == self.poke_r:
                    try:
                        while os.read(self.poke_r, 512):
                            pass
                    except OSError:
                        pass
                elif fd == 0:
                    self.read_control()
                elif fd == mfd:
                    self.roots_dirty = True
                    os.lseek(mfd, 0, os.SEEK_SET)
                    os.read(mfd, 1)
                elif self.inotify is not None and fd == self.inotify.fileno():
                    self.read_events()
            now = time.monotonic()
            try:
                # the busy-CPU / full-screen check costs a wake-up, so it runs only while there is
                # something to do (or a pause to end): at once on the first pass with work after a
                # quiet spell (before that work starts), then every 3 s
                active = bool(self.pending or self.next_job() is not None or self.busy_elsewhere() or self.paused)
                if active and (not was_active or now - t_pause > 3):
                    fresh = not was_active or now - t_pause > 4.5
                    t_pause = now
                    self.check_pause()                   # full screen now; the CPU figure may be old
                    if fresh and not self.paused and self.cfg["pause"]["cpu_percent"]:
                        # the CPU meter's last reading is from before the quiet spell and its average
                        # would hide a busy CPU: work waits for a fresh 0.5 s sample (file names do
                        # not wait: live events run while paused)
                        self.hold_until = now + 0.5
                        t_pause = now - 2.5
                was_active = active
                self._drain_deferred(now)
                eff_debounce = max(debounce, self.PAUSED_DEBOUNCE_S) if self.paused else debounce
                if self.pending and now - min(self.pending.values()) >= eff_debounce:
                    self.apply_pending()
                if self.overflow and not self.paused and now - self.overflow_at >= self.OVERFLOW_COOLDOWN_S:
                    self.overflow = False
                    self.overflow_at = now
                    jlog.warning("inotify queue overflowed (a burst of changes); re-checking every location")
                    for r in list(self.roots.values()):
                        if r.online and not r.network:
                            self.schedule(r, "quick", "event overflow")
                if self.deferred_rescans and not self.paused:
                    self._flush_deferred_rescans()
                # mounts are seen at once (mountinfo); a location folder that comes back without a
                # mount (renamed back, made again) is found by this re-check
                if self.roots_dirty or now - t_roots > 30:
                    t_roots = now
                    self.refresh_roots()
                if now - t_cfg > 60:                     # searchd sends "reload" at once; this is a fallback
                    t_cfg = now
                    if self.cfg.changed_on_disk():
                        self.reload_config()
                        debounce = self.cfg["watch"]["debounce_ms"] / 1000.0
                if now - t_sched > 60:
                    t_sched = now
                    self.tick_schedule()
                if self.db_yield.is_set():
                    self.db_yield.clear()
                    if self.store.in_tx:
                        self.store.commit()
                if self.jobs:
                    self.scan_slice(0.05)
                if self.store.in_tx and (self.paused or not self.jobs):
                    self.store.commit()
            except sqlite3.DatabaseError as e:
                self.store.rollback()
                self.full_count_due = True
                msg = str(e)
                if "malformed" in msg or "not a database" in msg or "corrupt" in msg:
                    jlog.error("index.db is damaged (%s); rebuilding the index" % msg)
                    self.rebuild()
                self.last_error = msg
                jlog.warning("database error: %s" % msg)
                time.sleep(0.5)
            except Exception:
                self.store.rollback()
                jlog.exception("indexer step failed")
                self.last_error = "internal error (see the journal)"
                time.sleep(0.5)
            self.write_status()
        # ---- clean stop
        self.wake_content.set()
        self.wake_net.set()
        for t in threads:
            t.join(3)
        try:
            if self.store.in_tx:
                self.store.commit()
            else:
                self.store.rollback()
            db.meta_set(self.conn, "dirty", 0)
            self.conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
            self.conn.close()
        except sqlite3.Error:
            pass
        try:
            os.unlink(C.STATUS_FILE)
        except OSError:
            pass
        jlog.info("indexer stopped")


# ============================================================================================ network

class NetworkThread(threading.Thread):
    """Scans network shares with its own database connection, gently, and never blocks the rest."""

    def __init__(self, app):
        super().__init__(name="network", daemon=True)
        self.app = app
        self.recheck_at = 0.0
        self.wake_tried = {}

    def run(self):
        low_priority()
        app = self.app
        try:
            conn = db.connect(C.INDEX_DB)
        except sqlite3.Error:
            return
        store = Store(conn)
        scanner = Scanner(store, app)
        while not app.stop.is_set():
            try:
                self.wake_dormant()
                job = None
                with app.lock:
                    if app.net_jobs:
                        job = app.net_jobs[0]
                if job is None or app.paused:
                    if store.in_tx:
                        store.commit()
                    app.wake_net.wait(60 if job is None else 2)   # its chores are due every 10 min
                    app.wake_net.clear()
                    self.periodic()
                    continue
                self.slice(job, store, scanner, conn)
            except sqlite3.Error as e:
                store.rollback()
                jlog.warning("network scan: database error: %s" % e)
                app.stop.wait(2)
            except Exception:
                store.rollback()
                jlog.exception("network scan failed")
                app.stop.wait(5)
        try:
            if store.in_tx:
                store.commit()
            conn.close()
        except sqlite3.Error:
            pass

    def periodic(self):
        """Shares have no live events: a light re-check every few hours."""
        app = self.app
        now = time.time()
        if now - self.recheck_at < 600:
            return
        self.recheck_at = now
        hours = app.cfg.get("network_quick_hours", 6)
        for r in list(app.roots.values()):
            if r.network and r.online and r.state == db.R_COMPLETE and hours and now - r.last_quick > hours * 3600:
                app.schedule(r, "quick", "periodic share re-check")

    def wake_dormant(self):
        """An automount point whose share is not mounted: mount it by touching it, but only after
        the server answered on the SMB port (so a switched-off server costs nothing and logs nothing)."""
        app = self.app
        now = time.monotonic()
        mounts = None
        for r in list(app.roots.values()):
            if r.online or r.fstype != "autofs":
                continue
            if now - self.wake_tried.get(r.path, -1e9) < 600:
                continue
            self.wake_tried[r.path] = now
            if mounts is None:
                mounts = sysmon.fstab_sources()
            src = mounts.get(r.path, ("", ""))[1]
            host = src[2:].split("/", 1)[0] if src.startswith("//") else src.split(":", 1)[0] if ":" in src else ""
            if not host:
                continue
            port = 445 if src.startswith("//") else 2049
            try:
                socket.create_connection((host, port), timeout=1.5).close()
            except OSError:
                continue
            t = threading.Thread(target=lambda p=r.path: os.path.isdir(p) and os.listdir(p)[:1], daemon=True)
            t.start()
            t.join(15)
            app.roots_dirty = True

    def slice(self, job, store, scanner, conn):
        app, root = self.app, job.root
        if not root.online:
            app.cancel_jobs(root.path)
            return
        t0 = time.monotonic()
        collected = []
        dirs = 0
        done = False
        try:
            # Crawl and stat SMB shares outside any SQLite write transaction so slow network I/O
            # never blocks main-thread live events or ContentThread past busy_timeout.
            while job.queue and time.monotonic() - t0 < 0.25 and not app.stop.is_set():
                did, path, force = job.queue.popleft()
                item = scanner.collect(did, path, root, job.mode == "deep" or force)
                dirs += 1
                if item[0] == "subs":
                    job.queue.extend(item[3])
                else:
                    collected.append(item)
            done = not job.queue
            if collected or done:
                app.request_db_yield()
                store.begin()
                if job.dirs == 0 and job.mode == "deep":
                    conn.execute("UPDATE roots SET state=? WHERE id=? AND state<>?",
                                 (db.R_SCANNING, root.id, db.R_COMPLETE))
                for item in collected:
                    job.queue.extend(scanner.apply_collected(item, root))
                done = not job.queue
                if done:
                    app._finish(conn, job, root)
                store.commit()
            job.dirs += dirs
        except RootGone:
            store.rollback()
            root.online = False
            try:
                conn.execute("UPDATE roots SET online=0 WHERE id=?", (root.id,))
            except sqlite3.Error:
                pass
            jlog.info("share %s went away during its scan; it continues when the share is back" % root.path)
            app.cancel_jobs(root.path)
            app.roots_dirty = True
            return
        except BaseException:
            store.rollback()
            raise
        spent = time.monotonic() - t0
        job.busy_s += spent
        app.counts_dirty = True
        if store.names_added:
            app.names_dirty += store.names_added
            app.wake_content.set()
            store.names_added = 0
            app.wake_content.set()
        if done:
            with app.lock:
                if job in app.net_jobs:
                    app.net_jobs.remove(job)
            app._after_job(job)
        else:
            app.stop.wait(min(0.5, spent * 0.5))        # leave the share (and its disks) some air


# ============================================================================================ content

class ContentThread(threading.Thread):
    """Reads the text of pending documents into content.db; newest files first."""

    BATCH = 40

    def __init__(self, app):
        super().__init__(name="content", daemon=True)
        self.app = app
        self.paths = {}
        self.deferred = set()
        self.online = None

    def path_of(self, ro, eid):
        p = self.paths.get(eid)
        if p is None:
            row = ro.execute("SELECT parent, name FROM entries WHERE id=?", (eid,)).fetchone()
            if row is None:
                return None
            if row[0] == 0:
                p = row[1]
            else:
                pp = self.path_of(ro, row[0])
                if pp is None:
                    return None
                p = pp.rstrip("/") + "/" + row[1]
            if len(self.paths) > self.app.cfg.limits["path_cache"]:
                self.paths.clear()
            self.paths[eid] = p
        return p

    def run(self):
        low_priority()
        app = self.app
        try:
            cdb = db.open_content(C.CONTENT_DB)
        except (db.Damaged, sqlite3.Error) as e:
            jlog.error("content database unusable (%s); rebuilding it" % e)
            db.set_aside(C.CONTENT_DB)
            try:
                cdb = db.open_content(C.CONTENT_DB)
                w = db.connect(C.INDEX_DB)
                w.execute("UPDATE entries SET cstate=1 WHERE cstate=2")
                w.close()
            except (db.Damaged, sqlite3.Error):
                return
        idx = db.connect(C.INDEX_DB)                     # short writes: cstate, gone
        try:
            # content.db carries an id; when it is not the one the index was filled against (the file
            # was lost or rebuilt) every "text is indexed" mark is stale and the files are read again
            uid = db.meta_get(cdb, "uid")
            if uid is None:
                uid = os.urandom(8).hex()
                db.meta_set(cdb, "uid", uid)
            if db.meta_get(idx, "content_uid") != uid:
                app.request_db_yield()
                idx.execute("BEGIN IMMEDIATE")
                idx.execute("UPDATE entries SET cstate=1 WHERE cstate=2")
                db.meta_set(idx, "content_uid", uid)
                idx.execute("COMMIT")
        except sqlite3.Error as e:
            jlog.warning("content database check failed: %s" % e)
        dirgen = None
        while not app.stop.is_set():
            try:
                g = idx.execute("SELECT v FROM meta WHERE k='dirgen'").fetchone()
                if g and g[0] != dirgen:
                    dirgen = g[0]
                    self.paths.clear()
                self.drain_gone(idx, cdb)
                did = 0
                if not app.paused and app.cfg["content"]["enabled"]:
                    did = self.batch(idx, cdb)
                if did:
                    app.content_state = "reading" if did > 0 else "idle"
                    if did > 0:
                        app.full_count_due = True
                    continue
                if app.content_state != "idle":
                    app.content_state = "idle"
                    app.full_count_due = True
                    trim_memory()                        # a long reading run is over: hand freed memory back
                if not app.paused:
                    self.maybe_terms(idx, cdb)
                app.wake_content.wait(60 if (app.paused or not app.names_dirty) else 10)
                app.wake_content.clear()
            except sqlite3.DatabaseError as e:
                msg = str(e)
                if "malformed" in msg or "not a database" in msg or "corrupt" in msg:
                    jlog.error("content.db is damaged (%s); it is rebuilt at the next start" % msg)
                    try:
                        cdb.close()
                    except sqlite3.Error:
                        pass
                    db.set_aside(C.CONTENT_DB)
                    try:
                        idx.execute("UPDATE entries SET cstate=1 WHERE cstate=2")
                    except sqlite3.Error:
                        pass
                    return
                jlog.warning("content indexing: database error: %s" % msg)
                app.stop.wait(2)
            except Exception:
                jlog.exception("content indexing step failed")
                app.stop.wait(5)
        for c in (cdb, idx):
            try:
                c.close()
            except sqlite3.Error:
                pass

    def drain_gone(self, idx, cdb):
        ids = [r[0] for r in idx.execute("SELECT id FROM gone LIMIT 5000")]
        if not ids:
            return
        cdb.execute("BEGIN IMMEDIATE")
        cdb.executemany("DELETE FROM cfts WHERE rowid=?", [(i,) for i in ids])
        cdb.execute("COMMIT")
        self.app.request_db_yield()
        idx.execute("BEGIN IMMEDIATE")
        idx.executemany("DELETE FROM gone WHERE id=?", [(i,) for i in ids])
        idx.execute("COMMIT")

    def batch(self, idx, cdb):
        app = self.app
        online = tuple(sorted(r.path for r in list(app.roots.values()) if r.online))
        if online != self.online:
            self.online = online
            self.deferred.clear()
            app.deferred_content = 0
        rows = []
        results = []
        cur = idx.execute("SELECT id, parent, name, size, mtime FROM entries WHERE cstate=1 ORDER BY mtime DESC")
        for r in cur:
            if r[0] in self.deferred:
                continue
            pp = self.path_of(idx, r[1])
            path = None if pp is None else pp.rstrip("/") + "/" + r[2]
            root = app.root_of(path) if path else None
            if root is None:
                results.append((r[0], r[3], r[4], db.C_NONE, None))
            elif not root.online:
                self.deferred.add(r[0])                  # its drive is away: read when it is back
                continue
            else:
                rows.append((r, path, root))
            if len(rows) + len(results) >= self.BATCH:
                break
        cur.close()
        app.deferred_content = len(self.deferred)
        if not rows and not results:
            return 0
        cc = app.cfg["content"]
        t0 = time.monotonic()
        for (eid, parent, name, size, mtime), path, root in rows:
            if app.stop.is_set() or app.paused:
                break
            if not root.online:
                continue
            if not root.content:
                results.append((eid, size, mtime, db.C_NONE, None))
                continue
            try:
                text = extract.extract(path, name, cc)
                results.append((eid, size, mtime, db.C_DONE, text))
            except extract.Skip as s:
                results.append((eid, size, mtime, s.state, None))
            except Exception as e:
                jlog.debug("content of %s not read: %s" % (name, e))
                results.append((eid, size, mtime, db.C_FAILED, None))
            if time.monotonic() - t0 > 3:
                break
        if not results:
            return 0 if (app.stop.is_set() or app.paused) else -1
        cdb.execute("BEGIN IMMEDIATE")
        try:
            for eid, size, mtime, state, text in results:
                if state == db.C_DONE:
                    cdb.execute("INSERT OR REPLACE INTO cfts(rowid, body) VALUES(?,?)", (eid, text))
                else:
                    cdb.execute("DELETE FROM cfts WHERE rowid=?", (eid,))
            cdb.execute("COMMIT")
        except BaseException:
            cdb.execute("ROLLBACK")
            raise
        app.request_db_yield()
        idx.execute("BEGIN IMMEDIATE")
        try:
            # only when the file is still the one that was read; otherwise it stays pending
            idx.executemany("UPDATE entries SET cstate=? WHERE id=? AND cstate=1 AND size=? AND mtime=?",
                            [(state, eid, size, mtime) for eid, size, mtime, state, _ in results])
            idx.execute("COMMIT")
        except BaseException:
            idx.execute("ROLLBACK")
            raise
        app.counts_dirty = True
        app.poke()                                       # the main loop recounts and reports
        return len(results)

    def maybe_terms(self, idx, cdb):
        """Rebuild the typo / inside-a-word dictionary from the words of all names."""
        app = self.app
        now = time.monotonic()
        if not app.names_dirty:
            if app.terms_at:
                return
            if cdb.execute("SELECT 1 FROM terms LIMIT 1").fetchone():
                app.terms_at = now                       # a dictionary from the last run is there
                return
        if app.jobs or app.net_jobs:
            if now - app.terms_at < 300:                 # while scanning: at most every 5 minutes
                return
        elif app.terms_at and now - app.terms_at < 60:
            return
        dirty = app.names_dirty
        t0 = time.monotonic()
        terms = []
        for (t,) in idx.execute("SELECT term FROM nvocab"):
            if 3 <= len(t) <= 24 and not t[0].isdigit() and not t[-1].isdigit() and t.isalpha():
                terms.append((t,))
        cdb.execute("BEGIN IMMEDIATE")
        try:
            cdb.execute("DROP TABLE IF EXISTS terms")
            cdb.execute("CREATE VIRTUAL TABLE terms USING fts5(t, tokenize='trigram')")
            cdb.executemany("INSERT INTO terms(t) VALUES(?)", terms)
            cdb.execute("COMMIT")
        except BaseException:
            cdb.execute("ROLLBACK")
            raise
        app.names_dirty = max(0, app.names_dirty - dirty)
        app.terms_at = time.monotonic()
        jlog.debug("dictionary rebuilt: %d words in %.2f s" % (len(terms), time.monotonic() - t0))


def main():
    try:
        import ctypes
        ctypes.CDLL(None).prctl(1, signal.SIGTERM)       # PR_SET_PDEATHSIG: die with searchd
    except Exception:
        pass
    app = Indexer()
    signal.signal(signal.SIGTERM, lambda *_: app.stop.set())
    signal.signal(signal.SIGINT, lambda *_: app.stop.set())
    try:
        app.run()
    except (db.Damaged, sqlite3.DatabaseError) as e:
        jlog.error("indexer cannot use its database: %s" % e)
        return 74
    except Exception:
        jlog.exception("indexer crashed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
