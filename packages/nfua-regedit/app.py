"""The Registry Editor window (PyQt6), modelled on the classic regedit. Started by run.py with
Qt's own scaling off (model B): every size is a 100 % size x the session scale.

Menus File (Import, Export, Exit), Edit (Modify, Modify Binary Data, New, Delete, Rename, Copy Key
Name, Find, Find Next, Undo last change, Changes), View (Status Bar, Address Bar, Refresh),
Favorites, Help. Left the key tree under Computer, right Name / Type / Data. Every change goes
through registry.Registry (guards, undo journal first). Follows the shell's "apps" dark / light."""

import os

from PyQt6.QtCore import QSize, Qt, QTimer
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QLabel, QLineEdit, QMainWindow,
                             QMenu, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from nfua_common import cli, config, instance, paths, scale, theme
from nfua_common.qt import about, accesskeys, crisp, leave, marks, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer
from nfua_common.qt import filedialog   # Export / Import: the shell's own dialog (portal), Qt's as fallback

import dialogs
import wire
import guards
import icons
import registry as R
import values as V
from stores import StoreError

APP = wire.APP
TITLE = "Registry Editor"
SOCK = instance.socket_path(APP)
ROLE = Qt.ItemDataRole.UserRole
DUMMY = Qt.ItemDataRole.UserRole + 1
KEYS = {"refresh": cli.Action("read every store again (View > Refresh)")}
DEFAULT_NAME = "(Default)"

OVERRIDES = {
    "dark": {"tree": "#191919", "table": "#191919", "table_text": "#ffffff", "chevron": "#b8b8b8",
             "header_line": "#636363", "row_sel": theme.DARK["accent"], "row_sel_text": "#ffffff",
             "address": "#2b2b2b", "status": "#2b2b2b", "danger_text": "#ff99a4", "danger_band": "#c42b1c"},
    "light": {"tree": "#ffffff", "table": "#ffffff", "table_text": "#000000", "chevron": "#5f5f5f",
              "header_line": "#d7d7d7", "row_sel": "#cce8ff", "row_sel_text": "#000000",
              "address": "#ffffff", "status": "#f0f0f0", "danger_text": "#c42b1c", "danger_band": "#c42b1c"},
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
    """~/.config/nfua/regedit/state.json ($NFUA_REGEDIT_CONFIG overrides; copied once from the old
    folder by wire.migrate at the start)."""
    return wire.env("CONFIG") or paths.config_dir(wire.FILES, "state.json")


# ------------------------------------------------------------------ look
class Look:
    def __init__(self, s):
        self.s = float(s or 1.0)

    def px(self, v):
        return int(round(v * self.s))

    @property
    def danger(self):
        """The red of protected settings in the current look."""
        return C.get("danger_text", "#c42b1c")

    def font(self, size=12, bold=False):
        return crisp.px_font(self.px(size), bold=bold)

    def qss(self):
        px = self.px
        from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
        from PyQt6.QtCore import QPointF
        cache = paths.cache_dir(wire.FILES, "img-%d" % px(16))
        os.makedirs(cache, exist_ok=True)
        b = {}
        for name, open_ in (("closed", False), ("open", True)):
            size = px(16)
            img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(0)
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, size >= 24)
            p.scale(size / 16.0, size / 16.0)
            p.translate(8, 8)
            if open_:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(C["chevron"]))
                p.drawPolygon(QPolygonF([QPointF(3, -3), QPointF(3, 3), QPointF(-3, 3)]))
            else:
                p.setPen(QPen(QColor(C["chevron"]), 1.0))
                p.drawPolygon(QPolygonF([QPointF(-2, -4), QPointF(2, 0), QPointF(-2, 4)]))
            p.end()
            fn = os.path.join(cache, "branch-%s-%s.png" % (name, MODE["now"]))
            img.save(fn)
            b[name] = fn
        m = theme.scaled(self.s)
        base = theme.style_sheet(font=None, light=MODE["now"] == "light", scale=self.s,
                                 metrics={"scrollbar": 17}, indicators=True, **marks.for_sheet(C, m["indicator"]))
        d = dict(C, px1=max(1, px(1)), closed=b["closed"], open=b["open"], tb=px(2), mb=px(7),
                 pad="%dpx %dpx" % (px(2), px(4)), apad="%dpx %dpx" % (px(3), px(6)))
        return base + """
QMainWindow, QWidget#central { background:%(window)s; }
QMenuBar { background:%(window)s; color:%(text)s; border:none; padding:0 %(tb)dpx; }
QMenuBar::item { background:transparent; padding:%(tb)dpx %(mb)dpx; }
QMenuBar::item:selected { background:%(hover)s; }
QMenuBar::item:pressed { background:%(hover_list)s; }
QSplitter::handle { background:%(window)s; }
QLineEdit#address { background:%(address)s; color:%(text)s; border:none;
    border-top:%(px1)dpx solid %(line)s; border-bottom:%(px1)dpx solid %(line)s; padding:%(apad)s; }
QTreeWidget#keys, QTreeWidget#values, QTreeWidget#changes { background:%(table)s; color:%(table_text)s;
    border:%(px1)dpx solid %(border)s; outline:0; }
QTreeWidget#keys::item, QTreeWidget#values::item { border:none; padding:0 %(tb)dpx; }
QTreeWidget#keys::item:hover, QTreeWidget#values::item:hover { background:%(hover_list)s; }
QTreeWidget#keys::item:selected:active, QTreeWidget#values::item:selected:active { background:%(row_sel)s; color:%(row_sel_text)s; }
QTreeWidget#keys::item:selected:!active, QTreeWidget#values::item:selected:!active { background:%(selected_inactive)s; color:%(table_text)s; }
QTreeView::branch, QTreeView::branch:selected, QTreeView::branch:selected:active,
QTreeView::branch:selected:!active { background:transparent; }
QTreeWidget#keys { show-decoration-selected:0; }
QTreeView::branch:has-children:closed { image:url(%(closed)s); }
QTreeView::branch:has-children:open { image:url(%(open)s); }
QHeaderView::section { background:%(table)s; color:%(text_dim)s; border:none;
    border-right:%(px1)dpx solid %(header_line)s; border-bottom:%(px1)dpx solid %(line)s; padding:%(pad)s; }
QStatusBar { background:%(status)s; color:%(text)s; border-top:%(px1)dpx solid %(line)s; }
QStatusBar QLabel { color:%(text)s; }
QLabel { color:%(text)s; background:transparent; }
QLabel#note, QLabel#detail { color:%(text_dim)s; }
QLabel#dangertext { color:%(danger_text)s; font-weight:bold; }
QLabel#dangerband { background:%(danger_band)s; color:#ffffff; font-weight:bold; padding:%(pad)s; }
QLineEdit#typed { border:%(px1)dpx solid %(danger_band)s; }
QCheckBox, QRadioButton { color:%(text)s; background:transparent; }
QGroupBox { color:%(text)s; border:%(px1)dpx solid %(line)s; margin-top:%(mb)dpx; padding-top:%(mb)dpx; }
QGroupBox::title { subcontrol-origin:margin; left:%(mb)dpx; padding:0 %(tb)dpx; }
QLineEdit, QPlainTextEdit { background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s; padding:%(pad)s;
    selection-background-color:%(accent)s; selection-color:#ffffff; }
QLineEdit:read-only { color:%(text_dim)s; }
QLineEdit:hover, QPlainTextEdit:hover { border-color:%(field_border_hover)s; }
QLineEdit:focus, QPlainTextEdit:focus { border-color:%(field_border_focus)s; }
QListWidget { background:%(field)s; color:%(field_text)s; border:%(px1)dpx solid %(field_border)s; }
QDialog { background:%(dialog)s; color:%(text)s; }
QPushButton:default { border:%(tb)dpx solid %(accent)s; }
""" % d


