"""Window arrangement: "Cascade windows", "Show windows stacked" and "Show windows side by side" (the bar's
right-click menu), each with its "Undo …".

Arranged: the normal windows of the current desktop that are not minimised or full screen, inside the
work area (the screen minus the taskbar, _NET_WORKAREA). A maximised one is restored first. Before
arranging, every window's place and maximised state are kept, so Undo puts them back. Order: the
window in front first (top left).
"""
import math

import gi
gi.require_version("Wnck", "3.0")
from gi.repository import Wnck   # noqa: E402

LABELS = {"cascade": "Cascade windows", "stacked": "Show windows stacked", "side": "Show windows side by side"}
UNDO = {"cascade": "Undo Cascade all windows", "stacked": "Undo Show all windows stacked",
        "side": "Undo Show all windows side by side"}
MAX = Wnck.WindowState.MAXIMIZED_HORIZONTALLY | Wnck.WindowState.MAXIMIZED_VERTICALLY


class Arranger:
    def __init__(self, x):
        self.x = x
        self.last = None             # (kind, {xid: (x, y, w, h, maximised)}) for Undo

    def windows(self):
        screen = Wnck.Screen.get_default()
        screen.force_update()
        ws = screen.get_active_workspace()
        out = []
        for w in reversed(screen.get_windows_stacked() or []):           # the one in front first
            if w.get_window_type() != Wnck.WindowType.NORMAL or w.is_skip_tasklist() or w.is_minimized():
                continue
            if w.is_fullscreen() or (ws is not None and not (w.is_pinned() or w.is_on_workspace(ws))):
                continue
            out.append(w)
        return out

    def workarea(self):
        v = self.x.get_cardinals(self.x.root, "_NET_WORKAREA") or []
        screen = Wnck.Screen.get_default()
        ws = screen.get_active_workspace()
        i = ws.get_number() if ws is not None else 0
        if len(v) >= 4 * (i + 1):
            return v[4 * i:4 * i + 4]
        return [0, 0, screen.get_width(), screen.get_height()]

    def arrange(self, kind, scale=1):
        wins = self.windows()
        if not wins:
            return 0
        self.last = (kind, {w.get_xid(): self.frame(w) + (bool(w.get_state() & MAX),) for w in wins})
        ax, ay, aw, ah = self.workarea()
        n = len(wins)
        if kind == "cascade":
            step = 30 * scale                                   # one title bar
            cw, ch = max(200, int(aw * 0.6)), max(150, int(ah * 0.6))
            spots = []
            for i in range(n):
                k = i % max(1, int(min((aw - cw) // step, (ah - ch) // step)) + 1)
                spots.append((ax + k * step, ay + k * step, cw, ch))
            spots.reverse()                                      # the one in front ends up last, on top
            wins = list(reversed(wins))
        else:
            if kind == "stacked":
                cols = 1 if n <= 3 else int(math.ceil(n / 3.0))
            else:
                cols = n if n <= 3 else int(math.ceil(math.sqrt(n)))
            rows = int(math.ceil(n / float(cols)))
            spots = []
            for i in range(n):
                c, r = (i // rows, i % rows) if kind == "stacked" else (i % cols, i // cols)
                x0, x1 = ax + aw * c // cols, ax + aw * (c + 1) // cols
                y0, y1 = ay + ah * r // rows, ay + ah * (r + 1) // rows
                spots.append((x0, y0, x1 - x0, y1 - y0))
        for w, spot in zip(wins, spots):
            if w.get_state() & MAX:
                w.unmaximize()
            self.place(w, spot)
        return n

    def undo(self):
        if self.last is None:
            return 0
        _kind, saved = self.last
        self.last = None
        n = 0
        for w in Wnck.Screen.get_default().get_windows() or []:
            g = saved.get(w.get_xid())
            if g is None:
                continue
            self.place(w, g[:4])
            if g[4]:
                w.maximize()
            n += 1
        return n

    def frame(self, w):
        """The window's frame rectangle (client geometry + the frame extents)."""
        cx, cy, cw, ch = w.get_client_window_geometry()
        l, r, t, b = self.x.frame_extents(w.get_xid())
        return (cx - l, cy - t, cw + l + r, ch + t + b)

    def place(self, w, frame):
        self.x.place_frame(w.get_xid(), *frame)

    def undo_label(self):
        return UNDO[self.last[0]] if self.last else None
