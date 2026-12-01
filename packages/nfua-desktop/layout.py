"""Where every desktop icon sits.  No Qt in here, so it can be tested on its own.

Positions are kept in grid cells: (column, row), counted from the top left.  With "Align icons
to grid" on they are whole numbers; with it off they may be fractions (1.5 = halfway between two
columns).  One set of positions is kept per screen size and icon size ("1920x1034@76x101"), so
a resolution that changes for a moment (a monitor that wakes up at 640x480) never shuffles the
normal layout: the small screen gets its own copy and the big one is found again untouched.

Ids: a file's name inside the Desktop folder, or "::pc", "::home", "::trash", "::network" for
the built-in icons.
"""
import json
import math
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import wire  # noqa: E402
wire.setup()

SPECIAL_ORDER = ["::pc", "::home", "::network", "::trash"]
STALE_MAX = 400          # remembered places of files that are gone (they get them back on return)


def layout_key(area_w, area_h, cell_w, cell_h):
    return "%dx%d@%gx%g" % (int(area_w), int(area_h), cell_w, cell_h)


class Layout:
    def __init__(self, cols, rows, pos=None):
        self.cols, self.rows = max(int(cols), 1), max(int(rows), 1)
        self.pos = {}                   # id -> (gx, gy); also ids that are not on the desktop now
        self.live = []                  # ids on the desktop now
        self.hints = {}                 # id -> (gx, gy, expires): where an item about to appear goes
        self.next_spot = None           # (gx, gy, expires, count): the next new item(s) go here
        self.changed = False
        for k, v in (pos or {}).items():
            try:
                self.pos[str(k)] = (float(v[0]), float(v[1]))
            except (TypeError, ValueError, IndexError):
                pass

    # ------------------------------------------------------------- basics
    def clamp(self, gx, gy):
        return (min(max(gx, 0.0), self.cols - 1.0), min(max(gy, 0.0), self.rows - 1.0))

    def slot(self, ident):
        """The grid cell an item counts as sitting in."""
        gx, gy = self.pos[ident]
        return self.slot_at(gx, gy)

    def slot_at(self, gx, gy):
        return (min(max(int(math.floor(gx + 0.5)), 0), self.cols - 1),
                min(max(int(math.floor(gy + 0.5)), 0), self.rows - 1))

    def taken(self, skip=()):
        skip = set(skip)
        return {self.slot(i) for i in self.live if i in self.pos and i not in skip}

    def first_free(self, taken, start=(0, 0)):
        """Top to bottom, then the next column."""
        c0, r0 = start
        for c in range(c0, self.cols):
            for r in range(r0 if c == c0 else 0, self.rows):
                if (c, r) not in taken:
                    return (c, r)
        for c in range(0, c0 + 1):
            for r in range(0, self.rows):
                if (c, r) not in taken:
                    return (c, r)
        return (self.cols - 1, self.rows - 1)          # desktop full: pile up in the last cell

    def nearest_free(self, taken, want):
        wx, wy = want
        best, best_d = None, None
        for c in range(self.cols):
            for r in range(self.rows):
                if (c, r) in taken:
                    continue
                d = (c - wx) ** 2 + (r - wy) ** 2
                if best_d is None or d < best_d - 1e-9:
                    best, best_d = (c, r), d
        return best if best is not None else (self.cols - 1, self.rows - 1)

    def _set(self, ident, gx, gy):
        new = self.clamp(gx, gy)
        if self.pos.get(ident) != new:
            self.pos.pop(ident, None)           # re-insert: newest last (stale pruning order)
            self.pos[ident] = new
            self.changed = True

    # ------------------------------------------------------------- what is on the desktop
    def sync(self, ids):
        """Called with the ids on the desktop now (in the order new ones should be placed).
        New items get: their hint (dropped / created / renamed here), the "next spot", their
        remembered place if it is free, or the first free cell."""
        now = time.time()
        old_live = set(self.live)
        self.live = list(ids)
        self.hints = {k: v for k, v in self.hints.items() if v[2] > now}
        if self.next_spot is not None and self.next_spot[2] <= now:
            self.next_spot = None
        taken = {self.slot(i) for i in self.live if i in old_live and i in self.pos}
        new = [i for i in self.live if not (i in old_live and i in self.pos)]

        def put(i, gx, gy):
            gx, gy = self.clamp(gx, gy)
            whole = abs(gx - round(gx)) < 1e-6 and abs(gy - round(gy)) < 1e-6
            if not whole and self.slot_at(gx, gy) not in taken:
                self._set(i, gx, gy)
            else:
                self._set(i, *self.nearest_free(taken, (gx, gy)))
            taken.add(self.slot(i))

        rest = []
        for i in new:                            # 1. dropped / created / renamed here
            hint = self.hints.pop(i, None)
            if hint is not None:
                put(i, hint[0], hint[1])
            else:
                rest.append(i)
        new, rest = rest, []
        for i in new:                            # 2. remembered place, if nobody took it
            if i in self.pos and self.slot(i) not in taken:
                self._set(i, *self.pos[i])
                taken.add(self.slot(i))
            else:
                rest.append(i)
        for i in rest:                           # 3. near the remembered place / at the "next
            if i in self.pos:                    #    spot", else the first free cell
                put(i, *self.pos[i])
            elif self.next_spot is not None:
                gx, gy, exp, count = self.next_spot
                self.next_spot = (gx, gy, exp, count - 1) if count > 1 else None
                put(i, gx, gy)
            else:
                self._set(i, *self.first_free(taken))
                taken.add(self.slot(i))
        self._prune()
        return self.take_changed()

    def take_changed(self):
        c, self.changed = self.changed, False
        return c

    def _prune(self):
        live = set(self.live)
        stale = [k for k in self.pos if k not in live]
        for k in stale[:max(len(stale) - STALE_MAX, 0)]:
            del self.pos[k]
            self.changed = True

    def hint(self, ident, gx, gy, seconds=30):
        self.hints[ident] = (gx, gy, time.time() + seconds)

    def hint_next(self, gx, gy, count=1, seconds=20):
        """The next `count` items that appear and have no place yet go to (gx, gy) / next to it."""
        self.next_spot = (gx, gy, time.time() + seconds, count)

    def rename(self, old, new):
        """A file was renamed: the new name takes over the place.  Not when the new name is an
        icon that is already there (a program saving through a temporary file, or a move that
        replaces a file): that icon stays where it is."""
        if new in self.live and new in self.pos and old != new:
            self.pos.pop(old, None)
            return False
        if old in self.pos and old != new:
            gx, gy = self.pos.pop(old)
            self.pos.pop(new, None)
            self.pos[new] = (gx, gy)
            self.live = [new if i == old else i for i in self.live if i != new or i == old]
            self.changed = True
            return True
        return False

    # ------------------------------------------------------------- moving
    def move(self, ids, dx, dy, align=True):
        """Drag: every item in ids moves by (dx, dy) cells.  Aligned: snaps to cells, and an
        item landing on a cell another (not dragged) item uses goes to the nearest free one."""
        ids = [i for i in ids if i in self.pos and i in self.live]
        if not ids:
            return False
        if not align:
            for i in ids:
                gx, gy = self.pos[i]
                self._set(i, gx + dx, gy + dy)
            return self.take_changed()
        taken = self.taken(skip=ids)
        # nearest to their target first, so a group keeps its shape where it can
        want = {i: self.clamp(self.pos[i][0] + dx, self.pos[i][1] + dy) for i in ids}
        for i in sorted(ids, key=lambda i: (abs(want[i][0] - round(want[i][0])) +
                                            abs(want[i][1] - round(want[i][1])), ids.index(i))):
            s = self.slot_at(*want[i])
            if s in taken:
                s = self.nearest_free(taken, want[i])
            taken.add(s)
            self._set(i, *s)
        return self.take_changed()

    def place(self, ident, gx, gy, align=True):
        """Put one item at a spot (same collision rule as move)."""
        if ident not in self.pos:
            self.pos[ident] = (0.0, 0.0)
        if ident not in self.live:
            self.live.append(ident)
        return self.move([ident], gx - self.pos[ident][0], gy - self.pos[ident][1], align)

    def arrange(self, ordered):
        """Fill the grid from the top left in the given order (Sort by / Auto arrange)."""
        c = r = 0
        for i in ordered:
            self._set(i, c, r)
            r += 1
            if r >= self.rows:
                r, c = 0, min(c + 1, self.cols - 1)
        return self.take_changed()

    def order(self):
        """Live ids as they read on screen: column by column, top to bottom."""
        return sorted((i for i in self.live if i in self.pos),
                      key=lambda i: (self.slot(i)[0], self.pos[i][1], self.pos[i][0]))

    def index_at(self, gx, gy):
        """For auto arrange: the position in order() a drop at (gx, gy) inserts at."""
        c, r = self.slot_at(gx, gy)
        return min(c * self.rows + r, len(self.live))

    def reinsert(self, ids, index):
        """Auto arrange drag: take ids out of the reading order and put them back at index."""
        ids = [i for i in ids if i in self.live]
        cur = self.order()
        before = len([i for i in cur[:index] if i in ids])
        rest = [i for i in cur if i not in ids]
        index = max(min(index - before, len(rest)), 0)
        return self.arrange(rest[:index] + ids + rest[index:])

    def snap_all(self):
        """Align icons to grid switched on: every item to its own (or the nearest free) cell."""
        taken = set()
        for i in self.order():
            s = self.slot(i)
            if s in taken:
                s = self.nearest_free(taken, self.pos[i])
            taken.add(s)
            self._set(i, *s)
        return self.take_changed()

    def refit(self, cols, rows):
        """Another grid size: items that still fit keep their cell, the rest move to the nearest
        free one."""
        self.cols, self.rows = max(int(cols), 1), max(int(rows), 1)
        taken, late = set(), []
        for i in self.order():
            gx, gy = self.pos[i]
            if gx <= self.cols - 1 and gy <= self.rows - 1 and self.slot(i) not in taken:
                taken.add(self.slot(i))
            else:
                late.append(i)
        for i in late:
            s = self.nearest_free(taken, self.clamp(*self.pos[i]))
            taken.add(s)
            self._set(i, *s)
        return self.take_changed()

    def dump(self):
        return {"cols": self.cols, "rows": self.rows,
                "pos": {k: [round(v[0], 4), round(v[1], 4)] for k, v in self.pos.items()}}


