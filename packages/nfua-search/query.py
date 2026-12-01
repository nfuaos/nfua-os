"""The query side of Search: turns typed text into ranked results.

The index only proposes candidates (cheap FTS5 look-ups, each with a LIMIT, so the cost of a
keystroke is bounded no matter how common the letters are); the ranking is done here in Python
on the real names: how well the name matches, what you opened before for the same letters, how
often and how recently you use the thing, how recently it changed, where it lives.

Nothing here touches the indexed folders except one lstat() per shown result on local drives
(to drop entries that vanished a moment ago).  Network shares are never touched while searching.
"""
import math
import os
import re
import sqlite3
import threading
import time

import calc_ast
import config as C
import db
from textutil import (ACRONYM, EXACT, INFIX, NONE, STARTS, WORDS_ANY, WORDS_ORDER, edit_distance, fold,
                      layout_variants, match_quality, query_words, split_words, trigrams, typo_limit)

HOME = os.path.expanduser("~")

CATS = ["all", "apps", "documents", "folders", "pictures", "videos", "music", "settings", "web"]
CAT_TITLES = {"apps": "Apps", "settings": "Settings", "documents": "Documents", "folders": "Folders",
              "pictures": "Photos", "videos": "Videos", "music": "Music", "files": "Other files", "web": "Search the web",
              "answers": "Answers"}
# entries.kind -> the group / tab a file is shown under
KIND_CAT = {db.K_FOLDER: "folders", db.K_DOC: "documents", db.K_PICTURE: "pictures", db.K_VIDEO: "videos",
            db.K_MUSIC: "music", db.K_OTHER: "files", db.K_ARCHIVE: "files", db.K_CODE: "files", db.K_PROGRAM: "files"}
CAT_KINDS = {"documents": (db.K_DOC,), "folders": (db.K_FOLDER,), "pictures": (db.K_PICTURE,),
             "videos": (db.K_VIDEO,), "music": (db.K_MUSIC,)}
PREFIXES = {"apps": "apps", "app": "apps", "documents": "documents", "docs": "documents", "doc": "documents",
            "folders": "folders", "folder": "folders", "photos": "pictures", "pictures": "pictures", "pics": "pictures",
            "videos": "videos", "video": "videos", "music": "music", "settings": "settings", "web": "web",
            "files": "files"}

NAME_SCORE = {EXACT: 95, STARTS: 86, WORDS_ORDER: 76, WORDS_ANY: 70, ACRONYM: 60, INFIX: 50}
APP_SCORE = {EXACT: 100, STARTS: 92, WORDS_ORDER: 84, WORDS_ANY: 78, ACRONYM: 74, INFIX: 58}
BACKUP_WORDS = {"backup", "backups", "bak", "old", "orig", "copy", "retired", "archive", "archived", "pre", "before"}


# ============================================================================================ usage

class Usage:
    """What was opened and searched (usage.db).  Feeds ranking, 'Top apps' and 'Recent'."""

    HALF_LIFE = 30 * 86400.0

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        self.c = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=5)
        self.c.execute("PRAGMA journal_mode=WAL")
        self.c.execute("PRAGMA synchronous=NORMAL")
        self.c.executescript("""
            CREATE TABLE IF NOT EXISTS use(key TEXT PRIMARY KEY, n REAL, last REAL, name TEXT) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS picks(q TEXT, key TEXT, n REAL, last REAL, PRIMARY KEY(q, key)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS searches(q TEXT PRIMARY KEY, last REAL, n INTEGER) WITHOUT ROWID;
        """)
        self.use = {r[0]: (r[1], r[2], r[3]) for r in self.c.execute("SELECT key, n, last, name FROM use")}
        self.picks = {}
        for q, key, n, last in self.c.execute("SELECT q, key, n, last FROM picks"):
            self.picks.setdefault(q, {})[key] = (n, last)

    def _decayed(self, n, last, now):
        return n * 0.5 ** (max(0.0, now - last) / self.HALF_LIFE)

    def opened(self, key, name="", query=""):
        now = time.time()
        with self.lock:
            n, last, _ = self.use.get(key, (0.0, now, ""))
            n = self._decayed(n, last, now) + 1.0
            self.use[key] = (n, now, name)
            self.c.execute("INSERT OR REPLACE INTO use(key, n, last, name) VALUES(?,?,?,?)", (key, n, now, name))
            qf = fold(query.strip())
            if qf:
                for i in range(1, min(len(qf), 16) + 1):
                    p = qf[:i]
                    d = self.picks.setdefault(p, {})
                    pn, pl = d.get(key, (0.0, now))
                    pn = self._decayed(pn, pl, now) + 1.0
                    d[key] = (pn, now)
                    self.c.execute("INSERT OR REPLACE INTO picks(q, key, n, last) VALUES(?,?,?,?)", (p, key, pn, now))
                self.c.execute("INSERT INTO searches(q, last, n) VALUES(?,?,1) "
                               "ON CONFLICT(q) DO UPDATE SET last=excluded.last, n=n+1", (query.strip(), now))

    def boost(self, key, now):
        u = self.use.get(key)
        if u is None:
            return 0.0
        return min(22.0, 7.0 * math.log2(1.0 + self._decayed(u[0], u[1], now)))

    def pick_boost(self, qf, key, now):
        d = self.picks.get(qf[:16])
        if not d:
            return 0.0
        p = d.get(key)
        if p is None:
            return 0.0
        return min(60.0, 28.0 + 12.0 * math.log2(1.0 + self._decayed(p[0], p[1], now)))

    def top(self, prefix, limit):
        now = time.time()
        rows = [(self._decayed(n, last, now), k) for k, (n, last, _) in self.use.items() if k.startswith(prefix)]
        rows.sort(reverse=True)
        return [k for _, k in rows[:limit]]

    def recent(self, prefix, limit):
        rows = [(last, k) for k, (n, last, _) in self.use.items() if k.startswith(prefix)]
        rows.sort(reverse=True)
        return [(k, last) for last, k in rows[:limit]]

    def recent_searches(self, limit):
        with self.lock:
            return [r[0] for r in self.c.execute("SELECT q FROM searches ORDER BY last DESC LIMIT ?", (limit,))]

    def forget(self, key=None, query=None):
        with self.lock:
            if query is not None:
                self.c.execute("DELETE FROM searches WHERE q=?", (query,))
            if key is not None:
                self.use.pop(key, None)
                self.c.execute("DELETE FROM use WHERE key=?", (key,))
                self.c.execute("DELETE FROM picks WHERE key=?", (key,))
                for d in self.picks.values():
                    d.pop(key, None)

    def clear(self):
        with self.lock:
            self.use.clear()
            self.picks.clear()
            for t in ("use", "picks", "searches"):
                self.c.execute("DELETE FROM %s" % t)

    def prune(self):
        """Drop history that decayed to nothing (called once at start)."""
        now = time.time()
        with self.lock:
            self.c.execute("DELETE FROM picks WHERE last < ?", (now - 400 * 86400,))
            self.c.execute("DELETE FROM searches WHERE q NOT IN (SELECT q FROM searches ORDER BY last DESC LIMIT 200)")