# ------------------------------------------------------------------ the window
class RegEdit(QMainWindow):
    def __init__(self, look, reg=None):
        super().__init__()
        self.look = look
        self.reg = reg or R.Registry()
        self.ic = icons.Set(look.px(16))
        self.items = {}                         # path -> tree item (filled ones)
        self.find_opts = {"text": "", "keys": True, "values": True, "data": True, "whole": False}
        self.find_pos = None
        self._renaming = None
        self._filling = False
        self.state = config.read(state_file())
        self.setObjectName(APP)
        self.setWindowTitle(TITLE + (" (read-only)" if self.reg.readonly else ""))
        self.build_ui()
        qws.restore(self, self.state.get("geometry"), default=(look.px(860), look.px(560)))
        self.track = qws.NormalTracker(self)
        sp = self.state.get("splitter")
        if isinstance(sp, list) and len(sp) == 2:
            self.split.setSizes([int(x) for x in sp])
        cols = self.state.get("columns")
        if isinstance(cols, list) and len(cols) == 2:
            self.vals.setColumnWidth(0, int(cols[0]))
            self.vals.setColumnWidth(1, int(cols[1]))
        self.address.setVisible(self.state.get("address_bar", True))
        self.statusBar().setVisible(self.state.get("status_bar", True))
        self.actions["addressbar"].setChecked(self.address.isVisible())
        self.actions["statusbar"].setChecked(self.state.get("status_bar", True))
        last = self.state.get("last_key")
        if last:
            self.go(R.parse_path(last), quiet=True)
        else:
            self.tree.setCurrentItem(self.root)

    # ------------------------------------------------------------ UI
    def build_ui(self):
        px = self.look.px
        a = self.actions = {}

        def act(key, text, slot, shortcut=None, checkable=False, enabled=True):
            x = QAction(text, self)
            x.triggered.connect(slot)
            if shortcut:
                x.setShortcut(QKeySequence(shortcut))
                x.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            x.setCheckable(checkable)
            x.setEnabled(enabled)
            a[key] = x
            return x

        never = lambda: None      # noqa: E731
        mb = self.menuBar()
        m = mb.addMenu("&File")
        m.addAction(act("import", "&Import...", self.import_dialog))
        m.addAction(act("export", "&Export...", self.export_dialog))
        m.addSeparator()
        m.addAction(act("loadhive", "&Load Hive...", never, enabled=False))
        m.addAction(act("unloadhive", "&Unload Hive...", never, enabled=False))
        m.addSeparator()
        m.addAction(act("connect", "&Connect Network Registry...", never, enabled=False))
        m.addAction(act("disconnect", "&Disconnect Network Registry...", never, enabled=False))
        m.addSeparator()
        m.addAction(act("print", "&Print...", never, "Ctrl+P", enabled=False))
        m.addSeparator()
        m.addAction(act("exit", "E&xit", self.close))
        m = self.edit_menu = mb.addMenu("&Edit")
        m.aboutToShow.connect(self.update_actions)
        m.addAction(act("modify", "&Modify...", self.modify_current))
        m.addAction(act("modifybin", "Modify &Binary Data...", never, enabled=False))
        m.addSeparator()
        self.new_menu = m.addMenu("&New")
        self.new_menu.addAction(act("newkey", "&Key", self.new_key))
        self.new_menu.addSeparator()
        for kind, text, sig in V.NEW_KINDS:
            self.new_menu.addAction(act("new_" + kind, text, (lambda _c=False, s=sig, k=kind: self.new_value(k, s)),
                                        enabled=sig is not None))
        m.addSeparator()
        m.addAction(act("permissions", "&Permissions...", never, enabled=False))
        m.addSeparator()
        m.addAction(act("delete", "&Delete", self.delete_current, "Del"))
        m.addAction(act("rename", "&Rename", self.rename_current, "F2"))
        m.addSeparator()
        m.addAction(act("copyname", "&Copy Key Name", self.copy_key_name))
        m.addSeparator()
        m.addAction(act("find", "&Find...", self.find_dialog, "Ctrl+F"))
        m.addAction(act("findnext", "Find Ne&xt", self.find_next, "F3"))
        m.addSeparator()
        m.addAction(act("undo", "&Undo Last Change", self.undo_last, "Ctrl+Z"))
        m.addAction(act("changes", "C&hanges...", self.changes_dialog))
        m = mb.addMenu("&View")
        m.addAction(act("statusbar", "&Status Bar", self.toggle_status, checkable=True))
        m.addAction(act("split", "S&plit", lambda: self.split.widget(0).setFocus()))
        m.addSeparator()
        m.addAction(act("addressbar", "&Address Bar", self.toggle_address, checkable=True))
        m.addSeparator()
        m.addAction(act("refresh", "&Refresh", self.refresh, "F5"))
        self.fav_menu = mb.addMenu("F&avorites")
        self.fav_menu.aboutToShow.connect(self.fill_favorites)
        self.fill_favorites()
        m = mb.addMenu("&Help")
        m.addAction(act("helptopics", "&Help Topics", never, enabled=False))
        m.addSeparator()
        m.addAction(act("about", "&About Registry Editor", self.about))

        central = QWidget()
        central.setObjectName("central")
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.address = QLineEdit()
        self.address.setObjectName("address")
        self.address.returnPressed.connect(self.address_go)
        lay.addWidget(self.address)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(max(1, px(4)))
        self.tree = QTreeWidget()
        self.tree.setObjectName("keys")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(px(19))
        self.tree.setIconSize(QSize(px(16), px(16)))
        self.tree.setUniformRowHeights(True)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.tree.itemExpanded.connect(self._expanded)
        self.tree.currentItemChanged.connect(self._key_changed)
        self.tree.itemChanged.connect(self._tree_item_changed)
        self.root = QTreeWidgetItem([R.COMPUTER])
        self.root.setData(0, ROLE, ())
        self.root.setIcon(0, self.ic.computer)
        self._size(self.root)
        self.tree.addTopLevelItem(self.root)
        self._placeholder(self.root)
        self.items[()] = self.root
        self.root.setExpanded(True)
        self.vals = QTreeWidget()
        self.vals.setObjectName("values")
        self.vals.setRootIsDecorated(False)
        self.vals.setUniformRowHeights(True)
        self.vals.setIconSize(QSize(px(16), px(16)))
        self.vals.setHeaderLabels(["Name", "Type", "Data"])
        self.vals.setColumnWidth(0, px(200))
        self.vals.setColumnWidth(1, px(120))
        self.vals.header().setStretchLastSection(True)
        self.vals.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.vals.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.vals.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.vals.customContextMenuRequested.connect(self._vals_menu)
        self.vals.itemActivated.connect(lambda it, _c: self.modify(it.data(0, ROLE)))
        self.vals.itemChanged.connect(self._val_item_changed)
        self.split.addWidget(self.tree)
        self.split.addWidget(self.vals)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([px(260), px(600)])
        lay.addWidget(self.split, 1)
        self.setCentralWidget(central)
        self.status_label = QLabel("")
        self.statusBar().addWidget(self.status_label, 1)
        self.statusBar().setSizeGripEnabled(False)

    def _size(self, it):
        it.setSizeHint(0, QSize(0, self.look.px(19)))

    def _placeholder(self, it):
        d = QTreeWidgetItem([""])
        d.setData(0, DUMMY, True)
        it.addChild(d)

    # ------------------------------------------------------------ the key tree
    def _fill_children(self, it):
        path = it.data(0, ROLE)
        self._filling = True
        try:
            it.takeChildren()
            for name in self.reg.keys(path):
                p = path + (name,)
                c = QTreeWidgetItem([name])
                c.setData(0, ROLE, p)
                c.setIcon(0, self.ic.folder)
                c.setFlags(c.flags() | Qt.ItemFlag.ItemIsEditable)
                self._size(c)
                it.addChild(c)
                self.items[p] = c
                if self.reg.has_children(p):
                    self._placeholder(c)
        finally:
            self._filling = False

    def _expanded(self, it):
        if it.childCount() == 1 and it.child(0).data(0, DUMMY):
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                self._fill_children(it)
            finally:
                QApplication.restoreOverrideCursor()

    def item_for(self, path):
        """The tree item of a key, expanding the way to it; None when it does not exist."""
        path = tuple(path)
        it = self.root
        for i in range(len(path)):
            if it.childCount() == 1 and it.child(0).data(0, DUMMY):
                self._fill_children(it)
            p = path[:i + 1]
            nxt = self.items.get(p)
            if nxt is None or not _alive(nxt) or nxt.parent() is not it:
                self._fill_children(it)
                nxt = self.items.get(p)
                if nxt is None:
                    return None
            it.setExpanded(True)
            it = nxt
        return it

    def current_path(self):
        it = self.tree.currentItem()
        return it.data(0, ROLE) if it is not None else ()

    def _key_changed(self, cur, prev):
        if prev is not None and prev is not self.root:
            try:
                prev.setIcon(0, self.ic.folder)
            except RuntimeError:
                pass
        if cur is None:
            return
        if cur is not self.root:
            cur.setIcon(0, self.ic.folder_open)
        self.fill_values()

    def fill_values(self, select=None):
        path = self.current_path()
        self._filling = True
        try:
            self.vals.clear()
            if path:
                d = QTreeWidgetItem([DEFAULT_NAME, "REG_SZ", "(value not set)"])
                d.setData(0, ROLE, None)
                d.setIcon(0, self.ic.sz)
                d.setToolTip(0, "A key's unnamed value. The settings stores have none, so it always shows as not set.")
                self.vals.addTopLevelItem(d)
                vals = self.reg.values(path)
                for name in sorted(vals, key=str.lower):
                    v = vals[name]
                    it = QTreeWidgetItem([name, v.reg_type(), v.data_text()])
                    it.setData(0, ROLE, name)
                    it.setIcon(0, self.ic.for_value(v))
                    tip = v.tooltip()
                    r = self.reg.guard_value(path, name)
                    if r is not None:
                        tip = (tip + "\n\n" if tip else "") + ("Protected (red warning, %s): " % ("typed confirmation" if r.level == guards.CRITICAL else "Yes / No")
                                                                  if guards.is_red(r) else "Careful: ") + r.reason
                    for c in range(3):
                        it.setToolTip(c, tip)
                    it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
                    self.vals.addTopLevelItem(it)
                    if select is not None and name == select:
                        self.vals.setCurrentItem(it)
        finally:
            self._filling = False
        self.address.setText(R.path_text((R.COMPUTER,) + tuple(path)))
        self.show_note(path)

    def show_note(self, path, extra=None):
        parts = []
        err = self.reg.store_error(path)
        if err:
            parts.append(err)
        why = self.reg.readonly_reason(path) if path else None
        note = self.reg.note(path)
        if note:
            parts.append(note)
        if why and path and self.reg.resolve(path)[0] is not None:
            parts.append("read-only")
        if extra:
            parts.insert(0, extra)
        self.status_label.setText("   ".join([R.path_text((R.COMPUTER,) + tuple(path))] + (["\u2014  " + "; ".join(parts)] if parts else [])))

    def go(self, path, quiet=False, value=None):
        found, missing = self.reg.find_path(tuple(path))
        it = self.item_for(found)
        if it is None:
            it = self.root
        self.tree.setCurrentItem(it)
        self.tree.scrollToItem(it)
        if value is not None:
            self.select_value(value)
        if missing is not None and not quiet:
            self.show_note(found, "Cannot find %s" % missing)
        return missing is None

    def address_go(self):
        ok = self.go(R.parse_path(self.address.text()))
        self.tree.setFocus()
        return ok

    def select_value(self, name):
        for i in range(self.vals.topLevelItemCount()):
            it = self.vals.topLevelItem(i)
            if it.data(0, ROLE) == name:
                self.vals.setCurrentItem(it)
                self.vals.scrollToItem(it)
                self.vals.setFocus()
                return it
        return None

    def selected_names(self):
        return [it.data(0, ROLE) for it in self.vals.selectedItems() if it.data(0, ROLE) is not None]

    def refresh(self, keep_value=None):
        """View > Refresh: read every store again, keep the open keys and the selection."""
        cur = self.current_path()
        opened = [p for p, it in self.items.items() if _alive(it) and it.isExpanded()]
        sel = keep_value if keep_value is not None else (self.selected_names()[:1] or [None])[0]
        self.reg.refresh()
        self._rebuild(opened, cur, sel)

    def _rebuild(self, opened, cur, sel=None):
        self.tree.blockSignals(True)
        try:
            self.items = {(): self.root}
            self.root.takeChildren()
            self._fill_children(self.root)
            for p in sorted(opened, key=len):
                it = self.items.get(p)
                if it is not None and p:
                    if it.childCount() == 1 and it.child(0).data(0, DUMMY):
                        self._fill_children(it)
                    it.setExpanded(True)
            self.root.setExpanded(True)
        finally:
            self.tree.blockSignals(False)
        found, _m = self.reg.find_path(cur)
        it = self.item_for(found) or self.root
        if self.tree.currentItem() is it:
            self.fill_values(sel)
        else:
            self.tree.setCurrentItem(it)
            if sel is not None:
                self.select_value(sel)

    # ------------------------------------------------------------ messages
    def msg(self, title, text, kind="info", buttons=(("OK", "ok"),), detail=None, default=None, confirm_word=None):
        return dialogs.message(self, title, text, kind, self.look, buttons, detail, default, confirm_word)

    def ask_red(self, title, rule, what, path=None, word=None, text=None, extra=None):
        """The red warning of a protected setting: what happens on this PC, the right tool, the
        undo journal; "Export key first..." (path = the key to export) and, for critical rules, a
        typed confirmation of `word` (default: what). True when the user confirmed."""
        word = (word or what) if rule.level == guards.CRITICAL else None
        text = text or ("Changing %s can break this PC's setup. Are you sure you want to change it?" % what)
        detail = rule.text() + "\n\nThe old value goes to the undo journal first (Edit > Undo Last Change)."
        if extra:
            detail += "\n\n" + extra
        buttons = ((("&Export key first...", "export"),) if path is not None else ()) + (("Yes", "yes"), ("No", "no"))
        while True:
            ans = self.msg(title, text, "danger", buttons, detail=detail, default="no", confirm_word=word)
            if ans == "export":
                self.export_dialog(tuple(path))
                continue
            return ans == "yes"

    def ask_guard(self, title, rule, what, path=None):
        """True when the change may go on: red rules show the red warning, warn rules ask."""
        if rule is None:
            return True
        if guards.is_red(rule):
            return self.ask_red(title, rule, what, path)
        if rule.level == guards.REFUSE:
            self.msg(title, "%s is protected: the Registry Editor does not change it." % what, "error",
                     detail=rule.text())
            return False
        return self.msg(title, "%s: are you sure you want to change it?" % what, "warning",
                        (("Yes", "yes"), ("No", "no")), detail=rule.text(), default="no") == "yes"

    def run_change(self, title, fn):
        """Run one registry change; show why it did not happen. Returns the result or None."""
        try:
            return fn()
        except R.Refused as e:
            self.msg(title, str(e), "error")
        except StoreError as e:
            self.msg(title, "The change was not made: %s" % e, "error")
        except V.Bad as e:
            self.msg(title, str(e), "error")
        return None

    def readonly_stop(self, path, title):
        why = self.reg.readonly_reason(path)
        if why:
            self.msg(title, why, "info")
            return True
        return False

    # ------------------------------------------------------------ modify
    def modify_current(self):
        names = self.selected_names()
        if self.vals.hasFocus() or names:
            it = self.vals.currentItem()
            if it is not None:
                self.modify(it.data(0, ROLE))

    def edit_dialog(self, name):
        """The edit box for a value (not shown yet), or None after telling why it cannot be edited."""
        path = self.current_path()
        title = "Edit Value"
        if name is None:
            self.msg(title, "Settings stores have no default value of a key: (Default) cannot be set here.", "info")
            return None
        val = self.reg.get(path, name)
        if val is None:
            self.msg(title, "The value %s no longer exists (View > Refresh)." % name, "error")
            return None
        if self.readonly_stop(path, title):
            return None
        r = self.reg.guard_value(path, name)
        if r is not None and r.level == guards.REFUSE:
            self.ask_guard(title, r, name)
            return None
        if not val.editable():
            self.msg(title, "%s cannot be edited here: %s" % (name, val.tooltip()), "info")
            return None
        note = None
        store, sub = self.reg.resolve(path)
        if store is self.reg.apps:
            note = "Saved through %s's own --set, which checks the value." % path[-1]
        return dialogs.EditValue(self, self.look, name, val, note)

    def modify(self, name):
        dlg = self.edit_dialog(name)
        if dlg is None:
            return False
        self.dialog = dlg
        if not dlg.exec() or dlg.result is None:
            return False
        return self.commit_value(name, dlg.result)

    def commit_value(self, name, new, what="Modify"):
        path = self.current_path()
        old = self.reg.get(path, name)
        if old is not None and old == new:
            return True
        rule = self.reg.guard_value(path, name)
        if not self.ask_guard("Edit Value", rule, name, path):
            return False
        r = self.run_change("Edit Value", lambda: self.reg.set_value(path, name, new, what,
                                                                     force_red=guards.is_red(rule)))
        self.refresh(keep_value=name)
        return r is not None

    # ------------------------------------------------------------ new
    def new_key(self):
        path = self.current_path()
        p = self.run_change("New Key", lambda: self.reg.new_key(path))
        if p is None:
            return None
        it = self.item_for(path)
        self._fill_children(it)
        it.setExpanded(True)
        c = self.items.get(p)
        if c is not None:
            self.tree.setCurrentItem(c)
            self.start_rename_key(c)
        return p

    def new_value(self, kind, sig):
        path = self.current_path()
        title = "New Value"
        if self.readonly_stop(path, title):
            return None
        store, _sub = self.reg.resolve(path)
        if store is self.reg.apps:
            self.msg(title, "The shell apps define their own options: new values cannot be added, only "
                            "changed (each through the app's --set).", "info")
            return None
        if store is self.reg.xfconf and len(path) <= 3:
            self.msg(title, "Open a channel key first: xfconf keeps values inside channels.", "info")
            return None
        hint = "New Value"
        rule = self.reg.guard_value(path, self.reg.next_value_name(path))
        if guards.is_red(rule) and not self.ask_red(
                title, rule, path[-1], path, text="Adding a value in %s can break this PC's setup. Are you sure?" % path[-1]):
            return None
        name = self.run_change(title, lambda: self.reg.new_value(path, hint, V.default_for(sig),
                                                                 force_red=guards.is_red(rule)))
        if name is None:
            return None
        self.refresh(keep_value=name)
        it = self.select_value(name)
        if it is not None:
            self.start_rename_value(it)
        return name

    # ------------------------------------------------------------ rename
    def rename_current(self):
        if self.vals.hasFocus():
            it = self.vals.currentItem()
            if it is not None and it.data(0, ROLE) is not None:
                self.start_rename_value(it)
            return
        it = self.tree.currentItem()
        if it is not None and len(it.data(0, ROLE)) > 3:
            self.start_rename_key(it)
        elif it is not None:
            self.msg("Rename Key", "This key is part of the registry's own layout and cannot be renamed.", "info")

    def start_rename_value(self, it):
        if self.readonly_stop(self.current_path(), "Rename Value"):
            return
        self._renaming = ("value", self.current_path(), it.data(0, ROLE))
        self.vals.setCurrentItem(it)
        self.vals.editItem(it, 0)

    def start_rename_key(self, it):
        if self.readonly_stop(it.data(0, ROLE)[:-1], "Rename Key"):
            return
        self._renaming = ("key", it.data(0, ROLE), it.data(0, ROLE)[-1])
        self.tree.editItem(it, 0)

    def _val_item_changed(self, it, col):
        if self._filling or col != 0 or not self._renaming or self._renaming[0] != "value":
            return
        _k, path, old = self._renaming
        self._renaming = None
        new = it.text(0)
        QTimer.singleShot(0, lambda: self.rename_value(path, old, new))

    def _tree_item_changed(self, it, col):
        if self._filling or col != 0 or not self._renaming or self._renaming[0] != "key":
            return
        _k, path, old = self._renaming
        self._renaming = None
        new = it.text(0)
        QTimer.singleShot(0, lambda: self.rename_key(path, new))

    def rename_value(self, path, old, new):
        if old == new:
            return True
        rule = guards.worst([self.reg.guard_value(path, old), self.reg.guard_value(path, new)])
        ok = self.ask_guard("Rename Value", rule, old, path)
        r = self.run_change("Error Renaming Value",
                            lambda: self.reg.rename_value(path, old, new, force_red=guards.is_red(rule))) if ok else None
        self.refresh(keep_value=new if r is not None else old)
        return r is not None

    def rename_key(self, path, new):
        path = tuple(path)
        if new == path[-1]:
            return True
        rule = guards.worst([self.reg.guard_key(path), self.reg.guard_key(path[:-1] + (new,))])
        ok = self.ask_guard("Rename Key", rule, path[-1], path)
        done = False
        if ok:
            try:
                self.reg.rename_key(path, new, force_red=guards.is_red(rule))
                done = True
            except (R.Refused, StoreError) as e:
                self.msg("Error Renaming Key", str(e), "error")
        target = path[:-1] + (new,) if done else path
        opened = [p for p, it in self.items.items() if _alive(it) and it.isExpanded()]
        self.reg.refresh()
        self._rebuild(opened, target)
        return done

    # ------------------------------------------------------------ delete
    def delete_current(self):
        if self.vals.hasFocus() and self.selected_names():
            return self.delete_values(self.selected_names())
        if self.vals.hasFocus():
            return False
        return self.delete_key(self.current_path())

    def delete_values(self, names):
        path = self.current_path()
        title = "Confirm Value Delete"
        if self.readonly_stop(path, title):
            return False
        rules = [self.reg.guard_value(path, n) for n in names]
        refused = [(n, r) for n, r in zip(names, rules) if r is not None and r.level == guards.REFUSE]
        if refused:
            self.ask_guard(title, refused[0][1], refused[0][0])
            return False
        warn = guards.worst(rules)
        detail = warn.text() if warn and not guards.is_red(warn) else None
        back = self._defaults_note(path, names)
        if back:
            detail = (detail + "\n\n" if detail else "") + back
        text = ("Deleting certain registry values could cause system instability. Are you sure you want to "
                "permanently delete %s?" % ("this value" if len(names) == 1 else "these values"))
        if guards.is_red(warn):
            who = next(n for n, r in zip(names, rules) if r is warn)
            if not self.ask_red(title, warn, who, path, text=text, extra=back):
                return False
        elif self.msg(title, text, "warning", (("Yes", "yes"), ("No", "no")), detail=detail,
                      default="no") != "yes":          # No is the default for a delete (audit E3)
            return False
        r = self.run_change("Error Deleting Values",
                            lambda: self.reg.apply([(path, n, None) for n in names], "Delete value",
                                                   force_red=guards.is_red(warn)))
        self.refresh()
        return r is not None

    def _defaults_note(self, path, names):
        store, sub = self.reg.resolve(path)
        if store is not self.reg.xfconf:
            return None
        back = [n for n in names if self.reg.xfdefaults.get(sub, n) is not None]
        if not back:
            return None
        return ("xfconf goes back to the system default for %s (HKEY_LOCAL_MACHINE\\SOFTWARE\\Xfce): the value "
                "stays, with the default data." % ", ".join(back))

    def delete_key(self, path):
        path = tuple(path)
        title = "Confirm Key Delete"
        if len(path) <= 3:
            self.msg(title, "This key is part of the registry's own layout and cannot be deleted.", "info")
            return False
        if self.readonly_stop(path, title):
            return False
        r = self.reg.guard_key(path)
        if r is not None and r.level == guards.REFUSE:
            self.ask_guard(title, r, path[-1])
            return False
        text = "Are you sure you want to permanently delete this key and all of its subkeys?"
        if guards.is_red(r):
            if not self.ask_red(title, r, path[-1], path, text=text):
                return False
            ans = "yes"
        while not guards.is_red(r):
            ans = self.msg(title, "Are you sure you want to permanently delete this key and all of its subkeys?",
                           "warning", (("&Export first...", "export"), ("Yes", "yes"), ("No", "no")),
                           detail=(r.text() if r else None) or
                           "Export saves the key to a file first; File > Import puts it back.",
                           default="no")                # No is the default for a delete (audit E3)
            if ans == "export":
                self.export_dialog(path)
                continue
            break
        if ans != "yes":
            return False
        done = self.run_change("Error Deleting Key", lambda: self.reg.delete_key(path, force_red=guards.is_red(r)))
        opened = [p for p, it in self.items.items() if _alive(it) and it.isExpanded() and p[:len(path)] != path]
        self.reg.refresh()
        self._rebuild(opened, path[:-1])
        return done is not None or not self.reg.exists(path)

    # ------------------------------------------------------------ copy, find
    def copy_key_name(self):
        text = R.path_text((R.COMPUTER,) + tuple(self.current_path()))
        QApplication.clipboard().setText(text)
        return text

    def find_dialog(self):
        dlg = dialogs.FindDialog(self, self.look, self.find_opts)
        self.dialog = dlg
        if dlg.exec():
            self.find_opts = dlg.options()
            self.find_pos = self._position()
            return self.find_next()
        return None

    def _position(self):
        it = self.vals.currentItem()
        path = self.current_path()
        if it is not None and it.isSelected() and it.data(0, ROLE) is not None:
            return (path, it.data(0, ROLE))
        return (path, None)

    def find_next(self):
        o = self.find_opts
        if not o.get("text"):
            return self.find_dialog()
        after = self._position()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            hit = self.reg.find(o["text"], (), after=after, look_keys=o["keys"], look_values=o["values"],
                                look_data=o["data"], whole=o["whole"])
        finally:
            QApplication.restoreOverrideCursor()
        if hit is None:
            self.msg(TITLE, "Finished searching through the registry.", "info")
            return None
        kind, path, name = hit
        self.go(path)
        if kind == "value":
            self.select_value(name)
        else:
            self.tree.setFocus()
        return hit

    # ------------------------------------------------------------ undo, changes
    def undo_last(self, parent=None):
        entry, ops, changed = self.reg.undo_plan()
        title = "Undo Last Change"
        if entry is None:
            bad = R.journal_incomplete_entry()
            if bad is not None:
                self.msg(title, "Cannot undo an earlier change because change #%d (%s) did not finish cleanly."
                         % (bad["id"], bad["what"]), "warning")
            else:
                self.msg(title, "There is no change to undo.", "info")
            return None
        rows = entry["rows"]
        text = "Undo \"%s\" of %s (%s)?" % (entry["what"], rows[0]["path"] + ("\\" + rows[0]["name"] if rows[0]["name"] else ""),
                                            entry["time"])
        detail = "%d value%s go%s back to what %s before." % (len(rows), "" if len(rows) == 1 else "s",
                                                             "es" if len(rows) == 1 else "", "it was" if len(rows) == 1 else "they were")
        if changed:
            detail += ("\n\n%d of them changed again since (by another program or later edit): undo puts the old "
                       "value back anyway." % len(changed))
        red = guards.worst(self.reg.guard_value(p, n) for p, n, _v in ops)
        if guards.is_red(red):
            rp = next((p, n) for p, n, _v in ops if self.reg.guard_value(p, n) is red)
            if not self.ask_red(title, red, rp[1], rp[0], text=text + " It changes a protected setting.",
                                extra=detail):
                return None
        elif self.msg(title, text, "question", (("Yes", "yes"), ("No", "no")), detail=detail) != "yes":
            return None
        e = self.run_change(title, lambda: self.reg.undo(entry, force_red=guards.is_red(red)))
        self.refresh()
        return e

    def changes_dialog(self):
        def undo(dlg):
            self.undo_last()
            dlg.fill(R.journal_read())
        dlg = dialogs.ChangesDialog(self, self.look, R.journal_read(), undo)
        self.dialog = dlg
        dlg.exec()

    # ------------------------------------------------------------ export / import
    def export_dialog(self, path=None):
        path = tuple(self.current_path() if path is None else path)
        name = (path[-1] if path else "registry").replace(" ", "_")
        fn = filedialog.save(self, "Export Registry File", folder=os.path.expanduser("~"), name=name + ".reg",
                             filters="Registration Files (*.reg);;All Files (*)")
        if fn:
            return self.export_to(fn, path)
        return None

    def export_to(self, fn, path=None):
        path = tuple(self.current_path() if path is None else path)
        R.write_export_file(fn, self.reg.export_text(path))
        self.show_note(self.current_path(), "Exported to %s" % fn)
        return fn

    def import_dialog(self):
        fn = filedialog.open(self, "Import Registry File", folder=os.path.expanduser("~"),
                             filters="Registration Files (*.reg);;All Files (*)")
        if fn:
            return self.import_file(fn)
        return None

    def import_preview(self, fn):
        """(ops, preview dialog) or None after telling why the file cannot be imported."""
        title = TITLE
        try:
            with open(fn, encoding="utf-8") as f:
                text = f.read()
            ops, problems = self.reg.import_plan(text)
        except (OSError, UnicodeDecodeError, V.Bad) as e:
            self.msg(title, "Cannot import %s: %s" % (fn, e), "error")
            return None
        if problems:
            self.msg(title, "Cannot import %s: the file has errors." % fn, "error", detail="\n".join(problems[:12]))
            return None
        if not ops:
            self.msg(title, "%s holds nothing that differs from the registry: nothing to import." % fn, "info")
            return None
        rows = []
        for p, n, v in ops:
            old = self.reg.get(p, n)
            note = ""
            why = self.reg.readonly_reason(p)
            r = self.reg.guard_value(p, n)
            if why:
                note = "read-only"
            elif r is not None:
                note = ("PROTECTED (red warning)" if guards.is_red(r) else "careful: " + r.reason[:60])
            rows.append({"path": R.path_text(p), "name": n, "old": old.to_text() if old else None,
                         "new": v.to_text() if v else "(delete)", "note": note})
        return ops, dialogs.ImportPreview(self, self.look, rows, os.path.basename(fn))

    def import_file(self, fn, ask=True):
        got = self.import_preview(fn)
        if got is None:
            return False
        ops, dlg = got
        self.dialog = dlg
        if ask and not dlg.exec():
            return False
        try:
            warns = self.reg.check(ops)
        except R.Refused as e:
            self.msg(TITLE, "Cannot import %s: Not all data was successfully written to the registry." % fn, "error",
                     detail=str(e))
            return False
        red = [w for w in warns if guards.is_red(w)]
        if red:
            touched = [p for p, n, _v in ops if guards.is_red(self.reg.guard_value(p, n))]
            common = touched[0]
            for p in touched[1:]:
                k = 0
                while k < min(len(p), len(common)) and p[k] == common[k]:
                    k += 1
                common = common[:k]
            base = os.path.basename(fn)
            if not self.ask_red(TITLE, red[0], base, common if len(common) > 3 else None, word=base,
                                text="%s changes %d protected setting%s of this PC. Are you sure you want to import it?"
                                     % (base, len(touched), "" if len(touched) == 1 else "s"),
                                extra="\n\n".join(w.text() for w in warns[1:3]) or None):
                return False
        elif warns:
            if self.msg(TITLE, "The file changes careful keys: are you sure?", "warning",
                        (("Yes", "yes"), ("No", "no")), detail="\n\n".join(w.text() for w in warns[:3]),
                        default="no") != "yes":
                return False
        r = self.run_change(TITLE, lambda: self.reg.apply(ops, "Import " + os.path.basename(fn), force_red=bool(red)))
        self.refresh()
        if r is not None:
            self.msg(TITLE, "Keys and values contained in %s have been successfully added to the registry." % fn, "info")
        return r is not None

    # ------------------------------------------------------------ favorites
    def favorites(self):
        f = self.state.get("favorites")
        return f if isinstance(f, dict) else {}

    def fill_favorites(self):
        m = self.fav_menu
        m.clear()
        m.addAction("&Add to Favorites...", self.add_favorite)
        rm = m.addAction("&Remove Favorite...", self.remove_favorites)
        rm.setEnabled(bool(self.favorites()))
        favs = self.favorites()
        if favs:
            m.addSeparator()
            for name in sorted(favs, key=str.lower):
                # X3: a favorite's own name is text, not a mnemonic ("A & B" stays "A & B")
                m.addAction(name.replace("&", "&&"), lambda _c=False, p=favs[name]: self.go(R.parse_path(p)))

    def add_favorite(self, name=None):
        path = self.current_path()
        if not path:
            return None
        if name is None:
            dlg = dialogs.AddFavorite(self, self.look, path[-1])
            self.dialog = dlg
            if not dlg.exec():
                return None
            name = dlg.name.text().strip()
        if not name:
            return None
        favs = self.favorites()
        favs[name] = R.path_text((R.COMPUTER,) + tuple(path))
        self.state["favorites"] = favs
        self.save_state()
        self.fill_favorites()
        return name

    def remove_favorites(self, names=None):
        if names is None:
            dlg = dialogs.RemoveFavorites(self, self.look, sorted(self.favorites(), key=str.lower))
            self.dialog = dlg
            if not dlg.exec():
                return []
            names = dlg.chosen()
        favs = self.favorites()
        for n in names:
            favs.pop(n, None)
        self.state["favorites"] = favs
        self.save_state()
        self.fill_favorites()
        return names

    # ------------------------------------------------------------ menus
    def update_actions(self):
        path = self.current_path()
        ro = bool(self.reg.readonly_reason(path)) if path else True
        names = self.selected_names()
        on_vals = self.vals.hasFocus()
        a = self.actions
        a["modify"].setEnabled(on_vals and bool(names) and len(names) == 1 and not ro)
        for k in ("newkey",) + tuple("new_" + kind for kind, _t, s in V.NEW_KINDS if s):
            a[k].setEnabled(not ro or (k == "newkey" and path == (R.HKCU, "Software", "Xfce") and not self.reg.readonly))
        a["delete"].setEnabled(not ro and ((on_vals and bool(names)) or (not on_vals and len(path) > 3)))
        a["rename"].setEnabled(not ro and ((on_vals and len(names) == 1) or (not on_vals and len(path) > 3)))
        a["undo"].setEnabled(not self.reg.readonly and R.journal_last_undoable() is not None)

    def _tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is None:
            return
        self.tree.setCurrentItem(it)
        self.update_actions()
        a = self.actions
        m = QMenu(self)
        if it.isExpanded():
            m.addAction("Collapse", lambda: it.setExpanded(False))
        else:
            m.addAction("Expand", lambda: it.setExpanded(True))
        m.addMenu(self.new_menu)
        m.addSeparator()
        m.addAction(a["find"])
        m.addSeparator()
        m.addAction(a["delete"])
        m.addAction(a["rename"])
        m.addSeparator()
        m.addAction("&Export", lambda: self.export_dialog(it.data(0, ROLE)))
        m.addAction(a["permissions"])
        m.addSeparator()
        m.addAction(a["copyname"])
        m.popup(self.tree.viewport().mapToGlobal(pos))
        self.popup = m

    def _vals_menu(self, pos):
        it = self.vals.itemAt(pos)
        self.vals.setFocus()
        self.update_actions()
        a = self.actions
        m = QMenu(self)
        if it is None:
            m.addMenu(self.new_menu)
        else:
            m.addAction(a["modify"])
            m.addAction(a["modifybin"])
            m.addSeparator()
            m.addAction(a["delete"])
            m.addAction(a["rename"])
        m.popup(self.vals.viewport().mapToGlobal(pos))
        self.popup = m

    def toggle_status(self, on):
        self.statusBar().setVisible(on)
        self.state["status_bar"] = bool(on)

    def toggle_address(self, on):
        self.address.setVisible(on)
        self.state["address_bar"] = bool(on)

    def about(self):
        return about.show_about(
            self,
            title=TITLE,
            summary="Browse and edit desktop settings stores in a unified key and value tree.",
            features=(
                "Edit live xfconf channels, dconf user keys, and shell app options under HKEY_CURRENT_USER.",
                "View package defaults under HKEY_LOCAL_MACHINE (read-only).",
                "Import and export .reg files, save Favorites, and search keys, values, or data.",
                "Saves changes to an undo journal first (Edit > Changes) and warns before modifying protected keys.",
            ),
            shortcuts=(
                ("Ctrl+F", "Find keys, values, or data"),
                ("F3", "Find next match"),
                ("F2", "Rename selected key or value"),
                ("Del", "Delete selected key or value"),
                ("Ctrl+Z", "Undo last change"),
                ("F5", "Refresh tree and values"),
            ),
            icon=icons.app_icon(),
            extra=self.reg.readonly or "",
            which="apps",
            scale=self.look.s,
        )

    # ------------------------------------------------------------ state
    def save_state(self):
        st = config.read(state_file())
        st.update({k: v for k, v in self.state.items() if k in ("favorites", "status_bar", "address_bar")})
        st["geometry"] = qws.save(self, self.track)
        st["splitter"] = self.split.sizes()
        st["columns"] = [self.vals.columnWidth(0), self.vals.columnWidth(1)]
        st["last_key"] = R.path_text((R.COMPUTER,) + tuple(self.current_path()))
        self.state.update(st)
        try:
            config.atomic_write(state_file(), st)
        except OSError:
            pass

    def closeEvent(self, ev):
        self.save_state()
        super().closeEvent(ev)

    def status(self):
        path = self.current_path()
        st = {"visible": self.isVisible(), "key": R.path_text((R.COMPUTER,) + tuple(path)),
              "values": len(self.reg.values(path)), "selected": self.selected_names(),
              "readonly": self.reg.readonly or None}
        st.update(theme.status_fields("apps", has_light=True))
        return st