# ------------------------------------------------------------------ the file with all layouts
class Store:
    """positions.json: {"layouts": {key: {"cols", "rows", "pos"}}, "last": key}."""
    KEEP = 12

    def __init__(self, path):
        self.path = path
        self.data = {"version": 1, "layouts": {}, "last": None}
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict) and isinstance(d.get("layouts"), dict):
                self.data.update(d)
            else:
                self._preserve_broken()
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self._preserve_broken()

    def _preserve_broken(self):
        if not os.path.exists(self.path):
            return
        dst = self.path + ".broken"
        if os.path.exists(dst):
            dst = "%s.broken.%d" % (self.path, os.getpid())
        try:
            os.replace(self.path, dst)
        except OSError:
            pass

    def layout(self, key, cols, rows):
        """The layout for this screen + icon size.  First time: start from the one used last
        (same cells where they still fit)."""
        entry = self.data["layouts"].get(key)
        if isinstance(entry, dict):
            lay = Layout(cols, rows, entry.get("pos"))
            fresh = False
        else:
            last = self.data["layouts"].get(self.data.get("last") or "")
            lay = Layout(cols, rows, last.get("pos") if isinstance(last, dict) else None)
            fresh = True
        lay.key = key
        lay.fresh = fresh
        return lay

    def save(self, lay):
        layouts = self.data["layouts"]
        layouts.pop(lay.key, None)
        layouts[lay.key] = lay.dump()                # newest last
        while len(layouts) > self.KEEP:
            layouts.pop(next(iter(layouts)))
        self.data["last"] = lay.key
        payload = json.dumps(self.data, indent=1, ensure_ascii=False) + "\n"
        try:
            from nfua_common.config import atomic_write
            atomic_write(self.path, payload)
        except ImportError:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            tmp = "%s.%d.tmp" % (self.path, os.getpid())
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)


