#!/usr/bin/env python3
"""The NFUA Search flyout (Win+S).  One widget paints everything (no child widgets), so
it is on screen in a few milliseconds; the process stays loaded and hidden between uses.

Keys:  type = search   Up/Down = move   Enter = open   Ctrl+Enter = open file location
       Ctrl+Shift+Enter = run as administrator   Right = the actions of the preview pane
       Tab / Shift+Tab = next / previous category   Ctrl+C = copy path (nothing selected in the box)
       Esc = close
Mouse: click = open, click the > at a row's right end (or right-click) = preview without opening.
Compact layout (flyout.layout, placement.layout_mode): the list alone; Right / > bring the preview
pane out, Left / Esc / its < (or the same > again) hide it; Esc on the bare list closes.

Results come from searchd over its socket; without searchd the flyout still finds apps and
settings by itself and says so.  Start it through run.py (or the C client `nfua-search`).
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

from PyQt6.QtCore import (QObject, QPoint, QPointF, QRect, QRectF, QRunnable, QSize, Qt, QThreadPool, QTimer,
                          pyqtSignal)
from PyQt6.QtGui import (QColor, QCursor, QGuiApplication, QIcon, QImage, QImageReader, QPainter, QPen,
                         QPixmap)
from PyQt6.QtNetwork import QLocalSocket
from PyQt6.QtWidgets import QApplication, QMenu, QWidget

import config as C
import crisp
import launch
import placement
import libpath  # noqa: F401  (the shared library's folder, before its first import)
from nfua_common import fmt, instance

# ------------------------------------------------------------------------------------ look
# Every colour of the flyout, one value per mode.  The flyout follows the shell-wide "shell" mode
# (the library's shell theme.json, contract notes/theme-mode.md); dark is the look it
# always had.  restyle() sets the C_* names below; everything reads them at paint time.
LOOKS = {
    "dark": {
        "bg": "#1f1f1f", "pane": "#2b2b2b", "edge": "#3c3c3c", "line": "#3f3f3f", "text": "#ffffff",
        "dim": "#a8a8a8", "faint": "#7d7d7d", "hover": "#333333", "sel": "#454545", "pane_hover": "#3a3a3a",
        "pane_sel": "#4a4a4a", "tile": "#2d2d2d", "tile_hover": "#3b3b3b", "accent": "#0078d7",
        "accent_text": "#ffffff", "box": "#ffffff", "box_text": "#000000", "box_hint": "#6e6e6e",
        "box_glyph": "#1f1f1f", "scroll": "#8a8a8a",
        "menu": "#2b2b2b", "menu_text": "#ffffff", "menu_border": "#a0a0a0", "menu_sel": "#414141",
        "menu_disabled": "#7a7a7a", "menu_sep": "#808080",
    },
    # Light search look: light grey list, near-white preview pane, black text
    "light": {
        "bg": "#f2f2f2", "pane": "#fbfbfb", "edge": "#a0a0a0", "line": "#dcdcdc", "text": "#000000",
        "dim": "#4c4c4c", "faint": "#5c5c5c", "hover": "#e5e5e5", "sel": "#d9d9d9", "pane_hover": "#ececec",
        "pane_sel": "#dedede", "tile": "#e6e6e6", "tile_hover": "#dcdcdc", "accent": "#0067c0",
        "accent_text": "#ffffff", "box": "#ffffff", "box_text": "#000000", "box_hint": "#6e6e6e",
        "box_glyph": "#000000", "scroll": "#a6a6a6",
        "menu": "#f2f2f2", "menu_text": "#000000", "menu_border": "#8c8c8c", "menu_sel": "#91c9f7",
        "menu_disabled": "#6d6d6d", "menu_sep": "#d7d7d7",
    },
}
# set by apply_look (QColor per role)
C_BG = C_PANE = C_EDGE = C_LINE = C_TEXT = C_DIM = C_FAINT = C_HOVER = C_SEL = C_PANE_HOVER = None
C_PANE_SEL = C_TILE = C_TILE_HOVER = C_ACCENT = C_ACCENT_TEXT = C_BOX = C_BOX_TEXT = C_BOX_HINT = None
C_BOX_GLYPH = C_SCROLL = C_MENU = C_MENU_TEXT = C_MENU_BORDER = C_MENU_SEL = C_MENU_DISABLED = None
C_MENU_SEP = None
MODE = "dark"
COLOURS = dict(LOOKS["dark"])
MENU_STYLE = ""


def look(mode):
    return dict(LOOKS["light" if mode == "light" else "dark"])


def apply_look(colours, mode):
    """Set the C_* names and the menu style sheet from one table (called by Flyout.restyle)."""
    global MODE, COLOURS, MENU_STYLE
    MODE, COLOURS = mode, dict(colours)
    g = globals()
    for role, value in colours.items():
        g["C_" + role.upper()] = QColor(value)
    MENU_STYLE = """
QMenu { background:%(menu)s; color:%(menu_text)s; border:1px solid %(menu_border)s; padding:2px 0; font-family:%(font)s; font-size:9pt; }
QMenu::item { padding:5px 34px 5px 14px; background:transparent; }
QMenu::item:selected { background:%(menu_sel)s; }
QMenu::item:disabled { color:%(menu_disabled)s; }
QMenu::separator { height:1px; background:%(menu_sep)s; margin:3px 0; }
""" % dict(colours, font=crisp.qss_family())


apply_look(LOOKS["dark"], "dark")

G_SEARCH, G_MORE, G_CHEVRON, G_OPEN, G_ADMIN, G_FOLDER_OPEN = 0xE721, 0xE712, 0xE76C, 0xE8A7, 0xE7EF, 0xE838
G_COPY, G_PIN, G_UNPIN, G_GLOBE, G_HISTORY, G_CALC = 0xE8C8, 0xE718, 0xE77A, 0xE774, 0xE81C, 0xE8EF
G_DOC, G_FOLDER, G_PLAY, G_APP = 0xE8A5, 0xE8B7, 0xE768, 0xECAA

TABS = [("all", "All"), ("apps", "Apps"), ("documents", "Documents"), ("folders", "Folders"), ("pictures", "Pictures"),
        ("videos", "Videos"), ("music", "Music"), ("settings", "Settings"), ("web", "Web")]

TAB_H = 46
BOX_H = 44
ROW_H = 36
BEST_H = 62
HEAD_H = 32
TILE_H = 92
TILE_W = 86
CHEV_W = 38
ACT_H = 34
G_CHEVRON_LEFT, G_CHEVRON_DOWN = 0xE76B, 0xE70D
# Row metrics per layout (flyout.layout, placement.layout_mode).  FULL = the numbers above, unchanged
# since before the layouts (pixel-identical: tests/layout_inner.py compares with a picture of the
# build before them); COMPACT = tighter rows so 8-10 results fit in a short Compact flyout.
FULL_METRICS = {"TAB_H": TAB_H, "BOX_H": BOX_H, "ROW_H": ROW_H, "BEST_H": BEST_H, "HEAD_H": HEAD_H,
                "TILE_H": TILE_H, "ACT_H": ACT_H, "TAB_PAD": 22}
COMPACT_METRICS = {"TAB_H": 38, "BOX_H": 38, "ROW_H": 30, "BEST_H": 50, "HEAD_H": 26, "TILE_H": 84, "ACT_H": 30,
                   "TAB_PAD": 16}

def menu_text(text):
    """TEXT for a QMenu / QAction / button title: & doubled, so data never turns into a mnemonic."""
    return str(text).replace("&", "&&")


def draw_glyph(p, code, cx, cy, size, color):
    """The symbol that replaces icon-font glyph CODE (nfua_common 0.2.13: the user's System UI Line set
    as shared slots, a Fluent stand-in for a gap), SIZE logical px centred on (cx, cy), tinted COLOR."""
    from nfua_common import assets
    from nfua_common.qt import assets as qassets
    slot = assets.slot_for_code(code)
    return bool(slot) and qassets.draw_slot(p, slot, cx, cy, size, QColor(color).name())


# ------------------------------------------------------------------------------------ Explorer's helpers
_core = None
_widgets = None


def explorer_core():
    """Explorer's `core` (file-type icons and names, size / date formats); False when unusable."""
    global _core
    if _core is None:
        try:
            import others
            d = others.folder("explorer") or os.path.join(os.path.dirname(HERE), "nfua-explorer")
            if d not in sys.path:
                sys.path.append(d)
            import core
            _core = core
        except Exception:
            _core = False
    return _core


def explorer_thumb(path):
    """Explorer's thumbnail maker and its cache (its own cache folder).  Worker threads only."""
    global _widgets
    if _widgets is None:
        try:
            explorer_core()
            import widgets
            _widgets = widgets
        except Exception:
            _widgets = False
    if _widgets:
        try:
            return _widgets._load_thumb(path)
        except Exception:
            return None
    r = QImageReader(path)
    r.setAutoTransform(True)
    sz = r.size()
    if sz.isValid() and (sz.width() > 320 or sz.height() > 320):
        r.setScaledSize(sz.scaled(320, 320, Qt.AspectRatioMode.KeepAspectRatio))
    img = r.read()
    return None if img.isNull() else img


def type_name(item):
    if item.get("install"):
        return "App Installer"
    t = item.get("type")
    if t == "app":
        return "App"
    if t == "setting":
        return "System settings"
    if t == "web":
        return "See web results"
    if t == "url":
        return "Web address"
    if t == "calc":
        return "Calculator"
    core = explorer_core()
    if core:
        return core.type_name(item["name"], t == "folder")
    return "File folder" if t == "folder" else "File"


def fmt_size(n):
    core = explorer_core()
    if core:
        return core.fmt_size(n)
    return "%d bytes" % n


def _calc_names(r):
    """A calculator answer is shown in the Region's number format (nfua_common.fmt); its "value"
    (what Enter copies) stays the plain number (or number + unit for conversions)."""
    for it in [r.get("best") or {}] + [i for g in r.get("groups") or [] for i in g.get("items") or []] + \
            list(r.get("items") or []):
        if it.get("type") == "calc":
            raw = it.get("num_value") if it.get("num_value") not in (None, "") else it.get("value")
            unit = it.get("unit") or ""
            if raw not in (None, "") and not (isinstance(raw, str) and raw.startswith(("0x", "0b", "0o", "-0x", "-0b", "-0o"))):
                try:
                    it["name"] = "= " + fmt.num(float(raw), max_decimals=10) + (" " + unit if unit else "")
                except (TypeError, ValueError, OverflowError):
                    pass


def fmt_date(ts):
    """Date and time as the Region setting says (nfua_common.fmt; with today's setting the same
    text as before: 15.11.2026 06:01)."""
    try:
        return fmt.datetime(ts)
    except (ValueError, OverflowError, OSError, TypeError):
        return ""


def short_path(path):
    home = os.path.expanduser("~")
    if path == home or path.startswith(home + "/"):
        return "~" + path[len(home):]
    return path


# ------------------------------------------------------------------------------------ icons

class _ThumbTask(QRunnable):
    def __init__(self, bridge, path):
        super().__init__()
        self.bridge, self.path = bridge, path

    def run(self):
        try:
            img = explorer_thumb(self.path)
        except Exception:
            img = None
        try:
            self.bridge.done.emit(self.path, img)
        except RuntimeError:
            pass


class _Bridge(QObject):
    done = pyqtSignal(str, object)


