#!/usr/bin/env python3
"""searchd: the one search service of the desktop (Search for the NFUA OS desktop).

    searchd.py                 run the daemon (one instance; started by the systemd user unit)
    searchd.py status          print what the running daemon is doing (JSON)
    searchd.py search TEXT     print results as the flyout would get them
    searchd.py pause|resume    hold / continue background indexing
    searchd.py rescan [PATH]   re-check everything (or the location holding PATH) now
    searchd.py rebuild         throw the index away and build it again
    searchd.py quit            stop the daemon

This process answers queries (normal priority, read-only on the index).  All indexing happens in
its child `indexer.py` (lowest priority), which it starts, feeds with commands and restarts when
it dies.  Neither process ever writes into, moves or deletes anything in the indexed folders.
"""
import fcntl
import json
import os
import select
import signal
import socket
import struct
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

import config as C          # noqa: E402
import jlog                 # noqa: E402

VERSION = "1.0"


class Server:
    def __init__(self):
        self.cfg = C.Config()
        jlog.setup(C.NAME, self.cfg["log_level"])
        self.stopping = threading.Event()
        self.proc = None
        self.proc_lock = threading.Lock()
        self.restarts = []
        self.indexer_note = ""
        self.started = time.time()
        self.queries = 0
        self.query_ms = 0.0
        self.slowest_ms = 0.0
        self.snip_cache = {}
        self.lock_fd = None
        self.sock = None
        self.engine = None
        self.usage = None
        self.catalog = None

    # ------------------------------------------------------------------------- start / stop
    def acquire(self):
        os.makedirs(C.RUNTIME_DIR, exist_ok=True)
        self.lock_fd = os.open(C.LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(self.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def listen(self):
        try:
            os.unlink(C.SOCKET)
        except OSError:
            pass
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
        old = os.umask(0o177)
        try:
            s.bind(C.SOCKET)
        finally:
            os.umask(old)
        s.listen(32)
        self.sock = s

    def run(self):
        if not self.acquire():
            print("searchd is already running", file=sys.stderr)
            return 0
        import catalog
        import query
        for d in (C.CACHE_DIR, C.DATA_DIR):
            os.makedirs(d, mode=0o700, exist_ok=True)
        self.catalog = catalog.Catalog(HERE)
        self.usage = query.Usage(C.USAGE_DB)
        self.usage.prune()
        self.engine = query.Engine(self.cfg, self.catalog, self.usage, C.INDEX_DB, C.CONTENT_DB)
        self.query = query
        self.listen()
        # idle costs nothing: the accept loop and housekeeping sleep until something happens.
        # A signal or "quit" writes to this pipe (no 0.5 s accept timeout, no 2 s poll).
        self.wake_r, self.wake_w = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        self.hk_r, self.hk_w = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        signal.set_wakeup_fd(self.wake_w)
        signal.signal(signal.SIGTERM, lambda *_: self.stop_now())
        signal.signal(signal.SIGINT, lambda *_: self.stop_now())
        threading.Thread(target=self.supervise, name="supervisor", daemon=True).start()
        threading.Thread(target=self.housekeeping, name="housekeeping", daemon=True).start()
        jlog.info("searchd %s started (socket %s)" % (VERSION, C.SOCKET))
        if self.cfg.cap["on"]:
            jlog.info("memory cap on: %s (smaller caches, 1 connection set, 1 content thread)" % self.cfg.cap["why"])
        if self.cfg.error:
            jlog.warning("config.json cannot be read, %s: %s" % (self.cfg.fallback, self.cfg.error))
        self.catalog.refresh(force=True)
        while not self.stopping.is_set():
            try:
                r, _, _ = select.select([self.sock, self.wake_r], [], [])
            except (InterruptedError, OSError):
                continue
            if self.wake_r in r:
                self._drain(self.wake_r)
            if self.sock not in r:
                continue
            try:
                conn, _ = self.sock.accept()
            except OSError:
                continue
            if not self.peer_ok(conn):
                conn.close()
                continue
            threading.Thread(target=self.handle, args=(conn,), daemon=True).start()
        self.shutdown()
        return 0

    @staticmethod
    def _drain(fd):
        try:
            while os.read(fd, 512):
                pass
        except OSError:
            pass

    @staticmethod
    def _poke(fd):
        try:
            os.write(fd, b"x")
        except OSError:
            pass                                       # pipe full: a wake-up is pending anyway

    def stop_now(self):
        self.stopping.set()
        self._poke(self.wake_w)
        self._poke(self.hk_w)

    def peer_ok(self, conn):
        try:
            cred = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            _pid, uid, _gid = struct.unpack("3i", cred)
            return uid == os.getuid()
        except OSError:
            return False

    def shutdown(self):
        jlog.info("searchd stopping")
        try:
            self.sock.close()
            os.unlink(C.SOCKET)
        except OSError:
            pass
        C.unlink_old(C.OLD_SOCKET, C.SOCKET)        # a link an earlier build left to this socket
        with self.proc_lock:
            p = self.proc
        if p is not None and p.poll() is None:
            self.tell_indexer({"cmd": "quit"})
            try:
                p.wait(6)
            except subprocess.TimeoutExpired:
                p.terminate()
                try:
                    p.wait(3)
                except subprocess.TimeoutExpired:
                    p.kill()

    # ------------------------------------------------------------------------- the indexer child
    def supervise(self):
        if C.env("NO_INDEXER") == "1":
            return                       # tests/memory.py: searchd alone over a fixed copy of an index
        delay = 1.0
        while not self.stopping.is_set():
            env = dict(os.environ)
            env.setdefault("MALLOC_ARENA_MAX", "2")       # three threads: fewer heaps, less idle memory
            try:
                p = subprocess.Popen([sys.executable, os.path.join(HERE, "indexer.py")], stdin=subprocess.PIPE,
                                     stdout=subprocess.DEVNULL, env=env, close_fds=True)
            except OSError as e:
                jlog.error("cannot start the indexer: %s" % e)
                self.stopping.wait(60)
                continue
            with self.proc_lock:
                self.proc = p
            t0 = time.time()
            rc = p.wait()
            if self.stopping.is_set():
                break
            if rc == 75:                                   # asked for a rebuild: start again at once
                self.indexer_note = ""
                delay = 1.0
                continue
            now = time.time()
            self.restarts = [t for t in self.restarts if now - t < 600] + [now]
            if now - t0 > 300:
                delay = 1.0
            if len(self.restarts) >= 5:
                self.indexer_note = "the indexer keeps stopping (exit %s); next try in 10 minutes" % rc
                jlog.error("the indexer stopped %d times in 10 minutes (last exit %s); waiting 10 minutes. "
                           "Search still answers from the existing index." % (len(self.restarts), rc))
                self.stopping.wait(600)
                self.restarts = []
            else:
                jlog.warning("the indexer stopped (exit %s); restarting in %.0f s" % (rc, delay))
                self.stopping.wait(delay)
                delay = min(60.0, delay * 2)

    def tell_indexer(self, msg):
        with self.proc_lock:
            p = self.proc
            if p is None or p.poll() is not None or p.stdin is None:
                return False
            try:
                p.stdin.write(json.dumps(msg).encode() + b"\n")
                p.stdin.flush()
                return True
            except (OSError, ValueError):
                return False

    def housekeeping(self):
        """Config file changes (inotify on its folder; a slow re-check if that is not possible) and
        paths a search found missing (poked by the handler).  Sleeps while nothing happens."""
        watch = None
        try:
            import inotify as ino
            os.makedirs(os.path.dirname(self.cfg.path), exist_ok=True)
            watch = ino.Inotify()
            watch.add(os.path.dirname(self.cfg.path), ino.IN_CLOSE_WRITE | ino.IN_MOVED_TO | ino.IN_CREATE |
                      ino.IN_DELETE | ino.IN_MOVED_FROM)
            # the index folder: a rebuild replaces the database files; idle connections to the old,
            # deleted ones are closed at once (else they stay mapped until the next search)
            os.makedirs(os.path.dirname(C.INDEX_DB), exist_ok=True)
            watch.add(os.path.dirname(C.INDEX_DB), ino.IN_MOVED_TO | ino.IN_CREATE | ino.IN_DELETE)
            # NFUA Startup's folder: a session profile applied / undone there switches the memory
            # cap of memory_cap "auto" (read-only; nothing is created when it is not there).  While it
            # is not there, the folder above it is watched, so the first-ever apply (which creates
            # it) is seen too (Wave B1 G9: it was only watched when it existed at searchd's start)
            startup_watched = set()
            self._watch_startup(watch, ino, startup_watched)
        except Exception as e:
            jlog.warning("config folder not watched (%s): config changes are picked up within 60 s" % e)
            watch = None
        fds = [self.hk_r] + ([watch.fileno()] if watch else [])
        while not self.stopping.is_set():
            try:
                r, _, _ = select.select(fds, [], [], None if watch else 60)
            except (InterruptedError, OSError):
                r = []
            if self.stopping.is_set():
                break
            if self.hk_r in r:
                self._drain(self.hk_r)
            if watch and watch.fileno() in r:
                watch.read()
                self._watch_startup(watch, ino, startup_watched)    # its folder may just have been made
            if self.engine is not None and self.engine.drop_stale():
                _trim()
            try:
                if self.cfg.changed_on_disk() or C.memory_cap_state(self.cfg.data)["on"] != self.cfg.cap["on"]:
                    was = self.cfg.cap["on"]
                    self.cfg.load()
                    if self.cfg.error:
                        jlog.warning("config.json cannot be read, %s: %s" % (self.cfg.fallback, self.cfg.error))
                    self.engine.apply_limits(self.cfg.limits)
                    if self.cfg.cap["on"] != was:
                        jlog.info("memory cap %s: %s" % ("on" if self.cfg.cap["on"] else "off", self.cfg.cap["why"]))
                    self.tell_indexer({"cmd": "reload"})   # the indexer no longer polls the file itself
                stale, self.engine.stale = self.engine.stale, []
                for path in list(dict.fromkeys(stale))[:50]:
                    self.tell_indexer({"cmd": "check", "path": path})
            except Exception:
                jlog.exception("housekeeping failed")

    @staticmethod
    def _watch_startup(watch, ino, watched):
        """Watch NFUA Startup's folder (or the nearest one above it while it is not there); WATCHED =
        the folders watched so far (added to)."""
        for d in C.startup_watch_dirs():
            if d not in watched:
                try:
                    watch.add(d, ino.IN_CLOSE_WRITE | ino.IN_MOVED_TO | ino.IN_CREATE)
                    watched.add(d)
                except OSError:
                    pass

    def indexer_status(self):
        try:
            with open(C.STATUS_FILE) as f:
                st = json.load(f)
            if time.time() - st.get("time", 0) > 3600 and st.get("pid") and not os.path.exists("/proc/%s" % st["pid"]):
                return {"state": "stopped"}
            return st
        except (OSError, ValueError):
            with self.proc_lock:
                alive = self.proc is not None and self.proc.poll() is None
            return {"state": "starting" if alive else "stopped"}

    # ------------------------------------------------------------------------- one client
    def handle(self, conn):
        buf = b""
        conn.settimeout(None)
        f_lock = threading.Lock()

        def reply(obj):
            data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace") + b"\n"
            with f_lock:
                conn.sendall(data)

        try:
            while not self.stopping.is_set():
                chunk = conn.recv(1 << 16)
                if not chunk:
                    break
                buf += chunk
                if len(buf) > (1 << 20) and b"\n" not in buf:
                    break
                lines = buf.split(b"\n")
                buf = lines.pop()
                reqs = []
                for line in lines:
                    if not line.strip():
                        continue
                    try:
                        r = json.loads(line)
                        if isinstance(r, dict):
                            reqs.append(r)
                    except ValueError:
                        reply({"ok": False, "error": "bad_json"})
                # typed faster than answered: only the newest search is worth running
                last_search = max((i for i, r in enumerate(reqs) if r.get("op") == "search"), default=-1)
                for i, r in enumerate(reqs):
                    rid = r.get("id")
                    if r.get("op") == "search" and i != last_search:
                        reply({"id": rid, "ok": True, "superseded": True})
                        continue
                    try:
                        out = self.dispatch(r, reply)
                    except self.query.NotCovered as e:
                        out = {"ok": False, "error": "not_covered", "why": str(e)}
                    except Exception as e:
                        jlog.exception("request %r failed" % r.get("op"))
                        out = {"ok": False, "error": "internal", "why": "%s: %s" % (type(e).__name__, e)}
                    if self.engine.stale:
                        self._poke(self.hk_w)            # housekeeping tells the indexer about them
                    if out is not None:
                        out["id"] = rid
                        out.setdefault("ok", True)
                        reply(out)
                if self.engine is not None:
                    self.engine.release()        # idle clients hold no database connections
        except (OSError, ValueError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass
            if self.engine is not None:
                self.engine.release()
            _trim()                              # heap pages of this client's thread

    def dispatch(self, r, reply):
        op = r.get("op")
        if op == "search":
            res = self.engine.search(str(r.get("q", ""))[:400], r.get("cat") or "all", r.get("limit"),
                                     r.get("base"), bool(r.get("flat")), r.get("types"))
            self.queries += 1
            self.query_ms += res["took_ms"]
            self.slowest_ms = max(self.slowest_ms, res["took_ms"])
            st = self.indexer_status()
            res["state"] = st.get("state", "")
            res["pending_content"] = st.get("pending_content", 0)     # the flyout says "still reading"
            return res
        if op == "ping":
            out = {"version": VERSION, "pid": os.getpid()}
            try:                                 # the flyout follows the shell-wide "shell" mode,
                import libpath  # noqa: F401
                from nfua_common import theme    # the settings window "apps"
                out.update(theme.status_fields("shell", has_light=True))
                out["theme_settings_window"] = theme.mode("apps")
            except Exception:
                pass
            return out
        if op == "home":
            return self.engine.home()
        if op == "opened":
            key = str(r.get("key", ""))
            if key and self.cfg["results"]["history"] and not key.startswith(("web:", "calc:", "url:")):
                self.usage.opened(key, str(r.get("name", "")), str(r.get("q", ""))[:200])
            return {}
        if op == "find":
            n = 0
            for batch in self.engine.find(str(r.get("q", "")), str(r.get("base", "")), bool(r.get("contents")),
                                          bool(r.get("hidden")), int(r.get("limit") or 20000)):
                n += len(batch)
                reply({"id": r.get("id"), "ok": True, "batch": batch})
            return {"done": True, "count": n}
        if op == "covers":
            try:
                root, _ = self.engine.covers(str(r.get("path", "")))
                return {"covered": True, "location": root["path"], "content": root["content"]}
            except self.query.NotCovered as e:
                return {"covered": False, "why": str(e)}
        if op == "status":
            st = self.indexer_status()
            out = {"indexer": st, "stats": self.engine.stats(), "version": VERSION, "pid": os.getpid(),
                   "uptime_s": round(time.time() - self.started), "queries": self.queries,
                   "avg_query_ms": round(self.query_ms / self.queries, 2) if self.queries else 0,
                   "slowest_query_ms": self.slowest_ms, "config_error": self.cfg.error, "note": self.indexer_note,
                   "memory_cap": self.memory_cap(),
                   "paths": {"config": C.CONFIG_FILE, "index": C.INDEX_DB, "content": C.CONTENT_DB, "usage": C.USAGE_DB},
                   "apps": sum(1 for i in self.catalog.items if i.type == "app"),
                   "settings": sum(1 for i in self.catalog.items if i.type == "setting")}
            return out
        if op == "snippet":
            return {"lines": self.snippet(str(r.get("path", "")), str(r.get("q", "")))}
        if op == "pause":
            return {"sent": self.tell_indexer({"cmd": "pause", "on": bool(r.get("on", True))})}
        if op == "rescan":
            return {"sent": self.tell_indexer({"cmd": "rescan", "path": r.get("path"), "deep": r.get("deep", True)})}
        if op == "rebuild":
            return {"sent": self.tell_indexer({"cmd": "rebuild"})}
        if op == "reload":
            self.cfg.load()
            self.engine.apply_limits(self.cfg.limits)
            self.catalog.refresh(force=True)
            return {"sent": self.tell_indexer({"cmd": "reload"}), "config_error": self.cfg.error}
        if op == "forget":
            self.usage.forget(r.get("key"), r.get("query"))
            return {}
        if op == "clear_history":
            self.usage.clear()
            return {}
        if op == "quit":
            self.stop_now()
            return {}
        return {"ok": False, "error": "unknown_op"}

    def memory_cap(self):
        """The Low-RAM memory cap as this service runs it (status op; `nfua-search --status`)."""
        out = dict(self.cfg.cap)
        out["limits"] = dict(self.cfg.limits)
        out["watch_budget"] = self.cfg["watch"]["max_watches"]
        return out

    def snippet(self, path, q):
        """Excerpts of an indexed document for the preview pane (only files whose text is in the index)."""
        import extract
        from textutil import query_words
        row = self.engine.lookup(path)
        if row is None or row[7] != 2:
            return []
        key = (path, q, row[6], row[5])
        hit = self.snip_cache.get(key)
        if hit is not None:
            return hit
        lines = extract.snippet(path, os.path.basename(path), self.cfg["content"], query_words(q))
        if len(self.snip_cache) > self.cfg.limits["snippet_cache"]:
            self.snip_cache.clear()
        self.snip_cache[key] = lines
        return lines


def _libc():
    try:
        import ctypes
        return ctypes.CDLL("libc.so.6")
    except OSError:
        return None


_LIBC = _libc()
if _LIBC is not None:
    try:
        _LIBC.mallopt(-8, 2)                     # M_ARENA_MAX: one heap per client thread fragments
    except (AttributeError, OSError):            # (the indexer gets MALLOC_ARENA_MAX=2 the same way)
        pass


def _trim():
    """Give freed heap pages back after a client left (its caches were closed)."""
    if _LIBC is not None:
        try:
            _LIBC.malloc_trim(0)
        except (AttributeError, OSError):
            pass


def cli(argv):
    import client
    cmd = argv[0]
    if cmd == "status":
        r = client.call("status", timeout=10)
    elif cmd == "search":
        r = client.call("search", q=" ".join(argv[1:]), timeout=5)
    elif cmd in ("pause", "resume"):
        r = client.call("pause", on=cmd == "pause")
    elif cmd == "rescan":
        r = client.call("rescan", path=os.path.abspath(argv[1]) if len(argv) > 1 else None)
    elif cmd in ("rebuild", "reload", "quit", "home", "ping"):
        r = client.call(cmd)
    else:
        print(__doc__)
        return 2
    if r is None:
        print("searchd is not running", file=sys.stderr)
        return 1
    print(json.dumps(r, indent=2, ensure_ascii=False))
    return 0


def main():
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        return cli(sys.argv[1:])
    if "-h" in sys.argv or "--help" in sys.argv:
        print(__doc__)
        return 0
    return Server().run()


if __name__ == "__main__":
    sys.exit(main())
