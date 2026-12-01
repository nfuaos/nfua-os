"""The navigation row's own parts: the places, the history (Back / Forward / Recent locations)
and the address bar (clickable crumbs, a ▸ list of the places under each crumb, a typed path,
Refresh at its right end).

Kept small and apart from app.py on purpose: the library will get ONE shared Control Panel
address bar, and this module is what it replaces. The window only uses `AddressBar(look)`,
its signals `go(place)`, `typed(text)`, `refresh()`, `show_place(place)`, `start_edit()`,
`restyle()`, plus `History` and `resolve(text)`.

Places: "programs" and "updates" are this window's own views; every "cp:..." place is a page
of the Control Panel window (Settings `--control ...`), which opens as its own window."""

import os

from PyQt6.QtCore import QEvent, QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QToolButton

import icons
from look import C

# place -> (crumb text, parent place)
PLACES = {
    "cp:home": ("Control Panel", None),
    "cp:programs": ("Programs", "cp:home"),
    "programs": ("Uninstall a program", "cp:programs"),
    "updates": ("Installed Updates", "programs"),
}
OWN = ("programs", "updates")

# The Control Panel's categories (Settings' cpitems.CATEGORIES, `--control <id>`).
CATEGORIES = (("system", "System and Security"), ("network", "Network and Internet"),
              ("hardware", "Hardware and Sound"), ("programs", "Programs"), ("users", "User Accounts"),
              ("appearance", "Appearance and Personalization"), ("clock", "Clock and Region"),
              ("ease", "Ease of Access"))

# The places under a crumb (its ▸ list), as a classic file manager's crumb menus.
CHILDREN = {
    "cp:home": [("All Control Panel Items", "cp:all")] + [(t, "cp:" + i) for i, t in CATEGORIES],
    "cp:programs": [("Uninstall a program", "programs"), ("Default Programs", "cp:item:defaults")],
    "programs": [("Installed Updates", "updates")],
}

# Words a typed path may use (lower case) -> place.
ALIASES = {
    "control panel": "cp:home", "control": "cp:home", "control.exe": "cp:home", "control panel home": "cp:home",
    "all control panel items": "cp:all",
    "programs": "cp:programs",
    "installed programs": "programs", "programs and features": "programs", "uninstall a program": "programs",
    "uninstall or change a program": "programs", "add or remove programs": "programs", "appwiz.cpl": "programs",
    "nfua-programs": "programs",
    "installed updates": "updates", "view installed updates": "updates",
    "default programs": "cp:item:defaults",
}
for _i, _t in CATEGORIES:
    ALIASES.setdefault(_t.lower(), "cp:" + _i)
SEPARATORS = ("\\", "/", ">", "▸", "›")


def amp(text):
    """A place title as a menu entry or button text: '&' doubled (shown as it is, never an access key)."""
    return (text or "").replace("&", "&&")


def title(place):
    if place in PLACES:
        return PLACES[place][0]
    for kids in CHILDREN.values():
        for t, p in kids:
            if p == place:
                return t
    return place


def path(place):
    """[(text, place)] from the root down to `place`."""
    out = []
    while place:
        out.insert(0, (PLACES[place][0], place))
        place = PLACES[place][1]
    return out


def parent(place):
    return PLACES.get(place, (None, None))[1]


def control_args(place):
    """The Settings arguments that open a Control Panel place, or None."""
    if not place.startswith("cp:"):
        return None
    rest = place[3:]
    if rest.startswith("item:"):
        return ["--control", "--item", rest[5:]]
    return ["--control", rest]