# ============================================================================================ calculator

_CALC_CACHE = {}
CALC_MAX = 500                          # answers kept (config.LIMITS calc_cache; Engine.apply_limits)


def calc_bin():
    import others
    import pwd                          # the real Calculator (a read-only --eval), also in a sandbox HOME
    return C.env("CALC_BIN") or others.command("calc", home=pwd.getpwuid(os.getuid()).pw_dir)


def calc_expr(q):
    """The text as the Calculator takes it (lower case, the Ukrainian / Russian "of" words as "of"),
    or None when it is not a pure arithmetic expression (see calculate)."""
    return calc_ast.calc_expr(q)


def calculate_detail(q):
    """Evaluate arithmetic, base literals/conversions, unit conversions, and cached/offline currency
    conversions in-process via strict AST evaluation (no eval(), bounded exponentiation/nodes)."""
    key = q.strip()
    if not key:
        return None
    if key in _CALC_CACHE:
        return _CALC_CACHE[key]
    res = calc_ast.evaluate(key)
    if len(_CALC_CACHE) > CALC_MAX:
        _CALC_CACHE.clear()
    _CALC_CACHE[key] = res
    return res


def calculate(q):
    """(result value, confident) for an expression/conversion, or None."""
    d = calculate_detail(q)
    return (d["value"], d["confident"]) if d is not None else None


_URL = re.compile(r"^(https?://\S+|www\.\S+|[a-z0-9\-]+(\.[a-z0-9\-]+)*\.(com|org|net|io|dev|ua|de|uk|tv|me|ai|app|gg|xyz|info|co|edu|gov)(/\S*)?)$", re.I)


# ============================================================================================ engine

class NotCovered(Exception):
    """The folder asked about is not in the index (not indexed, excluded, offline or still being scanned)."""


def _stopper(cn, attr):
    """SQLite progress handler: stop the query past cn.<attr>.  It holds cn only weakly: a handler
    that held cn itself made a cycle (cn -> connection -> handler -> cn), so the connections of a
    client that left stayed open - caches and the mapped index.db, even of a replaced (deleted)
    one - until a full garbage collection (live searchd: 545 MB resident after 8 hours)."""
    import weakref
    ref = weakref.ref(cn)

    def handler():
        c = ref()
        return 1 if c is not None and time.perf_counter() > getattr(c, attr) else 0
    return handler


class _Conn:
    """Per-thread read-only connections, reopened when the files are replaced (rebuild)."""

    def __init__(self):
        self.idx = None
        self.con = None          # content.db: words inside files (may be queried from a helper thread)
        self.trm = None          # content.db again: the typo dictionary (this thread only)
        self.ino = (None, None)
        self.gen = 0             # Engine.gen when these connections were opened (the limits they use)
        self.checked = 0.0
        self.data_version = None
        self.dirgen = None
        self.paths = {}          # dir id -> (path, root eid)
        self.roots = {}          # root eid -> dict
        self.deadline = 0.0
        self.cdeadline = 0.0     # the content connection's own deadline (it may run on a helper thread)
        self.cfut = None         # the content look-up still running for this connection, if any


