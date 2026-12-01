"""Colours, fonts, style sheet and icons (house rules: dark / light from the shell's theme file, fonts by role,
icons by slot). Model A: Qt scales; every length here is in logical pixels."""
import os

from PyQt6.QtCore import QSize
from PyQt6.QtGui import QFont, QIcon, QPixmap

from nfua_common import fonts, theme

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SLOTS = os.path.join(ROOT, "assets", "slots.json")

OWN = {
    "dark": {"page": "#202020", "page_text": "#ffffff", "nav": "#2b2b2b", "nav_sel": "#3a3a3a", "nav_bar": "#0078d7",
             "card": "#2b2b2b", "card_hover": "#323232", "title": "#ffffff", "dim": "#a0a0a0", "red": "#e81123",
             "red_bg": "#3a2023", "red_line": "#e81123", "yellow": "#f7b500", "yellow_bg": "#3a3220", "green": "#3fae49",
             "error_text": "#ff6b6b", "warn_text": "#f7c948", "tile_sel": "#1f3b57", "tile_sel_line": "#2e6aa3",
             "switch_off": "#777777", "switch_on": theme.DARK["accent"], "link": "#4cc2ff", "line_soft": "#3a3a3a",
             "field_bad": "#e81123", "count_bg": "#4a1c1f"},
    "light": {"page": "#ffffff", "page_text": "#000000", "nav": "#f2f2f2", "nav_sel": "#e1e1e1", "nav_bar": "#0067c0",
              "card": "#f7f7f7", "card_hover": "#ededed", "title": "#000000", "dim": "#5c5c5c", "red": "#c50f1f",
              "red_bg": "#fdf1f1", "red_line": "#d70f1f", "yellow": "#9d5d00", "yellow_bg": "#fff8e5", "green": "#107c10",
              "error_text": "#c50f1f", "warn_text": "#8a5300", "tile_sel": "#cce8ff", "tile_sel_line": "#99d1ff",
              "switch_off": "#5c5c5c", "switch_on": theme.LIGHT["accent"], "link": "#0067c0", "line_soft": "#e5e5e5",
              "field_bad": "#c50f1f", "count_bg": "#fde7e9"},
}
MODE = {"now": "dark"}
def amp(text):
    """Dynamic text (network names, connection names, user names, errors) for a plain QLabel / button / menu
    title: "&" doubled, so the shell's access-key style never eats it (an SSID "Cafe & Bar" stays as it is)."""
    return str(text if text is not None else "").replace("&", "&&")


GENERATION = [0]          # bumped on every look change: widgets that cache pictures compare it
C = {}


def use(mode):
    mode = "light" if mode == "light" else "dark"
    MODE["now"] = mode
    C.clear()
    C.update(theme.LIGHT if mode == "light" else theme.DARK)
    C.update(OWN[mode])
    GENERATION[0] += 1
    return C


use("dark")


def family():
    return fonts.family("ui") or ""


def font(pt=9, bold=False):
    f = QFont(family())
    f.setPointSizeF(pt)
    f.setBold(bold)
    return f


