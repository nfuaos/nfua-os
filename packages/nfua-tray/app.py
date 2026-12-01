"""The tray settings window: "Select which icons appear on the taskbar".

The shell's Settings look (the Explorer's colours), hard-pixel text in the UI font of
nfua_common.fonts (crisp.py).  Everything is painted by hand so the text stays 1:1 in device
pixels.  Changes go to the taskbar's tray at once.
"""

import os
import sys

import queue
import threading

from PyQt6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QMessageBox, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

import traycore
from crisp import draw_text, text_width
from nfua_common import fonts

HERE = os.path.dirname(os.path.abspath(__file__))
ICON_CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "nfua", "tray", "icons")

# Every colour of the window, one value per look. The look follows the shell-wide dark / light mode
# (the shell's theme.json, key "shell"; contract ../notes/theme-mode.md): no file =
# dark = the look this window always had. Painters read the C_* names when they paint, so a
# change of the look repaints an open window at once (restyle below).
LOOKS = {
    #                    dark        light
    "bg":               ("#202020", "#ffffff"),     # the window
    "card":             ("#2b2b2b", "#f2f2f2"),     # boxes, choice fields, the choice list
    "text":             ("#ffffff", "#000000"),
    "dim":              ("#a6a6a6", "#5f5f5f"),     # second lines, hints
    "dim2":             ("#6e6e6e", "#6b6b6b"),     # locked / unavailable
    "line":             ("#3a3a3a", "#d0d0d0"),
    "hover":            ("#333333", "#e0e0e0"),     # icon under the pointer
    "accent":           ("#0078d7", "#0067c0"),     # a little darker when light: white on it stays readable
    "accent_hover":     ("#1a8ae6", "#005a9e"),     # a switch that is on, under the pointer
    "on_accent":        ("#ffffff", "#ffffff"),     # the knob of a switch that is on
    "knob":             ("#cccccc", "#333333"),     # a switch that is off
    "drop":             ("#1a3d5c", "#cce4f7"),     # the strip an icon is dragged over
    "popup_edge":       ("#767676", "#999999"),
    "popup_hover":      ("#414141", "#dadada"),
    "field_hover":      ("#3a3a3a", "#e6e6e6"),     # a choice field under the pointer
    "field_edge":       ("#555555", "#999999"),
    "field_edge_hover": ("#9a9a9a", "#666666"),
    "scroll_bg":        ("#171717", "#f0f0f0"),
    "scroll_handle":    ("#4d4d4d", "#c1c1c1"),
    "scroll_hover":     ("#7a7a7a", "#a6a6a6"),
}
WHICH = "shell"
MODE = "dark"


def colours(mode):
    """The table of one look: {role: "#rrggbb"}."""
    return {k: v[1 if mode == "light" else 0] for k, v in LOOKS.items()}


def restyle(table=None, mode="dark"):
    """The ONE place that applies a look: the C_* colours the painters read and the windows'
    style sheets. System and fallback icons are drawn directly from NFUA glyphs in C_TEXT."""
    global MODE
    MODE = "light" if mode == "light" else "dark"
    for k, v in (table or colours(MODE)).items():
        globals()["C_" + k.upper()] = QColor(v)
    for w in (QApplication.topLevelWidgets() if QApplication.instance() is not None else []):
        if isinstance(w, Window):
            w.relook()


# set by restyle(): one QColor per role of LOOKS
C_BG = C_CARD = C_TEXT = C_DIM = C_DIM2 = C_LINE = C_HOVER = C_ACCENT = C_ACCENT_HOVER = C_ON_ACCENT = None
C_KNOB = C_DROP = C_POPUP_EDGE = C_POPUP_HOVER = C_FIELD_HOVER = C_FIELD_EDGE = C_FIELD_EDGE_HOVER = C_SCROLL_BG = C_SCROLL_HANDLE = C_SCROLL_HOVER = None
restyle()                                      # the dark look before the first window is built

APP_CHOICES = [("show", "Show on the taskbar"), ("notify", "Show in the overflow ^")]
XFCE_SYS_CHOICES = [("show", "On (the taskbar reloads)"), ("off", "Off (the taskbar reloads)")]
TASKBAR_SYS_CHOICES = [("show", "On"), ("off", "Off")]    # nfua-taskbar: the bar rebuilds itself at once

def style():
    c = colours(MODE)
    return """
QWidget { background:%(bg)s; color:%(text)s; }
QScrollArea { border:none; }
QScrollBar:vertical { background:%(scroll_bg)s; width:17px; margin:0; }
QScrollBar::handle:vertical { background:%(scroll_handle)s; min-height:24px; margin:0 1px; }
QScrollBar::handle:hover { background:%(scroll_hover)s; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:%(scroll_bg)s; }
""" % c


def font(px, bold=False):
    f = QFont(fonts.family("ui"))                  # the UI font by its role, never a fixed name
    f.setPixelSize(px)
    f.setBold(bold)
    f.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
    return f


F_TITLE = font(22)
F_HEAD = font(15, True)
F_TEXT = font(12)
F_SMALL = font(11)


# ------------------------------------------------------------------ icons
def screen_ratio():
    """The device pixel ratio of the primary screen (1.0 without one): theme icons are asked at
    the size they are really drawn, never at a fixed 2x."""
    scr = QGuiApplication.primaryScreen() if QGuiApplication.instance() is not None else None
    try:
        return float(scr.devicePixelRatio()) if scr is not None else 1.0
    except (AttributeError, RuntimeError):
        return 1.0


