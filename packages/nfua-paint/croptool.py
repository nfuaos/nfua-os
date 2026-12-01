"""The crop tool: a rectangle with 8 handles over the darkened picture.

Mouse: drag a handle or an edge to resize, inside to move, outside to draw a new one;
Shift keeps the proportions, Alt resizes around the centre, Ctrl turns snapping off for
that drag.  Edges snap to the picture borders, the auto-crop bounds and straight content
edges found in the picture (window borders in screenshots ...).  Keyboard: arrows move
1 px (Shift: 10), Alt+arrows move the active edge (the last one dragged; Tab picks
another handle), Enter or a double-click applies, Esc leaves.  Ctrl+Z/Ctrl+Y step through
rectangle changes while cropping.  Applying copies the pixels exactly (no resampling)."""

import threading
import time

from PyQt6.QtCore import QObject, QRect, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter

import cropmath as cm
import fastops
import ui
from toolbase import Tool, pill

SNAP_PX = 8                 # logical px
HANDLE_ORDER = ["nw", "n", "ne", "e", "se", "s", "sw", "w"]
CURSORS = {
    "n": Qt.CursorShape.SizeVerCursor, "s": Qt.CursorShape.SizeVerCursor,
    "e": Qt.CursorShape.SizeHorCursor, "w": Qt.CursorShape.SizeHorCursor,
    "nw": Qt.CursorShape.SizeFDiagCursor, "se": Qt.CursorShape.SizeFDiagCursor,
    "ne": Qt.CursorShape.SizeBDiagCursor, "sw": Qt.CursorShape.SizeBDiagCursor,
    "move": Qt.CursorShape.SizeAllCursor,
}


class EdgeFinder(QObject):
    """Finds snap targets in a background thread (the C helper releases the GIL)."""
    found = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.token = 0
        self.cache = {}              # cache key -> result

    def start(self, img, key):
        self.token += 1
        tok = self.token
        if key in self.cache:
            self.found.emit((tok, self.cache[key]))
            return
        copy = img.copy()            # the picture may change while we read
        threading.Thread(target=self._run, args=(copy, tok, key), daemon=True).start()

    def _run(self, img, tok, key):
        t0 = time.perf_counter()
        try:
            hr, vr = fastops.edge_runs(img, 24)
            ys = fastops.strong_edges(hr, img.width(), 0.06, 32)
            xs = fastops.strong_edges(vr, img.height(), 0.06, 32)
            tb = fastops.trim_bounds(img, fastops.tol_to_channel(4))
        except Exception:
            xs, ys, tb = [], [], None
        res = {"xs": xs, "ys": ys, "trim": tb, "ms": (time.perf_counter() - t0) * 1000}
        self.cache = {key: res}
        self.found.emit((tok, res))


