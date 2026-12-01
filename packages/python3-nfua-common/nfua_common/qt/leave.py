"""Leaving a PyQt6 program without a native crash at exit.

When `main()` returns, Python frees its locals and then takes the interpreter apart, in an
order nobody chose: the QApplication can go before a window, a worker thread can still be
inside a Qt or library call. That ends, some of the time, in a segfault inside sip or Qt
AFTER the program did everything right (seen in Programs and Features: 8 of 40 quick
start-and-quit runs). The dependable way out is not to take Qt apart at all:

    def main():
        app = QApplication(sys.argv)
        win = Window()
        win.show()
        rc = app.exec()
        win.save_state()                       # everything that must reach the disk: BEFORE
        leave.leave(rc, threads=[win.scanner]) # never returns

`leave(rc)` (1) ends the given workers, (2) closes the windows that are still open and lets
Qt handle what that queued, (3) runs the functions the app registered with `leave.at_exit(fn)`
(newest first), closes the `logging` handlers and flushes stdout / stderr, (4) ends the
process with `os._exit(rc)`. The lifetime lock and the sockets are given back by the kernel
as on any exit; a `LineServer` the app still has should be closed before (`server.close()`
removes the socket file).

What it does NOT do: `finally:` blocks and `with` exits further up the stack do not run, and
**the functions registered with the standard `atexit` module do not run** (since 0.1.17).
PyQt6 registers its own exit hook there, which takes the QApplication apart; running it is
exactly the crash this module avoids (0.1.14 to 0.1.16 ran `atexit._run_exitfuncs()` and so
brought the crash back: Twin Commander 31 of 40 quick runs, against 10 of 40 without the
helper and 0 of 40 with a plain `os._exit`). The hook cannot be taken out alone: `atexit` has
no list of what is registered, and the function is private to PyQt. So an app that needs
something done at the end registers it here: `leave.at_exit(fn)`. Save first, then leave.

A test that calls the app's `main()` inside its own process sets `NFUA_COMMON_LEAVE=return`:
`leave` then does steps 1 to 3 and RETURNS rc (write `return leave.leave(rc)`).

Ending the event loop (0.1.26): `quit_loop(rc)` = `QCoreApplication.exit(rc)`. Use it, not
`app.quit()`, wherever the loop must end for sure: `app.quit()` first tries to close every
top-level QWindow and gives up when one refuses, and a window embedded in another program
(nfua_common.qt.embed) is no top-level for Qt while the host's foreign windows are, so neither
closing it nor `app.quit()` ends the loop (found by the Computer Management chat, 2026-11-16).

Tests (0.1.26): `nfua_common.testing.qt_exit(checks_or_code)` is the same way out for a test
file: windows hidden (not closed: no closeEvent, no "Save changes?" prompt, 0.1.30) AND
deleted, the report flushed, `os._exit` (PyQt's teardown at a plain
`sys.exit` segfaulted test processes in several projects, coredumpctl 2026-11-16).
"""

import os
import sys
import threading
from nfua_common import legacy

ENV = "NFUA_COMMON_LEAVE"
_AT_EXIT = []


def at_exit(fn, *args, **kwargs):
    """Have `fn(*args, **kwargs)` run by `leave()` just before the process ends (newest first,
    like `atexit`; an exception in one does not stop the others). The standard `atexit`
    functions are NOT run by `leave` (PyQt's own exit hook is among them). Returns fn."""
    _AT_EXIT.append((fn, args, kwargs))
    return fn


def _run_at_exit():
    while _AT_EXIT:
        fn, args, kwargs = _AT_EXIT.pop()
        try:
            fn(*args, **kwargs)
        except Exception as e:
            try:
                print("nfua_common.leave: %s in an at_exit function: %s" % (type(e).__name__, e), file=sys.stderr)
            except Exception:
                pass


def stop_workers(threads=(), wait=3.0):
    """End each worker and wait for it, `wait` seconds at most each. A QThread is asked to
    stop (`requestInterruption`, `quit`) and waited for; a `threading.Thread` is joined; a
    QThreadPool is waited for; a function is called (the app's own way to stop something).
    Returns the workers that were still running afterwards."""
    left = []
    for w in threads or ():
        if w is None:
            continue
        try:
            if isinstance(w, threading.Thread):
                if w.is_alive() and w is not threading.current_thread():
                    w.join(wait)
                if w.is_alive():
                    left.append(w)
            elif hasattr(w, "waitForDone"):                     # QThreadPool
                if not w.waitForDone(int(wait * 1000)):
                    left.append(w)
            elif hasattr(w, "isRunning") and hasattr(w, "wait"):  # QThread
                if w.isRunning():
                    w.requestInterruption()
                    w.quit()
                    if not w.wait(int(wait * 1000)):
                        left.append(w)
            elif callable(w):
                w()
        except RuntimeError:                                    # the Qt object is gone already
            pass
    return left


