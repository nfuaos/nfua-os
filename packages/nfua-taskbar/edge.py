"""The taskbar as a hard screen edge: no window ever sits behind it (and no window's top goes\nabove the screen's top, for windows that draw their own title bar like Chrome).

The window manager (xfwm4) only keeps maximized and newly placed windows out of the taskbar's
space; you can still drag or resize a window under it. This closes that gap from the outside:

  while you drag   The moment a window starts to move (or its bottom edge is being resized) with a
                   mouse button held, a pointer barrier is put exactly where the pointer would be
                   when the window's bottom reaches the taskbar. The pointer stops there, so the
                   window stops there: a solid edge, no fighting with the window manager, no flicker.
                   A drag so fast that the pointer is past that spot before the barrier exists
                   is caught too: the pointer is put back on the last allowed row (8 ms check).
                   The barrier goes away when the button is released.
  everything else  A window that ends up over the taskbar some other way (keyboard move, the program
                   placed itself there, a drag that was faster than the first event) is moved up at
                   once, or made shorter if it is taller than the free space.

Left alone: full-screen windows (also borderless ones that simply cover the whole
screen), docks, the desktop, pop-ups/menus/overlays (not managed, or kept out of the window list)
and windows on other monitors. Off: "hard_edge": false in config.json.
"""
import time

import gi
gi.require_version("Wnck", "3.0")
from gi.repository import GLib, Wnck   # noqa: E402

import os
DEBUG = bool(os.environ.get('NFUA_TASKBAR_EDGE_DEBUG'))
BUTTONS = 0x100 | 0x200 | 0x400          # mouse buttons 1-3 in the pointer mask
KINDS = (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG, Wnck.WindowType.UTILITY)


class Frame:
    """The guard's rules are written for a bar at the bottom. For a bar on another edge the screen
    is turned so that the bar is at the bottom ("virtual" coordinates): rectangles and the pointer
    are turned in, barriers, pointer moves and window moves are turned back out."""

    def __init__(self, edge="bottom", sw=0, sh=0):
        self.edge, self.sw, self.sh = edge, sw, sh

    def pt(self, x, y):                       # real -> virtual
        e = self.edge
        if e == "top":
            return x, self.sh - 1 - y
        if e == "left":
            return y, self.sw - 1 - x
        if e == "right":
            return y, x
        return x, y

    def pt_out(self, x, y):                   # virtual -> real
        e = self.edge
        if e == "top":
            return x, self.sh - 1 - y
        if e == "left":
            return self.sw - 1 - y, x
        if e == "right":
            return y, x
        return x, y

    def rect(self, r):                        # real (x, y, w, h) -> virtual
        x, y, w, h = r
        e = self.edge
        if e == "top":
            return (x, self.sh - (y + h), w, h)
        if e == "left":
            return (y, self.sw - (x + w), h, w)
        if e == "right":
            return (y, x, h, w)
        return tuple(r)

    def allowed(self, up):
        """XFixes direction (real) for virtual "upwards" (up=False: the barrier lets the pointer go
        back up only) or "downwards" (up=True)."""
        towards_up = {"bottom": 8, "top": 2, "left": 1, "right": 4}[self.edge]
        towards_down = {"bottom": 2, "top": 8, "left": 4, "right": 1}[self.edge]
        return towards_down if up else towards_up


