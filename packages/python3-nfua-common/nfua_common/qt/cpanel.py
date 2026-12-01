"""The Control Panel navigation bar (0.2.3): one bar for every Control Panel app.

    from nfua_common.qt import cpanel
    bar = cpanel.NavBar("fonts", on_navigate=show, on_search=filter_rows, on_refresh=reload)
    layout.addWidget(bar)
    bar.go("fonts", [("Hidden fonts", "hidden")])   # the app moved to one of its own levels
    bar.restyle()                                    # in the app's own restyle (qt.mode.follow)

Left to right: Back, Forward, the recent list (▾), Up | the address: clickable crumbs
"Control Panel ▸ Category ▸ Page ▸ the app's own levels", each ▸ a drop-down of the places under
the crumb before it; a click on the empty part, Alt+D, Ctrl+L or F4 turns it into a field where a
path, a page name or a command is typed (F4 and the ▾ at its right end list every place);
Refresh | the search box. Keys: Alt+Left / Alt+Right / Alt+Up, F5, Ctrl+F / F3 / Ctrl+E search,
Esc leaves the field or clears the search.

Where a place goes (`navigate`): a place this window shows itself (`owned`, default its own page)
is handed to `on_navigate(place_id, keys)` (keys = the app's own levels; return False to refuse)
and recorded in the history; any other place is opened by its own program
(`nfua_common.cpanel.open_place`: the app's command through `apps.run_args`, started with the
session's environment) and this window stays (`close_on_leave=True` closes it, as one shared
window would have changed). The history holds this window's own locations only.

The path comes from the shared tree (`nfua_common/data/cpanel.json`): every app shows the same.
Colours from `nfua_common.theme` (`restyle(mode)`; the app's own pin wins when it passes it),
symbols from the shared slots (`symbol.back`, `.forward`, `.up`, `.refresh`, `.search`,
`.chevron-right`, `.chevron-down`). `scale`: 1 for apps on Qt's scaling (model A), the app's
factor for model B.
"""
from PyQt6.QtCore import QEvent, QPoint, QStringListModel, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QCompleter, QFrame, QHBoxLayout, QLineEdit, QMenu, QSizePolicy, QToolButton,
                             QWidget)

from nfua_common import assets, cpanel, theme
from nfua_common.qt import assets as qassets

SLOTS = {"back": "symbol.back", "forward": "symbol.forward", "up": "symbol.up", "refresh": "symbol.refresh",
         "search": "symbol.search", "chevron": "symbol.chevron-right", "down": "symbol.chevron-down"}


class _Crumbs(QWidget):
    """The crumbs area: a click on its empty part starts typing."""
    clicked_empty = pyqtSignal()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked_empty.emit()
            e.accept()
            return
        super().mousePressEvent(e)


