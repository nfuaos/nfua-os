"""The page model: what is on the screen, where, what has the focus, what a key or a click does.

Pure (no Qt, no X): the painter (page.py) draws `layout()`, the input thread's keys and clicks
come through `key()` / `press()` / `release()`, and the returned action names go to the app.
Coordinates: device pixels, relative to the window (which covers the whole X screen); `mon`
is the primary monitor inside it; `s` the scale (2.0 at 200 %).
"""

# keysyms (X11/keysymdef.h)
XK = {"Up": 0xff52, "Down": 0xff54, "Left": 0xff51, "Right": 0xff53, "Tab": 0xff09, "ISO_Left_Tab": 0xfe20,
      "Return": 0xff0d, "KP_Enter": 0xff8d, "space": 0x20, "Escape": 0xff1b, "Home": 0xff50, "End": 0xff57,
      "Shift_L": 0xffe1, "Shift_R": 0xffe2, "Control_L": 0xffe3, "Control_R": 0xffe4, "Alt_L": 0xffe9,
      "Alt_R": 0xffea, "Meta_L": 0xffe7, "Meta_R": 0xffe8, "Super_L": 0xffeb, "Super_R": 0xffec,
      "Delete": 0xffff, "KP_Delete": 0xff9f, "KP_Decimal": 0xffae}
KP_DIGITS = {0xffb1 + i: i + 1 for i in range(9)}           # KP_1 .. KP_9
MODIFIERS = {XK[k] for k in ("Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Meta_L", "Meta_R",
                             "Super_L", "Super_R")}

MAIN_LINKS = [("lock", "Lock", "l"), ("switch", "Switch user", "s"), ("signout", "Sign out", "o"),
              ("password", "Change a password", "p"), ("taskmgr", "Task Manager", "t")]
TROUBLE_LINKS = [("ts:taskbar", "Restart the taskbar", "b"), ("ts:desktop", "Restart the desktop", "d"),
                 ("ts:explorer", "Restart File Explorer", "x"), ("ts:wm", "Restart the window manager", "w"),
                 ("ts:display", "Fix the display", "y"), ("pick", "Pick a window to end", "k"),
                 ("back", "Back", None)]
POWER_ROWS = [("power:shutdown", "Shut down", "u"), ("power:restart", "Restart", "r"),
              ("power:dialog", "Shut down or sign out…", "d")]
MAX_ROWS = 5


class Item:
    __slots__ = ("id", "kind", "rect", "label", "accel", "enabled", "row")

    def __init__(self, id, kind, rect, label="", accel=None, enabled=True, row=None):
        self.id, self.kind, self.rect, self.label = id, kind, rect, label
        self.accel, self.enabled, self.row = accel, enabled, row

    def contains(self, x, y):
        rx, ry, rw, rh = self.rect
        return rx <= x < rx + rw and ry <= y < ry + rh

    def __repr__(self):
        return "Item(%s %s %s)" % (self.id, self.kind, self.rect)