APP_ICONS_DIR = os.path.join(HERE, "icons")
APP_ICON_SIZES = (16, 22, 24, 32, 48, 64, 128, 256, 512)
APP_SVG = os.path.join(APP_ICONS_DIR, "nfua-tray.svg")
SYSTEM_SLOTS = {
    "symbol.ethernet": "symbol.ethernet",
    "symbol.volume-3": "symbol.volume-3",
    "symbol.keyboard": "symbol.keyboard",
    "symbol.date-time": "symbol.date-time",
    "symbol.brightness": "symbol.brightness",
    "symbol.battery": "symbol.battery",
    "nfua:actioncenter": "nfua:actioncenter",
    "network-wired": "symbol.ethernet",
    "audio-volume-high": "symbol.volume-3",
    "input-keyboard": "symbol.keyboard",
    "preferences-system-time": "symbol.date-time",
    "weather-clear": "symbol.brightness",
    "battery-full": "symbol.battery",
    "preferences-desktop-notification": "nfua:actioncenter",
}


def _user_override_pixmap(slot_id, size, colour=None, ratio=1.0):
    """Resolve a user-assigned override from ~/.config/nfua/shell/icons.json if present."""
    try:
        from nfua_common import assets
        from nfua_common.qt import assets as qassets
        choice = assets.user_choices().get(slot_id)
        if not choice:
            return None
        dev = max(1, int(round(size * ratio)))
        tint = bool(choice.get("tint", False))
        for cand in assets.source_candidates(choice["source"]):
            fp = assets.find_in_source(cand, dev, tint)
            if fp:
                r = assets.Resolved(slot_id, "file", "user", path=fp, tint=tint, size=size)
                pm = qassets.pixmap(r, size, colour=colour, ratio=ratio, which=WHICH)
                if not pm.isNull():
                    return pm
    except Exception:
        pass
    return None


def app_icon():
    """Window and launcher icon for Notification Area Icons (never relies on external icon themes)."""
    ic = QIcon()
    try:
        from nfua_common.qt import svgpaint
    except Exception:
        svgpaint = None
    svg_data = None
    for s in APP_ICON_SIZES:
        pm = _user_override_pixmap("tray.app", s)
        if pm is None:
            png_path = os.path.join(APP_ICONS_DIR, "nfua-tray-%d.png" % s)
            if os.path.isfile(png_path):
                loaded = QPixmap(png_path)
                if not loaded.isNull():
                    pm = loaded
        if pm is None and svgpaint is not None and os.path.isfile(APP_SVG):
            if svg_data is None:
                try:
                    with open(APP_SVG, "rb") as f:
                        svg_data = f.read()
                except OSError:
                    svg_data = b""
            if svg_data:
                img = svgpaint.render(svg_data, s)
                if img is not None and not img.isNull():
                    pm = QPixmap.fromImage(img)
        if pm is not None and not pm.isNull():
            ic.addPixmap(pm)
    if ic.isNull() and os.path.isfile(APP_SVG):
        ic = QIcon(APP_SVG)
    return ic


def _drawn_actioncenter(size, colour, ratio=1.0):
    """Unified 16 px monochrome Action Center bubble (1.5 px logical stroke, snapped H/V lines)."""
    dev = max(1, int(round(size * ratio)))
    pm = QPixmap(dev, dev)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    sc = dev / 16.0
    p.scale(sc, sc)
    pen = QPen(QColor(colour), 1.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    # Bubble body with bottom-right tail inside 16x16 logical box
    path = QPainterPath()
    path.moveTo(2.75, 2.5)
    path.lineTo(13.25, 2.5)
    path.quadTo(14.25, 2.5, 14.25, 3.5)
    path.lineTo(14.25, 10.5)
    path.quadTo(14.25, 11.5, 13.25, 11.5)
    path.lineTo(11.75, 11.5)
    path.lineTo(11.75, 13.75)
    path.lineTo(9.0, 11.5)
    path.lineTo(2.75, 11.5)
    path.quadTo(1.75, 11.5, 1.75, 10.5)
    path.lineTo(1.75, 3.5)
    path.quadTo(1.75, 2.5, 2.75, 2.5)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(4.5, 5.75), QPointF(11.5, 5.75))
    p.drawLine(QPointF(4.5, 8.25), QPointF(9.5, 8.25))
    p.end()
    pm.setDevicePixelRatio(ratio)
    return pm


def _drawn_generic_app(size, colour, ratio=1.0):
    """Crisp 16 px monochrome generic-app glyph when no icon asset resolves."""
    dev = max(1, int(round(size * ratio)))
    pm = QPixmap(dev, dev)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    sc = dev / 16.0
    p.scale(sc, sc)
    pen = QPen(QColor(colour), 1.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(2.0, 2.5, 12.0, 11.0), 1.75, 1.75)
    p.drawLine(QPointF(2.0, 5.75), QPointF(14.0, 5.75))
    p.end()
    pm.setDevicePixelRatio(ratio)
    return pm


def _slot_pixmap(slot_id, size, colour, ratio):
    try:
        from nfua_common import assets
        from nfua_common.qt import assets as qassets
        r = assets.resolve(slot_id, size)
        if r.kind != "none":
            pm = qassets.pixmap(r, size, colour=colour, ratio=ratio, which=WHICH)
            if not pm.isNull():
                return pm
    except Exception:
        pass
    return None


def _system_pixmap(name, size=32):
    ratio = screen_ratio()
    colour = C_TEXT.name()
    slot_id = SYSTEM_SLOTS.get(name)
    if slot_id == "nfua:actioncenter":
        return _user_override_pixmap("symbol.alert", size, colour=colour, ratio=ratio) or _drawn_actioncenter(
            size, colour, ratio)
    if slot_id:
        pm = _slot_pixmap(slot_id, size, colour, ratio)
        if pm is not None:
            return pm
    return None


