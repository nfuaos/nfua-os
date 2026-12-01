"""Where the windows open (user bug 2026-11-20: Network and Sharing Center always opened top right).

As a desktop user expects: every window kind (main, adapters, props, status, details, ...) reopens at its last place and size;
the first time it is centred on the screen with the pointer; a saved place that is no longer visible (monitor gone,
taskbar moved) comes back inside the nearest work area; a second window of the same kind open at the same time is
cascaded a little.

    placement.attach(window, "props")     before the first show(); saves when it hides / closes

The saving and fitting are the library's (nfua_common.qt.winstate: normal size kept while maximized, clamped to the
work areas); the places live in <config>/windows.json ({kind: geometry})."""
import json
import os

from PyQt6.QtCore import QEvent, QObject
from PyQt6.QtGui import QCursor, QGuiApplication

from nfua_common import paths, winstate
from nfua_common.qt import winstate as qws

from .. import ID

CASCADE = 26                     # px a second window of the same kind moves right and down
_open = {}                       # kind -> [windows shown now]


def store_path():
    return paths.config_dir(ID, "windows.json")


def load():
    try:
        with open(store_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_kind(kind, geometry):
    d = load()
    d[kind] = geometry
    p = store_path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = "%s.tmp%d" % (p, os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1)
        os.replace(tmp, p)
    except OSError:
        pass                     # a place not remembered is no reason to fail closing a window


def pointer_area():
    """(x, y, w, h): the work area of the screen under the pointer (else the primary one)."""
    scr = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
    if scr is None:
        return None
    a = scr.availableGeometry()
    return a.x(), a.y(), a.width(), a.height()


def first_rect(window):
    """First open: the window's own size (its resize() in __init__, else its size hint) centred on the pointer's screen."""
    area = pointer_area()
    s = window.size() if _resized(window) else window.sizeHint()
    w, h = max(s.width(), window.minimumWidth(), 1), max(s.height(), window.minimumHeight(), 1)
    if area is None:
        return None
    return winstate.clamp((area[0] + (area[2] - w) // 2, area[1] + (area[3] - h) // 2, w, h), area)


def _resized(window):
    from PyQt6.QtCore import Qt
    return window.testAttribute(Qt.WidgetAttribute.WA_Resized)


def cascade(kind, rect):
    """RECT moved right / down past every open window of the same kind standing there, kept on its screen; at the
    screen's lower right edge the steps go left / up instead."""
    x, y, w, h = rect
    taken = {(o.x(), o.y()) for o in _open.get(kind, []) if _alive(o) or not _hidden_once(o)}
    area = winstate.pick_screen((x, y, w, h), qws.work_areas())

    def fit(r):
        return winstate.clamp(r, area) if area else r
    r = fit((x, y, w, h))
    for step in (CASCADE, -CASCADE):
        n = 0
        while (r[0], r[1]) in taken and n < 40:
            n += 1
            r = fit((x + n * step, y + n * step, w, h))
        if (r[0], r[1]) not in taken:
            return r
        r = fit((x, y, w, h))
    return r


def _hidden_once(w):
    k = getattr(w, "_placement", None)
    return k is None or k.hidden


def _alive(w):
    try:
        return w.isVisible()
    except RuntimeError:
        return False


class _Keeper(QObject):
    """Saves the window's place when it is hidden or closed; keeps the open list per kind."""

    def __init__(self, window, kind):
        super().__init__(window)
        self.window, self.kind = window, kind
        self.track = qws.NormalTracker(window)
        self.hidden = False
        window.installEventFilter(self)

    def eventFilter(self, obj, e):
        t = e.type()
        if obj is self.window and t in (QEvent.Type.Hide, QEvent.Type.Close):
            self.hidden = True
            if self.window in _open.get(self.kind, []):
                save_kind(self.kind, qws.save(self.window, self.track))
                _open[self.kind].remove(self.window)
        elif obj is self.window and t == QEvent.Type.Show:
            lst = _open.setdefault(self.kind, [])
            if self.window not in lst:
                lst.append(self.window)
        return False


def attach(window, kind):
    """Place WINDOW (not shown yet) for its kind and remember its place from now on. Returns the rect used."""
    stored = load().get(kind)
    rect = None
    if stored is not None:
        ms = window.minimumSize()
        rect = winstate.fit(stored, qws.work_areas(), min_size=(max(1, ms.width()), max(1, ms.height())))
    if rect is None:
        rect = first_rect(window)
    if rect is not None:
        rect = cascade(kind, rect)
        window.resize(rect[2], rect[3])
        window.move(rect[0], rect[1])
        g = winstate.parse(stored) if stored is not None else None
        if g and g.get("max"):
            from PyQt6.QtCore import Qt
            window.setWindowState(window.windowState() | Qt.WindowState.WindowMaximized)
    window._placement = _Keeper(window, kind)
    _open.setdefault(kind, []).append(window)   # counts for the cascade from now (it is shown right after)
    return rect