class Model:
    def __init__(self, width=1920, height=1080, scale=1.0, mon=None):   # the app passes the real screen
        self.resize(width, height, scale, mon)
        self.reset()

    def resize(self, width, height, scale, mon=None):
        self.W, self.H, self.s = int(width), int(height), float(scale)
        self.mon = tuple(int(v) for v in (mon or (0, 0, width, height)))

    def reset(self):
        """A fresh showing: main page, no rows yet, focus on the first link but not drawn."""
        self.page = "main"
        self.power_open = False
        self.top = 0                 # first row shown (the list scrolls: every program has a row)
        self.rows = []               # dicts: win, title, app, pid, sure, hint, kind, group, protection, state
        self.checking = True         # the ping round is still running
        self.raw_kbd = self.raw_ptr = False
        self.settling = True
        self.status = ""
        self.confirm = None          # dict: row index, what ("session" | "game" | "pick"), lines
        self.focus = "lock"
        self.focus_visible = False
        self.auto = True             # the focus is where default_focus() put it (rows may move it)
        self.checking_n = 0          # windows that missed a ping but are not yet Not responding
        self.hover = None
        self.pressed = None
        self.mods = set()

    # ---------------------------------------------------------------- geometry helpers
    def px(self, v):
        return int(round(v * self.s))

    @property
    def raw(self):
        return self.raw_kbd or self.raw_ptr

    def _col(self):
        mx, my, mw, mh = self.mon
        w = self.px(360)
        return mx + (mw - w) // 2, w

    def _panel_h(self, n):
        return self.px(52) + n * self.px(56) + self.px(12)

    def _below_links(self, page):
        """Height the page draws under its last link: the raw-mode note, then a status line."""
        raw = self.raw and page in ("main", "troubleshoot")
        h = self.px(28) + self.px(56) if raw else 0
        if self.status:
            h += self.px(8 if raw else 28) + self.px(28)
        return h

    def _geometry(self, page):
        """(rows on screen, top of the links, Cancel's y) for `page`.

        The roomy layout (4K at 200 %, 1080p) is the classic one, unchanged. When the stack would
        reach Cancel (1366x768 or 1280x800 at 100 % with the Not responding list, the raw-mode note
        or a status line), the short-screen layout takes over: Cancel moves down to just above the
        footer, the gap under the list shrinks, the list shows fewer rows (it scrolls, the header
        says "1-3 of 5 programs") and a page without the list moves its links up."""
        mx, my, mw, mh = self.mon
        n_links = len(MAIN_LINKS if page == "main" else TROUBLE_LINKS)
        block = n_links * self.px(46)
        below = self._below_links(page)
        shift = self.px(30) if page == "troubleshoot" else 0      # room for the "Troubleshoot" title
        want = min(len(self.rows), MAX_ROWS) if page == "main" else 0
        centre = my + (mh - block) // 2

        def links_top(n, gap):
            top = centre
            if n:
                top = max(top, my + self.px(70) + self._panel_h(n) + gap)
            return top + shift

        def end(top):                                  # bottom of what sits under the links
            return top + block - self.px(6) + below

        top = links_top(want, self.px(48))
        cancel_y = min(max(top + block + self.px(150), my + int(mh * 0.80)), my + mh - self.px(120))
        if end(top) + self.px(16) <= cancel_y:
            return want, top, cancel_y
        cancel_y = my + mh - self.px(84)               # just above the footer line (Cancel is centred,
        room = cancel_y - self.px(16)                  # the corner link and the power button sit at the sides)
        if want:
            n = want
            while n > 1 and end(links_top(n, self.px(24))) > room:
                n -= 1
            return n, links_top(n, self.px(24)), cancel_y
        top = max(my + self.px(70) + shift, min(links_top(0, 0), room - (block - self.px(6) + below)))
        return 0, top, cancel_y

    def rows_fit(self):
        """How many rows of the program list are on screen (MAX_ROWS, fewer on a short screen)."""
        return max(1, self._geometry("main")[0]) if self.rows else MAX_ROWS

    def panel_rect(self):
        if not self.rows or self.page != "main":
            return None
        mx, my, mw, mh = self.mon
        w = self.px(820)
        n = min(len(self.rows), self.rows_fit())
        return (mx + (mw - w) // 2, my + self.px(70), w, self._panel_h(n))

    def list_top(self, n_links=None):
        return self._geometry(self.page if self.page in ("main", "troubleshoot") else "main")[1]

    # ---------------------------------------------------------------- layout
    def layout(self):
        """Every focusable or drawn thing of the current page, in focus order."""
        items = []
        mx, my, mw, mh = self.mon
        if self.page == "pick":
            return items
        if self.page == "confirm" and self.confirm:
            c = self.confirm
            bw, bh, gap = self.px(140), self.px(36), self.px(12)
            ids = [("confirm:end", "End task"), ("confirm:force", "Force kill")]
            if c.get("group"):
                ids.append(("confirm:game", "Kill game"))
            ids.append(("confirm:cancel", "Cancel"))
            total = len(ids) * bw + (len(ids) - 1) * gap
            x = mx + (mw - total) // 2
            y = my + mh // 2 + self.px(40)
            for i, (iid, label) in enumerate(ids):
                items.append(Item(iid, "button", (x + i * (bw + gap), y, bw, bh), label,
                                  enabled=not (iid == "confirm:end" and c.get("no_end"))))
            return items
        pr = self.panel_rect()
        if pr:
            x0, y0, w0, _h0 = pr
            for i in self.visible():
                r = self.rows[i]
                ry = y0 + self.px(52) + (i - self.top) * self.px(56)
                bh, bw, gap = self.px(32), self.px(104), self.px(8)
                bx = x0 + w0 - self.px(16)
                btns = []
                if r.get("group"):
                    btns.append(("game:%d" % i, "Kill game"))
                btns.append(("force:%d" % i, "Force kill"))
                btns.append(("end:%d" % i, "End task"))
                for iid, label in btns:                       # right to left
                    bx -= bw
                    items.append(Item(iid, "button", (bx, ry + self.px(10), bw, bh), label,
                                      enabled=r.get("protection") != "critical" and r.get("state") != "gone", row=i))
                    bx -= gap
            # buttons were added right to left per row: put each row's in left-to-right order
            rowbtns = {}
            for it in items:
                rowbtns.setdefault(it.row, []).append(it)
            items = [it for row in sorted(rowbtns) for it in sorted(rowbtns[row], key=lambda b: b.rect[0])]
        links = MAIN_LINKS if self.page == "main" else TROUBLE_LINKS
        cx, cw = self._col()
        _n, top, cancel_y = self._geometry("main" if self.page == "main" else "troubleshoot")
        for i, (iid, label, acc) in enumerate(links):
            items.append(Item(iid, "link", (cx, top + i * self.px(46), cw, self.px(40)), label, acc))
        # bottom: Troubleshoot link (left), Cancel (centre), power (right)
        if self.page == "main":
            items.append(Item("troubleshoot", "corner", (mx + self.px(24), my + mh - self.px(64), self.px(200), self.px(40)),
                              "Troubleshoot ▸", "r"))
        items.append(Item("cancel", "button", (mx + (mw - self.px(120)) // 2, cancel_y, self.px(120), self.px(34)),
                          "Cancel"))
        if self.page == "main":
            items.append(Item("power", "icon", (mx + mw - self.px(72), my + mh - self.px(72), self.px(48), self.px(48)),
                              "Power", "u"))
            if self.power_open:
                pw, ph = self.px(260), self.px(40)
                px_ = mx + mw - self.px(24) - pw
                py = my + mh - self.px(80) - len(POWER_ROWS) * ph - self.px(8)
                for i, (iid, label, acc) in enumerate(POWER_ROWS):
                    items.append(Item(iid, "menu", (px_, py + self.px(4) + i * ph, pw, ph), label, acc))
        return items

    def power_menu_rect(self):
        rows = [it for it in self.layout() if it.kind == "menu"]
        if not rows:
            return None
        x, y, w, h = rows[0].rect
        return (x, y - self.px(4), w, len(rows) * h + self.px(8))

    def warning_rect(self):
        """The raw-mode note: right under the list (coordinator's look note: no red on blue)."""
        if not self.raw or self.page not in ("main", "troubleshoot"):
            return None
        links = [it for it in self.layout() if it.kind == "link"]
        if not links:
            return None
        x, y, w, h = links[-1].rect
        mx, my, mw, mh = self.mon
        ww = self.px(760)
        return (mx + (mw - ww) // 2, y + h + self.px(28), ww, self.px(56))

    def status_rect(self):
        wr = self.warning_rect()
        links = [it for it in self.layout() if it.kind == "link"]
        mx, my, mw, mh = self.mon
        if wr:
            y = wr[1] + wr[3] + self.px(8)
        elif links:
            y = links[-1].rect[1] + links[-1].rect[3] + self.px(28)
        else:
            y = my + mh // 2 + self.px(100)
        return (mx + self.px(40), y, mw - self.px(80), self.px(28))

    # ---------------------------------------------------------------- focus
    def focusable(self):
        items = [it for it in self.layout() if it.enabled]
        if self.power_open:
            return [it for it in items if it.kind == "menu"]
        return items

    def _find(self, iid):
        for it in self.layout():
            if it.id == iid:
                return it
        return None

    def move_focus(self, step):
        items = self.focusable()
        if not items:
            return
        ids = [it.id for it in items]
        self.auto = False
        if not self.focus_visible and self.focus in ids:
            self.focus_visible = True
            return
        i = ids.index(self.focus) if self.focus in ids else (-1 if step > 0 else 0)
        nxt = ids[(i + step) % len(ids)]
        cur = items[i] if self.focus in ids else None
        if cur is not None and cur.row is not None and self.page == "main":
            same_row = [it.id for it in items if it.row == cur.row]
            nr = cur.row + (1 if step > 0 else -1)
            edge = same_row[-1] if step > 0 else same_row[0]
            if cur.id == edge and 0 <= nr < len(self.rows) and nr not in self.visible():
                self.show_row(nr)                        # the list scrolls to the next program
                row_ids = [it.id for it in self.focusable() if it.row == nr]
                if row_ids:
                    self.focus, self.focus_visible = row_ids[0] if step > 0 else row_ids[-1], True
                    return
        self.focus = nxt
        self.focus_visible = True

    def focus_to(self, iid, visible=True):
        """A deliberate focus (a key, the app opening a menu or page): rows arriving keep it."""
        self.focus, self.focus_visible, self.auto = iid, visible, False

    def default_focus(self):
        self._default_focus()
        self.auto = True

    def _default_focus(self):
        """Where the focus goes when the rows arrive: the culprit's Force kill in raw mode (one
        key ends it), else the first link (not drawn until a key is used, as on the classic desktop)."""
        c = self.culprit()
        if self.page == "main" and self.raw and c is not None:
            if self.top == 0 and c >= self.rows_fit():      # short screen: bring the culprit's row up
                self.show_row(c)
            it = self._find("force:%d" % c)
            if it and it.enabled:
                self.focus, self.focus_visible = it.id, True
                return
        if self.page == "main":
            self.focus, self.focus_visible = "lock", False
        elif self.page == "troubleshoot":
            self.focus = "ts:taskbar"
        elif self.page == "confirm":
            self.focus = "confirm:cancel"
            self.focus_visible = True

    def visible(self):
        """Indexes of the rows on screen."""
        return range(self.top, min(len(self.rows), self.top + self.rows_fit()))

    def scroll(self, step):
        """Scroll the list by `step` rows. True when it moved."""
        fit = self.rows_fit()
        top = max(0, min(self.top + step, max(0, len(self.rows) - fit)))
        moved, self.top = top != self.top, top
        if moved and self.focus.startswith(("end:", "force:", "game:")):
            verb, _, i = self.focus.partition(":")
            i = min(max(int(i), self.top), self.top + fit - 1)
            if not self._find("%s:%d" % (verb, i)):
                verb = "force"
            self.focus = "%s:%d" % (verb, i)
        return moved

    def show_row(self, i):
        fit = self.rows_fit()
        if i < self.top:
            self.top = i
        elif i >= self.top + fit:
            self.top = i - fit + 1
        self.top = max(0, min(self.top, max(0, len(self.rows) - fit)))

    def culprit(self):
        """Index of the confirmed culprit row, or None (then nothing is preselected)."""
        for i, r in enumerate(self.rows[:MAX_ROWS]):
            if r.get("culprit"):
                return i
        return None

    @staticmethod
    def _row_key(r):
        w = r.get("win") or 0
        return ("w", w) if w else ("p", r.get("group_root") or r.get("pid") or 0)

    def set_rows(self, rows):
        """New rows (every ping round). The focus stays where the user put it; a row button that
        has the focus follows its window; untouched focus goes to the default."""
        old = None
        if self.focus.startswith(("end:", "force:", "game:")):
            verb, _, i = self.focus.partition(":")
            if int(i) < len(self.rows):
                old = (verb, self._row_key(self.rows[int(i)]))
        top_key = self._row_key(self.rows[self.top]) if self.top < len(self.rows) else None
        self.rows = list(rows)
        self.checking = False
        self.top = next((i for i, r in enumerate(self.rows) if self._row_key(r) == top_key), self.top)
        self.show_row(min(self.top, max(0, len(self.rows) - 1)))
        if old is not None:
            for i, r in enumerate(self.rows):
                if self._row_key(r) == old[1]:
                    self.show_row(i)
                    if self._find("%s:%d" % (old[0], i)):
                        self.focus = "%s:%d" % (old[0], i)
                        return
        if self.auto:
            self.default_focus()
        elif not self._find(self.focus):
            self.focus_to("lock", self.focus_visible)

    # ---------------------------------------------------------------- input
    def key(self, keysym, down=True):
        """A key event (keysym of group 0). Returns an action name or None."""
        if keysym in MODIFIERS:
            (self.mods.add if down else self.mods.discard)(keysym)
            return None
        if not down:
            return None
        if keysym in (XK["Delete"], XK["KP_Delete"], XK["KP_Decimal"]) and self.mods & {XK["Control_L"], XK["Control_R"]}:
            return None                                   # the chord itself (or a repeat of it)
        if self.mods & {XK["Control_L"], XK["Control_R"], XK["Alt_L"], XK["Alt_R"], XK["Super_L"], XK["Super_R"]}:
            return None                                   # no combinations on this page
        shift = bool(self.mods & {XK["Shift_L"], XK["Shift_R"]})
        if keysym == XK["Escape"]:
            return self.escape()
        if keysym in (XK["Down"], XK["Right"]) or (keysym == XK["Tab"] and not shift):
            self.move_focus(1)
            return None
        if keysym in (XK["Up"], XK["Left"], XK["ISO_Left_Tab"]) or (keysym == XK["Tab"] and shift):
            self.move_focus(-1)
            return None
        if keysym in (XK["Return"], XK["KP_Enter"], XK["space"]):
            if not self.focus_visible:
                self.focus_visible = True
                self.auto = False
                return None
            it = self._find(self.focus)
            return self.activate(it)
        digit = None
        if 0x31 <= keysym <= 0x39:
            digit = keysym - 0x30
        elif keysym in KP_DIGITS:
            digit = KP_DIGITS[keysym]
        if digit is not None and self.page == "main" and self.top + digit <= len(self.rows) and digit <= self.rows_fit():
            it = self._find("force:%d" % (self.top + digit - 1))
            if it and it.enabled:
                self.focus_to(it.id)
            return None
        if 0x61 <= keysym <= 0x7a or 0x41 <= keysym <= 0x5a:
            return self.accel(chr(keysym).lower())
        return None

    def accel(self, ch):
        if self.page == "main" and not self.power_open and ch in "efg" and self.rows:
            i = self._row_of_focus()
            if i is None:
                return None
            iid = {"e": "end", "f": "force", "g": "game"}[ch] + ":%d" % i
            it = self._find(iid)
            return self.activate(it)
        if self.page in ("main", "troubleshoot") and ch == "k":
            return "pick"
        for it in self.focusable():
            if it.accel == ch:
                return self.activate(it)
        return None

    def _row_of_focus(self):
        it = self._find(self.focus)
        if it is not None and it.row is not None:
            return it.row
        c = self.culprit()
        if c is not None:
            return c
        return 0 if len(self.rows) == 1 else None

    def escape(self):
        if self.power_open:
            self.power_open = False
            self.focus_to("power")
            return None
        if self.page == "troubleshoot":
            return "back"
        if self.page in ("confirm", "pick"):
            return "confirm:cancel" if self.page == "confirm" else "pick:cancel"
        return "cancel"

    def activate(self, it):
        if it is None or not it.enabled:
            return None
        self.focus, self.hover, self.auto = it.id, None, False
        return it.id

    def item_at(self, x, y):
        items = self.layout()
        if self.power_open:
            for it in items:
                if it.kind == "menu" and it.contains(x, y):
                    return it
            return None
        for it in items:
            if it.contains(x, y):
                return it
        return None

    def press(self, x, y):
        it = self.item_at(x, y)
        self.pressed = it.id if it and it.enabled else None
        if self.power_open and it is None:
            self.power_open = False           # a click outside closes the menu
        return None

    def release(self, x, y):
        it = self.item_at(x, y)
        was, self.pressed = self.pressed, None
        if it is not None and it.id == was:
            self.focus_visible = False        # mouse use: no keyboard frame (classic behaviour)
            return self.activate(it)
        return None

    def motion(self, x, y):
        it = self.item_at(x, y)
        new = it.id if it and it.enabled else None
        changed = new != self.hover
        self.hover = new
        return changed
