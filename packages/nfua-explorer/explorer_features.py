"""The optional features of the explorer window (features.py), as a mixin of ExplorerWindow.

Every method here is only reached when its feature is switched on; with all of them off
(the simple edition) the window behaves exactly like the original explorer."""

import os
import stat
import time

from PyQt6.QtCore import QEvent, QItemSelectionModel, QPoint, Qt, QTimer
from PyQt6.QtGui import QFont, QMouseEvent
from PyQt6.QtWidgets import (QApplication, QFileDialog, QInputDialog, QLabel, QLineEdit, QMessageBox, QSplitter,
                             QVBoxLayout, QWidget)

import archive as AR
import core
import devices as DV
import extras as X
import panels as P
import look
import widgets as W
from look import K
from core import icon

UNDO = X.UndoStack()          # shared by every window, like the files themselves
TRANSFER_MODES = ("copy", "move", "zip", "unzip", "extract", "compress", "trash", "delete")


def free_space(dest):
    """Free bytes where `dest` (or its nearest existing parent) lives, or None.  Worker threads
    only; core._stat_with_timeout gives up on a stalled network share instead of hanging."""
    probe = dest
    try:
        while not os.path.isdir(probe) and probe != os.path.dirname(probe):
            probe = os.path.dirname(probe)
    except (OSError, TypeError, ValueError):
        return None
    st = core._stat_with_timeout(probe)
    return st[1] if st else None


