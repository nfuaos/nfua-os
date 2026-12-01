"""Index-backed search for the shell's Explorer (nfua-explorer).

Explorer builds its usual crawl thread and hands it to wrap(); what comes back answers from
searchd's index for every searched folder the index covers and runs Explorer's own crawl,
unchanged, for the rest (folders that are not indexed, excluded, offline, still being
indexed, or when searchd is not running).  Same signal (`found`), same `stop` flag, same
20 000 result cap, same "name contains the text / matches the * ? pattern" meaning, so the
rest of Explorer does not notice which one answered.

    import explorer_hook
    thread = explorer_hook.wrap(thread, core)      # before thread.start()

With "Search in file contents" on, a covered folder is answered from the index when that
location has content indexing on (words inside text, code, PDF and office files; word-based,
so "port" finds "portal" but not "report"); otherwise Explorer's own content crawl runs.
"""
import os

HERE = os.path.dirname(os.path.realpath(__file__))
_class = None


_client_mod = None


def _client():
    """Search's client module, loaded by file so nothing is added to Explorer's import path."""
    global _client_mod
    if _client_mod is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("nfua_search_client", os.path.join(HERE, "client.py"))
        _client_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_client_mod)
    return _client_mod


def available():
    """True when searchd answers (cheap: one connect on a local socket)."""
    try:
        return _client().available()
    except Exception:
        return False


def _thread_class(core):
    global _class
    if _class is not None:
        return _class

    class IndexSearchThread(core.SearchThread):
        """Explorer's search thread, answered from the NFUA Search index where possible."""

        def __init__(self, inner):
            super().__init__(list(inner.roots), inner.query, inner.show_hidden, inner.parent())
            self._inner = inner
            self.contents = bool(getattr(inner, "contents", False))
            self.from_index = 0          # results that came from the index (for tests / status)
            self.crawled = []            # roots that were crawled the old way

        # Explorer stops a search by setting .stop; the crawl we may run inside must see it too
        @property
        def stop(self):
            return self._stop

        @stop.setter
        def stop(self, value):
            self._stop = value
            inner = getattr(self, "_inner", None)
            if inner is not None:
                inner.stop = value

        def run(self):
            left = []
            try:
                cl = _client().Client(timeout=30)
            except Exception:
                cl = None
            for root in self.roots:
                if self.stop:
                    return
                if cl is None or not self._from_index(cl, root):
                    left.append(root)
            if cl is not None:
                cl.close()
            if left and not self.stop and self.count < 20000:
                inner = self._inner
                inner.roots = left
                inner.count = self.count
                inner.stop = self.stop
                inner.found.connect(self.found)          # its batches go out as ours
                self.crawled = list(left)
                inner.run()                              # Explorer's own crawl, in this thread
                self.count = inner.count

        def _from_index(self, cl, root):
            """True when the index answered for `root` (also with zero results)."""
            got = False
            try:
                if self.contents:
                    cov = cl.request("covers", path=root)
                    if not cov.get("covered") or not cov.get("content"):
                        return False
                batch = []
                for r in cl.stream("find", q=self.query, base=root, hidden=bool(self.show_hidden),
                                   contents=self.contents, limit=max(1, 20000 - self.count)):
                    if r.get("ok") is False:
                        return got                       # not covered (or an error before any result)
                    got = True
                    for it in r.get("batch") or ():
                        if self.stop:
                            return True
                        path = it.get("path")
                        if not path or not os.path.lexists(path):
                            continue                     # gone since it was indexed
                        batch.append(core.make_entry(path))
                        self.count += 1
                        self.from_index += 1
                    if batch:
                        self.found.emit(batch)
                        batch = []
                    if self.count >= 20000:
                        break
                return True
            except Exception:
                try:
                    cl.close()
                except Exception:
                    pass
                return got                               # nothing came yet: let the crawl answer

    _class = IndexSearchThread
    return _class


def wrap(thread, core):
    """Return an index-backed version of Explorer's (not yet started) search thread, or the thread
    itself when searchd is not running."""
    try:
        if not available():
            return thread
        return _thread_class(core)(thread)
    except Exception:
        return thread