class Engine:
    def __init__(self, cfg, catalog, usage, index_db, content_db):
        self.cfg = cfg
        self.catalog = catalog
        self.usage = usage
        self.index_db = index_db
        self.content_db = content_db
        self.tl = threading.local()
        self._pool = []                       # idle _Conn sets (see release)
        self._pool_lock = threading.Lock()
        self.pool = None                      # the content look-up threads (apply_limits)
        self.workers = 0
        self.apply_limits(getattr(cfg, "limits", None))
        self.stale = []                       # paths found missing; searchd tells the indexer
        self._menu = ({}, None, 0.0)          # the start menu's own launch counts (read-only extra signal)

    def menu_usage(self):
        """{'app:<id>.desktop': launches} from the start menu's usage.json (it keeps counting its own)."""
        counts, stamp, checked = self._menu
        now = time.monotonic()
        if now - checked > 10:
            import others
            path = others.app_file("startmenu", "config", "usage.json")
            try:
                st = os.stat(path).st_mtime_ns
            except OSError:
                st = None
            if st != stamp:
                counts = {}
                if st is not None:
                    try:
                        import json
                        with open(path, encoding="utf-8") as f:
                            raw = json.load(f)
                        counts = {"app:" + k: float(v) for k, v in raw.items() if isinstance(v, (int, float))}
                    except (OSError, ValueError, AttributeError):
                        counts = {}
            self._menu = (counts, st, now)
        return counts

    def app_boost(self, key, now):
        b = self.usage.boost(key, now)
        n = self.menu_usage().get(key)
        if n:
            b = max(b, min(14.0, 4.0 * math.log2(1.0 + n)))
        return b

    def apply_limits(self, limits=None):
        """The memory limits in force (config.Config().limits; None = today's values): idle
        connection sets kept, content look-up threads, page cache / mapping of new connections,
        calculator answers kept.  Called at the start and after a settings reload."""
        global CALC_MAX
        lim = dict(C.FULL_LIMITS, **(limits or {}))
        dbkey = tuple(lim[k] for k in ("read_cache_kb", "small_cache_kb", "mmap_mb"))
        if dbkey != getattr(self, "_dbkey", dbkey):
            self.gen += 1                      # sets opened before keep their old cache / mapping: reopened
        self._dbkey = dbkey
        db.configure(lim)
        import extract
        extract.configure(lim)                 # the preview excerpts (searchd's snippet) run the extractors too
        CALC_MAX = int(lim["calc_cache"])
        self.POOL = int(lim["pool"])
        n = max(1, int(lim["content_workers"]))
        if n != self.workers:
            from concurrent.futures import ThreadPoolExecutor
            old, self.pool, self.workers = self.pool, ThreadPoolExecutor(max_workers=n, thread_name_prefix="content"), n
            if old is not None:
                old.shutdown(wait=False)       # running look-ups finish; their threads then end
        with self._pool_lock:
            # the sets kept must also follow the new page cache / mapping: one kept with the old
            # values held a 256 MB mapping of index.db under the cap until searchd restarted
            keep = [cn for cn in self._pool if cn.gen == self.gen][:self.POOL]
            extra = [cn for cn in self._pool if not any(cn is k for k in keep)]
            self._pool = keep
        for cn in extra:
            self._close(cn)

    # ------------------------------------------------------------------------ connections
    POOL = 4                                  # idle connection sets kept for the next request (apply_limits)
    gen = 0                                   # the database limits' generation; a set of another one is reopened

    def release(self):
        """End of a request (searchd calls it): this thread's connections go back to the pool, so a
        client that sits idle holds none.  A set for files that were replaced (rebuild), or one
        more than the pool keeps, is closed."""
        cn = getattr(self.tl, "cn", None)
        if cn is None:
            return
        self.tl.cn = None
        if cn.ino == (_ino(self.index_db), _ino(self.content_db)) and cn.idx is not None and cn.gen == self.gen:
            with self._pool_lock:
                if len(self._pool) < self.POOL:
                    self._pool.append(cn)
                    return
        self._close(cn)

    def drop_stale(self):
        """Close idle connections to database files that were replaced (searchd: on a rebuild),
        so the old, deleted files are not kept mapped and open."""
        now = (_ino(self.index_db), _ino(self.content_db))
        with self._pool_lock:
            stale = [cn for cn in self._pool if cn.ino != now]
            self._pool = [cn for cn in self._pool if cn.ino == now]
        for cn in stale:
            self._close(cn)
        return len(stale)

    def _close(self, cn):
        fut = cn.cfut
        if fut is not None and not fut.done():
            try:
                fut.result(timeout=2)              # a content look-up on a helper thread still uses cn.con
            except Exception:
                pass
        for c in (cn.idx, cn.con, cn.trm):
            if c is not None:
                try:
                    c.close()
                except sqlite3.Error:
                    pass
        cn.idx = cn.con = cn.trm = None
        cn.paths, cn.roots, cn.cfut = {}, {}, None

    def conn(self):
        cn = getattr(self.tl, "cn", None)
        if cn is None:
            with self._pool_lock:
                cn = self._pool.pop() if self._pool else None
            cn = self.tl.cn = cn or _Conn()
        now = time.monotonic()
        if now - cn.checked > 2 or cn.idx is None:
            cn.checked = now
            ino = (_ino(self.index_db), _ino(self.content_db))
            if ino != cn.ino or cn.idx is None or cn.gen != self.gen:
                for c in (cn.idx, cn.con, cn.trm):
                    if c is not None:
                        try:
                            c.close()
                        except sqlite3.Error:
                            pass
                cn.idx = cn.con = cn.trm = None
                cn.ino, cn.gen = ino, self.gen
                cn.paths, cn.roots, cn.data_version = {}, {}, None
                if ino[0] is not None:
                    try:
                        cn.idx = db.connect(self.index_db, readonly=True, big_cache=True)
                        cn.idx.execute("SELECT 1 FROM entries LIMIT 1").fetchone()
                        cn.idx.set_progress_handler(_stopper(cn, "deadline"), 2000)
                    except sqlite3.Error:
                        cn.idx = None
                if ino[1] is not None:
                    try:
                        cn.con = db.connect(self.content_db, readonly=True)
                        cn.con.execute("SELECT 1 FROM cfts LIMIT 1").fetchone()
                        cn.con.set_progress_handler(_stopper(cn, "cdeadline"), 400)
                        cn.trm = db.connect(self.content_db, readonly=True)
                        cn.trm.set_progress_handler(_stopper(cn, "deadline"), 2000)
                    except sqlite3.Error:
                        cn.con = cn.trm = None
            # a file that exists but could not be opened yet is tried again at the next search, not
            # only when it is replaced: the indexer creates a new database file first and its tables a
            # moment later, and a connection that looked in between stayed blind for good (seen after
            # an index rebuild: words inside files not found until searchd was restarted)
            if (ino[0] is not None and cn.idx is None) or (ino[1] is not None and cn.con is None):
                cn.ino = (None, None)
                cn.checked = 0.0
        if cn.idx is not None:
            try:
                cn.deadline = time.perf_counter() + 1
                dv = cn.idx.execute("PRAGMA data_version").fetchone()[0]
                if dv != cn.data_version:
                    cn.data_version = dv
                    g = cn.idx.execute("SELECT v FROM meta WHERE k='dirgen'").fetchone()
                    g = g[0] if g else None
                    if g != cn.dirgen:
                        cn.dirgen = g
                        cn.paths = {}
                    cn.roots = {r[0]: {"eid": r[0], "path": r[1], "online": bool(r[2]), "network": bool(r[3]),
                                       "state": r[4], "content": bool(r[5])}
                                for r in cn.idx.execute("SELECT eid, path, online, network, state, content FROM roots")}
            except sqlite3.Error:
                cn.idx = None
        return cn

    def _dir(self, cn, did):
        """(path, root eid) of a folder id; (None, None) when it is gone."""
        hit = cn.paths.get(did)
        if hit is not None:
            return hit
        chain = []
        cur = did
        base = None
        while True:
            hit = cn.paths.get(cur)
            if hit is not None:
                base = hit
                break
            row = cn.idx.execute("SELECT parent, name FROM entries WHERE id=?", (cur,)).fetchone()
            if row is None:
                return (None, None)
            if row[0] == 0:
                base = (row[1], cur)
                cn.paths[cur] = base
                break
            chain.append((cur, row[1]))
            cur = row[0]
            if len(chain) > 200:
                return (None, None)
        path, root = base
        if len(cn.paths) > 60000:
            cn.paths.clear()
        for cid, name in reversed(chain):
            path = path.rstrip("/") + "/" + name
            cn.paths[cid] = (path, root)
        return (path, root)

    # ------------------------------------------------------------------------ apps and settings
    def _score_item(self, it, qf, qwords):
        mname = getattr(it, "match_name", it.name)
        mwords = getattr(it, "mwords", it.words)
        is_inst = getattr(it, "install", False)
        if is_inst and len(qwords) >= 2 and qwords[0] == "install":
            rest = qwords[1:]
            mq = match_quality(" ".join(rest), rest, mname, mwords)
            if mq:
                s = APP_SCORE[mq]
                if s < 90 and len(rest) == 1 and rest[0] in mwords:
                    s = 90
                return s, "name"
        mq = match_quality(qf, qwords, mname, mwords)
        if mq:
            s = APP_SCORE[mq]
            if s < 90 and qf in mwords:
                s = 90                                   # one whole word of the name: "chrome" -> Google Chrome
            return s, "name"
        best = 0
        for k in it.kfold:
            if k == qf:
                best = max(best, 80)
            elif k.startswith(qf):
                best = max(best, 70)
            elif len(qf) >= 3 and qf in k:
                best = max(best, 46)
        if best < 62 and qwords and all(any(w.startswith(qw) for w in it.kwords) or
                                        any(w.startswith(qw) for w in mwords) for qw in qwords):
            best = max(best, 62)
        if best:
            return best, "keyword"
        if len(qf) >= 4:
            lim = typo_limit(qf)
            total = 0
            for qw in qwords or [qf]:
                l = typo_limit(qw)
                if l == 0:
                    if not any(w.startswith(qw) for w in mwords):
                        return 0, ""
                    continue
                # a typo rarely hits the first two letters at once: only words sharing one of them are measured
                d = min((min(edit_distance(qw, w[:len(qw)], l), edit_distance(qw, w[:len(qw) + 1], l))
                         for w in mwords if w[:1] == qw[0] or w[1:2] == qw[1] or w[:1] == qw[1]), default=9)
                if d > l:
                    return 0, ""
                total += d
            if 0 < total <= lim:
                return 44 - 7 * total, "fuzzy"
        return 0, ""

    def _catalog_hits(self, variants, cat, now):
        short = len(variants[0][1]) <= self.cfg["results"]["short_query"]
        bonus_app = self.cfg["results"].get("app_bonus", 30)
        bonus_set = self.cfg["results"].get("setting_bonus", 20)
        out = []
        for it in self.catalog.items:
            if cat == "apps" and it.type != "app":
                continue
            if cat == "settings" and it.type != "setting":
                continue
            best, how, vq = 0, "", ""
            for q, qf, qwords, penalty in variants:
                s, h = self._score_item(it, qf, qwords)
                s -= penalty * 4
                if s > best:
                    best, how, vq = s, h, qf
            if best <= 0:
                continue
            is_inst = getattr(it, "install", False)
            score = best + self.app_boost(it.key, now) + self.usage.pick_boost(variants[0][1], it.key, now)
            if is_inst:
                score += max(0, bonus_app - 12)
            else:
                score += bonus_app if it.type == "app" else bonus_set
                if short:
                    score += 10 if it.type == "app" else 6
            d = it.to_dict()
            d["score"] = score
            d["match"] = how
            d["cat"] = "apps" if it.type == "app" else "settings"
            out.append(d)
        return out

    # ------------------------------------------------------------------------ files: candidates
    def _fts(self, cn, expr, limit, desc=False, kinds=None):
        try:
            if kinds:
                sql = ("SELECT e.id FROM nfts JOIN entries e ON e.id = nfts.rowid WHERE nfts MATCH ? AND e.kind IN (%s) "
                       "ORDER BY nfts.rowid %s LIMIT ?" % (",".join(str(k) for k in kinds), "DESC" if desc else "ASC"))
            else:
                sql = "SELECT rowid FROM nfts WHERE nfts MATCH ? ORDER BY rowid %s LIMIT ?" % ("DESC" if desc else "ASC")
            return [r[0] for r in cn.idx.execute(sql, (expr, limit))]
        except sqlite3.Error:
            return []

    def _rows(self, cn, ids):
        out = {}
        ids = list(ids)
        try:
            for i in range(0, len(ids), 400):
                part = ids[i:i + 400]
                for r in cn.idx.execute("SELECT id, parent, name, flags, kind, size, mtime, cstate FROM entries "
                                        "WHERE id IN (%s)" % ",".join("?" * len(part)), part):
                    out[r[0]] = r
        except sqlite3.Error:
            pass
        return out

    def _terms(self, cn, word):
        """Dictionary words that contain `word` (infix) or are a typo away from it: [(term, how, distance)]."""
        out = {}
        if cn.trm is None or len(word) < 3:
            return []
        try:
            for (t,) in cn.trm.execute("SELECT t FROM terms WHERE terms MATCH ? LIMIT 60", ('"%s"' % word,)):
                if not t.startswith(word):
                    out[t] = ("infix", 0)
            lim = typo_limit(word)
            if lim:
                tri = trigrams(word)
                expr = " OR ".join('"%s"' % t for t in tri)
                n = len(word)
                for (t,) in cn.trm.execute("SELECT t FROM terms WHERE terms MATCH ? AND length(t) BETWEEN ? AND ? "
                                           "ORDER BY rank LIMIT 250", (expr, n - lim, n + 12)):
                    if t in out or t.startswith(word):
                        continue
                    d = min(edit_distance(word, t[:n], lim), edit_distance(word, t[:n + 1], lim),
                            edit_distance(word, t[:n - 1], lim) if n > 4 else 9)
                    if d <= lim:
                        out[t] = ("fuzzy", d)
        except sqlite3.Error:
            pass
        res = [(t, h, d) for t, (h, d) in out.items()]
        res.sort(key=lambda x: (x[1] != "infix", x[2], len(x[0])))
        return res[:40]

    def _file_hits(self, cn, variants, cat, now, want):
        """[(score, row, how, variant folded query)] for files and folders, best first (not yet path-checked)."""
        if cn.idx is None:
            return []
        kinds = CAT_KINDS.get(cat)
        if cat == "files":
            kinds = (db.K_OTHER, db.K_ARCHIVE, db.K_CODE, db.K_PROGRAM)
        scored = {}

        def consider(ids, qf, qwords, penalty, forced=None):
            new = [i for i in ids if i not in scored]
            if not new:
                return
            for eid, r in self._rows(cn, new).items():
                name = r[2]
                if forced is None:
                    mq = match_quality(qf, qwords, name)
                    if mq == NONE:
                        continue
                    s, how = NAME_SCORE[mq], "name"
                else:
                    s, how = forced
                scored[eid] = (s - penalty * 5, r, how, qf)

        for q, qf, qwords, penalty in variants:
            if not qwords:
                continue
            phrase = " ".join(qwords)
            a = '^"%s"*' % phrase
            b = " ".join('"%s"*' % w for w in qwords)
            na, nb = (60, 120) if len(qf) < 2 else (120, 250)     # one letter matches everything: look at fewer
            consider(self._fts(cn, a, na, False, kinds) + self._fts(cn, a, na, True, kinds), qf, qwords, penalty)
            consider(self._fts(cn, b, nb, False, kinds) + self._fts(cn, b, nb, True, kinds), qf, qwords, penalty)
            if time.perf_counter() > cn.deadline:
                break
        good = sum(1 for v in scored.values() if v[0] >= 60)
        # words spread over the name and its folders: "project notes hotkeys"
        q, qf, qwords, _ = variants[0]
        if len(qwords) >= 2 and good < want and time.perf_counter() < cn.deadline:
            for w in sorted(set(qwords), key=len, reverse=True)[:2]:
                ids = self._fts(cn, '"%s"*' % w, 150, False, kinds) + self._fts(cn, '"%s"*' % w, 150, True, kinds)
                new = [i for i in ids if i not in scored]
                rows = self._rows(cn, new)
                for eid, r in rows.items():
                    words = split_words(r[2])
                    rest = [x for x in qwords if not any(wd.startswith(x) for wd in words)]
                    if not rest:
                        continue
                    ppath, _root = self._dir(cn, r[1])
                    if ppath is None:
                        continue
                    pf = fold(ppath)
                    if all(x in pf for x in rest):
                        scored[eid] = (56 - 3 * len(rest), r, "path", qf)
        # typos and letters from the middle of a word, only when little was found
        good = sum(1 for v in scored.values() if v[0] >= 50)
        if good < min(want, 3) and cn.trm is not None and time.perf_counter() < cn.deadline:
            for q, qf, qwords, penalty in variants:
                if not qwords or len(qwords) > 4:
                    continue
                last = qwords[-1]
                terms = self._terms(cn, last)
                if not terms:
                    continue
                head = " ".join('"%s"*' % w for w in qwords[:-1])
                for how in ("infix", "fuzzy"):
                    group = [t for t in terms if t[1] == how]
                    if not group:
                        continue
                    expr = (head + " " if head else "") + "(" + " OR ".join('"%s"' % t[0] for t in group) + ")"
                    dist = min(t[2] for t in group)
                    base = 50 if how == "infix" else 40 - 7 * dist
                    ids = self._fts(cn, expr, 200, False, kinds) + self._fts(cn, expr, 200, True, kinds)
                    consider(ids, qf, qwords, penalty, forced=(base, how))
                if time.perf_counter() > cn.deadline:
                    break
        return list(scored.values())

    def _content_ids(self, cn, variants, deadline):
        """The SQL half of the content search (content.db only), safe to run on a helper thread while
        the names are searched: [(penalty, [(id, rank)...])] for the first variant that matches."""
        if cn.con is None:
            return []
        cn.cdeadline = deadline
        for q, qf, qwords, penalty in variants[:2]:
            words = [w for w in qwords if len(w) >= 2]
            if not words or len(qf) < 3:
                continue
            m = re.fullmatch(r'\s*"([^"]+)"\s*', q)
            if m:
                expr = '"%s"' % " ".join(query_words(m.group(1)))
            else:
                # the word being typed counts as a beginning only from 4 letters on: shorter beginnings
                # match so many different words that collecting them alone would take tens of ms
                expr = " ".join('"%s"' % w for w in words[:-1])
                expr += (" " if expr else "") + ('"%s"*' % words[-1] if len(words[-1]) >= 4 else '"%s"' % words[-1])
            ids = []
            try:
                cn.cdeadline = min(deadline, time.perf_counter() + 0.004)
                try:
                    ids = [(r[0], r[1]) for r in cn.con.execute(
                        "SELECT rowid, rank FROM cfts WHERE cfts MATCH ? ORDER BY rank LIMIT 60", (expr,))]
                except sqlite3.OperationalError:
                    # too many matches to rank in time: take the newest ones unranked
                    cn.cdeadline = min(deadline, time.perf_counter() + 0.008)
                    ids = [(r[0], -1.0) for r in cn.con.execute(
                        "SELECT rowid FROM cfts WHERE cfts MATCH ? ORDER BY rowid DESC LIMIT 80", (expr,))]
            except sqlite3.Error:
                ids = []
            if ids:
                return [(penalty, ids)]
        return []

    def _content_rows(self, cn, found):
        """{id: (score, row)} for what _content_ids found (reads index.db: caller's thread only)."""
        out = {}
        for penalty, ids in found:
            rows = self._rows(cn, [i for i, _ in ids])
            for rank_i, (eid, rank) in enumerate(ids):
                r = rows.get(eid)
                if r is None or r[7] != db.C_DONE:
                    continue
                s = 34 - min(10, rank_i * 0.25) - penalty * 5
                if eid not in out or out[eid][0] < s:
                    out[eid] = (s, r)
        return out

    def _content_hits(self, cn, variants, now, known):
        """Documents whose text holds the words: {id: (score, row)} (both halves, one after the other)."""
        if cn.con is None or cn.idx is None:
            return {}
        return self._content_rows(cn, self._content_ids(cn, variants, cn.deadline))

    # ------------------------------------------------------------------------ files: final ranking
    def _file_item(self, cn, r, score, how, now, base=None, verify=True):
        eid, parent, name, flags, kind, size, mtime, cstate = r
        if parent == 0:
            return None                                    # a location's own top folder
        ppath, root_eid = self._dir(cn, parent)
        if ppath is None:
            return None
        root = cn.roots.get(root_eid)
        if root is None or not root["online"]:
            return None
        path = ppath.rstrip("/") + "/" + name
        if base is not None and not path.startswith(base):
            return None
        depth = path.count("/") - root["path"].count("/")
        rel = path[len(root["path"]):]
        hidden = "/." in rel
        s = score
        s -= min(12.0, max(0, depth - 3) * 1.5)
        if hidden:
            s -= 18
        if root["path"] == HOME or root["path"].startswith(HOME + "/"):
            s += 4
        elif root["network"]:
            s -= 4
        age = now - mtime
        if mtime and age < 86400:
            s += 8
        elif mtime and age < 7 * 86400:
            s += 6
        elif mtime and age < 30 * 86400:
            s += 4
        elif mtime and age < 365 * 86400:
            s += 1.5
        is_dir = bool(flags & db.F_DIR) or kind == db.K_FOLDER
        if is_dir:
            s += 2
        elif kind == db.K_DOC:
            s += 2
        lowname = name.lower()
        if lowname.endswith((".bak", ".old", ".orig", "~")) or ".bak" in lowname or ".pre-" in lowname or \
                BACKUP_WORDS & set(split_words(os.path.basename(ppath))):
            s -= 8
        key = "file:" + path
        s += self.usage.boost(key, now)
        if verify and not root["network"]:
            if not os.path.lexists(path):
                self.stale.append(path)
                return None
        return {"type": "folder" if is_dir else "file", "key": key, "name": name, "path": path, "dir": ppath,
                "kind": db.KIND_NAMES[kind], "cat": KIND_CAT.get(kind, "files"), "size": size, "mtime": mtime,
                "score": s, "match": how, "hidden": hidden, "link": bool(flags & db.F_LINK),
                "content": cstate == db.C_DONE, "network": root["network"]}

    # ------------------------------------------------------------------------ search
    def search(self, q, cat="all", limit=None, base=None, flat=False, types=None):
        """Ranked results for a typed query.  Returns a dict (see README: API)."""
        t0 = time.perf_counter()
        now = time.time()
        q = q.strip()
        m = re.match(r"^([a-z]+):\s*(.*)$", q, re.I)
        if m and m.group(1).lower() in PREFIXES:
            cat, q = PREFIXES[m.group(1).lower()], m.group(2).strip()
        if cat not in CATS and cat != "files":
            cat = "all"
        per_group = self.cfg["results"]["per_group"]
        if limit is None:
            limit = 8 if cat == "all" else 30
        res = {"q": q, "cat": cat, "best": None, "groups": [], "items": []}
        if not q:
            res["took_ms"] = round((time.perf_counter() - t0) * 1000, 2)
            return res
        qf = fold(q)
        variants = [(q, qf, query_words(q), 0)]
        for v in layout_variants(q):
            variants.append((v, fold(v), query_words(v), 1))
        if base:
            base = os.path.normpath(os.path.expanduser(base)).rstrip("/") + "/"
        cn = self.conn()
        cn.deadline = time.perf_counter() + 0.18
        self.catalog.refresh()
        items = []
        want_files = types is None or "file" in types
        if cat in ("all", "apps", "settings") and (types is None or "app" in types or "setting" in types):
            hits = self._catalog_hits(variants, cat, now)
            if types is not None:
                hits = [h for h in hits if h["type"] in types]
            items += hits
        if cat not in ("apps", "settings", "web") and want_files:
            want = limit if cat != "all" else per_group * 3
            # the words inside documents are looked up on a helper thread while the names are searched here
            fut = None
            if cat in ("all", "documents", "files") and cn.con is not None and (cn.cfut is None or cn.cfut.done()):
                fut = cn.cfut = self.pool.submit(self._content_ids, cn, variants, cn.deadline)
            hits = self._file_hits(cn, variants, cat, now, want)
            content = {}
            if fut is not None:
                try:
                    # the names are ready: the words inside files get a little longer, then this
                    # keystroke goes out without them (a straggler is skipped, never queued behind)
                    content = self._content_rows(cn, fut.result(timeout=0.012))
                except Exception:
                    try:
                        cn.con.interrupt()
                    except Exception:
                        pass
                    content = {}
            by_id = {}
            for s, r, how, vq in hits:
                by_id[r[0]] = [s, r, how, vq]
            for eid, (s, r) in content.items():
                if cat == "documents" and r[4] != db.K_DOC:
                    continue
                if eid in by_id:
                    by_id[eid][0] += 5
                else:
                    by_id[eid] = [s, r, "content", qf]
            if len(qf) <= self.cfg["results"]["short_query"]:
                # a few letters: apps and settings first; a file only wins when it is exactly that name
                for v in by_id.values():
                    if v[0] < NAME_SCORE[EXACT]:
                        v[0] -= 8
            ranked = sorted(by_id.values(), key=lambda x: (-x[0], -x[1][6]))
            taken = 0
            for s, r, how, vq in ranked[:max(160, limit * 6)]:
                it = self._file_item(cn, r, s, how, now, base)
                if it is None:
                    continue
                it["score"] += self.usage.pick_boost(qf, it["key"], now)
                items.append(it)
                taken += 1
                if taken >= max(60, limit * 3):
                    break
        if cat == "all" and types is None:
            items += self._specials(q, qf, now)
        items.sort(key=lambda it: -it["score"])
        web = None
        if self.cfg["web"]["enabled"] and cat in ("all", "web") and types is None:
            web = {"type": "web", "key": "web:" + q, "name": q, "sub": "See web results", "cat": "web", "score": 0,
                   "url": self.cfg["web"]["url"].replace("{q}", _urlquote(q)), "argv": list(self.cfg["web"]["command"])}
        if flat or cat not in ("all",):
            res["items"] = items[:limit]
            if cat == "web":
                res["items"] = [web] if web else []
            res["best"] = res["items"][0] if res["items"] else None
        else:
            res["best"] = items[0] if items else web
            groups = {}
            for it in items[1:] if items else []:
                groups.setdefault(it["cat"], []).append(it)
            order = sorted(groups, key=lambda c: -groups[c][0]["score"])
            for c in order:
                res["groups"].append({"cat": c, "title": CAT_TITLES.get(c, c.title()), "items": groups[c][:per_group],
                                      "more": max(0, len(groups[c]) - per_group)})
            if web is not None and res["best"] is not web:
                res["groups"].append({"cat": "web", "title": CAT_TITLES["web"], "items": [web], "more": 0})
        res["took_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        res["partial"] = time.perf_counter() > cn.deadline
        return res

    def _specials(self, q, qf, now):
        """Things that are not looked up: a sum, a path typed in full, a web address."""
        out = []
        calc = calculate_detail(q)
        if calc is not None:
            item = {"type": "calc", "key": "calc:" + q, "name": calc["name"], "sub": calc["sub"],
                    "value": calc["value"], "num_value": calc["num_value"], "unit": calc["unit"],
                    "cat": "answers", "score": 200 if calc["confident"] else 45}
            if calc["expr"]:
                item["argv"] = [calc_bin(), "--expr", calc["expr"]]
            out.append(item)
        if q[:1] in ("/", "~") and len(q) > 1:
            p = os.path.expanduser(q)
            cn = self.conn()
            net = any(r["network"] and (p == r["path"] or p.startswith(r["path"].rstrip("/") + "/"))
                      for r in cn.roots.values()) or p.startswith(("/mnt/", "/net/", "/run/user/"))
            if not net:
                try:
                    st = os.stat(p)
                    is_dir = os.path.isdir(p)
                    pp = os.path.normpath(p)
                    out.append({"type": "folder" if is_dir else "file", "key": "file:" + pp,
                                "name": os.path.basename(pp) or pp, "path": pp, "dir": os.path.dirname(pp),
                                "kind": "folder" if is_dir else "other", "cat": "folders" if is_dir else "files",
                                "size": 0 if is_dir else st.st_size, "mtime": int(st.st_mtime), "score": 140,
                                "match": "path", "hidden": False, "link": False, "content": False, "network": False})
                    if is_dir and q.endswith("/"):
                        names = sorted(os.listdir(pp), key=str.lower)[:400]
                    else:
                        names = []
                    stem = ""
                except OSError:
                    pp, stem = os.path.dirname(p), fold(os.path.basename(p))
                    try:
                        names = sorted(os.listdir(pp), key=str.lower)[:4000] if stem else []
                    except OSError:
                        names = []
                n = 0
                for nm in names:
                    if stem and not fold(nm).startswith(stem):
                        continue
                    if nm.startswith(".") and not stem.startswith("."):
                        continue
                    full = os.path.join(pp, nm)
                    try:
                        st = os.lstat(full)
                    except OSError:
                        continue
                    is_dir = os.path.isdir(full)
                    out.append({"type": "folder" if is_dir else "file", "key": "file:" + full, "name": nm, "path": full,
                                "dir": pp, "kind": "folder" if is_dir else "other",
                                "cat": "folders" if is_dir else "files", "size": 0 if is_dir else st.st_size,
                                "mtime": int(st.st_mtime), "score": 120 - n, "match": "path", "hidden": False,
                                "link": False, "content": False, "network": False})
                    n += 1
                    if n >= 8:
                        break
        elif _URL.match(q) and " " not in q:
            url = q if q.lower().startswith("http") else "https://" + q
            out.append({"type": "url", "key": "url:" + url, "name": url, "sub": "Open in browser", "url": url,
                        "argv": list(self.cfg["web"]["command"]), "cat": "web", "score": 96})
        return out

    # ------------------------------------------------------------------------ the empty box
    def home(self):
        """What the flyout shows before anything is typed: top apps, recent files, recent searches."""
        self.catalog.refresh()
        cfg = self.cfg["flyout"]
        apps = []
        now = time.time()
        keys = self.usage.top("app:", cfg["top_apps"] * 2)
        menu = self.menu_usage()
        keys += [k for k in sorted(menu, key=lambda k: -menu[k]) if k not in keys]
        for key in keys:
            it = self.catalog.by_key.get(key)
            if it is not None and it.type == "app" and not getattr(it, "install", False):
                apps.append(it.to_dict())
            if len(apps) >= cfg["top_apps"]:
                break
        cn = self.conn()
        recent, seen = [], set()
        cand = [(k[5:], t) for k, t in self.usage.recent("file:", 40)]
        cand += self.catalog.recent_files(60)
        cand.sort(key=lambda x: -x[1])
        for path, t in cand:
            if path in seen:
                continue
            seen.add(path)
            if not self._shown(cn, path):
                continue
            try:
                st = os.lstat(path)
            except OSError:
                continue
            is_dir = os.path.isdir(path)
            recent.append({"type": "folder" if is_dir else "file", "key": "file:" + path, "name": os.path.basename(path),
                           "path": path, "dir": os.path.dirname(path), "size": 0 if is_dir else st.st_size,
                           "mtime": int(st.st_mtime), "used": t, "cat": "folders" if is_dir else "files",
                           "kind": "folder" if is_dir else "other", "link": False, "hidden": False, "network": False})
            if len(recent) >= cfg["recent"]:
                break
        searches = self.usage.recent_searches(8) if self.cfg["results"]["history"] else []
        return {"apps": apps, "recent": recent, "searches": searches}

    def _shown(self, cn, path):
        """A recent file is listed only when it is on a local, online, indexed place (never touch shares here)."""
        for r in cn.roots.values():
            if path.startswith(r["path"].rstrip("/") + "/"):
                return r["online"] and not r["network"] and self.lookup(path) is not None
        return False

    # ------------------------------------------------------------------------ single paths / folders
    def lookup(self, path):
        """Index row of a path, or None when it is not indexed."""
        cn = self.conn()
        if cn.idx is None:
            return None
        path = os.path.normpath(path)
        best = None
        for r in cn.roots.values():
            if (path == r["path"] or path.startswith(r["path"].rstrip("/") + "/")) and \
                    (best is None or len(r["path"]) > len(best["path"])):
                best = r
        if best is None:
            return None
        cur = best["eid"]
        row = None
        rel = path[len(best["path"]):].strip("/")
        try:
            if not rel:
                return cn.idx.execute("SELECT id, parent, name, flags, kind, size, mtime, cstate FROM entries WHERE id=?",
                                      (cur,)).fetchone()
            for part in rel.split("/"):
                row = cn.idx.execute("SELECT id, parent, name, flags, kind, size, mtime, cstate FROM entries "
                                     "WHERE parent=? AND name=?", (cur, part)).fetchone()
                if row is None:
                    return None
                cur = row[0]
        except sqlite3.Error:
            return None
        return row

    def covers(self, path):
        """Can a search inside `path` be answered from the index?  (root dict, folder id) or raises NotCovered."""
        cn = self.conn()
        if cn.idx is None:
            raise NotCovered("no index yet")
        path = os.path.normpath(path)
        row = self.lookup(path)
        if row is None or not row[3] & db.F_DIR:
            raise NotCovered("not indexed")
        if row[3] & db.F_SKIPPED:
            raise NotCovered("folder is skipped")
        _p, root_eid = self._dir(cn, row[0])
        root = cn.roots.get(root_eid)
        if root is None or not root["online"]:
            raise NotCovered("location offline")
        if root["state"] != db.R_COMPLETE:
            raise NotCovered("location is still being indexed")
        return root, row[0]

    def find(self, q, base, contents=False, hidden=False, limit=20000, batch=400):
        """Every indexed entry below `base` whose name contains `q` (or matches it as a * ? pattern),
        like a crawl but from the index.  Yields lists of items.  Raises NotCovered."""
        root, did = self.covers(base)
        cn = self.conn()
        cn.deadline = cn.cdeadline = time.perf_counter() + 30
        q = q.strip()
        wild = any(c in q for c in "*?")
        esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        if wild:
            pats = [esc.replace("*", "%").replace("?", "_")]
        else:
            pats = ["%" + esc + "%"]
        if not q.isascii():
            more = set()
            for p in pats:
                more.update((p.lower(), p.upper(), p.title(), p.capitalize()))
            pats = sorted(set(pats) | more)
        cond = " OR ".join("e.name LIKE ? ESCAPE '\\'" for _ in pats)
        hid = "" if hidden else " AND NOT (e.flags & 2)"
        sql = ("WITH RECURSIVE sub(id) AS (SELECT ? UNION ALL SELECT e.id FROM entries e JOIN sub ON e.parent = sub.id "
               "WHERE (e.flags & 1)%s) "
               "SELECT e.id, e.parent, e.name, e.flags, e.kind, e.size, e.mtime, e.cstate FROM sub "
               "JOIN entries e ON e.parent = sub.id WHERE (%s)%s" % (hid, cond, hid))
        now = time.time()
        out, total, seen = [], 0, set()

        def emit(r, how):
            it = self._file_item(cn, r, 0, how, now, verify=False)
            if it is not None:
                seen.add(r[0])
                out.append(it)

        for r in cn.idx.execute(sql, [did] + pats):
            emit(r, "name")
            total += 1
            if len(out) >= batch:
                yield out
                out = []
            if total >= limit:
                break
        if contents and cn.con is not None and total < limit:
            words = query_words(q)
            if words:
                expr = " ".join('"%s"' % w for w in words[:-1])
                expr += (" " if expr else "") + '"%s"*' % words[-1]
                base_p = os.path.normpath(base).rstrip("/") + "/"
                try:
                    ids = [r[0] for r in cn.con.execute("SELECT rowid FROM cfts WHERE cfts MATCH ? LIMIT 20000", (expr,))]
                except sqlite3.Error:
                    ids = []
                rows = self._rows(cn, [i for i in ids if i not in seen])
                for r in rows.values():
                    if r[7] != db.C_DONE or (not hidden and r[3] & db.F_HIDDEN):
                        continue
                    it = self._file_item(cn, r, 0, "content", now, verify=False)
                    if it is None or not it["path"].startswith(base_p):
                        continue
                    if not hidden and it["hidden"]:
                        continue
                    out.append(it)
                    total += 1
                    if len(out) >= batch:
                        yield out
                        out = []
                    if total >= limit:
                        break
        if out:
            yield out

    def stats(self):
        cn = self.conn()
        out = {"entries": 0, "content_docs": 0, "roots": list(cn.roots.values())}
        if cn.idx is not None:
            try:
                cn.deadline = time.perf_counter() + 5
                out["entries"] = cn.idx.execute("SELECT count(*) FROM entries").fetchone()[0]
                out["content_docs"] = cn.idx.execute("SELECT count(*) FROM entries WHERE cstate=2").fetchone()[0]
                out["pending_content"] = cn.idx.execute("SELECT count(*) FROM entries WHERE cstate=1").fetchone()[0]
                out["secret_files"] = cn.idx.execute("SELECT count(*) FROM entries WHERE cstate=3").fetchone()[0]
            except sqlite3.Error:
                pass
        for name, p in (("index_bytes", self.index_db), ("content_bytes", self.content_db)):
            n = 0
            for s in ("", "-wal"):
                try:
                    n += os.path.getsize(p + s)
                except OSError:
                    pass
            out[name] = n
        return out


def _ino(path):
    try:
        st = os.stat(path)
        return (st.st_dev, st.st_ino)
    except OSError:
        return None


def _urlquote(s):
    from urllib.parse import quote_plus
    return quote_plus(s)