# ------------------------------------------------------------------ sorting
def natural_key(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s.lower())]


def sort_ids(items, by="name", desc=False):
    """items: [(id, label, is_dir, size, mtime, type name)].  Built-in icons first, then folders,
    then files (keeping that grouping in both directions)."""
    def key(it):
        ident, label, _is_dir, size, mtime, tname = it
        if by == "size":
            return (size, natural_key(label))
        if by == "type":
            return (tname.lower(), natural_key(label))
        if by == "date":
            return (mtime, natural_key(label))
        return natural_key(label)
    special = sorted((it for it in items if it[0].startswith("::")),
                     key=lambda it: SPECIAL_ORDER.index(it[0]) if it[0] in SPECIAL_ORDER else 99)
    dirs = sorted((it for it in items if not it[0].startswith("::") and it[2]), key=key, reverse=desc)
    files = sorted((it for it in items if not it[0].startswith("::") and not it[2]), key=key, reverse=desc)
    return [it[0] for it in special + dirs + files]


# ------------------------------------------------------------------ xfdesktop's own file
def parse_xfdesktop(text, width=None, height=None):
    """icons.screen0.yaml of xfdesktop 4.20 -> {path or URI: (col, row)} of the config whose
    monitor has this size (else the first one).  The file is simple enough to read by hand."""
    configs, cur, icons, name = [], None, None, None
    for raw in text.splitlines():
        line = raw.rstrip()
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if s.startswith("- level:"):
            cur = {"w": None, "h": None, "icons": {}}
            configs.append(cur)
            icons = None
            continue
        if cur is None:
            continue
        if s == "icons:":
            icons = cur["icons"]
            name = None
            continue
        if icons is None:
            m = re.match(r"(width|height):\s*(\d+)", s)
            if m:
                cur["w" if m.group(1) == "width" else "h"] = int(m.group(2))
            continue
        if indent <= 2 and not s.startswith(("row:", "col:")) and not s.endswith(":"):
            icons = None
            continue
        m = re.match(r"(row|col):\s*(-?\d+)\s*$", s)
        if m and name is not None:
            icons[name][0 if m.group(1) == "col" else 1] = int(m.group(2))
            continue
        if s.endswith(":"):
            key = s[:-1].strip()
            if len(key) >= 2 and key[0] == key[-1] and key[0] in "\"'":
                q = key[0]
                key = key[1:-1]
                key = key.replace("\\" + q, q).replace("\\\\", "\\") if q == '"' else key.replace("''", "'")
            name = key
            icons[name] = [None, None]
    if not configs:
        return {}
    pick = next((c for c in configs if width and c["w"] == width and c["h"] == height), configs[0])
    return {k: (v[0], v[1]) for k, v in pick["icons"].items() if v[0] is not None and v[1] is not None}


def import_xfdesktop(path, desktop_dir, width=None, height=None, home=None):
    """-> {id: (col, row)} for use as Layout positions (names relative to the Desktop folder)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            raw = parse_xfdesktop(f.read(), width, height)
    except OSError:
        return {}
    out = {}
    desk = os.path.normpath(desktop_dir)
    home = os.path.normpath(home or os.path.expanduser("~"))
    for key, (col, row) in raw.items():
        if key.startswith("trash:"):
            out["::trash"] = (col, row)
        elif key.startswith("/"):
            p = os.path.normpath(key)
            if os.path.dirname(p) == desk:
                out[os.path.basename(p)] = (col, row)
            elif p == home:
                out["::home"] = (col, row)
    return out
