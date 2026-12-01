"""Automatically hide the taskbar (config `autohide`).

Hidden, the bar keeps a 2 px line (1 logical px) on the screen at its edge; the rest of it is moved
off the screen and it reserves no space (application windows use the whole screen). It comes out:
  - when the pointer touches that line (the bar's own window gets the pointer), at once;
  - for the start menu opening, an app asking for attention, Win+number, the Win+X menu,
    something dragged onto the line;
and slides back in SHOW_MS. It hides HIDE_MS after the pointer has left it, never while one of its
menus, flyouts or lists is open (then it looks again every HIDE_MS until they are closed).
Timers run only while it slides or waits to hide: idle stays idle.
"""
from gi.repository import GLib

SHOW_MS = 150                  # the slide
STEP_MS = 15
HIDE_MS = 500                  # after the pointer has left


class AutoHide:
    def __init__(self, bar):
        self.bar = bar
        self.shown = False
        self.offset = 1.0          # 0 = fully out, 1 = hidden (all but the line)
        self._anim = 0
        self._hide = 0
        self.inside = False
        self.reveals = []          # why it came out lately (tests)

    @property
    def on(self):
        return bool(self.bar.cfg.get("autohide"))

    def state(self):
        return {"on": self.on, "shown": self.shown, "offset": round(self.offset, 2), "inside": self.inside,
                "reveals": self.reveals[-8:]}

    # ---- where the bar is
    def position(self, x, y, w, h, mon):
        """The window's place for the shown place (x, y, w, h) and the current offset."""
        if not self.on:
            return x, y
        mx, my, mw, mh = mon
        edge = self.bar.bar_edge()
        hidden = {"bottom": (x, my + mh - 1), "top": (x, my - h + 1), "left": (mx - w + 1, y),
                  "right": (mx + mw - 1, y)}[edge]
        k = self.offset
        return int(round(x + (hidden[0] - x) * k)), int(round(y + (hidden[1] - y) * k))

    # ---- out and back
    def reveal(self, why="pointer", instant=False):
        if not self.on:
            return
        self._cancel_hide()
        if why not in ("pointer",) or not self.reveals or self.reveals[-1] != why:
            self.reveals.append(why)
        self._go(0.0, instant)
        if not self.inside:                       # not opened by the pointer: hide again later
            self._hide_soon()

    def hide(self):
        if self.on:
            self._go(1.0, False)

    def _go(self, target, instant):
        self.shown = target == 0.0
        if self._anim:
            GLib.source_remove(self._anim)
            self._anim = 0
        if instant or self.offset == target:
            self.offset = target
            self.bar.place()
            return
        step = STEP_MS / float(SHOW_MS)

        def tick():
            self.offset = max(target, self.offset - step) if target < self.offset else min(target, self.offset + step)
            self.bar.place()
            if self.offset == target:
                self._anim = 0
                return False
            return True
        self._anim = GLib.timeout_add(STEP_MS, tick)

    # ---- the pointer
    def entered(self):
        self.inside = True
        if self.on:
            self.reveal("pointer")

    def left(self):
        self.inside = False
        if self.on and self.shown:
            self._hide_soon()

    def _busy(self):
        """Something of the bar is open: it stays out."""
        from widgets import Flyout
        b = self.bar
        if Flyout.current is not None or b.menu is not None or b.mover.kind is not None:
            return True
        s = b.strip
        if s is not None and (s.list.get_visible() or s.jump is not None):
            return True
        import power
        return power.state().get("menu") is not None

    def _hide_soon(self):
        self._cancel_hide()
        self._hide = GLib.timeout_add(HIDE_MS, self._hide_now)

    def _hide_now(self):
        if self.inside or self._busy():
            return True                           # looks again in HIDE_MS
        self._hide = 0
        self.hide()
        return False

    def _cancel_hide(self):
        if self._hide:
            GLib.source_remove(self._hide)
            self._hide = 0

    def stop(self):
        self._cancel_hide()
        if self._anim:
            GLib.source_remove(self._anim)
            self._anim = 0
