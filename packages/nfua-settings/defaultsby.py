"""Settings > Apps > Default apps: "Choose default apps by file type" and "... by protocol".

    by file type   every file name extension the shared MIME database knows (globs2 in $XDG_DATA_DIRS /
                   $XDG_DATA_HOME), with its type, its description and the program that opens it now
    by protocol    the x-scheme-handler/* types (http, https, mailto, magnet, steam, …): those a program
                   registers, those in mimeapps.list, and everyday ones

The program in force comes from Gio (mimeapps.list of the user and the system, then the registered
programs), as `gio mime` and the Explorer see it. A row's button opens a menu: the registered
programs of that type, then "Look for an app…" (every installed program). The choice is written
with `xdg-mime default <app> <type>` (pages/apps.py _set_default: one backup of mimeapps.list,
Paint never: NEVER_DEFAULT), and only on the user's click. The Explorer's "Choose another app"
box writes the same file, so both stay in step.

Rows are drawn by a delegate from a model that asks Gio only for the rows on screen (and keeps the
answer): ~1300 extensions open at once. The search box filters by extension, type, description
or program.
"""
import os

from PyQt6.QtCore import QAbstractListModel, QModelIndex, QRect, QSize, QSortFilterProxyModel, Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu,
                             QPushButton, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

import controls
import look

ROW_H = 52
BUTTON_X = 380                       # the program button's left edge in a row
BUTTON_W = 330
EVERYDAY = ["http", "https", "mailto", "ftp", "magnet", "file", "tel", "webcal", "irc", "steam", "sms"]

ROLE_EXT, ROLE_MIME, ROLE_TEXT = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1, Qt.ItemDataRole.UserRole + 2


def _gio():
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio
    return Gio


def data_dirs():
    home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return [home] + [d for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]


def extensions():
    """[(".ext", mime)] from every globs2 of the MIME database, one per extension (the highest weight
    wins), sorted. Only plain "*.ext" patterns: names like Makefile are no file name extension."""
    best = {}
    for d in reversed(data_dirs()):                      # the user's own database last: it wins
        path = os.path.join(d, "mime", "globs2")
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        for ln in lines:
            if ln.startswith("#") or ln.count(":") < 2:
                continue
            weight, mime, glob = ln.split(":", 3)[:3]
            if not glob.startswith("*.") or any(c in glob[2:] for c in "*?[]"):
                continue
            ext = glob[1:].lower()
            w = int(weight) if weight.isdigit() else 50
            if ext not in best or w > best[ext][0]:
                best[ext] = (w, mime)
    return sorted(((e, m) for e, (_w, m) in best.items()), key=lambda x: x[0])


def protocols():
    """["scheme"] of the x-scheme-handler/* types known here: registered by a program (desktop entries'
    MimeType, mimeinfo.cache), named in a mimeapps.list, or one of the everyday protocols."""
    found = set(EVERYDAY)
    Gio = _gio()
    for app in Gio.AppInfo.get_all():
        for t in (app.get_supported_types() or []):
            if t.startswith("x-scheme-handler/"):
                found.add(t.split("/", 1)[1])
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    for d in [cfg] + [os.path.join(x, "applications") for x in data_dirs()]:
        for name in ("mimeapps.list", "defaults.list"):
            try:
                with open(os.path.join(d, name), encoding="utf-8", errors="replace") as f:
                    for ln in f:
                        if ln.startswith("x-scheme-handler/") and "=" in ln:
                            found.add(ln.split("=", 1)[0].split("/", 1)[1].strip())
            except OSError:
                pass
    return sorted(s for s in found if s)


def describe(mime):
    try:
        return _gio().content_type_get_description(mime) or mime
    except Exception:                                    # noqa: BLE001  (no database: the type itself)
        return mime


def current(mime):
    """(desktop id, name) of the program that opens `mime` now, or ("", "")."""
    try:
        a = _gio().AppInfo.get_default_for_type(mime, False)
    except Exception:                                    # noqa: BLE001
        a = None
    return (a.get_id() or "", a.get_display_name() or a.get_name() or "") if a else ("", "")


def candidates(mime, never=()):
    """[(desktop id, name)] of the programs registered for `mime` (the "Open with" list), never Paint."""
    try:
        apps = _gio().AppInfo.get_all_for_type(mime)
    except Exception:                                    # noqa: BLE001
        apps = []
    out, seen = [], set()
    for a in apps:
        i = a.get_id() or ""
        if i and i not in seen and i not in never:
            seen.add(i)
            out.append((i, a.get_display_name() or a.get_name() or i))
    return out


def all_apps(never=()):
    """[(desktop id, name)] of every installed program shown in menus (for "Look for an app…")."""
    out = []
    for a in _gio().AppInfo.get_all():
        i = a.get_id() or ""
        if i and i not in never and a.should_show():
            out.append((i, a.get_display_name() or a.get_name() or i))
    return sorted(out, key=lambda x: x[1].lower())


