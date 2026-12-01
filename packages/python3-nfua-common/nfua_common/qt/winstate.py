"""Remember and restore a top-level window's place and size (PyQt6).

    from nfua_common.qt import winstate as qws
    qws.restore(win, cfg.get("geometry"), default=(900, 600))     # before win.show()
    track = qws.NormalTracker(win)                                # remembers the un-maximized place
    cfg.set("geometry", qws.save(win, track))                     # in closeEvent / on a timer

    saver = qws.remember(win, "nfua-power", "main", default=(900, 600))   # 0.2.22: all of the above
                                     # in one call: restore before show(), track, save on hide / close

Positions are the frame's (what `move()` takes and `x()` / `y()` give), sizes the client's
(what `resize()` takes), so a save followed by a restore puts the window exactly where it was.

Sizes are in Qt's own units for that app (logical px with Qt scaling on, device px with it
off): a file never mixes the two because one app always uses one model. A window whose saved
place is no longer on any screen comes back fully inside the nearest one.

Model: nfua-calc/app.py `restore_state` + `keep_on_screen` + `remember_normal` / `changeEvent`.
"""

import atexit
import sys
import time
import weakref

from PyQt6.QtCore import QCoreApplication, QEvent, QObject, Qt, QTimer
from PyQt6.QtGui import QCursor, QGuiApplication

from nfua_common import winstate


def work_areas():
    """[(x, y, w, h)] of every screen's available area, primary first."""
    prim = QGuiApplication.primaryScreen()
    scr = ([prim] if prim else []) + [s for s in QGuiApplication.screens() if s is not prim]
    out = []
    for s in scr:
        a = s.availableGeometry()
        out.append((a.x(), a.y(), a.width(), a.height()))
    return out


_BIG = Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen


_filters = weakref.WeakSet()            # 0.2.29: every live filter of this module, uninstalled at exit


def _uninstall_all():
    """At interpreter exit, BEFORE PyQt's own clean-up (atexit runs last-registered first): take every
    filter of this module off its window, so Qt never calls into a Python object that PyQt already
    freed while it destroys the windows (Phone Link's / Folder sharing's place tests segfaulted at
    exit, 2026-11-21)."""
    windows = []
    for f in list(_filters):
        try:
            if f.window is not None:
                f.window.removeEventFilter(f)
                if isinstance(f, Remembered) and f.window not in windows:
                    windows.append(f.window)
        except (RuntimeError, AttributeError):
            pass
    _filters.clear()
    # the remembered windows themselves are deleted now, while Python is still whole: torn down later
    # by PyQt's own clean-up they crashed it (a test's sys.exit with its windows still alive)
    for w in windows:
        try:
            w.deleteLater()
        except RuntimeError:
            pass
    if windows and QCoreApplication.instance() is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


atexit.register(_uninstall_all)


def _closing():
    """True while the program ends (0.2.29): Qt then hides and destroys every window, and a Python
    event filter reached from that teardown (sys.exit with windows still open) crashed PyQt."""
    return sys.is_finalizing() or QCoreApplication.closingDown()


def is_big(window):
    return bool(window.windowState() & _BIG)


class NormalTracker(QObject):
    """Remembers a window's last normal (not maximized, not full-screen) place and size.

    Needed under xfwm4: it sends the maximized SIZE before the maximized STATE, so a plain
    "remember on every move and resize" records the maximized size as the normal one, and Qt's
    own normalGeometry() is not reliable there either. The last few places are kept with their
    time; when the state turns maximized, the ones recorded at the maximized size in the last
    0.3 s are dropped.

        track = NormalTracker(win, active=lambda: not win.compact)
        track.rect            # (x, y, w, h) or None before the window was first shown normal
    `active()` False = do not record now (a special view such as the Calculator's compact one)."""

    def __init__(self, window, active=None, window_s=0.3, keep=6):
        super().__init__(window)
        self.window, self.active = window, active
        self.window_s, self.keep = window_s, keep
        self.rect = None
        self.history = []
        window.installEventFilter(self)
        _filters.add(self)

    def eventFilter(self, obj, e):
        if obj is self.window and not _closing():
            t = e.type()
            if t in (QEvent.Type.Move, QEvent.Type.Resize):
                self.remember()
            elif t == QEvent.Type.WindowStateChange and is_big(self.window):
                self.became_big()
        return False

    def remember(self):
        w = self.window
        if is_big(w) or not w.isVisible() or (self.active is not None and not self.active()):
            return
        r = (w.x(), w.y(), w.width(), w.height())
        if not self.history or self.history[-1][1] != r:
            self.history = (self.history + [(time.monotonic(), r)])[-self.keep:]
        self.rect = r

    def became_big(self):
        big, now = (self.window.width(), self.window.height()), time.monotonic()
        while self.history and self.history[-1][1][2:] == big and now - self.history[-1][0] < self.window_s:
            self.history.pop()
        if self.history:
            self.rect = self.history[-1][1]

    def set(self, rect):
        """Start from a stored place (a window that opens maximized has shown no normal one)."""
        self.rect = tuple(rect) if rect else None
        self.history = [(time.monotonic(), self.rect)] if self.rect else []


