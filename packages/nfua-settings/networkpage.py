"""Network & Internet > Status: the widget. Read-only; all reading happens in a worker thread
(netinfo.collect, every command with a time limit), the page is refreshed while it is open.
Every change goes to the Network Settings app (nfua-network, started through
nfua_common.apps.run_args): Properties of the connection (--properties NAME) and Status of the
adapter (--details IFACE) under each adapter; the page's links open its other pages."""
import os

from PyQt6.QtCore import QRect, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QHBoxLayout, QGridLayout, QLabel, QPushButton, QVBoxLayout, QWidget

import controls
import look
import netinfo
import storage
import store
import wire  # noqa: F401  (finds nfua-common)
from nfua_common import fmt
from look import K

REFRESH_MS = 10000
G_PC, G_NET, G_GLOBE = 0xE977, 0xE968, 0xE774

NOT_THERE = "Network Settings (nfua-network) is not installed."
_last = {"data": None}


def network_app(*args):
    """[command, *args] of the Network Settings app, or None when it is not installed."""
    from nfua_common import apps
    return apps.run_args("nfua-network", *args)
_threads = set()


class Reader(QThread):
    done = pyqtSignal(dict)

    def run(self):
        try:
            self.done.emit(netinfo.collect())
        except Exception as e:                        # never leave the page on "Reading…"
            self.done.emit({"host": "", "adapters": [], "internet": None, "status": "", "source": "",
                            "network": "", "shares": [], "error": "The network could not be read: %r" % (e,)})


class Diagram(QWidget):
    """This PC — network — Internet, as on the network status page. A link that is down is
    drawn grey with a red cross."""

    def __init__(self, host, network, lan, internet, kind=""):
        super().__init__()
        self.host, self.network, self.lan, self.internet = host, network, lan, internet
        self.kind = kind                              # the connected adapter's kind (netinfo: Ethernet / Wi-Fi)
        self.setFixedHeight(96)
        self.setMinimumWidth(460)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        xs = (60, 230, 400)
        icon_y, size = 6, 44
        for i, ok in ((0, self.lan), (1, self.internet)):
            x0, x1, y = xs[i] + size // 2 + 12, xs[i + 1] - size // 2 - 12, icon_y + size // 2
            p.setPen(QPen(QColor(K["s_text" if ok else "s_icon_off"]), 1))
            p.drawLine(x0, y, x1, y)
            if ok is False:
                p.setPen(QPen(QColor(K["s_bad"]), 2))
                mx = (x0 + x1) // 2
                p.drawLine(mx - 6, y - 6, mx + 6, y + 6)
                p.drawLine(mx - 6, y + 6, mx + 6, y - 6)
        names = (self.host, self.network or ("Not connected" if not self.lan else "Network"), "Internet")
        lit = (True, bool(self.lan), bool(self.internet) or (self.internet is None and bool(self.lan)))
        for x, code, name, on in zip(xs, (G_PC, G_NET, G_GLOBE), names, lit):
            colour = K["s_text" if on else "s_icon_off"]
            if code == G_NET:                         # the middle node follows the connection's type (user 2026-11-20)
                controls.draw_slot(p, self.net_slot(), x, icon_y + size / 2, size - 8, colour)
            else:
                controls.draw_symbol(p, code, x, icon_y + size / 2, size - 8, colour)
            f = self.font()
            f.setPixelSize(13)
            p.setFont(f)
            p.setPen(QColor(K["s_text" if on else "s_dim"]))
            p.drawText(QRect(x - 84, icon_y + size + 6, 168, 36),
                       int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap), name)

    def net_slot(self):
        return net_slot(self.kind, self.lan, self.internet)


def _have_slot(slot):
    """Does the shared library know this slot (newer slots arrive with library updates)?"""
    try:
        from nfua_common import assets
        assets.resolve(slot)
        return True
    except Exception:
        return False


def _first(*slots):
    for sl in slots:
        if _have_slot(sl):
            return sl
    return slots[-1]