class Model(QAbstractListModel):
    """rows: [(label, mime, small text)]; the program in force is asked when a row is first painted."""

    def __init__(self, rows):
        super().__init__()
        self.rows = rows
        self.cache = {}                                  # mime -> (id, name)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def program(self, mime):
        if mime not in self.cache:
            self.cache[mime] = current(mime)
        return self.cache[mime]

    def forget(self, mime):
        self.cache.pop(mime, None)
        for i, r in enumerate(self.rows):
            if r[1] == mime:
                ix = self.index(i)
                self.dataChanged.emit(ix, ix)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        label, mime, small = self.rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return label
        if role == ROLE_MIME:
            return mime
        if role == ROLE_TEXT:                            # what the search box looks in (no Gio call for it)
            return " ".join((label, mime, small)).lower()
        if role == ROLE_EXT:
            return small
        return None


class Filter(QSortFilterProxyModel):
    def __init__(self, model):
        super().__init__()
        self.setSourceModel(model)
        self.words = []

    def set_text(self, text):
        self.words = [w for w in text.lower().split() if w]
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        if not self.words:
            return True
        m = self.sourceModel()
        hay = m.data(m.index(row), ROLE_TEXT)
        if all(w in hay for w in self.words):
            return True
        _i, name = m.program(m.rows[row][1])             # the program's name too (asked only while searching)
        return all(w in hay + " " + name.lower() for w in self.words)


class Delegate(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index):
        return QSize(100, ROW_H)                         # the view's width: no sideways scrolling

    @staticmethod
    def button_rect(r):
        return QRect(r.left() + BUTTON_X, r.top() + 6, BUTTON_W, r.height() - 12)

    def paint(self, p, option, index):
        from PyQt6.QtGui import QIcon
        K = look.K
        r = option.rect
        p.save()
        src = index.model().mapToSource(index)
        m = src.model()
        label, mime, small = m.rows[src.row()]
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        f = option.font
        f.setPixelSize(15)
        p.setFont(f)
        p.setPen(QColor(K["s_text"]))
        p.drawText(QRect(r.left() + 8, r.top() + 6, BUTTON_X - 20, 22), int(Qt.AlignmentFlag.AlignVCenter), label)
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor(K["s_dim"]))
        p.drawText(QRect(r.left() + 8, r.top() + 27, BUTTON_X - 20, 18), int(Qt.AlignmentFlag.AlignVCenter),
                   p.fontMetrics().elidedText(small, Qt.TextElideMode.ElideRight, BUTTON_X - 20))
        b = self.button_rect(r)
        app_id, name = m.program(mime)
        if hover and self.view.hover_button == index.row() or selected and self.view.hasFocus():
            p.fillRect(b, QColor(K["s_card"] if hover else K["s_popup_hover"]))
        icon = None
        if app_id:
            try:
                a = _gio().DesktopAppInfo.new(app_id)
                gicon = a.get_icon() if a else None
                if gicon is not None:
                    icon = QIcon.fromTheme(gicon.to_string()) if not os.path.isabs(gicon.to_string()) else QIcon(gicon.to_string())
            except Exception:                            # noqa: BLE001
                icon = None
        if icon is not None and not icon.isNull():
            icon.paint(p, QRect(b.left() + 8, b.center().y() - 12, 24, 24))
        else:                                            # "+" box when nothing is chosen
            p.setPen(QColor(K["s_dim"]))
            p.drawRect(QRect(b.left() + 8, b.center().y() - 12, 24, 24))
            if not app_id:
                p.drawText(QRect(b.left() + 8, b.center().y() - 12, 24, 24), int(Qt.AlignmentFlag.AlignCenter), "+")
        f.setPixelSize(15)
        p.setFont(f)
        p.setPen(QColor(K["s_text"]))
        p.drawText(QRect(b.left() + 44, b.top(), b.width() - 50, b.height()), int(Qt.AlignmentFlag.AlignVCenter),
                   p.fontMetrics().elidedText(name or "Choose a default", Qt.TextElideMode.ElideRight, b.width() - 50))
        p.restore()


class View(QListView):
    chosen = pyqtSignal(int)            # proxy row whose button was clicked

    def __init__(self):
        super().__init__()
        self.hover_button = -1
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)                  # lazy: Qt asks only the rows on screen
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setObjectName("bylist")

    def mouseMoveEvent(self, e):
        ix = self.indexAt(e.position().toPoint())
        row = ix.row() if ix.isValid() and Delegate.button_rect(self.visualRect(ix)).contains(e.position().toPoint()) else -1
        if row != self.hover_button:
            self.hover_button = row
            self.viewport().update()
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        ix = self.indexAt(e.position().toPoint())
        if ix.isValid() and e.button() == Qt.MouseButton.LeftButton and \
                Delegate.button_rect(self.visualRect(ix)).contains(e.position().toPoint()):
            self.setCurrentIndex(ix)
            self.chosen.emit(ix.row())
            return
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self.currentIndex().isValid():
            self.chosen.emit(self.currentIndex().row())
            return
        super().keyPressEvent(e)