class NavBar(QWidget):
    navigated = pyqtSignal(object)      # Location shown now (after on_navigate agreed)
    left = pyqtSignal(object)           # argv started for another place (list)
    failed = pyqtSignal(str)            # typed text that names no place and no command
    searched = pyqtSignal(str)
    refreshed = pyqtSignal()

    def __init__(self, page, owned=None, on_navigate=None, on_search=None, on_refresh=None, search=True,
                 search_placeholder=None, scale=1.0, which="apps", launch=None, close_on_leave=False,
                 extra_children=None, parent=None):
        super().__init__(parent)
        cpanel.get(page)                                   # KeyError for an unknown page, at once
        self.setObjectName("nfuaCpBar")
        self.page = page
        self.owned = set(owned or (page,))
        self.on_navigate, self.on_search, self.on_refresh = on_navigate, on_search, on_refresh
        self.launch, self.close_on_leave, self.extra_children = launch, close_on_leave, extra_children
        self.scale, self.which = float(scale), which
        self.colours = theme.colours_now(which)
        self.history = cpanel.History()
        self.history.visit(cpanel.Location(page))
        self._menu = None
        self._crumb_widgets = []

        row = QHBoxLayout(self)
        row.setContentsMargins(self.px(6), self.px(4), self.px(6), self.px(4))
        row.setSpacing(self.px(2))
        self.btn = {}
        for key, tip in (("back", "Back (Alt+Left)"), ("forward", "Forward (Alt+Right)"),
                         ("recent", "Recent locations"), ("up", "Up (Alt+Up)")):
            b = QToolButton(self)
            b.setObjectName("nfuaCpNav")
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            if key == "recent":
                b.setFixedSize(self.px(14), self.px(26))
            else:
                b.setFixedSize(self.px(26), self.px(26))
            row.addWidget(b)
            self.btn[key] = b
        row.addSpacing(self.px(4))
        self.btn["back"].clicked.connect(self.back)
        self.btn["forward"].clicked.connect(self.forward)
        self.btn["up"].clicked.connect(self.up)
        self.btn["recent"].clicked.connect(self.show_recent)

        self.address = QFrame(self)
        self.address.setObjectName("nfuaCpAddress")
        self.address.setFixedHeight(self.px(26))
        self.address.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        a = QHBoxLayout(self.address)
        a.setContentsMargins(self.px(2), 0, 0, 0)
        a.setSpacing(0)
        self.crumbs = _Crumbs(self.address)
        self.crumbs.setObjectName("nfuaCpCrumbs")
        self.crumb_row = QHBoxLayout(self.crumbs)
        self.crumb_row.setContentsMargins(0, 0, 0, 0)
        self.crumb_row.setSpacing(0)
        self.crumbs.clicked_empty.connect(self.edit_address)
        a.addWidget(self.crumbs, 1)
        self.edit = QLineEdit(self.address)
        self.edit.setObjectName("nfuaCpEdit")
        self.edit.setFrame(False)
        self.edit.hide()
        self.edit.returnPressed.connect(self._typed)
        self.edit.installEventFilter(self)
        a.addWidget(self.edit, 1)
        self.completer = QCompleter(self)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer.setModel(QStringListModel(self._all_paths(), self.completer))
        self.completer.setMaxVisibleItems(16)
        self.edit.setCompleter(self.completer)
        self.completer.activated.connect(lambda text: (self.edit.setText(text), self._typed()))
        for key, tip in (("list", "Previous locations (F4)"), ("refresh", "Refresh (F5)")):
            b = QToolButton(self.address)
            b.setObjectName("nfuaCpInner")
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setFixedSize(self.px(18 if key == "list" else 24), self.px(24))
            a.addWidget(b)
            self.btn[key] = b
        self.btn["list"].clicked.connect(self.show_list)
        self.btn["refresh"].clicked.connect(self.refresh)
        self.btn["refresh"].setVisible(on_refresh is not None)
        row.addWidget(self.address, 1)

        self.search = QLineEdit(self)
        self.search.setObjectName("nfuaCpSearch")
        self.search.setPlaceholderText(search_placeholder or "Search Control Panel")
        self.search.setFixedSize(self.px(220), self.px(26))
        self.search.setClearButtonEnabled(True)
        self._search_action = self.search.addAction(QIcon(), QLineEdit.ActionPosition.TrailingPosition)
        self.search.textChanged.connect(self._searched)
        self.search.installEventFilter(self)
        self.search.setVisible(bool(search))
        row.addSpacing(self.px(6))
        row.addWidget(self.search)

        for seq, fn in (("Alt+Left", self.back), ("Alt+Right", self.forward), ("Alt+Up", self.up),
                        ("Alt+D", self.edit_address), ("Ctrl+L", self.edit_address), ("F4", self.show_list),
                        ("Ctrl+F", self.focus_search), ("F3", self.focus_search), ("Ctrl+E", self.focus_search),
                        ("F5", self.refresh)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(fn)
        self.restyle()
        self._show()

    # ------------------------------------------------------------------ helpers
    def px(self, v):
        return max(1, int(round(v * self.scale)))

    @property
    def location(self):
        return self.history.current

    def _all_paths(self):
        out = [cpanel.path_text(p.id) for p in [cpanel.root(), cpanel.get("all")] + cpanel.categories() + cpanel.pages()]
        return out

    def _pix(self, slot, colour, size=16):
        r = assets.resolve(SLOTS[slot], self.px(size))
        return qassets.pixmap(r, self.px(size), colour, self.devicePixelRatioF() or 1.0, self.which)

    def _icon(self, slot, size=16):
        ic = QIcon()
        ic.addPixmap(self._pix(slot, self.colours["text"], size), QIcon.Mode.Normal)
        ic.addPixmap(self._pix(slot, self.colours["text_disabled"], size), QIcon.Mode.Disabled)
        return ic

    # ------------------------------------------------------------------ look
    def restyle(self, mode=None, colours=None):
        """Colours of MODE ("dark" / "light"; None = the shell's mode now) or a whole table."""
        if colours is None:
            colours = theme.table_for(mode) if mode in ("light", "dark") else theme.colours_now(self.which)
        self.colours = c = colours
        r = self.px(1)
        self.setStyleSheet("""
            #nfuaCpBar {{ background: {pane}; }}
            #nfuaCpBar QToolButton {{ border: {r}px solid transparent; background: transparent; color: {text}; }}
            #nfuaCpBar QToolButton:hover {{ background: {hover}; border-color: {sel}; }}
            #nfuaCpBar QToolButton:pressed {{ background: {sel}; }}
            #nfuaCpBar QToolButton::menu-indicator {{ image: none; width: 0; }}
            #nfuaCpAddress {{ background: {field}; border: {r}px solid {border}; }}
            #nfuaCpAddress[editing="true"] {{ border-color: {focus}; }}
            #nfuaCpAddress[error="true"] {{ border-color: {critical}; }}
            #nfuaCpCrumbs QToolButton {{ padding: 0 {pad}px; }}
            #nfuaCpEdit {{ background: {field}; color: {text}; border: none; selection-background-color: {accent}; }}
            #nfuaCpSearch {{ background: {field}; color: {text}; border: {r}px solid {border}; padding: 0 {pad}px; }}
            #nfuaCpSearch:focus {{ border-color: {focus}; }}
        """.format(pane=c["pane"], text=c["text"], hover=c["hover_list"], sel=c["selected"], field=c["field"],
                   border=c["border"], focus=c["field_border_focus"], critical=c["critical"], accent=c["accent"],
                   r=r, pad=self.px(4)))
        for key, slot in (("back", "back"), ("forward", "forward"), ("up", "up"), ("refresh", "refresh"),
                          ("recent", "down"), ("list", "down")):
            self.btn[key].setIcon(self._icon(slot, 9 if key in ("recent", "list") else 16))
            self.btn[key].setIconSize(self._pix(slot, c["text"], 9 if key in ("recent", "list") else 16).size()
                                      / (self.devicePixelRatioF() or 1.0))
        self._search_action.setIcon(QIcon(self._pix("search", c["text_dim"], 14)))
        if self._crumb_widgets:
            self._show()

    # ------------------------------------------------------------------ the crumbs
    def _parts(self, loc):
        """[(title, Location, children)] of the crumbs of LOC; children = [(title, Location)]."""
        out = []
        for p in cpanel.path(loc.place):
            kids = [(k.title, cpanel.Location(k.id)) for k in cpanel.children(p.id)]
            out.append((p.title, cpanel.Location(p.id), kids))
        for i in range(len(loc.extra)):
            out.append((loc.extra[i][0], cpanel.Location(loc.place, loc.extra[:i + 1]), []))
        if self.extra_children:                          # the app's own levels under each of its crumbs
            for j, (title, l, _k) in enumerate(out):
                if l.place in self.owned:
                    kids = self.extra_children(l.place, l.keys) or []
                    if kids:
                        out[j] = (title, l, [(t, cpanel.Location(l.place, l.extra + ((t, k),))) for t, k in kids])
        return out

    def _show(self):
        for w in self._crumb_widgets:
            w.deleteLater()
        self._crumb_widgets = []
        while self.crumb_row.count():
            self.crumb_row.takeAt(0)
        loc = self.location
        parts = self._parts(loc)
        for i, (title, l, kids) in enumerate(parts):
            b = QToolButton(self.crumbs)
            b.setObjectName("nfuaCpCrumb")
            b.setText(title)
            b.setAutoRaise(True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setFixedHeight(self.px(24))
            b.clicked.connect(lambda _c=False, l=l: self.navigate(l))
            self.crumb_row.addWidget(b)
            self._crumb_widgets.append(b)
            if kids:
                ch = QToolButton(self.crumbs)
                ch.setObjectName("nfuaCpChevron")
                ch.setToolTip("Places in %s" % title)
                ch.setAutoRaise(True)
                ch.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                ch.setFixedSize(self.px(16), self.px(24))
                ch.setIcon(self._icon("chevron", 8))
                nxt = parts[i + 1][1] if i + 1 < len(parts) else None
                ch.clicked.connect(lambda _c=False, ch=ch, kids=kids, nxt=nxt: self._drop(ch, kids, nxt))
                self.crumb_row.addWidget(ch)
                self._crumb_widgets.append(ch)
        self.crumb_row.addStretch(1)
        self.btn["back"].setEnabled(self.history.can_back())
        self.btn["forward"].setEnabled(self.history.can_forward())
        self.btn["recent"].setEnabled(len(self.history.items) > 1)
        self.btn["up"].setEnabled(cpanel.up(loc) is not None)
        self.edit.setText(cpanel.path_text(loc))

    def crumb_texts(self):
        """The crumbs as shown (tests, status lines)."""
        return [w.text() for w in self._crumb_widgets if w.objectName() == "nfuaCpCrumb"]

    def _popup(self, menu, anchor):
        if self._menu is not None:
            self._menu.deleteLater()                   # one drop-down at a time, none piling up
        self._menu = menu
        menu.popup(anchor.mapToGlobal(QPoint(0, anchor.height())))
        return menu

    def _drop(self, anchor, kids, current):
        menu = QMenu(self)
        for title, l in kids:
            act = menu.addAction(title)
            if current is not None and l == current:
                f = QFont(act.font())
                f.setBold(True)
                act.setFont(f)
            act.triggered.connect(lambda _c=False, l=l: self.navigate(l))
        return self._popup(menu, anchor)

    # ------------------------------------------------------------------ moving
    def go(self, place, extra=()):
        """The app moved itself (a link in its content): record and show it; no callback."""
        loc = place if isinstance(place, cpanel.Location) else cpanel.Location(place, extra)
        self.history.visit(loc)
        self._show()
        self.navigated.emit(loc)
        return loc

    def _own(self, loc):
        if self.on_navigate is not None and self.on_navigate(loc.place, loc.keys) is False:
            return False
        return True

    def navigate(self, loc):
        """Go to LOC (a Location or a place id), as the user asked (see the module text)."""
        loc = loc if isinstance(loc, cpanel.Location) else cpanel.Location(loc)
        self.stop_edit()
        if loc.place in self.owned:
            if loc == self.location:
                return loc
            if not self._own(loc):
                return None
            return self.go(loc)
        return self.leave(loc)

    def leave(self, loc):
        """Open another place with its own program."""
        argv = cpanel.open_place(loc.place, self.launch)
        if argv is None:
            self.failed.emit(cpanel.get(loc.place).title)
            return None
        self.left.emit(argv)
        if self.close_on_leave and self.window() is not None:
            self.window().close()
        return argv

    def _step(self, fn):
        before = self.history.index
        loc = fn()
        if loc is None:
            return None
        if not self._own(loc):
            self.history.index = before
            return None
        self._show()
        self.navigated.emit(loc)
        return loc

    def back(self):
        return self._step(self.history.back)

    def forward(self):
        return self._step(self.history.forward)

    def jump(self, i):
        return self._step(lambda: self.history.jump(i))

    def up(self):
        nxt = cpanel.up(self.location)
        return None if nxt is None else self.navigate(nxt)

    def show_recent(self):
        menu = QMenu(self)
        for i, loc in self.history.recent():
            act = menu.addAction(loc.title())
            act.setCheckable(True)
            act.setChecked(i == self.history.index)
            act.triggered.connect(lambda _c=False, i=i: self.jump(i))
        return self._popup(menu, self.btn["recent"])

    def refresh(self):
        if self.on_refresh is not None:
            self.on_refresh()
        self.refreshed.emit()

    # ------------------------------------------------------------------ typing
    def edit_address(self):
        self.address.setProperty("error", "false")
        self.crumbs.hide()
        self.edit.setText(cpanel.path_text(self.location))
        self.edit.show()
        self.address.setProperty("editing", "true")
        self._repolish()
        self.edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.edit.selectAll()

    def show_list(self):
        """F4 / the ▾ at the right end: the field with every place listed."""
        self.edit_address()
        self.completer.setCompletionPrefix("")
        self.completer.complete()
        return self.completer.popup()

    def stop_edit(self):
        if self.edit.isVisible():
            self.completer.popup().hide()
            self.edit.hide()
            self.crumbs.show()
            self.address.setProperty("editing", "false")
            self._repolish()

    def _repolish(self):
        self.address.style().unpolish(self.address)
        self.address.style().polish(self.address)

    def _typed(self):
        text = self.edit.text().strip()
        if not text or text == cpanel.path_text(self.location):
            self.stop_edit()
            return None
        place = cpanel.find(text)
        if place is not None:
            self.stop_edit()
            return self.navigate(cpanel.Location(place.id))
        argv = cpanel.command(text)
        if argv is not None:
            self.stop_edit()
            if self.launch is not None:
                self.launch(argv)
            else:
                from nfua_common import restart
                restart.launch(argv)
            self.left.emit(argv)
            return argv
        self.address.setProperty("error", "true")
        self._repolish()
        self.edit.setToolTip("Can't find “%s”. Check the spelling and try again." % text)
        self.failed.emit(text)
        return None

    # ------------------------------------------------------------------ search
    def focus_search(self):
        if self.search.isVisible():
            self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
            self.search.selectAll()

    def _searched(self, text):
        if self.on_search is not None:
            self.on_search(text)
        self.searched.emit(text)

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.KeyPress and e.key() == Qt.Key.Key_Escape:
            if obj is self.edit:
                self.stop_edit()
                return True
            if obj is self.search and self.search.text():
                self.search.clear()
                return True
        if obj is self.edit and e.type() == QEvent.Type.FocusOut and not self.completer.popup().isVisible():
            self.stop_edit()
        return super().eventFilter(obj, e)
