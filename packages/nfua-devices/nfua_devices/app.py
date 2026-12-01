"""The Devices and Printers window (PyQt6). Started by run.py with Qt's own scaling turned off
(model B): every size is a classic desktop size x the session scale (Look.px).

Top: the address row (title, Refresh, Search box), the command bar (Add a device, Add a
printer, then the commands of the selected tile, Device Manager on the right). Middle: the
groups Devices, Printers, Unspecified (click a header to fold it), one picture per device;
the Printers group says when printing is off ("Turn on printing"; "Turn off printing" on its
header line while it is on); "Found on the network" lists printers announced by DNS-SD / ipp-usb
that have no queue yet (one click Add). Phones and cameras offer Import photos and videos and
Open. Bottom:
the details pane of the selected tile and the status bar. Follows the shell's "apps" dark /
light mode live. Changes only by the user's click (actions.perform in a worker thread)."""

import os
import subprocess
import threading

from PyQt6 import sip
from PyQt6.QtCore import QObject, QPoint, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QKeySequence, QPainter, QPixmap, QShortcut
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPushButton,
                             QScrollArea, QSizePolicy, QStyledItemDelegate, QVBoxLayout, QWidget)

from nfua_common import assets, cli, config, instance, restart, scale, theme
from nfua_common.qt import accesskeys, crash, crisp, leave, marks, widgets
from nfua_common.qt import assets as qassets
from nfua_common.qt import mode as qmode
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

from nfua_devices import APP, TITLE, actions, model, notify, peers, wire

SOCK = instance.socket_path(APP)
ROLE = Qt.ItemDataRole.UserRole
KEYS = {"refresh": cli.Action("read every device again")}
MANIFEST = assets.load(os.path.join(wire.REPO, "assets", "slots.json"))

# ------------------------------------------------------------------ colours (dark / light)
OVERRIDES = {
    "dark": {"content": "#191919", "bar_bg": "#2b2b2b", "bar_line": "#3d3d3d", "group": "#9cc7ff",
             "group_line": "#3d3d3d", "tile_hover": "#262626", "tile_hover_line": "#3a3a3a",
             "tile_sel": "#264f78", "tile_sel_line": "#3d6e9e", "tile_text": "#ffffff", "pane": "#202020",
             "pane_line": "#3d3d3d", "label_dim": "#a0a0a0", "banner": "#3a3220", "banner_line": "#6b5a2a"},
    "light": {"content": "#ffffff", "bar_bg": "#f5f6f7", "bar_line": "#dadbdc", "group": "#1e3287",
              "group_line": "#e2e2e2", "tile_hover": "#f2f8fd", "tile_hover_line": "#e1eef9",
              "tile_sel": "#cce8ff", "tile_sel_line": "#99d1ff", "tile_text": "#000000", "pane": "#f0f4f9",
              "pane_line": "#d9d9d9", "label_dim": "#5a5a5a", "banner": "#fff4ce", "banner_line": "#e6d28c"},
}
MODE = {"now": "dark"}
C = {}


def table(mode):
    return dict(theme.LIGHT if mode == "light" else theme.DARK, **OVERRIDES[mode])


def use(mode):
    MODE["now"] = "light" if mode == "light" else "dark"
    C.clear()
    C.update(table(MODE["now"]))
    return C


use("dark")


def state_file():
    return config.path(APP, "state.json")