def save(window, tracker=None):
    """The window's normal (un-maximized) place and size + whether it is maximized, as a dict
    (`winstate.to_list()` gives the older list form). With a NormalTracker the normal place of
    a maximized window, and of one that is minimized when saved, is the tracked one; without,
    Qt's normalGeometry() / current place."""
    maxed = is_big(window)
    if tracker is not None and tracker.rect is not None and (
            maxed or window.isMinimized() or (tracker.active is not None and not tracker.active())):
        x, y, w, h = tracker.rect
    elif maxed and window.normalGeometry().isValid():
        g = window.normalGeometry()
        x, y, w, h = g.x(), g.y(), g.width(), g.height()
    else:
        x, y, w, h = window.x(), window.y(), window.width(), window.height()
    return winstate.pack(x, y, w, h, maxed)


def restore(window, stored, default=None, maximize=True):
    """Apply a stored geometry (dict or [x, y, w, h]); True when one was applied. Call before
    show(). Honours the window's minimum size."""
    ms = window.minimumSize()
    rect = winstate.fit(stored, work_areas(), min_size=(max(1, ms.width()), max(1, ms.height())),
                        default=default)
    if rect is None:
        return False
    x, y, w, h = rect
    window.resize(w, h)
    window.move(x, y)
    g = winstate.parse(stored)
    if maximize and g and g["max"]:
        window.setWindowState(window.windowState() | Qt.WindowState.WindowMaximized)
    return True


def keep_on_screen(window):
    """Move a window that hangs over the screen edge back into its work area (after it grew)."""
    if window.windowState() & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen):
        return False
    scr = window.screen() or QGuiApplication.primaryScreen()
    if scr is None:
        return False
    a, f = scr.availableGeometry(), window.frameGeometry()
    x, y, _w, _h = winstate.clamp((f.x(), f.y(), f.width(), f.height()), (a.x(), a.y(), a.width(), a.height()))
    if (x, y) != (f.x(), f.y()):
        window.move(x, y)
        return True
    return False


# ----------------------------------------------------------------------------- one call (0.2.22)
def pointer_area():
    """(x, y, w, h): the work area of the screen under the mouse pointer (the primary's when the
    pointer is on none)."""
    scr = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
    if scr is None:
        return None
    a = scr.availableGeometry()
    return (a.x(), a.y(), a.width(), a.height())