class EdgeGuard:
    def __init__(self, bar, log):
        self.bar, self.x, self.log = bar, bar.x, log
        self.f = Frame()               # the screen turned so that the bar is at the bottom
        self.top = None            # y of the taskbar's top edge, screen px (virtual: see Frame)
        self.x0 = self.x1 = 0      # its horizontal extent
        self.mon_top = self.mon_bottom = 0
        self.can_block = self.x.barriers_available()
        self.rects = {}            # xid -> last visible rect
        self.handlers = {}         # xid -> (window, [signal ids])
        self.drag = None           # {"xid", "start": rect at drag start, "barrier", "y"}
        self._poll = 0
        self.pushed = {}           # xid -> recent correction times (stop fighting a stubborn app)
        self.quiet = {}            # xid -> leave it alone until this time
        self.screen = Wnck.Screen.get_default()
        self._sigs = [self.screen.connect("window-opened", lambda _s, w: self._track(w)),
                      self.screen.connect("window-closed", lambda _s, w: self._untrack(w))]
        self.screen.force_update()
        for w in self.screen.get_windows():
            self._track(w)
        if not self.can_block:
            log("hard edge: no pointer barriers on this X server, windows are only pushed back")

    def state(self):
        return {"edge": self.f.edge, "top": self.top, "barriers": self.can_block, "windows": len(self.handlers),
                "drag": {"xid": self.drag["xid"], "y": self.drag["y"]} if self.drag else None}

    def stop(self):
        self._end_drag(check=False)
        for sid in self._sigs:
            self.screen.disconnect(sid)
        for w, ids in self.handlers.values():
            for sid in ids:
                w.disconnect(sid)
        self.handlers.clear()

    def set_area(self, edge, bar, monitor, screen):
        """Called by the bar whenever it is (re)placed: its edge, its rectangle, its monitor's
        rectangle and the screen's size, all real screen px."""
        f = Frame(edge, screen[0], screen[1])
        vb, vm = f.rect(bar), f.rect(monitor)
        top, x0, x1 = vb[1], vb[0], vb[0] + vb[2]
        changed = (edge, top, x0, x1) != (self.f.edge, self.top, self.x0, self.x1)
        self._end_drag(check=False)
        self.f = f
        self.top, self.x0, self.x1, self.mon_top, self.mon_bottom = top, x0, x1, vm[1], vm[1] + vm[3]
        if changed:
            GLib.timeout_add(400, self.check_all)

    # ---- the X calls, turned (see Frame)
    def _rects(self, xid):
        r = self.x.window_rects(xid)
        if r is None:
            return None
        outer, vis, client_h = r
        if self.f.edge in ("left", "right"):
            client_h = getattr(self.x, "last_client_width", client_h)
        return self.f.rect(outer), self.f.rect(vis), client_h

    def _pointer(self):
        px, py, mask = self.x.pointer()
        vx, vy = self.f.pt(px, py)
        return vx, vy, mask

    def _barrier(self, y, x0, x1, up=False):
        if self.f.edge == "bottom":
            return self.x.barrier_create(y, x0, x1, up=up)
        a, b = self.f.pt_out(x0, y), self.f.pt_out(x1, y)
        return self.x.barrier_line(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]),
                                   self.f.allowed(up))

    def _warp(self, x, y):
        self.x.warp(*self.f.pt_out(x, y))

    def _move(self, xid, outer, client_h, y=None, height=None):
        """Virtual: the frame's top to y and / or the client's height to height."""
        e = self.f.edge
        if e == "bottom":
            return self.x.move_resize(xid, y=y, height=height)
        frame_h = outer[3] - (client_h - height) if height is not None else outer[3]
        if e == "top":
            self.x.move_resize(xid, y=None if y is None else self.f.sh - (y + frame_h), height=height)
        elif e == "left":
            self.x.move_resize(xid, x=None if y is None else self.f.sw - (y + frame_h), width=height)
        else:
            self.x.move_resize(xid, x=y, width=height)

    def check_all(self):
        for w, _ids in list(self.handlers.values()):
            self._changed(w)
        return False

    # ---- which windows
    def _track(self, w):
        xid = w.get_xid()
        if xid in self.handlers:
            return
        self.handlers[xid] = (w, [w.connect("geometry-changed", self._changed),
                                  w.connect("state-changed", lambda w, *_: self._changed(w))])
        GLib.timeout_add(250, lambda: self._changed(w) and False)

    def _untrack(self, w):
        xid = w.get_xid()
        ent = self.handlers.pop(xid, None)
        if ent:
            for sid in ent[1]:
                ent[0].disconnect(sid)
        self.rects.pop(xid, None)
        self.pushed.pop(xid, None)
        self.quiet.pop(xid, None)
        if self.drag and self.drag["xid"] == xid:
            self._end_drag(check=False)

    def _applies(self, w):
        kind = w.get_window_type()
        if kind not in KINDS or w.is_fullscreen() or w.is_minimized() or w.is_shaded():
            return False
        # overlays and helper windows that stay out of the taskbar's window list are not ours to
        # move (dialogs are: they can be dragged like any window)
        return kind == Wnck.WindowType.DIALOG or not w.is_skip_tasklist()

    # ---- the rule
    def _changed(self, w):
        if self.top is None or w.get_xid() not in self.handlers:
            return False
        xid = w.get_xid()
        if not self._applies(w):
            self.rects.pop(xid, None)
            return False
        rects = self._rects(xid)
        if rects is None:
            return False
        outer, vis, client_h = rects
        old = self.rects.get(xid)
        self.rects[xid] = vis
        if vis[0] >= self.x1 or vis[0] + vis[2] <= self.x0 or vis[1] >= self.top:
            return False                               # beside or below the taskbar's monitor area
        if (vis[1] <= self.mon_top and vis[1] + vis[3] >= self.mon_bottom
                and vis[0] <= self.x0 and vis[0] + vis[2] >= self.x1):
            return False                               # covers the whole screen on purpose (a borderless
                                                       # full-screen game that doesn't say "fullscreen")
        over = vis[1] + vis[3] - self.top              # > 0: that many px are behind the taskbar
        under = self.mon_top - vis[1]                  # > 0: that many px are above the screen's top
                                                       # (windows drawing their own title bar, e.g. Chrome)
        px, py, mask = self._pointer()
        if DEBUG:
            self.log("edge: changed vis=%s over=%d ptr=%d,%d mask=%#x drag=%s" % (vis, over, px, py, mask, self.drag and (self.drag["follows"], self.drag["y"])))
        near = outer[0] - 24 <= px <= outer[0] + outer[2] + 24 and outer[1] - 24 <= py <= outer[1] + outer[3] + 24
        if mask & BUTTONS and self.can_block and (near or (self.drag and self.drag["xid"] == xid)):
            self._dragging(xid, old, vis, over, under, py)
        elif over > 0:
            self._push_back(xid, outer, vis, client_h, over)
        elif under > 0:
            self._push_down(xid, outer, under)
        return False

    def _dragging(self, xid, old, vis, over, under, py):
        d = self.drag
        if d is None or d["xid"] != xid:
            self._end_drag(check=False)
            d = self.drag = {"xid": xid, "start": old or vis, "barrier": 0, "y": None, "follows": False,
                             "moves": False, "tbarrier": 0, "ty": None}
            self._poll = GLib.timeout_add(8, self._watch_release)
        s = d["start"]
        if not d["follows"]:
            moved = (vis[2], vis[3]) == (s[2], s[3]) and (vis[0], vis[1]) != (s[0], s[1])
            bottom_resized = vis[1] == s[1] and vis[1] + vis[3] != s[1] + s[3]
            d["follows"] = moved or bottom_resized       # the bottom edge follows the pointer 1:1
            d["moves"] = moved                           # ... and so does the top edge
        if not d["follows"]:
            return
        # Pointer row at which the bottom meets the bar. The window trails the pointer during a
        # fast drag, so a reading taken while the pointer moves down is too low (never too high)
        # and one taken while it moves up is too high: keep the smallest "down" reading, and take
        # a reading as exact when the pointer stood still around it.
        y = py - over + 1
        last = d.get("py")
        d["py"] = py
        still = self._pointer()[1] == py and last == py
        if d["y"] is None or still or (last is not None and py >= last and y < d["y"]):
            if y != d["y"]:
                self.x.barrier_destroy(d["barrier"])
                d["barrier"] = self._barrier(y, self.x0, self.x1)
                d["y"] = y
        # A fast drag is past that row before the barrier exists (a barrier only stops a pointer
        # that crosses it): put the pointer back on the last allowed row, the window follows.
        px, now_y, mask = self._pointer()
        if mask & BUTTONS and now_y >= d["y"]:
            self._warp(px, d["y"] - 1)
            d["py"] = d["y"] - 1
        if d["moves"]:
            ty = py + under                              # pointer row at which the top meets the screen top
            if ty != d["ty"]:
                self.x.barrier_destroy(d["tbarrier"])
                d["tbarrier"] = self._barrier(ty, self.x0, self.x1, up=True) if ty > self.mon_top else 0
                d["ty"] = ty

    def _watch_release(self):
        if self.drag is None:
            self._poll = 0
            return False
        px, py, mask = self._pointer()
        if mask & BUTTONS:
            d = self.drag
            if d["follows"] and d["y"] is not None and py >= d["y"]:     # slipped past between events
                self._warp(px, d["y"] - 1)
            return True
        self._poll = 0
        self._end_drag(check=True)
        return False

    def _end_drag(self, check):
        d, self.drag = self.drag, None
        if self._poll:
            GLib.source_remove(self._poll)
            self._poll = 0
        if d is None:
            return
        self.x.barrier_destroy(d["barrier"])
        self.x.barrier_destroy(d.get("tbarrier", 0))
        ent = self.handlers.get(d["xid"])
        if check and ent:
            GLib.timeout_add(60, lambda: self._changed(ent[0]) and False)

    def _stubborn(self, xid):
        now = time.monotonic()
        if self.quiet.get(xid, 0) > now:
            return True
        recent = [t for t in self.pushed.get(xid, []) if now - t < 2.0]
        if len(recent) >= 6:                             # the app keeps putting itself back: leave it
            self.log("hard edge: window 0x%x keeps moving behind the taskbar, leaving it for a minute" % xid)
            self.quiet[xid] = now + 60
            self.pushed[xid] = []
            return True
        recent.append(now)
        self.pushed[xid] = recent
        return False

    def _push_down(self, xid, outer, under):
        if not self._stubborn(xid):
            self._move(xid, outer, outer[3], y=outer[1] + under)

    def _push_back(self, xid, outer, vis, client_h, over):
        if self._stubborn(xid):
            return
        room = self.top - self.mon_top
        if vis[3] <= room:
            self._move(xid, outer, client_h, y=outer[1] - over)
        else:                                            # taller than the screen above the taskbar
            shadow_top = vis[1] - outer[1]
            self._move(xid, outer, client_h, y=self.mon_top - shadow_top, height=max(60, client_h - (vis[3] - room)))
