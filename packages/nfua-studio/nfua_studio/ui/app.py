"""The NFUA Studio window (PyQt6, model A: Qt scales). Stage A: the Icons page.

Left: areas and apps. Middle: the icon grid with search and a filter. Right: the chosen icon at
every size on light and dark, where it shows, its guidelines, and Change / Pick from a folder /
Reset / Restart to apply. Every dialog runs through `run_dialog` (tests answer it)."""
import os
import signal

from PyQt6.QtCore import QFileSystemWatcher, QSize, Qt, QTimer
from PyQt6.QtGui import QAction, QIcon, QKeySequence
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
                             QMessageBox, QPushButton, QScrollArea, QSplitter, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)

from nfua_common import assets, cli, config, instance, theme
from nfua_common.qt import about, accesskeys, crash, leave, widgets
from nfua_common.qt import assets as qassets
from nfua_common.qt import mode as qmode
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

from .. import APP, DISPLAY_NAME, VERSION, apply, catalog, gate, guide, packs, picture, store, userlayer
from . import dialogs, draw, look
from .grid import Grid

SOCK = instance.socket_path(APP)
KEYS = {
    "theme": cli.Word("follow", ("follow", "light", "dark"), "look: follow the apps setting, or pinned light / dark (View > Theme)"),
    "filter": cli.Word("all", catalog.FILTERS, "which icons the grid shows"),
}
THEMES = (("follow", "&Follow the Apps Setting"), ("light", "&Light"), ("dark", "&Dark"))
HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
MANIFEST = os.path.join(HERE, "assets", "slots.json")


def cfg_path():
    return config.path(APP, "settings.json")


def state_file():
    return config.path(APP, "state.json")


def theme_setting():
    v = config.read(cfg_path()).get("theme", "follow")
    return v if v in ("follow", "light", "dark") else "follow"


def app_icon():
    ic = QIcon()
    try:
        m = assets.load(MANIFEST)
        for s in (16, 24, 32, 48):
            pm = qassets.pixmap(userlayer.resolve(m, "studio.app", s), s, colour=look.C.get("accent"))
            if not pm.isNull():
                ic.addPixmap(pm)
    except Exception:
        pass
    return ic


def picked(r):
    """The one path a file dialog gave, or None when it was cancelled. nfua_common.qt.filedialog's
    open / folder / save return a str ("" when cancelled; a list with multiple=True), only its
    ask() returns a Result (.paths, .cancelled): every form is taken here."""
    if not r:
        return None
    if isinstance(r, str):
        return r
    if isinstance(r, (list, tuple)):
        return str(r[0]) if r and r[0] else None
    if getattr(r, "cancelled", False):
        return None
    paths = getattr(r, "paths", None) or []
    return str(paths[0]) if paths and paths[0] else None


