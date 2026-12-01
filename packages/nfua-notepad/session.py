"""Session store: unsaved text of every Notepad window survives crashes, kills, logout and power loss.

Layout of ~/.local/share/nfua/notepad/sessions/ (mode 0700):
    <id>.json        metadata (atomic replace): owner process, path, encoding, cursor, … and the
                     name + SHA-256 + length of the current text snapshot
    <id>.<gen>.z     the document text: UTF-8 (lone surrogates via surrogatepass, so raw-byte escape
                     characters survive) with every line's own EOL, zlib level 1

A new snapshot is written and fsynced first, then the metadata is replaced (fsync, rename, fsync
folder), and only then is the previous snapshot deleted, so a power cut at any moment leaves a
complete older pair.  If the metadata itself is lost or truncated, the newest readable snapshot is
still offered.

The GUI thread only copies the chunk lists (cheap even for 100 MB); joining, encoding, compressing
and writing run on one background thread.  Entries are owned by a process (pid + start time + boot
id); entries whose owner is gone are offered for restore.
"""

import fcntl
import hashlib
import json
import os
import threading
import time
import uuid
import zlib

import textio as T

import wire  # noqa: F401,E402
from nfua_common import paths as NPATHS  # noqa: E402

DATA = NPATHS.data_dir("notepad")
SESSIONS = os.environ.get("NFUA_NOTEPAD_SESSIONS") or os.path.join(DATA, "sessions")
VERSION = 1


# --------------------------------------------------------------------------------------------
# process identity
# --------------------------------------------------------------------------------------------

def _boot_id():
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except OSError:
        return ""


