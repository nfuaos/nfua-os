"""Ready-made checks of window behaviour under the real window manager, for an app's own GUI
suite. Run them inside the hidden harness WITH its window manager (the default; not `--no-wm`),
in the process that owns the window:

    from nfua_common.testing import wmcheck
    from nfua_common.testing.check import Checks
    t = Checks("nfua-x wm")
    wmcheck.maximize_restore(t, win, tracker=win.track)   # the place survives maximise -> restore
    wmcheck.raise_from_behind(t, win, raise_fn=win.raise_me)   # default: widgets.raise_window
    wmcheck.save_restore(t, win, make_window)             # save -> new window -> same place

Each adds PASS / FAIL lines to `t` and returns True when all of its checks passed. Without a
window manager (or on the real screen) they fail with a clear line instead of passing empty.
Mouse and keys are never used.
"""

import os
import time

from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QWidget

from nfua_common import winstate, x11
from nfua_common.qt import widgets
from nfua_common.qt import winstate as qws


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return bool(cond())


def ready(t):
    """The checks only mean something on a private screen with a window manager."""
    d = os.environ.get("DISPLAY", "")
    if d in ("", ":0", ":0.0"):
        return t.ok(False, "wmcheck: needs a private hidden screen", "DISPLAY=%r" % d)
    if not x11.wm_running():
        return t.ok(False, "wmcheck: needs a window manager", "run the harness without --no-wm")
    return True


def _place(win):
    return (win.x(), win.y(), win.width(), win.height())


def maximize_restore(t, win, tracker=None, settle_ms=500):
    """Maximise, then restore: the tracker (when given) keeps the normal place while the window
    is maximised, `qws.save` reports it with max = True, and the window comes back to it."""
    if not ready(t):
        return False
    good = True
    win.showNormal()
    win.show()
    spin(settle_ms)
    normal = _place(win)
    win.showMaximized()
    if not t.ok(until(lambda: qws.is_big(win) and (win.width(), win.height()) != normal[2:]),
                "wmcheck: the window maximises", _place(win)):
        return False
    spin(settle_ms)
    if tracker is not None:
        good &= t.eq(tracker.rect, normal, "wmcheck: the normal place is known while maximised")
    s = qws.save(win, tracker)
    good &= t.ok(s["max"] and (tracker is None or winstate.to_list(s) == list(normal)),
                 "wmcheck: save() of the maximised window = normal place + max", s)
    win.showNormal()
    good &= t.ok(until(lambda: not qws.is_big(win) and _place(win) == normal),
                 "wmcheck: restore brings the window back to its place", "%s, wanted %s" % (_place(win), normal))
    spin(settle_ms // 2)
    return bool(good)


def raise_from_behind(t, win, raise_fn=None, settle_ms=400):
    """Another window is in front and `win` is minimized: `raise_fn(win)` (default
    widgets.raise_window) must bring it back in front with the keyboard focus."""
    if not ready(t):
        return False
    win.show()
    spin(settle_ms)
    xid = int(win.winId())
    cover = QWidget()
    cover.setWindowTitle("wmcheck cover")
    cover.resize(max(300, win.width()), max(200, win.height()))
    cover.move(win.x() + 20, win.y() + 20)
    cover.show()
    until(lambda: x11.active_window() not in (0, xid), 4)
    win.showMinimized()
    spin(settle_ms)
    good = t.ok(x11.active_window() != xid, "wmcheck: (another window is in front)")
    (raise_fn or widgets.raise_window)(win)
    good &= t.ok(until(lambda: x11.active_window() == xid and not win.isMinimized(), 4),
                 "wmcheck: the minimized window comes back in front with the focus",
                 "active %#x, window %#x" % (x11.active_window(), xid))
    cover.close()
    spin(100)
    return bool(good)


def save_restore(t, win, make_window, tracker=None, settle_ms=500):
    """`qws.save(win)` restored into a new window from `make_window()` shows it at the same
    frame place with the same size (no creep by the frame size)."""
    if not ready(t):
        return False
    win.showNormal()
    win.show()
    spin(settle_ms)
    stored = qws.save(win, tracker)
    other = make_window()
    qws.restore(other, stored)
    other.show()
    spin(settle_ms)
    good = t.eq(winstate.to_list(qws.save(other)), winstate.to_list(stored),
                "wmcheck: save -> restore in a new window: same place and size")
    other.close()
    spin(100)
    return bool(good)