def resolve(text):
    """A typed address -> ("place", place) | ("folder", path) | None.
    Accepts the crumb path with any separator (Control Panel\\Programs\\Uninstall a program,
    Control Panel > Programs), a single place name or alias (appwiz.cpl, Installed Updates), or
    a folder (absolute or ~), which the file manager opens."""
    raw = (text or "").strip().strip('"')
    if not raw:
        return None
    if raw.startswith(("/", "~")):
        p = os.path.expanduser(raw)
        return ("folder", p) if os.path.isdir(p) else None
    low = raw.lower()
    for s in SEPARATORS:
        low = low.replace(s, "\n")
    parts = [p.strip() for p in low.split("\n") if p.strip()]
    if not parts or any(p not in ALIASES for p in parts):
        return None
    places = [ALIASES[p] for p in parts]
    for up, down in zip(places, places[1:]):        # a path must follow the tree: each part under the one before
        if down not in [k for _t, k in CHILDREN.get(up, ())]:
            return None
    return ("place", places[-1])


class History:
    """Back / Forward / Recent locations over the window's own places."""

    def __init__(self, first):
        self.items = [first]
        self.i = 0

    @property
    def current(self):
        return self.items[self.i]

    def visit(self, place):
        if place == self.current:
            return
        del self.items[self.i + 1:]
        self.items.append(place)
        self.i = len(self.items) - 1

    def can_back(self):
        return self.i > 0

    def can_forward(self):
        return self.i < len(self.items) - 1

    def back(self):
        if self.can_back():
            self.i -= 1
        return self.current

    def forward(self):
        if self.can_forward():
            self.i += 1
        return self.current

    def jump(self, index):
        if 0 <= index < len(self.items):
            self.i = index
        return self.current

    def recent(self):
        """[(index, place)], newest first (the forward entries on top)."""
        return [(k, self.items[k]) for k in range(len(self.items) - 1, -1, -1)]