def _start_time(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            data = f.read()
        return int(data.rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


BOOT = _boot_id()
OWNER = {"pid": os.getpid(), "start": _start_time(os.getpid()), "boot": BOOT}


def owner_alive(owner):
    if not owner or owner.get("boot") != BOOT:
        return False
    pid = owner.get("pid")
    return pid is not None and _start_time(pid) == owner.get("start") and _start_time(pid) is not None


# --------------------------------------------------------------------------------------------
# files
# --------------------------------------------------------------------------------------------

def ensure_dir(d=None):
    d = d or SESSIONS
    os.makedirs(d, mode=0o700, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d


def _fsync_dir(d):
    try:
        fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _atomic_write(path, data):
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)


def snapshot(buf):
    """Copy of the buffer's structure that later edits can't touch (strings are immutable, so
    copying the per-chunk lists is enough).  Runs on the GUI thread: ~1 ms per 10 MB."""
    chunks = [T.Chunk(c.lines[:], None if c.eols is None else c.eols[:]) for c in buf.chunks]
    return T.Buffer.from_chunks(chunks, buf.default_eol)


def write_text(d, sid, gen, snap):
    """Stream the snapshot into <sid>.<gen>.z; returns (name, sha256, length of UTF-8 bytes)."""
    name = f"{sid}.{gen}.z"
    path = os.path.join(d, name)
    tmp = path + ".tmp"
    h = hashlib.sha256()
    n = 0
    comp = zlib.compressobj(1)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            for piece in snap.iter_text():
                b = piece.encode("utf-8", "surrogatepass")
                h.update(b)
                n += len(b)
                f.write(comp.compress(b))
            f.write(comp.flush())
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    os.replace(tmp, path)
    return name, h.hexdigest(), n


def read_text(d, name, sha=None, length=None):
    """Decompress and verify a snapshot; returns the text or raises ValueError."""
    with open(os.path.join(d, name), "rb") as f:
        raw = f.read()
    try:
        data = zlib.decompress(raw)
    except zlib.error as e:
        raise ValueError(f"damaged snapshot ({e})")
    if length is not None and len(data) != length:
        raise ValueError("snapshot has the wrong length")
    if sha is not None and hashlib.sha256(data).hexdigest() != sha:
        raise ValueError("snapshot checksum differs")
    return data.decode("utf-8", "surrogatepass")


def _decode_partial(data):
    """Decode a cut-off UTF-8 stream (a character may be cut in half at the end)."""
    for cut in range(0, 4):
        try:
            return data[:len(data) - cut].decode("utf-8", "surrogatepass")
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def buffer_from_text(text, default_eol):
    """Rebuild a Buffer from a snapshot's text (each line keeps its own EOL)."""
    if not text:
        return T.Buffer(default_eol=default_eol)
    ls, es, single, _ = T._split_eols(text)
    if es is None:
        es = [single or default_eol] * (len(ls) - 1)
    d = default_eol
    chunks = []
    for i in range(0, len(ls), T.CHUNK):
        cl = ls[i:i + T.CHUNK]
        ce = es[i:i + T.CHUNK]
        if len(ce) < len(cl):
            ce.append(d)
        if ce.count(d) == len(ce):
            ce = None
        chunks.append(T.Chunk(cl, ce))
    return T.Buffer.from_chunks(chunks, d)


# --------------------------------------------------------------------------------------------
# entries
# --------------------------------------------------------------------------------------------

class Entry:
    def __init__(self, sid, meta, d):
        self.sid, self.meta, self.dir = sid, meta, d

    @property
    def title(self):
        p = self.meta.get("path")
        return os.path.basename(p) if p else "Untitled"

    def load(self):
        """(Buffer, meta) — falls back to the newest readable snapshot when the recorded one is bad."""
        m = self.meta
        errors = []
        if m.get("text"):
            try:
                text = read_text(self.dir, m["text"], m.get("sha256"), m.get("length"))
                return buffer_from_text(text, m.get("default_eol", "\n")), m
            except (OSError, ValueError) as e:
                errors.append(str(e))
        for name in sorted(_snapshots(self.dir, self.sid), key=lambda n: -_gen(n)):
            try:
                text = read_text(self.dir, name)
                return buffer_from_text(text, m.get("default_eol", "\n")), dict(m, damaged=errors)
            except (OSError, ValueError) as e:
                errors.append(str(e))
        # last resort: whatever can be decompressed from the newest snapshot (power loss mid-write)
        for name in sorted(_snapshots(self.dir, self.sid), key=lambda n: -_gen(n)):
            try:
                with open(os.path.join(self.dir, name), "rb") as f:
                    data = zlib.decompressobj().decompress(f.read())
                if data:
                    text = _decode_partial(data)
                    return buffer_from_text(text, m.get("default_eol", "\n")), dict(m, damaged=errors, partial=True)
            except (OSError, zlib.error):
                continue
        raise ValueError("; ".join(errors) or "no snapshot")


def _gen(name):
    try:
        return int(name.split(".")[-2])
    except (ValueError, IndexError):
        return -1


def _snapshots(d, sid):
    try:
        return [n for n in os.listdir(d) if n.startswith(sid + ".") and n.endswith(".z")]
    except OSError:
        return []


def list_entries(d=None):
    """All entries on disk (also ones whose metadata was lost: rebuilt from snapshots)."""
    d = d or SESSIONS
    try:
        names = os.listdir(d)
    except OSError:
        return []
    out = {}
    for n in names:
        if n.endswith(".json"):
            sid = n[:-5]
            try:
                with open(os.path.join(d, n), encoding="utf-8") as f:
                    meta = json.load(f)
                if not isinstance(meta, dict):
                    raise ValueError
            except (OSError, ValueError):
                meta = {"damaged_meta": True}
            out[sid] = Entry(sid, meta, d)
    for n in names:
        if n.endswith(".z") and n.count(".") >= 2:
            sid = n.split(".")[0]
            if sid not in out:
                out[sid] = Entry(sid, {"damaged_meta": True}, d)
    return list(out.values())


def orphans(d=None):
    """Entries whose owning Notepad process is gone (crash, kill, logout, power loss, or kept on
    close); newest first."""
    es = [e for e in list_entries(d) if not owner_alive(e.meta.get("owner"))]
    es.sort(key=lambda e: -float(e.meta.get("time", 0)))
    return es


def remove(sid, d=None):
    d = d or SESSIONS
    for n in [sid + ".json"] + _snapshots(d, sid):
        try:
            os.unlink(os.path.join(d, n))
        except OSError:
            pass
    for n in os.listdir(d) if os.path.isdir(d) else []:
        if n.startswith(sid + ".") and n.endswith(".tmp"):
            try:
                os.unlink(os.path.join(d, n))
            except OSError:
                pass


class ClaimLock:
    """Only one starting Notepad restores orphans at a time."""

    def __init__(self, d=None):
        self.path = os.path.join(ensure_dir(d), "restore.lock")
        self.fd = None

    def __enter__(self):
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(self.fd, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        fcntl.flock(self.fd, fcntl.LOCK_UN)
        os.close(self.fd)


def claim(entry):
    """Make this process the owner of an orphaned entry (so a second Notepad won't restore it too)."""
    m = dict(entry.meta)
    m["owner"] = OWNER
    m.pop("closed", None)
    if not m.get("damaged_meta"):
        _atomic_write(os.path.join(entry.dir, entry.sid + ".json"), json.dumps(m).encode())
    entry.meta = m


# --------------------------------------------------------------------------------------------
# background writer
# --------------------------------------------------------------------------------------------

class Writer:
    """One thread writes every window's entry; the newest request per entry wins."""

    def __init__(self, d=None):
        self.dir = d or SESSIONS
        self.lock = threading.Condition()
        self.pending = {}            # sid -> (meta, snapshot | None, keep_text)
        self.busy = None
        self.gens = {}
        self.texts = {}              # sid -> (name, sha, length) of the current snapshot
        self.stats = []              # (sid, seconds, bytes) of text writes, for measurements
        self.error = None
        self.thread = None

    def _start(self):
        if self.thread is None:
            ensure_dir(self.dir)
            self.thread = threading.Thread(target=self._run, daemon=True, name="notepad-session")
            self.thread.start()

    def submit(self, sid, meta, snap):
        """Queue an entry update.  ``snap`` None = metadata only (cursor moved, text unchanged)."""
        with self.lock:
            self._start()
            old = self.pending.get(sid)
            if snap is None and old is not None and old[1] is not None:
                snap = old[1]                          # keep a queued text write
            self.pending[sid] = (meta, snap)
            self.lock.notify()

    def delete(self, sid):
        with self.lock:
            self._start()
            self.pending[sid] = (None, None)
            self.lock.notify()

    def _run(self):
        while True:
            with self.lock:
                while not self.pending:
                    self.lock.wait()
                sid = next(iter(self.pending))
                meta, snap = self.pending.pop(sid)
                self.busy = sid
            try:
                self._write(sid, meta, snap)
            except Exception as e:                    # disk full, read-only home…: keep going
                self.error = e
            with self.lock:
                self.busy = None
                self.lock.notify_all()

    def _write(self, sid, meta, snap):
        d = ensure_dir(self.dir)
        if meta is None:
            remove(sid, d)
            self.texts.pop(sid, None)
            return
        old_names = _snapshots(d, sid)
        if snap is not None:
            gen = self.gens.get(sid, max([_gen(n) for n in old_names] + [0])) + 1
            self.gens[sid] = gen
            t0 = time.perf_counter()
            self.texts[sid] = write_text(d, sid, gen, snap)
            self.stats.append((sid, time.perf_counter() - t0, self.texts[sid][2]))
        cur = self.texts.get(sid)
        if cur is None:
            return                                     # nothing to point at yet
        m = dict(meta, version=VERSION, owner=OWNER, text=cur[0], sha256=cur[1], length=cur[2],
                 time=time.time())
        _atomic_write(os.path.join(d, sid + ".json"), json.dumps(m).encode("utf-8"))
        _fsync_dir(d)
        # keep the current snapshot and the one before it (fallback if the newest gets damaged)
        keep = {cur[0]}
        older = sorted((n for n in old_names if n != cur[0]), key=_gen)
        if older:
            keep.add(older[-1])
        for n in old_names:
            if n not in keep:
                try:
                    os.unlink(os.path.join(d, n))
                except OSError:
                    pass

    def flush(self, timeout=30.0):
        """Wait until everything queued is on disk (quit, signals, logout)."""
        end = time.monotonic() + timeout
        with self.lock:
            while (self.pending or self.busy) and time.monotonic() < end:
                self.lock.wait(0.05)
        return not self.pending and not self.busy


def new_id():
    return uuid.uuid4().hex[:16]