def close_windows(app=None, dispose=False, close=True):
    """Close every top-level window that is still open and let Qt deliver what that queued
    (close events, deferred deletes), so state is saved by the windows' own close paths.
    dispose=True (tests, 0.1.26): every top-level widget is also deleted (deleteLater) while
    the QApplication still stands, so nothing of it is left for the interpreter's teardown.
    close=False (tests, 0.1.30): the windows are HIDDEN instead of closed: no closeEvent runs,
    so an app window with unsaved changes cannot open its "Save changes?" prompt and hang the
    end of a test (found by Paint: visual.py lost its checks that way).
    A popup with no parent widget (a QCompleter's list, 0.2.3) is hidden but never deleted here:
    its owner is not a widget and deletes it itself (deleting it here too was a double delete:
    a segfault at the end of every test that had shown a completer list)."""
    try:
        from PyQt6.QtCore import QCoreApplication, QEvent, Qt
        from PyQt6.QtWidgets import QApplication
    except ImportError:
        return
    app = app or QCoreApplication.instance()
    if app is None:
        return
    if isinstance(app, QApplication):
        for w in app.topLevelWidgets():
            try:
                if w.isVisible():
                    if close:
                        w.close()
                    else:
                        w.hide()                     # no closeEvent: nothing of the app's own close path
                if dispose and not (w.parent() is None and w.windowType() == Qt.WindowType.Popup):
                    w.deleteLater()
            except RuntimeError:
                pass
    for _ in range(2 if dispose else 1):
        try:
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
            app.processEvents()
        except (RuntimeError, TypeError):
            pass


def quit_loop(rc=0):
    """End the running event loop for sure: QCoreApplication.exit(rc) (see the top of the file:
    app.quit() does not end it for a window embedded in another program)."""
    try:
        from PyQt6.QtCore import QCoreApplication
    except ImportError:
        return
    QCoreApplication.exit(rc)


def _end(rc):
    """Steps 3 and 4: the app's at_exit functions, logging, stdout / stderr, os._exit(rc)."""
    _run_at_exit()                           # the app's own; never the atexit module's (PyQt's hook)
    try:
        import logging
        logging.shutdown()                   # what atexit would have done for logging: flush and close handlers
    except Exception:
        pass
    for f in (sys.stdout, sys.stderr):
        try:
            f.flush()
        except (OSError, ValueError, AttributeError):
            pass
    os._exit(rc & 0xFF)


def leave(rc=0, app=None, threads=(), wait=3.0):
    """End the program with exit code `rc` without taking Qt apart (see the top of the file).
    Never returns, except with `NFUA_COMMON_LEAVE=return` in the environment (tests that run
    `main()` in their own process), where it returns rc."""
    rc = rc if isinstance(rc, int) else (0 if rc is None else 1)
    left = stop_workers(threads, wait)
    close_windows(app)
    if legacy.getenv(ENV) == "return":
        return rc
    if left and legacy.getenv("NFUA_COMMON_DEBUG"):
        print("nfua_common.leave: %d worker(s) still running at exit" % len(left), file=sys.stderr)
    _end(rc)


def shutdown(rc=0, app=None, threads=(), wait=3.0, close=False):
    """The way out for TESTS (testing.qt_exit): workers ended, every window hidden and deleted
    (close=True: closed, so the app's closeEvent runs, as before 0.1.30), app.quit(), the
    at_exit functions, the report flushed, os._exit(rc). Never returns (also not with
    NFUA_COMMON_LEAVE=return: a test file's end is the end). A test's end saves nothing for the
    app: an app window's closeEvent may ask "Save changes?" and wait for a person for ever."""
    rc = rc if isinstance(rc, int) and not isinstance(rc, bool) else (0 if rc in (None, True) else 1)
    stop_workers(threads, wait)
    close_windows(app, dispose=True, close=close)
    try:
        from PyQt6.QtCore import QCoreApplication
        a = app or QCoreApplication.instance()
        if a is not None:
            a.quit()
    except (ImportError, RuntimeError):
        pass
    _end(rc)
