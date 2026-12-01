"""Tiny client for searchd (standard library only; safe to import from any app).

    import client                      # or: importlib / sys.path to nfua-search
    r = client.search("report")        # None when searchd is not running -> use your own fallback
    for item in r["items"]: ...

Protocol: one JSON object per line over the Unix socket $XDG_RUNTIME_DIR/nfua-search-<uid>.sock
(override: NFUA_SEARCH_SOCKET).  Every request has "op" and may carry "id"; the answer repeats it.
See README.md "API" for all operations.
"""
import json
import os
import socket


def _env(key):
    return os.environ.get("NFUA_SEARCH_" + key)


def _socket_names():
    try:
        import libpath  # noqa: F401
        from nfua_common import apps
        return apps.names("nfua-search", "folder")
    except Exception:                                    # noqa: BLE001
        return ["nfua-search"]


def socket_paths():
    """[searchd's socket] (an override), or [the new name, any legacy name] in the runtime folder."""
    if _env("SOCKET"):
        return [_env("SOCKET")]
    rt = _env("RUNTIME_DIR") or os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return [os.path.join(rt, "%s-%d.sock" % (n, os.getuid())) for n in _socket_names()]


def socket_path():
    """The socket to dial: the first of `socket_paths` that exists (else the new name)."""
    ps = socket_paths()
    return next((p for p in ps if os.path.exists(p)), ps[0])


class Client:
    """A connection to searchd.  Not thread-safe; make one per thread."""

    def __init__(self, path=None, timeout=2.0, connect_timeout=0.25):
        self.path = path or socket_path()
        self.timeout = timeout
        self.connect_timeout = connect_timeout
        self.sock = None
        self.buf = b""
        self.next_id = 0

    def connect(self):
        if self.sock is None:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
            s.settimeout(self.connect_timeout)
            try:
                s.connect(self.path)
            except OSError:
                s.close()
                raise
            s.settimeout(self.timeout)
            self.sock, self.buf = s, b""
        return self

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def send(self, op, **kw):
        self.connect()
        self.next_id += 1
        kw["op"], kw["id"] = op, self.next_id
        self.sock.sendall(json.dumps(kw, ensure_ascii=False).encode("utf-8") + b"\n")
        return self.next_id

    def recv(self):
        while b"\n" not in self.buf:
            chunk = self.sock.recv(1 << 16)
            if not chunk:
                raise ConnectionError("searchd closed the connection")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)

    def request(self, op, **kw):
        """One request, one answer (answers to older requests on this connection are skipped)."""
        try:
            rid = self.send(op, **kw)
            while True:
                r = self.recv()
                if r.get("id") == rid:
                    return r
        except (OSError, ValueError):
            self.close()
            raise

    def stream(self, op, **kw):
        """For 'find': yields each answer line until the one with "done"."""
        try:
            rid = self.send(op, **kw)
            while True:
                r = self.recv()
                if r.get("id") != rid:
                    continue
                yield r
                if r.get("done") or r.get("ok") is False:
                    return
        except (OSError, ValueError):
            self.close()
            raise


def call(op, timeout=2.0, **kw):
    """One-shot request; None when searchd is not running or does not answer in time."""
    c = Client(timeout=timeout)
    try:
        return c.request(op, **kw)
    except (OSError, ValueError):
        return None
    finally:
        c.close()


def search(q, **kw):
    return call("search", q=q, **kw)


def available():
    r = call("ping", timeout=0.3)
    return bool(r and r.get("ok"))
