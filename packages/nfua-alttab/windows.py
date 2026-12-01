"""The window list: which windows get a tile, in most-recently-used order.

Same choice as the taskbar (the taskbar's tasks.py `_wanted`): every window the window
manager lists, minus skip-taskbar windows and the desktop / dock / splash / menu / toolbar types.
Nothing is watched per window: the list is read when Alt+Tab is pressed. Only the root window's
_NET_ACTIVE_WINDOW changes are followed, to know the order of use.
"""

SKIP_TYPES = ("_NET_WM_WINDOW_TYPE_DESKTOP", "_NET_WM_WINDOW_TYPE_DOCK", "_NET_WM_WINDOW_TYPE_SPLASH",
              "_NET_WM_WINDOW_TYPE_MENU", "_NET_WM_WINDOW_TYPE_TOOLBAR")
ALL_DESKTOPS = 0xFFFFFFFF


class Win:
    __slots__ = ("xid", "title", "cls", "inst", "hint", "desktop", "minimized", "fullscreen", "bypass",
                 "frame", "w", "h", "mapped")

    def __repr__(self):
        return "<Win %#x %r>" % (self.xid, self.title)


class WindowList:
    def __init__(self, x):
        self.x = x
        self.mru = []                      # window ids, most recently used first
        self.static = {}                   # xid -> (cls, inst, hint, wanted type): never changes in practice
        self.active = 0
        self.screen = (1 << 30, 1 << 30)
        self.monitors = []                 # [(x, y, w, h)] device px; read with the screen size
        self._screen_size()
        self._skip_types = {x.atom(n) for n in SKIP_TYPES}
        self._a_skip = x.atom("_NET_WM_STATE_SKIP_TASKBAR")
        self._a_hidden = x.atom("_NET_WM_STATE_HIDDEN")
        self._a_full = x.atom("_NET_WM_STATE_FULLSCREEN")
        self.a_active = x.atom("_NET_ACTIVE_WINDOW")
        self.a_clients = x.atom("_NET_CLIENT_LIST")
        # start-up order: the stacking order, top first, is the best guess of "recently used"
        self.mru = list(reversed(self._clients(stacking=True)))
        self.note_active()

    def _screen_size(self):
        r = self.x.attributes(self.x.root)
        if r is not None:
            self.screen = (r.width, r.height)
        mons = self.x.monitors() if hasattr(self.x, "monitors") else []
        self.monitors = mons or [(0, 0) + self.screen]

    def covers_a_monitor(self, x, y, w, h):
        """A frame that covers one whole monitor (a borderless fullscreen game on any of them),
        or the whole screen when the monitors are unknown."""
        return any(x <= mx and y <= my and x + w >= mx + mw and y + h >= my + mh
                   for mx, my, mw, mh in self.monitors)

    def _clients(self, stacking=False):
        return [w for w in self.x.longs(self.x.root, "_NET_CLIENT_LIST_STACKING" if stacking
                                        else "_NET_CLIENT_LIST", 8192) if w]

    def note_active(self):
        """The active window changed: it moves to the front of the order. Returns its id (0 = none)."""
        got = self.x.longs(self.x.root, "_NET_ACTIVE_WINDOW")
        a = got[0] if got else 0
        self.active = a
        if a:
            if a in self.mru:
                self.mru.remove(a)
            self.mru.insert(0, a)
            del self.mru[512:]
        return a

    def prune(self):
        """The window list changed: forget closed windows (the X server reuses their ids).
        Returns the set of windows that exist."""
        have = set(self._clients())
        self.mru = [w for w in self.mru if w in have]
        for gone in [k for k in self.static if k not in have]:
            del self.static[gone]
        return have

    def _static(self, xid):
        s = self.static.get(xid)
        if s is None:
            x = self.x
            parts = x.text(xid, "WM_CLASS").split("\0")
            inst, cls = (parts + ["", ""])[:2]
            hint = x.text(xid, "_KDE_NET_WM_DESKTOP_FILE") or x.text(xid, "_GTK_APPLICATION_ID")
            types = x.longs(xid, "_NET_WM_WINDOW_TYPE")
            wanted = not (types and types[0] in self._skip_types)
            s = self.static[xid] = (cls, inst, hint, wanted)
        return s

    def info(self, xid):
        """A Win for one window id, or None if it gets no tile (or is gone)."""
        x = self.x
        cls, inst, hint, wanted = self._static(xid)
        if not wanted:
            return None
        state = x.longs(xid, "_NET_WM_STATE")
        if self._a_skip in state:
            return None
        frame = x.frame_of(xid)
        a = x.attributes(frame) if frame else None
        if a is None:
            self.static.pop(xid, None)
            return None
        w = Win()
        w.xid, w.cls, w.inst, w.hint = xid, cls, inst, hint
        w.title = x.text(xid, "_NET_WM_NAME") or x.text(xid, "WM_NAME") or cls or "Window"
        d = x.longs(xid, "_NET_WM_DESKTOP")
        w.desktop = d[0] & 0xFFFFFFFF if d else ALL_DESKTOPS
        w.minimized = self._a_hidden in state
        # fullscreen by state, or a borderless window that covers a whole monitor (games do that;
        # with two monitors one of them, not the whole X screen)
        w.fullscreen = self._a_full in state or self.covers_a_monitor(a.x, a.y, a.width, a.height)
        b = x.longs(xid, "_NET_WM_BYPASS_COMPOSITOR")
        w.bypass = bool(b and b[0] == 1)
        w.frame, w.w, w.h, w.mapped = frame, max(1, a.width), max(1, a.height), a.map_state == 2
        return w

    def list(self, this_workspace_only=False):
        """Wins that get a tile, most recently used first."""
        self._screen_size()
        clients = self._clients()
        have = set(clients)
        self.mru = [w for w in self.mru if w in have]
        for gone in [k for k in self.static if k not in have]:
            del self.static[gone]
        known = set(self.mru)
        rest = [w for w in reversed(self._clients(stacking=True)) if w in have and w not in known]
        rest += [w for w in clients if w not in known and w not in rest]
        cur = None
        if this_workspace_only:
            got = self.x.longs(self.x.root, "_NET_CURRENT_DESKTOP")
            cur = got[0] if got else None
        out = []
        for xid in self.mru + rest:
            w = self.info(xid)
            if w is None:
                continue
            if cur is not None and w.desktop not in (cur, ALL_DESKTOPS):
                continue
            out.append(w)
        return out

    # ---- acting on a window
    def activate(self, win, time=0):
        x = self.x
        if win.desktop != ALL_DESKTOPS:
            got = x.longs(x.root, "_NET_CURRENT_DESKTOP")
            if got and got[0] != win.desktop:
                x.root_message("_NET_CURRENT_DESKTOP", x.root, [win.desktop, time])
        x.root_message("_NET_ACTIVE_WINDOW", win.xid, [2, time, 0])          # 2 = from a pager

    def close(self, win, time=0):
        self.x.root_message("_NET_CLOSE_WINDOW", win.xid, [time, 2])