def place_default(window, size):
    """First open: SIZE (w, h; the window's minimum size honoured, never larger than the work
    area) centred on the screen under the pointer."""
    area = pointer_area()
    ms = window.minimumSize()
    w, h = max(size[0], ms.width()), max(size[1], ms.height())
    if area is None:
        window.resize(w, h)
        return
    ax, ay, aw, ah = area
    w, h = min(w, aw), min(h, ah)
    window.resize(w, h)
    window.move(ax + (aw - w) // 2, ay + (ah - h) // 2)


class Remembered(QObject):
    """What `remember()` returns: call it to save now; saves by itself when the window hides or
    closes. `.path`, `.key`, `.tracker`."""

    FIT_AFTER_MS = (0, 60, 200, 500, 1000)     # the window manager frames the window a moment after show

    def __init__(self, window, path, key, tracker, replace_broken, first_open=False):
        super().__init__(window)
        self.window, self.path, self.key, self.tracker = window, path, key, tracker
        self.replace_broken = replace_broken
        self.first_open = first_open
        self.shown = False
        self.fitted = False
        window.installEventFilter(self)
        _filters.add(self)

    def eventFilter(self, obj, e):
        if obj is self.window and not _closing():
            t = e.type()
            if t == QEvent.Type.Show:
                if not self.shown:
                    # 0.2.29: timers OWNED by this object (they die with it and stop once fitted); a
                    # static QTimer.singleShot still pending at exit crashed PyQt's teardown
                    self._fit_timers = []
                    for ms in self.FIT_AFTER_MS:
                        tm = QTimer(self)
                        tm.setSingleShot(True)
                        tm.timeout.connect(self.fit_frame)
                        tm.start(ms)
                        self._fit_timers.append(tm)
                self.shown = True
            elif t in (QEvent.Type.Hide, QEvent.Type.Close) and self.shown:
                self()
        return False

    def fit_frame(self):
        """0.2.24: once the window manager has framed the window, its WHOLE frame (title bar
        included) inside the work area: shrink the client by what the frame adds when it does not
        fit (the minimum size honoured), and on a first open centre the frame; a restored place
        is only moved as far as needed. Done once, as soon as a frame is there."""
        w = self.window
        if self.fitted or not w.isVisible() or is_big(w):
            return
        f = w.frameGeometry()
        ew, eh = f.width() - w.width(), f.height() - w.height()
        if ew <= 0 and eh <= 0:
            return                                      # not framed yet: a later timer tries again
        self.fitted = True
        for tm in getattr(self, "_fit_timers", ()):
            tm.stop()
        scr = w.screen() or QGuiApplication.primaryScreen()
        if scr is None:
            return
        a = scr.availableGeometry()
        ms = w.minimumSize()
        cw = max(ms.width(), min(w.width(), a.width() - ew))
        ch = max(ms.height(), min(w.height(), a.height() - eh))
        if (cw, ch) != (w.width(), w.height()):
            w.resize(cw, ch)
        fw, fh = cw + ew, ch + eh
        if self.first_open:
            fx, fy = a.x() + (a.width() - fw) // 2, a.y() + (a.height() - fh) // 2
        else:
            fx = min(max(f.x(), a.x()), a.x() + a.width() - fw)
            fy = min(max(f.y(), a.y()), a.y() + a.height() - fh)
        fx, fy = max(fx, a.x()), max(fy, a.y())
        if (fx, fy) != (f.x(), f.y()):
            w.move(fx, fy)

    def __call__(self):
        """Write this window's place under its key (only that key: other windows and processes
        sharing the file keep theirs). Returns the saved value, or None when it could not be written."""
        from nfua_common import config
        value = save(self.window, self.tracker)
        try:
            config.merge_write(self.path, {self.key: value}, replace_broken=self.replace_broken)
        except (OSError, ValueError):
            return None
        return value


def remember(window, app, key, default=(800, 600), file="windows.json", maximize=True):
    """Make WINDOW (a top-level window or a non-modal dialog) open at its last place: call before
    show(). The place lives in `config.path(app, file)` (0.2.41: `$<APP>_CONFIG` no longer turns
    windows.json into the app's settings file) under KEY (a plain name: a dotted key would
    reach into a nested object); a first open gets DEFAULT (w, h) centred on the screen under the
    pointer; a stored place that is no longer on any screen comes back inside the nearest work
    area; MAXIMIZE=False ignores a stored maximized state. Saved on hide and close (only that key,
    so several windows share one file). Returns the saver (call it to save now). 0.2.24: right
    after the first show the whole frame (title bar included) is fitted into the work area."""
    from nfua_common import config
    p = config.path(app, file)
    stored = config.read(p).get(key)
    applied = bool(stored) and restore(window, stored, maximize=maximize)
    if not applied:
        place_default(window, default)
    tracker = NormalTracker(window)
    if applied:
        g = winstate.parse(stored)
        if g:
            tracker.set((window.x(), window.y(), window.width(), window.height()))
    # only the library's own places file may be replaced when broken (never a settings file)
    return Remembered(window, p, key, tracker, replace_broken=(file == config.PLACES_FILE and p != config.path(app)),
                      first_open=not applied)