class CropTool(Tool):
    name = "crop"
    label = "Crop"

    def __init__(self, win):
        super().__init__(win)
        self.rect = (0, 0, 1, 1)
        self.hist = []
        self.fut = []
        self.drag = None
        self.hot = None
        self.active = "se"
        self.snapped = (None, None)
        self.aspect_choice = None          # None, "orig", (a, b) or float (custom)
        self.portrait = False              # swapped orientation for preset ratios
        self.snap_on = True
        self.targets_x = []
        self.targets_y = []
        self.trim = None
        self.edge_ms = None
        self._last_key = 0.0
        self.finder = EdgeFinder()
        self.finder.found.connect(self._edges_found)

    # ---------------------------------------------------------------- lifecycle
    def activate(self):
        img = self.doc.image
        W, H = img.width(), img.height()
        r = self.win.selection_rect()
        if r is not None and not r.isEmpty():
            self.rect = cm.clamp((r.left(), r.top(), r.right() + 1, r.bottom() + 1), W, H)
            self.win.drop_selection()
        else:
            self.rect = (0, 0, W, H)
            if self.aspect() is not None:
                self.rect = cm.fit_aspect(self.rect, self.aspect(), W, H)
        self.hist, self.fut = [], []
        self.drag = None
        self.hot = None
        self.snapped = (None, None)
        self._find_edges()
        self._changed()

    def deactivate(self):
        self.drag = None
        self.view.update()

    def busy(self):
        return True

    def image_reshaped(self):
        img = self.doc.image
        W, H = img.width(), img.height()
        if self.rect[2] > W or self.rect[3] > H:
            self.rect = (0, 0, W, H)
        self.hist, self.fut = [], []
        self._find_edges()
        self._changed()

    def _find_edges(self):
        img = self.doc.image
        W, H = img.width(), img.height()
        self.targets_x = [0, W]
        self.targets_y = [0, H]
        self.trim = None
        self.finder.start(img, (id(self.doc), self.doc.index, len(self.doc.undo_stack), W, H))

    def _edges_found(self, payload):
        tok, res = payload
        if tok != self.finder.token:
            return
        img = self.doc.image
        W, H = img.width(), img.height()
        xs = set(res["xs"]) | {0, W}
        ys = set(res["ys"]) | {0, H}
        if res["trim"]:
            x0, y0, x1, y1 = res["trim"]
            xs |= {x0, x1}
            ys |= {y0, y1}
            self.trim = res["trim"]
        self.targets_x = sorted(v for v in xs if 0 <= v <= W)
        self.targets_y = sorted(v for v in ys if 0 <= v <= H)
        self.edge_ms = res["ms"]

    # ---------------------------------------------------------------- state
    def aspect(self):
        a = self.aspect_choice
        if a is None:
            return None
        if a == "orig":
            img = self.doc.image
            r = img.width() / img.height()
        elif isinstance(a, tuple):
            r = a[0] / a[1]
        else:
            r = float(a)
        return 1.0 / r if self.portrait else r

    def set_aspect(self, choice, portrait=None):
        self.aspect_choice = choice
        if portrait is not None:
            self.portrait = portrait
        a = self.aspect()
        if a is not None:
            img = self.doc.image
            self.set_rect(cm.fit_aspect(self.rect, a, img.width(), img.height()))
        self._changed()

    def set_rect(self, r, record=True):
        img = self.doc.image
        r = cm.clamp(r, img.width(), img.height())
        if r == self.rect:
            return
        if record:
            self.hist.append(self.rect)
            del self.hist[:-500]
            self.fut = []
        old = self.rect
        self.rect = r
        self._changed(old)

    def _changed(self, old=None):
        self.win.crop_changed(self.rect)
        self.view.update()

    def set_field(self, field, value):
        img = self.doc.image
        self.set_rect(cm.set_field(self.rect, field, value, img.width(), img.height(), self.aspect()))
        x0, y0, x1, y1 = self.rect
        self.view.scroll_to_img((x0 + x1) / 2, (y0 + y1) / 2)

    def undo(self):
        if not self.hist:
            return False
        self.fut.append(self.rect)
        self.rect = self.hist.pop()
        self._changed()
        return True

    def redo(self):
        if not self.fut:
            return False
        self.hist.append(self.rect)
        self.rect = self.fut.pop()
        self._changed()
        return True

    def auto_crop(self, tol_percent):
        """Rectangle around the content without near-uniform borders; True if found."""
        img = self.doc.image
        tb = fastops.trim_bounds(img, fastops.tol_to_channel(tol_percent))
        if tb is None:
            return False
        self.set_rect(tb)
        return True

    # ---------------------------------------------------------------- apply / cancel
    def apply(self):
        img = self.doc.image
        W, H = img.width(), img.height()
        x0, y0, x1, y1 = self.rect
        self.drag = None
        if (x0, y0, x1, y1) != (0, 0, W, H):
            crop_image(self.doc, self.rect)
        self.win.leave_crop()

    def cancel(self):
        self.drag = None
        self.win.leave_crop()
        return True

    # ---------------------------------------------------------------- hit testing
    def hit(self, dx, dy):
        d = self.dpr()
        R = self.dev_rect(self.rect)
        X0, Y0, X1, Y1 = R.left(), R.top(), R.left() + R.width(), R.top() + R.height()
        small = min(R.width(), R.height())
        hs = min(10 * d, max(3 * d, small / 3.0))        # handle grab radius
        es = min(6 * d, max(2 * d, small / 4.0))         # edge grab half-width
        mx, my = (X0 + X1) / 2.0, (Y0 + Y1) / 2.0
        for name, (hx, hy) in (("nw", (X0, Y0)), ("ne", (X1, Y0)), ("sw", (X0, Y1)), ("se", (X1, Y1)),
                               ("n", (mx, Y0)), ("s", (mx, Y1)), ("w", (X0, my)), ("e", (X1, my))):
            if abs(dx - hx) <= hs and abs(dy - hy) <= hs:
                return name
        if Y0 - es <= dy <= Y1 + es:
            if abs(dx - X0) <= es:
                return "w"
            if abs(dx - X1) <= es:
                return "e"
        if X0 - es <= dx <= X1 + es:
            if abs(dy - Y0) <= es:
                return "n"
            if abs(dy - Y1) <= es:
                return "s"
        if X0 <= dx <= X1 and Y0 <= dy <= Y1:
            img = self.doc.image
            if self.rect == (0, 0, img.width(), img.height()):
                return None              # nothing to move yet: a drag draws the crop
            return "move"
        return None

    def cursor(self, pe):
        if self.drag is not None:
            h = self.drag.get("cur", self.drag["handle"])
            return CURSORS.get(h, Qt.CursorShape.CrossCursor)
        if pe is None:
            return Qt.CursorShape.CrossCursor
        h = self.hit(pe.dx, pe.dy)
        return CURSORS.get(h, Qt.CursorShape.CrossCursor)

    # ---------------------------------------------------------------- mouse
    def _tol(self, pe):
        if not self.snap_on or pe.ctrl():
            return 0.0
        return SNAP_PX * self.dpr() / self.view.zoom

    def press(self, pe):
        if pe.button != Qt.MouseButton.LeftButton:
            return
        h = self.hit(pe.dx, pe.dy)
        img = self.doc.image
        W, H = img.width(), img.height()
        if h is None:
            ax = max(0, min(W, round(pe.x)))
            ay = max(0, min(H, round(pe.y)))
            self.drag = {"handle": "new", "start": self.rect, "ax": ax, "ay": ay, "dx": pe.dx, "dy": pe.dy,
                         "moved": False}
        elif h == "move":
            self.drag = {"handle": "move", "start": self.rect, "px": pe.x, "py": pe.y, "moved": False}
        else:
            x0, y0, x1, y1 = self.rect
            ex = x0 if "w" in h else x1
            ey = y0 if "n" in h else y1
            self.drag = {"handle": h, "start": self.rect, "offx": ex - pe.x, "offy": ey - pe.y, "moved": False}
            self.active = h
        self.view.update()

    def move(self, pe):
        dr = self.drag
        if dr is None:
            return
        img = self.doc.image
        W, H = img.width(), img.height()
        tol = self._tol(pe)
        aspect = self.aspect()
        if aspect is None and pe.shift():
            sx0, sy0, sx1, sy1 = dr["start"]
            aspect = (sx1 - sx0) / (sy1 - sy0) if dr["handle"] != "new" else 1.0
        h = dr["handle"]
        if h == "new":
            if not dr["moved"] and abs(pe.dx - dr["dx"]) < 3 and abs(pe.dy - dr["dy"]) < 3:
                return
            ax, ay = dr["ax"], dr["ay"]
            # the anchor corner stays put; the free resize flips across it as needed
            r, cur, snapped = cm.resize((ax, ay, ax + 1, ay + 1), "se", pe.x, pe.y, W, H, aspect, False,
                                        self.targets_x, self.targets_y, tol)
            dr["cur"] = cur
        elif h == "move":
            r, snapped = cm.move(dr["start"], pe.x - dr["px"], pe.y - dr["py"], W, H,
                                 self.targets_x, self.targets_y, tol)
        else:
            r, cur, snapped = cm.resize(dr["start"], h, pe.x + dr["offx"], pe.y + dr["offy"], W, H, aspect,
                                        pe.alt(), self.targets_x, self.targets_y, tol)
            dr["cur"] = cur
        dr["moved"] = True
        self.snapped = snapped
        if r != self.rect:
            self.rect = r
            self._changed()
        else:
            self.view.update()

    def release(self, pe):
        dr = self.drag
        if dr is None:
            return
        self.drag = None
        self.snapped = (None, None)
        if dr.get("moved") and dr["start"] != self.rect:
            self.hist.append(dr["start"])
            self.fut = []
            if dr["handle"] not in ("move", "new"):
                self.active = dr.get("cur", dr["handle"])
            elif dr["handle"] == "new":
                self.active = dr.get("cur", "se")
        self.view.update()

    def double_click(self, pe):
        if self.hit(pe.dx, pe.dy) == "move":
            self.apply()

    # ---------------------------------------------------------------- keyboard
    def key(self, ev):
        k = ev.key()
        mods = ev.modifiers()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.apply()
            return True
        if k == Qt.Key.Key_Escape:
            if self.drag is not None:
                self.rect = self.drag["start"]
                self.drag = None
                self._changed()
                return True
            self.cancel()
            return True
        if k == Qt.Key.Key_Tab or k == Qt.Key.Key_Backtab:
            i = HANDLE_ORDER.index(self.active) if self.active in HANDLE_ORDER else 4
            step = -1 if (k == Qt.Key.Key_Backtab or mods & Qt.KeyboardModifier.ShiftModifier) else 1
            self.active = HANDLE_ORDER[(i + step) % 8]
            self.view.update()
            return True
        arrows = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
        if k in arrows:
            if mods & Qt.KeyboardModifier.ControlModifier:
                return False
            step = 10 if mods & Qt.KeyboardModifier.ShiftModifier else 1
            ddx, ddy = arrows[k]
            img = self.doc.image
            W, H = img.width(), img.height()
            now = time.monotonic()
            record = now - self._last_key > 0.8
            self._last_key = now
            if mods & Qt.KeyboardModifier.AltModifier:
                if ddx:
                    edge = "w" if "w" in self.active else "e"
                    r = cm.key_resize(self.rect, edge, ddx * step, W, H, self.aspect())
                else:
                    edge = "n" if "n" in self.active else "s"
                    r = cm.key_resize(self.rect, edge, ddy * step, W, H, self.aspect())
            else:
                r, _s = cm.move(self.rect, ddx * step, ddy * step, W, H)
            self.set_rect(r, record=record)
            x0, y0, x1, y1 = self.rect
            self.view.scroll_to_img(x1 if ddx > 0 else x0 if ddx < 0 else (x0 + x1) / 2,
                                    y1 if ddy > 0 else y0 if ddy < 0 else (y0 + y1) / 2)
            return True
        return False

    # ---------------------------------------------------------------- painting
    def paint(self, p):
        v = self.view
        d = v.dpr()
        img = self.doc.image
        IR = self.dev_rect((0, 0, img.width(), img.height()))
        R = self.dev_rect(self.rect)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        shade = QColor(0, 0, 0, 150)
        # darken outside the crop (over the picture only)
        top = QRect(IR.left(), IR.top(), IR.width(), R.top() - IR.top())
        bottom = QRect(IR.left(), R.bottom() + 1, IR.width(), IR.bottom() - R.bottom())
        left = QRect(IR.left(), R.top(), R.left() - IR.left(), R.height())
        right = QRect(R.right() + 1, R.top(), IR.right() - R.right(), R.height())
        for rr in (top, bottom, left, right):
            if rr.width() > 0 and rr.height() > 0:
                p.fillRect(rr, shade)
        dragging = self.drag is not None and self.drag.get("moved")
        # rule of thirds while dragging
        if dragging and R.width() > 6 and R.height() > 6:
            xs, ys = cm.thirds(self.rect)
            light, deep = QColor(255, 255, 255, 150), QColor(0, 0, 0, 90)
            for x in xs:
                X = int(round(v.ox + x * v.zoom))
                p.fillRect(X, R.top(), 1, R.height(), light)
                p.fillRect(X + 1, R.top(), 1, R.height(), deep)
            for y in ys:
                Y = int(round(v.oy + y * v.zoom))
                p.fillRect(R.left(), Y, R.width(), 1, light)
                p.fillRect(R.left(), Y + 1, R.width(), 1, deep)
        # snap guides
        sx, sy = self.snapped
        guide = ui.C_SNAP
        if sx is not None:
            X = v.dev_x(sx)
            p.fillRect(X - (1 if sx > 0 else 0), IR.top(), 1, IR.height(), guide)
        if sy is not None:
            Y = v.dev_y(sy)
            p.fillRect(IR.left(), Y - (1 if sy > 0 else 0), IR.width(), 1, guide)
        # frame: dark outer line, white inner line, exactly on the crop edges
        dark = QColor(0, 0, 0, 170)
        X0, Y0, X1, Y1 = R.left(), R.top(), R.left() + R.width(), R.top() + R.height()
        p.fillRect(X0 - 1, Y0 - 1, X1 - X0 + 2, 1, dark)
        p.fillRect(X0 - 1, Y1, X1 - X0 + 2, 1, dark)
        p.fillRect(X0 - 1, Y0, 1, Y1 - Y0, dark)
        p.fillRect(X1, Y0, 1, Y1 - Y0, dark)
        white = QColor(255, 255, 255)
        p.fillRect(X0, Y0, X1 - X0, 1, white)
        p.fillRect(X0, Y1 - 1, X1 - X0, 1, white)
        p.fillRect(X0, Y0, 1, Y1 - Y0, white)
        p.fillRect(X1 - 1, Y0, 1, Y1 - Y0, white)
        # handles: corner brackets and edge bars, just outside the frame
        t = max(3, int(round(3 * d)))                     # thickness (device px)
        L = int(min(18 * d, max(5 * d, min(X1 - X0, Y1 - Y0) / 3.0)))
        cur = self.drag.get("cur", self.drag["handle"]) if self.drag else None
        hot = cur or self.hot

        def bar(x, y, w, h, name):
            if name == hot:
                col = ui.C_ACCENT_HI
            elif name == self.active and self.drag is None:
                col = QColor("#a8d8ff")          # handle Alt+arrows / Tab work on
            else:
                col = QColor("#ffffff")
            p.fillRect(x - 1, y - 1, w + 2, h + 2, dark)
            p.fillRect(x, y, w, h, col)
        # corners: an L of two arms outside the frame
        for name in ("nw", "ne", "sw", "se"):
            west, north = "w" in name, "n" in name
            ax0 = X0 - t if west else X1 - L
            ay0 = Y0 - t if north else Y1
            bar(ax0, ay0, L + t, t, name)
            vx0 = X0 - t if west else X1
            vy0 = Y0 - t if north else Y1 - L
            bar(vx0, vy0, t, L + t, name)
        mx, my = (X0 + X1) // 2, (Y0 + Y1) // 2
        if X1 - X0 > 3 * L:
            bar(mx - L // 2, Y0 - t, L, t, "n")
            bar(mx - L // 2, Y1, L, t, "s")
        if Y1 - Y0 > 3 * L:
            bar(X0 - t, my - L // 2, t, L, "w")
            bar(X1, my - L // 2, t, L, "e")
        # size label
        x0, y0, x1, y1 = self.rect
        text = f"{x1 - x0} × {y1 - y0} px"
        if self.drag is not None and self.drag["handle"] == "move" and self.drag.get("moved"):
            text = f"X {x0}  Y {y0}   " + text
        else:
            ratio = cm.ratio_label(x1 - x0, y1 - y0)
            if self.aspect_choice is not None or ":" in ratio:
                text += "   " + ratio
        pill(p, v, QRect(X0, Y0, X1 - X0, Y1 - Y0), text)

    def hover(self, pe):
        h = self.hit(pe.dx, pe.dy)
        h = h if h not in (None, "move") else None
        if h != self.hot:
            self.hot = h
            self.view.update()

    def leave(self):
        if self.hot is not None:
            self.hot = None
            self.view.update()


def crop_image(doc, rect):
    """Crop the document to picture edges (x0, y0, x1, y1): an exact pixel copy."""
    x0, y0, x1, y1 = rect
    qr = QRect(x0, y0, x1 - x0, y1 - y0)
    return doc.apply("Crop", lambda im, r=qr: im.copy(r),
                     info={"redo_shift": (x0, y0), "undo_shift": (-x0, -y0)})


def autocrop_image(doc, tol_percent):
    """Trim near-uniform borders right away (Image > Auto-crop).  Returns the bounds or
    None when there was nothing to trim."""
    img = doc.image
    tb = fastops.trim_bounds(img, fastops.tol_to_channel(tol_percent))
    if tb is None or tb == (0, 0, img.width(), img.height()):
        return None
    crop_image(doc, tb)
    return tb

