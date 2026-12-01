"""The Action Center panel (v2, 2026-11-13): one custom-painted widget (no child widgets),
full height at the right edge of the screen.

    header      clock + date, room climate, Collapse/Expand
    tiles       quick actions (toggle, right-click: settings / edit / focus timers)
    sliders     brightness, volume (+ chevron: per-app mixer and output device)
    media       now playing (MPRIS): cover, title, artist, previous / play-pause / next
    list        notification history, grouped by app, newest at the very bottom;
                long groups are stacked ("3 older"), typing filters

Mouse: click a notification = its default action, hover X = dismiss, middle-click or a
drag to the right = dismiss, group X = clear the app, right-click = menu (remind me later,
copy, deliver quietly, turn off).  Keys: Up/Down select, Enter opens, Delete dismisses,
typing filters, Esc clears the filter then closes, Super+A closes; every other shortcut is
handed on to the desktop (see _forward_key).
"""

import math
import os
import time

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QGuiApplication, QIcon, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QMenu, QWidget

import crisp
import icons
import taskbar_geom
from nfua_common import fmt     # times follow the shell's Region setting

# colours: ONE paired dark/light table in look.py (key "shell"); these QColor objects are
# recoloured in place by look.apply(mode), so paint code reads them as before
import look  # noqa: E402
C_BG = QColor(look.PANEL["C_BG"][0])
C_EDGE = QColor(look.PANEL["C_EDGE"][0])
C_CARD = QColor(look.PANEL["C_CARD"][0])
C_CARD_HOVER = QColor(look.PANEL["C_CARD_HOVER"][0])
C_CARD_DOWN = QColor(look.PANEL["C_CARD_DOWN"][0])
C_TEXT = QColor(look.PANEL["C_TEXT"][0])
C_DIM = QColor(look.PANEL["C_DIM"][0])
C_LINK = QColor(look.PANEL["C_LINK"][0])
C_LINK_HOVER = QColor(look.PANEL["C_LINK_HOVER"][0])
C_TILE = QColor(look.PANEL["C_TILE"][0])
C_TILE_HOVER = QColor(look.PANEL["C_TILE_HOVER"][0])
C_TILE_DOWN = QColor(look.PANEL["C_TILE_DOWN"][0])
C_ACCENT = QColor(look.PANEL["C_ACCENT"][0])
C_ACCENT_HOVER = QColor(look.PANEL["C_ACCENT_HOVER"][0])
C_ACCENT_DOWN = QColor(look.PANEL["C_ACCENT_DOWN"][0])
C_ON_ACCENT = QColor(look.PANEL["C_ON_ACCENT"][0])
C_DISABLED = QColor(look.PANEL["C_DISABLED"][0])
C_BTN = QColor(look.PANEL["C_BTN"][0])
C_BTN_HOVER = QColor(look.PANEL["C_BTN_HOVER"][0])
C_SB = QColor(look.PANEL["C_SB"][0])
C_TRACK = QColor(look.PANEL["C_TRACK"][0])
C_URL = QColor(look.PANEL["C_URL"][0])
C_URL_HOVER = QColor(look.PANEL["C_URL_HOVER"][0])
C_WARN = QColor(look.PANEL["C_WARN"][0])
C_CRIT = QColor(look.PANEL["C_CRIT"][0])
C_THUMB_HOT = QColor(look.PANEL["C_THUMB_HOT"][0])
C_DRAG = QColor(look.PANEL["C_DRAG"][0])
C_MORE = QColor(look.PANEL["C_MORE"][0])
MENU_STYLE = look.menu_style("dark")

# geometry (logical px; Qt doubles them at 200 %)
WIDTH = 396
HEADER_H = 84           # clock, date + climate, system load
COLL_H = 32             # "Collapse / Expand" row above the tiles
BOTTOM_PAD = 6          # under the brightness slider
HEAD_H = 40             # "Notifications" row above the list
SIDE = 8                # panel edge to cards
GROUP_H = 34
GROUP_GAP = 8
CARD_GAP = 2
PAD = 12                # inside a card
IMG = 40
BODY_LINES = 3
BODY_LINES_OPEN = 30    # an expanded card
LINK_H = 22
BTN_H = 28
MORE_H = 26             # "3 older" / "Show less" row of a stacked group
STACK = 2               # notifications shown per app until its stack is opened
TILE_COLS = 4
ACCENT_TILES = True     # lit tiles in the accent colour (look key accent_tiles)
TILE_H = 58
TILE_GAP = 4
TILE_SIDE = 12
SL_H = 40               # a slider row
MIX_LABEL_H = 22
MIX_SINK_H = 28
MIX_APP_H = 34
MIX_APPS_MAX = 6
MIX_SINKS_MAX = 5
BT_TITLE_H = 30         # Connect pane: "Bluetooth devices" title row
BT_DEV_H = 46           # one paired device (name + "Connected · 80 %")
BT_ROW_H = 32           # "Bluetooth is off", "No paired devices", "Pair a new device"
BT_MAX = 6              # devices shown (connected first)
BT_BTN_W = 92           # Connect / Disconnect button
MEDIA_H = 72
SB_W = 3
WHEEL_STEP = 60
SWIPE_START = 8
SWIPE_DISMISS = 110

F_CLOCK = crisp.font(28)
F_HEAD = crisp.font(14)
F_TITLE = crisp.font(13, bold=True)
F_BODY = crisp.font(13)
F_SMALL = crisp.font(11)
F_LINK = crisp.font(13)
F_TILE = crisp.font(12)
F_EMPTY = crisp.font(13)

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]


def fmt_time(t, now=None):
    now = now or time.time()
    lt = time.localtime(t)
    ln = time.localtime(now)
    if lt.tm_yday == ln.tm_yday and lt.tm_year == ln.tm_year:
        return fmt.time(lt)
    days = (time.mktime(time.struct_time((ln.tm_year, ln.tm_mon, ln.tm_mday, 0, 0, 0, 0, 0, -1)))
            - t) / 86400
    if days <= 1:
        return "Yesterday"
    if days <= 6:
        return fmt.strftime("%a", lt)
    return time.strftime("%d.%m.%y", lt)


def fmt_date(now=None):
    lt = time.localtime(now)
    return f"{DAYS[lt.tm_wday]}, {lt.tm_mday} {MONTHS[lt.tm_mon - 1]}"


class Row:
    __slots__ = ("kind", "key", "entry", "y", "h", "title", "body", "time", "buttons", "app",
                 "more", "links", "n")

    def __init__(self, kind, y, h):
        self.kind, self.y, self.h = kind, y, h
        self.key = self.entry = None
        self.title = ""
        self.body = []
        self.time = ""
        self.buttons = []
        self.app = ""
        self.more = False
        self.links = []
        self.n = 0


def set_look(width=396, cols=4, tile_h=58, accent_tiles=True):
    """The look keys (options.LOOK_KEYS) as this module's layout values; read at every layout."""
    global WIDTH, TILE_COLS, TILE_H, ACCENT_TILES
    WIDTH = max(320, min(640, int(width)))
    TILE_COLS = max(3, min(5, int(cols)))
    TILE_H = max(44, min(84, int(tile_h)))
    ACCENT_TILES = bool(accent_tiles)