def _pixmap_from_sni(pm):
    w, h, d = pm
    rgba = bytearray(len(d))
    rgba[0::4] = d[1::4]
    rgba[1::4] = d[2::4]
    rgba[2::4] = d[3::4]
    rgba[3::4] = d[0::4]
    img = QImage(bytes(rgba), w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
    return QPixmap.fromImage(img)


def item_icon(item, size=32):
    """QPixmap for a list item: system NFUA glyph / live SNI pixmap -> hicolor/desktop -> cache -> NFUA app fallback."""
    if item.get("system"):
        pm = _system_pixmap(item.get("icon"), size)
        if pm is not None and not pm.isNull():
            return pm
    pm = None
    if item.get("pixmap"):
        pm = _pixmap_from_sni(item["pixmap"])
        try:
            os.makedirs(ICON_CACHE, exist_ok=True)
            pm.save(os.path.join(ICON_CACHE, _safe(item["id"]) + ".png"))
        except OSError:
            pass
    for name in (item.get("icon"), item.get("desktop_icon")):
        if pm is None and name:
            if os.path.isabs(name) and os.path.exists(name):
                pm = QPixmap(name)
            else:
                if item.get("icon_path"):
                    for ext in (".png", ".svg", ""):
                        p = os.path.join(item["icon_path"], name + ext)
                        if os.path.exists(p):
                            pm = QPixmap(p)
                            if not pm.isNull():
                                break
                            pm = None
                if pm is None:
                    ic = QIcon.fromTheme(name)
                    if not ic.isNull():
                        pm = ic.pixmap(QSize(size, size), screen_ratio())
                if pm is None:
                    for ext in (".png", ".svg"):
                        p = os.path.join("/usr/share/pixmaps", name + ext)
                        if os.path.exists(p):
                            pm = QPixmap(p)
                            if not pm.isNull():
                                break
                            pm = None
    if pm is None:
        p = os.path.join(ICON_CACHE, _safe(item["id"]) + ".png")
        if os.path.exists(p):
            pm = QPixmap(p)
    if pm is None or pm.isNull():
        ratio = screen_ratio()
        colour = C_TEXT.name()
        pm = _slot_pixmap("symbol.app", size, colour, ratio) or _drawn_generic_app(size, colour, ratio)
    return pm


def _safe(s):
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in s)[:80] or "_"


# ------------------------------------------------------------------ data
class Loader(QObject):
    """Everything the window asks other programs, off the window's thread: the tray layout (the
    taskbar's Status hook or xfce4-panel), the list of tray items, and each item's properties,
    every item in a thread of its own, so one slow program holds up nothing but its own row. The
    answers come back as signals (delivered in the window's thread). A question still waiting for
    its answer is not asked again. Changes are written by one more thread, one after the other."""
    state = pyqtSignal(object)            # the tray layout, or None
    item = pyqtSignal(str, object)        # watcher entry, its properties or None
    entries = pyqtSignal(object)          # the watcher entries registered now
    wrote = pyqtSignal(str)               # "" or why a change could not be made

    def __init__(self, parent=None):
        super().__init__(parent)
        self.busy = set()                 # "state", "entries" and the entries being asked
        self._jobs = None

    def _run(self, key, work):
        if key in self.busy:
            return
        self.busy.add(key)
        threading.Thread(target=work, daemon=True, name="nfua-tray " + key[:40]).start()

    def refresh(self):
        def state():
            try:
                st = traycore.tray_state()
            except Exception:  # noqa: BLE001
                st = None
            self.state.emit(st)

        def entries():
            self.entries.emit(traycore.registered_items())
        self._run("state", state)
        self._run("entries", entries)

    def ask(self, entry):
        self._run(entry, lambda: self.item.emit(entry, traycore.sni_props(entry, timeout=5000)))

    def write(self, work):
        """Run work() (a change of the tray) after the ones already waiting."""
        if self._jobs is None:
            self._jobs = queue.Queue()

            def loop():
                while True:
                    job = self._jobs.get()
                    try:
                        job()
                        self.wrote.emit("")
                    except Exception as e:  # noqa: BLE001
                        self.wrote.emit(f"Couldn't change the tray: {e}")
            threading.Thread(target=loop, daemon=True, name="nfua-tray writer").start()
        self._jobs.put(work)


