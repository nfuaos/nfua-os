"""Window pictures for the tiles, with the compositor off.

With no compositor a window's content exists only where the screen shows it. So:

* While the panel is CLOSED nothing is redirected and nothing runs. The only picture taken is
  one small snapshot of a window after it has been in front for a moment (read straight from the
  screen, shrunk by the X server); that is what a minimized window shows later.
* While the panel is OPEN each mapped window is asked to keep its own off-screen picture
  (Composite redirect, automatic mode: the screen still shows it as usual). The window repaints
  itself into it, Damage reports every change, and the changed ones are shrunk by the X server
  (Render halving steps) and only the small result is read back. All of it is undone when the
  panel closes; if this process dies the X server undoes it by itself.
* Fullscreen windows and windows that ask to bypass compositing are never redirected (a game's
  direct rendering stays untouched); they are read once from the screen if they are in front.
"""
import time

import x as xmod


class _Watch:
    __slots__ = ("frame", "damage", "due", "dirty", "first", "not_before")

    def __init__(self, frame, damage, due):
        self.frame, self.damage, self.due = frame, damage, due
        self.dirty, self.first, self.not_before = False, True, 0.0


def is_valid_capture(data, w, h, stride):
    """True when (data, w, h, stride) is a plausible BGRX frame: valid dimensions,
    not an all-zero dead Glamor frame, and not >95% full-RGB high-amplitude snow noise."""
    if not data or w <= 0 or h <= 0 or stride < w * 4 or len(data) < h * stride:
        return False
    if not isinstance(data, (bytes, bytearray)):
        data = bytes(data)
    row_bytes = w * 4
    has_rgb = False
    for py, px in ((0, 0), (h // 2, w // 2), (h - 1, w - 1), (0, w - 1), (h - 1, 0)):
        i = py * stride + px * 4
        if data[i] or data[i + 1] or data[i + 2]:
            has_rgb = True
            break
    if not has_rgb:
        if stride == row_bytes:
            end = h * row_bytes
            n = w * h
            if (data[0:end:4].count(0) == n and data[1:end:4].count(0) == n
                    and data[2:end:4].count(0) == n):
                return False
        else:
            for y in range(h):
                base = y * stride
                end = base + row_bytes
                if (data[base:end:4].count(0) != w or data[base + 1:end:4].count(0) != w
                        or data[base + 2:end:4].count(0) != w):
                    has_rgb = True
                    break
            if not has_rgb:
                return False
    bx = 1 if w >= 6 else 0
    by = 1 if h >= 6 else 0
    x0, x1 = bx, w - bx
    y0, y1 = by, h - by
    sx = max(1, (x1 - x0 - 1) // 24)
    sy = max(1, (y1 - y0 - 1) // 24)
    pairs = sharp = nonzero = sampled = 0
    for y in range(y0, y1, sy):
        row = y * stride
        has_down = y + 1 < y1
        for x in range(x0, x1, sx):
            i = row + x * 4
            b, g, r = data[i], data[i + 1], data[i + 2]
            sampled += 1
            if b or g or r:
                nonzero += 1
            if x + 1 < x1:
                pairs += 1
                if abs(data[i + 4] - b) > 45 and abs(data[i + 5] - g) > 45 and abs(data[i + 6] - r) > 45:
                    sharp += 1
            if has_down:
                j = i + stride
                pairs += 1
                if abs(data[j] - b) > 45 and abs(data[j + 1] - g) > 45 and abs(data[j + 2] - r) > 45:
                    sharp += 1
    if pairs > 0 and nonzero >= max(2, sampled // 10) and sharp * 20 > pairs * 19:
        return False
    return True


class Thumbs:
    def __init__(self, x):
        self.x = x
        self.ok = x.render
        self.live = x.composite and x.damage_event is not None
        self.cache = {}            # xid -> (bytearray BGRX, w, h, stride): the last picture taken
        self.watched = {}          # xid -> _Watch
        self.by_frame = {}         # frame -> xid
        self.spent = 0.0           # seconds spent capturing in this panel session
        self.captures = 0
        self.last_cost = 0.0

    @staticmethod
    def fit(w, h, max_w, max_h):
        k = min(max_w / w, max_h / h, 1.0)
        return max(1, round(w * k)), max(1, round(h * k))

    def _store(self, xid, got, tw, th):
        if got is None:
            return False
        data, stride = got
        if not is_valid_capture(data, tw, th, stride):
            return False
        self.cache[xid] = (data, tw, th, stride)        # BGRX rows, screen px
        return True

    def snapshot(self, win, max_w, max_h):
        """Picture of a window as the screen shows it now (it should be in front). No redirect."""
        if not self.ok or not win.mapped:
            return False
        t = time.perf_counter()
        tw, th = self.fit(win.w, win.h, max_w, max_h)
        ok = self._store(win.xid, self.x.shrink(win.frame, tw, th), tw, th)
        self.last_cost = time.perf_counter() - t
        return ok

    # ---- only while the panel is open
    def watch(self, win, settle=0.5):
        """Start keeping this window's own picture. The first capture waits for the window to
        repaint itself (Damage), at the latest `settle` seconds from now."""
        if not self.live or win.xid in self.watched or not win.mapped or win.fullscreen or win.bypass:
            return False
        before = xmod.X.errors
        self.x.redirect(win.frame)
        damage = self.x.damage_create(win.frame)
        self.x.sync()
        if xmod.X.errors != before:
            # one of the two failed (the window just closed, a window that cannot be redirected,
            # or an error of an earlier request arrived with this sync): undo both, or the Damage
            # handle and the redirect stay behind until this process ends (an error from undoing
            # what did not exist is counted and ignored)
            if damage:
                self.x.damage_destroy(damage)
            self.x.unredirect(win.frame)
            self.x.sync()
            return False
        self.watched[win.xid] = _Watch(win.frame, damage, time.monotonic() + settle)
        self.by_frame[win.frame] = win.xid
        return True

    def damaged(self, drawable):
        """A Damage event: the window drew something."""
        e = self.watched.get(self.by_frame.get(drawable))
        if e is not None and not e.dirty:
            e.dirty = True
            now = time.monotonic()
            # the first repaint after the redirect comes in pieces (frame, then content): wait a bit
            e.due = min(e.due, max(now + (0.04 if e.first else 0.0), e.not_before))

    def due(self, now):
        """Watched windows whose picture should be taken now."""
        return [xid for xid, e in self.watched.items() if e.due <= now]

    def next_due(self):
        return min((e.due for e in self.watched.values()), default=float("inf"))

    def capture(self, win, max_w, max_h, interval):
        """Read a watched window's own picture. True if the tile has a new picture."""
        e = self.watched.get(win.xid)
        if e is None:
            return False
        t = time.perf_counter()
        e.dirty, e.first, e.due = False, False, float("inf")    # until the next Damage event
        self.x.damage_reset(e.damage)
        a = self.x.attributes(e.frame)
        ok = False
        if a is not None and a.map_state == 2:
            tw, th = self.fit(a.width, a.height, max_w, max_h)
            ok = self._store(win.xid, self.x.shrink(e.frame, tw, th, named=True), tw, th)
        self.last_cost = time.perf_counter() - t
        self.spent += self.last_cost
        self.captures += 1
        # never more often than `interval`, and never more than a quarter of the time
        e.not_before = time.monotonic() + max(interval, self.last_cost * 3)
        return ok

    def release(self):
        """Undo every redirect (panel closed)."""
        for e in self.watched.values():
            self.x.damage_destroy(e.damage)
            self.x.unredirect(e.frame)
        self.watched.clear()
        self.by_frame.clear()
        self.x.sync()

    def forget(self, xid):
        e = self.watched.pop(xid, None)
        if e:
            self.by_frame.pop(e.frame, None)
            self.x.damage_destroy(e.damage)
            self.x.unredirect(e.frame)                          # an error on a dead window is ignored
        self.cache.pop(xid, None)

    def prune(self, alive):
        for xid in [k for k in self.cache if k not in alive]:
            del self.cache[xid]