class Panel(QWidget):
    activateEntry = pyqtSignal(int)          # uid
    actionEntry = pyqtSignal(int, str)       # uid, action key
    dismissEntry = pyqtSignal(int)
    dismissGroup = pyqtSignal(str)
    muteSource = pyqtSignal(str, str)        # group key, app name
    quietSource = pyqtSignal(str, str, bool)  # group key, app name, on
    snoozeEntry = pyqtSignal(int, float)     # uid, unix time to come back
    clearAll = pyqtSignal()
    undoClicked = pyqtSignal()
    tileClicked = pyqtSignal(str)
    tileSettings = pyqtSignal(str)
    tilesEdited = pyqtSignal(list)           # new tile order (ids)
    focusFor = pyqtSignal(float)             # focus assist until this unix time
    awakeToggled = pyqtSignal()              # Keep Awake pill 1-click toggle
    awakeFor = pyqtSignal(float)             # Keep Awake until unix time (0 = until turned off)
    openLink = pyqtSignal(str)
    forwarded = pyqtSignal(int)              # X keycode handed on to the global shortcuts
    volumeChanged = pyqtSignal(float)
    muteToggled = pyqtSignal()
    brightnessChanged = pyqtSignal(int)
    brightnessToggled = pyqtSignal()
    mixerToggled = pyqtSignal(bool)
    connectToggled = pyqtSignal(bool)        # the Connect pane opened / closed
    btDevice = pyqtSignal(str, bool)         # device path, True = connect / False = disconnect
    btPower = pyqtSignal(bool)               # "Turn on" in the Connect pane
    btPair = pyqtSignal()                    # "Pair a new device" -> Devices and Printers
    appVolumeChanged = pyqtSignal(int, float)
    appMuteToggled = pyqtSignal(int)
    sinkChosen = pyqtSignal(str)
    mediaCommand = pyqtSignal(str)           # PlayPause | Next | Previous | Raise
    openTaskManager = pyqtSignal()           # click on the CPU / RAM / GPU line
    searchPC = pyqtSignal(str)               # hand the typed filter text to NFUA Search
    manageMenu = pyqtSignal(object)          # global QPoint
    collapsedChanged = pyqtSignal(bool)
    shown = pyqtSignal()                     # first paint after open (timing)
    hidden = pyqtSignal()

    def __init__(self, store, tiles):
        super().__init__(None, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.NoDropShadowWindowHint)
        self.setWindowTitle("Notification Center")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.store = store
        self.tiles = tiles                   # list of tiles.Tile
        self.tile_states = {t.id: t.state(None) for t in tiles}
        self.all_tiles = {t.id: t for t in tiles}   # every tile there is (the daemon sets it)
        self.volume = None                   # (0..1+, muted) or None
        self.brightness = None               # 0..100 or None (unknown)
        self.glance = {}                     # {"temp", "hum", "co2"} room climate
        self.load = {}                       # {"cpu", "ram", "gpu"} percent (header line -> Task Manager)
        self.media = None                    # the player shown (dict from media.players())
        self.media_pix = QPixmap()
        self.mixer_open = False
        self.mixer = {"apps": [], "sinks": []}
        self.kfocus = None                   # Tab focus ("edit")
        self.connect_open = False            # the Connect pane (Bluetooth devices) above the tiles
        self.bt = None                       # bluetooth.state() of the last read, None = not read yet
        self.bt_busy = {}                    # device path -> "connect" | "disconnect" | "error:text"
        self.last_pane = "connect"           # the pane opened last ("mixer" | "connect"): it stays (make_room)
        self.quiet_keys = set()              # apps delivered quietly (menu check mark)
        self.undo_n = 0                      # notifications "Undo" would bring back
        self.collapsed = False
        self.awake = False                   # temporary Keep Awake (Caffeine) inhibit
        self.awake_until = 0.0
        self.edit_tiles = False
        self.rows = []
        self.content_h = 0
        self.scroll = 0
        self.filter = ""
        self.sel = None                      # uid selected with the keyboard
        self.open_groups = set()             # app keys whose stack is opened
        self.expanded = set()                # uids of expanded cards
        self.hover = None
        self.pressed = None
        self._sb_drag = None
        self._drag = None                    # slider being dragged: ("vol",) ("bri",) ("appvol", id)
        self._swipe = None                   # [uid, press x, dx]
        self._tile_drag = None               # [tile id, press pos, dragging?]
        self._pix = {}                       # uid -> QPixmap (notification pictures)
        self._lay = {}                       # layout cache of the cards
        self._app_pix = {}                   # group key -> QPixmap
        self._painted = True
        self._menu_open = False
        self.area = QRect(0, 0, 1920, 1080)
        self.bar = None                     # the taskbar's geometry at the last open (None = no file)
        self.place_screen = None            # the Qt screen of the last placement
        self._grab_tries = 0
        self._grab_timer = QTimer(self, interval=15, timeout=self._retry_grab)
        self._clock = QTimer(self, interval=1000, timeout=self._tick)
        self._clock_text = ""
        self.closed_at = 0.0
        self.outside_closed_at = 0.0
        self.paints = 0

    # ------------------------------------------------------------------ fixed blocks
    def dpr(self):
        return self.devicePixelRatioF() or 1.0

    def hidden_tiles(self):
        """Tiles "+ Add" offers: not pinned, and present on this PC."""
        shown = {t.id for t in self.tiles}
        return [t for t in self.all_tiles.values() if t.id not in shown and t.present()]

    def shown_tiles(self):
        """Pinned tiles this PC has (Bluetooth / Connect stay pinned but hidden without an adapter)."""
        present = [t for t in self.tiles if t.present()]
        if not self.edit_tiles and any(t.id == "wifi" for t in present):
            st = self.tile_states.get("network") or {}
            icon = st.get("icon") or ""
            if icon.startswith("net:wifi") or icon == "net:airplane":
                present = [t for t in present if t.id != "network"]
        return present

    def _tile_slots(self):
        """Tiles shown (and the "+ Add" slot while editing)."""
        tl = self.shown_tiles()
        if self.edit_tiles:
            return tl + ([None] if self.hidden_tiles() else [])
        return tl[:TILE_COLS] if self.collapsed else tl

    def connect_shown(self):
        return bool(self.connect_open and self.bt and self.bt.get("present"))

    def _connect_rows(self, caps=None):
        """[(kind, data, height)] of the Connect pane: title, devices (or "off" / "none"), pair link."""
        if not self.connect_shown():
            return []
        caps = caps or self.fit()
        title = "Bluetooth devices"
        if not self.bt.get("powered"):
            body = [("off", None, BT_ROW_H)]
        else:
            every = self.bt.get("devices") or []
            devs = every[:caps["bt"]]
            body = [("dev", d, BT_DEV_H) for d in devs] if devs else [("none", None, BT_ROW_H)]
            if caps["bt"] < BT_MAX and len(devs) < len(every):
                title += f" ({len(devs)} of {len(every)})"        # a short screen shows fewer
        return [("title", title, BT_TITLE_H)] + body + [("pair", None, BT_ROW_H)]

    def _mixer_rows(self, caps=None):
        """[(kind, data, height)] of the opened mixer: output devices, then apps."""
        caps = caps or self.fit()
        out = []
        sinks = self.mixer.get("sinks") or []
        if len(sinks) > 1:
            shown = sinks[:caps["sinks"]]
            more = f" ({len(shown)} of {len(sinks)})" if caps["sinks"] < MIX_SINKS_MAX and len(shown) < len(sinks) else ""
            out.append(("label", "Output" + more, MIX_LABEL_H))
            out += [("sink", s, MIX_SINK_H) for s in shown]
        every = self.mixer.get("apps") or []
        apps = every[:caps["apps"]]
        more = f" ({len(apps)} of {len(every)})" if caps["apps"] < MIX_APPS_MAX and len(apps) < len(every) else ""
        out.append(("label", "Apps" + more, MIX_LABEL_H))
        out += [("app", a, MIX_APP_H) for a in apps] if apps else [("none", None, MIX_SINK_H)]
        return out

    FULL = {"sinks": MIX_SINKS_MAX, "apps": MIX_APPS_MAX, "bt": BT_MAX, "media": True}

    def _need(self, caps):
        """Height of every fixed block (header, volume, mixer, media, the "Notifications" row,
        Connect pane, Collapse, brightness, tiles) with these caps."""
        h = HEADER_H + SL_H + 4 + HEAD_H
        if self.mixer_open:
            h += sum(x for _k, _d, x in self._mixer_rows(caps)) + 6
        if self.media and caps["media"]:
            h += 4 + MEDIA_H
        n = len(self._tile_slots())
        rows = max(1, (n + TILE_COLS - 1) // TILE_COLS)
        h += BOTTOM_PAD + rows * TILE_H + max(rows - 1, 0) * TILE_GAP + 6 + SL_H + COLL_H
        cr = self._connect_rows(caps)
        if cr:
            h += sum(x for _k, _d, x in cr) + 8
        return h

    def fit(self):
        """Row caps of the mixer and the Connect pane, and whether the media card shows, so that no
        block reaches the next one.  A tall panel (1080p, 4K at 200 %) gets the full caps, as
        before.  A short one (1366x768, 1280x800 at 100 %) trims the longer list a row at a time
        (output devices down to 2, apps and devices down to 1; the label says "Apps (2 of 4)"),
        then leaves out the media card while a pane is open."""
        room = self.height()
        if self._need(self.FULL) <= room:
            return self.FULL
        c = dict(self.FULL)
        sinks = len(self.mixer.get("sinks") or []) if self.mixer_open else 0
        c["sinks"] = min(sinks, MIX_SINKS_MAX) if sinks > 1 else MIX_SINKS_MAX
        c["apps"] = min(len(self.mixer.get("apps") or []), MIX_APPS_MAX) if self.mixer_open else MIX_APPS_MAX
        c["bt"] = min(len((self.bt or {}).get("devices") or []), BT_MAX) if self.connect_shown() else BT_MAX
        low = {"sinks": 2 if sinks > 1 and self.mixer_open else MIX_SINKS_MAX,
               "apps": 1 if self.mixer_open else MIX_APPS_MAX, "bt": 1 if self.connect_shown() else BT_MAX}
        size = {"sinks": MIX_SINK_H, "apps": MIX_APP_H, "bt": BT_DEV_H}
        while self._need(c) > room:
            k = max((k for k in low if c[k] > low[k]), key=lambda k: c[k] * size[k], default=None)
            if k is None:
                break
            c[k] -= 1
        if self._need(c) > room and self.media and (self.mixer_open or self.connect_shown()):
            c["media"] = False
        return c

    def media_on(self):
        """The now-playing card is shown (a player, and room for it)."""
        return bool(self.media) and self.fit()["media"]

    def make_room(self, opened):
        """The mixer or the Connect pane was just opened: when both do not fit in full (a short
        screen, or very long lists), the other one closes, like a flyout."""
        self.last_pane = opened
        if not (self.mixer_open and self.connect_shown()) or self._need(self.FULL) <= self.height():
            return
        if opened == "mixer":
            self.connect_open = False
            self.connectToggled.emit(False)
        else:
            self.mixer_open = False
            self.mixerToggled.emit(False)

    def top(self):
        """y of every fixed block above the notification list (header, volume + mixer, media)."""
        y = HEADER_H
        L = {"vol": y}
        y += SL_H
        if self.mixer_open:
            L["mix"] = y
            y += sum(h for _k, _d, h in self._mixer_rows()) + 6
        if self.media_on():
            y += 4
            L["media"] = y
            y += MEDIA_H
        L["end"] = y + 4
        return L

    def bottom(self):
        """y of the quick actions block at the bottom, as in the classic layout: the "Collapse /
        Expand" link, the brightness slider, the tile grid (first row only when collapsed)."""
        n = len(self._tile_slots())
        rows = max(1, (n + TILE_COLS - 1) // TILE_COLS)
        grid = rows * TILE_H + max(rows - 1, 0) * TILE_GAP
        y = self.height() - BOTTOM_PAD - grid
        L = {"tiles": y}
        y -= 6 + SL_H
        L["bri"] = y
        y -= COLL_H
        L["coll"] = y
        rows = self._connect_rows()
        if rows:
            y -= sum(h for _k, _d, h in rows) + 8
            L["connect"] = y + 4
        L["start"] = y
        return L

    def bottom_h(self):
        """y of the "Notifications" row (the end of the blocks above the list)."""
        return self.top()["end"]

    def view_rect(self):
        """Notification area (scrolls)."""
        top = self.bottom_h() + HEAD_H
        return QRect(0, top, self.width(), max(0, self.bottom()["start"] - top))

    def list_top(self):
        """Screen y of the list's start: a short list sits at the bottom of the panel
        (newest at the very bottom, older ones pushed up), a long one scrolls."""
        vr = self.view_rect()
        return vr.top() - self.scroll + max(0, vr.height() - self.content_h)

    def card_w(self):
        return self.width() - 2 * SIDE

    # ------------------------------------------------------------------ list layout
    def _matches(self, e, q):
        return q in " ".join((e.get("summary") or "", e.get("body") or "", e.get("app") or "")).casefold()

    def relayout(self):
        """Rebuild the rows from the store (filter and stacks applied)."""
        d = self.dpr()
        rows = []
        y = 0
        live = set()
        cw = self.card_w()
        was_bottom = self.scroll >= self._max_scroll()
        q = self.filter.casefold()
        # oldest at the top, newest at the bottom
        for key, ents in reversed(self.store.groups()):
            for e in ents:
                live.add(e["uid"])
            if q:
                ents = [e for e in ents if self._matches(e, q)]
                if not ents:
                    continue
            if rows:
                y += GROUP_GAP
            g = Row("group", y, GROUP_H)
            g.key = key
            g.app = ents[0].get("app") or key
            g.entry = ents[0]
            g.n = len(ents)
            rows.append(g)
            y += GROUP_H
            show = ents
            if not q and len(ents) > STACK:
                m = Row("more", y, MORE_H)
                m.key = key
                if key in self.open_groups:
                    m.title = "Show less"
                else:
                    m.n = len(ents) - STACK
                    m.title = f"{m.n} older"
                    show = ents[:STACK]
                rows.append(m)
                y += MORE_H + CARD_GAP
            for e in reversed(show):
                r = Row("card", y, 0)
                r.entry = e
                r.key = key
                r.time = fmt_time(e.get("time", 0))
                ck = (e["uid"], cw, d, r.time, e["uid"] in self.expanded, e.get("value"))
                hit = self._lay.get(ck)
                if hit is None:
                    hit = self._layout_card(e, g.app, r.time, cw, d)
                    self._lay[ck] = hit
                r.title, r.body, r.buttons, h, r.more, r.links = hit
                r.h = int(round(h))
                rows.append(r)
                y += r.h + CARD_GAP
        self.rows = rows
        self.content_h = y + 8 if rows else 0
        for k in [k for k in self._pix if k not in live]:
            del self._pix[k]
        for k in [k for k in self._lay if k[0] not in live]:
            del self._lay[k]
        self.expanded &= live
        if self.sel is not None and self.row_for(self.sel) is None:
            self.sel = None
        if was_bottom:
            self.scroll = self._max_scroll()     # newest stays in view
        self._clamp_scroll()
        self.update()

    def _layout_card(self, e, app, tstr, cw, d):
        has_img = bool(e.get("image") or e.get("image_icon"))
        tx = PAD + (IMG + 12 if has_img else 0)
        tw = cw - tx - PAD
        tiw = tw - crisp.width(tstr, F_SMALL, d) - 10
        summary = (e.get("summary") or "").replace("\n", " ").strip()
        body = e.get("body") or ""
        if not summary:
            summary, body = (body.split("\n", 1) + [""])[:2] if body else (app, "")
        title = crisp.elide(summary, F_TITLE, d, tiw)
        opened = e["uid"] in self.expanded
        lines = crisp.wrap(body, F_BODY, d, tw, BODY_LINES_OPEN if opened else BODY_LINES) if body else []
        more = bool(body) and len(crisp.wrap(body, F_BODY, d, tw, BODY_LINES + 1)) > BODY_LINES
        more = more or (crisp.elide(summary, F_TITLE, d, 10 ** 6) != title)
        links = list(e.get("links") or [])
        lh = crisp.line_height(F_BODY, d)
        h = PAD + crisp.line_height(F_TITLE, d) + (4 + len(lines) * lh if lines else 0) + PAD
        if opened and links:
            h += 4 + len(links) * LINK_H
        if has_img:
            h = max(h, PAD + IMG + PAD)
        if e.get("value") is not None:
            h += 8                               # progress bar
        buttons = [(a[0], a[1]) for a in e.get("actions", []) if a and a[0] != "default" and a[1]][:3]
        if buttons:
            h += BTN_H + 6
        return title, lines, buttons, h, more or bool(links), links

    def _clamp_scroll(self):
        self.scroll = max(0, min(self.scroll, self._max_scroll()))

    def _max_scroll(self):
        return max(0, self.content_h - self.view_rect().height())

    def cards(self):
        return [r for r in self.rows if r.kind == "card"]

    def row_for(self, uid):
        for r in self.rows:
            if r.kind == "card" and r.entry["uid"] == uid:
                return r
        return None

    # ------------------------------------------------------------------ open / close
    def _bar_rect(self, scr):
        """(x, y, w, h) of the panel by the taskbar's position (taskbar_geom); sets self.area and
        self.bar.  No taskbar file: right edge of Qt's available geometry, as before."""
        g = self.bar = taskbar_geom.geometry()
        if g:                                    # the taskbar's monitor wins (audit H-24)
            scr = taskbar_geom.screen_for(g, QGuiApplication.screens()) or scr
        self.place_screen = scr
        avail = scr.availableGeometry() if scr else QRect(0, 0, 1920, 1080)
        dpr, origin = taskbar_geom.screen_scale(scr)
        r = taskbar_geom.panel_rect(g, (avail.x(), avail.y(), avail.width(), avail.height()), WIDTH,
                                    dpr, origin)
        self.area = QRect(*r) if g else avail
        return r

    def _use_screen(self, scr):
        if scr is not None and self.screen() is not scr:
            self.setScreen(scr)

    def reposition(self):
        """The bar moved while the panel is open: follow it (no state is reset)."""
        if not self.isVisible():
            return
        px, py, pw, ph = self._bar_rect(self.screen())
        if self.place_screen is not None and self.place_screen is not self.screen():
            self.close()                         # the bar went to another monitor: Qt cannot move a
            return                               # shown window across screens reliably; reopen there
        if self.height() != ph:
            self.resize(WIDTH, ph)
            self.relayout()
            self._clamp_scroll()
        self.move(px, py)
        self.update()

    def open(self, screen=None):
        """Open on the taskbar's monitor (the file's `monitor`); without a taskbar file on
        SCREEN, else the pointer's screen, else the primary one."""
        scr = screen or QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        px, py, pw, ph = self._bar_rect(scr)
        self._use_screen(self.place_screen)
        self.hover = self.pressed = None
        self._sb_drag = self._drag = self._swipe = None
        self.filter = ""
        self.sel = None
        self.open_groups = set()
        self.scroll = 0
        self.kfocus = None                   # Tab focus ("edit") for the keyboard
        self.connect_open = False            # opens the Action Center without the pane
        self.bt_busy = {k: v for k, v in self.bt_busy.items() if v in ("connect", "disconnect")}
        if self.width() != WIDTH or self.height() != ph:
            self.resize(WIDTH, ph)
        self.relayout()
        self.scroll = self._max_scroll()         # open at the newest
        self._painted = False
        self._clock_text = fmt.time()
        self.move(px, py)
        self.show()
        self.raise_()
        self._clock.start()
        self._grab_tries = 0
        self._retry_grab()

    def place(self):
        """Size and place again (a new width while open)."""
        px, py, pw, ph = self._bar_rect(self.screen())
        self.resize(WIDTH, ph)
        self.move(px, py)

    def dismiss(self):
        self._grab_timer.stop()
        wh = self.windowHandle()
        if wh is not None:
            wh.setKeyboardGrabEnabled(False)
        if self.isVisible():
            self.close()

    def _tick(self):
        t = fmt.time()
        if t != self._clock_text:
            self._clock_text = t
            self.update()

    def _retry_grab(self):
        """While Super+A is held the shortcut daemon keeps the keyboard grabbed; ours
        succeeds once it lets go.  (While the panel holds the keyboard, global shortcuts are
        forwarded: see _forward_key.)"""
        wh = self.windowHandle()
        if not self.isVisible() or wh is None or QGuiApplication.platformName() == "offscreen":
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

    def keyboard_grabbed(self):
        return self.isVisible() and not self._grab_timer.isActive()

    def hideEvent(self, e):
        if self.edit_tiles:                  # closing the panel finishes editing
            self.toggle_edit()
        self._grab_timer.stop()
        self._clock.stop()
        self.closed_at = time.monotonic()
        self._pix.clear()
        self._app_pix.clear()
        self._lay.clear()
        self.media_pix = QPixmap()
        crisp.clear_cache()
        super().hideEvent(e)
        self.hidden.emit()

    # ------------------------------------------------------------------ pictures
    def _entry_pix(self, e):
        uid = e["uid"]
        pm = self._pix.get(uid)
        if pm is None:
            d = self.dpr()
            pm = QPixmap()
            path = self.store.image_path(e)
            if path:
                img = QImage(path)
                if not img.isNull():
                    img = img.scaled(int(IMG * d), int(IMG * d), Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
                    pm = QPixmap.fromImage(img)
                    pm.setDevicePixelRatio(d)
            elif e.get("image_icon"):
                pm = icon_pixmap(e["image_icon"], IMG, d)
            self._pix[uid] = pm
        return pm

    def _group_pix(self, key, e):
        pm = self._app_pix.get(key)
        if pm is None:
            pm = icon_pixmap(e.get("icon") or "", 16, self.dpr())
            if pm.isNull() and e.get("desktop"):
                pm = icon_pixmap(desktop_icon(e["desktop"]), 16, self.dpr())
            if pm.isNull():
                pm = icon_pixmap("preferences-desktop-notification", 16, self.dpr())
            self._app_pix[key] = pm
        return pm

    def set_media_art(self, path):
        """Cover of the playing track (called by the daemon with a local file, '' = none)."""
        pm = QPixmap()
        if path:
            img = QImage(path)
            if not img.isNull():
                d = self.dpr()
                side = int(56 * d)
                img = img.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                 Qt.TransformationMode.SmoothTransformation)
                img = img.copy((img.width() - side) // 2, (img.height() - side) // 2, side, side)
                pm = QPixmap.fromImage(img)
                pm.setDevicePixelRatio(d)
        self.media_pix = pm
        self.update()

    # ------------------------------------------------------------------ painting
    def paintEvent(self, ev):
        p = QPainter(self)
        d = self.dpr()
        W = self.width()
        p.fillRect(self.rect(), C_BG)
        p.fillRect(QRect(0, 0, 1, self.height()), C_EDGE)
        hv = self.hover
        # notifications
        vr = self.view_rect()
        p.save()
        p.setClipRect(vr)
        if not self.rows:
            crisp.draw(p, QRect(0, vr.top() + 8, W, 30),
                       "No matching notifications. Enter searches the PC." if self.filter
                       else "No new notifications", C_DIM, F_EMPTY,
                       Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        top = self.list_top()
        for r in self.rows:
            y = top + r.y
            if y + r.h < vr.top() or y > vr.bottom():
                continue
            if r.kind == "group":
                self._paint_group(p, r, y, d)
            elif r.kind == "more":
                self._paint_more(p, r, y, d)
            else:
                self._paint_card(p, r, y, d)
        ms = self._max_scroll()
        if ms > 0:
            th = max(30, vr.height() * vr.height() // max(self.content_h, 1))
            ty = vr.top() + int((vr.height() - th) * self.scroll / ms)
            wide = hv == ("sb",) or self._sb_drag is not None
            sw = 6 if wide else SB_W
            p.fillRect(QRect(W - sw - 1, ty, sw, th), C_SB)
        p.restore()
        self._paint_header(p, d)
        self._paint_tiles(p, d)
        if self.connect_shown():
            self._paint_connect(p, d)
        self._paint_brightness(p, d)
        self._paint_sliders(p, d)
        if self.mixer_open:
            self._paint_mixer(p, d)
        if self.media_on():
            self._paint_media(p, d)
        self._paint_list_head(p, d)
        p.end()
        self.paints += 1
        if not self._painted:
            self._painted = True
            self.shown.emit()

    def _paint_header(self, p, d):
        W = self.width()
        crisp.draw(p, QRect(TILE_SIDE + 2, 6, 150, 34), fmt.time(), C_TEXT, F_CLOCK)
        crisp.draw(p, QRect(TILE_SIDE + 2, 38, 220, 18), fmt_date(), C_DIM, F_LINK)
        g = self.glance
        parts = []
        if "temp" in g:
            parts.append(f"{g['temp']:.1f} °C")
        if "hum" in g:
            parts.append(f"{g['hum']:.0f} %")
        if "co2" in g:
            parts.append(f"{g['co2']:.0f} ppm")
        if self.load:
            crisp.draw(p, self._load_rect(), self._load_text(), C_TEXT if self.hover == ("load",) else C_DIM, F_LINK)
        if parts:
            warn = g.get("co2", 0) >= 1000
            crisp.draw(p, QRect(W - TILE_SIDE - 230, 38, 230, 18), "   ".join(parts), C_WARN if warn else C_DIM,
                       F_LINK, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        # Keep Awake (Caffeine) pill in top-right header
        ar = self._awake_rect()
        dr = self._awake_drop_rect()
        hot_main = self.hover == ("awake",)
        hot_drop = self.hover == ("awake_drop",)
        if self.awake:
            bg = C_ACCENT_HOVER if (hot_main or hot_drop) else C_ACCENT
            fg = C_ON_ACCENT
        else:
            bg = C_TILE_HOVER if (hot_main or hot_drop) else C_TILE
            fg = C_TEXT
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(ar), 12, 12)
        if hot_drop:
            p.setBrush(C_ACCENT_DOWN if self.awake else C_BTN_HOVER)
            p.drawRoundedRect(QRectF(dr.adjusted(1, 2, -2, -2)), 9, 9)
        p.restore()
        icons.draw(p, "coffee", ar.x() + 14, ar.center().y() + 0.5, 13, fg)
        crisp.draw(p, QRect(ar.x() + 24, ar.y(), dr.x() - (ar.x() + 24), ar.height()),
                   self._awake_label(), fg, F_SMALL, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        icons.draw(p, "chevron_down", dr.center().x(), dr.center().y() + 0.5, 9, fg)

    def _paint_tiles(self, p, d):
        hv = self.hover
        B = self.bottom()
        p.fillRect(QRect(1, B["start"], self.width() - 1, self.height() - B["start"]), C_BG)
        p.fillRect(QRect(1, B["start"], self.width() - 1, 1), C_EDGE)
        er = self._edit_rect()
        if not er.isNull():
            hot = self.hover == ("edit",)
            ec = C_LINK_HOVER if hot else C_LINK
            if self.edit_tiles:
                crisp.draw(p, er, "Done", ec, F_LINK, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            else:
                icons.draw(p, "pencil", er.x() + 8, er.center().y() + 0.5, 14, ec)
                crisp.draw(p, er.adjusted(20, 0, 0, 0), "Edit", ec, F_LINK,
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            if self.kfocus == "edit":
                p.save()
                p.setPen(QPen(ec, 1, Qt.PenStyle.DotLine))
                p.drawRect(er.adjusted(-2, 0, 1, -1))
                p.restore()
        elif self.kfocus == "edit" and not self._collapse_hidden():   # editing: focus on "Done"
            p.save()
            p.setPen(QPen(C_LINK, 1, Qt.PenStyle.DotLine))
            p.drawRect(self._collapse_rect().adjusted(-2, 0, 1, -1))
            p.restore()
        if not self._collapse_hidden():
            crisp.draw(p, self._collapse_rect(), "Done" if self.edit_tiles else "Expand" if self.collapsed else "Collapse",
                       C_LINK_HOVER if hv == ("collapse",) else C_LINK, F_LINK,
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        drag_id = self._tile_drag[0] if self._tile_drag and self._tile_drag[2] else None
        for t, r in self._tile_rects():
            if t is None:                                   # "+ Add" while editing
                pen = QPen(C_DISABLED if hv != ("addtile",) else C_TEXT, 1, Qt.PenStyle.DashLine)
                p.save()
                p.setPen(pen)
                p.drawRect(r.adjusted(0, 0, -1, -1))
                p.restore()
                crisp.draw(p, r, "+ Add", C_TEXT, F_TILE, Qt.AlignmentFlag.AlignCenter)
                continue
            st = self.tile_states.get(t.id) or t.state(None)
            on = bool(st.get("on")) and (t.toggle or getattr(t, "opens", False))
            avail = st.get("available", True)
            h = hv == ("tile", t.id)
            down = self.pressed == ("tile", t.id) and h
            accent = on and ACCENT_TILES
            if accent:
                bg = C_ACCENT_DOWN if down else C_ACCENT_HOVER if h else C_ACCENT
            elif on:                                        # accent_tiles off: a lighter grey
                bg = C_TILE_DOWN if down else C_TILE_HOVER if h else C_BTN_HOVER
            else:
                bg = C_TILE_DOWN if down else C_TILE_HOVER if h else C_TILE
            p.fillRect(r, bg)
            fg = (C_ON_ACCENT if accent else C_TEXT) if avail else C_DISABLED
            raw = st.get("label") or t.title
            avail_w = r.width() - 12
            if crisp.width(raw, F_TILE, d) <= avail_w:
                icons.draw_tile(p, st.get("icon") or t.icon, r.x() + 20, r.y() + 19, 18, fg)
                crisp.draw(p, QRect(r.x() + 9, r.bottom() - 22, avail_w, 18), raw, fg, F_TILE)
            else:
                lines = crisp.wrap(raw, F_TILE, d, avail_w, 2)
                icons.draw_tile(p, st.get("icon") or t.icon, r.x() + 20, r.y() + 13, 18, fg)
                lh = crisp.line_height(F_TILE, d)
                y0 = r.bottom() - 4 - len(lines) * lh
                for li, ln in enumerate(lines):
                    crisp.draw(p, QRectF(r.x() + 9, y0 + li * lh, avail_w, lh), ln, fg, F_TILE)
            if st.get("sub") and not self.edit_tiles:
                crisp.draw(p, QRect(r.x() + 36, r.y() + 10, r.width() - 44, 18), st["sub"],
                           C_WARN if st.get("warn") else fg, F_SMALL,
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if self.edit_tiles:
                if t.id == drag_id:
                    p.fillRect(r, C_DRAG)
                ur = self._unpin_rect(r)
                p.fillRect(ur, C_BG if hv != ("unpin", t.id) else C_BTN_HOVER)
                icons.draw(p, "close", ur.center().x() + 0.5, ur.center().y() + 0.5, 8, C_TEXT)

    def _paint_slider(self, p, tr, v, enabled, hot, grey=False):
        cy = tr.center().y()
        fill_x = tr.x() + int(tr.width() * max(0.0, min(1.0, v)))
        p.fillRect(QRect(tr.x(), cy - 1, tr.width(), 2), C_TRACK)
        p.fillRect(QRect(tr.x(), cy - 1, fill_x - tr.x(), 2), C_DISABLED if grey or not enabled else C_ACCENT)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(C_DISABLED if grey or not enabled else (C_THUMB_HOT if hot else C_ACCENT))
        p.drawRoundedRect(QRectF(fill_x - 4, cy - 11, 8, 22), 4, 4)
        p.restore()

    def _paint_brightness(self, p, d):
        hv = self.hover
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        # brightness
        sr = self._sun_rect()
        if hv == ("sun",):
            p.fillRect(sr, C_TILE_HOVER)
        b = self.brightness
        icons.draw(p, "sun", sr.center().x() + 0.5, sr.center().y() + 0.5, 18, C_TEXT if b is not None else C_DISABLED)
        tr = self._bri_track()
        self._paint_slider(p, tr, (b or 0) / 100, b is not None, hv == ("bri",) or self._drag == ("bri",))
        crisp.draw(p, QRect(tr.right() + 8, self.bottom()["bri"], 36, SL_H), f"{b}" if b is not None else "", C_TEXT, F_HEAD, right)

    def _paint_sliders(self, p, d):
        hv = self.hover
        W = self.width()
        L = self.top()
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        # volume
        vol = self.volume
        muted = bool(vol and vol[1])
        sr = self._speaker_rect()
        if hv == ("speaker",):
            p.fillRect(sr, C_TILE_HOVER)
        icons.draw(p, "speaker_off" if muted else "speaker", sr.center().x() + 0.5, sr.center().y() + 0.5,
                   18, C_TEXT if vol else C_DISABLED)
        tr = self._track_rect()
        v = min(1.0, vol[0]) if vol else 0.0
        self._paint_slider(p, tr, v, bool(vol), hv == ("vol",) or self._drag == ("vol",), grey=muted)
        crisp.draw(p, QRect(tr.right() + 8, L["vol"], 36, SL_H), f"{int(round(v * 100))}" if vol else "",
                   C_TEXT, F_HEAD, right)
        cr = self._mixchev_rect()
        if hv == ("mixchev",):
            p.fillRect(cr, C_TILE_HOVER)
        icons.draw(p, "chevron_up" if self.mixer_open else "chevron_down", cr.center().x() + 0.5,
                   cr.center().y() + 0.5, 10, C_TEXT)

    def _connect_rects(self):
        """[(kind, data, QRect)] of the Connect pane."""
        rows = self._connect_rows()
        if not rows:
            return []
        y = self.bottom()["connect"]
        out = []
        for kind, data, h in rows:
            out.append((kind, data, QRect(TILE_SIDE, y, self.width() - 2 * TILE_SIDE, h)))
            y += h
        return out

    def _bt_btn_rect(self, r):
        return QRect(r.right() - BT_BTN_W + 1, r.y() + (r.height() - BTN_H) // 2, BT_BTN_W, BTN_H)

    def _bt_link_rect(self, r, text):
        w = crisp.width(text, F_LINK, self.dpr())
        return QRect(r.x() + 4, r.y(), int(w) + 4, r.height())

    def _paint_connect(self, p, d):
        hv = self.hover
        for kind, data, r in self._connect_rects():
            if kind == "title":
                crisp.draw(p, r.adjusted(4, 0, 0, 0), data, C_DIM, F_SMALL)
            elif kind == "off":
                crisp.draw(p, r.adjusted(4, 0, 0, 0), "Bluetooth is off", C_TEXT, F_BODY)
                br = self._bt_btn_rect(r)
                p.fillRect(br, C_BTN_HOVER if hv == ("bton",) else C_BTN)
                crisp.draw(p, br, "Turn on", C_TEXT, F_BODY, Qt.AlignmentFlag.AlignCenter)
            elif kind == "none":
                crisp.draw(p, r.adjusted(4, 0, 0, 0), "No paired devices", C_DISABLED, F_BODY)
            elif kind == "pair":
                lr = self._bt_link_rect(r, "Pair a new device")
                crisp.draw(p, lr, "Pair a new device", C_LINK_HOVER if hv == ("btpair",) else C_LINK, F_LINK)
            else:
                path = data["path"]
                busy = self.bt_busy.get(path)
                if hv in (("btdev", path), ("btbtn", path)):
                    p.fillRect(r, C_CARD_HOVER)
                icons.draw(p, data.get("kind") or "device", r.x() + 18, r.center().y() + 0.5, 20, C_TEXT)
                tw = r.width() - 40 - BT_BTN_W - 8
                crisp.draw(p, QRect(r.x() + 40, r.y() + 5, tw, 20), crisp.elide(data["name"], F_BODY, d, tw),
                           C_TEXT, F_BODY)
                import bluetooth
                line = bluetooth.device_line(data, busy)
                err = bool(busy and busy.startswith("error:"))
                crisp.draw(p, QRect(r.x() + 40, r.y() + 24, tw, 18), crisp.elide(line, F_SMALL, d, tw),
                           C_WARN if err else (C_LINK if data.get("connected") and not busy else C_DIM), F_SMALL)
                br = self._bt_btn_rect(r)
                working = busy in ("connect", "disconnect")
                p.fillRect(br, C_BTN_HOVER if hv == ("btbtn", path) and not working else C_BTN)
                crisp.draw(p, br, "Disconnect" if data.get("connected") else "Connect",
                           C_DISABLED if working else C_TEXT, F_BODY, Qt.AlignmentFlag.AlignCenter)

    def _mixer_rects(self):
        """[(kind, data, QRect)] of the opened mixer."""
        if not self.mixer_open:
            return []
        y = self.top()["mix"]
        out = []
        for kind, data, h in self._mixer_rows():
            out.append((kind, data, QRect(TILE_SIDE, y, self.width() - 2 * TILE_SIDE, h)))
            y += h
        return out

    def _app_track(self, r):
        return QRect(r.x() + 128, r.y(), r.width() - 128 - 44, r.height())

    def _paint_mixer(self, p, d):
        hv = self.hover
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        for kind, data, r in self._mixer_rects():
            if kind == "label":
                crisp.draw(p, r.adjusted(4, 0, 0, 0), data, C_DIM, F_SMALL)
            elif kind == "none":
                crisp.draw(p, r.adjusted(4, 0, 0, 0), "No app is playing sound", C_DISABLED, F_BODY)
            elif kind == "sink":
                if hv == ("sink", data["name"]):
                    p.fillRect(r, C_CARD_HOVER)
                p.save()
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                p.setPen(QPen(C_TEXT, 1.2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                c = QPointF(r.x() + 14, r.center().y() + 0.5)
                p.drawEllipse(c, 6, 6)
                if data.get("default"):
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(C_ACCENT)
                    p.drawEllipse(c, 3.5, 3.5)
                p.restore()
                crisp.draw(p, r.adjusted(30, 0, -4, 0), crisp.elide(data["label"], F_BODY, d, r.width() - 36),
                           C_TEXT, F_BODY)
            else:
                muted = bool(data.get("muted"))
                name = crisp.elide(data["name"], F_BODY, d, 116)
                crisp.draw(p, QRect(r.x() + 4, r.y(), 120, r.height()), name,
                           C_DISABLED if muted else (C_LINK_HOVER if hv == ("appname", data["id"]) else C_TEXT), F_BODY)
                tr = self._app_track(r)
                v = min(1.0, data.get("volume", 0))
                self._paint_slider(p, tr, v, True, hv == ("appvol", data["id"]) or self._drag == ("appvol", data["id"]),
                                   grey=muted)
                crisp.draw(p, QRect(tr.right() + 6, r.y(), 36, r.height()), f"{int(round(v * 100))}", C_TEXT,
                           F_BODY, right)

    def _paint_media(self, p, d):
        m = self.media
        hv = self.hover
        r = self._media_rect()
        p.fillRect(r, C_CARD_HOVER if hv == ("media",) else C_CARD)
        ar = QRect(r.x() + 8, r.y() + 8, 56, 56)
        if not self.media_pix.isNull():
            p.drawPixmap(QPointF(ar.x(), ar.y()), self.media_pix)
        else:
            p.fillRect(ar, C_TILE)
            icons.draw(p, "note", ar.center().x() + 0.5, ar.center().y() + 0.5, 26, C_DIM)
        br = self._media_buttons()
        tx = ar.right() + 13
        tw = br[0][1].x() - tx - 8
        crisp.draw(p, QRect(tx, r.y() + 14, tw, 20), crisp.elide(m.get("title") or "", F_TITLE, d, tw), C_TEXT, F_TITLE)
        sub = " · ".join(x for x in (m.get("artist") or "", m.get("name") or "") if x)
        crisp.draw(p, QRect(tx, r.y() + 36, tw, 20), crisp.elide(sub, F_BODY, d, tw), C_DIM, F_BODY)
        playing = m.get("status") == "Playing"
        for name, rr in br:
            ok = {"mprev": m.get("can_prev"), "mnext": m.get("can_next"), "mplay": m.get("can_play", True)}[name]
            if hv == (name,) and ok:
                p.fillRect(rr, C_BTN_HOVER)
            icon = {"mprev": "prev", "mnext": "next", "mplay": "pause" if playing else "play"}[name]
            icons.draw(p, icon, rr.center().x() + 0.5, rr.center().y() + 0.5, 14, C_TEXT if ok else C_DISABLED)

    def _paint_list_head(self, p, d):
        hv = self.hover
        y0 = self.bottom_h()
        W = self.width()
        p.fillRect(QRect(1, y0, W - 1, HEAD_H), C_BG)
        if self.filter:
            icons.draw(p, "search", TILE_SIDE + 9, y0 + HEAD_H / 2, 14, C_TEXT)
            crisp.draw(p, QRect(TILE_SIDE + 24, y0, 170, HEAD_H), crisp.elide(self.filter, F_LINK, d, 170), C_TEXT, F_LINK)
        else:
            n = sum(1 for r in self.rows if r.kind == "group")
            crisp.draw(p, QRect(TILE_SIDE + 2, y0, 170, HEAD_H), "Notifications" if n else "", C_DIM, F_LINK)
        gr = self._manage_rect()
        if hv == ("manage",):
            p.fillRect(gr, C_TILE_HOVER)
        icons.draw(p, "settings", gr.center().x() + 0.5, gr.center().y() + 0.5, 15, C_TEXT)
        if self.undo_n:
            crisp.draw(p, self._undo_rect(), "Undo", C_URL_HOVER if hv == ("undo",) else C_URL, F_LINK,
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        elif self.filter:
            crisp.draw(p, self._searchpc_rect(), "Search PC", C_URL_HOVER if hv == ("searchpc",) else C_URL, F_LINK,
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if self.rows:
            crisp.draw(p, self._clear_rect(), "Clear all", C_LINK_HOVER if hv == ("clear",) else C_LINK, F_LINK,
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def _paint_group(self, p, r, y, d):
        e = r.entry                              # the group's newest notification
        pm = self._group_pix(r.key, e or {})
        x = SIDE + 4
        if not pm.isNull():
            p.drawPixmap(QPointF(x, y + (GROUP_H - 16) / 2), pm)
        else:
            icons.draw(p, "bell", x + 8, y + GROUP_H / 2, 16, C_DIM)
        name = r.app + (f"  ({r.n})" if r.n > 1 else "")
        crisp.draw(p, QRect(x + 24, y, self.card_w() - 70, GROUP_H), name, C_TEXT, F_HEAD)
        hov = self.hover and self.hover[0] in ("group", "gclose") and self.hover[1] == r.key
        if hov:
            cr = self._gclose_rect(y)
            if self.hover[0] == "gclose":
                p.fillRect(cr, C_BTN_HOVER)
            icons.draw(p, "close", cr.center().x() + 0.5, cr.center().y() + 0.5, 10, C_TEXT)

    def _paint_more(self, p, r, y, d):
        rect = QRect(SIDE, int(y), self.card_w(), r.h)
        hov = self.hover == ("more", r.key)
        p.fillRect(rect, C_CARD_HOVER if hov else C_MORE)
        icons.draw(p, "chevron_down" if r.title == "Show less" else "chevron_up", rect.x() + PAD + 5,
                   rect.center().y() + 0.5, 9, C_DIM)
        crisp.draw(p, rect.adjusted(PAD + 18, 0, 0, 0), r.title, C_TEXT if hov else C_DIM, F_SMALL)

    def _paint_card(self, p, r, y, d):
        e = r.entry
        uid = e["uid"]
        rect = QRect(SIDE, int(y), self.card_w(), r.h)
        hv = self.hover
        dx = self._swipe[2] if self._swipe and self._swipe[0] == uid else 0
        if dx:
            p.save()
            p.setOpacity(max(0.25, 1 - dx / 320))
            p.translate(dx, 0)
        hov = hv is not None and hv[0] in ("card", "close", "btn", "chev", "link") and hv[1] == uid
        down = self.pressed == ("card", uid) and hv == ("card", uid) and not dx
        p.fillRect(rect, C_CARD_DOWN if down else C_CARD_HOVER if hov else C_CARD)
        if e.get("urgency") == 2:
            p.fillRect(QRect(rect.x(), rect.y(), 3, rect.height()), C_CRIT)
        has_img = bool(e.get("image") or e.get("image_icon"))
        tx = rect.x() + PAD
        if has_img:
            pm = self._entry_pix(e)
            if not pm.isNull():
                s = pm.deviceIndependentSize()
                p.drawPixmap(QPointF(tx + (IMG - s.width()) / 2, rect.y() + PAD + (IMG - s.height()) / 2), pm)
            tx += IMG + 12
        lt = crisp.line_height(F_TITLE, d)
        lb = crisp.line_height(F_BODY, d)
        right = rect.right() - PAD
        cy = rect.y() + PAD
        crisp.draw(p, QRectF(tx, cy, right - tx, lt), r.title, C_TEXT, F_TITLE)
        opened = uid in self.expanded
        if (hov or opened) and r.more:
            vr_ = self._chev_rect(rect)
            if hv == ("chev", uid):
                p.fillRect(vr_, C_BTN_HOVER)
            icons.draw(p, "chevron_up" if opened else "chevron_down", vr_.center().x() + 0.5,
                       vr_.center().y() + 0.5, 10, C_TEXT)
        if hov:
            cr = self._close_rect(rect)
            if hv[0] == "close":
                p.fillRect(cr, C_BTN_HOVER)
            icons.draw(p, "close", cr.center().x() + 0.5, cr.center().y() + 0.5, 10, C_TEXT)
        elif not (opened and r.more):
            if e.get("reminded"):
                tw_ = crisp.width(r.time, F_SMALL, d)
                icons.draw(p, "clock", right - tw_ - 10, cy + lt / 2, 11, C_DIM)
            crisp.draw(p, QRectF(tx, cy, right - tx, lt), r.time, C_DIM, F_SMALL,
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        by = cy + lt + 4
        for line in r.body:
            crisp.draw(p, QRectF(tx, by, right - tx + 1, lb), line, C_DIM, F_BODY)
            by += lb
        if opened:
            for i, lr in enumerate(self._link_rects(rect, r, d)):
                url = r.links[i]
                lh_ = hv == ("link", uid, i)
                shown = url.split("://", 1)[-1]
                crisp.draw(p, lr, crisp.elide(shown, F_BODY, d, lr.width()), C_URL_HOVER if lh_ else C_URL, F_BODY)
        if e.get("value") is not None:
            pr = self._progress_rect(rect, r)
            p.fillRect(pr, C_BTN)
            p.fillRect(QRect(pr.x(), pr.y(), int(pr.width() * e["value"] / 100), pr.height()), C_ACCENT)
        if r.buttons:
            for i, br in enumerate(self._button_rects(rect, len(r.buttons))):
                bh = hv == ("btn", uid, r.buttons[i][0])
                p.fillRect(br, C_BTN_HOVER if bh else C_BTN)
                crisp.draw(p, br.adjusted(6, 0, -6, 0), crisp.elide(r.buttons[i][1], F_BODY, d, br.width() - 12),
                           C_TEXT, F_BODY, Qt.AlignmentFlag.AlignCenter)
        if uid == self.sel:
            p.setPen(QPen(C_TEXT, 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(rect.adjusted(0, 0, -1, -1))
        if dx:
            p.restore()

    # ------------------------------------------------------------------ geometry helpers
    def _collapse_rect(self):
        w = crisp.width("Collapse", F_LINK, self.dpr())
        return QRect(int(self.width() - TILE_SIDE - w - 4), self.bottom()["coll"] + 4, int(w) + 4, COLL_H - 6)

    def edit_spot(self):
        """Where the Edit button sits: "bri" = the free right end of the brightness row (user,
        2026-11-20: lots of space there), "coll" = left of Collapse / Expand when there is no
        brightness slider (no DDC / backlight)."""
        return "bri" if self.brightness is not None else "coll"

    def _edit_rect(self):
        """The Edit button (pencil + "Edit"; "Done" while editing in the brightness row).  In the
        Collapse row it is hidden while editing ("Done" is the Collapse link there)."""
        w = crisp.width("Edit", F_LINK, self.dpr())
        if self.edit_spot() == "bri":
            wd = crisp.width("Done", F_LINK, self.dpr())
            ww = int(max(w + 20, wd)) + 4
            return QRect(self.width() - TILE_SIDE - ww, self.bottom()["bri"] + (SL_H - 26) // 2, ww, 26)
        if self.edit_tiles:
            return QRect()
        c = self._collapse_rect()
        return QRect(int(c.x() - 24 - 20 - w), c.y(), int(w) + 24, c.height())

    def _collapse_hidden(self):
        return self.edit_tiles and self.edit_spot() == "bri"     # one Done only: the button's

    def _manage_rect(self):
        return QRect(self.width() - TILE_SIDE - 28, self.bottom_h() + 6, 28, 28)

    def _clear_rect(self):
        w = crisp.width("Clear all", F_LINK, self.dpr())
        return QRect(int(self.width() - TILE_SIDE - 36 - w - 2), self.bottom_h(), int(w) + 2, HEAD_H)

    def _undo_rect(self):
        """"Undo" sits left of "Clear all" for a few seconds after something was dismissed."""
        w = crisp.width("Undo", F_LINK, self.dpr())
        right = self._clear_rect().x() - 16 if self.rows else self._clear_rect().right() + 1
        return QRect(int(right - w - 2), self.bottom_h(), int(w) + 2, HEAD_H)

    def _searchpc_rect(self):
        """"Search PC" (while a filter is typed) sits where "Undo" would."""
        w = crisp.width("Search PC", F_LINK, self.dpr())
        right = self._clear_rect().x() - 16 if self.rows else self._clear_rect().right() + 1
        return QRect(int(right - w - 2), self.bottom_h(), int(w) + 2, HEAD_H)

    def _load_text(self):
        g = self.load
        return "    ".join(f"{name} {g[k]:.0f} %" if g[k] is not None else f"{name} —"
                           for k, name in (("cpu", "CPU"), ("ram", "RAM"), ("gpu", "GPU")) if k in g)

    def _load_rect(self):
        w = crisp.width(self._load_text(), F_LINK, self.dpr())
        return QRect(TILE_SIDE + 2, 58, int(w) + 4, 20)

    def _awake_label(self):
        if not self.awake:
            return "Keep awake"
        if self.awake_until > 0:
            mins = max(1, int(math.ceil((self.awake_until - time.time()) / 60.0)))
            return f"Awake · {mins}m"
        return "Awake"

    def _awake_rect(self):
        tw = crisp.width(self._awake_label(), F_SMALL, self.dpr())
        w = max(92, min(160, int(tw) + 48))
        return QRect(self.width() - TILE_SIDE - w, 10, w, 24)

    def _awake_drop_rect(self):
        ar = self._awake_rect()
        return QRect(ar.right() - 21, ar.y(), 22, ar.height())

    def _tile_rects(self):
        top = self.bottom()["tiles"]
        tw = (self.width() - 2 * TILE_SIDE - (TILE_COLS - 1) * TILE_GAP) // TILE_COLS
        out = []
        for i, t in enumerate(self._tile_slots()):
            r, c = divmod(i, TILE_COLS)
            out.append((t, QRect(TILE_SIDE + c * (tw + TILE_GAP), top + r * (TILE_H + TILE_GAP), tw, TILE_H)))
        return out

    def _unpin_rect(self, r):
        return QRect(r.right() - 19, r.y() + 1, 19, 19)

    def toggle_edit(self):
        if self.edit_tiles:
            self.edit_tiles = False
            self._tile_drag = None
            self.tilesEdited.emit([t.id for t in self.tiles])
        else:
            self.edit_tiles = True
        self.hover = None
        self._clamp_scroll()
        self.relayout()

    def _sun_rect(self):
        return QRect(TILE_SIDE, self.bottom()["bri"] + (SL_H - 34) // 2, 34, 34)

    def _bri_track(self):
        cut = 24 if self.edit_spot() == "bri" else 0           # room for the Edit button
        return QRect(TILE_SIDE + 46, self.bottom()["bri"], self.width() - TILE_SIDE - 46 - 90 - cut, SL_H)

    def _speaker_rect(self):
        return QRect(TILE_SIDE, self.top()["vol"] + (SL_H - 34) // 2, 34, 34)

    def _track_rect(self):
        return QRect(TILE_SIDE + 46, self.top()["vol"], self.width() - TILE_SIDE - 46 - 90, SL_H)

    def _mixchev_rect(self):
        return QRect(self.width() - TILE_SIDE - 28, self.top()["vol"] + (SL_H - 28) // 2, 28, 28)

    def _media_rect(self):
        return QRect(TILE_SIDE, self.top().get("media", 0), self.width() - 2 * TILE_SIDE, MEDIA_H)

    def _media_buttons(self):
        r = self._media_rect()
        x = r.right() - 6 - 3 * 36
        y = r.y() + (MEDIA_H - 34) // 2
        return [(n, QRect(x + i * 36, y, 34, 34)) for i, n in enumerate(("mprev", "mplay", "mnext"))]

    def _close_rect(self, card):
        return QRect(card.right() - 32, card.y() + 4, 28, 28)

    def _chev_rect(self, card):
        return QRect(card.right() - 62, card.y() + 4, 28, 28)

    def _progress_rect(self, card, r):
        y = card.bottom() - PAD - 3 - (BTN_H + 6 if r.buttons else 0)
        return QRect(card.x() + PAD, y, card.width() - 2 * PAD, 4)

    def _link_rects(self, card, r, d):
        if not r.links or r.entry["uid"] not in self.expanded:
            return []
        has_img = bool(r.entry.get("image") or r.entry.get("image_icon"))
        tx = card.x() + PAD + (IMG + 12 if has_img else 0)
        y = card.y() + PAD + crisp.line_height(F_TITLE, d) + (4 + len(r.body) * crisp.line_height(F_BODY, d)
                                                            if r.body else 0) + 4
        if has_img:
            y = max(y, card.y() + PAD + IMG + 4)
        return [QRect(int(tx), int(y + i * LINK_H), card.right() - PAD - int(tx), LINK_H)
                for i in range(len(r.links))]

    def _gclose_rect(self, y):
        return QRect(SIDE + self.card_w() - 32, int(y) + 3, 28, 28)

    def _button_rects(self, card, n):
        gap = 4
        x0 = card.x() + PAD
        w = (card.width() - 2 * PAD - (n - 1) * gap) // n
        y = card.bottom() - PAD - BTN_H + 1
        return [QRect(x0 + i * (w + gap), y, w, BTN_H) for i in range(n)]

    def card_rect(self, r):
        return QRect(SIDE, int(self.list_top() + r.y), self.card_w(), r.h)

    # ------------------------------------------------------------------ hit testing
    def hit(self, pos):
        x, y = pos.x(), pos.y()
        y0 = self.bottom_h()
        if y0 <= y < y0 + HEAD_H:
            if self._manage_rect().contains(pos):
                return ("manage",)
            if self.undo_n and self._undo_rect().contains(pos):
                return ("undo",)
            if self.filter and not self.undo_n and self._searchpc_rect().contains(pos):
                return ("searchpc",)
            if self.rows and self._clear_rect().contains(pos):
                return ("clear",)
            return None
        vr = self.view_rect()
        if vr.contains(pos):
            if self._max_scroll() > 0 and x >= self.width() - 10:
                return ("sb",)
            cy = y - self.list_top()
            for r in self.rows:
                if r.y <= cy < r.y + r.h:
                    sy = self.list_top() + r.y
                    if r.kind == "group":
                        if self._gclose_rect(sy).contains(pos):
                            return ("gclose", r.key)
                        return ("group", r.key)
                    rect = QRect(SIDE, int(sy), self.card_w(), r.h)
                    if not rect.contains(pos):
                        return None
                    if r.kind == "more":
                        return ("more", r.key)
                    uid = r.entry["uid"]
                    if self._close_rect(rect).contains(pos):
                        return ("close", uid)
                    if r.more and self._chev_rect(rect).contains(pos):
                        return ("chev", uid)
                    for i, lr in enumerate(self._link_rects(rect, r, self.dpr())):
                        if lr.contains(pos):
                            return ("link", uid, i)
                    if r.buttons:
                        for i, br in enumerate(self._button_rects(rect, len(r.buttons))):
                            if br.contains(pos):
                                return ("btn", uid, r.buttons[i][0])
                    return ("card", uid)
            return None
        if not self._collapse_hidden() and self._collapse_rect().contains(pos):
            return ("collapse",)
        if not self._edit_rect().isNull() and self._edit_rect().contains(pos):
            return ("edit",)
        for kind, data, r in self._connect_rects():
            if r.contains(pos):
                if kind == "dev":
                    if self._bt_btn_rect(r).contains(pos):
                        return ("btbtn", data["path"])
                    return ("btdev", data["path"])
                if kind == "off" and self._bt_btn_rect(r).contains(pos):
                    return ("bton",)
                if kind == "pair" and self._bt_link_rect(r, "Pair a new device").contains(pos):
                    return ("btpair",)
                return None
        if self._awake_drop_rect().contains(pos):
            return ("awake_drop",)
        if self._awake_rect().contains(pos):
            return ("awake",)
        if self.load and self._load_rect().contains(pos):
            return ("load",)
        for t, r in self._tile_rects():
            if r.contains(pos):
                if t is None:
                    return ("addtile",)
                if self.edit_tiles and self._unpin_rect(r).contains(pos):
                    return ("unpin", t.id)
                return ("tile", t.id)
        # a greyed slider (no brightness control / no output device) takes no click, drag or hover
        if self._sun_rect().contains(pos):
            return ("sun",) if self.brightness is not None else None
        if self._bri_track().adjusted(-6, 0, 6, 0).contains(pos):
            return ("bri",) if self.brightness is not None else None
        if self._speaker_rect().contains(pos):
            return ("speaker",) if self.volume else None
        if self._track_rect().adjusted(-6, 0, 6, 0).contains(pos):
            return ("vol",) if self.volume else None
        if self._mixchev_rect().contains(pos):
            return ("mixchev",)
        for kind, data, r in self._mixer_rects():
            if r.contains(pos):
                if kind == "sink":
                    return ("sink", data["name"])
                if kind == "app":
                    if self._app_track(r).adjusted(-6, 0, 6, 0).contains(pos):
                        return ("appvol", data["id"])
                    if x < r.x() + 124:
                        return ("appname", data["id"])
                return None
        if self.media_on() and self._media_rect().contains(pos):
            for name, rr in self._media_buttons():
                if rr.contains(pos):
                    return (name,)
            return ("media",)
        return None

    # ------------------------------------------------------------------ mouse
    def _slider_set(self, kind, x, final=False):
        if kind[0] == "vol":
            tr = self._track_rect()
        elif kind[0] == "bri":
            tr = self._bri_track()
        else:
            tr = next((self._app_track(r) for k, d, r in self._mixer_rects()
                       if k == "app" and d["id"] == kind[1]), None)
            if tr is None:
                return
        v = max(0.0, min(1.0, (x - tr.x()) / max(tr.width(), 1)))
        v = round(v * 100) / 100
        if kind[0] == "vol":
            self.volume = (v, bool(self.volume and self.volume[1]))
            self.volumeChanged.emit(v)
        elif kind[0] == "bri":
            b = int(round(v * 100))
            if b != self.brightness or final:
                self.brightness = b
                self.brightnessChanged.emit(b)
        else:
            for a in self.mixer.get("apps", []):
                if a["id"] == kind[1]:
                    a["volume"] = v
            self.appVolumeChanged.emit(kind[1], v)
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        if self._sb_drag is not None:
            y0, s0, k = self._sb_drag
            self.scroll = int(s0 + (pos.y() - y0) * k)
            self._clamp_scroll()
            self.update()
            return
        if self._drag is not None:
            self._slider_set(self._drag, pos.x())
            return
        if self._swipe is not None:
            dx = pos.x() - self._swipe[1]
            if self._swipe[2] or abs(dx) > SWIPE_START:
                self._swipe[2] = max(1, dx)
                self.update()
                return
        if self._tile_drag is not None:
            tid, p0, dragging = self._tile_drag
            if not dragging and (pos - p0).manhattanLength() > 6:
                self._tile_drag[2] = dragging = True
            if dragging:
                self._drag_tile_to(tid, pos)
                return
        h = self.hit(pos)
        if h != self.hover:
            self.hover = h
            self.update()

    def leaveEvent(self, e):
        if self.hover is not None:
            self.hover = None
            self.update()

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        if not self.rect().contains(pos):
            self.outside_closed_at = time.monotonic()
            self.close()                         # click outside: closes on outside click
            return
        h = self.hit(pos)
        self.hover = h
        if e.button() == Qt.MouseButton.RightButton:
            self._context(h, e.globalPosition().toPoint())
            return
        if e.button() == Qt.MouseButton.MiddleButton:
            if h and h[0] in ("card", "close", "btn", "chev", "link"):
                self.dismissEntry.emit(h[1])     # middle-click dismisses, like closing a tab
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if h == ("sb",):
            vr = self.view_rect()
            th = max(30, vr.height() * vr.height() // max(self.content_h, 1))
            k = self._max_scroll() / max(vr.height() - th, 1)
            ty = vr.top() + int((vr.height() - th) * self.scroll / max(self._max_scroll(), 1))
            if not (ty <= pos.y() < ty + th):
                self.scroll = int((pos.y() - vr.top() - th / 2) * k)
                self._clamp_scroll()
            self._sb_drag = (pos.y(), self.scroll, k)
            self.update()
            return
        if h and h[0] in ("vol", "bri", "appvol"):
            self._drag = h
            self._slider_set(h, pos.x())
            return
        if h and h[0] == "card":
            self._swipe = [h[1], pos.x(), 0]
        if self.edit_tiles and h and h[0] == "tile":
            self._tile_drag = [h[1], pos, False]
        self.pressed = h
        self.update()

    def mouseReleaseEvent(self, e):
        pos = e.position().toPoint()
        if self._sb_drag is not None:
            self._sb_drag = None
            self.update()
            return
        if self._drag is not None:
            kind, self._drag = self._drag, None
            self._slider_set(kind, pos.x(), final=True)
            return
        swiped = 0
        if self._swipe is not None:
            uid, _x0, swiped = self._swipe
            self._swipe = None
            if swiped:
                self.pressed = None
                self.update()
                if swiped >= SWIPE_DISMISS:
                    self.dismissEntry.emit(uid)
                return
        if self._tile_drag is not None:
            dragged = self._tile_drag[2]
            self._tile_drag = None
            if dragged:
                self.pressed = None
                self.update()
                return
        pressed, self.pressed = self.pressed, None
        h = self.hit(pos)
        self.update()
        if e.button() != Qt.MouseButton.LeftButton or h is None or h != pressed:
            return
        self._click(h)

    def _click(self, h):
        kind = h[0]
        if kind == "card":
            self.activateEntry.emit(h[1])
        elif kind == "btn":
            self.actionEntry.emit(h[1], h[2])
        elif kind == "close":
            self.dismissEntry.emit(h[1])
        elif kind == "chev":
            self.expanded ^= {h[1]}
            self.relayout()
        elif kind == "link":
            r = self.row_for(h[1])
            if r and h[2] < len(r.links):
                self.openLink.emit(r.links[h[2]])
        elif kind == "more":
            self.open_groups ^= {h[1]}
            self.hover = None
            self.relayout()
        elif kind == "gclose":
            self.dismissGroup.emit(h[1])
        elif kind == "clear":
            self.clearAll.emit()
        elif kind == "undo":
            self.undoClicked.emit()
        elif kind == "searchpc":
            self.searchPC.emit(self.filter)
        elif kind == "load":
            self.openTaskManager.emit()
        elif kind == "awake":
            self.awakeToggled.emit()
        elif kind == "awake_drop":
            ar = self._awake_rect()
            self._awake_menu(self.mapToGlobal(QPoint(ar.x(), ar.bottom() + 2)))
        elif kind == "edit":
            self.kfocus = None
            self.toggle_edit()
        elif kind == "collapse" and self.edit_tiles:
            self.toggle_edit()
        elif kind == "collapse":
            self.collapsed = not self.collapsed
            self.collapsedChanged.emit(self.collapsed)
            self.hover = None
            self.relayout()
        elif kind == "tile":
            if not self.edit_tiles:
                self.tileClicked.emit(h[1])
        elif kind == "unpin":
            self.tiles = [t for t in self.tiles if t.id != h[1]]
            self.hover = None
            self.relayout()
        elif kind == "addtile":
            self._add_tile_menu()
        elif kind == "speaker":
            self.muteToggled.emit()
        elif kind == "sun":
            self.brightnessToggled.emit()
        elif kind == "mixchev":
            self.mixer_open = not self.mixer_open
            self.mixerToggled.emit(self.mixer_open)
            if self.mixer_open:
                self.make_room("mixer")
            self.hover = None
            self.relayout()
        elif kind == "sink":
            for s in self.mixer.get("sinks", []):
                s["default"] = s["name"] == h[1]
            self.update()
            self.sinkChosen.emit(h[1])
        elif kind == "appname":
            for a in self.mixer.get("apps", []):
                if a["id"] == h[1]:
                    a["muted"] = not a.get("muted")
            self.update()
            self.appMuteToggled.emit(h[1])
        elif kind in ("btbtn", "btdev"):
            dev = next((x for x in (self.bt or {}).get("devices", []) if x["path"] == h[1]), None)
            if dev is not None and self.bt_busy.get(h[1]) not in ("connect", "disconnect"):
                want = not dev.get("connected")
                self.bt_busy[h[1]] = "connect" if want else "disconnect"
                self.update()
                self.btDevice.emit(h[1], want)
        elif kind == "bton":
            self.btPower.emit(True)
        elif kind == "btpair":
            self.btPair.emit()
        elif kind == "manage":
            r = self._manage_rect()
            self.manageMenu.emit(self.mapToGlobal(r.bottomRight()) - QPoint(220, 0))
        elif kind == "media":
            self.mediaCommand.emit("Raise")
        elif kind in ("mprev", "mplay", "mnext"):
            m = self.media or {}
            if kind == "mplay" and m.get("can_play", True):
                m["status"] = "Paused" if m.get("status") == "Playing" else "Playing"
                self.update()
                self.mediaCommand.emit("PlayPause")
            elif kind == "mprev" and m.get("can_prev"):
                self.mediaCommand.emit("Previous")
            elif kind == "mnext" and m.get("can_next"):
                self.mediaCommand.emit("Next")

    def _drag_tile_to(self, tid, pos):
        """Move the dragged tile to the slot under the pointer (live reorder)."""
        rects = [(t, r) for t, r in self._tile_rects() if t is not None]
        best, bd = None, 10 ** 9
        for i, (t, r) in enumerate(rects):
            dd = (r.center() - pos).manhattanLength()
            if dd < bd:
                best, bd = i, dd
        cur = next((i for i, t in enumerate(self.tiles) if t.id == tid), None)
        if best is None or cur is None:
            return
        # rects are the SHOWN tiles; self.tiles also holds pinned tiles this PC lacks
        to = next(i for i, t in enumerate(self.tiles) if t is rects[best][0])
        if to == cur:
            return
        t = self.tiles.pop(cur)
        self.tiles.insert(to, t)
        self.update()

    def _add_tile_menu(self):
        m = QMenu(self)
        m.setStyleSheet(MENU_STYLE)
        for t in self.hidden_tiles():
            m.addAction(look.amp(t.title), lambda t=t: (self.tiles.append(t), self.relayout()))
        self._run_menu(m, QCursor.pos())

    def _run_menu(self, m, gpos):
        self._menu_open = True
        try:
            m.exec(gpos)
        finally:
            self._menu_open = False
            m.deleteLater()

    def wheelEvent(self, e):
        pos = e.position().toPoint()
        dy = e.angleDelta().y()
        h = self.hit(pos)
        step = 0.02 if dy > 0 else -0.02
        if self.view_rect().contains(pos):
            px = e.pixelDelta().y()
            self.scroll = int(self.scroll - (px if px else dy / 120 * WHEEL_STEP))
            self._clamp_scroll()
            self.hover = self.hit(pos)
            self.update()
        elif h in (("vol",), ("speaker",)) and self.volume:
            v = max(0.0, min(1.0, round((min(1.0, self.volume[0]) + step) * 100) / 100))
            self.volume = (v, self.volume[1])
            self.update()
            self.volumeChanged.emit(v)
        elif h in (("bri",), ("sun",)) and self.brightness is not None:
            b = max(0, min(100, self.brightness + (5 if dy > 0 else -5)))
            self.brightness = b
            self.update()
            self.brightnessChanged.emit(b)
        elif h and h[0] in ("appvol", "appname"):
            for a in self.mixer.get("apps", []):
                if a["id"] == h[1]:
                    a["volume"] = max(0.0, min(1.0, round((min(1.0, a["volume"]) + step) * 100) / 100))
                    self.appVolumeChanged.emit(h[1], a["volume"])
            self.update()

    # ------------------------------------------------------------------ keyboard
    def _select_step(self, step):
        cards = self.cards()
        if not cards:
            return
        uids = [r.entry["uid"] for r in cards]
        if self.sel in uids:
            i = max(0, min(len(uids) - 1, uids.index(self.sel) + step))
        else:
            i = len(uids) - 1 if step < 0 else 0     # Up starts at the newest (bottom)
        self.sel = uids[i]
        r = cards[i]
        vr = self.view_rect()
        y = self.list_top() + r.y
        if y < vr.top():
            self.scroll -= vr.top() - y + 4
        elif y + r.h > vr.bottom():
            self.scroll += y + r.h - vr.bottom() + 4
        self._clamp_scroll()
        self.update()

    def _set_filter(self, text):
        self.filter = text[:60]
        self.sel = None
        self.relayout()
        self.scroll = self._max_scroll()
        self.update()

    def focusNextPrevChild(self, nxt):
        return False                         # Tab reaches keyPressEvent (Edit link focus)

    def keyPressEvent(self, e):
        k = e.key()
        mods = e.modifiers()
        if k == Qt.Key.Key_Escape:
            if self.filter:
                self._set_filter("")
            else:
                self.dismiss()
            return
        if k == Qt.Key.Key_A and mods & Qt.KeyboardModifier.MetaModifier:
            self.dismiss()
            return
        if k == Qt.Key.Key_Delete:
            uid = self.sel if self.sel is not None else (
                self.hover[1] if self.hover and self.hover[0] in ("card", "close") else None)
            if uid is not None:
                if uid == self.sel:
                    self._select_step(-1 if self.cards() and self.cards()[-1].entry["uid"] == uid else 1)
                self.dismissEntry.emit(uid)
            return
        if self._forward_key(e):
            return
        if k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self._select_step(-1 if k == Qt.Key.Key_Up else 1)
            return
        if k in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            # Tab: the Edit link (or Done while editing) takes the keyboard focus; again = off
            self.kfocus = None if self.kfocus else "edit"
            self.update()
            return
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.kfocus == "edit":
            self.toggle_edit()
            self.update()
            return
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.sel is not None:
                self.activateEntry.emit(self.sel)
            elif self.filter.strip():
                self.searchPC.emit(self.filter)      # nothing chosen: NFUA Search takes the text
            return
        if k == Qt.Key.Key_Backspace:
            if self.filter:
                self._set_filter(self.filter[:-1])
            return
        if k in (Qt.Key.Key_PageDown, Qt.Key.Key_PageUp, Qt.Key.Key_Home, Qt.Key.Key_End):
            vh = self.view_rect().height()
            self.scroll = {Qt.Key.Key_PageDown: self.scroll + vh - 40, Qt.Key.Key_PageUp: self.scroll - vh + 40,
                           Qt.Key.Key_Home: 0, Qt.Key.Key_End: self._max_scroll()}[k]
            self._clamp_scroll()
            self.update()
            return
        text = e.text()
        if text and text.isprintable() and not (self.filter == "" and text.isspace()):
            self._set_filter(self.filter + text)
            return
        super().keyPressEvent(e)

    # Print is left out: Snip's own watcher (XInput2 raw) sees it through any grab, and a
    # replay would count as a second press
    _FORWARD_KEYS = {Qt.Key.Key_Pause, Qt.Key.Key_ScrollLock, Qt.Key.Key_Insert,
                     Qt.Key.Key_Menu, Qt.Key.Key_Calculator, Qt.Key.Key_Search, Qt.Key.Key_HomePage,
                     Qt.Key.Key_VolumeUp, Qt.Key.Key_VolumeDown, Qt.Key.Key_VolumeMute,
                     Qt.Key.Key_MediaPlay, Qt.Key.Key_MediaPause, Qt.Key.Key_MediaTogglePlayPause,
                     Qt.Key.Key_MediaNext, Qt.Key.Key_MediaPrevious, Qt.Key.Key_MediaStop}
    _MODIFIER_KEYS = {Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Meta,
                      Qt.Key.Key_Super_L, Qt.Key.Key_Super_R, Qt.Key.Key_AltGr, Qt.Key.Key_CapsLock,
                      Qt.Key.Key_NumLock, Qt.Key.Key_Hyper_L, Qt.Key.Key_Hyper_R}

    def _forward_key(self, e):
        """Global shortcuts while the panel is open.  The panel holds the keyboard (a popup),
        so passive grabs (Xfce's shortcut daemon) can't see keys.  A key the panel has no use
        for -- any combination with Ctrl, Alt or Super, F-keys, Insert, Pause, media keys --
        closes the panel (which releases the keyboard) and is replayed with XTest, so the real
        shortcut fires as if the panel had never been open.  Plain letters, arrows, Esc etc.
        stay with the panel.  (Taking keyboard focus without a grab instead was tried: X then
        drops the window manager's later focus changes, whose timestamps are older, so a
        clicked notification could no longer raise its app.)"""
        k = e.key()
        if k in self._MODIFIER_KEYS or e.isAutoRepeat():
            return False
        mods = e.modifiers()
        chord = mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier |
                        Qt.KeyboardModifier.MetaModifier)
        fkey = Qt.Key.Key_F1 <= k <= Qt.Key.Key_F35
        if k == Qt.Key.Key_Print:
            return False
        if not (chord or fkey or k in self._FORWARD_KEYS):
            return False
        code = e.nativeScanCode()
        if not code or QGuiApplication.platformName() == "offscreen":
            self.forwarded.emit(int(code))
            self.close()
            return True
        state = int(e.nativeModifiers())
        self.forwarded.emit(int(code))
        wh = self.windowHandle()
        if wh is not None:
            wh.setKeyboardGrabEnabled(False)  # let go of the keyboard first ...
        self.close()
        # ... and replay a moment later: Qt's ungrab travels on its own X connection, the
        # XTest replay on ours, and the server must have seen the ungrab first
        QTimer.singleShot(25, lambda: self._replay(code, state))
        return True

    @staticmethod
    def _replay(code, state):
        try:
            import xwin
            xwin.replay_key(code, state)
        except (OSError, AttributeError):
            pass

    # ------------------------------------------------------------------ menus
    @staticmethod
    def snooze_choices(now=None):
        """[(label, unix time)] for "Remind me"."""
        now = time.time() if now is None else now
        lt = time.localtime(now)
        tomorrow = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + 1, 9, 0, 0, 0, 0, -1))
        return [("In 10 minutes", now + 600), ("In 1 hour", now + 3600), ("Tomorrow at 9:00", tomorrow)]

    @staticmethod
    def focus_choices(now=None):
        now = time.time() if now is None else now
        lt = time.localtime(now)
        morning = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + (1 if lt.tm_hour >= 8 else 0), 8, 0, 0, 0, 0, -1))
        return [("For 30 minutes", now + 1800), ("For 1 hour", now + 3600), ("For 2 hours", now + 7200),
                ("Until 8:00", morning)]

    @staticmethod
    def awake_choices(now=None):
        now = time.time() if now is None else now
        return [("For 30 minutes", now + 1800), ("For 1 hour", now + 3600), ("Until turned off", 0.0)]

    def _awake_menu(self, gpos):
        m = QMenu(self)
        m.setStyleSheet(MENU_STYLE)
        for label, until in self.awake_choices():
            m.addAction(label, lambda u=until: self.awakeFor.emit(u))
        if self.awake:
            m.addSeparator()
            m.addAction("Turn off", lambda: self.awakeFor.emit(-1.0))
        self._run_menu(m, gpos)

    def _context(self, h, gpos):
        if not h:
            return
        if h[0] in ("awake", "awake_drop"):
            self._awake_menu(gpos)
            return
        m = QMenu(self)
        m.setStyleSheet(MENU_STYLE)
        if h[0] in ("card", "close", "btn", "chev", "link"):
            uid = h[1]
            r = self.row_for(uid)
            if r is None:
                return
            e = r.entry
            app = e.get("app") or r.key
            m.addAction("Dismiss", lambda: self.dismissEntry.emit(uid))
            sm = m.addMenu("Remind me")
            sm.setStyleSheet(MENU_STYLE)
            for label, t in self.snooze_choices():
                sm.addAction(label, lambda t=t: self.snoozeEntry.emit(uid, t))
            text = "\n".join(x for x in (e.get("summary") or "", e.get("body") or "") if x)
            m.addAction("Copy text", lambda: QGuiApplication.clipboard().setText(text))
            for url in (e.get("links") or [])[:5]:
                m.addAction(look.amp("Open " + crisp.elide(url.split("://", 1)[-1], F_BODY, 1.0, 260)),
                            lambda u=url: self.openLink.emit(u))
            m.addSeparator()
            self._app_items(m, r.key, app)
        elif h[0] in ("group", "gclose", "more"):
            key = h[1]
            g = next((r for r in self.rows if r.kind == "group" and r.key == key), None)
            self._app_items(m, key, g.app if g else key)
        elif h[0] == "tile":
            tid = h[1]
            t = next((t for t in self.tiles if t.id == tid), None)
            if tid == "dnd":
                for label, until in self.focus_choices():
                    m.addAction(label, lambda u=until: self.focusFor.emit(u))
                m.addSeparator()
            a = m.addAction("Go to Settings", lambda: self.tileSettings.emit(tid))
            a.setEnabled(bool(t and t.settings))
            m.addAction("Done editing" if self.edit_tiles else "Edit quick actions", self.toggle_edit)
        else:
            return
        self._run_menu(m, gpos)

    def _app_items(self, m, key, app):
        m.addAction(look.amp(f"Clear all from {app}"), lambda: self.dismissGroup.emit(key))
        a = m.addAction(look.amp(f"Deliver quietly from {app}"),
                        lambda: self.quietSource.emit(key, app, key not in self.quiet_keys))
        a.setCheckable(True)
        a.setChecked(key in self.quiet_keys)
        m.addAction(look.amp(f"Turn off all notifications for {app}"), lambda: self.muteSource.emit(key, app))


# ---------------------------------------------------------------------------- icons
_icon_cache = {}


def icon_pixmap(name, size, dpr):
    """Pixmap of an icon given as theme name, absolute path or file:// URL."""
    key = (name, size, dpr)
    pm = _icon_cache.get(key)
    if pm is not None:
        return pm
    pm = QPixmap()
    if name:
        path = name[7:] if name.startswith("file://") else name
        if path.startswith("/"):
            img = QImage(path)
            if not img.isNull():
                img = img.scaled(int(size * dpr), int(size * dpr), Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
                pm = QPixmap.fromImage(img)
                pm.setDevicePixelRatio(dpr)
        else:
            ic = QIcon.fromTheme(name)
            if not ic.isNull():
                pm = ic.pixmap(QSize(size, size), dpr)
    if len(_icon_cache) > 400:
        _icon_cache.clear()
    _icon_cache[key] = pm
    return pm


_desktop_icons = {}


def desktop_icon(entry):
    """Icon= of a .desktop file (by desktop-entry hint), '' if none."""
    if entry in _desktop_icons:
        return _desktop_icons[entry]
    icon = ""
    dirs = [os.path.expanduser("~/.local/share/applications"), "/usr/local/share/applications",
            "/usr/share/applications", "/var/lib/flatpak/exports/share/applications",
            "/var/lib/snapd/desktop/applications"]
    for dd in dirs:
        p = os.path.join(dd, entry if entry.endswith(".desktop") else entry + ".desktop")
        try:
            with open(p, errors="replace") as f:
                for line in f:
                    if line.startswith("Icon="):
                        icon = line[5:].strip()
                        break
        except OSError:
            continue
        if icon:
            break
    _desktop_icons[entry] = icon
    return icon
