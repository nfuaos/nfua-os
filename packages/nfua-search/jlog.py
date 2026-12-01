"""Logging to the systemd journal under one clear source name, so searchd's messages show up in
the Event Viewer (Source = nfua-search / nfua-search-indexer / nfua-search-flyout).

Speaks the journal's native datagram protocol directly (no python3-systemd needed).  When there
is no journal socket (tests, odd sessions) or NFUA_SEARCH_LOG is set, lines go to that file / stderr.
"""
import os
import socket
import sys
import time
import traceback

LEVELS = {"debug": 7, "info": 6, "notice": 5, "warning": 4, "error": 3, "critical": 2}
_sock = None
_ident = "nfua-search"
_min = 6
_file = None
_JOURNAL = "/run/systemd/journal/socket"


def setup(ident, level="info"):
    global _ident, _min, _sock, _file
    _ident = ident
    _min = LEVELS.get(level, 6)
    path = os.environ.get("NFUA_SEARCH_LOG")
    if path:
        _file = sys.stderr if path == "-" else open(path, "a", buffering=1, encoding="utf-8", errors="replace")
        return
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_CLOEXEC)
        s.connect(_JOURNAL)
        _sock = s
    except OSError:
        _file = sys.stderr


def _field(name, value):
    v = value.encode("utf-8", "replace")
    if b"\n" in v:
        return name.encode() + b"\n" + len(v).to_bytes(8, "little") + v + b"\n"
    return name.encode() + b"=" + v + b"\n"


def log(level, msg, **fields):
    pr = LEVELS.get(level, 6)
    if pr > _min:
        return
    if _sock is not None:
        data = _field("MESSAGE", msg) + _field("PRIORITY", str(pr)) + _field("SYSLOG_IDENTIFIER", _ident)
        data += _field("SYSLOG_PID", str(os.getpid()))
        for k, v in fields.items():
            data += _field(k.upper(), str(v))
        try:
            _sock.send(data)
            return
        except OSError:
            pass
    f = _file or sys.stderr
    try:
        f.write("%s %s[%d] %s: %s\n" % (time.strftime("%H:%M:%S"), _ident, os.getpid(), level, msg))
    except (OSError, ValueError):
        pass


def debug(msg, **kw):
    log("debug", msg, **kw)


def info(msg, **kw):
    log("info", msg, **kw)


def warning(msg, **kw):
    log("warning", msg, **kw)


def error(msg, **kw):
    log("error", msg, **kw)


def exception(msg):
    log("error", msg + "\n" + traceback.format_exc())