def collect(st=None, live=None):
    """(st, app items, system-icon items) for the lists, from the tray layout `st` (None = not
    known), the saved records and `live` (Id -> properties of the items that have answered).
    Asks no other program: it runs in the window's thread."""
    cfg = traycore.load_config()
    live = live or {}
    # the icons the tray shows right now (the taskbar's own list): it also hosts old-style XEmbed
    # icons, which are no StatusNotifier items and so never answer as one (the Event Viewer
    # watcher's alert icon is one when it started before the tray was up)
    on_tray = set((st or {}).get("running") or ())
    xembed = dict((st or {}).get("xembed") or {})
    apps = []
    for sid, a in cfg["apps"].items():
        if not sid:
            continue
        p = live.get(sid, {})
        here = sid in on_tray
        if not p and not here and traycore.app_gone(a):
            continue                      # removed program
        desktop_icon = a.get("desktop_icon")
        if not (p and p.get("IconPixmap")) and not a.get("icon") and not desktop_icon:
            desktop_icon = traycore.desktop_icon_for(sid)     # its menu / autostart entry by the same name
        apps.append({"id": sid, "title": a.get("title") or sid, "sub": a.get("desktop_name") or a.get("desktop") or
                     os.path.basename(a.get("exe", "")) or "", "icon": a.get("icon"), "icon_path": a.get("icon_path"),
                     "desktop_icon": desktop_icon, "desktop": a.get("desktop"),
                     "pixmap": traycore.best_pixmap(p.get("IconPixmap"), 64) if p else None,
                     "running": bool(p) or here,
                     "active": p.get("Status") in ("Active", "NeedsAttention") if p else here,
                     "choice": traycore.choice_of(st, sid) if st else "auto", "system": False})
    xfce = bool(st and st.get("kind") == "xfce")
    if xfce:
        # XFCE's own list of known icons (also the bar order), incl. XEmbed ones ("legacy:<name>"),
        # and every icon on the tray now that has no record yet
        have = {a["id"] for a in apps}
        known = list(st["known"]) + sorted(x for x in on_tray if x not in st["known"])
        for kid in known:
            if kid in have:
                continue
            name = kid[7:] if kid.startswith("legacy:") else kid
            did = name if traycore.safe_id(name) and traycore.find_desktop(name) else None
            de = traycore.read_desktop(traycore.find_desktop(did)) if did else {}
            old_style = kid.startswith("legacy:") or kid in xembed
            apps.append({"id": kid, "title": de.get("Name") or xembed.get(kid) or name,
                         "sub": "old-style tray icon" if old_style else (did or ""),
                         "icon": de.get("Icon") or name, "icon_path": None, "desktop_icon": None, "desktop": did,
                         "pixmap": None, "running": kid in on_tray, "active": True,
                         "choice": traycore.choice_of(st, kid), "system": False})
        pos = {k: i for i, k in enumerate(st["known"])}
        apps.sort(key=lambda x: (not x["running"] and x["id"] not in pos, pos.get(x["id"], 1e9), x["title"].lower()))
    else:
        apps.sort(key=lambda x: (not x["running"], x["title"].lower()))
    sysi = []
    present = set(st["extra"]) if st else set()
    icons = traycore.system_icons_for(st)
    for pid, (name, icon) in icons.items():
        sysi.append({"id": pid, "title": name, "sub": "", "icon": icon, "system": True,
                     "running": pid in present, "active": True,
                     "choice": traycore.choice_of(st, pid, system=True) if st else "auto"})
    order = {k: i for i, k in enumerate(icons)}
    sysi.sort(key=lambda x: (x["choice"] == "off", order[x["id"]]))
    return st, apps, sysi


def on_bar(item):
    c = item["choice"]
    return c == "show" or (c == "auto" and item.get("active") and item.get("running"))