def qss():
    from nfua_common.qt import marks
    base = theme.style_sheet(font=family(), font_pt=9, light=MODE["now"] == "light", indicators=True,
                             **marks.for_sheet(C, theme.METRICS["indicator"]))
    return base + """
QMainWindow, QDialog { background:%(dialog)s; color:%(text)s; }
QWidget#page, QScrollArea#pageScroll, QWidget#pageInner { background:%(page)s; color:%(page_text)s; }
QWidget#nav { background:%(nav)s; }
QListWidget#navList { background:%(nav)s; border:none; color:%(text)s; outline:none; }
QListWidget#navList::item { padding:6px 10px; border-left:3px solid transparent; }
QListWidget#navList::item:selected { background:%(nav_sel)s; color:%(text)s; border-left:3px solid %(nav_bar)s; }
QListWidget#navList::item:hover:!selected { background:%(card_hover)s; }
/* tick rows: Qt does not grow a row for its box (15 px): 4 px above and below = 8 px between boxes */
QListWidget#items::item { padding:4px 4px; }
QListWidget#items::indicator { margin-left:2px; }
/* a selected row keeps its tick box visible: the tiles' soft selection, not the accent the ticked box is filled with */
QListWidget#items::item:selected { background:%(tile_sel)s; color:%(text)s; border:1px solid %(tile_sel_line)s; padding:3px 3px; }
QLabel#pageTitle { font-size:20pt; color:%(title)s; }
QLabel#sectionTitle { font-size:12pt; font-weight:bold; color:%(title)s; }
QLabel#dim, QLabel#hint { color:%(dim)s; }
QLabel#bigState { font-size:13pt; color:%(title)s; }
QLabel#fieldError { color:%(error_text)s; }
QLabel#fieldWarn { color:%(warn_text)s; }
QLabel#link { color:%(link)s; }
QPushButton#linkButton { border:none; background:transparent; color:%(link)s; text-align:left; padding:2px 0; }
QPushButton#linkButton:hover { text-decoration:underline; }
QPushButton#linkButton:disabled { color:%(text_disabled)s; }
QFrame#card { background:%(card)s; border:1px solid %(line_soft)s; }
QFrame#card QLabel, QListWidget#wifiList QLabel, QFrame#redBox QLabel, QFrame#yellowBox QLabel { color:%(text)s;
    background:transparent; }
QFrame#card QLabel#dim, QListWidget#wifiList QLabel#dim, QFrame#redBox QLabel#dim, QFrame#yellowBox QLabel#dim { color:%(dim)s; }
QListWidget#wifiList QLabel#fieldError { color:%(error_text)s; }
QFrame#redBox QLabel#redHead { color:%(red)s; }
QFrame#redBox QLabel#pwNote { color:%(text)s; font-weight:bold; }
QFrame#yellowBox QLabel#yellowHead { color:%(yellow)s; }
QMenuBar { background:%(dialog)s; color:%(text)s; border-bottom:1px solid %(line_soft)s; }
QMenuBar::item { background:transparent; padding:2px 8px; }
QMenuBar::item:selected { background:%(button_hover)s; }
QFrame#card:hover { background:%(card_hover)s; }
QFrame#redBox { background:%(red_bg)s; border:1px solid %(red_line)s; }
QFrame#yellowBox { background:%(yellow_bg)s; border:1px solid %(yellow)s; }
QLabel#redHead { color:%(red)s; font-weight:bold; font-size:11pt; }
QLabel#yellowHead { color:%(yellow)s; font-weight:bold; font-size:11pt; }
QLineEdit[bad="true"] { border:1px solid %(field_bad)s; }
QListWidget#tiles, QTreeWidget#details, QListWidget#wifiList, QTreeWidget#props, QListWidget#items,
QListWidget#addrList, QTreeWidget#checks { background:%(list)s; color:%(text)s; border:1px solid %(list_border)s; }
QListWidget#tiles::item:selected, QListWidget#wifiList::item:selected { background:%(tile_sel)s; color:%(text)s;
    border:1px solid %(tile_sel_line)s; }
QToolBar { background:%(dialog)s; border:none; border-bottom:1px solid %(line_soft)s; spacing:2px; }
QToolButton { background:transparent; color:%(text)s; border:1px solid transparent; padding:3px 6px; }
QToolButton:hover { background:%(button_hover)s; border:1px solid %(button_border_hover)s; }
QToolButton:disabled { color:%(text_disabled)s; }
QGroupBox { border:1px solid %(line_soft)s; margin-top:8px; padding-top:6px; }
QGroupBox::title { subcontrol-origin:margin; left:8px; padding:0 3px; }
QTabWidget::pane { border:1px solid %(border)s; top:-1px; }
QTabBar::tab { background:%(dialog)s; color:%(text)s; border:1px solid %(border)s; border-bottom:none; padding:3px 8px;
    margin-right:-1px; margin-top:2px; }
QTabBar::tab:selected { background:%(page)s; margin-top:0; }
QLabel#countdown { font-size:12pt; font-weight:bold; color:%(title)s; }
""" % C


_manifest = {}


def manifest():
    if "m" not in _manifest:
        from nfua_common import assets
        _manifest["m"] = assets.load(SLOTS)
    return _manifest["m"]