class AddressBar(QFrame):
    go = pyqtSignal(str)          # a place (own view or a Control Panel page)
    typed = pyqtSignal(str)       # text typed into the bar and confirmed with Enter
    refresh = pyqtSignal()
    cancelled = pyqtSignal()      # Esc while typing: the window puts the focus back

    def __init__(self, look, parent=None):
        super().__init__(parent)
        self.look = look
        px = look.px
        self.setObjectName("address")
        self.setFixedHeight(px(24))
        self.can_leave = True             # False: the Control Panel is not installed (its crumbs are plain text)
        self.place = None
        self.parts = []                   # crumb and chevron widgets, rebuilt by show_place
        self.menu = None
        h = QHBoxLayout(self)
        h.setContentsMargins(px(4), 0, 0, 0)
        h.setSpacing(0)
        self.pic = QLabel(self)
        self.pic.setPixmap(icons.app_icon().pixmap(QSize(px(16), px(16))))
        self.pic.setFixedWidth(px(20))
        h.addWidget(self.pic)
        self.crumbs = QHBoxLayout()
        self.crumbs.setSpacing(0)
        h.addLayout(self.crumbs)
        h.addStretch(1)
        self.btn_refresh = QToolButton(self)
        self.btn_refresh.setObjectName("addrbtn")
        self.btn_refresh.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_refresh.setIconSize(QSize(px(16), px(16)))
        self.btn_refresh.setFixedSize(px(24), px(22))
        self.btn_refresh.setToolTip("Refresh (F5)")
        self.btn_refresh.clicked.connect(self.refresh.emit)
        h.addWidget(self.btn_refresh)
        self.edit = QLineEdit(self)
        self.edit.setObjectName("addredit")
        self.edit.hide()
        self.edit.installEventFilter(self)
        self.edit.returnPressed.connect(self._typed)
        self.editing = False
        self.restyle()

    # -- crumbs
    def crumb_texts(self):
        return [w.text() for w in self.parts if w.objectName() == "crumb"]

    def crumb(self, text):
        return next((w for w in self.parts if w.objectName() == "crumb" and w.text() == text), None)

    def chevron(self, place):
        return next((w for w in self.parts if w.objectName() == "crumbsep" and w.property("place") == place), None)

    def show_place(self, place):
        self.place = place
        px = self.look.px
        for w in self.parts:
            w.hide()
            w.deleteLater()
        self.parts = []
        while self.crumbs.count():
            self.crumbs.takeAt(0)
        for text, p in path(place):
            b = QToolButton(self)
            b.setObjectName("crumb")
            b.setText(amp(text))
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            b.setProperty("place", p)
            usable = p != place and (p in OWN or self.can_leave)
            b.setEnabled(True)
            b.setProperty("live", "true" if usable else "false")
            if usable:
                b.clicked.connect(lambda _c=False, p=p: self.go.emit(p))
                b.setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                b.clicked.connect(self.start_edit)       # the current place: a click edits it
            self.crumbs.addWidget(b)
            self.parts.append(b)
            kids = [k for k in CHILDREN.get(p, ()) if k[1] in OWN or self.can_leave]
            if kids:
                c = QToolButton(self)
                c.setObjectName("crumbsep")
                c.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                c.setIcon(icons.glyph("right", px(16), C["glyph_faint"]))
                c.setIconSize(QSize(px(16), px(16)))
                c.setFixedSize(px(16), px(22))
                c.setProperty("place", p)
                c.setToolTip("Places in %s" % PLACES[p][0])
                c.clicked.connect(lambda _c=False, p=p, c=c: self.show_children(p, c))
                self.crumbs.addWidget(c)
                self.parts.append(c)
            if self.editing:
                for w in self.parts[-2:]:
                    w.hide()

    def show_children(self, place, anchor):
        m = QMenu(self)
        m.setObjectName("crumbmenu")
        for text, p in CHILDREN.get(place, ()):
            if p not in OWN and not self.can_leave:
                continue
            a = m.addAction(amp(text))
            if p == self.place or (place != self.place and p in [q for _t, q in path(self.place)]):
                f = a.font()
                f.setBold(True)
                a.setFont(f)
            a.triggered.connect(lambda _c=False, p=p: self.go.emit(p))
        self.menu = m
        m.popup(anchor.mapToGlobal(QPoint(0, anchor.height())))
        return m

    def restyle(self):
        px = self.look.px
        self.btn_refresh.setIcon(icons.glyph("refresh", px(16), C["glyph"]))
        if self.place:
            self.show_place(self.place)

    # -- typing a place
    def start_edit(self):
        if self.editing:
            self.edit.setFocus()
            self.edit.selectAll()
            return
        self.edit.setText("\\".join(t for t, _p in path(self.place)) if self.place else "")
        self.editing = True
        for w in self.parts:
            w.hide()
        self.btn_refresh.hide()
        left = self.pic.geometry().right() + 2
        self.edit.setGeometry(QRect(left, 1, max(10, self.width() - left - 1), self.height() - 2))
        self.edit.show()
        self.edit.raise_()
        self.edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.edit.selectAll()

    def stop_edit(self):
        if not self.editing:
            return
        self.editing = False
        self.edit.hide()
        for w in self.parts:
            w.show()
        self.btn_refresh.show()

    def _typed(self):
        text = self.edit.text().strip()
        self.stop_edit()
        if text:
            self.typed.emit(text)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.start_edit()
            return
        super().mousePressEvent(e)

    def resizeEvent(self, e):
        if self.editing:
            left = self.pic.geometry().right() + 2
            self.edit.setGeometry(QRect(left, 1, max(10, self.width() - left - 1), self.height() - 2))
        super().resizeEvent(e)

    def eventFilter(self, obj, e):
        if obj is self.edit:
            if e.type() == QEvent.Type.KeyPress and e.key() == Qt.Key.Key_Escape:
                self.stop_edit()
                self.cancelled.emit()
                return True
            if e.type() == QEvent.Type.FocusOut and self.editing:
                self.stop_edit()
        return False


def nav_button(parent, look, key, tip):
    b = QToolButton(parent)
    b.setObjectName("nav")
    b.setIconSize(QSize(look.px(16), look.px(16)))
    b.setToolTip(tip)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    return b