# ------------------------------------------------------------------ widgets
class Toggle(QWidget):
    """A toggle switch with a label: [■—] On."""
    toggled = pyqtSignal(bool)

    def __init__(self, text, parent=None):
        super().__init__(parent)
        self.text = text
        self.on = False
        self.hover = False
        self.setFixedHeight(64)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

    def set_on(self, on):
        self.on = bool(on)
        self.update()

    def enterEvent(self, e):
        self.hover = True
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.on = not self.on
            self.update()
            self.toggled.emit(self.on)

    def paintEvent(self, ev):
        p = QPainter(self)
        draw_text(p, QRect(0, 0, self.width(), 26), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                  self.text, C_TEXT, F_TEXT)
        r = QRectF(0.5, 32.5, 40, 19)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(C_ACCENT_HOVER if self.hover else C_ACCENT)
            p.drawRoundedRect(r, 9.5, 9.5)
            p.setBrush(C_ON_ACCENT)
            p.drawEllipse(QPointF(r.right() - 9.5, r.center().y()), 5, 5)
        else:
            p.setPen(QPen(C_TEXT if self.hover else C_KNOB, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 9, 9)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(C_TEXT if self.hover else C_KNOB)
            p.drawEllipse(QPointF(r.left() + 9.5, r.center().y()), 5, 5)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        draw_text(p, QRect(52, 30, 80, 24), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                  "On" if self.on else "Off", C_TEXT, F_TEXT)


class Strips(QWidget):
    """Two boxes, "Taskbar" and "Overflow ^", with the app icons; drag an icon from one to the
    other to show or hide it (as dragging on the tray itself does)."""
    moved = pyqtSignal(str, str)          # id, "show" | "notify"
    placed = pyqtSignal(str, list)        # id, new taskbar order (only where the tray keeps an order: XFCE)
    reorder = False
    CELL = 36

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []
        self.pix = {}
        self.drag = None                  # (item, offset, pos)
        self.press = None
        self.hover_id = None
        self.setMouseTracking(True)
        # the height follows the width (more rows when narrow): never a fixed height, so a box with
        # several rows of icons is never cut off (heightForWidth + a minimum kept up to date)
        pol = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        pol.setHeightForWidth(True)
        self.setSizePolicy(pol)

    def set_items(self, items, pix):
        self.items = [i for i in items if i["running"] or i["choice"] != "auto"]
        self.pix = pix
        self._fit()
        self.update()

    def _boxes(self):
        w = self.width()
        half = (w - 16) // 2
        return QRect(0, 24, half, self._box_h()), QRect(half + 16, 24, w - half - 16, self._box_h())

    def _per_row(self, width=None):
        w = self.width() if width is None else width
        return max(1, ((w - 16) // 2 - 12) // self.CELL)

    def _box_h(self, width=None):
        bar = sum(1 for i in self.items if on_bar(i))
        n = max(bar, len(self.items) - bar, 1)
        per = self._per_row(width)
        rows = (n + per - 1) // per
        return 12 + rows * self.CELL

    def needed_height(self, width=None):
        """The height that shows every row of both boxes at this width."""
        return 24 + self._box_h(width) + 4

    def _fit(self):
        h = self.needed_height()
        if self.minimumHeight() != h:
            self.setMinimumHeight(h)          # the layout grows (or shrinks) the widget to it
        self.updateGeometry()

    def sizeHint(self):
        return QSize(520, self.needed_height())

    def minimumSizeHint(self):
        return QSize(120, self.needed_height())

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self.needed_height(w)

    def resizeEvent(self, e):
        self._fit()

    def _cells(self):
        tb, ov = self._boxes()
        out = []
        for box, group in ((tb, [i for i in self.items if on_bar(i)]), (ov, [i for i in self.items if not on_bar(i)])):
            for n, it in enumerate(group):
                r, c = divmod(n, self._per_row())
                out.append((it, QRect(box.x() + 6 + c * self.CELL, box.y() + 6 + r * self.CELL, self.CELL, self.CELL)))
        return out

    def _hit(self, pos):
        for it, rc in self._cells():
            if rc.contains(pos):
                return it
        return None

    def paintEvent(self, ev):
        p = QPainter(self)
        tb, ov = self._boxes()
        for box, label in ((tb, "Taskbar"), (ov, "Overflow ^")):
            draw_text(p, QRect(box.x(), 0, box.width(), 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                      label, C_DIM, F_SMALL)
            target = self.drag and box.contains(self.drag[2])
            p.fillRect(box, C_DROP if target else C_CARD)
        for it, rc in self._cells():
            if self.drag and self.drag[0] is it:
                continue
            if it["id"] == self.hover_id:
                p.fillRect(rc.adjusted(2, 2, -2, -2), C_HOVER)
            self._icon(p, it, rc.center())
        if self.drag:
            self._icon(p, self.drag[0], self.drag[2])

    def _icon(self, p, it, center):
        pm = self.pix.get(it["id"])
        if pm is None:
            return
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        r = QRectF(center.x() - 12, center.y() - 12, 24, 24)
        if not it["running"]:
            p.setOpacity(0.45)
        p.drawPixmap(r, pm, QRectF(pm.rect()))
        p.setOpacity(1.0)

    def mousePressEvent(self, e):
        it = self._hit(e.position().toPoint())
        if it and e.button() == Qt.MouseButton.LeftButton:
            self.press = (it, e.position().toPoint())

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        if self.press and not self.drag and (pos - self.press[1]).manhattanLength() > 4:
            self.drag = (self.press[0], QPoint(), pos)
        if self.drag:
            self.drag = (self.drag[0], self.drag[1], pos)
            self.update()
            return
        it = self._hit(pos)
        hid = it["id"] if it else None
        if hid != self.hover_id:
            self.hover_id = hid
            self.setToolTip(it["title"] if it else "")
            self.update()

    def _drop_index(self, it, pos):
        """Index in the taskbar order where ``pos`` falls (the dragged icon left out)."""
        bar = [(x, rc) for x, rc in self._cells() if on_bar(x) and x is not it]
        for n, (x, rc) in enumerate(bar):
            if pos.y() < rc.top() or (pos.y() < rc.bottom() and pos.x() < rc.center().x()):
                return n
        return len(bar)

    def mouseReleaseEvent(self, e):
        if self.drag:
            it, _, pos = self.drag
            tb, ov = self._boxes()
            if tb.contains(pos) and self.reorder:
                bar = [x["id"] for x, _ in self._cells() if on_bar(x) and x is not it]
                bar.insert(self._drop_index(it, pos), it["id"])
                self.placed.emit(it["id"], bar)
            elif tb.contains(pos) and not on_bar(it):
                self.moved.emit(it["id"], "show")
            elif ov.contains(pos) and on_bar(it):
                self.moved.emit(it["id"], "notify")
        self.drag = None
        self.press = None
        self.update()

    def leaveEvent(self, e):
        self.hover_id = None
        self.update()


def popup_spot(field, size, area):
    """Top-left (QPoint) of a drop-down list of SIZE for the choice FIELD (both in screen
    coordinates): under the field, above it when there is no room below, always inside AREA
    (the screen's free area), never over its edges."""
    w, h = size.width(), size.height()
    x = max(area.left(), min(field.left(), area.right() + 1 - w))
    if field.bottom() + 1 + h <= area.bottom() + 1:
        y = field.bottom() + 1
    elif field.top() - h >= area.top():
        y = field.top() - h
    else:
        y = max(area.top(), area.bottom() + 1 - h)
    return QPoint(x, y)


def confirm(parent, title, text):
    """Yes / No question (No is the default). Tests replace it."""
    box = QMessageBox(QMessageBox.Icon.Question, title, text,
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    return box.exec() == QMessageBox.StandardButton.Yes


class ChoicePopup(QWidget):
    """The drop-down list of a choice field, painted crisp."""
    chosen = pyqtSignal(str)
    ROW = 36

    def __init__(self, choices, current, disabled=(), parent=None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.choices = choices
        self.current = current
        self.disabled = set(disabled)
        self.hover = None
        self.setMouseTracking(True)
        w = max(text_width(t, F_TEXT, self) for _, t in choices) + 44
        self.resize(int(max(w, 220)), self.ROW * len(choices) + 2)

    def _row(self, y):
        i = (y - 1) // self.ROW
        return i if 0 <= i < len(self.choices) else None

    def mouseMoveEvent(self, e):
        h = self._row(int(e.position().y()))
        if h != self.hover:
            self.hover = h
            self.update()

    def mouseReleaseEvent(self, e):
        h = self._row(int(e.position().y()))
        if h is not None and self.choices[h][0] not in self.disabled:
            self.chosen.emit(self.choices[h][0])
            self.close()
        elif not self.rect().contains(e.position().toPoint()):
            self.close()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), C_CARD)
        p.setPen(C_POPUP_EDGE)
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        for i, (key, text) in enumerate(self.choices):
            r = QRect(1, 1 + i * self.ROW, self.width() - 2, self.ROW)
            dis = key in self.disabled
            if i == self.hover and not dis:
                p.fillRect(r, C_POPUP_HOVER)
            if key == self.current:
                p.fillRect(QRect(r.x() + 4, r.y() + 10, 3, r.height() - 20), C_ACCENT)
            draw_text(p, r.adjusted(16, 0, -8, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                      text, C_DIM2 if dis else C_TEXT, F_TEXT)


class ItemList(QWidget):
    """Rows: icon, name, small app name, and a drop-down with the choice."""
    choose = pyqtSignal(str, str)         # id, choice
    forget = pyqtSignal(str)
    ROW = 56

    def __init__(self, choices, parent=None):
        super().__init__(parent)
        self.choices = choices
        self.items = []
        self.pix = {}
        self.hover = None
        self.popup = None
        self.setMouseTracking(True)

    def set_items(self, items, pix):
        self.items = items
        self.pix = pix
        self.setFixedHeight(max(1, len(items)) * self.ROW)
        self.update()

    def _combo(self, i):
        w = 250
        return QRect(self.width() - w, i * self.ROW + 10, w, self.ROW - 20)

    def _label(self, it):
        if it["choice"] == "auto":
            return "Not set"
        for k, t in self.choices:
            if k == it["choice"]:
                return t
        return it["choice"]

    def paintEvent(self, ev):
        p = QPainter(self)
        if not self.items:
            draw_text(p, self.rect(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                      "Nothing here yet.", C_DIM, F_TEXT)
            return
        for i, it in enumerate(self.items):
            y = i * self.ROW
            pm = self.pix.get(it["id"])
            if pm is not None:
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                if not it["running"] and not it.get("system"):
                    p.setOpacity(0.5)
                p.drawPixmap(QRectF(0, y + 12, 32, 32), pm, QRectF(pm.rect()))
                p.setOpacity(1.0)
            tw = self.width() - 250 - 56
            draw_text(p, QRect(48, y + 9, tw, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                      it["title"], C_TEXT, F_TEXT)
            sub = it.get("sub") or ""
            if it.get("locked"):
                sub = "Managed by another setting"
            elif not it.get("system") and not it["running"]:
                sub = (sub + " — " if sub else "") + "not running"
            if sub:
                draw_text(p, QRect(48, y + 29, tw, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                          sub, C_DIM, F_SMALL)
            cr = self._combo(i)
            hov = self.hover == i and not it.get("locked")
            p.fillRect(cr, C_FIELD_HOVER if hov else C_CARD)
            p.setPen(C_FIELD_EDGE_HOVER if hov else C_FIELD_EDGE)
            p.drawRect(cr.adjusted(0, 0, -1, -1))
            draw_text(p, cr.adjusted(10, 0, -28, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                      self._label(it), C_DIM2 if it.get("locked") else C_TEXT, F_TEXT)
            # chevron
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(QPen(C_DIM, 1.4))
            cx, cy = cr.right() - 15, cr.center().y()
            p.drawPolyline([QPointF(cx - 4, cy - 2), QPointF(cx, cy + 2), QPointF(cx + 4, cy - 2)])
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)

    def _row_at(self, y):
        i = int(y) // self.ROW
        return i if 0 <= i < len(self.items) else None

    def mouseMoveEvent(self, e):
        i = self._row_at(e.position().y())
        if i is not None and not self._combo(i).contains(e.position().toPoint()):
            i = None
        if i != self.hover:
            self.hover = i
            self.setCursor(Qt.CursorShape.PointingHandCursor if i is not None else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        self.hover = None
        self.update()

    def mouseReleaseEvent(self, e):
        i = self._row_at(e.position().y())
        if i is None:
            return
        it = self.items[i]
        if e.button() == Qt.MouseButton.RightButton and not it.get("system") and not it["running"]:
            # forgetting is not undone by anything here: ask first (No is the default)
            if confirm(self.window(), "Forget this icon?",
                       '"%s" is not running. Forget its icon? It leaves this list until the app shows '
                       'an icon in the tray again.' % it["title"]):
                self.forget.emit(it["id"])
            return
        if e.button() != Qt.MouseButton.LeftButton or it.get("locked"):
            return
        cr = self._combo(i)
        if not cr.contains(e.position().toPoint()):
            return
        pop = ChoicePopup(self.choices, it["choice"], [], self)
        pop.chosen.connect(lambda c, iid=it["id"]: self.choose.emit(iid, c))
        field = QRect(self.mapToGlobal(cr.topLeft()), cr.size())
        scr = QGuiApplication.screenAt(field.center()) or self.screen() or QGuiApplication.primaryScreen()
        area = scr.availableGeometry() if scr is not None else QRect(field.left(), field.bottom(), 4096, 4096)
        pop.move(popup_spot(field, pop.size(), area))
        pop.show()
        self.popup = pop


def fit_size(w, h, screen=None, share=0.9):
    """(w, h) logical px, made smaller where the screen's free area is less than w / h over
    `share` (a 1080p or small laptop screen); on the 4K screen at 200 % it stays w x h."""
    scr = screen or QApplication.primaryScreen()
    if scr is None:
        return w, h
    area = scr.availableGeometry()
    return max(320, min(w, int(area.width() * share))), max(240, min(h, int(area.height() * share)))


PLACE_KEY = "main"


def places_file():
    """The window's place and size: windows.json beside the tray's own records (so a test's
    own records folder holds it too)."""
    return os.path.join(traycore.CONF_DIR, "windows.json")


def remember_place(window, default):
    """nfua_common.qt.winstate.remember with this app's own places file: the last place and
    size come back; a first open is DEFAULT (w, h) centred on the screen under the pointer, the
    whole frame inside the work area (the library's fit after the window manager framed it).
    Before this the window was only resized, and the window manager put it where it liked
    (in a corner, glued to the screen edge)."""
    from nfua_common import config, winstate
    from nfua_common.qt import winstate as qws
    path = places_file()
    stored = config.read(path).get(PLACE_KEY)
    applied = bool(stored) and qws.restore(window, stored)
    if not applied:
        qws.place_default(window, default)
    tracker = qws.NormalTracker(window)
    if applied and winstate.parse(stored):
        tracker.set((window.x(), window.y(), window.width(), window.height()))
    return qws.Remembered(window, path, PLACE_KEY, tracker, replace_broken=True, first_open=not applied)


class Window(QWidget):
    def __init__(self, load=True):
        """load=False: no question to any other program (tests that bring their own data)."""
        super().__init__()
        self.live = {}                    # Id -> properties of the items that have answered
        self.entry_id = {}                # watcher entry -> Id
        self.asked = False                # the tray layout has been answered at least once
        self.loader = Loader(self) if load else None
        self._rebuild_due = False
        self._writing = 0                 # changes handed to the writer and not yet done
        self._stale = False               # a layout read is under way that began before the last change
        self.error_write = ""
        self.setWindowTitle("Select which icons appear on the taskbar")
        self.setWindowIcon(app_icon())
        self.setStyleSheet(style())
        self.saver = remember_place(self, fit_size(720, 860))
        self.state = None
        self.apps = []
        self.sysi = []
        self.pix = {}
        self.error = ""

        sa = QScrollArea(self)
        sa.setWidgetResizable(True)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(32, 24, 32, 32)
        lay.setSpacing(8)
        self.title = Heading("Select which icons appear on the taskbar", F_TITLE, 40)
        lay.addWidget(self.title)
        self.note = Heading("", F_SMALL, 20, "dim")
        lay.addWidget(self.note)
        self.show_all = Toggle("Put new icons in the overflow ^")
        self.show_all.toggled.connect(self.on_show_all)
        lay.addWidget(self.show_all)
        self.drag_head = Heading("Drag icons between the taskbar and the overflow", F_HEAD, 34)
        lay.addWidget(self.drag_head)
        self.strips = Strips()
        self.strips.moved.connect(self.on_choose)
        self.strips.placed.connect(self.on_place)
        lay.addWidget(self.strips)
        lay.addSpacing(12)
        lay.addWidget(Heading("App icons", F_HEAD, 34))
        lay.addWidget(Heading("New apps go to the overflow ^.  Right-click an app that isn't running to forget it.",
                              F_SMALL, 20, "dim"))
        self.app_list = ItemList(APP_CHOICES)
        self.app_list.choose.connect(self.on_choose)
        self.app_list.forget.connect(self.on_forget)
        lay.addWidget(self.app_list)
        lay.addSpacing(12)
        lay.addWidget(Heading("System icons", F_HEAD, 34))
        self.sys_list = ItemList(TASKBAR_SYS_CHOICES)
        self.sys_list.choose.connect(self.on_choose)
        lay.addWidget(self.sys_list)
        lay.addStretch(1)
        sa.setWidget(body)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(sa)
        self.reload()                     # at once, from the saved records: the window never waits
        self.timer = QTimer(self)
        if self.loader is not None:
            self.loader.state.connect(self._got_state)
            self.loader.entries.connect(self._got_entries)
            self.loader.item.connect(self._got_item)
            self.loader.wrote.connect(self._wrote)
            self.loader.refresh()
            self.timer.timeout.connect(self.loader.refresh)
            self.timer.start(2500)

    # ---- answers of the loader (all in the window's thread)
    def _soon(self):
        if not self._rebuild_due:
            self._rebuild_due = True
            QTimer.singleShot(0, self.reload)

    def _got_state(self, st):
        self.loader.busy.discard("state")
        if self._stale or self._writing:  # read before a change was written: ask again instead
            self._stale = False
            if not self._writing:
                self.loader.refresh()
            return
        self.asked = True
        if st != self.state or self.note.text != self._note_text():
            self.state = st
            self._soon()

    def _got_entries(self, entries):
        self.loader.busy.discard("entries")
        for gone in [e for e in self.entry_id if e not in entries]:
            self.live.pop(self.entry_id.pop(gone), None)
            self._soon()
        for e in entries:
            self.loader.ask(e)            # (one still waiting for its answer is not asked twice)

    def _got_item(self, entry, props):
        self.loader.busy.discard(entry)
        if not props or not props.get("Id"):
            return
        sid = props["Id"]
        old = self.live.get(sid)
        self.entry_id[entry] = sid
        self.live[sid] = props
        if old is None or any(old.get(k) != props.get(k) for k in ("Title", "Status", "IconName", "IconPixmap", "ToolTip")):
            try:
                cfg = traycore.load_config()
                traycore.record(cfg, props)
                traycore.save_config(cfg)
            except OSError:
                pass
            self.pix.pop((sid, True), None)
            self._soon()

    def _wrote(self, error):
        if error:
            self.error_write = error
        self._writing -= 1
        self._stale = "state" in self.loader.busy
        self.loader.refresh()
        self._soon()

    def _note_text(self):
        if getattr(self, "error_write", ""):
            return self.error_write
        if self.asked and not (self.state and self.state.get("live")):
            return "The panel isn't running: showing the saved settings, changes are off until it is back."
        return ""

    def _change(self, optimistic, work):
        """A change of the tray: shown in the lists at once (`optimistic` edits a copy of the
        layout), written by the loader's writer thread, then the layout is read again."""
        self.error_write = ""
        self._writing += 1
        st = dict(self.state)
        optimistic(st)
        self.state = st
        self.loader.write(work)
        self.reload()

    def relook(self):
        """The look changed: new style sheet, and the icons again (they come from the icon theme
        of the look). The lists, the scroll position and an open choice list stay."""
        self.setStyleSheet(style())
        self.pix = {}
        self.reload()
        for w in self.findChildren(QWidget):
            w.update()

    def reload(self):
        """Build the lists again from what is known now. Asks no other program."""
        self._rebuild_due = False
        try:
            self.state, self.apps, self.sysi = collect(self.state, self.live)
            self.error = self._note_text() if self.loader is not None else ""
        except Exception as e:  # noqa: BLE001
            self.error = f"Couldn't read the tray: {e}"
        for it in self.apps + self.sysi:
            key = (it["id"], bool(it.get("pixmap")))
            if key not in self.pix:
                self.pix[key] = item_icon(it)
        pix = {it["id"]: self.pix[(it["id"], bool(it.get("pixmap")))] for it in self.apps + self.sysi}
        self.note.set_text(self.error)
        if self.state:
            self.show_all.set_on(self.state["hideNew"])
        self.strips.reorder = bool(self.state)
        self.strips.set_items(self.apps, pix)
        own_bar = bool(self.state and self.state.get("backend") == "nfua-taskbar")
        self.sys_list.choices = TASKBAR_SYS_CHOICES if own_bar else XFCE_SYS_CHOICES
        self.drag_head.set_text("Drag icons between the taskbar and the overflow"
                                " (and along the taskbar to reorder them)")
        self.app_list.set_items(self.apps, pix)
        self.sys_list.set_items(self.sysi, pix)

    def _live(self):
        return self.state and self.state.get("live")

    @staticmethod
    def _apply(st, ch):
        """The layout as it will be after tray_write(**ch) (shown at once, before the answer)."""
        if "shown" in ch:
            st["shown"] = list(ch["shown"])
            st["hidden"] = [x for x in ch.get("hidden", st["hidden"]) if x not in st["shown"]]
        elif "hidden" in ch:
            st["hidden"] = list(ch["hidden"])
            st["shown"] = [x for x in st["shown"] if x not in st["hidden"]]
        if "order" in ch:
            st["known"] = list(ch["order"]) + [x for x in st["known"] if x not in ch["order"]]
        for k in ("hideNew", "extra"):
            if k in ch:
                st[k] = ch[k]

    def on_show_all(self, on):
        if not self._live():
            self.reload()
            return
        st = self.state
        self._change(lambda s: self._apply(s, {"hideNew": on}), lambda: traycore.tray_write(st, hideNew=on))

    def on_place(self, iid, bar_order):
        """Icon dropped on the taskbar box at a position = show it + new bar order."""
        if not self._live():
            self.reload()
            return
        st = self.state
        ch = traycore.set_choice(st, iid, "show")
        ch["order"] = bar_order
        self._change(lambda s: self._apply(s, ch), lambda: traycore.tray_write(st, **ch))

    def on_choose(self, iid, choice, system=None):
        if system is None:
            system = iid in traycore.system_icons_for(self.state)
        if not self._live():
            self.reload()
            return
        st = self.state
        ch = traycore.set_choice(st, iid, choice, system=system)
        if not ch:
            self.reload()
            return

        def work():
            if traycore.tray_write(st, **ch) is True:
                import xfcetray
                xfcetray.reload_panel()           # xfce4-panel reads its plugins at start only
        self._change(lambda s: self._apply(s, ch), work)

    def on_forget(self, iid):
        cfg = traycore.load_config()
        cfg["apps"].pop(iid, None)
        traycore.save_config(cfg)
        if self._live():
            st = self.state
            ch = {}
            if iid in st["shown"]:
                ch["shown"] = [x for x in st["shown"] if x != iid]
            if iid in st["hidden"]:
                ch["hidden"] = [x for x in st["hidden"] if x != iid]
            if ch:
                self._change(lambda s: self._apply(s, ch), lambda: traycore.tray_write(st, **ch))
                return
        self.reload()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close()


class Heading(QWidget):
    def __init__(self, text, f, h, color="text"):        # color: a role of LOOKS, read when painting
        super().__init__()
        self.text = text
        self.f = f
        self.color = color
        self.setFixedHeight(h)

    def set_text(self, t):
        self.text = t
        self.setVisible(bool(t))
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        draw_text(p, self.rect(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text, globals()["C_" + self.color.upper()], self.f)


def main(argv):
    app = QApplication(argv)
    app.setApplicationName("nfua-tray")
    app.setDesktopFileName("nfua-tray")
    import traycore
    traycore.lib()
    from nfua_common.qt import mode as qmode
    # the look now and after every change of the shell-wide file (a file watcher, no timer)
    qmode.follow(app, restyle, which=WHICH, set_palette=False, colours=colours)
    w = Window()
    w.show()
    rc = app.exec()
    # leave without taking Qt apart (nfua_common README "Leaving without a crash at exit");
    # every change was applied and saved when it was made, nothing is left to write here
    from nfua_common.qt import leave
    return leave.leave(rc)