# ------------------------------------------------------------------ look
class Look:
    def __init__(self, s):
        self.s = float(s or 1.0)

    def px(self, v):
        return int(round(v * self.s))

    def font(self, size=12, bold=False):
        return crisp.px_font(self.px(size), bold=bold)

    def qss(self):
        px = self.px
        m = theme.scaled(self.s)
        base = theme.style_sheet(font=None, light=MODE["now"] == "light", scale=self.s,
                                 metrics={"scrollbar": 17}, indicators=True,
                                 **marks.for_sheet(C, m["indicator"]))
        d = dict(C, px1=max(1, px(1)), p2=px(2), p4=px(4), p6=px(6), p8=px(8), p12=px(12), h=px(26),
                 field_h=px(22))
        return base + """
QMainWindow, QWidget#central { background:%(window)s; }
QWidget#address { background:%(window)s; }
QLabel#crumb { color:%(text)s; }
QLineEdit#search { min-height:%(field_h)dpx; }
QWidget#bar { background:%(bar_bg)s; border-bottom:%(px1)dpx solid %(bar_line)s; }
QPushButton#cmd { background:transparent; border:%(px1)dpx solid transparent; color:%(text)s;
    padding:%(p2)dpx %(p8)dpx; min-height:%(h)dpx; }
QPushButton#cmd:hover { background:%(hover)s; border-color:%(button_border_hover)s; }
QPushButton#cmd:pressed { background:%(pressed)s; }
QScrollArea#body, QWidget#groups { background:%(content)s; border:none; }
QPushButton#group { background:transparent; border:none; color:%(group)s; text-align:left;
    padding:%(p4)dpx %(p4)dpx; }
QPushButton#group:hover { color:%(link)s; }
QFrame#groupline { background:%(group_line)s; border:none; max-height:%(px1)dpx; min-height:%(px1)dpx; }
QListWidget#tiles { background:%(content)s; border:none; outline:0; color:%(tile_text)s; }
QWidget#banner { background:%(banner)s; border:%(px1)dpx solid %(banner_line)s; }
QLabel#bannertext { color:%(text)s; }
QWidget#pane { background:%(pane)s; border-top:%(px1)dpx solid %(pane_line)s; }
QLabel#panename { color:%(text)s; }
QLabel#panekey { color:%(label_dim)s; }
QLabel#paneval { color:%(text)s; }
QLabel#empty { color:%(text_dim)s; }
QStatusBar { background:%(window)s; color:%(text)s; }
""" % d