def pixmap(slot, size, colour=None, ratio=None):
    """A slot's picture at SIZE logical pixels; colour: a theme role or #rrggbb (tinted slots)."""
    from nfua_common.qt import assets as qa
    from PyQt6.QtWidgets import QApplication
    if ratio is None:
        app = QApplication.instance()
        ratio = app.devicePixelRatio() if app else 1.0
    try:
        r = manifest().resolve(slot, size)
    except KeyError:
        return QPixmap()
    if colour and colour in C and not colour.startswith("#"):
        colour = C[colour]
    return qa.pixmap(r, size, colour, ratio, which="apps")


def icon(slot, colour=None, sizes=None):
    ic = QIcon()
    for z in sizes or manifest().slot(slot)["sizes"]:
        pm = pixmap(slot, z, colour)
        if not pm.isNull():
            ic.addPixmap(pm)
    return ic


ACTIVATED = 100
NO_INTERNET = (1, 2, 3)            # NM connectivity none / portal (sign-in page) / limited; 0 = unknown, 4 = full


def device_connectivity(dev):
    """The better of the device's IPv4 / IPv6 connectivity as NetworkManager reads it (0 = unknown)."""
    return max(int(dev.get("ip4_connectivity") or 0), int(dev.get("ip6_connectivity") or 0))


def no_internet(dev, connectivity=None):
    """True for a connected device whose network does not reach the Internet (an unknown check is no warning).
    CONNECTIVITY: the value to judge (the Status page passes NM's overall one), default the device's own."""
    if dev.get("disabled") or dev["state"] != ACTIVATED:
        return False
    c = device_connectivity(dev) if connectivity is None else connectivity
    return c in NO_INTERNET


def adapter_slot(dev, connectivity=None):
    """The slot of an adapter's picture (Network Connections tiles, Ethernet page, Status card, Properties):
    wired: cable out or disabled -> adapter-ethernet-off, connected without Internet -> adapter-ethernet-warn,
    else adapter-ethernet; Wi-Fi: off / disabled -> adapter-wifi-off, connected without Internet ->
    adapter-wifi-warn, else adapter-wifi (the user's Tray-Net pictures, 2026-11-20)."""
    k = dev["kind"]
    if k == "ethernet":
        if dev.get("disabled") or not dev.get("carrier"):
            return "network.adapter-ethernet-off"
        return "network.adapter-ethernet-warn" if no_internet(dev, connectivity) else "network.adapter-ethernet"
    if k == "wifi":
        if dev.get("disabled") or dev["state"] <= 20:
            return "network.adapter-wifi-off"
        return "network.adapter-wifi-warn" if no_internet(dev, connectivity) else "network.adapter-wifi"
    if k in ("tun", "wireguard", "vpn", "ip-tunnel"):
        return "network.adapter-vpn"
    return "network.adapter-other"


def device_bars(dev):
    """0-4 bars of a Wi-Fi device's network in use (4 when it is not known)."""
    for n in dev.get("networks") or ():
        if n.get("connected"):
            return int(n.get("bars", 4))
    ap = dev.get("active_ap")
    for a in dev.get("aps") or ():
        if ap and a.get("path") == ap:
            return int(a.get("bars", 4))
    return 4


def link_slot(dev, connectivity=None):
    """The Status page's middle node by the primary connection's kind and state (as Settings' diagram): nothing
    connected -> status-link (disconnected); wired -> adapter-ethernet / adapter-ethernet-warn; Wi-Fi ->
    wifi-N / wifi-N-warn by its bars; any other kind -> its adapter slot."""
    if dev is None or dev.get("disabled") or dev["state"] != ACTIVATED:
        return "network.status-link"
    if dev["kind"] == "ethernet":
        return "network.adapter-ethernet-warn" if no_internet(dev, connectivity) else "network.adapter-ethernet"
    if dev["kind"] == "wifi":
        n = max(0, min(4, device_bars(dev)))
        return "network.wifi-%d-warn" % n if no_internet(dev, connectivity) else "network.wifi-%d" % n
    return adapter_slot(dev, connectivity)


def wifi_slot(bars, security="open"):
    """A Wi-Fi list row's picture: wifi-N, or the set's wifi-N-lock picture for a secured network."""
    n = max(0, min(4, int(bars)))
    return "network.wifi-%d" % n if security in ("open", "owe") else "network.wifi-%d-lock" % n


def size(w, h):
    return QSize(w, h)


