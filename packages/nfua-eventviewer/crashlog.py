"""Error logging shared by the viewer and the tray watcher.

PyQt6 aborts the whole process (qFatal, core dump) on an exception escaping a Qt slot unless
sys.excepthook is replaced, so this hook logs the traceback and lets the app go on.  faulthandler
writes native crash stacks (segfaults) to the same file.
"""

import faulthandler
import os
import signal
import sys
import threading
import time
import traceback

import libpath  # noqa: E402,F401  (the shared library)
from nfua_common import paths  # noqa: E402

LOG_DIR = paths.cache_dir("eventviewer")
MAX_LOG = 512 * 1024


def install(name):
    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.join(LOG_DIR, f"{name}-error.log")
    try:
        if os.path.getsize(path) > MAX_LOG:             # keep the last part only
            with open(path, "rb") as f:
                f.seek(-MAX_LOG // 2, os.SEEK_END)
                tail = f.read()
            with open(path, "wb") as f:
                f.write(tail)
    except OSError:
        pass
    try:
        fh = open(path, "a", buffering=1, encoding="utf-8")
    except OSError:
        fh = None

    def write(kind, text):
        line = f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} pid {os.getpid()} {kind}\n{text}"
        sys.stderr.write(line)
        if fh:
            try:
                fh.write(line)
            except (OSError, ValueError):
                pass

    def hook(etype, value, tb):
        if issubclass(etype, KeyboardInterrupt):
            return
        write("exception", "".join(traceback.format_exception(etype, value, tb)))

    def thook(args):
        if args.exc_type is SystemExit:
            return
        write(f"exception in thread {args.thread.name if args.thread else '?'}",
              "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))

    sys.excepthook = hook
    threading.excepthook = thook
    if fh:
        faulthandler.enable(file=fh, all_threads=True)
    return path


def quit_on_signals(app, on_quit):
    """SIGTERM / SIGINT / SIGHUP -> on_quit() inside the Qt loop (a socket wakes it, no polling timer)."""
    import socket
    from PyQt6.QtCore import QSocketNotifier
    rsock, wsock = socket.socketpair()
    rsock.setblocking(False)
    wsock.setblocking(False)
    signal.set_wakeup_fd(wsock.fileno())
    sn = QSocketNotifier(rsock.fileno(), QSocketNotifier.Type.Read, app)
    sn.activated.connect(lambda *_: rsock.recv(64))
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: on_quit())
    app._signal_sockets = (rsock, wsock, sn)              # keep them alive


def no_session_restart(app):
    """Ask the X session manager (xfce4-session) never to relaunch us
    from a saved session: the watcher has its autostart, and a reopened viewer is unwanted
    (Xfce would start `app -session <id>` next to the autostart copy)."""
    from PyQt6.QtGui import QSessionManager

    def never(sm):
        try:
            sm.setRestartHint(QSessionManager.RestartHint.RestartNever)
        except Exception:                 # noqa: BLE001  (no session manager: nothing to do)
            pass
    app.saveStateRequest.connect(never)
    app.commitDataRequest.connect(never)
