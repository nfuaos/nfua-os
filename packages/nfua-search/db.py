"""The two SQLite files behind the index and how they are opened.

index.db    every indexed folder and file as one row of `entries` (id, parent, name, ...) plus the
            FTS5 table `nfts` over the words of each name.  A path is not stored: it is the chain of
            parents, so renaming or moving a folder with a million files inside changes one row.
content.db  FTS5 table `cfts` over the text inside documents (same rowid as entries.id) and the
            typo / "inside a word" dictionary `terms` (every distinct word of all names, trigram
            indexed).

Both use WAL: readers (searchd) never block the writer (the indexer) and a killed writer leaves a
consistent file.  Both are caches: when one is damaged it is moved aside and rebuilt.
"""
import os
import sqlite3
import time
from urllib.parse import quote

SCHEMA = 3

# entries.flags
F_DIR, F_HIDDEN, F_LINK, F_SECRET, F_SKIPPED, F_PRIVATE = 1, 2, 4, 8, 16, 32
# F_PRIVATE: a folder that only its owner may enter (mode 0700), or one inside such a folder: files in
# it are listed by name, their content is never read.
# F_HIDDEN: the name starts with a dot.  F_SECRET: the name looks like keys / passwords (content
# never read).  F_SKIPPED: a folder whose inside is deliberately not indexed (Wine prefix, CACHEDIR.TAG).

# entries.kind (also the category a result is shown under)
K_OTHER, K_FOLDER, K_DOC, K_PICTURE, K_VIDEO, K_MUSIC, K_ARCHIVE, K_CODE, K_PROGRAM = range(9)
KIND_NAMES = ["other", "folder", "document", "picture", "video", "music", "archive", "code", "program"]

# entries.cstate: the state of the file's text in content.db
C_NONE, C_PENDING, C_DONE, C_SECRET, C_FAILED, C_TOOBIG, C_EMPTY = range(7)

# roots.state
R_NEW, R_SCANNING, R_COMPLETE = range(3)

INDEX_SQL = """
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS roots(
    id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, eid INTEGER NOT NULL DEFAULT 0,
    fstype TEXT NOT NULL DEFAULT '', network INTEGER NOT NULL DEFAULT 0,
    state INTEGER NOT NULL DEFAULT 0, online INTEGER NOT NULL DEFAULT 1,
    last_full REAL NOT NULL DEFAULT 0, last_quick REAL NOT NULL DEFAULT 0, last_seen REAL NOT NULL DEFAULT 0,
    scan_s REAL NOT NULL DEFAULT 0, content INTEGER NOT NULL DEFAULT 1, mountpoint INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS entries(
    id INTEGER PRIMARY KEY AUTOINCREMENT, parent INTEGER NOT NULL, name TEXT NOT NULL,
    flags INTEGER NOT NULL DEFAULT 0, kind INTEGER NOT NULL DEFAULT 0,
    size INTEGER NOT NULL DEFAULT 0, mtime INTEGER NOT NULL DEFAULT 0, cstate INTEGER NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS entries_pn ON entries(parent, name);
CREATE INDEX IF NOT EXISTS entries_mtime ON entries(mtime);
CREATE INDEX IF NOT EXISTS entries_pending ON entries(mtime) WHERE cstate = 1;
CREATE TABLE IF NOT EXISTS gone(id INTEGER PRIMARY KEY);
CREATE VIRTUAL TABLE IF NOT EXISTS nfts USING fts5(
    nm, content='', contentless_delete=1, prefix='1 2 3', tokenize="unicode61 remove_diacritics 2");
CREATE VIRTUAL TABLE IF NOT EXISTS nvocab USING fts5vocab(nfts, 'row');
"""

CONTENT_SQL = """
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v) WITHOUT ROWID;
CREATE VIRTUAL TABLE IF NOT EXISTS cfts USING fts5(
    body, content='', contentless_delete=1, tokenize="unicode61 remove_diacritics 2");
CREATE VIRTUAL TABLE IF NOT EXISTS terms USING fts5(t, tokenize='trigram');
"""


class Damaged(Exception):
    """The database file cannot be used (corrupt or from another schema)."""


# SQLite memory per connection (KiB of page cache, bytes of mapping), set by configure() from the
# settings' `limits` (config.LIMITS: today's values unless the Low-RAM memory cap is on)
CACHE_KB = {"read": 16000, "write": 48000, "small": 8000}
MMAP_BYTES = 268435456