def _alive(it):
    try:
        it.isExpanded()
        return True
    except RuntimeError:
        return False


def build(scale_factor=None, reg=None):
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    app.setApplicationName(APP)
    app.setApplicationDisplayName("")
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app)
    s = scale_factor or scale.app_scale(APP)
    if not s or s < 1:
        s = 1.0
    look = Look(s)
    app.setFont(look.font())

    def restyle(c, m):                      # the ONE place that applies colours (dark / light)
        use(m)
        app.setStyleSheet(look.qss())

    app._regedit_follow = qmode.follow(app, restyle, which="apps", colours=table)
    app.setWindowIcon(icons.app_icon())
    win = RegEdit(look, reg)
    return app, win


def main(key=None):
    lock = instance.lock(APP)
    if lock is None:
        return 0 if instance.hand_over(SOCK, "SHOW\t" + (key or ""), wait=8) else 1
    app, win = build()

    def command(line, pid):
        r = cli.serve_hook(line, KEYS, settings=dict, apply=None, state=win.status,
                           do=lambda name, arg: (win.refresh(), None)[1])
        if r is not None:
            return r
        if line.startswith("SHOW"):
            k = line[5:] if "\t" in line else ""
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            if k:
                win.go(R.parse_path(k))
            return "OK"
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", win.close
        return "ERR unknown command"

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    if key:
        win.go(R.parse_path(key))
    win.show()
    widgets.raise_window(win)
    win.tree.setFocus()
    app.exec()
    server.close()
    return leave.leave(0)
