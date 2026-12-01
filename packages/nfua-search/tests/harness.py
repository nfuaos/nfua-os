"""Shared pieces of the Search tests: a sandbox (throwaway HOME + fake drives + private
config/cache/runtime folders), starting / stopping searchd inside it, and an independent check
that the index holds exactly what the rules say it should.

Nothing here reads or writes outside the sandbox folder and a private runtime folder.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
PROJECT = os.path.dirname(TESTS)
DEFAULT_BASE = os.path.join(os.path.expanduser("~"), ".cache", "nfua-search-test")


class Check:
    """Counts checks; prints failures as they happen."""

    def __init__(self):
        self.ok = 0
        self.failed = []

    def __call__(self, cond, what, detail=""):
        if cond:
            self.ok += 1
        else:
            self.failed.append(what)
            print("  FAIL: %s %s" % (what, ("-- " + str(detail)[:400]) if detail != "" else ""), flush=True)
        return bool(cond)

    def section(self, name):
        print("== %s" % name, flush=True)

    def done(self):
        print("\n%d checks passed, %d failed" % (self.ok, len(self.failed)))
        for f in self.failed:
            print("   failed: " + f)
        return 1 if self.failed else 0


def _claim(base, name):
    """The sandbox folder name for this run: `name` itself, or `name-<pid>` while another run holds
    `name` (two runs in one folder trample each other's config, index and files: seen 2026-11-15
    when win10shell --test ran the daemon suite beside a session's own run).  The lock lives as
    long as this process.  Folders `name-<pid>` of runs that are gone are removed (marker checked)."""
    import fcntl
    os.makedirs(base, exist_ok=True)
    for entry in os.listdir(base):
        pre, _, pid = entry.rpartition("-")
        if pre == name and pid.isdigit() and not os.path.exists("/proc/" + pid):
            old = os.path.join(base, entry)
            if os.path.isdir(old) and os.path.exists(os.path.join(old, ".nfua-search-sandbox")):
                shutil.rmtree(old, ignore_errors=True)
        if entry.startswith(name + "-") and entry.endswith(".lock"):
            pid = entry[len(name) + 1:-5]
            if pid.isdigit() and not os.path.exists("/proc/" + pid):
                try:
                    os.unlink(os.path.join(base, entry))
                except OSError:
                    pass
    for cand in (name, "%s-%d" % (name, os.getpid())):
        fd = os.open(os.path.join(base, cand + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _HELD.append(fd)
            if cand != name:
                print("sandbox %s is in use by another run: using %s" % (name, cand), flush=True)
            return cand
        except BlockingIOError:
            os.close(fd)
    raise SystemExit("no sandbox folder free for %s" % name)


_HELD = []


class Sandbox:
    def __init__(self, name="sb", files=2000, seed=1, base=None, fresh=True, config=None):
        base = base or DEFAULT_BASE
        name = _claim(base, name)
        self.root = os.path.join(base, name)
        marker = os.path.join(self.root, ".nfua-search-sandbox")
        if fresh and os.path.exists(self.root):
            if not os.path.exists(marker):
                raise SystemExit("refusing to delete %s: not a sandbox" % self.root)
            shutil.rmtree(self.root)
        if not os.path.exists(marker):
            subprocess.run([sys.executable, os.path.join(TESTS, "gen_tree.py"), self.root, "--files", str(files),
                            "--seed", str(seed)], check=True, stdout=subprocess.DEVNULL)
        self.home = os.path.join(self.root, "home")
        self.rt = tempfile.mkdtemp(prefix="w10s-", dir=os.environ.get("XDG_RUNTIME_DIR") or "/tmp")
        for d in ("cfg", "cache", "data"):
            os.makedirs(os.path.join(self.root, d), exist_ok=True)
        self.cfg_file = os.path.join(self.root, "cfg", "config.json")
        self.config = {"locations": ["~", self.root + "/drives/*", self.root + "/net/*"],
                       "location_options": {self.root + "/net/share": {"network": True}},
                       "pause": {"fullscreen": False, "cpu_percent": 0}, "log_level": "debug", "nightly": ""}
        if config:
            self.config.update(config)
        self.write_config()
        self.log = os.path.join(self.root, "log.txt")
        self.proc = None
        self._client = None

    # ---- environment
    def env(self, **extra):
        e = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": os.environ.get("LANG", "C.UTF-8"),
             "HOME": self.home, "USER": os.environ.get("USER", "user"),
             "XDG_RUNTIME_DIR": self.rt, "XDG_DATA_DIRS": os.path.join(self.root, "share"),
             "XDG_CURRENT_DESKTOP": "XFCE",
             "NFUA_SEARCH_CONFIG_DIR": os.path.join(self.root, "cfg"),
             "NFUA_SEARCH_CACHE_DIR": os.path.join(self.root, "cache"),
             "NFUA_SEARCH_DATA_DIR": os.path.join(self.root, "data"),
             "NFUA_SEARCH_RUNTIME_DIR": self.rt, "NFUA_SEARCH_LOG": self.log, "NFUA_SEARCH_DRYRUN": "1",
             "NFUA_SEARCH_FENCE": self.root}      # locations outside the sandbox are refused (config.fence_dirs)
        e.update(extra)
        return e

    def write_config(self):
        tmp = self.cfg_file + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.config, f, indent=1)
        os.replace(tmp, self.cfg_file)

    @property
    def socket(self):
        return os.path.join(self.rt, "nfua-search-%d.sock" % os.getuid())

    @property
    def index_db(self):
        return os.path.join(self.root, "cache", "index.db")

    @property
    def content_db(self):
        return os.path.join(self.root, "cache", "content.db")

    def p(self, *parts):
        return os.path.join(self.root, *parts)

    def h(self, *parts):
        return os.path.join(self.home, *parts)

    # ---- the daemon
    def start(self, wait=True, timeout=600):
        self.proc = subprocess.Popen([sys.executable, os.path.join(PROJECT, "searchd.py")], env=self.env(),
                                     stdin=subprocess.DEVNULL, start_new_session=True)
        t0 = time.time()
        while time.time() - t0 < 15:
            if os.path.exists(self.socket) and self.call("ping"):
                break
            time.sleep(0.05)
        else:
            raise RuntimeError("searchd did not come up")
        if wait:
            self.wait_idle(timeout)
        return self

    def indexer_pid(self):
        st = self.call("status") or {}
        return (st.get("indexer") or {}).get("pid")

    def stop(self, timeout=15):
        if self.proc is None:
            return
        self.close_client()
        try:
            self.call("quit")
            self.proc.wait(timeout)
        except Exception:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except OSError:
                pass
            self.proc.wait(5)
        self.proc = None

    def kill(self, sig=signal.SIGKILL):
        """Kill searchd and its indexer the hard way."""
        self.close_client()
        if self.proc is not None:
            try:
                os.killpg(self.proc.pid, sig)
            except OSError:
                pass
            self.proc.wait(10)
            self.proc = None

    def cleanup(self):
        self.stop()
        shutil.rmtree(self.rt, ignore_errors=True)

    # ---- talking to it
    def client(self):
        if self._client is None:
            sys.path.insert(0, PROJECT)
            import client
            self._client = client.Client(self.socket, timeout=60)
        return self._client

    def close_client(self):
        if self._client is not None:
            self._client.close()
            self._client = None

    def call(self, op, **kw):
        try:
            return self.client().request(op, **kw)
        except (OSError, ValueError):
            self.close_client()
            return None

    def search(self, q, **kw):
        return self.call("search", q=q, **kw)

    def results(self, q, **kw):
        """Flat list of result items for a query (best first)."""
        r = self.search(q, **kw)
        if not r:
            return []
        if r.get("items"):
            return r["items"]
        out = [r["best"]] if r.get("best") else []
        for g in r.get("groups") or []:
            out += g["items"]
        return out

    def names(self, q, **kw):
        return [i["name"] for i in self.results(q, **kw) if i["type"] != "web"]

    def paths(self, q, **kw):
        return [i.get("path") for i in self.results(q, **kw) if i.get("path")]

    def find(self, q, base, **kw):
        out = []
        for r in self.client().stream("find", q=q, base=base, **kw):
            if r.get("ok") is False:
                return r
            out += r.get("batch") or []
        return out

    def status(self):
        return self.call("status") or {}

    def wait_idle(self, timeout=600, settle=0.4):
        """Until the indexer has nothing queued (scans, contents, events)."""
        t0 = time.time()
        quiet = 0
        while time.time() - t0 < timeout:
            st = self.status()
            ix = st.get("indexer") or {}
            roots = ix.get("roots") or []
            busy = ix.get("state") != "idle" or ix.get("jobs") or ix.get("pending_content") or \
                any(r["online"] and r["state"] != "complete" for r in roots) or not roots
            if not busy:
                quiet += 1
                if quiet >= 2:
                    return True
            else:
                quiet = 0
            time.sleep(settle)
        return False

    def wait_for(self, fn, timeout=8, step=0.1):
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                if fn():
                    return True
            except Exception:
                pass
            time.sleep(step)
        return False


# ------------------------------------------------------------------------------------ verification

def expected_paths(sb, roots=None):
    """What the index should hold, worked out by walking the sandbox with the exclusion rules
    (a separate walk from the indexer's own; only the rule matcher is shared)."""
    sys.path.insert(0, PROJECT)
    old_home = os.environ.get("HOME")
    os.environ["HOME"] = sb.home
    try:
        import importlib
        import config as C
        importlib.reload(C)
        cfg = C.Config(sb.cfg_file)
        if roots is None:
            roots = [p for p in cfg.expand_locations() if cfg.location_enabled(p)]
        ex = C.Excluder(cfg, roots)
        out = set()
        for root in roots:
            out.add(root)
            stack = [root]
            while stack:
                d = stack.pop()
                try:
                    with os.scandir(d) as it:
                        entries = list(it)
                except OSError:
                    continue
                if ex.dir_marked({e.name for e in entries}):
                    continue
                for e in entries:
                    try:
                        is_dir = e.is_dir(follow_symlinks=False)
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if ex.name_excluded(e.name, is_dir) or ex.path_excluded(e.path):
                        continue
                    try:
                        e.name.encode("utf-8")
                    except UnicodeEncodeError:
                        continue
                    import stat as S
                    if is_dir:
                        out.add(e.path)
                        stack.append(e.path)
                    elif S.S_ISREG(st.st_mode) or S.S_ISLNK(st.st_mode):
                        out.add(e.path)
        return out
    finally:
        if old_home is not None:
            os.environ["HOME"] = old_home


def indexed_paths(sb, online_only=True):
    """Every path in index.db (read with a plain read-only connection)."""
    import sqlite3
    from urllib.parse import quote
    c = sqlite3.connect("file:%s?mode=ro" % quote(sb.index_db), uri=True, timeout=30)
    try:
        rows = c.execute("SELECT id, parent, name FROM entries").fetchall()
        offline = {r[0] for r in c.execute("SELECT eid FROM roots WHERE online=0")} if online_only else set()
    finally:
        c.close()
    by_id = {r[0]: r for r in rows}
    cache = {}

    def path(i):
        p = cache.get(i)
        if p is None:
            _id, parent, name = by_id[i]
            if parent == 0:
                p = (name, i)
            elif parent not in by_id:
                p = ("<orphan>/" + name, None)
            else:
                pp, root = path(parent)
                p = (pp.rstrip("/") + "/" + name, root)
            cache[i] = p
        return p
    out = set()
    for i in by_id:
        p, root = path(i)
        if root in offline:
            continue
        out.add(p)
    return out


def compare(sb, check, what, roots=None):
    exp = expected_paths(sb, roots)
    got = indexed_paths(sb)
    if roots is not None:
        got = {p for p in got if any(p == r or p.startswith(r.rstrip("/") + "/") for r in roots)}
    missing, extra = sorted(exp - got), sorted(got - exp)
    check(not missing, "%s: nothing missing from the index" % what, "%d missing, e.g. %s" % (len(missing), missing[:4]))
    check(not extra, "%s: nothing extra in the index" % what, "%d extra, e.g. %s" % (len(extra), extra[:4]))
    return len(exp)


def integrity(sb, check, what):
    import sqlite3
    for name, tables in ((sb.index_db, ("nfts",)), (sb.content_db, ("cfts", "terms"))):
        try:
            c = sqlite3.connect(name, timeout=30)
            ok = c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            for t in tables:
                c.execute("INSERT INTO %s(%s) VALUES('integrity-check')" % (t, t))
            if name == sb.index_db:
                orphans = c.execute("SELECT count(*) FROM entries e WHERE parent<>0 AND NOT EXISTS "
                                    "(SELECT 1 FROM entries p WHERE p.id=e.parent)").fetchone()[0]
                n_e = c.execute("SELECT count(*) FROM entries").fetchone()[0]
                n_f = c.execute("SELECT count(*) FROM nfts").fetchone()[0]
                ok = ok and orphans == 0 and n_e == n_f
                if orphans or n_e != n_f:
                    print("   orphans=%d entries=%d fts rows=%d" % (orphans, n_e, n_f))
            c.rollback()
            c.close()
        except sqlite3.Error as e:
            ok = False
            print("   %s: %s" % (os.path.basename(name), e))
        check(ok, "%s: %s is sound" % (what, os.path.basename(name)))


def snapshot(root, skip=("cfg", "cache", "data", "log.txt")):
    """{path: (mode, size, mtime_ns, ctime_ns, link target)} of the sandbox's indexed part."""
    out = {}
    for d, dirs, files in os.walk(root):
        if d == root:
            dirs[:] = [x for x in dirs if x not in skip]
            files = [f for f in files if f not in skip]
        for n in dirs + files:
            p = os.path.join(d, n)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            import stat as S
            out[p] = (st.st_mode, st.st_size if not S.S_ISDIR(st.st_mode) else 0, st.st_mtime_ns, st.st_ctime_ns,
                      os.readlink(p) if S.S_ISLNK(st.st_mode) else "",
                      st.st_atime_ns if S.S_ISREG(st.st_mode) else 0)
    return out