# ------------------------------------------------------------------ pictures by slot
class Pictures:
    """Tile pictures by slot, with the small marks (default printer, needs attention)."""

    def __init__(self):
        self.cache = {}

    def get(self, slot, size, default=False, problem=False):
        key = (slot, size, default, problem, MODE["now"])
        if key in self.cache:
            return self.cache[key]
        pm = qassets.pixmap(MANIFEST.resolve(slot, size), size, colour=C["text"])
        if pm.isNull():
            pm = QPixmap(size, size)
            pm.fill(Qt.GlobalColor.transparent)
        if default or problem:
            out = QPixmap(pm.size())
            out.fill(Qt.GlobalColor.transparent)
            p = QPainter(out)
            p.drawPixmap(0, 0, pm)
            mark = max(8, size // 3)
            ms = "devices.overlay.default" if default else "devices.overlay.problem"
            colour = "#16a34a" if default else "#e8a400"
            mp = qassets.pixmap(MANIFEST.resolve(ms, mark), mark, colour=colour)
            if not mp.isNull():
                p.drawPixmap(0, size - mark, mp)
            p.end()
            pm = out
        self.cache[key] = pm
        return pm


# ------------------------------------------------------------------ the groups
class TileDelegate(QStyledItemDelegate):
    def __init__(self, look, pics, parent=None):
        super().__init__(parent)
        self.look, self.pics = look, pics

    def sizeHint(self, opt, idx):
        return QSize(self.look.px(110), self.look.px(112))

    def paint(self, p, opt, idx):
        from PyQt6.QtWidgets import QStyle
        t = idx.data(ROLE)
        px = self.look.px
        r = opt.rect.adjusted(px(2), px(2), -px(2), -px(2))
        sel = bool(opt.state & QStyle.StateFlag.State_Selected)
        hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        if sel or hover:
            p.save()
            p.setPen(QColor(C["tile_sel_line" if sel else "tile_hover_line"]))
            p.setBrush(QColor(C["tile_sel" if sel else "tile_hover"]))
            p.drawRect(r.adjusted(0, 0, -1, -1))
            p.restore()
        size = px(64)
        pm = self.pics.get(t.slot, size, t.default, bool(t.problem))
        p.drawPixmap(QPoint(r.x() + (r.width() - size) // 2, r.y() + px(6)), pm)
        font = self.look.font(12)
        lines = crisp.wrap(t.name, font, 1.0, r.width() - px(8), 2)
        lh = crisp.line_height(font, dpr=1.0)
        y = r.y() + px(6) + size + px(4)
        for line in lines:
            crisp.draw_text(p, QRect(r.x() + px(4), int(y), r.width() - px(8), int(lh) + 1),
                            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop), line,
                            C["tile_text"], font)
            y += lh


class TileList(QListWidget):
    """One group's tiles, as tall as its rows (the page scrolls, not the group)."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("tiles")
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setFlow(QListWidget.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setMovement(QListWidget.Movement.Static)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def fit(self):
        n = self.count()
        cell = self.win.delegate.sizeHint(None, None)
        sp = self.spacing()
        per = max(1, (max(1, self.viewport().width()) - 2 * sp) // (cell.width() + sp))
        rows = (n + per - 1) // per if n else 0
        self.setFixedHeight(rows * (cell.height() + sp) + sp + 2 if rows else 0)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.fit()


class Group(QWidget):
    def __init__(self, win, key, title):
        super().__init__()
        self.win, self.key, self.title = win, key, title
        self.open = True
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QHBoxLayout()
        self.head = QPushButton()
        self.head.setObjectName("group")
        self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        self.head.clicked.connect(self.toggle)
        head.addWidget(self.head)
        self.line = QFrame()
        self.line.setObjectName("groupline")
        head.addWidget(self.line, 1)
        self.off_btn = None
        lay.addLayout(head)
        self.banner = None
        if key == "printers":
            self.off_btn = QPushButton("Turn &off printing")
            self.off_btn.setObjectName("cmd")
            self.off_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            self.off_btn.clicked.connect(win.printing_off)
            self.off_btn.hide()
            head.addWidget(self.off_btn)
            self.banner = Banner(win)
            lay.addWidget(self.banner)
            self.banner.hide()
        self.list = TileList(win)
        self.list.setItemDelegate(win.delegate)
        self.list.itemSelectionChanged.connect(lambda: win.selected_in(self))
        self.list.itemDoubleClicked.connect(lambda it: win.open_tile(it.data(ROLE)))
        self.list.customContextMenuRequested.connect(lambda pos: win.tile_menu(self.list, pos))
        lay.addWidget(self.list)

    def set_tiles(self, tiles, keep=None):
        self.list.blockSignals(True)
        self.list.clear()
        sel = None
        for t in tiles:
            it = QListWidgetItem()
            it.setData(ROLE, t)
            it.setText(t.name)
            it.setToolTip("%s\n%s" % (t.name, t.status))
            self.list.addItem(it)
            if keep and t.id == keep:
                sel = it
        if sel is not None:
            sel.setSelected(True)
            self.list.setCurrentItem(sel)
        self.list.blockSignals(False)
        self.count = len(tiles)
        self.update_head()
        self.list.setVisible(self.open)
        self.list.fit()
        return sel

    def update_head(self):
        arrow = "▾" if self.open else "▸"
        self.head.setText("%s  %s (%d)" % (arrow, self.title, self.count))

    def toggle(self):
        self.open = not self.open
        self.list.setVisible(self.open)
        if self.banner is not None and not self.open:
            self.banner.hide()
        elif self.banner is not None:
            self.win.show_banner()
        self.update_head()


class Banner(QWidget):
    """The Printers group's line when printing is off: "Turn on printing"."""

    def __init__(self, win):
        super().__init__()
        self.setObjectName("banner")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        px = win.look.px
        lay.setContentsMargins(px(8), px(4), px(8), px(4))
        self.text = QLabel()
        self.text.setObjectName("bannertext")
        self.text.setWordWrap(True)
        lay.addWidget(self.text, 1)
        self.button = QPushButton("&Turn on printing")
        self.button.clicked.connect(win.start_print_service)
        lay.addWidget(self.button)


# ------------------------------------------------------------------ worker results on Qt's thread
class Jobs(QObject):
    done = pyqtSignal(object, object, object)       # callback, result, error

    def __init__(self):
        super().__init__()
        self.done.connect(lambda cb, res, err: cb(res, err))
        self.running = 0

    def run(self, fn, cb):
        self.running += 1

        def work():
            try:
                res, err = fn(), None
            except Exception as e:      # noqa: BLE001  (shown to the user)
                res, err = None, e
            self.done.emit(self._wrap(cb), res, err)
        threading.Thread(target=work, daemon=True).start()

    def _wrap(self, cb):
        def f(res, err):
            self.running -= 1
            owner = getattr(cb, "__self__", None)
            if isinstance(owner, QObject) and sip.isdeleted(owner):
                return              # its dialog was closed (and deleted) while the worker ran
            cb(res, err)
        return f


def read_page():
    """One read for the window; the printers it shows count as told about (the `--watch`
    mode's "Printer ready" notification is for printers found while nobody looks)."""
    page = model.Page()
    try:
        notify.first_time(page.found.get("printers", []))
    except OSError:
        pass
    return page


# ------------------------------------------------------------------ the window
COMMANDS = [   # (action id, label) in command bar order; shown when the selected tile offers it
    ("add_found", "Add this prin&ter"), ("import_media", "&Import photos and videos"), ("open_device", "&Open"),
    ("eject", "E&ject"), ("see_printing", "See &what's printing"), ("prefs", "Printing p&references"),
    ("set_default", "Set as de&fault printer"), ("connect", "&Connect"), ("disconnect", "&Disconnect"),
    ("remove", "&Remove device"),
]   # Properties and Troubleshoot: the tile's right-click menu, double-click and Alt+Enter


class Window(QMainWindow):
    def __init__(self, look):
        super().__init__()
        self.look = look
        px = look.px
        self.pics = Pictures()
        self.delegate = TileDelegate(look, self.pics)
        self.jobs = Jobs()
        self.page = None
        self.tiles = []
        self.selected_id = None
        self.filter = ""
        self.loading = False
        self.again = []             # refresh() calls that came while a read was running
        self.last_message = ""
        self.dialogs = {}
        self.paint_watch = widgets.PaintWatch(self)
        self.setWindowTitle(TITLE)
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        # address row
        addr = QWidget()
        addr.setObjectName("address")
        h = QHBoxLayout(addr)
        h.setContentsMargins(px(6), px(4), px(6), px(4))
        self.crumb = QLabel(TITLE)
        self.crumb.setObjectName("crumb")
        h.addWidget(self.crumb, 1)
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setObjectName("cmd")
        self.refresh_btn.clicked.connect(self.refresh)
        h.addWidget(self.refresh_btn)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Search %s" % TITLE)
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(px(220))
        self.search.textChanged.connect(self.set_filter)
        h.addWidget(self.search)
        v.addWidget(addr)
        # command bar
        bar = QWidget()
        bar.setObjectName("bar")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.bar = QHBoxLayout(bar)
        self.bar.setContentsMargins(px(6), px(2), px(6), px(2))
        self.bar.setSpacing(px(2))
        self.cmd = {}
        for key, label in [("add_device", "Add a &device"), ("add_printer", "Add a &printer")] + COMMANDS:
            b = QPushButton(label)
            b.setObjectName("cmd")
            b.clicked.connect(lambda _c=False, k=key: self.command(k))
            b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)   # never squeezed
            self.bar.addWidget(b)
            self.cmd[key] = b
        self.bar.addStretch(1)
        b = QPushButton("Device &Manager")
        b.setObjectName("cmd")
        b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        b.clicked.connect(lambda: self.command("devmgr"))
        self.bar.addWidget(b)
        self.cmd["devmgr"] = b
        v.addWidget(bar)
        # groups
        self.body = QScrollArea()
        self.body.setObjectName("body")
        self.body.setWidgetResizable(True)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("groups")
        gl = QVBoxLayout(inner)
        gl.setContentsMargins(px(12), px(6), px(12), px(6))
        gl.setSpacing(px(6))
        self.groups = {}
        for key, title in model.SECTIONS:
            g = Group(self, key, title)
            self.groups[key] = g
            gl.addWidget(g)
        self.empty = QLabel("")
        self.empty.setObjectName("empty")
        gl.addWidget(self.empty)
        gl.addStretch(1)
        self.body.setWidget(inner)
        inner.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        inner.customContextMenuRequested.connect(lambda pos: self.space_menu(inner.mapToGlobal(pos)))
        v.addWidget(self.body, 1)
        # details pane
        pane = QWidget()
        pane.setObjectName("pane")
        pane.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        ph = QHBoxLayout(pane)
        ph.setContentsMargins(px(12), px(8), px(12), px(8))
        ph.setSpacing(px(12))
        self.pane_pic = QLabel()
        self.pane_pic.setFixedSize(px(48), px(48))
        ph.addWidget(self.pane_pic, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(px(2))
        self.pane_name = QLabel("")
        self.pane_name.setObjectName("panename")
        self.pane_name.setFont(look.font(15))
        col.addWidget(self.pane_name)
        self.pane_rows = QWidget()
        self.pane_grid = QHBoxLayout(self.pane_rows)
        self.pane_grid.setContentsMargins(0, 0, 0, 0)
        self.pane_grid.setSpacing(px(24))
        col.addWidget(self.pane_rows)
        col.addStretch(1)
        ph.addLayout(col, 1)
        pane.setFixedHeight(px(86))
        v.addWidget(pane)
        self.pane = pane
        self.statusBar().showMessage("")
        # keys
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=lambda: self.search.setFocus())
        QShortcut(QKeySequence("Ctrl+E"), self, activated=lambda: self.search.setFocus())
        QShortcut(QKeySequence("Alt+Return"), self, activated=lambda: self.command("properties"))
        QShortcut(QKeySequence("Delete"), self, activated=lambda: self.command("remove"))
        QShortcut(QKeySequence("Ctrl+W"), self, activated=self.close)
        self.track = qws.NormalTracker(self)
        st = config.read(state_file())
        qws.restore(self, st.get("geometry"), (px(860), px(620)))
        for key, g in self.groups.items():
            if key in st.get("folded", []):
                g.open = False
        self.update_commands()
        self.show_pane(None)

    # -------------------------------------------------------------- reading
    def refresh(self, then=None):
        """Read everything again (in a worker: the scan and the services take a moment)."""
        if self.loading:            # one read at a time; a read asked for meanwhile runs after it (a change
            self.again.append(then)  # just made must be seen, and its THEN must still run)
            return
        self.loading = True
        self.statusBar().showMessage("Reading the devices...")

        def done(page, err):
            self.loading = False
            if err is not None:
                self.statusBar().showMessage("The devices could not be read: %s" % err)
            else:
                self.set_page(page)
                if then:
                    then()
            if self.again:
                thens, self.again = [f for f in self.again if f], []
                self.refresh((lambda: [f() for f in thens]) if thens else None)
        self.jobs.run(read_page, done)

    def set_page(self, page):
        self.page = page
        self.tiles = page.tiles
        self.fill()

    def visible_tiles(self):
        f = self.filter.lower()
        return [t for t in self.tiles if not f or f in t.name.lower() or f in t.category.lower()
                or f in (t.manufacturer or "").lower()]

    def fill(self):
        ts = self.visible_tiles()
        found = None
        for key, g in self.groups.items():
            sel = g.set_tiles([t for t in ts if t.section == key], self.selected_id)
            found = found or sel
            g.setVisible(bool(g.count) or key == "printers" or (key == "devices" and not self.filter))
        if found is None:
            self.selected_id = None
        self.show_banner()
        self.empty.setText("No items match your search." if self.filter and not ts else "")
        self.update_commands()
        self.show_pane(self.current())
        self.statusBar().clearMessage()

    def show_banner(self):
        g = self.groups["printers"]
        if g.banner is None or self.page is None:
            return
        svc = self.page.printing.get("service")
        g.off_btn.setVisible(svc == "on")
        if svc == "on" or not g.open:
            g.banner.hide()
            return
        text = {"off": "Printing is off. Printers found on the network or on USB are listed; turning "
                       "printing on sets them up, and your printers and their documents show again.",
                "missing": "The print service (CUPS) is not installed on this PC.",
                "unreadable": "The print service cannot be read."}.get(svc, "")
        g.banner.text.setText(text)
        g.banner.button.setVisible(svc == "off")
        g.banner.show()

    def set_filter(self, text):
        self.filter = text.strip()
        if self.page is not None:
            self.fill()

    # -------------------------------------------------------------- selection
    def current(self):
        if self.selected_id is None:
            return None
        return next((t for t in self.tiles if t.id == self.selected_id), None)

    def selected_in(self, group):
        items = group.list.selectedItems()
        if items:
            self.selected_id = items[0].data(ROLE).id
            for g in self.groups.values():
                if g is not group:
                    g.list.blockSignals(True)
                    g.list.clearSelection()
                    g.list.blockSignals(False)
        elif not any(g.list.selectedItems() for g in self.groups.values()):
            self.selected_id = None
        self.update_commands()
        self.show_pane(self.current())
        self.statusBar().clearMessage()

    def select(self, tile_id):
        for g in self.groups.values():
            for i in range(g.list.count()):
                it = g.list.item(i)
                if it.data(ROLE).id == tile_id:
                    g.list.setCurrentItem(it)
                    it.setSelected(True)
                    g.list.setFocus()
                    return True
        return False

    def update_commands(self):
        t = self.current()
        offered = set(t.actions) if t else set()
        for key, _label in COMMANDS:
            self.cmd[key].setVisible(key in offered)
        self.cmd["devmgr"].setEnabled(peers.devmgr_command() is not None)
        for key, action in (("import_media", "import"), ("open_device", "open-device")):
            b = self.cmd[key]
            if key in offered:
                p = actions.plan(action, t, page=self.page)
                b.setEnabled(p["possible"])
                b.setToolTip("" if p["possible"] else p["why"])

    def show_pane(self, t):
        while self.pane_grid.count():
            it = self.pane_grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if t is None:
            n = len(self.visible_tiles())
            self.pane_pic.setPixmap(self.pics.get("devices.app", self.look.px(48)))
            self.pane_name.setText("%d item%s" % (n, "" if n == 1 else "s"))
            return
        self.pane_pic.setPixmap(self.pics.get(t.slot, self.look.px(48), t.default, bool(t.problem)))
        self.pane_name.setText(t.name)
        rows = [("Category", t.category), ("Status", t.status)]
        if t.manufacturer:
            rows.insert(0, ("Manufacturer", t.manufacturer))
        if t.model and t.model != t.name:
            rows.insert(1, ("Model", t.model))
        if t.default:
            rows.append(("", "Default printer"))
        for chunk in (rows[:2], rows[2:4], rows[4:6]):
            if not chunk:
                continue
            w = QWidget()
            g = QVBoxLayout(w)
            g.setContentsMargins(0, 0, 0, 0)
            g.setSpacing(0)
            for k, val in chunk:
                row = QHBoxLayout()
                row.setSpacing(self.look.px(6))
                a = QLabel(("%s:" % k) if k else "")
                a.setObjectName("panekey")
                b = QLabel(val)
                b.setObjectName("paneval")
                row.addWidget(a)
                row.addWidget(b, 1)
                g.addLayout(row)
            self.pane_grid.addWidget(w)
        self.pane_grid.addStretch(1)

    # -------------------------------------------------------------- menus
    def tile_menu(self, lst, pos):
        it = lst.itemAt(pos)
        if it is None:
            self.space_menu(lst.viewport().mapToGlobal(pos))
            return
        lst.setCurrentItem(it)
        it.setSelected(True)
        t = it.data(ROLE)
        m = QMenu(self)
        order = [("add_found", "&Add this printer"), ("import_media", "&Import photos and videos"),
                 ("open_device", "&Open"), None,
                 ("see_printing", "See &what's printing"), ("set_default", "Set as &default printer"),
                 ("prefs", "Printing &preferences"), ("test_page", "Print a &test page"), None,
                 ("eject", "E&ject %s" % t.name.replace("&", "&&")),      # a name is no access key
                 ("connect", "&Connect"), ("disconnect", "&Disconnect"), None,
                 ("devmgr", "Device &Manager"), ("troubleshoot", "&Troubleshoot"), None,
                 ("remove", "&Remove device"), None, ("properties", "P&roperties")]
        if "add_printer" in t.actions:
            order.insert(0, ("add_printer", "&Add a printer"))
        last_sep = True
        for o in order:
            if o is None:
                if not last_sep:
                    m.addSeparator()
                    last_sep = True
                continue
            key, label = o
            if key in t.actions:
                a = m.addAction(label)
                a.triggered.connect(lambda _c=False, k=key: self.command(k))
                if key in ("import_media", "open_device"):
                    a.setEnabled(self.cmd[key].isEnabled())
                first = next((k for k in ("add_found", "import_media", "see_printing") if k in t.actions), "properties")
                if key == first:
                    f = a.font()
                    f.setBold(True)
                    a.setFont(f)
                last_sep = False
        m.popup(lst.viewport().mapToGlobal(pos))
        self.last_menu = [a.text() for a in m.actions() if not a.isSeparator()]

    def space_menu(self, gpos):
        m = QMenu(self)
        m.addAction("Add &devices and printers", lambda: self.command("add_device"))
        m.addAction("Add a &printer", lambda: self.command("add_printer"))
        if self.page is not None and self.page.printing.get("service") == "on":
            m.addAction("Turn &off printing", self.printing_off)
        elif self.page is not None and self.page.printing.get("service") == "off":
            m.addAction("Turn &on printing", self.start_print_service)
        m.addSeparator()
        m.addAction("Device &Manager", lambda: self.command("devmgr"))
        m.addSeparator()
        m.addAction("R&efresh", self.refresh)
        m.popup(gpos)
        self.last_menu = [a.text() for a in m.actions() if not a.isSeparator()]

    # -------------------------------------------------------------- commands
    def open_tile(self, t):
        if t is None:
            return
        first = next((k for k in ("add_found", "import_media", "see_printing") if k in t.actions), "properties")
        if first == "import_media" and not self.cmd["import_media"].isEnabled():
            first = "open_device" if self.cmd["open_device"].isEnabled() else "properties"
        self.command(first)

    def command(self, key):
        from nfua_devices import dialogs
        t = self.current()
        if key == "add_device":
            return dialogs.open_add_device(self)
        if key == "add_printer":
            return dialogs.open_add_printer(self, t if t is not None and "add_printer" in t.actions else None)
        if key == "devmgr":
            return self.open_devmgr(t.devpath if t is not None and t.kind != "computer" else None)
        if t is None:
            return None
        if key == "properties":
            return dialogs.open_properties(self, t)
        if key == "troubleshoot":
            return dialogs.open_troubleshoot(self, t)
        if key == "see_printing":
            return dialogs.open_queue(self, t)
        if key == "prefs":
            return dialogs.open_prefs(self, t)
        if key == "eject" and "eject" in t.actions:
            return self.change("eject", t)
        if key == "set_default" and "set_default" in t.actions:
            return self.change("set-default", t)
        if key == "add_found" and "add_found" in t.actions:
            return self.change("add-found", t, page=self.page)
        if key == "test_page" and "test_page" in t.actions:
            return self.change("test-page", t)
        if key in ("import_media", "open_device") and key in t.actions:
            return self.open_media("import" if key == "import_media" else "open-device", t)
        if key in ("connect", "disconnect") and key in t.actions:
            return self.change(key, t)
        if key == "remove" and "remove" in t.actions:
            p = actions.plan("remove", t, page=self.page)
            if p.get("gate"):
                return self.tell(p["gate"], error=True)
            if self.ask(p["confirm"], "Remove Device"):
                return self.change("remove", t)
        return None

    def open_devmgr(self, devpath=None):
        argv = peers.devmgr_command(devpath)
        if argv is None:
            return self.tell("Device Manager is not installed.", error=True)
        try:
            restart.launch(argv, drop_prefixes=("NFUA_DEVICES_",))
        except OSError as e:
            return self.tell("Device Manager could not be opened: %s" % e, error=True)
        self.statusBar().showMessage("Opening Device Manager...")
        return argv

    def open_media(self, action, t):
        """Import photos and videos (the import app) or Open (the Explorer) at the device."""
        p = actions.plan(action, t, page=self.page)
        if not p["possible"]:
            return self.tell(p["why"][:1].upper() + p["why"][1:] + ".", error=True)
        argv = actions.media_command(action, t.ref["media"]["uri"])
        try:
            restart.launch(argv, drop_prefixes=("NFUA_DEVICES_",))
        except OSError as e:
            return self.tell("%s could not be started: %s" % (argv[0], e), error=True)
        self.statusBar().showMessage("Opening %s..." % t.name)
        return argv

    def change(self, action, t=None, after=None, failed=None, **kw):
        """Do one change in a worker (polkit's password dialog may wait), then read again. AFTER runs
        only when the change worked (a dialog closes as done); FAILED(error) when it did not (the
        dialog stays open and the error is shown)."""
        if t is not None or action in ("printing-on", "printing-off"):
            p = actions.plan(action, t, kw.get("uri", ""), self.page)
            if p.get("gate"):
                self.tell(p["gate"], error=True)
                return None
        self.statusBar().showMessage("%s..." % actions.LABELS.get(action, action))

        def done(res, err):
            if err is not None:
                self.tell(str(err) or err.__class__.__name__, error=True)
                if failed is not None:
                    failed(err)
                self.refresh()
                return
            if res:
                self.tell(res)
            self.refresh(after)
        self.jobs.run(lambda: actions.perform(action, t, **kw), done)
        return True

    def start_print_service(self):
        return self.change("printing-on")

    def printing_off(self):
        p = actions.plan("printing-off", None, "", self.page)
        if p.get("gate"):
            return self.tell(p["gate"], error=True)
        if not p["possible"]:
            return self.tell(p["why"], error=True)
        if self.ask(p["confirm"], "Turn off printing"):
            return self.change("printing-off")
        return None

    # messages: one place, so the tests can answer them
    def ask(self, text, title=TITLE):
        r = QMessageBox.question(self, title, text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                 QMessageBox.StandardButton.No)
        return r == QMessageBox.StandardButton.Yes

    def tell(self, text, error=False):
        self.last_message = text
        self.statusBar().showMessage(text.split("\n")[0])
        box = QMessageBox(QMessageBox.Icon.Warning if error else QMessageBox.Icon.Information, TITLE, text,
                          QMessageBox.StandardButton.Ok, self)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()
        self.last_box = box
        return None

    # -------------------------------------------------------------- state
    def status(self):
        st = {"visible": self.isVisible(), "painted": self.paint_watch.painted,
              "tiles": len(self.tiles), "counts": self.page.counts() if self.page else {},
              "selected": self.selected_id, "loading": self.loading, "busy": self.jobs.running,
              "print_service": self.page.printing.get("service") if self.page else None,
              "bluetooth": self.page.bt.get("state") if self.page else None}
        st.update(theme.status_fields("apps", has_light=True))
        return st

    def closeEvent(self, ev):
        st = config.read(state_file())
        st["geometry"] = qws.save(self, self.track)
        st["folded"] = [k for k, g in self.groups.items() if not g.open]
        try:
            config.atomic_write(state_file(), st)
        except OSError:
            pass
        for d in list(self.dialogs.values()):
            try:
                d.close()
            except RuntimeError:
                pass
        super().closeEvent(ev)


def build(scale_factor=None):
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    crash.install(app, APP)
    app.setApplicationName(APP)
    app.setApplicationDisplayName("")
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_devices_keys", None):
        accesskeys.install(app)
        app._nfua_devices_keys = True
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    look = Look(s)
    app.setFont(look.font())
    holder = {}

    def restyle(c, m):                      # the ONE place that applies colours (dark / light)
        use(m)
        app.setStyleSheet(look.qss())
        w = holder.get("win")
        if w is not None:
            w.pics.cache.clear()
            w.show_pane(w.current())
            for g in w.groups.values():
                g.list.viewport().update()

    app._nfua_devices_follow = qmode.follow(app, restyle, which="apps", colours=table)
    win = Window(look)
    holder["win"] = win
    app.setWindowIcon(qassets.icon(MANIFEST, "devices.app", colour="accent"))   # like the other apps (M-52)
    return app, win


def main(where=""):
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, "SHOW\t" + where, wait=8) else 1
    app, win = build()

    def command(line, pid):
        r = cli.serve_hook(line, KEYS, settings=dict, apply=None, state=win.status,
                           do=lambda name, arg: (win.refresh(), None)[1])
        if r is not None:
            return r
        if line.startswith("SHOW"):
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            if line.endswith("printers"):
                win.body.ensureWidgetVisible(win.groups["printers"])
            return "OK"
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", win.close
        return "ERR unknown command"

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()

    def first():
        if where == "printers":
            win.body.ensureWidgetVisible(win.groups["printers"])
            ps = win.page.section("printers") if win.page else []
            if ps:
                win.select(ps[0].id)
    win.refresh(first)
    win.show()
    widgets.raise_window(win)
    app.exec()
    server.close()
    return leave.leave(0)