def configure(limits):
    """Use LIMITS (config.Config().limits) for the connections opened from now on."""
    global MMAP_BYTES
    CACHE_KB.update(read=int(limits["read_cache_kb"]), write=int(limits["write_cache_kb"]),
                    small=int(limits["small_cache_kb"]))
    MMAP_BYTES = int(limits["mmap_mb"]) * 1048576


def cache_kb(readonly, big_cache):
    return (CACHE_KB["read"] if readonly else CACHE_KB["write"]) if big_cache else CACHE_KB["small"]


def _pragmas(conn, readonly, big_cache):
    conn.execute("PRAGMA busy_timeout=%d" % (3000 if readonly else 30000))
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("PRAGMA cache_size=%d" % -cache_kb(readonly, big_cache))
    if not readonly:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA wal_autocheckpoint=4000")
        conn.execute("PRAGMA journal_size_limit=67108864")
    else:
        # names: memory-mapped (fast, and the pages are the kernel's file cache, not ours);
        # the big content file is read through SQLite's own small cache so the mapping does not
        # show up as hundreds of MB of "memory used" by searchd
        conn.execute("PRAGMA mmap_size=%d" % (MMAP_BYTES if big_cache else 0))
        conn.execute("PRAGMA query_only=1")


def connect(path, readonly=False, big_cache=False):
    """Open one of the databases.  isolation_level=None: transactions are explicit (BEGIN/COMMIT)."""
    if readonly:
        conn = sqlite3.connect("file:%s?mode=ro" % quote(path), uri=True, timeout=8,
                               isolation_level=None, check_same_thread=False)
    else:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)      # private from the first byte
        os.close(fd)
        conn = sqlite3.connect(path, timeout=8, isolation_level=None, check_same_thread=False)
    _pragmas(conn, readonly, big_cache)
    return conn


def open_index(path, create=True):
    """Writer connection to index.db; creates / checks the schema.  Raises Damaged."""
    try:
        conn = connect(path, big_cache=True)
        if create:
            conn.executescript(INDEX_SQL)
        v = conn.execute("SELECT v FROM meta WHERE k='schema'").fetchone()
        if v is None:
            conn.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('schema', ?)", (SCHEMA,))
            conn.execute("INSERT OR IGNORE INTO meta(k, v) VALUES('created', ?)", (time.time(),))
            conn.execute("INSERT OR IGNORE INTO meta(k, v) VALUES('dirgen', 0)")
        elif int(v[0]) != SCHEMA:
            conn.close()
            raise Damaged("index.db has schema %s, this program needs %s" % (v[0], SCHEMA))
        return conn
    except sqlite3.DatabaseError as e:
        raise Damaged("index.db: %s" % e)


def open_content(path):
    try:
        conn = connect(path)
        conn.executescript(CONTENT_SQL)
        v = conn.execute("SELECT v FROM meta WHERE k='schema'").fetchone()
        if v is None:
            conn.execute("INSERT OR REPLACE INTO meta(k, v) VALUES('schema', ?)", (SCHEMA,))
        elif int(v[0]) != SCHEMA:
            conn.close()
            raise Damaged("content.db has schema %s, this program needs %s" % (v[0], SCHEMA))
        return conn
    except sqlite3.DatabaseError as e:
        raise Damaged("content.db: %s" % e)


def quick_check(conn, fts=()):
    """True when SQLite finds the file sound.  `fts`: FTS5 tables whose own structure is checked too."""
    try:
        row = conn.execute("PRAGMA quick_check(1)").fetchone()
        if not row or row[0] != "ok":
            return False
        for t in fts:
            conn.execute("INSERT INTO %s(%s) VALUES('integrity-check')" % (t, t))
        return True
    except sqlite3.DatabaseError:
        return False


def set_aside(path):
    """Move a damaged database (and its -wal/-shm) out of the way; one old copy is kept."""
    moved = None
    for suffix in ("", "-wal", "-shm"):
        src = path + suffix
        if os.path.exists(src):
            dst = path + ".damaged" + suffix
            try:
                os.replace(src, dst)
                if not suffix:
                    moved = dst
            except OSError:
                try:
                    os.unlink(src)
                except OSError:
                    pass
    return moved


def meta_get(conn, key, default=None):
    row = conn.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
    return default if row is None else row[0]


def meta_set(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO meta(k, v) VALUES(?, ?)", (key, value))