class DetailPane(QWidget):
    def __init__(self, win, dev=False):
        super().__init__()
        self.win = win
        self.dev = dev
        self.setObjectName("detail")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)
        self.title = QLabel()
        self.title.setObjectName("title")
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.sub = QLabel()
        self.sub.setObjectName("dim")
        self.where = QLabel()
        self.where.setObjectName("where")
        self.where.setWordWrap(True)
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.preview = draw.Preview(self)
        self.draws = QLabel()
        self.draws.setObjectName("dim")
        self.draws.setWordWrap(True)
        self.draws.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        btns = QHBoxLayout()
        self.change_btn = QPushButton("&Change icon...")
        self.folder_btn = QPushButton("Pick from a &folder...")
        self.reset_btn = QPushButton("&Reset")
        for b in (self.change_btn, self.folder_btn, self.reset_btn):
            btns.addWidget(b)
        btns.addStretch(1)
        self.change_btn.clicked.connect(lambda: win.pick_file())
        self.folder_btn.clicked.connect(lambda: win.pick_folder())
        self.reset_btn.clicked.connect(lambda: win.reset_slot())
        apply_row = QHBoxLayout()
        self.apply_note = QLabel()
        self.apply_note.setObjectName("dim")
        self.apply_note.setWordWrap(True)
        self.restart_btn = QPushButton()
        self.restart_btn.clicked.connect(lambda: win.restart_app())
        apply_row.addWidget(self.apply_note, 1)
        apply_row.addWidget(self.restart_btn)
        self.guide_title = QLabel("<b>Guidelines</b>")
        self.guide = QLabel()
        self.guide.setWordWrap(True)
        self.guide.setTextFormat(Qt.TextFormat.RichText)
        for w in (self.title, self.sub, self.where, self.state, self.preview, self.draws):
            lay.addWidget(w)
        lay.addLayout(btns)
        lay.addLayout(apply_row)
        lay.addSpacing(6)
        lay.addWidget(self.guide_title)
        lay.addWidget(self.guide)
        if not self.dev:
            self.guide_title.hide()
            self.guide.hide()
        lay.addStretch(1)
        self.slot = None
        self.show_slot(None)

    def show_slot(self, slot):
        self.slot = slot
        on = slot is not None
        for w in (self.change_btn, self.folder_btn, self.reset_btn):
            w.setEnabled(on and not self.win.gate_text)
        if not on:
            self.title.setText("No icon selected")
            for w in (self.sub, self.where, self.state, self.draws, self.guide, self.apply_note):
                w.setText("")
            self.preview.set_source([], None)
            self.restart_btn.hide()
            return
        self.title.setText(slot.id if self.dev else slot.friendly_name)
        self.sub.setText("%s  -  %s" % (slot.src.title, catalog.AREA_TITLE[slot.area]))
        self.where.setText(slot.where)
        st = slot.state()
        col = look.C[look.STATE_COLOUR[st]]
        if self.dev:
            self.state.setText('<span style="color:%s">&#9632;</span> %s' % (col, catalog.STATE_TEXT[st]))
            self.preview.set_source(slot.sizes, lambda dev, s=slot: s.resolve(dev))
        else:
            pub_state = "Custom icon" if st == "user" else "Default icon"
            self.state.setText('<span style="color:%s">&#9632;</span> %s' % (col, pub_state))
            self.preview.set_source([16, 32, 48], lambda dev, s=slot: s.resolve(dev))
        r = slot.drawn()
        ch = self.win.choices.get(slot.id)
        lines = []
        if self.dev:
            if r.step == "fallback" and r.kind == "glyph":
                lines.append("Draws built-in fallback symbol “%s”." % (r.name or ""))
            elif r.kind == "file":
                lines.append("Draws %s" % r.path)
            elif r.kind == "glyph":
                lines.append("Draws a symbol of the symbol font.")
            elif r.kind == "theme":
                lines.append("Draws the desktop icon theme's “%s”." % r.name)
            else:
                lines.append("Draws nothing yet: the app keeps its own drawing until an icon is chosen.")
            if ch:
                lines.append("Your choice: %s%s" % (ch["source"], "" if "tint" not in ch else
                                                    ("  (recoloured)" if ch["tint"] else "  (own colours)")))
                if r.step != "user":
                    lines.append("Your choice was not found any more: the default is drawn.")
            self.guide.setText("<table cellspacing=0 cellpadding=2>%s</table>" % "".join(
                "<tr><td valign=top><b>%s</b>&nbsp;&nbsp;</td><td>%s</td></tr>" % (t, v)
                for t, v in guide.guidelines(slot)))
        else:
            if ch and r.step == "user":
                lines.append("Using your chosen icon (%s)." % os.path.basename(ch["source"]))
            elif ch:
                lines.append("Your chosen icon was not found; showing the default icon.")
            else:
                lines.append("Using the default %s icon." % slot.src.title)
        self.draws.setText("\n".join(lines))
        self.reset_btn.setEnabled(bool(ch) and not self.win.gate_text)
        self.update_apply()

    def update_apply(self):
        slot = self.slot
        self.restart_btn.hide()
        if slot is None:
            return
        how, app_id = apply.how(slot.src, self.win.shell_table)
        notes = []
        if not userlayer.library_has_layer():
            notes.append("Saved choices are drawn by the apps once the library update that reads them is in.")
        if how == "live":
            notes.append("%s shows a new icon at once." % slot.src.title)
        elif how == "restart":
            notes.append("%s stays loaded and does not watch for new icons yet: restart it to show one."
                         % slot.src.title)
            self.restart_btn.setText("Restart %s" % slot.src.title.replace("&", "&&"))     # X3: a title's & is text
            self.restart_btn.setEnabled(not self.win.gate_text)
            self.restart_btn.show()
        elif how == "next-start":
            notes.append("Shown the next time %s starts." % slot.src.title)
        elif slot.src.folder is None:
            notes.append("A shared symbol: every app that draws it shows the new one when it starts.")
        if apply.is_launcher_slot(slot.id) and not apply.library_renders_launchers():
            notes.append("Start menu and pins update after the next library update.")
        self.apply_note.setText(" ".join(notes))


