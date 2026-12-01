"""Moving and resizing the taskbar while it is unlocked (Lock the taskbar off):

  move     press on an empty spot of the bar and move 8 px: the bar is held by the pointer. The
           screen is cut into four triangles by its diagonals; the bar jumps live to the edge of
           the triangle the pointer is in. Release = saved (`edge`); Esc = back where it was.
           The work area (strut) changes once, at the end, so windows are not shuffled meanwhile.
  resize   the bar's inner edge (a thin handle, resize pointer): a horizontal bar snaps to whole
           rows (`rows`, at most half the screen), a vertical one takes any width from 60 px to
           half the screen (`vertical_width`).
Locked: neither exists.
"""
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk   # noqa: E402

THRESHOLD = 8                      # px the pointer must move before the bar follows
HANDLE = 4                         # logical px of the resize handle on the inner edge


def nearest_edge(x, y, mon):
    """Screen edge rule: the edge of the triangle (cut by the screen's diagonals) the point is in."""
    mx, my, mw, mh = mon
    dx = (x - (mx + mw / 2.0)) / max(1.0, mw)
    dy = (y - (my + mh / 2.0)) / max(1.0, mh)
    if abs(dy) >= abs(dx):
        return "bottom" if dy > 0 else "top"
    return "right" if dx > 0 else "left"


class Mover:
    def __init__(self, bar):
        self.bar = bar
        self.kind = None            # "move" / "resize" while the pointer holds the bar
        self.start = None           # (x, y) of the press, logical root coordinates
        self.from_edge = None
        self.value = None           # the live edge / rows / width
        self.active = False         # past the threshold: the bar follows
        self.moves = 0              # how many times the bar jumped to another edge (tests)
        self.last_kind = None       # the kind of the last drag / resize that ended
        bar.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                       | Gdk.EventMask.KEY_PRESS_MASK)
        bar.connect("motion-notify-event", self._motion)
        bar.connect("button-release-event", self._release)
        bar.connect("key-press-event", self._key)

    def state(self):
        return {"kind": self.kind, "active": self.active, "value": self.value, "moves": self.moves}

    # ---- begin: a press on an empty spot (move) or on the handle (resize)
    def press(self, event, kind="move"):
        if self.bar.cfg.get("locked", True) or event.button != 1:
            return False
        self.kind, self.active = kind, kind == "resize"
        self.start = (event.x_root, event.y_root)
        self.from_edge = self.bar.bar_edge()
        # what Esc puts back: the edge, and the rows / width a resize may change live
        self.from_size = {"rows": self.bar.cfg.get("rows", 1), "vertical_width": self.bar.cfg.get("vertical_width", 80)}
        self.value = self.from_edge if kind == "move" else None
        self._moves_at_press = self.moves
        self._grab(event)
        return True

    def _grab(self, event):
        win = self.bar.get_window()
        if win is None:
            return
        seat = self.bar.get_display().get_default_seat()
        name = {"move": "grabbing", "resize": "ns-resize" if self.from_edge in ("bottom", "top") else "ew-resize"}[self.kind]
        cursor = Gdk.Cursor.new_from_name(self.bar.get_display(), name)
        seat.grab(win, Gdk.SeatCapabilities.ALL_POINTING | Gdk.SeatCapabilities.KEYBOARD, False, cursor, event, None, None)

    def _ungrab(self):
        self.bar.get_display().get_default_seat().ungrab()

    def _monitor(self):
        """The bar's monitor (logical px); the whole screen while a hot-plug leaves none."""
        from widgets import monitor_geometry
        return monitor_geometry(self.bar.get_display())

    # ---- follow the pointer
    def _motion(self, _w, ev):
        if self.kind is None:
            return False
        x, y = ev.x_root, ev.y_root
        if not self.active:
            if abs(x - self.start[0]) + abs(y - self.start[1]) < THRESHOLD:
                return True
            self.active = True
        mon = self._monitor()
        if self.kind == "move":
            edge = nearest_edge(x, y, mon)
            if edge != self.value:
                self.value = edge
                self.moves += 1
                self.bar.relocate(edge=edge)
            return True
        mx, my, mw, mh = mon
        edge = self.from_edge
        dist = {"bottom": my + mh - y, "top": y - my, "left": x - mx, "right": mx + mw - x}[edge]
        if edge in ("bottom", "top"):
            row = int(self.bar.cfg["height"])
            rows = max(1, min(4, int(round(dist / float(row))), mh // 2 // max(1, row)))
            if rows != self.value:
                self.value = rows
                self.bar.relocate(rows=rows)
        else:
            width = int(max(60, min(dist, 960, mw // 2)))
            if width != self.value:
                self.value = width
                self.bar.relocate(vertical_width=width)
        return True

    def _release(self, _w, ev):
        if self.kind is None or ev.button != 1:
            return False
        self._finish(keep=True)
        return True

    def _key(self, _w, ev):
        if self.kind is not None and ev.keyval == Gdk.KEY_Escape:
            self._finish(keep=False)
            return True
        return False

    def cancel(self):
        """As Esc: the bar back where the drag / resize began, nothing saved (the screen locks, sleep)."""
        if self.kind is not None:
            self._finish(keep=False)

    def _finish(self, keep):
        kind, value, active, from_edge = self.kind, self.value, self.active, self.from_edge
        self.last_kind = kind
        size = getattr(self, "from_size", None) or {}
        self.kind, self.active = None, False
        self._ungrab()
        if not active:                                   # a plain click: nothing moved
            return
        key = {"move": "edge"}.get(kind) or ("rows" if from_edge in ("bottom", "top") else "vertical_width")
        # live: the bar was rebuilt at another place / size on the way (a resize sets value at its
        # first motion; a move counts its jumps). A press on the resize handle and a release without
        # any motion leaves value None: nothing was rebuilt and nothing is saved.
        live = value is not None if kind == "resize" else self.moves != getattr(self, "_moves_at_press", self.moves)
        changed = value is not None and value != (from_edge if kind == "move" else size.get(key))
        if keep and changed:
            self.bar.relocate(done=True)
            self.bar._set(key, value)                  # saved; the work area set once, now
        elif live:                                       # Esc, or back where it began: the bar as it was
            self.bar.relocate(edge=from_edge, rows=size.get("rows"), vertical_width=size.get("vertical_width"),
                              restore=True)
        else:
            self.bar.relocate(done=True)


def handle(bar):
    """The resize handle along the bar's inner edge (unlocked only)."""
    from widgets import BAR
    h = Gtk.EventBox()
    h.get_style_context().add_class("resize-handle")
    h.set_visible_window(True)
    edge = BAR["edge"]
    if edge in ("bottom", "top"):
        h.set_size_request(-1, HANDLE)
        h.set_valign(Gtk.Align.START if edge == "bottom" else Gtk.Align.END)
        h.set_halign(Gtk.Align.FILL)
    else:
        h.set_size_request(HANDLE, -1)
        h.set_halign(Gtk.Align.END if edge == "left" else Gtk.Align.START)
        h.set_valign(Gtk.Align.FILL)
    name = "ns-resize" if edge in ("bottom", "top") else "ew-resize"

    def realized(w):
        w.get_window().set_cursor(Gdk.Cursor.new_from_name(w.get_display(), name))
    h.connect("realize", realized)
    h.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
    h.connect("button-press-event", lambda _w, ev: bar.mover.press(ev, "resize"))
    return h
