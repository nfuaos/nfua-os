"""The Game Library window: top bar (search, order, tile size, refresh), views on the left,
the tiles in the middle, the chosen game's panel on the right. Reading the libraries and asking
the other programs happen off the GUI thread."""
import os
import sys
import threading
import time

from PyQt6.QtCore import QEvent, QObject, QPoint, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QIcon, QKeySequence, QPainter, QPen, QShortcut
from PyQt6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QScrollArea,
                             QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from nfua_common import gameactive, restart

from .. import APP, DISPLAY_NAME, launch, library, links, local, profiles, store
from . import look, widgets
from .grid import GameGrid
from .look import C, qc
from .panel import GamePanel

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
SORTS = (("recent", "Last played"), ("name", "Name"), ("playtime", "Play time"))
TILES = (("large", "Large tiles"), ("medium", "Medium tiles"), ("small", "Small tiles"), ("list", "List"))


def app_icon():
    ic = QIcon()
    for s in (16, 24, 32, 48, 64):
        pm = widgets.slot_pixmap("games.app", s, C.get("gold"))
        if pm is not None and not pm.isNull():
            ic.addPixmap(pm)
    return ic


class Worker(QObject):
    library = pyqtSignal(dict)
    links = pyqtSignal(dict)
    steam_done = pyqtSignal(dict)
    cover = pyqtSignal(str, str)           # appid, picture path (one cover arrived)
    covers_done = pyqtSignal()
    start_covers = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sync = False
        self._scan_lock = threading.Lock()
        self._scan_busy = False
        self._scan_again = False

    def steam_apply(self, close=False, allow_running=False, play_gid=None, auto_sync=False, token=None):
        """Steam launch options: apply in the background (close=True: Steam is closed for a moment
        with its own -shutdown and started again quietly unless play_gid will start it);
        emits steam_done(result)."""
        def job():
            from .. import steamopts
            try:
                res = steamopts.apply(close=close, reopen=(close and not play_gid), allow_running=allow_running)
            except steamopts.GameRunning as e:
                res = {"game_running": str(e)}
            except launch.Refused as e:
                res = {"refused": str(e)}
            except Exception as e:
                res = {"error": "%s: %s" % (type(e).__name__, e)}
            if play_gid:
                res["play_gid"] = play_gid
            if auto_sync:
                res["auto_sync"] = True
            if token is not None:
                res["token"] = token
            self.steam_done.emit(res)
        self._go(job)

    def scan(self):
        if self.sync:
            try:
                lib = library.scan()
            except Exception as e:          # a broken file must never take the window down
                lib = {"games": [], "steam": {}, "counts": {}, "error": "%s: %s" % (type(e).__name__, e)}
            self.library.emit(lib)
            return
        with self._scan_lock:
            if self._scan_busy:
                self._scan_again = True
                return
            self._scan_busy = True

        def job():
            while True:
                try:
                    lib = library.scan()
                except Exception as e:          # a broken file must never take the window down
                    lib = {"games": [], "steam": {}, "counts": {}, "error": "%s: %s" % (type(e).__name__, e)}
                self.library.emit(lib)
                with self._scan_lock:
                    if not self._scan_again:
                        self._scan_busy = False
                        return
                    self._scan_again = False
        threading.Thread(target=job, daemon=True, name="nfua-games-read").start()

    def ask_links(self):
        def job():
            try:
                snap = links.snapshot()
            except Exception as e:
                snap = {"available": {}, "error": str(e)}
            self.links.emit(snap)
        self._go(job)

    def _go(self, job):
        if self.sync:
            job()
        else:
            threading.Thread(target=job, daemon=True, name="nfua-games-read").start()