class Studio(QMainWindow):
    def __init__(self, dev=False):
        super().__init__()
        self.dev = bool(dev)
        self._page_map = {}
        self.setWindowTitle(DISPLAY_NAME)
        self.setObjectName(APP)
        self.cfg = config.Config(cfg_path(), {"theme": "follow", "filter": "all", "last_folder": ""})
        self.gate_text = gate.gate()
        self.cat = catalog.Catalog()
        self.choices = userlayer.user_choices()
        self.shell_table = apply.shell_apps()
        self.area, self.app_filter = None, None
        self.last_message = None
        self.restarts = []
        self.paint_watch = widgets.PaintWatch(self)
        self.build_ui()
        st = config.read(state_file())
        qws.restore(self, st.get("geometry"), default=(1280, 800))
        self.track = qws.NormalTracker(self)
        if isinstance(st.get("split"), list) and len(st["split"]) == 3:
            self.split.setSizes([int(x) for x in st["split"]])
        self.fill_tree()
        self.refresh_list()
        if st.get("slot"):
            self.select(st["slot"])
        self.watch = QFileSystemWatcher(self)
        self.reload_timer = QTimer(self)
        self.reload_timer.setSingleShot(True)
        self.reload_timer.setInterval(150)
        self.reload_timer.timeout.connect(self.reload_choices)
        self.watch.directoryChanged.connect(lambda _p: self.reload_timer.start())
        self.watch.fileChanged.connect(lambda _p: self.reload_timer.start())
        # the library's icon-change signal (0.2.4) when it has one, else an own watch on the file
        self.icons_off = assets.on_change(self.reload_timer.start) if hasattr(assets, "on_change") else None
        self.watch_how = "library" if self.icons_off else "own"
        self.rewatch()

    # ------------------------------------------------------------ UI
    def build_ui(self):
        a = self.actions = {}

        def act(key, text, slot, shortcut=None):
            x = QAction(text, self)
            x.triggered.connect(slot)
            if shortcut:
                x.setShortcut(QKeySequence(shortcut))
            a[key] = x
            return x

        mb = self.menuBar()
        m = mb.addMenu("&File")
        m.addAction(act("import", "&Import icon pack...", lambda: self.import_pack()))
        m.addAction(act("export", "&Export my icons as a pack...", lambda: self.export_pack()))
        m.addSeparator()
        m.addAction(act("guide", "Save the icon pack &guide...", lambda: self.save_guide()))
        m.addSeparator()
        m.addAction(act("exit", "E&xit", self.close))
        m = mb.addMenu("&Edit")
        m.addAction(act("undo", "&Undo last change", lambda: self.undo_any(), "Ctrl+Z"))
        m.addAction(act("redo", "&Redo", lambda: self.live_page.redo() if self.pages.currentWidget() is self.live_page else None,
                        "Ctrl+Y"))
        m.addSeparator()
        m.addAction(act("change", "&Change icon...", lambda: self.pick_file()))
        m.addAction(act("reset", "&Reset icon", lambda: self.reset_slot()))
        m.addAction(act("reset_area", "Reset icons in &this group...", lambda: self.reset_area()))
        m.addAction(act("reset_all", "Reset &all icons...", lambda: self.reset_all()))
        m.addSeparator()
        m.addAction(act("find", "&Find", lambda: (self.search.setFocus(), self.search.selectAll()), "Ctrl+F"))
        m = mb.addMenu("&View")
        tm = m.addMenu("&Theme")
        self.theme_actions = {}
        for key, text in THEMES:
            x = tm.addAction(text)
            x.setCheckable(True)
            x.setObjectName("theme-" + key)
            x.triggered.connect(lambda _c=False, k=key: self.set_theme(k))
            self.theme_actions[key] = x
        self._check_theme()
        m.addAction(act("refresh", "&Refresh", lambda: self.reload_all(), "F5"))
        m = mb.addMenu("&Help")
        m.addAction(act("about", "&About %s" % DISPLAY_NAME, self.about))
        for k in ("change", "reset", "reset_area", "reset_all", "import"):
            a[k].setEnabled(not self.gate_text)

        central = QWidget()
        central.setObjectName("central")
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.banner = QLabel()
        self.banner.setObjectName("banner")
        self.banner.setWordWrap(True)
        outer.addWidget(self.banner)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setObjectName("areas")
        self.tree.setHeaderHidden(True)
        self.tree.itemSelectionChanged.connect(self.tree_changed)
        mid = QWidget()
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(8, 8, 8, 0)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search icons (name, place, app)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _t: self.refresh_list())
        self.filter = QComboBox()
        if self.dev:
            for k in catalog.FILTERS:
                self.filter.addItem(catalog.FILTER_TEXT[k], k)
        else:
            self.filter.addItem("All icons", "all")
            self.filter.addItem("Custom icons", "user")
        f = self.cfg.data.get("filter", "all")
        fi = self.filter.findData(f)
        self.filter.setCurrentIndex(fi if fi >= 0 else 0)
        self.filter.currentIndexChanged.connect(lambda _i: self.filter_changed())
        top.addWidget(self.search, 1)
        top.addWidget(self.filter)
        ml.addLayout(top)
        self.count = QLabel()
        self.count.setObjectName("dim")
        ml.addWidget(self.count)
        self.grid = Grid(dev=self.dev)
        self.grid.selectionModel().currentChanged.connect(lambda cur, _prev: self.show_current())
        self.grid.activated.connect(lambda _i: self.pick_file())
        ml.addWidget(self.grid, 1)
        self.detail = DetailPane(self, dev=self.dev)
        sc = QScrollArea()
        sc.setObjectName("detailScroll")
        sc.setWidgetResizable(True)
        sc.setWidget(self.detail)
        sc.setMinimumWidth(380)
        self.split.addWidget(self.tree)
        self.split.addWidget(mid)
        self.split.addWidget(sc)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([230, 640, 420])
        from PyQt6.QtWidgets import QTabWidget
        from .presetspage import PresetsPage
        self.pages = QTabWidget()
        self.pages.setObjectName("pages")
        self.pages.setDocumentMode(True)
        self.presets_page = PresetsPage(self)
        from .livepage import LivePage
        self.live_page = LivePage(self)
        self._page_map = {"presets": self.presets_page, "desktop": self.live_page, "icons": self.split}
        if self.dev:
            self.pages.addTab(self.split, "&Icons")
            self.pages.addTab(self.presets_page, "&Presets")
            self.pages.addTab(self.live_page, "&Desktop")
        else:
            self.pages.addTab(self.presets_page, "&Themes && Presets")
            self.pages.addTab(self.live_page, "&Desktop && Bar")
            self.pages.addTab(self.split, "&Icons")
        outer.addWidget(self.pages, 1)
        self.setCentralWidget(central)
        self.update_banner()

    def _visible_slots(self, slots=None):
        src = self.cat.slots if slots is None else slots
        if self.dev:
            return src
        return [s for s in src if s.area not in ("shared", "other") or s.id in self.choices]

    def update_banner(self):
        parts = []
        if self.gate_text:
            parts.append(self.gate_text)
        if self.dev:
            bad = userlayer.user_problems() + self.cat.problems
            if bad:
                parts.append("Problems: " + "; ".join(bad[:4]) + (" ..." if len(bad) > 4 else ""))
        self.banner.setText("  ".join(parts))
        self.banner.setVisible(bool(parts))

    def fill_tree(self):
        keep = (self.area, self.app_filter)
        self.tree.blockSignals(True)
        self.tree.clear()
        vis = self._visible_slots()
        counts = {}
        for s in vis:
            counts[s.area] = counts.get(s.area, 0) + 1
            counts[(s.area, s.app)] = counts.get((s.area, s.app), 0) + 1
        root = QTreeWidgetItem(["All icons (%d)" % len(vis)])
        root.setData(0, Qt.ItemDataRole.UserRole, (None, None))
        self.tree.addTopLevelItem(root)
        pick = root
        for key, title, srcs in self.cat.areas():
            if not self.dev and counts.get(key, 0) == 0:
                continue
            it = QTreeWidgetItem(["%s (%d)" % (title, counts.get(key, 0))])
            it.setData(0, Qt.ItemDataRole.UserRole, (key, None))
            self.tree.addTopLevelItem(it)
            if keep == (key, None):
                pick = it
            if len(srcs) > 1 or key == "other":
                for src in srcs:
                    if not self.dev and counts.get((key, src.app), 0) == 0:
                        continue
                    ch = QTreeWidgetItem(["%s (%d)" % (src.title, counts.get((key, src.app), 0))])
                    ch.setData(0, Qt.ItemDataRole.UserRole, (key, src.app))
                    it.addChild(ch)
                    if keep == (key, src.app):
                        pick = ch
        self.tree.setCurrentItem(pick)
        self.tree.blockSignals(False)

    def tree_changed(self):
        it = self.tree.currentItem()
        self.area, self.app_filter = it.data(0, Qt.ItemDataRole.UserRole) if it else (None, None)
        self.refresh_list()

    def filter_changed(self):
        k = self.filter.currentData()
        self.cfg.set("filter", k)
        self.refresh_list()

    def flt(self):
        return self.filter.currentData() or "all"

    def refresh_list(self):
        keep = self.grid.current_slot()
        shown = self._visible_slots(self.cat.select(self.search.text(), self.flt(), self.area, self.app_filter, self.choices))
        self.grid.model_.set_slots(shown)
        c = self.cat.counts(self.choices)
        if self.dev:
            self.count.setText("%d shown  -  %d icons in all: %d chosen by you, %d not assigned yet (%d with a stand-in)"
                               % (len(shown), c["slots"], c["user"],
                                  c["current"] + c["thirdparty"] + c["fallback"] + c["none"], c["fallback"]))
        else:
            self.count.setText("%d icons  (%d custom)" % (len(shown), c["user"]))
        if keep is None or not self.grid.select(keep.id):
            if shown:
                self.grid.setCurrentIndex(self.grid.model_.index(0))
            else:
                self.detail.show_slot(None)
        self.show_current()

    def show_current(self):
        self.detail.show_slot(self.grid.current_slot())

    def select(self, sid):
        if self.cat.get(sid) is None:
            return False
        if not self.grid.select(sid):
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
            self.filter.blockSignals(True)
            self.filter.setCurrentIndex(0)
            self.filter.blockSignals(False)
            self.area, self.app_filter = None, None
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
            self.tree.blockSignals(False)
            self.refresh_list()
            self.grid.select(sid)
        self.show_current()
        return True

    # ------------------------------------------------------------ choices on disk
    def rewatch(self):
        if self.icons_off:
            assets.rewatch()
            return
        p = userlayer.user_file()
        d = os.path.dirname(p)
        old = self.watch.directories() + self.watch.files()
        if old:
            self.watch.removePaths(old)
        if os.path.isdir(d):
            self.watch.addPath(d)
        if os.path.isfile(p):
            self.watch.addPath(p)

    def reload_choices(self):
        self.choices = userlayer.user_choices()
        self.cat.refresh()
        self.grid.tiles.clear()
        self.update_banner()
        self.refresh_list()
        self.grid.viewport().update()
        self.rewatch()
        if hasattr(self, "presets_page"):
            self.presets_page.update_buttons()

    def saved_here(self):
        """After a change made in this window: show it, then bring the changed apps' launcher
        icons in line (the library renders them, 0.2.12) and reload the Start menu when a file
        changed. Outside changes (the file watcher) only reload the view."""
        before = dict(self.choices)
        self.reload_choices()
        res = apply.after_change(before, self.choices) if not self.gate_text else None
        self.last_launchers = res
        line = apply.summary(res)
        if line:
            self.statusBar().showMessage(line, 10000)
        return res

    def reload_all(self):
        keep = self.grid.current_slot()
        self.cat = catalog.Catalog()
        self.shell_table = apply.shell_apps()
        self.fill_tree()
        self.reload_choices()
        if keep:
            self.select(keep.id)

    # ------------------------------------------------------------ dialogs (tests answer run_dialog)
    def run_dialog(self, d):
        return d.exec()

    def tell(self, title, text, icon=QMessageBox.Icon.Information):
        self.last_message = (title, text)
        box = QMessageBox(icon, title, text, QMessageBox.StandardButton.Ok, self)
        self.run_dialog(box)

    def confirm(self, title, text):
        box = QMessageBox(QMessageBox.Icon.Warning, title, text,
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return self.run_dialog(box) == QMessageBox.StandardButton.Yes

    def ask_open(self, title, filters, folder=None):
        from nfua_common.qt import filedialog
        r = filedialog.open(self, title=title, folder=folder or self.start_folder(), filters=filters)
        return picked(r)

    def ask_folder(self, title):
        from nfua_common.qt import filedialog
        r = filedialog.folder(self, title=title, folder=self.start_folder())
        return picked(r)

    def ask_save(self, title, name, filters):
        from nfua_common.qt import filedialog
        r = filedialog.save(self, title=title, folder=os.path.expanduser("~"), name=name, filters=filters)
        return picked(r)

    def start_folder(self):
        f = self.cfg.data.get("last_folder") or ""
        if f and os.path.isdir(f):
            return f
        for r in assets.source_roots():
            if os.path.isdir(r):
                return r
        return os.path.expanduser("~")

    def _remember(self, path):
        d = path if os.path.isdir(path) else os.path.dirname(path)
        if os.path.basename(d) in picture.SET_SUBS:
            d = os.path.dirname(d)
        try:
            self.cfg.set("last_folder", d)
        except OSError:
            pass

    # ------------------------------------------------------------ changing icons
    def pick_file(self, path=None):
        slot = self.grid.current_slot()
        if slot is None or self.gate_text:
            return False
        path = path or self.ask_open("Change icon - %s" % slot.id,
                                     [("Pictures", ["*.svg", "*.png"]), ("All files", ["*"])])
        if not path:
            return False
        self._remember(path)
        return self.change_to(slot, picture.locate(path))

    def pick_folder(self, folder=None):
        slot = self.grid.current_slot()
        if slot is None or self.gate_text:
            return False
        folder = folder or self.ask_folder("Pick a folder of icons (a set or any folder)")
        if not folder:
            return False
        self._remember(folder)
        d = dialogs.FolderDialog(folder, slot, self)
        if self.run_dialog(d) != QDialog.DialogCode.Accepted or d.chosen() is None:
            return False
        return self.change_to(slot, d.chosen())

    def change_to(self, slot, icon):
        d = dialogs.ChangeDialog(slot, icon, self, readonly=self.gate_text)
        if self.run_dialog(d) != QDialog.DialogCode.Accepted:
            return False
        if picture.worst(d.msgs) == "error":
            return False
        try:
            source, _copied = picture.adopt(icon, slot.id)
            e = {"source": source}
            t = d.entry_tint()
            if t is not None:
                e["tint"] = t
            store.save({slot.id: e}, "Change %s" % slot.id)
        except (gate.Refused, ValueError, OSError) as ex:
            self.tell("Not saved", str(ex), QMessageBox.Icon.Warning)
            return False
        self.saved_here()
        self.select(slot.id)
        return True

    def reset_slot(self):
        slot = self.grid.current_slot()
        if slot is None or slot.id not in self.choices:
            return False
        try:
            store.save({slot.id: None}, "Reset %s" % slot.id)
        except (gate.Refused, ValueError, OSError) as ex:
            self.tell("Not reset", str(ex), QMessageBox.Icon.Warning)
            return False
        self.saved_here()
        return True

    def group_title(self):
        """The title of the group chosen on the left (an area or one app), or None (All)."""
        if self.app_filter:
            src = next((x for x in self.cat.sources if x.app == self.app_filter), None)
            return src.title if src else self.app_filter
        if self.area:
            return catalog.AREA_TITLE.get(self.area, self.area)
        return None

    def reset_area(self):
        """Reset every icon the user chose in the group chosen on the left (with a confirmation)."""
        title = self.group_title()
        if title is None:
            return self.reset_all()
        ids = self.cat.chosen_in(area=None if self.app_filter else self.area, app=self.app_filter,
                                 choices=self.choices)
        if not ids:
            self.tell("Reset icons in %s" % title, "You have not chosen any icon in %s." % title)
            return False
        if not self.confirm("Reset icons in %s" % title,
                            "Put the %d icon%s you chose in %s back to %s defaults?\n\n"
                            "A backup is kept: Edit > Undo last change brings them back."
                            % (len(ids), "" if len(ids) == 1 else "s", title, "its" if len(ids) == 1 else "their")):
            return False
        try:
            store.save({sid: None for sid in ids}, "Reset %d icon%s in %s" % (len(ids), "" if len(ids) == 1 else "s", title))
        except (gate.Refused, ValueError, OSError) as ex:
            self.tell("Not reset", str(ex), QMessageBox.Icon.Warning)
            return False
        self.saved_here()
        return True

    def reset_all(self):
        n = len(self.choices)
        if not n:
            self.tell("Reset all icons", "You have not chosen any icon: every place already draws its default.")
            return False
        if not self.confirm("Reset all icons", "Put all %d icons you chose back to their defaults?\n\n"
                                               "A backup is kept: Edit > Undo last change brings them back." % n):
            return False
        try:
            store.reset_all()
        except (gate.Refused, ValueError, OSError) as ex:
            self.tell("Not reset", str(ex), QMessageBox.Icon.Warning)
            return False
        self.saved_here()
        return True

    def undo_any(self):
        """Edit > Undo: the editor's own step on the Desktop page, else the last saved change."""
        if self.pages.currentWidget() is self.live_page:
            return self.live_page.undo()
        return self.undo()

    def undo(self):
        try:
            what = store.undo()
        except (gate.Refused, ValueError, OSError) as ex:
            self.tell("Undo", str(ex), QMessageBox.Icon.Warning)
            return ""
        if not what:
            self.tell("Undo", "There is nothing to undo.")
            return ""
        self.saved_here()
        self.statusBar().showMessage("Undone: %s" % what, 6000)
        return what

    def restart_app(self):
        slot = self.grid.current_slot()
        if slot is None:
            return None
        how, app_id = apply.how(slot.src, self.shell_table)
        if how != "restart":
            return None
        try:
            argv = apply.restart_app(app_id)
        except (gate.Refused, RuntimeError, OSError) as ex:
            self.tell("Restart %s" % slot.src.title, str(ex), QMessageBox.Icon.Warning)
            return None
        self.restarts.append(argv)
        self.statusBar().showMessage("Restarting %s ..." % slot.src.title, 6000)
        return argv

    # ------------------------------------------------------------ packs and the guide
    def import_pack(self, path=None):
        if self.gate_text:
            return None
        path = path or self.ask_open("Import icon pack", [("Icon packs", ["*.zip", packs.LIST_NAME]),
                                                          ("All files", ["*"])])
        if not path:
            return None
        if os.path.basename(path) == packs.LIST_NAME:
            path = os.path.dirname(path)
        try:
            plan = packs.plan_import(path, self.cat)
        except packs.PackError as ex:
            self.tell("Import icon pack", "This is not an icon pack that can be used:\n%s" % ex, QMessageBox.Icon.Warning)
            return None
        try:
            d = dialogs.ImportDialog(plan, self, readonly=self.gate_text)
            if self.run_dialog(d) != QDialog.DialogCode.Accepted:
                return None
            res = packs.apply_import(plan)
        except (gate.Refused, ValueError, OSError) as ex:
            self.tell("Import icon pack", str(ex), QMessageBox.Icon.Warning)
            return None
        finally:
            plan.close()
        self.saved_here()
        self.statusBar().showMessage("Imported %d icons from %s" % (len(res["set"]), res["pack"]), 8000)
        return res

    def export_pack(self, dest=None, name=None):
        if not self.choices:
            self.tell("Export my icons", "You have not chosen any icon yet: there is nothing to export.")
            return None
        name = name or dialogs.ask_text(self, "Export my icons", "Name of the pack:", "My icons")
        if not name:
            return None
        dest = dest or self.ask_save("Export my icons as a pack", name.replace(" ", "-") + ".zip",
                                     [("Zip file", ["*.zip"])])
        if not dest:
            return None
        try:
            res = packs.export_pack(dest, name)
        except (packs.PackError, OSError) as ex:
            self.tell("Export my icons", str(ex), QMessageBox.Icon.Warning)
            return None
        extra = ("\n%d chosen pictures were missing and are left out." % len(res["missing"])) if res["missing"] else ""
        self.tell("Export my icons", "%d icons saved to %s.%s" % (res["slots"], res["path"], extra))
        return res

    def save_guide(self, dest=None):
        dest = dest or self.ask_save("Save the icon pack guide", "icon-pack-guide.html", [("Web page", ["*.html"])])
        if not dest:
            return None
        try:
            guide.write_guide(self.cat, dest)
        except OSError as ex:
            self.tell("Icon pack guide", str(ex), QMessageBox.Icon.Warning)
            return None
        self.statusBar().showMessage("Guide saved to %s" % dest, 8000)
        return dest

    # ------------------------------------------------------------ look, about, state
    def theme(self):
        return self.cfg.data.get("theme", "follow")

    def _check_theme(self):
        cur = self.theme()
        for k, x in self.theme_actions.items():
            x.setChecked(k == cur)

    def set_theme(self, value, save=True):
        if value not in ("follow", "light", "dark"):
            value = "follow"
        if save:
            self.cfg.set("theme", value)
        else:
            self.cfg.data["theme"] = value
        self._check_theme()
        f = getattr(QApplication.instance(), "_studio_follow", None)
        if f is not None:
            f.set_pin(value)

    def restyled(self):
        self.grid.tiles.clear()
        self.grid.viewport().update()
        self.show_current()

    def about(self):
        t = self.theme()
        about.show_about(
            self,
            title=DISPLAY_NAME,
            version=VERSION,
            summary="Personalization editor for NFUA OS themes, desktop settings, and icon slots.",
            features=(
                "Themes & Presets: switch dark or light looks and save or restore appearance presets",
                "Desktop & Bar editor with live miniature preview, colour pickers, and rollback",
                "Customize app and shell icon slots, preview at multiple sizes, and import or export packs",
            ),
            shortcuts=(
                ("Ctrl+F", "Focus icon search"),
                ("Ctrl+Z", "Undo last change"),
                ("Ctrl+Y", "Redo change on Desktop tab"),
                ("F5", "Reload icon catalog and choices"),
            ),
            icon=app_icon(),
            dark=None if t == "follow" else (t == "dark"),
        )

    def workers(self):
        return [p.worker for p in (getattr(self, "presets_page", None), getattr(self, "live_page", None))
                if p is not None and getattr(p, "worker", None) is not None]

    def showEvent(self, ev):
        for w in self.workers():
            w.resume()
        super().showEvent(ev)

    def closeEvent(self, ev):
        for w in self.workers():                 # answers that come after the window closed are dropped
            w.stop()
        if self.icons_off:
            self.icons_off()
            self.icons_off = None
        st = config.read(state_file())
        st["geometry"] = qws.save(self, self.track)
        st["split"] = self.split.sizes()
        cur = self.grid.current_slot()
        st["slot"] = cur.id if cur else None
        try:
            config.atomic_write(state_file(), st)
        except OSError:
            pass
        super().closeEvent(ev)

    def status(self):
        cur = self.grid.current_slot()
        st = {"visible": self.isVisible(), "slots": len(self.cat), "shown": self.grid.model_.rowCount(),
              "counts": self.cat.counts(self.choices), "selected": cur.id if cur else None, "filter": self.flt(),
              "search": self.search.text(), "area": self.area, "app": self.app_filter, "gate": self.gate_text,
              "library_reads_it": userlayer.library_has_layer(), "file": userlayer.user_file(),
              "painted": bool(self.paint_watch.painted), "tiles_painted": self.grid.tiles.painted,
              "page": next((k for k, w in self._page_map.items() if w is self.pages.currentWidget()), None),
              "dev": self.dev,
              "presets_busy": self.presets_page.busy, "live": self.live_page.status_fields()}
        f = getattr(QApplication.instance(), "_studio_follow", None)
        st.update(f.status_fields(True) if f is not None and hasattr(f, "status_fields")
                  else theme.status_fields("apps", has_light=True, setting=self.theme()))
        return st


def build(dev=False):
    app = QApplication.instance()
    if app is None:
        with widgets.plain_platform_theme():
            app = QApplication([APP])
    crash.install(app, APP)
    app.setApplicationName(APP)
    app.setApplicationDisplayName("")
    app.setDesktopFileName(APP)
    if not getattr(app, "_nfua_common_accesskey_style", None):
        accesskeys.install(app)
    holder = {}

    def restyle(_c, m):                      # the ONE place that applies colours (dark / light)
        look.use(m)
        app.setStyleSheet(look.qss())
        w = holder.get("win")
        if w is not None:
            w.restyled()
        for t in app.topLevelWidgets():
            t.update()

    app._studio_follow = qmode.follow(app, restyle, which="apps", colours=look.table, pin=theme_setting)
    app.setWindowIcon(app_icon())
    win = Studio(dev=dev)
    holder["win"] = win
    return app, win


def wake_on_signals(app, quit_fn, signals=(signal.SIGTERM, signal.SIGINT)):
    """Quit at once on SIGTERM / SIGINT. Python runs a signal handler only when the interpreter
    gets control, and Qt's loop sleeps in C while nothing happens (no focused text field, no
    blinking cursor), so the C-level handler also writes a byte into a socket pair that Qt's loop
    watches: the loop wakes, the Python handler runs. Nothing while idle.
    (Same as nfua-sticky's; a library version will replace both.)"""
    import socket
    from PyQt6.QtCore import QSocketNotifier
    r, w = socket.socketpair()
    r.setblocking(False)
    w.setblocking(False)
    signal.set_wakeup_fd(w.fileno(), warn_on_full_buffer=False)

    def drain():
        try:
            while r.recv(64):
                pass
        except OSError:
            pass

    note = QSocketNotifier(r.fileno(), QSocketNotifier.Type.Read, app)
    note.activated.connect(lambda *_: drain())
    for sig in signals:
        signal.signal(sig, lambda *_: QTimer.singleShot(0, quit_fn))
    return r, w, note


PAGES = ("icons", "presets", "desktop")


def main(slot=None, page=None, dev=False):
    lock = instance.lock(APP)
    if lock is None:
        ok = instance.hand_over(SOCK, "SHOW\t" + (slot or ""), wait=8)
        if ok and page:
            instance.ask(SOCK, "PAGE\t" + page, timeout=5)
        return 0 if ok else 1
    app, win = build(dev=dev)

    def apply_setting(key, value):
        if key == "theme":
            win.set_theme(value, save=False)
        elif key == "filter":
            fi = win.filter.findData(value)
            if fi >= 0:
                win.filter.setCurrentIndex(fi)

    def command(line, pid):
        r = cli.serve_hook(line, KEYS, settings=lambda: dict(win.cfg.data), apply=apply_setting, state=win.status)
        if r is not None:
            return r
        if line.startswith("SHOW"):
            sid = line[5:] if "\t" in line else ""
            if win.isMinimized():
                win.showNormal()
            widgets.raise_window(win)
            if sid:
                win.select(sid)
                win.pages.setCurrentWidget(win.split)
            return "OK"
        if line.startswith("PAGE\t"):
            want = line[5:]
            target = win._page_map.get(want)
            if target is None:
                return "ERR unknown page"
            win.pages.setCurrentWidget(target)
            widgets.raise_window(win)
            return "OK"
        if line == "PING":
            return "OK"
        if line == "QUIT":
            return "OK", win.close
        return "ERR unknown command"

    server = QtLineServer(SOCK, command, parent=app)
    server.listen()
    if slot:
        win.select(slot)
        if not page:
            win.pages.setCurrentWidget(win.split)
    if page in win._page_map:
        win.pages.setCurrentWidget(win._page_map[page])
    win.show()
    widgets.raise_window(win)
    win.wake = wake_on_signals(app, win.close)
    app.exec()
    server.close()
    return leave.leave(0)


__all__ = ["build", "main", "Studio", "QSize"]