class FeatureMixin:
    # ------------------------------------------------------------ building
    def _build_features(self):
        f = self.feat
        cl = self.content.layout()
        # selection mode bar above the files
        self.selbar = None
        if f("selection_mode"):
            self.selbar = P.SelectionBar()
            self.selbar.action.connect(self._selbar_action)
            self.selbar.hide()
            cl.insertWidget(1, self.selbar)
        self.selection_mode = False
        # terminal under the files
        self.vsplit = None
        self.terminal = None
        if f("terminal"):
            cl.removeWidget(self.tabs_stack)
            self.vsplit = QSplitter(Qt.Orientation.Vertical)
            self.vsplit.setHandleWidth(3)
            self.vsplit.setChildrenCollapsible(False)
            self.vsplit.addWidget(self.tabs_stack)
            cl.addWidget(self.vsplit, 1)
        # details pane on the right
        self.info = None
        self.info_timer = QTimer(self)
        self.info_timer.setSingleShot(True)
        self.info_timer.timeout.connect(self._update_info)
        if f("info_panel"):
            self.info = P.InfoPanel(self.cfg, self.feat)
            self.split.addWidget(self.info)
            self.split.setStretchFactor(2, 0)
            sizes = self.split.sizes()
            w = int(self.cfg.get("info_width", 280))
            self.split.setSizes([sizes[0], max(sizes[1] - w, 200), w])
            self.info.setVisible(bool(self.cfg.get("info_visible", False)))
        # zoom slider
        if f("zoom"):
            self.zoom_slider = P.ZoomSlider()
            self.zoom_slider.valueChanged.connect(lambda v: self.set_view(P.ZOOM_STEPS[v]))
            self.status.add_zoom(self.zoom_slider)
        self.typed = ""
        self.typed_label = None
        self.typed_timer = QTimer(self)
        self.typed_timer.setSingleShot(True)
        self.typed_timer.timeout.connect(self._typed_reset)

    def _setup_pane_features(self, p):
        f = self.feat
        p.model.expand_enabled = f("expand_folders")
        p.model.dir_sizes = f("folder_sizes")
        p.model.tags_enabled = f("tags")
        p.details.box_select = f("rubberband")
        p.pc.canvas.hide_drives = f("sidebar_edit")
        p.search_filters = {}
        p.search_contents = False
        h = p.details.header()
        h.customContextMenuRequested.connect(lambda pos: self._in(p, self._header_menu, pos))

    def nav_rebuild(self):
        f = self.feat
        ex = {"recent": f("recent"), "trash": f("recycle_bin"), "network": f("network"),
              "sidebar_edit": f("sidebar_edit")}
        if f("saved_searches"):
            ex["searches"] = self.cfg.get("saved_searches", [])
        if f("network"):
            ex["hosts"] = X.known_hosts(self.cfg)
        if f("recycle_bin"):
            ex["trash_full"] = self._trash_full()
        self.nav.extra = ex
        self.nav.rebuild(self.cfg["pins"], self.local, self.network)
        if self.active is not None and self.active.loc is not None:
            self.nav.select_loc(self.active.loc)

    @staticmethod
    def _trash_full():
        """Recycle Bin icon state; never blocks on a network share (extras.trash_full)."""
        return X.trash_full()

    # ------------------------------------------------- special locations
    # "zip": inside a compressed folder, ("zip", <archive file>, <folder inside, "" = top>)
    SPECIAL = {"recent": ("Recent files", "recent"), "trash": ("Recycle Bin", "trash_full"),
               "net": ("Network", "network"), "searches": ("Saved searches", "saved_search"),
               "zip": ("Compressed Folder", "folder"),
               "dev": ("Portable device", "drive_phone")}
    # "dev": on a phone / camera, ("dev", <device root uri>, <folder inside, "" = top>)

    def special_title(self, loc):
        if loc[0] == "dev":
            return loc[2].rsplit("/", 1)[-1] if loc[2] else self.device_name(loc[1])
        if loc[0] == "zip":
            return os.path.basename(loc[2]) if loc[2] else os.path.basename(loc[1])
        if loc[0] == "net" and len(loc) > 1:
            return self.cfg.get("hosts", {}).get(loc[1], loc[1])
        return self.SPECIAL[loc[0]][0]

    def special_icon(self, loc):
        if loc[0] == "dev":
            return "folder" if loc[2] else "drive_" + DV.kind_of(loc[1])
        if loc[0] == "zip":
            return "folder" if loc[2] else core.icon_name_for(loc[1], False)
        if loc[0] == "net" and len(loc) > 1:
            return "this_pc"
        if loc[0] == "trash":
            return "trash_full" if self._trash_full() else "trash_empty"
        return self.SPECIAL[loc[0]][1]

    def special_crumbs(self, loc):
        if loc[0] == "dev":
            out = [("This PC", ("pc",)), (self.device_name(loc[1]), ("dev", loc[1], ""))]
            cur = ""
            for part in [p for p in loc[2].split("/") if p]:
                cur = (cur + "/" + part).strip("/")
                out.append((part, ("dev", loc[1], cur)))
            return out
        if loc[0] == "zip":
            out = self.crumbs(("dir", os.path.dirname(loc[1])))
            out.append((os.path.basename(loc[1]), ("zip", loc[1], "")))
            cur = ""
            for part in [p for p in loc[2].split("/") if p]:
                cur = (cur + "/" + part).strip("/")
                out.append((part, ("zip", loc[1], cur)))
            return out
        if loc[0] == "net" and len(loc) > 1:
            return [("Network", ("net",)), (self.special_title(loc), loc)]
        return [(self.special_title(loc), loc)]

    def load_special(self, loc):
        """Fill the list for recent / trash / net locations (in the background)."""
        self.gen += 1
        gen, pane = self.gen, self.pane
        kind = loc[0]
        for v in (self.details, self.icons):
            v.empty_text = "Working on it..."
        self.model.set_entries([])
        if kind == "recent":
            work = lambda: [core.make_entry(p) for p in X.recent_items(self.cfg)]
            empty = "No recent files."
        elif kind == "trash":
            work = X.list_trash
            empty = "The Recycle Bin is empty."
        elif kind == "zip":
            arc, inner = loc[1], loc[2]

            def work():
                tree = AR.folders_of(arc)
                if inner not in tree:
                    raise AR.ArchiveError("This folder is not in the archive.")
                return [ArcEntry(arc, inner, *row) for row in tree[inner]]
            empty = "This folder is empty."
        elif kind == "dev":
            uri = DV.folder_uri(loc)
            work = lambda: DV.list_folder(uri)
            empty = "This folder is empty."
            if not loc[2] and DV.scheme_of(uri) == "mtp":      # charging only: no storage shown
                empty = "Nothing to show yet. " + DV.MTP_HINT
        elif kind == "searches":
            searches = self.cfg.get("saved_searches", [])
            work = lambda: [core.Entry(s.get("name") or s.get("query", ""), f"::search:{i}", True, 0, 0,
                                       type_="Saved search", icon_="saved_search")
                            for i, s in enumerate(searches)]
            empty = "No saved searches. Search, then use Search > Save search."
        elif len(loc) == 1:
            def work():
                return [core.Entry(self.cfg.get("hosts", {}).get(h, h), "smb://" + h, True, 0, 0,
                                   type_="Computer", icon_="this_pc") for h in X.discover_hosts(self.cfg)]
            empty = "No computers found."
        else:
            host = loc[1]

            def work():
                out = []
                for name, comment in X.list_shares(host):
                    mp = X.share_mount_point(host, name)
                    out.append(core.Entry(name, f"smb://{host}/{name}", True, 0, 0,
                                          type_=("Network drive" if mp else "Shared folder") +
                                          (f" - {comment}" if comment else ""), icon_="drive_net"))
                return out
            empty = "This computer shares no folders."

        def done(r):
            if gen != pane.gen:
                return
            if isinstance(r, AR.NeedsPassword) and self.ask_archive_password(loc[1]) is not None:
                return self.load_special(loc)           # listed now that the password is known
            if isinstance(r, Exception):
                self.model.set_entries([])
                for v in (self.details, self.icons):
                    v.empty_text = str(r).split("\n\n")[0]
                if kind == "dev":           # locked / not trusted: say what to do on the phone
                    self.message(self.device_name(loc[1]), str(r), "error")
                return
            for v in (self.details, self.icons):
                v.empty_text = empty
            self.model.set_entries(r)
            self._selection_changed()
        core.run_async(work, lambda r: self._in(pane, done, r))

    # ------------------------------------------------------- details pane
    def toggle_info(self):
        if self.info is None:
            return
        vis = not self.info.isVisible()
        self.info.setVisible(vis)
        self.cfg["info_visible"] = vis
        if vis:
            self._update_info()

    def _update_info(self):
        if self.info is None or not self.info.isVisible() or self.active is None:
            return
        pane = self.active
        prev, self.pane = self.pane, pane
        try:
            loc = self.loc
            if loc is None:
                return
            if loc[0] == "pc":
                d = self.pc.canvas.selected_drive()
                if d:
                    e = core.Entry(d["name"], d.get("mount") or "", True, 0, 0, type_=d.get("fstype", "Drive"),
                                   icon_=self.drive_icon(d))
                    self.info.show_items([], d["name"], self.drive_icon(d), None)
                    if d.get("total"):
                        self.info._row("Free space", core.fmt_size(d.get("free") or 0))
                        self.info._row("Total size", core.fmt_size(d["total"]))
                    _ = e
                    return
                self.info.show_items([], "This PC", "this_pc", None)
                return
            entries = self.selected_entries()
            self.info.show_items(entries, self.loc_title(loc), self.loc_icon(loc),
                                 loc[1] if loc[0] == "dir" else None)
        finally:
            self.pane = prev

    # ------------------------------------------------------------ terminal
    def toggle_terminal(self):
        if self.vsplit is None:
            return
        if self.terminal is None:
            self.terminal = P.TerminalPanel()
            self.vsplit.addWidget(self.terminal)
            h = int(self.cfg.get("terminal_height", 220))
            total = sum(self.vsplit.sizes()) or 600
            self.vsplit.setSizes([max(total - h, 150), h])
            self.terminal.start(self.current_dir() or core.HOME)
            if self.terminal.failed:
                self.message("Terminal", f"The terminal could not start.\n\n{self.terminal.failed}", "error")
            QTimer.singleShot(400, self.terminal.setFocusToTerminal)
            return
        vis = not self.terminal.isVisible()
        self.terminal.setVisible(vis)
        if vis:
            self.terminal.follow(self.current_dir())
            self.terminal.setFocusToTerminal()
        else:
            self.cfg["terminal_height"] = self.terminal.height()
            self.file_view().setFocus()

    def _terminal_follow(self):
        if self.terminal is not None and self.terminal.isVisible() and self.pane is self.active:
            d = self.current_dir()
            if d:
                self.terminal.follow(d)

    # ---------------------------------------------------------------- zoom
    def zoom_step(self, delta):
        steps = P.ZOOM_STEPS
        i = steps.index(self.view_mode) if self.view_mode in steps else 0
        j = max(0, min(len(steps) - 1, i + delta))
        if j != i and self.loc and self.loc[0] != "pc":
            self.set_view(steps[j])

    # ---------------------------------------------------------- type-ahead
    def _typeahead_key(self, e):
        text = e.text()
        if not text or not text.isprintable() or e.modifiers() & (Qt.KeyboardModifier.ControlModifier |
                                                                  Qt.KeyboardModifier.AltModifier):
            return
        if text == " " and not self.typed:
            return
        self.typed += text
        self.typed_timer.start(1100)
        v = self.file_view()
        if self.typed_label is None or self.typed_label.parent() is not v:
            self.typed_label = QLabel(v)
            look.styled(self.typed_label, "QLabel{background:%(tip_bg)s;color:%(text)s;border:1px solid %(accent)s;"
                                          "padding:2px 6px;}")
        self.typed_label.setText(self.typed)
        self.typed_label.adjustSize()
        self.typed_label.move(v.width() - self.typed_label.width() - 22, v.height() - self.typed_label.height() - 8)
        self.typed_label.show()
        self.typed_label.raise_()

    def _typed_reset(self):
        self.typed = ""
        if self.typed_label is not None:
            self.typed_label.hide()

    # ----------------------------------------------------- selection mode
    def toggle_selection_mode(self, on=None):
        if self.selbar is None:
            return
        self.selection_mode = (not self.selection_mode) if on is None else on
        self.selbar.setVisible(self.selection_mode)
        self.selbar.set_count(len(self.selected_entries()))

    def _selbar_action(self, k):
        if k == "exit":
            self.toggle_selection_mode(False)
        elif k == "all":
            self.select_all()
        elif k == "none":
            self.select_none()
        elif k == "invert":
            self.invert_selection()
        elif k == "copy":
            self.copy()
        elif k == "cut":
            self.copy(cut=True)
        elif k == "delete":
            self.delete()
        elif k == "rename":
            self.rename_selected()
        elif k == "open":
            self.open_selected()

    def selection_click(self, view, e):
        """In selection mode a click toggles an item instead of selecting only it."""
        if not self.selection_mode or e.button() != Qt.MouseButton.LeftButton:
            return False
        idx = view.indexAt(e.position().toPoint())
        if not idx.isValid():
            return False
        sm = view.selectionModel()
        sm.select(idx, QItemSelectionModel.SelectionFlag.Toggle | QItemSelectionModel.SelectionFlag.Rows)
        sm.setCurrentIndex(idx, QItemSelectionModel.SelectionFlag.NoUpdate)
        return True

    # ------------------------------------------------------------- columns
    def _header_menu(self, pos):
        m = self.menu()
        h = self.details.header()
        names = [(1, "Date modified"), (2, "Type"), (3, "Size"), (4, "Folder")]
        if self.feat("tags"):
            names += [(5, "Tags"), (6, "Rating")]
        shown = self.cfg.setdefault("shown_cols", [])
        hidden = self.cfg.setdefault("hidden_cols", [])
        for col, name in names:
            vis = not self.details.isColumnHidden(col)

            def flip(col=col, vis=vis):
                if vis:
                    if col not in hidden:
                        hidden.append(col)
                    if col in shown:
                        shown.remove(col)
                else:
                    if col in hidden:
                        hidden.remove(col)
                    if col not in shown:
                        shown.append(col)
                for _w, p in self._all_panes():
                    _w._in(p, _w.apply_columns)
            self.act(m, name, flip, checked=vis)
        m.exec(h.mapToGlobal(pos))

    def _all_panes(self):
        from explorer import all_panes
        return all_panes()

    def apply_columns(self):
        """Which Details columns show for the location in this pane."""
        loc = self.loc
        if loc is None:
            return
        hidden = set(self.cfg.get("hidden_cols", []))
        shown = set(self.cfg.get("shown_cols", []))
        listing = loc[0] in ("search", "recent", "trash", "zip")
        self.details.setColumnHidden(1, 1 in hidden)
        self.details.setColumnHidden(2, 2 in hidden)
        self.details.setColumnHidden(3, 3 in hidden)
        self.details.setColumnHidden(4, not (listing or 4 in shown) or 4 in hidden)
        tags = self.feat("tags")
        self.details.setColumnHidden(5, not (tags and 5 in shown))
        self.details.setColumnHidden(6, not (tags and 6 in shown))
        self.model.date_label = "Date deleted" if loc[0] == "trash" else "Date modified"
        self.model.headerDataChanged.emit(Qt.Orientation.Horizontal, 1, 1)
        self.model.COLS = list(W.FileModel.COLS)
        if loc[0] == "trash":
            self.model.COLS[4] = "Original location"
        elif loc[0] == "zip":
            self.model.COLS[4] = "Compressed size"
        self.model.headerDataChanged.emit(Qt.Orientation.Horizontal, 4, 4)

    # --------------------------------------------------------------- undo
    def record(self, kind, items, **extra):
        if self.feat("undo"):
            UNDO.push(kind, items, **extra)

    def undo(self):
        if not UNDO.done:
            return
        rec = UNDO.done.pop()

        def done(r):
            if isinstance(r, Exception):
                self.message("Undo", str(r), "error")
                return
            redo, _touched, errors = r
            if redo is not None:
                UNDO.undone.append(redo)
            if errors:
                self.message("Undo", "Some items could not be put back:\n\n" + "\n".join(errors[:8]), "error")
            self._reload_everywhere()
        core.run_async(lambda: X.UndoStack.reverse(rec), done)

    def redo(self):
        if not UNDO.undone:
            return
        rec = UNDO.undone.pop()

        def done(r):
            if isinstance(r, Exception):
                self.message("Redo", str(r), "error")
                return
            _touched, errors = r
            UNDO.done.append(rec)
            if errors:
                self.message("Redo", "Some items could not be processed:\n\n" + "\n".join(errors[:8]), "error")
            self._reload_everywhere()
        core.run_async(lambda: X.UndoStack.replay(rec), done)

    def _reload_everywhere(self):
        X.trash_changed()
        for _w, p in self._all_panes():
            if p.loc and p.loc[0] in ("dir", "trash", "recent"):
                p.reload_timer.start(120)
        from explorer import windows
        for w in windows:
            if w.feat("recycle_bin"):
                QTimer.singleShot(400, w.nav_rebuild)

    def record_job(self, job):
        """After a file job: remember it for Undo."""
        if not self.feat("undo") or getattr(job, "cancelled", False) or getattr(job, "no_undo", False):
            return
        mode = job.mode
        if mode == "move":
            pairs = [(s, d) for s, d in getattr(job, "pairs", []) if os.path.lexists(d) and not os.path.lexists(s)]
            self.record("move", pairs)
        elif mode in ("copy", "zip", "unzip", "extract", "compress"):
            mtimes = dict(getattr(job, "created_mtimes", None) or {})
            self.record("copy", [p for p in job.created if os.path.lexists(p)], mtimes=mtimes)
        elif mode == "trash":
            self.record("trash", [p for p in job.sources if not os.path.lexists(p)], t=job.started)

    # --------------------------------------------------------- recycle bin
    def trash_restore(self, entries=None):
        entries = entries if entries is not None else [e for e in self.selected_entries() if hasattr(e, "orig")]
        if not entries:
            return

        def done(r):
            restored, errors = r if isinstance(r, tuple) else ([], [str(r)])
            if errors:
                self.message("Restore", "Some items could not be restored:\n\n" + "\n".join(errors[:8]), "error")
            self._reload_everywhere()
        core.run_async(lambda: X.restore_trash(entries), done)

    def trash_delete(self, entries=None):
        entries = entries if entries is not None else self.selected_entries()
        if not entries:
            return
        what = f"'{entries[0].name}'" if len(entries) == 1 else f"these {len(entries)} items"
        r = self.message("Delete File", f"Are you sure you want to permanently delete {what}?", "warning",
                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if r != QMessageBox.StandardButton.Yes:
            return
        core.run_async(lambda: X.delete_from_trash(entries), lambda _r: self._reload_everywhere())

    def trash_empty(self):
        r = self.message("Delete Multiple Items", "Are you sure you want to permanently delete all of the items "
                         "in the Recycle Bin?", "warning",
                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if r == QMessageBox.StandardButton.Yes:
            def done(errors):
                self._reload_everywhere()
                if not errors:
                    core.play_event_sound("empty_trash")
            core.run_async(X.empty_trash, done)

    # ----------------------------------------------------------- archives
    def extract(self, how, paths=None):
        """how: "smart" (Extract here), "folder" (each into its own folder), "choose"."""
        paths = paths or [p for p in self.selected_paths()
                          if AR.is_native(p) or X.is_archive(os.path.basename(p))]
        paths = [p for p in paths if not os.path.isdir(p)]
        if not paths:
            return
        dest = os.path.dirname(paths[0])
        if how == "choose":
            dest = core.pick_folder(self, "Extract to", dest)
            if not dest:
                return
            how = "folder"
        native = [p for p in paths if AR.is_native(p)]      # zip: read here, no other program
        other = [p for p in paths if not AR.is_native(p)]
        if native:
            self.extract_native(native, dest, how)
        if other and not X.SEVENZIP:
            self.message("Extract", "7-Zip (the 7z command) is needed to extract this kind of archive.", "error")
        elif other:
            self.run_archive("extract", other, dest, how)

    def extract_native(self, paths, dest, how, show=False, done=None, members=None, strip="", opened=None, undo=True):
        """Look into the archives on a worker thread (nothing is written), ask what has to be
        asked (suspicious size, password), then start the extraction as a file job.
        show: open the destination afterwards; done: called when all is over (or nothing started);
        members / strip: only these entries of the (one) archive, without this leading folder;
        opened(job): called after each job that ran."""
        title = "Compressed (zipped) Folders"

        room = {}

        def look():
            room["free"] = free_space(dest)       # here, off the UI thread: dest may be a stalled share
            out = []
            for p in paths:
                try:
                    out.append((p, AR.inspect(p), ""))
                except AR.NeedsPassword as ex:
                    out.append((p, None, ex))
                except AR.ArchiveError as ex:
                    out.append((p, None, str(ex)))
            return out

        def go(found):
            plain, locked, tools = [], [], []
            for p, info, err in found if isinstance(found, list) else []:
                name = os.path.basename(p)
                if isinstance(err, AR.NeedsPassword):        # even the names are hidden: ask first
                    info = self.ask_archive_password(p)
                    if info is None:
                        continue
                    err = ""
                if err or info["unsupported"]:
                    self.message(title, err or f"{name} cannot be extracted: {info['unsupported']}.", "error")
                    continue
                if info["bomb"] and self.message(
                        title, f"{name} is {core.fmt_size(info['packed'])} but would unpack to "
                        f"{core.fmt_size(info['total'])} in {info['files']} files.\n\n"
                        "Archives like this are sometimes made to fill a drive. Extract it anyway?", "warning",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    continue
                free = room.get("free")
                if free is not None and info["total"] > free:
                    self.message(title, f"There is not enough space to extract {name}.\n\n"
                                 f"Needed: {core.fmt_size(info['total'])}    Free: {core.fmt_size(free)}", "error")
                    continue
                if info["kind"] == "tool" and not info["encrypted"]:
                    tools.append((p, None, info["bomb"]))
                elif info["encrypted"]:
                    pwd, label = ZIP_PASSWORDS.get(p), f"{name} is protected with a password.\nPassword:"
                    if pwd is not None and not AR.password_ok(p, pwd):
                        pwd = None
                    while pwd is None:
                        text, ok = QInputDialog.getText(self, title, label, QLineEdit.EchoMode.Password)
                        if not ok:
                            break
                        if AR.password_ok(p, text):
                            pwd = text
                        label = f"That password does not open {name}.\nPassword:"
                    if pwd is not None:
                        ZIP_PASSWORDS[p] = pwd          # not asked again while this Explorer runs
                        if info["kind"] == "tool":
                            tools.append((p, pwd, info["bomb"]))
                        else:
                            locked.append((p, pwd, info["bomb"]))
                else:
                    plain.append((p, info["bomb"]))
            plain_ok = [p for p, bomb in plain if not bomb]
            plain_bomb = [p for p, bomb in plain if bomb]
            jobs = (([(plain_ok, None, False)] if plain_ok else [])
                    + ([(plain_bomb, None, True)] if plain_bomb else [])
                    + [([p], pwd, bomb) for p, pwd, bomb in locked])
            left = [len(jobs) + len(tools)]

            def over(ui=None):
                left[0] -= 1
                if ui is not None and show and ui.job.targets and not ui.job.cancelled \
                        and os.path.isdir(ui.job.targets[0]):
                    from explorer import open_window
                    open_window(self.cfg, ("dir", ui.job.targets[0]))
                if ui is not None and opened:
                    opened(ui.job)
                if left[0] <= 0 and done:
                    done()
            if not jobs and not tools:
                left[0] = 1
                return over()
            for p, pwd, bomb in tools:                # 7z, rar: the installed 7-Zip does the work
                job = X.ArchiveJob("extract", [p], dest, how)
                job.members, job.strip, job.pwd, job.allow_bomb = members, strip.strip("/"), pwd, bomb
                if not undo:
                    job.no_undo = True
                ui = self._start_job(job)
                ui.after = lambda ui=ui: over(ui)
            for group, pwd, bomb in jobs:
                self._job_opts = {"how": how, "pwd": pwd, "members": members, "strip": strip,
                                  "allow_bomb": bomb, "undo": bool(undo)}
                ui = self.run_job("unzip", group, dest)
                ui.after = lambda ui=ui: over(ui)
        core.run_async(look, go)

    # ------------------------------------------- inside a compressed folder
    def open_archive(self, path, inner=""):
        self.navigate(("zip", path, inner.strip("/")))

    def zip_open_file(self, e):
        """Open a file that is inside an archive: it is extracted to a temporary folder
        (emptied when the Explorer ends and when it starts) and opened read-only."""
        folder = zip_temp_dir()
        if folder is None:
            return self.message("File Explorer", "The temporary folder could not be made.", "error")
        target = os.path.join(folder, e.name)

        def opened(job):
            if job.cancelled or not os.path.isfile(target):
                return
            try:
                os.chmod(target, 0o444)
            except OSError:
                pass
            core._SKIP_RECENT.add(target)
            try:
                if not core.open_file(target):
                    self.message("File Explorer", f"Could not open {e.name}.", "error")
            finally:
                core._SKIP_RECENT.discard(target)
        self.extract_native([e.arc], folder, "exact", members=[e.member], strip=e.inner, opened=opened, undo=False)

    def zip_extract_selected(self, dest=None):
        """Extract the selected entries of the open archive (all of this folder when none)."""
        loc = self.loc
        if not loc or loc[0] != "zip":
            return
        entries = [e for e in self.selected_entries() if isinstance(e, ArcEntry)]
        if dest is None:
            dest = core.pick_folder(self, "Extract to", os.path.dirname(loc[1]))
            if not dest:
                return
        members = [e.member for e in entries] or ([loc[2]] if loc[2] else None)
        self.extract_native([loc[1]], dest, "exact", members=members, strip=loc[2])

    def zip_extract_all(self):
        loc = self.loc
        d = P.ExtractDialog(loc[1], self)
        if d.exec():
            self.extract_native([loc[1]], d.dest(), "exact", show=d.show_files.isChecked())

    def extract_virtual(self, paths, dest):
        """Paste or drop of entries of an archive (their "<archive>/<inside>" paths) into a real
        folder: extract them there.  Returns the paths that were not such entries."""
        rest, groups = [], {}
        for p in paths:
            hit = AR.split_virtual(p)
            if hit is None:
                rest.append(p)
            else:
                groups.setdefault((hit[0], os.path.dirname(hit[1])), []).append(hit[1])
        for (arc, parent), members in groups.items():
            self.extract_native([arc], dest, "exact", members=members, strip=parent)
        return rest

    def zip_properties(self, entries):
        e = entries[0]
        lines = [f"Name:\t{e.name}", f"Type:\t{e.type}", f"Location:\t{e.arc}" + (f"\\{e.inner}" if e.inner else "")]
        if not e.is_dir:
            lines += [f"Size:\t{core.fmt_size(e.size)} ({core.fmt_bytes(e.size)})",
                      f"Compressed size:\t{core.fmt_size(e.packed)}", f"Ratio:\t{e.ratio}"]
        if e.mtime:
            lines.append(f"Modified:\t{core.fmt_date(e.mtime)}")
        if e.locked:
            lines.append("Password protected:\tYes")
        if len(entries) > 1:
            total = sum(x.size for x in entries)
            lines = [f"{core.fmt_num(len(entries))} items", f"Size:\t{core.fmt_size(total)}",
                     f"Compressed size:\t{core.fmt_size(sum(x.packed for x in entries))}"]
        self.message(f"{e.name} Properties" if len(entries) == 1 else "Properties", "\n".join(lines), "info")

    # ------------------------------------------------ phones and cameras (devices.py)
    def device_name(self, uri):
        d = next((d for d in self.all_drives() if d.get("device") == uri), None)
        return d["name"] if d else DV.name_of(uri.split("://", 1)[1].split("/", 1)[0]).replace("_", " ")

    def open_device(self, d, new_window=False, inner=""):
        """Open a phone / camera: mount it first when needed (an AFC phone asks to be unlocked
        and trusted then; the message says so)."""
        uri = d["device"]
        loc = ("dev", uri, inner)

        def go():
            if new_window:
                from explorer import open_window
                open_window(self.cfg, loc)
            else:
                self.navigate(loc)
        if d.get("mounted"):
            return go()

        def done(r):
            if isinstance(r, Exception):
                return self.message(d["name"], str(r), "error")
            d["mounted"] = True
            DV.forget()
            self._refreshing = False
            self.refresh_drives()
            go()
        core.run_async(lambda: DV.mount(uri), done)

    def device_import(self, uri):
        if not DV.start_import(uri):
            self.message("Import pictures and videos", "Import pictures and videos could not be started.", "error")

    def device_actions(self, m, d):
        """Right-click menu of a phone / camera (This PC, the navigation pane)."""
        a = self.act(m, "Open", lambda: self.open_device(d))
        f = a.font()
        f.setBold(True)
        a.setFont(f)
        self.act(m, "Open in new window", lambda: self.open_device(d, new_window=True))
        if DV.import_args(d["device"]):           # nfua-import --device <uri>, only while installed
            m.addSeparator()
            self.act(m, "Import pictures and videos", lambda: self.device_import(d["device"]))
        m.addSeparator()
        self.act(m, "Properties", lambda: self.device_properties(d))

    def device_properties(self, d):
        kind = {"iphone": "Phone / tablet", "camera": "Camera", "phone": "Portable device (phone)"}[d["kind"]]
        lines = [f"Name:\t{d['name']}", f"Type:\t{kind}", f"Location:\t{d['device']}",
                 "Connected:\t" + ("Yes, opened" if d.get("mounted") else "Yes (opens when you open it)")]
        self.message(f"{d['name']} Properties", "\n".join(lines), "info")

    def dev_entries(self):
        return [e for e in self.selected_entries() if isinstance(e, DV.DevEntry)]

    def dev_open_file(self, e):
        """Open a file of a phone: copied to the temporary folder (as for archives), opened
        read-only."""
        folder = zip_temp_dir()
        if folder is None:
            return self.message("File Explorer", "The temporary folder could not be made.", "error")
        target = core.unique_path(folder, e.name)

        def done(r):
            if isinstance(r, Exception):
                return self.message("File Explorer", f"Could not open {e.name}.\n\n{r}", "error")
            try:
                os.chmod(target, 0o444)
            except OSError:
                pass
            core._SKIP_RECENT.add(target)
            try:
                if not core.open_file(target):
                    self.message("File Explorer", f"Could not open {e.name}.", "error")
            finally:
                core._SKIP_RECENT.discard(target)
        core.run_async(lambda: DV.read_to(e.path, target, None, e.mtime), done)

    def copy_from_device(self, paths, dest):
        """Paste or drop of phone / camera items into a real folder: copied there with the copy
        dialog.  Returns the paths that were not device items."""
        uris = [p for p in paths if DV.is_uri(p)]
        if not uris or not dest or not os.path.isdir(dest):
            return [p for p in paths if not DV.is_uri(p)]
        known = {e.path: e for _w, p in self._all_panes() for e in p.model.rows if isinstance(e, DV.DevEntry)}

        def items():
            out = []
            for u in uris:
                e = known.get(u)
                if e is None:                     # not on screen: ask the device what it is
                    parent = u.rstrip("/").rsplit("/", 1)[0] + "/"
                    e = next((x for x in DV.list_folder(parent) if x.path.rstrip("/") == u.rstrip("/")), None)
                if e is not None:
                    out.append((e.path, e.is_dir, e.size, e.mtime))
            return out
        if all(u in known for u in uris):
            self._start_job(DV.CopyOutJob(items(), dest))
        else:
            def go(r):
                if isinstance(r, Exception):
                    return self.message("File Explorer", str(r), "error")
                if r:
                    self._start_job(DV.CopyOutJob(r, dest))
            core.run_async(items, go)
        return [p for p in paths if not DV.is_uri(p)]

    def dev_copy_to(self, entries=None):
        entries = entries if entries is not None else self.dev_entries()
        if not entries and self.loc[2]:
            return
        dest = core.pick_folder(self, "Copy to", os.path.join(core.HOME, "Pictures"))
        if not dest:
            return
        self._start_job(DV.CopyOutJob([(e.path, e.is_dir, e.size, e.mtime) for e in entries], dest))

    def dev_delete(self, entries=None):
        """Delete on the phone: always asked first (there is no Recycle Bin on a device)."""
        entries = entries if entries is not None else self.dev_entries()
        if not entries:
            return
        if len(entries) == 1:
            what = "folder" if entries[0].is_dir else "file"
            title = "Delete Folder" if entries[0].is_dir else "Delete File"
            text = (f"Are you sure you want to permanently delete this {what} from the device?\n\n{entries[0].name}"
                    "\n\nIt can't be restored: a phone or camera has no Recycle Bin.")
        else:
            title = "Delete Multiple Items"
            text = (f"Are you sure you want to permanently delete these {len(entries)} items from the device?"
                    "\n\nThey can't be restored: a phone or camera has no Recycle Bin.")
        r = self.message(title, text, "warning", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if r != QMessageBox.StandardButton.Yes:
            return
        pane = self.pane

        def done(errors):
            if isinstance(errors, Exception):
                errors = [str(errors)]
            if errors:
                self.message("File Explorer", "Some items could not be deleted:\n\n" + "\n".join(errors[:8]), "error")
            if pane.loc and pane.loc[0] == "dev":
                self._in(pane, self.load_special, pane.loc)
        core.run_async(lambda: DV.remove([(e.path, e.is_dir) for e in entries]), done)

    def dev_properties(self, entries):
        e = entries[0]
        if len(entries) == 1:
            lines = [f"Name:\t{e.name}", f"Type:\t{e.type}", f"Location:\t{e.path.rstrip('/').rsplit('/', 1)[0]}"]
            if not e.is_dir:
                lines.append(f"Size:\t{core.fmt_size(e.size)} ({core.fmt_bytes(e.size)})")
            if e.mtime:
                lines.append(f"Modified:\t{core.fmt_date(e.mtime)}")
        else:
            lines = [f"{core.fmt_num(len(entries))} items",
                     f"Size:\t{core.fmt_size(sum(x.size for x in entries if not x.is_dir))}"]
        self.message(f"{e.name} Properties" if len(entries) == 1 else "Properties", "\n".join(lines), "info")

    def _dev_context(self, m, entries):
        """Right-click menu on a phone / camera: open, copy out, delete (asked first)."""
        loc = self.loc
        if entries:
            if len(entries) == 1:
                a = self.act(m, "Open", self.open_selected)
                f = a.font()
                f.setBold(True)
                a.setFont(f)
            self.act(m, "Copy to...", self.dev_copy_to)
            m.addSeparator()
            self.act(m, "Copy", self.copy, shortcut="Ctrl+C")
            self.act(m, "Delete", self.dev_delete, shortcut="Del")
            m.addSeparator()
            self.act(m, "Properties", lambda: self.dev_properties(entries))
        else:
            if DV.import_args(loc[1]):
                self.act(m, "Import pictures and videos", lambda: self.device_import(loc[1]))
                m.addSeparator()
            self.act(m, "Refresh", self.refresh)

    def _zip_context(self, m, entries):
        """Right-click menu inside an archive (read-only there: nothing to cut, delete or rename)."""
        if entries:
            if len(entries) == 1:
                self.act(m, "Open", self.open_selected)
            self.act(m, "Extract...", self.zip_extract_selected)
            m.addSeparator()
            self.act(m, "Copy", self.copy, shortcut="Ctrl+C")
            m.addSeparator()
            self.act(m, "Properties", lambda: self.zip_properties(entries))
        else:
            self.act(m, "Extract All...", self.zip_extract_all)
            m.addSeparator()
            self.act(m, "Refresh", self.refresh)

    def ask_archive_password(self, path):
        """Ask until the password lists the archive (7z with hidden names) or Cancel.
        Returns what archive.inspect gives, or None."""
        name = os.path.basename(path)
        label = f"{name} is protected with a password.\nPassword:"
        while True:
            text, ok = QInputDialog.getText(self, "Compressed (zipped) Folders", label, QLineEdit.EchoMode.Password)
            if not ok:
                AR.PASSWORDS.pop(path, None)
                return None
            AR.PASSWORDS[path] = text
            try:
                return AR.inspect(path)
            except AR.NeedsPassword:
                label = f"That password does not open {name}.\nPassword:"
            except AR.ArchiveError as ex:
                self.message("Compressed (zipped) Folders", str(ex), "error")
                return None

    def compress(self, fmt):
        paths = self.selected_paths()
        if not paths:
            return
        folder = os.path.dirname(paths[0])
        stem = os.path.basename(paths[0]) if len(paths) == 1 else os.path.basename(folder) or "Archive"
        if len(paths) == 1 and not os.path.isdir(paths[0]):
            stem = os.path.splitext(stem)[0] or stem
        ext = {"zip": ".zip", "7z": ".7z", "tar.gz": ".tar.gz"}[fmt]
        if fmt == "7z" and not X.SEVENZIP:
            # asked for a .7z: never write a .zip in its place (wave B2); say what is missing
            self.message("Compress", "A 7z archive needs the 7-Zip program (7z), which is not "
                         "installed.\n\nUse Send to > Compressed (zipped) folder for a zip archive.", "warning")
            return None
        dest = core.unique_path(folder, stem + ext)
        if fmt == "zip":
            self.run_job("zip", paths, AR.zip_name_for(paths))
        else:
            self.run_archive("compress", paths, dest, fmt)

    def run_archive(self, mode, paths, dest, fmt):
        job = X.ArchiveJob(mode, paths, dest, fmt)
        return self._start_job(job)

    # ---------------------------------------------------- links, duplicate
    def duplicate(self):
        paths = self.selected_paths()
        cur = self.current_dir()
        if paths and cur and all(os.path.dirname(p) == cur for p in paths):
            self.run_job("copy", paths, cur)

    def link_to(self, dest=None):
        paths = self.selected_paths()
        if not paths:
            return
        if dest is None:
            dest = core.pick_folder(self, "Create links in", self.current_dir() or core.HOME)
            if not dest:
                return
        made = []
        for p in paths:
            try:
                link = core.unique_path(dest, os.path.basename(p.rstrip("/")))
                os.symlink(p, link)
                made.append(link)
            except OSError as ex:
                self.message("File Explorer", f"Could not create the link.\n\n{ex}", "error")
                break
        self.record("create", made)
        self._reload_everywhere()

    # --------------------------------------------------- copy to / move to
    def _dest_menu(self, m, mode, title):
        sub = m.addMenu(title)
        paths = self.selected_paths()
        other = self.other_pane() if self.feat("split") else None
        if other is not None and other.loc and other.loc[0] == "dir":
            self.act(sub, f"Other pane: {self.loc_title(other.loc)}", lambda: self.to_other_pane(mode),
                     icon_name="folder", shortcut="Shift+F5" if mode == "copy" else "Shift+F6")
            sub.addSeparator()
        seen = set()
        for d in self.cfg.get("recent_dests", [])[:8] + [p for p in self.cfg["pins"] if p != W.SEPARATOR]:
            if d in seen or not os.path.isdir(d) or d == self.current_dir():
                continue
            seen.add(d)
            self.act(sub, os.path.basename(d.rstrip("/")) or d, lambda d=d: self.send_to(mode, d),
                     icon_name=core.icon_name_for(d, True)).setToolTip(d)
        sub.addSeparator()
        self.act(sub, "Choose location...", lambda: self.transfer_to(mode))
        sub.setEnabled(bool(paths))
        return sub

    def send_to(self, mode, dest):
        paths = self.selected_paths()
        if paths and dest:
            self.remember_dest(dest)
            self.run_job(mode, paths, dest)

    def remember_dest(self, dest):
        rec = [d for d in self.cfg.get("recent_dests", []) if d != dest]
        self.cfg["recent_dests"] = ([dest] + rec)[:10]

    # --------------------------------------------------------- batch rename
    def batch_rename(self):
        entries = self.selected_entries()
        if len(entries) < 2:
            return
        d = P.BatchRenameDialog([e.path for e in entries], self)
        if not d.exec():
            return
        pairs = d.pairs()
        targets = {n for _o, n in pairs}
        sources = {o for o, _n in pairs}
        same_ci = {n for o, n in pairs if core.is_case_only_rename(o, n)}
        clash = [n for n in targets if os.path.lexists(n) and n not in sources and n not in same_ci]
        if clash:
            self.message("Rename", "These names are taken already:\n\n" +
                         "\n".join(os.path.basename(c) for c in clash[:8]), "warning")
            return
        done, errors = core.rename_pairs(pairs)       # never replaces, also when rolling back
        self.record("rename", done)
        if errors:
            self.message("Rename", "Some items could not be renamed:\n\n" + "\n".join(errors[:8]), "error")
        self.reload(select=[n for _o, n in done])

    # ------------------------------------------------------------ copy queue
    def _start_job(self, job):
        from explorer import JobUI
        ui = JobUI(self, job, None, self.pane, queued=self.feat("job_queue"))
        self.jobs.append(ui)
        return ui

    # --------------------------------------------------------------- images
    def mount_image(self, path):
        def done(r):
            mp, err = r if isinstance(r, tuple) else (None, str(r))
            if mp:
                self._refreshing = False
                self.refresh_drives()
                self.navigate(("dir", mp))
            else:
                self.message("Mount", f"{os.path.basename(path)} could not be mounted.\n\n{err}", "error")
        core.run_async(lambda: X.mount_image(path), done)

    def unmount_image(self, path):
        def done(err):
            if err:
                self.message("Unmount", str(err), "error")
            self._refreshing = False
            self.refresh_drives()
        core.run_async(lambda: X.unmount_image(path), done)

    # ------------------------------------------------------- service menus
    def _service_menu(self, m, entries):
        acts = X.service_actions_for(entries)
        if not acts:
            return
        sub = m.addMenu("Actions")
        groups = {}
        is_single_img = (len(entries) == 1 and not entries[0].is_dir
                         and core.ext_of(entries[0].name) in core.IMAGE_EXT)
        for a in acts:
            aname = (a.get("name") or "").strip().lower()
            if is_single_img and aname in ("set as wallpaper", "set as desktop background", "set as background"):
                continue
            target = sub
            if a["submenu"]:
                target = groups.get(a["submenu"])
                if target is None:
                    target = groups[a["submenu"]] = sub.addMenu(a["submenu"].replace("&", "&&"))
            paths = [e.path for e in entries]
            act = self.act(target, a["name"], lambda a=a, paths=paths: X.run_service_action(a, paths))
            from PyQt6.QtGui import QIcon
            if a["icon"]:
                ic = QIcon.fromTheme(a["icon"]) if not a["icon"].startswith("/") else QIcon(a["icon"])
                if not ic.isNull():
                    act.setIcon(ic)

    # ---------------------------------------------------------- properties
    def properties_extra(self, dlg, paths, drive):
        if drive is not None or len(paths) != 1:
            return
        self._properties_blocks(dlg, paths)
        if self.feat("menu_order"):
            cfg = self.cfg

            def save(order):
                base = cfg.get("props_order") or []
                cfg["props_order"] = merge_order(order, base)
                core.save_config(cfg)
            def save_hidden(keys):
                cfg["props_hidden"] = keys
                core.save_config(cfg)
            dlg.arranger = W.PropArranger(dlg, cfg.get("props_order"), save,
                                          cfg.get("props_hidden", []), save_hidden)

    def _properties_blocks(self, dlg, paths):
        path = paths[0]
        try:
            st = os.lstat(path)
        except OSError:
            return
        if self.feat("media_info") and not os.path.isdir(path):
            self._media_section(dlg, path)
        if self.feat("permissions"):
            self._permissions_section(dlg, path, st)
        if self.feat("checksums") and os.path.isfile(path):
            self._checksum_section(dlg, path)
        if self.feat("tags"):
            dlg._sep()
            stars = P.Stars()
            stars.set_value(X.get_rating(path))
            tags = P.TagsEdit()
            tags.set_tags(X.get_tags(path))
            dlg.grid.addWidget(QLabel("Rating:"), dlg.row, 0)
            dlg.grid.addWidget(stars, dlg.row, 1, Qt.AlignmentFlag.AlignLeft)
            dlg.row += 1
            dlg.grid.addWidget(QLabel("Tags:"), dlg.row, 0)
            dlg.grid.addWidget(tags, dlg.row, 1)
            dlg.row += 1

            def save():
                try:
                    X.set_rating(path, stars.value)
                    X.set_tags(path, [t.strip() for t in tags.line.text().split(",")])
                except OSError as ex:
                    self.message("Tags", f"Tags can't be stored here.\n\n{ex.strerror or ex}", "error")
                for _w, p in self._all_panes():
                    p.model.forget_tags([path])
            dlg.on_accept.append(save)

    @staticmethod
    def _media_section(dlg, path):
        """Media details are read in the background; their block is kept here, hidden
        until they arrive, so nothing is left behind for files without any."""
        sec = dlg.new_section(key="media", hidden=True)

        def got(rows):
            if not isinstance(rows, list) or dlg._stop or not rows:
                return
            for i, (k, v) in enumerate(rows):
                lab = QLabel(k + ":")
                val = QLabel(v)
                val.setWordWrap(True)
                val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                sec.grid.addWidget(lab, i, 0, Qt.AlignmentFlag.AlignTop)
                sec.grid.addWidget(val, i, 1)
            sec.show()
            dlg.align()
        core.run_async(lambda: X.media_info(path), got)
        dlg.new_section()

    def _permissions_section(self, dlg, path, st):
        import stat as S
        from PyQt6.QtWidgets import QCheckBox, QGridLayout
        dlg._sep()
        mode = S.S_IMODE(st.st_mode)
        box = QWidget()
        g = QGridLayout(box)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(14)
        for c, t in enumerate(("Read", "Write", "Run" if not os.path.isdir(path) else "Open")):
            g.addWidget(QLabel(t), 0, c + 1)
        bits = {}
        for r, (who, rb) in enumerate((("Owner", 6), ("Group", 3), ("Others", 0))):
            g.addWidget(QLabel(who), r + 1, 0)
            for c, b in enumerate((4, 2, 1)):
                cb = QCheckBox()
                cb.setChecked(bool(mode & (b << rb)))
                cb.setEnabled(st.st_uid == os.getuid())
                g.addWidget(cb, r + 1, c + 1)
                bits[cb] = b << rb
        dlg.grid.addWidget(QLabel("Permissions:"), dlg.row, 0, Qt.AlignmentFlag.AlignTop)
        dlg.grid.addWidget(box, dlg.row, 1)
        dlg.row += 1

        def save():
            new = (mode & ~0o777) | sum(v for cb, v in bits.items() if cb.isChecked())
            if new != mode:
                try:
                    os.chmod(path, new)
                except OSError as ex:
                    self.message("Permissions", f"The permissions could not be changed.\n\n{ex.strerror or ex}",
                                 "error")
        dlg.on_accept.append(save)

    def _checksum_section(self, dlg, path):
        from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton
        dlg._sep()
        for algo, label in (("md5", "MD5"), ("sha1", "SHA-1"), ("sha256", "SHA-256")):
            row = QWidget()
            hl = QHBoxLayout(row)
            hl.setContentsMargins(0, 0, 0, 0)
            out = QLineEdit()
            out.setReadOnly(True)
            look.styled(out, "QLineEdit{background:%(field)s;color:%(text)s;border:1px solid %(border)s;padding:1px 4px;"
                             "font-family:monospace;}")
            btn = QPushButton("Calculate")

            def calc(_=False, algo=algo, out=out, btn=btn):
                btn.setEnabled(False)
                out.setText("Calculating...")
                stop = dlg._stop
                core.run_async(lambda: X.checksum(path, algo, stop),
                               lambda h: (not dlg._stop) and out.setText(h if isinstance(h, str) else str(h)))
            btn.clicked.connect(calc)
            hl.addWidget(out, 1)
            hl.addWidget(btn)
            dlg.grid.addWidget(QLabel(label + ":"), dlg.row, 0)
            dlg.grid.addWidget(row, dlg.row, 1)
            dlg.row += 1
        dlg.setMinimumWidth(520)

    # ----------------------------------------------------------- searching
    def search_thread_for(self, roots, loc):
        """A search that also looks inside files, when that is switched on."""
        p = self.pane
        contents = self.feat("content_search") and getattr(p, "search_contents", False)
        t = ContentSearchThread(roots, loc[2], self.cfg["show_hidden"], contents)
        return t

    def apply_search_filters(self):
        p = self.pane
        flt = dict(getattr(p, "search_filters", {}) or {})
        self.model.result_filter = (lambda e, flt=flt: P.passes(e, flt)) if any(flt.values()) else None
        sel = self.selected_paths()
        self.model.refilter()
        self.select_paths(sel)
        self._selection_changed()

    def set_search_filter(self, key, value):
        p = self.pane
        p.search_filters = dict(getattr(p, "search_filters", {}) or {})
        p.search_filters[key] = value
        self.apply_search_filters()

    def toggle_content_search(self):
        p = self.pane
        p.search_contents = not getattr(p, "search_contents", False)
        if self.loc[0] == "search":
            self.navigate(self.loc, record=False)

    def save_search(self):
        loc = self.loc
        if loc[0] != "search":
            return
        name, ok = QInputDialog.getText(self, "Save search", "Name:", text=loc[2])
        if not ok or not name.strip():
            return
        p = self.pane
        sv = {"name": name.strip(), "base": loc[1], "query": loc[2],
              "filters": dict(getattr(p, "search_filters", {}) or {}),
              "contents": bool(getattr(p, "search_contents", False))}
        lst = [s for s in self.cfg.get("saved_searches", []) if s.get("name") != sv["name"]]
        self.cfg["saved_searches"] = lst + [sv]
        core.save_config(self.cfg)
        from explorer import windows
        for w in windows:
            w.nav_rebuild()

    def open_saved_search(self, i):
        lst = self.cfg.get("saved_searches", [])
        if not 0 <= i < len(lst):
            return
        sv = lst[i]
        p = self.pane
        p.search_filters = dict(sv.get("filters") or {})
        p.search_contents = bool(sv.get("contents"))
        base = sv.get("base")
        if base and not os.path.isdir(base):
            base = None
        self.navigate(("search", base, sv.get("query", "")))

    def delete_saved_search(self, i):
        lst = self.cfg.get("saved_searches", [])
        if 0 <= i < len(lst):
            del lst[i]
            core.save_config(self.cfg)
            from explorer import windows
            for w in windows:
                w.nav_rebuild()

    # ------------------------------------------------------------- network
    def open_network_entry(self, e):
        t = X.parse_net_url(e.path)
        if t is None:
            return
        if len(t["parts"]) == 0:
            self.navigate(("net", t["host"]))
            return
        self.open_share(t["host"], t["parts"][0], t["parts"][1:])

    def open_share(self, host, share, rest=(), creds=None, message=""):
        """\\\\host\\share: an fstab share where it is mounted, anything else through gvfs (user
        space, no root): its gvfs-fuse folder, or read-only through gio without gvfs-fuse."""
        import netmap as NM
        mp = X.share_mount_point(host, share)
        if mp:
            target = os.path.join(mp, *rest)
            return self.navigate(("dir", target if os.path.isdir(target) else mp))
        t = {"kind": "smb", "server": host, "share": share, "rest": list(rest)}

        def done(r):
            if isinstance(r, NM.NeedsCredentials):
                c = P.CredentialsDialog(NM.display(t), str(r) if creds else "", self)
                if c.exec():
                    self.open_share(host, share, rest, c.values())
                return
            if isinstance(r, Exception):
                self.message("Network Error", f"\\\\{host}\\{share} can't be accessed.\n\n{r}", "error")
                return
            self._open_place(r)
        core.run_async(lambda: NM.mount(t, creds), done)

    def _open_place(self, place, new_window=False):
        """A folder, or an smb:// uri (no gvfs-fuse: read-only through gio)."""
        if DV.is_uri(place):
            root = DV._uri_root(place)
            loc = ("dev", root, DV.inner_of(root, place))
        else:
            loc = ("dir", place)
        if new_window:
            from explorer import open_window
            open_window(self.cfg, loc)
        else:
            self.navigate(loc)

    # ------------------------------------------------- Map network drive (netmap.py)
    def map_network_drive(self):
        import netmap as NM
        free = [c for c in reversed(core.letter_table(self.cfg)["free"]) if c not in "AB"]
        d = P.MapDriveDialog(free, self.cfg.get("map_history") or [], self)
        if not d.exec():
            return
        v = d.values()
        self.connect_mapped(v["target"], v["letter"], v["reconnect"], ask=v["other"], new=True,
                            automount=v.get("automount", False))

    def connect_mapped(self, target, letter=None, reconnect=True, ask=False, creds=None, message="",
                       new=False, new_window=False, automount=False):
        """Connect a mapping (new = remember it with its letter once it works) and open it."""
        import netmap as NM
        t = NM.target_of(target)
        if t is None:
            return self.message("Map Network Drive", f"'{target}' can't be found.", "error")
        if ask and creds is None and t["kind"] == "smb":
            c = P.CredentialsDialog(NM.display(t), message, self)
            if not c.exec():
                return
            creds = c.values()

        def work():
            mp = NM.mount(t, creds)
            auto_err = None
            if automount and t["kind"] == "smb":
                try:
                    auto_res = NM.install_cifs_automount(t, creds)
                    if isinstance(auto_res, tuple) and not auto_res[0]:
                        auto_err = auto_res[1]
                except NM.MapError as ex:
                    auto_err = str(ex)
            return mp, auto_err

        def done(res):
            if isinstance(res, NM.NeedsCredentials):
                return self.connect_mapped(target, letter, reconnect, True, None,
                                           str(res) if creds else "", new, new_window, automount=automount)
            if isinstance(res, Exception):
                return self.message("Map Network Drive", f"{NM.display(t)} could not be connected.\n\n{res}", "error")
            r, auto_err = res if isinstance(res, tuple) else (res, None)
            if auto_err:
                self.message("Kernel CIFS Automount",
                             f"Share connected via user mount, but kernel automount failed:\n\n{auto_err}", "warning")
            from PyQt6.QtWidgets import QApplication
            keeper = getattr(QApplication.instance(), "_mount_keeper", None)
            if keeper is not None:
                keeper.clear_auth_skip(NM.key_of(t))
            if new:
                NM.add(self.cfg, letter, target, reconnect)
                hist = [h for h in self.cfg.get("map_history") or [] if h != NM.display(t)]
                self.cfg["map_history"] = [NM.display(t)] + hist[:9]
                core.save_config(self.cfg)
            from explorer import _drives_changed
            _drives_changed()
            self._open_place(r, new_window)
        core.run_async(work, done)

    def change_drive_letter(self, d):
        """Right-click or Properties 'Change drive letter...' with 1-click swap support."""
        local, network = core.list_drives(self.cfg, unlettered=True)
        dlg = P.ChangeLetterDialog(d, local + network, self)
        if not dlg.exec():
            return
        sel = dlg.selection()
        entry, err = core.set_drive_letter(self.cfg, d["key"], sel["letter"], swap=sel["swap"])
        if err:
            self.message("Change Drive Letter", err, "warning")
            return
        core.save_config(self.cfg)
        from explorer import _drives_changed
        _drives_changed()
        return entry

    def show_recycle_bin_properties(self):
        return P.show_recycle_bin_properties(
            self.cfg,
            on_apply=lambda _c: self._reload_everywhere(),
            on_empty=self.trash_empty,
            parent=self,
        )

    def set_desktop_wallpaper(self, path):
        try:
            from nfua_common import apps
            argv = apps.run_args("nfua-desktop", "--set-wallpaper", path)
        except Exception:
            argv = None
        if not argv or not core._spawn(argv, cwd=core.HOME):
            self.message("Set as desktop background", "Could not run the Desktop wallpaper changer.", "warning")

    def convert_resize_image(self, path):
        dlg = P.ImageConvertDialog(path, self)
        if dlg.exec() and dlg.output_path:
            if self.loc and self.loc[0] == "dir":
                self.reload(select=[dlg.output_path])

    def convert_for_resolve(self, paths):
        import resolve_convert as RC
        parent = self.desk.window() if getattr(self, "desk", None) is not None else self
        dlg = RC.ResolveConvertDialog(paths, parent=parent)
        if dlg.exec() and dlg.outputs:
            if self.loc and self.loc[0] == "dir":
                self.reload(select=dlg.outputs)

    def disconnect_network_drive(self):
        import netmap as NM
        letters = self.cfg.get("letters", {})
        items = [(NM.key_of(t), f"{letters.get(NM.key_of(t), '?')}:   {m['target']}") for m, t in NM.mappings(self.cfg)]
        if not items:
            return
        d = P.DisconnectDialog(items, self)
        if d.exec() and d.keys():
            self.disconnect_mapped(d.keys())

    def disconnect_mapped(self, keys):
        """Forget mappings (letters freed) and disconnect their shares."""
        import netmap as NM
        gone = [t for m, t in NM.mappings(self.cfg) if NM.key_of(t) in keys]
        cifs_gone = [t for t in gone if t["kind"] == "smb"]
        for t in gone:
            NM.remove(self.cfg, NM.key_of(t))
        core.save_config(self.cfg)
        # a share another mapping still uses (a second folder of it) stays connected
        kept = {NM.uri_of(t).lower() for _m, t in NM.mappings(self.cfg) if t["kind"] == "smb"}
        gone = [t for t in gone if t["kind"] != "smb" or NM.uri_of(t).lower() not in kept]
        mounts = [p for p in (NM.fuse_path(t) for t in gone if t["kind"] == "smb") if p]

        def work():
            errs = []
            for t in cifs_gone:
                if NM.has_cifs_automount(t):
                    try:
                        err = NM.remove_cifs_automount(t)
                        if err:
                            errs.append(err)
                    except NM.MapError as ex:
                        errs.append(str(ex))
            for t in gone:
                errs.append(NM.unmount(t))
            return errs

        def done(errors):
            errors = [e for e in (errors if isinstance(errors, list) else [str(errors)]) if e]
            if errors:
                self.message("Disconnect Network Drives", "\n".join(errors[:8]), "warning")
            from explorer import _drives_changed, all_panes
            for w, p in all_panes():           # windows on a disconnected share go to This PC
                if p.loc and p.loc[0] == "dir" and any(p.loc[1] == m or p.loc[1].startswith(m + "/") for m in mounts):
                    w._in(p, w.navigate, ("pc",))
            _drives_changed()
        core.run_async(work, done)


    def go_network_address(self, text):
        """smb:// and \\\\server\\share (guest cifs mount), sftp:// and ssh:// (sshfs, key login only;
        no password is asked for or kept).  From the address bar, run.py and the socket's OPEN."""
        t = X.parse_net_url(text)
        if t is None:
            return False
        if t["scheme"] == "ftp":
            self.message("Network Error", f"{text} could not be opened.\n\nFTP addresses are not supported: "
                         "no FTP file system (curlftpfs) is installed.", "error")
            return True
        if t["scheme"] == "smb":
            if t["host"] not in self.cfg.setdefault("net_hosts", []) and \
                    t["host"] not in X.known_hosts(self.cfg):
                self.cfg["net_hosts"].append(t["host"])
            if not t["parts"]:
                self.navigate(("net", t["host"]))
            else:
                self.open_share(t["host"], t["parts"][0], t["parts"][1:])
            return True
        remote = "/" + "/".join(t["parts"])

        def done(r):
            mp, err = r if isinstance(r, tuple) else (None, str(r))
            if mp:
                self.navigate(("dir", mp))
            else:
                self.message("Network Error", f"{text} could not be opened.\n\n{err}", "error")
        core.run_async(lambda: X.mount_sftp(t["user"], t["host"], t["port"], remote), done)
        return True

    # --------------------------------------------------- menu arrangement
    def arrange_menu(self, m, kind):
        """The saved order and hidden entries of this kind of menu, plus "Edit this menu" and
        "Arrange this menu..." (movable and hideable like any entry; Shift+right-click always
        shows them, so the way back is never lost)."""
        from PyQt6.QtGui import QAction
        show_tools = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
        layout = []
        m.addSeparator()
        edit = self.act(m, TOOL_EDIT)
        edit.setProperty("menu_key", TOOL_EDIT)
        edit.setToolTip("Click entries to hide or show them; the menu stays open")
        last = self.act(m, TOOL_ARRANGE, lambda: self.customize_menu(kind, layout))
        last.setProperty("menu_key", TOOL_ARRANGE)
        last.setToolTip("You can also drag the blocks of this menu to another place (Shift: one entry)")
        layout[:] = _arrange(self.cfg, m, kind, show_tools)
        anchor = QAction(m)                 # never shown: keeps the menu from ever being empty while moving
        anchor.setSeparator(True)
        anchor.setVisible(False)
        m.addAction(anchor)
        MenuDragger(m, self.cfg, kind, {anchor}, edit, show_tools)

    def customize_menu(self, kind, layout):
        cfg = self.cfg
        saved = fix_order(cfg.get("menu_order", {}).get(kind))
        start = list(saved) if saved else list(layout)
        # entries the saved order does not list come where the menu puts them (after the entry
        # before them), not at the end
        start = merge_order(start, layout)
        start = merge_order(start, cfg.get("menu_seen", {}).get(kind, []))
        hidden = [k for k in start if k != MENU_SEP and is_hidden(cfg, kind, k)]
        d = P.MenuOrderDialog(MENU_TITLES[kind], start, list(layout), self, hidden=hidden)
        if d.exec():
            if hasattr(d, "target_changes"):
                for tk, ch in d.target_changes().items():
                    if ch["order"]:
                        cfg.setdefault("menu_order", {})[tk] = ch["order"]
                    else:
                        cfg.setdefault("menu_order", {}).pop(tk, None)
                    now = set(ch["hidden"])
                    keys = [k for k in (ch["order"] or d._targets.get(tk, {}).get("order") or start) if k != MENU_SEP]
                    for k in keys:
                        set_hidden(cfg, tk, k, k in now)
            else:
                order = d.order()
                if order:
                    cfg.setdefault("menu_order", {})[kind] = order
                else:
                    cfg.setdefault("menu_order", {}).pop(kind, None)
                now = set(d.hidden())
                for k in [k for k in start if k != MENU_SEP]:
                    set_hidden(cfg, kind, k, k in now)
            core.save_config(cfg)

    # ------------------------------------------------------- sidebar editing
    def rename_pin(self, path):
        names = self.cfg.setdefault("pin_names", {})
        cur = names.get(path) or os.path.basename(path.rstrip("/")) or path
        name, ok = QInputDialog.getText(self, "Rename", "Name in the navigation pane:", text=cur)
        if ok:
            name = name.strip()
            if name and name != (os.path.basename(path.rstrip("/")) or path):
                names[path] = name
            else:
                names.pop(path, None)
            self._pins_changed()

    def add_separator(self, after_path=None):
        pins = self.cfg["pins"]
        i = pins.index(after_path) + 1 if after_path in pins else len(pins)
        pins.insert(i, W.SEPARATOR)
        self._pins_changed()

    def remove_separator(self, index):
        pins = self.cfg["pins"]
        if 0 <= index < len(pins) and pins[index] == W.SEPARATOR:
            del pins[index]
            self._pins_changed()

    def hide_drive(self, d, hide=True):
        lst = self.cfg.setdefault("hidden_drives", [])
        key = d.get("key")
        if hide and key not in lst:
            lst.append(key)
        elif not hide and key in lst:
            lst.remove(key)
        self._drives_changed()

    def rename_drive(self, d):
        names = self.cfg.setdefault("drive_names", {})
        real = d.get("fs_label") or d["label"]
        name, ok = QInputDialog.getText(self, "Rename", "Name of this drive:", text=d["label"])
        if not ok:
            return
        name = name.strip()
        if name and name != real:
            names[d["key"]] = name
        else:
            names.pop(d["key"], None)          # empty or the original: back to the drive's own label
        core.save_config(self.cfg)
        from explorer import windows
        for w in windows:
            w._refreshing = False
            w.refresh_drives()

    def toggle_show_hidden_drives(self):
        self.cfg["show_hidden_drives"] = not self.cfg.get("show_hidden_drives", False)
        self._drives_changed()

    def _drives_changed(self):
        core.save_config(self.cfg)
        from explorer import windows
        for w in windows:
            for p in w.panes():
                p.pc.canvas.set_drives(w.local, w.network)
            w.nav_rebuild()


MENU_SEP = "---"
MENU_TITLES = {"items": "Right-click menu of files and folders", "background": "Right-click menu of empty space",
               "drive": "Right-click menu of drives (This PC and the navigation pane)",
               "device": "Right-click menu of phones and cameras (This PC and the navigation pane)"}
TOOL_EDIT, TOOL_ARRANGE = "Edit this menu", "Arrange this menu..."
TOOL_KEYS = (TOOL_EDIT, TOOL_ARRANGE)


def is_hidden(cfg, kind, key):
    """Hidden in this kind of menu: by "Edit this menu" / the Arrange dialog, or (the two menu
    tools only) by the setting "menu_tools": false."""
    if key in cfg.get("menu_hidden", {}).get(kind, []):
        return True
    return key in TOOL_KEYS and not cfg.get("menu_tools", True)


def set_hidden(cfg, kind, key, hide):
    """Hide / show one entry of one kind of menu (not saved here).  Showing a menu tool while
    the setting "menu_tools" hides them everywhere turns the setting back on and hides the
    tools in each menu one by one instead, so only this menu changes."""
    lists = cfg.setdefault("menu_hidden", {})
    if not hide and key in TOOL_KEYS and not cfg.get("menu_tools", True):
        cfg["menu_tools"] = True
        for k2 in MENU_TITLES:
            l2 = lists.setdefault(k2, [])
            l2.extend(t for t in TOOL_KEYS if t not in l2)
    lst = lists.setdefault(kind, [])
    if hide and key not in lst:
        lst.append(key)
    elif not hide and key in lst:
        lst.remove(key)


def menu_key(action):
    """A stable name for a menu entry whose text may change ('Undo Rename', 'Extract to "x\\"')."""
    fixed = action.property("menu_key")
    if fixed:
        return fixed
    # "&&" is a "&" shown as it is (act() doubles every "&"), a single "&" a mnemonic mark
    t = action.text().replace("&&", "\0").replace("&", "").replace("\0", "&").strip()
    if t.startswith(("Undo", "Redo")):
        return t.split()[0]
    if '"' in t:
        t = t.split('"')[0].strip()
    if t == "Rename...":
        return "Rename"
    return t


PROPS_KEY = "Properties"


def fix_order(order):
    """A saved menu order as it is used (wave B2 M-45, 2026-11-27): Properties is the last entry
    of every menu, so whatever a saved order lists after Properties was put there by older code
    (entries the menu did not show when it was arranged were appended at the end, which put
    "Open with" and "Edit with Notepad" below Properties).  Those entries lose their saved place
    and come where the menu itself puts them."""
    if not order or PROPS_KEY not in order:
        return list(order or [])
    return list(order[:order.index(PROPS_KEY) + 1])


def natural_layout(m):
    """The menu as built, tidied in standard order (M-45): Properties is the last entry (it joins
    the last block, or stays alone in its own block when it had one) and the two menu tools form
    their own block right above the block that ends with Properties (at the end without one)."""
    acts = list(m.actions())
    props = next((a for a in acts if not a.isSeparator() and a.menu() is None and menu_key(a) == PROPS_KEY), None)
    tools = [a for a in acts if not a.isSeparator() and menu_key(a) in TOOL_KEYS]
    if props is None and not tools:
        return
    rest = [a for a in acts if a is not props and a not in tools]
    seq = [None if a.isSeparator() else a for a in rest]
    if props is not None:
        i = acts.index(props)
        before = [x for x in acts[:i] if x not in tools]
        after = [x for x in acts[i + 1:] if x not in tools]
        alone = (not before or before[-1].isSeparator()) and (not after or after[0].isSeparator())
    while seq and seq[-1] is None:
        seq.pop()
    if props is not None:
        seq += ([None] if alone and seq else []) + [props]
    if tools:
        if props is None:
            seq += [None] + tools
        else:
            k = max((j for j, x in enumerate(seq) if x is None), default=-1)
            seq = (seq[:k] + [None] + tools + seq[k:]) if k >= 0 else tools + [None] + seq
    for a in acts:
        m.removeAction(a)
    for x in seq:
        if x is None:
            if m.actions() and not m.actions()[-1].isSeparator():
                m.addSeparator()
        else:
            m.addAction(x)


def _props_last(m):
    """Properties stays the last entry after the saved order was applied."""
    acts = m.actions()
    props = next((a for a in acts if not a.isSeparator() and a.menu() is None and menu_key(a) == PROPS_KEY), None)
    real = [a for a in acts if not a.isSeparator()]
    if props is not None and real and real[-1] is not props:
        m.removeAction(props)
        while m.actions() and m.actions()[-1].isSeparator():
            m.removeAction(m.actions()[-1])
        m.addAction(props)


def _arrange(cfg, m, kind, show_tools=False):
    """Put the entries of menu m in the saved order of this kind of menu."""
    natural_layout(m)
    acts = list(m.actions())
    layout = [MENU_SEP if a.isSeparator() else menu_key(a) for a in acts]
    # remember every entry this menu has had, in the order they come
    seen = cfg.setdefault("menu_seen", {}).setdefault(kind, [])
    prev = None
    for k in layout:
        if k == MENU_SEP:
            continue
        if k not in seen:
            seen.insert(seen.index(prev) + 1 if prev in seen else len(seen), k)
        prev = k
    _hide(cfg, m, kind, show_tools)
    order = fix_order(cfg.get("menu_order", {}).get(kind))
    if not order:
        return layout
    rank = {k: i for i, k in enumerate(order) if k != MENU_SEP}
    # entries not in the saved order keep their place after the entry before them (and the line
    # the menu puts before them)
    placed, last = [], -1.0
    for i, (k, a) in enumerate(zip(layout, acts)):
        if k == MENU_SEP:
            continue
        r = rank.get(k)
        line = False
        if r is None:
            r = last + 0.001 * (i + 1)
            line = i > 0 and layout[i - 1] == MENU_SEP
        else:
            last = r
        placed.append((r, i, k, a, line))
    placed.sort(key=lambda t: (t[0], t[1]))
    out = []
    seps = {i for i, k in enumerate(order) if k == MENU_SEP}
    prev_rank = None
    for r, _i, k, a, line in placed:
        if prev_rank is not None and (line or any(prev_rank < s < r for s in seps)):
            out.append(None)
        out.append(a)
        prev_rank = r
    for a in acts:
        m.removeAction(a)
    for a in out:
        if a is None:
            if m.actions() and not m.actions()[-1].isSeparator():
                m.addSeparator()
        else:
            m.addAction(a)
    _props_last(m)
    return layout


def _hide(cfg, m, kind, show_tools=False):
    """Entries the user hid with "Edit this menu" are not shown (kept, only invisible).
    show_tools (Shift+right-click): the two menu tools show even when hidden."""
    for a in m.actions():
        if a.isSeparator():
            continue
        k = menu_key(a)
        if is_hidden(cfg, kind, k) and not (show_tools and k in TOOL_KEYS):
            a.setVisible(False)
    m.setSeparatorsCollapsible(True)    # no double or dangling lines where entries went


def merge_order(visible, base):
    """The order shown in a menu now, plus the entries it does not show now (taken from
    the previous order) placed after the entry they followed before."""
    out = list(visible)
    have = {k for k in out if k != MENU_SEP}
    prev = None
    for k in base:
        if k == MENU_SEP:
            continue
        if k not in have:
            pos = out.index(prev) + 1 if prev in out else len(out)
            out.insert(pos, k)
            have.add(k)
        prev = k
    return out


from PyQt6.QtCore import QObject  # noqa: E402


class MenuDragger(QObject):
    """Lets the blocks of an open menu (the groups between divider lines) be dragged to
    another place; hold Shift to move a single entry instead.  The new order is saved
    for that kind of menu.  Every entry moves, "Edit this menu" and "Arrange this menu..."
    too; `fixed` holds only the invisible anchor at the end (and, while editing, the
    "Hide "Edit this menu"" row)."""

    def __init__(self, menu, cfg, kind, fixed, edit_action=None, show_tools=False):
        super().__init__(menu)
        self.menu, self.cfg, self.kind, self.fixed = menu, cfg, kind, set(fixed)
        self.anchor = next(iter(fixed)) if len(fixed) == 1 else None
        self.edit_action, self.editing, self.show_tools = edit_action, False, show_tools
        self.hide_row = None
        self._fonts = {}
        self.press = None          # (action, pos)
        self.drag = None           # the actions being moved
        self.single = False
        self.target = None
        self.line = QWidget(menu)
        look.styled(self.line, "background:%(accent)s;")
        self.line.hide()
        self.shade = QWidget(menu)
        look.styled(self.shade, "background:%(drop_shade_menu)s;")
        self.shade.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.shade.hide()
        menu.installEventFilter(self)
        menu.setToolTipsVisible(True)

    def _end(self):
        """Where entries go when moved to the end: before the anchor (or the first fixed one)."""
        if self.anchor is not None and self.anchor in self.menu.actions():
            return self.anchor
        return next((x for x in self.menu.actions() if x in self.fixed and x is not self.hide_row), None)

    def _blocks(self):
        blocks, cur = [], []
        for a in self.menu.actions():
            if a in self.fixed or not a.isVisible():
                continue
            if a.isSeparator():
                if cur:
                    blocks.append(cur)
                cur = []
            else:
                cur.append(a)
        if cur:
            blocks.append(cur)
        return blocks

    def _units(self):
        """What can be moved now: blocks, or single entries with Shift."""
        if not self.single:
            return self._blocks()
        return [[a] for a in self.menu.actions() if a not in self.fixed and a.isVisible() and not a.isSeparator()]

    def _span(self, unit):
        top = self.menu.actionGeometry(unit[0]).top()
        bottom = self.menu.actionGeometry(unit[-1]).bottom()
        return top, bottom

    # ---- "Edit this menu": click entries to hide / show them, the menu stays open
    def _visible_when_done(self, a):
        k = menu_key(a)
        return not is_hidden(self.cfg, self.kind, k) or (self.show_tools and k in TOOL_KEYS)

    def _mark(self, a, hidden):
        f = self._fonts.setdefault(a, a.font())
        g = QFont(f)
        g.setStrikeOut(hidden)
        g.setItalic(hidden)
        a.setFont(g)
        if not hidden:
            a.setFont(f)

    def _place_hide_row(self):
        """The checkable row "Hide "Edit this menu"" sits right under "Done editing"."""
        if self.hide_row is None or self.edit_action is None:
            return
        acts = self.menu.actions()
        self.menu.removeAction(self.hide_row)
        acts = self.menu.actions()
        i = acts.index(self.edit_action) if self.edit_action in acts else len(acts) - 1
        after = acts[i + 1] if i + 1 < len(acts) else None
        self.menu.insertAction(after, self.hide_row) if after is not None else self.menu.addAction(self.hide_row)

    def set_editing(self, on):
        from PyQt6.QtGui import QAction
        self.editing = on
        for a in self.menu.actions():
            if a in self.fixed or a.isSeparator():
                continue
            h = is_hidden(self.cfg, self.kind, menu_key(a))
            a.setVisible(on or self._visible_when_done(a))
            self._mark(a, on and h)
        if self.edit_action is not None:
            self.edit_action.setText("Done editing" if on else TOOL_EDIT)
            self.edit_action.setVisible(on or self._visible_when_done(self.edit_action))
            self._mark(self.edit_action, False)
            if on and self.hide_row is None:
                r = QAction('Hide "Edit this menu" (Shift+right-click shows it)', self.menu)
                r.setCheckable(True)
                r.setChecked(is_hidden(self.cfg, self.kind, TOOL_EDIT))
                r.setToolTip("Takes effect when you click Done editing")
                self.hide_row = r
                self.fixed.add(r)
                self.menu.addAction(r)
                self._place_hide_row()
            elif not on and self.hide_row is not None:
                self.menu.removeAction(self.hide_row)
                self.fixed.discard(self.hide_row)
                self.hide_row = None
        self.menu.setSeparatorsCollapsible(not on)
        self.menu.adjustSize()
        self.menu.update()

    def toggle_hidden(self, a):
        key = menu_key(a)
        hide = not is_hidden(self.cfg, self.kind, key)
        set_hidden(self.cfg, self.kind, key, hide)
        if a is self.hide_row:
            a.setChecked(hide)
        else:
            self._mark(a, hide)
        core.save_config(self.cfg)
        self.menu.update()

    def toggle_edit_hidden(self):
        hide = not is_hidden(self.cfg, self.kind, TOOL_EDIT)
        set_hidden(self.cfg, self.kind, TOOL_EDIT, hide)
        self.hide_row.setChecked(hide)
        core.save_config(self.cfg)
        self.menu.update()

    def _toggleable(self, a):
        return a is not None and a not in self.fixed and not a.isSeparator()

    def eventFilter(self, obj, e):
        t = e.type()
        if self.edit_action is not None:
            if t == QEvent.Type.MouseButtonRelease and self.drag is None:
                a = self.menu.actionAt(e.position().toPoint())
                if a is self.edit_action:
                    self.set_editing(not self.editing)
                    return True
                if self.editing and a is not None and a is self.hide_row:
                    self.toggle_edit_hidden()
                    return True
                if self.editing and self._toggleable(a):
                    self.toggle_hidden(a)
                    self.press = None
                    return True
            if t == QEvent.Type.KeyPress and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                a = self.menu.activeAction()
                if a is self.edit_action:
                    self.set_editing(not self.editing)
                    return True
                if self.editing and a is not None and a is self.hide_row:
                    self.toggle_edit_hidden()
                    return True
                if self.editing and self._toggleable(a):
                    self.toggle_hidden(a)
                    return True
            if self.editing and t == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.RightButton:
                return True
        if t == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.LeftButton:
            a = self.menu.actionAt(e.position().toPoint())
            self.press = (a, e.position().toPoint()) if self._toggleable(a) else None
            self.drag = None
            return False
        if t == QEvent.Type.MouseMove and self.press is not None and e.buttons() & Qt.MouseButton.LeftButton:
            pos = e.position().toPoint()
            if self.drag is None and (pos - self.press[1]).manhattanLength() >= QApplication.startDragDistance():
                self.single = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                units = self._units()
                self.drag = next((u for u in units if self.press[0] in u), None)
            if self.drag is not None:
                units = self._units()
                i = len(units)
                for k, u in enumerate(units):
                    top, bottom = self._span(u)
                    if pos.y() < (top + bottom) / 2:
                        i = k
                        break
                self.target = i
                if i < len(units):
                    y = self._span(units[i])[0] - (4 if not self.single else 0)
                else:
                    y = self._span(units[-1])[1] + (4 if not self.single else 1)
                self.line.setGeometry(4, max(int(y) - 1, 0), self.menu.width() - 8, 2)
                self.line.show()
                self.line.raise_()
                top, bottom = self._span(self.drag)
                self.shade.setGeometry(2, top, self.menu.width() - 4, bottom - top + 1)
                self.shade.show()
                return True
            return False
        if t == QEvent.Type.MouseButtonRelease and self.drag is not None:
            self._drop()
            return True
        return False

    def move(self, moving, i, single):
        """Move a unit (list of actions) to position i among the units (tests call this too)."""
        self.single = single
        self.drag, self.target = moving, i
        self._drop()

    def _tidy_lines(self):
        """No line at the top, two lines in a row or a line at the end."""
        prev_sep, last_sep = True, None
        for x in list(self.menu.actions()):
            if x in self.fixed:
                continue
            if x.isSeparator():
                if prev_sep:
                    self.menu.removeAction(x)
                    continue
                prev_sep, last_sep = True, x
            elif x.isVisible() or self.editing:
                prev_sep, last_sep = False, None
        if last_sep is not None:
            self.menu.removeAction(last_sep)

    def _drop(self):
        moving, self.drag, self.press = self.drag, None, None
        self.line.hide()
        self.shade.hide()
        units = self._units()
        if moving not in units:
            return
        i = self.target if self.target is not None else len(units)
        src = units.index(moving)
        if i in (src, src + 1):
            return
        row = self.hide_row
        if row is not None:
            self.menu.removeAction(row)
        end = self._end()
        if self.single:
            before = units[i][0] if i < len(units) else None
            a = moving[0]
            self.menu.removeAction(a)
            if before is not None:
                self.menu.insertAction(before, a)
            else:
                self.menu.insertAction(end, a) if end is not None else self.menu.addAction(a)
        else:
            new = units[:]
            blk = new.pop(src)
            new.insert(i - 1 if i > src else i, blk)
            # the anchor stays, so the menu is never empty (an empty menu closes)
            invisible = []                    # hidden entries keep following the entry before them
            follow = {}
            prev = None
            for a in self.menu.actions():
                if a in self.fixed or a is row:
                    continue
                if not a.isSeparator() and not a.isVisible():
                    follow.setdefault(prev, []).append(a)
                    invisible.append(a)
                elif not a.isSeparator():
                    prev = a
            for a in list(self.menu.actions()):
                if a not in self.fixed:
                    self.menu.removeAction(a)
            from PyQt6.QtGui import QAction
            for a in follow.get(None, []):
                self.menu.insertAction(end, a)
            for k, b in enumerate(new):
                if k:
                    sep = QAction(self.menu)
                    sep.setSeparator(True)
                    self.menu.insertAction(end, sep)
                for a in b:
                    self.menu.insertAction(end, a)
                    for h in follow.get(a, []):
                        self.menu.insertAction(end, h)
        self._tidy_lines()
        if row is not None:
            self.menu.addAction(row)
            self._place_hide_row()
        self.menu.adjustSize()
        visible = [MENU_SEP if x.isSeparator() else menu_key(x) for x in self.menu.actions() if x not in self.fixed]
        while visible and visible[-1] == MENU_SEP:
            visible.pop()
        base = fix_order(self.cfg.get("menu_order", {}).get(self.kind)) or self.cfg.get("menu_seen", {}).get(self.kind, [])
        self.cfg.setdefault("menu_order", {})[self.kind] = merge_order(visible, base)
        core.save_config(self.cfg)


class ContentSearchThread(core.SearchThread):
    """Name search that also finds files whose text contains the words."""

    def __init__(self, roots, query, show_hidden, contents, parent=None):
        super().__init__(roots, query, show_hidden, parent)
        self.contents = contents

    def run(self):
        if not self.contents:
            return super().run()
        import fnmatch
        q = self.query
        wild = any(c in q for c in "*?")
        needle = q.replace("*", "").replace("?", "")
        batch, last = [], time.time()
        stack = list(reversed(self.roots))
        while stack and not self.stop and self.count < 20000:
            folder = stack.pop()
            try:
                with os.scandir(folder) as it:
                    for de in it:
                        if self.stop:
                            return
                        name = de.name
                        if not self.show_hidden and name.startswith("."):
                            continue
                        low = name.lower()
                        hit = fnmatch.fnmatchcase(low, q) if wild else q in low
                        try:
                            is_dir = de.is_dir(follow_symlinks=False)
                        except OSError:
                            is_dir = False
                        if not hit and not is_dir and needle and de.is_file():
                            hit = X.file_contains(de.path, needle)
                        if hit:
                            batch.append(core.make_entry(de.path, de))
                            self.count += 1
                        if is_dir:
                            stack.append(de.path)
            except OSError:
                continue
            if batch and (len(batch) >= 200 or time.time() - last > 0.25):
                self.found.emit(batch)
                batch, last = [], time.time()
        if batch and not self.stop:
            self.found.emit(batch)


__all__ = ["FeatureMixin", "UNDO", "QEvent", "QMouseEvent", "QPoint", "QApplication", "QVBoxLayout", "icon"]


ZIP_PASSWORDS = AR.PASSWORDS      # archive path -> password that opened it (kept in memory only)


class ArcEntry(core.Entry):
    """A file or folder inside an archive.  .path is "<archive>/<path inside>" (no such file)."""
    __slots__ = ("arc", "inner", "member", "packed", "locked")

    def __init__(self, arc, inner, name, is_dir, size, packed, mtime, locked=False):
        member = (inner + "/" + name).strip("/")
        super().__init__(name, arc + "/" + member, is_dir, size, mtime or 0,
                         type_="File folder" if is_dir else None, icon_="folder" if is_dir else None)
        self.arc, self.inner, self.member, self.packed, self.locked = arc, inner, member, packed, locked

    @property
    def ratio(self):
        return "" if self.is_dir or not self.size else core.fmt_pct(max(0, round(100 - self.packed * 100 / self.size)))

    @property
    def col4(self):
        return "" if self.is_dir else core.fmt_kb(self.packed) + (f"  ({self.ratio})" if self.ratio else "")


import exwire as _EW                                   # noqa: E402
ZIP_TEMP = _EW.cache_path("zip-open")
_zip_temp_n = [0]


def zip_temp_dir():
    """A fresh folder for one file opened from inside an archive: <cache>/zip-open/<pid>/<n>."""
    _zip_temp_n[0] += 1
    d = os.path.join(ZIP_TEMP, str(os.getpid()), str(_zip_temp_n[0]))
    try:
        os.makedirs(d, mode=0o700)
        return d
    except OSError:
        return None


def zip_temp_sweep(own=False):
    """Remove the temporary folders of Explorers that no longer run (own=True: also ours).
    Only ever touches <cache>/nfua/explorer/zip-open/<number>."""
    import shutil
    try:
        names = os.listdir(ZIP_TEMP)
    except OSError:
        return
    for n in names:
        if not n.isdigit():
            continue
        alive = os.path.exists("/proc/" + n) and int(n) != os.getpid()
        if alive or (int(n) == os.getpid() and not own):
            continue
        d = os.path.join(ZIP_TEMP, n)
        if os.path.islink(d):
            continue

        def writable(fn, path, _exc):
            # the copies are read-only (0444) in private folders: make the parent writable and
            # try once more; a folder gets 0700 (it must stay searchable), a file 0600, a link
            # nothing (chmod would change what it points to); never stops the sweep
            try:
                os.chmod(os.path.dirname(path), 0o700, follow_symlinks=False)
                st = os.lstat(path)
                if stat.S_ISDIR(st.st_mode):
                    os.chmod(path, 0o700, follow_symlinks=False)
                elif not stat.S_ISLNK(st.st_mode):
                    os.chmod(path, 0o600, follow_symlinks=False)
                fn(path)
            except (OSError, NotImplementedError):
                pass
        try:
            if os.path.isdir(d):
                # first open every folder up (0700, top down, links left alone), so rmtree can
                # go into folders it could not read or search
                os.chmod(d, 0o700, follow_symlinks=False)
                for dp, dn, _fn in os.walk(d):
                    for x in dn:
                        p = os.path.join(dp, x)
                        try:
                            if stat.S_ISDIR(os.lstat(p).st_mode):
                                os.chmod(p, 0o700, follow_symlinks=False)
                        except (OSError, NotImplementedError):
                            pass
                shutil.rmtree(d, onexc=writable)
        except (OSError, NotImplementedError):
            pass