class ByWidget(QWidget):
    """The list with its search box. kind "type" or "protocol"; setter(app_id, mime) writes it."""
    changed = pyqtSignal(str, str)      # mime, app id (tests listen)

    def __init__(self, kind, setter, never=()):
        super().__init__()
        self.kind, self.setter, self.never = kind, setter, set(never)
        if kind == "type":
            rows = [(ext, mime, "%s  ·  %s" % (describe_lazy(mime), mime)) for ext, mime in extensions()]
        else:
            rows = [(s.upper(), "x-scheme-handler/" + s, "URL:%s  ·  x-scheme-handler/%s" % (s, s)) for s in protocols()]
        self.model = Model(rows)
        self.proxy = Filter(self.model)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.search = QLineEdit()
        self.search.setObjectName("textitem")
        self.search.setPlaceholderText("Search by extension, type or program" if kind == "type" else
                                       "Search by protocol or program")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.proxy.set_text)
        lay.addWidget(self.search)
        self.view = View()
        self.view.setModel(self.proxy)
        self.view.setItemDelegate(Delegate(self.view))
        self.view.chosen.connect(self.choose)
        self.view.setMinimumHeight(ROW_H * 10)
        look.styled(self.view, "QListView#bylist { background:%(s_bg)s; border:none; outline:0; }"
                               "QListView#bylist::item:selected { background:%(s_popup_hover)s; }")
        lay.addWidget(self.view, 1)
        self.message = QLabel("")
        self.message.setObjectName("ok")
        self.message.setWordWrap(True)
        lay.addWidget(self.message)
        self.count = QLabel("%d %s" % (len(rows), "file types" if kind == "type" else "protocols"))
        self.count.setObjectName("dim")
        lay.addWidget(self.count)

    def row_mime(self, proxy_row):
        src = self.proxy.mapToSource(self.proxy.index(proxy_row, 0))
        return self.model.rows[src.row()]

    def choose(self, proxy_row):
        label, mime, _s = self.row_mime(proxy_row)
        menu = QMenu(self)
        cur = self.model.program(mime)[0]
        for app_id, name in candidates(mime, self.never):
            a = menu.addAction(controls.amp(name) + ("   (current)" if app_id == cur else ""))   # an app's own name: & stays a letter
            a.triggered.connect(lambda _c=False, i=app_id: self.apply(i, mime, label))
        if menu.actions():
            menu.addSeparator()
        menu.addAction("Look for an app…").triggered.connect(lambda: self.look_for(mime, label))
        r = self.view.visualRect(self.proxy.index(proxy_row, 0))
        self._menu = menu
        menu.popup(self.view.viewport().mapToGlobal(Delegate.button_rect(r).bottomLeft()))

    def look_for(self, mime, label):
        dlg = QDialog(self)
        dlg.setWindowTitle("Look for an app")
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("Choose the program that opens %s" % label))
        lst = QListWidget()
        lst.setObjectName("listedit")
        for app_id, name in all_apps(self.never):
            it = QListWidgetItem(name)
            it.setData(Qt.ItemDataRole.UserRole, app_id)
            it.setToolTip(app_id)
            lst.addItem(it)
        lay.addWidget(lst)
        row = QHBoxLayout()
        row.addStretch(1)
        ok, cancel = QPushButton("OK"), QPushButton("Cancel")
        row.addWidget(ok)
        row.addWidget(cancel)
        lay.addLayout(row)
        cancel.clicked.connect(dlg.reject)

        def take(*_a):
            it = lst.currentItem()
            if it is not None:
                dlg.accept()
                self.apply(it.data(Qt.ItemDataRole.UserRole), mime, label)
        ok.clicked.connect(take)
        lst.itemActivated.connect(take)
        self._dialog = dlg
        dlg.resize(420, 520)
        dlg.open()
        return dlg

    def apply(self, app_id, mime, label):
        from model import SetError
        try:
            self.setter(app_id, mime)
        except SetError as e:
            self._say(str(e), False)
            return
        self.model.forget(mime)
        name = self.model.program(mime)[1]
        self._say("%s now opens with %s (%s)." % (label, name or app_id, mime), True)
        self.changed.emit(mime, app_id)

    def _say(self, text, ok):
        self.message.setObjectName("ok" if ok else "err")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.setText(text)


_desc = {}


def describe_lazy(mime):
    """Descriptions are cheap from Gio (no file read per type), kept per type."""
    if mime not in _desc:
        _desc[mime] = describe(mime)
    return _desc[mime]