class Icons(QObject):
    """Pixmaps for results.  Anything not cached yet is loaded a little at a time after the
    results were painted, so a keystroke never waits for an icon."""
    changed = pyqtSignal()

    def __init__(self, limits=None):
        super().__init__()
        lim = dict(C.FULL_LIMITS, **(limits or {}))     # config.LIMITS: today's values unless capped
        self.max_thumbs = int(lim["thumbs"])
        self.max_icons = int(lim["icons"])               # 0 = no limit
        self.cache = {}
        self.queue = []
        self.thumbs = {}
        self.pending_thumbs = set()
        self.timer = QTimer(self, interval=0, singleShot=True, timeout=self._work)
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(int(lim["thumb_threads"]))
        self.bridge = _Bridge()
        self.bridge.done.connect(self._thumb_done)

    def key_of(self, item):
        t = item.get("type")
        if t in ("app", "setting"):
            return ("app", item.get("icon") or "")
        if t in ("file", "folder"):
            core = explorer_core()
            if core:
                return ("file", core.icon_name_for(item.get("path", ""), t == "folder"))
            return ("glyph", G_FOLDER if t == "folder" else G_DOC)
        if t in ("web", "url"):
            return ("glyph", G_SEARCH if t == "web" else G_GLOBE)
        if t == "calc":
            return ("glyph", G_CALC)
        return ("glyph", G_DOC)

    def get(self, item, size, dpr):
        """Pixmap for an item at `size` logical px, or None while it is still being loaded."""
        key = self.key_of(item) + (size, dpr)
        pm = self.cache.get(key)
        if pm is None and key not in self.cache:
            if self.max_icons and len(self.cache) >= self.max_icons:
                self.cache = {k: v for k, v in self.cache.items() if v is None}   # loads still queued stay
            if key[0] == "glyph":
                pm = self._glyph(key[1], size, dpr)
                self.cache[key] = pm
            else:
                self.cache[key] = None
                self.queue.append(key)
                if not self.timer.isActive():
                    self.timer.start()
        return pm

    def _glyph(self, code, size, dpr):
        px = int(round(size * dpr))
        pm = QPixmap(px, px)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        draw_glyph(p, code, px / 2, px / 2, px * 0.82, C_TEXT)
        p.end()
        pm.setDevicePixelRatio(dpr)
        return pm

    def _work(self):
        t0 = time.perf_counter()
        did = False
        while self.queue and time.perf_counter() - t0 < 0.006:
            key = self.queue.pop()
            self.cache[key] = self._load(key)
            did = True
        if self.queue:
            self.timer.start()
        if did:
            self.changed.emit()

    def _load(self, key):
        kind, name, size, dpr = key
        px = int(round(size * dpr))
        pm = QPixmap()
        if kind == "file":
            core = explorer_core()
            if core:
                pm = core.icon(name).pixmap(QSize(px, px))
        else:
            f = launch.app_icon_file(name, px)
            if f:
                pm = self._from_file(f, px)
            if pm.isNull() and name and not os.path.isabs(name):
                ic = QIcon.fromTheme(name)
                if not ic.isNull():
                    pm = ic.pixmap(QSize(px, px))
            if pm.isNull() and name:
                f = launch.pixmaps_file(os.path.basename(name))
                if f:
                    pm = self._from_file(f, px)
            if pm.isNull():
                ic = QIcon.fromTheme("application-x-executable")
                pm = ic.pixmap(QSize(px, px)) if not ic.isNull() else self._glyph(G_APP, size, dpr)
        if pm.isNull():
            return self._glyph(G_DOC, size, dpr)
        if pm.width() != px or pm.height() != px:
            pm = pm.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        pm.setDevicePixelRatio(dpr)
        return pm

    @staticmethod
    def _from_file(f, px):
        if f.lower().endswith((".svg", ".svgz")):
            return QIcon(f).pixmap(QSize(px, px))
        r = QImageReader(f)
        sz = r.size()
        img = r.read()
        if img.isNull():
            return QPixmap()
        if img.width() != px or img.height() != px:
            img = img.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        return QPixmap.fromImage(img)

    # ---- previews of pictures / videos (Explorer's thumbnails)
    def thumb(self, path):
        """QImage, False (no preview) or None (being made)."""
        t = self.thumbs.get(path)
        if t is None and path not in self.pending_thumbs:
            self.pending_thumbs.add(path)
            self.pool.start(_ThumbTask(self.bridge, path))
        return t

    def _thumb_done(self, path, img):
        self.pending_thumbs.discard(path)
        if len(self.thumbs) > self.max_thumbs:
            self.thumbs.clear()
        self.thumbs[path] = img if isinstance(img, QImage) and not img.isNull() else False
        self.changed.emit()


# ------------------------------------------------------------------------------------ searchd link

class Link(QObject):
    """The socket to searchd (asynchronous).  When searchd is away a small in-process engine answers
    (apps, settings, web) so the flyout never shows nothing."""
    got = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self.sock = QLocalSocket(self)
        self.sock.readyRead.connect(self._read)
        self.buf = b""
        self.next_id = 0
        self.down_until = 0.0
        self.local = None
        self.online = False

    def connected(self):
        if self.sock.state() == QLocalSocket.LocalSocketState.ConnectedState:
            return True
        if time.monotonic() < self.down_until:
            return False
        self.sock.abort()
        self.buf = b""
        self.sock.connectToServer(C.SOCKET)
        if self.sock.waitForConnected(120):
            self.online = True
            return True
        self.down_until = time.monotonic() + 2.0
        self.online = False
        return False

    def send(self, op, **kw):
        """Returns the request id; the answer arrives through `got` (with the same id)."""
        self.next_id += 1
        rid = self.next_id
        kw["op"], kw["id"] = op, rid
        if self.connected():
            self.sock.write(json.dumps(kw, ensure_ascii=False).encode("utf-8") + b"\n")
            self.sock.flush()
        else:
            QTimer.singleShot(0, lambda: self._local(kw))
        return rid

    def _read(self):
        self.buf += bytes(self.sock.readAll())
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict):
                self.got.emit(obj)

    def _local(self, req):
        op = req.get("op")
        out = {"id": req.get("id"), "ok": True, "offline": True}
        try:
            if self.local is None:
                import catalog
                import query
                cfg = C.Config()
                self.local = query.Engine(cfg, catalog.Catalog(HERE), query.Usage(C.USAGE_DB), C.INDEX_DB + ".none",
                                          C.CONTENT_DB + ".none")
            if op == "search":
                out.update(self.local.search(req.get("q", ""), req.get("cat") or "all", req.get("limit")))
                out["state"] = "offline"
            elif op == "home":
                out.update(self.local.home())
            elif op == "status":
                out.update({"indexer": {"state": "offline"}, "stats": {}})
            elif op == "snippet":
                out["lines"] = []
        except Exception as e:
            out = {"id": req.get("id"), "ok": False, "error": str(e), "offline": True}
        self.got.emit(out)


# ------------------------------------------------------------------------------------ the window

class Row:
    __slots__ = ("kind", "item", "title", "cat", "y", "h", "items")

    def __init__(self, kind, y, h, item=None, title="", cat="", items=None):
        self.kind, self.y, self.h, self.item, self.title, self.cat, self.items = kind, y, h, item, title, cat, items


# The window types: the normal flyout is a popup (it grabs keyboard and mouse); box mode (protocol P1,
# `BOX x y w h` from the taskbar's own search box) is a panel that never takes the keyboard focus, so
# the taskbar's entry keeps it while the user types there.
NORMAL_FLAGS = Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
BOX_FLAGS = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint |
             Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.X11BypassWindowManagerHint |
             Qt.WindowType.WindowDoesNotAcceptFocus)
# BOXKEY names (P1) -> (Qt key, modifiers); Shift+Tab / Ctrl+Return ... are taken too
BOX_KEYS = {"up": Qt.Key.Key_Up, "down": Qt.Key.Key_Down, "return": Qt.Key.Key_Return, "enter": Qt.Key.Key_Return,
            "escape": Qt.Key.Key_Escape, "esc": Qt.Key.Key_Escape, "tab": Qt.Key.Key_Tab, "right": Qt.Key.Key_Right,
            "left": Qt.Key.Key_Left, "pageup": Qt.Key.Key_PageUp, "pagedown": Qt.Key.Key_PageDown}
BOX_MODS = {"shift": Qt.KeyboardModifier.ShiftModifier, "ctrl": Qt.KeyboardModifier.ControlModifier,
            "control": Qt.KeyboardModifier.ControlModifier}


def box_rect_arg(arg):
    """`x y w h` (root px, numbers) -> (x, y, w, h) ints, or None."""
    try:
        v = [int(round(float(n))) for n in arg.split()]
    except ValueError:
        return None
    return tuple(v) if len(v) == 4 and v[2] > 0 and v[3] > 0 else None


def box_edge(rect, mon):
    """The screen edge a box RECT (root px) sits at on monitor MON (x, y, w, h, root px): the nearest
    one.  Used when the taskbar's geometry file says nothing about that rectangle."""
    x, y, w, h = rect
    mx, my, mw, mh = mon
    cx, cy = x + w / 2.0, y + h / 2.0
    d = {"bottom": my + mh - cy, "top": cy - my, "left": cx - mx, "right": mx + mw - cx}
    return min(("bottom", "top", "left", "right"), key=lambda e: d[e])