def net_slot(kind, lan, internet=None):
    """The shared slot of the diagram's network node (the user's Tray-Net pictures, 2026-11-20): wired with Internet
    -> symbol.ethernet, wired without -> symbol.ethernet-warn, Wi-Fi -> symbol.wifi, nothing connected ->
    symbol.network-disconnected; while the library lacks a slot: symbol.ethernet / symbol.network."""
    if not lan:
        return _first("symbol.network-disconnected", "symbol.network")
    if kind == "Ethernet":
        return "symbol.ethernet" if internet is not False else _first("symbol.ethernet-warn", "symbol.ethernet")
    if kind == "Wi-Fi":
        return "symbol.wifi"
    return "symbol.network"


def adapter_rows(a):
    """[(key, label, text)] of one adapter, in the page's order."""
    rows = [("state", "State", a["state"])]
    if a["connection"]:
        rows.append(("connection", "Network", a["connection"]))
    if a["speed"]:
        rows.append(("speed", "Link speed", a["speed"]))
    rows.append(("ipv4", "IPv4 address", "\n".join(a["ipv4"]) or "None"))
    rows.append(("ipv6", "IPv6 address", "\n".join(a["ipv6"]) or "None"))
    if a["connected"] or a["gateway"]:
        rows.append(("gateway", "Default gateway", "\n".join(a["gateway"]) or "None"))
        rows.append(("dns", "DNS servers", "\n".join(a["dns"]) or "None"))
    rows.append(("mac", "Physical address (MAC)", a["mac"] or "Unknown"))
    if a["rx"] is not None and a["tx"] is not None and (a["rx"] or a["tx"]):
        rows.append(("usage", "Data since the start", "%s received   ·   %s sent" % (
            storage.human(a["rx"]), storage.human(a["tx"]))))
    return rows