class TopBar(QWidget):
    """Responsive top toolbar: enforces true sizeHint() minimum widths on all buttons/combos,
    lets only the Search field flex-shrink, and wraps cleanly into 2 balanced rows below breakpoint."""

    def __init__(self, lk, parent=None):
        super().__init__(parent)
        self.lk = lk
        px = lk.px
        self._two_rows = None
        self._controls = None
        self._vbox = QVBoxLayout(self)
        self._vbox.setContentsMargins(px(20), px(12), px(16), px(14))
        self._vbox.setSpacing(px(8))
        self._row1 = QHBoxLayout()
        self._row1.setContentsMargins(0, 0, 0, 0)
        self._row1.setSpacing(px(10))
        self._row2 = QHBoxLayout()
        self._row2.setContentsMargins(0, 0, 0, 0)
        self._row2.setSpacing(px(10))
        self._vbox.addLayout(self._row1)

    def setup(self, title, search, show_seg, sort, tiles, pick_btn, add_btn, settings_btn, refresh_btn):
        self._controls = (title, search, show_seg, sort, tiles, pick_btn, add_btn, settings_btn, refresh_btn)
        self.relayout(force=True)

    @staticmethod
    def _clear_layout(lay):
        while lay.count():
            lay.takeAt(0)

    def _lock_min_widths(self):
        if not self._controls:
            return
        title, search, show_seg, sort, tiles, pick_btn, add_btn, settings_btn, refresh_btn = self._controls
        for w in (title, show_seg, sort, tiles, pick_btn, add_btn, settings_btn, refresh_btn):
            w.ensurePolished()
            if isinstance(w, QComboBox):
                w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            w.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            need = max(w.sizeHint().width(), w.minimumSizeHint().width())
            w.setMinimumWidth(need)
        search.ensurePolished()
        smin = max(self.lk.px(160), search.minimumSizeHint().width())
        search.setMinimumWidth(smin)
        search.setMaximumWidth(max(smin, self.lk.px(320)))
        search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def _row_min_width(self, widgets_list, gaps=0):
        px = self.lk.px
        m = self._vbox.contentsMargins()
        sp = self._row1.spacing()
        total = m.left() + m.right() + gaps
        if widgets_list:
            total += sp * (len(widgets_list) - 1)
        for w in widgets_list:
            total += w.minimumWidth()
        return total

    def breakpoint_width(self):
        if not self._controls:
            return 0
        title, search, show_seg, sort, tiles, pick_btn, add_btn, settings_btn, refresh_btn = self._controls
        return self._row_min_width(
            [title, search, show_seg, sort, tiles, pick_btn, add_btn, settings_btn, refresh_btn],
            gaps=self.lk.px(8),
        )

    def relayout(self, force=False):
        if not self._controls:
            return
        self._lock_min_widths()
        title, search, show_seg, sort, tiles, pick_btn, add_btn, settings_btn, refresh_btn = self._controls
        r1_two = self._row_min_width([title, search, show_seg], gaps=self.lk.px(8))
        r2_two = self._row_min_width([sort, tiles, pick_btn, add_btn, settings_btn, refresh_btn])
        self.setMinimumWidth(max(r1_two, r2_two))
        avail = self.width()
        if avail <= 0 and self.parentWidget() is not None:
            avail = self.parentWidget().width()
        need_1row = self.breakpoint_width()
        two_rows = avail > 0 and avail < need_1row
        if not force and two_rows == self._two_rows:
            return
        self._two_rows = two_rows
        self._clear_layout(self._row1)
        self._clear_layout(self._row2)
        if self._vbox.indexOf(self._row2) >= 0:
            self._vbox.removeItem(self._row2)
        gap = self.lk.px(8)
        self._row1.addWidget(title)
        self._row1.addSpacing(gap)
        self._row1.addWidget(search, 1)
        self._row1.addStretch(0)
        self._row1.addWidget(show_seg)
        if two_rows:
            self._row2.addWidget(sort)
            self._row2.addWidget(tiles)
            self._row2.addStretch(1)
            self._row2.addWidget(pick_btn)
            self._row2.addWidget(add_btn)
            self._row2.addWidget(settings_btn)
            self._row2.addWidget(refresh_btn)
            self._vbox.addLayout(self._row2)
        else:
            for w in (sort, tiles, pick_btn, add_btn, settings_btn, refresh_btn):
                self._row1.addWidget(w)
        self._vbox.activate()
        self.updateGeometry()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()

    def changeEvent(self, e):
        if e.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange, QEvent.Type.Polish):
            self.relayout(force=True)
        super().changeEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), look.carbon_brush(self.lk.s))
        w = max(1, self.lk.px(2))
        p.setPen(QPen(qc("gold_line"), w))
        p.drawLine(0, self.height() - w // 2 - 1, self.width(), self.height() - w // 2 - 1)
        p.end()


class Toast(QLabel):
    def __init__(self, lk, parent):
        super().__init__(parent)
        self.lk = lk
        self.setWordWrap(True)
        self.hide()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def say(self, text, ms=6000, warn=False):
        self.setText(text)
        self.warn = warn
        self.setStyleSheet("QLabel { background:%s; color:%s; border:%dpx solid %s; padding:%dpx %dpx; }"
                           % (C["card"], C["text"], max(1, self.lk.px(1)), C["danger"] if warn else C["accent"],
                              self.lk.px(8), self.lk.px(14)))
        self.setFont(self.lk.font(12))
        par = self.parent()
        w = min(par.width() - self.lk.px(40), self.lk.px(560))
        self.setFixedWidth(max(self.lk.px(200), w))
        self.adjustSize()
        self.move((par.width() - self.width()) // 2, par.height() - self.height() - self.lk.px(20))
        self.show()
        self.raise_()
        self.timer.start(ms)


class LibraryWindow(QMainWindow):
    def __init__(self, lk, follow=None):
        super().__init__()
        self.lk = lk
        self.follow = follow
        self.settings = store.settings()
        self.lib = {"games": [], "counts": {}, "steam": {}}
        self.snap = {}
        self.view = self.settings["start_view"]
        self.search_text = ""
        self.last_scan = 0.0
        self.pending_select = None
        self.started = {}                  # game id -> monotonic time of a start from here
        self._fsw_dirty = False
        px = lk.px
        self.setWindowTitle(DISPLAY_NAME)
        self.setWindowIcon(app_icon())
        self.resize(px(1480), px(920))
        self.setMinimumSize(px(900), px(560))
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        # top bar
        self.top = TopBar(lk)
        self.title = QLabel(DISPLAY_NAME.upper())
        self.title.setFont(lk.heading(17, 3))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search games")
        self.search.setClearButtonEnabled(True)
        # 320 px when there is room, down to 160 px on narrow windows (only Search flex-shrinks)
        self.search.setMinimumWidth(px(160))
        self.search.setMaximumWidth(px(320))
        self.search.textChanged.connect(self._search)
        self.show_seg = widgets.Segmented(lk, [("installed", "Installed"), ("not_installed", "Not installed"),
                                               ("all", "All")])
        self.show_value = self.settings["show"]      # the last filter (user 2026-11-20: kept across starts)
        self._first_fill = True
        self.show_seg.set_value(self.show_value)
        self.show_seg.changed.connect(self.set_show)
        self.sort = QComboBox()
        for k, t in SORTS:
            self.sort.addItem(t, k)
        self.sort.setCurrentIndex(max(0, self.sort.findData(self.settings["sort"])))
        self.sort.currentIndexChanged.connect(lambda _i: self._setting("sort", self.sort.currentData()))
        self.tiles = QComboBox()
        for k, t in TILES:
            self.tiles.addItem(t, k)
        self.tiles.setToolTip("View: tiles (three sizes) or a list (for big libraries)")
        self.tiles.setCurrentIndex(max(0, self.tiles.findData(
            "list" if self.settings["layout"] == "list" else self.settings["tile_size"])))
        self.tiles.currentIndexChanged.connect(lambda _i: self._view_chosen(self.tiles.currentData()))
        from PyQt6.QtWidgets import QPushButton as _QPB
        self.pick_btn = _QPB("What to &play?")
        self.pick_btn.setToolTip("A few games picked at random from the ones shown, for when you cannot choose")
        self.pick_btn.clicked.connect(self.what_to_play)
        self.add_btn = _QPB("&Add a game...")
        self.add_btn.setToolTip("Install a game from its setup file, or add a game that is already unpacked")
        add_menu = QMenu(self.add_btn)
        add_menu.addAction("From a &setup file or program...", self.add_game_file)
        add_menu.addAction("From an &unpacked game folder...", self.add_game_folder)
        self.add_btn.setMenu(add_menu)
        self.settings_btn = _QPB("Se&ttings...")
        self.settings_btn.clicked.connect(self.open_settings)
        self.refresh_btn = QToolButton()
        self.refresh_btn.setToolTip("Read the libraries again (F5)")
        self.refresh_btn.clicked.connect(self.reload)
        self.top.setup(self.title, self.search, self.show_seg, self.sort, self.tiles,
                       self.pick_btn, self.add_btn, self.settings_btn, self.refresh_btn)
        root.addWidget(self.top)
        # body
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.nav_box = QWidget()
        self.nav_box.setObjectName("nav")
        self.nav_box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.nav_box.setFixedWidth(px(236))
        nv = QVBoxLayout(self.nav_box)
        nv.setContentsMargins(0, px(14), 0, px(14))
        nv.setSpacing(px(6))
        self.nav = widgets.NavList(lk, [(v, store.VIEW_TITLES[v]) for v in store.VIEWS])
        self.nav.set_current(self.view)
        self.nav.chosen.connect(self.set_view)
        nv.addWidget(self.nav)
        nv.addStretch(1)
        self.links_lbl = QLabel("")
        self.links_lbl.setObjectName("dim")
        self.links_lbl.setWordWrap(True)
        self.links_lbl.setFont(lk.font(11))
        self.links_lbl.setContentsMargins(px(20), 0, px(14), 0)
        nv.addWidget(self.links_lbl)
        from PyQt6.QtWidgets import QPushButton
        self.steam_status = QLabel("")
        self.steam_status.setObjectName("dim")
        self.steam_status.setWordWrap(True)
        self.steam_status.setFont(lk.font(11))
        self.steam_status.setContentsMargins(px(20), px(6), px(14), 0)
        nv.addWidget(self.steam_status)
        self.connect_btn = QPushButton("Connect Steam &library...")
        self.connect_btn.setToolTip("Optional: all games you own on Steam, also those this PC has never seen")
        self.connect_btn.clicked.connect(self.connect_steam)
        self.steam_setup_btn = QPushButton("Set up &Steam games")
        self.steam_setup_btn.clicked.connect(lambda: self.setup_steam(close=True))
        self.steam_undo = QPushButton("&Undo Steam setup")
        self.steam_undo.clicked.connect(self.undo_steam_options)
        for b in (self.steam_setup_btn, self.steam_undo, self.connect_btn):
            row = QHBoxLayout()
            row.setContentsMargins(px(20), 0, px(14), 0)
            row.addWidget(b)
            nv.addLayout(row)
        self.steam_lbl = QLabel("")
        self.steam_lbl.setObjectName("faint")
        self.steam_lbl.setWordWrap(True)
        self.steam_lbl.setFont(lk.font(11))
        self.steam_lbl.setContentsMargins(px(20), 0, px(14), 0)
        nv.addWidget(self.steam_lbl)
        body.addWidget(self.nav_box)
        self.loader = widgets.CoverLoader(self)
        self.grid = GameGrid(lk, self.loader)
        self.grid.size_name = self.settings["tile_size"]
        self.grid_scroll = QScrollArea()
        self.grid_scroll.setObjectName("gridScroll")
        self.grid_scroll.setWidgetResizable(True)
        self.grid_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.grid_scroll.setWidget(self.grid)
        self.grid_scroll.verticalScrollBar().setSingleStep(px(60))
        mid = QWidget()
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(0)
        self.setup_card = self._make_setup_card()
        mv.addWidget(self.setup_card)
        from .picks_card import PicksCard
        self.picks_card = PicksCard(lk, self.loader)
        self.pick_all = bool(self.settings["pick_not_installed"])
        self.picks_card.all_box.blockSignals(True)
        self.picks_card.all_box.setChecked(self.pick_all)
        self.picks_card.all_box.blockSignals(False)
        self.picks_card.play.connect(self.play)
        self.picks_card.choose.connect(self.select_game)
        self.picks_card.snooze.connect(self.not_this_one)
        self.picks_card.shuffle.connect(lambda: self.what_to_play(again=True))
        self.picks_card.include.connect(self._pick_include)
        self.picks_card.closed.connect(self.picks_card.hide)
        mv.addWidget(self.picks_card)
        self.owned_hint = QLabel("Steam games used on this PC. Connect your Steam library (bottom left) for the full list.")
        self.owned_hint.setObjectName("dim")
        self.owned_hint.setWordWrap(True)
        self.owned_hint.setContentsMargins(px(22), px(12), px(22), 0)
        self.owned_hint.hide()
        mv.addWidget(self.owned_hint)
        from PyQt6.QtWidgets import QStackedWidget
        from .gamelist import GameList
        self.list = GameList(lk, self.loader)
        self.list.restore_sort(self.settings["list_sort"], self.settings["list_sort_desc"])
        self.list.sort_changed.connect(self._list_sort_changed)
        self.views = QStackedWidget()
        self.views.addWidget(self.grid_scroll)
        self.views.addWidget(self.list)
        self.views.setCurrentWidget(self.list if self.settings["layout"] == "list" else self.grid_scroll)
        mv.addWidget(self.views, 1)
        body.addWidget(mid, 1)
        self.panel = GamePanel(lk, self.loader)
        self.panel_scroll = QScrollArea()
        self.panel_scroll.setObjectName("panelScroll")
        self.panel_scroll.setWidgetResizable(True)
        self.panel_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.panel_scroll.setWidget(self.panel)
        self.panel_scroll.setFixedWidth(px(500))
        body.addWidget(self.panel_scroll)
        root.addLayout(body, 1)
        self.toast = Toast(lk, central)
        # wiring
        for v in (self.grid, self.list):
            v.selected.connect(self.show_game)
            v.activated.connect(self.play)
            v.menu.connect(self.context_menu)
        self.panel.changed.connect(self.change)
        self.panel.play.connect(self.play)
        self.panel.tool.connect(self.run_tool)
        self.panel.copy.connect(self.copy_text)
        self.panel.cover.connect(self.choose_cover)
        self.panel.steam_option.connect(self._steam_option_toggled)
        self.panel.steam_action.connect(self.steam_action)
        self.panel.steam_apply_now.connect(lambda: self.apply_steam_options(close=True))
        self.pending_steam = set()
        self._pending_told = set()
        self._installed_before = None
        self._steam_was_running = None
        self._steam_applying = False
        self._steam_apply_token = 0
        self._apply_play_gid = None
        self._pending_play_opts = None
        self.worker = Worker(self)
        self.worker.library.connect(self._library)
        self.worker.links.connect(self._links)
        self.worker.steam_done.connect(self._steam_done)
        self.worker.cover.connect(self._cover_ready)
        self.worker.start_covers.connect(self.fetch_covers)
        self.pending_toast = None
        self.pending_play = None
        for seq, fn in (("Ctrl+F", self.search.setFocus), ("F5", self.reload), ("Ctrl+R", self.reload),
                        ("Escape", self._escape)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(fn)
        self.poll = QTimer(self)
        self.poll.setInterval(4000)
        self.poll.timeout.connect(self._poll)
        self.steam_poll = QTimer(self)
        self.steam_poll.setInterval(4000)
        self.steam_poll.timeout.connect(self._check_steam_exit)
        self.restyle_icons()

    # --- data
    def reload(self):
        self.refresh_btn.setEnabled(False)
        self.worker.scan()
        self.worker.ask_links()

    def _library(self, lib):
        self.lib = lib
        self.last_scan = time.monotonic()
        self.refresh_btn.setEnabled(True)
        self._counts()
        self._watch_steam()
        st = lib.get("steam") or {}
        if lib.get("error"):
            self.steam_lbl.setText("Could not read the libraries: %s" % lib["error"])
        elif st.get("root"):
            libs = st.get("libraries") or []
            off = sum(1 for x in libs if not x.get("available"))
            self.steam_lbl.setText("Steam %s · %d librar%s%s" % ("running" if st.get("running") else "not running",
                                                                 len(libs), "y" if len(libs) == 1 else "ies",
                                                                 " (%d not connected)" % off if off else ""))
        else:
            self.steam_lbl.setText("Steam is not installed")
        self.update_steam_status()
        self._steam_pending_check()
        if self._first_fill and lib.get("games"):
            self._first_fill = False
            if not self.visible_games() and (self.show_value != "all" or self.view != "all"):
                # the kept filter would show nothing at this start: All (not saved, no note)
                self.show_value, self.view = "all", "all"
                self.show_seg.set_value("all")
                self.nav.set_current("all")
                self._counts()
        self.refill()
        if self.pending_toast:
            self.toast.say(self.pending_toast)
            self.pending_toast = None
        if self.pending_select:
            g = library.find(self.lib, self.pending_select)
            self.pending_select = None
            if g:
                if not library.matches(g, self.view, self.search_text):
                    self.set_view("all")
                self.gv.select(g["id"])
        if getattr(self, "pending_play", None):
            gid, self.pending_play = self.pending_play, None
            opts = getattr(self, "_pending_play_opts", None) or {}
            self._pending_play_opts = None
            if library.find(self.lib, gid):
                self.play(gid, asked=bool(opts.get("asked")), skip_pending=bool(opts.get("skip_pending")),
                          applied=bool(opts.get("applied")))
            elif opts.get("reopen_on_fail"):
                from .. import steamopts
                steamopts.reopen_steam()
        self._update_poll()

    def _counts(self):
        show = self.show_value
        gs = self.lib.get("games", [])
        self.nav.counts = {v: sum(1 for g in gs if library.matches(g, v, "", show)) for v in store.VIEWS}
        self.nav.update()
        n = {k: sum(1 for g in gs if library.matches(g, "all", "", k)) for k in library.SHOW}
        self.show_seg.set_items([("installed", "Installed (%d)" % n["installed"]),
                                  ("not_installed", "Not installed (%d)" % n["not_installed"]),
                                  ("all", "All (%d)" % n["all"])])
        self.top.relayout(force=True)

    def _keep(self, **values):
        """The view state, kept across starts (quietly: a full disk must not disturb the window)."""
        from nfua_common import config
        try:
            config.merge_write(store.settings_path(), values)
        except (OSError, ValueError):
            pass
        self.settings = store.settings()

    def _list_sort_changed(self, name, desc):
        self._keep(list_sort=name, list_sort_desc=bool(desc))

    def set_show(self, value):
        """Installed / Not installed / All (the row of buttons at the top); kept across starts."""
        if value not in library.SHOW:
            return
        self.show_value = value
        if self.settings.get("show") != value:
            self._keep(show=value)
        self.show_seg.set_value(value)
        self._counts()
        self.refill()

    def _watch_steam(self):
        """Steam's install folders: a new or changed appmanifest (install / uninstall / progress)
        reads the libraries again (after a short pause; paused while hidden or covered)."""
        from PyQt6.QtCore import QFileSystemWatcher
        if getattr(self, "fsw", None) is None:
            self.fsw = QFileSystemWatcher(self)
            self.fsw_timer = QTimer(self)
            self.fsw_timer.setSingleShot(True)
            self.fsw_timer.setInterval(1500)
            self.fsw_timer.timeout.connect(self._fsw_fire)
            self.fsw.directoryChanged.connect(self._fsw_event)
            self.fsw.fileChanged.connect(self._fsw_event)
        want = set()
        for lb in (self.lib.get("steam") or {}).get("libraries") or []:
            d = os.path.join(lb["path"], "steamapps")
            if lb.get("available") and os.path.isdir(d):
                want.add(d)
        for g in self.lib.get("games", []):
            if g.get("installing") and g.get("library"):
                f = os.path.join(g["library"], "steamapps", "appmanifest_%s.acf" % g["appid"])
                if os.path.isfile(f):
                    want.add(f)
        gd = local.games_dir()
        if os.path.isdir(gd):
            want.add(gd)                     # a game added, removed or finished in the Games folder
        have = set(self.fsw.directories()) | set(self.fsw.files())
        if have - want:
            self.fsw.removePaths(list(have - want))
        if want - have:
            self.fsw.addPaths(list(want - have))

    def _links(self, snap):
        self.snap = snap
        av = snap.get("available") or {}
        parts = []
        gm = snap.get("gamemode") or {}
        if av.get(links.GAMEMODE):
            parts.append("Game Mode: %s" % ("on" if gm.get("on") else "off"))
        if av.get(links.PRESETS):
            parts.append("Presets: %d" % len(snap.get("presets") or []))
        if av.get(links.OVERLAY):
            parts.append("Overlay HUD: %s" % (snap.get("hud") or "n/a"))
        self.links_lbl.setText("\n".join(parts) if parts else "Game Mode, Presets and the overlay are not installed")
        self.show_game(self.gv.current or "")

    def visible_games(self):
        gs = [g for g in self.lib.get("games", []) if library.matches(g, self.view, self.search_text, self.show_value)]
        sort = self.settings["sort"]
        if self.view == "recent" or sort == "recent":
            gs.sort(key=lambda g: (-g["last_played"], g["sort_name"]))
        elif sort == "name":
            gs.sort(key=lambda g: g["sort_name"])
        else:
            gs.sort(key=lambda g: (-g["playtime"], g["sort_name"]))
        gs.sort(key=lambda g: not library.is_installed(g))     # games to play right away first (stable)
        return gs

    def refill(self):
        st = store.settings()
        self.owned_hint.setVisible(self.show_value != "installed" and not st["steam_online"]
                                   and bool((self.lib.get("steam") or {}).get("root")))
        gs = self.visible_games()
        if self.search_text:
            self.gv.empty_text = "No game matches “%s”." % self.search_text
        elif self.view == "all":
            self.gv.empty_text = ("No games found. Steam games appear here when Steam is installed; other games "
                                    "from the folder %s, from game menu entries, or added here." % self.lib.get("games_dir", "Games"))
        elif self.show_value == "not_installed":
            self.gv.empty_text = "Every Steam game this PC knows is installed."
        else:
            self.gv.empty_text = "Nothing in %s." % store.VIEW_TITLES[self.view]
        self.gv.set_games(gs)
        self.show_game(self.gv.current or "")

    def game(self, gid):
        for g in self.lib.get("games", []):
            if g["id"] == gid:
                return g
        return None

    def show_game(self, gid):
        self.panel.all_steam_options = bool(store.settings().get("steam_options_all"))
        g = self.game(gid) if gid else None
        prof = profiles.get(gid) if g else dict(profiles.DEFAULTS)
        plan = None
        if g is not None:
            try:
                plan = launch.plan(g, prof, self.snap or {"available": {}}, lookup=False)
            except Exception as e:
                plan = {"notes": ["Plan failed: %s" % e]}
        self.panel.set_game(g, prof, self.snap, plan)

    def select_game(self, gid):
        g = library.find(self.lib, gid) if self.lib.get("games") else None
        if g is None:
            self.pending_select = gid
            return False
        if not library.matches(g, self.view, self.search_text, self.show_value):
            if not library.matches(g, "all" if not g["hidden"] else "hidden", "", self.show_value):
                self.set_show("all")
            if not library.matches(g, self.view, self.search_text, self.show_value):
                self.search.clear()
                self.set_view("all" if not g["hidden"] else "hidden")
        self.gv.select(g["id"])
        return True

    # --- user actions
    def set_view(self, view):
        if view not in store.VIEWS:
            return
        self.view = view
        self.nav.set_current(view)
        if view != "hidden" and self.settings.get("start_view") != view:
            self._keep(start_view=view)
        self.refill()

    @property
    def gv(self):
        """The games view on show: the tile grid or the list (same calls)."""
        lst = getattr(self, "list", None)
        return lst if lst is not None and self.views.currentWidget() is lst else self.grid

    def _view_chosen(self, value):
        """The view box: a tile size, or the list (both remembered)."""
        if value == "list":
            self._setting("layout", "list")
        else:
            if self.settings["layout"] != "tiles":
                store.save("layout", "tiles")
            self._setting("tile_size", value)
            self.apply_setting("layout", "tiles")

    def set_layout(self, layout):
        old = self.gv
        want = self.list if layout == "list" else self.grid_scroll
        if self.views.currentWidget() is want:
            return
        cur = old.current
        self.views.setCurrentWidget(want)
        self.refill()
        if cur:
            self.gv.select(cur, emit=False)
            self.gv.ensure_visible(cur)
        self.gv.setFocus()

    # --- What to play?
    def _pick_pool(self):
        """Candidate pool for 'What to play?': honors current sidebar/search filters; when
        'Also games that are not installed' is checked on the Installed tab, do not restrict
        candidates to installed games."""
        show = "all" if (self.pick_all and self.show_value == "installed") else self.show_value
        if show == self.show_value:
            return self.visible_games()
        return [g for g in self.lib.get("games", []) if library.matches(g, self.view, self.search_text, show)]

    def what_to_play(self, again=False, keep=()):
        """Draw up to five games from the current view/search (installed only unless the box is ticked)."""
        from .. import picks
        pool = self._pick_pool()
        exclude = [p["id"] for p in self.picks_card.picks] if again else []
        n_fit = self.picks_card.capacity()
        got = picks.pick(pool, n=n_fit, include_not_installed=self.pick_all, exclude=exclude)
        if keep:
            kept = [p for p in self.picks_card.picks if p["id"] in keep]
            fresh = [p for p in picks.pick(pool, n=n_fit, include_not_installed=self.pick_all,
                                           exclude=[p["id"] for p in self.picks_card.picks])
                     if p["id"] not in keep]
            got = kept + fresh[:n_fit - len(kept)]
        by_id = {g["id"]: g for g in self.lib.get("games", [])}
        n = sum(1 for g in pool if self.pick_all or g.get("installed", True) is not False)
        expanded = self.pick_all and self.show_value == "installed" and n > len(self.visible_games())
        sub = ("from %d game%s" if expanded else "from %d game%s shown") % (n, "" if n == 1 else "s")
        self.picks_card.show_picks(got, by_id, sub)
        return got

    def not_this_one(self, gid):
        from .. import picks
        picks.snooze(gid)
        g = self.game(gid)
        self.toast.say("%s is left out of the picks for a month." % (g["name"] if g else gid), ms=3000)
        self.what_to_play(keep=[p["id"] for p in self.picks_card.picks if p["id"] != gid])

    def _pick_include(self, on):
        self.pick_all = bool(on)
        try:
            store.save("pick_not_installed", self.pick_all)     # the user's choice lasts
        except Exception as e:
            self.toast.say(str(e), warn=True)
        self.settings = store.settings()
        self.what_to_play()

    def _search(self, text):
        self.search_text = text.strip()
        self.refill()

    def _escape(self):
        if self.search.text():
            self.search.clear()
            self.gv.setFocus()

    def _setting(self, key, value):
        try:
            store.save(key, value)
        except Exception as e:
            self.toast.say(str(e), warn=True)
            return
        self.apply_setting(key, value)

    def apply_setting(self, key, value):
        self.settings = store.settings()
        if key == "tile_size":
            self.grid.size_name = self.settings["tile_size"]
            if self.settings["layout"] != "list":
                i = self.tiles.findData(self.settings["tile_size"])
                if i != self.tiles.currentIndex():
                    self.tiles.blockSignals(True)
                    self.tiles.setCurrentIndex(i)
                    self.tiles.blockSignals(False)
            self.grid.relayout()
        elif key == "layout":
            want = "list" if self.settings["layout"] == "list" else self.settings["tile_size"]
            i = self.tiles.findData(want)
            if i != self.tiles.currentIndex():
                self.tiles.blockSignals(True)
                self.tiles.setCurrentIndex(i)
                self.tiles.blockSignals(False)
            self.set_layout(self.settings["layout"])
        elif key == "show":
            self.set_show(self.settings["show"])
        elif key == "sort":
            i = self.sort.findData(self.settings["sort"])
            if i != self.sort.currentIndex():
                self.sort.setCurrentIndex(i)
            self.list.reset_sort()
            self.refill()
        elif key in ("steam_options_all", "steam_setup_asked"):
            self.update_steam_status()
        elif key == "theme" and self.follow is not None:
            self.follow.set_pin(self.settings["theme"])

    def change(self, gid, change):
        g = self.game(gid)
        if g is None:
            return
        try:
            launch.set_choice(g, change)
        except launch.Refused as e:
            self.toast.say(str(e), warn=True)
            self.show_game(gid)
            return
        except ValueError as e:
            self.toast.say(str(e), warn=True)
            self.show_game(gid)
            return
        if "favourite" in change or "hidden" in change or "cover" in change:
            g["favourite"] = profiles.get(gid)["favourite"]
            g["hidden"] = profiles.get(gid)["hidden"]
            if "cover" in change:
                self.reload()
                return
            self.refill()
            if self.gv.current != gid and library.matches(g, self.view, self.search_text):
                self.gv.select(gid)
        else:
            self.show_game(gid)

    def _steam_busy(self, exclude_appid=None):
        from .. import steamopts
        return steamopts.steam_busy(self.lib, exclude_appid=exclude_appid)

    def _apply_and_play(self, gid, allow_running=False):
        from .. import steam
        g = self.game(gid)
        if g is None:
            return None
        if self._steam_applying or self._apply_play_gid:
            self.toast.say("Steam settings are already being applied ...", ms=9000)
            return None
        self._steam_applying = True
        self._steam_apply_token += 1
        tok = self._steam_apply_token
        self._apply_play_gid = gid
        self.steam_poll.stop()
        if steam.steam_running():
            self.toast.say("Applying Steam settings for %s (restarting Steam for a few seconds) ..." % g["name"],
                           ms=90000)
        else:
            self.toast.say("Applying Steam settings for %s ..." % g["name"], ms=90000)
        self.worker.steam_apply(close=True, allow_running=allow_running, play_gid=gid, token=tok)
        return None

    def play(self, gid, asked=False, skip_pending=False, applied=False):
        """Play: checks, then (Settings: Ask before starting a game) "Start <game>?" first; if the
        game has pending Steam settings, applies them cleanly before launching (or asks when Steam
        is running and another Steam game or download is active). Returns an open confirmation
        dialog or None."""
        g = self.game(gid)
        if g is None:
            return None
        if g.get("running"):
            self.toast.say("%s is running." % g["name"])
            return None
        if g.get("installing"):
            self.toast.say("%s is being installed by Steam." % g["name"])
            return None
        if g.get("installed") is False and g.get("source") == "steam":
            self.steam_action(gid, "install")
            return None
        why = launch.gate()
        if why:
            self.toast.say(why, warn=True)
            return None
        pl = launch.plan(g, None, self.snap or None, lookup=False)
        if pl.get("refused"):
            self.toast.say(pl["refused"], warn=True)
            return None
        argv = [sys.executable, os.path.join(HERE, "run.py"), "--play-wait", g["id"]]
        why = launch.fenced(argv)
        if why:
            self.toast.say(why, warn=True)
            return None
        if not asked and store.settings()["confirm_play"]:
            from .installer import PlayDialog
            dlg = PlayDialog(self.lk, g, self)
            dlg.accepted.connect(lambda: self.play(gid, asked=True, skip_pending=skip_pending))
            dlg.rejected.connect(lambda: self.toast.say("%s was not started." % g["name"]))
            self._play_dlg = dlg
            dlg.show()
            return dlg
        if not skip_pending and g.get("source") == "steam" and g.get("appid") and g.get("appid") in self.pending_steam:
            if self._steam_applying or self._apply_play_gid:
                self.toast.say("Steam settings are already being applied ...", ms=9000)
                return None
            from .. import steam
            busy = self._steam_busy(exclude_appid=g.get("appid")) if steam.steam_running() else {"running": [], "downloads": []}
            if busy["running"] or busy["downloads"]:
                from .installer import PendingSteamPlayDialog
                dlg = PendingSteamPlayDialog(self.lk, g, busy, self)

                def _on_choice(act):
                    if act == "apply":
                        self._apply_and_play(gid, allow_running=True)
                    elif act == "raw":
                        self.play(gid, asked=True, skip_pending=True)
                    else:
                        self.toast.say("%s was not started." % g["name"])

                dlg.choice.connect(_on_choice)
                self._pending_play_dlg = dlg
                dlg.show()
                return dlg
            return self._apply_and_play(gid, allow_running=False)
        try:
            from nfua_common import paths, scale
            env = dict(os.environ) if paths.in_test() else scale.child_env()
            restart.start_detached(argv, env)
        except OSError as e:
            self.toast.say("Could not start: %s" % e, warn=True)
            return None
        self.started[g["id"]] = time.monotonic()
        if applied:
            self.toast.say("Steam settings applied. Starting %s ..." % g["name"])
        elif g.get("source") == "steam" and g.get("appid") in self.pending_steam:
            self.toast.say("Starting %s ... The performance overlay and per-game settings apply after Steam is "
                           "closed once." % g["name"], ms=9000)
        else:
            self.toast.say("Starting %s ..." % g["name"])
        self._update_poll()
        return None

    # --- Steam launch options (opt-in: the per-game box, the all-games box)
    def _make_setup_card(self):
        """The first-start card: one click sets every Steam game up (no code shown)."""
        from PyQt6.QtWidgets import QPushButton
        px = self.lk.px
        card = widgets.Card(self.lk)
        outer = QWidget()
        ol = QVBoxLayout(outer)
        ol.setContentsMargins(px(22), px(18), px(22), px(4))
        ol.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(px(20), px(16), px(20), px(16))
        lay.setSpacing(px(8))
        title = QLabel("SET UP YOUR STEAM GAMES")
        title.setFont(self.lk.heading(14, 2))
        lay.addWidget(title)
        text = QLabel("So the performance overlay (Alt+R), Game Mode and each game's own settings work in your Steam "
                      "games, the Game Library adds itself to how Steam starts them. Your own Steam settings stay, "
                      "and new games are set up by themselves. Steam closes for a moment while this is done and "
                      "opens again. You can undo it at any time.")
        text.setWordWrap(True)
        lay.addWidget(text)
        row = QHBoxLayout()
        self.setup_yes = QPushButton("Set up &all games")
        self.setup_yes.setObjectName("primary")
        self.setup_yes.clicked.connect(lambda: self.setup_steam(close=True))
        self.setup_no = QPushButton("&Not now")
        self.setup_no.clicked.connect(self.setup_not_now)
        row.addWidget(self.setup_yes)
        row.addWidget(self.setup_no)
        row.addStretch(1)
        lay.addLayout(row)
        outer.hide()
        return outer

    def update_steam_status(self):
        from .. import steamopts
        self.settings = store.settings()
        has_steam = bool((self.lib.get("steam") or {}).get("root")) and any(
            g["source"] == "steam" for g in self.lib.get("games", []))
        on = bool(self.settings.get("steam_options_all"))
        recs = steamopts.records()
        self.setup_card.setVisible(has_steam and not on and not self.settings.get("steam_setup_asked"))
        self.steam_status.setVisible(has_steam)
        self.connect_btn.setVisible(bool((self.lib.get("steam") or {}).get("root")))
        self.connect_btn.setText("Steam library: connected \u2713" if self.settings.get("steam_online")
                                 else "Connect Steam &library...")
        self.steam_setup_btn.setVisible(has_steam and not on)
        self.steam_undo.setVisible(has_steam and (on or bool(recs)))
        if on:
            self.steam_status.setText("Steam games: set up automatically \u2713")
        elif recs:
            self.steam_status.setText("Steam games: some set up")
        else:
            self.steam_status.setText("Steam games: not set up")
        self.panel.steam_records = recs
        self.panel.all_steam_options = on
        self.panel.steam_running = bool((self.lib.get("steam") or {}).get("running"))

    def steam_pending(self):
        """App ids of installed Steam games the setup wants (the all-games switch or the game's own) whose
        Steam launch option is not there yet: e.g. a game installed while Steam was running."""
        from .. import steamopts
        gs = [g for g in self.lib.get("games", []) if g["source"] == "steam" and g.get("installed", True)
              and not g.get("installing")]
        if not gs:
            return set()
        want = steamopts.wanted(gs, self.settings, profiles.all_profiles())
        by = {g["appid"]: g for g in gs}
        return {a for a, w in want.items() if w and a in by and not launch.has_wrapper(by[a])}

    def _steam_pending_check(self):
        """After every read of the libraries: games waiting for their Steam setup arm the watcher (it
        writes right after Steam has closed; one watcher at a time); a game Steam has just installed
        while it runs gets one note. When Steam transitions from running -> stopped while pending_steam
        is non-empty, triggers an automatic VDF sync immediately. Nothing is written while Steam runs."""
        from .. import steamopts
        try:
            self.pending_steam = self.steam_pending()
        except Exception:
            self.pending_steam = set()
        self.panel.pending_steam = self.pending_steam
        installed_now = {g["id"] for g in self.lib.get("games", []) if g["source"] == "steam"
                         and g.get("installed", True) and not g.get("installing")}
        before, self._installed_before = self._installed_before, installed_now
        running = bool((self.lib.get("steam") or {}).get("running"))
        was_running, self._steam_was_running = self._steam_was_running, running
        if not self.pending_steam or launch.gate():
            self._update_steam_poll()
            return
        if not running:
            self._update_steam_poll()
            if was_running is True and not self._steam_applying:
                QTimer.singleShot(0, self._sync_pending_steam)
            return
        self._ensure_watcher()
        steamopts.wake_watcher()
        self._update_steam_poll()
        if before is None:
            return
        fresh = [g for g in self.lib["games"] if g["id"] in installed_now - before
                 and g.get("appid") in self.pending_steam and g["id"] not in self._pending_told]
        if fresh:
            self._pending_told.update(g["id"] for g in fresh)
            self.pending_toast = ("%s is installed. The performance overlay and its settings apply after Steam is "
                                  "closed once." % ", ".join(g["name"] for g in fresh[:3]))

    def _refresh_pending_ui(self, steam_running=None):
        """Recompute pending_steam from current settings/profiles, sync panel button/notice,
        and arm/disarm steam_poll accordingly."""
        from .. import steam
        self.settings = store.settings()
        try:
            self.pending_steam = self.steam_pending()
        except Exception:
            self.pending_steam = set()
        if steam_running is None:
            steam_running = steam.steam_running() if (self.lib.get("steam") or {}).get("root") else False
        self._steam_was_running = bool(steam_running)
        self.panel.pending_steam = self.pending_steam
        self.panel.steam_running = bool(steam_running)
        if self.gv.current:
            self.show_game(self.gv.current)
        self._update_steam_poll()

    def _sync_pending_steam(self):
        """Automatically write pending Steam VDF settings once Steam has exited in the background."""
        from .. import steamopts
        if self._steam_applying or launch.gate() or not self.pending_steam:
            return None
        try:
            pl = steamopts.plan(self.lib if self.lib.get("games") else None)
        except Exception:
            return None
        if pl["steam_running"]:
            return "later"
        if not pl["changes"]:
            self.reload()
            return "none"
        self._steam_applying = True
        self._steam_apply_token += 1
        tok = self._steam_apply_token
        self.steam_poll.stop()
        self.worker.steam_apply(close=False, auto_sync=True, token=tok)
        return "now"

    def _check_steam_exit(self):
        """Periodic/background check while pending_steam is non-empty and Steam was running:
        triggers automatic VDF sync the moment Steam transitions from running -> stopped."""
        from .. import steam
        if self._steam_applying or not self.pending_steam or launch.gate():
            self.steam_poll.stop()
            return False
        if gameactive.is_game_in_front(exclude_classes=("nfua-games",)):
            self.steam_poll.stop()
            return False
        if steam.steam_running():
            return False
        self._steam_was_running = False
        self.steam_poll.stop()
        self._sync_pending_steam()
        return True

    def connect_steam(self):
        from .connect import ConnectDialog
        self.connect_dlg = ConnectDialog(self.lk, self, on_done=self._owned_loaded,
                                         on_covers=lambda on: on and self.fetch_covers())
        self.connect_dlg.setStyleSheet(self.styleSheet())
        from . import places
        places.remember(self.connect_dlg, "connect", (self.lk.px(620), self.connect_dlg.sizeHint().height()))
        self.connect_dlg.show()
        return self.connect_dlg

    def _owned_loaded(self, out):
        """After 'Save and load my games' / 'Load again': the new games show at once (all owned
        games), a one-line note, then the covers fill in."""
        n = out.get("loaded")
        if n is None:
            self.reload()
            return
        self.pending_toast = "%d games loaded: showing all owned games" % n
        self.set_show("all")
        self.reload()
        if store.settings()["online_covers"]:
            self.fetch_covers()

    def fetch_covers(self, limit=400):
        """Covers of games that are not installed, one by one off the GUI thread; each tile fills in
        as its picture arrives (no reread of the libraries per picture)."""
        from .. import webapi
        if launch.gate() or getattr(self, "_covers_busy", False):
            return False
        if gameactive.is_game_in_front(exclude_classes=("nfua-games",)):
            return False
        self._covers_busy = True
        todo = [(g["appid"], g.get("assets")) for g in self.lib.get("games", [])
                if g.get("installed") is False and not g["covers"].get("portrait") and g.get("appid")]

        def job():
            try:
                lib = None
                if not todo:
                    lib = library.scan(with_running=False)
                items = todo or [(g["appid"], g.get("assets")) for g in lib["games"]
                                 if g.get("installed") is False and not g["covers"].get("portrait")]
                for aid, assets in items[:limit]:
                    if gameactive.is_game_in_front(exclude_classes=("nfua-games",)):
                        break
                    try:
                        path = webapi.fetch_cover(aid, assets)
                    except (webapi.Error, launch.Refused):
                        break
                    if path:
                        self.worker.cover.emit(aid, path)
            finally:
                self._covers_busy = False
                self.worker.covers_done.emit()
        self.worker._go(job)
        return True

    def _cover_ready(self, appid, path):
        for g in self.lib.get("games", []):
            if g.get("appid") == appid and g.get("installed") is False:
                g["covers"] = dict(g["covers"], portrait=path)
        self.gv.viewport().update() if self.gv is self.list else self.grid.update()
        if self.panel.game and self.panel.game.get("appid") == appid:
            self.panel.hero.update()

    def online_start(self):
        """At the start: the owned list once a day (when connected), and covers of games that are
        not installed (when switched on); both off the GUI thread, both gated."""
        from .. import webapi
        if launch.gate():
            return
        st = store.settings()

        def job():
            if st.get("steam_online"):
                try:
                    webapi.refresh(force=False)
                except (webapi.Error, launch.Refused):
                    pass
            self.worker.scan()
            if st.get("online_covers"):
                self.worker.start_covers.emit()
        self.worker._go(job)

    def setup_steam(self, close=True):
        """'Set up all games': the automatic setup on, written now (Steam closed for a moment and
        opened again; a running game keeps it open: then right after Steam closes)."""
        from .. import steamopts
        why = launch.gate()
        if why:
            self.toast.say(why, warn=True)
            return None
        try:
            steamopts.set_all(True)
            store.save("steam_setup_asked", True)
        except launch.Refused as e:
            self.toast.say(str(e), warn=True)
            return None
        self.update_steam_status()
        self.show_game(self.gv.current or "")
        return self.apply_steam_options(close=close)

    def setup_not_now(self):
        try:
            store.save("steam_setup_asked", True)
        except Exception as e:
            self.toast.say(str(e), warn=True)
        self.update_steam_status()
        self.toast.say("You can set up your Steam games later at the bottom left.", ms=4000)

    def _steam_option_toggled(self, gid, on):
        g = self.game(gid)
        if g is None:
            return
        try:
            launch.set_choice(g, {"steam_option": "on" if on else "off"})
        except (launch.Refused, ValueError) as e:
            self.toast.say(str(e), warn=True)
            self.show_game(gid)
            return
        self.apply_steam_options()

    def undo_steam_options(self):
        why = launch.gate()
        if why:
            self.toast.say(why, warn=True)
            return
        from .. import steamopts
        steamopts.undo_all()
        self.update_steam_status()
        self.show_game(self.gv.current or "")
        self.apply_steam_options()

    def apply_steam_options(self, close=False, quiet=False):
        """Write (or undo) what the switches ask for. Steam closed: now. Steam running: close=True
        closes it for a moment (Steam's own -shutdown, opened again after); else the watcher writes
        it right after Steam closes. Returns "none" / "now" / "close" / "later" / "busy" / None (refused)."""
        from .. import steamopts
        why = launch.gate()
        if why:
            if not quiet:
                self.toast.say(why, warn=True)
            return None
        if self._steam_applying:
            if not quiet:
                self.toast.say("Steam settings are already being applied ...", ms=4000)
            return "busy"
        try:
            pl = steamopts.plan(self.lib if self.lib.get("games") else None)
        except Exception as e:
            self.toast.say("Could not read Steam's settings: %s" % e, warn=True)
            return None
        self._ensure_watcher()
        if not pl["changes"]:
            self._refresh_pending_ui(steam_running=pl["steam_running"])
            if not quiet:
                self.toast.say("Your Steam games are already set up as chosen.", ms=3000)
            return "none"
        if pl["steam_running"] and not close:
            self._refresh_pending_ui(steam_running=True)
            if not quiet:
                self.toast.say("Done as soon as Steam closes.")
            return "later"
        self._steam_applying = True
        self._steam_apply_token += 1
        tok = self._steam_apply_token
        self.steam_poll.stop()
        if pl["steam_running"]:
            self.toast.say("Closing Steam for a moment ...", ms=90000)
            self.worker.steam_apply(close=True, token=tok)
            return "close"
        self.worker.steam_apply(token=tok)
        return "now"

    def _ensure_watcher(self):
        from .. import steamopts
        try:
            if steamopts.enabled():
                steamopts.start_watcher()
        except launch.Refused:
            pass

    def _steam_done(self, res):
        tok = res.get("token")
        if tok is None or tok == self._steam_apply_token:
            self._steam_applying = False
        play_gid = res.get("play_gid")
        if play_gid and self._apply_play_gid == play_gid:
            self._apply_play_gid = None
        if res.get("game_running"):
            self._ensure_watcher()
            self.toast.say(res["game_running"])
        elif res.get("refused") or res.get("error"):
            self.toast.say(res.get("refused") or res.get("error"), warn=True)
        elif "written" in res:
            if play_gid:
                self.pending_play = play_gid
                self._pending_play_opts = {"asked": True, "skip_pending": True, "applied": True,
                                           "reopen_on_fail": bool(res.get("steam_closed"))}
            elif res.get("auto_sync"):
                n = len({w["appid"] for w in res["written"]})
                if n:
                    self.pending_toast = "Steam closed: applied pending settings for %d game%s." % (n, "" if n == 1 else "s")
            else:
                n = len({w["appid"] for w in res["written"]})
                extra = " Steam is open again." if res.get("steam_reopened") else ""
                self.toast.say(("%d Steam game%s set up." % (n, "" if n == 1 else "s") if n else
                                "Your Steam games are set up.") + extra)
        self.last_steam = res
        self.reload()

    def auto_steam_options(self):
        """At the start: apply the one-time shader pre-caching opt-out when safe, then start the
        watcher when launch-option setup is enabled and write missing entries when Steam is closed."""
        from .. import shaders, steamopts
        if launch.gate():
            return None
        try:
            shaders.apply_default_once()
        except Exception:
            pass
        if not steamopts.enabled():
            return None
        return self.apply_steam_options(quiet=True)

    # --- adding and removing games of the Games folder
    def open_installer(self, path=None, mode=None, folder=None):
        from .installer import InstallWindow
        dlg = InstallWindow(self.lk, path=path, mode=mode, folder=folder, parent=self)
        dlg.game_ready.connect(self._game_added)
        dlg.play_game.connect(self._play_added)
        dlg.show_game.connect(self._show_added)
        self._installer = dlg
        from . import places
        places.remember(dlg, "installer", (self.lk.px(680), self.lk.px(520)))
        dlg.show()
        return dlg

    def add_game_file(self):
        try:
            from nfua_common.qt import filedialog
            path = filedialog.open(self, "Add a game: setup file or program", os.path.expanduser("~/Downloads"),
                                   "Setup files and programs (*.exe *.EXE *.msi *.MSI)")
        except Exception as e:
            self.toast.say("The file chooser failed: %s" % e, warn=True)
            return None
        return self.open_installer(path) if path else None

    def add_game_folder(self):
        try:
            from nfua_common.qt import filedialog
            folder = filedialog.folder(self, "Add a game: its unpacked folder", os.path.expanduser("~"))
        except Exception as e:
            self.toast.say("The folder chooser failed: %s" % e, warn=True)
            return None
        return self.open_installer(folder=folder) if folder else None

    def _game_added(self, gid):
        self.pending_select = gid
        self.pending_toast = "Added to the library."
        self.reload()

    def _play_added(self, gid):
        self.pending_play = gid
        self.pending_select = gid
        self.reload()

    def _show_added(self, gid):
        self.pending_select = gid
        self.reload()

    def open_settings(self):
        from .installer import SettingsDialog
        dlg = SettingsDialog(self.lk, self)
        self._settings_dlg = dlg
        from . import places
        places.remember(dlg, "settings", (max(self.lk.px(560), dlg.sizeHint().width()), dlg.sizeHint().height()))
        dlg.show()
        return dlg

    def removable(self, g):
        """A game of the Games folder (Uninstall moves it to the trash)."""
        from ..setup import uninstall
        try:
            uninstall.plan(g)
            return True
        except uninstall.Refused:
            return False

    def uninstall_local(self, gid):
        from ..setup import uninstall
        from .installer import UninstallDialog
        g = self.game(gid)
        if g is None:
            return None
        try:
            pl = uninstall.plan(g)
        except uninstall.Refused as e:
            self.toast.say(str(e), warn=True)
            return None
        dlg = UninstallDialog(self.lk, g, pl, self)

        def go():
            try:
                res = uninstall.run(pl)
            except uninstall.Refused as e:
                self.toast.say(str(e), warn=True)
                return
            if res["failed"]:
                self.toast.say("Could not move to the trash: %s" % "; ".join(res["failed"].values()), warn=True)
            else:
                self.pending_toast = "%s is in the trash (Restore from there brings it back)." % g["name"]
            self.reload()
        dlg.accepted.connect(go)
        self._uninstall_dlg = dlg
        dlg.show()
        return dlg

    def remove_fix(self, gid):
        from ..setup import fixes
        g = self.game(gid)
        if g is None:
            return
        try:
            fixes.remove(g["folder"])
        except (fixes.Error, launch.Refused) as e:
            self.toast.say(str(e), warn=True)
            return
        self.pending_toast = "The widescreen fix is out: the game's own files are back."
        self.reload()

    def steam_action(self, gid, which):
        g = self.game(gid)
        if g is None:
            return
        if which == "uninstall" and g.get("source") == "local":
            self.uninstall_local(gid)
            return
        try:
            launch.steam_action(g, which)
        except launch.Refused as e:
            self.toast.say(str(e), warn=True)
            return
        self.toast.say("Steam's %s window opens for %s." % ("install" if which == "install" else "uninstall", g["name"]))

    def run_tool(self, gid, which):
        g = self.game(gid)
        if g is None:
            return
        try:
            launch.run_tool(g, which)
        except launch.Refused as e:
            self.toast.say(str(e), warn=True)

    def copy_text(self, text):
        from PyQt6.QtWidgets import QApplication
        QApplication.clipboard().setText(text)
        self.toast.say("Copied: %s" % text, ms=3000)

    def choose_cover(self, gid):
        g = self.game(gid)
        if g is None:
            return
        try:
            from nfua_common.qt import filedialog
            path = filedialog.open(self, "Cover for %s" % g["name"], os.path.expanduser("~/Pictures"),
                                   "Pictures (*.png *.jpg *.jpeg *.webp)")
        except Exception as e:
            self.toast.say("The file chooser failed: %s" % e, warn=True)
            return
        if path:
            self.change(gid, {"cover": path})

    def context_menu(self, gid, pos):
        g = self.game(gid)
        if g is None:
            return
        m = QMenu(self)
        prof = profiles.get(gid)
        if g.get("installed") is False and g.get("source") == "steam":
            a = m.addAction("&Install...")
            a.triggered.connect(lambda: self.steam_action(gid, "install"))
            a.setEnabled(not g.get("installing"))
        else:
            pending = g.get("source") == "steam" and bool(g.get("appid")) and g.get("appid") in self.pending_steam
            a = m.addAction("Apply && &Play" if pending else "&Play")
            a.triggered.connect(lambda: self.play(gid))
            a.setEnabled(not g.get("running"))
        m.addSeparator()
        a = m.addAction("Remove from &Favourites" if prof["favourite"] else "Add to &Favourites")
        a.triggered.connect(lambda: self.change(gid, {"favourite": not prof["favourite"]}))
        a = m.addAction("Show in the &library" if prof["hidden"] else "&Hide")
        a.triggered.connect(lambda: self.change(gid, {"hidden": not prof["hidden"]}))
        m.addSeparator()
        for key, text in (("folder", "Open game fol&der"), ("prefix", "Open pre&fix"), ("winecfg", "&Wine settings"),
                          ("logs", "&Logs")):
            a = m.addAction(text)
            a.triggered.connect(lambda _c=False, k=key: self.run_tool(gid, k))
            a.setEnabled(not launch.tool_plan(g, key).get("refused"))
        if g["source"] == "steam" and g.get("installed") and g.get("available", True):
            a = m.addAction("U&ninstall...")
            a.triggered.connect(lambda: self.steam_action(gid, "uninstall"))
        elif g["source"] == "local" and self.removable(g):
            from ..setup import write as _w
            rec = _w.read_record(g.get("folder") or "") or {}
            if rec.get("fixes"):
                a = m.addAction("Remove the &widescreen fix")
                a.triggered.connect(lambda: self.remove_fix(gid))
            a = m.addAction("U&ninstall...")
            a.triggered.connect(lambda: self.uninstall_local(gid))
        if g["source"] in ("steam", "shortcut"):
            m.addSeparator()
            a = m.addAction("&Copy the launch option")
            a.triggered.connect(lambda: self.copy_text(launch.launch_option(g)))
        self._menu = m
        m.popup(pos)

    # --- running state: polled only while a game runs or a start is pending, and the window is in front
    def _window_in_front(self):
        return (self.isVisible() and not self.isMinimized() and self.isActiveWindow()
                and not gameactive.is_game_in_front(exclude_classes=("nfua-games",)))

    def _fsw_event(self, *_):
        if self._window_in_front():
            self.fsw_timer.start()
        else:
            self._fsw_dirty = True

    def _fsw_fire(self):
        if not self._window_in_front():
            self._fsw_dirty = True
            return
        self._fsw_dirty = False
        self.worker.scan()

    def _update_steam_poll(self):
        want = (self.isVisible() and not self.isMinimized()
                and bool(self.pending_steam) and bool(self._steam_was_running)
                and not self._steam_applying and not launch.gate()
                and not gameactive.is_game_in_front(exclude_classes=("nfua-games",)))
        if want and not self.steam_poll.isActive():
            self.steam_poll.start()
        elif not want and self.steam_poll.isActive():
            self.steam_poll.stop()

    def _update_poll(self):
        now = time.monotonic()
        self.started = {k: t for k, t in self.started.items() if now - t < 240}
        want = self._window_in_front() and (bool(self.started) or bool((self.lib.get("counts") or {}).get("running")))
        if want and not self.poll.isActive():
            self.poll.start()
        elif not want and self.poll.isActive():
            self.poll.stop()
        self._update_steam_poll()

    def _poll(self):
        if not self._window_in_front():
            self.poll.stop()
            self.loader.clear()
            return
        self.worker.scan()

    def changeEvent(self, e):
        if e.type() in (QEvent.Type.ActivationChange, QEvent.Type.WindowStateChange):
            if self._window_in_front():
                if self.pending_steam and self._steam_was_running:
                    self._check_steam_exit()
                running = bool((self.lib.get("counts") or {}).get("running")) or bool(self.started)
                if self._fsw_dirty:
                    self._fsw_dirty = False
                    self.worker.scan()
                elif self.last_scan and time.monotonic() - self.last_scan > (4 if running else 30):
                    if running:
                        self.worker.scan()
                    else:
                        self.reload()
            else:
                self.poll.stop()
                if getattr(self, "fsw_timer", None) is not None and self.fsw_timer.isActive():
                    self.fsw_timer.stop()
                    self._fsw_dirty = True
                if (self.started or (self.lib.get("counts") or {}).get("running")) and not self._window_in_front():
                    self.loader.clear()
            self._update_poll()
        super().changeEvent(e)

    def showEvent(self, e):
        super().showEvent(e)
        self._update_poll()

    def hideEvent(self, e):
        self.poll.stop()
        self.steam_poll.stop()
        if getattr(self, "fsw_timer", None) is not None and self.fsw_timer.isActive():
            self.fsw_timer.stop()
            self._fsw_dirty = True
        self.loader.clear()
        super().hideEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.toast.isVisible():
            self.toast.move((self.centralWidget().width() - self.toast.width()) // 2,
                            self.centralWidget().height() - self.toast.height() - self.lk.px(20))

    # --- look
    def restyle_icons(self):
        pm = widgets.slot_pixmap("games.refresh", 20, C["text"], self.lk.s)
        if pm is not None and not pm.isNull():
            self.refresh_btn.setIcon(QIcon(pm))
            self.refresh_btn.setIconSize(pm.size())
        pm = widgets.slot_pixmap("games.search", 16, C["text_dim"], self.lk.s)
        if pm is not None and not pm.isNull():
            for a in self.search.actions():
                if a.objectName() == "searchIcon":
                    self.search.removeAction(a)
            act = QAction(QIcon(pm), "", self.search)
            act.setObjectName("searchIcon")
            from PyQt6.QtWidgets import QLineEdit as _LE
            self.search.addAction(act, _LE.ActionPosition.LeadingPosition)
        self.setWindowIcon(app_icon())
        self.panel.restyle_icons()
        self.top.relayout(force=True)

    def restyle(self):
        self.restyle_icons()
        for w in (self.top, self.grid, self.nav, self.panel, self.panel.hero):
            w.update()
        self.list.restyle()

    def status(self):
        return {"visible": self.isVisible(), "view": self.view, "games": len(self.lib.get("games", [])),
                "shown": len(self.gv.games), "selected": self.gv.current, "search": self.search_text,
                "layout": "list" if self.gv is self.list else "tiles"}