class Flyout(QWidget):
    painted = pyqtSignal()

    def __init__(self):
        super().__init__(None, NORMAL_FLAGS)
        self.box = None                # box mode (P1): {"rect": root px, "edge": ..., "monitor": ...}, else None
        self.box_conn = None           # the taskbar's open BOX connection (BoxConn): "CLOSED" goes there
        self._flag_mode = "normal"
        self.setWindowTitle("Search")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.cfg = C.Config()
        f = self.cfg["flyout"]
        self.FW, self.FH = int(f["width"]), int(f["height"])     # the Full size (config, read at start)
        self.mode = "full"             # "full" / "compact" (placement.layout_mode, worked out at each opening)
        self.expanded = False          # Compact: the preview pane is shown (> / Right Arrow; Left / Esc hides it)
        self.work = None               # the logical work area the layout was chosen for
        self._scr = None               # the screen and taskbar geometry of the last opening
        self._bar = None
        self._set_metrics(FULL_METRICS)
        self.W, self.H = self.FW, self.FH
        self.LW = int(self.W * 0.47)
        self.resize(self.W, self.H)
        self.f_tab = crisp.font(14)
        self.f_tab_b = crisp.font(14, True)
        self.f_head = crisp.font(12, True)
        self.f_best = crisp.font(15)
        self.f_sub = crisp.font(12)
        self.f_row = crisp.font(13)
        self.f_title = crisp.font(19)
        self.f_type = crisp.font(13)
        self.f_box = crisp.font(15)
        self.f_tile = crisp.font(12)
        self.f_big = crisp.font(34)
        self.icons = Icons(self.cfg.limits)
        self.icons.changed.connect(self.update)
        self.link = Link()
        self.link.got.connect(self.on_reply)
        # input box
        self.text = ""
        self.cur = 0
        self.anchor = None
        self.blink = True
        self.blink_timer = QTimer(self, interval=530, timeout=self._blink)
        # results
        self.cat = 0
        self.res = None
        self.home = None
        self.status = {}
        self.rows = []
        self.sel = -1                  # index into self.rows (a selectable row)
        self.tile = 0
        self.scroll = 0
        self.content_h = 0
        self.actions = []
        self.pane_focus = False
        self.act_sel = 0
        self.snippets = {}
        self.search_id = 0
        self.home_id = 0
        self.snip_id = {}
        self.hover = None
        self.hits = []
        self.manual_sel = False
        self.hidden_at = 0.0
        self.note = ""
        self.pin_fail = (None, 0.0)    # (result key, until): the menu refused "Pin to Start"
        self.admin_note = ""           # why the last Run as administrator started nothing ("" = it started)
        self.box_top = False           # the search box at the top (a top taskbar), else at the bottom
        # timing (tests / the latency bench)
        self.t_key = None              # when the key that started the running search was pressed
        self.t_done = None             # ... handed over once its results arrived (painted next)
        self.lat_ms = []
        self.t_show = None
        self.show_ms = None
        self._grab_tries = 0
        self._grab_timer = QTimer(self, interval=15, timeout=self._retry_grab)
        self._menu_open = False
        self._layout()

    # ============================================================== data
    def query(self):
        text = self.text.strip()
        cat = TABS[self.cat][0]
        if not text:
            self.res = None
            self.search_id = 0
            self.home_id = self.link.send("home")
            self._layout()
            self.update()
            return
        self.search_id = self.link.send("search", q=text, cat=cat)

    def on_reply(self, r):
        rid = r.get("id")
        if rid == self.search_id and "superseded" not in r and r.get("ok", True) and "q" in r:
            keep = self._sel_key() if self.manual_sel else None
            self.t_done, self.t_key = self.t_key, None
            self.res = r
            _calc_names(r)
            self.note = "Search service is not running: apps, settings and the web only" if r.get("offline") else ""
            self._layout(keep)
            self.update()
        elif rid == self.home_id and r.get("ok", True) and "apps" in r:
            self.home = r
            if not self.text.strip():
                self._layout()
                self.update()
        elif "lines" in r and rid in self.snip_id:
            self.snippets[self.snip_id.pop(rid)] = r["lines"]
            self.update()
        elif "indexer" in r:
            self.status = r
            self.update()

    def _sel_key(self):
        it = self.selected()
        return it.get("key") if it else None

    # ============================================================== layout
    def _layout(self, keep_key=None):
        rows, y = [], 6
        text = self.text.strip()
        if not text:
            h = self.home or {}
            apps = h.get("apps") or []
            if apps:
                rows.append(Row("header", y, self.HEAD_H, title="Top apps"))
                y += self.HEAD_H
                rows.append(Row("tiles", y, self.TILE_H, items=apps[:max(1, (self.LW - 24) // (TILE_W + 6))]))
                y += self.TILE_H + 8
            rec = h.get("recent") or []
            if rec:
                rows.append(Row("header", y, self.HEAD_H, title="Recent"))
                y += self.HEAD_H
                for it in rec:
                    rows.append(Row("item", y, self.ROW_H, item=it))
                    y += self.ROW_H
            srch = (h.get("searches") or []) if self.mode == "compact" else []
            if srch:                                     # Compact: the pane's "Recent searches" go in the list
                rows.append(Row("header", y, self.HEAD_H, title="Recent searches"))
                y += self.HEAD_H
                for q in srch:
                    rows.append(Row("search", y, self.ROW_H, title=q))
                    y += self.ROW_H
            if not apps and not rec and not srch:
                rows.append(Row("note", y, self.HEAD_H, title="Start typing to search apps, files, settings and the web"))
                y += self.HEAD_H
        elif self.res is not None:
            res = self.res
            if TABS[self.cat][0] == "all" and not res.get("items"):
                best = res.get("best")
                if best:
                    rows.append(Row("header", y, self.HEAD_H, title="Best match"))
                    y += self.HEAD_H
                    rows.append(Row("best", y, self.BEST_H, item=best))
                    y += self.BEST_H + 4
                for g in res.get("groups") or []:
                    title = g["title"] + (" (%d+)" % (len(g["items"]) + g["more"]) if g.get("more") else "")
                    rows.append(Row("header", y, self.HEAD_H, title=title, cat=g["cat"]))
                    y += self.HEAD_H
                    for it in g["items"]:
                        rows.append(Row("item", y, self.ROW_H, item=it))
                        y += self.ROW_H
            else:
                items = res.get("items") or []
                if items:
                    rows.append(Row("header", y, self.HEAD_H, title="Best match"))
                    y += self.HEAD_H
                    rows.append(Row("best", y, self.BEST_H, item=items[0]))
                    y += self.BEST_H + 4
                    if len(items) > 1:
                        rows.append(Row("header", y, self.HEAD_H, title=TABS[self.cat][1]))
                        y += self.HEAD_H
                    for it in items[1:]:
                        rows.append(Row("item", y, self.ROW_H, item=it))
                        y += self.ROW_H
            if not any(r.kind in ("best", "item") for r in rows):
                rows.append(Row("note", y, self.HEAD_H, title="No results for “%s”" % text[:40]))
                y += self.HEAD_H
            state = res.get("state")
            if state in ("indexing", "paused", "reading contents") and not self.note:
                left = res.get("pending_content") or 0
                # a few files saved a moment ago are not worth a note; a rebuild or a new drive is
                msg = {"indexing": "Still indexing: results may be incomplete",
                       "paused": "Indexing is paused: results may be incomplete",
                       "reading contents": "Still reading file contents (%d left): results may be incomplete" % left
                       if left >= 20 else ""}[state]
                if msg:
                    rows.append(Row("note", y + 4, self.HEAD_H, title=msg))
                    y += self.HEAD_H + 4
        if self.note:
            rows.append(Row("note", y + 4, self.HEAD_H, title=self.note))
            y += self.HEAD_H + 4
        self.rows = rows
        self.content_h = y + 6
        sel = -1
        if keep_key:
            for i, r in enumerate(rows):
                if r.kind in ("best", "item") and r.item.get("key") == keep_key:
                    sel = i
                    break
        if sel < 0:
            self.manual_sel = False
            for i, r in enumerate(rows):
                if r.kind in ("best", "item") or (r.kind == "tiles" and not text):
                    sel = i
                    break
            if not text:
                sel = -1 if not any(r.kind == "tiles" for r in rows) else sel
        self.sel = sel
        self.tile = 0
        self.pane_focus = False
        self.scroll = 0
        self._ensure_visible()
        self._build_actions()

    def selected(self):
        if 0 <= self.sel < len(self.rows):
            r = self.rows[self.sel]
            if r.kind == "tiles":
                return r.items[min(self.tile, len(r.items) - 1)] if r.items else None
            if r.kind == "search":                     # Compact: a recent search in the list
                return {"type": "search", "name": r.title, "key": "search:" + r.title}
            return r.item
        return None

    def _build_actions(self):
        it = self.selected()
        acts = []
        if it is not None:
            t = it.get("type")
            if t == "app":
                if it.get("install"):
                    acts.append(("open", "Install", G_OPEN))
                else:
                    acts.append(("open", "Open", G_OPEN))
                    acts.append(("admin", "Run as administrator", G_ADMIN))
                    if launch.item_location(it):
                        acts.append(("location", "Open file location", G_FOLDER_OPEN))
                pinned = launch.start_pinned(it)
                if pinned is not None:
                    label = "Unpin from Start" if pinned else "Pin to Start"
                    if self.pin_fail[0] == it.get("key") and time.monotonic() < self.pin_fail[1]:
                        label = "Could not pin to Start"   # shown for 3 s where the click was (the menu
                        # pins with or without a running menu since its ce8fc40: a failure is a file it cannot use)
                    acts.append(("startunpin", label, G_UNPIN) if pinned else ("startpin", label, G_PIN))
                pinned = launch.taskbar_pinned(it)
                if pinned is not None:
                    acts.append(("unpin", "Unpin from taskbar", G_UNPIN) if pinned else ("pin", "Pin to taskbar", G_PIN))
                for i, a in enumerate(it.get("actions") or []):
                    acts.append(("jump:%d" % i, a["name"], G_PLAY))
            elif t == "setting":
                acts.append(("open", "Open", G_OPEN))
            elif t in ("file", "folder"):
                acts.append(("open", "Open", G_OPEN))
                acts.append(("location", "Open file location", G_FOLDER_OPEN))
                acts.append(("copy", "Copy path", G_COPY))
            elif t == "web":
                acts.append(("open", "Open results in browser", G_GLOBE))
            elif t == "url":
                acts.append(("open", "Open in browser", G_GLOBE))
            elif t == "calc":
                acts.append(("copy", "Copy result", G_COPY))
                if it.get("argv"):
                    acts.append(("calc", "Open in Calculator", G_CALC))
            if t in ("file",) and it.get("content") and self.text.strip() and it["path"] not in self.snippets:
                self.snippets[it["path"]] = None
                self.snip_id[self.link.send("snippet", path=it["path"], q=self.text.strip())] = it["path"]
        self.actions = acts
        self.act_sel = min(self.act_sel, max(0, len(acts) - 1))

    # ============================================================== geometry helpers
    # A top taskbar puts the search box at the top, next to the bar; the tabs and the
    # results follow below it. Every other edge (and no taskbar file): tabs on top, box at the bottom.
    def _set_metrics(self, m):
        for k, v in m.items():
            setattr(self, k, v)

    def pane_shown(self):
        """The preview pane is on screen: always in Full, in Compact only while expanded."""
        return self.mode == "full" or self.expanded

    def _choose_layout(self, scr, bar):
        """Full or Compact for SCR's logical work area (its available area minus the taskbar of BAR):
        sets the row metrics and W / H / LW and resizes the window.  True when the layout changed
        (the rows need laying out again).  Full is exactly the size and rows of before the layouts."""
        if self.cfg.changed_on_disk():               # nfua-search --set flyout.layout: no restart needed
            self.cfg.load()
        if scr is not None:
            a = scr.availableGeometry()
            self.work = placement.work_area((a.x(), a.y(), a.width(), a.height()), bar)
        else:
            self.work = (0, 0, 1920, 1080)
        old = (self.mode, self.W, self.H, self.LW)
        self.mode = placement.layout_mode(self.cfg["flyout"].get("layout", "auto"), self.work)
        if self.mode == "full":
            self.expanded = False
            self._set_metrics(FULL_METRICS)
            self.W, self.H = self.FW, self.FH
            self.LW = int(self.W * 0.47)
        else:
            self._set_metrics(COMPACT_METRICS)
            self.W, self.H, self.LW = placement.compact_size(self.work, (self.FW, self.FH), self.expanded)
        if (self.width(), self.height()) != (self.W, self.H):
            self.resize(self.W, self.H)
        return old[0] != self.mode

    def _place(self, relayout=True):
        """Size the flyout for its screen (Full / Compact, expanded or not) and put it at the taskbar."""
        scr, bar = self._scr, self._bar
        changed = self._choose_layout(scr, bar)
        if self.box is not None:                         # box mode (P1): no own box, at the taskbar's box
            self.H = max(1, self.H - self.BOX_H)
            self.BOX_H = 0
            if (self.width(), self.height()) != (self.W, self.H):
                self.resize(self.W, self.H)
            b = self.box
            g = {"edge": b["edge"], "rect": list(b["rect"]), "monitor": list(b["monitor"]) if b["monitor"] else None}
            pos = placement.place(g, self.W, self.H, scr.devicePixelRatio() if scr else 1.0)
            if pos is not None:
                self.move(*pos)
            self.bar_edge = b["edge"]
            if changed and relayout:
                self._layout(self._sel_key() if self.manual_sel else None)
            return
        geo = scr.availableGeometry() if scr else QRect(0, 0, 1920, 1080)
        pos = placement.place(bar, self.W, self.H, scr.devicePixelRatio() if scr else 1.0)
        if pos is not None:
            self.move(*pos)
        else:                                            # no taskbar file: exactly the old place
            self.move(geo.left(), geo.bottom() + 1 - self.H)
        self.bar_edge = bar.get("edge") if pos is not None else None
        if changed and relayout:
            self._layout(self._sel_key() if self.manual_sel else None)

    def set_expanded(self, on, focus=False):
        """Compact: show (ON) or hide the preview pane; the window grows to the right of the list
        (left of it next to a right-edge taskbar) and shrinks back.  FOCUS: the keyboard goes to the
        pane's actions (Right Arrow).  Nothing happens in Full (the pane is always there)."""
        if self.mode != "compact":
            return False
        on = bool(on)
        self.pane_focus = bool(on and focus and self.actions)
        if on != self.expanded:
            self.expanded = on
            self.hover = None
            self._place(relayout=False)
        self.update()
        return True

    def _screens_changed(self, *_a):
        """A screen came / went or changed its size, work area or scale while the flyout is open:
        choose the layout again and put it back at the taskbar (it is worked out at every opening
        anyway)."""
        if not self.isVisible():
            return
        scr = self.screen() or QGuiApplication.primaryScreen()
        if scr is not None and scr not in QGuiApplication.screens():
            scr = QGuiApplication.primaryScreen()
        self._scr, self._bar = scr, placement.geometry()
        self._place()
        self.update()

    def watch_screens(self, app):
        """Follow screen / work-area / scale changes (connected once, by the daemon)."""
        def hook(s):
            for sig in (s.geometryChanged, s.availableGeometryChanged, s.logicalDotsPerInchChanged,
                        s.physicalDotsPerInchChanged):
                sig.connect(self._screens_changed)
        for s in QGuiApplication.screens():
            hook(s)
        app.screenAdded.connect(lambda s: (hook(s), self._screens_changed()))
        app.screenRemoved.connect(self._screens_changed)
        app.primaryScreenChanged.connect(self._screens_changed)

    def tabs_y(self):
        return self.BOX_H if self.box_top else 0

    def list_rect(self):
        return QRect(0, self.tabs_y() + self.TAB_H, self.LW, self.H - self.TAB_H - self.BOX_H)

    def pane_rect(self):
        return QRect(self.LW, self.tabs_y() + self.TAB_H, self.W - self.LW, self.H - self.TAB_H - self.BOX_H)

    def box_rect(self):
        return QRect(0, 0 if self.box_top else self.H - self.BOX_H, self.W, self.BOX_H)

    def _max_scroll(self):
        return max(0, self.content_h - self.list_rect().height())

    def _ensure_visible(self):
        if not (0 <= self.sel < len(self.rows)):
            return
        r = self.rows[self.sel]
        lr = self.list_rect()
        top = r.y
        if self.sel > 0 and self.rows[self.sel - 1].kind == "header":
            top = self.rows[self.sel - 1].y
        if top - self.scroll < 0:
            self.scroll = top if self.sel > 1 else 0
        elif r.y + r.h - self.scroll > lr.height():
            self.scroll = r.y + r.h - lr.height() + 4
        self.scroll = max(0, min(self.scroll, self._max_scroll()))

    # ============================================================== painting
    def paintEvent(self, _e):
        p = QPainter(self)
        dpr = self.devicePixelRatioF()
        self.hits = []
        p.fillRect(self.rect(), C_BG)
        self._paint_tabs(p)
        self._paint_list(p, dpr)
        self._paint_pane(p, dpr)
        if self.box is None:                  # box mode: the taskbar's own box is the input field
            self._paint_box(p)
        pen = QPen(C_EDGE)
        pen.setCosmetic(True)
        pen.setWidth(0)
        p.setPen(pen)
        edge_y = self.H - 0.25 if self.box_top else 0.25        # the side away from the bar
        p.drawLine(QPointF(0, edge_y), QPointF(self.W, edge_y))
        p.drawLine(QPointF(self.W - 0.25, 0), QPointF(self.W - 0.25, self.H))
        p.end()
        if self.t_done is not None:           # the results of the last keystroke are on screen now
            self.lat_ms.append((time.perf_counter() - self.t_done) * 1000.0)
            self.t_done = None
            if len(self.lat_ms) > 500:
                del self.lat_ms[:250]
        if self.t_show is not None:
            self.show_ms = (time.perf_counter() - self.t_show) * 1000.0
            self.t_show = None
        self.painted.emit()

    def _tab_slots(self, dpr):
        """[(tab index, x, w)] of the tabs drawn in the row, and the overflow slot (x, w, [tab
        indexes]) or None.  Full: every tab, as before.  Compact: the tabs that fit before the ...
        button; the rest behind a "More" drop-down (the active one's name shown there)."""
        x, out = 8, []
        widths = []
        for i, (_cat, label) in enumerate(TABS):
            f = self.f_tab_b if i == self.cat else self.f_tab
            widths.append(int(crisp.width(label, f, dpr)) + self.TAB_PAD)
        if self.mode == "full" or 8 + sum(widths) <= self.W - self.TAB_H:
            for i, w in enumerate(widths):
                out.append((i, x, w))
                x += w
            return out, None

        def more_w(rest):
            act = self.cat in rest
            label = TABS[self.cat][1] if act else "More"
            return int(crisp.width(label, self.f_tab_b if act else self.f_tab, dpr)) + self.TAB_PAD + 14
        room = self.W - self.TAB_H
        n = len(TABS)
        while n > 1:
            if 8 + sum(widths[:n]) + more_w(list(range(n, len(TABS)))) <= room:
                break
            n -= 1
        for i in range(n):
            out.append((i, x, widths[i]))
            x += widths[i]
        rest = list(range(n, len(TABS)))
        return out, (x, more_w(rest), rest)

    def _paint_tabs(self, p):
        ty = self.tabs_y()
        dpr = self.devicePixelRatioF()
        slots, more = self._tab_slots(dpr)
        for i, x, w in slots:
            label = TABS[i][1]
            active = i == self.cat
            f = self.f_tab_b if active else self.f_tab
            rc = QRect(x, ty, w, self.TAB_H)
            hov = self.hover == ("tab", i)
            crisp.draw(p, rc, label, C_TEXT if (active or hov) else C_DIM, f, Qt.AlignmentFlag.AlignCenter)
            if active:
                p.fillRect(QRect(x + 11, ty + self.TAB_H - 5, w - 22, 3), C_ACCENT)
            self.hits.append((rc, "tab", i))
        if more:
            x, w, rest = more
            active = self.cat in rest
            label = TABS[self.cat][1] if active else "More"
            f = self.f_tab_b if active else self.f_tab
            rc = QRect(x, ty, w, self.TAB_H)
            hov = self.hover == ("tabmore", 0)
            col = C_TEXT if (active or hov) else C_DIM
            crisp.draw(p, QRect(x, ty, w - 14, self.TAB_H), label, col, f, Qt.AlignmentFlag.AlignCenter)
            draw_glyph(p, G_CHEVRON_DOWN, x + w - 17.5, ty + self.TAB_H / 2 + 0.5, 9, col)
            if active:
                p.fillRect(QRect(x + 11, ty + self.TAB_H - 5, w - 36, 3), C_ACCENT)
            self.hits.append((rc, "tabmore", 0))
        rc = QRect(self.W - self.TAB_H, ty, self.TAB_H, self.TAB_H)
        if self.hover == ("more", 0):
            p.fillRect(rc, C_HOVER)
        draw_glyph(p, G_MORE, rc.center().x() + 0.5, rc.center().y() + 0.5, 16, C_TEXT)
        self.hits.append((rc, "more", 0))

    def _paint_list(self, p, dpr):
        lr = self.list_rect()
        p.save()
        p.setClipRect(lr)
        for i, r in enumerate(self.rows):
            y = lr.top() + r.y - self.scroll
            if y + r.h < lr.top() or y > lr.bottom():
                continue
            rc = QRect(0, y, self.LW, r.h)
            if r.kind == "header":
                hov = self.hover == ("head", i) and r.cat
                crisp.draw(p, QRect(16, y + 6, self.LW - 32, r.h - 6), r.title, C_TEXT if hov else C_DIM, self.f_head)
                if r.cat and r.cat in dict(TABS):
                    self.hits.append((rc, "head", i))
            elif r.kind == "note":
                crisp.draw(p, QRect(16, y, self.LW - 32, r.h), crisp.elide(r.title, self.f_sub, dpr, self.LW - 32),
                           C_FAINT, self.f_sub)
            elif r.kind == "search":                     # Compact home list: a recent search
                sel = i == self.sel
                if sel or self.hover == ("row", i):
                    p.fillRect(rc, C_SEL if sel else C_HOVER)
                draw_glyph(p, G_HISTORY, 28.5, y + r.h / 2 + 0.5, 14, C_DIM)
                crisp.draw(p, QRect(50, y, self.LW - 66, r.h), crisp.elide(r.title, self.f_row, dpr, self.LW - 66),
                           C_TEXT, self.f_row)
                self.hits.append((QRect(0, y, self.LW, r.h), "row", i))
            elif r.kind == "tiles":
                tx = 12
                for j, it in enumerate(r.items):
                    trc = QRect(tx, y, TILE_W, self.TILE_H - 4)
                    sel = i == self.sel and j == self.tile and not self.pane_focus
                    hov = self.hover == ("tile", (i, j))
                    p.fillRect(trc, C_SEL if sel else C_TILE_HOVER if hov else C_TILE)
                    pm = self.icons.get(it, 32, dpr)
                    if pm is not None:
                        p.drawPixmap(QPoint(trc.center().x() - 15, y + 12), pm)
                    name = crisp.elide(it["name"], self.f_tile, dpr, TILE_W - 8)
                    crisp.draw(p, QRect(tx + 4, y + 52, TILE_W - 8, 28), name, C_TEXT, self.f_tile,
                               Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
                    self.hits.append((trc, "tile", (i, j)))
                    tx += TILE_W + 6
            else:
                it = r.item
                sel = i == self.sel
                hov = self.hover in (("row", i), ("chev", i))
                if sel:
                    p.fillRect(rc, C_SEL if not self.pane_focus else C_HOVER)
                elif hov:
                    p.fillRect(rc, C_HOVER)
                if r.kind == "best":
                    pm = self.icons.get(it, 32, dpr)
                    if pm is not None:
                        p.drawPixmap(QPoint(16, y + (r.h - 32) // 2), pm)
                    tw = self.LW - 62 - CHEV_W
                    ny = (r.h - 40) // 2                     # 11 in Full (62 px rows)
                    crisp.draw(p, QRect(62, y + ny, tw, 20), crisp.elide(it["name"], self.f_best, dpr, tw), C_TEXT, self.f_best)
                    crisp.draw(p, QRect(62, y + ny + 22, tw, 16), crisp.elide(self._subtitle(it), self.f_sub, dpr, tw),
                               C_DIM, self.f_sub)
                else:
                    pm = self.icons.get(it, 20, dpr)
                    if pm is not None:
                        p.drawPixmap(QPoint(18, y + (r.h - 20) // 2), pm)
                    tw = self.LW - 50 - CHEV_W
                    name = it["name"]
                    extra = self._row_extra(it)
                    nw = crisp.width(name, self.f_row, dpr)
                    if extra and nw < tw - 60:
                        crisp.draw(p, QRect(50, y, tw, r.h), name, C_TEXT, self.f_row)
                        ex = crisp.elide(extra, self.f_sub, dpr, tw - nw - 12)
                        crisp.draw(p, QRect(int(50 + nw + 10), y + 1, int(tw - nw - 10), r.h), ex, C_FAINT, self.f_sub)
                    else:
                        crisp.draw(p, QRect(50, y, tw, r.h), crisp.elide(name, self.f_row, dpr, tw), C_TEXT, self.f_row)
                if sel or hov:
                    crc = QRect(self.LW - CHEV_W, y, CHEV_W, r.h)
                    if self.hover == ("chev", i):
                        p.fillRect(crc, C_PANE_SEL)
                    back = self.mode == "compact" and self.expanded and sel      # > opens the pane, < closes it
                    draw_glyph(p, G_CHEVRON_LEFT if back else G_CHEVRON, crc.center().x() + 0.5, crc.center().y() + 0.5,
                               11, C_TEXT)
                self.hits.append((QRect(self.LW - CHEV_W, y, CHEV_W, r.h), "chev", i))
                self.hits.append((QRect(0, y, self.LW - CHEV_W, r.h), "row", i))
        p.restore()
        ms = self._max_scroll()
        if ms > 0:
            h = lr.height()
            bar = max(24, int(h * h / self.content_h))
            top = lr.top() + int((h - bar) * self.scroll / ms)
            p.fillRect(QRect(self.LW - 4, top, 3, bar), C_SCROLL)

    def _subtitle(self, it):
        if it.get("install"):
            return it.get("sub") or "Install with App Installer"
        t = it.get("type")
        if t in ("file", "folder"):
            return "%s  •  %s" % (type_name(it), short_path(it.get("dir", "")))
        if t in ("app", "setting"):
            return type_name(it)
        return it.get("sub") or type_name(it)

    def _row_extra(self, it):
        if it.get("install"):
            return "App Installer"
        t = it.get("type")
        if t in ("file", "folder"):
            how = it.get("match")
            if how == "content":
                return "text inside • " + short_path(it.get("dir", ""))
            return short_path(it.get("dir", ""))
        if t == "web":
            return "- See web results"
        if t in ("url", "calc"):
            return it.get("sub") or ""
        return ""

    def _paint_pane(self, p, dpr):
        if not self.pane_shown():
            self._paint_compact_status(p, dpr)
            return
        pr = self.pane_rect()
        p.fillRect(pr, C_PANE)
        if self.mode == "compact":                       # the pane's own < (Left Arrow / Esc do the same)
            rc = QRect(pr.left() + 4, pr.top() + 4, 32, 28)
            if self.hover == ("collapse", 0):
                p.fillRect(rc, C_PANE_HOVER)
            draw_glyph(p, G_CHEVRON_LEFT, rc.center().x() + 0.5, rc.center().y() + 0.5, 11, C_TEXT)
            self.hits.append((rc, "collapse", 0))
        it = self.selected()
        x0, w = pr.left(), pr.width()
        if it is None:
            self._paint_home_pane(p, pr, dpr)
            return
        y = pr.top() + 30
        t = it.get("type")
        big = 64
        drew = False
        if t == "file" and it.get("kind") in ("picture", "video") and not it.get("network"):
            th = self.icons.thumb(it["path"])
            if isinstance(th, QImage):
                bw, bh = min(w - 80, 300), 170
                sz = th.size().scaled(int(bw * dpr), int(bh * dpr), Qt.AspectRatioMode.KeepAspectRatio)
                if sz.width() > th.width():
                    sz = th.size()
                key = ("thumbpm", it["path"], sz.width(), sz.height())
                pm = self.icons.cache.get(key)
                if pm is None:
                    pm = QPixmap.fromImage(th.scaled(sz, Qt.AspectRatioMode.KeepAspectRatio,
                                                     Qt.TransformationMode.SmoothTransformation))
                    pm.setDevicePixelRatio(dpr)
                    self.icons.cache[key] = pm
                lw, lh = sz.width() / dpr, sz.height() / dpr
                p.drawPixmap(QPointF(x0 + (w - lw) / 2, y), pm)
                y += int(lh) + 14
                drew = True
        if t == "calc":
            crisp.draw(p, QRect(x0 + 20, y, w - 40, 48), crisp.elide(it["name"], self.f_big, dpr, w - 40), C_TEXT,
                       self.f_big, Qt.AlignmentFlag.AlignCenter)
            y += 60
            drew = True
        if not drew:
            pm = self.icons.get(it, big, dpr)
            if pm is not None:
                p.drawPixmap(QPoint(x0 + (w - big) // 2, y), pm)
            y += big + 16
        if t != "calc":
            lines = crisp.wrap(it["name"], self.f_title, dpr, w - 60, 2)
            for ln in lines:
                crisp.draw(p, QRect(x0 + 30, y, w - 60, 26), ln, C_TEXT, self.f_title, Qt.AlignmentFlag.AlignCenter)
                y += 26
        y += 2
        sub = type_name(it) if t != "calc" else it.get("sub", "")
        crisp.draw(p, QRect(x0 + 30, y, w - 60, 20), crisp.elide(sub, self.f_type, dpr, w - 60), C_DIM, self.f_type,
                   Qt.AlignmentFlag.AlignCenter)
        y += 32
        p.fillRect(QRect(x0 + 24, y, w - 48, 1), C_LINE)
        y += 10
        if t in ("file", "folder"):
            rows = [("Location", short_path(it.get("dir", "")))]
            if it.get("mtime"):
                rows.append(("Last modified", fmt_date(it["mtime"])))
            if t == "file":
                rows.append(("Size", fmt_size(it.get("size", 0))))
            for label, value in rows:
                crisp.draw(p, QRect(x0 + 28, y, 100, 22), label, C_DIM, self.f_sub)
                vw = w - 28 - 110 - 24
                crisp.draw(p, QRect(x0 + 138, y, vw, 22), _elide_mid(value, self.f_sub, dpr, vw), C_TEXT, self.f_sub)
                y += 22
            lines = self.snippets.get(it.get("path")) if t == "file" else None
            if lines:
                y += 6
                for ln in lines[:2]:
                    for part in crisp.wrap(ln, self.f_sub, dpr, w - 56, 3):
                        crisp.draw(p, QRect(x0 + 28, y, w - 56, 17), part, C_DIM, self.f_sub)
                        y += 17
                    y += 4
            y += 6
            p.fillRect(QRect(x0 + 24, y, w - 48, 1), C_LINE)
            y += 10
        elif t in ("app", "setting") and it.get("sub"):
            pass
        for i, (aid, label, glyph) in enumerate(self.actions):
            if y + self.ACT_H > pr.bottom() - 2:
                break
            rc = QRect(x0 + 12, y, w - 24, self.ACT_H)
            sel = self.pane_focus and i == self.act_sel
            if sel:
                p.fillRect(rc, C_PANE_SEL)
            elif self.hover == ("act", i):
                p.fillRect(rc, C_PANE_HOVER)
            draw_glyph(p, glyph, x0 + 36.5, y + self.ACT_H / 2 + 0.5, 15, C_TEXT)
            crisp.draw(p, QRect(x0 + 60, y, w - 84, self.ACT_H), crisp.elide(label, self.f_row, dpr, w - 84), C_TEXT, self.f_row)
            self.hits.append((rc, "act", i))
            y += self.ACT_H

    def _paint_compact_status(self, p, dpr):
        """Compact with the pane hidden: the index status line (the pane's last line in Full) at the
        bottom of the list when the box is empty and the rows leave room for it."""
        if self.text.strip():
            return
        st = self._status_text()
        lr = self.list_rect()
        if st and self.content_h + 30 <= lr.height():
            crisp.draw(p, QRect(16, lr.bottom() - 28, self.LW - 32, 22), crisp.elide(st, self.f_sub, dpr, self.LW - 32),
                       C_FAINT, self.f_sub)

    def _paint_home_pane(self, p, pr, dpr):
        x0, w = pr.left(), pr.width()
        y = pr.top() + 6
        searches = (self.home or {}).get("searches") or [] if not self.text.strip() else []
        if searches:
            crisp.draw(p, QRect(x0 + 20, y + 6, w - 40, self.HEAD_H - 6), "Recent searches", C_DIM, self.f_head)
            y += self.HEAD_H
            for i, s in enumerate(searches):
                rc = QRect(x0 + 8, y, w - 16, self.ROW_H)
                if self.hover == ("recent", i):
                    p.fillRect(rc, C_PANE_HOVER)
                draw_glyph(p, G_HISTORY, x0 + 30.5, y + self.ROW_H / 2 + 0.5, 14, C_DIM)
                crisp.draw(p, QRect(x0 + 52, y, w - 76, self.ROW_H), crisp.elide(s, self.f_row, dpr, w - 76), C_TEXT, self.f_row)
                self.hits.append((rc, "recent", i))
                y += self.ROW_H
        st = self._status_text()
        if st:
            crisp.draw(p, QRect(x0 + 20, pr.bottom() - 30, w - 40, 22), crisp.elide(st, self.f_sub, dpr, w - 40),
                       C_FAINT, self.f_sub)

    def _status_text(self):
        text = self._index_text()
        if text and ((self.status.get("memory_cap") or {}).get("on") or self.cfg.cap["on"]):
            text += " • memory cap on"          # the Low-RAM cap: smaller caches, results may come slower
        return text

    def _index_text(self):
        s = self.status
        ix = s.get("indexer") or {}
        state = ix.get("state")
        if not state:
            return ""
        n = (s.get("stats") or {}).get("entries") or ix.get("entries") or 0
        num = "{:,}".format(n).replace(",", " ")
        if state == "offline":
            return "Search service is not running"
        if state == "idle":
            return "Indexing complete • %s items" % num
        if state == "paused":
            return "Indexing paused: %s" % (ix.get("paused") or "busy")
        if state == "indexing":
            left = sum(j.get("left", 0) for j in ix.get("jobs") or [])
            return "Indexing… %s items so far, %d folders queued" % (num, left)
        if state == "reading contents":
            return "Reading file contents… %d left • %s items" % (ix.get("pending_content", 0), num)
        if state == "updating":
            return "Indexing complete • %s items" % num
        return "Indexer: %s" % state

    def _paint_box(self, p):
        br = self.box_rect()
        dpr = self.devicePixelRatioF()
        p.fillRect(br, C_BOX)
        draw_glyph(p, G_SEARCH, 22.5, br.center().y() + 1, 16, C_BOX_GLYPH)
        tx, tw = 46, self.W - 46 - 14
        f = self.f_box
        if not self.text:
            crisp.draw(p, QRect(tx, br.top(), tw, self.BOX_H), "Type here to search", C_BOX_HINT, f)
            cx = tx
        else:
            full = crisp.width(self.text, f, dpr)
            cur_x = crisp.width(self.text[:self.cur], f, dpr)
            off = max(0.0, cur_x - tw + 4) if full > tw else 0.0
            p.save()
            p.setClipRect(QRect(tx, br.top(), tw, self.BOX_H))
            if self.anchor is not None and self.anchor != self.cur:
                a, b = sorted((self.anchor, self.cur))
                ax = crisp.width(self.text[:a], f, dpr)
                bx = crisp.width(self.text[:b], f, dpr)
                p.fillRect(QRectF(tx + ax - off, br.top() + 10, bx - ax, self.BOX_H - 20), C_ACCENT)
                crisp.draw(p, QRectF(tx - off, br.top(), full + 4, self.BOX_H), self.text, C_BOX_TEXT, f)
                p.setClipRect(QRectF(tx + ax - off, br.top(), bx - ax, self.BOX_H))
                crisp.draw(p, QRectF(tx - off, br.top(), full + 4, self.BOX_H), self.text, C_ACCENT_TEXT, f)
            else:
                crisp.draw(p, QRectF(tx - off, br.top(), full + 4, self.BOX_H), self.text, C_BOX_TEXT, f)
            p.restore()
            cx = tx + cur_x - off
        if self.blink and not self.pane_focus:
            p.fillRect(QRectF(cx, br.top() + 11, 1, self.BOX_H - 22), C_BOX_TEXT)
        self.hits.append((br, "box", 0))

    # ============================================================== opening / closing
    def _set_flags(self, mode):
        """'normal' (popup, grabs the keyboard) or 'box' (never takes the focus).  Only while hidden:
        Qt makes a new native window for new flags."""
        if mode == self._flag_mode:
            return
        if self.isVisible():
            self.close()
        self._flag_mode = mode
        box = mode == "box"
        self.setWindowFlags(BOX_FLAGS if box else NORMAL_FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, box)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus if box else Qt.FocusPolicy.StrongFocus)

    def end_box(self):
        """Leave box mode (the taskbar's connection gets CLOSED); the window is hidden."""
        if self.box is not None:
            if self.isVisible():
                self.close()                 # hideEvent ends the session
            else:
                self._box_closed()

    def _box_closed(self):
        self.box = None
        conn, self.box_conn = self.box_conn, None
        if conn is not None:
            conn.send("CLOSED")
            conn.close()

    def open_box(self, rect):
        """Box mode (P1): the results panel at the taskbar's search box RECT (root px x, y, w, h),
        directly above it (below it for a top bar, beside it for a left / right bar), with no input
        field of its own, never taking the keyboard focus.  Again while open: moved to the new rect."""
        again = self.box is not None and self.isVisible()
        if not again:
            if self.isVisible():
                self.close()                 # the normal flyout makes way
            self.text, self.cur, self.anchor = "", 0, None
        scr, mon = None, None
        cx, cy = rect[0] + rect[2] / 2.0, rect[1] + rect[3] / 2.0
        for s in QGuiApplication.screens():  # a screen's screen px top-left is its logical top-left
            g, d = s.geometry(), s.devicePixelRatio()
            if g.x() <= cx < g.x() + g.width() * d and g.y() <= cy < g.y() + g.height() * d:
                scr, mon = s, (g.x(), g.y(), int(round(g.width() * d)), int(round(g.height() * d)))
                break
        scr = scr or QGuiApplication.primaryScreen()
        if mon is None and scr is not None:
            g, d = scr.geometry(), scr.devicePixelRatio()
            mon = (g.x(), g.y(), int(round(g.width() * d)), int(round(g.height() * d)))
        bar = placement.geometry()
        edge = None
        if bar:                              # the taskbar's own file: its edge when the box is on that bar
            br = placement._rect(bar.get("shown_rect")) or placement._rect(bar.get("rect"))
            if br and br[0] <= cx < br[0] + br[2] and br[1] <= cy < br[1] + br[3]:
                edge = bar["edge"]
                mon = tuple(int(n) for n in (placement._rect(bar.get("monitor")) or mon))
        if edge is None:
            edge = box_edge(rect, mon) if mon else "bottom"
        self._set_flags("box")
        if scr is not None and self.screen() is not scr:
            self.setScreen(scr)
        self.box = {"rect": tuple(rect), "edge": edge, "monitor": mon}
        self._scr, self._bar = scr, bar
        self.expanded = self.expanded if again else False
        self._place()
        self.box_top = edge == "top"
        self.hover = None
        self.blink_timer.stop()              # no caret of its own
        if not again:
            self.t_show = time.perf_counter()
            self.show()
            self.raise_()
            self.query()
            self.link.send("status")
        self.update()

    def box_text(self, text):
        """BOXTEXT: the taskbar box's whole text (empty = the start page)."""
        if text == self.text:
            return
        self.text, self.cur, self.anchor = text, len(text), None
        self.manual_sel = False
        self.t_key = time.perf_counter()
        self.query()
        self.update()

    def box_key(self, name):
        """BOXKEY NAME (Up / Down / Return / Escape / Tab / Right / Left, optionally Shift+ / Ctrl+):
        handled as that key in the normal flyout, minus text editing.  False for an unknown name."""
        from PyQt6.QtCore import QEvent
        from PyQt6.QtGui import QKeyEvent
        *mods, base = name.strip().lower().split("+")
        k = BOX_KEYS.get(base)
        if k is None or any(m not in BOX_MODS for m in mods):
            return False
        mod = Qt.KeyboardModifier.NoModifier
        for m in mods:
            mod |= BOX_MODS[m]
        if k == Qt.Key.Key_Tab and mod & Qt.KeyboardModifier.ShiftModifier:
            k = Qt.Key.Key_Backtab
        self.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, k, mod))
        return True

    def open(self, text=None):
        if self.box is not None or self._flag_mode != "normal":
            self.end_box()                   # Win+S / --show while the taskbar's box is open: the full flyout
            self._set_flags("normal")
        if text is not None:
            self.text, self.cur, self.anchor = text, len(text), None
        elif self.text:
            self.anchor, self.cur = 0, len(self.text)      # the old query stays, selected: typing replaces it
        self.t_show = time.perf_counter()
        bar = placement.geometry()       # the taskbar on any edge (notes/taskbar-geometry.md); None = no file
        scr = None
        if bar and isinstance(bar.get("monitor"), list) and len(bar["monitor"]) == 4:
            mx, my = bar["monitor"][0], bar["monitor"][1]
            for s in QGuiApplication.screens():          # the bar's monitor: Qt keeps a screen's screen px
                if s.geometry().contains(int(mx), int(my)):   # top-left as its logical top-left (any scale)
                    scr = s
                    break
        scr = scr or QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if scr is not None and self.screen() is not scr:
            self.setScreen(scr)
        self._scr, self._bar = scr, bar
        self.expanded = False                            # Compact opens with the list alone
        self._place()                                    # Full / Compact for this work area, at the bar
        self.box_top = self.bar_edge == "top"
        self.hover = None
        self.blink = True
        self.blink_timer.start()
        self.show()
        self.raise_()
        self.activateWindow()
        self._grab_tries = 0
        self._retry_grab()
        self.query()
        self.link.send("status")

    def _retry_grab(self):
        """While the shortcut's keys are still held the hotkey daemon owns the keyboard; ours takes
        over as soon as it lets go."""
        wh = self.windowHandle()
        if not self.isVisible() or wh is None:
            self._grab_timer.stop()
            return
        if wh.setKeyboardGrabEnabled(True):
            self._grab_timer.stop()
        else:
            self._grab_tries += 1
            if self._grab_tries > 130:
                self._grab_timer.stop()
            elif not self._grab_timer.isActive():
                self._grab_timer.start()

    def restyled(self):
        """The mode changed: glyph pictures were drawn in the old text colour; repaint."""
        self.icons.cache = {k: v for k, v in self.icons.cache.items() if k[0] != "glyph"}
        self.update()

    def toggle(self):
        if self.isVisible():
            self.close()
        elif time.monotonic() - self.hidden_at > 0.25:      # not the press that just closed it
            self.open()

    def hideEvent(self, e):
        self._grab_timer.stop()
        self.blink_timer.stop()
        self.hidden_at = time.monotonic()
        super().hideEvent(e)
        if self.box is not None:              # P1: the taskbar hears "CLOSED" (click outside, launch, Esc)
            self._box_closed()
        if self.cat != 0:
            self.cat = 0

    def _blink(self):
        self.blink = not self.blink
        self.update(self.box_rect())

    # ============================================================== keyboard
    def keyPressEvent(self, e):
        k, mod = e.key(), e.modifiers()
        ctrl = bool(mod & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mod & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(mod & Qt.KeyboardModifier.AltModifier)
        K = Qt.Key
        if k == K.Key_Escape:
            if self.mode == "compact" and self.expanded:      # Compact: Esc hides the pane first
                self.set_expanded(False)
                return
            self.close()
            return
        if k in (K.Key_Return, K.Key_Enter):
            if self.pane_focus and self.actions:
                self.do_action(self.actions[self.act_sel][0])
            elif ctrl and shift:
                self.do_action("admin")
            elif ctrl:
                self.do_action("location")
            else:
                self.activate()
            return
        if k == K.Key_Tab or k == K.Key_Backtab:
            self.set_tab((self.cat + (-1 if (shift or k == K.Key_Backtab) else 1)) % len(TABS))
            return
        if k in (K.Key_Down, K.Key_Up):
            self.move_sel(1 if k == K.Key_Down else -1)
            return
        if k in (K.Key_PageDown, K.Key_PageUp):
            for _ in range(8):
                self.move_sel(1 if k == K.Key_PageDown else -1, redraw=False)
            self.update()
            return
        row = self.rows[self.sel] if 0 <= self.sel < len(self.rows) else None
        if k == K.Key_Right and not shift and not ctrl:
            if row is not None and row.kind == "tiles" and not self.text:
                self.tile = min(self.tile + 1, len(row.items) - 1)
                self._build_actions()
                self.update()
                return
            if self.cur >= len(self.text) and self.anchor in (None, self.cur) and self.actions and not self.pane_focus:
                self.pane_focus, self.act_sel = True, 0
                self.set_expanded(True, focus=True)              # Compact: the pane comes out with it
                self.update()
                return
        if k == K.Key_Left and not shift and not ctrl:
            if self.pane_focus or (self.mode == "compact" and self.expanded):
                self.pane_focus = False
                self.set_expanded(False)                         # Compact: Left hides the pane again
                self.update()
                return
            if row is not None and row.kind == "tiles" and not self.text:
                self.tile = max(self.tile - 1, 0)
                self._build_actions()
                self.update()
                return
        if self.box is None and self._edit_key(k, ctrl, shift, alt, e.text()):
            return                            # box mode: the taskbar's entry edits the text
        super().keyPressEvent(e)

    def _edit_key(self, k, ctrl, shift, alt, text):
        K = Qt.Key
        t, cur = self.text, self.cur
        has_sel = self.anchor is not None and self.anchor != cur

        def set_cur(pos, keep):
            if keep:
                if self.anchor is None:
                    self.anchor = self.cur
            else:
                self.anchor = None
            self.cur = max(0, min(len(self.text), pos))
            self.blink = True
            self.update()

        def word(pos, d):
            n = len(t)
            if d < 0:
                while pos > 0 and not t[pos - 1].isalnum():
                    pos -= 1
                while pos > 0 and t[pos - 1].isalnum():
                    pos -= 1
            else:
                while pos < n and not t[pos].isalnum():
                    pos += 1
                while pos < n and t[pos].isalnum():
                    pos += 1
            return pos

        def replace(a, b, s):
            self.text = t[:a] + s + t[b:]
            self.cur = a + len(s)
            self.anchor = None
            self.pane_focus = False
            self.blink = True
            self.manual_sel = False
            self.t_key = time.perf_counter()
            self.query()
            self.update()

        if k == K.Key_Left:
            if has_sel and not shift:
                set_cur(min(self.anchor, cur), False)
            else:
                set_cur(word(cur, -1) if ctrl else cur - 1, shift)
            return True
        if k == K.Key_Right:
            if has_sel and not shift:
                set_cur(max(self.anchor, cur), False)
            else:
                set_cur(word(cur, 1) if ctrl else cur + 1, shift)
            return True
        if k == K.Key_Home:
            set_cur(0, shift)
            return True
        if k == K.Key_End:
            set_cur(len(t), shift)
            return True
        if k == K.Key_Backspace:
            if has_sel:
                a, b = sorted((self.anchor, cur))
                replace(a, b, "")
            elif cur > 0:
                replace(word(cur, -1) if ctrl else cur - 1, cur, "")
            return True
        if k == K.Key_Delete:
            if has_sel:
                a, b = sorted((self.anchor, cur))
                replace(a, b, "")
            elif cur < len(t):
                replace(cur, word(cur, 1) if ctrl else cur + 1, "")
            return True
        if ctrl and not alt:
            if k == K.Key_A:
                self.anchor, self.cur = 0, len(t)
                self.update()
                return True
            if k in (K.Key_C, K.Key_X):
                if has_sel:
                    a, b = sorted((self.anchor, cur))
                    QGuiApplication.clipboard().setText(t[a:b])
                    if k == K.Key_X:
                        replace(a, b, "")
                elif k == K.Key_C:
                    self.do_action("copy", close=False)
                return True
            if k == K.Key_V:
                s = (QGuiApplication.clipboard().text() or "").replace("\r", " ").replace("\n", " ").strip()[:300]
                if s:
                    a, b = sorted((self.anchor, cur)) if has_sel else (cur, cur)
                    replace(a, b, s)
                return True
            return False
        if text and not alt and text.isprintable():
            a, b = sorted((self.anchor, cur)) if has_sel else (cur, cur)
            if len(t) - (b - a) + len(text) <= 300:
                replace(a, b, text)
            return True
        return False

    def keyReleaseEvent(self, e):
        super().keyReleaseEvent(e)

    def move_sel(self, d, redraw=True):
        if self.pane_focus:
            if self.actions:
                self.act_sel = (self.act_sel + d) % len(self.actions)
            if redraw:
                self.update()
            return
        i = self.sel
        n = len(self.rows)
        while True:
            i += d
            if i < 0 or i >= n:
                return
            if self.rows[i].kind in ("best", "item", "tiles", "search"):
                break
        self.sel = i
        self.manual_sel = True
        self._ensure_visible()
        self._build_actions()
        if redraw:
            self.update()

    def set_tab(self, i):
        self.cat = i
        self.manual_sel = False
        if self.text.strip():
            self.t_key = time.perf_counter()
            self.query()
        self.update()

    # ============================================================== actions
    def activate(self):
        it = self.selected()
        if it is None:
            return
        if it.get("type") == "calc":
            self.do_action("copy")
            return
        if it.get("type") == "search":                 # Compact: run a recent search again
            self.text, self.cur, self.anchor = it["name"], len(it["name"]), None
            self.t_key = time.perf_counter()
            self.query()
            self.update()
            return
        self.do_action("open")

    def do_action(self, aid, close=True):
        it = self.selected()
        if it is None:
            return
        t = it.get("type")
        ok = False
        if aid == "open":
            ok = launch.open_item(it)
        elif aid == "location":
            loc = launch.item_location(it)
            if loc:
                ok = launch.show_in_folder(loc)
            elif t in ("web", "url", "calc"):
                return
        elif aid == "calc":
            ok = launch.run(it["argv"])                  # the Calculator: --expr TEXT
        elif aid == "copy":
            QGuiApplication.clipboard().setText(it.get("value") if t == "calc" else
                                                (it.get("path") or it.get("url") or it.get("name") or ""))
            ok = t == "calc"
            if not close:
                return
        elif aid == "admin":
            if t != "app" or it.get("install"):
                return
            if self.cfg["flyout"].get("admin_confirm", True) and not launch.DRYRUN:
                self.close()
                if not confirm_admin(it):
                    return
            ok = launch.run_as_admin(it, on_fail=self.admin_failed)
        elif aid in ("pin", "unpin"):
            ok = launch.run([launch.TASKBAR_BIN, "--" + aid, it.get("desktop")])
            close = False
            QTimer.singleShot(400, lambda: (self._build_actions(), self.update()))
        elif aid in ("startpin", "startunpin"):
            ok = launch.start_pin(it, aid == "startpin")
            close = False
            self.pin_fail = (None, 0.0) if ok else (it.get("key"), time.monotonic() + 3.0)
            # the menu saves its list a moment later.  Precise timers: Qt's default (coarse) ones may
            # fire 5 % early, and the last one then came before the 3 s message ran out (the row kept
            # showing its failure message)
            for ms in (60, 400, 1500, 3100):
                QTimer.singleShot(ms, Qt.TimerType.PreciseTimer, lambda: (self._build_actions(), self.update()))
        elif aid.startswith("jump:"):
            try:
                a = it["actions"][int(aid[5:])]
            except (LookupError, ValueError):
                return
            ok = launch.run(launch.terminal_argv(a["argv"]) if it.get("terminal") else a["argv"])
        if ok and aid not in ("pin", "unpin", "startpin", "startunpin"):
            self.link.send("opened", key=it.get("key", ""), name=it.get("name", ""), q=self.text.strip())
        if close:
            self.close()

    # ============================================================== mouse
    def admin_failed(self, message):
        """Run as administrator started nothing (refused here or by polkit): say so, never silently."""
        self.admin_note = message
        print("nfua-search: Run as administrator: %s" % message, file=sys.stderr, flush=True)
        if launch.DRYRUN and C.env("ADMIN_NOTE_BOX") != "1":
            return                            # tests read it from --stats (admin_note) unless they want the box
        from PyQt6.QtWidgets import QMessageBox
        box = QMessageBox(QMessageBox.Icon.Warning, ADMIN_TITLE, message,
                          QMessageBox.StandardButton.Ok)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._admin_box = box
        box.show()

    def _hit(self, pos):
        for rc, kind, val in reversed(self.hits):
            if rc.contains(pos):
                if kind in ("row", "chev", "tile", "head") and not self.list_rect().contains(pos):
                    continue
                return (kind, val)
        return None

    def mouseMoveEvent(self, e):
        h = self._hit(e.position().toPoint())
        if h != self.hover:
            self.hover = h
            self.update()

    def leaveEvent(self, _e):
        if self.hover is not None:
            self.hover = None
            self.update()

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        if not self.rect().contains(pos):
            self.close()                      # a click outside (the popup grab delivers it here)
            return
        h = self._hit(pos)
        if h is None:
            return
        kind, val = h
        right = e.button() == Qt.MouseButton.RightButton
        if kind == "tab":
            self.set_tab(val)
        elif kind == "tabmore":
            self._tabs_menu(e.globalPosition().toPoint())
        elif kind == "collapse":
            self.set_expanded(False)
        elif kind == "more":
            self._more_menu(e.globalPosition().toPoint())
        elif kind == "head":
            cat = self.rows[val].cat
            for i, (c, _l) in enumerate(TABS):
                if c == cat:
                    self.set_tab(i)
        elif kind in ("row", "chev", "tile"):
            again = kind == "chev" and self.sel == val
            if kind == "tile":
                self.sel, self.tile = val
            else:
                self.sel = val
            self.manual_sel = True
            self.pane_focus = False
            self._build_actions()
            if kind == "chev" and self.mode == "compact":   # Compact: > shows the pane, < (the same row) hides it
                self.set_expanded(not (again and self.expanded))
            self.update()
            if right and (self.selected() or {}).get("type") == "search":
                self.link.send("forget", query=self.selected()["name"])
                self.home_id = self.link.send("home")
            elif right:
                self._context_menu(e.globalPosition().toPoint())
            elif kind != "chev" and e.button() == Qt.MouseButton.LeftButton:
                self.activate()
        elif kind == "act" and e.button() == Qt.MouseButton.LeftButton:
            self.do_action(self.actions[val][0])
        elif kind == "recent":
            s = ((self.home or {}).get("searches") or [])[val:val + 1]
            if s:
                if right:
                    self.link.send("forget", query=s[0])
                    self.home_id = self.link.send("home")
                else:
                    self.text, self.cur, self.anchor = s[0], len(s[0]), None
                    self.t_key = time.perf_counter()
                    self.query()
                    self.update()
        elif kind == "box":
            f, dpr = self.f_box, self.devicePixelRatioF()
            x = pos.x() - 46
            full = crisp.width(self.text, f, dpr)
            tw = self.W - 60
            off = max(0.0, crisp.width(self.text[:self.cur], f, dpr) - tw + 4) if full > tw else 0.0
            best, bd = 0, 1e9
            for i in range(len(self.text) + 1):
                d = abs(crisp.width(self.text[:i], f, dpr) - off - x)
                if d < bd:
                    best, bd = i, d
            self.cur, self.anchor, self.pane_focus, self.blink = best, None, False, True
            self.update()

    def wheelEvent(self, e):
        if self.list_rect().contains(e.position().toPoint()) and self._max_scroll() > 0:
            self.scroll = max(0, min(self._max_scroll(), self.scroll - int(e.angleDelta().y() / 120 * self.ROW_H * 3)))
            self.hover = self._hit(e.position().toPoint())
            self.update()

    def context_menu(self):
        """The right-click menu of the selected result (None without actions).  Labels are escaped
        (& -> &&): a jump-list name from a launcher ("Save & Quit") is text, not a mnemonic."""
        if not self.actions:
            return None
        m = QMenu(self)
        m.setStyleSheet(MENU_STYLE)
        for aid, label, _g in self.actions:
            m.addAction(menu_text(label), lambda aid=aid: self.do_action(aid))
        return m

    def _context_menu(self, gpos):
        m = self.context_menu()
        if m is None:
            return
        self._menu_open = True
        m.exec(gpos)
        self._menu_open = False

    def _tabs_menu(self, gpos):
        """Compact: the tabs that do not fit in the row (the "More" drop-down)."""
        slots, more = self._tab_slots(self.devicePixelRatioF())
        if not more:
            return
        m = QMenu(self)
        m.setStyleSheet(MENU_STYLE)
        for i in more[2]:
            a = m.addAction(TABS[i][1], lambda i=i: self.set_tab(i))
            a.setCheckable(True)
            a.setChecked(i == self.cat)
        self._menu_open = True
        m.exec(gpos)
        self._menu_open = False

    def _more_menu(self, gpos):
        m = QMenu(self)
        m.setStyleSheet(MENU_STYLE)
        paused = bool((self.status.get("indexer") or {}).get("manual_pause"))
        m.addAction("Search settings", lambda: (launch.run(["/usr/bin/python3", os.path.join(HERE, "settings.py")]),
                                                self.close()))
        m.addAction("Resume indexing" if paused else "Pause indexing",
                    lambda: (self.link.send("pause", on=not paused), QTimer.singleShot(1500, lambda: self.link.send("status"))))
        m.addSeparator()
        m.addAction("Clear search history", lambda: (self.link.send("clear_history"), self.query()))
        self._menu_open = True
        m.exec(gpos)
        self._menu_open = False

    def _visible_results(self):
        """Result rows (best match + items) wholly inside the list at its current scroll."""
        h = self.list_rect().height()
        return sum(1 for r in self.rows if r.kind in ("best", "item") and r.y - self.scroll >= 0
                   and r.y + r.h - self.scroll <= h)

    def stats(self):
        lat = sorted(self.lat_ms)
        return {"visible": self.isVisible(), "text": self.text, "tab": TABS[self.cat][0], "rows": len(self.rows),
                "selected": (self.selected() or {}).get("key"), "selected_name": (self.selected() or {}).get("name"),
                "actions": [a[0] for a in self.actions], "action_labels": [a[1] for a in self.actions],
                "pane_focus": self.pane_focus, "show_ms": self.show_ms,
                "latency_ms": {"n": len(lat), "median": lat[len(lat) // 2] if lat else None,
                               "p95": lat[int(len(lat) * 0.95)] if lat else None, "max": lat[-1] if lat else None,
                               "last": self.lat_ms[-1] if self.lat_ms else None},
                "online": self.link.online, "note": self.note, "act_sel": self.act_sel,
                "geometry": [self.x(), self.y(), self.width(), self.height()], "scale": self.devicePixelRatioF(),
                "bar_edge": getattr(self, "bar_edge", None), "box_top": self.box_top,
                "box": None if self.box is None else {"rect": list(self.box["rect"]), "edge": self.box["edge"],
                                                      "connected": self.box_conn is not None},
                "window_kind": self._flag_mode, "blinking": self.blink_timer.isActive(), "active": self.isActiveWindow(),
                "admin_note": self.admin_note,
                "layout": self.mode, "layout_setting": self.cfg["flyout"].get("layout", "auto"),
                "expanded": self.expanded, "pane_shown": self.pane_shown(), "work": list(self.work or ()),
                "list_rect": [self.list_rect().x(), self.list_rect().y(), self.list_rect().width(), self.list_rect().height()],
                "row_h": self.ROW_H, "visible_results": self._visible_results(),
                "hits": [[k, (v if not isinstance(v, tuple) else list(v)), r.x(), r.y(), r.width(), r.height()]
                         for r, k, v in self.hits],
                "theme": MODE, "status": self._status_text(), "memory_cap": dict(self.cfg.cap, limits=self.cfg.limits), "home": {k: len(v) for k, v in (self.home or {}).items()
                                                        if isinstance(v, list)},
                "items": [{"kind": r.kind, "name": (r.item or {}).get("name") or r.title,
                           "type": (r.item or {}).get("type")} for r in self.rows][:60],
                "launched": launch.LAUNCHED[-20:]}


def _elide_mid(text, f, dpr, w):
    fm = crisp.metrics(f, dpr)
    return fm.elidedText(text, Qt.TextElideMode.ElideMiddle, max(0, int(w * dpr)))


ADMIN_TITLE = "Run as administrator"
ADMIN_TEXT = "Start this app with full administrator rights?"
ADMIN_INFO = "%s\n\n%s\n\nIt runs as root and can change the whole system. Only say Yes for an app you trust."


def admin_box(item):
    """The confirmation before a root start (its own NFUA OS words), not yet shown."""
    from PyQt6.QtWidgets import QMessageBox
    box = QMessageBox()
    box.setWindowTitle(ADMIN_TITLE)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setText(ADMIN_TEXT)
    box.setInformativeText(ADMIN_INFO % (item.get("name", ""), " ".join(item.get("argv") or [])[:200]))
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    return box


def confirm_admin(item):
    """Ask before a root start; True = Yes (No is the default)."""
    from PyQt6.QtWidgets import QMessageBox
    return admin_box(item).exec() == QMessageBox.StandardButton.Yes


# ------------------------------------------------------------------------------------ the resident process

class Keep(str):
    """A command reply after which the connection stays open (P1 `BOX`): the server sends the text,
    then hands `adopt(sock, early)` its own copy of the socket and the bytes the client sent after the
    command line (lines it did not wait to send)."""
    def __new__(cls, text, adopt):
        o = str.__new__(cls, text)
        o.adopt = adopt
        return o


def line_server(path, handler, parent=None):
    """The library's QtLineServer (one line in, one line out, then closed) that also keeps a
    connection open for a `Keep` reply.  Library candidate: `nfua_common.instance.Keep(reply, adopt)`
    (LineServer keeps the client socket for that reply instead of closing it)."""
    from nfua_common.qt.instance import QtLineServer

    class _Server(QtLineServer):
        _reading = None

        def _readable(self, fd):
            ent = self.clients.get(fd)
            self._reading = ent[2] if ent else None        # the client's buffer (filled in place)
            try:
                super()._readable(fd)
            finally:
                self._reading = None

        def _send(self, c, reply):
            super()._send(c, reply)
            if isinstance(reply, Keep):
                buf = bytes(self._reading or b"")
                early = buf.split(b"\n", 1)[1] if b"\n" in buf else b""
                try:
                    own = c.dup()                          # the server closes its copy right after this
                except OSError:
                    return
                reply.adopt(own, early)
    return _Server(path, handler, parent=parent)


class BoxConn(QObject):
    """The taskbar's open BOX connection: lines it sends there are commands too (each answered "OK"
    or "ERR ..."); "CLOSED" is written when the box mode ends; the taskbar closing it ends box mode."""

    def __init__(self, sock, on_line, on_gone, parent=None):
        super().__init__(parent)
        from PyQt6.QtCore import QSocketNotifier
        self.sock = sock
        self.sock.setblocking(False)
        self.buf = b""
        self.on_line, self.on_gone = on_line, on_gone
        self.note = QSocketNotifier(sock.fileno(), QSocketNotifier.Type.Read, self)
        self.note.activated.connect(self._readable)

    def feed(self, data):
        self.buf += data
        while self.sock is not None and b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            reply = self.on_line(line.decode("utf-8", "surrogateescape").rstrip("\r"), self)
            if reply is not None and self.sock is not None:
                self.send(reply)
        if len(self.buf) > 65536:                         # not a command
            self._gone()

    def _readable(self, *_a):
        if self.sock is None:
            return
        try:
            data = self.sock.recv(65536)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            data = b""
        if not data:
            self._gone()
            return
        self.feed(data)

    def _gone(self):
        if self.sock is None:
            return
        self.close()
        self.on_gone(self)

    def send(self, text):
        if self.sock is None:
            return
        try:
            self.sock.setblocking(True)
            self.sock.settimeout(1.0)
            self.sock.sendall(text.encode("utf-8", "surrogateescape") + b"\n")
            self.sock.setblocking(False)
        except OSError:
            pass

    def close(self):
        if self.sock is None:
            return
        self.note.setEnabled(False)
        self.note.deleteLater()
        try:
            self.sock.close()
        except OSError:
            pass
        self.sock = None


class Daemon(QObject):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.win = Flyout()
        self.win.watch_screens(app)          # screen / work area / scale changes: Full or Compact again
        self.server = None

    def listen(self):
        """The command socket (same path and lines as before: one line in, one line out)."""
        self.server = line_server(C.FLYOUT_SOCKET, self.command, parent=self)
        if not self.server.listen():
            print("nfua-search flyout: another copy answers on %s" % C.FLYOUT_SOCKET, file=sys.stderr)
            return False
        import atexit                                   # a link an earlier build left to this socket
        atexit.register(C.unlink_old, C.OLD_FLYOUT_SOCKET, C.FLYOUT_SOCKET)
        return True

    def _adopt(self, sock, early):
        """The BOX connection stays open (P1): the window's session from now on."""
        conn = BoxConn(sock, self._box_line, self._box_gone, parent=self)
        w = self.win
        if w.box is None:                    # gone already (cannot happen within one call; be safe)
            conn.send("CLOSED")
            conn.close()
            return
        old, w.box_conn = w.box_conn, conn
        if old is not None:                  # a second BOX connection takes over the session
            old.send("CLOSED")
            old.close()
        if early:
            conn.feed(early)

    def _box_line(self, line, conn):
        if not line.strip():
            return None
        r = self.command(line, conn=conn)
        return r if isinstance(r, str) else (r[0] if isinstance(r, tuple) else "OK")

    def _box_gone(self, conn):
        """The taskbar closed the connection (or went away): box mode ends with it."""
        w = self.win
        if w.box_conn is conn:
            w.box_conn = None
            w.end_box()

    def command(self, line, _pid=0, conn=None):
        cmd, _, arg = line.strip().partition(" ")
        w = self.win
        # ---- P1: the taskbar's own search box (README "Taskbar search box (protocol P1)")
        if cmd == "BOX":
            rect = box_rect_arg(arg)
            if rect is None:
                return "ERR usage: BOX x y w h"
            w.open_box(rect)
            return "OK" if conn is not None else Keep("OK", self._adopt)
        if cmd == "BOXTEXT":
            if w.box is None:
                return "ERR no box open"
            raw = line.lstrip()
            w.box_text(raw[8:] if len(raw) > 7 else "")     # the text as sent (spaces kept)
            return "OK"
        if cmd == "BOXKEY":
            if w.box is None:
                return "ERR no box open"
            return "OK" if w.box_key(arg) else "ERR unknown key %s" % arg.strip()
        if cmd == "BOXCLOSE":
            w.end_box()
            return "OK"
        if cmd == "TOGGLE":
            w.toggle()
            return "OK"
        if cmd == "SHOW":
            if not w.isVisible() or w.box is not None:
                w.open()
            return "OK"
        if cmd == "QUERY":
            if w.isVisible() and w.box is None:
                w.text, w.cur, w.anchor = arg, len(arg), None
                w.query()
                w.update()
            else:
                w.open(arg)
            return "OK"
        if cmd == "HIDE":
            w.close()
            return "OK"
        if cmd == "PING":
            return "OK %d" % os.getpid()
        if cmd == "STATS":
            return "OK " + json.dumps(w.stats(), ensure_ascii=False)
        if cmd == "QUIT":
            return "OK", self.app.quit                  # the client gets its answer first
        return "ERR unknown command"

    def prewarm(self):
        """Paint once off-screen and load what the first open needs, so Win+S is instant."""
        w = self.win
        explorer_core()
        w.home_id = w.link.send("home")
        w.link.send("status")
        w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        w.show()
        w.repaint()
        w.hide()
        w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, False)
        w.hidden_at = 0.0


def _xfce_icon_theme():
    try:
        import xml.etree.ElementTree as ET
        conf = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        root = ET.parse(os.path.join(conf, "xfce4", "xfconf", "xfce-perchannel-xml", "xsettings.xml")).getroot()
        for p in root.iter("property"):
            if p.get("name") == "IconThemeName" and p.get("value"):
                return p.get("value")
    except Exception:
        pass
    return None


def start_query(args):
    """The text of `--query TEXT...` on the command line (run.py hands it over on a cold start), else None.
    Everything after --query is the text, as the running flyout's QUERY command takes it."""
    return " ".join(args[1:]) if args[:1] == ["--query"] else None


def main():
    import signal
    os.makedirs(C.RUNTIME_DIR, exist_ok=True)
    # the lifetime lock (same file as before); held until the process ends, also on a crash
    lock = instance.lock(path=C.FLYOUT_SOCKET + ".lock")    # noqa: F841 (kept for the whole run)
    text = start_query(sys.argv[1:])
    if lock is None:                               # another copy is starting right now
        if text is not None:
            return 0 if instance.hand_over(C.FLYOUT_SOCKET, "QUERY " + text, wait=8) else 1
        if "--show" in sys.argv or "--toggle" in sys.argv:
            return 0 if instance.hand_over(C.FLYOUT_SOCKET, "SHOW", wait=8) else 1
        return 0                                   # a second --daemon: nothing to do
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    os.environ["QT_QPA_PLATFORMTHEME"] = "generic"   # everything is painted here; no desktop theme plug-in
    theme = _xfce_icon_theme()
    app = QApplication(sys.argv[:1])
    from nfua_common.qt import crash
    crash.install(app, C.NAME)
    if theme:
        QIcon.setThemeName(theme)
    app.setApplicationName(C.NAME)
    app.setDesktopFileName(C.NAME)
    app.setQuitOnLastWindowClosed(False)
    d = Daemon(app)
    if not d.listen():
        return 1
    # the shell-wide dark/light "shell" mode, now and live (no polling: a watcher on its folder)
    from nfua_common.qt import mode as qmode

    def restyle(colours, mode):
        apply_look(colours, mode)
        d.win.restyled()
    stop_theme = qmode.follow(app, restyle, which="shell", set_palette=False, colours=look)  # noqa: F841
    # signals reach Python through a wake-up pipe the event loop watches (no 500 ms tick: idle
    # costs no wake-ups); the handler runs once the loop is back in Python
    from PyQt6.QtCore import QSocketNotifier
    sig_r, sig_w = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
    signal.set_wakeup_fd(sig_w)
    sig_note = QSocketNotifier(sig_r, QSocketNotifier.Type.Read)

    def _sig_ready():
        try:
            while os.read(sig_r, 512):
                pass
        except OSError:
            pass
    sig_note.activated.connect(_sig_ready)
    signal.signal(signal.SIGTERM, lambda *_: app.quit())
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    QTimer.singleShot(0, d.prewarm)
    if text is not None:                           # a cold start by --query TEXT: open with the text typed in
        QTimer.singleShot(50, lambda: d.win.open(text))
    elif "--show" in sys.argv or "--toggle" in sys.argv:
        QTimer.singleShot(50, d.win.open)
    rc = app.exec()
    d.server.close()                               # also removes the socket file
    return rc


if __name__ == "__main__":
    rc = 1
    try:
        rc = main()
    finally:
        sys.stdout.flush()
        os._exit(rc)        # skip PyQt's exit clean-up (it has crashed other resident tools here)