class NetworkWidget(QWidget):
    updated = pyqtSignal()            # after each reading is drawn (tests wait on it)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.data = None
        self.reader = None
        self.labels = {}              # (adapter name, row key) -> value label
        self.share_labels = []
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(0)
        self.status = QLabel("Reading the network…")
        self.status.setObjectName("dim")
        self.lay.addWidget(self.status)
        self.body = None
        if _last["data"]:
            self.show_data(_last["data"])
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.read)
        self.timer.start(REFRESH_MS)
        QTimer.singleShot(0, self.read)

    # ---- reading (never in the GUI thread)
    def read(self):
        if self.reader is not None and self.reader.isRunning():
            return
        if not self.isVisible() and self.data is not None:
            return
        r = Reader()
        _threads.add(r)
        r.done.connect(self._got)
        r.finished.connect(lambda r=r: _threads.discard(r))
        self.reader = r
        r.start()

    def _got(self, data):
        _last["data"] = data
        self.show_data(data)

    # ---- drawing
    def _add(self, w, top=0):
        if top:
            self.blay.addSpacing(top)
        self.blay.addWidget(w)
        return w

    def _label(self, text, name=None, top=0, style=""):
        lab = QLabel(text)
        if name:
            lab.setObjectName(name)
        if style:
            look.styled(lab, style)
        lab.setWordWrap(True)
        controls.selectable(lab)
        return self._add(lab, top)

    def _adapter_buttons(self, a):
        """Under each adapter: Properties (the connection profile) and Status (the adapter), both in the
        Network Settings app (nfua-network); Settings itself edits nothing here."""
        row = QHBoxLayout()
        there = network_app() is not None
        for name, text, args in (("netprops-", "Properties", ["--properties", a["connection"] or a["name"]]),
                                 ("netdetails-", "Status", ["--details", a["name"]])):
            b = QPushButton(text)
            b.setObjectName(name + a["name"])
            b.setEnabled(there)
            b.setToolTip(("nfua-network " + " ".join(args)) if there else NOT_THERE)
            b.clicked.connect(lambda _c=False, args=args: self.open_app(args))
            row.addWidget(b)
        row.addStretch(1)
        self.blay.addSpacing(8)
        self.blay.addLayout(row)

    def open_app(self, args):
        argv = network_app(*args)
        if not argv or not store.spawn(argv):
            self.status.setText(NOT_THERE if not argv else "Network Settings could not be started.")
            self.status.setObjectName("err")
            self.status.setVisible(True)

    def show_data(self, data):
        self.data = data
        if self.body is not None:
            self.body.setParent(None)
            self.body.deleteLater()
        self.body = QWidget()
        self.body.setObjectName("pagebody")
        self.blay = QVBoxLayout(self.body)
        self.blay.setContentsMargins(0, 0, 0, 0)
        self.blay.setSpacing(2)
        self.labels, self.share_labels = {}, []
        if data.get("error"):
            self._label(data["error"], "err")
        self._label("Network status", "header", 6)
        lan = any(a["connected"] for a in data["adapters"])
        up = [a for a in data["adapters"] if a["connected"]]
        self.diagram = Diagram(data["host"] or "This PC", data["network"], lan, data["internet"],
                               kind=up[0]["kind"] if up else "")
        self._add(self.diagram, 14)
        self.headline = self._label(data["status"] or "Unknown", "err" if data["internet"] is False else None, 6,
                                    "" if data["internet"] is False else "font-size:17px; font-weight:600;")
        if data["internet"] is False:
            self.headline.setStyleSheet("font-size:17px; font-weight:600;")
        if not data["adapters"] and not data.get("error"):
            self._label("No network adapter was found.", "dim", 10)
        for a in data["adapters"]:
            self._label("%s (%s)" % (a["kind"], a["name"]), None, 26, "font-size:17px; font-weight:600;")
            if a["product"]:
                self._label(a["product"], "dim")
            grid = QGridLayout()
            grid.setContentsMargins(0, 6, 0, 0)
            grid.setHorizontalSpacing(18)
            grid.setVerticalSpacing(5)
            grid.setColumnMinimumWidth(0, 190)
            grid.setColumnStretch(1, 1)
            for r, (key, label, text) in enumerate(adapter_rows(a)):
                name = QLabel(label)
                name.setObjectName("dim")
                grid.addWidget(name, r, 0, Qt.AlignmentFlag.AlignTop)
                val = QLabel(text)
                controls.selectable(val)
                look.styled(val, "font-size:14px;" + (
                    " color:%(s_dim)s;" if (key == "state" and not a["connected"]) else ""))
                grid.addWidget(val, r, 1)
                self.labels[(a["name"], key)] = val
            self.blay.addLayout(grid)
            self._adapter_buttons(a)
        self._label("Network shares", "header", 26)
        if not data["shares"]:
            self._label("No network shares are listed in /etc/fstab.", "dim")
        for s in data["shares"]:
            state = ("Connected" if s["reachable"] else "Not reachable") if s["mounted"] else "Not mounted"
            lab = self._label("%s   ·   %s   ·   %s" % (s["name"], s["source"], state),
                              "err" if (s["mounted"] and not s["reachable"]) else None, 4,
                              "" if (s["mounted"] and not s["reachable"]) else "font-size:14px;")
            self.share_labels.append(lab)
        self.storage_link = QPushButton("Sizes and free space: open Storage")
        self.storage_link.setObjectName("link")
        self.storage_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self.storage_link.clicked.connect(lambda: self.win.open_page("storage"))
        self.blay.addSpacing(6)
        self.blay.addWidget(self.storage_link, 0, Qt.AlignmentFlag.AlignLeft)
        self._label("IP settings are changed through NetworkManager (your password; the old profile is saved first). "
                    "Nothing else here connects, disconnects or changes an adapter, proxy or VPN. "
                    "Read from %s and /sys/class/net; every command has a time limit of %s seconds."
                    % (data["source"] or "nmcli / ip", fmt.num(netinfo.CMD_TIMEOUT)), "stored", 18)
        self.lay.addWidget(self.body)
        self.status.setText("Updated %s   ·   refreshes every %d seconds while this page is open"
                            % (fmt.time(long=True), REFRESH_MS // 1000))
        self.updated.emit()
