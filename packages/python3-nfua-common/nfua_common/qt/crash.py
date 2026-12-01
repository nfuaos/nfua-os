"""Global exception hook for PyQt6 apps and residents (0.2.45, AUD-04).

By default PyQt6 aborts the entire process via qFatal() whenever an unhandled Python exception
escapes a Qt slot, timer, or virtual method. Autostarted residents that are never restarted by XDG
autostart then stay dead for the rest of the session.

    from nfua_common.qt import crash
    crash.install(app, "nfua-cad")

Safe to call in headless/offscreen runs and multiple times (idempotent). Lets KeyboardInterrupt
and SystemExit pass through to the previous excepthook.
"""
import os
import sys
import threading
import time
import traceback

MAX_BYTES = 1 << 20
_HOOK_MARK = "_nfua_crash_hook"
_lock = threading.Lock()
_state = {"name": None, "log_dir": None, "prev_sys": None, "prev_thread": None}


def _short_name(app, name):
    raw = str(name or "").strip()
    if not raw and app is not None and hasattr(app, "applicationName"):
        try:
            raw = str(app.applicationName() or "").strip()
        except Exception:
            raw = ""
    if not raw:
        raw = os.path.basename(sys.argv[0] or "app").strip()
    if raw.endswith(".py"):
        raw = raw[:-3]
    if raw.startswith("nfua-") and len(raw) > 5:
        raw = raw[5:]
    clean = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in raw).strip("._-")
    return clean or "app"


def log_path(app=None, name=None, log_dir=None):
    """Target crash log path (<XDG_CACHE_HOME>/nfua/<short>/crash.log unless overridden)."""
    if log_dir:
        return os.path.join(log_dir, "crash.log")
    env_file = os.environ.get("NFUA_CRASH_LOG")
    if env_file:
        return env_file
    from nfua_common import paths
    short = _short_name(app, name)
    return os.path.join(paths.cache_dir(short, create=False), "crash.log")


def _write_log(path, text):
    if not path:
        return
    try:
        from nfua_common import paths
        with _lock:
            parent = os.path.dirname(path)
            if parent:
                if paths.in_test():
                    try:
                        paths.guard(parent, create=True)
                    except paths.RealHome:
                        return
                os.makedirs(parent, mode=0o700, exist_ok=True)
            try:
                if os.path.getsize(path) > MAX_BYTES:
                    os.replace(path, path + ".1")
            except OSError:
                pass
            with open(path, "a", encoding="utf-8", errors="replace") as f:
                f.write(text)
    except (OSError, ValueError):
        pass


def _format_entry(etype, value, tb, thread=None):
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    where = (" thread=%s" % getattr(thread, "name", "?")) if thread is not None else ""
    body = "".join(traceback.format_exception(etype, value, tb))
    return "[%s pid=%d%s]\n%s" % (stamp, os.getpid(), where, body if body.endswith("\n") else body + "\n")


def _snapshot_target():
    with _lock:
        return _state["name"], _state["log_dir"], _state["prev_sys"]


def _write_stderr(entry):
    err = sys.stderr
    if err is None:
        return
    try:
        err.write(entry)
        err.flush()
    except (OSError, ValueError, AttributeError):
        pass


def _on_sys_exc(etype, value, tb):
    name, ldir, prev = _snapshot_target()
    if isinstance(etype, type) and issubclass(etype, (KeyboardInterrupt, SystemExit)):
        fn = prev or sys.__excepthook__
        if fn is not None and not getattr(fn, _HOOK_MARK, False):
            fn(etype, value, tb)
        return
    entry = _format_entry(etype, value, tb)
    try:
        path = log_path(None, name, ldir)
    except Exception:
        path = None
    _write_log(path, entry)
    _write_stderr(entry)


def _on_thread_exc(args):
    if isinstance(args.exc_type, type) and issubclass(args.exc_type, SystemExit):
        return
    name, ldir, _prev = _snapshot_target()
    entry = _format_entry(args.exc_type, args.exc_value, args.exc_traceback, thread=args.thread)
    try:
        path = log_path(None, name, ldir)
    except Exception:
        path = None
    _write_log(path, entry)
    _write_stderr(entry)


setattr(_on_sys_exc, _HOOK_MARK, True)
setattr(_on_thread_exc, _HOOK_MARK, True)


def install(app=None, name=None, log_dir=None):
    """Install unhandled exception hooks for main and worker threads. Safe to call repeatedly."""
    with _lock:
        if name is not None or app is not None or not _state["name"]:
            _state["name"] = _short_name(app, name)
        if log_dir is not None or name is not None or app is not None:
            _state["log_dir"] = log_dir
        if not getattr(sys.excepthook, _HOOK_MARK, False):
            _state["prev_sys"] = sys.excepthook
        sys.excepthook = _on_sys_exc
        if hasattr(threading, "excepthook"):
            if not getattr(threading.excepthook, _HOOK_MARK, False):
                _state["prev_thread"] = threading.excepthook
            threading.excepthook = _on_thread_exc
        cur_name, cur_dir = _state["name"], _state["log_dir"]
    try:
        qtw = sys.modules.get("PyQt6.QtWidgets")
        target = app if app is not None else (qtw.QApplication.instance() if qtw is not None else None)
        if target is not None and qtw is not None and isinstance(target, qtw.QApplication):
            from nfua_common.qt import dialogs
            dialogs.apply_dialog_polish(target)
    except Exception:
        pass
    return log_path(app, cur_name, cur_dir)
